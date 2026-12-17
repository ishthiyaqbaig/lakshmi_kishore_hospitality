from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from django.db import transaction
from django.db.models import DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce, Greatest
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.administration.models import HospitalProfile
from apps.billing.access import request_hospital_id
from apps.common.audit import record_audit_event
from apps.common.pagination import NextCarePageNumberPagination
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .models import (
    DebtorAccount,
    FinanceAccount,
    FinancePostingMapping,
    FinanceVoucher,
    FinanceVoucherStatus,
    FinanceVoucherType,
    FinancialPeriod,
    JournalEntry,
    JournalEntryStatus,
    JournalLine,
    PayableInvoice,
    ReceivableInvoice,
    SubledgerAllocation,
    SubledgerInvoiceLine,
    SubledgerStatus,
)
from .serializers import (
    FinanceAccountPatchSerializer,
    FinanceAccountSerializer,
    FinancePostingMappingSerializer,
    FinanceVoucherInputSerializer,
    FinanceVoucherSerializer,
    FinancialPeriodSerializer,
    JournalEntryCreateSerializer,
    JournalEntrySerializer,
    JournalEntryUpdateSerializer,
    JournalReversalSerializer,
    SubledgerInvoiceInputSerializer,
)
from .services import (
    close_financial_period,
    create_finance_voucher,
    create_journal_entry,
    post_finance_voucher,
    post_journal_entry,
    post_payroll_accounting_batch,
    reverse_journal_entry,
    update_draft_journal_entry,
)


def _report_date_range(request, *, hospital_id):
    """Validate optional ISO date filters and return (start, end, period)."""
    start_raw = request.query_params.get("from_date")
    end_raw = request.query_params.get("to_date")
    try:
        start = date.fromisoformat(start_raw) if start_raw else None
        end = date.fromisoformat(end_raw) if end_raw else None
    except ValueError as exc:
        raise ValidationError({"date": "Use ISO dates in YYYY-MM-DD format."}) from exc
    period = None
    period_id = request.query_params.get("period_id")
    if period_id:
        period = FinancialPeriod.objects.filter(
            id=period_id, hospital_id=hospital_id
        ).first()
        if period is None:
            raise NotFound("Financial period was not found.")
        start = max(filter(None, (start, period.starts_on)), default=period.starts_on)
        end = min(filter(None, (end, period.ends_on)), default=period.ends_on)
    if start and end and start > end:
        raise ValidationError({"date": "from_date must be on or before to_date."})
    return start, end, period


def _posted_invoice_outstanding(*, model, invoice_field, hospital_id):
    """Sum posted invoice balances after active allocations, without voucher advances."""
    money = DecimalField(max_digits=18, decimal_places=2)
    allocation_totals = (
        SubledgerAllocation.objects.filter(
            hospital_id=hospital_id,
            reversed_at__isnull=True,
            voucher__status=FinanceVoucherStatus.POSTED,
            voucher__journal_entry__status=JournalEntryStatus.POSTED,
            voucher__journal_entry__reversal_entry__isnull=True,
            **{invoice_field: OuterRef("pk")},
        )
        .order_by()
        .values(invoice_field)
        .annotate(total=Sum("amount"))
        .values("total")[:1]
    )
    zero = Value(Decimal("0.00"), output_field=money)
    return (
        model.objects.filter(
            hospital_id=hospital_id,
            journal_entry__status=JournalEntryStatus.POSTED,
            status__in=[
                SubledgerStatus.POSTED,
                SubledgerStatus.PARTIAL,
                SubledgerStatus.PAID,
            ],
        )
        .annotate(
            active_allocations=Coalesce(
                Subquery(allocation_totals, output_field=money), zero, output_field=money
            )
        )
        .annotate(
            outstanding_amount=Greatest(
                F("amount") - F("active_allocations"), zero, output_field=money
            )
        )
        .aggregate(total=Coalesce(Sum("outstanding_amount"), zero, output_field=money))[
            "total"
        ]
    )


def _posted_invoice_totals(*, model, invoice_field, hospital_id):
    """Return posted invoice gross and effective allocations for dashboard display."""
    money = DecimalField(max_digits=18, decimal_places=2)
    allocation_totals = (
        SubledgerAllocation.objects.filter(
            hospital_id=hospital_id,
            reversed_at__isnull=True,
            voucher__status=FinanceVoucherStatus.POSTED,
            voucher__journal_entry__status=JournalEntryStatus.POSTED,
            voucher__journal_entry__reversal_entry__isnull=True,
            **{invoice_field: OuterRef("pk")},
        )
        .order_by()
        .values(invoice_field)
        .annotate(total=Sum("amount"))
        .values("total")[:1]
    )
    zero = Value(Decimal("0.00"), output_field=money)
    posted = model.objects.filter(
        hospital_id=hospital_id,
        journal_entry__status=JournalEntryStatus.POSTED,
        status__in=[SubledgerStatus.POSTED, SubledgerStatus.PARTIAL, SubledgerStatus.PAID],
    ).annotate(
        effective_allocations=Coalesce(
            Subquery(allocation_totals, output_field=money), zero, output_field=money
        )
    )
    totals = posted.aggregate(
        gross=Coalesce(Sum("amount"), zero, output_field=money),
        allocations=Coalesce(Sum("effective_allocations"), zero, output_field=money),
    )
    return totals["gross"], totals["allocations"]


class FinanceScopedView(APIView):
    permission_classes = [IsAuthenticated, PortalPermission]
    allowed_workspaces = ["finance"]
    audit_module_code = "FR-FIN"

    def hospital_id(self, request):
        return request_hospital_id(request)


class FinanceAccountListCreateView(FinanceScopedView):
    audit_resource_type = "FinanceAccount"
    permission_map = {
        "GET": [("FR-FIN", "account", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "account", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinanceAccountSerializer(many=True)})
    def get(self, request):
        qs = FinanceAccount.objects.filter(
            hospital_id=self.hospital_id(request)
        ).select_related("parent")
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(code__icontains=search) | Q(name__icontains=search))
        account_type = request.query_params.get("account_type")
        if account_type:
            if account_type not in {
                choice
                for choice, _ in FinanceAccount._meta.get_field("account_type").choices
            }:
                raise ValidationError(
                    {"account_type": "Choose a supported account type."}
                )
            qs = qs.filter(account_type=account_type)
        for flag in ("is_active", "is_postable"):
            raw_flag = request.query_params.get(flag)
            if raw_flag is not None:
                if raw_flag.lower() not in {"true", "false"}:
                    raise ValidationError({flag: "Use true or false."})
                qs = qs.filter(**{flag: raw_flag.lower() == "true"})
        parent_id = request.query_params.get("parent_id")
        if parent_id:
            qs = qs.filter(parent_id=parent_id)
        ordering = request.query_params.get("ordering", "code")
        allowed_ordering = {
            "code",
            "name",
            "account_type",
            "created_at",
            "-code",
            "-name",
            "-account_type",
            "-created_at",
        }
        if ordering not in allowed_ordering:
            raise ValidationError({"ordering": "Unsupported account ordering."})
        qs = qs.order_by(ordering, "id")
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(
            FinanceAccountSerializer(rows, many=True).data
        )

    @extend_schema(
        request=FinanceAccountSerializer, responses={201: FinanceAccountSerializer}
    )
    def post(self, request):
        serializer = FinanceAccountSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        parent = serializer.validated_data.get("parent")
        hospital_id = self.hospital_id(request)
        if parent and parent.hospital_id != hospital_id:
            raise NotFound("Parent account was not found.")
        with transaction.atomic():
            account = serializer.save(
                hospital_id=hospital_id,
                created_by_id=request.user.id,
                updated_by_id=request.user.id,
            )
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.account.created",
                module_code="FR-FIN",
                resource_type="FinanceAccount",
                resource_id=account.id,
                after_snapshot={
                    "code": account.code,
                    "account_type": account.account_type,
                },
            )
        return api_success(
            FinanceAccountSerializer(account).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class FinanceAccountDetailView(FinanceScopedView):
    audit_resource_type = "FinanceAccount"
    permission_map = {
        "GET": [("FR-FIN", "account", PermissionAction.VIEW)],
        "PATCH": [("FR-FIN", "account", PermissionAction.CONFIGURE)],
    }

    def get_object(self, request, account_id, *, lock=False):
        qs = FinanceAccount.objects.filter(
            id=account_id, hospital_id=self.hospital_id(request)
        )
        if lock:
            qs = qs.select_for_update()
        account = qs.first()
        if account is None:
            raise NotFound("Finance account was not found.")
        return account

    @extend_schema(responses={200: FinanceAccountSerializer})
    def get(self, request, account_id):
        return api_success(
            FinanceAccountSerializer(self.get_object(request, account_id)).data,
            request=request,
        )

    @extend_schema(
        request=FinanceAccountPatchSerializer, responses={200: FinanceAccountSerializer}
    )
    def patch(self, request, account_id):
        with transaction.atomic():
            account = self.get_object(request, account_id, lock=True)
            serializer = FinanceAccountPatchSerializer(
                account, data=request.data, partial=True
            )
            serializer.is_valid(raise_exception=True)
            before = {
                "name": account.name,
                "is_postable": account.is_postable,
                "is_active": account.is_active,
            }
            account = serializer.save(updated_by_id=request.user.id)
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.account.updated",
                module_code="FR-FIN",
                resource_type="FinanceAccount",
                resource_id=account.id,
                before_snapshot=before,
                after_snapshot={
                    "name": account.name,
                    "is_postable": account.is_postable,
                    "is_active": account.is_active,
                },
            )
        return api_success(FinanceAccountSerializer(account).data, request=request)


class FinancialPeriodListCreateView(FinanceScopedView):
    audit_resource_type = "FinancialPeriod"
    permission_map = {
        "GET": [("FR-FIN", "period", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "period", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinancialPeriodSerializer(many=True)})
    def get(self, request):
        qs = FinancialPeriod.objects.filter(hospital_id=self.hospital_id(request))
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(
            FinancialPeriodSerializer(rows, many=True).data
        )

    @extend_schema(
        request=FinancialPeriodSerializer, responses={201: FinancialPeriodSerializer}
    )
    def post(self, request):
        serializer = FinancialPeriodSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        hospital_id = self.hospital_id(request)
        starts_on, ends_on = (
            serializer.validated_data["starts_on"],
            serializer.validated_data["ends_on"],
        )
        with transaction.atomic():
            if (
                not HospitalProfile.objects.select_for_update()
                .filter(id=hospital_id)
                .exists()
            ):
                raise NotFound("Hospital was not found.")
            if FinancialPeriod.objects.filter(
                hospital_id=hospital_id, starts_on__lte=ends_on, ends_on__gte=starts_on
            ).exists():
                raise ValidationError(
                    {"period": "Financial periods for this hospital may not overlap."}
                )
            period = serializer.save(
                hospital_id=hospital_id,
                created_by_id=request.user.id,
                updated_by_id=request.user.id,
            )
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.period.created",
                module_code="FR-FIN",
                resource_type="FinancialPeriod",
                resource_id=period.id,
                after_snapshot={
                    "starts_on": str(period.starts_on),
                    "ends_on": str(period.ends_on),
                },
            )
        return api_success(
            FinancialPeriodSerializer(period).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class JournalEntryListCreateView(FinanceScopedView):
    audit_resource_type = "JournalEntry"
    permission_map = {
        "GET": [("FR-FIN", "journal_entry", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "journal_entry", PermissionAction.CREATE)],
    }

    @extend_schema(responses={200: JournalEntrySerializer(many=True)})
    def get(self, request):
        qs = (
            JournalEntry.objects.filter(hospital_id=self.hospital_id(request))
            .select_related("reversal_entry")
            .prefetch_related("lines__account")
        )
        entry_status = request.query_params.get("status")
        if entry_status:
            if entry_status not in JournalEntryStatus.values:
                raise ValidationError({"status": "Choose draft or posted."})
            qs = qs.filter(status=entry_status)
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(
                Q(entry_number__icontains=search)
                | Q(description__icontains=search)
                | Q(source_reference__icontains=search)
            )
        start, end, period = _report_date_range(
            request, hospital_id=self.hospital_id(request)
        )
        if period:
            qs = qs.filter(period_id=period.id)
        if start:
            qs = qs.filter(entry_date__gte=start)
        if end:
            qs = qs.filter(entry_date__lte=end)
        ordering = request.query_params.get("ordering", "-entry_date")
        if ordering not in {
            "entry_date",
            "-entry_date",
            "created_at",
            "-created_at",
            "entry_number",
            "-entry_number",
        }:
            raise ValidationError({"ordering": "Unsupported journal ordering."})
        qs = qs.order_by(ordering, "id")
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(JournalEntrySerializer(rows, many=True).data)

    @extend_schema(
        request=JournalEntryCreateSerializer, responses={201: JournalEntrySerializer}
    )
    def post(self, request):
        serializer = JournalEntryCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        entry = create_journal_entry(
            hospital_id=self.hospital_id(request),
            actor=request.user,
            request=request,
            data=serializer.validated_data,
        )
        return api_success(
            JournalEntrySerializer(entry).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class JournalEntryPostView(FinanceScopedView):
    audit_resource_type = "JournalEntry"
    permission_map = {"POST": [("FR-FIN", "journal_entry", PermissionAction.APPROVE)]}

    @extend_schema(request=None, responses={200: JournalEntrySerializer})
    def post(self, request, entry_id):
        entry = post_journal_entry(
            hospital_id=self.hospital_id(request),
            entry_id=entry_id,
            actor=request.user,
            request=request,
        )
        return api_success(JournalEntrySerializer(entry).data, request=request)


class JournalEntryReverseView(FinanceScopedView):
    audit_resource_type = "JournalEntryReversal"
    permission_map = {"POST": [("FR-FIN", "journal_entry", PermissionAction.APPROVE)]}

    @extend_schema(
        request=JournalReversalSerializer, responses={201: JournalEntrySerializer}
    )
    def post(self, request, entry_id):
        serializer = JournalReversalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        entry = reverse_journal_entry(
            hospital_id=self.hospital_id(request),
            entry_id=entry_id,
            period_id=serializer.validated_data["period_id"],
            entry_date=serializer.validated_data["entry_date"],
            reason=serializer.validated_data["reason"],
            actor=request.user,
            request=request,
        )
        return api_success(
            JournalEntrySerializer(entry).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class FinanceVoucherListCreateView(FinanceScopedView):
    audit_resource_type = "FinanceVoucher"
    permission_map = {
        "GET": [("FR-FIN", "voucher", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "voucher", PermissionAction.CREATE)],
    }

    @extend_schema(responses={200: FinanceVoucherSerializer(many=True)})
    def get(self, request):
        qs = FinanceVoucher.objects.filter(
            hospital_id=self.hospital_id(request)
        ).select_related("period", "debit_account", "credit_account", "journal_entry")
        voucher_type = request.query_params.get("voucher_type")
        if voucher_type:
            if voucher_type not in FinanceVoucherType.values:
                raise ValidationError(
                    {"voucher_type": "Choose receipt, payment or contra."}
                )
            qs = qs.filter(voucher_type=voucher_type)
        voucher_status = request.query_params.get("status")
        if voucher_status:
            if voucher_status not in FinanceVoucherStatus.values:
                raise ValidationError({"status": "Choose draft, posted or cancelled."})
            qs = qs.filter(status=voucher_status)
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(
                Q(voucher_number__icontains=search)
                | Q(counterparty__icontains=search)
                | Q(reference_number__icontains=search)
                | Q(purpose__icontains=search)
            )
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(
            FinanceVoucherSerializer(rows, many=True).data
        )

    @extend_schema(
        request=FinanceVoucherInputSerializer, responses={201: FinanceVoucherSerializer}
    )
    def post(self, request):
        serializer = FinanceVoucherInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        voucher = create_finance_voucher(
            hospital_id=self.hospital_id(request),
            actor=request.user,
            request=request,
            data=serializer.validated_data,
        )
        return api_success(
            FinanceVoucherSerializer(voucher).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class FinanceVoucherPostView(FinanceScopedView):
    audit_resource_type = "FinanceVoucher"
    permission_map = {"POST": [("FR-FIN", "journal_entry", PermissionAction.APPROVE)]}

    @extend_schema(request=None, responses={200: FinanceVoucherSerializer})
    def post(self, request, voucher_id):
        voucher = post_finance_voucher(
            hospital_id=self.hospital_id(request),
            voucher_id=voucher_id,
            actor=request.user,
            request=request,
        )
        return api_success(FinanceVoucherSerializer(voucher).data, request=request)


class JournalEntryDetailView(FinanceScopedView):
    audit_resource_type = "JournalEntry"
    permission_map = {"PATCH": [("FR-FIN", "journal_entry", PermissionAction.UPDATE)]}

    @extend_schema(
        request=JournalEntryUpdateSerializer, responses={200: JournalEntrySerializer}
    )
    def patch(self, request, entry_id):
        serializer = JournalEntryUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        entry = update_draft_journal_entry(
            hospital_id=self.hospital_id(request),
            entry_id=entry_id,
            actor=request.user,
            request=request,
            data=serializer.validated_data,
        )
        return api_success(JournalEntrySerializer(entry).data, request=request)


class TrialBalanceView(FinanceScopedView):
    audit_resource_type = "TrialBalance"
    required_permissions = [("FR-FIN", "report", PermissionAction.VIEW)]

    @extend_schema(responses={200: dict})
    def get(self, request):
        hospital_id = self.hospital_id(request)
        qs = JournalLine.objects.filter(
            entry__hospital_id=hospital_id, entry__status=JournalEntryStatus.POSTED
        )
        start, end, period = _report_date_range(request, hospital_id=hospital_id)
        if period:
            qs = qs.filter(entry__period_id=period.id)
        if start:
            qs = qs.filter(entry__entry_date__gte=start)
        if end:
            qs = qs.filter(entry__entry_date__lte=end)
        rows = (
            qs.values(
                "account_id", "account__code", "account__name", "account__account_type"
            )
            .annotate(
                debit=Coalesce(
                    Sum("debit"),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                ),
                credit=Coalesce(
                    Sum("credit"),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                ),
            )
            .order_by("account__code")
        )
        data = []
        for row in rows:
            debit, credit = row["debit"], row["credit"]
            normal_debit = row["account__account_type"] in {"asset", "expense"}
            balance = debit - credit if normal_debit else credit - debit
            data.append(
                {
                    "account_id": row["account_id"],
                    "account_code": row["account__code"],
                    "account_name": row["account__name"],
                    "debit": f"{debit:.2f}",
                    "credit": f"{credit:.2f}",
                    "balance": f"{balance:.2f}",
                }
            )
        total_debit = sum((Decimal(row["debit"]) for row in data), Decimal("0.00"))
        total_credit = sum((Decimal(row["credit"]) for row in data), Decimal("0.00"))
        return api_success(
            {
                "rows": data,
                "totals": {
                    "debit": f"{total_debit:.2f}",
                    "credit": f"{total_credit:.2f}",
                    "balanced": total_debit == total_credit,
                },
                "filters": {
                    "from_date": str(start) if start else None,
                    "to_date": str(end) if end else None,
                    "period_id": str(period.id) if period else None,
                },
            },
            request=request,
        )


class FinanceDashboardView(FinanceScopedView):
    """Ledger and posted-subledger overview; cash classification remains a gap."""

    audit_resource_type = "FinanceDashboard"
    required_permissions = [("FR-FIN", "report", PermissionAction.VIEW)]

    @extend_schema(responses={200: dict})
    def get(self, request):
        hospital_id = self.hospital_id(request)
        hospital = HospitalProfile.objects.filter(id=hospital_id).first()
        if hospital is None:
            raise NotFound("Hospital was not found.")
        posted_lines = JournalLine.objects.filter(
            entry__hospital_id=hospital_id,
            entry__status=JournalEntryStatus.POSTED,
        )
        totals = posted_lines.aggregate(
            revenue_debit=Sum("debit", filter=Q(account__account_type="revenue")),
            revenue_credit=Sum("credit", filter=Q(account__account_type="revenue")),
            expense_debit=Sum("debit", filter=Q(account__account_type="expense")),
            expense_credit=Sum("credit", filter=Q(account__account_type="expense")),
        )
        zero = Decimal("0.00")
        revenue = (totals["revenue_credit"] or zero) - (totals["revenue_debit"] or zero)
        expenses = (totals["expense_debit"] or zero) - (
            totals["expense_credit"] or zero
        )
        receivables = _posted_invoice_outstanding(
            model=ReceivableInvoice,
            invoice_field="receivable_invoice",
            hospital_id=hospital_id,
        )
        payables = _posted_invoice_outstanding(
            model=PayableInvoice,
            invoice_field="payable_invoice",
            hospital_id=hospital_id,
        )
        ar_gross, ar_allocated = _posted_invoice_totals(
            model=ReceivableInvoice,
            invoice_field="receivable_invoice",
            hospital_id=hospital_id,
        )
        ap_gross, ap_allocated = _posted_invoice_totals(
            model=PayableInvoice,
            invoice_field="payable_invoice",
            hospital_id=hospital_id,
        )
        recent = JournalEntry.objects.filter(hospital_id=hospital_id).values(
            "id",
            "entry_number",
            "entry_date",
            "description",
            "status",
            "total_debit",
            "total_credit",
        )[:8]
        periods = FinancialPeriod.objects.filter(hospital_id=hospital_id).values(
            "id", "name", "starts_on", "ends_on", "status"
        )[:8]
        return api_success(
            {
                "classification": "synthetic_demo"
                if hospital.hospital_code == "LKSH-FIN-DEMO"
                else "finance_ledger",
                "hospital_name": hospital.hospital_name,
                "currency": hospital.currency_code,
                "metrics": {
                    "posted_revenue": f"{revenue:.2f}",
                    "posted_expenses": f"{expenses:.2f}",
                    "net_income": f"{revenue - expenses:.2f}",
                    "outstanding_receivables": f"{receivables:.2f}",
                    "outstanding_payables": f"{payables:.2f}",
                    "posted_receivable_invoice_gross": f"{ar_gross:.2f}",
                    "active_receipt_allocations": f"{ar_allocated:.2f}",
                    "posted_payable_invoice_gross": f"{ap_gross:.2f}",
                    "active_payment_allocations": f"{ap_allocated:.2f}",
                    "cash_and_bank_balances": None,
                },
                "unavailable_metrics": {
                    "cash_and_bank_balances": "The chart has no approved cash/bank account classification.",
                },
                "posted_journal_count": JournalEntry.objects.filter(
                    hospital_id=hospital_id, status=JournalEntryStatus.POSTED
                ).count(),
                "recent_journal_entries": list(recent),
                "financial_periods": list(periods),
            },
            request=request,
        )


class ProfitAndLossView(FinanceScopedView):
    audit_resource_type = "ProfitAndLoss"
    required_permissions = [("FR-FIN", "report", PermissionAction.VIEW)]

    @extend_schema(responses={200: dict})
    def get(self, request):
        hospital_id = self.hospital_id(request)
        start, end, period = _report_date_range(request, hospital_id=hospital_id)
        lines = JournalLine.objects.filter(
            entry__hospital_id=hospital_id,
            entry__status=JournalEntryStatus.POSTED,
            account__account_type__in=("revenue", "expense"),
        )
        if period:
            lines = lines.filter(entry__period_id=period.id)
        if start:
            lines = lines.filter(entry__entry_date__gte=start)
        if end:
            lines = lines.filter(entry__entry_date__lte=end)
        grouped = (
            lines.values(
                "account_id", "account__code", "account__name", "account__account_type"
            )
            .annotate(
                debit=Coalesce(
                    Sum("debit"),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                ),
                credit=Coalesce(
                    Sum("credit"),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                ),
            )
            .order_by("account__code")
        )
        income, expenses, rows = Decimal("0.00"), Decimal("0.00"), []
        for row in grouped:
            amount = (
                row["credit"] - row["debit"]
                if row["account__account_type"] == "revenue"
                else row["debit"] - row["credit"]
            )
            if row["account__account_type"] == "revenue":
                income += amount
            else:
                expenses += amount
            rows.append(
                {
                    "account_id": row["account_id"],
                    "account_code": row["account__code"],
                    "account_name": row["account__name"],
                    "classification": row["account__account_type"],
                    "debit": f"{row['debit']:.2f}",
                    "credit": f"{row['credit']:.2f}",
                    "net_amount": f"{amount:.2f}",
                }
            )
        return api_success(
            {
                "basis": "posted_journal_entries",
                "income": f"{income:.2f}",
                "expenses": f"{expenses:.2f}",
                "net_income": f"{income - expenses:.2f}",
                "rows": rows,
                "filters": {
                    "from_date": str(start) if start else None,
                    "to_date": str(end) if end else None,
                    "period_id": str(period.id) if period else None,
                },
                "classification_limitations": [
                    "Direct versus operating expenses and department/cost-centre reporting require approved account and journal-line classifications."
                ],
            },
            request=request,
        )


class BalanceSheetView(FinanceScopedView):
    audit_resource_type = "BalanceSheet"
    required_permissions = [("FR-FIN", "report", PermissionAction.VIEW)]

    @extend_schema(responses={200: dict})
    def get(self, request):
        hospital_id = self.hospital_id(request)
        as_of_raw = request.query_params.get("as_of_date") or request.query_params.get(
            "to_date"
        )
        try:
            as_of = date.fromisoformat(as_of_raw) if as_of_raw else date.today()
        except ValueError as exc:
            raise ValidationError(
                {"as_of_date": "Use an ISO date in YYYY-MM-DD format."}
            ) from exc
        lines = JournalLine.objects.filter(
            entry__hospital_id=hospital_id,
            entry__status=JournalEntryStatus.POSTED,
            entry__entry_date__lte=as_of,
            account__account_type__in=("asset", "liability", "equity"),
        )
        rows = (
            lines.values(
                "account_id", "account__code", "account__name", "account__account_type"
            )
            .annotate(
                debit=Coalesce(
                    Sum("debit"),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                ),
                credit=Coalesce(
                    Sum("credit"),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                ),
            )
            .order_by("account__account_type", "account__code")
        )
        totals = {
            "asset": Decimal("0.00"),
            "liability": Decimal("0.00"),
            "equity": Decimal("0.00"),
        }
        result = []
        for row in rows:
            kind = row["account__account_type"]
            balance = (
                row["debit"] - row["credit"]
                if kind == "asset"
                else row["credit"] - row["debit"]
            )
            totals[kind] += balance
            result.append(
                {
                    "account_id": row["account_id"],
                    "account_code": row["account__code"],
                    "account_name": row["account__name"],
                    "classification": kind,
                    "debit": f"{row['debit']:.2f}",
                    "credit": f"{row['credit']:.2f}",
                    "balance": f"{balance:.2f}",
                }
            )
        difference = totals["asset"] - totals["liability"] - totals["equity"]
        return api_success(
            {
                "basis": "posted_journal_entries",
                "as_of_date": str(as_of),
                "rows": result,
                "totals": {
                    "assets": f"{totals['asset']:.2f}",
                    "liabilities": f"{totals['liability']:.2f}",
                    "equity": f"{totals['equity']:.2f}",
                    "difference": f"{difference:.2f}",
                    "balanced": difference == 0,
                },
                "classification_limitations": [
                    "Current/non-current classification and retained earnings close policy are not configured; this report does not manufacture either."
                ],
                "filters": {"as_of_date": str(as_of)},
            },
            request=request,
        )


class GeneralLedgerView(FinanceScopedView):
    audit_resource_type = "GeneralLedger"
    required_permissions = [("FR-FIN", "report", PermissionAction.VIEW)]

    @extend_schema(responses={200: dict})
    def get(self, request, account_id):
        hospital_id = self.hospital_id(request)
        account = FinanceAccount.objects.filter(
            id=account_id, hospital_id=hospital_id
        ).first()
        if account is None:
            raise NotFound("Finance account was not found.")
        start, end, period = _report_date_range(request, hospital_id=hospital_id)
        base_qs = JournalLine.objects.filter(
            account=account,
            entry__hospital_id=hospital_id,
            entry__status=JournalEntryStatus.POSTED,
        )
        if period:
            base_qs = base_qs.filter(entry__period_id=period.id)
        normal_debit = account.account_type in {"asset", "expense"}
        opening = Decimal("0.00")
        if start:
            prior = JournalLine.objects.filter(
                account=account,
                entry__hospital_id=hospital_id,
                entry__status=JournalEntryStatus.POSTED,
                entry__entry_date__lt=start,
            )
            sums = prior.aggregate(debit=Sum("debit"), credit=Sum("credit"))
            opening = (sums["debit"] or Decimal("0.00")) - (
                sums["credit"] or Decimal("0.00")
            )
            if not normal_debit:
                opening = -opening
        qs = base_qs.select_related("entry").order_by(
            "entry__entry_date", "entry__created_at", "entry_id", "created_at", "id"
        )
        if start:
            qs = qs.filter(entry__entry_date__gte=start)
        if end:
            qs = qs.filter(entry__entry_date__lte=end)
        running = opening
        rows = []
        for line in qs:
            movement = (
                line.debit - line.credit if normal_debit else line.credit - line.debit
            )
            running += movement
            rows.append(
                {
                    "entry_id": line.entry_id,
                    "entry_number": line.entry.entry_number,
                    "entry_date": line.entry.entry_date.isoformat(),
                    "description": line.description or line.entry.description,
                    "debit": f"{line.debit:.2f}",
                    "credit": f"{line.credit:.2f}",
                    "running_balance": f"{running:.2f}",
                }
            )
        page = NextCarePageNumberPagination()
        page_rows = page.paginate_queryset(rows, request, view=self)
        data = {
            "account": FinanceAccountSerializer(account).data,
            "opening_balance": f"{opening:.2f}",
            "entries": page_rows,
            "filters": {
                "from_date": str(start) if start else None,
                "to_date": str(end) if end else None,
                "period_id": str(period.id) if period else None,
            },
        }
        pagination = {
            "page": page.page.number,
            "page_size": page.get_page_size(request),
            "count": page.page.paginator.count,
            "total_pages": page.page.paginator.num_pages,
            "next": page.get_next_link(),
            "previous": page.get_previous_link(),
        }
        return api_success(
            data,
            request=request,
            pagination=pagination,
            links={"next": page.get_next_link(), "previous": page.get_previous_link()},
        )


class PayrollBatchPostView(FinanceScopedView):
    audit_resource_type = "PayrollAccountingBatch"
    permission_map = {"POST": [("FR-FIN", "journal_entry", PermissionAction.APPROVE)]}

    @extend_schema(request=None, responses={201: JournalEntrySerializer})
    def post(self, request, batch_id):
        entry = post_payroll_accounting_batch(
            hospital_id=self.hospital_id(request),
            batch_id=batch_id,
            actor=request.user,
            request=request,
        )
        return api_success(
            JournalEntrySerializer(entry).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class FinancePostingMappingView(FinanceScopedView):
    audit_resource_type = "FinancePostingMapping"
    permission_map = {
        "GET": [("FR-FIN", "account", PermissionAction.VIEW)],
        "PUT": [("FR-FIN", "account", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinancePostingMappingSerializer(many=True)})
    def get(self, request):
        rows = (
            FinancePostingMapping.objects.filter(hospital_id=self.hospital_id(request))
            .select_related("debit_account", "credit_account")
            .order_by("source_system", "component")
        )
        return api_success(
            FinancePostingMappingSerializer(rows, many=True).data, request=request
        )

    @extend_schema(
        request=FinancePostingMappingSerializer,
        responses={200: FinancePostingMappingSerializer},
    )
    def put(self, request):
        hospital_id = self.hospital_id(request)
        serializer = FinancePostingMappingSerializer(
            data=request.data, context={"hospital_id": hospital_id}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            mapping, created = (
                FinancePostingMapping.objects.select_for_update().get_or_create(
                    hospital_id=hospital_id,
                    source_system=data["source_system"],
                    component=data["component"],
                    defaults={
                        "debit_account": data["debit_account"],
                        "credit_account": data["credit_account"],
                        "is_active": data.get("is_active", True),
                        "created_by_id": request.user.id,
                        "updated_by_id": request.user.id,
                    },
                )
            )
            if not created:
                mapping.debit_account = data["debit_account"]
                mapping.credit_account = data["credit_account"]
                mapping.is_active = data.get("is_active", True)
                mapping.updated_by_id = request.user.id
                mapping.save(
                    update_fields=[
                        "debit_account",
                        "credit_account",
                        "is_active",
                        "updated_by_id",
                        "updated_at",
                    ]
                )
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.posting_mapping.configured",
                module_code="FR-FIN",
                resource_type="FinancePostingMapping",
                resource_id=mapping.id,
                after_snapshot={
                    "source_system": mapping.source_system,
                    "component": mapping.component,
                    "debit_account_id": str(mapping.debit_account_id),
                    "credit_account_id": str(mapping.credit_account_id),
                    "is_active": mapping.is_active,
                },
            )
        return api_success(
            FinancePostingMappingSerializer(mapping).data, request=request
        )


class FinanceSubledgerView(FinanceScopedView):
    """Finance-owned AR/AP API. Source modules remain read-only dependencies."""

    # PortalPermission still enforces an authenticated Finance workspace grant.
    # Resource permissions are checked against the concrete route below.
    permission_map = {"GET": [], "POST": []}

    @staticmethod
    def _route_permission(method, resource):
        if method == "GET":
            if resource in ("ar/accounts",) or resource.startswith("ar/accounts/"):
                return [("FR-FIN", "debtor_account", PermissionAction.VIEW)]
            if resource.startswith("ar/invoices/") or resource == "ar/invoices":
                return [("FR-FIN", "ar_invoice", PermissionAction.VIEW)]
            if resource in ("ap/suppliers",) or resource.startswith("ap/suppliers/"):
                return [("FR-FIN", "supplier_invoice", PermissionAction.VIEW)]
            if resource.startswith("ap/invoices/") or resource == "ap/invoices":
                return [("FR-FIN", "ap_invoice", PermissionAction.VIEW)]
            if resource.startswith(("ar/", "ap/", "reports")):
                return [("FR-FIN", "report", PermissionAction.VIEW)]
        if method == "POST":
            if resource == "ar/accounts":
                return [("FR-FIN", "debtor_account", PermissionAction.CREATE)]
            if resource == "ar/invoices":
                return [("FR-FIN", "ar_invoice", PermissionAction.CREATE)]
            if resource == "ap/invoices":
                return [("FR-FIN", "ap_invoice", PermissionAction.CREATE)]
            if resource == "ar/approve":
                return [("FR-FIN", "ar_invoice", PermissionAction.APPROVE)]
            if resource == "ar/post":
                return [("FR-FIN", "ar_invoice", PermissionAction.RELEASE)]
            if resource == "ar/cancel":
                return [("FR-FIN", "ar_invoice", PermissionAction.CANCEL)]
            if resource == "ap/submit":
                return [("FR-FIN", "ap_invoice", PermissionAction.SUBMIT)]
            if resource == "ap/approve":
                return [("FR-FIN", "ap_invoice", PermissionAction.APPROVE)]
            if resource == "ap/reject":
                return [("FR-FIN", "ap_invoice", PermissionAction.REJECT)]
            if resource == "ap/post":
                return [("FR-FIN", "ap_invoice", PermissionAction.RELEASE)]
            if resource == "ap/cancel":
                return [("FR-FIN", "ap_invoice", PermissionAction.CANCEL)]
            if resource == "ar/allocate":
                return [("FR-FIN", "receipt_allocation", PermissionAction.ALLOCATE)]
            if resource == "ap/allocate":
                return [("FR-FIN", "payment_allocation", PermissionAction.ALLOCATE)]
            if resource == "allocations/reverse":
                return [("FR-FIN", "subledger_allocation", PermissionAction.REVERSE)]
        return None

    def _check_route_permission(self, request, resource):
        from apps.iam.permissions import check_portal_permission

        required = self._route_permission(request.method.upper(), resource)
        if required is None:
            raise NotFound("Finance subledger resource was not found.")
        check_portal_permission(
            request,
            required_permissions=required,
            allowed_workspaces=["finance"],
            audit_module_code="FR-FIN",
            audit_resource_type="FinanceSubledger",
        )

    def get(self, request, resource):
        self._check_route_permission(request, resource)
        hid = self.hospital_id(request)
        if resource.startswith(("ar/invoices/", "ap/invoices/")):
            side = "receivable" if resource.startswith("ar/") else "payable"
            model = ReceivableInvoice if side == "receivable" else PayableInvoice
            party_field = "debtor" if side == "receivable" else "supplier"
            invoice = (
                model.objects.filter(id=resource.rsplit("/", 1)[-1], hospital_id=hid)
                .select_related(party_field, "journal_entry")
                .first()
            )
            if invoice is None:
                raise NotFound("Invoice not found in this hospital.")
            from apps.audit.models import AuditEvent

            invoice_field = (
                "receivable_invoice" if side == "receivable" else "payable_invoice"
            )
            allocations = (
                SubledgerAllocation.objects.filter(
                    hospital_id=hid, **{invoice_field: invoice}
                )
                .select_related("voucher")
                .order_by("voucher__voucher_date", "created_at")
            )
            history = AuditEvent.objects.filter(
                module_code="FR-FIN", resource_id=invoice.id
            ).order_by("event_time")
            return api_success(
                {
                    "invoice": self._invoice_data(invoice, side),
                    "allocations": [
                        {
                            "id": str(a.id),
                            "voucher_id": str(a.voucher_id),
                            "voucher_number": a.voucher.voucher_number,
                            "voucher_date": a.voucher.voucher_date.isoformat(),
                            "amount": str(a.amount),
                            "reversed_at": a.reversed_at.isoformat()
                            if a.reversed_at
                            else None,
                            "reversal_reason": a.reversal_reason,
                        }
                        for a in allocations
                    ],
                    "lines": [
                        {
                            "line_number": line.line_number,
                            "description": line.description,
                            "quantity": str(line.quantity),
                            "unit_price": str(line.unit_price),
                            "line_total": str(line.line_total),
                        }
                        for line in SubledgerInvoiceLine.objects.filter(
                            **{
                                "receivable_invoice"
                                if side == "receivable"
                                else "payable_invoice": invoice
                            }
                        ).order_by("line_number")
                    ],
                    "history": [
                        {
                            "event_time": e.event_time.isoformat(),
                            "action": e.action,
                            "actor": e.actor_user.username if e.actor_user else None,
                            "reason": e.reason,
                            "before": e.before_snapshot,
                            "after": e.after_snapshot,
                        }
                        for e in history
                    ],
                },
                request=request,
            )
        if resource.startswith("ar/accounts/"):
            account = DebtorAccount.objects.filter(
                id=resource.rsplit("/", 1)[-1], hospital_id=hid
            ).first()
            if account is None:
                raise NotFound("Debtor account not found in this hospital.")
            return api_success(
                {
                    "id": str(account.id),
                    "code": account.code,
                    "name": account.name,
                    "email": account.email,
                    "phone": account.phone,
                    "is_active": account.is_active,
                },
                request=request,
            )
        if resource == "ar/accounts":
            return api_success(
                list(
                    DebtorAccount.objects.filter(
                        hospital_id=hid, is_active=True
                    ).values("id", "code", "name", "email", "phone")
                ),
                request=request,
            )
        if resource == "ar/invoices":
            rows = (
                ReceivableInvoice.objects.filter(hospital_id=hid)
                .select_related("debtor")
                .order_by("due_date", "invoice_number")
            )
            return self._invoice_list(request, rows, "receivable")
        if resource == "ap/suppliers":
            from apps.procurement.models import Supplier

            return api_success(
                list(
                    Supplier.objects.filter(is_active=True)
                    .filter(Q(hospital_id=hid) | Q(hospital__isnull=True))
                    .values(
                        "id",
                        "supplier_code",
                        "name",
                        "email",
                        "phone",
                        "payment_terms_days",
                    )
                ),
                request=request,
            )
        if resource.startswith("ap/suppliers/"):
            from apps.procurement.models import Supplier

            supplier = (
                Supplier.objects.filter(id=resource.rsplit("/", 1)[-1], is_active=True)
                .filter(Q(hospital_id=hid) | Q(hospital__isnull=True))
                .first()
            )
            if supplier is None:
                raise NotFound("Supplier not found in this hospital.")
            return api_success(
                {
                    "id": str(supplier.id),
                    "supplier_code": supplier.supplier_code,
                    "name": supplier.name,
                    "contact_name": supplier.contact_name,
                    "email": supplier.email,
                    "phone": supplier.phone,
                    "address": supplier.address,
                    "payment_terms_days": supplier.payment_terms_days,
                },
                request=request,
            )
        if resource == "ap/invoices":
            rows = (
                PayableInvoice.objects.filter(hospital_id=hid)
                .select_related("supplier")
                .order_by("due_date", "invoice_number")
            )
            return self._invoice_list(request, rows, "payable")
        if resource.startswith(("ar/statements/", "ap/statements/")):
            side = "receivable" if resource.startswith("ar/") else "payable"
            party_id = resource.rsplit("/", 1)[-1]
            return self._statement(request, hid, side, party_id)
        if resource in ("ar/allocations", "ap/allocations"):
            return self._allocation_history(
                request, hid, "receivable" if resource.startswith("ar/") else "payable"
            )
        if resource in ("ar/unallocated", "ap/unallocated"):
            return self._unallocated_vouchers(
                request, hid, "receivable" if resource.startswith("ar/") else "payable"
            )
        if resource in ("ar/reconciliation", "ap/reconciliation"):
            return self._reconciliation(
                request, hid, "receivable" if resource.startswith("ar/") else "payable"
            )
        if resource in ("ar/ageing", "ap/ageing", "reports"):
            side = (
                "receivable"
                if resource == "ar/ageing"
                else "payable"
                if resource == "ap/ageing"
                else request.query_params.get("side", "receivable")
            )
            if side not in ("receivable", "payable"):
                raise ValidationError({"side": "Choose receivable or payable."})
            return self._outstanding_report(request, hid, side)
        return api_success([], request=request)

    def _invoice_list(self, request, queryset, side):
        party_id_field = "debtor_id" if side == "receivable" else "supplier_id"
        party_id = request.query_params.get("party_id")
        if party_id:
            queryset = queryset.filter(**{party_id_field: party_id})
        state = request.query_params.get("status")
        if state:
            if state == SubledgerStatus.OVERDUE:
                queryset = queryset.filter(
                    status__in=[SubledgerStatus.POSTED, SubledgerStatus.PARTIAL],
                    due_date__lt=date.today(),
                )
            else:
                queryset = queryset.filter(status=state)
        try:
            start = (
                date.fromisoformat(request.query_params["from_date"])
                if request.query_params.get("from_date")
                else None
            )
            end = (
                date.fromisoformat(request.query_params["to_date"])
                if request.query_params.get("to_date")
                else None
            )
        except ValueError as exc:
            raise ValidationError(
                {"date": "Use ISO dates in YYYY-MM-DD format."}
            ) from exc
        if start and end and start > end:
            raise ValidationError({"date": "from_date must be on or before to_date."})
        if start:
            queryset = queryset.filter(invoice_date__gte=start)
        if end:
            queryset = queryset.filter(invoice_date__lte=end)
        data = [self._invoice_data(row, side) for row in queryset]
        return self._page(request, data, view=self)

    @staticmethod
    def _page(request, rows, *, view):
        paginator = NextCarePageNumberPagination()
        page = paginator.paginate_queryset(rows, request, view=view)
        return (
            paginator.get_paginated_response(page)
            if page is not None
            else api_success(rows, request=request)
        )

    def _outstanding_report(self, request, hospital_id, side):
        model = ReceivableInvoice if side == "receivable" else PayableInvoice
        party_field = "debtor" if side == "receivable" else "supplier"
        party_id_field = "debtor_id" if side == "receivable" else "supplier_id"
        allocation_invoice_field = (
            "receivable_invoice" if side == "receivable" else "payable_invoice"
        )
        as_of_raw = request.query_params.get("as_of_date", date.today().isoformat())
        try:
            as_of = date.fromisoformat(as_of_raw)
            start = (
                date.fromisoformat(request.query_params["from_date"])
                if request.query_params.get("from_date")
                else None
            )
            end = (
                date.fromisoformat(request.query_params["to_date"])
                if request.query_params.get("to_date")
                else None
            )
        except ValueError as exc:
            raise ValidationError(
                {"date": "Use ISO dates in YYYY-MM-DD format."}
            ) from exc
        if start and end and start > end:
            raise ValidationError({"date": "from_date must be on or before to_date."})
        bucket_raw = request.query_params.get("age_buckets", "30,60,90")
        try:
            bucket_days = [int(value) for value in bucket_raw.split(",")]
        except ValueError as exc:
            raise ValidationError(
                {"age_buckets": "Use three increasing day limits, such as 30,60,90."}
            ) from exc
        if (
            len(bucket_days) != 3
            or bucket_days != sorted(set(bucket_days))
            or bucket_days[0] < 1
            or bucket_days[-1] > 3650
        ):
            raise ValidationError(
                {"age_buckets": "Use three increasing day limits between 1 and 3650."}
            )
        invoices = (
            model.objects.filter(
                hospital_id=hospital_id,
                journal_entry__status=JournalEntryStatus.POSTED,
                status__in=[
                    SubledgerStatus.POSTED,
                    SubledgerStatus.PARTIAL,
                    SubledgerStatus.PAID,
                ],
                invoice_date__lte=as_of,
            )
            .select_related(party_field)
            .order_by("due_date", "invoice_number")
        )
        if start:
            invoices = invoices.filter(invoice_date__gte=start)
        if end:
            invoices = invoices.filter(invoice_date__lte=end)
        party_filter = (
            request.query_params.get("party_id")
            or request.query_params.get("customer_id")
            or request.query_params.get("supplier_id")
        )
        if party_filter:
            invoices = invoices.filter(**{party_id_field: party_filter})
        invoice_status = request.query_params.get("status")
        if invoice_status == SubledgerStatus.OVERDUE:
            invoices = invoices.filter(due_date__lt=as_of)
        elif invoice_status:
            invoices = invoices.filter(status=invoice_status)
        rows = []
        for inv in invoices:
            allocated = SubledgerAllocation.objects.filter(
                hospital_id=hospital_id,
                **{allocation_invoice_field: inv, "voucher__voucher_date__lte": as_of},
                voucher__status=FinanceVoucherStatus.POSTED,
                voucher__journal_entry__status=JournalEntryStatus.POSTED,
            ).filter(
                Q(voucher__journal_entry__reversal_entry__isnull=True)
                | Q(voucher__journal_entry__reversal_entry__entry_date__gt=as_of)
            ).filter(
                Q(reversed_at__isnull=True) | Q(reversed_at__date__gt=as_of)
            ).aggregate(v=Sum("amount"))["v"] or Decimal("0.00")
            outstanding = max(Decimal("0.00"), inv.amount - allocated)
            if outstanding <= 0:
                continue
            days_past_due = (as_of - inv.due_date).days
            bucket = (
                "not_due"
                if days_past_due < 0
                else next(
                    (
                        f"{previous + 1}_{limit}"
                        for previous, limit in zip(
                            [0, *bucket_days[:-1]], bucket_days, strict=True
                        )
                        if days_past_due <= limit
                    ),
                    f"over_{bucket_days[-1]}",
                )
            )
            rows.append(
                {
                    "invoice_id": str(inv.id),
                    "invoice_number": inv.invoice_number,
                    "party_id": str(getattr(inv, party_id_field)),
                    "party": getattr(inv, party_field).name,
                    "invoice_date": inv.invoice_date.isoformat(),
                    "due_date": inv.due_date.isoformat(),
                    "status": inv.status,
                    "amount": str(inv.amount),
                    "paid_amount": str(allocated),
                    "outstanding": str(outstanding),
                    "age_bucket": bucket,
                }
            )
        if request.query_params.get("group_by") in ("party", "customer", "supplier"):
            grouped = {}
            for row in rows:
                entry = grouped.setdefault(
                    row["party_id"],
                    {
                        "party_id": row["party_id"],
                        "party": row["party"],
                        "invoice_count": 0,
                        "outstanding": Decimal("0.00"),
                        "buckets": {},
                    },
                )
                entry["invoice_count"] += 1
                entry["outstanding"] += Decimal(row["outstanding"])
                entry["buckets"][row["age_bucket"]] = entry["buckets"].get(
                    row["age_bucket"], Decimal("0.00")
                ) + Decimal(row["outstanding"])
            rows = [
                {
                    **v,
                    "outstanding": str(v["outstanding"]),
                    "buckets": {k: str(x) for k, x in v["buckets"].items()},
                }
                for v in grouped.values()
            ]
        total = sum((Decimal(r["outstanding"]) for r in rows), Decimal("0.00"))
        result = self._page(request, rows, view=self)
        if isinstance(result.data.get("meta"), dict):
            result.data["meta"]["summary"] = {
                "side": side,
                "as_of_date": as_of.isoformat(),
                "total_outstanding": str(total),
                "age_buckets": bucket_days,
            }
        return result

    def _allocation_history(self, request, hospital_id, side):
        invoice_field = (
            "receivable_invoice" if side == "receivable" else "payable_invoice"
        )
        party_field = "debtor" if side == "receivable" else "supplier"
        rows = (
            SubledgerAllocation.objects.filter(hospital_id=hospital_id, side=side)
            .select_related(
                "voucher", "receivable_invoice__debtor", "payable_invoice__supplier"
            )
            .order_by("-voucher__voucher_date", "-created_at")
        )
        invoice_id = request.query_params.get("invoice_id")
        party_id = request.query_params.get("party_id")
        if invoice_id:
            rows = rows.filter(**{f"{invoice_field}_id": invoice_id})
        if party_id:
            rows = rows.filter(**{f"{invoice_field}__{party_field}_id": party_id})
        from_date, to_date = (
            request.query_params.get("from_date"),
            request.query_params.get("to_date"),
        )
        try:
            if from_date:
                date.fromisoformat(from_date)
                rows = rows.filter(voucher__voucher_date__gte=from_date)
            if to_date:
                date.fromisoformat(to_date)
                rows = rows.filter(voucher__voucher_date__lte=to_date)
        except ValueError as exc:
            raise ValidationError(
                {"date": "Use ISO dates in YYYY-MM-DD format."}
            ) from exc
        data = [
            {
                "id": str(x.id),
                "invoice_id": str(getattr(x, f"{invoice_field}_id")),
                "invoice_number": getattr(x, invoice_field).invoice_number,
                "party_id": str(
                    getattr(getattr(x, invoice_field), f"{party_field}_id")
                ),
                "party": getattr(getattr(x, invoice_field), party_field).name,
                "voucher_id": str(x.voucher_id),
                "voucher_number": x.voucher.voucher_number,
                "voucher_date": x.voucher.voucher_date.isoformat(),
                "amount": str(x.amount),
                "reversed_at": x.reversed_at.isoformat() if x.reversed_at else None,
                "reversal_reason": x.reversal_reason,
            }
            for x in rows
        ]
        return self._page(request, data, view=self)

    def _statement(self, request, hospital_id, side, party_id):
        model = ReceivableInvoice if side == "receivable" else PayableInvoice
        invoice_field = (
            "receivable_invoice" if side == "receivable" else "payable_invoice"
        )
        party_id_field = "debtor_id" if side == "receivable" else "supplier_id"
        try:
            start = (
                date.fromisoformat(request.query_params["from_date"])
                if request.query_params.get("from_date")
                else None
            )
            end = date.fromisoformat(
                request.query_params.get("to_date", date.today().isoformat())
            )
        except ValueError as exc:
            raise ValidationError(
                {"date": "Use ISO dates in YYYY-MM-DD format."}
            ) from exc
        if start and start > end:
            raise ValidationError({"date": "from_date must be on or before to_date."})
        party = (
            DebtorAccount.objects.filter(id=party_id, hospital_id=hospital_id).first()
            if side == "receivable"
            else None
        )
        if side == "payable":
            from apps.procurement.models import Supplier

            party = (
                Supplier.objects.filter(id=party_id, is_active=True)
                .filter(Q(hospital_id=hospital_id) | Q(hospital__isnull=True))
                .first()
            )
        if party is None:
            raise NotFound("Customer or supplier was not found in this hospital.")
        invoices = model.objects.filter(
            hospital_id=hospital_id,
            **{party_id_field: party_id},
            journal_entry__status=JournalEntryStatus.POSTED,
            status__in=[
                SubledgerStatus.POSTED,
                SubledgerStatus.PARTIAL,
                SubledgerStatus.PAID,
            ],
        ).filter(invoice_date__lte=end)
        events = []
        for inv in invoices:
            events.append(
                {
                    "date": inv.invoice_date,
                    "type": "invoice",
                    "reference": inv.invoice_number,
                    "description": inv.description,
                    "debit": inv.amount if side == "receivable" else Decimal("0.00"),
                    "credit": inv.amount if side == "payable" else Decimal("0.00"),
                    "amount": inv.amount,
                }
            )
        allocations = SubledgerAllocation.objects.filter(
            hospital_id=hospital_id,
            side=side,
            **{f"{invoice_field}__{party_id_field}": party_id},
            voucher__status=FinanceVoucherStatus.POSTED,
            voucher__journal_entry__status=JournalEntryStatus.POSTED,
        ).select_related("voucher", invoice_field)
        allocations = allocations.filter(
            Q(voucher__journal_entry__reversal_entry__isnull=True)
            | Q(voucher__journal_entry__reversal_entry__entry_date__gt=end)
        )
        for allocation in allocations:
            voucher_date = allocation.voucher.voucher_date
            amount = allocation.amount
            events.append(
                {
                    "date": voucher_date,
                    "type": "receipt_allocation"
                    if side == "receivable"
                    else "payment_allocation",
                    "reference": allocation.voucher.voucher_number,
                    "description": f"Applied to {getattr(allocation, invoice_field).invoice_number}",
                    "debit": Decimal("0.00") if side == "receivable" else amount,
                    "credit": amount if side == "receivable" else Decimal("0.00"),
                    "amount": amount,
                }
            )
            if allocation.reversed_at:
                events.append(
                    {
                        "date": allocation.reversed_at.date(),
                        "type": "allocation_reversal",
                        "reference": allocation.voucher.voucher_number,
                        "description": allocation.reversal_reason,
                        "debit": amount if side == "receivable" else Decimal("0.00"),
                        "credit": Decimal("0.00") if side == "receivable" else amount,
                        "amount": amount,
                    }
                )
        events.sort(
            key=lambda event: (event["date"], event["reference"], event["type"])
        )
        opening = Decimal("0.00")
        transactions = []
        running = Decimal("0.00")
        for event in events:
            delta = (
                event["debit"] - event["credit"]
                if side == "receivable"
                else event["credit"] - event["debit"]
            )
            if start and event["date"] < start:
                opening += delta
            elif event["date"] <= end:
                running += delta
                transactions.append(
                    {
                        **event,
                        "date": event["date"].isoformat(),
                        "amount": str(event["amount"]),
                        "debit": str(event["debit"]),
                        "credit": str(event["credit"]),
                        "balance": str(opening + running),
                    }
                )
        result = self._page(request, transactions, view=self)
        result.data["meta"]["statement"] = {
            "side": side,
            "party_id": str(party.id),
            "party": party.name,
            "from_date": start.isoformat() if start else None,
            "to_date": end.isoformat(),
            "opening_balance": str(opening),
            "closing_balance": str(opening + running),
        }
        return result

    def _unallocated_vouchers(self, request, hospital_id, side):
        voucher_type = (
            FinanceVoucherType.RECEIPT
            if side == "receivable"
            else FinanceVoucherType.PAYMENT
        )
        vouchers = (
            FinanceVoucher.objects.filter(
                hospital_id=hospital_id,
                status=FinanceVoucherStatus.POSTED,
                voucher_type=voucher_type,
            )
            .select_related("journal_entry")
            .order_by("-voucher_date", "-created_at")
        )
        as_of = request.query_params.get("as_of_date")
        if as_of:
            try:
                date.fromisoformat(as_of)
            except ValueError as exc:
                raise ValidationError({"as_of_date": "Use YYYY-MM-DD."}) from exc
            vouchers = vouchers.filter(voucher_date__lte=as_of)
        rows = []
        for voucher in vouchers:
            if (
                voucher.journal_entry_id
                and JournalEntry.objects.filter(
                    reversal_of_id=voucher.journal_entry_id,
                    entry_date__lte=as_of or date.today(),
                ).exists()
            ):
                continue
            allocations = voucher.subledger_allocations.all()
            if as_of:
                allocations = allocations.filter(
                    voucher__voucher_date__lte=as_of
                ).filter(Q(reversed_at__isnull=True) | Q(reversed_at__date__gt=as_of))
            else:
                allocations = allocations.filter(reversed_at__isnull=True)
            allocated = allocations.aggregate(v=Sum("amount"))["v"] or Decimal("0.00")
            remaining = voucher.amount - allocated
            if remaining > 0:
                rows.append(
                    {
                        "voucher_id": str(voucher.id),
                        "voucher_number": voucher.voucher_number,
                        "voucher_date": voucher.voucher_date.isoformat(),
                        "counterparty": voucher.counterparty,
                        "amount": str(voucher.amount),
                        "allocated": str(allocated),
                        "unallocated": str(remaining),
                    }
                )
        return self._page(request, rows, view=self)

    def _reconciliation(self, request, hospital_id, side):
        component = "ar_invoice" if side == "receivable" else "ap_invoice"
        mapping = (
            FinancePostingMapping.objects.filter(
                hospital_id=hospital_id,
                source_system="FR-FIN",
                component=component,
                is_active=True,
            )
            .select_related(
                "debit_account" if side == "receivable" else "credit_account"
            )
            .first()
        )
        if mapping is None:
            raise ValidationError(
                {
                    "mapping": f"Configure FR-FIN/{component} mapping before reconciliation."
                }
            )
        account = (
            mapping.debit_account if side == "receivable" else mapping.credit_account
        )
        as_of_raw = request.query_params.get("as_of_date", date.today().isoformat())
        try:
            as_of = date.fromisoformat(as_of_raw)
        except ValueError as exc:
            raise ValidationError({"as_of_date": "Use YYYY-MM-DD."}) from exc
        gl = JournalLine.objects.filter(
            entry__hospital_id=hospital_id,
            entry__status=JournalEntryStatus.POSTED,
            entry__entry_date__lte=as_of,
            account_id=account.id,
        ).aggregate(debit=Sum("debit"), credit=Sum("credit"))
        debit, credit = gl["debit"] or Decimal("0.00"), gl["credit"] or Decimal("0.00")
        gl_balance = debit - credit if side == "receivable" else credit - debit
        model = ReceivableInvoice if side == "receivable" else PayableInvoice
        invoice_field = (
            "receivable_invoice" if side == "receivable" else "payable_invoice"
        )
        invoices = model.objects.filter(
            hospital_id=hospital_id,
            journal_entry__status=JournalEntryStatus.POSTED,
            status__in=[
                SubledgerStatus.POSTED,
                SubledgerStatus.PARTIAL,
                SubledgerStatus.PAID,
            ],
            invoice_date__lte=as_of,
        )
        subledger = Decimal("0.00")
        for inv in invoices:
            paid = SubledgerAllocation.objects.filter(
                hospital_id=hospital_id,
                **{invoice_field: inv, "voucher__voucher_date__lte": as_of},
                voucher__status=FinanceVoucherStatus.POSTED,
                voucher__journal_entry__status=JournalEntryStatus.POSTED,
            ).filter(
                Q(voucher__journal_entry__reversal_entry__isnull=True)
                | Q(voucher__journal_entry__reversal_entry__entry_date__gt=as_of)
            ).filter(
                Q(reversed_at__isnull=True) | Q(reversed_at__date__gt=as_of)
            ).aggregate(v=Sum("amount"))["v"] or Decimal("0.00")
            subledger += max(Decimal("0.00"), inv.amount - paid)
        voucher_type = (
            FinanceVoucherType.RECEIPT
            if side == "receivable"
            else FinanceVoucherType.PAYMENT
        )
        unallocated = Decimal("0.00")
        vouchers = FinanceVoucher.objects.filter(
            hospital_id=hospital_id,
            status=FinanceVoucherStatus.POSTED,
            voucher_type=voucher_type,
            voucher_date__lte=as_of,
            **(
                {"credit_account_id": account.id}
                if side == "receivable"
                else {"debit_account_id": account.id}
            ),
        ).select_related("journal_entry")
        for voucher in vouchers:
            if (
                voucher.journal_entry_id
                and JournalEntry.objects.filter(
                    reversal_of_id=voucher.journal_entry_id,
                    entry_date__lte=as_of,
                ).exists()
            ):
                continue
            allocated = SubledgerAllocation.objects.filter(
                hospital_id=hospital_id,
                voucher=voucher,
                side=side,
                voucher__voucher_date__lte=as_of,
                voucher__status=FinanceVoucherStatus.POSTED,
                voucher__journal_entry__status=JournalEntryStatus.POSTED,
            ).filter(
                Q(voucher__journal_entry__reversal_entry__isnull=True)
                | Q(voucher__journal_entry__reversal_entry__entry_date__gt=as_of)
            ).filter(
                Q(reversed_at__isnull=True) | Q(reversed_at__date__gt=as_of)
            ).aggregate(v=Sum("amount"))["v"] or Decimal("0.00")
            unallocated += max(Decimal("0.00"), voucher.amount - allocated)
        subledger -= unallocated
        difference = gl_balance - subledger
        return api_success(
            {
                "side": side,
                "as_of_date": as_of.isoformat(),
                "account_id": str(account.id),
                "account_code": account.code,
                "gl_control_balance": str(gl_balance),
                "subledger_balance": str(subledger),
                "unallocated_control_vouchers": str(unallocated),
                "difference": str(difference),
                "reconciled": difference == 0,
            },
            request=request,
        )

    @staticmethod
    def _invoice_data(obj, side):
        allocations = SubledgerAllocation.objects.filter(
            hospital_id=obj.hospital_id,
            **(
                {"receivable_invoice": obj}
                if side == "receivable"
                else {"payable_invoice": obj}
            ),
            reversed_at__isnull=True,
            voucher__status=FinanceVoucherStatus.POSTED,
            voucher__journal_entry__status=JournalEntryStatus.POSTED,
            voucher__journal_entry__reversal_entry__isnull=True,
        ).aggregate(v=Sum("amount"))["v"] or Decimal("0.00")
        outstanding = max(Decimal("0.00"), obj.amount - allocations)
        current_status = (
            SubledgerStatus.OVERDUE
            if outstanding
            and obj.due_date < date.today()
            and obj.status in (SubledgerStatus.POSTED, SubledgerStatus.PARTIAL)
            else obj.status
        )
        return {
            "id": str(obj.id),
            "party_id": str(obj.debtor_id if side == "receivable" else obj.supplier_id),
            "party": obj.debtor.name if side == "receivable" else obj.supplier.name,
            "invoice_number": obj.invoice_number,
            "invoice_date": obj.invoice_date.isoformat(),
            "due_date": obj.due_date.isoformat(),
            "description": obj.description,
            "amount": str(obj.amount),
            "currency": obj.currency,
            "paid_amount": str(allocations),
            "outstanding": str(outstanding),
            "status": current_status,
            "source_system": obj.source_system,
            "journal_entry": str(obj.journal_entry_id)
            if obj.journal_entry_id
            else None,
        }

    @transaction.atomic
    def post(self, request, resource):
        self._check_route_permission(request, resource)
        from django.utils import timezone

        from apps.procurement.models import Supplier

        from .services import create_journal_entry, post_journal_entry

        hid = self.hospital_id(request)
        data = request.data
        if resource == "ar/accounts":
            if not data.get("code") or not data.get("name"):
                raise ValidationError({"account": "Debtor code and name are required."})
            account, created = DebtorAccount.objects.get_or_create(
                hospital_id=hid,
                code=data["code"],
                defaults={
                    "name": data["name"],
                    "email": data.get("email", ""),
                    "phone": data.get("phone", ""),
                    "created_by_id": request.user.id,
                    "updated_by_id": request.user.id,
                },
            )
            if not created:
                raise ValidationError(
                    {"code": "Debtor code already exists in this hospital."}
                )
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.debtor.created",
                module_code="FR-FIN",
                resource_type="DebtorAccount",
                resource_id=account.id,
                after_snapshot={"code": account.code, "name": account.name},
            )
            return api_success(
                {"id": str(account.id), "code": account.code, "name": account.name},
                request=request,
                status=status.HTTP_201_CREATED,
            )
        if resource == "ar/invoices":
            input_serializer = SubledgerInvoiceInputSerializer(data=data)
            input_serializer.is_valid(raise_exception=True)
            data = input_serializer.validated_data
            debtor = DebtorAccount.objects.filter(
                id=data["party_id"], hospital_id=hid, is_active=True
            ).first()
            if debtor is None:
                raise ValidationError(
                    {"party_id": "Active hospital debtor is required."}
                )
            if ReceivableInvoice.objects.filter(
                hospital_id=hid, invoice_number=data["invoice_number"]
            ).exists():
                raise ValidationError(
                    {
                        "invoice_number": "Invoice number already exists in this hospital."
                    }
                )
            obj = ReceivableInvoice.objects.create(
                hospital_id=hid,
                debtor=debtor,
                invoice_number=data["invoice_number"],
                invoice_date=data["invoice_date"],
                due_date=data["due_date"],
                description=data["description"],
                amount=data["amount"],
                source_system=data.get("source_system", "manual_demo"),
                source_reference=data.get("source_reference", ""),
                status=SubledgerStatus.DRAFT,
                created_by_id=request.user.id,
                updated_by_id=request.user.id,
            )
            for line_number, line in enumerate(data["lines"], start=1):
                line_total = (line["quantity"] * line["unit_price"]).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                SubledgerInvoiceLine.objects.create(
                    receivable_invoice=obj,
                    line_number=line_number,
                    description=line["description"],
                    quantity=line["quantity"],
                    unit_price=line["unit_price"],
                    line_total=line_total,
                    created_by_id=request.user.id,
                    updated_by_id=request.user.id,
                )
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.receivable.created",
                module_code="FR-FIN",
                resource_type="ReceivableInvoice",
                resource_id=obj.id,
                after_snapshot={
                    "invoice_number": obj.invoice_number,
                    "amount": str(obj.amount),
                    "source_system": obj.source_system,
                },
            )
            return api_success(
                self._invoice_data(obj, "receivable"),
                request=request,
                status=status.HTTP_201_CREATED,
            )
        if resource == "ap/invoices":
            input_serializer = SubledgerInvoiceInputSerializer(data=data)
            input_serializer.is_valid(raise_exception=True)
            data = input_serializer.validated_data
            supplier = (
                Supplier.objects.filter(id=data["party_id"], is_active=True)
                .filter(Q(hospital_id=hid) | Q(hospital__isnull=True))
                .first()
            )
            if supplier is None:
                raise ValidationError(
                    {
                        "party_id": "Active Procurement supplier in this hospital is required."
                    }
                )
            if PayableInvoice.objects.filter(
                hospital_id=hid,
                supplier=supplier,
                invoice_number=data["invoice_number"],
            ).exists():
                raise ValidationError(
                    {
                        "invoice_number": "Supplier invoice number already exists for this hospital supplier."
                    }
                )
            obj = PayableInvoice.objects.create(
                hospital_id=hid,
                supplier=supplier,
                invoice_number=data["invoice_number"],
                invoice_date=data["invoice_date"],
                due_date=data["due_date"],
                description=data["description"],
                amount=data["amount"],
                source_system=data.get("source_system", "manual_demo"),
                source_reference=data.get("source_reference", ""),
                status=SubledgerStatus.DRAFT,
                created_by_id=request.user.id,
                updated_by_id=request.user.id,
            )
            for line_number, line in enumerate(data["lines"], start=1):
                line_total = (line["quantity"] * line["unit_price"]).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                SubledgerInvoiceLine.objects.create(
                    payable_invoice=obj,
                    line_number=line_number,
                    description=line["description"],
                    quantity=line["quantity"],
                    unit_price=line["unit_price"],
                    line_total=line_total,
                    created_by_id=request.user.id,
                    updated_by_id=request.user.id,
                )
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.payable.draft_created",
                module_code="FR-FIN",
                resource_type="PayableInvoice",
                resource_id=obj.id,
                after_snapshot={
                    "invoice_number": obj.invoice_number,
                    "amount": str(obj.amount),
                    "source_system": obj.source_system,
                },
            )
            return api_success(
                self._invoice_data(obj, "payable"),
                request=request,
                status=status.HTTP_201_CREATED,
            )
        if resource in (
            "ar/approve",
            "ar/post",
            "ap/submit",
            "ap/approve",
            "ap/reject",
            "ap/post",
        ):
            side = "receivable" if resource.startswith("ar/") else "payable"
            model = ReceivableInvoice if side == "receivable" else PayableInvoice
            obj = (
                model.objects.select_for_update()
                .filter(id=data.get("invoice_id"), hospital_id=hid)
                .first()
            )
            if obj is None:
                raise NotFound("Invoice not found in this hospital.")
            if resource == "ap/submit":
                if obj.status != SubledgerStatus.DRAFT:
                    raise ValidationError(
                        {"status": "Only draft supplier invoices can be submitted."}
                    )
                obj.status = SubledgerStatus.SUBMITTED
                obj.save(update_fields=["status", "updated_at"])
                record_audit_event(
                    request=request,
                    actor_user=request.user,
                    action="finance.payable.submitted",
                    module_code="FR-FIN",
                    resource_type="PayableInvoice",
                    resource_id=obj.id,
                    after_snapshot={"status": obj.status},
                )
                return api_success(self._invoice_data(obj, side), request=request)
            if resource == "ap/reject":
                if obj.created_by_id == request.user.id:
                    raise ValidationError(
                        {
                            "invoice_id": "The invoice creator cannot reject their own invoice."
                        }
                    )
                if not data.get("reason", "").strip():
                    raise ValidationError({"reason": "Rejection reason is required."})
                obj.status, obj.rejection_reason = (
                    SubledgerStatus.REJECTED,
                    data["reason"][:500],
                )
                obj.save(update_fields=["status", "rejection_reason", "updated_at"])
                record_audit_event(
                    request=request,
                    actor_user=request.user,
                    action="finance.payable.rejected",
                    module_code="FR-FIN",
                    resource_type="PayableInvoice",
                    resource_id=obj.id,
                    after_snapshot={
                        "status": obj.status,
                        "reason": obj.rejection_reason,
                    },
                    reason=obj.rejection_reason,
                )
                return api_success(self._invoice_data(obj, side), request=request)
            if resource == "ap/approve":
                if obj.created_by_id == request.user.id:
                    raise ValidationError(
                        {
                            "invoice_id": "The invoice creator cannot approve their own invoice."
                        }
                    )
                if obj.status != SubledgerStatus.SUBMITTED:
                    raise ValidationError(
                        {"status": "Only submitted supplier invoices can be approved."}
                    )
                approval_reason = data.get("reason", "").strip()
                if not approval_reason:
                    raise ValidationError({"reason": "Approval reason is required."})
                obj.status = SubledgerStatus.APPROVED
                obj.save(update_fields=["status", "updated_at"])
                record_audit_event(
                    request=request,
                    actor_user=request.user,
                    action="finance.payable.approved",
                    module_code="FR-FIN",
                    resource_type="PayableInvoice",
                    resource_id=obj.id,
                    after_snapshot={"status": obj.status},
                    reason=approval_reason[:500],
                )
                return api_success(self._invoice_data(obj, side), request=request)
            if resource == "ar/approve":
                if obj.created_by_id == request.user.id:
                    raise ValidationError(
                        {
                            "invoice_id": "The invoice creator cannot approve their own invoice."
                        }
                    )
                if obj.status != SubledgerStatus.DRAFT:
                    raise ValidationError(
                        {"status": "Only draft receivables can be approved."}
                    )
                approval_reason = data.get("reason", "").strip()
                if not approval_reason:
                    raise ValidationError({"reason": "Approval reason is required."})
                obj.status = SubledgerStatus.APPROVED
                obj.save(update_fields=["status", "updated_at"])
                record_audit_event(
                    request=request,
                    actor_user=request.user,
                    action="finance.receivable.approved",
                    module_code="FR-FIN",
                    resource_type="ReceivableInvoice",
                    resource_id=obj.id,
                    after_snapshot={"status": obj.status},
                    reason=approval_reason[:500],
                )
                return api_success(self._invoice_data(obj, side), request=request)
            if obj.journal_entry_id:
                return api_success(self._invoice_data(obj, side), request=request)
            expected = SubledgerStatus.APPROVED
            if obj.status != expected:
                raise ValidationError(
                    {"status": "Invoice must be approved before posting."}
                )
            if obj.created_by_id == request.user.id:
                raise ValidationError(
                    {"invoice_id": "The invoice creator cannot post their own invoice."}
                )
            component = "ar_invoice" if side == "receivable" else "ap_invoice"
            mapping = (
                FinancePostingMapping.objects.select_related(
                    "debit_account", "credit_account"
                )
                .filter(
                    hospital_id=hid,
                    source_system="FR-FIN",
                    component=component,
                    is_active=True,
                )
                .first()
            )
            if mapping is None:
                raise ValidationError(
                    {
                        "mapping": f"Configure FR-FIN/{component} posting mapping before posting."
                    }
                )
            if (
                mapping.debit_account.hospital_id != hid
                or mapping.credit_account.hospital_id != hid
                or not mapping.debit_account.is_active
                or not mapping.credit_account.is_active
            ):
                raise ValidationError(
                    {
                        "mapping": "Mapping accounts must be active and belong to this hospital."
                    }
                )
            if side == "receivable" and (
                mapping.debit_account.account_type != "asset"
                or mapping.credit_account.account_type != "revenue"
            ):
                raise ValidationError(
                    {"mapping": "AR mapping must debit an asset and credit revenue."}
                )
            if side == "payable" and (
                mapping.debit_account.account_type not in ("expense", "asset")
                or mapping.credit_account.account_type != "liability"
            ):
                raise ValidationError(
                    {
                        "mapping": "AP mapping must debit expense/asset and credit liability."
                    }
                )
            period = FinancialPeriod.objects.filter(
                hospital_id=hid,
                status="open",
                starts_on__lte=obj.invoice_date,
                ends_on__gte=obj.invoice_date,
            ).first()
            if period is None:
                raise ValidationError(
                    {
                        "period": "An open Finance period covering the invoice date is required."
                    }
                )
            entry = create_journal_entry(
                hospital_id=hid,
                actor=request.user,
                request=request,
                data={
                    "entry_number": f"{component}-{obj.id.hex[:18]}",
                    "period_id": period.id,
                    "entry_date": obj.invoice_date,
                    "description": f"{component} {obj.invoice_number}",
                    "source_system": "FR-FIN-SUBLEDGER",
                    "source_reference": str(obj.id),
                    "lines": [
                        {
                            "account_id": mapping.debit_account_id,
                            "debit": obj.amount,
                            "credit": "0.00",
                        },
                        {
                            "account_id": mapping.credit_account_id,
                            "debit": "0.00",
                            "credit": obj.amount,
                        },
                    ],
                },
            )
            obj.journal_entry = post_journal_entry(
                hospital_id=hid, entry_id=entry.id, actor=request.user, request=request
            )
            obj.status = SubledgerStatus.POSTED
            obj.save(update_fields=["journal_entry", "status", "updated_at"])
            record_audit_event(
                request=request,
                actor_user=request.user,
                action=f"finance.{side}.posted",
                module_code="FR-FIN",
                resource_type="ReceivableInvoice"
                if side == "receivable"
                else "PayableInvoice",
                resource_id=obj.id,
                after_snapshot={
                    "status": obj.status,
                    "journal_entry_id": str(obj.journal_entry_id),
                },
            )
            return api_success(self._invoice_data(obj, side), request=request)
        if resource in ("ar/cancel", "ap/cancel"):
            side = "receivable" if resource.startswith("ar/") else "payable"
            model = ReceivableInvoice if side == "receivable" else PayableInvoice
            invoice = (
                model.objects.select_for_update()
                .filter(id=data.get("invoice_id"), hospital_id=hid)
                .first()
            )
            if invoice is None:
                raise NotFound("Invoice not found in this hospital.")
            reason = data.get("reason", "").strip()
            if not reason:
                raise ValidationError({"reason": "Cancellation reason is required."})
            if invoice.journal_entry_id or invoice.status in (
                SubledgerStatus.POSTED,
                SubledgerStatus.PARTIAL,
                SubledgerStatus.PAID,
            ):
                raise ValidationError(
                    {
                        "status": "Posted invoices require an accounting reversal workflow and cannot be cancelled here."
                    }
                )
            if invoice.status != SubledgerStatus.CANCELLED:
                before_status = invoice.status
                invoice.status = SubledgerStatus.CANCELLED
                invoice.save(update_fields=["status", "updated_at"])
                record_audit_event(
                    request=request,
                    actor_user=request.user,
                    action=f"finance.{side}.cancelled",
                    module_code="FR-FIN",
                    resource_type="ReceivableInvoice"
                    if side == "receivable"
                    else "PayableInvoice",
                    resource_id=invoice.id,
                    reason=reason[:500],
                    before_snapshot={"status": before_status},
                    after_snapshot={"status": invoice.status},
                )
            return api_success(self._invoice_data(invoice, side), request=request)
        if resource in ("ar/allocate", "ap/allocate"):
            try:
                idempotency_key = UUID(str(data.get("idempotency_key", "")))
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValidationError(
                    {"idempotency_key": "A valid UUID idempotency_key is required."}
                ) from exc
            side = "receivable" if resource.startswith("ar/") else "payable"
            invoice_model, invoice_field = (
                (ReceivableInvoice, "receivable_invoice")
                if side == "receivable"
                else (PayableInvoice, "payable_invoice")
            )
            voucher_type = (
                FinanceVoucherType.RECEIPT
                if side == "receivable"
                else FinanceVoucherType.PAYMENT
            )
            with transaction.atomic():
                voucher = (
                    FinanceVoucher.objects.select_for_update()
                    .filter(
                        id=data.get("voucher_id"),
                        hospital_id=hid,
                        status=FinanceVoucherStatus.POSTED,
                        voucher_type=voucher_type,
                    )
                    .first()
                )
                if (
                    voucher
                    and voucher.journal_entry_id
                    and JournalEntry.objects.filter(
                        reversal_of_id=voucher.journal_entry_id
                    ).exists()
                ):
                    voucher = None
                invoice = (
                    invoice_model.objects.select_for_update()
                    .filter(
                        id=data.get("invoice_id"),
                        hospital_id=hid,
                        status__in=[SubledgerStatus.POSTED, SubledgerStatus.PARTIAL],
                    )
                    .first()
                )
                if voucher is None or invoice is None:
                    raise ValidationError(
                        "A posted matching voucher and posted invoice in this hospital are required."
                    )
                control_mapping = FinancePostingMapping.objects.filter(
                    hospital_id=hid,
                    source_system="FR-FIN",
                    component="ar_invoice" if side == "receivable" else "ap_invoice",
                    is_active=True,
                ).first()
                if control_mapping is None:
                    raise ValidationError(
                        {
                            "mapping": "Configure the active subledger control-account mapping before allocating."
                        }
                    )
                control_account_id = (
                    control_mapping.debit_account_id
                    if side == "receivable"
                    else control_mapping.credit_account_id
                )
                voucher_control_account_id = (
                    voucher.credit_account_id
                    if side == "receivable"
                    else voucher.debit_account_id
                )
                if voucher_control_account_id != control_account_id:
                    raise ValidationError(
                        {
                            "voucher_id": "The posted voucher must use this subledger's mapped control account."
                        }
                    )
                amount = Decimal(str(data.get("amount", "0")))
                repeated = (
                    SubledgerAllocation.objects.select_for_update()
                    .filter(hospital_id=hid, idempotency_key=idempotency_key)
                    .first()
                )
                if repeated:
                    if (
                        repeated.voucher_id != voucher.id
                        or getattr(repeated, invoice_field + "_id") != invoice.id
                        or repeated.side != side
                        or repeated.amount != amount
                    ):
                        raise ValidationError(
                            {
                                "idempotency_key": "This key was already used for a different allocation."
                            }
                        )
                    used_now = SubledgerAllocation.objects.filter(
                        hospital_id=hid, voucher=voucher, reversed_at__isnull=True
                    ).aggregate(v=Sum("amount"))["v"] or Decimal("0.00")
                    paid_now = SubledgerAllocation.objects.filter(
                        hospital_id=hid,
                        **{invoice_field: invoice, "reversed_at__isnull": True},
                    ).aggregate(v=Sum("amount"))["v"] or Decimal("0.00")
                    return api_success(
                        {
                            "id": str(repeated.id),
                            "amount": str(repeated.amount),
                            "invoice_id": str(invoice.id),
                            "outstanding": str(
                                max(Decimal("0.00"), invoice.amount - paid_now)
                            ),
                            "unallocated_voucher_amount": str(
                                voucher.amount - used_now
                            ),
                            "replayed": True,
                        },
                        request=request,
                    )
                used = SubledgerAllocation.objects.filter(
                    hospital_id=hid, voucher=voucher, reversed_at__isnull=True
                ).aggregate(v=Sum("amount"))["v"] or Decimal("0.00")
                paid = SubledgerAllocation.objects.filter(
                    hospital_id=hid,
                    **{invoice_field: invoice},
                    reversed_at__isnull=True,
                ).aggregate(v=Sum("amount"))["v"] or Decimal("0.00")
                if (
                    amount <= 0
                    or amount + used > voucher.amount
                    or amount + paid > invoice.amount
                ):
                    raise ValidationError(
                        {
                            "amount": "Allocation must be positive and within both voucher and invoice balances."
                        }
                    )
                previous = (
                    SubledgerAllocation.objects.filter(
                        hospital_id=hid, voucher=voucher, reversed_at__isnull=True
                    )
                    .select_related(
                        "receivable_invoice__debtor", "payable_invoice__supplier"
                    )
                    .first()
                )
                if previous:
                    previous_party = (
                        previous.receivable_invoice.debtor_id
                        if side == "receivable" and previous.receivable_invoice_id
                        else previous.payable_invoice.supplier_id
                        if side == "payable" and previous.payable_invoice_id
                        else None
                    )
                    requested_party = (
                        invoice.debtor_id
                        if side == "receivable"
                        else invoice.supplier_id
                    )
                    if previous.side != side or previous_party != requested_party:
                        raise ValidationError(
                            {
                                "voucher_id": "A voucher can only be allocated to one debtor or supplier."
                            }
                        )
                alloc = SubledgerAllocation.objects.create(
                    hospital_id=hid,
                    side=side,
                    voucher=voucher,
                    **{invoice_field: invoice},
                    amount=amount,
                    idempotency_key=idempotency_key,
                    created_by_id=request.user.id,
                    updated_by_id=request.user.id,
                )
                record_audit_event(
                    request=request,
                    actor_user=request.user,
                    action=f"finance.{side}.allocation_created",
                    module_code="FR-FIN",
                    resource_type="SubledgerAllocation",
                    resource_id=alloc.id,
                    after_snapshot={
                        "voucher_id": str(voucher.id),
                        "invoice_id": str(invoice.id),
                        "amount": str(amount),
                    },
                )
                paid += amount
                invoice.status = (
                    SubledgerStatus.PAID
                    if paid == invoice.amount
                    else SubledgerStatus.PARTIAL
                )
                invoice.save(update_fields=["status", "updated_at"])
                return api_success(
                    {
                        "id": str(alloc.id),
                        "amount": str(amount),
                        "invoice_id": str(invoice.id),
                        "outstanding": str(invoice.amount - paid),
                        "unallocated_voucher_amount": str(
                            voucher.amount - used - amount
                        ),
                    },
                    request=request,
                    status=status.HTTP_201_CREATED,
                )
        if resource == "allocations/reverse":
            candidate = SubledgerAllocation.objects.filter(
                id=data.get("allocation_id"), hospital_id=hid, reversed_at__isnull=True
            ).first()
            if candidate is None:
                raise NotFound("Active allocation was not found.")
            # Keep the same voucher -> invoice -> allocation lock order as allocation
            # creation so reversal cannot race a concurrent allocation.
            voucher = (
                FinanceVoucher.objects.select_for_update()
                .filter(id=candidate.voucher_id, hospital_id=hid)
                .first()
            )
            invoice_model = (
                ReceivableInvoice if candidate.side == "receivable" else PayableInvoice
            )
            invoice_id = candidate.receivable_invoice_id or candidate.payable_invoice_id
            invoice = (
                invoice_model.objects.select_for_update()
                .filter(id=invoice_id, hospital_id=hid)
                .first()
            )
            allocation = (
                SubledgerAllocation.objects.select_for_update()
                .filter(id=candidate.id, hospital_id=hid, reversed_at__isnull=True)
                .first()
            )
            if allocation is None or voucher is None or invoice is None:
                raise NotFound("Active allocation was not found.")
            reason = data.get("reason", "").strip()
            if not reason:
                raise ValidationError({"reason": "Reversal reason is required."})
            (
                allocation.reversed_at,
                allocation.reversal_reason,
                allocation.updated_by_id,
            ) = timezone.now(), reason[:500], request.user.id
            allocation.save(
                update_fields=[
                    "reversed_at",
                    "reversal_reason",
                    "updated_by_id",
                    "updated_at",
                ]
            )
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.subledger.allocation_reversed",
                module_code="FR-FIN",
                resource_type="SubledgerAllocation",
                resource_id=allocation.id,
                reason=allocation.reversal_reason,
                after_snapshot={"reason": allocation.reversal_reason},
            )
            if allocation.receivable_invoice_id:
                remaining = SubledgerAllocation.objects.filter(
                    hospital_id=hid,
                    receivable_invoice=invoice,
                    reversed_at__isnull=True,
                ).aggregate(v=Sum("amount"))["v"] or Decimal("0.00")
                invoice.status = (
                    SubledgerStatus.PAID
                    if remaining == invoice.amount
                    else SubledgerStatus.PARTIAL
                    if remaining
                    else SubledgerStatus.POSTED
                )
                invoice.save(update_fields=["status", "updated_at"])
            if allocation.payable_invoice_id:
                remaining = SubledgerAllocation.objects.filter(
                    hospital_id=hid, payable_invoice=invoice, reversed_at__isnull=True
                ).aggregate(v=Sum("amount"))["v"] or Decimal("0.00")
                invoice.status = (
                    SubledgerStatus.PAID
                    if remaining == invoice.amount
                    else SubledgerStatus.PARTIAL
                    if remaining
                    else SubledgerStatus.POSTED
                )
                invoice.save(update_fields=["status", "updated_at"])
            return api_success(
                {"id": str(allocation.id), "reversed": True}, request=request
            )
        raise NotFound("Finance subledger resource was not found.")


class FinancialPeriodCloseView(FinanceScopedView):
    audit_resource_type = "FinancialPeriod"
    permission_map = {"POST": [("FR-FIN", "period", PermissionAction.CONFIGURE)]}

    @extend_schema(request=None, responses={200: FinancialPeriodSerializer})
    def post(self, request, period_id):
        period = close_financial_period(
            hospital_id=self.hospital_id(request),
            period_id=period_id,
            actor=request.user,
            request=request,
        )
        return api_success(FinancialPeriodSerializer(period).data, request=request)
