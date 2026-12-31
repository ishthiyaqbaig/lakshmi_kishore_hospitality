import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from apps.common.models import BaseUUIDModel


class PaymentDeleteGuardQuerySet(models.QuerySet):
    """Block bulk physical deletion of immutable financial payment records."""

    def delete(self):
        raise PermissionError(
            f"{self.model.__name__} records cannot be hard-deleted (POL-11 / FR-PAY)."
        )


class NonDeletablePaymentManager(models.Manager):
    def get_queryset(self):
        return PaymentDeleteGuardQuerySet(self.model, using=self._db)


class PaymentMethod(models.TextChoices):
    CASH = "cash", "Cash"
    CARD = "card", "Card"
    UPI = "upi", "UPI"
    BANK_TRANSFER = "bank_transfer", "Bank Transfer"
    CHEQUE = "cheque", "Cheque"


class PaymentStatus(models.TextChoices):
    COMPLETED = "completed", "Completed"
    PENDING = "pending", "Pending"
    REVERSED = "reversed", "Reversed"
    REFUNDED = "refunded", "Refunded"
    FAILED = "failed", "Failed"


IMMUTABLE_PAYMENT_FIELDS = (
    "counter_session_id",
    "payment_number",
    "receipt_number",
    "invoice_id",
    "patient_id",
    "payment_method",
    "amount",
    "currency",
    "transaction_reference",
    "invoice_net_amount_snapshot",
    "invoice_balance_before",
    "invoice_balance_after",
    "recorded_by_id",
    "paid_at",
)


class Payment(BaseUUIDModel):
    counter_session = models.ForeignKey("payments.CounterSession", null=True, on_delete=models.PROTECT, related_name="+")
    """Immutable manual payment collection and receipt snapshot owned by FR-PAY."""

    objects = NonDeletablePaymentManager()

    payment_number = models.CharField(max_length=40, unique=True)
    receipt_number = models.CharField(max_length=40, unique=True)
    invoice = models.ForeignKey(
        "billing.Invoice",
        on_delete=models.PROTECT,
        related_name="payments",
    )
    patient_id = models.UUIDField(db_index=True)
    payment_method = models.CharField(
        max_length=20,
        choices=PaymentMethod.choices,
        db_index=True,
    )
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default="INR")
    transaction_reference = models.CharField(max_length=120, blank=True, default="")
    status = models.CharField(
        max_length=20,
        choices=PaymentStatus.choices,
        default=PaymentStatus.COMPLETED,
        db_index=True,
    )
    invoice_net_amount_snapshot = models.DecimalField(max_digits=14, decimal_places=2)
    invoice_balance_before = models.DecimalField(max_digits=14, decimal_places=2)
    invoice_balance_after = models.DecimalField(max_digits=14, decimal_places=2)
    notes = models.CharField(max_length=250, blank=True, default="")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recorded_payments",
    )
    paid_at = models.DateTimeField(db_index=True)
    correlation_id = models.UUIDField(null=True, blank=True, db_index=True)

    _loaded_immutable: dict | None = None

    class Meta:
        db_table = "payments"
        ordering = ["-paid_at", "-created_at"]
        indexes = [
            models.Index(fields=["invoice", "paid_at"], name="idx_pay_invoice_paid_at"),
            models.Index(fields=["patient_id", "paid_at"], name="idx_pay_pat_paid_at"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=Decimal("0.00")),
                name="ck_payment_amount_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(invoice_net_amount_snapshot__gte=Decimal("0.00"))
                    & Q(invoice_balance_before__gte=F("amount"))
                    & Q(invoice_balance_after__gte=Decimal("0.00"))
                ),
                name="ck_payment_snapshots_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(payment_method=PaymentMethod.CASH)
                | ~Q(transaction_reference=""),
                name="ck_payment_noncash_ref_required",
            ),
        ]

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        instance._loaded_immutable = {
            f: instance.__dict__[f]
            for f in IMMUTABLE_PAYMENT_FIELDS
            if f in instance.__dict__
        }
        return instance

    def save(self, *args, **kwargs):
        if not self._state.adding and self._loaded_immutable is not None:
            changed = [
                f
                for f, old_val in self._loaded_immutable.items()
                if getattr(self, f) != old_val
            ]
            if changed:
                raise ValidationError(
                    f"Completed Payment financial fields are immutable: {', '.join(changed)}"
                )
        super().save(*args, **kwargs)
        self._loaded_immutable = {
            f: getattr(self, f) for f in IMMUTABLE_PAYMENT_FIELDS if f in self.__dict__
        }

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "Payment records cannot be hard-deleted (POL-11 / FR-PAY)."
        )

    def __str__(self) -> str:
        return f"{self.payment_number} ({self.receipt_number}) INR {self.amount}"


class RefundStatus(models.TextChoices):
    REQUESTED = "requested", "Requested"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    COMPLETED = "completed", "Completed"


VALID_REFUND_TRANSITIONS: dict[str, frozenset[str]] = {
    RefundStatus.REQUESTED: frozenset({RefundStatus.APPROVED, RefundStatus.REJECTED}),
    RefundStatus.APPROVED: frozenset({RefundStatus.COMPLETED}),
    RefundStatus.REJECTED: frozenset(),
    RefundStatus.COMPLETED: frozenset(),
}

RESERVED_REFUND_STATUSES = (
    RefundStatus.REQUESTED,
    RefundStatus.APPROVED,
    RefundStatus.COMPLETED,
)

IMMUTABLE_REFUND_FIELDS = (
    "refund_number",
    "payment_id",
    "invoice_id",
    "patient_id",
    "amount",
    "currency",
    "reason",
    "requested_by_id",
    "requested_at",
)


class Refund(BaseUUIDModel):
    counter_session = models.ForeignKey("payments.CounterSession", null=True, on_delete=models.PROTECT, related_name="+")
    """Immutable-history refund lifecycle referencing an authoritative Payment & Invoice."""

    objects = NonDeletablePaymentManager()

    refund_number = models.CharField(max_length=40, unique=True)
    payment = models.ForeignKey(
        Payment,
        on_delete=models.PROTECT,
        related_name="refunds",
    )
    invoice = models.ForeignKey(
        "billing.Invoice",
        on_delete=models.PROTECT,
        related_name="refunds",
    )
    patient_id = models.UUIDField(db_index=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default="INR")
    reason = models.CharField(max_length=300)
    status = models.CharField(
        max_length=20,
        choices=RefundStatus.choices,
        default=RefundStatus.REQUESTED,
        db_index=True,
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="requested_refunds",
    )
    requested_at = models.DateTimeField(db_index=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_refunds",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="rejected_refunds",
    )
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=300, blank=True, default="")
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="completed_refunds",
    )
    completed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    refund_method = models.CharField(
        max_length=20,
        choices=PaymentMethod.choices,
        blank=True,
        default="",
    )
    transaction_reference = models.CharField(max_length=120, blank=True, default="")
    completion_confirmed = models.BooleanField(default=False)
    notes = models.CharField(max_length=250, blank=True, default="")
    correlation_id = models.UUIDField(null=True, blank=True, db_index=True)

    _loaded_state_snapshot: dict | None = None

    class Meta:
        db_table = "refunds"
        ordering = ["-requested_at", "-created_at"]
        indexes = [
            models.Index(fields=["payment", "status"], name="idx_refund_pay_status"),
            models.Index(fields=["invoice", "status"], name="idx_refund_inv_status"),
            models.Index(fields=["status", "requested_at"], name="idx_refund_status_req"),
            models.Index(fields=["status", "completed_at"], name="idx_refund_status_comp"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=Decimal("0.00")),
                name="ck_refund_amount_positive",
            ),
            models.CheckConstraint(
                condition=~Q(reason=""),
                name="ck_refund_reason_non_blank",
            ),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | ~Q(approved_by=F("requested_by")),
                name="ck_refund_approver_not_requester",
            ),
            models.CheckConstraint(
                condition=Q(rejected_by__isnull=True) | ~Q(rejected_by=F("requested_by")),
                name="ck_refund_rejector_not_requester",
            ),
        ]

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        instance._loaded_state_snapshot = {
            f: instance.__dict__[f]
            for f in (*IMMUTABLE_REFUND_FIELDS, "status")
            if f in instance.__dict__
        }
        return instance

    def save(self, *args, **kwargs):
        if not self.reason or not self.reason.strip():
            raise ValidationError({"reason": "Refund reason cannot be blank."})
        if self.payment_id and self.invoice_id and self.payment.invoice_id != self.invoice_id:
            raise ValidationError({"invoice": "Refund invoice must match payment invoice."})
        if self.payment_id and self.patient_id and self.payment.patient_id != self.patient_id:
            raise ValidationError({"patient_id": "Refund patient_id must match payment patient_id."})
        if not self._state.adding and self._loaded_state_snapshot is not None:
            prev_status = self._loaded_state_snapshot.get("status")
            if prev_status in (RefundStatus.COMPLETED, RefundStatus.REJECTED):
                raise ValidationError(
                    f"Terminal refund record ({prev_status}) cannot be modified."
                )
            changed_immutable = [
                f
                for f in IMMUTABLE_REFUND_FIELDS
                if f in self._loaded_state_snapshot
                and getattr(self, f) != self._loaded_state_snapshot[f]
            ]
            if changed_immutable:
                raise ValidationError(
                    f"Refund financial identity fields are immutable: {', '.join(changed_immutable)}"
                )
            if (
                prev_status is not None
                and self.status != prev_status
                and self.status not in VALID_REFUND_TRANSITIONS[prev_status]
            ):
                raise ValidationError(
                    f"Invalid refund status transition '{prev_status}' -> '{self.status}'."
                )
        super().save(*args, **kwargs)
        self._loaded_state_snapshot = {
            f: getattr(self, f)
            for f in (*IMMUTABLE_REFUND_FIELDS, "status")
            if f in self.__dict__
        }

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "Refund records cannot be hard-deleted (POL-11 / FR-PAY)."
        )

    def __str__(self) -> str:
        return f"{self.refund_number} ({self.status}) INR {self.amount}"


class InvoiceBalanceEntry(BaseUUIDModel):
    invoice = models.ForeignKey("billing.Invoice", on_delete=models.PROTECT, related_name="balance_entries")
    hospital = models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)
    kind = models.CharField(max_length=16)
    reference = models.CharField(max_length=120)
    receipt = models.CharField(max_length=120, blank=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    reason = models.CharField(max_length=300)
    original = models.ForeignKey("self", null=True, on_delete=models.PROTECT)
    maker = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    decision = models.CharField(max_length=16, default="pending")
    decision_reason = models.CharField(max_length=300, blank=True)
    decided_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["hospital", "reference"], name="pay_balance_reference"),
            models.UniqueConstraint(fields=["original"], condition=Q(decision__in=["pending", "approved"]), name="pay_balance_reverse_once"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="pay_balance_positive"),
            models.CheckConstraint(condition=~Q(maker=F("reviewer")), name="pay_balance_separation"),
            models.CheckConstraint(condition=Q(kind__in=["advance", "credit", "debit", "reversal"]), name="pay_balance_kind"),
            models.CheckConstraint(condition=Q(decision="pending", reviewer__isnull=True, decided_at__isnull=True) | Q(decision__in=["approved", "rejected"], reviewer__isnull=False, decided_at__isnull=False), name="pay_balance_decision"),
        ]


class CounterSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)
    cashier = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    counter = models.CharField(max_length=64)
    currency = models.CharField(max_length=3)
    opening = models.DecimalField(max_digits=16, decimal_places=2)
    opened = models.DateTimeField(auto_now_add=True)
    closed = models.DateTimeField(null=True)
    actual = models.JSONField(default=dict)
    reason = models.CharField(max_length=300, blank=True)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    reviewed = models.DateTimeField(null=True)
    review_note = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["hospital", "cashier"], condition=models.Q(closed__isnull=True), name="pay_one_open_cashier"),
            models.UniqueConstraint(fields=["hospital", "counter"], condition=models.Q(closed__isnull=True), name="pay_one_open_counter"),
        ]


class AdvanceCashMovement(models.Model):
    method = models.CharField(max_length=20, default="cash")
    confirmation = models.CharField(max_length=180, blank=True, default="")
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey("payments.CounterSession", on_delete=models.PROTECT)
    invoice = models.ForeignKey("billing.Invoice", on_delete=models.PROTECT)
    reference = models.CharField(max_length=120)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    refund = models.OneToOneField("billing.BillingReview", null=True, on_delete=models.PROTECT)
    posted = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["invoice", "reference"], name="pay_cash_invoice_ref")]


class AdvanceDepositStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    EXHAUSTED = "exhausted", "Exhausted"
    REFUNDED = "refunded", "Refunded"
    CANCELLED = "cancelled", "Cancelled"


class PatientAdvanceDeposit(BaseUUIDModel):
    """Patient advance wallet deposit owned by FR-PAY and adjustable against BIL invoices (PAY-008 / BIL-016)."""

    objects = NonDeletablePaymentManager()

    hospital = models.ForeignKey(
        "administration.HospitalProfile",
        on_delete=models.PROTECT,
        related_name="patient_advance_deposits",
    )
    patient_id = models.UUIDField(db_index=True)
    receipt_number = models.CharField(max_length=40, unique=True)
    payment_method = models.CharField(max_length=20, choices=PaymentMethod.choices)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    balance_remaining = models.DecimalField(max_digits=14, decimal_places=2)
    transaction_reference = models.CharField(max_length=120, blank=True, default="")
    notes = models.CharField(max_length=250, blank=True, default="")
    status = models.CharField(
        max_length=20,
        choices=AdvanceDepositStatus.choices,
        default=AdvanceDepositStatus.ACTIVE,
        db_index=True,
    )
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recorded_advance_deposits",
    )
    received_at = models.DateTimeField()

    class Meta:
        db_table = "patient_advance_deposits"
        ordering = ["-received_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=Decimal("0.00")),
                name="ck_advance_deposit_amount_gt_0",
            ),
            models.CheckConstraint(
                condition=Q(balance_remaining__gte=Decimal("0.00"))
                & Q(balance_remaining__lte=F("amount")),
                name="ck_advance_deposit_balance_bounds",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("Patient advance deposit records cannot be hard-deleted.")
