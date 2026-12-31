import csv
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from io import StringIO
from uuid import UUID

from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import (
    Case,
    Count,
    DecimalField,
    F,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
    When,
    Window,
)
from django.db.models.functions import Coalesce, Greatest, TruncMonth
from django.http import FileResponse, HttpResponse, StreamingHttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.administration.models import Department, HospitalProfile
from apps.audit.models import AuditEvent
from apps.billing.access import hospital_id_for_grant, request_hospital_id
from apps.common.audit import record_audit_event
from apps.common.idempotency import execute_idempotent_operation
from apps.common.pagination import NextCarePageNumberPagination
from apps.common.responses import api_success
from apps.iam.models import PermissionAction, RolePermission, ScopeType, User
from apps.iam.permissions import PortalPermission
from apps.iam.services import active_grants_for_user

from .attachment_services import upload_expense_evidence, upload_journal_attachment
from .billing_intake import posted_effects, posted_voucher_refunds, recognized_amount
from .models import (
    DebtorAccount,
    FinanceAccount,
    FinanceAttachmentStatus,
    FinanceBankAccount,
    FinanceBankStatementImport,
    FinanceBankStatementLine,
    FinanceContraVoucher,
    FinanceContraVoucherStatus,
    FinanceCostCentre,
    FinanceExpenseApprovalAuthority,
    FinanceExpenseApprovalStage,
    FinanceExpenseAuthorityRequest,
    FinanceExpenseAuthorityRequestStatus,
    FinanceExpenseAuthorityReview,
    FinanceExpenseCategory,
    FinanceExpenseDecision,
    FinanceExpenseDraft,
    FinanceExpenseDraftStatus,
    FinanceExpenseEvidence,
    FinanceExpenseEvidencePolicy,
    FinanceExpensePayout,
    FinanceExpensePayoutStatus,
    FinanceFinancialAdjustment,
    FinanceJournalAttachment,
    FinancePaymentVoucher,
    FinancePaymentVoucherStatus,
    FinancePettyCashCustodianAssignment,
    FinancePettyCashFund,
    FinancePettyCashMovement,
    FinancePettyCashMovementStatus,
    FinancePettyCashReconciliation,
    FinancePettyCashTransaction,
    FinancePettyCashTransactionStatus,
    FinancePostingMapping,
    FinanceTaxConfiguration,
    FinanceReceiptVoucher,
    FinanceReceiptVoucherStatus,
    FinanceVoucher,
    FinanceVoucherStatus,
    FinanceVoucherType,
    FinancialPeriod,
    FiscalYear,
    JournalEntry,
    JournalEntryStatus,
    JournalLine,
    PayableInvoice,
    ReceivableInvoice,
    SubledgerAllocation,
    SubledgerInvoiceLine,
    SubledgerStatus,
)
from .policy_bindings import mapping_authorized, matching_mapping_release
from .serializers import (
    FinanceAccountPatchSerializer,
    FinanceAccountSerializer,
    FinanceActiveStateSerializer,
    FinanceAdjustmentCreateSerializer,
    FinanceAuthorityDecisionSerializer,
    FinanceAuthorityRequestSerializer,
    FinanceBankAccountSerializer,
    FinanceBankStatementLineSerializer,
    FinanceBankStatementMatchSerializer,
    FinanceBankStatementReconcileSerializer,
    FinanceContraVoucherSerializer,
    FinanceCostCentreSerializer,
    FinanceEvidenceExceptionRequestSerializer,
    FinanceExpenseApprovalAttemptSerializer,
    FinanceExpenseApprovalAuthorityPatchSerializer,
    FinanceExpenseApprovalAuthoritySerializer,
    FinanceExpenseAuthorityDecisionSerializer,
    FinanceExpenseAuthorityRequestCreateSerializer,
    FinanceExpenseAuthorityRequestSerializer,
    FinanceExpenseCategorySerializer,
    FinanceExpenseDecisionRequestSerializer,
    FinanceExpenseDraftSerializer,
    FinanceExpenseEvidencePolicySerializer,
    FinanceExpenseEvidenceSerializer,
    FinanceExpenseEvidenceUploadSerializer,
    FinanceExpensePayoutReconcileSerializer,
    FinanceExpensePayoutSerializer,
    FinanceExpensePayoutUpdateSerializer,
    FinanceTaxCalculateSerializer,
    FinanceTaxConfigurationSerializer,
    FinanceFinancialAdjustmentInputSerializer,
    FinanceFinancialAdjustmentSerializer,
    FinanceJournalAttachmentSerializer,
    FinanceJournalAttachmentUploadSerializer,
    FinanceOpeningBalanceSerializer,
    FinancePaymentVoucherSerializer,
    FinancePettyCashCustodianAssignmentSerializer,
    FinancePettyCashCustodianAssignRequestSerializer,
    FinancePettyCashCustodianRevokeRequestSerializer,
    FinancePettyCashDecisionSerializer,
    FinancePettyCashFundSerializer,
    FinancePettyCashMovementSerializer,
    FinancePettyCashReconciliationCreateSerializer,
    FinancePettyCashReconciliationDecisionSerializer,
    FinancePettyCashReconciliationSerializer,
    FinancePettyCashTransactionSerializer,
    FinancePostingMappingSerializer,
    FinanceProcurementApImportSerializer,
    FinanceReceiptVoucherSerializer,
    FinanceVoucherInputSerializer,
    FinanceVoucherRejectSerializer,
    FinanceVoucherSerializer,
    FinanceVoucherSubmitSerializer,
    FinancialPeriodPatchSerializer,
    FinancialPeriodReopenSerializer,
    FinancialPeriodSerializer,
    FiscalYearSerializer,
    JournalEntryCreateSerializer,
    JournalEntrySerializer,
    JournalEntryUpdateSerializer,
    JournalRejectionSerializer,
    JournalReversalSerializer,
    SpecializedVoucherSubmitSerializer,
    SubledgerInvoiceInputSerializer,
)
from .services import (
    approve_journal_entry,
    close_financial_period,
    close_fiscal_year,
    create_contra_voucher_draft,
    create_expense_draft,
    create_finance_voucher,
    create_financial_adjustment,
    create_fiscal_year,
    create_journal_entry,
    create_payment_voucher_draft,
    create_petty_cash_movement,
    create_petty_cash_reconciliation,
    create_petty_cash_transaction,
    create_receipt_voucher_draft,
    decide_expense,
    decide_expense_authority_request,
    decide_finance_voucher,
    decide_petty_cash_reconciliation,
    decide_petty_cash_transaction,
    effective_authorities,
    import_bank_statement,
    import_procurement_ap_handoff,
    match_bank_statement_line,
    post_finance_voucher,
    post_financial_adjustment,
    post_journal_entry,
    post_payroll_accounting_batch,
    post_petty_cash_movement,
    post_petty_cash_transaction,
    reconcile_bank_statement_line,
    reject_journal_entry,
    reopen_financial_period,
    request_expense_authority_change,
    request_expense_payout,
    require_procurement_contract,
    reverse_journal_entry,
    scoped_ap_handoffs,
    submit_approved_expense_for_payment,
    submit_expense,
    submit_finance_draft_voucher,
    submit_finance_voucher,
    submit_journal_entry,
    submit_opening_balances,
    submit_petty_cash_transaction,
    submit_specialized_voucher,
    transition_petty_cash_movement,
    update_contra_voucher_draft,
    update_draft_journal_entry,
    update_expense_draft,
    update_payment_voucher_draft,
    update_receipt_voucher_draft,
    verify_ap_acknowledgement,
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
    if model is ReceivableInvoice:
        rows = list(model.objects.filter(hospital_id=hospital_id,
            journal_entry__status=JournalEntryStatus.POSTED,
            status__in=[SubledgerStatus.POSTED, SubledgerStatus.PARTIAL, SubledgerStatus.PAID]
        ).annotate(active_allocations=Coalesce(Subquery(allocation_totals, output_field=money), zero,
                                               output_field=money)))
        effects = posted_effects(rows)
        return sum((max(Decimal("0.00"), row.amount + effects[row.pk] - row.active_allocations)
                    for row in rows), Decimal("0.00"))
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

    def permission_hospital_id(self, request):
        grant_id = getattr(getattr(request, "auth", None), "active_grant_id", None)
        if grant_id is None or not request.user.is_authenticated:
            return None
        grant = (
            active_grants_for_user(request.user)
            .select_related("user_role__department")
            .filter(id=grant_id)
            .first()
        )
        return hospital_id_for_grant(grant) if grant is not None else None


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


def _opening_cutoff(request, hospital_id):
    start, end = _get_date_filters(request)
    for key, model in (("period_id", FinancialPeriod), ("fiscal_year_id", FiscalYear)):
        if request.query_params.get(key):
            scope = model.objects.filter(hospital_id=hospital_id, pk=request.query_params[key]).first()
            if not scope:
                raise NotFound("Financial date scope was not found.")
            if (start and start > scope.ends_on) or (end and end < scope.starts_on):
                raise ValidationError("Dates do not overlap the selected financial scope.")
            start = max(start or scope.starts_on, scope.starts_on)
    return start


def _posted_lines_for_request(request, hospital_id):
    qs = JournalLine.objects.filter(
        entry__hospital_id=hospital_id, account__hospital_id=hospital_id, entry__status=JournalEntryStatus.POSTED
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
    from .models import (
        FinanceAuthorityApplication,
        FinanceExpensePayout,
        FinancePolicyProposal,
        FinanceReopenRequest,
        FinanceTaxException,
        FinanceTaxSnapshot,
    )

    scopes = {
        "FinanceReopenRequest": FinanceReopenRequest.objects.filter(period__hospital_id=hospital_id).values("id"),
        "FinanceAuthorityApplication": FinanceAuthorityApplication.objects.filter(request__hospital_id=hospital_id).values("id"),
        **{model.__name__: model.objects.filter(hospital_id=hospital_id).values("id")
           for model in (FinancePolicyProposal, FinanceExpensePayout, FinanceTaxException, FinanceTaxSnapshot,
                         FinanceExpenseAuthorityRequest, FinanceVoucher,
                         FinanceFinancialAdjustment, FinancePettyCashFund, FinancePettyCashMovement,
                         FinancePettyCashCustodianAssignment, PayableInvoice, ReceivableInvoice)},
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
        receivable_gross, receipt_allocations = _posted_invoice_totals(
            model=ReceivableInvoice,
            invoice_field="receivable_invoice_id",
            hospital_id=hospital_id,
        )
        payable_gross, payment_allocations = _posted_invoice_totals(
            model=PayableInvoice,
            invoice_field="payable_invoice_id",
            hospital_id=hospital_id,
        )
        receivables_outstanding = _posted_invoice_outstanding(
            model=ReceivableInvoice,
            invoice_field="receivable_invoice_id",
            hospital_id=hospital_id,
        )
        payables_outstanding = _posted_invoice_outstanding(
            model=PayableInvoice,
            invoice_field="payable_invoice_id",
            hospital_id=hospital_id,
        )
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
            "cash_and_bank_balances",
            "supplier_invoice_summary",
        ]
        unavailable_reasons = {
            "cash_balance": "Cash account classification and configured opening balances are not available.",
            "bank_balance": "Configured bank-ledger opening balances are not available.",
            "cash_and_bank_balances": "Cash and bank account classifications and configured opening balances are not available.",
            "supplier_invoice_summary": "No approved supplier-invoice accounting source is configured.",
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
                "metrics": {
                    "posted_revenue": f"{income:.2f}",
                    "posted_expenses": f"{expenses:.2f}",
                    "net_income": f"{income - expenses:.2f}",
                    "outstanding_receivables": f"{receivables_outstanding:.2f}",
                    "outstanding_payables": f"{payables_outstanding:.2f}",
                    "posted_receivable_invoice_gross": f"{receivable_gross:.2f}",
                    "active_receipt_allocations": f"{receipt_allocations:.2f}",
                    "posted_payable_invoice_gross": f"{payable_gross:.2f}",
                    "active_payment_allocations": f"{payment_allocations:.2f}",
                    "cash_and_bank_balances": None,
                },
                "revenue_expense_trends": revenue_expense_trends,
                "cash_balance": None,
                "bank_balance": None,
                "cash_and_bank_balances": None,
                "accounts_receivable": f"{receivables_outstanding:.2f}",
                "accounts_payable": f"{payables_outstanding:.2f}",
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


def _statement_scope(request):
    return {key: request.query_params.get(key) for key in
            ("from", "to", "period_id", "fiscal_year_id", "department_id")}


class ProfitAndLossView(FinanceScopedView):
    required_permissions = [("FR-FIN", "report", PermissionAction.VIEW)]

    @extend_schema(responses={200: dict})
    def get(self, request):
        from .close_controls import statement_controls

        hospital = self.hospital_id(request)
        lines = _posted_lines_for_request(request, hospital)
        rows = (
            lines.values(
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
                **statement_controls(hospital, "profit_loss", _statement_scope(request),
                                     accounts, lines, []),
            },
            request=request,
        )


class CashFlowMovementView(FinanceScopedView):
    """Report posted movement for explicitly configured bank-linked ledger accounts."""

    required_permissions = [("FR-FIN", "report", PermissionAction.VIEW)]

    @extend_schema(responses={200: dict})
    def get(self, request):
        hospital_id = self.hospital_id(request)
        bank_accounts = list(
            FinanceBankAccount.objects.filter(
                hospital_id=hospital_id, is_active=True, finance_account__hospital_id=hospital_id
            ).select_related("finance_account").order_by("code", "id")
        )
        from .close_controls import statement_controls
        from .configuration import binding

        config = binding(hospital_id, "reporting")
        codes = config.get("cash_codes", [])
        if not isinstance(codes, list) or not all(isinstance(c, str) and c.strip() for c in codes):
            raise ValidationError("Invalid cash ledger scope.")
        cash = list(FinanceAccount.objects.filter(hospital_id=hospital_id, code__in=codes,
                    account_type="asset", is_postable=True).order_by("code"))
        if len(cash) != len(codes):
            raise ValidationError("Cash ledger scope has duplicate or unavailable accounts.")
        account_ids = {bank.finance_account_id for bank in bank_accounts}
        account_ids.update(account.pk for account in cash)
        lines = _posted_lines_for_request(request, hospital_id).filter(
            account_id__in=account_ids
        )
        # Compute independent cumulative totals from posted history only.
        # A scoped period may omit legacy postings outside that period's ID.
        start = _opening_cutoff(request, hospital_id)
        _, end = _get_date_filters(request)
        for key, model in (("period_id", FinancialPeriod), ("fiscal_year_id", FiscalYear)):
            if request.query_params.get(key):
                scope = model.objects.get(pk=request.query_params[key], hospital_id=hospital_id)
                end = min(end or scope.ends_on, scope.ends_on)
        history = JournalLine.objects.filter(
            entry__hospital_id=hospital_id, entry__status=JournalEntryStatus.POSTED,
            account_id__in=account_ids,
        )
        if end:
            history = history.filter(entry__entry_date__lte=end)
        prior = Q(entry__entry_date__lt=start) if start else Q(pk__isnull=True)
        net = F("debit") - F("credit")
        cumulative = {
            row["account_id"]: row for row in history.values("account_id").annotate(
                before=Sum(net, filter=prior, default=Decimal("0.00")),
                through=Sum(net, default=Decimal("0.00")),
            )
        }
        rows = {
            row["account_id"]: row
            for row in lines.values(
                "account_id", "account__code", "account__name"
            ).annotate(
                debit=Coalesce(
                    Sum("debit"), Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                ),
                credit=Coalesce(
                    Sum("credit"), Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                ),
            )
        }
        accounts = []
        total_movement = Decimal("0.00")
        total_before = total_through = Decimal("0.00")
        account_groups = {}
        for bank in bank_accounts:
            account_groups.setdefault(bank.finance_account_id, {"account": bank.finance_account, "banks": []})["banks"].append(bank)
        for account in cash:
            account_groups.setdefault(account.pk, {"account": account, "banks": []})
        for account_id, group in account_groups.items():
            account = group["account"]
            row = rows.get(account_id)
            movement = (row["debit"] - row["credit"]) if row else Decimal("0.00")
            total_movement += movement
            prior_net = cumulative.get(account_id, {}).get("before", Decimal("0.00"))
            closing_net = cumulative.get(account_id, {}).get("through", Decimal("0.00"))
            total_before += prior_net
            total_through += closing_net
            accounts.append({
                "prior_posted_net": f"{prior_net:.2f}",
                "closing_posted_net": f"{closing_net:.2f}",
                "ledger_difference": f"{closing_net - prior_net - movement:.2f}",
                "bank_account_ids": [str(bank.id) for bank in group["banks"]],
                "bank_codes": [bank.code for bank in group["banks"]],
                "bank_names": [bank.name for bank in group["banks"]],
                "account_code": account.code,
                "account_name": account.name,
                "code": account.code,
                "name": account.name,
                "type": "configured_bank_account" if group["banks"] else "configured_cash_account",
                "amount": f"{movement:.2f}",
                "debit_movement": f"{row['debit'] if row else Decimal('0.00'):.2f}",
                "credit_movement": f"{row['credit'] if row else Decimal('0.00'):.2f}",
                "net_movement": f"{movement:.2f}",
            })
        from .close_controls import cash_categories

        categories, unresolved = cash_categories(hospital_id, lines)
        issues = []
        if not account_ids or config.get("cash_scope_verified") is not True:
            issues.append("Cash and bank account coverage awaits confirmation.")
        if unresolved:
            issues.append("Some cash movements lack a unique approved classification.")
        if any(Decimal(row["ledger_difference"]) for row in accounts):
            issues.append("Opening plus movement differs from closing posted balances.")
        if not start or not end:
            issues.append("Select a bounded reporting period.")
        controls = statement_controls(hospital_id, "cash_flow", _statement_scope(request),
            [*accounts, categories], history, issues, opening=True)
        return api_success({
            "from": request.query_params.get("from"),
            "to": request.query_params.get("to"),
            "source": "posted_journal_lines_for_configured_cash_and_bank_accounts" if cash else "posted_journal_lines_for_configured_bank_accounts",
            "prior_posted_net": f"{total_before:.2f}",
            "closing_posted_net": f"{total_through:.2f}",
            "ledger_difference": f"{total_through - total_before - total_movement:.2f}",
            "cash_accounts_included": bool(cash),
            "classifications_complete": unresolved == 0 and bool(rows),
            "classified_movements": categories,
            "unclassified_lines": unresolved,
            "unclassified_net_movement": categories["unclassified"],
            "unreconciled_amount": None,
            "opening_balances_included": controls["opening_balances_complete"],
            **controls,
            "net_movement": f"{total_movement:.2f}",
            "accounts": accounts,
        }, request=request)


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
        from .close_controls import statement_controls
        from .configuration import binding

        allocations = binding(hospital_id, "reporting").get("department_allocations", {})
        if not isinstance(allocations, dict):
            raise ValidationError("Invalid attribution configuration.")
        centres = {str(c.pk): c.department for c in FinanceCostCentre.objects.filter(
            hospital_id=hospital_id, department__hospital_id=hospital_id,
        ).select_related("department")} if allocations else {}
        selected = None
        if department_id:
            selected = Department.objects.filter(id=department_id, hospital_id=hospital_id).first()
            if selected is None:
                raise NotFound("Department was not found.")
        lines = lines.filter(
            Q(cost_centre__isnull=True) | (Q(cost_centre__hospital_id=hospital_id) &
                (Q(cost_centre__department__isnull=True) | Q(cost_centre__department__hospital_id=hospital_id)))
        )
        missing_count = 0
        applied = 0
        missing_lines = []

        def attributed_lines():
            nonlocal applied, missing_count
            for item in lines.order_by("pk").values(
                "pk", "cost_centre__department_id", "cost_centre__department__code",
                "cost_centre__department__name", "account__account_type", "debit", "credit",
            ).iterator():
                if item["cost_centre__department_id"] is None:
                    centre = centres.get(str(allocations.get(str(item["pk"]))))
                    if centre:
                        item.update(cost_centre__department_id=centre.pk,
                                    cost_centre__department__code=centre.code,
                                    cost_centre__department__name=centre.name)
                        if not selected or selected.pk == centre.pk:
                            applied += 1
                    elif not selected:
                        missing_count += 1
                        if len(missing_lines) < 100:
                            missing_lines.append(str(item["pk"]))
                if not selected or item["cost_centre__department_id"] == selected.pk:
                    yield item

        rows = attributed_lines()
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
        controls = statement_controls(hospital_id, "department", _statement_scope(request),
            list(departments.values()), lines,
            [f"{missing_count} journal lines still need department attribution."] if missing_count else [])
        return api_success(
            {
                "from": request.query_params.get("from"),
                "to": request.query_params.get("to"),
                "period_id": request.query_params.get("period_id"),
                "fiscal_year_id": request.query_params.get("fiscal_year_id"),
                "department_filter_id": department_id,
                "source": "posted_journal_lines",
                "classification_source": "FinanceAccount.account_type",
                "attribution_source": "JournalLine.cost_centre.department and reviewed line allocations",
                "includes_opening_balances": False,
                "allocated_lines": applied,
                "missing_lines": missing_lines,
                "reconciles_to_posted_movement": (
                    sum(Decimal(item["revenue"]) for item in departments.values()) == attributed_revenue
                    and sum(Decimal(item["expenses"]) for item in departments.values()) == attributed_expenses
                ),
                **controls,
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
            entry__hospital_id=hospital_id, account__hospital_id=hospital_id,
            entry__status=JournalEntryStatus.POSTED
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
        cutoff = request.query_params.get("as_of_date")
        if cutoff is not None:
            try:
                requested = date.fromisoformat(cutoff)
            except ValueError as exc:
                raise ValidationError({"as_of_date": "Use YYYY-MM-DD."}) from exc
            if (end and requested != end) or (start and requested < start):
                raise ValidationError({"as_of_date": "Conflicting report dates."})
            end = requested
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
        opening_count = lines.filter(entry__source_system="FR-FIN-OPENING").values("entry_id").distinct().count()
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
            .order_by("account__code")
        )
        totals = {
            "asset": Decimal("0.00"),
            "liability": Decimal("0.00"),
            "equity": Decimal("0.00"),
        }
        from .close_controls import statement_controls

        unclosed_result = Decimal("0.00")
        accounts = []
        for row in rows:
            kind = row["account__account_type"]
            if kind in {"revenue", "expense"}:
                unclosed_result += row["credit"] - row["debit"]
                continue
            if kind not in totals:
                continue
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
                "cumulative_net_result": f"{unclosed_result:.2f}",
                "ledger_difference": f"{totals['asset'] - totals['liability'] - totals['equity'] - unclosed_result:.2f}",
                "accounts": accounts,
                "source": "posted_journal_lines",
                "posted_opening_journals": opening_count,
                **statement_controls(hospital_id, "balance_sheet", {"as_of": as_of.isoformat()},
                    accounts, JournalLine.objects.filter(entry__hospital_id=hospital_id,
                        entry__status="posted", entry__entry_date__lte=as_of),
                    ["Assets differ from liabilities, equity and cumulative result."]
                    if totals["asset"] != totals["liability"] + totals["equity"] + unclosed_result else [],
                    opening=True),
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
    @extend_schema(operation_id="finance_payment_voucher_detail")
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
    @extend_schema(operation_id="finance_contra_voucher_detail")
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
        "GET": [("FR-FIN", "expense_draft", PermissionAction.VIEW)],
        "POST": [
            ("FR-FIN", "expense_draft", PermissionAction.CREATE),
        ],
    }

    def get_permission_department_id(self, request):
        grant_id = getattr(getattr(request, "auth", None), "active_grant_id", None)
        if grant_id is None:
            return None
        grant = (
            active_grants_for_user(request.user)
            .select_related("user_role__department")
            .filter(id=grant_id)
            .first()
        )
        if grant is None or grant.user_role.department_id is None:
            return None
        action = (
            PermissionAction.VIEW
            if request.method.upper() == "GET"
            else PermissionAction.CREATE
        )
        binding = RolePermission.objects.filter(
            role_id=grant.user_role.role_id,
            permission__module_code="FR-FIN",
            permission__resource_code="expense_draft",
            permission__action=action,
        ).first()
        if binding is None or binding.scope_type != ScopeType.DEPARTMENT:
            return None
        return grant.user_role.department_id

    @extend_schema(operation_id="finance_expenses_list", responses={200: dict}, tags=["Finance"])
    def get(self, request):
        hospital_id = self.hospital_id(request)
        queryset = FinanceExpenseDraft.objects.filter(
            hospital_id=hospital_id,
        ).select_related("cost_centre")
        department_id = self.get_permission_department_id(request)
        if department_id is not None:
            queryset = queryset.filter(cost_centre__department_id=department_id)
        start_date, end_date = _get_date_filters(request)
        if start_date:
            queryset = queryset.filter(expense_date__gte=start_date)
        if end_date:
            queryset = queryset.filter(expense_date__lte=end_date)
        cost_centre_id = _uuid_filter(request, "cost_centre_id")
        if cost_centre_id:
            queryset = queryset.filter(cost_centre_id=cost_centre_id)
        requested_status = request.query_params.get("status", "").strip()
        if requested_status:
            if requested_status not in FinanceExpenseDraftStatus.values:
                raise ValidationError({"status": "Select a valid expense status."})
            queryset = queryset.filter(status=requested_status)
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
            department_id = self.get_permission_department_id(request)
            cost_centre_id = serializer.validated_data.get("cost_centre_id")
            if department_id is not None and not FinanceCostCentre.objects.filter(
                id=cost_centre_id,
                hospital_id=hospital_id,
                department_id=department_id,
                is_active=True,
            ).exists():
                raise ValidationError({"cost_centre_id": "Department-scoped users can create expenses only for their assigned department cost centres."})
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
        "GET": [("FR-FIN", "expense_draft", PermissionAction.VIEW)],
        "PATCH": [
            ("FR-FIN", "expense_draft", PermissionAction.UPDATE),
        ],
    }

    def get_permission_department_id(self, request):
        expense_id = self.kwargs.get("expense_id")
        hospital_id = self.permission_hospital_id(request)
        if not expense_id or not hospital_id:
            return None
        expense = FinanceExpenseDraft.objects.filter(
            id=expense_id, hospital_id=hospital_id
        ).select_related("cost_centre").first()
        return (
            expense.cost_centre.department_id
            if expense and expense.cost_centre_id
            else None
        )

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
    @extend_schema(operation_id="finance_expense_detail")
    def get(self, request, expense_id):
        expense = self.get_object(request, expense_id)
        data = dict(FinanceExpenseDraftSerializer(expense).data)
        data["audit_history"] = _draft_voucher_audit_history(
            resource_type="FinanceExpenseDraft",
            voucher_id=expense.id,
        )
        data["approval_attempts"] = FinanceExpenseApprovalAttemptSerializer(
            expense.approval_attempts.prefetch_related("decisions").order_by("attempt_number"),
            many=True,
        ).data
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


class FinanceExpenseEvidencePolicyListCreateView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "expense_evidence_policy", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "expense_evidence_policy", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinanceExpenseEvidencePolicySerializer(many=True)}, tags=["Finance"])
    def get(self, request):
        policies = FinanceExpenseEvidencePolicy.objects.filter(
            hospital_id=self.hospital_id(request)
        ).select_related("category")
        category_id = request.query_params.get("category_id")
        if category_id:
            policies = policies.filter(category_id=category_id)
        return api_success(FinanceExpenseEvidencePolicySerializer(policies, many=True).data, request=request)

    @transaction.atomic
    @extend_schema(request=FinanceExpenseEvidencePolicySerializer, responses={201: FinanceExpenseEvidencePolicySerializer}, tags=["Finance"])
    def post(self, request):
        hospital_id = self.hospital_id(request)
        serializer = FinanceExpenseEvidencePolicySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        category = FinanceExpenseCategory.objects.filter(
            id=serializer.validated_data["category_id"], hospital_id=hospital_id, is_active=True
        ).first()
        if category is None:
            raise ValidationError({"category_id": "Category must be active and belong to this hospital."})
        try:
            policy = FinanceExpenseEvidencePolicy.objects.create(
                hospital_id=hospital_id, category=category,
                evidence_type=serializer.validated_data["evidence_type"],
                is_active=serializer.validated_data.get("is_active", True),
                created_by_id=request.user.id, updated_by_id=request.user.id,
            )
        except IntegrityError as exc:
            raise ValidationError({"evidence_type": "This required evidence rule already exists for the category."}) from exc
        record_audit_event(
            request=request, actor_user=request.user, action="finance.expense_evidence_policy.created",
            module_code="FR-FIN", resource_type="FinanceExpenseEvidencePolicy", resource_id=policy.id,
            after_snapshot={"category_id": str(category.id), "evidence_type": policy.evidence_type, "is_active": policy.is_active},
        )
        return api_success(FinanceExpenseEvidencePolicySerializer(policy).data, request=request, status=status.HTTP_201_CREATED)


class FinanceExpenseEvidencePolicyDetailView(FinanceScopedView):
    permission_map = {"PATCH": [("FR-FIN", "expense_evidence_policy", PermissionAction.CONFIGURE)]}

    @transaction.atomic
    @extend_schema(request=FinanceActiveStateSerializer, responses={200: FinanceExpenseEvidencePolicySerializer}, tags=["Finance"])
    def patch(self, request, policy_id):
        policy = FinanceExpenseEvidencePolicy.objects.filter(
            id=policy_id, hospital_id=self.hospital_id(request)
        ).first()
        if policy is None:
            raise NotFound("Expense evidence policy was not found.")
        if set(request.data) != {"is_active"} or not isinstance(request.data.get("is_active"), bool):
            raise ValidationError({"is_active": "Only activation state can be changed; add a new policy to replace a rule."})
        before = {"is_active": policy.is_active}
        policy.is_active = request.data["is_active"]
        policy.updated_by_id = request.user.id
        policy.save(update_fields=["is_active", "updated_by_id", "updated_at"])
        record_audit_event(
            request=request, actor_user=request.user, action="finance.expense_evidence_policy.updated",
            module_code="FR-FIN", resource_type="FinanceExpenseEvidencePolicy", resource_id=policy.id,
            before_snapshot=before, after_snapshot={"is_active": policy.is_active},
        )
        return api_success(FinanceExpenseEvidencePolicySerializer(policy).data, request=request)


class FinanceExpenseApprovalAuthorityListCreateView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "expense_approval_authority", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "expense_approval_authority", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinanceExpenseApprovalAuthoritySerializer(many=True)}, tags=["Finance"])
    def get(self, request):
        rows = FinanceExpenseApprovalAuthority.objects.filter(
            hospital_id=self.hospital_id(request)
        ).select_related("approver", "department")
        return api_success(FinanceExpenseApprovalAuthoritySerializer(rows, many=True).data, request=request)

    @transaction.atomic
    @extend_schema(request=FinanceExpenseApprovalAuthoritySerializer, responses={201: FinanceAuthorityRequestSerializer}, tags=["Finance"])
    def post(self, request):
        hospital_id = self.hospital_id(request)
        if set(request.data) - {"approver_id", "stage", "department_id", "maximum_amount"}:
            raise ValidationError("Submit only the nominee, stage, department and limit.")
        serializer = FinanceExpenseApprovalAuthoritySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        approver = User.objects.filter(
            id=data["approver_id"], is_active=True, account_state="active", identity_type="staff"
        ).first()
        if approver is None:
            raise ValidationError({"approver_id": "Approver must be an active staff identity."})
        department = data.get("department_id")
        if data["stage"] == FinanceExpenseApprovalStage.DEPARTMENT:
            department = Department.objects.filter(id=department, hospital_id=hospital_id, is_active=True).first()
            if department is None:
                raise ValidationError({"department_id": "Department approver assignment must use an active department in this hospital."})
        else:
            department = None
        if not data.get("is_active", True):
            raise ValidationError("Submit a nomination without an activation override.")
        return _request_authority(request, hospital_id, approver, department, data["stage"],
                                  data["maximum_amount"], "nominate")


def _request_authority(request, hospital, approver, department, stage, amount, action, authority=None):
    User.objects.select_for_update().get(pk=approver.pk)
    if amount <= 0 or approver.pk == request.user.pk:
        raise ValidationError("A positive limit and a different nominee are required.")
    if not active_grants_for_user(approver).filter(user_role__department__hospital_id=hospital).exists():
        raise ValidationError("Nominee needs active access in this hospital.")
    scope = dict(hospital_id=hospital, approver=approver, stage=stage, department=department)
    if authority is None and FinanceExpenseApprovalAuthority.objects.filter(**scope).exists():
        raise ValidationError("Request a change to the existing authority.")
    if FinanceExpenseAuthorityRequest.objects.filter(**scope, status="pending").exists():
        raise ValidationError("A request is already pending.")
    row = FinanceExpenseAuthorityRequest.objects.create(
        **scope, action=action, maximum_amount=amount, authority=authority,
        requested_by_id=request.user.pk, created_by_id=request.user.pk, updated_by_id=request.user.pk,
    )
    return _authority_response(request, row, 201)


def _authority_response(request, row, code):
    data = FinanceAuthorityRequestSerializer(row).data
    record_audit_event(
        request=request, actor_user=request.user, module_code="FR-FIN",
        action=f"finance.expense_authority.{row.status}",
        resource_type="FinanceExpenseAuthorityRequest", resource_id=row.pk,
        after_snapshot={key: str(value) if key in {"authority", "department", "approver"}
                        and value is not None else value for key, value in data.items()},
    )
    return api_success(data, request=request, status=code)


class FinanceExpenseApprovalAuthorityDetailView(FinanceScopedView):
    permission_map = {"PATCH": [("FR-FIN", "expense_approval_authority", PermissionAction.CONFIGURE)]}

    @transaction.atomic
    @extend_schema(request=FinanceExpenseApprovalAuthorityPatchSerializer, responses={201: FinanceAuthorityRequestSerializer})
    def patch(self, request, authority_id):
        hospital = self.hospital_id(request)
        row = FinanceExpenseApprovalAuthority.objects.select_for_update().filter(
            hospital_id=hospital, pk=authority_id
        ).first()
        if not row:
            raise NotFound("Expense approval authority was not found.")
        serializer = FinanceExpenseApprovalAuthorityPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        changes = serializer.validated_data
        if len(changes) != 1 or set(request.data) != set(changes):
            raise ValidationError("Request one change at a time.")
        key, value = next(iter(changes.items()))
        if getattr(row, key) == value:
            raise ValidationError("The requested value is already in effect.")
        action = "change_limit" if key == "maximum_amount" else ("reactivate" if value else "revoke")
        return _request_authority(request, hospital, row.approver, row.department, row.stage,
                                  changes.get("maximum_amount", row.maximum_amount), action, row)


class FinanceAuthorityHistoryView(FinanceScopedView):
    permission_map = {"GET": [("FR-FIN", "expense_approval_authority", PermissionAction.VIEW)]}

    @extend_schema(responses={200: FinanceAuthorityRequestSerializer(many=True)})
    def get(self, request):
        rows = FinanceExpenseAuthorityRequest.objects.filter(hospital_id=self.hospital_id(request))
        return api_success(FinanceAuthorityRequestSerializer(rows, many=True).data, request=request)


class FinanceAuthorityReviewView(FinanceScopedView):
    permission_map = {"POST": [("FR-FIN", "expense_authority_review", PermissionAction.APPROVE)]}
    decision = "approved"

    @transaction.atomic
    @extend_schema(request=FinanceAuthorityDecisionSerializer, responses={200: FinanceAuthorityRequestSerializer})
    def post(self, request, request_id):
        from django.db import connection

        row = FinanceExpenseAuthorityRequest.objects.select_for_update().filter(
            pk=request_id, hospital_id=self.hospital_id(request)
        ).first()
        if not row:
            raise NotFound("Authority request was not found.")
        if request.user.pk in {row.approver_id, row.requested_by_id}:
            raise PermissionDenied("Independent review is required.")
        if row.status != "pending":
            raise ValidationError("Request has already been reviewed.")
        payload = FinanceAuthorityDecisionSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        reason = payload.validated_data.get("reason", "")
        if self.decision == "rejected" and not reason:
            raise ValidationError({"reason": "A rejection reason is required."})
        row.status = self.decision
        row.reviewed_by_id = row.updated_by_id = request.user.pk
        row.reviewed_at = timezone.now()
        row.review_reason = reason
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('nextcare.finance.expense_authority_review', %s, true)",
                           [f"{row.pk}:{row.status}"])
        row.save()
        FinanceExpenseAuthorityReview.objects.create(
            request=row, decision=row.status, reviewer_id=request.user.pk, reason=reason,
            reviewed_at=row.reviewed_at, created_by_id=request.user.pk, updated_by_id=request.user.pk,
        )
        # FIN-022: an independent decision alone does not authorize activation.
        return _authority_response(request, row, 200)


class FinanceAuthorityRejectView(FinanceAuthorityReviewView):
    permission_map = {"POST": [("FR-FIN", "expense_authority_review", PermissionAction.REJECT)]}
    decision = "rejected"


class FinanceExpenseApprovalQueueView(FinanceScopedView):
    permission_map = {"GET": [("FR-FIN", "expense_approval", PermissionAction.VIEW)]}

    @extend_schema(responses={200: dict}, tags=["Finance"])
    def get(self, request):
        hospital_id = self.hospital_id(request)
        authorities = effective_authorities().filter(
            hospital_id=hospital_id, approver_id=request.user.id, is_active=True
        )
        department_authorities = list(authorities.filter(stage=FinanceExpenseApprovalStage.DEPARTMENT).values("department_id", "maximum_amount"))
        finance_limits = list(authorities.filter(stage=FinanceExpenseApprovalStage.FINANCE, department__isnull=True).values_list("maximum_amount", flat=True))
        rows = FinanceExpenseDraft.objects.filter(hospital_id=hospital_id).select_related("cost_centre__department")
        department_rows = Q(pk__in=[])
        for authority in department_authorities:
            department_rows |= Q(
                status=FinanceExpenseDraftStatus.SUBMITTED,
                cost_centre__department_id=authority["department_id"],
                amount__lte=authority["maximum_amount"],
            )
        finance_rows = Q(pk__in=[])
        for limit in finance_limits:
            finance_rows |= Q(status=FinanceExpenseDraftStatus.DEPARTMENT_APPROVED, amount__lte=limit)
        rows = rows.filter(department_rows | finance_rows).order_by("expense_date", "created_at")
        page = NextCarePageNumberPagination()
        page_rows = page.paginate_queryset(rows, request, view=self)
        return page.get_paginated_response(FinanceExpenseDraftSerializer(page_rows, many=True).data)


class FinanceExpenseSubmitView(FinanceScopedView):
    permission_map = {"POST": [("FR-FIN", "expense_approval", PermissionAction.SUBMIT)]}

    @extend_schema(request=None, responses={200: FinanceExpenseDraftSerializer}, tags=["Finance"])
    def post(self, request, expense_id):
        expense = submit_expense(
            hospital_id=self.hospital_id(request), expense_id=expense_id,
            actor=request.user, request=request,
        )
        return api_success(FinanceExpenseDraftSerializer(expense).data, request=request)


class FinanceExpenseSubmitWithEvidenceExceptionView(FinanceScopedView):
    permission_map = {"POST": [("FR-FIN", "expense_approval", PermissionAction.SUBMIT)]}

    @extend_schema(request=FinanceEvidenceExceptionRequestSerializer, responses={200: FinanceExpenseDraftSerializer}, tags=["Finance"])
    def post(self, request, expense_id):
        from apps.iam.permissions import check_portal_permission

        # PortalPermission treats entries in a list as alternatives. Require both.
        check_portal_permission(
            request, required_permissions=[("FR-FIN", "expense_evidence_exception", PermissionAction.APPROVE)],
            allowed_workspaces=self.allowed_workspaces, audit_module_code="FR-FIN",
        )
        serializer = FinanceEvidenceExceptionRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data.get("reason", "").strip()
        expense = submit_expense(
            hospital_id=self.hospital_id(request), expense_id=expense_id,
            actor=request.user, request=request, evidence_exception_reason=reason,
        )
        return api_success(FinanceExpenseDraftSerializer(expense).data, request=request)


class FinanceExpenseDecisionView(FinanceScopedView):
    permission_map = {"POST": [("FR-FIN", "expense_approval", PermissionAction.APPROVE)]}

    def get_permission_department_id(self, request):
        expense_id = self.kwargs.get("expense_id")
        hospital_id = self.permission_hospital_id(request)
        if not expense_id or not hospital_id:
            return None
        expense = FinanceExpenseDraft.objects.filter(id=expense_id, hospital_id=hospital_id).select_related("cost_centre").first()
        if expense and expense.status == FinanceExpenseDraftStatus.SUBMITTED and expense.cost_centre_id:
            return expense.cost_centre.department_id
        return None

    @extend_schema(request=FinanceExpenseDecisionRequestSerializer, responses={200: FinanceExpenseDraftSerializer}, tags=["Finance"])
    def post(self, request, expense_id):
        serializer = FinanceExpenseDecisionRequestSerializer(data=request.data, context={"decision": "approved"})
        serializer.is_valid(raise_exception=True)
        expense = decide_expense(
            hospital_id=self.hospital_id(request), expense_id=expense_id,
            actor=request.user, stage=serializer.validated_data["stage"],
            decision=FinanceExpenseDecision.APPROVED,
            reason=serializer.validated_data.get("reason", ""), request=request,
        )
        return api_success(FinanceExpenseDraftSerializer(expense).data, request=request)


class FinanceExpenseRejectionView(FinanceScopedView):
    permission_map = {"POST": [("FR-FIN", "expense_approval", PermissionAction.REJECT)]}

    def get_permission_department_id(self, request):
        expense_id = self.kwargs.get("expense_id")
        hospital_id = self.permission_hospital_id(request)
        if not expense_id or not hospital_id:
            return None
        expense = FinanceExpenseDraft.objects.filter(
            id=expense_id, hospital_id=hospital_id
        ).select_related("cost_centre").first()
        if expense and expense.status == FinanceExpenseDraftStatus.SUBMITTED and expense.cost_centre_id:
            return expense.cost_centre.department_id
        return None

    @extend_schema(request=FinanceExpenseDecisionRequestSerializer, responses={200: FinanceExpenseDraftSerializer}, tags=["Finance"])
    def post(self, request, expense_id):
        serializer = FinanceExpenseDecisionRequestSerializer(data=request.data, context={"decision": "rejected"})
        serializer.is_valid(raise_exception=True)
        expense = decide_expense(
            hospital_id=self.hospital_id(request), expense_id=expense_id,
            actor=request.user, stage=serializer.validated_data["stage"],
            decision=FinanceExpenseDecision.REJECTED,
            reason=serializer.validated_data["reason"], request=request,
        )
        return api_success(FinanceExpenseDraftSerializer(expense).data, request=request)


class FinanceExpensePaymentSubmitView(FinanceScopedView):
    permission_map = {"POST": [("FR-FIN", "expense_approval", PermissionAction.SUBMIT)]}

    @extend_schema(request=FinanceVoucherSubmitSerializer, responses={200: JournalEntrySerializer}, tags=["Finance"])
    def post(self, request, expense_id):
        payload = FinanceVoucherSubmitSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        for field in ("debit_account_id", "credit_account_id"):
            if not payload.validated_data.get(field):
                raise ValidationError({field: "Select the expense account and settlement cash/bank account."})
        entry = submit_approved_expense_for_payment(
            hospital_id=self.hospital_id(request), expense_id=expense_id,
            actor=request.user, request=request,
            debit_account_id=payload.validated_data["debit_account_id"],
            credit_account_id=payload.validated_data["credit_account_id"],
        )
        return api_success(JournalEntrySerializer(entry).data, request=request)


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
    @extend_schema(operation_id="finance_receipt_vouchers_list")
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
    @extend_schema(operation_id="finance_receipt_voucher_detail")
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
            linked_active_fund = FinancePettyCashFund.objects.filter(
                hospital_id=account.hospital_id,
                ledger_account=account,
                is_active=True,
            ).exists()
            if linked_active_fund and (
                serializer.validated_data.get("is_active", account.is_active)
                is False
                or serializer.validated_data.get(
                    "is_postable", account.is_postable
                )
                is False
            ):
                raise ValidationError(
                    {
                        "is_active": "Deactivate or reassign active petty cash funds before disabling their ledger account."
                    }
                )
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
    permission_map = {
        "POST": [("FR-FIN", "period_close", PermissionAction.APPROVE)]
    }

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


class FinanceOpeningBalanceSubmitView(FinanceScopedView):
    audit_resource_type = "JournalEntry"
    permission_map = {"POST": [("FR-FIN", "journal_entry", PermissionAction.CREATE)]}

    @extend_schema(request=FinanceOpeningBalanceSerializer, responses={200: JournalEntrySerializer}, tags=["Finance"])
    def post(self, request):
        payload = FinanceOpeningBalanceSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        entry = submit_opening_balances(
            hospital_id=self.hospital_id(request), actor=request.user,
            request=request, data=payload.validated_data,
        )
        return api_success(JournalEntrySerializer(entry).data, request=request)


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
        if "billing_event" in request.data:
            from .billing_intake import prepare_journal

            entry = prepare_journal(self.hospital_id(request), request)
            return api_success(JournalEntrySerializer(entry).data, request=request)
        serializer = JournalEntryCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get("source_system") == "FR-FIN-ADJUSTMENT":
            raise ValidationError(
                {"source_system": "Use the dedicated adjustment workflow."}
            )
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


class FinanceAdjustmentListCreateView(FinanceScopedView):
    """Create adjustment drafts that use the journal approval and posting gates."""

    audit_resource_type = "FinanceAdjustment"
    permission_map = {
        "GET": [("FR-FIN", "journal_entry", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "journal_entry", PermissionAction.CREATE)],
    }

    @extend_schema(responses={200: JournalEntrySerializer(many=True)})
    def get(self, request):
        rows = JournalEntry.objects.filter(
            hospital_id=self.hospital_id(request),
            source_system="FR-FIN-ADJUSTMENT",
        ).prefetch_related("lines__account")
        page = NextCarePageNumberPagination()
        page_rows = page.paginate_queryset(rows, request, view=self)
        return page.get_paginated_response(
            JournalEntrySerializer(page_rows, many=True).data
        )

    @extend_schema(
        request=FinanceAdjustmentCreateSerializer,
        responses={201: JournalEntrySerializer, 400: dict, 403: dict, 404: dict},
    )
    def post(self, request):
        serializer = FinanceAdjustmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = dict(serializer.validated_data)
        reason = values.pop("adjustment_reason")
        original_id = values.pop("original_entry_id", None)
        hospital_id = self.hospital_id(request)
        original_reference = ""
        if original_id is not None:
            original = JournalEntry.objects.filter(
                id=original_id,
                hospital_id=hospital_id,
                status=JournalEntryStatus.POSTED,
            ).first()
            if original is None:
                raise NotFound("Original posted journal was not found in this hospital.")
            original_reference = f" Original posted journal {original.entry_number}."
        values["source_system"] = "FR-FIN-ADJUSTMENT"
        values["description"] = (
            f"Adjustment {values['source_reference']}: {reason}.{original_reference} "
            f"{values['description']}"
        )[:500]
        entry = create_journal_entry(
            hospital_id=hospital_id,
            actor=request.user,
            request=request,
            data=values,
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
        adjustment = JournalEntry.objects.filter(
            id=entry_id,
            hospital_id=self.hospital_id(request),
            source_system="FR-FIN-ADJUSTMENT",
        ).exists()
        if request.data.get("source_system") == "FR-FIN-ADJUSTMENT":
            raise ValidationError(
                {"source_system": "Use the dedicated adjustment workflow."}
            )
        if adjustment and {"source_system", "source_reference"}.intersection(
            request.data
        ):
            raise ValidationError(
                {"adjustment": "Adjustment source and reference cannot be changed."}
            )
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
        cutoff = _opening_cutoff(request, hospital_id)
        movement = Q()
        opening = Q(pk__isnull=True)
        if cutoff:
            prior = JournalLine.objects.filter(
                entry__hospital_id=hospital_id, entry__status=JournalEntryStatus.POSTED,
                entry__entry_date__lt=cutoff,
            )
            if account_type:
                prior = prior.filter(account__account_type=account_type)
            qs = qs | prior
            movement = Q(entry__entry_date__gte=cutoff)
            opening = Q(entry__entry_date__lt=cutoff)
        rows = (
            qs.values(
                "account_id",
                "account__code",
                "account__name",
                "account__account_type",
                "account__normal_balance",
            )
            .annotate(
                opening=Sum(F("debit") - F("credit"), filter=opening, default=Decimal("0.00")),
                debit=Coalesce(
                    Sum("debit", filter=movement),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                ),
                credit=Coalesce(
                    Sum("credit", filter=movement),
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
            initial = row["opening"]
            closing = initial + debit - credit
            normal_balance = closing if normal_debit else -closing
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
                    "opening_debit": f"{max(initial, 0):.2f}",
                    "opening_credit": f"{max(-initial, 0):.2f}",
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
                "Opening debit",
                "Opening credit",
                "Debit",
                "Credit",
                "Debit balance",
                "Credit balance",
            ]
        )
        for row in data["accounts"]:
            writer.writerow(
                [
                    *[("'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value)
                      for value in (row["account_code"], row["account_name"])],
                    row["opening_debit"],
                    row["opening_credit"],
                    row["debit"],
                    row["credit"],
                    row["debit_balance"],
                    row["credit_balance"],
                ]
            )
        writer.writerow(
            ["TOTAL", "", "", "", "", "", data["total_debit"], data["total_credit"]]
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

    @staticmethod
    def _csv(lines, opening_balance):
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(["Date", "Journal", "Source", "Reference", "Reversal of",
                         "Description", "Debit", "Credit", "Running balance", "Journal ID", "Line ID"])
        yield output.getvalue()
        for line in lines.iterator(chunk_size=500):
            output.seek(0)
            output.truncate()
            entry = line.entry
            values = [entry.entry_date, entry.entry_number, entry.source_system,
                      entry.source_reference, entry.reversal_of_id, line.description or entry.description]
            writer.writerow([
                *[("'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                   else value) for value in values],
                line.debit, line.credit, f"{opening_balance + line.running:.2f}", entry.pk, line.pk,
            ])
            yield output.getvalue()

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
        history = qs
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
        start_date = _opening_cutoff(request, hospital_id)
        if start_date:
            signed_movement = _signed_movement_expression()
            opening_balance = history.filter(entry__entry_date__lt=start_date).annotate(
                movement=signed_movement
            ).aggregate(total=Sum("movement"))["total"] or Decimal("0.00")
            qs = qs.filter(entry__entry_date__gte=start_date)
        if end_date:
            qs = qs.filter(entry__entry_date__lte=end_date)
        qs = qs.annotate(movement=_signed_movement_expression())
        totals = qs.aggregate(total=Sum("movement"), debit=Sum("debit"), credit=Sum("credit"))
        total_movement = totals["total"] or Decimal("0.00")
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
        if request.query_params.get("export") == "csv":
            from apps.iam.permissions import check_portal_permission

            check_portal_permission(
                request, required_permissions=[("FR-FIN", "report", PermissionAction.EXPORT)],
                allowed_workspaces=self.allowed_workspaces, audit_module_code="FR-FIN",
            )
            record_audit_event(
                request=request, actor_user=request.user, module_code="FR-FIN",
                resource_type="FinanceAccount", resource_id=account.id,
                action="finance.ledger.export_requested",
                after_snapshot={"start": str(start_date or ""), "end": str(end_date or ""),
                                "period": period_id, "year": fiscal_year_id, "reference": journal_reference},
            )
            response = StreamingHttpResponse(self._csv(qs, opening_balance), content_type="text/csv; charset=utf-8")
            response["Content-Disposition"] = f'attachment; filename="ledger-{account.pk}.csv"'
            response["Cache-Control"] = "private, no-store"
            return response
        page = NextCarePageNumberPagination()
        page_rows = page.paginate_queryset(qs, request, view=self)
        rows = [
            {
                "line_id": line.id,
                "entry_id": line.entry_id,
                "entry_number": line.entry.entry_number,
                "source_system": line.entry.source_system,
                "source_reference": line.entry.source_reference,
                "reversal_of": line.entry.reversal_of_id,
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
                "total_debit": f"{totals['debit'] or 0:.2f}",
                "total_credit": f"{totals['credit'] or 0:.2f}",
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


class FinancePettyCashPermissionScopeMixin:
    """Resolve department scope from a fund or its submitted cost centre."""

    def get_permission_department_id(self, request):
        grant_id = getattr(getattr(request, "auth", None), "active_grant_id", None)
        hospital_id = self.permission_hospital_id(request)
        permission_map = getattr(self, "permission_map", {})
        required = permission_map.get(request.method.upper(), [])
        if grant_id is None or hospital_id is None or len(required) != 1:
            return None
        module_code, resource_code, action = required[0]
        grant = (
            active_grants_for_user(request.user)
            .select_related("user_role__department")
            .filter(id=grant_id)
            .first()
        )
        if grant is None:
            return None
        binding = RolePermission.objects.filter(
            role_id=grant.user_role.role_id,
            permission__module_code=module_code,
            permission__resource_code=resource_code,
            permission__action=action,
        ).first()
        if binding is None or binding.scope_type != ScopeType.DEPARTMENT:
            return None

        fund_id = self.kwargs.get("fund_id")
        if fund_id:
            fund = FinancePettyCashFund.objects.filter(
                id=fund_id, hospital_id=hospital_id
            ).select_related("cost_centre").first()
            return (
                fund.cost_centre.department_id
                if fund and fund.cost_centre_id
                else None
            )
        if resource_code == "petty_cash_fund" and request.method.upper() == "POST":
            cost_centre_id = request.data.get("cost_centre")
            if cost_centre_id:
                try:
                    cost_centre_id = UUID(str(cost_centre_id))
                except (TypeError, ValueError) as exc:
                    raise ValidationError(
                        {"cost_centre": "Use a valid UUID."}
                    ) from exc
                return FinanceCostCentre.objects.filter(
                    id=cost_centre_id, hospital_id=hospital_id
                ).values_list("department_id", flat=True).first()
            return None
        return grant.user_role.department_id


class FinancePettyCashFundListCreateView(
    FinancePettyCashPermissionScopeMixin, FinanceScopedView
):
    audit_resource_type = "FinancePettyCashFund"
    permission_map = {
        "GET": [("FR-FIN", "petty_cash_fund", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "petty_cash_fund", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinancePettyCashFundSerializer(many=True)}, tags=["Finance"])
    def get(self, request):
        qs = FinancePettyCashFund.objects.filter(hospital_id=self.hospital_id(request)).select_related(
            "ledger_account", "cost_centre"
        )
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
        department_id = self.get_permission_department_id(request)
        cost_centre = serializer.validated_data.get("cost_centre")
        if department_id is not None and (
            cost_centre is None or cost_centre.department_id != department_id
        ):
            raise PermissionDenied(
                "Department-scoped users must assign the fund to their own department cost centre."
            )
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
                    after_snapshot={
                        "code": fund.code,
                        "name": fund.name,
                        "cash_account_id": str(fund.ledger_account_id) if fund.ledger_account_id else None,
                        "cost_centre_id": str(fund.cost_centre_id) if fund.cost_centre_id else None,
                        "is_active": fund.is_active,
                    },
                )
        except IntegrityError as exc:
            raise ValidationError({"code": "Fund code already exists."}) from exc
        return api_success(
            FinancePettyCashFundSerializer(fund).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class FinancePettyCashFundDetailView(
    FinancePettyCashPermissionScopeMixin, FinanceScopedView
):
    audit_resource_type = "FinancePettyCashFund"
    permission_map = {
        "GET": [("FR-FIN", "petty_cash_fund", PermissionAction.VIEW)],
        "PATCH": [("FR-FIN", "petty_cash_fund", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinancePettyCashFundSerializer}, tags=["Finance"])
    def get(self, request, fund_id):
        fund = FinancePettyCashFund.objects.select_related("ledger_account", "cost_centre").filter(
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
                before = {
                    "code": fund.code,
                    "name": fund.name,
                    "cash_account_id": str(fund.ledger_account_id) if fund.ledger_account_id else None,
                    "cost_centre_id": str(fund.cost_centre_id) if fund.cost_centre_id else None,
                    "is_active": fund.is_active,
                }
                serializer = FinancePettyCashFundSerializer(
                    fund,
                    data=request.data,
                    partial=True,
                    context={"hospital_id": self.hospital_id(request)},
                )
                serializer.is_valid(raise_exception=True)
                department_id = self.get_permission_department_id(request)
                cost_centre = serializer.validated_data.get(
                    "cost_centre", fund.cost_centre
                )
                if department_id is not None and (
                    cost_centre is None or cost_centre.department_id != department_id
                ):
                    raise PermissionDenied(
                        "Department-scoped users may only keep the fund under their own department cost centre."
                    )
                resulting_active = serializer.validated_data.get(
                    "is_active", fund.is_active
                )
                ledger_account = serializer.validated_data.get(
                    "ledger_account", fund.ledger_account
                )
                if resulting_active and ledger_account is not None and (
                    not ledger_account.is_active
                    or not ledger_account.is_postable
                    or ledger_account.account_type != "asset"
                ):
                    raise ValidationError(
                        {
                            "ledger_account": "An active petty cash fund requires an active postable asset account."
                        }
                    )
                if resulting_active and cost_centre is not None and not cost_centre.is_active:
                    raise ValidationError(
                        {
                            "cost_centre": "An active petty cash fund requires an active cost centre."
                        }
                    )
                fund = serializer.save(updated_by_id=request.user.id)
                record_audit_event(
                    request=request,
                    actor_user=request.user,
                    action="finance.petty_cash_fund.updated",
                    module_code="FR-FIN",
                    resource_type="FinancePettyCashFund",
                    resource_id=fund.id,
                    before_snapshot=before,
                    after_snapshot={
                        "code": fund.code,
                        "name": fund.name,
                        "cash_account_id": str(fund.ledger_account_id) if fund.ledger_account_id else None,
                        "cost_centre_id": str(fund.cost_centre_id) if fund.cost_centre_id else None,
                        "is_active": fund.is_active,
                    },
                )
        except IntegrityError as exc:
            raise ValidationError({"code": "Fund code already exists."}) from exc
        return api_success(FinancePettyCashFundSerializer(fund).data, request=request)


class FinancePettyCashCustodianView(FinanceScopedView):
    audit_resource_type = "FinancePettyCashCustodianAssignment"
    permission_map = {
        "GET": [("FR-FIN", "petty_cash_custodian", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "petty_cash_custodian", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinancePettyCashCustodianAssignmentSerializer(many=True)}, tags=["Finance"])
    def get(self, request, fund_id):
        hospital_id = self.hospital_id(request)
        if not FinancePettyCashFund.objects.filter(id=fund_id, hospital_id=hospital_id).exists():
            raise NotFound("Petty cash fund was not found.")
        assignments = FinancePettyCashCustodianAssignment.objects.filter(
            fund_id=fund_id, fund__hospital_id=hospital_id
        ).select_related("custodian")
        return api_success(FinancePettyCashCustodianAssignmentSerializer(assignments, many=True).data, request=request)

    @extend_schema(request=FinancePettyCashCustodianAssignRequestSerializer, responses={201: FinancePettyCashCustodianAssignmentSerializer}, tags=["Finance"])
    def post(self, request, fund_id):
        hospital_id = self.hospital_id(request)
        payload = FinancePettyCashCustodianAssignRequestSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        custodian_id = payload.validated_data["custodian_id"]
        from apps.iam.services import active_grants_for_user

        with transaction.atomic():
            fund = FinancePettyCashFund.objects.select_for_update().filter(
                id=fund_id, hospital_id=hospital_id, is_active=True
            ).first()
            if fund is None:
                raise NotFound("Active petty cash fund was not found.")
            custodian = User.objects.filter(id=custodian_id, is_active=True).first()
            if custodian is None:
                raise ValidationError({"custodian_id": "An active staff user is required."})
            same_hospital_finance_grant = False
            for grant in active_grants_for_user(custodian).filter(workspace__slug="finance"):
                try:
                    if hospital_id_for_grant(grant) == hospital_id:
                        same_hospital_finance_grant = True
                        break
                except Exception:
                    continue
            if not same_hospital_finance_grant:
                raise ValidationError({"custodian_id": "Custodian must have active Finance workspace access in this hospital."})
            if FinancePettyCashCustodianAssignment.objects.filter(fund=fund, revoked_at__isnull=True).exists():
                raise ValidationError({"fund_id": "Revoke the current custodian before assigning another."})
            assignment = FinancePettyCashCustodianAssignment.objects.create(
                hospital_id=hospital_id,
                fund=fund,
                custodian=custodian,
                assigned_by_id=request.user.id,
                created_by_id=request.user.id,
                updated_by_id=request.user.id,
            )
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.petty_cash_custodian.assigned",
                module_code="FR-FIN",
                resource_type=self.audit_resource_type,
                resource_id=assignment.id,
                after_snapshot={"fund_id": str(fund.id), "custodian_id": str(custodian.id)},
            )
        return api_success(FinancePettyCashCustodianAssignmentSerializer(assignment).data, request=request, status=status.HTTP_201_CREATED)


class FinancePettyCashCustodianRevokeView(FinanceScopedView):
    permission_map = {"POST": [("FR-FIN", "petty_cash_custodian", PermissionAction.CONFIGURE)]}

    @extend_schema(request=FinancePettyCashCustodianRevokeRequestSerializer, responses={200: FinancePettyCashCustodianAssignmentSerializer}, tags=["Finance"])
    def post(self, request, fund_id, assignment_id):
        hospital_id = self.hospital_id(request)
        payload = FinancePettyCashCustodianRevokeRequestSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        with transaction.atomic():
            assignment = FinancePettyCashCustodianAssignment.objects.select_for_update().select_related("custodian").filter(
                id=assignment_id, fund_id=fund_id, fund__hospital_id=hospital_id
            ).first()
            if assignment is None:
                raise NotFound("Custodian assignment was not found.")
            if assignment.revoked_at is not None:
                raise ValidationError({"assignment_id": "Custodian assignment was already revoked."})
            assignment.revoked_at = timezone.now()
            assignment.revoked_by_id = request.user.id
            assignment.revoke_reason = payload.validated_data["reason"]
            assignment.is_active = False
            assignment.updated_by_id = request.user.id
            assignment.save(update_fields=["revoked_at", "revoked_by_id", "revoke_reason", "is_active", "updated_by_id", "updated_at"])
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="finance.petty_cash_custodian.revoked",
                module_code="FR-FIN",
                resource_type="FinancePettyCashCustodianAssignment",
                resource_id=assignment.id,
                before_snapshot={"revoked_at": None},
                after_snapshot={"revoked_at": assignment.revoked_at.isoformat(), "reason": assignment.revoke_reason},
            )
        return api_success(FinancePettyCashCustodianAssignmentSerializer(assignment).data, request=request)


class FinancePettyCashTransactionListCreateView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "petty_cash_transaction", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "petty_cash_transaction", PermissionAction.CREATE)],
    }

    @extend_schema(responses={200: FinancePettyCashTransactionSerializer(many=True)}, tags=["Finance"])
    def get(self, request):
        qs = FinancePettyCashTransaction.objects.filter(
            hospital_id=self.hospital_id(request)
        ).select_related("fund", "debit_account", "credit_account", "journal_entry")
        fund_id = request.query_params.get("fund_id")
        status_filter = request.query_params.get("status")
        if fund_id:
            qs = qs.filter(fund_id=fund_id)
        if status_filter:
            if status_filter not in FinancePettyCashTransactionStatus.values:
                raise ValidationError({"status": "Unknown petty-cash transaction status."})
            qs = qs.filter(status=status_filter)
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(
                Q(transaction_number__icontains=search)
                | Q(payee_or_source__icontains=search)
                | Q(reference_number__icontains=search)
            )
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(FinancePettyCashTransactionSerializer(rows, many=True).data)

    @extend_schema(request=FinancePettyCashTransactionSerializer, responses={201: FinancePettyCashTransactionSerializer})
    def post(self, request):
        serializer = FinancePettyCashTransactionSerializer(
            data=request.data, context={"hospital_id": self.hospital_id(request)}
        )
        serializer.is_valid(raise_exception=True)
        row = create_petty_cash_transaction(
            hospital_id=self.hospital_id(request), actor=request.user,
            request=request, data=serializer.validated_data,
        )
        return api_success(FinancePettyCashTransactionSerializer(row).data, request=request, status=status.HTTP_201_CREATED)


class FinancePettyCashTransactionDetailView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "petty_cash_transaction", PermissionAction.VIEW)],
        "PATCH": [("FR-FIN", "petty_cash_transaction", PermissionAction.UPDATE)],
    }

    def get_object(self, request, transaction_id):
        row = FinancePettyCashTransaction.objects.select_related(
            "fund", "debit_account", "credit_account", "journal_entry"
        ).filter(id=transaction_id, hospital_id=self.hospital_id(request)).first()
        if row is None:
            raise NotFound("Petty-cash transaction was not found.")
        return row

    @extend_schema(responses={200: FinancePettyCashTransactionSerializer}, tags=["Finance"])
    def get(self, request, transaction_id):
        return api_success(FinancePettyCashTransactionSerializer(self.get_object(request, transaction_id)).data, request=request)

    @extend_schema(request=FinancePettyCashTransactionSerializer, responses={200: FinancePettyCashTransactionSerializer}, tags=["Finance"])
    def patch(self, request, transaction_id):
        row = self.get_object(request, transaction_id)
        if row.status != FinancePettyCashTransactionStatus.DRAFT:
            raise ValidationError({"status": "Only draft transactions can be edited."})
        serializer = FinancePettyCashTransactionSerializer(
            row, data=request.data, partial=True,
            context={"hospital_id": self.hospital_id(request)},
        )
        serializer.is_valid(raise_exception=True)
        before = {"transaction_number": row.transaction_number, "amount": str(row.amount), "status": row.status}
        updated = serializer.save(updated_by_id=request.user.id)
        record_audit_event(
            request=request, actor_user=request.user, action="finance.petty_cash_transaction.updated",
            module_code="FR-FIN", resource_type="FinancePettyCashTransaction", resource_id=updated.id,
            before_snapshot=before,
            after_snapshot={"transaction_number": updated.transaction_number, "amount": str(updated.amount), "status": updated.status},
        )
        return api_success(FinancePettyCashTransactionSerializer(updated).data, request=request)


class FinancePettyCashTransactionActionView(FinanceScopedView):
    permission_map = {"POST": []}

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: FinancePettyCashTransactionSerializer}, tags=["Finance"])
    def post(self, request, transaction_id, action):
        permission_action = {
            "submit": PermissionAction.SUBMIT,
            "approve": PermissionAction.APPROVE,
            "reject": PermissionAction.REJECT,
            "post": PermissionAction.RELEASE,
        }.get(action)
        if permission_action is None:
            raise NotFound("Petty-cash action was not found.")
        from apps.iam.permissions import check_portal_permission

        check_portal_permission(
            request,
            required_permissions=[("FR-FIN", "petty_cash_transaction", permission_action)],
            allowed_workspaces=["finance"], audit_module_code="FR-FIN",
            audit_resource_type="FinancePettyCashTransaction",
        )
        hospital_id = self.hospital_id(request)
        if action == "submit":
            row = submit_petty_cash_transaction(hospital_id=hospital_id, transaction_id=transaction_id, actor=request.user, request=request)
        elif action in ("approve", "reject"):
            payload = FinancePettyCashReconciliationDecisionSerializer(data=request.data)
            payload.is_valid(raise_exception=True)
            if payload.validated_data["decision"] != action:
                raise ValidationError({"decision": "Decision must match the requested action."})
            row = decide_petty_cash_transaction(
                hospital_id=hospital_id, transaction_id=transaction_id, actor=request.user,
                request=request, decision=action, reason=payload.validated_data.get("reason", ""),
            )
        else:
            row = post_petty_cash_transaction(hospital_id=hospital_id, transaction_id=transaction_id, actor=request.user, request=request)
        return api_success(FinancePettyCashTransactionSerializer(row).data, request=request)


class FinancePettyCashReconciliationListCreateView(FinanceScopedView):
    permission_map = {
        "GET": [("FR-FIN", "petty_cash_reconciliation", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "petty_cash_reconciliation", PermissionAction.CREATE)],
    }

    @extend_schema(responses={200: FinancePettyCashReconciliationSerializer(many=True)}, tags=["Finance"])
    def get(self, request):
        qs = FinancePettyCashReconciliation.objects.filter(
            hospital_id=self.hospital_id(request)
        ).select_related("fund")
        fund_id = request.query_params.get("fund_id")
        if fund_id:
            qs = qs.filter(fund_id=fund_id)
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(FinancePettyCashReconciliationSerializer(rows, many=True).data)

    @extend_schema(request=FinancePettyCashReconciliationCreateSerializer, responses={201: FinancePettyCashReconciliationSerializer})
    def post(self, request):
        payload = FinancePettyCashReconciliationCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        row = create_petty_cash_reconciliation(
            hospital_id=self.hospital_id(request), fund_id=payload.validated_data.pop("fund_id"),
            actor=request.user, request=request, **payload.validated_data,
        )
        return api_success(FinancePettyCashReconciliationSerializer(row).data, request=request, status=status.HTTP_201_CREATED)


class FinancePettyCashReconciliationDetailView(FinanceScopedView):
    permission_map = {"POST": []}

    @extend_schema(request=FinancePettyCashReconciliationDecisionSerializer, responses={200: FinancePettyCashReconciliationSerializer}, tags=["Finance"])
    def post(self, request, reconciliation_id, action):
        if action not in ("approve", "reject"):
            raise NotFound("Petty-cash reconciliation action was not found.")
        from apps.iam.permissions import check_portal_permission

        check_portal_permission(
            request,
            required_permissions=[("FR-FIN", "petty_cash_reconciliation", PermissionAction.APPROVE if action == "approve" else PermissionAction.REJECT)],
            allowed_workspaces=["finance"], audit_module_code="FR-FIN",
            audit_resource_type="FinancePettyCashReconciliation",
        )
        payload = FinancePettyCashReconciliationDecisionSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        if payload.validated_data["decision"] != action:
            raise ValidationError({"decision": "Decision must match the requested action."})
        row = decide_petty_cash_reconciliation(
            hospital_id=self.hospital_id(request), reconciliation_id=reconciliation_id,
            actor=request.user, request=request, decision=action,
            reason=payload.validated_data.get("reason", ""),
        )
        return api_success(FinancePettyCashReconciliationSerializer(row).data, request=request)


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
            linked_active_fund = FinancePettyCashFund.objects.filter(
                hospital_id=cost_centre.hospital_id,
                cost_centre=cost_centre,
                is_active=True,
            ).exists()
            new_department = serializer.validated_data.get(
                "department", cost_centre.department
            )
            if linked_active_fund and (
                serializer.validated_data.get("is_active", cost_centre.is_active)
                is False
                or getattr(new_department, "id", None) != cost_centre.department_id
            ):
                raise ValidationError(
                    {
                        "is_active": "Deactivate or reassign active petty cash funds before disabling or changing their cost-centre department."
                    }
                )
            before = {
                "code": cost_centre.code,
                "name": cost_centre.name,
                "department": str(cost_centre.department_id) if cost_centre.department_id else None,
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
                    "department": str(cost_centre.department_id) if cost_centre.department_id else None,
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
                "column_mapping": row.column_mapping,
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
            column_mapping={
                **{key: request.data.get("column_" + key, "")
                   for key in ("date", "reference", "description", "debit", "credit")},
                "delimiter": request.data.get("delimiter", "comma"),
                "date_format": request.data.get("date_format", "iso"),
            },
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
            previous_line_id=serializer.validated_data.get("previous_line_id"),
            reason=serializer.validated_data.get("reason", ""),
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
            expected_line_id=serializer.validated_data.get("expected_line_id"),
            hospital_id=self.hospital_id(request),
            statement_line_id=statement_line_id,
            actor=request.user,
            reason=serializer.validated_data["reason"],
            request=request,
        )
        return api_success(
            FinanceBankStatementLineSerializer(line).data, request=request
        )


class InventoryEventReviewView(FinanceScopedView):
    audit_resource_type = "IntegrationOutbox"
    required_permissions = [("FR-FIN", "report", PermissionAction.VIEW)]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        from .inventory_review import inventory_review

        try:
            page = int(request.query_params.get("page", "1"))
            if not 1 <= page <= 1000000:
                raise ValueError
        except ValueError as exc:
            raise ValidationError({"page": "Enter a positive page number up to 1000000."}) from exc
        return api_success(inventory_review(self.hospital_id(request), offset=(page - 1) * 25), request=request)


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
            enabled = data.get("is_active", False)
            if enabled and not mapping_authorized(FinancePostingMapping(
                hospital_id=hospital_id, source_system=data["source_system"],component=data["component"],
                debit_account=data["debit_account"],credit_account=data["credit_account"],is_active=True,
            )):
                raise ValidationError("An active, independently released policy must match this account pair.")
            mapping, created = (
                FinancePostingMapping.objects.select_for_update().get_or_create(
                    hospital_id=hospital_id,
                    source_system=data["source_system"],
                    component=data["component"],
                    defaults={
                        "debit_account": data["debit_account"],
                        "credit_account": data["credit_account"],
                        "is_active": enabled,
                        "created_by_id": request.user.id,
                        "updated_by_id": request.user.id,
                    },
                )
            )
            if not created:
                mapping.debit_account = data["debit_account"]
                mapping.credit_account = data["credit_account"]
                mapping.is_active = enabled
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
    permission_map = {
        "POST": [("FR-FIN", "period_close", PermissionAction.APPROVE)]
    }

    @extend_schema(request=None, responses={200: FinancialPeriodSerializer})
    def post(self, request, period_id):
        period = close_financial_period(
            hospital_id=self.hospital_id(request),
            period_id=period_id,
            actor=request.user,
            request=request,
        )
        return api_success(FinancialPeriodSerializer(period).data, request=request)


class FinancialPeriodReopenView(FinanceScopedView):
    audit_resource_type = "FinancialPeriod"
    permission_map = {"POST": [("FR-FIN", "period", PermissionAction.CONFIGURE)]}

    @transaction.atomic
    @extend_schema(request=FinancialPeriodReopenSerializer, responses={201: dict})
    def post(self, request, period_id):
        from .models import FinanceReopenRequest
        from .reviews import ReopenSerializer, audit

        payload = FinancialPeriodReopenSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        period = FinancialPeriod.objects.select_for_update().filter(
            hospital_id=self.hospital_id(request), pk=period_id
        ).first()
        if not period:
            raise NotFound()
        if period.status != "closed" or not period.closed_at:
            raise ValidationError("A recorded period closure is required.")
        if FinanceReopenRequest.objects.filter(period=period, decision="pending").exists():
            raise ValidationError("Reopening is already pending.")
        row = FinanceReopenRequest.objects.create(
            period=period, closed_at=period.closed_at, reason=payload.validated_data["reason"],
            created_by_id=request.user.pk, updated_by_id=request.user.pk,
        )
        audit(request, row, "period.reopen.requested", period=str(period.pk), reason=row.reason)
        return api_success(ReopenSerializer(row).data, request=request, status=201)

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
        ).select_related("period", "debit_account", "credit_account", "journal_entry__reversal_entry")
        if "journal_entry_id" in request.query_params:
            from rest_framework.serializers import UUIDField

            journal_id = UUIDField().run_validation(request.query_params["journal_entry_id"])
            qs = qs.filter(journal_entry_id=journal_id, journal_entry__hospital_id=self.hospital_id(request),
                           journal_entry__status=JournalEntryStatus.POSTED, status=FinanceVoucherStatus.POSTED)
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
                raise ValidationError({"status": "Choose draft, submitted, approved, rejected, posted or cancelled."})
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
    permission_map = {"POST": [("FR-FIN", "voucher_post", PermissionAction.APPROVE)]}

    @extend_schema(request=None, responses={200: FinanceVoucherSerializer})
    def post(self, request, voucher_id):
        voucher = post_finance_voucher(
            hospital_id=self.hospital_id(request),
            voucher_id=voucher_id,
            actor=request.user,
            request=request,
        )
        return api_success(FinanceVoucherSerializer(voucher).data, request=request)


class FinanceVoucherSubmitView(FinanceScopedView):
    audit_resource_type = "FinanceVoucher"
    permission_map = {"POST": [("FR-FIN", "voucher", PermissionAction.SUBMIT)]}

    @extend_schema(request=None, responses={200: FinanceVoucherSerializer})
    def post(self, request, voucher_id):
        voucher = submit_finance_voucher(
            hospital_id=self.hospital_id(request),
            voucher_id=voucher_id,
            actor=request.user,
            request=request,
        )
        return api_success(FinanceVoucherSerializer(voucher).data, request=request)


class FinanceVoucherApproveView(FinanceScopedView):
    audit_resource_type = "FinanceVoucher"
    permission_map = {"POST": [("FR-FIN", "voucher_approval", PermissionAction.APPROVE)]}

    @extend_schema(request=None, responses={200: FinanceVoucherSerializer})
    def post(self, request, voucher_id):
        voucher = decide_finance_voucher(
            hospital_id=self.hospital_id(request),
            voucher_id=voucher_id,
            actor=request.user,
            request=request,
            approved=True,
        )
        return api_success(FinanceVoucherSerializer(voucher).data, request=request)


class FinanceVoucherRejectView(FinanceScopedView):
    audit_resource_type = "FinanceVoucher"
    permission_map = {"POST": [("FR-FIN", "voucher_approval", PermissionAction.REJECT)]}

    @extend_schema(
        request=FinanceVoucherRejectSerializer,
        responses={200: FinanceVoucherSerializer},
    )
    def post(self, request, voucher_id):
        serializer = FinanceVoucherRejectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        voucher = decide_finance_voucher(
            hospital_id=self.hospital_id(request),
            voucher_id=voucher_id,
            actor=request.user,
            request=request,
            approved=False,
            reason=serializer.validated_data["reason"],
        )
        return api_success(FinanceVoucherSerializer(voucher).data, request=request)


class FinanceDraftVoucherActionView(FinanceScopedView):
    """Route receipt/payment/contra drafts through the journal maker-checker lifecycle."""

    permission_map = {"POST": []}

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: FinanceVoucherSerializer}, tags=["Finance"])
    def post(self, request, voucher_type, voucher_id, action):
        if voucher_type not in {"receipt", "payment", "contra"} or action not in {"submit", "approve", "reject", "post"}:
            raise NotFound("Finance voucher action was not found.")
        action_permission = {
            "submit": PermissionAction.SUBMIT,
            "approve": PermissionAction.APPROVE,
            "reject": PermissionAction.REJECT,
            "post": PermissionAction.APPROVE,
        }[action]
        from apps.iam.permissions import check_portal_permission

        check_portal_permission(
            request,
            required_permissions=[("FR-FIN", "journal_entry", action_permission)],
            allowed_workspaces=["finance"], audit_module_code="FR-FIN",
            audit_resource_type=f"Finance{voucher_type.title()}Voucher",
        )
        hospital_id = self.hospital_id(request)
        source_reference = f"{voucher_type}:{voucher_id}"
        if action == "submit":
            payload = FinanceVoucherSubmitSerializer(data=request.data)
            payload.is_valid(raise_exception=True)
            if voucher_type != "contra" and not {
                "debit_account_id", "credit_account_id"
            }.issubset(payload.validated_data):
                raise ValidationError({"accounts": "Select debit and credit accounts before submitting this voucher."})
            entry = submit_finance_draft_voucher(
                hospital_id=hospital_id, voucher_type=voucher_type,
                voucher_id=voucher_id, actor=request.user, request=request,
                **payload.validated_data,
            )
        else:
            entry = JournalEntry.objects.filter(
                hospital_id=hospital_id, source_system="FR-FIN-VOUCHER",
                source_reference=source_reference,
            ).first()
            if entry is None:
                raise NotFound("Voucher must be submitted before review or posting.")
            if action == "approve":
                entry = approve_journal_entry(
                    hospital_id=hospital_id, entry_id=entry.id,
                    actor=request.user, request=request,
                )
            elif action == "reject":
                payload = JournalRejectionSerializer(data=request.data)
                payload.is_valid(raise_exception=True)
                entry = reject_journal_entry(
                    hospital_id=hospital_id, entry_id=entry.id,
                    actor=request.user, reason=payload.validated_data["reason"],
                    request=request,
                )
            else:
                entry = post_journal_entry(
                    hospital_id=hospital_id, entry_id=entry.id,
                    actor=request.user, request=request,
                )
        return api_success(JournalEntrySerializer(entry).data, request=request)


class SpecializedVoucherSubmitView(FinanceScopedView):
    audit_resource_type = "FinanceVoucher"
    permission_map = {"POST": [("FR-FIN", "voucher", PermissionAction.SUBMIT)]}
    voucher_kind = ""

    @extend_schema(request=SpecializedVoucherSubmitSerializer, responses={200: FinanceVoucherSerializer}, tags=["Finance"])
    @transaction.atomic
    def post(self, request, voucher_id):
        serializer = SpecializedVoucherSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        voucher = submit_specialized_voucher(
            hospital_id=self.hospital_id(request), kind=self.voucher_kind,
            voucher_id=voucher_id, actor=request.user, request=request,
            data=serializer.validated_data,
        )
        if voucher.status == FinanceVoucherStatus.DRAFT:
            voucher = submit_finance_voucher(
                hospital_id=self.hospital_id(request), voucher_id=voucher.pk,
                actor=request.user, request=request,
            )
        return api_success(FinanceVoucherSerializer(voucher).data, request=request)


class FinanceReceiptVoucherSubmitView(SpecializedVoucherSubmitView):
    voucher_kind = "receipt"


class FinancePaymentVoucherSubmitView(SpecializedVoucherSubmitView):
    voucher_kind = "payment"


class FinanceContraVoucherSubmitView(SpecializedVoucherSubmitView):
    voucher_kind = "contra"


class FinancePettyCashMovementListCreateView(FinancePettyCashPermissionScopeMixin, FinanceScopedView):
    audit_resource_type = "FinancePettyCashMovement"
    permission_map = {
        "GET": [("FR-FIN", "petty_cash_movement", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "petty_cash_movement", PermissionAction.CREATE)],
    }

    @extend_schema(responses={200: FinancePettyCashMovementSerializer(many=True)}, tags=["Finance"])
    def get(self, request):
        qs = FinancePettyCashMovement.objects.filter(hospital_id=self.hospital_id(request)).select_related("fund", "period", "counterpart_account", "journal_entry__reversal_entry")
        department_id = self.get_permission_department_id(request)
        if department_id is not None:
            qs = qs.filter(fund__cost_centre__department_id=department_id)
        status_filter = request.query_params.get("status")
        if status_filter:
            if status_filter not in FinancePettyCashMovementStatus.values:
                raise ValidationError({"status": "Unknown movement status."})
            qs = qs.filter(status=status_filter)
        fund_id = request.query_params.get("fund_id")
        if fund_id:
            qs = qs.filter(fund_id=fund_id)
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(FinancePettyCashMovementSerializer(rows, many=True).data)

    @extend_schema(request=FinancePettyCashMovementSerializer, responses={201: FinancePettyCashMovementSerializer}, tags=["Finance"])
    def post(self, request):
        serializer = FinancePettyCashMovementSerializer(data=request.data, context={"hospital_id": self.hospital_id(request)})
        serializer.is_valid(raise_exception=True)
        department_id = self.get_permission_department_id(request)
        fund = FinancePettyCashFund.objects.filter(id=serializer.validated_data["fund_id"], hospital_id=self.hospital_id(request)).select_related("cost_centre").first()
        if department_id is not None and (fund is None or not fund.cost_centre_id or fund.cost_centre.department_id != department_id):
            raise PermissionDenied("Department-scoped users may only create movements for their own department fund.")
        movement = create_petty_cash_movement(hospital_id=self.hospital_id(request), actor=request.user, request=request, data=serializer.validated_data)
        return api_success(FinancePettyCashMovementSerializer(movement).data, request=request, status=status.HTTP_201_CREATED)


class FinancePettyCashMovementActionView(FinancePettyCashPermissionScopeMixin, FinanceScopedView):
    audit_resource_type = "FinancePettyCashMovement"
    action = ""
    permission_map = {}

    def _get_movement(self, request, movement_id):
        movement = FinancePettyCashMovement.objects.select_related("fund", "fund__cost_centre", "custodian_assignment", "period").filter(id=movement_id, hospital_id=self.hospital_id(request)).first()
        if movement is None:
            raise NotFound("Petty cash movement was not found.")
        department_id = self.get_permission_department_id(request)
        if department_id is not None and (not movement.fund.cost_centre_id or movement.fund.cost_centre.department_id != department_id):
            raise NotFound("Petty cash movement was not found.")
        return movement

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: FinancePettyCashMovementSerializer}, tags=["Finance"])
    def post(self, request, movement_id):
        movement = self._get_movement(request, movement_id)
        reason = ""
        if self.action == "reject":
            serializer = FinancePettyCashDecisionSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            reason = serializer.validated_data.get("reason", "")
            if not reason.strip():
                raise ValidationError({"reason": "A rejection reason is required."})
        if self.action == "post":
            movement = post_petty_cash_movement(movement=movement, actor=request.user, request=request)
        else:
            movement = transition_petty_cash_movement(movement=movement, actor=request.user, request=request, action=self.action, reason=reason)
        return api_success(FinancePettyCashMovementSerializer(movement).data, request=request)


class FinancePettyCashMovementSubmitView(FinancePettyCashMovementActionView):
    action = "submit"
    permission_map = {"POST": [("FR-FIN", "petty_cash_movement", PermissionAction.SUBMIT)]}


class FinancePettyCashMovementDepartmentApproveView(FinancePettyCashMovementActionView):
    action = "department_approve"
    permission_map = {"POST": [("FR-FIN", "petty_cash_department_approval", PermissionAction.APPROVE)]}


class FinancePettyCashMovementApproveView(FinancePettyCashMovementActionView):
    action = "approve"
    permission_map = {"POST": [("FR-FIN", "petty_cash_finance_approval", PermissionAction.APPROVE)]}


class FinancePettyCashMovementRejectView(FinancePettyCashMovementActionView):
    action = "reject"
    permission_map = {"POST": [("FR-FIN", "petty_cash_finance_approval", PermissionAction.REJECT)]}


class FinancePettyCashMovementPostView(FinancePettyCashMovementActionView):
    action = "post"
    permission_map = {"POST": [("FR-FIN", "petty_cash_post", PermissionAction.APPROVE)]}


class FinanceFinancialAdjustmentListCreateView(FinanceScopedView):
    audit_resource_type = "FinanceFinancialAdjustment"
    permission_map = {"GET": [("FR-FIN", "financial_adjustment", PermissionAction.VIEW)], "POST": [("FR-FIN", "financial_adjustment", PermissionAction.CREATE)]}

    @extend_schema(responses={200: FinanceFinancialAdjustmentSerializer(many=True)}, tags=["Finance"])
    def get(self, request):
        qs = FinanceFinancialAdjustment.objects.filter(hospital_id=self.hospital_id(request)).select_related("original_journal", "adjustment_journal")
        return api_success(FinanceFinancialAdjustmentSerializer(qs[:200], many=True).data, request=request)

    @extend_schema(request=FinanceFinancialAdjustmentInputSerializer, responses={201: FinanceFinancialAdjustmentSerializer}, tags=["Finance"])
    def post(self, request):
        serializer = FinanceFinancialAdjustmentInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        adjustment = create_financial_adjustment(hospital_id=self.hospital_id(request), actor=request.user, request=request, data=serializer.validated_data)
        return api_success(FinanceFinancialAdjustmentSerializer(adjustment).data, request=request, status=status.HTTP_201_CREATED)


class FinanceFinancialAdjustmentActionView(FinanceScopedView):
    audit_resource_type = "FinanceFinancialAdjustment"
    action = ""
    permission_map = {}

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: FinanceFinancialAdjustmentSerializer}, tags=["Finance"])
    def post(self, request, adjustment_id):
        adjustment = FinanceFinancialAdjustment.objects.select_related("adjustment_journal").filter(id=adjustment_id, hospital_id=self.hospital_id(request)).first()
        if adjustment is None:
            raise NotFound("Financial adjustment was not found.")
        journal = adjustment.adjustment_journal
        if self.action == "submit":
            journal = submit_journal_entry(hospital_id=self.hospital_id(request), entry_id=journal.id, actor=request.user, request=request)
        elif self.action == "approve":
            journal = approve_journal_entry(hospital_id=self.hospital_id(request), entry_id=journal.id, actor=request.user, request=request)
        elif self.action == "reject":
            serializer = JournalRejectionSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            journal = reject_journal_entry(hospital_id=self.hospital_id(request), entry_id=journal.id, actor=request.user, reason=serializer.validated_data["reason"], request=request)
        elif self.action == "post":
            adjustment = post_financial_adjustment(hospital_id=self.hospital_id(request), adjustment_id=adjustment.id, actor=request.user, request=request)
        adjustment = FinanceFinancialAdjustment.objects.select_related("original_journal", "adjustment_journal").get(id=adjustment.id, hospital_id=self.hospital_id(request))
        return api_success(FinanceFinancialAdjustmentSerializer(adjustment).data, request=request)


class FinanceFinancialAdjustmentSubmitView(FinanceFinancialAdjustmentActionView):
    action = "submit"
    permission_map = {"POST": [("FR-FIN", "financial_adjustment", PermissionAction.SUBMIT)]}


class FinanceFinancialAdjustmentApproveView(FinanceFinancialAdjustmentActionView):
    action = "approve"
    permission_map = {"POST": [("FR-FIN", "financial_adjustment_approval", PermissionAction.APPROVE)]}


class FinanceFinancialAdjustmentRejectView(FinanceFinancialAdjustmentActionView):
    action = "reject"
    permission_map = {"POST": [("FR-FIN", "financial_adjustment_approval", PermissionAction.REJECT)]}


class FinanceFinancialAdjustmentPostView(FinanceFinancialAdjustmentActionView):
    action = "post"
    permission_map = {"POST": [("FR-FIN", "financial_adjustment_post", PermissionAction.APPROVE)]}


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
            if resource == "ap/procurement-handoffs":
                return [("FR-FIN", "ap_invoice", PermissionAction.VIEW)]
            if resource.startswith(("ar/", "ap/", "reports")):
                return [("FR-FIN", "report", PermissionAction.VIEW)]
        if method == "POST":
            if resource == "ar/accounts":
                return [("FR-FIN", "debtor_account", PermissionAction.CREATE)]
            if resource in ("ar/invoices", "ar/import-billing"):
                return [("FR-FIN", "ar_invoice", PermissionAction.CREATE)]
            if resource == "ap/invoices":
                return [("FR-FIN", "ap_invoice", PermissionAction.CREATE)]
            if resource == "ap/import-procurement":
                return [("FR-FIN", "ap_invoice", PermissionAction.CREATE)]
            if resource in ("ar/approve", "ar/billing-changes"):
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

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request, resource):
        self._check_route_permission(request, resource)
        hid = self.hospital_id(request)
        if resource == "ap/procurement-handoffs":
            from apps.procurement.models import ApHandoffStatus

            from .services import scoped_ap_handoffs

            pending = scoped_ap_handoffs(hid).filter(
                status=ApHandoffStatus.PENDING_FINANCE_INTEGRATION,
            ).select_related(
                "supplier", "supplier_invoice"
            ).order_by("created_at", "id")
            imported_handoffs = set(
                PayableInvoice.objects.filter(
                    hospital_id=hid, source_system="FR-PRO"
                ).values_list("source_reference", flat=True)
            )
            return api_success(
                [
                    {
                        "handoff_id": str(item.id),
                        "handoff_number": item.handoff_number,
                        "supplier_id": str(item.supplier_id),
                        "supplier": item.supplier.name,
                        "payment_terms_days": item.supplier.payment_terms_days,
                        "invoice_number": item.supplier_invoice.invoice_number,
                        "invoice_date": item.supplier_invoice.invoice_date.isoformat(),
                        "gross_invoice_amount": str(item.gross_invoice_amount),
                        "return_credit_amount": str(item.return_credit_amount),
                        "net_payable_amount": str(item.net_payable_amount),
                        "match_status": item.supplier_invoice.match_status,
                    }
                    for item in pending
                    if str(item.id) not in imported_handoffs
                ],
                request=request,
            )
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
        if resource == "ar/invoices" and request.query_params.get("changes") == "1":
            from .billing_intake import queue

            return api_success(queue(hid, request), request=request)
        if resource == "ar/invoices" and request.query_params.get("billing_queue") == "1":
            from apps.billing.models import Invoice as BillingInvoice
            from apps.integration.models import IntegrationOutbox

            sources = IntegrationOutbox.objects.filter(
                aggregate_type="billing_invoice", event_type="billing.invoice.finalized.v1",
                payload__hospital_id=str(hid), status__in=["pending", "dead"],
            ).exclude(last_error_code="CANCELLED_BEFORE_DELIVERY")
            try:
                offset = int(request.query_params.get("offset", "0"))
                if not 0 <= offset <= 10000000:
                    raise ValueError
            except ValueError:
                raise ValidationError("Invalid queue offset.") from None
            invoices = BillingInvoice.objects.filter(
                hospital_id=hid, pk__in=sources.values("aggregate_id"),
                status__in=["final", "paid", "part_paid"],
            ).order_by("billing_date", "id")[offset:offset + 25]
            results = [{"id": str(inv.pk), "number": inv.invoice_number,
                        "amount": str(inv.net_amount), "currency": inv.currency,
                        "eligible": inv.net_amount > 0} for inv in invoices]
            record_audit_event(request=request, actor_user=request.user,
                               action="finance.billing.queue_viewed", module_code="FR-FIN",
                               resource_type="HospitalProfile", resource_id=hid,
                               after_snapshot={"count": len(results)})
            return api_success(results, request=request)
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
                    .filter(hospital_id=hid)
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
                .filter(hospital_id=hid)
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
                .prefetch_related("payment_plans")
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
        effects = posted_effects(invoices, as_of)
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
            outstanding = max(Decimal("0.00"), inv.amount + effects[inv.pk] - allocated)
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
                    "posted_adjustments": str(effects[inv.pk]),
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
                .filter(hospital_id=hospital_id)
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
        posted_effects(invoices, end, statement=events)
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
            refunded = posted_voucher_refunds(voucher, as_of)
            remaining = voucher.amount - refunded - allocated
            if remaining > 0:
                rows.append(
                    {
                        "voucher_id": str(voucher.id),
                        "voucher_number": voucher.voucher_number,
                        "voucher_date": voucher.voucher_date.isoformat(),
                        "counterparty": voucher.counterparty,
                        "amount": str(voucher.amount),
                        "allocated": str(allocated),
                        "refunded": str(refunded),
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
        if not mapping_authorized(mapping):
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
        effects = posted_effects(invoices, as_of)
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
            subledger += max(Decimal("0.00"), inv.amount + effects[inv.pk] - paid)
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
            unallocated += max(Decimal("0.00"), voucher.amount - posted_voucher_refunds(voucher, as_of) - allocated)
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
        adjusted = recognized_amount(obj)
        outstanding = max(Decimal("0.00"), adjusted - allocations)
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
            "posted_adjustments": str(adjusted - obj.amount),
            "paid_amount": str(allocations),
            "outstanding": str(outstanding),
            "status": current_status,
            "source_system": obj.source_system,
            "source_reference": obj.source_reference,
            **({"planned_payment_date": plan.planned_date if (plan := obj.payment_plans.first())
                else obj.planned_payment_date} if side == "payable" else {}),
            "journal_entry": str(obj.journal_entry_id)
            if obj.journal_entry_id
            else None,
        }

    @transaction.atomic
    @extend_schema(
        request=OpenApiTypes.OBJECT,
        responses={200: OpenApiTypes.OBJECT, 201: OpenApiTypes.OBJECT},
    )
    def post(self, request, resource):
        return self.apply_command(request, resource, request.data)

    @transaction.atomic
    def apply_command(self, request, resource, data):
        self._check_route_permission(request, resource)
        from django.utils import timezone

        from apps.procurement.models import Supplier

        from .services import create_journal_entry, post_journal_entry

        hid = self.hospital_id(request)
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
        if resource == "ar/billing-changes":
            from .billing_intake import decide
            from .governance import permission

            permission(request, "ar_invoice", "view")
            return api_success(decide(hid, request), request=request)
        if resource in ("ar/invoices", "ar/import-billing"):
            from .source_controls import create_receivable, import_final_invoice

            if resource == "ar/import-billing":
                from .governance import permission

                permission(request, "ar_invoice", "view")
                obj, created = import_final_invoice(hid, data.get("billing_id"), request.user, request)
                if not created:
                    return api_success(self._invoice_data(obj, "receivable"), request=request)
            else:
                input_serializer = SubledgerInvoiceInputSerializer(data=data)
                input_serializer.is_valid(raise_exception=True)
                data = input_serializer.validated_data
                obj = create_receivable(hid, data, request.user, request)
            return api_success(
                self._invoice_data(obj, "receivable"),
                request=request,
                status=status.HTTP_201_CREATED,
            )
        if resource == "ap/import-procurement":
            payload = FinanceProcurementApImportSerializer(data=data)
            payload.is_valid(raise_exception=True)
            payable = import_procurement_ap_handoff(
                hospital_id=hid, actor=request.user, request=request,
                handoff_id=payload.validated_data["handoff_id"],
                due_date=payload.validated_data.get("due_date"),
            )
            return api_success(
                self._invoice_data(payable, "payable"), request=request,
                status=status.HTTP_201_CREATED,
            )
        if resource == "ap/invoices":
            input_serializer = SubledgerInvoiceInputSerializer(data=data)
            input_serializer.is_valid(raise_exception=True)
            data = input_serializer.validated_data
            from rest_framework.serializers import DateField

            planned = DateField(allow_null=True).run_validation(request.data.get("planned_payment_date"))
            if planned and planned < data["invoice_date"]:
                raise ValidationError({"planned_payment_date": "Payment cannot precede the invoice."})
            if data.get("source_system", "").upper() == "FR-PRO":
                raise ValidationError({"source_system": "FR-PRO source references can only be created through the verified Procurement handoff import."})
            supplier = (
                Supplier.objects.select_for_update().filter(id=data["party_id"], is_active=True)
                .filter(hospital_id=hid)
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
                planned_payment_date=planned,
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
                    "planned_payment_date": planned.isoformat() if planned else None,
                    "source_reference": obj.source_reference,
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
            if not obj.journal_entry_id and resource in ("ar/approve","ar/post","ap/approve","ap/post"):
                from .source_controls import check_billing, supplier_ready

                if side == "payable":
                    supplier_ready(obj)
                elif obj.source_system == "FR-BIL":
                    check_billing(obj)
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
                if obj.status != SubledgerStatus.SUBMITTED or obj.journal_entry_id:
                    raise ValidationError({"status": "Only submitted unposted invoices can be rejected."})
                if obj.created_by_id == request.user.id:
                    raise ValidationError(
                        {
                            "invoice_id": "The invoice creator cannot reject their own invoice."
                        }
                    )
                if obj.status != SubledgerStatus.SUBMITTED or obj.journal_entry_id:
                    raise ValidationError({"status": "Only submitted supplier invoices can be rejected."})
                if not isinstance(data.get("reason"), str) or not data["reason"].strip():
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
            handoff_id = None
            if side == "payable" and obj.source_system == "FR-PRO":
                handoff_id = verify_ap_acknowledgement(obj)
                require_procurement_contract()
            component = "ar_invoice" if side == "receivable" else "ap_invoice"
            mapping = (
                FinancePostingMapping.objects.select_for_update().select_related(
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
            mapping_release = matching_mapping_release(mapping, obj.invoice_date)
            if mapping_release is None:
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
                or not mapping.credit_account.is_postable
                or not mapping.debit_account.is_postable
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
            if side == "payable" and obj.source_system == "FR-PRO":
                from .services import verify_ap_acknowledgement

                handoff_id = verify_ap_acknowledgement(obj)
            periods = list(FinancialPeriod.objects.select_for_update().filter(
                hospital_id=hid,
                status="open",
                starts_on__lte=obj.invoice_date,
                ends_on__gte=obj.invoice_date,
            )[:2])
            if len(periods) != 1:
                raise ValidationError(
                    {
                        "period": "An open Finance period covering the invoice date is required."
                    }
                )
            from .tax_register import posting_lines

            entry = create_journal_entry(
                hospital_id=hid,
                actor=request.user,
                request=request,
                data={
                    "entry_number": f"{component}-{obj.id.hex[:18]}",
                    "period_id": periods[0].id,
                    "entry_date": obj.invoice_date,
                    "description": f"{component} {obj.invoice_number}",
                    "source_system": "FR-FIN-SUBLEDGER",
                    "source_reference": str(obj.id),
                    "lines": posting_lines(obj, side, mapping),
                },
            )
            obj.journal_entry = post_journal_entry(
                hospital_id=hid,
                entry_id=entry.id,
                actor=request.user,
                request=request,
                system_generated=True,
            )
            obj.status = SubledgerStatus.POSTED
            obj.save(update_fields=["journal_entry", "status", "updated_at"])
            if side == "receivable" and obj.source_system == "FR-BIL":
                from .billing_intake import journal_sync

                journal_sync(obj, obj.journal_entry, request.user, request)
                from .billing_intake import sync_recognition

                sync_recognition(obj.journal_entry, request.user)
                obj.refresh_from_db()
            if side == "payable" and obj.source_system == "FR-PRO":
                from apps.procurement.contracts import acknowledge_ap_posting_contract

                receipt = acknowledge_ap_posting_contract(
                    handoff_id=handoff_id,
                    finance_reference=obj.journal_entry.entry_number,
                    actor_user_id=request.user.id,
                )
                if (not isinstance(receipt, dict) or receipt.get("status") != "posted"
                        or receipt.get("handoff_id") != str(handoff_id)
                        or receipt.get("finance_reference") != obj.journal_entry.entry_number):
                    raise ValidationError({"handoff_id": "Procurement posting acknowledgement mismatch."})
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
                    "mapping_policy_id": str(mapping_release.pk),
                    "mapping_policy_version": mapping_release.version,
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
            from rest_framework import serializers

            amount = serializers.DecimalField(
                max_digits=18, decimal_places=2, min_value=Decimal("0.01")
            ).run_validation(data.get("amount"))
            voucher_id = serializers.UUIDField().run_validation(data.get("voucher_id"))
            invoice_id = serializers.UUIDField().run_validation(data.get("invoice_id"))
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
                    .select_related("journal_entry")
                    .filter(
                        id=voucher_id,
                        journal_entry__hospital_id=hid,
                        journal_entry__status=JournalEntryStatus.POSTED,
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
                        id=invoice_id,
                        hospital_id=hid,
                        status__in=[SubledgerStatus.POSTED, SubledgerStatus.PARTIAL, SubledgerStatus.PAID],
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
                if not mapping_authorized(control_mapping, invoice.invoice_date):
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
                if side == "receivable":
                    from .billing_intake import payment_voucher_link

                    linked_event = payment_voucher_link(voucher, invoice, amount)
                    if linked_event:
                        if SubledgerAllocation.objects.filter(hospital_id=hid, voucher=voucher,
                                reversed_at__isnull=False).exists() and str(idempotency_key) != str(linked_event):
                            raise ValidationError("Use Billing receipt matching for a new allocation after reversal.")
                        idempotency_key = linked_event
                    elif invoice.source_system == "FR-BIL":
                        raise ValidationError("A Billing invoice requires its acknowledged Payments receipt number.")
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
                                max(Decimal("0.00"), recognized_amount(invoice) - paid_now)
                            ),
                            "unallocated_voucher_amount": str(
                                voucher.amount - posted_voucher_refunds(voucher) - used_now
                            ),
                            "replayed": True,
                            "reversed": repeated.reversed_at is not None,
                        },
                        request=request,
                    )
                adjusted = recognized_amount(invoice)
                voucher_net = voucher.amount - posted_voucher_refunds(voucher)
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
                    or amount + used > voucher_net
                    or amount + paid > adjusted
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
                        "recognition_key": str(idempotency_key),
                        "receipt_reference": voucher.reference_number,
                        "voucher_id": str(voucher.id),
                        "invoice_id": str(invoice.id),
                        "amount": str(amount),
                    },
                )
                paid += amount
                invoice.status = (
                    SubledgerStatus.PAID
                    if paid == adjusted
                    else SubledgerStatus.PARTIAL
                )
                invoice.save(update_fields=["status", "updated_at"])
                return api_success(
                    {
                        "id": str(alloc.id),
                        "amount": str(amount),
                        "invoice_id": str(invoice.id),
                        "outstanding": str(adjusted - paid),
                        "unallocated_voucher_amount": str(
                            voucher_net - used - amount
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
                    if remaining == recognized_amount(invoice)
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


class FinanceVoucherSubmitView(FinanceScopedView):
    audit_resource_type = "FinanceVoucher"
    permission_map = {"POST": [("FR-FIN", "voucher", PermissionAction.SUBMIT)]}

    @extend_schema(request=None, responses={200: FinanceVoucherSerializer})
    def post(self, request, voucher_id):
        voucher = submit_finance_voucher(
            hospital_id=self.hospital_id(request),
            voucher_id=voucher_id,
            actor=request.user,
            request=request,
        )
        return api_success(FinanceVoucherSerializer(voucher).data, request=request)


class FinanceVoucherApproveView(FinanceScopedView):
    audit_resource_type = "FinanceVoucher"
    permission_map = {"POST": [("FR-FIN", "voucher_approval", PermissionAction.APPROVE)]}

    @extend_schema(request=None, responses={200: FinanceVoucherSerializer})
    def post(self, request, voucher_id):
        voucher = decide_finance_voucher(
            hospital_id=self.hospital_id(request),
            voucher_id=voucher_id,
            actor=request.user,
            request=request,
            approved=True,
        )
        return api_success(FinanceVoucherSerializer(voucher).data, request=request)


class FinanceVoucherRejectView(FinanceScopedView):
    audit_resource_type = "FinanceVoucher"
    permission_map = {"POST": [("FR-FIN", "voucher_approval", PermissionAction.REJECT)]}

    @extend_schema(
        request=FinanceVoucherRejectSerializer,
        responses={200: FinanceVoucherSerializer},
    )
    def post(self, request, voucher_id):
        serializer = FinanceVoucherRejectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        voucher = decide_finance_voucher(
            hospital_id=self.hospital_id(request),
            voucher_id=voucher_id,
            actor=request.user,
            request=request,
            approved=False,
            reason=serializer.validated_data["reason"],
        )
        return api_success(FinanceVoucherSerializer(voucher).data, request=request)


class FinanceExpenseAuthorityRequestListCreateView(FinanceScopedView):
    audit_resource_type = "FinanceExpenseAuthorityRequest"
    permission_map = {
        "GET": [("FR-FIN", "expense_authority", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "expense_authority", PermissionAction.CREATE)],
    }

    @extend_schema(responses={200: FinanceExpenseAuthorityRequestSerializer(many=True)}, tags=["Finance"])
    def get(self, request):
        qs = FinanceExpenseAuthorityRequest.objects.filter(
            hospital_id=self.hospital_id(request)
        ).order_by("-created_at", "id")
        if status_filter := (request.query_params.get("status") or "").strip():
            if status_filter not in FinanceExpenseAuthorityRequestStatus.values:
                raise ValidationError({"status": "Unknown authority request status."})
            qs = qs.filter(status=status_filter)
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(FinanceExpenseAuthorityRequestSerializer(rows, many=True).data)

    @extend_schema(
        request=FinanceExpenseAuthorityRequestCreateSerializer,
        responses={201: FinanceExpenseAuthorityRequestSerializer},
        tags=["Finance"],
    )
    def post(self, request):
        serializer = FinanceExpenseAuthorityRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        req_obj = request_expense_authority_change(
            hospital_id=self.hospital_id(request),
            actor=request.user,
            request=request,
            action=serializer.validated_data["action"],
            authority_id=serializer.validated_data.get("authority_id"),
            stage=serializer.validated_data.get("stage"),
            department_id=serializer.validated_data.get("department_id"),
            approver_id=serializer.validated_data.get("approver_id"),
            maximum_amount=serializer.validated_data.get("maximum_amount"),
        )
        return api_success(FinanceExpenseAuthorityRequestSerializer(req_obj).data, request=request, status=status.HTTP_201_CREATED)


class FinanceExpenseAuthorityRequestDecideView(FinanceScopedView):
    audit_resource_type = "FinanceExpenseAuthorityRequest"
    permission_map = {"POST": [("FR-FIN", "expense_authority", PermissionAction.APPROVE)]}

    @extend_schema(
        request=FinanceExpenseAuthorityDecisionSerializer,
        responses={200: FinanceExpenseAuthorityRequestSerializer},
        tags=["Finance"],
    )
    def post(self, request, request_id):
        serializer = FinanceExpenseAuthorityDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        req_obj = decide_expense_authority_request(
            hospital_id=self.hospital_id(request),
            request_id=request_id,
            actor=request.user,
            decision=serializer.validated_data["decision"],
            reason=serializer.validated_data.get("reason", ""),
            request=request,
        )
        return api_success(FinanceExpenseAuthorityRequestSerializer(req_obj).data, request=request)


class FinanceExpensePayoutListCreateView(FinanceScopedView):
    audit_resource_type = "FinanceExpensePayout"
    permission_map = {
        "GET": [("FR-FIN", "expense_payment", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "expense_payment", PermissionAction.CREATE)],
    }

    @extend_schema(responses={200: FinanceExpensePayoutSerializer(many=True)}, tags=["Finance"])
    def get(self, request):
        qs = FinanceExpensePayout.objects.filter(
            hospital_id=self.hospital_id(request)
        ).order_by("-created_at", "id")
        if expense_id := (request.query_params.get("expense_id") or "").strip():
            qs = qs.filter(expense_id=expense_id)
        if status_filter := (request.query_params.get("status") or "").strip():
            if status_filter not in FinanceExpensePayoutStatus.values:
                raise ValidationError({"status": "Unknown payout status."})
            qs = qs.filter(status=status_filter)
        page = NextCarePageNumberPagination()
        rows = page.paginate_queryset(qs, request, view=self)
        return page.get_paginated_response(FinanceExpensePayoutSerializer(rows, many=True).data)

    @extend_schema(responses={201: FinanceExpensePayoutSerializer}, tags=["Finance"])
    def post(self, request, expense_id=None):
        target_expense_id = expense_id or request.data.get("expense_id")
        if not target_expense_id:
            raise ValidationError({"expense_id": "expense_id is required."})
        payout = request_expense_payout(
            hospital_id=self.hospital_id(request),
            expense_id=target_expense_id,
            actor=request.user,
            request=request,
        )
        return api_success(FinanceExpensePayoutSerializer(payout).data, request=request, status=status.HTTP_201_CREATED)


class FinanceExpensePayoutUpdateView(FinanceScopedView):
    audit_resource_type = "FinanceExpensePayout"
    permission_map = {"POST": [("FR-FIN", "expense_payment", PermissionAction.UPDATE)]}

    @extend_schema(
        request=FinanceExpensePayoutUpdateSerializer,
        responses={200: FinanceExpensePayoutSerializer},
        tags=["Finance"],
    )
    def post(self, request, payout_id):
        serializer = FinanceExpensePayoutUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payout = update_expense_payout(
            hospital_id=self.hospital_id(request),
            payout_id=payout_id,
            actor=request.user,
            status=serializer.validated_data["status"],
            request=request,
            provider_reference=serializer.validated_data.get("provider_reference", ""),
            failure_reason=serializer.validated_data.get("failure_reason", ""),
        )
        return api_success(FinanceExpensePayoutSerializer(payout).data, request=request)


class FinanceExpensePayoutReconcileView(FinanceScopedView):
    audit_resource_type = "FinanceExpensePayout"
    permission_map = {"POST": [("FR-FIN", "expense_payment", PermissionAction.UPDATE)]}

    @extend_schema(
        request=FinanceExpensePayoutReconcileSerializer,
        responses={200: FinanceExpensePayoutSerializer},
        tags=["Finance"],
    )
    def post(self, request, payout_id):
        serializer = FinanceExpensePayoutReconcileSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payout = reconcile_expense_payout(
            hospital_id=self.hospital_id(request),
            payout_id=payout_id,
            statement_line_id=serializer.validated_data["bank_statement_line_id"],
            actor=request.user,
            request=request,
        )
        return api_success(FinanceExpensePayoutSerializer(payout).data, request=request)


class FinanceTaxConfigurationListCreateView(FinanceScopedView):
    audit_resource_type = "FinanceTaxConfiguration"
    permission_map = {
        "GET": [("FR-FIN", "account", PermissionAction.VIEW)],
        "POST": [("FR-FIN", "account", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: FinanceTaxConfigurationSerializer(many=True)}, tags=["Finance"])
    def get(self, request):
        qs = FinanceTaxConfiguration.objects.filter(hospital_id=self.hospital_id(request)).order_by("tax_code", "-effective_from")
        return api_success(FinanceTaxConfigurationSerializer(qs, many=True).data, request=request)

    @extend_schema(request=FinanceTaxConfigurationSerializer, responses={201: FinanceTaxConfigurationSerializer}, tags=["Finance"])
    def post(self, request):
        serializer = FinanceTaxConfigurationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data
        cfg = FinanceTaxConfiguration.objects.create(
            hospital_id=self.hospital_id(request),
            tax_code=v["tax_code"].strip(),
            tax_name=v["tax_name"].strip(),
            tax_category=v.get("tax_category", "gst"),
            rate_percent=v["rate_percent"],
            effective_from=v["effective_from"],
            effective_to=v.get("effective_to"),
            is_active=v.get("is_active", True),
            is_hospital_approved=False,
            output_tax_account_id=v.get("output_tax_account_id"),
            input_tax_account_id=v.get("input_tax_account_id"),
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        return api_success(FinanceTaxConfigurationSerializer(cfg).data, request=request, status=status.HTTP_201_CREATED)


class FinanceTaxConfigurationApproveView(FinanceScopedView):
    audit_resource_type = "FinanceTaxConfiguration"
    permission_map = {"POST": [("FR-FIN", "account", PermissionAction.CONFIGURE)]}

    @extend_schema(responses={200: FinanceTaxConfigurationSerializer}, tags=["Finance"])
    def post(self, request, config_id):
        from .tax_engine import approve_tax_configuration

        cfg = approve_tax_configuration(
            hospital_id=self.hospital_id(request),
            config_id=config_id,
            actor=request.user,
            request=request,
        )
        return api_success(FinanceTaxConfigurationSerializer(cfg).data, request=request)


class FinanceTaxCalculateView(FinanceScopedView):
    audit_resource_type = "FinanceTaxConfiguration"
    permission_map = {"POST": [("FR-FIN", "account", PermissionAction.VIEW)]}

    @extend_schema(request=FinanceTaxCalculateSerializer, responses={200: dict}, tags=["Finance"])
    def post(self, request):
        from .tax_engine import calculate_tax_amount

        serializer = FinanceTaxCalculateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = calculate_tax_amount(
            hospital_id=self.hospital_id(request),
            tax_code=serializer.validated_data["tax_code"],
            taxable_amount=serializer.validated_data["taxable_amount"],
            on_date=serializer.validated_data.get("on_date"),
        )
        return api_success(result, request=request)


class FinanceStatutoryTaxReportView(FinanceScopedView):
    audit_resource_type = "FinanceTaxTransaction"
    permission_map = {"GET": [("FR-FIN", "report", PermissionAction.VIEW)]}

    @extend_schema(responses={200: dict}, tags=["Finance"])
    def get(self, request):
        from .tax_engine import build_statutory_tax_summary

        today = timezone.localdate()
        raw_from = (request.query_params.get("date_from") or "").strip()
        raw_to = (request.query_params.get("date_to") or "").strip()
        start_date = date.fromisoformat(raw_from) if raw_from else today.replace(day=1)
        end_date = date.fromisoformat(raw_to) if raw_to else today
        if start_date > end_date:
            raise ValidationError({"date_from": "date_from cannot be after date_to."})
        return api_success(
            build_statutory_tax_summary(
                hospital_id=self.hospital_id(request),
                start_date=start_date,
                end_date=end_date,
            ),
            request=request,
        )
