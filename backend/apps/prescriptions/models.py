import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.administration.models import Department, HospitalProfile, ServiceCatalog
from apps.appointments.models import DoctorProfile
from apps.opd.models import Encounter
from apps.patients.models import Patient


class PrescriptionDeleteGuardQuerySet(models.QuerySet):
    """Block bulk physical deletion of medicines, prescriptions, and items."""

    def delete(self):
        raise PermissionError(
            f"{self.model.__name__} records cannot be hard-deleted (POL-11 / FR-RX)."
        )


class NonDeletablePrescriptionManager(models.Manager):
    def get_queryset(self):
        return PrescriptionDeleteGuardQuerySet(self.model, using=self._db)


class PrescriptionItemDeleteGuardQuerySet(models.QuerySet):
    """Block physical deletion except controlled removal of lines inside an unlocked draft."""

    def delete(self):
        raise PermissionError(
            "PrescriptionItem records cannot be hard-deleted (POL-11 / FR-RX)."
        )

    def delete_for_draft_edit(self, prescription: "Prescription") -> None:
        if prescription.status != PrescriptionStatus.DRAFT:
            raise PermissionError(
                "Only draft prescriptions may remove or replace line items."
            )
        models.QuerySet.delete(self.filter(prescription_id=prescription.id))


class NonDeletablePrescriptionItemManager(models.Manager):
    def get_queryset(self):
        return PrescriptionItemDeleteGuardQuerySet(self.model, using=self._db)


class MedicineDosageForm(models.TextChoices):
    TABLET = "tablet", "Tablet"
    CAPSULE = "capsule", "Capsule"
    SYRUP = "syrup", "Syrup"
    SUSPENSION = "suspension", "Suspension"
    INJECTION = "injection", "Injection"
    INHALER = "inhaler", "Inhaler"
    DROPS = "drops", "Drops"
    OINTMENT = "ointment", "Ointment"
    POWDER = "powder", "Powder"
    SOLUTION = "solution", "Solution"


class PrescriptionStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    FINALIZED = "finalized", "Finalized"
    CANCELLED = "cancelled", "Cancelled"


class PrescriptionDurationUnit(models.TextChoices):
    HOURS = "hours", "Hours"
    DAYS = "days", "Days"
    WEEKS = "weeks", "Weeks"
    MONTHS = "months", "Months"
    DOSES = "doses", "Doses"


class Medicine(models.Model):
    """Canonical FR-RX medicine master structured cleanly for future FR-PHM consumption."""

    objects = NonDeletablePrescriptionManager()

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    medicine_code = models.CharField(max_length=60, unique=True)
    generic_name = models.CharField(max_length=180)
    brand_name = models.CharField(max_length=180, blank=True, default="")
    strength = models.CharField(max_length=80, blank=True, default="")
    dosage_form = models.CharField(
        max_length=60,
        choices=MedicineDosageForm.choices,
        default=MedicineDosageForm.TABLET,
    )
    applicable_routes = models.JSONField(default=list, blank=True)
    default_route = models.CharField(max_length=40, blank=True, default="")
    manufacturer = models.CharField(max_length=160, blank=True, default="")
    schedule_category = models.CharField(max_length=30, blank=True, default="")
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_medicines",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_medicines",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "medicines"
        ordering = ["generic_name", "medicine_code"]
        indexes = [
            models.Index(
                fields=["is_active", "generic_name"],
                name="idx_med_active_generic",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "Medicine master records cannot be hard-deleted; set is_active=False instead."
        )

    def __str__(self) -> str:
        strength_label = f" {self.strength}" if self.strength else ""
        return f"{self.medicine_code}: {self.generic_name}{strength_label}"


class Prescription(models.Model):
    """Canonical FR-RX digital prescription anchored to an OPD Encounter."""

    objects = NonDeletablePrescriptionManager()

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prescription_number = models.CharField(max_length=30, unique=True)
    encounter = models.ForeignKey(
        Encounter,
        on_delete=models.PROTECT,
        related_name="prescriptions",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="prescriptions",
    )
    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.PROTECT,
        related_name="prescriptions",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="prescriptions",
    )
    prescribed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_prescriptions",
    )
    prescriber_name_snapshot = models.CharField(max_length=180, blank=True, default="")
    prescriber_registration_number_snapshot = models.CharField(
        max_length=80, blank=True, default=""
    )
    department_name_snapshot = models.CharField(max_length=150, blank=True, default="")

    status = models.CharField(
        max_length=20,
        choices=PrescriptionStatus.choices,
        default=PrescriptionStatus.DRAFT,
    )
    clinical_instructions = models.TextField(blank=True, default="")
    valid_until = models.DateField(null=True, blank=True)
    non_formulary_review_confirmed = models.BooleanField(default=False)

    finalized_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="finalized_prescriptions",
    )
    finalized_at = models.DateTimeField(null=True, blank=True)

    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cancelled_prescriptions",
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.TextField(blank=True, default="")
    amended_from = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="amendments",
    )
    amendment_reason = models.TextField(blank=True, default="")

    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "prescriptions"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["patient", "created_at"],
                name="idx_rx_patient_created",
            ),
            models.Index(
                fields=["encounter", "status"],
                name="idx_rx_encounter_status",
            ),
            models.Index(
                fields=["department", "doctor", "status"],
                name="idx_rx_dept_doc_status",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~Q(status="finalized")
                | (Q(finalized_at__isnull=False) & Q(finalized_by__isnull=False)),
                name="ck_rx_finalized_meta",
            ),
            models.CheckConstraint(
                condition=~Q(status="cancelled")
                | (
                    Q(cancelled_at__isnull=False)
                    & Q(cancelled_by__isnull=False)
                    & ~Q(cancellation_reason="")
                ),
                name="ck_rx_cancelled_meta",
            ),
            models.UniqueConstraint(
                fields=["amended_from"],
                condition=Q(amended_from__isnull=False),
                name="uq_rx_single_amended_successor",
            ),
            models.CheckConstraint(
                condition=Q(amended_from__isnull=True) | ~Q(amended_from=F("id")),
                name="ck_rx_no_self_amendment",
            ),
        ]

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        if "status" in field_names:
            instance._initial_status = values[field_names.index("status")]
        else:
            instance._initial_status = None
        if "clinical_instructions" in field_names:
            instance._initial_instructions = values[
                field_names.index("clinical_instructions")
            ]
        if "prescriber_name_snapshot" in field_names:
            instance._initial_prescriber_name = values[
                field_names.index("prescriber_name_snapshot")
            ]
        return instance

    def save(self, *args, **kwargs):
        initial_status = getattr(self, "_initial_status", None)
        if not self._state.adding and initial_status == PrescriptionStatus.CANCELLED:
            raise PermissionError(
                "Cancelled prescriptions are immutable and cannot be modified (POL-11 / FR-RX)."
            )
        if not self._state.adding and initial_status == PrescriptionStatus.FINALIZED:
            # Allow strictly FINALIZED -> CANCELLED lifecycle transition without modifying snapshots
            if self.status != PrescriptionStatus.CANCELLED:
                raise PermissionError(
                    "Finalized prescriptions are immutable and cannot be modified (POL-11 / FR-RX)."
                )
            if hasattr(self, "_initial_instructions") and (
                self.clinical_instructions != self._initial_instructions
            ):
                raise PermissionError(
                    "Finalized prescription clinical instructions cannot be altered on cancellation."
                )
            if hasattr(self, "_initial_prescriber_name") and (
                self.prescriber_name_snapshot != self._initial_prescriber_name
            ):
                raise PermissionError(
                    "Finalized prescriber snapshot cannot be altered on cancellation."
                )
        super().save(*args, **kwargs)
        self._initial_status = self.status
        self._initial_instructions = self.clinical_instructions
        self._initial_prescriber_name = self.prescriber_name_snapshot

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "Prescription records cannot be hard-deleted (POL-11 / FR-RX)."
        )

    def __str__(self) -> str:
        return f"{self.prescription_number} ({self.status})"


class PrescriptionItem(models.Model):
    """Canonical prescribed medicine line with immutable snapshots from Medicine master."""

    objects = NonDeletablePrescriptionItemManager()

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prescription = models.ForeignKey(
        Prescription,
        on_delete=models.PROTECT,
        related_name="items",
    )
    line_number = models.PositiveSmallIntegerField()
    medicine = models.ForeignKey(
        Medicine,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="prescription_items",
    )

    medicine_code_snapshot = models.CharField(max_length=60)
    medicine_name_snapshot = models.CharField(max_length=180)
    generic_name_snapshot = models.CharField(max_length=180, blank=True, default="")
    brand_name_snapshot = models.CharField(max_length=180, blank=True, default="")
    strength_snapshot = models.CharField(max_length=80, blank=True, default="")
    dosage_form_snapshot = models.CharField(max_length=60)
    is_non_formulary = models.BooleanField(default=False)
    non_formulary_reason = models.TextField(blank=True, default="")

    dose = models.DecimalField(max_digits=10, decimal_places=3)
    dose_unit = models.CharField(max_length=40)
    route = models.CharField(max_length=40)
    frequency = models.CharField(max_length=80)
    duration = models.PositiveSmallIntegerField()
    duration_unit = models.CharField(
        max_length=20,
        choices=PrescriptionDurationUnit.choices,
        default=PrescriptionDurationUnit.DAYS,
    )
    quantity = models.DecimalField(
        max_digits=12, decimal_places=3, null=True, blank=True
    )
    instructions = models.TextField(blank=True, default="")
    substitution_allowed = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "prescription_items"
        ordering = ["line_number", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["prescription", "line_number"], name="uq_rx_item_line"
            ),
            models.CheckConstraint(
                condition=Q(line_number__gte=1), name="ck_rx_item_line_positive"
            ),
            models.CheckConstraint(
                condition=Q(dose__gt=0), name="ck_rx_item_dose_positive"
            ),
            models.CheckConstraint(
                condition=Q(duration__gte=1), name="ck_rx_item_duration_positive"
            ),
            models.CheckConstraint(
                condition=Q(quantity__isnull=True) | Q(quantity__gt=0),
                name="ck_rx_item_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(is_non_formulary=False, medicine__isnull=False)
                | Q(is_non_formulary=True, medicine__isnull=True),
                name="ck_rx_item_formulary_ref",
            ),
            models.CheckConstraint(
                condition=Q(is_non_formulary=False)
                | (
                    ~Q(non_formulary_reason="")
                    & ~Q(medicine_name_snapshot="")
                    & ~Q(generic_name_snapshot="")
                    & ~Q(strength_snapshot="")
                    & ~Q(dosage_form_snapshot="")
                ),
                name="ck_rx_item_nf_req_fields",
            ),
        ]

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        instance._loaded_from_db = True
        return instance

    def save(self, *args, **kwargs):
        if (
            self.prescription_id
            and self.prescription.status != PrescriptionStatus.DRAFT
        ):
            raise PermissionError(
                "Items of finalized or cancelled prescriptions cannot be added or modified."
            )
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "PrescriptionItem records cannot be hard-deleted (POL-11 / FR-RX)."
        )

    def __str__(self) -> str:
        prefix = "[Non-Formulary] " if self.is_non_formulary else ""
        return f"{self.prescription.prescription_number} #{self.line_number}: {prefix}{self.medicine_name_snapshot}"


class PharmacyBillingServiceMapping(models.Model):
    """Authorized hospital mapping from a canonical medicine to a BIL service master."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey(HospitalProfile, on_delete=models.PROTECT, related_name="pharmacy_billing_service_mappings")
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="billing_service_mappings")
    service = models.ForeignKey(ServiceCatalog, on_delete=models.PROTECT, related_name="pharmacy_medicine_mappings")
    is_active = models.BooleanField(default=True)
    configured_by_id = models.UUIDField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "pharmacy_billing_service_mappings"
        constraints = [
            models.UniqueConstraint(fields=["hospital", "medicine"], name="uq_phm_bill_mapping_medicine"),
        ]
