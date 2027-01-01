import csv
import hashlib
import io
import os
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, connection, models, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from apps.administration.models import Department, HospitalProfile
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.iam.models import AccountState, IdentityType, User
from apps.integration.models import (
    InboxStatus,
    IntegrationInbox,
    IntegrationOutbox,
    OutboxStatus,
)
from apps.payroll.models import AccountingBatchStatus, PayrollAccountingBatch
from apps.procurement.models import AccountsPayableHandoff, ApHandoffStatus

from .models import (
    BankStatementDebitJournalSide,
    BankStatementStatus,
    FinanceAccount,
    FinanceAttachmentStatus,
    FinanceAuthorityApplication,
    FinanceBankAccount,
    FinanceBankStatementImport,
    FinanceBankStatementLine,
    FinanceContraVoucher,
    FinanceContraVoucherStatus,
    FinanceCostCentre,
    FinanceExpenseApprovalAttempt,
    FinanceExpenseApprovalAuthority,
    FinanceExpenseApprovalDecision,
    FinanceExpenseApprovalStage,
    FinanceExpenseAuthorityAction,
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
    FinanceExpenseSettlementMethod,
    FinanceFinancialAdjustment,
    FinancePaymentVoucher,
    FinancePaymentVoucherStatus,
    FinancePettyCashCustodianAssignment,
    FinancePettyCashFund,
    FinancePettyCashMovement,
    FinancePettyCashMovementStatus,
    FinancePettyCashMovementType,
    FinancePettyCashReconciliation,
    FinancePettyCashReconciliationStatus,
    FinancePettyCashTransaction,
    FinancePettyCashTransactionStatus,
    FinancePettyCashTransactionType,
    FinancePostingMapping,
    FinanceReceiptVoucher,
    FinanceReceiptVoucherStatus,
    FinanceVoucher,
    FinanceVoucherStatus,
    FinanceVoucherType,
    FinancialPeriod,
    FinancialPeriodStatus,
    FiscalYear,
    FiscalYearStatus,
    JournalEntry,
    JournalEntryStatus,
    JournalLine,
    PayableInvoice,
    ReceivableInvoice,
    SubledgerAllocation,
    SubledgerInvoiceLine,
)
from .policy_bindings import (
    approval_evidence,
    approval_limit,
    enforce_released_stage,
    mapping_authorized,
    voucher_number,
)


def _petty_cash_transaction_snapshot(row):
    return {
        "fund_id": str(row.fund_id),
        "transaction_number": row.transaction_number,
        "transaction_type": row.transaction_type,
        "transaction_date": row.transaction_date.isoformat(),
        "amount": str(row.amount),
        "status": row.status,
        "journal_entry_id": str(row.journal_entry_id) if row.journal_entry_id else None,
    }


@transaction.atomic
def create_petty_cash_transaction(*, hospital_id, actor, request, data):
    fund = FinancePettyCashFund.objects.select_for_update().filter(
        id=data["fund_id"], hospital_id=hospital_id, is_active=True
    ).first()
    if fund is None:
        raise ValidationError({"fund_id": "Active petty-cash fund was not found."})
    row = FinancePettyCashTransaction.objects.create(
        hospital_id=hospital_id,
        created_by_id=actor.id,
        updated_by_id=actor.id,
        **data,
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.petty_cash_transaction.created",
        module_code="FR-FIN",
        resource_type="FinancePettyCashTransaction",
        resource_id=row.id,
        after_snapshot=_petty_cash_transaction_snapshot(row),
    )
    return row


@transaction.atomic
def submit_petty_cash_transaction(*, hospital_id, transaction_id, actor, request):
    row = FinancePettyCashTransaction.objects.select_for_update().filter(
        id=transaction_id, hospital_id=hospital_id
    ).first()
    if row is None:
        raise NotFound("Petty-cash transaction was not found.")
    if row.status == FinancePettyCashTransactionStatus.SUBMITTED:
        return row
    if row.status != FinancePettyCashTransactionStatus.DRAFT:
        raise ValidationError({"status": "Only draft petty-cash transactions can be submitted."})
    if row.created_by_id != actor.id:
        raise ValidationError({"submitter": "Only the transaction preparer can submit it."})
    row.status = FinancePettyCashTransactionStatus.SUBMITTED
    row.submitted_by_id = actor.id
    row.submitted_at = timezone.now()
    row.updated_by_id = actor.id
    row.save(update_fields=["status", "submitted_by_id", "submitted_at", "updated_by_id", "updated_at"])
    record_audit_event(
        request=request, actor_user=actor, action="finance.petty_cash_transaction.submitted",
        module_code="FR-FIN", resource_type="FinancePettyCashTransaction", resource_id=row.id,
        after_snapshot=_petty_cash_transaction_snapshot(row),
    )
    return row


@transaction.atomic
def decide_petty_cash_transaction(*, hospital_id, transaction_id, actor, request, decision, reason=""):
    row = FinancePettyCashTransaction.objects.select_for_update().filter(
        id=transaction_id, hospital_id=hospital_id
    ).first()
    if row is None:
        raise NotFound("Petty-cash transaction was not found.")
    if row.status != FinancePettyCashTransactionStatus.SUBMITTED:
        raise ValidationError({"status": "Only submitted petty-cash transactions can be reviewed."})
    if actor.id in {row.created_by_id, row.submitted_by_id}:
        raise ValidationError({"approver": "The preparer or submitter cannot review this transaction."})
    before = _petty_cash_transaction_snapshot(row)
    now = timezone.now()
    if decision == "approve":
        row.status = FinancePettyCashTransactionStatus.APPROVED
        row.approved_by_id = actor.id
        row.approved_at = now
        action = "finance.petty_cash_transaction.approved"
    else:
        row.status = FinancePettyCashTransactionStatus.REJECTED
        row.rejected_by_id = actor.id
        row.rejected_at = now
        row.rejection_reason = reason.strip()
        action = "finance.petty_cash_transaction.rejected"
    row.updated_by_id = actor.id
    row.save(update_fields=["status", "approved_by_id", "approved_at", "rejected_by_id", "rejected_at", "rejection_reason", "updated_by_id", "updated_at"])
    record_audit_event(
        request=request, actor_user=actor, action=action, module_code="FR-FIN",
        resource_type="FinancePettyCashTransaction", resource_id=row.id,
        before_snapshot=before, after_snapshot=_petty_cash_transaction_snapshot(row),
        reason=reason.strip() if decision == "reject" else "",
    )
    return row


@transaction.atomic
def post_petty_cash_transaction(*, hospital_id, transaction_id, actor, request):
    # Lock only the transaction row. ``journal_entry`` is nullable, so PostgreSQL
    # cannot apply an unrestricted FOR UPDATE to the outer-joined relation.
    row = FinancePettyCashTransaction.objects.select_for_update(of=("self",)).select_related(
        "fund", "fund__ledger_account", "debit_account", "credit_account"
    ).filter(id=transaction_id, hospital_id=hospital_id).first()
    if row is None:
        raise NotFound("Petty-cash transaction was not found.")
    if row.status == FinancePettyCashTransactionStatus.POSTED:
        return row
    if row.status != FinancePettyCashTransactionStatus.APPROVED:
        raise ValidationError({"status": "Only approved petty-cash transactions can be posted."})
    if row.approved_by_id in {row.created_by_id, row.submitted_by_id}:
        raise ValidationError({"approver": "Petty-cash transaction approval separation is invalid."})
    fund = FinancePettyCashFund.objects.select_for_update().filter(
        id=row.fund_id, hospital_id=hospital_id, is_active=True
    ).first()
    if fund is None:
        raise ValidationError({"fund_id": "The petty-cash fund is inactive or unavailable."})
    if row.transaction_type == FinancePettyCashTransactionType.EXPENSE:
        available = petty_cash_expected_balance(
            hospital_id=hospital_id, fund_id=row.fund_id, as_of_date=row.transaction_date
        )
        if available < row.amount:
            raise ValidationError({"amount": "Petty-cash expense exceeds the posted fund balance on this date."})
    periods = list(FinancialPeriod.objects.select_for_update().filter(
        hospital_id=hospital_id, status=FinancialPeriodStatus.OPEN,
        starts_on__lte=row.transaction_date, ends_on__gte=row.transaction_date,
    )[:2])
    if len(periods) != 1:
        raise ValidationError({"period": "Exactly one open Finance period must contain the transaction date."})
    period = periods[0]
    voucher = create_finance_voucher(
        hospital_id=hospital_id,
        actor=actor,
        request=request,
        data={
            "voucher_number": f"PC-{row.transaction_number[:52]}-{row.id.hex[:8]}",
            "voucher_type": "payment" if row.transaction_type == FinancePettyCashTransactionType.EXPENSE else "receipt",
            "voucher_date": row.transaction_date,
            "period_id": period.id,
            "counterparty": row.payee_or_source,
            "payment_mode": "cash",
            "reference_number": row.reference_number,
            "purpose": row.purpose,
            "amount": row.amount,
            "debit_account_id": row.debit_account_id,
            "credit_account_id": row.credit_account_id,
        },
    )
    posted_voucher = post_finance_voucher(
        hospital_id=hospital_id, voucher_id=voucher.id, actor=actor, request=request
    )
    before = _petty_cash_transaction_snapshot(row)
    row.status = FinancePettyCashTransactionStatus.POSTED
    row.journal_entry_id = posted_voucher.journal_entry_id
    row.posted_by_id = actor.id
    row.posted_at = timezone.now()
    row.updated_by_id = actor.id
    row.save(update_fields=["status", "journal_entry_id", "posted_by_id", "posted_at", "updated_by_id", "updated_at"])
    record_audit_event(
        request=request, actor_user=actor, action="finance.petty_cash_transaction.posted",
        module_code="FR-FIN", resource_type="FinancePettyCashTransaction", resource_id=row.id,
        before_snapshot=before, after_snapshot=_petty_cash_transaction_snapshot(row),
    )
    return row


def petty_cash_expected_balance(*, hospital_id, fund_id, as_of_date):
    rows = FinancePettyCashTransaction.objects.filter(
        hospital_id=hospital_id, fund_id=fund_id,
        transaction_date__lte=as_of_date,
        status=FinancePettyCashTransactionStatus.POSTED,
    ).values_list("transaction_type", "amount")
    balance = Decimal("0.00")
    for transaction_type, amount in rows:
        if transaction_type == FinancePettyCashTransactionType.EXPENSE:
            balance -= amount
        else:
            balance += amount
    return balance


@transaction.atomic
def create_petty_cash_reconciliation(*, hospital_id, fund_id, actor, request, count_date, counted_amount, notes=""):
    fund = FinancePettyCashFund.objects.select_for_update().filter(
        id=fund_id, hospital_id=hospital_id, is_active=True
    ).first()
    if fund is None:
        raise NotFound("Active petty-cash fund was not found.")
    if count_date > timezone.localdate():
        raise ValidationError({"count_date": "Cash count date cannot be in the future."})
    if FinancePettyCashTransaction.objects.filter(
        hospital_id=hospital_id, fund_id=fund_id,
        transaction_date__lte=count_date,
        status__in=(FinancePettyCashTransactionStatus.DRAFT,
                    FinancePettyCashTransactionStatus.SUBMITTED,
                    FinancePettyCashTransactionStatus.APPROVED),
    ).exists():
        raise ValidationError({"count_date": "Resolve every draft or pending movement through the count date before reconciling cash."})
    expected = petty_cash_expected_balance(
        hospital_id=hospital_id, fund_id=fund_id, as_of_date=count_date
    )
    if expected < 0:
        raise ValidationError({"expected_amount": "Posted movements produce a negative fund balance; reconcile the ledger first."})
    row = FinancePettyCashReconciliation.objects.create(
        hospital_id=hospital_id, fund=fund, count_date=count_date,
        expected_amount=expected, counted_amount=counted_amount,
        variance_amount=counted_amount - expected, notes=notes.strip(),
        submitted_by_id=actor.id, submitted_at=timezone.now(),
        created_by_id=actor.id, updated_by_id=actor.id,
    )
    record_audit_event(
        request=request, actor_user=actor, action="finance.petty_cash_reconciliation.submitted",
        module_code="FR-FIN", resource_type="FinancePettyCashReconciliation", resource_id=row.id,
        after_snapshot={"fund_id": str(fund.id), "count_date": count_date.isoformat(),
                        "expected_amount": str(expected), "counted_amount": str(counted_amount),
                        "variance_amount": str(row.variance_amount)},
    )
    return row


@transaction.atomic
def decide_petty_cash_reconciliation(*, hospital_id, reconciliation_id, actor, request, decision, reason=""):
    row = FinancePettyCashReconciliation.objects.select_for_update().filter(
        id=reconciliation_id, hospital_id=hospital_id
    ).first()
    if row is None:
        raise NotFound("Petty-cash reconciliation was not found.")
    if row.status != FinancePettyCashReconciliationStatus.SUBMITTED:
        raise ValidationError({"status": "Only submitted reconciliations can be reviewed."})
    if row.submitted_by_id == actor.id:
        raise ValidationError({"reviewer": "The cash counter cannot review their own reconciliation."})
    row.status = FinancePettyCashReconciliationStatus.APPROVED if decision == "approve" else FinancePettyCashReconciliationStatus.REJECTED
    row.reviewed_by_id = actor.id
    row.reviewed_at = timezone.now()
    row.rejection_reason = reason.strip() if decision == "reject" else ""
    row.updated_by_id = actor.id
    row.save(update_fields=["status", "reviewed_by_id", "reviewed_at", "rejection_reason", "updated_by_id", "updated_at"])
    record_audit_event(
        request=request, actor_user=actor,
        action=f"finance.petty_cash_reconciliation.{decision}d" if decision == "approve" else "finance.petty_cash_reconciliation.rejected",
        module_code="FR-FIN", resource_type="FinancePettyCashReconciliation", resource_id=row.id,
        after_snapshot={"status": row.status, "variance_amount": str(row.variance_amount), "reason": row.rejection_reason},
        reason=row.rejection_reason,
    )
    return row


def consume_settlement_outbox(outbox_id):
    """Post a persisted INS/GOV settlement only through hospital-configured account pairs."""
    import hashlib
    import json

    from django.core.exceptions import ObjectDoesNotExist

    try:
        with transaction.atomic():
            event = (
                IntegrationOutbox.objects.select_for_update(skip_locked=True)
                .filter(
                    id=outbox_id,
                    event_type__in=("ins.claim.settled.v1", "gov.claim.settled.v1"),
                )
                .first()
            )
            if event is None or event.status == OutboxStatus.PUBLISHED:
                return "idempotent"
            payload = event.payload
            source = payload.get("source_module")
            if source not in {"FR-INS", "FR-GOV"} or str(
                payload.get("event_id")
            ) != str(event.event_id):
                raise ValidationError(
                    {"event": "Settlement source identity is invalid."}
                )
            settlement_id = payload.get("settlement_id")
            if source == "FR-INS":
                from apps.insurance.models import (
                    InsuranceSettlement,
                    SettlementFinancePostingStatus,
                )

                settlement = (
                    InsuranceSettlement.objects.select_for_update()
                    .select_related("claim")
                    .get(id=settlement_id)
                )
                amounts = {
                    "settled_amount": settlement.settled_amount,
                    "tds_deducted_amount": settlement.tds_deducted_amount,
                    "disallowed_amount": settlement.disallowed_amount,
                }
                status_field = "finance_posting_status"
                posted_value = SettlementFinancePostingStatus.POSTED
                expected_event_type = "ins.claim.settled.v1"
            else:
                from apps.government_schemes.models import (
                    GovSchemeSettlement,
                    GovSettlementFinancePostingStatus,
                )

                settlement = (
                    GovSchemeSettlement.objects.select_for_update()
                    .select_related("claim")
                    .get(id=settlement_id)
                )
                amounts = {
                    "settled_amount": settlement.settled_amount,
                    "tds_or_deduction_amount": settlement.tds_or_deduction_amount,
                    "disallowed_amount": settlement.disallowed_amount,
                }
                status_field = "finance_posting_status"
                posted_value = GovSettlementFinancePostingStatus.POSTED
                expected_event_type = "gov.claim.settled.v1"
            if (
                event.event_type != expected_event_type
                or settlement.outbox_event_id != event.event_id
            ):
                raise ValidationError(
                    {
                        "event": "Settlement event does not match its persisted source record."
                    }
                )
            from .reconcile_accounts import settlement_source

            if not settlement_source(event, settlement, amounts):
                raise ValidationError("Settlement event differs from the hospital source.")
            entry_ref = str(settlement.id)
            existing = JournalEntry.objects.select_for_update().filter(
                hospital_id=settlement.hospital_id,
                source_system=source,
                source_reference=entry_ref,
            ).first()
            if existing:
                from .reconcile_accounts import settlement_matches
                from .source_controls import verify_settlement

                verify_settlement(existing, settlement, amounts)
                if not settlement_matches(existing, amounts):
                    raise ValidationError("Reconcile existing settlement accounts before acknowledgement.")
                digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
                receipt, _ = IntegrationInbox.objects.select_for_update().get_or_create(
                    consumer_name="FR-FIN", event_id=event.event_id,
                    defaults={"event_type": event.event_type, "idempotency_key": f"{source}:{entry_ref}",
                              "payload_sha256": digest, "payload": payload, "correlation_id": event.correlation_id,
                              "status": InboxStatus.PROCESSED, "processed_at": timezone.now()},
                )
                if (receipt.payload_sha256 != digest or receipt.event_type != event.event_type
                        or receipt.idempotency_key != f"{source}:{entry_ref}"):
                    raise ValidationError("Conflicting settlement replay.")
                if receipt.status != InboxStatus.PROCESSED:
                    receipt.status, receipt.processed_at = InboxStatus.PROCESSED, timezone.now()
                    receipt.save(update_fields=["status","processed_at"])
                event.status = OutboxStatus.PUBLISHED
                event.published_at = event.published_at or timezone.now()
                event.save(update_fields=["status", "published_at"])
                if getattr(settlement, status_field) != posted_value:
                    setattr(settlement, status_field, posted_value)
                    settlement.save(update_fields=[status_field, "updated_at"])
                return "idempotent"

            settlement_date = settlement.settlement_date
            periods = FinancialPeriod.objects.select_for_update().filter(
                hospital_id=settlement.hospital_id,
                starts_on__lte=settlement_date,
                ends_on__gte=settlement_date,
                status=FinancialPeriodStatus.OPEN,
            )
            if periods.count() != 1:
                raise ValidationError(
                    {
                        "period": "Exactly one open Finance period must cover the settlement date."
                    }
                )
            period = periods.first()
            posting_lines = []
            for component, raw_amount in amounts.items():
                amount = _amount(raw_amount, component)
                if amount == 0:
                    continue
                mapping = (
                    FinancePostingMapping.objects.select_for_update()
                    .select_related("debit_account", "credit_account")
                    .filter(
                        hospital_id=settlement.hospital_id,
                        source_system=source,
                        component=component,
                        is_active=True,
                    )
                    .first()
                )
                if not mapping_authorized(mapping, settlement_date):
                    raise ValidationError(
                        {
                            "account_mapping": f"Configure {source} mapping for {component} before posting."
                        }
                    )
                for account in (mapping.debit_account, mapping.credit_account):
                    if (
                        account.hospital_id != settlement.hospital_id
                        or not account.is_active
                        or not account.is_postable
                    ):
                        raise ValidationError(
                            {
                                "account_mapping": "Settlement mapping contains an unavailable account."
                            }
                        )
                posting_lines.extend(
                    (
                        {
                            "account": mapping.debit_account,
                            "debit": amount,
                            "credit": Decimal("0.00"),
                            "description": component,
                        },
                        {
                            "account": mapping.credit_account,
                            "debit": Decimal("0.00"),
                            "credit": amount,
                            "description": component,
                        },
                    )
                )
            if not posting_lines:
                raise ValidationError(
                    {"settlement": "Settlement has no positive accounting components."}
                )
            entry = JournalEntry.objects.create(
                hospital_id=settlement.hospital_id,
                period=period,
                entry_number=f"{source[3:]}-{settlement.settlement_number}",
                entry_date=settlement_date,
                description=f"{source} settlement {settlement.settlement_number}",
                source_system=source,
                source_reference=entry_ref,
                created_by_id=settlement.settled_by_id,
                updated_by_id=settlement.settled_by_id,
            )
            for line in posting_lines:
                JournalLine.objects.create(
                    entry=entry,
                    account=line["account"],
                    debit=line["debit"],
                    credit=line["credit"],
                    description=line["description"],
                    created_by_id=settlement.settled_by_id,
                    updated_by_id=settlement.settled_by_id,
                )
            post_journal_entry(
                hospital_id=settlement.hospital_id,
                entry_id=entry.id,
                actor=settlement.settled_by,
                request=None,
                system_generated=True,
            )
            inbox, created = IntegrationInbox.objects.get_or_create(
                consumer_name="FR-FIN",
                event_id=event.event_id,
                defaults={
                    "event_type": event.event_type,
                    "idempotency_key": f"{source}:{entry_ref}",
                    "payload_sha256": hashlib.sha256(
                        json.dumps(payload, sort_keys=True).encode()
                    ).hexdigest(),
                    "payload": payload,
                    "correlation_id": event.correlation_id,
                    "status": InboxStatus.PROCESSED,
                    "processed_at": timezone.now(),
                },
            )
            if not created and (inbox.event_type != event.event_type or
                    inbox.idempotency_key != f"{source}:{entry_ref}" or
                    inbox.payload_sha256 != hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()):
                raise ValidationError("Conflicting settlement payload.")
            if not created and inbox.status != InboxStatus.PROCESSED:
                inbox.status = InboxStatus.PROCESSED
                inbox.processed_at = timezone.now()
                inbox.save(update_fields=["status", "processed_at"])
            setattr(settlement, status_field, posted_value)
            settlement.save(update_fields=[status_field, "updated_at"])
            event.status = OutboxStatus.PUBLISHED
            event.published_at = timezone.now()
            event.save(update_fields=["status", "published_at"])
            return "processed"
    except ObjectDoesNotExist:
        _mark_settlement_event_retry(outbox_id, "SETTLEMENT_SOURCE_NOT_FOUND")
        return "pending"
    except ValidationError:
        _mark_settlement_event_retry(outbox_id, "FINANCE_CONFIGURATION_REQUIRED")
        return "pending"


def _mark_settlement_event_retry(outbox_id, error_code):
    IntegrationOutbox.objects.filter(id=outbox_id, status=OutboxStatus.PENDING).update(
        attempt_count=models.F("attempt_count") + 1, last_error_code=error_code[:80]
    )


def assert_settlement_posting_configured(*, hospital_id, source_system, components):
    """Fail closed before explicitly requested posting when a nonzero component is unmapped."""
    for component, amount in components.items():
        if _amount(amount, component) <= 0:
            continue
        mapping = (
            FinancePostingMapping.objects.select_related(
                "debit_account", "credit_account"
            )
            .filter(
                hospital_id=hospital_id,
                source_system=source_system,
                component=component,
                is_active=True,
            )
            .first()
        )
        if not mapping_authorized(mapping) or any(
            account.hospital_id != hospital_id
            or not account.is_active
            or not account.is_postable
            for account in (mapping.debit_account, mapping.credit_account)
        ):
            raise NextCareApiError(
                code="FR_FIN_LEDGER_UNAVAILABLE",
                message=f"Configure active FR-FIN account mappings for {source_system} component {component} before settlement posting.",
                status_code=424,
            )


def consume_inventory_outbox(outbox_id):
    """Post FR-INV consumption/disposal outbox events only via validated hospital FinancePostingMapping."""
    import hashlib
    import json

    from django.core.exceptions import ObjectDoesNotExist

    try:
        with transaction.atomic():
            event = (
                IntegrationOutbox.objects.select_for_update(skip_locked=True)
                .filter(
                    id=outbox_id,
                    event_type__in=("inventory.stock_consumed.v1", "inventory.stock_disposed.v1"),
                )
                .first()
            )
            if event is None or event.status == OutboxStatus.PUBLISHED:
                return "idempotent"
            payload = event.payload or {}
            hospital_id = payload.get("hospital_id")
            if not hospital_id and payload.get("store_id"):
                from apps.inventory.models import Store

                store = Store.objects.filter(id=payload["store_id"]).first()
                hospital_id = str(store.hospital_id) if store and store.hospital_id else None
            if not hospital_id:
                raise ValidationError({"hospital_id": "Hospital context is required for inventory GL posting."})

            component = "stock_disposed" if event.event_type == "inventory.stock_disposed.v1" else "stock_consumed"
            entry_ref = str(event.aggregate_id)
            existing = JournalEntry.objects.filter(
                hospital_id=hospital_id,
                source_system="FR-INV",
                source_reference=entry_ref,
            ).first()
            if existing:
                event.status = OutboxStatus.PUBLISHED
                event.published_at = event.published_at or timezone.now()
                event.save(update_fields=["status", "published_at"])
                return "idempotent"

            raw_amount = payload.get("total_value_inr") or "0.00"
            amount = _amount(raw_amount, "total_value_inr")
            if amount <= Decimal("0.00"):
                event.status = OutboxStatus.PUBLISHED
                event.published_at = event.published_at or timezone.now()
                event.save(update_fields=["status", "published_at"])
                return "processed"

            mapping = (
                FinancePostingMapping.objects.select_for_update()
                .select_related("debit_account", "credit_account")
                .filter(
                    hospital_id=hospital_id,
                    source_system="FR-INV",
                    component=component,
                    is_active=True,
                )
                .first()
            )
            if mapping is None:
                raise ValidationError({"account_mapping": f"Configure FR-FIN mapping for FR-INV {component} before posting."})
            for account in (mapping.debit_account, mapping.credit_account):
                if (
                    str(account.hospital_id) != str(hospital_id)
                    or not account.is_active
                    or not account.is_postable
                ):
                    raise ValidationError({"account_mapping": "Inventory GL mapping contains an unavailable account."})

            entry_date = event.occurred_at.date() if event.occurred_at else timezone.now().date()
            periods = FinancialPeriod.objects.select_for_update().filter(
                hospital_id=hospital_id,
                starts_on__lte=entry_date,
                ends_on__gte=entry_date,
                status=FinancialPeriodStatus.OPEN,
            )
            if periods.count() != 1:
                raise ValidationError({"period": "Exactly one open Finance period must cover the inventory event date."})
            period = periods.first()

            from apps.iam.models import User

            actor = User.objects.filter(is_active=True, is_superuser=True).order_by("id").first()
            if actor is None:
                actor = User.objects.filter(is_active=True).order_by("id").first()
            entry = JournalEntry.objects.create(
                hospital_id=hospital_id,
                period=period,
                entry_number=f"INV-{str(event.aggregate_id)[:8].upper()}",
                entry_date=entry_date,
                description=f"FR-INV {component} ({payload.get('movement_number') or payload.get('item_code') or entry_ref})",
                source_system="FR-INV",
                source_reference=entry_ref,
                created_by=actor,
                updated_by=actor,
            )
            JournalLine.objects.create(
                entry=entry,
                account=mapping.debit_account,
                debit=amount,
                credit=Decimal("0.00"),
                description=component,
                created_by=actor,
                updated_by=actor,
            )
            JournalLine.objects.create(
                entry=entry,
                account=mapping.credit_account,
                debit=Decimal("0.00"),
                credit=amount,
                description=component,
                created_by=actor,
                updated_by=actor,
            )
            post_journal_entry(
                hospital_id=hospital_id,
                entry_id=entry.id,
                actor=actor,
                request=None,
                system_generated=True,
            )
            IntegrationInbox.objects.get_or_create(
                consumer_name="FR-FIN",
                event_id=event.event_id,
                defaults={
                    "event_type": event.event_type,
                    "idempotency_key": f"FR-INV:{entry_ref}",
                    "payload_sha256": hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest(),
                    "payload": payload,
                    "correlation_id": event.correlation_id,
                    "status": InboxStatus.PROCESSED,
                    "processed_at": timezone.now(),
                },
            )
            event.status = OutboxStatus.PUBLISHED
            event.published_at = timezone.now()
            event.save(update_fields=["status", "published_at"])
            return "processed"
    except ObjectDoesNotExist:
        _mark_settlement_event_retry(outbox_id, "INVENTORY_SOURCE_NOT_FOUND")
        return "pending"
    except ValidationError:
        _mark_settlement_event_retry(outbox_id, "FINANCE_CONFIGURATION_REQUIRED")
        return "pending"


def _amount(value, field):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({field: "A valid decimal amount is required."}) from exc
    if not amount.is_finite() or amount < 0 or amount.as_tuple().exponent < -2:
        raise ValidationError(
            {field: "Amount must be non-negative with at most two decimal places."}
        )
    return amount.quantize(Decimal("0.01"))


def _lock_and_validate_period_fiscal_year(period):
    years = FiscalYear.objects.select_for_update().filter(
        hospital_id=period.hospital_id, starts_on__lte=period.ends_on,
        ends_on__gte=period.starts_on,
    ).order_by("pk")
    if any(year.status == FiscalYearStatus.CLOSED for year in years):
        raise ValidationError("An overlapping fiscal year is closed.")
    if period.fiscal_year_id:
        fiscal_year = (
            FiscalYear.objects.select_for_update()
            .filter(id=period.fiscal_year_id, hospital_id=period.hospital_id)
            .first()
        )
        if fiscal_year is None or fiscal_year.status != FiscalYearStatus.OPEN:
            raise ValidationError(
                {"period": "The accounting period must belong to an open fiscal year."}
            )


def _create_lines(*, entry, hospital_id, actor, lines):
    for line in lines:
        account = FinanceAccount.objects.filter(
            id=line["account_id"],
            hospital_id=hospital_id,
            is_active=True,
            is_postable=True,
        ).first()
        if account is None:
            raise ValidationError(
                {
                    "lines": "Every line must use an active, postable account in this hospital."
                }
            )
        cost_centre = None
        if line.get("cost_centre_id"):
            cost_centre = FinanceCostCentre.objects.select_for_update().filter(
                id=line["cost_centre_id"], hospital_id=hospital_id, is_active=True
            ).first()
            if cost_centre is None:
                raise ValidationError(
                    {"lines": "Cost centre must be active and belong to this hospital."}
                )
        debit = _amount(line.get("debit", "0"), "debit")
        credit = _amount(line.get("credit", "0"), "credit")
        if (debit > 0) == (credit > 0):
            raise ValidationError(
                {
                    "lines": "Each line must contain exactly one positive debit or credit."
                }
            )
        JournalLine.objects.create(
            entry=entry,
            account=account,
            description=line.get("description", ""),
            cost_centre=cost_centre,
            debit=debit,
            credit=credit,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )


@transaction.atomic
def create_finance_voucher(*, hospital_id, actor, request, data):
    hospital = HospitalProfile.objects.select_for_update().filter(id=hospital_id).first()
    if hospital is None:
        raise ValidationError({"hospital_id": "Hospital was not found."})
    data = dict(data)
    data["voucher_number"] = voucher_number(
        hospital_id, data["voucher_type"], data["voucher_date"], data["voucher_number"]
    )
    if FinanceVoucher.objects.filter(hospital=hospital, voucher_number=data["voucher_number"]).exists():
        raise ValidationError({"voucher_number": "This voucher number is already used by the hospital."})
    period = FinancialPeriod.objects.select_for_update().filter(
        id=data["period_id"], hospital_id=hospital_id, status=FinancialPeriodStatus.OPEN
    ).first()
    if period is None or not period.starts_on <= data["voucher_date"] <= period.ends_on:
        raise ValidationError({"period_id": "Choose an open hospital period containing the voucher date."})
    _lock_and_validate_period_fiscal_year(period)
    debit = FinanceAccount.objects.filter(
        id=data["debit_account_id"], hospital_id=hospital_id, is_active=True, is_postable=True
    ).first()
    credit = FinanceAccount.objects.filter(
        id=data["credit_account_id"], hospital_id=hospital_id, is_active=True, is_postable=True
    ).first()
    if debit is None or credit is None or debit.id == credit.id:
        raise ValidationError({"accounts": "Choose two distinct active postable accounts in this hospital."})
    voucher_type = data["voucher_type"]
    if voucher_type in {FinanceVoucherType.RECEIPT, FinanceVoucherType.PAYMENT}:
        if not data.get("counterparty", "").strip():
            raise ValidationError({"counterparty": "Payer/payee name is required for receipt/payment vouchers."})
        if not data.get("payment_mode", "").strip():
            raise ValidationError({"payment_mode": "Payment mode is required for receipt/payment vouchers."})
    if voucher_type == FinanceVoucherType.RECEIPT and debit.account_type != "asset":
        raise ValidationError({"debit_account_id": "Receipt voucher debit account must be an asset account."})
    if voucher_type == FinanceVoucherType.PAYMENT and credit.account_type != "asset":
        raise ValidationError({"credit_account_id": "Payment voucher credit account must be an asset account."})
    if voucher_type == FinanceVoucherType.CONTRA and (
        debit.account_type != "asset" or credit.account_type != "asset"
    ):
        raise ValidationError({"accounts": "Contra vouchers may transfer only between asset accounts."})
    cost_centre = None
    cost_centre_id = data.get("cost_centre_id")
    if cost_centre_id:
        cost_centre = FinanceCostCentre.objects.filter(id=cost_centre_id, hospital_id=hospital_id, is_active=True).first()
        if cost_centre is None:
            raise ValidationError({"cost_centre_id": "Select an active cost centre in this hospital."})
    amount = _amount(data["amount"], "amount")
    if amount <= 0:
        raise ValidationError({"amount": "Voucher amount must be positive."})
    voucher = FinanceVoucher.objects.create(
        hospital_id=hospital_id, voucher_number=data["voucher_number"], voucher_type=voucher_type,
        voucher_date=data["voucher_date"], period=period,
        counterparty=data.get("counterparty", "").strip(), payment_mode=data.get("payment_mode", "").strip(),
        reference_number=data.get("reference_number", "").strip(), purpose=data["purpose"].strip(), amount=amount,
        debit_account=debit, credit_account=credit, cost_centre=cost_centre,
        created_by_id=actor.id, updated_by_id=actor.id,
    )
    record_audit_event(
        request=request, actor_user=actor, action="finance.voucher.created", module_code="FR-FIN",
        resource_type="FinanceVoucher", resource_id=voucher.id,
        after_snapshot={"voucher_number": voucher.voucher_number, "voucher_type": voucher.voucher_type,
                        "amount": str(voucher.amount), "status": voucher.status},
    )
    return voucher


@transaction.atomic
def submit_finance_voucher(*, hospital_id, voucher_id, actor, request):
    voucher = FinanceVoucher.objects.select_for_update().filter(
        id=voucher_id, hospital_id=hospital_id
    ).first()
    if voucher is None:
        raise ValidationError({"voucher_id": "Finance voucher was not found."})
    if voucher.status != FinanceVoucherStatus.DRAFT:
        raise ValidationError({"status": "Only draft vouchers can be submitted."})
    if voucher.period.status != FinancialPeriodStatus.OPEN or not voucher.period.starts_on <= voucher.voucher_date <= voucher.period.ends_on:
        raise ValidationError({"period": "Voucher must be dated in an open Finance period."})
    voucher.status = FinanceVoucherStatus.SUBMITTED
    voucher.submitted_at = timezone.now()
    voucher.submitted_by_id = actor.id
    voucher.updated_by_id = actor.id
    voucher.save(update_fields=["status", "submitted_at", "submitted_by_id", "updated_by_id", "updated_at"])
    record_audit_event(request=request, actor_user=actor, action="finance.voucher.submitted", module_code="FR-FIN", resource_type="FinanceVoucher", resource_id=voucher.id, after_snapshot={"status": voucher.status})
    return voucher


@transaction.atomic
def decide_finance_voucher(*, hospital_id, voucher_id, actor, request, approved, reason=""):
    voucher = FinanceVoucher.objects.select_for_update().filter(
        id=voucher_id, hospital_id=hospital_id
    ).first()
    if voucher is None:
        raise ValidationError({"voucher_id": "Finance voucher was not found."})
    if voucher.status != FinanceVoucherStatus.SUBMITTED:
        raise ValidationError({"status": "Only submitted vouchers can be decided."})
    if actor.id in {voucher.created_by_id, voucher.submitted_by_id}:
        raise ValidationError({"approver": "The preparer or submitter cannot decide this voucher."})
    if not approved and not reason.strip():
        raise ValidationError({"reason": "A rejection reason is required."})
    policy = {}
    if approved and voucher.voucher_type == FinanceVoucherType.PAYMENT:
        policy = enforce_released_stage(
            hospital_id, actor.id, "payment_voucher", voucher.amount, voucher.voucher_date,
        )
    now = timezone.now()
    voucher.status = FinanceVoucherStatus.APPROVED if approved else FinanceVoucherStatus.REJECTED
    voucher.approved_by_id = actor.id if approved else None
    voucher.approved_at = now if approved else None
    voucher.rejected_by_id = None if approved else actor.id
    voucher.rejected_at = None if approved else now
    voucher.rejection_reason = "" if approved else reason.strip()
    voucher.updated_by_id = actor.id
    voucher.save(update_fields=["status", "approved_by_id", "approved_at", "rejected_by_id", "rejected_at", "rejection_reason", "updated_by_id", "updated_at"])
    record_audit_event(request=request, actor_user=actor, action="finance.voucher.approved" if approved else "finance.voucher.rejected", module_code="FR-FIN", resource_type="FinanceVoucher", resource_id=voucher.id, after_snapshot={"status": voucher.status, "reason": voucher.rejection_reason, **policy})
    return voucher


@transaction.atomic
def post_finance_voucher(*, hospital_id, voucher_id, actor, request):
    voucher = FinanceVoucher.objects.select_for_update().select_related(
        "period", "debit_account", "credit_account"
    ).filter(id=voucher_id, hospital_id=hospital_id).first()
    if voucher is None:
        raise ValidationError({"voucher_id": "Finance voucher was not found."})
    if voucher.status == FinanceVoucherStatus.POSTED:
        return voucher
    if voucher.status != FinanceVoucherStatus.APPROVED:
        raise ValidationError({"status": "Only independently approved vouchers can be posted."})
    from .billing_intake import payment_voucher_link

    payment_voucher_link(voucher)
    if voucher.period.status != FinancialPeriodStatus.OPEN or not voucher.period.starts_on <= voucher.voucher_date <= voucher.period.ends_on:
        raise ValidationError({"period": "Voucher must be dated in an open Finance period."})
    policy = {}
    if voucher.voucher_type == FinanceVoucherType.PAYMENT:
        policy = enforce_released_stage(
            hospital_id, voucher.approved_by_id, "payment_voucher", voucher.amount,
            voucher.voucher_date,
        )
    entry = create_journal_entry(
        hospital_id=hospital_id, actor=actor, request=request,
        data={
            "entry_number": f"V-{voucher.voucher_number[:60]}-{voucher.id.hex[:8]}",
            "period_id": voucher.period_id, "entry_date": voucher.voucher_date,
            "description": f"{voucher.voucher_type.title()} voucher {voucher.voucher_number}: {voucher.purpose}"[:500],
            "source_system": "FR-FIN-VOUCHER", "source_reference": str(voucher.id),
            "lines": [
                {"account_id": voucher.debit_account_id, "debit": voucher.amount, "credit": Decimal("0.00"), "description": voucher.purpose[:300], "cost_centre_id": voucher.cost_centre_id if voucher.voucher_type == FinanceVoucherType.PAYMENT else None},
                {"account_id": voucher.credit_account_id, "debit": Decimal("0.00"), "credit": voucher.amount, "description": voucher.purpose[:300], "cost_centre_id": voucher.cost_centre_id if voucher.voucher_type == FinanceVoucherType.RECEIPT else None},
            ],
        },
    )
    posted_entry = post_journal_entry(
        hospital_id=hospital_id,
        entry_id=entry.id,
        actor=actor,
        request=request,
        system_generated=True,
    )
    voucher.journal_entry = posted_entry
    voucher.status = FinanceVoucherStatus.POSTED
    voucher.posted_at = timezone.now()
    voucher.posted_by_id = actor.id
    voucher.updated_by_id = actor.id
    voucher.save(update_fields=["journal_entry", "status", "posted_at", "posted_by_id", "updated_by_id", "updated_at"])
    record_audit_event(
        request=request, actor_user=actor, action="finance.voucher.posted", module_code="FR-FIN",
        resource_type="FinanceVoucher", resource_id=voucher.id,
        after_snapshot={"journal_entry_id": str(posted_entry.id), "status": voucher.status, **policy},
    )
    return voucher


@transaction.atomic
def submit_specialized_voucher(*, hospital_id, kind, voucher_id, actor, request, data):
    config = {
        "receipt": (FinanceReceiptVoucher, FinanceReceiptVoucherStatus.DRAFT),
        "payment": (FinancePaymentVoucher, FinancePaymentVoucherStatus.DRAFT),
        "contra": (FinanceContraVoucher, FinanceContraVoucherStatus.DRAFT),
    }
    if kind not in config:
        raise ValidationError({"voucher_type": "Unsupported specialized voucher type."})
    model, draft_status = config[kind]
    voucher = model.objects.select_for_update().filter(id=voucher_id, hospital_id=hospital_id).first()
    if voucher is None:
        raise NotFound("Voucher draft was not found.")
    if voucher.workflow_voucher_id:
        return FinanceVoucher.objects.select_for_update().get(
            pk=voucher.workflow_voucher_id, hospital_id=hospital_id
        )
    if JournalEntry.objects.filter(
        hospital_id=hospital_id, source_system="FR-FIN-VOUCHER",
        source_reference=f"{kind}:{voucher.id}",
    ).exists():
        raise ValidationError({"status": "A journal workflow already exists for this voucher draft."})
    if voucher.status != draft_status:
        raise ValidationError({"status": "Only an unlinked draft can enter approval."})
    period = FinancialPeriod.objects.filter(id=data["period_id"], hospital_id=hospital_id, status=FinancialPeriodStatus.OPEN).first()
    transaction_date = voucher.received_on if kind == "receipt" else voucher.payment_date if kind == "payment" else voucher.transfer_date
    if period is None or not period.starts_on <= transaction_date <= period.ends_on:
        raise ValidationError({"period_id": "An open same-hospital period containing the voucher date is required."})
    if kind == "receipt":
        debit_id, credit_id = data.get("debit_account_id"), data.get("credit_account_id")
        counterparty, payment_mode, reference, purpose = voucher.received_from, voucher.payment_mode, voucher.reference_number, voucher.narration or "Receipt voucher"
    elif kind == "payment":
        debit_id, credit_id = data.get("debit_account_id"), data.get("credit_account_id")
        counterparty, payment_mode, reference, purpose = voucher.payee_name, voucher.payment_mode, voucher.reference_number, voucher.narration or "Payment voucher"
    else:
        source, destination = voucher.source_bank_account, voucher.destination_bank_account
        if not source or not destination or source.hospital_id != hospital_id or destination.hospital_id != hospital_id:
            raise ValidationError({"bank_accounts": "Contra posting requires two configured same-hospital bank accounts."})
        if not source.is_active or not destination.is_active:
            raise ValidationError({"bank_accounts": "Both bank accounts must be active."})
        # Match the existing submit_finance_draft_voucher transfer direction.
        debit_id, credit_id = destination.finance_account_id, source.finance_account_id
        counterparty, payment_mode, reference, purpose = "Bank transfer", "bank_transfer", voucher.reference_number, voucher.narration or "Contra voucher"
    if not debit_id or not credit_id:
        raise ValidationError({"accounts": "Explicit debit and credit account mappings are required."})
    generic = create_finance_voucher(
        hospital_id=hospital_id, actor=actor, request=request,
        data={
            "voucher_number": f"{kind[:3].upper()}-{voucher.id.hex[:24]}",
            "voucher_type": kind, "voucher_date": transaction_date, "period_id": period.id,
            "counterparty": counterparty, "payment_mode": payment_mode,
            "reference_number": reference, "purpose": purpose,
            "amount": voucher.amount, "debit_account_id": debit_id,
            "credit_account_id": credit_id,
            "cost_centre_id": voucher.cost_centre_id if kind == "payment" else None,
        },
    )
    voucher.workflow_voucher = generic
    # Preserve the original preparer for maker-checker validation when another user submits.
    if voucher.created_by_id and voucher.created_by_id != actor.id:
        generic.created_by_id = voucher.created_by_id
        generic.save(update_fields=["created_by_id"])
    voucher.updated_by_id = actor.id
    voucher.save(update_fields=["workflow_voucher", "updated_by_id", "updated_at"])
    record_audit_event(request=request, actor_user=actor, action=f"finance.{kind}_voucher.workflow_created", module_code="FR-FIN", resource_type=type(voucher).__name__, resource_id=voucher.id, after_snapshot={"workflow_voucher_id": str(generic.id)})
    return generic


@transaction.atomic
def create_financial_adjustment(*, hospital_id, actor, request, data):
    original = JournalEntry.objects.select_for_update().filter(id=data["original_journal_id"], hospital_id=hospital_id, status=JournalEntryStatus.POSTED).first()
    if original is None:
        raise ValidationError({"original_journal_id": "Select a posted journal in this hospital."})
    if ReceivableInvoice.objects.filter(journal_entry_id=original.id).exists() or PayableInvoice.objects.filter(journal_entry_id=original.id).exists():
        raise ValidationError({"original_journal_id": "AR/AP source journals must use their source correction workflow."})
    adjustment_id = uuid.uuid4()
    entry = create_journal_entry(
        hospital_id=hospital_id, actor=actor, request=request,
        data={
            "entry_number": data["entry_number"], "period_id": data["period_id"],
            "entry_date": data["entry_date"],
            "description": f"Adjustment to {original.entry_number}: {data['reason']}"[:500],
            "source_system": "FR-FIN-ADJUSTMENT", "source_reference": str(adjustment_id),
            "lines": data["lines"],
        },
    )
    adjustment = FinanceFinancialAdjustment.objects.create(
        id=adjustment_id, hospital_id=hospital_id, original_journal=original,
        adjustment_journal=entry, reason=data["reason"].strip(),
        created_by_id=actor.id, updated_by_id=actor.id,
    )
    record_audit_event(request=request, actor_user=actor, action="finance.adjustment.created", module_code="FR-FIN", resource_type="FinanceFinancialAdjustment", resource_id=adjustment.id, after_snapshot={"original_journal_id": str(original.id), "adjustment_journal_id": str(entry.id), "reason": adjustment.reason})
    return adjustment


@transaction.atomic
def post_financial_adjustment(*, hospital_id, adjustment_id, actor, request):
    adjustment = FinanceFinancialAdjustment.objects.select_for_update().select_related("adjustment_journal").filter(id=adjustment_id, hospital_id=hospital_id).first()
    if adjustment is None:
        raise NotFound("Financial adjustment was not found.")
    journal = adjustment.adjustment_journal
    if journal.status == JournalEntryStatus.POSTED:
        return adjustment
    if journal.status != JournalEntryStatus.APPROVED:
        raise ValidationError({"status": "Only independently approved adjustments can be posted."})
    if actor.id in {adjustment.created_by_id, journal.approved_by_id}:
        raise ValidationError({"poster": "Adjustment poster must be independent of preparer and approver."})
    journal = post_journal_entry(hospital_id=hospital_id, entry_id=journal.id, actor=actor, request=request)
    adjustment.adjustment_journal = journal
    adjustment.posted_by_id = actor.id
    adjustment.posted_at = timezone.now()
    adjustment.updated_by_id = actor.id
    adjustment.save(update_fields=["posted_by_id", "posted_at", "updated_by_id", "updated_at"])
    record_audit_event(request=request, actor_user=actor, action="finance.adjustment.posted", module_code="FR-FIN", resource_type="FinanceFinancialAdjustment", resource_id=adjustment.id, after_snapshot={"adjustment_journal_id": str(journal.id), "original_journal_id": str(adjustment.original_journal_id)})
    return adjustment


@transaction.atomic
def create_petty_cash_movement(*, hospital_id, actor, request, data):
    fund = FinancePettyCashFund.objects.select_for_update().filter(id=data["fund_id"], hospital_id=hospital_id, is_active=True).first()
    if not fund:
        raise NotFound("Active petty cash fund was not found.")
    period = FinancialPeriod.objects.select_for_update().filter(
        hospital_id=hospital_id,pk=data["period_id"],status="open",
        starts_on__lte=data["transaction_date"],ends_on__gte=data["transaction_date"]
    ).first()
    if not period:
        raise ValidationError("Select the open period covering the movement date.")
    _lock_and_validate_period_fiscal_year(period)
    kind = data["movement_type"]
    if kind == FinancePettyCashMovementType.VARIANCE:
        raise ValidationError({"movement_type": "Variance records are generated only from independently verified cash counts."})
    assignment_id = data.get("custodian_assignment_id")
    if kind in {FinancePettyCashMovementType.ISSUE, FinancePettyCashMovementType.SETTLEMENT, FinancePettyCashMovementType.RETURN}:
        assignment = FinancePettyCashCustodianAssignment.objects.filter(id=assignment_id, fund=fund, hospital_id=hospital_id, custodian=actor, is_active=True).first()
        if assignment is None:
            raise ValidationError({"custodian_assignment_id": "An active assignment for the acting custodian is required."})
    elif kind == FinancePettyCashMovementType.COUNT:
        active_custodians = FinancePettyCashCustodianAssignment.objects.filter(fund=fund, is_active=True, custodian=actor).exists()
        if active_custodians:
            raise ValidationError({"counter": "Physical cash count must be performed by someone other than the custodian."})
    if kind == FinancePettyCashMovementType.OPENING and FinancePettyCashMovement.objects.filter(fund=fund, movement_type=kind, status=FinancePettyCashMovementStatus.POSTED).exists():
        raise ValidationError({"movement_type": "Opening balance is already posted for this fund."})
    advance_id = data.get("advance_id")
    if advance_id or kind == "return":
        _advance_for_clearance(fund, assignment_id, advance_id, kind, data["transaction_date"],
                               data.get("amount"), data.get("counterpart_account_id"))
    movement = FinancePettyCashMovement.objects.create(
        hospital_id=hospital_id, fund=fund, movement_type=kind, advance_id=advance_id,
        transaction_date=data["transaction_date"], period_id=data["period_id"],
        amount=Decimal("0.00") if kind == FinancePettyCashMovementType.COUNT else data["amount"], physical_cash=data.get("physical_cash"),
        counterpart_account_id=data.get("counterpart_account_id"),
        custodian_assignment_id=assignment_id, description=data["description"].strip(),
        source_reference=data.get("source_reference", ""), created_by_id=actor.id, updated_by_id=actor.id,
    )
    record_audit_event(request=request, actor_user=actor, action="finance.petty_cash_movement.created", module_code="FR-FIN", resource_type="FinancePettyCashMovement", resource_id=movement.id, after_snapshot={"movement_type": kind, "amount": str(movement.amount), "fund_id": str(fund.id)})
    return movement


@transaction.atomic
def transition_petty_cash_movement(*, movement, actor, request, action, reason=""):
    movement = (
        FinancePettyCashMovement.objects.select_for_update(of=("self",))
        .select_related("fund", "custodian_assignment", "period")
        .get(id=movement.id)
    )
    old_status = movement.status
    if action == "submit":
        if movement.status != FinancePettyCashMovementStatus.DRAFT:
            raise ValidationError({"status": "Only draft petty-cash movements can be submitted."})
        movement.status = FinancePettyCashMovementStatus.SUBMITTED
    elif action == "department_approve":
        if movement.status != FinancePettyCashMovementStatus.SUBMITTED:
            raise ValidationError({"status": "Only submitted movements can receive Department review."})
        if actor.id == movement.created_by_id or actor.id == getattr(movement.custodian_assignment, "custodian_id", None):
            raise ValidationError({"approver": "Preparer or custodian cannot perform Department review."})
        movement.status = FinancePettyCashMovementStatus.DEPARTMENT_APPROVED
        movement.department_approved_by_id = actor.id
        movement.department_approved_at = timezone.now()
    elif action in {"approve", "reject"}:
        if movement.status != FinancePettyCashMovementStatus.DEPARTMENT_APPROVED:
            raise ValidationError({"status": "Department approval is required before Finance decision."})
        if actor.id in {movement.created_by_id, movement.department_approved_by_id, getattr(movement.custodian_assignment, "custodian_id", None)}:
            raise ValidationError({"approver": "Finance approver must be independent of preparer, custodian, and Department reviewer."})
        if action == "reject" and not reason.strip():
            raise ValidationError({"reason": "A rejection reason is required."})
        if action == "approve":
            movement.status = FinancePettyCashMovementStatus.APPROVED
            movement.finance_approved_by_id = actor.id
            movement.finance_approved_at = timezone.now()
        else:
            movement.status = FinancePettyCashMovementStatus.REJECTED
            movement.rejected_by_id = actor.id
            movement.rejected_at = timezone.now()
            movement.rejection_reason = reason.strip()
    else:
        raise ValidationError({"action": "Unsupported petty-cash action."})
    movement.updated_by_id = actor.id
    movement.save()
    record_audit_event(request=request, actor_user=actor, action=f"finance.petty_cash_movement.{action}", module_code="FR-FIN", resource_type="FinancePettyCashMovement", resource_id=movement.id, before_snapshot={"status": old_status}, after_snapshot={"status": movement.status, "reason": movement.rejection_reason})
    return movement


def _advance_for_clearance(fund, assignment, key, kind, day, amount, account, *, historical=False):
    if kind not in ("settlement", "return") or not key or not assignment:
        raise ValidationError("Select the original advance for a return or advance settlement.")
    issue = FinancePettyCashMovement.objects.select_for_update().filter(
        pk=key, fund=fund, hospital_id=fund.hospital_id, movement_type="issue",
        custodian_assignment_id=assignment, status="posted", transaction_date__lte=day,
        journal_entry__hospital_id=fund.hospital_id, journal_entry__status="posted",
    ).first()
    if not issue or JournalEntry.objects.filter(reversal_of_id=issue.journal_entry_id).exists():
        raise ValidationError("An unreversed posted advance for this custodian is required.")
    if not historical and FinancePettyCashMovement.objects.filter(
        fund=fund, custodian_assignment_id=assignment, movement_type="return",
        status="posted", advance__isnull=True, counterpart_account_id=issue.counterpart_account_id,
    ).exclude(journal_entry__reversal_entry__status="posted").exists():
        raise ValidationError("Reconcile unlinked historical cash returns before expense clearance.")
    if not amount or amount <= 0 or amount > issue.outstanding_advance():
        raise ValidationError("Amount exceeds the outstanding advance or is not positive.")
    if kind == "return" and account != issue.counterpart_account_id:
        raise ValidationError("Return must reference the original advance account.")
    return issue


def _fund_position(movement):
    if movement.fund.movements.filter(journal_entry__reversal_entry__status="posted",
            journal_entry__reversal_entry__entry_date__gt=movement.transaction_date).exists():
        raise ValidationError("A later posted fund correction exists.")
    rows = FinancePettyCashMovement.objects.filter(
        fund_id=movement.fund_id, hospital_id=movement.hospital_id, status="posted",
    ).exclude(journal_entry__reversal_entry__status="posted").order_by("transaction_date", "posted_at", "pk")
    balance = Decimal("0.00")
    for row in rows:
        if row.transaction_date > movement.transaction_date:
            raise ValidationError("A later posted movement exists. Review the cash history first.")
        if movement.movement_type == "opening_balance":
            raise ValidationError("An opening must be the first posted fund movement.")
        if row.movement_type == "settlement" and row.advance_id:
            continue
        if row.movement_type == "cash_count":
            balance += row.amount if row.variance_is_excess else -row.amount
        elif row.movement_type in ("opening_balance", "return", "replenishment"):
            balance += row.amount
        else:
            balance -= row.amount
    return balance


@transaction.atomic
def post_petty_cash_movement(*, movement, actor, request):
    # The optional counterpart is an outer join and cannot be locked by PostgreSQL.
    movement = FinancePettyCashMovement.objects.select_for_update(
        of=("self", "period")
    ).select_related("fund", "period", "counterpart_account").get(id=movement.id)
    movement.fund = FinancePettyCashFund.objects.select_for_update().get(
        id=movement.fund_id, hospital_id=movement.hospital_id
    )
    if not movement.fund.is_active or movement.period.status!="open":
        raise ValidationError("An active fund and open period are required.")
    _lock_and_validate_period_fiscal_year(movement.period)
    if movement.custodian_assignment_id and not FinancePettyCashCustodianAssignment.objects.select_for_update().filter(
            pk=movement.custodian_assignment_id,hospital_id=movement.hospital_id,
            fund=movement.fund,custodian_id=movement.created_by_id,is_active=True).exists():
        raise ValidationError("Custodian assignment expired after preparation.")
    if movement.status != FinancePettyCashMovementStatus.APPROVED:
        raise ValidationError({"status": "Only Finance-approved movements can post."})
    if actor.id in {movement.created_by_id, movement.department_approved_by_id, movement.finance_approved_by_id}:
        raise ValidationError({"poster": "Poster must be independent of preparer and approvers."})
    policy = {}
    if movement.movement_type == FinancePettyCashMovementType.ISSUE:
        mandate = approval_limit(
            movement.hospital_id,
            movement.finance_approved_by_id,
            "petty_cash_issue",
            movement.amount,
            movement.transaction_date, maker=movement.created_by_id,
        )
        policy = approval_evidence(mandate)
    fund_account = movement.fund.ledger_account
    if not fund_account or not fund_account.is_active or not fund_account.is_postable:
        raise ValidationError({"fund": "Configure an active postable petty-cash asset account before posting."})
    if fund_account.hospital_id != movement.hospital_id or fund_account.account_type != "asset":
        raise ValidationError("Cash ledger must be an asset in this hospital.")
    if movement.counterpart_account_id == fund_account.pk:
        raise ValidationError("Cash ledger and counterpart must be different accounts.")
    balance = _fund_position(movement)
    issue = None
    if movement.advance_id or movement.movement_type == "return":
        issue = _advance_for_clearance(movement.fund, movement.custodian_assignment_id,
            movement.advance_id, movement.movement_type, movement.transaction_date,
            movement.amount, movement.counterpart_account_id)
    if not issue and movement.movement_type in ("issue", "settlement") and movement.amount > balance:
        raise ValidationError("Insufficient posted cash for this movement.")
    if movement.movement_type == FinancePettyCashMovementType.COUNT:
        variance = movement.physical_cash - balance
        if variance == 0:
            movement.amount = Decimal("0.00")
            movement.status = FinancePettyCashMovementStatus.POSTED
            movement.posted_by_id = actor.id
            movement.posted_at = timezone.now()
            movement.updated_by_id = actor.id
            movement.save(update_fields=["amount", "status", "posted_by_id", "posted_at", "updated_by_id", "updated_at"])
            record_audit_event(request=request, actor_user=actor, action="finance.petty_cash_movement.count_reconciled", module_code="FR-FIN", resource_type="FinancePettyCashMovement", resource_id=movement.id, after_snapshot={"physical_cash": str(movement.physical_cash), "book_balance": str(balance), "status": movement.status})
            return movement
        movement.amount = abs(variance)
        movement.variance_is_excess = variance > 0
    account = movement.counterpart_account
    if not account or account.hospital_id != movement.hospital_id or not account.is_active or not account.is_postable:
        raise ValidationError({"counterpart_account_id": "Configure a valid same-hospital counterpart account."})
    if movement.movement_type == FinancePettyCashMovementType.SETTLEMENT and account.account_type != "expense":
        raise ValidationError({"counterpart_account_id": "Expense settlement requires an expense account."})
    if movement.movement_type == FinancePettyCashMovementType.ISSUE and account.account_type != "asset":
        raise ValidationError({"counterpart_account_id": "Cash issue requires an advance asset account."})
    if movement.movement_type in {FinancePettyCashMovementType.VARIANCE, FinancePettyCashMovementType.COUNT} and account.account_type != ("revenue" if movement.variance_is_excess else "expense"):
        raise ValidationError({"counterpart_account_id": "Variance requires a revenue account for excess or expense account for shortage."})
    if movement.movement_type == FinancePettyCashMovementType.REPLENISHMENT and account.account_type != "asset":
        raise ValidationError({"counterpart_account_id": "Replenishment source must be an asset account."})
    if movement.movement_type == FinancePettyCashMovementType.RETURN and account.account_type != "asset":
        raise ValidationError({"counterpart_account_id": "Cash return requires an advance asset account."})
    if movement.movement_type == FinancePettyCashMovementType.OPENING and account.account_type not in {"equity", "liability"}:
        raise ValidationError({"counterpart_account_id": "Opening balance requires an explicit equity or liability account."})
    debit_id, credit_id = fund_account.id, account.id
    if movement.movement_type in {FinancePettyCashMovementType.ISSUE, FinancePettyCashMovementType.SETTLEMENT} or movement.movement_type in {FinancePettyCashMovementType.VARIANCE, FinancePettyCashMovementType.COUNT} and not movement.variance_is_excess:
        debit_id, credit_id = account.id, fund_account.id
    if issue and movement.movement_type == "settlement":
        from .policy_bindings import release, valid_accounts

        advance_account = issue.counterpart_account
        mandate = release(movement.hospital_id, "mapping", movement.transaction_date,
                          source_system="FR-FIN-PETTY", component="advance_settlement")
        if (not advance_account or advance_account.hospital_id != movement.hospital_id
                or not mandate or not valid_accounts(movement.hospital_id, mandate.terms)
                or mandate.terms["debit_code"] != account.code
                or mandate.terms["credit_code"] != advance_account.code):
            raise ValidationError("An approved advance settlement mapping is required.")
        credit_id = advance_account.pk
        policy = {**policy, "mapping": str(mandate.pk), "advance": str(issue.pk)}
    preparer = User.objects.get(id=movement.created_by_id)
    finance_approver = User.objects.get(id=movement.finance_approved_by_id)
    entry = create_journal_entry(hospital_id=movement.hospital_id, actor=preparer, request=request, data={
        "entry_number": f"PC-{movement.id.hex[:28]}", "period_id": movement.period_id,
        "entry_date": movement.transaction_date, "description": f"Petty cash {movement.movement_type}: {movement.description}"[:500],
        "source_system": "FR-FIN-PETTY", "source_reference": str(movement.id),
        "lines": [
            {"account_id": debit_id, "debit": movement.amount, "credit": Decimal("0.00"), "description": movement.description[:300]},
            {"account_id": credit_id, "debit": Decimal("0.00"), "credit": movement.amount, "description": movement.description[:300]},
        ],
    })
    entry = submit_journal_entry(hospital_id=movement.hospital_id, entry_id=entry.id, actor=preparer, request=request)
    entry = approve_journal_entry(hospital_id=movement.hospital_id, entry_id=entry.id, actor=finance_approver, request=request)
    entry = post_journal_entry(hospital_id=movement.hospital_id, entry_id=entry.id, actor=actor, request=request)
    movement.journal_entry = entry
    movement.status = FinancePettyCashMovementStatus.POSTED
    movement.posted_by_id = actor.id
    movement.posted_at = timezone.now()
    movement.updated_by_id = actor.id
    movement.save()
    record_audit_event(request=request, actor_user=actor, action="finance.petty_cash_movement.posted", module_code="FR-FIN", resource_type="FinancePettyCashMovement", resource_id=movement.id, after_snapshot={"journal_entry_id": str(entry.id), "status": movement.status, **policy})
    return movement


@transaction.atomic
def create_journal_entry(*, hospital_id, actor, request, data):
    period = (
        FinancialPeriod.objects.select_for_update()
        .filter(id=data["period_id"], hospital_id=hospital_id)
        .first()
    )
    if period is None or period.status != FinancialPeriodStatus.OPEN:
        raise ValidationError({"period_id": "An open financial period is required."})
    _lock_and_validate_period_fiscal_year(period)
    entry_date = data["entry_date"]
    if not period.starts_on <= entry_date <= period.ends_on:
        raise ValidationError(
            {"entry_date": "Entry date must fall within the selected period."}
        )
    lines = data.get("lines", [])
    if len(lines) < 2:
        raise ValidationError({"lines": "At least two journal lines are required."})
    if JournalEntry.objects.filter(
        hospital_id=hospital_id, entry_number=data["entry_number"]
    ).exists():
        raise ValidationError(
            {"entry_number": "Journal number already exists in this hospital."}
        )
    source_reference = data.get("source_reference", "")
    if (
        source_reference
        and JournalEntry.objects.filter(
            hospital_id=hospital_id,
            source_system=data.get("source_system", "manual"),
            source_reference=source_reference,
        ).exists()
    ):
        raise ValidationError(
            {
                "source_reference": "This source transaction already has a Finance journal."
            }
        )
    entry = JournalEntry.objects.create(
        hospital_id=hospital_id,
        period=period,
        entry_number=data["entry_number"],
        entry_date=entry_date,
        description=data["description"],
        source_system=data.get("source_system", "manual"),
        source_reference=data.get("source_reference", ""),
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    _create_lines(entry=entry, hospital_id=hospital_id, actor=actor, lines=lines)
    entry.total_debit = sum((line.debit for line in entry.lines.all()), Decimal("0.00"))
    entry.total_credit = sum(
        (line.credit for line in entry.lines.all()), Decimal("0.00")
    )
    entry.save(update_fields=["total_debit", "total_credit", "updated_at"])
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.journal_entry.created",
        module_code="FR-FIN",
        resource_type="JournalEntry",
        resource_id=entry.id,
        after_snapshot={
            "entry_number": entry.entry_number,
            "status": entry.status,
            "line_count": len(lines),
        },
    )
    return entry


def _receipt_voucher_snapshot(voucher):
    return {
        "status": voucher.status,
        "received_from": voucher.received_from,
        "received_on": voucher.received_on.isoformat(),
        "amount": f"{voucher.amount:.2f}",
        "payment_mode": voucher.payment_mode,
        "reference_number": voucher.reference_number,
        "narration": voucher.narration,
    }


@transaction.atomic
def create_receipt_voucher_draft(*, hospital_id, actor, request, data):
    """Persist receipt details only; no account mapping or journal is implied."""
    voucher = FinanceReceiptVoucher.objects.create(
        hospital_id=hospital_id,
        created_by_id=actor.id,
        updated_by_id=actor.id,
        **data,
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.receipt_voucher.draft_created",
        module_code="FR-FIN",
        resource_type="FinanceReceiptVoucher",
        resource_id=voucher.id,
        after_snapshot=_receipt_voucher_snapshot(voucher),
    )
    return voucher


@transaction.atomic
def update_receipt_voucher_draft(*, voucher, actor, request, data):
    voucher = FinanceReceiptVoucher.objects.select_for_update().get(
        id=voucher.id, hospital_id=voucher.hospital_id
    )
    if voucher.workflow_voucher_id:
        raise ValidationError({"status": "A voucher linked to an approval workflow is immutable."})
    if voucher.status != FinanceReceiptVoucherStatus.DRAFT:
        raise ValidationError({"status": "Only draft receipt vouchers can be edited."})
    if JournalEntry.objects.filter(hospital_id=voucher.hospital_id, source_system="FR-FIN-VOUCHER", source_reference=f"receipt:{voucher.id}").exists():
        raise ValidationError({"status": "A submitted receipt voucher cannot be edited; create a new draft after review."})
    before_snapshot = _receipt_voucher_snapshot(voucher)
    for field, value in data.items():
        setattr(voucher, field, value)
    voucher.updated_by_id = actor.id
    voucher.save(update_fields=[*data.keys(), "updated_by_id", "updated_at"])
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.receipt_voucher.draft_updated",
        module_code="FR-FIN",
        resource_type="FinanceReceiptVoucher",
        resource_id=voucher.id,
        before_snapshot=before_snapshot,
        after_snapshot=_receipt_voucher_snapshot(voucher),
    )
    return voucher


def _payment_voucher_snapshot(voucher):
    return {
        "status": voucher.status,
        "payment_date": voucher.payment_date.isoformat(),
        "amount": f"{voucher.amount:.2f}",
        "currency_code": voucher.currency_code,
        "payee_type": voucher.payee_type,
        "supplier_id": str(voucher.supplier_id) if voucher.supplier_id else None,
        "cost_centre_id": str(voucher.cost_centre_id)
        if voucher.cost_centre_id
        else None,
        "payment_mode": voucher.payment_mode,
    }


def _contra_voucher_snapshot(voucher):
    return {
        "status": voucher.status,
        "transfer_date": voucher.transfer_date.isoformat(),
        "amount": f"{voucher.amount:.2f}",
        "currency_code": voucher.currency_code,
        "source_bank_account_id": str(voucher.source_bank_account_id)
        if voucher.source_bank_account_id
        else None,
        "destination_bank_account_id": str(voucher.destination_bank_account_id)
        if voucher.destination_bank_account_id
        else None,
    }


def _create_finance_draft_voucher(*, model, hospital_id, actor, request, data, kind):
    voucher = model.objects.create(
        hospital_id=hospital_id,
        created_by_id=actor.id,
        updated_by_id=actor.id,
        **data,
    )
    snapshot = (
        _payment_voucher_snapshot(voucher)
        if kind == "payment"
        else _contra_voucher_snapshot(voucher)
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action=f"finance.{kind}_voucher.draft_created",
        module_code="FR-FIN",
        resource_type=f"Finance{kind.title()}Voucher",
        resource_id=voucher.id,
        after_snapshot=snapshot,
    )
    return voucher


@transaction.atomic
def create_payment_voucher_draft(*, hospital_id, actor, request, data):
    return _create_finance_draft_voucher(
        model=FinancePaymentVoucher,
        hospital_id=hospital_id,
        actor=actor,
        request=request,
        data=data,
        kind="payment",
    )


@transaction.atomic
def create_contra_voucher_draft(*, hospital_id, actor, request, data):
    return _create_finance_draft_voucher(
        model=FinanceContraVoucher,
        hospital_id=hospital_id,
        actor=actor,
        request=request,
        data=data,
        kind="contra",
    )


def _update_finance_draft_voucher(
    *, model, status_value, voucher, actor, request, data, kind
):
    locked = model.objects.select_for_update().get(
        id=voucher.id, hospital_id=voucher.hospital_id
    )
    if locked.workflow_voucher_id:
        raise ValidationError({"status": "A voucher linked to an approval workflow is immutable."})
    if locked.status != status_value:
        raise ValidationError({"status": "Only draft vouchers can be edited."})
    if JournalEntry.objects.filter(
        hospital_id=locked.hospital_id,
        source_system="FR-FIN-VOUCHER",
        source_reference=f"{kind}:{locked.id}",
    ).exists():
        raise ValidationError({"status": "A submitted voucher cannot be edited; create a new draft after review."})
    snapshot_fn = (
        _payment_voucher_snapshot if kind == "payment" else _contra_voucher_snapshot
    )
    before = snapshot_fn(locked)
    update_fields = []
    for field, value in data.items():
        target = field[:-3] if field.endswith("_id") else field
        setattr(locked, field, value)
        update_fields.append(target)
    locked.updated_by_id = actor.id
    locked.save(update_fields=[*update_fields, "updated_by_id", "updated_at"])
    record_audit_event(
        request=request,
        actor_user=actor,
        action=f"finance.{kind}_voucher.draft_updated",
        module_code="FR-FIN",
        resource_type=f"Finance{kind.title()}Voucher",
        resource_id=locked.id,
        before_snapshot=before,
        after_snapshot=snapshot_fn(locked),
    )
    return locked


@transaction.atomic
def update_payment_voucher_draft(*, voucher, actor, request, data):
    return _update_finance_draft_voucher(
        model=FinancePaymentVoucher,
        status_value=FinancePaymentVoucherStatus.DRAFT,
        voucher=voucher,
        actor=actor,
        request=request,
        data=data,
        kind="payment",
    )


@transaction.atomic
def update_contra_voucher_draft(*, voucher, actor, request, data):
    return _update_finance_draft_voucher(
        model=FinanceContraVoucher,
        status_value=FinanceContraVoucherStatus.DRAFT,
        voucher=voucher,
        actor=actor,
        request=request,
        data=data,
        kind="contra",
    )


@transaction.atomic
def submit_finance_draft_voucher(*, hospital_id, voucher_type, voucher_id, actor, request, debit_account_id=None, credit_account_id=None):
    models_by_type = {
        "receipt": FinanceReceiptVoucher,
        "payment": FinancePaymentVoucher,
        "contra": FinanceContraVoucher,
    }
    model = models_by_type.get(voucher_type)
    if model is None:
        raise NotFound("Finance voucher type was not found.")
    voucher = model.objects.select_for_update().filter(id=voucher_id, hospital_id=hospital_id).first()
    if voucher is None:
        raise NotFound("Finance voucher draft was not found.")
    if voucher.workflow_voucher_id:
        raise ValidationError({"status": "A controlled voucher workflow already exists."})
    source_reference = f"{voucher_type}:{voucher.id}"
    existing = JournalEntry.objects.filter(
        hospital_id=hospital_id, source_system="FR-FIN-VOUCHER", source_reference=source_reference
    ).first()
    if existing:
        if existing.status == JournalEntryStatus.SUBMITTED:
            return existing
        raise ValidationError({"status": "A journal workflow already exists for this voucher draft."})
    if voucher.status != "draft":
        raise ValidationError({"status": "Only draft vouchers can be submitted."})
    if voucher_type == "receipt":
        entry_date = voucher.received_on
        amount = voucher.amount
        description = f"Receipt voucher from {voucher.received_from}: {voucher.narration or voucher.reference_number}"
        debit_id, credit_id = debit_account_id, credit_account_id
        debit = FinanceAccount.objects.filter(id=debit_id, hospital_id=hospital_id, is_active=True, is_postable=True).first()
        credit = FinanceAccount.objects.filter(id=credit_id, hospital_id=hospital_id, is_active=True, is_postable=True).first()
        if debit is None or credit is None or debit.id == credit.id or debit.account_type != "asset":
            raise ValidationError({"accounts": "Receipt requires distinct active postable accounts and an asset debit account."})
    elif voucher_type == "payment":
        entry_date = voucher.payment_date
        amount = voucher.amount
        description = f"Payment voucher to {voucher.payee_name}: {voucher.narration or voucher.reference_number}"
        debit = FinanceAccount.objects.filter(id=debit_account_id, hospital_id=hospital_id, is_active=True, is_postable=True).first()
        credit = FinanceAccount.objects.filter(id=credit_account_id, hospital_id=hospital_id, is_active=True, is_postable=True).first()
        if debit is None or credit is None or debit.id == credit.id or credit.account_type != "asset":
            raise ValidationError({"accounts": "Payment requires distinct active postable accounts and an asset credit account."})
    else:
        entry_date = voucher.transfer_date
        amount = voucher.amount
        description = f"Contra transfer: {voucher.narration or voucher.reference_number}"
        if not voucher.source_bank_account_id or not voucher.destination_bank_account_id:
            raise ValidationError({"bank_accounts": "Select both source and destination bank accounts before submission."})
        source = FinanceBankAccount.objects.select_related("finance_account").filter(
            id=voucher.source_bank_account_id, hospital_id=hospital_id, is_active=True,
            finance_account__is_active=True, finance_account__is_postable=True,
            finance_account__account_type="asset",
        ).first()
        destination = FinanceBankAccount.objects.select_related("finance_account").filter(
            id=voucher.destination_bank_account_id, hospital_id=hospital_id, is_active=True,
            finance_account__is_active=True, finance_account__is_postable=True,
            finance_account__account_type="asset",
        ).first()
        if source is None or destination is None or source.finance_account_id == destination.finance_account_id:
            raise ValidationError({"bank_accounts": "Choose two distinct active hospital bank accounts linked to postable asset accounts."})
        debit, credit = destination.finance_account, source.finance_account
    periods = list(FinancialPeriod.objects.select_for_update().filter(
        hospital_id=hospital_id, status=FinancialPeriodStatus.OPEN,
        starts_on__lte=entry_date, ends_on__gte=entry_date,
    )[:2])
    if len(periods) != 1:
        raise ValidationError({"period": "Exactly one open Finance period must contain the voucher date."})
    entry = create_journal_entry(
        hospital_id=hospital_id, actor=actor, request=request,
        data={
            "entry_number": f"FV-{voucher_type[:2].upper()}-{voucher.id.hex[:20]}",
            "period_id": periods[0].id, "entry_date": entry_date,
            "description": description.strip()[:500],
            "source_system": "FR-FIN-VOUCHER",
            "source_reference": source_reference,
            "lines": [
                {"account_id": debit.id, "debit": amount, "credit": Decimal("0.00"), "description": description[:300]},
                {"account_id": credit.id, "debit": Decimal("0.00"), "credit": amount, "description": description[:300]},
            ],
        },
    )
    return submit_journal_entry(hospital_id=hospital_id, entry_id=entry.id, actor=actor, request=request)


def _expense_draft_snapshot(expense):
    return {
        "status": expense.status,
        "expense_date": expense.expense_date.isoformat(),
        "amount": f"{expense.amount:.2f}",
        "currency_code": expense.currency_code,
        "settlement_method": expense.settlement_method,
        "reference_number": expense.reference_number,
        "expense_type": expense.expense_type,
        "employee_claim_details": expense.employee_claim_details,
        "emergency_justification": expense.emergency_justification,
        "category_id": str(expense.category_id) if expense.category_id else None,
        "subcategory_id": str(expense.subcategory_id)
        if expense.subcategory_id
        else None,
        "cost_centre_id": str(expense.cost_centre_id)
        if expense.cost_centre_id
        else None,
    }


@transaction.atomic
def create_expense_draft(*, hospital_id, actor, request, data):
    """Capture an unclassified expense proposal; do not approve or post it."""
    expense = FinanceExpenseDraft.objects.create(
        hospital_id=hospital_id,
        created_by_id=actor.id,
        updated_by_id=actor.id,
        **data,
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.expense.draft_created",
        module_code="FR-FIN",
        resource_type="FinanceExpenseDraft",
        resource_id=expense.id,
        after_snapshot=_expense_draft_snapshot(expense),
    )
    return expense


@transaction.atomic
def update_expense_draft(*, expense, actor, request, data):
    locked = (
        FinanceExpenseDraft.objects.select_for_update()
        .filter(
            id=expense.id,
            hospital_id=expense.hospital_id,
        )
        .first()
    )
    if locked is None:
        raise ValidationError({"expense_id": "Expense draft was not found."})
    if locked.status not in {
        FinanceExpenseDraftStatus.DRAFT,
        FinanceExpenseDraftStatus.REJECTED,
    }:
        raise ValidationError({"status": "Only draft or rejected expenses can be edited."})

    before = _expense_draft_snapshot(locked)
    update_fields = []
    for field, value in data.items():
        setattr(locked, field, value)
        update_fields.append(field)
    locked.updated_by_id = actor.id
    locked.save(update_fields=[*update_fields, "updated_by_id", "updated_at"])
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.expense.draft_updated",
        module_code="FR-FIN",
        resource_type="FinanceExpenseDraft",
        resource_id=locked.id,
        before_snapshot=before,
        after_snapshot=_expense_draft_snapshot(locked),
    )
    return locked


def _expense_attempt_snapshot(attempt):
    return {
        "attempt_number": attempt.attempt_number,
        "submitted_by_id": str(attempt.submitted_by_id),
        "submitted_at": attempt.submitted_at.isoformat(),
        "evidence_exception_reason": attempt.evidence_exception_reason,
    }


def effective_authorities():
    latest = FinanceAuthorityApplication.objects.filter(
        authority_id=models.OuterRef("pk")
    ).order_by("-created_at").values("effective_until")[:1]
    return FinanceExpenseApprovalAuthority.objects.annotate(
        expires=models.Subquery(latest)
    ).filter(models.Q(expires__isnull=True) | models.Q(expires__gt=timezone.now()))


def _expense_authority(*, hospital_id, actor, stage, amount, department_id=None):
    authority = effective_authorities().select_for_update().filter(
        hospital_id=hospital_id,
        approver_id=actor.id,
        stage=stage,
        department_id=department_id,
        is_active=True,
    ).first()
    if authority is None:
        raise ValidationError({"approver": "No active authority is configured for this approver and approval stage."})
    if amount > authority.maximum_amount:
        raise ValidationError({"amount": "This expense exceeds your configured approval limit and must be escalated."})
    return authority


def _validate_expense_for_submission(*, expense, hospital_id, exception_reason):
    errors = {}
    if not expense.description.strip():
        errors["description"] = "Expense description is required."
    if expense.amount <= 0:
        errors["amount"] = "Amount must be greater than zero."
    if not expense.payee_name.strip():
        errors["payee_name"] = "Payee or vendor details are required."
    if not expense.reference_number.strip():
        errors["reference_number"] = "A source reference is required before submission."
    elif FinanceExpenseDraft.objects.filter(
        hospital_id=hospital_id, reference_number=expense.reference_number
    ).exclude(id=expense.id).exists():
        errors["reference_number"] = "Source reference must be unique within this hospital."
    if expense.expense_type != "petty_cash_expense" and expense.settlement_method not in FinanceExpenseSettlementMethod.values:
        errors["settlement_method"] = "Select bank transfer, cheque, or cash as the requested settlement method."
    if not expense.expense_type:
        errors["expense_type"] = "Select an expense type before submission."
    if expense.expense_type == "employee_reimbursement" and not expense.employee_claim_details.strip():
        errors["employee_claim_details"] = "Employee claim details are required."
    if expense.expense_type == "emergency_operational_expense" and not expense.emergency_justification.strip():
        errors["emergency_justification"] = "Emergency expense justification is required."
    if expense.category_id is None or expense.subcategory_id is None:
        errors["category_id"] = "An active category and subcategory are required before submission."
    else:
        category = FinanceExpenseCategory.objects.filter(
            id=expense.category_id, hospital_id=hospital_id, parent__isnull=True, is_active=True
        ).first()
        subcategory = FinanceExpenseCategory.objects.filter(
            id=expense.subcategory_id, hospital_id=hospital_id,
            parent_id=expense.category_id, is_active=True,
        ).first()
        if category is None or subcategory is None:
            errors["category_id"] = "Category and subcategory must be active and belong to this hospital."
    cost_centre = (
        FinanceCostCentre.objects.select_related("department")
        .filter(id=expense.cost_centre_id, hospital_id=hospital_id, is_active=True)
        .first()
        if expense.cost_centre_id else None
    )
    if cost_centre is None or cost_centre.department_id is None:
        errors["cost_centre_id"] = "Submission requires an active cost centre linked to a department."
    elif cost_centre.department.hospital_id != hospital_id:
        errors["cost_centre_id"] = "Cost centre department must belong to this hospital."

    creator = User.objects.filter(id=expense.created_by_id).first()
    if creator is None or not creator.is_active or creator.account_state != AccountState.ACTIVE or creator.identity_type != IdentityType.STAFF:
        errors["created_by_id"] = "Expense creator must be an active staff identity."

    category_ids = [expense.category_id, expense.subcategory_id]
    policies = list(FinanceExpenseEvidencePolicy.objects.select_for_update().filter(
        hospital_id=hospital_id, category_id__in=category_ids, is_active=True
    ).values_list("evidence_type", flat=True))
    if not policies:
        errors["evidence"] = "Configure required evidence for this category before submission."
    else:
        allowed_evidence_by_type = {
            "vendor_expense": {"supplier_invoice_bill"},
            "employee_reimbursement": {"employee_receipt", "employee_claim_details"},
            "petty_cash_expense": {"petty_cash_receipt", "petty_cash_exception_justification"},
            "recurring_expense": {"recurring_period_invoice"},
            "advance_expense": {"approved_advance_request", "advance_settlement"},
            "emergency_operational_expense": {"emergency_expense_evidence"},
        }
        unsupported_types = set(policies) - allowed_evidence_by_type.get(expense.expense_type, set())
        if unsupported_types:
            errors["evidence_policy"] = "Configured evidence types are incompatible with this expense type; update the category policy."
        safe_types = set(FinanceExpenseEvidence.objects.filter(
            expense_id=expense.id, status=FinanceAttachmentStatus.SAFE
        ).values_list("evidence_type", flat=True))
        missing_types = sorted(set(policies) - safe_types)
        if missing_types and not exception_reason:
            errors["evidence"] = "Required evidence is missing or has not passed scanning. An authorized exception and reason are required to continue."
    if errors:
        raise ValidationError(errors)
    return cost_centre.department_id


@transaction.atomic
def submit_expense(*, hospital_id, expense_id, actor, request, evidence_exception_reason=""):
    expense = FinanceExpenseDraft.objects.select_for_update().filter(
        id=expense_id, hospital_id=hospital_id
    ).first()
    if expense is None:
        raise ValidationError({"expense_id": "Expense was not found."})
    if expense.status not in {FinanceExpenseDraftStatus.DRAFT, FinanceExpenseDraftStatus.REJECTED}:
        raise ValidationError({"status": "Only a draft or rejected expense can be submitted."})
    if evidence_exception_reason and not evidence_exception_reason.strip():
        raise ValidationError({"evidence_exception_reason": "Exception reason cannot be blank."})
    department_id = _validate_expense_for_submission(
        expense=expense, hospital_id=hospital_id, exception_reason=evidence_exception_reason
    )
    department_authorities = list(effective_authorities().select_for_update().filter(
        hospital_id=hospital_id, stage=FinanceExpenseApprovalStage.DEPARTMENT,
        department_id=department_id, is_active=True, maximum_amount__gte=expense.amount,
    ).values_list("id", flat=True))
    if not department_authorities:
        raise ValidationError({"approver": "No configured department approver has sufficient authority for this expense."})
    finance_authorities = list(effective_authorities().select_for_update().filter(
        hospital_id=hospital_id, stage=FinanceExpenseApprovalStage.FINANCE,
        department__isnull=True, is_active=True, maximum_amount__gte=expense.amount,
    ).values_list("id", flat=True))
    if not finance_authorities:
        raise ValidationError({"approver": "No configured Finance approver has sufficient authority for this expense."})
    attempt_number = (expense.approval_attempts.aggregate(max_number=models.Max("attempt_number"))["max_number"] or 0) + 1
    now = timezone.now()
    attempt = FinanceExpenseApprovalAttempt.objects.create(
        expense=expense, attempt_number=attempt_number, submitted_by_id=actor.id,
        submitted_at=now, evidence_exception_reason=evidence_exception_reason.strip(),
        created_by_id=actor.id, updated_by_id=actor.id,
    )
    before = _expense_draft_snapshot(expense)
    expense.status = FinanceExpenseDraftStatus.SUBMITTED
    expense.updated_by_id = actor.id
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('nextcare.finance.expense_transition', %s, true)",
            [f"{expense.id}:{expense.status}"],
        )
    expense.save(update_fields=["status", "updated_by_id", "updated_at"])
    record_audit_event(
        request=request, actor_user=actor, action="finance.expense.submitted",
        module_code="FR-FIN", resource_type="FinanceExpenseDraft", resource_id=expense.id,
        before_snapshot=before,
        after_snapshot={**_expense_draft_snapshot(expense), "approval_attempt": _expense_attempt_snapshot(attempt)},
    )
    return expense


@transaction.atomic
def decide_expense(*, hospital_id, expense_id, actor, stage, decision, reason, request):
    expense = (
        FinanceExpenseDraft.objects.select_for_update(of=("self",))
        .select_related("cost_centre__department")
        .filter(id=expense_id, hospital_id=hospital_id)
        .first()
    )
    if expense is None:
        raise ValidationError({"expense_id": "Expense was not found."})
    if actor.id == expense.created_by_id:
        raise ValidationError({"approver": "The expense creator cannot approve or reject their own expense."})
    if not reason.strip() and decision == FinanceExpenseDecision.REJECTED:
        raise ValidationError({"reason": "A rejection reason is required."})
    if expense.status == FinanceExpenseDraftStatus.SUBMITTED:
        expected_stage = FinanceExpenseApprovalStage.DEPARTMENT
        department_id = expense.cost_centre.department_id if expense.cost_centre_id else None
    elif expense.status == FinanceExpenseDraftStatus.DEPARTMENT_APPROVED:
        expected_stage = FinanceExpenseApprovalStage.FINANCE
        department_id = None
    else:
        raise ValidationError({"status": "Expense is not awaiting an approval decision."})
    if stage != expected_stage:
        raise ValidationError({"stage": f"Expense is awaiting {expected_stage} approval."})
    _expense_authority(
        hospital_id=hospital_id, actor=actor, stage=stage, amount=expense.amount,
        department_id=department_id,
    )
    attempt = expense.approval_attempts.order_by("-attempt_number").first()
    if attempt is None:
        raise ValidationError({"approval_attempt": "Submitted expense has no approval attempt."})
    existing = attempt.decisions.filter(stage=stage).first()
    if existing:
        if existing.decision == decision and existing.decided_by_id == actor.id and existing.reason == reason.strip():
            return expense
        raise ValidationError({"status": "This approval stage already has a recorded decision."})
    now = timezone.now()
    decision_record = FinanceExpenseApprovalDecision.objects.create(
        attempt=attempt, stage=stage, decision=decision, decided_by_id=actor.id,
        decided_at=now, reason=reason.strip(), created_by_id=actor.id, updated_by_id=actor.id,
    )
    before = _expense_draft_snapshot(expense)
    expense.status = (
        FinanceExpenseDraftStatus.REJECTED
        if decision == FinanceExpenseDecision.REJECTED
        else FinanceExpenseDraftStatus.DEPARTMENT_APPROVED
        if stage == FinanceExpenseApprovalStage.DEPARTMENT
        else FinanceExpenseDraftStatus.APPROVED
    )
    expense.updated_by_id = actor.id
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('nextcare.finance.expense_transition', %s, true)",
            [f"{expense.id}:{expense.status}"],
        )
    expense.save(update_fields=["status", "updated_by_id", "updated_at"])
    record_audit_event(
        request=request, actor_user=actor,
        action=f"finance.expense.{stage}.{decision}", module_code="FR-FIN",
        resource_type="FinanceExpenseDraft", resource_id=expense.id,
        before_snapshot=before,
        after_snapshot={**_expense_draft_snapshot(expense), "decision": {
            "stage": decision_record.stage, "decision": decision_record.decision,
            "decided_by_id": str(decision_record.decided_by_id),
            "decided_at": decision_record.decided_at.isoformat(),
            "reason": decision_record.reason,
        }},
    )
    return expense


@transaction.atomic
def submit_approved_expense_for_payment(*, hospital_id, expense_id, actor, request, debit_account_id, credit_account_id):
    expense = FinanceExpenseDraft.objects.select_for_update().filter(
        id=expense_id, hospital_id=hospital_id
    ).first()
    if expense is None:
        raise NotFound("Expense was not found.")
    if expense.status != FinanceExpenseDraftStatus.APPROVED:
        raise ValidationError({"status": "Only fully approved expenses can be submitted for payment."})
    source_reference = f"expense:{expense.id}"
    if JournalEntry.objects.filter(
        hospital_id=hospital_id, source_system="FR-FIN-EXPENSE", source_reference=str(expense.id)
    ).exists() or expense.payout_attempts.exists():
        raise ValidationError({"status": "This expense already uses the accrual and payout workflow."})
    existing = JournalEntry.objects.filter(
        hospital_id=hospital_id, source_system="FR-FIN-EXPENSE", source_reference=source_reference
    ).first()
    if existing:
        if existing.status == JournalEntryStatus.SUBMITTED:
            if (existing.total_debit != expense.amount or existing.total_credit != expense.amount
                    or not existing.lines.filter(account_id=debit_account_id, debit=expense.amount).exists()
                    or not existing.lines.filter(account_id=credit_account_id, credit=expense.amount).exists()):
                raise ValidationError({"accounts": "Submitted payment journal differs from this request."})
            return existing
        raise ValidationError({"status": "An expense payment journal already exists; use its maker-checker lifecycle."})
    debit = FinanceAccount.objects.filter(
        id=debit_account_id, hospital_id=hospital_id, is_active=True, is_postable=True, account_type="expense"
    ).first()
    credit = FinanceAccount.objects.filter(
        id=credit_account_id, hospital_id=hospital_id, is_active=True, is_postable=True, account_type="asset"
    ).first()
    if debit is None or credit is None or debit.id == credit.id:
        raise ValidationError({"accounts": "Choose an active expense debit account and asset cash/bank credit account."})
    periods = list(FinancialPeriod.objects.select_for_update().filter(
        hospital_id=hospital_id, status=FinancialPeriodStatus.OPEN,
        starts_on__lte=expense.expense_date, ends_on__gte=expense.expense_date,
    )[:2])
    if len(periods) != 1:
        raise ValidationError({"period": "Exactly one open period must contain the expense date."})
    description = f"Expense payment: {expense.payee_name} — {expense.description}"[:500]
    entry = create_journal_entry(
        hospital_id=hospital_id, actor=actor, request=request,
        data={
            "entry_number": f"FE-{expense.id.hex[:24]}", "period_id": periods[0].id,
            "entry_date": expense.expense_date, "description": description,
            "source_system": "FR-FIN-EXPENSE", "source_reference": source_reference,
            "lines": [
                {"account_id": debit.id, "debit": expense.amount, "credit": Decimal("0.00"),
                 "description": description[:300], "cost_centre_id": expense.cost_centre_id},
                {"account_id": credit.id, "debit": Decimal("0.00"), "credit": expense.amount, "description": description[:300]},
            ],
        },
    )
    return submit_journal_entry(hospital_id=hospital_id, entry_id=entry.id, actor=actor, request=request)


@transaction.atomic
def submit_opening_balances(*, hospital_id, actor, request, data):
    period = FinancialPeriod.objects.select_for_update().filter(
        id=data["period_id"], hospital_id=hospital_id, status=FinancialPeriodStatus.OPEN
    ).first()
    if period is None:
        raise ValidationError({"period_id": "Select an open Finance period in this hospital."})
    _lock_and_validate_period_fiscal_year(period)
    existing = JournalEntry.objects.select_for_update().filter(
        hospital_id=hospital_id, source_system="FR-FIN-OPENING",
        source_reference=f"period:{period.id}",
    ).first()
    if existing:
        from collections import Counter

        if (existing.status == JournalEntryStatus.SUBMITTED
                and existing.entry_number == data["entry_number"]
                and existing.description == data["description"].strip()
                and Counter(existing.lines.values_list("account_id","cost_centre_id","description","debit","credit"))
                    == Counter((line["account_id"],line.get("cost_centre_id"),line.get("description",""),
                                line["debit"],line["credit"]) for line in data["lines"])):
            return existing
        raise ValidationError({"period_id": "An opening balance journal already exists for this period."})
    account_ids = {line["account_id"] for line in data["lines"]}
    account_rows = FinanceAccount.objects.filter(
        id__in=account_ids, hospital_id=hospital_id, is_active=True,
        is_postable=True, account_type__in=("asset", "liability", "equity"),
    )
    if account_rows.count() != len(account_ids):
        raise ValidationError({"lines": "Opening balance lines must use active, postable asset, liability or equity accounts in this hospital."})
    if not account_rows.filter(account_type="equity").exists():
        raise ValidationError({"lines": "Include the approved opening equity or retained earnings account explicitly."})
    entry = create_journal_entry(
        hospital_id=hospital_id, actor=actor, request=request,
        data={
            "entry_number": data["entry_number"], "period_id": period.id,
            "entry_date": period.starts_on,
            "description": data["description"].strip(),
            "source_system": "FR-FIN-OPENING",
            "source_reference": f"period:{period.id}",
            "lines": data["lines"],
        },
    )
    if entry.total_debit <= 0 or entry.total_debit != entry.total_credit:
        raise ValidationError({"lines": "Opening balance journal must be balanced."})
    return submit_journal_entry(
        hospital_id=hospital_id, entry_id=entry.id, actor=actor, request=request
    )


def verify_ap_acknowledgement(payable):
    """Lock and recheck the imported source before authorizing a journal."""
    from uuid import UUID

    try:
        key = UUID(payable.source_reference)
    except (TypeError, ValueError) as exc:
        raise ValidationError({"source_reference": "Expected a Procurement handoff UUID."}) from exc
    row = scoped_ap_handoffs(payable.hospital_id).select_related(
        "supplier", "supplier_invoice", "purchase_order"
    ).select_for_update().filter(pk=key, supplier_id=payable.supplier_id).first()
    if not row or (
        row.status != ApHandoffStatus.PENDING_FINANCE_INTEGRATION
        or row.supplier_invoice.ap_handoff_status != row.status
        or row.return_credit_amount < 0
        or not row.supplier.is_active
        or row.supplier_invoice.match_status != "exact_match"
        or row.supplier_invoice.invoice_number != payable.invoice_number
        or row.supplier_invoice.invoice_date != payable.invoice_date
        or row.gross_invoice_amount != row.supplier_invoice.submitted_amount
        or row.net_payable_amount != row.gross_invoice_amount - row.return_credit_amount
        or row.net_payable_amount != payable.amount or payable.currency != "INR"
    ):
        raise ValidationError({"source_reference": "Procurement source no longer matches this payable."})
    return key


def scoped_ap_handoffs(hospital_id):
    from django.db.models import F

    if not hospital_id:
        return AccountsPayableHandoff.objects.none()
    return AccountsPayableHandoff.objects.filter(
        hospital_id=hospital_id, supplier__hospital_id=hospital_id,
        supplier_invoice__hospital_id=hospital_id,
        supplier_invoice__supplier_id=F("supplier_id"),
        supplier_invoice__purchase_order_id=F("purchase_order_id"),
        purchase_order__supplier_id=F("supplier_id"),
    )


def require_procurement_contract():
    from apps.administration.models import SystemConfiguration

    now = timezone.now()
    cfg = SystemConfiguration.objects.select_for_update().filter(
        config_key="procurement.approved_finance_contract", is_active=True, effective_from__lte=now
    ).filter(models.Q(effective_to__isnull=True) | models.Q(effective_to__gt=now)).first()
    if not cfg or not isinstance(cfg.config_value, dict) or cfg.config_value.get("contract_approved") is not True:
        raise NextCareApiError(
            code="PROCUREMENT_FINANCE_CONTRACT_UNAVAILABLE",
            message="Explicit approval of the Procurement AP contract is required.",
            status_code=424,
        )


@transaction.atomic
def import_procurement_ap_handoff(*, hospital_id, actor, request, handoff_id, due_date=None):
    handoff = scoped_ap_handoffs(hospital_id).select_for_update().select_related(
        "supplier", "supplier_invoice", "purchase_order"
    ).filter(
        id=handoff_id,
        status=ApHandoffStatus.PENDING_FINANCE_INTEGRATION,
        hospital_id=hospital_id,
    ).first()
    if handoff is None:
        existing_handoff = scoped_ap_handoffs(hospital_id).filter(id=handoff_id).first()
        if existing_handoff and existing_handoff.status == ApHandoffStatus.POSTED:
            raise ValidationError({"handoff_id": "This Procurement handoff is already acknowledged as posted."})
        raise NotFound("Pending Procurement AP handoff was not found in this hospital.")
    # The handoff lock serializes imports. Posting locks the payable first,
    # so taking the payable lock here would invert that order on replay.
    existing = PayableInvoice.objects.filter(
        hospital_id=hospital_id, source_system="FR-PRO", source_reference=str(handoff.id)
    ).first()
    if existing:
        verify_ap_acknowledgement(existing)
        return existing
    invoice = handoff.supplier_invoice
    if (invoice.ap_handoff_status != handoff.status
            or handoff.return_credit_amount < 0
            or invoice.submitted_amount != handoff.gross_invoice_amount
            or handoff.net_payable_amount != handoff.gross_invoice_amount - handoff.return_credit_amount):
        raise ValidationError({"handoff_id": "Reconcile invoice status, gross amount and return credits before import."})
    if not handoff.supplier.is_active:
        raise ValidationError({"supplier": "Supplier is inactive; Finance AP import is blocked."})
    if invoice.match_status != "exact_match":
        raise ValidationError({"handoff_id": "Only an exactly matched Procurement supplier invoice can enter Finance AP."})
    if handoff.net_payable_amount <= 0:
        raise ValidationError({"net_payable_amount": "A zero or negative net payable cannot create an AP invoice."})
    if (handoff.gross_invoice_amount != invoice.submitted_amount or
            handoff.net_payable_amount != handoff.gross_invoice_amount - handoff.return_credit_amount):
        raise ValidationError({"handoff_id": "Invoice, return credits and handoff totals do not reconcile."})
    if due_date is None and handoff.supplier.payment_terms_days is not None:
        from datetime import timedelta

        due_date = invoice.invoice_date + timedelta(days=handoff.supplier.payment_terms_days)
    if due_date is None:
        raise ValidationError({"due_date": "Supplier payment terms are unset; provide the approved invoice due date."})
    if due_date < invoice.invoice_date:
        raise ValidationError({"due_date": "Due date cannot precede supplier invoice date."})
    if len(invoice.invoice_number) > 80:
        raise ValidationError({"invoice_number": "Supplier invoice number exceeds the Finance AP limit."})
    if PayableInvoice.objects.filter(
        hospital_id=hospital_id, supplier_id=handoff.supplier_id,
        invoice_number=invoice.invoice_number,
    ).exists():
        raise ValidationError({"invoice_number": "A Finance AP invoice already uses this supplier and invoice number."})
    detail = (
        f"Procurement handoff {handoff.handoff_number}; gross INR {handoff.gross_invoice_amount}; "
        f"approved return credits INR {handoff.return_credit_amount}; net payable INR {handoff.net_payable_amount}."
    )
    payable = PayableInvoice.objects.create(
        hospital_id=hospital_id, supplier=handoff.supplier,
        invoice_number=invoice.invoice_number, invoice_date=invoice.invoice_date,
        due_date=due_date, description=detail[:500], amount=handoff.net_payable_amount,
        source_system="FR-PRO", source_reference=str(handoff.id),
        created_by_id=actor.id, updated_by_id=actor.id,
    )
    SubledgerInvoiceLine.objects.create(
        payable_invoice=payable, line_number=1,
        description=f"Net payable from Procurement handoff {handoff.handoff_number}",
        quantity=Decimal("1.000"), unit_price=handoff.net_payable_amount,
        line_total=handoff.net_payable_amount,
        created_by_id=actor.id, updated_by_id=actor.id,
    )
    record_audit_event(
        request=request, actor_user=actor, action="finance.procurement_ap_handoff.imported",
        module_code="FR-FIN", resource_type="PayableInvoice", resource_id=payable.id,
        after_snapshot={"handoff_id": str(handoff.id), "invoice_number": payable.invoice_number,
                        "gross_amount": str(handoff.gross_invoice_amount),
                        "return_credit_amount": str(handoff.return_credit_amount),
                        "net_payable_amount": str(payable.amount), "status": payable.status},
    )
    return payable


@transaction.atomic
def update_draft_journal_entry(*, hospital_id, entry_id, actor, request, data):
    entry = (
        JournalEntry.objects.select_for_update()
        .filter(id=entry_id, hospital_id=hospital_id)
        .first()
    )
    if entry is None:
        raise NotFound("Journal entry was not found.")
    if entry.status != JournalEntryStatus.DRAFT:
        raise ValidationError({"status": "Only draft journal entries can be edited."})
    if entry.source_system == "FR-FIN-BILLING":
        raise ValidationError("Imported journal lines are bound to the approved event.")
    if entry.reversal_of_id:
        raise ValidationError("Reversal lines and source identity must remain unchanged.")
    period_id = data.get("period_id", entry.period_id)
    period = (
        FinancialPeriod.objects.select_for_update()
        .filter(
            id=period_id, hospital_id=hospital_id, status=FinancialPeriodStatus.OPEN
        )
        .first()
    )
    if period is None:
        raise ValidationError({"period_id": "An open financial period is required."})
    _lock_and_validate_period_fiscal_year(period)
    entry_date = data.get("entry_date", entry.entry_date)
    if not period.starts_on <= entry_date <= period.ends_on:
        raise ValidationError(
            {"entry_date": "Entry date must fall within the selected period."}
        )
    before = {
        "entry_number": entry.entry_number,
        "period_id": str(entry.period_id),
        "entry_date": entry.entry_date.isoformat(),
        "description": entry.description,
        "line_count": entry.lines.count(),
    }
    for field in ("entry_number", "description", "source_system", "source_reference"):
        if field in data:
            setattr(entry, field, data[field])
    entry.period = period
    entry.entry_date = entry_date
    entry.updated_by_id = actor.id
    entry.save()
    if "lines" in data:
        entry.lines.all().delete()
        _create_lines(
            entry=entry, hospital_id=hospital_id, actor=actor, lines=data["lines"]
        )
    entry.total_debit = sum((line.debit for line in entry.lines.all()), Decimal("0.00"))
    entry.total_credit = sum(
        (line.credit for line in entry.lines.all()), Decimal("0.00")
    )
    entry.save(update_fields=["total_debit", "total_credit", "updated_at"])
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.journal_entry.updated",
        module_code="FR-FIN",
        resource_type="JournalEntry",
        resource_id=entry.id,
        before_snapshot=before,
        after_snapshot={
            "entry_number": entry.entry_number,
            "status": entry.status,
            "line_count": entry.lines.count(),
        },
    )
    return entry


@transaction.atomic
def submit_journal_entry(*, hospital_id, entry_id, actor, request):
    entry = (
        JournalEntry.objects.select_for_update()
        .filter(id=entry_id, hospital_id=hospital_id)
        .first()
    )
    if entry is None:
        raise NotFound("Journal entry was not found.")
    if entry.status == JournalEntryStatus.SUBMITTED:
        return entry
    if entry.status != JournalEntryStatus.DRAFT:
        raise ValidationError(
            {"status": "Only draft journal entries can be submitted."}
        )
    lines = list(entry.lines.select_for_update().all())
    if len(lines) < 2:
        raise ValidationError({"lines": "At least two journal lines are required."})
    debit = sum((line.debit for line in lines), Decimal("0.00"))
    credit = sum((line.credit for line in lines), Decimal("0.00"))
    if debit <= 0 or debit != credit:
        raise ValidationError(
            {
                "balance": "Journal entry must have equal positive debit and credit totals before submission."
            }
        )
    period = (
        FinancialPeriod.objects.select_for_update()
        .filter(
            id=entry.period_id,
            hospital_id=hospital_id,
            status=FinancialPeriodStatus.OPEN,
        )
        .first()
    )
    if period is None or not period.starts_on <= entry.entry_date <= period.ends_on:
        raise ValidationError(
            {
                "period": "Journal entry must use an open period that includes its entry date."
            }
        )
    for line in lines:
        if not FinanceAccount.objects.filter(
            id=line.account_id,
            hospital_id=hospital_id,
            is_active=True,
            is_postable=True,
        ).exists():
            raise ValidationError(
                {
                    "accounts": "Every journal line must use an active postable account in this hospital."
                }
            )
    entry.status = JournalEntryStatus.SUBMITTED
    entry.submitted_by_id = actor.id
    entry.submitted_at = timezone.now()
    entry.updated_by_id = actor.id
    entry.save(
        update_fields=[
            "status",
            "submitted_by_id",
            "submitted_at",
            "updated_by_id",
            "updated_at",
        ]
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.journal_entry.submitted",
        module_code="FR-FIN",
        resource_type="JournalEntry",
        resource_id=entry.id,
        after_snapshot={
            "status": entry.status,
            "total_debit": str(debit),
            "total_credit": str(credit),
        },
    )
    return entry


@transaction.atomic
def approve_journal_entry(*, hospital_id, entry_id, actor, request):
    entry = (
        JournalEntry.objects.select_for_update()
        .filter(id=entry_id, hospital_id=hospital_id)
        .first()
    )
    if entry is None:
        raise NotFound("Journal entry was not found.")
    if entry.status == JournalEntryStatus.APPROVED:
        return entry
    if entry.status != JournalEntryStatus.SUBMITTED:
        raise ValidationError(
            {"status": "Only submitted journal entries can be approved."}
        )
    if actor.id in {entry.created_by_id, entry.submitted_by_id}:
        raise ValidationError(
            {
                "approver": "Journal creator or submitter cannot approve the same journal."
            }
        )
    mandate = None
    policy = {}
    if entry.source_system=="FR-FIN-ADJUSTMENT":
        mandate = approval_limit(hospital_id, actor.id, "financial_adjustment", entry.total_debit,
                                 entry.entry_date, submitted=entry.submitted_at, maker=entry.created_by_id)
        policy = approval_evidence(mandate)
    entry.status = JournalEntryStatus.APPROVED
    entry.approved_by_id = actor.id
    entry.approved_at = timezone.now()
    entry.updated_by_id = actor.id
    entry.save(
        update_fields=[
            "status",
            "approved_by_id",
            "approved_at",
            "updated_by_id",
            "updated_at",
        ]
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.journal_entry.approved",
        module_code="FR-FIN",
        resource_type="JournalEntry",
        resource_id=entry.id,
        after_snapshot={
            "status": entry.status,
            "submitted_by_id": str(entry.submitted_by_id),
            **policy,
        },
    )
    return entry


@transaction.atomic
def reject_journal_entry(*, hospital_id, entry_id, actor, reason, request):
    entry = (
        JournalEntry.objects.select_for_update()
        .filter(id=entry_id, hospital_id=hospital_id)
        .first()
    )
    if entry is None:
        raise NotFound("Journal entry was not found.")
    if entry.status == JournalEntryStatus.REJECTED:
        if entry.rejection_reason == reason:
            return entry
        raise ValidationError({"status": "This journal was already rejected."})
    if entry.status != JournalEntryStatus.SUBMITTED:
        raise ValidationError(
            {"status": "Only submitted journal entries can be rejected."}
        )
    if actor.id in {entry.created_by_id, entry.submitted_by_id}:
        raise ValidationError(
            {"reviewer": "Journal creator or submitter cannot reject the same journal."}
        )
    entry.status = JournalEntryStatus.REJECTED
    entry.rejected_by_id = actor.id
    entry.rejected_at = timezone.now()
    entry.rejection_reason = reason.strip()
    entry.updated_by_id = actor.id
    entry.save(
        update_fields=[
            "status",
            "rejected_by_id",
            "rejected_at",
            "rejection_reason",
            "updated_by_id",
            "updated_at",
        ]
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.journal_entry.rejected",
        module_code="FR-FIN",
        resource_type="JournalEntry",
        resource_id=entry.id,
        after_snapshot={"status": entry.status, "reason": entry.rejection_reason},
    )
    return entry


@transaction.atomic
def reverse_journal_entry(
    *, hospital_id, entry_id, actor, request, period_id, reversal_date, reason
):
    original = (
        JournalEntry.objects.select_for_update()
        .filter(id=entry_id, hospital_id=hospital_id, status=JournalEntryStatus.POSTED)
        .first()
    )
    if original is None:
        raise NotFound("Journal entry was not found.")
    from apps.insurance.reversals import check_reversal

    check_reversal(original, actor)
    if PayableInvoice.objects.filter(journal_entry_id=original.id).exists():
        raise ValidationError({"journal": "Invoice journals must use the credit or cancellation workflow."})
    linked_ar = ReceivableInvoice.objects.select_for_update().filter(journal_entry_id=original.id).first()
    if linked_ar:
        from apps.billing.corrections import reversal_clearance

        if linked_ar.hospital_id != hospital_id:
            raise ValidationError("Receivable hospital mismatch.")
        reversal_clearance(linked_ar, actor)
    if original.reversal_of_id:
        raise ValidationError("A reversal cannot itself be reversed. Use a reviewed adjustment.")
    if SubledgerAllocation.objects.filter(
        voucher__journal_entry_id=original.id, reversed_at__isnull=True
    ).exists():
        raise ValidationError(
            {"journal": "Reverse active voucher allocations before reversing the journal."}
        )
    existing = JournalEntry.objects.filter(reversal_of_id=original.id).first()
    if existing:
        if (existing.reversal_reason != reason.strip() or existing.entry_date != reversal_date
                or str(existing.period_id) != str(period_id)):
            raise ValidationError(
                {"reversal": "A reversal already exists with a different reason."}
            )
        return existing
    period = (
        FinancialPeriod.objects.select_for_update()
        .filter(
            id=period_id, hospital_id=hospital_id, status=FinancialPeriodStatus.OPEN
        )
        .first()
    )
    if period is None or not period.starts_on <= reversal_date <= period.ends_on:
        raise ValidationError(
            {"period_id": "Select an open period containing the reversal date."}
        )
    if reversal_date < original.entry_date:
        raise ValidationError("A reversal cannot predate the original entry.")
    _lock_and_validate_period_fiscal_year(period)
    original_lines = list(
        original.lines.select_for_update().select_related("account").all()
    )
    if len(original_lines) < 2:
        raise ValidationError(
            {"journal": "The posted journal has no reversible lines."}
        )
    if (sum(line.debit for line in original_lines)!=original.total_debit
            or sum(line.credit for line in original_lines)!=original.total_credit
            or original.total_debit!=original.total_credit):
        raise ValidationError("Original journal totals do not match the posted lines.")
    from .source_reversals import clearance, reserve

    instruction = clearance(original, request, reversal_date, reason.strip())
    reversal = JournalEntry.objects.create(
        hospital_id=hospital_id,
        period=period,
        entry_number=f"REV-{original.entry_number[:54]}-{str(original.id)[:8]}",
        entry_date=reversal_date,
        description=f"Reversal of {original.entry_number}: {reason.strip()}"[:500],
        source_system="FR-FIN-REVERSAL",
        source_reference=str(original.id),
        reversal_of=original,
        total_debit=original.total_credit,
        total_credit=original.total_debit,
        reversal_reason=reason.strip(),
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    reserve(reversal, instruction)
    for line in original_lines:
        JournalLine.objects.create(
            entry=reversal,
            account=line.account,
            cost_centre_id=line.cost_centre_id,
            description=f"Reversal: {line.description}"[:300],
            debit=line.credit,
            credit=line.debit,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.journal_entry.reversal_created",
        module_code="FR-FIN",
        resource_type="JournalEntry",
        resource_id=reversal.id,
        before_snapshot={
            "original_entry_id": str(original.id),
            "original_entry_number": original.entry_number,
        },
        after_snapshot={
            "reversal_entry_id": str(reversal.id),
            "reason": reversal.reversal_reason,
            "status": reversal.status,
        },
    )
    return reversal


@transaction.atomic
def post_journal_entry(
    *, hospital_id, entry_id, actor, request, system_generated=False
):
    entry = (
        JournalEntry.objects.select_for_update()
        .select_related("period")
        .filter(id=entry_id, hospital_id=hospital_id)
        .first()
    )
    if entry is None:
        raise NotFound("Journal entry was not found.")
    if entry.status == JournalEntryStatus.POSTED:
        return entry
    if system_generated:
        if (
            entry.source_system
            not in {
                "FR-PRL",
                "FR-INS",
                "FR-GOV",
                "FR-FIN-VOUCHER",
                "FR-FIN-SUBLEDGER",
            }
            or entry.status != JournalEntryStatus.DRAFT
        ):
            raise ValidationError(
                {
                    "status": "Only trusted system-generated draft journals can use integration posting."
                }
            )
    elif entry.status != JournalEntryStatus.APPROVED:
        raise ValidationError(
            {"status": "Only approved journal entries can be posted."}
        )
    approval_policy = {}
    if entry.source_system == "FR-FIN-BILLING":
        from .billing_intake import validate_journal

        validate_journal(entry)
    if entry.source_system == "FR-FIN-ADJUSTMENT":
        mandate = approval_limit(
            hospital_id, entry.approved_by_id, "financial_adjustment",
            entry.total_debit, entry.entry_date, submitted=entry.submitted_at,
            decision_at=entry.approved_at, maker=entry.created_by_id,
        )
        approval_policy = approval_evidence(mandate)
    if entry.source_system == "FR-FIN-ADJUSTMENT" and actor.id in {
        entry.created_by_id,
        entry.submitted_by_id,
        entry.approved_by_id,
    }:
        raise ValidationError(
            {"poster": "Adjustment preparer, submitter, and approver cannot post the adjustment."}
        )
    period = (
        FinancialPeriod.objects.select_for_update()
        .filter(id=entry.period_id, hospital_id=hospital_id)
        .first()
    )
    if period is None:
        raise ValidationError(
            {"period": "Journal entry period does not belong to this hospital."}
        )
    if period.status != FinancialPeriodStatus.OPEN:
        raise ValidationError(
            {"period": "Posting to a closed period is not permitted."}
        )
    _lock_and_validate_period_fiscal_year(period)
    if not period.starts_on <= entry.entry_date <= period.ends_on:
        raise ValidationError(
            {"entry_date": "Entry date is outside the financial period."}
        )
    lines = list(entry.lines.select_for_update().all())
    if len(lines) < 2:
        raise ValidationError({"lines": "At least two journal lines are required."})
    if entry.reversal_of_id:
        from collections import Counter

        source = JournalEntry.objects.filter(pk=entry.reversal_of_id,hospital_id=hospital_id,
                                             status=JournalEntryStatus.POSTED).first()
        if (not source or entry.source_reference!=str(source.pk)
                or entry.source_system!="FR-FIN-REVERSAL"
                or Counter((line.account_id,line.cost_centre_id,line.credit,line.debit) for line in lines)
                != Counter(source.lines.values_list("account_id","cost_centre_id","debit","credit"))
                or SubledgerAllocation.objects.filter(voucher__journal_entry=source,reversed_at__isnull=True).exists()):
            raise ValidationError("Reversal does not exactly offset the original unallocated journal.")
        from .source_reversals import clearance

        clearance(source, request, entry.entry_date, entry.reversal_reason, entry)
    account_ids = {line.account_id for line in lines}
    accounts = {
        account.id: account
        for account in FinanceAccount.objects.select_for_update().filter(
            id__in=account_ids, hospital_id=hospital_id
        )
    }
    if set(accounts) != account_ids:
        raise ValidationError(
            {"accounts": "All journal accounts must belong to this hospital."}
        )
    debit = sum((line.debit for line in lines), Decimal("0.00"))
    credit = sum((line.credit for line in lines), Decimal("0.00"))
    if debit <= 0 or debit != credit:
        raise ValidationError(
            {
                "balance": "Journal entry must have equal positive debit and credit totals."
            }
        )
    if any(
        not accounts[line.account_id].is_active
        or not accounts[line.account_id].is_postable
        for line in lines
    ):
        raise ValidationError(
            {
                "accounts": "All journal accounts must be active, postable, and in this hospital."
            }
        )
    before = {"status": entry.status}
    entry.total_debit = debit
    entry.total_credit = credit
    entry.status = JournalEntryStatus.POSTED
    entry.posted_at = timezone.now()
    entry.posted_by_id = actor.id
    entry.updated_by_id = actor.id
    if system_generated:
        # The migration trigger does not accept a source_system label as proof
        # of an internal posting. This transaction-local marker is set only by
        # the trusted integration service path and must identify this journal.
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('nextcare.finance.system_posting', %s, true)",
                [str(entry.id)],
            )
    entry.save(
        update_fields=[
            "total_debit",
            "total_credit",
            "status",
            "posted_at",
            "posted_by_id",
            "updated_by_id",
            "updated_at",
        ]
    )
    if entry.source_system == "FR-FIN-BILLING" or entry.reversal_of_id:
        from .billing_intake import sync_recognition

        sync_recognition(entry, actor)
    if entry.reversal_of_id:
        from apps.insurance.reversals import check_reversal

        from .billing_intake import journal_sync
        from .models import ReceivableInvoice as BillingReceivable

        check_reversal(entry.reversal_of, actor, entry, request)

        linked = BillingReceivable.objects.select_for_update().filter(
            hospital_id=hospital_id, journal_entry_id=entry.reversal_of_id, source_system="FR-BIL",
        ).first()
        if linked:
            from apps.billing.corrections import cancel_final, reversal_clearance

            bill, review = reversal_clearance(linked, actor)
            journal_sync(linked, entry, actor, request, reversal=True)
            cancel_final(bill, review)
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.journal_entry.posted",
        module_code="FR-FIN",
        resource_type="JournalEntry",
        resource_id=entry.id,
        before_snapshot=before,
        after_snapshot={
            "status": entry.status,
            "total_debit": str(debit),
            "total_credit": str(credit),
            **approval_policy,
        },
    )
    return entry


@transaction.atomic
def post_payroll_accounting_batch(*, hospital_id, batch_id, actor, request):
    """Consume one explicitly hospital-scoped Payroll batch without account defaults."""
    batch = (
        PayrollAccountingBatch.objects.select_for_update()
        .select_related("payroll_run__period")
        .filter(id=batch_id, hospital_id=hospital_id)
        .first()
    )
    if batch is None:
        raise ValidationError({"batch_id": "Payroll accounting batch was not found."})
    if batch.status == AccountingBatchStatus.POSTED:
        existing = JournalEntry.objects.filter(
            hospital_id=hospital_id,
            source_system="FR-PRL",
            source_reference=batch.batch_reference,
        ).first()
        if (existing and existing.status == JournalEntryStatus.POSTED
                and existing.total_debit == batch.total_debit
                and existing.total_credit == batch.total_credit
                and existing.total_debit == existing.total_credit
                and not JournalEntry.objects.filter(reversal_of=existing).exists()):
            return existing
        raise ValidationError(
            {"batch": "Batch is marked posted without a matching finance entry."}
        )
    if batch.status != AccountingBatchStatus.READY_FOR_POSTING:
        raise ValidationError(
            {"batch": "Only ready-for-posting batches can be consumed."}
        )
    if _amount(batch.total_debit, "total_debit") != _amount(
        batch.total_credit, "total_credit"
    ):
        raise ValidationError({"batch": "Payroll batch is not balanced."})
    try:
        period = FinancialPeriod.objects.get(
            hospital_id=hospital_id,
            starts_on__lte=batch.payroll_run.period.end_date,
            ends_on__gte=batch.payroll_run.period.end_date,
            status=FinancialPeriodStatus.OPEN,
        )
    except FinancialPeriod.DoesNotExist as exc:
        raise ValidationError(
            {
                "period": "Configure one open finance period covering the payroll batch date."
            }
        ) from exc
    except FinancialPeriod.MultipleObjectsReturned as exc:
        raise ValidationError(
            {"period": "Finance period configuration is ambiguous."}
        ) from exc
    translated = []
    for line in batch.journal_lines:
        if not isinstance(line, dict) or not (
            line.get("account_code") or line.get("mapping_key")
        ):
            raise ValidationError(
                {"batch": "Payroll batch contains an invalid journal line."}
            )
        if line.get("mapping_key"):
            mapping = (
                FinancePostingMapping.objects.select_for_update()
                .select_related("debit_account", "credit_account")
                .filter(
                    hospital_id=hospital_id,
                    source_system="FR-PRL",
                    component=line["mapping_key"],
                    is_active=True,
                )
                .first()
            )
            if not mapping_authorized(mapping, batch.payroll_run.period.end_date):
                raise ValidationError(
                    {
                        "account_mapping": f"Configure an active FR-PRL mapping for {line['mapping_key']} before posting."
                    }
                )
            debit = _amount(line.get("debit", "0"), "debit")
            credit = _amount(line.get("credit", "0"), "credit")
            if (debit > 0) == (credit > 0):
                raise ValidationError(
                    {
                        "batch": "Each payroll journal line must have exactly one positive side."
                    }
                )
            account = mapping.debit_account if debit > 0 else mapping.credit_account
            if (
                account.hospital_id != hospital_id
                or not account.is_active
                or not account.is_postable
            ):
                raise ValidationError(
                    {
                        "account_mapping": "Configured payroll account is not active and postable in this hospital."
                    }
                )
            translated.append({"account": account, "debit": debit, "credit": credit})
            continue
        account = FinanceAccount.objects.filter(
            hospital_id=hospital_id,
            code=line["account_code"],
            is_active=True,
            is_postable=True,
        ).first()
        if account is None:
            raise ValidationError(
                {
                    "account_mapping": f"Configure active postable account {line['account_code']} before posting."
                }
            )
        line_debit = _amount(line.get("debit", "0"), "debit")
        line_credit = _amount(line.get("credit", "0"), "credit")
        if (line_debit > 0) == (line_credit > 0):
            raise ValidationError(
                {
                    "batch": "Each payroll journal line must have exactly one positive side."
                }
            )
        translated.append(
            {"account": account, "debit": line_debit, "credit": line_credit}
        )
    line_debit_total = sum((line["debit"] for line in translated), Decimal("0.00"))
    line_credit_total = sum((line["credit"] for line in translated), Decimal("0.00"))
    if len(translated) < 2 or line_debit_total != line_credit_total:
        raise ValidationError(
            {"batch": "Payroll batch journal lines are not balanced."}
        )
    if line_debit_total != _amount(
        batch.total_debit, "total_debit"
    ) or line_credit_total != _amount(batch.total_credit, "total_credit"):
        raise ValidationError(
            {"batch": "Payroll batch totals do not match its journal lines."}
        )
    entry = JournalEntry.objects.create(
        hospital_id=hospital_id,
        period=period,
        entry_number=f"PRL-{batch.batch_reference}",
        entry_date=batch.payroll_run.period.end_date,
        description=f"Payroll posting {batch.payroll_run.run_number}",
        source_system="FR-PRL",
        source_reference=batch.batch_reference,
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    for row in translated:
        JournalLine.objects.create(
            entry=entry,
            account=row["account"],
            debit=row["debit"],
            credit=row["credit"],
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
    posted = post_journal_entry(
        hospital_id=hospital_id,
        entry_id=entry.id,
        actor=actor,
        request=request,
        system_generated=True,
    )
    batch.status = AccountingBatchStatus.POSTED
    batch.external_finance_reference = posted.entry_number
    batch.posted_at = timezone.now()
    batch.updated_by_id = actor.id
    batch.save(
        update_fields=[
            "status",
            "external_finance_reference",
            "posted_at",
            "updated_by_id",
            "updated_at",
        ]
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.payroll_batch.posted",
        module_code="FR-FIN",
        resource_type="PayrollAccountingBatch",
        resource_id=batch.id,
        after_snapshot={
            "batch_reference": batch.batch_reference,
            "journal_entry": posted.entry_number,
        },
    )
    return posted


@transaction.atomic
def create_fiscal_year(*, hospital_id, actor, request, data):
    starts_on, ends_on = data["starts_on"], data["ends_on"]
    if ends_on <= starts_on:
        raise ValidationError(
            {"ends_on": "Fiscal year end date must be after its start date."}
        )
    if not HospitalProfile.objects.select_for_update().filter(id=hospital_id).exists():
        raise ValidationError({"hospital": "Hospital was not found."})
    if FiscalYear.objects.filter(hospital_id=hospital_id, name=data["name"]).exists():
        raise ValidationError(
            {"name": "Fiscal year name already exists in this hospital."}
        )
    if FiscalYear.objects.filter(
        hospital_id=hospital_id, starts_on__lte=ends_on, ends_on__gte=starts_on
    ).exists():
        raise ValidationError(
            {"fiscal_year": "Fiscal years for this hospital may not overlap."}
        )
    fiscal_year = FiscalYear.objects.create(
        hospital_id=hospital_id,
        created_by_id=actor.id,
        updated_by_id=actor.id,
        **data,
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.fiscal_year.created",
        module_code="FR-FIN",
        resource_type="FiscalYear",
        resource_id=fiscal_year.id,
        after_snapshot={
            "name": fiscal_year.name,
            "starts_on": str(starts_on),
            "ends_on": str(ends_on),
        },
    )
    return fiscal_year


@transaction.atomic
def close_fiscal_year(*, hospital_id, fiscal_year_id, actor, request):
    if not HospitalProfile.objects.select_for_update().filter(id=hospital_id).exists():
        raise ValidationError({"hospital": "Hospital was not found."})
    fiscal_year = (
        FiscalYear.objects.select_for_update()
        .filter(id=fiscal_year_id, hospital_id=hospital_id)
        .first()
    )
    if fiscal_year is None:
        raise ValidationError({"fiscal_year_id": "Fiscal year was not found."})
    if fiscal_year.status == FiscalYearStatus.CLOSED:
        return fiscal_year
    policy = enforce_released_stage(
        hospital_id, actor.id, "fiscal_year_close", Decimal("0"), timezone.localdate(),
    )
    from .close_controls import year_issues

    issues = year_issues(fiscal_year)
    if issues:
        raise ValidationError({"fiscal_year": issues})
    overlapping_periods = FinancialPeriod.objects.filter(
        hospital_id=hospital_id,
        starts_on__lte=fiscal_year.ends_on,
        ends_on__gte=fiscal_year.starts_on,
    )
    if overlapping_periods.exclude(status=FinancialPeriodStatus.CLOSED).exists():
        raise ValidationError(
            {
                "fiscal_year": "All accounting periods that overlap this fiscal year must be closed first."
            }
        )
    unresolved = JournalEntry.objects.filter(
        hospital_id=hospital_id,
        entry_date__gte=fiscal_year.starts_on,
        entry_date__lte=fiscal_year.ends_on,
        status__in=[
            JournalEntryStatus.DRAFT,
            JournalEntryStatus.SUBMITTED,
            JournalEntryStatus.APPROVED,
        ],
    )
    if unresolved.exists():
        raise ValidationError(
            {
                "fiscal_year": "Unresolved journal entries must be completed or rejected before closing."
            }
        )
    before = {"status": fiscal_year.status}
    fiscal_year.status = FiscalYearStatus.CLOSED
    fiscal_year.closed_at = timezone.now()
    fiscal_year.closed_by_id = actor.id
    fiscal_year.updated_by_id = actor.id
    fiscal_year.save(
        update_fields=[
            "status",
            "closed_at",
            "closed_by_id",
            "updated_by_id",
            "updated_at",
        ]
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.fiscal_year.closed",
        module_code="FR-FIN",
        resource_type="FiscalYear",
        resource_id=fiscal_year.id,
        before_snapshot=before,
        after_snapshot={"status": fiscal_year.status, **policy},
    )
    return fiscal_year


@transaction.atomic
def close_financial_period(*, hospital_id, period_id, actor, request):
    period = (
        FinancialPeriod.objects.select_for_update()
        .filter(id=period_id, hospital_id=hospital_id)
        .first()
    )
    if period is None:
        raise ValidationError({"period_id": "Financial period was not found."})
    if period.status == FinancialPeriodStatus.CLOSED:
        return period
    policy = enforce_released_stage(
        hospital_id, actor.id, "period_close", Decimal("0"), timezone.localdate(),
    )
    from .close_controls import assert_period_ready

    assert_period_ready(period)
    if period.entries.filter(
        status__in=[
            JournalEntryStatus.DRAFT,
            JournalEntryStatus.SUBMITTED,
            JournalEntryStatus.APPROVED,
        ]
    ).exists():
        raise ValidationError(
            {
                "period": "Unresolved journal entries must be completed or rejected before closing the period."
            }
        )
    before = {"status": period.status}
    period.status = FinancialPeriodStatus.CLOSED
    period.closed_at = timezone.now()
    period.closed_by_id = actor.id
    period.updated_by_id = actor.id
    period.save(
        update_fields=[
            "status",
            "closed_at",
            "closed_by_id",
            "updated_by_id",
            "updated_at",
        ]
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.period.closed",
        module_code="FR-FIN",
        resource_type="FinancialPeriod",
        resource_id=period.id,
        before_snapshot=before,
        after_snapshot={"status": period.status, **policy},
    )
    return period


@transaction.atomic
def reopen_financial_period(*, hospital_id, period_id, actor, request, reason, review):
    period = (
        FinancialPeriod.objects.select_for_update(of=("self",))
        .select_related("fiscal_year")
        .filter(id=period_id, hospital_id=hospital_id)
        .first()
    )
    if period is None:
        raise ValidationError({"period_id": "Financial period was not found."})
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "A reason is required to reopen a financial period."})
    from .models import FinanceReopenRequest

    if period.status != FinancialPeriodStatus.CLOSED or not FinanceReopenRequest.objects.filter(
        pk=review.pk, period=period, decision="approved", reviewer_id=actor.id,
        closed_at=period.closed_at,
    ).exclude(created_by_id=actor.id).exists():
        raise ValidationError("Independent approval for this closure is required.")
    policy = enforce_released_stage(
        hospital_id, actor.id, "period_reopen", Decimal("0"), timezone.localdate(),
    )
    _lock_and_validate_period_fiscal_year(period)
    # Legacy periods may have no explicit year. Serialize with close_fiscal_year.
    overlapping = FiscalYear.objects.select_for_update().filter(
        hospital_id=hospital_id, starts_on__lte=period.ends_on, ends_on__gte=period.starts_on
    ).order_by("pk")
    if FiscalYearStatus.CLOSED in list(overlapping.values_list("status", flat=True)):
        raise ValidationError({"period": "A closed fiscal year overlaps this period."})
    before = {"status": period.status, "closed_at": period.closed_at.isoformat() if period.closed_at else None}
    period.status = FinancialPeriodStatus.OPEN
    period.closed_at = None
    period.closed_by_id = None
    period.updated_by_id = actor.id
    period.save(update_fields=["status", "closed_at", "closed_by_id", "updated_by_id", "updated_at"])
    record_audit_event(
        request=request, actor_user=actor, action="finance.period.reopened",
        module_code="FR-FIN", resource_type="FinancialPeriod", resource_id=period.id,
        before_snapshot=before, after_snapshot={"status": period.status, **policy}, reason=reason,
    )
    return period


_BANK_DELIMITERS = {"comma": ",", "semicolon": ";", "tab": "\t", "pipe": "|"}
_BANK_DATES = {"iso": "%Y-%m-%d", "dmy": "%d/%m/%Y", "mdy": "%m/%d/%Y", "dmy_dash": "%d-%m-%Y",
               "ymd_slash": "%Y/%m/%d", "compact": "%Y%m%d", "dmy_dot": "%d.%m.%Y"}


def _parse_bank_statement_csv(upload, column_mapping=None):
    options = column_mapping or {}
    delimiter = _BANK_DELIMITERS.get(options.get("delimiter", "comma"))
    date_format = _BANK_DATES.get(options.get("date_format", "iso"))
    if not delimiter or not date_format:
        raise ValidationError({"file": "Unsupported statement delimiter or date format."})
    if upload.size > 5 * 1024 * 1024:
        raise ValidationError({"file": "CSV files may not exceed 5 MiB."})
    content = upload.read()
    file_hash = hashlib.sha256(content).hexdigest()
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError({"file": "CSV must use UTF-8 encoding."}) from exc
    if "\x00" in text:
        raise ValidationError({"file": "Statement contains invalid null characters."})
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter, strict=True)
    if not reader.fieldnames:
        raise ValidationError(
            {
                "file": "CSV must include date, reference, description, debit and credit headers."
            }
        )
    headers = {name.strip().lower(): name for name in reader.fieldnames if name}
    required = {"date", "reference", "description", "debit", "credit"}
    if len(headers) != len(reader.fieldnames) or "" in headers:
        raise ValidationError({"file": "Blank or duplicate statement headers."})
    selected = {key: (column_mapping or {}).get(key, key) for key in required}
    if len(set(selected.values())) != len(required) or not set(selected.values()).issubset(headers):
        raise ValidationError(
            {
                "file": "CSV requires distinct date, reference, description, debit and credit columns."
            }
        )
    headers = {key: headers[value] for key, value in selected.items()}
    rows = []
    row_occurrences = {}
    for line_number, raw in enumerate(reader, start=2):
        if None in raw or None in raw.values():
            raise ValidationError({"file": f"Row {line_number}: inconsistent column count."})
        if line_number > 5001:
            raise ValidationError(
                {"file": "A statement import may contain at most 5,000 data rows."}
            )
        try:
            raw_date = (raw.get(headers["date"]) or "").strip()
            transaction_date = datetime.strptime(raw_date, date_format).date()
            if transaction_date.strftime(date_format) != raw_date:
                raise ValueError
        except ValueError as exc:
            raise ValidationError(
                {"file": f"Row {line_number}: date does not match the selected format."}
            ) from exc
        reference = (raw.get(headers["reference"]) or "").strip()
        description = (raw.get(headers["description"]) or "").strip()
        if len(reference) > 160 or not description or len(description) > 500:
            raise ValidationError(
                {"file": f"Row {line_number}: reference or description is invalid."}
            )
        try:
            debit = Decimal((raw.get(headers["debit"]) or "0").strip())
            credit = Decimal((raw.get(headers["credit"]) or "0").strip())
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValidationError(
                {
                    "file": f"Row {line_number}: debit and credit must be decimal amounts."
                }
            ) from exc
        if any(
            not value.is_finite() or value < 0 or value >= 10**16 or value.as_tuple().exponent < -2
            for value in (debit, credit)
        ):
            raise ValidationError(
                {
                    "file": f"Row {line_number}: amounts must be non-negative with at most two decimals."
                }
            )
        debit, credit = (
            debit.quantize(Decimal("0.01")),
            credit.quantize(Decimal("0.01")),
        )
        if (debit > 0) == (credit > 0):
            raise ValidationError(
                {
                    "file": f"Row {line_number}: exactly one positive debit or credit is required."
                }
            )
        canonical = "\x1f".join(
            (
                transaction_date.isoformat(),
                reference,
                description,
                f"{debit:.2f}",
                f"{credit:.2f}",
            )
        )
        occurrence = row_occurrences.get(canonical, 0) + 1
        row_occurrences[canonical] = occurrence
        # Without a bank-issued unique transaction ID, identical rows may be
        # distinct transactions. Scope row identity to the exact file and its
        # occurrence number; exact file replays are handled by the batch hash.
        row_hash = hashlib.sha256(
            f"{file_hash}\x1f{canonical}\x1f{occurrence}".encode()
        ).hexdigest()
        rows.append(
            {
                "transaction_date": transaction_date,
                "reference": reference,
                "description": description,
                "debit": debit,
                "credit": credit,
                "row_sha256": row_hash,
            }
        )
    if not rows:
        raise ValidationError({"file": "Statement CSV contains no data rows."})
    return file_hash, rows


@transaction.atomic
def import_bank_statement(*, hospital_id, bank_account_id, actor, request, upload, column_mapping=None):
    mapping = {}
    for key, value in (column_mapping or {}).items():
        if key in {"delimiter", "date_format"}:
            choices, default = ((_BANK_DELIMITERS, "comma") if key == "delimiter" else (_BANK_DATES, "iso"))
            if not isinstance(value, str) or value not in choices:
                raise ValidationError({"column_mapping": "Unsupported statement format."})
            if value != default:
                mapping[key] = value
            continue
        if key not in {"date", "reference", "description", "debit", "credit"} or not isinstance(value, str):
            raise ValidationError({"column_mapping": "Invalid statement column."})
        name = value.strip().lower()
        if len(name) > 160:
            raise ValidationError({"column_mapping": "Header names cannot exceed 160 characters."})
        if name and name != key:
            mapping[key] = name
    try:
        file_hash, rows = _parse_bank_statement_csv(upload, mapping)
    except csv.Error as exc:
        raise ValidationError({"file": "Malformed statement CSV."}) from exc
    bank_account = (
        FinanceBankAccount.objects.select_for_update()
        .filter(id=bank_account_id, hospital_id=hospital_id, is_active=True)
        .first()
    )
    if bank_account is None:
        raise ValidationError(
            {"bank_account_id": "An active bank account in this hospital is required."}
        )
    existing = FinanceBankStatementImport.objects.filter(
        bank_account=bank_account, file_sha256=file_hash
    ).first()
    if existing:
        if existing.column_mapping != mapping:
            raise ValidationError({"column_mapping": "File already imported with different columns."})
        return existing, False
    filename = os.path.basename((upload.name or "statement.csv").replace("\\", "/"))[
        :255
    ]
    batch = FinanceBankStatementImport.objects.create(
        column_mapping=mapping,
        hospital_id=hospital_id,
        bank_account=bank_account,
        original_filename=filename,
        file_sha256=file_hash,
        created_by_id=actor.id,
        updated_by_id=actor.id,
        row_count=len(rows),
    )
    imported_count = 0
    duplicate_rows = 0
    for row in rows:
        _line, created = FinanceBankStatementLine.objects.get_or_create(
            bank_account=bank_account,
            row_sha256=row["row_sha256"],
            defaults={
                "hospital_id": hospital_id,
                "import_batch": batch,
                "created_by_id": actor.id,
                "updated_by_id": actor.id,
                **row,
            },
        )
        if created:
            imported_count += 1
        else:
            duplicate_rows += 1
    batch.imported_count = imported_count
    batch.duplicate_count = duplicate_rows
    batch.save(update_fields=["imported_count", "duplicate_count", "updated_at"])
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.bank_statement.imported",
        module_code="FR-FIN",
        resource_type="FinanceBankStatementImport",
        resource_id=batch.id,
        after_snapshot={
            "row_count": len(rows),
            "imported_count": imported_count,
            "duplicate_count": duplicate_rows,
            "column_mapping": mapping,
        },
    )
    return batch, True


@transaction.atomic
def match_bank_statement_line(
    *, hospital_id, statement_line_id, journal_line_id, actor, request,
    previous_line_id=None, reason=""
):
    statement = (
        FinanceBankStatementLine.objects.select_for_update()
        .filter(id=statement_line_id, hospital_id=hospital_id)
        .first()
    )
    if statement is None:
        raise ValidationError({"statement_line_id": "Statement line was not found."})
    if previous_line_id is not None:
        if (statement.status != BankStatementStatus.MATCHED
                or statement.matched_journal_line_id != previous_line_id
                or previous_line_id == journal_line_id or not reason.strip()
                or hasattr(statement, "expense_payout")):
            raise ValidationError({"status": "Select a different match on a current, unsettled line and give a reason."})
    elif statement.status != BankStatementStatus.UNMATCHED:
        raise ValidationError(
            {"status": "Only unmatched statement lines can be matched."}
        )
    bank_account = (
        FinanceBankAccount.objects.select_for_update()
        .filter(id=statement.bank_account_id, hospital_id=hospital_id, is_active=True)
        .first()
    )
    if bank_account is None:
        raise ValidationError(
            {"bank_account_id": "An active bank account in this hospital is required."}
        )
    journal_line = (
        JournalLine.objects.select_for_update()
        .select_related("entry")
        .filter(
            id=journal_line_id,
            entry__hospital_id=hospital_id,
            entry__status=JournalEntryStatus.POSTED,
            account_id=bank_account.finance_account_id,
        )
        .first()
    )
    if journal_line is None:
        raise ValidationError(
            {
                "journal_line_id": "Select a posted journal line for this hospital's linked bank ledger account."
            }
        )
    mapped_statement_debit = bank_account.statement_debit_journal_side
    if FinanceBankStatementLine.objects.filter(matched_journal_line=journal_line).exists():
        raise ValidationError({"journal_line_id": "Journal line already matched."})
    if mapped_statement_debit not in BankStatementDebitJournalSide.values:
        raise ValidationError(
            {
                "bank_account": "Configure the hospital-approved statement debit direction before matching transactions."
            }
        )
    if statement.debit > 0:
        expected_side = mapped_statement_debit
        amount = statement.debit
    else:
        expected_side = (
            BankStatementDebitJournalSide.CREDIT
            if mapped_statement_debit == BankStatementDebitJournalSide.DEBIT
            else BankStatementDebitJournalSide.DEBIT
        )
        amount = statement.credit
    expected_amount = (
        journal_line.debit
        if expected_side == BankStatementDebitJournalSide.DEBIT
        else journal_line.credit
    )
    if (
        journal_line.entry.entry_date != statement.transaction_date
        or expected_amount != amount
    ):
        raise ValidationError(
            {
                "journal_line_id": "Manual match requires the configured transaction direction, exact amount and transaction date."
            }
        )
    statement.status = BankStatementStatus.MATCHED
    statement.matched_journal_line = journal_line
    statement.matched_at = timezone.now()
    statement.matched_by_id = actor.id
    statement.updated_by_id = actor.id
    statement.save(
        update_fields=[
            "status",
            "matched_journal_line",
            "matched_at",
            "matched_by_id",
            "updated_by_id",
            "updated_at",
        ]
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.bank_statement.corrected" if previous_line_id else "finance.bank_statement.matched",
        before_snapshot={"journal_line_id": str(previous_line_id)} if previous_line_id else {},
        reason=reason.strip(),
        module_code="FR-FIN",
        resource_type="FinanceBankStatementLine",
        resource_id=statement.id,
        after_snapshot={"journal_line_id": str(journal_line.id)},
    )
    return statement


@transaction.atomic
def reconcile_bank_statement_line(
    *, hospital_id, statement_line_id, actor, reason, request, expected_line_id=None
):
    statement = (
        FinanceBankStatementLine.objects.select_for_update()
        .filter(id=statement_line_id, hospital_id=hospital_id)
        .first()
    )
    if statement is None:
        raise ValidationError({"statement_line_id": "Statement line was not found."})
    if (
        statement.status != BankStatementStatus.MATCHED
        or not statement.matched_journal_line_id
        or (expected_line_id and expected_line_id != statement.matched_journal_line_id)
    ):
        raise ValidationError(
            {
                "status": "A statement line must be manually matched before reconciliation."
            }
        )
    reason = reason.strip()
    if not reason:
        raise ValidationError({"reason": "A reconciliation reason is required."})
    statement.status = BankStatementStatus.RECONCILED
    statement.reconciled_at = timezone.now()
    statement.reconciled_by_id = actor.id
    statement.reconciliation_reason = reason
    statement.updated_by_id = actor.id
    statement.save(
        update_fields=[
            "status",
            "reconciled_at",
            "reconciled_by_id",
            "reconciliation_reason",
            "updated_by_id",
            "updated_at",
        ]
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.bank_statement.reconciled",
        module_code="FR-FIN",
        resource_type="FinanceBankStatementLine",
        resource_id=statement.id,
        reason=reason,
        after_snapshot={
            "matched_journal_line_id": str(statement.matched_journal_line_id)
        },
    )
    return statement


@transaction.atomic
def request_expense_authority_change(
    *, hospital_id, actor, request, action, authority_id=None,
    stage=None, department_id=None, approver_id=None, maximum_amount=None,
):
    authority = None
    if action == FinanceExpenseAuthorityAction.NOMINATE:
        approver = User.objects.filter(
            id=approver_id,
            is_active=True,
            account_state=AccountState.ACTIVE,
            identity_type=IdentityType.STAFF,
        ).first()
        if approver is None:
            raise ValidationError({"approver_id": "Approver must be an active staff identity."})
        if stage == FinanceExpenseApprovalStage.DEPARTMENT:
            department = Department.objects.filter(
                id=department_id, hospital_id=hospital_id, is_active=True
            ).first()
            if department is None:
                raise ValidationError({"department_id": "Department must be active and belong to this hospital."})
        elif stage == FinanceExpenseApprovalStage.FINANCE:
            department = None
        else:
            raise ValidationError({"stage": "Select a valid approval stage."})
    else:
        authority = FinanceExpenseApprovalAuthority.objects.select_for_update().filter(
            id=authority_id, hospital_id=hospital_id
        ).first()
        if authority is None:
            raise NotFound("Expense authority was not found.")
        if action == FinanceExpenseAuthorityAction.CHANGE_LIMIT and not authority.is_active:
            raise ValidationError({"authority_id": "Only an active authority limit can be changed."})
        if action == FinanceExpenseAuthorityAction.REVOKE and not authority.is_active:
            raise ValidationError({"authority_id": "Authority is already inactive."})
        if action == FinanceExpenseAuthorityAction.REACTIVATE and authority.is_active:
            raise ValidationError({"authority_id": "Authority is already active."})
        approver = authority.approver
        stage = authority.stage
        department = authority.department
        maximum_amount = (
            maximum_amount
            if action == FinanceExpenseAuthorityAction.CHANGE_LIMIT
            else authority.maximum_amount
        )

    existing_pending = FinanceExpenseAuthorityRequest.objects.filter(
        hospital_id=hospital_id,
        status=FinanceExpenseAuthorityRequestStatus.PENDING,
    )
    if authority is not None:
        existing_pending = existing_pending.filter(authority=authority)
    else:
        existing_pending = existing_pending.filter(
            action=FinanceExpenseAuthorityAction.NOMINATE,
            approver=approver,
            stage=stage,
            department=department,
        )
    if existing_pending.exists():
        raise ValidationError({"authority": "A pending request already exists for this authority assignment."})

    authority_request = FinanceExpenseAuthorityRequest.objects.create(
        hospital_id=hospital_id,
        authority=authority,
        action=action,
        stage=stage,
        department=department,
        approver=approver,
        maximum_amount=maximum_amount,
        requested_by_id=actor.id,
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.expense_authority.requested",
        module_code="FR-FIN",
        resource_type="FinanceExpenseAuthorityRequest",
        resource_id=authority_request.id,
        after_snapshot={
            "action": action,
            "authority_id": str(authority.id) if authority else None,
            "approver_id": str(approver.id),
            "stage": stage,
            "department_id": str(department.id) if department else None,
            "maximum_amount": str(maximum_amount),
            "status": authority_request.status,
        },
    )
    return authority_request


@transaction.atomic
def decide_expense_authority_request(
    *, hospital_id, request_id, actor, decision, reason, request
):
    authority_request = FinanceExpenseAuthorityRequest.objects.select_for_update().filter(
        id=request_id, hospital_id=hospital_id
    ).first()
    if authority_request is None:
        raise NotFound("Expense authority request was not found.")
    if authority_request.status != FinanceExpenseAuthorityRequestStatus.PENDING:
        raise ValidationError({"status": "Only pending authority requests can be reviewed."})
    if actor.id == authority_request.requested_by_id:
        raise ValidationError({"reviewer": "The authority requester cannot review their own request."})
    if actor.id == authority_request.approver_id:
        raise ValidationError({"reviewer": "The nominated approver cannot approve their own authority."})
    if decision == FinanceExpenseAuthorityRequestStatus.REJECTED and not reason.strip():
        raise ValidationError({"reason": "A rejection reason is required."})

    authority = authority_request.authority
    if decision == FinanceExpenseAuthorityRequestStatus.APPROVED:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('nextcare.finance.expense_authority_request', %s, true)",
                [str(authority_request.id)],
            )
        if authority_request.action == FinanceExpenseAuthorityAction.NOMINATE:
            try:
                authority = FinanceExpenseApprovalAuthority.objects.create(
                    hospital_id=hospital_id,
                    approver=authority_request.approver,
                    stage=authority_request.stage,
                    department=authority_request.department,
                    maximum_amount=authority_request.maximum_amount,
                    is_active=True,
                    created_by_id=actor.id,
                    updated_by_id=actor.id,
                )
            except IntegrityError as exc:
                raise ValidationError({"authority": "An active authority already exists for this approver and stage."}) from exc
        else:
            authority = FinanceExpenseApprovalAuthority.objects.select_for_update().filter(
                id=authority_request.authority_id, hospital_id=hospital_id
            ).first()
            if authority is None:
                raise ValidationError({"authority": "The authority record is no longer available."})
            if authority_request.action == FinanceExpenseAuthorityAction.CHANGE_LIMIT:
                authority.maximum_amount = authority_request.maximum_amount
                authority.updated_by_id = actor.id
                authority.save(update_fields=["maximum_amount", "updated_by_id", "updated_at"])
            elif authority_request.action == FinanceExpenseAuthorityAction.REVOKE:
                authority.is_active = False
                authority.updated_by_id = actor.id
                authority.save(update_fields=["is_active", "updated_by_id", "updated_at"])
            elif authority_request.action == FinanceExpenseAuthorityAction.REACTIVATE:
                authority.is_active = True
                authority.updated_by_id = actor.id
                try:
                    authority.save(update_fields=["is_active", "updated_by_id", "updated_at"])
                except IntegrityError as exc:
                    raise ValidationError({"authority": "Another active authority already exists for this assignment."}) from exc
            else:
                raise ValidationError({"action": "Unsupported authority request action."})

    now = timezone.now()
    authority_request.status = decision
    authority_request.reviewed_by_id = actor.id
    authority_request.reviewed_at = now
    authority_request.review_reason = reason.strip()
    authority_request.updated_by_id = actor.id
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('nextcare.finance.expense_authority_review', %s, true)",
            [f"{authority_request.id}:{decision}"],
        )
    authority_request.save(
        update_fields=[
            "status", "reviewed_by_id", "reviewed_at", "review_reason",
            "updated_by_id", "updated_at",
        ]
    )
    FinanceExpenseAuthorityReview.objects.create(
        request=authority_request,
        decision=decision,
        reviewer_id=actor.id,
        reason=reason.strip(),
        reviewed_at=now,
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action=f"finance.expense_authority.{decision}",
        module_code="FR-FIN",
        resource_type="FinanceExpenseAuthorityRequest",
        resource_id=authority_request.id,
        reason=reason.strip(),
        after_snapshot={
            "action": authority_request.action,
            "status": authority_request.status,
            "authority_id": str(authority.id) if authority else None,
            "reviewer_id": str(actor.id),
        },
    )
    return authority_request


@transaction.atomic
def create_expense_accounting_entry(*, hospital_id, expense_id, actor, request):
    expense = FinanceExpenseDraft.objects.select_for_update(of=("self",)).filter(
        id=expense_id, hospital_id=hospital_id
    ).select_related("cost_centre").first()
    if expense is None:
        raise NotFound("Expense was not found.")
    if expense.status != FinanceExpenseDraftStatus.APPROVED:
        raise ValidationError({"status": "Only Finance-approved expenses can be journalized."})
    if JournalEntry.objects.filter(
        hospital_id=hospital_id, source_system="FR-FIN-EXPENSE", source_reference=f"expense:{expense.id}"
    ).exists():
        raise ValidationError({"status": "A direct payment journal already exists for this expense."})
    source_reference = str(expense.id)
    existing = JournalEntry.objects.filter(
        hospital_id=hospital_id,
        source_system="FR-FIN-EXPENSE",
        source_reference=source_reference,
    ).first()
    if existing is not None:
        return existing
    component = "expense_accrual"
    mapping = FinancePostingMapping.objects.select_for_update().select_related(
        "debit_account", "credit_account"
    ).filter(
        hospital_id=hospital_id,
        source_system="FR-FIN-EXPENSE",
        component=component,
        is_active=True,
    ).first()
    if mapping is None:
        raise ValidationError({"account_mapping": "Configure an active FR-FIN-EXPENSE expense_accrual mapping before journalizing."})
    if (
        mapping.debit_account.hospital_id != expense.hospital_id
        or mapping.credit_account.hospital_id != expense.hospital_id
        or mapping.debit_account.account_type != "expense"
        or mapping.credit_account.account_type != "liability"
        or not mapping.debit_account.is_active
        or not mapping.debit_account.is_postable
        or not mapping.credit_account.is_active
        or not mapping.credit_account.is_postable
    ):
        raise ValidationError({"account_mapping": "Expense accrual mapping must use an active expense debit and liability credit account."})
    periods = FinancialPeriod.objects.select_for_update().filter(
        hospital_id=hospital_id,
        starts_on__lte=expense.expense_date,
        ends_on__gte=expense.expense_date,
        status=FinancialPeriodStatus.OPEN,
    )
    if periods.count() != 1:
        raise ValidationError({"period": "Exactly one open Finance period must cover the expense date."})
    entry = create_journal_entry(
        hospital_id=hospital_id,
        actor=actor,
        request=request,
        data={
            "period_id": periods.first().id,
            "entry_number": f"EXP-{str(expense.id).replace('-', '')}",
            "entry_date": expense.expense_date,
            "description": f"Approved expense {expense.reference_number or expense.id}",
            "source_system": "FR-FIN-EXPENSE",
            "source_reference": source_reference,
            "lines": [
                {
                    "account_id": mapping.debit_account_id,
                    "debit": str(expense.amount),
                    "credit": "0.00",
                    "cost_centre_id": expense.cost_centre_id,
                    "description": f"Expense: {expense.payee_name}",
                },
                {
                    "account_id": mapping.credit_account_id,
                    "debit": "0.00",
                    "credit": str(expense.amount),
                    "cost_centre_id": expense.cost_centre_id,
                    "description": f"Payable: {expense.payee_name}",
                },
            ],
        },
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.expense.accounting_entry_created",
        module_code="FR-FIN",
        resource_type="FinanceExpenseDraft",
        resource_id=expense.id,
        after_snapshot={
            "journal_entry_id": str(entry.id),
            "source_reference": source_reference,
            "amount": str(expense.amount),
            "cost_centre_id": str(expense.cost_centre_id),
            "department_id": str(expense.cost_centre.department_id),
            "status": entry.status,
        },
    )
    return entry


@transaction.atomic
def request_expense_payout(*, hospital_id, expense_id, actor, request):
    expense = FinanceExpenseDraft.objects.select_for_update().filter(
        id=expense_id, hospital_id=hospital_id
    ).first()
    if expense is None:
        raise NotFound("Expense was not found.")
    if expense.status != FinanceExpenseDraftStatus.APPROVED:
        raise ValidationError({"status": "Only Finance-approved expenses can be paid."})
    accrual = JournalEntry.objects.filter(
        hospital_id=hospital_id,
        source_system="FR-FIN-EXPENSE",
        source_reference=str(expense.id),
        status=JournalEntryStatus.POSTED,
    ).first()
    if accrual is None or accrual.total_debit != expense.amount or accrual.total_credit != expense.amount:
        raise ValidationError({"accounting_entry": "Post the approved expense accrual journal before requesting payout."})
    if expense.settlement_method not in FinanceExpenseSettlementMethod.values:
        raise ValidationError({"settlement_method": "A supported payout method is required."})
    if JournalEntry.objects.filter(
        hospital_id=hospital_id, source_system="FR-FIN-EXPENSE", source_reference=f"expense:{expense.id}"
    ).exists():
        raise ValidationError({"status": "A direct payment journal already exists for this expense."})
    current = FinanceExpensePayout.objects.filter(
        expense=expense,
        status__in=[
            FinanceExpensePayoutStatus.QUEUED,
            FinanceExpensePayoutStatus.SUBMITTED,
            FinanceExpensePayoutStatus.PAID,
            FinanceExpensePayoutStatus.RECONCILED,
        ],
    ).order_by("-attempt_number").first()
    if current is not None:
        return current
    attempt_number = (expense.payout_attempts.aggregate(max_number=models.Max("attempt_number"))["max_number"] or 0) + 1
    payout = FinanceExpensePayout.objects.create(
        hospital_id=hospital_id,
        expense=expense,
        attempt_number=attempt_number,
        amount=expense.amount,
        settlement_method=expense.settlement_method,
        requested_by_id=actor.id,
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    now = timezone.now()
    event = IntegrationOutbox.objects.create(
        event_type="finance.expense.payout.requested.v1",
        schema_version=1,
        aggregate_type="FinanceExpensePayout",
        aggregate_id=payout.id,
        payload={
            "payout_id": str(payout.id),
            "payout_reference": str(payout.payout_reference),
            "expense_id": str(expense.id),
            "hospital_id": str(hospital_id),
            "payee_name": expense.payee_name,
            "amount": str(expense.amount),
            "currency_code": expense.currency_code,
            "settlement_method": expense.settlement_method,
            "source_reference": expense.reference_number,
        },
        occurred_at=now,
        available_at=now,
        correlation_id=payout.id,
    )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.expense.payout_queued",
        module_code="FR-FIN",
        resource_type="FinanceExpensePayout",
        resource_id=payout.id,
        after_snapshot={
            "expense_id": str(expense.id),
            "amount": str(payout.amount),
            "event_id": str(event.event_id),
            "status": payout.status,
        },
    )
    return payout


@transaction.atomic
def update_expense_payout(*, hospital_id, payout_id, actor, status, request, provider_reference="", failure_reason=""):
    payout = FinanceExpensePayout.objects.select_for_update(of=("self",)).select_related(
        "expense__cost_centre"
    ).filter(id=payout_id, hospital_id=hospital_id).first()
    if payout is None:
        raise NotFound("Expense payout was not found.")
    if payout.status == status and payout.provider_reference == provider_reference:
        return payout
    if payout.status != FinanceExpensePayoutStatus.QUEUED and not (
        payout.status == FinanceExpensePayoutStatus.SUBMITTED
        and status in {FinanceExpensePayoutStatus.PAID, FinanceExpensePayoutStatus.FAILED}
    ):
        raise ValidationError({"status": "Payout status transition is invalid."})
    now = timezone.now()
    before = {"status": payout.status, "provider_reference": payout.provider_reference}
    if status == FinanceExpensePayoutStatus.SUBMITTED:
        if payout.status != FinanceExpensePayoutStatus.QUEUED or not provider_reference.strip():
            raise ValidationError({"provider_reference": "A provider reference is required when payment is submitted."})
        payout.provider_reference = provider_reference.strip()
        payout.submitted_at = now
        IntegrationOutbox.objects.filter(
            event_type="finance.expense.payout.requested.v1",
            aggregate_type="FinanceExpensePayout",
            aggregate_id=payout.id,
            status=OutboxStatus.PENDING,
        ).update(status=OutboxStatus.PUBLISHED, published_at=now, attempt_count=models.F("attempt_count") + 1)
    elif status == FinanceExpensePayoutStatus.FAILED:
        if payout.status != FinanceExpensePayoutStatus.SUBMITTED or not failure_reason.strip():
            raise ValidationError({"failure_reason": "A submitted payout and nonblank failure reason are required."})
        payout.failure_reason = failure_reason.strip()
    elif status == FinanceExpensePayoutStatus.PAID:
        if payout.status != FinanceExpensePayoutStatus.SUBMITTED or not provider_reference.strip():
            raise ValidationError({"provider_reference": "A submitted payout and provider reference are required."})
        if payout.provider_reference and payout.provider_reference != provider_reference.strip():
            raise ValidationError({"provider_reference": "Paid reference must match the submitted provider reference."})
        mapping = FinancePostingMapping.objects.select_for_update().select_related(
            "debit_account", "credit_account"
        ).filter(
            hospital_id=hospital_id,
            source_system="FR-FIN-EXPENSE",
            component="expense_payout",
            is_active=True,
        ).first()
        if mapping is None:
            raise ValidationError({"account_mapping": "Configure an active FR-FIN-EXPENSE expense_payout mapping before recording payout."})
        if (
            mapping.debit_account.hospital_id != payout.hospital_id
            or mapping.credit_account.hospital_id != payout.hospital_id
            or mapping.debit_account.account_type != "liability"
            or mapping.credit_account.account_type != "asset"
            or not mapping.debit_account.is_active
            or not mapping.debit_account.is_postable
            or not mapping.credit_account.is_active
            or not mapping.credit_account.is_postable
        ):
            raise ValidationError({"account_mapping": "Expense payout mapping must debit a liability and credit an asset account."})
        paid_date = timezone.localdate()
        periods = FinancialPeriod.objects.select_for_update().filter(
            hospital_id=hospital_id,
            starts_on__lte=paid_date,
            ends_on__gte=paid_date,
            status=FinancialPeriodStatus.OPEN,
        )
        if periods.count() != 1:
            raise ValidationError({"period": "Exactly one open Finance period must cover the payout date."})
        payout_journal = create_journal_entry(
            hospital_id=hospital_id,
            actor=actor,
            request=request,
            data={
                "period_id": periods.first().id,
                "entry_number": f"EXP-PAY-{str(payout.id).replace('-', '')}",
                "entry_date": paid_date,
                "description": f"Payout for expense {payout.expense.reference_number or payout.expense_id}",
                "source_system": "FR-FIN-EXPENSE-PAYOUT",
                "source_reference": str(payout.payout_reference),
                "lines": [
                    {"account_id": mapping.debit_account_id, "debit": str(payout.amount), "credit": "0.00", "cost_centre_id": payout.expense.cost_centre_id, "description": "Clear approved expense payable"},
                    {"account_id": mapping.credit_account_id, "debit": "0.00", "credit": str(payout.amount), "cost_centre_id": payout.expense.cost_centre_id, "description": "Expense payout"},
                ],
            },
        )
        payout.payment_journal = payout_journal
        payout.provider_reference = provider_reference.strip()
        payout.paid_at = now
    else:
        raise ValidationError({"status": "Select submitted, paid, or failed."})
    payout.status = status
    payout.updated_by_id = actor.id
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('nextcare.finance.expense_payout_transition', %s, true)",
            [f"{payout.id}:{status}"],
        )
    payout.save(update_fields=[
        "status", "provider_reference", "failure_reason", "submitted_at", "paid_at",
        "payment_journal", "updated_by_id", "updated_at",
    ])
    record_audit_event(
        request=request,
        actor_user=actor,
        action=f"finance.expense.payout.{status}",
        module_code="FR-FIN",
        resource_type="FinanceExpensePayout",
        resource_id=payout.id,
        before_snapshot=before,
        after_snapshot={"status": payout.status, "provider_reference": payout.provider_reference, "payment_journal_id": str(payout.payment_journal_id) if payout.payment_journal_id else None, "failure_reason": payout.failure_reason},
    )
    return payout


@transaction.atomic
def reconcile_expense_payout(*, hospital_id, payout_id, statement_line_id, actor, request):
    payout = FinanceExpensePayout.objects.select_for_update(of=("self",)).select_related(
        "payment_journal"
    ).filter(id=payout_id, hospital_id=hospital_id).first()
    if payout is None:
        raise NotFound("Expense payout was not found.")
    if payout.status != FinanceExpensePayoutStatus.PAID or payout.payment_journal_id is None:
        raise ValidationError({"status": "Only paid payouts with a payment journal can be reconciled."})
    statement = FinanceBankStatementLine.objects.select_for_update().filter(
        id=statement_line_id, hospital_id=hospital_id,
        status=BankStatementStatus.RECONCILED,
        matched_journal_line__entry_id=payout.payment_journal_id,
        matched_journal_line__entry__status=JournalEntryStatus.POSTED,
    ).select_related("matched_journal_line__account").first()
    if statement is None:
        raise ValidationError({"bank_statement_line_id": "Select a reconciled hospital bank line matched to the posted payout journal."})
    if statement.reference.strip() != payout.provider_reference:
        raise ValidationError({"bank_statement_line_id": "Statement reference must match the provider payout reference."})
    if max(statement.debit, statement.credit) != payout.amount:
        raise ValidationError({"bank_statement_line_id": "Statement amount must equal the payout amount."})
    matched_line = statement.matched_journal_line
    if (
        matched_line.debit != Decimal("0.00")
        or matched_line.credit != payout.amount
        or matched_line.account.account_type != "asset"
    ):
        raise ValidationError({"bank_statement_line_id": "The statement must match the payout journal's asset credit line for the exact amount."})
    payout.status = FinanceExpensePayoutStatus.RECONCILED
    payout.bank_statement_line = statement
    payout.reconciled_at = timezone.now()
    payout.reconciled_by_id = actor.id
    payout.updated_by_id = actor.id
    payout.save(update_fields=["status", "bank_statement_line", "reconciled_at", "reconciled_by_id", "updated_by_id", "updated_at"])
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.expense.payout.reconciled",
        module_code="FR-FIN",
        resource_type="FinanceExpensePayout",
        resource_id=payout.id,
        after_snapshot={"bank_statement_line_id": str(statement.id), "provider_reference": payout.provider_reference, "amount": str(payout.amount)},
    )
    return payout
