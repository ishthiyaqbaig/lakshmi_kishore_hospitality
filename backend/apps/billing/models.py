import re
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.common.models import BaseUUIDModel

CHARGE_KEY_PATTERN = r"^[a-z0-9][a-z0-9._:-]*$"
CHARGE_KEY_RE = re.compile(CHARGE_KEY_PATTERN)
CHARGE_KEY_VALIDATOR = RegexValidator(
    regex=CHARGE_KEY_RE,
    message=(
        "charge_key must match canonical pattern ^[a-z0-9][a-z0-9._:-]*$ (1..80 chars)."
    ),
)


class BillingChargeStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    INVOICED = "invoiced", "Invoiced"
    REVERSED = "reversed", "Reversed"
    ON_HOLD_TARIFF = "on_hold_tariff", "On Hold (Tariff)"


class InvoiceType(models.TextChoices):
    OPD = "OPD", "OPD"
    IPD = "IPD", "IPD"
    ER = "ER", "Emergency"
    OTHER = "OTHER", "Other"


class InvoiceStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    FINAL = "final", "Final"
    PART_PAID = "part_paid", "Part Paid"
    PAID = "paid", "Paid"
    CANCELLED = "cancelled", "Cancelled"
    ADJUSTED = "adjusted", "Adjusted"


class BillingChargeRequest(BaseUUIDModel):
    tariff_snapshot = models.JSONField(default=dict, editable=False, blank=True)
    """Atomic billable charge request owned by FR-BIL (decoupled from clinical FKs)."""

    patient_id = models.UUIDField(db_index=True)
    hospital = models.ForeignKey(
        "administration.HospitalProfile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="billing_charge_requests",
    )
    encounter_id = models.UUIDField(null=True, blank=True, db_index=True)
    admission_id = models.UUIDField(null=True, blank=True, db_index=True)
    source_module = models.CharField(max_length=40)
    source_record_id = models.UUIDField(db_index=True)
    # Intentionally NO DB default (e.g. never DEFAULT 'primary'):
    charge_key = models.CharField(max_length=80, validators=[CHARGE_KEY_VALIDATOR])
    service = models.ForeignKey(
        "administration.ServiceCatalog",
        on_delete=models.PROTECT,
        related_name="billing_charges",
    )
    service_code = models.CharField(max_length=60)
    tariff = models.ForeignKey(
        "administration.Tariff",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="billing_charges",
    )
    inbox_record = models.ForeignKey(
        "integration.IntegrationInbox",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        db_column="inbox_record_id",
        related_name="billing_charges",
    )
    payer_category = models.CharField(max_length=40, default="SELF_PAY")
    description = models.CharField(max_length=240)
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    unit_price = models.DecimalField(max_digits=14, decimal_places=2)
    discount_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    tax_code = models.CharField(max_length=40, blank=True, default="")
    tax_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    net_amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default="INR")
    status = models.CharField(
        max_length=24,
        choices=BillingChargeStatus.choices,
        default=BillingChargeStatus.PENDING,
        db_index=True,
    )
    performed_at = models.DateTimeField(db_index=True)
    ordered_by_user_id = models.UUIDField(db_index=True)
    approved_by_user_id = models.UUIDField(null=True, blank=True)
    correlation_id = models.UUIDField(null=True, blank=True, db_index=True)
    is_reversed = models.BooleanField(default=False)

    class Meta:
        db_table = "billing_charge_requests"
        ordering = ["-performed_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["source_module", "source_record_id", "charge_key"],
                condition=Q(is_reversed=False),
                name="uq_billing_active_source_charge",
            ),
            models.CheckConstraint(
                condition=Q(charge_key__regex=r"^[a-z0-9][a-z0-9._:-]*$")
                & ~Q(charge_key="")
                & ~Q(charge_key__contains="\n")
                & ~Q(charge_key__contains="\r")
                & ~Q(charge_key__startswith=" ")
                & ~Q(charge_key__endswith=" "),
                name="ck_billing_charge_key_canonical",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=Decimal("0.000")),
                name="ck_billing_charge_qty_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(unit_price__gte=Decimal("0.00"))
                    & Q(discount_amount__gte=Decimal("0.00"))
                    & Q(tax_amount__gte=Decimal("0.00"))
                    & Q(net_amount__gte=Decimal("0.00"))
                ),
                name="ck_billing_charge_amounts_non_negative",
            ),
        ]

    def clean(self):
        super().clean()
        if not isinstance(self.charge_key, str) or not CHARGE_KEY_RE.fullmatch(
            self.charge_key
        ):
            raise ValidationError(
                {
                    "charge_key": (
                        "charge_key must be non-empty canonical ASCII matching "
                        f"{CHARGE_KEY_PATTERN} (1..80 chars)."
                    )
                }
            )


class Invoice(BaseUUIDModel):
    """Patient billing invoice container (draft assembly scoped in P01-A-CP03)."""

    invoice_number = models.CharField(max_length=40, unique=True)
    patient_id = models.UUIDField(db_index=True)
    hospital = models.ForeignKey(
        "administration.HospitalProfile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="billing_invoices",
    )
    encounter_id = models.UUIDField(null=True, blank=True, db_index=True)
    admission_id = models.UUIDField(null=True, blank=True, db_index=True)
    pricing_snapshot = models.JSONField(default=dict, editable=False, blank=True)
    billing_date = models.DateField(default=timezone.localdate, db_index=True)
    invoice_type = models.CharField(
        max_length=16, choices=InvoiceType.choices, default=InvoiceType.OPD
    )
    gross_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    discount_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    tax_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    net_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    balance_due = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    currency = models.CharField(max_length=3, default="INR")
    status = models.CharField(
        max_length=20,
        choices=InvoiceStatus.choices,
        default=InvoiceStatus.DRAFT,
        db_index=True,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_invoices",
    )
    finalized_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="finalized_invoices",
    )
    finalized_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cancelled_invoices",
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        db_table = "invoices"
        ordering = ["-created_at", "invoice_number"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(gross_amount__gte=Decimal("0.00"))
                    & Q(discount_amount__gte=Decimal("0.00"))
                    & Q(tax_amount__gte=Decimal("0.00"))
                    & Q(net_amount__gte=Decimal("0.00"))
                    & Q(balance_due__gte=Decimal("0.00"))
                ),
                name="ck_invoice_amounts_non_negative",
            )
        ]


class InvoiceItem(BaseUUIDModel):
    """Line item linking a BillingChargeRequest onto an Invoice."""

    invoice = models.ForeignKey(
        Invoice, on_delete=models.PROTECT, related_name="items"
    )
    line_number = models.PositiveIntegerField()
    charge_request = models.ForeignKey(
        BillingChargeRequest,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="invoice_items",
    )
    service = models.ForeignKey(
        "administration.ServiceCatalog",
        on_delete=models.PROTECT,
        related_name="invoice_items",
    )
    service_code = models.CharField(max_length=60)
    description = models.CharField(max_length=240)
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    unit_price = models.DecimalField(max_digits=14, decimal_places=2)
    discount_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    tax_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    net_amount = models.DecimalField(max_digits=14, decimal_places=2)
    source_event_id = models.UUIDField(null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = "invoice_items"
        ordering = ["line_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["invoice", "line_number"],
                name="uq_invoice_item_line_number",
            ),
            models.UniqueConstraint(
                fields=["charge_request"],
                condition=Q(charge_request__isnull=False, is_active=True),
                name="uq_invoice_item_charge_request",
            ),
            models.UniqueConstraint(
                fields=["source_event_id"],
                condition=Q(source_event_id__isnull=False, is_active=True),
                name="uq_invoice_item_source_event",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=Decimal("0.000")),
                name="ck_invoice_item_qty_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(unit_price__gte=Decimal("0.00"))
                    & Q(discount_amount__gte=Decimal("0.00"))
                    & Q(tax_amount__gte=Decimal("0.00"))
                    & Q(net_amount__gte=Decimal("0.00"))
                ),
                name="ck_invoice_item_amounts_non_negative",
            ),
        ]


class OutpatientPayerSelection(BaseUUIDModel):
    """Explicit, auditable outpatient payer choice; no implicit self-pay default."""

    encounter = models.OneToOneField("opd.Encounter", on_delete=models.PROTECT, related_name="payer_selection")
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="outpatient_payer_selections")
    hospital = models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT, related_name="outpatient_payer_selections")
    payer_category = models.CharField(max_length=40)
    insurance_policy = models.ForeignKey("insurance.PatientInsurancePolicy", null=True, blank=True, on_delete=models.PROTECT, related_name="outpatient_payer_selections")
    selected_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="outpatient_payer_selections")

    class Meta:
        db_table = "billing_outpatient_payer_selections"
        constraints = [
            models.CheckConstraint(condition=(Q(insurance_policy__isnull=True, payer_category="SELF_PAY") | Q(insurance_policy__isnull=False, payer_category__gt="")), name="ck_billing_outpatient_payer_source"),
        ]


class BillingReview(BaseUUIDModel):
    invoice = models.ForeignKey("billing.Invoice", on_delete=models.PROTECT, related_name="billing_reviews")
    hospital = models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)
    kind = models.CharField(max_length=24)
    reference = models.CharField(max_length=120)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    reason = models.CharField(max_length=300)
    details = models.JSONField(default=dict)
    maker = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    decision = models.CharField(max_length=16, default="pending")
    decision_reason = models.CharField(max_length=300, blank=True)
    decided_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["hospital", "reference"], name="bil_review_ref"),
            models.UniqueConstraint(fields=["invoice"], condition=Q(kind="cancel", decision__in=["pending", "approved"]), name="bil_cancel_once"),
            models.CheckConstraint(condition=Q(amount__gte=0), name="bil_review_amount"),
            models.CheckConstraint(condition=~Q(maker=models.F("reviewer")), name="bil_review_separation"),
            models.CheckConstraint(condition=Q(decision="pending", reviewer__isnull=True, decided_at__isnull=True) | Q(decision__in=["approved", "rejected"], reviewer__isnull=False, decided_at__isnull=False), name="bil_review_decision"),
        ]


class PackageUse(BaseUUIDModel):
    hospital = models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)
    invoice = models.ForeignKey("billing.Invoice", on_delete=models.PROTECT, related_name="package_uses")
    entitlement = models.CharField(max_length=120)
    released_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["hospital", "entitlement"], condition=Q(released_at__isnull=True), name="bil_package_use_once")]


class BillingRelease(BaseUUIDModel):
    hospital = models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT)
    kind = models.CharField(max_length=20)
    reference = models.CharField(max_length=120)
    payload = models.JSONField()
    maker = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    decision = models.CharField(max_length=16, default="pending")
    reason = models.CharField(max_length=300, blank=True)
    decided_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["hospital", "kind", "reference"], name="bil_release_unique"),
            models.CheckConstraint(condition=~Q(maker=models.F("reviewer")), name="bil_release_independent"),
        ]


class BillingPackage(BaseUUIDModel):
    """Hospital-scoped, approval-gated clinical/surgical billing package (BIL-014)."""

    hospital = models.ForeignKey(
        "administration.HospitalProfile",
        on_delete=models.PROTECT,
        related_name="billing_packages",
    )
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    department = models.ForeignKey(
        "administration.Department",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="billing_packages",
    )
    package_price = models.DecimalField(max_digits=14, decimal_places=2)
    tax_code = models.CharField(max_length=40, blank=True, default="")
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    is_hospital_approved = models.BooleanField(default=False)
    approved_by_id = models.UUIDField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "billing_packages"
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "code"], name="uq_billing_package_hospital_code"
            ),
            models.CheckConstraint(
                condition=Q(package_price__gt=Decimal("0.00")),
                name="ck_billing_package_price_gt_0",
            ),
        ]


class BillingPackageComponent(BaseUUIDModel):
    """Service line included in a BillingPackage (BIL-014)."""

    package = models.ForeignKey(
        BillingPackage, on_delete=models.CASCADE, related_name="components"
    )
    service = models.ForeignKey(
        "administration.ServiceCatalog",
        on_delete=models.PROTECT,
        related_name="billing_package_components",
    )
    included_quantity = models.DecimalField(
        max_digits=10, decimal_places=3, default=Decimal("1.000")
    )

    class Meta:
        db_table = "billing_package_components"
        constraints = [
            models.UniqueConstraint(
                fields=["package", "service"], name="uq_billing_pkg_component_service"
            ),
            models.CheckConstraint(
                condition=Q(included_quantity__gt=Decimal("0.000")),
                name="ck_billing_pkg_component_qty_gt_0",
            ),
        ]


class BillingAdjustmentNoteType(models.TextChoices):
    CREDIT = "credit", "Credit Note"
    DEBIT = "debit", "Debit Note"


class BillingAdjustmentNoteStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class BillingAdjustmentNote(BaseUUIDModel):
    """Credit/debit adjustment note for finalized/paid invoices with maker-checker (BIL-019)."""

    hospital = models.ForeignKey(
        "administration.HospitalProfile",
        on_delete=models.PROTECT,
        related_name="billing_adjustment_notes",
    )
    invoice = models.ForeignKey(
        Invoice, on_delete=models.PROTECT, related_name="adjustment_notes"
    )
    note_number = models.CharField(max_length=60)
    note_type = models.CharField(
        max_length=12, choices=BillingAdjustmentNoteType.choices
    )
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    reason = models.CharField(max_length=500)
    status = models.CharField(
        max_length=16,
        choices=BillingAdjustmentNoteStatus.choices,
        default=BillingAdjustmentNoteStatus.DRAFT,
    )
    created_by_id = models.UUIDField(db_index=True)
    approved_by_id = models.UUIDField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "billing_adjustment_notes"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "note_number"],
                name="uq_billing_adj_note_hospital_num",
            ),
            models.CheckConstraint(
                condition=Q(amount__gt=Decimal("0.00")),
                name="ck_billing_adj_note_amount_gt_0",
            ),
        ]
