import logging
import re
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from datetime import time as dt_time
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from django.apps import apps as django_apps
from django.db import OperationalError, connection, transaction
from django.db.models import Count, DecimalField, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from redis.exceptions import RedisError

from apps.administration.models import Department
from apps.administration.services import allocate_sequence_number
from apps.audit.models import AuditOutcome
from apps.billing.models import Invoice, InvoiceStatus
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.realtime import emit_workspace_event
from apps.iam.models import PermissionAction
from apps.payments.balance import adjusted_net, collectible

from .models import (
    RESERVED_REFUND_STATUSES,
    AdvanceDepositStatus,
    PatientAdvanceDeposit,
    Payment,
    PaymentMethod,
    PaymentStatus,
    Refund,
    RefundStatus,
)

logger = logging.getLogger("nextcare.payments")

IST_ZONE = ZoneInfo("Asia/Kolkata")
TRANSIENT_PG_SQLSTATES = frozenset({"40001", "40P01"})
MAX_SERIALIZATION_RETRIES = 3

VALID_COLLECTED_PAYMENT_STATUSES = (PaymentStatus.COMPLETED, PaymentStatus.REFUNDED)

RAW_CARD_PAN_RE = re.compile(r"\b\d{13,19}\b")
FORBIDDEN_REF_TOKEN_RE = re.compile(r"\b(cvv|pin|mpin|password|secret)\b", re.I)


def _pgcode_from_exc(exc: BaseException) -> str | None:
    cause = getattr(exc, "__cause__", None) or exc
    return getattr(cause, "pgcode", None)


def _is_transient_pg_error(exc: OperationalError) -> bool:
    return _pgcode_from_exc(exc) in TRANSIENT_PG_SQLSTATES


def _safe_emit_billing_finance_realtime(
    *,
    event_type: str,
    resource_type: str,
    resource_id: str,
    status: str,
    version: int = 1,
    correlation_id: str | None = None,
) -> None:
    """Emit zero-PHI financial invalidation event after commit."""
    dept_id = (
        Department.objects.filter(code="BIL", is_active=True)
        .values_list("id", flat=True)
        .first()
    )
    payload: dict[str, Any] = {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "schema_version": 1,
        "resource_type": resource_type,
        "resource_id": str(resource_id),
        "version": max(int(version), 1),
        "occurred_at": timezone.now().astimezone(UTC).isoformat(),
        "correlation_id": str(correlation_id or uuid.uuid4()),
        "status": status,
    }
    if dept_id is not None:
        payload["department_id"] = str(dept_id)

    for group_name in ("workspace_billing", "workspace_finance"):
        try:
            emit_workspace_event(group_name, payload)
        except (OSError, ConnectionError, TimeoutError, RedisError):
            logger.warning(
                "Unable to dispatch realtime %s notification due to transport failure",
                event_type,
                extra={"group": group_name, "resource_id": resource_id},
                exc_info=True,
            )


def _safe_emit_payment_realtime(
    *,
    payment_id: str,
    status: str,
    correlation_id: str | None = None,
) -> None:
    """Emit zero-PHI payment.recorded invalidation event after commit."""
    _safe_emit_billing_finance_realtime(
        event_type="payment.recorded",
        resource_type="payment",
        resource_id=payment_id,
        status=status,
        correlation_id=correlation_id,
    )


def _safe_emit_refund_realtime(
    *,
    refund_id: str,
    status: str,
    version: int = 1,
    correlation_id: str | None = None,
) -> None:
    """Emit zero-PHI refund.status_changed invalidation event after commit."""
    _safe_emit_billing_finance_realtime(
        event_type="refund.status_changed",
        resource_type="refund",
        resource_id=refund_id,
        status=status,
        version=version,
        correlation_id=correlation_id,
    )


def _billing_department_id():
    return (
        Department.objects.filter(code="BIL", is_active=True)
        .values_list("id", flat=True)
        .first()
    )


def _notify_financial_workspace(
    *,
    workspace_slug: str,
    required_permission: tuple[str, str, str],
    event_type: str,
    event_key: str,
    title: str,
    message: str,
    resource_type: str,
    resource_id,
    correlation_id: str | None,
    created_by,
    department_id=None,
    hospital_id=None,
    exclude_user_ids=None,
    priority: str = "normal",
) -> None:
    """Persist savepoint-isolated financial notifications when apps.notifications is enabled."""
    if not django_apps.is_installed("apps.notifications"):
        return
    from apps.notifications.services import try_notify_scoped_recipients

    try_notify_scoped_recipients(
        workspace_slug=workspace_slug,
        department_id=department_id,
        hospital_id=hospital_id,
        required_permission=required_permission,
        exclude_user_ids=exclude_user_ids,
        event_type=event_type,
        event_key=event_key,
        title=title,
        message=message,
        resource_type=resource_type,
        resource_id=resource_id,
        module_code="FR-PAY",
        priority=priority,
        action_path=f"/portal/{workspace_slug}",
        correlation_id=correlation_id,
        created_by=created_by,
    )


def _normalize_positive_amount(raw_amount: Any, *, label: str = "Payment amount") -> Decimal:
    try:
        dec = Decimal(str(raw_amount)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"{label} must be a valid decimal monetary value.",
            status_code=400,
            field_errors={"amount": ["Enter a valid monetary amount (2 decimal places)."]},
        ) from exc
    if dec <= Decimal("0.00"):
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"{label} must be strictly greater than 0.00 INR.",
            status_code=400,
            field_errors={"amount": ["Amount must be greater than 0.00."]},
        )
    return dec


def _validate_method_and_reference(
    *, payment_method: str, raw_reference: str | None
) -> tuple[str, str]:
    method = (payment_method or "").strip().lower()
    if method not in PaymentMethod.values:
        allowed_methods = ", ".join(PaymentMethod.values)
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Unsupported method '{payment_method}'. Allowed: {allowed_methods}.",
            status_code=400,
            field_errors={"payment_method": [f"Choose one of: {allowed_methods}."]},
        )

    ref = (raw_reference or "").strip()
    if len(ref) > 120:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="transaction_reference must not exceed 120 characters.",
            status_code=400,
            field_errors={"transaction_reference": ["Ensure this value has at most 120 characters."]},
        )
    if method != PaymentMethod.CASH and not ref:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Transaction reference is required for {method.replace('_', ' ').upper()} transactions.",
            status_code=400,
            field_errors={"transaction_reference": ["Transaction reference is required for non-cash transactions."]},
        )
    digits_collapsed = re.sub(r"[\s-]+", "", ref)
    if RAW_CARD_PAN_RE.search(digits_collapsed) or FORBIDDEN_REF_TOKEN_RE.search(ref):
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Do not enter full card numbers, CVV, PIN, or banking credentials in reference.",
            status_code=400,
            field_errors={"transaction_reference": ["Store a safe bank/UPI/POS reference code only."]},
        )
    return method, ref


def _lock_invoice_payments_and_refunds(
    invoice_id: uuid.UUID,
) -> tuple[Invoice, list[Payment], list[Refund]]:
    """Lock Invoice first, then lock all Payment and Refund rows on it deterministically."""
    invoice = (
        Invoice.objects.select_for_update(of=("self",))
        .filter(id=invoice_id)
        .first()
    )
    if invoice is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Invoice was not found.",
            status_code=404,
        )
    payments = list(
        Payment.objects.select_for_update(of=("self",))
        .filter(invoice=invoice)
        .order_by("id")
    )
    refunds = list(
        Refund.objects.select_for_update(of=("self",))
        .filter(invoice=invoice)
        .order_by("id")
    )
    return invoice, payments, refunds


def _reconcile_invoice_net_and_outstanding(
    *, invoice: Invoice, payments: list[Payment], refunds: list[Refund]
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Compute gross valid collections, completed refunds, net collections, and outstanding."""
    from apps.insurance.contracts import settled_invoice_credit

    zero = Decimal("0.00")
    gross_valid = sum(
        (p.amount for p in payments if p.status in VALID_COLLECTED_PAYMENT_STATUSES),
        zero,
    ).quantize(Decimal("0.01"))
    completed_refunds = sum(
        (r.amount for r in refunds if r.status == RefundStatus.COMPLETED),
        zero,
    ).quantize(Decimal("0.01"))
    net_collected = (gross_valid - completed_refunds).quantize(Decimal("0.01"))
    payer_credit = settled_invoice_credit(invoice_id=invoice.id)
    outstanding = (
        collectible(invoice) - net_collected - payer_credit
    ).quantize(Decimal("0.01"))
    return gross_valid, completed_refunds, net_collected, outstanding


def _payment_refund_capacities(
    *, payment: Payment, refunds: list[Refund]
) -> tuple[Decimal, Decimal, Decimal]:
    """Return (completed_refunded, reserved_pending_or_approved, remaining_refundable) on payment."""
    zero = Decimal("0.00")
    completed = sum(
        (
            r.amount
            for r in refunds
            if r.payment_id == payment.id and r.status == RefundStatus.COMPLETED
        ),
        zero,
    ).quantize(Decimal("0.01"))
    reserved_active = sum(
        (
            r.amount
            for r in refunds
            if r.payment_id == payment.id
            and r.status in (RefundStatus.REQUESTED, RefundStatus.APPROVED)
        ),
        zero,
    ).quantize(Decimal("0.01"))
    remaining = max(
        (payment.amount - completed - reserved_active).quantize(Decimal("0.01")),
        zero,
    )
    return completed, reserved_active, remaining


def record_payment(
    *,
    invoice_id: uuid.UUID,
    amount: Any,
    payment_method: str,
    transaction_reference: str | None = "",
    notes: str | None = "",
    patient_id: uuid.UUID | None = None,
    actor_user,
    request=None,
) -> Payment:
    """Atomically lock Invoice, verify net balance, allocate PAY/RCP numbers, and record Payment."""
    normalized_amount = _normalize_positive_amount(amount, label="Payment amount")
    normalized_method, normalized_ref = _validate_method_and_reference(
        payment_method=payment_method,
        raw_reference=transaction_reference,
    )
    normalized_notes = (notes or "").strip()[:250]
    corr_uuid = getattr(request, "request_id", None) if request is not None else None
    corr_str = str(corr_uuid) if corr_uuid else None

    for attempt in range(MAX_SERIALIZATION_RETRIES):
        try:
            with transaction.atomic():
                invoice, payments, refunds = _lock_invoice_payments_and_refunds(invoice_id)

                if patient_id is not None and patient_id != invoice.patient_id:
                    raise NextCareApiError(
                        code="VALIDATION_ERROR",
                        message="Submitted patient_id does not match the target invoice patient.",
                        status_code=400,
                        field_errors={"patient_id": ["Patient does not match invoice."]},
                    )

                if invoice.status == InvoiceStatus.DRAFT:
                    raise NextCareApiError(
                        code="INVOICE_NOT_FINALIZED",
                        message="Draft invoices must be finalized before recording payment.",
                        status_code=409,
                        details={"current_status": invoice.status},
                    )
                if invoice.status in (InvoiceStatus.CANCELLED, InvoiceStatus.ADJUSTED):
                    raise NextCareApiError(
                        code="INVOICE_INVALID_TRANSITION",
                        message=f"Payments cannot be recorded on an invoice with status '{invoice.status}'.",
                        status_code=409,
                        details={"current_status": invoice.status},
                    )
                if invoice.status == InvoiceStatus.PAID:
                    raise NextCareApiError(
                        code="INVOICE_ALREADY_PAID",
                        message="Invoice is already fully paid.",
                        status_code=409,
                        details={"current_status": invoice.status},
                    )
                if invoice.status not in (InvoiceStatus.FINAL, InvoiceStatus.PART_PAID):
                    raise NextCareApiError(
                        code="INVOICE_INVALID_TRANSITION",
                        message=f"Invoice status '{invoice.status}' is not eligible for payment.",
                        status_code=409,
                    )

                _, _, _, outstanding = _reconcile_invoice_net_and_outstanding(
                    invoice=invoice, payments=payments, refunds=refunds
                )

                persisted_balance = invoice.balance_due.quantize(Decimal("0.01"))
                if persisted_balance != outstanding:
                    raise NextCareApiError(
                        code="INVOICE_BALANCE_RECONCILIATION_REQUIRED",
                        message=(
                            "Invoice balance does not match recorded payment and refund history. "
                            "Reconcile the invoice before collecting another payment."
                        ),
                        status_code=409,
                    )

                if outstanding <= Decimal("0.00"):
                    raise NextCareApiError(
                        code="INVOICE_ZERO_BALANCE",
                        message="Invoice has zero outstanding balance and does not accept payments.",
                        status_code=409,
                        details={"outstanding_balance": str(max(outstanding, Decimal("0.00")))},
                    )

                from apps.insurance.contracts import patient_capacity

                if normalized_amount > min(outstanding, patient_capacity(invoice)):
                    raise NextCareApiError(
                        code="PAYMENT_EXCEEDS_OUTSTANDING",
                        message=(
                            f"Payment amount INR {normalized_amount} exceeds outstanding balance "
                            f"INR {outstanding}."
                        ),
                        status_code=422,
                        field_errors={
                            "amount": [
                                f"Amount cannot exceed outstanding balance (INR {outstanding})."
                            ]
                        },
                        details={"outstanding_balance": str(outstanding)},
                    )

                payment_number, _, _ = allocate_sequence_number(
                    "PAYMENT", default_prefix="PAY", default_padding=6
                )
                receipt_number, _, _ = allocate_sequence_number(
                    "RECEIPT", default_prefix="RCP", default_padding=6
                )
                balance_after = (outstanding - normalized_amount).quantize(Decimal("0.01"))
                paid_at = timezone.now()

                from .counters import active_counter, emit
                from .models import AdvanceCashMovement

                if normalized_ref and AdvanceCashMovement.objects.filter(
                        session__hospital_id=invoice.hospital_id, reference=normalized_ref).exists():
                    raise NextCareApiError(code="ADVANCE_REFERENCE_USED", status_code=409,
                                           message="Payment reference already used for an advance.")
                payment = Payment.objects.create(
                    counter_session=active_counter(invoice, actor_user),
                    payment_number=payment_number,
                    receipt_number=receipt_number,
                    invoice=invoice,
                    patient_id=invoice.patient_id,
                    payment_method=normalized_method,
                    amount=normalized_amount,
                    currency=invoice.currency,
                    transaction_reference=normalized_ref,
                    status=PaymentStatus.COMPLETED,
                    invoice_net_amount_snapshot=invoice.net_amount,
                    invoice_balance_before=outstanding,
                    invoice_balance_after=balance_after,
                    notes=normalized_notes,
                    recorded_by=actor_user,
                    paid_at=paid_at,
                    correlation_id=corr_uuid,
                )
                emit(invoice, payment)

                before_inv_status = invoice.status
                invoice.balance_due = balance_after
                invoice.status = (
                    InvoiceStatus.PAID
                    if balance_after == Decimal("0.00")
                    else InvoiceStatus.PART_PAID
                )
                invoice.save(update_fields=["balance_due", "status", "updated_at"])

                record_audit_event(
                    request=request,
                    actor_user=actor_user,
                    action="payment.recorded",
                    module_code="FR-PAY",
                    resource_type="Payment",
                    resource_id=payment.id,
                    outcome=AuditOutcome.SUCCESS,
                    before_snapshot={
                        "invoice_id": str(invoice.id),
                        "invoice_status": before_inv_status,
                        "outstanding_balance": str(outstanding),
                    },
                    after_snapshot={
                        "payment_number": payment.payment_number,
                        "receipt_number": payment.receipt_number,
                        "invoice_id": str(invoice.id),
                        "invoice_number": invoice.invoice_number,
                        "invoice_status": invoice.status,
                        "payment_method": payment.payment_method,
                        "amount": str(payment.amount),
                        "balance_after": str(balance_after),
                    },
                )

                transaction.on_commit(
                    lambda pid=str(payment.id), corr=corr_str: _safe_emit_payment_realtime(
                        payment_id=pid,
                        status=PaymentStatus.COMPLETED,
                        correlation_id=corr,
                    )
                )
                _notify_financial_workspace(
                    workspace_slug="finance",
                    required_permission=("FR-PAY", "payment", PermissionAction.VIEW),
                    hospital_id=invoice.hospital_id,
                    event_type="pay.payment_recorded",
                    event_key=f"pay-rec-{payment.id}",
                    title=f"Payment {payment.receipt_number} recorded",
                    message="Payment receipt was recorded and ledger totals are updated.",
                    resource_type="payment",
                    resource_id=payment.id,
                    correlation_id=corr_str,
                    created_by=actor_user,
                )
                if invoice.hospital_id:
                    from apps.notifications.services import notify_patient_event
                    notify_patient_event(patient_id=payment.patient_id, hospital_id=invoice.hospital_id,
                        department_id=None, event_type="pay.payment_recorded",
                        event_key=f"pay-patient-{payment.id}", title="Payment receipt available",
                        message="Receipt " + payment.receipt_number + " is available in the patient portal.",
                        resource_type="payment", resource_id=payment.id, module_code="FR-PAY",
                        action_path="/portal/patient", created_by=actor_user)
                return (
                    Payment.objects.select_related("invoice", "recorded_by")
                    .prefetch_related("refunds")
                    .get(id=payment.id)
                )
        except OperationalError as exc:
            if _is_transient_pg_error(exc) and attempt < MAX_SERIALIZATION_RETRIES - 1:
                connection.close()
                time.sleep(0.05 * (attempt + 1))
                continue
            raise

    raise RuntimeError("Exceeded PostgreSQL retry limit while recording payment.")


def request_refund(
    *,
    payment_id: uuid.UUID,
    amount: Any,
    reason: str,
    notes: str | None = "",
    actor_user,
    request=None,
) -> Refund:
    """Create a pending refund request reserving refundable capacity atomically."""
    normalized_amount = _normalize_positive_amount(amount, label="Refund amount")
    cleaned_reason = (reason or "").strip()
    if not cleaned_reason:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Refund reason is required and cannot be blank.",
            status_code=400,
            field_errors={"reason": ["Enter a clear justification for the refund request."]},
        )
    if len(cleaned_reason) > 300:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Refund reason must not exceed 300 characters.",
            status_code=400,
            field_errors={"reason": ["Ensure reason is at most 300 characters."]},
        )
    cleaned_notes = (notes or "").strip()[:250]
    corr_uuid = getattr(request, "request_id", None) if request is not None else None
    corr_str = str(corr_uuid) if corr_uuid else None

    lookup = Payment.objects.filter(id=payment_id).values("id", "invoice_id").first()
    if lookup is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Original payment was not found.",
            status_code=404,
        )

    for attempt in range(MAX_SERIALIZATION_RETRIES):
        try:
            with transaction.atomic():
                invoice, payments, refunds = _lock_invoice_payments_and_refunds(
                    lookup["invoice_id"]
                )
                payment = next((p for p in payments if p.id == payment_id), None)
                if payment is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Original payment was not found.",
                        status_code=404,
                    )
                if payment.status != PaymentStatus.COMPLETED:
                    raise NextCareApiError(
                        code="PAYMENT_NOT_ELIGIBLE_FOR_REFUND",
                        message=f"Payments with status '{payment.status}' cannot be refunded.",
                        status_code=409,
                        details={"payment_status": payment.status},
                    )
                if invoice.status not in (
                    InvoiceStatus.FINAL,
                    InvoiceStatus.PART_PAID,
                    InvoiceStatus.PAID,
                ):
                    raise NextCareApiError(
                        code="INVOICE_INVALID_TRANSITION",
                        message=f"Invoice status '{invoice.status}' cannot accept refunds.",
                        status_code=409,
                    )

                completed_on_pay, reserved_on_pay, remaining_refundable = (
                    _payment_refund_capacities(payment=payment, refunds=refunds)
                )
                if remaining_refundable <= Decimal("0.00") or normalized_amount > remaining_refundable:
                    raise NextCareApiError(
                        code="REFUND_EXCEEDS_REFUNDABLE_BALANCE",
                        message=(
                            f"Requested refund INR {normalized_amount} exceeds remaining "
                            f"refundable balance INR {remaining_refundable}."
                        ),
                        status_code=422,
                        field_errors={
                            "amount": [
                                f"Maximum refundable amount is INR {remaining_refundable}."
                            ]
                        },
                        details={
                            "payment_amount": str(payment.amount),
                            "completed_refunded": str(completed_on_pay),
                            "active_reserved": str(reserved_on_pay),
                            "remaining_refundable": str(remaining_refundable),
                        },
                    )

                if any(r.payment_id == payment.pk and r.amount == normalized_amount
                       and r.status in (RefundStatus.REQUESTED, RefundStatus.APPROVED)
                       and r.reason == cleaned_reason for r in refunds):
                    raise NextCareApiError(code="REFUND_ALREADY_PENDING", status_code=409,
                                           message="Review the matching pending refund.")
                refund_number, _, _ = allocate_sequence_number(
                    "REFUND", default_prefix="RFD", default_padding=6
                )
                now = timezone.now()
                refund = Refund.objects.create(
                    refund_number=refund_number,
                    payment=payment,
                    invoice=invoice,
                    patient_id=payment.patient_id,
                    amount=normalized_amount,
                    currency=payment.currency,
                    reason=cleaned_reason,
                    status=RefundStatus.REQUESTED,
                    requested_by=actor_user,
                    requested_at=now,
                    notes=cleaned_notes,
                    correlation_id=corr_uuid,
                )

                record_audit_event(
                    request=request,
                    actor_user=actor_user,
                    action="refund.requested",
                    module_code="FR-PAY",
                    resource_type="Refund",
                    resource_id=refund.id,
                    outcome=AuditOutcome.SUCCESS,
                    after_snapshot={
                        "refund_number": refund.refund_number,
                        "payment_id": str(payment.id),
                        "payment_number": payment.payment_number,
                        "invoice_id": str(invoice.id),
                        "invoice_number": invoice.invoice_number,
                        "amount": str(refund.amount),
                        "status": refund.status,
                    },
                )

                transaction.on_commit(
                    lambda rid=str(refund.id), corr=corr_str: _safe_emit_refund_realtime(
                        refund_id=rid,
                        status=RefundStatus.REQUESTED,
                        version=1,
                        correlation_id=corr,
                    )
                )
                _notify_financial_workspace(
                    workspace_slug="finance",
                    required_permission=("FR-PAY", "refund", PermissionAction.APPROVE),
                    exclude_user_ids=[actor_user.id] if actor_user is not None else None,
                    hospital_id=refund.invoice.hospital_id,
                    event_type="pay.refund_requested",
                    event_key=f"pay-ref-req-{refund.id}",
                    title=f"Refund {refund.refund_number} awaiting approval",
                    message="A billing refund request requires independent Finance review.",
                    resource_type="refund",
                    resource_id=refund.id,
                    priority="high",
                    correlation_id=corr_str,
                    created_by=actor_user,
                )
                return Refund.objects.select_related(
                    "payment",
                    "invoice",
                    "requested_by",
                    "approved_by",
                    "rejected_by",
                    "completed_by",
                ).get(id=refund.id)
        except OperationalError as exc:
            if _is_transient_pg_error(exc) and attempt < MAX_SERIALIZATION_RETRIES - 1:
                connection.close()
                time.sleep(0.05 * (attempt + 1))
                continue
            raise

    raise RuntimeError("Exceeded PostgreSQL retry limit while requesting refund.")


def approve_refund(
    *,
    refund_id: uuid.UUID,
    notes: str | None = "",
    actor_user,
    request=None,
) -> Refund:
    """Approve an eligible refund request under strict user-identity SoD."""
    corr_uuid = getattr(request, "request_id", None) if request is not None else None
    corr_str = str(corr_uuid) if corr_uuid else None
    cleaned_notes = (notes or "").strip()[:250]

    lookup = (
        Refund.objects.filter(id=refund_id)
        .values("id", "invoice_id", "requested_by_id")
        .first()
    )
    if lookup is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Refund request was not found.",
            status_code=404,
        )
    if lookup["requested_by_id"] == actor_user.id:
        raise NextCareApiError(
            code="SELF_APPROVAL_NOT_ALLOWED",
            message="The requesting user cannot approve their own refund request.",
            status_code=403,
        )

    for attempt in range(MAX_SERIALIZATION_RETRIES):
        try:
            with transaction.atomic():
                invoice, payments, refunds = _lock_invoice_payments_and_refunds(
                    lookup["invoice_id"]
                )
                refund = next((r for r in refunds if r.id == refund_id), None)
                if refund is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Refund request was not found.",
                        status_code=404,
                    )
                if refund.requested_by_id == actor_user.id:
                    raise NextCareApiError(
                        code="SELF_APPROVAL_NOT_ALLOWED",
                        message="The requesting user cannot approve their own refund request.",
                        status_code=403,
                    )
                if refund.status != RefundStatus.REQUESTED:
                    raise NextCareApiError(
                        code="INVALID_REFUND_TRANSITION",
                        message=f"Only requested refunds can be approved (current status '{refund.status}').",
                        status_code=409,
                        details={"current_status": refund.status},
                    )
                payment = next((p for p in payments if p.id == refund.payment_id), None)
                if payment is None or payment.status != PaymentStatus.COMPLETED:
                    raise NextCareApiError(
                        code="PAYMENT_NOT_ELIGIBLE_FOR_REFUND",
                        message="Original payment is no longer eligible for refund.",
                        status_code=409,
                    )
                if invoice.status not in (
                    InvoiceStatus.FINAL,
                    InvoiceStatus.PART_PAID,
                    InvoiceStatus.PAID,
                ):
                    raise NextCareApiError(
                        code="INVOICE_INVALID_TRANSITION",
                        message=f"Invoice status '{invoice.status}' is ineligible for refund.",
                        status_code=409,
                    )
                reserved_total = sum(
                    (
                        r.amount
                        for r in refunds
                        if r.payment_id == payment.id and r.status in RESERVED_REFUND_STATUSES
                    ),
                    Decimal("0.00"),
                )
                if reserved_total > payment.amount:
                    raise NextCareApiError(
                        code="REFUND_EXCEEDS_REFUNDABLE_BALANCE",
                        message="Reserved refund total exceeds original payment amount.",
                        status_code=422,
                    )

                refund.status = RefundStatus.APPROVED
                from .counters import refund_authority

                refund_authority(invoice, refund, actor_user)
                refund.approved_by = actor_user
                refund.approved_at = timezone.now()
                update_fields = ["status", "approved_by", "approved_at", "updated_at"]
                if cleaned_notes:
                    refund.notes = cleaned_notes
                    update_fields.append("notes")
                refund.save(update_fields=update_fields)

                record_audit_event(
                    request=request,
                    actor_user=actor_user,
                    action="refund.approved",
                    module_code="FR-PAY",
                    resource_type="Refund",
                    resource_id=refund.id,
                    outcome=AuditOutcome.SUCCESS,
                    before_snapshot={"status": RefundStatus.REQUESTED},
                    after_snapshot={
                        "refund_number": refund.refund_number,
                        "status": refund.status,
                        "amount": str(refund.amount),
                    },
                )
                transaction.on_commit(
                    lambda rid=str(refund.id), corr=corr_str: _safe_emit_refund_realtime(
                        refund_id=rid,
                        status=RefundStatus.APPROVED,
                        version=2,
                        correlation_id=corr,
                    )
                )
                _notify_financial_workspace(
                    workspace_slug="billing",
                    department_id=_billing_department_id(),
                    required_permission=("FR-PAY", "refund", PermissionAction.UPDATE),
                    event_type="pay.refund_approved",
                    event_key=f"pay-ref-app-{refund.id}",
                    title=f"Refund {refund.refund_number} approved",
                    message="Approved refund is ready for manual payout completion in Billing.",
                    resource_type="refund",
                    resource_id=refund.id,
                    correlation_id=corr_str,
                    created_by=actor_user,
                )
                return Refund.objects.select_related(
                    "payment",
                    "invoice",
                    "requested_by",
                    "approved_by",
                    "rejected_by",
                    "completed_by",
                ).get(id=refund.id)
        except OperationalError as exc:
            if _is_transient_pg_error(exc) and attempt < MAX_SERIALIZATION_RETRIES - 1:
                connection.close()
                time.sleep(0.05 * (attempt + 1))
                continue
            raise

    raise RuntimeError("Exceeded PostgreSQL retry limit while approving refund.")


def reject_refund(
    *,
    refund_id: uuid.UUID,
    rejection_reason: str,
    actor_user,
    request=None,
) -> Refund:
    """Reject a requested refund cleanly and release its reserved payment capacity."""
    cleaned_reason = (rejection_reason or "").strip()
    if not cleaned_reason:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Rejection reason is required.",
            status_code=400,
            field_errors={"rejection_reason": ["Provide a non-blank rejection reason."]},
        )
    if len(cleaned_reason) > 300:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Rejection reason must not exceed 300 characters.",
            status_code=400,
            field_errors={"rejection_reason": ["Ensure reason is at most 300 characters."]},
        )

    corr_uuid = getattr(request, "request_id", None) if request is not None else None
    corr_str = str(corr_uuid) if corr_uuid else None

    lookup = (
        Refund.objects.filter(id=refund_id)
        .values("id", "invoice_id", "requested_by_id")
        .first()
    )
    if lookup is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Refund request was not found.",
            status_code=404,
        )
    if lookup["requested_by_id"] == actor_user.id:
        raise NextCareApiError(
            code="SELF_DECISION_NOT_ALLOWED",
            message="The requesting user cannot make the approval/rejection decision on their own refund request.",
            status_code=403,
        )

    for attempt in range(MAX_SERIALIZATION_RETRIES):
        try:
            with transaction.atomic():
                _, _, refunds = _lock_invoice_payments_and_refunds(lookup["invoice_id"])
                refund = next((r for r in refunds if r.id == refund_id), None)
                if refund is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Refund request was not found.",
                        status_code=404,
                    )
                if refund.status != RefundStatus.REQUESTED:
                    raise NextCareApiError(
                        code="INVALID_REFUND_TRANSITION",
                        message=f"Only requested refunds can be rejected (current status '{refund.status}').",
                        status_code=409,
                        details={"current_status": refund.status},
                    )

                refund.status = RefundStatus.REJECTED
                refund.rejected_by = actor_user
                refund.rejected_at = timezone.now()
                refund.rejection_reason = cleaned_reason
                refund.save(
                    update_fields=[
                        "status",
                        "rejected_by",
                        "rejected_at",
                        "rejection_reason",
                        "updated_at",
                    ]
                )

                record_audit_event(
                    request=request,
                    actor_user=actor_user,
                    action="refund.rejected",
                    module_code="FR-PAY",
                    resource_type="Refund",
                    resource_id=refund.id,
                    outcome=AuditOutcome.SUCCESS,
                    reason=cleaned_reason,
                    before_snapshot={"status": RefundStatus.REQUESTED},
                    after_snapshot={
                        "refund_number": refund.refund_number,
                        "status": refund.status,
                        "rejection_reason": cleaned_reason,
                    },
                )
                transaction.on_commit(
                    lambda rid=str(refund.id), corr=corr_str: _safe_emit_refund_realtime(
                        refund_id=rid,
                        status=RefundStatus.REJECTED,
                        version=2,
                        correlation_id=corr,
                    )
                )
                if (
                    django_apps.is_installed("apps.notifications")
                    and refund.requested_by is not None
                ):
                    from apps.notifications.services import try_notify_users

                    try_notify_users(
                        recipient_users=[refund.requested_by],
                        workspace_slug="billing",
                        department_id=_billing_department_id(),
                        event_type="pay.refund_rejected",
                        event_key=f"pay-ref-rej-{refund.id}",
                        title=f"Refund {refund.refund_number} rejected",
                        message="Finance rejected this refund request; review status in Billing.",
                        resource_type="refund",
                        resource_id=refund.id,
                        module_code="FR-PAY",
                        action_path="/portal/billing",
                        correlation_id=corr_str,
                        created_by=actor_user,
                    )
                return Refund.objects.select_related(
                    "payment",
                    "invoice",
                    "requested_by",
                    "approved_by",
                    "rejected_by",
                    "completed_by",
                ).get(id=refund.id)
        except OperationalError as exc:
            if _is_transient_pg_error(exc) and attempt < MAX_SERIALIZATION_RETRIES - 1:
                connection.close()
                time.sleep(0.05 * (attempt + 1))
                continue
            raise

    raise RuntimeError("Exceeded PostgreSQL retry limit while rejecting refund.")


def complete_refund(
    *,
    refund_id: uuid.UUID,
    completion_confirmed: bool,
    refund_method: str,
    transaction_reference: str | None = "",
    notes: str | None = "",
    actor_user,
    request=None,
) -> Refund:
    """Complete an approved manual refund, reconciling Invoice and Payment atomically."""
    if completion_confirmed is not True:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Explicit confirmation that manual refund payout occurred is required.",
            status_code=400,
            field_errors={
                "completion_confirmed": [
                    "Set completion_confirmed=true after performing the authorized manual refund."
                ]
            },
        )
    normalized_method, normalized_ref = _validate_method_and_reference(
        payment_method=refund_method,
        raw_reference=transaction_reference,
    )
    cleaned_notes = (notes or "").strip()[:250]
    corr_uuid = getattr(request, "request_id", None) if request is not None else None
    corr_str = str(corr_uuid) if corr_uuid else None

    lookup = Refund.objects.filter(id=refund_id).values("id", "invoice_id").first()
    if lookup is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Refund request was not found.",
            status_code=404,
        )

    for attempt in range(MAX_SERIALIZATION_RETRIES):
        try:
            with transaction.atomic():
                invoice, payments, refunds = _lock_invoice_payments_and_refunds(
                    lookup["invoice_id"]
                )
                refund = next((r for r in refunds if r.id == refund_id), None)
                if refund is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Refund request was not found.",
                        status_code=404,
                    )
                if refund.status != RefundStatus.APPROVED:
                    raise NextCareApiError(
                        code="INVALID_REFUND_TRANSITION",
                        message=f"Only approved refunds can be completed (current status '{refund.status}').",
                        status_code=409,
                        details={"current_status": refund.status},
                    )
                payment = next((p for p in payments if p.id == refund.payment_id), None)
                if payment is None or payment.status != PaymentStatus.COMPLETED:
                    raise NextCareApiError(
                        code="PAYMENT_NOT_ELIGIBLE_FOR_REFUND",
                        message="Original payment is not eligible for refund completion.",
                        status_code=409,
                    )
                if (
                    refund.invoice_id != payment.invoice_id
                    or refund.patient_id != payment.patient_id
                ):
                    raise NextCareApiError(
                        code="VALIDATION_ERROR",
                        message="Refund patient/invoice linkage diverges from original payment.",
                        status_code=409,
                    )
                if invoice.status not in (
                    InvoiceStatus.FINAL,
                    InvoiceStatus.PART_PAID,
                    InvoiceStatus.PAID,
                ):
                    raise NextCareApiError(
                        code="INVOICE_INVALID_TRANSITION",
                        message=f"Invoice status '{invoice.status}' is ineligible for refund completion.",
                        status_code=409,
                    )

                completed_on_payment = sum(
                    (
                        r.amount
                        for r in refunds
                        if r.payment_id == payment.id
                        and r.status == RefundStatus.COMPLETED
                    ),
                    Decimal("0.00"),
                ).quantize(Decimal("0.01"))
                if completed_on_payment + refund.amount > payment.amount:
                    raise NextCareApiError(
                        code="REFUND_EXCEEDS_REFUNDABLE_BALANCE",
                        message="Cumulative completed refunds would exceed the original payment amount.",
                        status_code=422,
                    )

                gross_valid, completed_inv_refunds, _, _ = (
                    _reconcile_invoice_net_and_outstanding(
                        invoice=invoice, payments=payments, refunds=refunds
                    )
                )
                new_completed_inv = (completed_inv_refunds + refund.amount).quantize(
                    Decimal("0.01")
                )
                new_net_collected = (gross_valid - new_completed_inv).quantize(
                    Decimal("0.01")
                )
                if new_net_collected < Decimal("0.00"):
                    raise NextCareApiError(
                        code="REFUND_EXCEEDS_REFUNDABLE_BALANCE",
                        message="Net collections on invoice cannot become negative.",
                        status_code=422,
                    )
                from apps.insurance.contracts import settled_invoice_credit

                new_balance_due = (
                    collectible(invoice)
                    - new_net_collected
                    - settled_invoice_credit(invoice_id=invoice.id)
                ).quantize(Decimal("0.01"))
                if new_balance_due < Decimal("0.00"):
                    raise NextCareApiError(
                        code="INVOICE_SETTLEMENT_CREDIT_EXCEEDS_BALANCE",
                        message="Completed payer credits exceed the invoice after refund reconciliation.",
                        status_code=409,
                    )

                now = timezone.now()
                before_inv_status = invoice.status
                before_inv_balance = invoice.balance_due
                before_pay_status = payment.status

                from .counters import active_counter, emit, refund_authority

                if normalized_method != payment.payment_method or not payment.receipt_number or not refund.approved_by_id:
                    raise NextCareApiError(code="REFUND_SOURCE", message="Original receipt, method and approval required.", status_code=409)
                refund_authority(invoice, refund, refund.approved_by)
                refund.counter_session = active_counter(invoice, actor_user)
                if normalized_method == PaymentMethod.CASH:
                    from .counters import summary

                    if Decimal(summary(refund.counter_session)["expected"]["cash"]) < refund.amount:
                        raise NextCareApiError(code="COUNTER_FUNDS", status_code=409,
                                               message="Insufficient cash in this counter.")
                refund.status = RefundStatus.COMPLETED
                refund.completed_by = actor_user
                refund.completed_at = now
                refund.refund_method = normalized_method
                refund.transaction_reference = normalized_ref
                refund.completion_confirmed = True
                update_fields = [
                    "status",
                    "counter_session",
                    "completed_by",
                    "completed_at",
                    "refund_method",
                    "transaction_reference",
                    "completion_confirmed",
                    "updated_at",
                ]
                if cleaned_notes:
                    refund.notes = cleaned_notes
                    update_fields.append("notes")
                refund.save(update_fields=update_fields)

                emit(invoice, refund)
                if completed_on_payment + refund.amount == payment.amount:
                    payment.status = PaymentStatus.REFUNDED
                    payment.save(update_fields=["status", "updated_at"])

                invoice.balance_due = new_balance_due
                if new_balance_due == Decimal("0.00"):
                    invoice.status = InvoiceStatus.PAID
                elif new_balance_due < adjusted_net(invoice):
                    invoice.status = InvoiceStatus.PART_PAID
                else:
                    invoice.status = InvoiceStatus.FINAL
                invoice.save(update_fields=["balance_due", "status", "updated_at"])

                record_audit_event(
                    request=request,
                    actor_user=actor_user,
                    action="refund.completed",
                    module_code="FR-PAY",
                    resource_type="Refund",
                    resource_id=refund.id,
                    outcome=AuditOutcome.SUCCESS,
                    before_snapshot={
                        "refund_status": RefundStatus.APPROVED,
                        "invoice_status": before_inv_status,
                        "invoice_balance_due": str(before_inv_balance),
                        "payment_status": before_pay_status,
                    },
                    after_snapshot={
                        "refund_number": refund.refund_number,
                        "refund_status": refund.status,
                        "refund_method": refund.refund_method,
                        "amount": str(refund.amount),
                        "invoice_status": invoice.status,
                        "invoice_balance_due": str(invoice.balance_due),
                        "payment_status": payment.status,
                        "net_collected": str(new_net_collected),
                    },
                )
                transaction.on_commit(
                    lambda rid=str(refund.id), corr=corr_str: _safe_emit_refund_realtime(
                        refund_id=rid,
                        status=RefundStatus.COMPLETED,
                        version=3,
                        correlation_id=corr,
                    )
                )
                _notify_financial_workspace(
                    workspace_slug="finance",
                    required_permission=("FR-PAY", "payment", PermissionAction.VIEW),
                    hospital_id=refund.invoice.hospital_id,
                    event_type="pay.refund_completed",
                    event_key=f"pay-ref-comp-{refund.id}",
                    title=f"Refund {refund.refund_number} completed",
                    message="Refund payout completed and ledger totals were reconciled.",
                    resource_type="refund",
                    resource_id=refund.id,
                    correlation_id=corr_str,
                    created_by=actor_user,
                )
                return Refund.objects.select_related(
                    "payment",
                    "invoice",
                    "requested_by",
                    "approved_by",
                    "rejected_by",
                    "completed_by",
                ).get(id=refund.id)
        except OperationalError as exc:
            if _is_transient_pg_error(exc) and attempt < MAX_SERIALIZATION_RETRIES - 1:
                connection.close()
                time.sleep(0.05 * (attempt + 1))
                continue
            raise

    raise RuntimeError("Exceeded PostgreSQL retry limit while completing refund.")


def compute_collections_summary(
    *,
    from_date: date | None = None,
    to_date: date | None = None,
) -> dict[str, Any]:
    """Compute IST daily/period gross collections, completed refunds, and net collections."""
    today_ist = timezone.now().astimezone(IST_ZONE).date()
    start_date = from_date or to_date or today_ist
    end_date = to_date or start_date
    if end_date < start_date:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="'to' date must be on or after 'from' date.",
            status_code=400,
            field_errors={"to": ["Must be on or after from date."]},
        )

    start_dt = datetime.combine(start_date, dt_time.min, tzinfo=IST_ZONE)
    end_dt = datetime.combine(end_date + timedelta(days=1), dt_time.min, tzinfo=IST_ZONE)

    zero = Decimal("0.00")
    out_field = DecimalField(max_digits=14, decimal_places=2)

    pay_qs = Payment.objects.filter(
        status__in=VALID_COLLECTED_PAYMENT_STATUSES,
        paid_at__gte=start_dt,
        paid_at__lt=end_dt,
    )
    pay_agg = pay_qs.aggregate(
        gross_collected=Coalesce(Sum("amount"), zero, output_field=out_field),
        payment_count=Count("id"),
        cash_amount=Coalesce(
            Sum("amount", filter=Q(payment_method=PaymentMethod.CASH)),
            zero,
            output_field=out_field,
        ),
        cash_count=Count("id", filter=Q(payment_method=PaymentMethod.CASH)),
        card_amount=Coalesce(
            Sum("amount", filter=Q(payment_method=PaymentMethod.CARD)),
            zero,
            output_field=out_field,
        ),
        card_count=Count("id", filter=Q(payment_method=PaymentMethod.CARD)),
        upi_amount=Coalesce(
            Sum("amount", filter=Q(payment_method=PaymentMethod.UPI)),
            zero,
            output_field=out_field,
        ),
        upi_count=Count("id", filter=Q(payment_method=PaymentMethod.UPI)),
        bank_transfer_amount=Coalesce(
            Sum("amount", filter=Q(payment_method=PaymentMethod.BANK_TRANSFER)),
            zero,
            output_field=out_field,
        ),
        bank_transfer_count=Count(
            "id", filter=Q(payment_method=PaymentMethod.BANK_TRANSFER)
        ),
        cheque_amount=Coalesce(
            Sum("amount", filter=Q(payment_method=PaymentMethod.CHEQUE)),
            zero,
            output_field=out_field,
        ),
        cheque_count=Count("id", filter=Q(payment_method=PaymentMethod.CHEQUE)),
    )

    ref_qs = Refund.objects.filter(
        status=RefundStatus.COMPLETED,
        completed_at__gte=start_dt,
        completed_at__lt=end_dt,
    )
    ref_agg = ref_qs.aggregate(
        refunded_total=Coalesce(Sum("amount"), zero, output_field=out_field),
        refund_count=Count("id"),
        cash_amount=Coalesce(
            Sum("amount", filter=Q(refund_method=PaymentMethod.CASH)),
            zero,
            output_field=out_field,
        ),
        cash_count=Count("id", filter=Q(refund_method=PaymentMethod.CASH)),
        card_amount=Coalesce(
            Sum("amount", filter=Q(refund_method=PaymentMethod.CARD)),
            zero,
            output_field=out_field,
        ),
        card_count=Count("id", filter=Q(refund_method=PaymentMethod.CARD)),
        upi_amount=Coalesce(
            Sum("amount", filter=Q(refund_method=PaymentMethod.UPI)),
            zero,
            output_field=out_field,
        ),
        upi_count=Count("id", filter=Q(refund_method=PaymentMethod.UPI)),
        bank_transfer_amount=Coalesce(
            Sum("amount", filter=Q(refund_method=PaymentMethod.BANK_TRANSFER)),
            zero,
            output_field=out_field,
        ),
        bank_transfer_count=Count(
            "id", filter=Q(refund_method=PaymentMethod.BANK_TRANSFER)
        ),
        cheque_amount=Coalesce(
            Sum("amount", filter=Q(refund_method=PaymentMethod.CHEQUE)),
            zero,
            output_field=out_field,
        ),
        cheque_count=Count("id", filter=Q(refund_method=PaymentMethod.CHEQUE)),
    )

    gross_dec = Decimal(pay_agg["gross_collected"]).quantize(Decimal("0.01"))
    refunded_dec = Decimal(ref_agg["refunded_total"]).quantize(Decimal("0.01"))
    net_dec = (gross_dec - refunded_dec).quantize(Decimal("0.01"))

    def _method_net(method_key: str) -> dict[str, Any]:
        g = Decimal(pay_agg[f"{method_key}_amount"]).quantize(Decimal("0.01"))
        r = Decimal(ref_agg[f"{method_key}_amount"]).quantize(Decimal("0.01"))
        return {
            "amount": str((g - r).quantize(Decimal("0.01"))),
            "count": int(pay_agg[f"{method_key}_count"]) + int(ref_agg[f"{method_key}_count"]),
        }

    return {
        "timezone": "Asia/Kolkata",
        "from_date": start_date.isoformat(),
        "to_date": end_date.isoformat(),
        "currency": "INR",
        "gross_collected": str(gross_dec),
        "refunded_total": str(refunded_dec),
        "net_collected": str(net_dec),
        "total_collected": str(net_dec),
        "payment_count": int(pay_agg["payment_count"]),
        "refund_count": int(ref_agg["refund_count"]),
        "methods": {
            "cash": {
                "amount": str(Decimal(pay_agg["cash_amount"]).quantize(Decimal("0.01"))),
                "count": int(pay_agg["cash_count"]),
            },
            "card": {
                "amount": str(Decimal(pay_agg["card_amount"]).quantize(Decimal("0.01"))),
                "count": int(pay_agg["card_count"]),
            },
            "upi": {
                "amount": str(Decimal(pay_agg["upi_amount"]).quantize(Decimal("0.01"))),
                "count": int(pay_agg["upi_count"]),
            },
            "bank_transfer": {
                "amount": str(Decimal(pay_agg["bank_transfer_amount"]).quantize(Decimal("0.01"))),
                "count": int(pay_agg["bank_transfer_count"]),
            },
            "cheque": {
                "amount": str(Decimal(pay_agg["cheque_amount"]).quantize(Decimal("0.01"))),
                "count": int(pay_agg["cheque_count"]),
            },
        },
        "refund_methods": {
            "cash": {
                "amount": str(Decimal(ref_agg["cash_amount"]).quantize(Decimal("0.01"))),
                "count": int(ref_agg["cash_count"]),
            },
            "card": {
                "amount": str(Decimal(ref_agg["card_amount"]).quantize(Decimal("0.01"))),
                "count": int(ref_agg["card_count"]),
            },
            "upi": {
                "amount": str(Decimal(ref_agg["upi_amount"]).quantize(Decimal("0.01"))),
                "count": int(ref_agg["upi_count"]),
            },
            "bank_transfer": {
                "amount": str(Decimal(ref_agg["bank_transfer_amount"]).quantize(Decimal("0.01"))),
                "count": int(ref_agg["bank_transfer_count"]),
            },
            "cheque": {
                "amount": str(Decimal(ref_agg["cheque_amount"]).quantize(Decimal("0.01"))),
                "count": int(ref_agg["cheque_count"]),
            },
        },
        "net_methods": {
            "cash": _method_net("cash"),
            "card": _method_net("card"),
            "upi": _method_net("upi"),
            "bank_transfer": _method_net("bank_transfer"),
            "cheque": _method_net("cheque"),
        },
        "refund_adjusted": True,
        "note": "IST-dated cash, card, UPI, bank-transfer, and cheque collections: gross valid payments by paid_at less completed refunds by completed_at (not accrual revenue).",
    }


@transaction.atomic
def record_split_payments(
    *,
    invoice_id,
    tenders: list[dict[str, Any]],
    actor_user,
    request=None,
) -> list[Payment]:
    """Atomically record multiple payment tenders against a single invoice (PAY-007)."""
    if not tenders or len(tenders) < 2:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Split payment requires at least two tenders.",
            status_code=400,
        )
    recorded: list[Payment] = []
    for t in tenders:
        pmt = record_payment(
            invoice_id=invoice_id,
            payment_method=t["payment_method"],
            amount=t["amount"],
            transaction_reference=t.get("transaction_reference", ""),
            notes=t.get("notes", ""),
            actor_user=actor_user,
            request=request,
        )
        recorded.append(pmt)
    return recorded


@transaction.atomic
def reverse_payment(
    *,
    hospital_id,
    payment_id,
    reason: str,
    actor_user,
    request=None,
) -> Payment:
    """Reverse a completed payment and restore invoice paid/balance amounts (PAY-013)."""
    from .models import CounterSession

    invoice_id = Payment.objects.filter(
        pk=payment_id, invoice__hospital_id=hospital_id
    ).values_list("invoice_id", flat=True).first()
    if invoice_id is None:
        raise NextCareApiError(code="RESOURCE_NOT_FOUND", message="Payment was not found.", status_code=404)
    invoice, payments, refunds = _lock_invoice_payments_and_refunds(invoice_id)
    payment = next((p for p in payments if str(p.pk) == str(payment_id)), None)
    if payment is None:
        raise NextCareApiError(code="RESOURCE_NOT_FOUND", message="Payment was not found.", status_code=404)
    if payment.status != PaymentStatus.COMPLETED:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Payment in status '{payment.status}' cannot be reversed.",
            status_code=409,
        )
    if Refund.objects.filter(payment=payment, status__in=RESERVED_REFUND_STATUSES).exists():
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Cannot reverse a payment with active or completed refunds.",
            status_code=409,
        )
    if str(payment.recorded_by_id) == str(actor_user.id):
        raise NextCareApiError(
            code="MAKER_CHECKER_VIOLATION",
            message="Payment collector cannot reverse their own payment.",
            status_code=403,
        )
    if payment.counter_session_id and not CounterSession.objects.select_for_update().filter(
        pk=payment.counter_session_id, hospital_id=hospital_id, closed=None
    ).exists():
        raise NextCareApiError(code="COUNTER_CLOSED", message="Cannot change a closed counter.", status_code=409)
    _, _, net, outstanding = _reconcile_invoice_net_and_outstanding(
        invoice=invoice, payments=payments, refunds=refunds
    )
    if (invoice.status not in (InvoiceStatus.PAID, InvoiceStatus.PART_PAID)
            or invoice.balance_due != outstanding or outstanding < 0 or net < payment.amount):
        raise NextCareApiError(
            code="INVOICE_BALANCE_RECONCILIATION_REQUIRED",
            message="Reconcile the invoice before reversing this payment.",
            status_code=409,
        )
    from apps.finance.billing_intake import lock_payment_reversal

    from .counters import emit

    lock_payment_reversal(invoice, payment)
    invoice.balance_due = outstanding + payment.amount
    invoice.status = InvoiceStatus.PART_PAID if invoice.balance_due < adjusted_net(invoice) else InvoiceStatus.FINAL
    invoice.save(update_fields=["balance_due", "status", "updated_at"])

    payment.status = PaymentStatus.REVERSED
    payment.save(update_fields=["status", "updated_at"])
    emit(invoice, payment, reversed_by=actor_user.pk)
    record_audit_event(
        request=request,
        actor_user=actor_user,
        action="payment.reversed",
        module_code="FR-PAY",
        resource_type="Payment",
        resource_id=payment.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={
            "payment_number": payment.payment_number,
            "amount": str(payment.amount),
            "reason": reason.strip(),
            "invoice_balance_due": str(invoice.balance_due),
        },
    )
    return payment


@transaction.atomic
def record_advance_deposit(
    *,
    hospital_id,
    patient_id,
    payment_method: str,
    amount: Decimal,
    transaction_reference: str,
    notes: str,
    actor_user,
    request=None,
) -> PatientAdvanceDeposit:
    """Collect a patient advance deposit into the hospital-scoped wallet (PAY-008)."""
    if payment_method != PaymentMethod.CASH and not (transaction_reference or "").strip():
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="transaction_reference is required for non-cash advance deposits.",
            status_code=400,
        )
    receipt_num, _, _ = allocate_sequence_number("PAY_ADV", default_prefix="ADV", default_padding=6)
    dep = PatientAdvanceDeposit.objects.create(
        hospital_id=hospital_id,
        patient_id=patient_id,
        receipt_number=receipt_num,
        payment_method=payment_method,
        amount=amount,
        balance_remaining=amount,
        transaction_reference=(transaction_reference or "").strip(),
        notes=(notes or "").strip(),
        status=AdvanceDepositStatus.ACTIVE,
        received_by=actor_user,
        received_at=timezone.now(),
    )
    record_audit_event(
        request=request,
        actor_user=actor_user,
        action="payment.advance_recorded",
        module_code="FR-PAY",
        resource_type="PatientAdvanceDeposit",
        resource_id=dep.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={"receipt_number": dep.receipt_number, "amount": str(dep.amount)},
    )
    return dep


@transaction.atomic
def apply_advance_to_invoice(
    *,
    hospital_id,
    advance_id,
    invoice_id,
    amount: Decimal,
    actor_user,
    request=None,
) -> dict[str, Any]:
    """Validate a legacy deposit without bypassing reviewed allocation (PAY-008 / BIL-016)."""
    from apps.administration.models import HospitalProfile
    from apps.billing.entries import receipts, submit_entry
    from apps.billing.provider import confirmed

    HospitalProfile.objects.select_for_update().get(pk=hospital_id)
    invoice = Invoice.objects.select_for_update().filter(id=invoice_id, hospital_id=hospital_id).first()
    dep = PatientAdvanceDeposit.objects.select_for_update().filter(
        id=advance_id, hospital_id=hospital_id
    ).first()
    if not invoice or not dep or invoice.patient_id != dep.patient_id:
        raise NextCareApiError(code="RESOURCE_NOT_FOUND", message="Matching invoice and deposit not found.", status_code=404)
    reference = (request.headers.get("Idempotency-Key", "") if request else "").strip()
    receipt = dep.receipt_number
    if not reference or not request or request.user.pk != actor_user.pk:
        raise NextCareApiError(code="ADVANCE_REVIEW_REQUIRED", message="A reviewed request with an idempotency key is required.", status_code=409)
    evidence = confirmed(invoice).get(receipt, {})
    register = receipts(invoice, register=True).get(receipt)
    if (invoice.status not in (InvoiceStatus.FINAL, InvoiceStatus.PART_PAID, InvoiceStatus.PAID)
            or not register or not register["reconciled"] or evidence.get("method") != dep.payment_method
            or dep.status not in (AdvanceDepositStatus.ACTIVE, AdvanceDepositStatus.EXHAUSTED)
            or Decimal(register["received"]) != dep.amount
            or Decimal(register["available"]) != dep.balance_remaining):
        raise NextCareApiError(code="ADVANCE_REVIEW_REQUIRED", message="Reconcile the deposit to a released payment receipt first.", status_code=409)
    entry = submit_entry(request, invoice, {
        "kind": "advance", "receipt": receipt, "reference": reference, "amount": amount,
        "reason": "Patient deposit application " + receipt,
    })
    return {"advance_id": str(dep.pk), "invoice_id": str(invoice.pk), "entry_id": str(entry.pk),
            "decision": entry.decision, "advance_balance_remaining": str(dep.balance_remaining),
            "invoice_balance_due": str(invoice.balance_due)}
