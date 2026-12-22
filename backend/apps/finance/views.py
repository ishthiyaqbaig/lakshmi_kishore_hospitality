import csv
from datetime import date
from decimal import Decimal
from io import StringIO
from uuid import UUID

from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, DecimalField, F, Q, Sum, Value, When, Window
from django.db.models.functions import Coalesce, TruncMonth
from django.http import FileResponse, HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.administration.models import Department, HospitalProfile
from apps.audit.models import AuditEvent
from apps.billing.access import request_hospital_id
from apps.common.audit import record_audit_event
from apps.common.idempotency import execute_idempotent_operation
from apps.common.pagination import NextCarePageNumberPagination
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .attachment_services import upload_expense_evidence, upload_journal_attachment
from .models import (
    FinanceAccount,
    FinanceAttachmentStatus,
    FinanceBankAccount,
    FinanceBankStatementImport,
    FinanceBankStatementLine,
    FinanceContraVoucher,
    FinanceContraVoucherStatus,
    FinanceCostCentre,
    FinanceExpenseCategory,
    FinanceExpenseDraft,
    FinanceExpenseDraftStatus,
    FinanceExpenseEvidence,
    FinanceJournalAttachment,
    FinancePaymentVoucher,
    FinancePaymentVoucherStatus,
    FinancePettyCashFund,
    FinancePostingMapping,
    FinanceReceiptVoucher,
    FinanceReceiptVoucherStatus,
    FinancialPeriod,
    FiscalYear,
    JournalEntry,
    JournalEntryStatus,
    JournalLine,
)
from .serializers import (
    FinanceAccountPatchSerializer,
    FinanceAccountSerializer,
    FinanceBankAccountSerializer,
    FinanceBankStatementLineSerializer,
    FinanceBankStatementMatchSerializer,
    FinanceBankStatementReconcileSerializer,
    FinanceContraVoucherSerializer,
    FinanceCostCentreSerializer,
    FinanceExpenseCategorySerializer,
    FinanceExpenseDraftSerializer,
    FinanceExpenseEvidenceSerializer,
    FinanceExpenseEvidenceUploadSerializer,
    FinanceJournalAttachmentSerializer,
    FinanceJournalAttachmentUploadSerializer,
    FinancePaymentVoucherSerializer,
    FinancePettyCashFundSerializer,
    FinancePostingMappingSerializer,
    FinanceReceiptVoucherSerializer,
    FinancialPeriodPatchSerializer,
    FinancialPeriodSerializer,
    FiscalYearSerializer,
    JournalEntryCreateSerializer,
    JournalEntrySerializer,
    JournalEntryUpdateSerializer,
    JournalRejectionSerializer,
    JournalReversalSerializer,
)
from .services import (
    approve_journal_entry,
    close_financial_period,
    close_fiscal_year,
    create_contra_voucher_draft,
    create_expense_draft,
    create_fiscal_year,
    create_journal_entry,
    create_payment_voucher_draft,
    create_receipt_voucher_draft,
    import_bank_statement,
    match_bank_statement_line,
    post_journal_entry,
    post_payroll_accounting_batch,
    reconcile_bank_statement_line,
    reject_journal_entry,
    reverse_journal_entry,
    submit_journal_entry,
    update_contra_voucher_draft,
    update_draft_journal_entry,
    update_expense_draft,
    update_payment_voucher_draft,
    update_receipt_voucher_draft,
)


class FinanceScopedView(APIView):
    permission_classes = [IsAuthenticated, PortalPermission]
    allowed_workspaces = ["finance"]
    audit_module_code = "FR-FIN"

    def hospital_id(self, request):
        return request_hospital_id(request)


def _get_date_filters(request):
    values = []
    for key in ("from", "to"):
        raw = request.query_params.get(key)
        if not raw:
            values.append(None)
            continue
        try:
            values.append(date.fromisoformat(raw))
        except ValueError as exc:
            raise ValidationError(
                {key: "Use an ISO date in YYYY-MM-DD format."}
            ) from exc
    start_date, end_date = values
    if start_date and end_date and start_date > end_date:
        raise ValidationError({"to": "End date must be on or after start date."})
    return start_date, end_date


def _signed_movement_expression():
    return Case(
        When(account__normal_balance="debit", then=F("debit") - F("credit")),
        When(account__normal_balance="credit", then=F("credit") - F("debit")),
        When(
            account__account_type__in=["asset", "expense"],
            then=F("debit") - F("credit"),
        ),
        default=F("credit") - F("debit"),
        output_field=DecimalField(max_digits=18, decimal_places=2),
    )


def _posted_lines_for_request(request, hospital_id):
    qs = JournalLine.objects.filter(
        entry__hospital_id=hospital_id, entry__status=JournalEntryStatus.POSTED
    )
    period_id = request.query_params.get("period_id")
    period = None
    if period_id:
        period = FinancialPeriod.objects.filter(
            id=period_id, hospital_id=hospital_id
        ).first()
        if period is None:
            raise NotFound("Financial period was not found.")
        qs = qs.filter(entry__period_id=period_id)
    fiscal_year_id = request.query_params.get("fiscal_year_id")
    if fiscal_year_id:
        fiscal_year = FiscalYear.objects.filter(
            id=fiscal_year_id, hospital_id=hospital_id
        ).first()
        if fiscal_year is None:
            raise NotFound("Fiscal year was not found.")
        if period and period.fiscal_year_id != fiscal_year.id:
            raise ValidationError(
                {
                    "fiscal_year_id": "Selected period does not belong to the selected fiscal year."
                }
            )
        qs = qs.filter(entry__period__fiscal_year_id=fiscal_year_id)
    start_date, end_date = _get_date_filters(request)
    if start_date:
        qs = qs.filter(entry__entry_date__gte=start_date)
    if end_date:
        qs = qs.filter(entry__entry_date__lte=end_date)
    return qs


def _finance_audit_queryset(hospital_id):
    scopes = {
        "FinanceAccount": FinanceAccount.objects.filter(hospital_id=hospital_id).values(
            "id"
        ),
        "FiscalYear": FiscalYear.objects.filter(hospital_id=hospital_id).values("id"),
        "FinancialPeriod": FinancialPeriod.objects.filter(
            hospital_id=hospital_id
        ).values("id"),
        "JournalEntry": JournalEntry.objects.filter(hospital_id=hospital_id).values(
            "id"
        ),
        "FinanceJournalAttachment": FinanceJournalAttachment.objects.filter(
            entry__hospital_id=hospital_id
        ).values("id"),
        "FinancePostingMapping": FinancePostingMapping.objects.filter(
            hospital_id=hospital_id
        ).values("id"),
        "FinanceCostCentre": FinanceCostCentre.objects.filter(
            hospital_id=hospital_id
        ).values("id"),
        "FinanceReceiptVoucher": FinanceReceiptVoucher.objects.filter(
            hospital_id=hospital_id
        ).values("id"),
        "FinancePaymentVoucher": FinancePaymentVoucher.objects.filter(
            hospital_id=hospital_id
        ).values("id"),
        "FinanceContraVoucher": FinanceContraVoucher.objects.filter(
            hospital_id=hospital_id
        ).values("id"),
        "FinanceExpenseDraft": FinanceExpenseDraft.objects.filter(
            hospital_id=hospital_id
        ).values("id"),
        "FinanceBankAccount": FinanceBankAccount.objects.filter(
            hospital_id=hospital_id
        ).values("id"),
        "FinanceBankStatementImport": FinanceBankStatementImport.objects.filter(
            hospital_id=hospital_id
        ).values("id"),
        "FinanceBankStatementLine": FinanceBankStatementLine.objects.filter(
            hospital_id=hospital_id
        ).values("id"),
    }
    scope_filter = Q(pk__in=[])
    for resource_type, resource_ids in scopes.items():
        scope_filter |= Q(resource_type=resource_type, resource_id__in=resource_ids)
    return (
        AuditEvent.objects.filter(module_code="FR-FIN")
        .filter(scope_filter)
        .select_related("actor_user")
    )


class FinanceDashboardView(FinanceScopedView):
    required_permissions = [("FR-FIN", "report", PermissionAction.VIEW)]

    @extend_schema(responses={200: dict})
    def get(self, request):
        hospital_id = self.hospital_id(request)
        lines = _posted_lines_for_request(request, hospital_id)
        selected_period = None
        selected_year = None
        period_id = request.query_params.get("period_id")
        fiscal_year_id = request.query_params.get("fiscal_year_id")
        if period_id:
            selected_period = FinancialPeriod.objects.filter(
                id=period_id, hospital_id=hospital_id
            ).first()
            if selected_period is None:
                raise NotFound("Financial period was not found.")
        if fiscal_year_id:
            selected_year = FiscalYear.objects.filter(
                id=fiscal_year_id, hospital_id=hospital_id
            ).first()
            if selected_year is None:
                raise NotFound("Fiscal year was not found.")
            if selected_period and selected_period.fiscal_year_id != selected_year.id:
                raise ValidationError(
                    {
                        "fiscal_year_id": "Selected period does not belong to the selected fiscal year."
                    }
                )
        totals = lines.values("account__account_type").annotate(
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
        income = sum(
            (
                row["credit"] - row["debit"]
                for row in totals
                if row["account__account_type"] == "revenue"
            ),
            Decimal("0.00"),
        )
        expenses = sum(
            (
                row["debit"] - row["credit"]
                for row in totals
                if row["account__account_type"] == "expense"
            ),
            Decimal("0.00"),
        )
        trend_rows = (
            lines.filter(account__account_type__in=["revenue", "expense"])
            .annotate(month=TruncMonth("entry__entry_date"))
            .values("month", "account__account_type")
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
            .order_by("month", "account__account_type")
        )
        trend_by_month = {}
        for row in trend_rows:
            month = row["month"].strftime("%Y-%m")
            summary = trend_by_month.setdefault(
                month,
                {
                    "month": month,
                    "income": Decimal("0.00"),
                    "expenses": Decimal("0.00"),
                },
            )
            if row["account__account_type"] == "revenue":
                summary["income"] += row["credit"] - row["debit"]
            else:
                summary["expenses"] += row["debit"] - row["credit"]
        revenue_expense_trends = [
            {
                "month": row["month"],
                "income": f"{row['income']:.2f}",
                "expenses": f"{row['expenses']:.2f}",
            }
            for row in trend_by_month.values()
        ]
        today = timezone.localdate()
        current_periods = FinancialPeriod.objects.filter(
            hospital_id=hospital_id,
            status="open",
            starts_on__lte=today,
            ends_on__gte=today,
        )
        current_period_count = current_periods.count()
        current_period = current_periods.first() if current_period_count == 1 else None
        current_year = FiscalYear.objects.filter(
            hospital_id=hospital_id,
            status="open",
            starts_on__lte=today,
            ends_on__gte=today,
        ).first()
        journals = JournalEntry.objects.filter(hospital_id=hospital_id)
        if period_id:
            journals = journals.filter(period_id=period_id)
        if fiscal_year_id:
            journals = journals.filter(period__fiscal_year_id=fiscal_year_id)
        start_date, end_date = _get_date_filters(request)
        if start_date:
            journals = journals.filter(entry_date__gte=start_date)
        if end_date:
            journals = journals.filter(entry_date__lte=end_date)
        recent = journals.filter(status=JournalEntryStatus.POSTED).order_by(
            "-posted_at", "-id"
        )[:10]
        statement_lines = FinanceBankStatementLine.objects.filter(
            hospital_id=hospital_id
        )
        if start_date:
            statement_lines = statement_lines.filter(transaction_date__gte=start_date)
        if end_date:
            statement_lines = statement_lines.filter(transaction_date__lte=end_date)
        if selected_period:
            statement_lines = statement_lines.filter(
                transaction_date__gte=selected_period.starts_on,
                transaction_date__lte=selected_period.ends_on,
            )
        if selected_year:
            statement_lines = statement_lines.filter(
                transaction_date__gte=selected_year.starts_on,
                transaction_date__lte=selected_year.ends_on,
            )
        bank_status = {
            row["status"]: row["count"]
            for row in statement_lines.values("status").annotate(count=Count("id"))
        }
        period_totals = lines.values(
            "entry__period_id",
            "entry__period__name",
            "entry__period__starts_on",
            "entry__period__ends_on",
            "account__account_type",
        ).annotate(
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
        period_summaries = {}
        for row in period_totals:
            key = row["entry__period_id"]
            summary = period_summaries.setdefault(
                key,
                {
                    "period_id": str(key),
                    "period_name": row["entry__period__name"],
                    "starts_on": row["entry__period__starts_on"].isoformat(),
                    "ends_on": row["entry__period__ends_on"].isoformat(),
                    "income": Decimal("0.00"),
                    "expenses": Decimal("0.00"),
                },
            )
            if row["account__account_type"] == "revenue":
                summary["income"] += row["credit"] - row["debit"]
            elif row["account__account_type"] == "expense":
                summary["expenses"] += row["debit"] - row["credit"]
        for summary in period_summaries.values():
            summary["net_operating_balance"] = (
                f"{summary['income'] - summary['expenses']:.2f}"
            )
            summary["income"] = f"{summary['income']:.2f}"
            summary["expenses"] = f"{summary['expenses']:.2f}"
        cost_rows = (
            lines.filter(cost_centre__isnull=False)
            .values(
                "cost_centre_id",
                "cost_centre__code",
                "cost_centre__name",
                "account__account_type",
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
        )
        cost_summaries = {}
        for row in cost_rows:
            summary = cost_summaries.setdefault(
                row["cost_centre_id"],
                {
                    "cost_centre_id": str(row["cost_centre_id"]),
                    "code": row["cost_centre__code"],
                    "name": row["cost_centre__name"],
                    "income": Decimal("0.00"),
                    "expenses": Decimal("0.00"),
                },
            )
            if row["account__account_type"] == "revenue":
                summary["income"] += row["credit"] - row["debit"]
            elif row["account__account_type"] == "expense":
                summary["expenses"] += row["debit"] - row["credit"]
        for summary in cost_summaries.values():
            summary["net_operating_balance"] = (
                f"{summary['income'] - summary['expenses']:.2f}"
            )
            summary["income"] = f"{summary['income']:.2f}"
            summary["expenses"] = f"{summary['expenses']:.2f}"
        audit_events = _finance_audit_queryset(hospital_id)
        if start_date:
            audit_events = audit_events.filter(event_time__date__gte=start_date)
        if end_date:
            audit_events = audit_events.filter(event_time__date__lte=end_date)
        recent_audit = audit_events.order_by("-event_time", "-id")[:10]
        debit_credit = lines.aggregate(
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
        has_activity = debit_credit["debit"] != 0 or debit_credit["credit"] != 0
        trial_status = (
            "balanced"
            if debit_credit["debit"] == debit_credit["credit"] and has_activity
            else "no_posted_activity"
            if not has_activity
            else "out_of_balance"
        )
        unavailable_metrics = [
            "cash_balance",
            "bank_balance",
            "accounts_receivable",
            "accounts_payable",
            "supplier_invoice_summary",
            "outstanding_invoices",
        ]
        unavailable_reasons = {
            "cash_balance": "Cash account classification and configured opening balances are not available.",
            "bank_balance": "Configured bank-ledger opening balances are not available.",
            "accounts_receivable": "No approved authoritative receivables subledger/source contract is configured.",
            "accounts_payable": "No approved authoritative payables subledger/source contract is configured.",
            "supplier_invoice_summary": "No approved supplier-invoice accounting source is configured.",
            "outstanding_invoices": "No approved invoice/payment allocation source is configured.",
        }
        recent_audit_activity = [
            {
                "id": str(row.id),
                "event_time": row.event_time,
                "action": row.action,
                "resource_type": row.resource_type,
                "actor": row.actor_user.username if row.actor_user_id else None,
                "outcome": row.outcome,
            }
            for row in recent_audit
        ]
        return api_success(
            {
                "income": f"{income:.2f}",
                "expenses": f"{expenses:.2f}",
                "net_operating_balance": f"{income - expenses:.2f}",
                "revenue_expense_trends": revenue_expense_trends,
                "cash_balance": None,
                "bank_balance": None,
                "cash_and_bank_balances": None,
                "accounts_receivable": None,
                "accounts_payable": None,
                "supplier_invoice_summary": None,
                "outstanding_invoices": None,
                "unavailable_metrics": unavailable_metrics,
                "metric_availability": {
                    name: {"available": False, "reason": unavailable_reasons[name]}
                    for name in unavailable_metrics
                },
                "pending_journal_approvals": journals.filter(
                    status=JournalEntryStatus.SUBMITTED
                ).count(),
                "posted_journal_count": journals.filter(
                    status=JournalEntryStatus.POSTED
                ).count(),
                "draft_journal_count": journals.filter(
                    status=JournalEntryStatus.DRAFT
                ).count(),
                "current_period": FinancialPeriodSerializer(current_period).data
                if current_period
                else None,
                "current_fiscal_year": FiscalYearSerializer(current_year).data
                if current_year
                else None,
                "period_configuration_ambiguous": current_period_count > 1,
                "trial_balance_status": trial_status,
                "recent_transactions": JournalEntrySerializer(recent, many=True).data,
                "bank_reconciliation_status": {
                    "unmatched": bank_status.get("unmatched", 0),
                    "matched": bank_status.get("matched", 0),
                    "reconciled": bank_status.get("reconciled", 0),
                    "total": sum(bank_status.values()),
                },
                "period_summaries": list(period_summaries.values()),
                "cost_centre_summaries": list(cost_summaries.values()),
                "recent_audit_activity": recent_audit_activity,
                "activity_scope": {
                    "period_id": request.query_params.get("period_id"),
                    "fiscal_year_id": request.query_params.get("fiscal_year_id"),
                    "from": request.query_params.get("from"),
                    "to": request.query_params.get("to"),
                },
            },
            request=request,
        )


class ProfitAndLossView(FinanceScopedView):
    required_permissions = [("FR-FIN", "report", PermissionAction.VIEW)]

    @extend_schema(responses={200: dict})
    def get(self, request):
        rows = (
            _posted_lines_for_request(request, self.hospital_id(request))
            .values(
                "account_id", "account__code", "account__name", "account__account_type"
            )
            .filter(account__account_type__in=["revenue", "expense"])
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
        revenue, expense, accounts = Decimal("0.00"), Decimal("0.00"), []
        for row in rows:
            amount = (
                row["credit"] - row["debit"]
                if row["account__account_type"] == "revenue"
                else row["debit"] - row["credit"]
            )
            revenue += (
                amount if row["account__account_type"] == "revenue" else Decimal("0.00")
            )
            expense += (
                amount if row["account__account_type"] == "expense" else Decimal("0.00")
            )
            accounts.append(
                {
                    "account_id": row["account_id"],
                    "code": row["account__code"],
                    "name": row["account__name"],
                    "type": row["account__account_type"],
                    "amount": f"{amount:.2f}",
                }
            )
        return api_success(
            {
                "revenue": f"{revenue:.2f}",
                "expenses": f"{expense:.2f}",
                "net_result": f"{revenue - expense:.2f}",
                "accounts": accounts,
                "source": "posted_journal_lines",
                "includes_opening_balances": False,
                "complete": False,
            },
            request=request,
        )


class DepartmentRevenueExpenseView(FinanceScopedView):
    """Movement report for posted revenue/expense with explicit attribution only."""

    required_permissions = [("FR-FIN", "report", PermissionAction.VIEW)]

    @extend_schema(responses={200: dict})
    def get(self, request):
        hospital_id = self.hospital_id(request)
        department_id = request.query_params.get("department_id")
        lines = _posted_lines_for_request(request, hospital_id).filter(
            account__account_type__in=["revenue", "expense"]
        )
        if department_id:
            department = Department.objects.filter(
                id=department_id, hospital_id=hospital_id
            ).first()
            if department is None:
                raise NotFound("Department was not found.")
            lines = lines.filter(cost_centre__department_id=department.id)

        rows = (
            lines.filter(
                Q(cost_centre__isnull=True) | Q(cost_centre__hospital_id=hospital_id)
            )
            .values(
                "cost_centre__department_id",
                "cost_centre__department__code",
                "cost_centre__department__name",
                "account__account_type",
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
            .order_by("cost_centre__department__code", "account__account_type")
        )

        total_revenue = Decimal("0.00")
        total_expenses = Decimal("0.00")
        unattributed_revenue = Decimal("0.00")
        unattributed_expenses = Decimal("0.00")
        departments = {}
        for row in rows:
            kind = row["account__account_type"]
            amount = (
                row["credit"] - row["debit"]
                if kind == "revenue"
                else row["debit"] - row["credit"]
            )
            department_key = row["cost_centre__department_id"]
            if kind == "revenue":
                total_revenue += amount
            else:
                total_expenses += amount

            if department_key is None:
                if kind == "revenue":
                    unattributed_revenue += amount
                else:
                    unattributed_expenses += amount
                continue

            summary = departments.setdefault(
                department_key,
                {
                    "department_id": str(department_key),
                    "department_code": row["cost_centre__department__code"],
                    "department_name": row["cost_centre__department__name"],
                    "revenue": Decimal("0.00"),
                    "expenses": Decimal("0.00"),
                },
            )
            summary["revenue" if kind == "revenue" else "expenses"] += amount

        for summary in departments.values():
            summary["net_result"] = summary["revenue"] - summary["expenses"]
            for field in ("revenue", "expenses", "net_result"):
                summary[field] = f"{summary[field]:.2f}"

        attributed_revenue = total_revenue - unattributed_revenue
        attributed_expenses = total_expenses - unattributed_expenses
        return api_success(
            {
                "from": request.query_params.get("from"),
                "to": request.query_params.get("to"),
                "period_id": request.query_params.get("period_id"),
                "fiscal_year_id": request.query_params.get("fiscal_year_id"),
                "department_filter_id": department_id,
                "source": "posted_journal_lines",
                "classification_source": "FinanceAccount.account_type",
                "attribution_source": "JournalLine.cost_centre.department",
                "includes_opening_balances": False,
                "complete": False,
                "completeness_reasons": [
                    "Finance account classification and department attribution policy approval is pending.",
                    "Journal movement without a department is reported as unattributed and is not allocated.",
                ],
                "reconciles_to_posted_movement": True,
                "totals": {
                    "revenue": f"{total_revenue:.2f}",
                    "expenses": f"{total_expenses:.2f}",
                    "net_result": f"{total_revenue - total_expenses:.2f}",
                },
                "attributed": {
                    "revenue": f"{attributed_revenue:.2f}",
                    "expenses": f"{attributed_expenses:.2f}",
                },
                "unattributed": {
                    "revenue": f"{unattributed_revenue:.2f}",
                    "expenses": f"{unattributed_expenses:.2f}",
                },
                "departments": list(departments.values()),
            },
            request=request,
        )


class BalanceSheetView(FinanceScopedView):
    required_permissions = [("FR-FIN", "report", PermissionAction.VIEW)]

    @extend_schema(responses={200: dict})
    def get(self, request):
        hospital_id = self.hospital_id(request)
        lines = JournalLine.objects.filter(
            entry__hospital_id=hospital_id, entry__status=JournalEntryStatus.POSTED
        )
        start, end = _get_date_filters(request)
        period_id = request.query_params.get("period_id")
        period = None
        if period_id:
            period = FinancialPeriod.objects.filter(
                id=period_id, hospital_id=hospital_id
            ).first()
            if period is None:
                raise NotFound("Financial period was not found.")
        fiscal_year_id = request.query_params.get("fiscal_year_id")
        fiscal_year = None
        if fiscal_year_id:
            fiscal_year = FiscalYear.objects.filter(
                id=fiscal_year_id, hospital_id=hospital_id
            ).first()
            if fiscal_year is None:
                raise NotFound("Fiscal year was not found.")
        if period and fiscal_year and period.fiscal_year_id != fiscal_year.id:
            raise ValidationError(
                {
                    "fiscal_year_id": "Selected period does not belong to the selected fiscal year."
                }
            )
        as_of = (
            end
            or start
            or (
                period.ends_on
                if period
                else fiscal_year.ends_on
                if fiscal_year
                else date.today()
            )
        )
        lines = lines.filter(entry__entry_date__lte=as_of)
        rows = (
            lines.values(
                "account_id", "account__code", "account__name", "account__account_type"
            )
            .filter(account__account_type__in=["asset", "liability", "equity"])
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
        totals = {
            "asset": Decimal("0.00"),
            "liability": Decimal("0.00"),
            "equity": Decimal("0.00"),
        }
        accounts = []
        for row in rows:
            kind = row["account__account_type"]
            amount = (
                row["debit"] - row["credit"]
                if kind == "asset"
                else row["credit"] - row["debit"]
            )
            totals[kind] += amount
            accounts.append(
                {
                    "account_id": row["account_id"],
                    "code": row["account__code"],
                    "name": row["account__name"],
                    "type": kind,
                    "balance": f"{amount:.2f}",
                }
            )
        return api_success(
            {
                "as_of": as_of.isoformat(),
                "assets": f"{totals['asset']:.2f}",
                "liabilities": f"{totals['liability']:.2f}",
                "equity": f"{totals['equity']:.2f}",
                "difference": f"{totals['asset'] - totals['liability'] - totals['equity']:.2f}",
                "accounts": accounts,
                "source": "posted_journal_lines",
                "opening_balances_complete": False,
                "complete": False,
            },
            request=request,
        )


class FinanceAuditHistoryView(FinanceScopedView):
    required_permissions = [("FR-FIN", "report", PermissionAction.VIEW)]

    @extend_schema(responses={200: dict})
    def get(self, request):
        hospital_id = self.hospital_id(request)
        qs = _finance_audit_queryset(hospital_id).order_by("-event_time", "-id")
        action = request.query_params.get("action", "").strip()
        resource_type = request.query_params.get("resource_type", "").strip()
        if action:
            qs = qs.filter(action=action)
        if resource_type:
            qs = qs.filter(resource_type=resource_type)
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        result = [
            {
                "id": str(row.id),
                "event_time": row.event_time,
                "actor_user_id": row.actor_user_id,
                "actor": row.actor_user.username if row.actor_user_id else None,
                "action": row.action,
                "resource_type": row.resource_type,
                "resource_id": row.resource_id,
                "outcome": row.outcome,
                "reason": row.reason,
                "before_snapshot": row.before_snapshot,
                "after_snapshot": row.after_snapshot,
            }
            for row in rows
        ]
        return page.get_paginated_response(result)


def _receipt_voucher_audit_history(voucher):
    events = (
        AuditEvent.objects.filter(
            module_code="FR-FIN",
            resource_type="FinanceReceiptVoucher",
            resource_id=voucher.id,
        )
        .select_related("actor_user")
        .order_by("-event_time", "-id")[:50]
    )
    return [
        {
            "id": str(event.id),
            "event_time": event.event_time,
            "actor": event.actor_user.username if event.actor_user_id else None,
            "action": event.action,
            "outcome": event.outcome,
            "before_snapshot": event.before_snapshot,
            "after_snapshot": event.after_snapshot,
        }
        for event in events
    ]


def _draft_voucher_audit_history(*, resource_type, voucher_id):
    events = (
        AuditEvent.objects.filter(
            module_code="FR-FIN", resource_type=resource_type, resource_id=voucher_id
        )
        .select_related("actor_user")
        .order_by("-event_time", "-id")[:50]
    )
    return [
        {
            "id": str(event.id),
            "event_time": event.event_time,
            "actor": event.actor_user.username if event.actor_user_id else None,
            "action": event.action,
            "outcome": event.outcome,
            "before_snapshot": event.before_snapshot,
            "after_snapshot": event.after_snapshot,
        }
        for event in events
    ]


def _voucher_status_filter(request, voucher_name):
    requested = request.query_params.get("status", "").strip()
    if requested and requested != "draft":
        raise ValidationError(
            {"status": f"Only unposted draft {voucher_name} records are available."}
        )


def _uuid_filter(request, key):
    raw = request.query_params.get(key, "").strip()
    if not raw:
        return None
    try:
        return UUID(raw)
    except ValueError as exc:
        raise ValidationError({key: "Use a valid UUID."}) from exc


class FinancePaymentVoucherListCreateView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "journal_entry", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "journal_entry", PermissionAction.CREATE)],
    }

    @extend_schema(operation_id="finance_payment_vouchers_list", responses={200: dict}, tags=["Finance"])
    def get(self, request):
        hospital_id = self.hospital_id(request)
        queryset = FinancePaymentVoucher.objects.filter(
            hospital_id=hospital_id, status=FinancePaymentVoucherStatus.DRAFT
        ).select_related("supplier", "cost_centre")
        start_date, end_date = _get_date_filters(request)
        if start_date:
            queryset = queryset.filter(payment_date__gte=start_date)
        if end_date:
            queryset = queryset.filter(payment_date__lte=end_date)
        _voucher_status_filter(request, "payment voucher")
        search = request.query_params.get("search", "").strip()
        if search:
            queryset = queryset.filter(
                Q(payee_name__icontains=search)
                | Q(reference_number__icontains=search)
                | Q(narration__icontains=search)
                | Q(supplier__name__icontains=search)
            )
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(queryset, request, view=self)
        return page.get_paginated_response(
            FinancePaymentVoucherSerializer(rows, many=True).data
        )

    @extend_schema(
        request=FinancePaymentVoucherSerializer,
        responses={201: FinancePaymentVoucherSerializer, 400: dict, 403: dict},
        tags=["Finance"],
    )
    def post(self, request):
        hospital_id = self.hospital_id(request)
        raw_payload = request.data

        def work():
            serializer = FinancePaymentVoucherSerializer(
                data=raw_payload, context={"hospital_id": hospital_id}
            )
            serializer.is_valid(raise_exception=True)
            voucher = create_payment_voucher_draft(
                hospital_id=hospital_id,
                actor=request.user,
                request=request,
                data=serializer.validated_data,
            )
            return 201, FinancePaymentVoucherSerializer(voucher).data

        response_status, body, replayed = execute_idempotent_operation(
            scope=f"finance.payment_vouchers.create:{hospital_id}",
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=raw_payload,
            work_fn=work,
        )
        return api_success(
            body, request=request, status=200 if replayed else response_status
        )


class FinancePaymentVoucherDetailView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "journal_entry", PermissionAction.VIEW)],
        "PATCH": [("FR-FIN", "journal_entry", PermissionAction.UPDATE)],
    }

    def get_object(self, request, voucher_id):
        voucher = (
            FinancePaymentVoucher.objects.filter(
                id=voucher_id, hospital_id=self.hospital_id(request)
            )
            .select_related("supplier", "cost_centre")
            .first()
        )
        if voucher is None:
            raise NotFound("Payment voucher was not found.")
        return voucher

    @extend_schema(
        operation_id="finance_payment_voucher_retrieve",
        responses={200: FinancePaymentVoucherSerializer, 403: dict, 404: dict},
        tags=["Finance"],
    )
    def get(self, request, voucher_id):
        voucher = self.get_object(request, voucher_id)
        data = dict(FinancePaymentVoucherSerializer(voucher).data)
        data["audit_history"] = _draft_voucher_audit_history(
            resource_type="FinancePaymentVoucher", voucher_id=voucher.id
        )
        return api_success(data, request=request)

    @extend_schema(
        request=FinancePaymentVoucherSerializer,
        responses={
            200: FinancePaymentVoucherSerializer,
            400: dict,
            403: dict,
            404: dict,
        },
        tags=["Finance"],
    )
    def patch(self, request, voucher_id):
        with transaction.atomic():
            voucher = self.get_object(request, voucher_id)
            serializer = FinancePaymentVoucherSerializer(
                voucher,
                data=request.data,
                partial=True,
                context={"hospital_id": self.hospital_id(request)},
            )
            serializer.is_valid(raise_exception=True)
            updated = update_payment_voucher_draft(
                voucher=voucher,
                actor=request.user,
                request=request,
                data=serializer.validated_data,
            )
            return api_success(
                FinancePaymentVoucherSerializer(updated).data, request=request
            )


class FinanceContraVoucherListCreateView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "journal_entry", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "journal_entry", PermissionAction.CREATE)],
    }

    @extend_schema(operation_id="finance_contra_vouchers_list", responses={200: dict}, tags=["Finance"])
    def get(self, request):
        hospital_id = self.hospital_id(request)
        queryset = FinanceContraVoucher.objects.filter(
            hospital_id=hospital_id, status=FinanceContraVoucherStatus.DRAFT
        ).select_related("source_bank_account", "destination_bank_account")
        start_date, end_date = _get_date_filters(request)
        if start_date:
            queryset = queryset.filter(transfer_date__gte=start_date)
        if end_date:
            queryset = queryset.filter(transfer_date__lte=end_date)
        _voucher_status_filter(request, "contra voucher")
        for key, field in (
            ("source_bank_account_id", "source_bank_account_id"),
            ("destination_bank_account_id", "destination_bank_account_id"),
        ):
            value = _uuid_filter(request, key)
            if value:
                queryset = queryset.filter(**{field: value})
        search = request.query_params.get("search", "").strip()
        if search:
            queryset = queryset.filter(
                Q(reference_number__icontains=search) | Q(narration__icontains=search)
            )
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(queryset, request, view=self)
        return page.get_paginated_response(
            FinanceContraVoucherSerializer(rows, many=True).data
        )

    @extend_schema(
        request=FinanceContraVoucherSerializer,
        responses={201: FinanceContraVoucherSerializer, 400: dict, 403: dict},
        tags=["Finance"],
    )
    def post(self, request):
        hospital_id = self.hospital_id(request)
        raw_payload = request.data

        def work():
            serializer = FinanceContraVoucherSerializer(
                data=raw_payload, context={"hospital_id": hospital_id}
            )
            serializer.is_valid(raise_exception=True)
            voucher = create_contra_voucher_draft(
                hospital_id=hospital_id,
                actor=request.user,
                request=request,
                data=serializer.validated_data,
            )
            return 201, FinanceContraVoucherSerializer(voucher).data

        response_status, body, replayed = execute_idempotent_operation(
            scope=f"finance.contra_vouchers.create:{hospital_id}",
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=raw_payload,
            work_fn=work,
        )
        return api_success(
            body, request=request, status=200 if replayed else response_status
        )


class FinanceContraVoucherDetailView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "journal_entry", PermissionAction.VIEW)],
        "PATCH": [("FR-FIN", "journal_entry", PermissionAction.UPDATE)],
    }

    def get_object(self, request, voucher_id):
        voucher = (
            FinanceContraVoucher.objects.filter(
                id=voucher_id, hospital_id=self.hospital_id(request)
            )
            .select_related("source_bank_account", "destination_bank_account")
            .first()
        )
        if voucher is None:
            raise NotFound("Contra voucher was not found.")
        return voucher

    @extend_schema(
        operation_id="finance_contra_voucher_retrieve",
        responses={200: FinanceContraVoucherSerializer, 403: dict, 404: dict},
        tags=["Finance"],
    )
    def get(self, request, voucher_id):
        voucher = self.get_object(request, voucher_id)
        data = dict(FinanceContraVoucherSerializer(voucher).data)
        data["audit_history"] = _draft_voucher_audit_history(
            resource_type="FinanceContraVoucher", voucher_id=voucher.id
        )
        return api_success(data, request=request)

    @extend_schema(
        request=FinanceContraVoucherSerializer,
        responses={
            200: FinanceContraVoucherSerializer,
            400: dict,
            403: dict,
            404: dict,
        },
        tags=["Finance"],
    )
    def patch(self, request, voucher_id):
        with transaction.atomic():
            voucher = self.get_object(request, voucher_id)
            serializer = FinanceContraVoucherSerializer(
                voucher,
                data=request.data,
                partial=True,
                context={"hospital_id": self.hospital_id(request)},
            )
            serializer.is_valid(raise_exception=True)
            updated = update_contra_voucher_draft(
                voucher=voucher,
                actor=request.user,
                request=request,
                data=serializer.validated_data,
            )
            return api_success(
                FinanceContraVoucherSerializer(updated).data, request=request
            )


class FinanceExpenseDraftListCreateView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "journal_entry", PermissionAction.VIEW)],
        "POST": [
            ("FR-FIN", "journal_entry", PermissionAction.CREATE),
            ("FR-FIN", "expense_category", PermissionAction.VIEW),
        ],
    }

    @extend_schema(operation_id="finance_expenses_list", responses={200: dict}, tags=["Finance"])
    def get(self, request):
        hospital_id = self.hospital_id(request)
        queryset = FinanceExpenseDraft.objects.filter(
            hospital_id=hospital_id,
            status=FinanceExpenseDraftStatus.DRAFT,
        ).select_related("cost_centre")
        start_date, end_date = _get_date_filters(request)
        if start_date:
            queryset = queryset.filter(expense_date__gte=start_date)
        if end_date:
            queryset = queryset.filter(expense_date__lte=end_date)
        cost_centre_id = _uuid_filter(request, "cost_centre_id")
        if cost_centre_id:
            queryset = queryset.filter(cost_centre_id=cost_centre_id)
        _voucher_status_filter(request, "expense")
        search = request.query_params.get("search", "").strip()
        if search:
            queryset = queryset.filter(
                Q(payee_name__icontains=search)
                | Q(description__icontains=search)
                | Q(reference_number__icontains=search)
            )
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(queryset, request, view=self)
        return page.get_paginated_response(
            FinanceExpenseDraftSerializer(rows, many=True).data
        )

    @extend_schema(
        request=FinanceExpenseDraftSerializer,
        responses={201: FinanceExpenseDraftSerializer, 400: dict, 403: dict},
        tags=["Finance"],
    )
    def post(self, request):
        hospital_id = self.hospital_id(request)
        raw_payload = request.data

        def work():
            serializer = FinanceExpenseDraftSerializer(
                data=raw_payload,
                context={"hospital_id": hospital_id},
            )
            serializer.is_valid(raise_exception=True)
            expense = create_expense_draft(
                hospital_id=hospital_id,
                actor=request.user,
                request=request,
                data=serializer.validated_data,
            )
            return 201, FinanceExpenseDraftSerializer(expense).data

        response_status, body, replayed = execute_idempotent_operation(
            scope=f"finance.expense_drafts.create:{hospital_id}",
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=raw_payload,
            work_fn=work,
        )
        return api_success(
            body,
            request=request,
            status=200 if replayed else response_status,
        )


class FinanceExpenseDraftDetailView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "journal_entry", PermissionAction.VIEW)],
        "PATCH": [
            ("FR-FIN", "journal_entry", PermissionAction.UPDATE),
            ("FR-FIN", "expense_category", PermissionAction.VIEW),
        ],
    }

    def get_object(self, request, expense_id):
        expense = (
            FinanceExpenseDraft.objects.filter(
                id=expense_id,
                hospital_id=self.hospital_id(request),
            )
            .select_related("cost_centre")
            .first()
        )
        if expense is None:
            raise NotFound("Expense draft was not found.")
        return expense

    @extend_schema(
        operation_id="finance_expense_retrieve",
        responses={200: FinanceExpenseDraftSerializer, 403: dict, 404: dict},
        tags=["Finance"],
    )
    def get(self, request, expense_id):
        expense = self.get_object(request, expense_id)
        data = dict(FinanceExpenseDraftSerializer(expense).data)
        data["audit_history"] = _draft_voucher_audit_history(
            resource_type="FinanceExpenseDraft",
            voucher_id=expense.id,
        )
        return api_success(data, request=request)

    @extend_schema(
        request=FinanceExpenseDraftSerializer,
        responses={200: FinanceExpenseDraftSerializer, 400: dict, 403: dict, 404: dict},
        tags=["Finance"],
    )
    def patch(self, request, expense_id):
        with transaction.atomic():
            expense = self.get_object(request, expense_id)
            serializer = FinanceExpenseDraftSerializer(
                expense,
                data=request.data,
                partial=True,
                context={"hospital_id": self.hospital_id(request)},
            )
            serializer.is_valid(raise_exception=True)
            updated = update_expense_draft(
                expense=expense,
                actor=request.user,
                request=request,
                data=serializer.validated_data,
            )
            return api_success(
                FinanceExpenseDraftSerializer(updated).data,
                request=request,
            )


class FinanceReceiptVoucherListCreateView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "journal_entry", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "journal_entry", PermissionAction.CREATE)],
    }

    @extend_schema(
        operation_id="finance_receipt_vouchers_list",
        responses={200: dict},
        tags=["Finance"],
    )
    def get(self, request):
        hospital_id = self.hospital_id(request)
        queryset = FinanceReceiptVoucher.objects.filter(
            hospital_id=hospital_id,
            status=FinanceReceiptVoucherStatus.DRAFT,
        )
        start_date, end_date = _get_date_filters(request)
        if start_date:
            queryset = queryset.filter(received_on__gte=start_date)
        if end_date:
            queryset = queryset.filter(received_on__lte=end_date)
        payment_mode = request.query_params.get("payment_mode", "").strip()
        if payment_mode:
            queryset = queryset.filter(payment_mode__iexact=payment_mode)
        requested_status = request.query_params.get("status", "").strip()
        if requested_status and requested_status != FinanceReceiptVoucherStatus.DRAFT:
            raise ValidationError(
                {"status": "Only unposted draft receipt captures are available."}
            )
        search = request.query_params.get("search", "").strip()
        if search:
            queryset = queryset.filter(
                Q(received_from__icontains=search)
                | Q(reference_number__icontains=search)
                | Q(narration__icontains=search)
            )
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(queryset, request, view=self)
        return page.get_paginated_response(
            FinanceReceiptVoucherSerializer(rows, many=True).data
        )

    @extend_schema(
        request=FinanceReceiptVoucherSerializer,
        responses={201: FinanceReceiptVoucherSerializer, 400: dict, 403: dict},
        tags=["Finance"],
    )
    def post(self, request):
        hospital_id = self.hospital_id(request)
        raw_payload = request.data

        def work():
            serializer = FinanceReceiptVoucherSerializer(data=raw_payload)
            serializer.is_valid(raise_exception=True)
            voucher = create_receipt_voucher_draft(
                hospital_id=hospital_id,
                actor=request.user,
                request=request,
                data=serializer.validated_data,
            )
            return 201, FinanceReceiptVoucherSerializer(voucher).data

        response_status, body, replayed = execute_idempotent_operation(
            scope=f"finance.receipt_vouchers.create:{hospital_id}",
            actor_user=request.user,
            raw_idempotency_key=request.META.get("HTTP_IDEMPOTENCY_KEY"),
            payload=raw_payload,
            work_fn=work,
        )
        if replayed and response_status == 201:
            response_status = 200
        return api_success(body, request=request, status=response_status)


class FinanceReceiptVoucherDetailView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "journal_entry", PermissionAction.VIEW)],
        "PATCH": [("FR-FIN", "journal_entry", PermissionAction.UPDATE)],
    }

    def get_object(self, request, voucher_id, *, lock=False):
        queryset = FinanceReceiptVoucher.objects.filter(
            id=voucher_id,
            hospital_id=self.hospital_id(request),
        )
        if lock:
            queryset = queryset.select_for_update()
        voucher = queryset.first()
        if voucher is None:
            raise NotFound("Receipt voucher was not found.")
        return voucher

    @extend_schema(
        operation_id="finance_receipt_voucher_retrieve",
        responses={200: FinanceReceiptVoucherSerializer, 403: dict, 404: dict},
        tags=["Finance"],
    )
    def get(self, request, voucher_id):
        voucher = self.get_object(request, voucher_id)
        data = dict(FinanceReceiptVoucherSerializer(voucher).data)
        data["audit_history"] = _receipt_voucher_audit_history(voucher)
        return api_success(data, request=request)

    @extend_schema(
        request=FinanceReceiptVoucherSerializer,
        responses={
            200: FinanceReceiptVoucherSerializer,
            400: dict,
            403: dict,
            404: dict,
        },
        tags=["Finance"],
    )
    def patch(self, request, voucher_id):
        with transaction.atomic():
            voucher = self.get_object(request, voucher_id, lock=True)
            serializer = FinanceReceiptVoucherSerializer(
                voucher, data=request.data, partial=True
            )
            serializer.is_valid(raise_exception=True)
            voucher = update_receipt_voucher_draft(
                voucher=voucher,
                actor=request.user,
                request=request,
                data=serializer.validated_data,
            )
        return api_success(
            FinanceReceiptVoucherSerializer(voucher).data,
            request=request,
        )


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
        account_type = request.query_params.get("account_type")
        if account_type:
            valid_types = {
                value
                for value, _label in FinanceAccount._meta.get_field(
                    "account_type"
                ).choices
            }
            if account_type not in valid_types:
                raise ValidationError(
                    {"account_type": "Unsupported account classification."}
                )
            qs = qs.filter(account_type=account_type)
        if request.query_params.get("is_active") in {"true", "false"}:
            qs = qs.filter(is_active=request.query_params["is_active"] == "true")
        search = request.query_params.get("search", "").strip()
        if search:
            from django.db.models import Q

            qs = qs.filter(Q(code__icontains=search) | Q(name__icontains=search))
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(
            FinanceAccountSerializer(rows, many=True).data
        )

    @extend_schema(
        request=FinanceAccountSerializer, responses={201: FinanceAccountSerializer}
    )
    def post(self, request):
        serializer = FinanceAccountSerializer(
            data=request.data, context={"hospital_id": self.hospital_id(request)}
        )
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
        fiscal_year_id = request.query_params.get("fiscal_year_id")
        if fiscal_year_id:
            if not FiscalYear.objects.filter(
                id=fiscal_year_id, hospital_id=self.hospital_id(request)
            ).exists():
                raise NotFound("Fiscal year was not found.")
            qs = qs.filter(fiscal_year_id=fiscal_year_id)
        state = request.query_params.get("status")
        if state:
            if state not in {"open", "closed"}:
                raise ValidationError({"status": "Unsupported period status."})
            qs = qs.filter(status=state)
        start_date, end_date = _get_date_filters(request)
        if start_date:
            qs = qs.filter(ends_on__gte=start_date)
        if end_date:
            qs = qs.filter(starts_on__lte=end_date)
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(
            FinancialPeriodSerializer(rows, many=True).data
        )

    @extend_schema(
        request=FinancialPeriodSerializer, responses={201: FinancialPeriodSerializer}
    )
    def post(self, request):
        serializer = FinancialPeriodSerializer(
            data=request.data, context={"hospital_id": self.hospital_id(request)}
        )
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
            fiscal_year = serializer.validated_data["fiscal_year"]
            fiscal_year = (
                FiscalYear.objects.select_for_update()
                .filter(id=fiscal_year.id, hospital_id=hospital_id, status="open")
                .first()
            )
            if fiscal_year is None:
                raise ValidationError(
                    {"fiscal_year": "An open fiscal year in this hospital is required."}
                )
            if starts_on < fiscal_year.starts_on or ends_on > fiscal_year.ends_on:
                raise ValidationError(
                    {
                        "fiscal_year": "Period dates must fall within the selected fiscal year."
                    }
                )
            if FinancialPeriod.objects.filter(
                hospital_id=hospital_id, name=serializer.validated_data["name"]
            ).exists():
                raise ValidationError(
                    {"name": "Accounting period name already exists in this hospital."}
                )
            if FinancialPeriod.objects.filter(
                hospital_id=hospital_id, starts_on__lte=ends_on, ends_on__gte=starts_on
            ).exists():
                raise ValidationError(
                    {"period": "Financial periods for this hospital may not overlap."}
                )
            period = serializer.save(
                fiscal_year=fiscal_year,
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


class FiscalYearListCreateView(FinanceScopedView):
    audit_resource_type = "FiscalYear"
    permission_map = {
        "GET": [("FR-FIN", "period", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "period", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FiscalYearSerializer(many=True)})
    def get(self, request):
        rows = FiscalYear.objects.filter(
            hospital_id=self.hospital_id(request)
        ).order_by("-starts_on")
        page = NextCarePageNumberPagination()
        page_rows = page.paginate_queryset(rows, request, view=self)
        return page.get_paginated_response(
            FiscalYearSerializer(page_rows, many=True).data
        )

    @extend_schema(request=FiscalYearSerializer, responses={201: FiscalYearSerializer})
    def post(self, request):
        serializer = FiscalYearSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fiscal_year = create_fiscal_year(
            hospital_id=self.hospital_id(request),
            actor=request.user,
            request=request,
            data=serializer.validated_data,
        )
        return api_success(
            FiscalYearSerializer(fiscal_year).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class FiscalYearCloseView(FinanceScopedView):
    audit_resource_type = "FiscalYear"
    permission_map = {"POST": [("FR-FIN", "period", PermissionAction.CONFIGURE)]}

    @extend_schema(request=None, responses={200: FiscalYearSerializer})
    def post(self, request, fiscal_year_id):
        fiscal_year = close_fiscal_year(
            hospital_id=self.hospital_id(request),
            fiscal_year_id=fiscal_year_id,
            actor=request.user,
            request=request,
        )
        return api_success(FiscalYearSerializer(fiscal_year).data, request=request)


class FiscalYearDetailView(FinanceScopedView):
    permission_map = {"GET": [("FR-FIN", "period", PermissionAction.VIEW)]}

    @extend_schema(responses={200: FiscalYearSerializer})
    def get(self, request, fiscal_year_id):
        fiscal_year = FiscalYear.objects.filter(
            id=fiscal_year_id, hospital_id=self.hospital_id(request)
        ).first()
        if fiscal_year is None:
            raise NotFound("Fiscal year was not found.")
        return api_success(FiscalYearSerializer(fiscal_year).data, request=request)


class FinancialPeriodDetailView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "period", PermissionAction.VIEW)],
        "PATCH": [("FR-FIN", "period", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinancialPeriodSerializer})
    def get(self, request, period_id):
        period = FinancialPeriod.objects.filter(
            id=period_id, hospital_id=self.hospital_id(request)
        ).first()
        if period is None:
            raise NotFound("Financial period was not found.")
        return api_success(FinancialPeriodSerializer(period).data, request=request)

    @extend_schema(
        request=FinancialPeriodPatchSerializer,
        responses={200: FinancialPeriodSerializer},
    )
    def patch(self, request, period_id):
        hospital_id = self.hospital_id(request)
        with transaction.atomic():
            if (
                not HospitalProfile.objects.select_for_update()
                .filter(id=hospital_id)
                .exists()
            ):
                raise NotFound("Hospital was not found.")
            period = (
                FinancialPeriod.objects.select_for_update()
                .filter(id=period_id, hospital_id=hospital_id)
                .first()
            )
            if period is None:
                raise NotFound("Financial period was not found.")
            if period.status != "open":
                raise ValidationError(
                    {
                        "period": "Closed accounting periods cannot be edited or reopened."
                    }
                )
            if period.entries.exists():
                raise ValidationError(
                    {"period": "Periods containing journals cannot be edited."}
                )
            fiscal_year_id = request.data.get("fiscal_year", period.fiscal_year_id)
            if (
                not FiscalYear.objects.select_for_update()
                .filter(id=fiscal_year_id, hospital_id=hospital_id, status="open")
                .exists()
            ):
                raise ValidationError(
                    {"fiscal_year": "Select an open fiscal year in this hospital."}
                )
            serializer = FinancialPeriodPatchSerializer(
                period,
                data=request.data,
                partial=True,
                context={"hospital_id": hospital_id},
            )
            serializer.is_valid(raise_exception=True)
            values = serializer.validated_data
            name = values.get("name", period.name)
            starts_on = values.get("starts_on", period.starts_on)
            ends_on = values.get("ends_on", period.ends_on)
            if (
                FinancialPeriod.objects.filter(hospital_id=hospital_id, name=name)
                .exclude(id=period.id)
                .exists()
            ):
                raise ValidationError(
                    {"name": "Accounting period name already exists in this hospital."}
                )
            if (
                FinancialPeriod.objects.filter(
                    hospital_id=hospital_id,
                    starts_on__lte=ends_on,
                    ends_on__gte=starts_on,
                )
                .exclude(id=period.id)
                .exists()
            ):
                raise ValidationError(
                    {"period": "Financial periods for this hospital may not overlap."}
                )
            before = {
                "name": period.name,
                "starts_on": str(period.starts_on),
                "ends_on": str(period.ends_on),
                "fiscal_year_id": str(period.fiscal_year_id)
                if period.fiscal_year_id
                else None,
            }
            period = serializer.save(updated_by_id=request.user.id)
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.period.updated",
                module_code="FR-FIN",
                resource_type="FinancialPeriod",
                resource_id=period.id,
                before_snapshot=before,
                after_snapshot={
                    "name": period.name,
                    "starts_on": str(period.starts_on),
                    "ends_on": str(period.ends_on),
                    "fiscal_year_id": str(period.fiscal_year_id),
                },
            )
        return api_success(FinancialPeriodSerializer(period).data, request=request)


class JournalEntryListCreateView(FinanceScopedView):
    audit_resource_type = "JournalEntry"
    permission_map = {
        "GET": [("FR-FIN", "journal_entry", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "journal_entry", PermissionAction.CREATE)],
    }

    @extend_schema(responses={200: JournalEntrySerializer(many=True)})
    def get(self, request):
        hospital_id = self.hospital_id(request)
        qs = JournalEntry.objects.filter(hospital_id=hospital_id).prefetch_related(
            "lines__account"
        )
        state = request.query_params.get("status")
        if state:
            if state not in JournalEntryStatus.values:
                raise ValidationError({"status": "Unsupported journal status."})
            qs = qs.filter(status=state)
        period_id = request.query_params.get("period_id")
        if period_id:
            if not FinancialPeriod.objects.filter(
                id=period_id, hospital_id=hospital_id
            ).exists():
                raise NotFound("Financial period was not found.")
            qs = qs.filter(period_id=period_id)
        fiscal_year_id = request.query_params.get("fiscal_year_id")
        if fiscal_year_id:
            if not FiscalYear.objects.filter(
                id=fiscal_year_id, hospital_id=hospital_id
            ).exists():
                raise NotFound("Fiscal year was not found.")
            qs = qs.filter(period__fiscal_year_id=fiscal_year_id)
        start_date, end_date = _get_date_filters(request)
        if start_date:
            qs = qs.filter(entry_date__gte=start_date)
        if end_date:
            qs = qs.filter(entry_date__lte=end_date)
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(
                Q(entry_number__icontains=search)
                | Q(description__icontains=search)
                | Q(source_reference__icontains=search)
            )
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


class JournalEntryAttachmentListCreateView(FinanceScopedView):
    audit_resource_type = "FinanceJournalAttachment"
    permission_map = {
        "GET": [("FR-FIN", "journal_attachment", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "journal_attachment", PermissionAction.CREATE)],
    }

    @extend_schema(responses={200: FinanceJournalAttachmentSerializer(many=True)})
    def get(self, request, entry_id):
        hospital_id = self.hospital_id(request)
        if not JournalEntry.objects.filter(
            id=entry_id, hospital_id=hospital_id
        ).exists():
            raise NotFound("Journal entry was not found.")
        attachments = FinanceJournalAttachment.objects.filter(
            entry_id=entry_id, entry__hospital_id=hospital_id
        )
        return api_success(
            FinanceJournalAttachmentSerializer(attachments, many=True).data,
            request=request,
        )

    @extend_schema(
        request=FinanceJournalAttachmentUploadSerializer,
        responses={201: FinanceJournalAttachmentSerializer},
    )
    def post(self, request, entry_id):
        serializer = FinanceJournalAttachmentUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        attachment = upload_journal_attachment(
            hospital_id=self.hospital_id(request),
            entry_id=entry_id,
            actor=request.user,
            request=request,
            uploaded_file=serializer.validated_data["file"],
        )
        return api_success(
            FinanceJournalAttachmentSerializer(attachment).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class FinanceExpenseEvidenceListCreateView(FinanceScopedView):
    audit_resource_type = "FinanceExpenseEvidence"
    permission_map = {
        "GET": [("FR-FIN", "expense_evidence", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "expense_evidence", PermissionAction.CREATE)],
    }

    def get_expense(self, request, expense_id):
        expense = FinanceExpenseDraft.objects.filter(
            id=expense_id, hospital_id=self.hospital_id(request)
        ).first()
        if expense is None:
            raise NotFound("Finance expense draft was not found.")
        return expense

    @extend_schema(
        responses={200: FinanceExpenseEvidenceSerializer(many=True)}, tags=["Finance"]
    )
    def get(self, request, expense_id):
        self.get_expense(request, expense_id)
        evidence = FinanceExpenseEvidence.objects.filter(
            expense_id=expense_id, expense__hospital_id=self.hospital_id(request)
        )
        return api_success(
            FinanceExpenseEvidenceSerializer(evidence, many=True).data, request=request
        )

    @extend_schema(
        request=FinanceExpenseEvidenceUploadSerializer,
        responses={201: FinanceExpenseEvidenceSerializer},
        tags=["Finance"],
    )
    def post(self, request, expense_id):
        serializer = FinanceExpenseEvidenceUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        evidence = upload_expense_evidence(
            hospital_id=self.hospital_id(request),
            expense_id=expense_id,
            actor=request.user,
            request=request,
            uploaded_file=serializer.validated_data["file"],
            document_reference=serializer.validated_data["document_reference"],
            evidence_type=serializer.validated_data["evidence_type"],
        )
        return api_success(
            FinanceExpenseEvidenceSerializer(evidence).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class FinanceExpenseEvidenceDownloadView(FinanceScopedView):
    audit_resource_type = "FinanceExpenseEvidence"
    permission_map = {"GET": [("FR-FIN", "expense_evidence", PermissionAction.VIEW)]}

    @extend_schema(
        responses={(200, "application/octet-stream"): OpenApiTypes.BINARY},
        tags=["Finance"],
    )
    def get(self, request, evidence_id):
        evidence = (
            FinanceExpenseEvidence.objects.filter(
                id=evidence_id, expense__hospital_id=self.hospital_id(request)
            )
            .select_related("expense")
            .first()
        )
        if evidence is None:
            raise NotFound("Finance expense evidence was not found.")
        if evidence.status != FinanceAttachmentStatus.SAFE:
            raise PermissionDenied(
                "Expense evidence is unavailable until its security scan passes."
            )
        try:
            stream = default_storage.open(evidence.file.name, "rb")
        except (OSError, FileNotFoundError) as exc:
            raise NotFound("Finance expense evidence file is unavailable.") from exc
        try:
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.expense.evidence_downloaded",
                module_code="FR-FIN",
                resource_type="FinanceExpenseEvidence",
                resource_id=evidence.id,
                after_snapshot={
                    "expense_id": str(evidence.expense_id),
                    "document_reference": evidence.document_reference,
                    "sha256_checksum": evidence.sha256_checksum,
                },
            )
        except Exception:
            stream.close()
            raise
        response = FileResponse(
            stream,
            as_attachment=True,
            filename=evidence.original_filename,
            content_type=evidence.mime_type,
        )
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        return response


class FinanceJournalAttachmentDownloadView(FinanceScopedView):
    audit_resource_type = "FinanceJournalAttachment"
    permission_map = {"GET": [("FR-FIN", "journal_attachment", PermissionAction.VIEW)]}

    @extend_schema(responses={(200, "application/octet-stream"): OpenApiTypes.BINARY})
    def get(self, request, attachment_id):
        attachment = (
            FinanceJournalAttachment.objects.filter(
                id=attachment_id, entry__hospital_id=self.hospital_id(request)
            )
            .select_related("entry")
            .first()
        )
        if attachment is None:
            raise NotFound("Finance journal attachment was not found.")
        if attachment.status != "safe":
            raise PermissionDenied(
                "This journal attachment is not available until its security scan passes."
            )
        try:
            stream = default_storage.open(attachment.file.name, "rb")
        except (OSError, FileNotFoundError) as exc:
            raise NotFound("Finance journal attachment file is unavailable.") from exc
        try:
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.journal_attachment.downloaded",
                module_code="FR-FIN",
                resource_type="FinanceJournalAttachment",
                resource_id=attachment.id,
                after_snapshot={
                    "entry_id": str(attachment.entry_id),
                    "sha256_checksum": attachment.sha256_checksum,
                },
            )
        except Exception:
            stream.close()
            raise
        response = FileResponse(
            stream,
            as_attachment=True,
            filename=attachment.original_filename,
            content_type=attachment.mime_type,
        )
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        return response


class JournalEntryPostView(FinanceScopedView):
    audit_resource_type = "JournalEntry"
    permission_map = {"POST": [("FR-FIN", "journal_entry", PermissionAction.RELEASE)]}

    @extend_schema(request=None, responses={200: JournalEntrySerializer})
    def post(self, request, entry_id):
        entry = post_journal_entry(
            hospital_id=self.hospital_id(request),
            entry_id=entry_id,
            actor=request.user,
            request=request,
        )
        return api_success(JournalEntrySerializer(entry).data, request=request)


class JournalEntrySubmitView(FinanceScopedView):
    audit_resource_type = "JournalEntry"
    permission_map = {"POST": [("FR-FIN", "journal_entry", PermissionAction.SUBMIT)]}

    @extend_schema(request=None, responses={200: JournalEntrySerializer})
    def post(self, request, entry_id):
        entry = submit_journal_entry(
            hospital_id=self.hospital_id(request),
            entry_id=entry_id,
            actor=request.user,
            request=request,
        )
        return api_success(JournalEntrySerializer(entry).data, request=request)


class JournalEntryApproveView(FinanceScopedView):
    audit_resource_type = "JournalEntry"
    permission_map = {"POST": [("FR-FIN", "journal_entry", PermissionAction.APPROVE)]}

    @extend_schema(request=None, responses={200: JournalEntrySerializer})
    def post(self, request, entry_id):
        entry = approve_journal_entry(
            hospital_id=self.hospital_id(request),
            entry_id=entry_id,
            actor=request.user,
            request=request,
        )
        return api_success(JournalEntrySerializer(entry).data, request=request)


class JournalEntryRejectView(FinanceScopedView):
    audit_resource_type = "JournalEntry"
    permission_map = {"POST": [("FR-FIN", "journal_entry", PermissionAction.REJECT)]}

    @extend_schema(
        request=JournalRejectionSerializer, responses={200: JournalEntrySerializer}
    )
    def post(self, request, entry_id):
        serializer = JournalRejectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        entry = reject_journal_entry(
            hospital_id=self.hospital_id(request),
            entry_id=entry_id,
            actor=request.user,
            reason=serializer.validated_data["reason"],
            request=request,
        )
        return api_success(JournalEntrySerializer(entry).data, request=request)


class JournalEntryReverseView(FinanceScopedView):
    audit_resource_type = "JournalEntry"
    permission_map = {"POST": [("FR-FIN", "journal_entry", PermissionAction.REVERSE)]}

    @extend_schema(
        request=JournalReversalSerializer, responses={201: JournalEntrySerializer}
    )
    def post(self, request, entry_id):
        serializer = JournalReversalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        entry = reverse_journal_entry(
            hospital_id=self.hospital_id(request),
            entry_id=entry_id,
            actor=request.user,
            request=request,
            period_id=serializer.validated_data["period_id"],
            reversal_date=serializer.validated_data["reversal_date"],
            reason=serializer.validated_data["reason"],
        )
        return api_success(
            JournalEntrySerializer(entry).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class JournalEntryDetailView(FinanceScopedView):
    audit_resource_type = "JournalEntry"
    permission_map = {
        "GET": [("FR-FIN", "journal_entry", PermissionAction.VIEW)],
        "PATCH": [("FR-FIN", "journal_entry", PermissionAction.UPDATE)],
    }

    @extend_schema(responses={200: JournalEntrySerializer})
    def get(self, request, entry_id):
        entry = (
            JournalEntry.objects.filter(
                id=entry_id, hospital_id=self.hospital_id(request)
            )
            .prefetch_related("lines__account")
            .first()
        )
        if entry is None:
            raise NotFound("Journal entry was not found.")
        return api_success(JournalEntrySerializer(entry).data, request=request)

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
        qs = _posted_lines_for_request(request, hospital_id)
        account_type = request.query_params.get("account_type")
        if account_type:
            valid_types = {
                value
                for value, _label in FinanceAccount._meta.get_field(
                    "account_type"
                ).choices
            }
            if account_type not in valid_types:
                raise ValidationError(
                    {"account_type": "Unsupported account classification."}
                )
            qs = qs.filter(account__account_type=account_type)
        rows = (
            qs.values(
                "account_id",
                "account__code",
                "account__name",
                "account__account_type",
                "account__normal_balance",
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
        total_debit_balance = Decimal("0.00")
        total_credit_balance = Decimal("0.00")
        for row in rows:
            debit, credit = row["debit"], row["credit"]
            normal_debit = row["account__normal_balance"] == "debit" or (
                not row["account__normal_balance"]
                and row["account__account_type"] in {"asset", "expense"}
            )
            normal_balance = debit - credit if normal_debit else credit - debit
            debit_balance = (
                max(normal_balance, Decimal("0.00"))
                if normal_debit
                else max(-normal_balance, Decimal("0.00"))
            )
            credit_balance = (
                max(-normal_balance, Decimal("0.00"))
                if normal_debit
                else max(normal_balance, Decimal("0.00"))
            )
            total_debit_balance += debit_balance
            total_credit_balance += credit_balance
            data.append(
                {
                    "account_id": row["account_id"],
                    "account_code": row["account__code"],
                    "account_name": row["account__name"],
                    "debit": f"{debit:.2f}",
                    "credit": f"{credit:.2f}",
                    "debit_balance": f"{debit_balance:.2f}",
                    "credit_balance": f"{credit_balance:.2f}",
                    "normal_balance": f"{normal_balance:.2f}",
                }
            )
        return api_success(
            {
                "accounts": data,
                "total_debit": f"{total_debit_balance:.2f}",
                "total_credit": f"{total_credit_balance:.2f}",
                "difference": f"{total_debit_balance - total_credit_balance:.2f}",
                "is_balanced": total_debit_balance == total_credit_balance,
            },
            request=request,
        )


class TrialBalanceExportView(TrialBalanceView):
    permission_map = {"GET": [("FR-FIN", "report", PermissionAction.EXPORT)]}

    @extend_schema(responses={200: {"type": "string", "format": "binary"}})
    def get(self, request):
        response = super().get(request)
        data = response.data["data"]
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "Account code",
                "Account name",
                "Debit",
                "Credit",
                "Debit balance",
                "Credit balance",
            ]
        )
        for row in data["accounts"]:
            writer.writerow(
                [
                    row["account_code"],
                    row["account_name"],
                    row["debit"],
                    row["credit"],
                    row["debit_balance"],
                    row["credit_balance"],
                ]
            )
        writer.writerow(
            ["TOTAL", "", "", "", data["total_debit"], data["total_credit"]]
        )
        writer.writerow(
            ["Difference", data["difference"], "Balanced", str(data["is_balanced"])]
        )
        result = HttpResponse(output.getvalue(), content_type="text/csv; charset=utf-8")
        result["Content-Disposition"] = (
            'attachment; filename="finance-trial-balance.csv"'
        )
        return result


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
        qs = JournalLine.objects.filter(
            account=account,
            entry__hospital_id=hospital_id,
            entry__status=JournalEntryStatus.POSTED,
        ).select_related("entry")
        period_id = request.query_params.get("period_id")
        if period_id:
            if not FinancialPeriod.objects.filter(
                id=period_id, hospital_id=hospital_id
            ).exists():
                raise NotFound("Financial period was not found.")
            qs = qs.filter(entry__period_id=period_id)
        fiscal_year_id = request.query_params.get("fiscal_year_id")
        if fiscal_year_id:
            if not FiscalYear.objects.filter(
                id=fiscal_year_id, hospital_id=hospital_id
            ).exists():
                raise NotFound("Fiscal year was not found.")
            qs = qs.filter(entry__period__fiscal_year_id=fiscal_year_id)
        start_date, end_date = _get_date_filters(request)
        opening_balance = Decimal("0.00")
        if start_date:
            signed_movement = _signed_movement_expression()
            opening_balance = qs.filter(entry__entry_date__lt=start_date).annotate(
                movement=signed_movement
            ).aggregate(total=Sum("movement"))["total"] or Decimal("0.00")
            qs = qs.filter(entry__entry_date__gte=start_date)
        if end_date:
            qs = qs.filter(entry__entry_date__lte=end_date)
        qs = qs.annotate(movement=_signed_movement_expression())
        total_movement = qs.aggregate(total=Sum("movement"))["total"] or Decimal("0.00")
        all_windowed_lines = qs.annotate(
            running=Window(
                expression=Sum("movement"),
                order_by=[
                    F("entry__entry_date").asc(),
                    F("entry__created_at").asc(),
                    F("created_at").asc(),
                    F("id").asc(),
                ],
            ),
        ).order_by("entry__entry_date", "entry__created_at", "created_at", "id")
        journal_reference = request.query_params.get("journal_reference", "").strip()
        if journal_reference:
            # Keep the reference predicate in Django's outer window-filter
            # wrapper so it cannot remove earlier movements before the running
            # balance window is evaluated.
            reference_match = Q(entry__entry_number__icontains=journal_reference)
            qs = all_windowed_lines.filter(
                (Q(running__isnull=False) & reference_match)
                | (Q(running__isnull=True) & reference_match)
            )
        else:
            qs = all_windowed_lines
        page = NextCarePageNumberPagination()
        page_rows = page.paginate_queryset(qs, request, view=self)
        rows = [
            {
                "line_id": line.id,
                "entry_id": line.entry_id,
                "entry_number": line.entry.entry_number,
                "entry_date": line.entry.entry_date.isoformat(),
                "description": line.description or line.entry.description,
                "debit": f"{line.debit:.2f}",
                "credit": f"{line.credit:.2f}",
                "running_balance": f"{opening_balance + line.running:.2f}",
            }
            for line in page_rows
        ]
        pagination = {
            "page": page.page.number,
            "page_size": page.get_page_size(request),
            "count": page.page.paginator.count,
            "total_pages": page.page.paginator.num_pages,
            "next": page.get_next_link(),
            "previous": page.get_previous_link(),
        }
        return api_success(
            {
                "account": FinanceAccountSerializer(account).data,
                "opening_balance": f"{opening_balance:.2f}",
                "entries": rows,
                "closing_balance": f"{opening_balance + total_movement:.2f}",
            },
            request=request,
            pagination=pagination,
            links={"next": page.get_next_link(), "previous": page.get_previous_link()},
        )


class PayrollBatchPostView(FinanceScopedView):
    audit_resource_type = "PayrollAccountingBatch"
    permission_map = {"POST": [("FR-FIN", "journal_entry", PermissionAction.RELEASE)]}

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


class FinanceExpenseCategoryListCreateView(FinanceScopedView):
    audit_resource_type = "FinanceExpenseCategory"
    permission_map = {
        "GET": [("FR-FIN", "expense_category", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "expense_category", PermissionAction.CONFIGURE)],
    }

    @extend_schema(
        responses={200: FinanceExpenseCategorySerializer(many=True)}, tags=["Finance"]
    )
    def get(self, request):
        qs = FinanceExpenseCategory.objects.filter(
            hospital_id=self.hospital_id(request)
        )
        active = request.query_params.get("is_active")
        if active in {"true", "false"}:
            qs = qs.filter(is_active=active == "true")
        parent_id = _uuid_filter(request, "parent_id")
        if parent_id:
            qs = qs.filter(parent_id=parent_id)
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(name__icontains=search)
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(
            FinanceExpenseCategorySerializer(rows, many=True).data
        )

    @extend_schema(
        request=FinanceExpenseCategorySerializer,
        responses={201: FinanceExpenseCategorySerializer},
        tags=["Finance"],
    )
    def post(self, request):
        hospital_id = self.hospital_id(request)
        serializer = FinanceExpenseCategorySerializer(
            data=request.data, context={"hospital_id": hospital_id}
        )
        serializer.is_valid(raise_exception=True)
        parent_id = serializer.validated_data.pop("parent_id", None)
        category = serializer.save(
            hospital_id=hospital_id,
            parent_id=parent_id,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        record_audit_event(
            request=request,
            actor_user=request.user,
            action="finance.expense_category.created",
            module_code="FR-FIN",
            resource_type="FinanceExpenseCategory",
            resource_id=category.id,
            after_snapshot={
                "parent_id": str(category.parent_id) if category.parent_id else None,
                "name": category.name,
                "is_active": category.is_active,
            },
        )
        return api_success(
            FinanceExpenseCategorySerializer(category).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class FinanceExpenseCategoryDetailView(FinanceScopedView):
    audit_resource_type = "FinanceExpenseCategory"
    permission_map = {
        "GET": [("FR-FIN", "expense_category", PermissionAction.VIEW)],
        "PATCH": [("FR-FIN", "expense_category", PermissionAction.CONFIGURE)],
    }

    def get_object(self, request, category_id, lock=False):
        qs = FinanceExpenseCategory.objects.filter(
            id=category_id, hospital_id=self.hospital_id(request)
        )
        if lock:
            qs = qs.select_for_update()
        category = qs.first()
        if category is None:
            raise NotFound("Finance expense category was not found.")
        return category

    @extend_schema(responses={200: FinanceExpenseCategorySerializer}, tags=["Finance"])
    def get(self, request, category_id):
        return api_success(
            FinanceExpenseCategorySerializer(
                self.get_object(request, category_id)
            ).data,
            request=request,
        )

    @extend_schema(
        request=FinanceExpenseCategorySerializer,
        responses={200: FinanceExpenseCategorySerializer},
        tags=["Finance"],
    )
    def patch(self, request, category_id):
        with transaction.atomic():
            category = self.get_object(request, category_id, lock=True)
            before = {
                "parent_id": str(category.parent_id) if category.parent_id else None,
                "name": category.name,
                "is_active": category.is_active,
            }
            serializer = FinanceExpenseCategorySerializer(
                category,
                data=request.data,
                partial=True,
                context={"hospital_id": self.hospital_id(request)},
            )
            serializer.is_valid(raise_exception=True)
            parent_id = serializer.validated_data.pop("parent_id", category.parent_id)
            category = serializer.save(
                parent_id=parent_id, updated_by_id=request.user.id
            )
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.expense_category.updated",
                module_code="FR-FIN",
                resource_type="FinanceExpenseCategory",
                resource_id=category.id,
                before_snapshot=before,
                after_snapshot={
                    "parent_id": str(category.parent_id)
                    if category.parent_id
                    else None,
                    "name": category.name,
                    "is_active": category.is_active,
                },
            )
            return api_success(
                FinanceExpenseCategorySerializer(category).data, request=request
            )


class FinancePettyCashFundListCreateView(FinanceScopedView):
    audit_resource_type = "FinancePettyCashFund"
    permission_map = {
        "GET": [("FR-FIN", "petty_cash_fund", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "petty_cash_fund", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinancePettyCashFundSerializer(many=True)}, tags=["Finance"])
    def get(self, request):
        qs = FinancePettyCashFund.objects.filter(hospital_id=self.hospital_id(request))
        active = request.query_params.get("is_active")
        if active in {"true", "false"}:
            qs = qs.filter(is_active=active == "true")
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(code__icontains=search) | Q(name__icontains=search))
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(
            FinancePettyCashFundSerializer(rows, many=True).data
        )

    @extend_schema(request=FinancePettyCashFundSerializer, responses={201: FinancePettyCashFundSerializer}, tags=["Finance"])
    def post(self, request):
        hospital_id = self.hospital_id(request)
        serializer = FinancePettyCashFundSerializer(
            data=request.data, context={"hospital_id": hospital_id}
        )
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                fund = serializer.save(
                    hospital_id=hospital_id,
                    created_by_id=request.user.id,
                    updated_by_id=request.user.id,
                )
                record_audit_event(
                    request=request,
                    actor_user=request.user,
                    action="finance.petty_cash_fund.created",
                    module_code="FR-FIN",
                    resource_type="FinancePettyCashFund",
                    resource_id=fund.id,
                    after_snapshot={"code": fund.code, "name": fund.name, "is_active": fund.is_active},
                )
        except IntegrityError as exc:
            raise ValidationError({"code": "Fund code already exists."}) from exc
        return api_success(
            FinancePettyCashFundSerializer(fund).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class FinancePettyCashFundDetailView(FinanceScopedView):
    audit_resource_type = "FinancePettyCashFund"
    permission_map = {
        "GET": [("FR-FIN", "petty_cash_fund", PermissionAction.VIEW)],
        "PATCH": [("FR-FIN", "petty_cash_fund", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinancePettyCashFundSerializer}, tags=["Finance"])
    def get(self, request, fund_id):
        fund = FinancePettyCashFund.objects.filter(
            id=fund_id, hospital_id=self.hospital_id(request)
        ).first()
        if fund is None:
            raise NotFound("Petty cash fund was not found.")
        return api_success(FinancePettyCashFundSerializer(fund).data, request=request)

    @extend_schema(request=FinancePettyCashFundSerializer, responses={200: FinancePettyCashFundSerializer}, tags=["Finance"])
    def patch(self, request, fund_id):
        try:
            with transaction.atomic():
                fund = FinancePettyCashFund.objects.select_for_update().filter(
                    id=fund_id, hospital_id=self.hospital_id(request)
                ).first()
                if fund is None:
                    raise NotFound("Petty cash fund was not found.")
                before = {"code": fund.code, "name": fund.name, "is_active": fund.is_active}
                serializer = FinancePettyCashFundSerializer(
                    fund,
                    data=request.data,
                    partial=True,
                    context={"hospital_id": self.hospital_id(request)},
                )
                serializer.is_valid(raise_exception=True)
                fund = serializer.save(updated_by_id=request.user.id)
                record_audit_event(
                    request=request,
                    actor_user=request.user,
                    action="finance.petty_cash_fund.updated",
                    module_code="FR-FIN",
                    resource_type="FinancePettyCashFund",
                    resource_id=fund.id,
                    before_snapshot=before,
                    after_snapshot={"code": fund.code, "name": fund.name, "is_active": fund.is_active},
                )
        except IntegrityError as exc:
            raise ValidationError({"code": "Fund code already exists."}) from exc
        return api_success(FinancePettyCashFundSerializer(fund).data, request=request)


class FinanceCostCentreListCreateView(FinanceScopedView):
    audit_resource_type = "FinanceCostCentre"
    permission_map = {
        "GET": [("FR-FIN", "cost_centre", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "cost_centre", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinanceCostCentreSerializer(many=True)})
    def get(self, request):
        qs = FinanceCostCentre.objects.filter(
            hospital_id=self.hospital_id(request)
        ).select_related("department")
        active = request.query_params.get("is_active")
        if active in {"true", "false"}:
            qs = qs.filter(is_active=active == "true")
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(code__icontains=search) | Q(name__icontains=search))
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(
            FinanceCostCentreSerializer(rows, many=True).data
        )

    @extend_schema(
        request=FinanceCostCentreSerializer,
        responses={201: FinanceCostCentreSerializer},
    )
    def post(self, request):
        hospital_id = self.hospital_id(request)
        serializer = FinanceCostCentreSerializer(
            data=request.data, context={"hospital_id": hospital_id}
        )
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            if (
                not HospitalProfile.objects.select_for_update()
                .filter(id=hospital_id)
                .exists()
            ):
                raise NotFound("Hospital was not found.")
            cost_centre = serializer.save(
                hospital_id=hospital_id,
                created_by_id=request.user.id,
                updated_by_id=request.user.id,
            )
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.cost_centre.created",
                module_code="FR-FIN",
                resource_type="FinanceCostCentre",
                resource_id=cost_centre.id,
                after_snapshot={
                    "code": cost_centre.code,
                    "department_id": str(cost_centre.department_id)
                    if cost_centre.department_id
                    else None,
                },
            )
        return api_success(
            FinanceCostCentreSerializer(cost_centre).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class FinanceCostCentreDetailView(FinanceScopedView):
    audit_resource_type = "FinanceCostCentre"
    permission_map = {
        "GET": [("FR-FIN", "cost_centre", PermissionAction.VIEW)],
        "PATCH": [("FR-FIN", "cost_centre", PermissionAction.CONFIGURE)],
    }

    def get_object(self, request, cost_centre_id):
        cost_centre = (
            FinanceCostCentre.objects.filter(
                id=cost_centre_id, hospital_id=self.hospital_id(request)
            )
            .select_related("department")
            .first()
        )
        if cost_centre is None:
            raise NotFound("Finance cost centre was not found.")
        return cost_centre

    @extend_schema(responses={200: FinanceCostCentreSerializer})
    def get(self, request, cost_centre_id):
        return api_success(
            FinanceCostCentreSerializer(self.get_object(request, cost_centre_id)).data,
            request=request,
        )

    @extend_schema(
        request=FinanceCostCentreSerializer,
        responses={200: FinanceCostCentreSerializer},
    )
    def patch(self, request, cost_centre_id):
        with transaction.atomic():
            if (
                not HospitalProfile.objects.select_for_update()
                .filter(id=self.hospital_id(request))
                .exists()
            ):
                raise NotFound("Hospital was not found.")
            cost_centre = (
                FinanceCostCentre.objects.select_for_update()
                .filter(id=cost_centre_id, hospital_id=self.hospital_id(request))
                .first()
            )
            if cost_centre is None:
                raise NotFound("Finance cost centre was not found.")
            serializer = FinanceCostCentreSerializer(
                cost_centre,
                data=request.data,
                partial=True,
                context={"hospital_id": self.hospital_id(request)},
            )
            serializer.is_valid(raise_exception=True)
            before = {
                "code": cost_centre.code,
                "name": cost_centre.name,
                "is_active": cost_centre.is_active,
            }
            cost_centre = serializer.save(updated_by_id=request.user.id)
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.cost_centre.updated",
                module_code="FR-FIN",
                resource_type="FinanceCostCentre",
                resource_id=cost_centre.id,
                before_snapshot=before,
                after_snapshot={
                    "code": cost_centre.code,
                    "name": cost_centre.name,
                    "is_active": cost_centre.is_active,
                },
            )
        return api_success(
            FinanceCostCentreSerializer(cost_centre).data, request=request
        )


class FinanceBankAccountListCreateView(FinanceScopedView):
    audit_resource_type = "FinanceBankAccount"
    permission_map = {
        "GET": [("FR-FIN", "bank_account", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "bank_account", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinanceBankAccountSerializer(many=True)})
    def get(self, request):
        qs = FinanceBankAccount.objects.filter(
            hospital_id=self.hospital_id(request)
        ).select_related("finance_account")
        active = request.query_params.get("is_active")
        if active in {"true", "false"}:
            qs = qs.filter(is_active=active == "true")
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(
                Q(code__icontains=search)
                | Q(name__icontains=search)
                | Q(bank_name__icontains=search)
            )
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(
            FinanceBankAccountSerializer(rows, many=True).data
        )

    @extend_schema(
        request=FinanceBankAccountSerializer,
        responses={201: FinanceBankAccountSerializer},
    )
    def post(self, request):
        hospital_id = self.hospital_id(request)
        serializer = FinanceBankAccountSerializer(
            data=request.data, context={"hospital_id": hospital_id}
        )
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            if (
                not HospitalProfile.objects.select_for_update()
                .filter(id=hospital_id)
                .exists()
            ):
                raise NotFound("Hospital was not found.")
            account = serializer.save(
                hospital_id=hospital_id,
                created_by_id=request.user.id,
                updated_by_id=request.user.id,
            )
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.bank_account.created",
                module_code="FR-FIN",
                resource_type="FinanceBankAccount",
                resource_id=account.id,
                after_snapshot={
                    "code": account.code,
                    "finance_account_id": str(account.finance_account_id),
                },
            )
        return api_success(
            FinanceBankAccountSerializer(account).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class FinanceBankAccountDetailView(FinanceScopedView):
    audit_resource_type = "FinanceBankAccount"
    permission_map = {
        "GET": [("FR-FIN", "bank_account", PermissionAction.VIEW)],
        "PATCH": [("FR-FIN", "bank_account", PermissionAction.CONFIGURE)],
    }

    def get_object(self, request, bank_account_id, *, lock=False):
        qs = FinanceBankAccount.objects.filter(
            id=bank_account_id, hospital_id=self.hospital_id(request)
        ).select_related("finance_account")
        if lock:
            qs = qs.select_for_update()
        obj = qs.first()
        if obj is None:
            raise NotFound("Finance bank account was not found.")
        return obj

    @extend_schema(responses={200: FinanceBankAccountSerializer})
    def get(self, request, bank_account_id):
        return api_success(
            FinanceBankAccountSerializer(
                self.get_object(request, bank_account_id)
            ).data,
            request=request,
        )

    @extend_schema(
        request=FinanceBankAccountSerializer,
        responses={200: FinanceBankAccountSerializer},
    )
    def patch(self, request, bank_account_id):
        with transaction.atomic():
            account = self.get_object(request, bank_account_id, lock=True)
            serializer = FinanceBankAccountSerializer(
                account,
                data=request.data,
                partial=True,
                context={"hospital_id": self.hospital_id(request)},
            )
            serializer.is_valid(raise_exception=True)
            before = {
                "name": account.name,
                "is_active": account.is_active,
                "finance_account_id": str(account.finance_account_id),
                "statement_debit_journal_side": account.statement_debit_journal_side,
            }
            account = serializer.save(updated_by_id=request.user.id)
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.bank_account.updated",
                module_code="FR-FIN",
                resource_type="FinanceBankAccount",
                resource_id=account.id,
                before_snapshot=before,
                after_snapshot={
                    "name": account.name,
                    "is_active": account.is_active,
                    "finance_account_id": str(account.finance_account_id),
                    "statement_debit_journal_side": account.statement_debit_journal_side,
                },
            )
        return api_success(FinanceBankAccountSerializer(account).data, request=request)


class FinanceBankStatementImportListCreateView(FinanceScopedView):
    audit_resource_type = "FinanceBankStatementImport"
    permission_map = {
        "GET": [("FR-FIN", "bank_statement", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "bank_statement", PermissionAction.CREATE)],
    }

    def get_bank_account(self, request, bank_account_id):
        obj = FinanceBankAccount.objects.filter(
            id=bank_account_id, hospital_id=self.hospital_id(request)
        ).first()
        if obj is None:
            raise NotFound("Finance bank account was not found.")
        return obj

    @extend_schema(responses={200: dict})
    def get(self, request, bank_account_id):
        account = self.get_bank_account(request, bank_account_id)
        qs = FinanceBankStatementImport.objects.filter(bank_account=account).order_by(
            "-imported_at"
        )
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        data = [
            {
                "id": row.id,
                "original_filename": row.original_filename,
                "imported_at": row.imported_at,
                "row_count": row.row_count,
                "imported_count": row.imported_count,
                "duplicate_count": row.duplicate_count,
            }
            for row in rows
        ]
        return page.get_paginated_response(data)

    @extend_schema(
        request={
            "multipart/form-data": {
                "type": "object",
                "required": ["file"],
                "properties": {"file": {"type": "string", "format": "binary"}},
            }
        },
        responses={201: dict, 200: dict},
    )
    def post(self, request, bank_account_id):
        self.get_bank_account(request, bank_account_id)
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": "Upload a UTF-8 CSV statement file."})
        batch, created = import_bank_statement(
            hospital_id=self.hospital_id(request),
            bank_account_id=bank_account_id,
            actor=request.user,
            request=request,
            upload=upload,
        )
        return api_success(
            {
                "id": batch.id,
                "original_filename": batch.original_filename,
                "imported_at": batch.imported_at,
                "row_count": batch.row_count,
                "imported_count": batch.imported_count,
                "duplicate_count": batch.duplicate_count,
                "idempotent_replay": not created,
            },
            request=request,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class FinanceBankStatementLineListView(FinanceScopedView):
    required_permissions = [("FR-FIN", "bank_statement", PermissionAction.VIEW)]

    @extend_schema(responses={200: FinanceBankStatementLineSerializer(many=True)})
    def get(self, request):
        hospital_id = self.hospital_id(request)
        qs = FinanceBankStatementLine.objects.filter(
            hospital_id=hospital_id
        ).select_related("bank_account", "matched_journal_line")
        bank_account_id = request.query_params.get("bank_account_id")
        if bank_account_id:
            if not FinanceBankAccount.objects.filter(
                id=bank_account_id, hospital_id=hospital_id
            ).exists():
                raise NotFound("Finance bank account was not found.")
            qs = qs.filter(bank_account_id=bank_account_id)
        state = request.query_params.get("status")
        if state:
            if state not in {"unmatched", "matched", "reconciled"}:
                raise ValidationError({"status": "Unsupported statement status."})
            qs = qs.filter(status=state)
        start, end = _get_date_filters(request)
        if start:
            qs = qs.filter(transaction_date__gte=start)
        if end:
            qs = qs.filter(transaction_date__lte=end)
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(
            FinanceBankStatementLineSerializer(rows, many=True).data
        )


class FinanceBankStatementMatchView(FinanceScopedView):
    permission_map = {"POST": [("FR-FIN", "bank_statement", PermissionAction.APPROVE)]}

    @extend_schema(
        request=FinanceBankStatementMatchSerializer,
        responses={200: FinanceBankStatementLineSerializer},
    )
    def post(self, request, statement_line_id):
        serializer = FinanceBankStatementMatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        line = match_bank_statement_line(
            hospital_id=self.hospital_id(request),
            statement_line_id=statement_line_id,
            journal_line_id=serializer.validated_data["journal_line_id"],
            actor=request.user,
            request=request,
        )
        return api_success(
            FinanceBankStatementLineSerializer(line).data, request=request
        )


class FinanceBankStatementReconcileView(FinanceScopedView):
    permission_map = {"POST": [("FR-FIN", "bank_statement", PermissionAction.RELEASE)]}

    @extend_schema(
        request=FinanceBankStatementReconcileSerializer,
        responses={200: FinanceBankStatementLineSerializer},
    )
    def post(self, request, statement_line_id):
        serializer = FinanceBankStatementReconcileSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        line = reconcile_bank_statement_line(
            hospital_id=self.hospital_id(request),
            statement_line_id=statement_line_id,
            actor=request.user,
            reason=serializer.validated_data["reason"],
            request=request,
        )
        return api_success(
            FinanceBankStatementLineSerializer(line).data, request=request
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
