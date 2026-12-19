from decimal import Decimal

from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import RangeOperators
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q, Value
from django.utils import timezone

from apps.administration.models import Department, HospitalProfile, ServiceCatalog
from apps.appointments.models import DoctorProfile, TsTzRange
from apps.billing.models import CHARGE_KEY_VALIDATOR
from apps.common.models import BaseUUIDModel
from apps.ipd.models import Admission, AdmissionProgressNote, InpatientOrder
from apps.opd.models import Encounter
from apps.patients.models import Patient, PatientConsent


class NonDeletableOtQuerySet(models.QuerySet):
    """Block physical deletion of FR-OT clinical, safety, and audit records (POL-11)."""

    def delete(self):
        raise PermissionError(
            f"{self.model.__name__} records cannot be hard-deleted (POL-11 / FR-OT)."
        )


class NonDeletableOtManager(models.Manager):
    def get_queryset(self):
        return NonDeletableOtQuerySet(self.model, using=self._db)


class OtRoomType(models.TextChoices):
    MAJOR_OT = "major_ot", "Major Operation Theatre"
    MINOR_OT = "minor_ot", "Minor Procedure Theatre"
    MODULAR_LAMINAR = "modular_laminar", "Modular / Laminar Air Flow OT"
    EMERGENCY_OT = "emergency_ot", "Emergency / Trauma OT"
    DAY_CARE_OT = "day_care_ot", "Day-Care Surgery Theatre"
    ENDOSCOPY_SUITE = "endoscopy_suite", "Endoscopy / Cath Suite"


class OtRoomStatus(models.TextChoices):
    AVAILABLE = "available", "Available (Sterile & Ready)"
    IN_USE = "in_use", "In Use"
    CLEANING_REQUIRED = "cleaning_required", "Turnover Cleaning Required"
    OUT_OF_SERVICE = "out_of_service", "Out of Service / Maintenance"


class OtUrgency(models.TextChoices):
    ELECTIVE = "elective", "Elective"
    URGENT = "urgent", "Urgent"
    EMERGENCY = "emergency", "Emergency"


class OtLaterality(models.TextChoices):
    NOT_APPLICABLE = "not_applicable", "Not Applicable / Midline"
    LEFT = "left", "Left"
    RIGHT = "right", "Right"
    BILATERAL = "bilateral", "Bilateral"


class OtSurgeryStatus(models.TextChoices):
    SCHEDULED = "scheduled", "Scheduled"
    PREOP_READY = "preop_ready", "Pre-Op Verified & Ready"
    IN_THEATRE = "in_theatre", "In Theatre (Procedure Active)"
    RECOVERY = "recovery", "Post-Op Recovery (PACU)"
    COMPLETED = "completed", "Completed & Discharged from PACU"
    POSTPONED = "postponed", "Postponed"
    CANCELLED = "cancelled", "Cancelled"


ACTIVE_OT_SLOT_STATUSES = (
    OtSurgeryStatus.SCHEDULED,
    OtSurgeryStatus.PREOP_READY,
    OtSurgeryStatus.IN_THEATRE,
)

TERMINAL_OT_STATUSES = (
    OtSurgeryStatus.COMPLETED,
    OtSurgeryStatus.CANCELLED,
)


class OtTeamRole(models.TextChoices):
    PRIMARY_SURGEON = "primary_surgeon", "Primary Surgeon"
    ASSISTANT_SURGEON = "assistant_surgeon", "Assistant Surgeon"
    ANAESTHETIST = "anaesthetist", "Anaesthetist"
    SCRUB_NURSE = "scrub_nurse", "Scrub Nurse"
    CIRCULATING_NURSE = "circulating_nurse", "Circulating Nurse"
    OT_TECHNICIAN = "ot_technician", "OT Technician"


class AsaClassification(models.TextChoices):
    ASA_I = "asa_i", "ASA I — Healthy Patient"
    ASA_II = "asa_ii", "ASA II — Mild Systemic Disease"
    ASA_III = "asa_iii", "ASA III — Severe Systemic Disease"
    ASA_IV = "asa_iv", "ASA IV — Constant Threat to Life"
    ASA_V = "asa_v", "ASA V — Moribund Patient"
    ASA_VI = "asa_vi", "ASA VI — Brain-Dead Organ Donor"


class PreopFitnessStatus(models.TextChoices):
    FIT = "fit", "Fit for Surgery / Anaesthesia"
    FIT_WITH_PRECAUTIONS = "fit_with_precautions", "Fit with Documented Precautions"
    UNFIT_DEFERRED = "unfit_deferred", "Unfit / Surgery Deferred"


class SterileBatchValidationStatus(models.TextChoices):
    VERIFIED = "verified", "Verified Sterile & Released"
    FAILED = "failed", "Failed Sterility / Biological Indicator"
    RECALLED = "recalled", "Recalled Batch"
    EXPIRED = "expired", "Expired Sterility Shelf-Life"


class AnaesthesiaType(models.TextChoices):
    GENERAL = "general", "General Anaesthesia"
    SPINAL = "spinal", "Spinal Anaesthesia"
    EPIDURAL = "epidural", "Epidural Anaesthesia"
    REGIONAL_BLOCK = "regional_block", "Regional Nerve Block"
    LOCAL = "local", "Local Anaesthesia"
    SEDATION_MONITORED = "sedation_monitored", "Monitored Anaesthesia Care (MAC)"


class PostopDisposition(models.TextChoices):
    WARD_RETURN = "ward_return", "Returned to IPD Ward"
    DAY_CARE_DISCHARGE = "day_care_discharge", "Day-Care Discharged"
    HIGH_ACUITY_DEFERRED_ICU = (
        "high_acuity_deferred_icu",
        "Close Monitoring Escalation (ICU Module Integration Deferred)",
    )


class OtRoom(BaseUUIDModel):
    """Physical Operating Theatre room master with turnover cleaning & maintenance state."""

    objects = NonDeletableOtManager()

    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="ot_rooms"
    )
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="ot_rooms"
    )
    room_code = models.CharField(max_length=30)
    name = models.CharField(max_length=120)
    room_type = models.CharField(
        max_length=28,
        choices=OtRoomType.choices,
        default=OtRoomType.MAJOR_OT,
    )
    floor_label = models.CharField(max_length=40, blank=True, default="")
    sterile_zone_certified = models.BooleanField(default=True)
    status = models.CharField(
        max_length=24,
        choices=OtRoomStatus.choices,
        default=OtRoomStatus.AVAILABLE,
    )
    status_reason = models.CharField(max_length=300, blank=True, default="")
    last_cleaned_at = models.DateTimeField(null=True, blank=True)
    last_cleaned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cleaned_ot_rooms",
    )
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_ot_rooms",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_ot_rooms",
    )

    class Meta:
        db_table = "ot_rooms"
        ordering = ["room_code"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "room_code"],
                name="uq_ot_room_hospital_code",
            ),
            models.CheckConstraint(
                condition=~Q(room_code="") & ~Q(name=""),
                name="ck_ot_room_code_name_nonblank",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("OtRoom records cannot be hard-deleted (POL-11 / FR-OT).")

    def __str__(self) -> str:
        return f"{self.room_code} - {self.name}"


class OtSurgery(BaseUUIDModel):
    """Canonical FR-OT scheduled/active surgical procedure with DB overlap protection."""

    objects = NonDeletableOtManager()

    surgery_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="ot_surgeries"
    )
    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="ot_surgeries"
    )
    admission = models.ForeignKey(
        Admission,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ot_surgeries",
    )
    encounter = models.ForeignKey(
        Encounter, on_delete=models.PROTECT, related_name="ot_surgeries"
    )
    inpatient_order = models.ForeignKey(
        InpatientOrder,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ot_surgeries",
    )
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="ot_surgeries"
    )
    ot_room = models.ForeignKey(
        OtRoom, on_delete=models.PROTECT, related_name="surgeries"
    )
    primary_surgeon = models.ForeignKey(
        DoctorProfile, on_delete=models.PROTECT, related_name="primary_ot_surgeries"
    )
    anaesthetist = models.ForeignKey(
        DoctorProfile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="anaesthetist_ot_surgeries",
    )
    service = models.ForeignKey(
        ServiceCatalog,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ot_surgeries",
    )
    procedure_name = models.CharField(max_length=240)
    procedure_code = models.CharField(max_length=60, blank=True, default="")
    urgency = models.CharField(
        max_length=20,
        choices=OtUrgency.choices,
        default=OtUrgency.ELECTIVE,
    )
    laterality = models.CharField(
        max_length=20,
        choices=OtLaterality.choices,
        default=OtLaterality.NOT_APPLICABLE,
    )
    preop_diagnosis = models.CharField(max_length=300)
    scheduled_start_at = models.DateTimeField()
    scheduled_end_at = models.DateTimeField()
    actual_start_at = models.DateTimeField(null=True, blank=True)
    actual_end_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=24,
        choices=OtSurgeryStatus.choices,
        default=OtSurgeryStatus.SCHEDULED,
    )
    verified_consent = models.ForeignKey(
        PatientConsent,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ot_surgeries",
    )
    consent_verified = models.BooleanField(default=False)
    consent_verified_at = models.DateTimeField(null=True, blank=True)
    consent_verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="verified_ot_consents",
    )
    preop_assessment_completed = models.BooleanField(default=False)
    who_checklist_completed = models.BooleanField(default=False)
    cssd_sterile_verified = models.BooleanField(default=False)

    cancellation_reason = models.CharField(max_length=300, blank=True, default="")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cancelled_ot_surgeries",
    )
    notes = models.TextField(blank=True, default="")
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_ot_surgeries",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_ot_surgeries",
    )

    class Meta:
        db_table = "ot_surgeries"
        ordering = ["scheduled_start_at", "-created_at"]
        indexes = [
            models.Index(
                fields=["hospital", "status", "scheduled_start_at"],
                name="idx_ot_hosp_stat_start",
            ),
            models.Index(
                fields=["department", "scheduled_start_at"],
                name="idx_ot_dept_start",
            ),
            models.Index(
                fields=["patient", "status"],
                name="idx_ot_pat_stat",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(scheduled_end_at__gt=F("scheduled_start_at")),
                name="ck_ot_surgery_end_after_start",
            ),
            models.CheckConstraint(
                condition=~Q(procedure_name="") & ~Q(preop_diagnosis=""),
                name="ck_ot_surgery_proc_dx_nonblank",
            ),
            ExclusionConstraint(
                name="excl_ot_room_active_slot",
                expressions=[
                    (
                        TsTzRange("scheduled_start_at", "scheduled_end_at", Value("[)")),
                        RangeOperators.OVERLAPS,
                    ),
                    ("ot_room", RangeOperators.EQUAL),
                ],
                condition=Q(status__in=list(ACTIVE_OT_SLOT_STATUSES)),
                index_type="GIST",
            ),
            ExclusionConstraint(
                name="excl_ot_primary_surgeon_slot",
                expressions=[
                    (
                        TsTzRange("scheduled_start_at", "scheduled_end_at", Value("[)")),
                        RangeOperators.OVERLAPS,
                    ),
                    ("primary_surgeon", RangeOperators.EQUAL),
                ],
                condition=Q(status__in=list(ACTIVE_OT_SLOT_STATUSES)),
                index_type="GIST",
            ),
            ExclusionConstraint(
                name="excl_ot_anaesthetist_active_slot",
                expressions=[
                    (
                        TsTzRange("scheduled_start_at", "scheduled_end_at", Value("[)")),
                        RangeOperators.OVERLAPS,
                    ),
                    ("anaesthetist", RangeOperators.EQUAL),
                ],
                condition=Q(
                    status__in=list(ACTIVE_OT_SLOT_STATUSES),
                    anaesthetist__isnull=False,
                ),
                index_type="GIST",
            ),
        ]

    def clean(self):
        if self.scheduled_end_at <= self.scheduled_start_at:
            raise ValidationError(
                {"scheduled_end_at": "scheduled_end_at must be strictly after scheduled_start_at."}
            )

    def delete(self, *args, **kwargs):
        raise PermissionError("OtSurgery records cannot be hard-deleted (POL-11 / FR-OT).")

    def __str__(self) -> str:
        return f"{self.surgery_number} ({self.status})"


class OtTeamMember(BaseUUIDModel):
    """Surgical team roster assigned to an OT case."""

    objects = NonDeletableOtManager()

    surgery = models.ForeignKey(
        OtSurgery, on_delete=models.PROTECT, related_name="team_members"
    )
    role_in_ot = models.CharField(
        max_length=28,
        choices=OtTeamRole.choices,
        default=OtTeamRole.ASSISTANT_SURGEON,
    )
    doctor_profile = models.ForeignKey(
        DoctorProfile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ot_team_assignments",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ot_team_assignments",
    )
    is_active = models.BooleanField(default=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assigned_ot_team_members",
    )
    notes = models.CharField(max_length=250, blank=True, default="")

    class Meta:
        db_table = "ot_team_members"
        ordering = ["role_in_ot", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["surgery", "user", "role_in_ot"],
                condition=Q(is_active=True),
                name="uq_ot_active_team_member_role",
            )
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("OtTeamMember records cannot be hard-deleted (POL-11 / FR-OT).")


class OtPreopAssessment(BaseUUIDModel):
    """Pre-operative anaesthetic & surgical fitness assessment tied to EMR allergy check."""

    objects = NonDeletableOtManager()

    assessment_number = models.CharField(max_length=40, unique=True)
    surgery = models.OneToOneField(
        OtSurgery, on_delete=models.PROTECT, related_name="preop_assessment"
    )
    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="ot_preop_assessments"
    )
    asa_class = models.CharField(
        max_length=16,
        choices=AsaClassification.choices,
        default=AsaClassification.ASA_I,
    )
    is_emergency_asa = models.BooleanField(default=False)
    npo_status_confirmed = models.BooleanField(default=False)
    npo_hours = models.PositiveSmallIntegerField(null=True, blank=True)
    airway_assessment = models.CharField(max_length=200, blank=True, default="")
    allergy_review_confirmed = models.BooleanField(default=False)
    active_allergy_snapshot = models.JSONField(default=list, blank=True)
    baseline_vitals = models.JSONField(default=dict, blank=True)
    fitness_status = models.CharField(
        max_length=28,
        choices=PreopFitnessStatus.choices,
        default=PreopFitnessStatus.FIT,
    )
    clinical_notes = models.TextField(blank=True, default="")
    assessed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="performed_ot_preop_assessments",
    )
    assessed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "ot_preop_assessments"
        ordering = ["-assessed_at"]

    def delete(self, *args, **kwargs):
        raise PermissionError("OtPreopAssessment records cannot be hard-deleted (POL-11 / FR-OT).")


class OtSterileBatchValidation(BaseUUIDModel):
    """Auditable CSSD sterile-batch verification gate (fails closed when CSSD contract absent)."""

    objects = NonDeletableOtManager()

    validation_number = models.CharField(max_length=40, unique=True)
    surgery = models.ForeignKey(
        OtSurgery, on_delete=models.PROTECT, related_name="sterile_validations"
    )
    batch_number = models.CharField(max_length=80)
    instrument_pack_code = models.CharField(max_length=80)
    validation_status = models.CharField(
        max_length=20,
        choices=SterileBatchValidationStatus.choices,
    )
    contract_source = models.CharField(max_length=80)
    sterilized_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    validation_details = models.JSONField(default=dict, blank=True)
    validated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="validated_ot_sterile_batches",
    )
    validated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "ot_sterile_batch_validations"
        ordering = ["-validated_at"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(batch_number="") & ~Q(instrument_pack_code=""),
                name="ck_ot_sterile_batch_nonblank",
            )
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "OtSterileBatchValidation records cannot be hard-deleted (POL-11 / FR-OT)."
        )


class OtSafetyChecklist(BaseUUIDModel):
    """WHO Surgical Safety Checklist (Sign-In, Time-Out, Sign-Out) with sterile & consent links."""

    objects = NonDeletableOtManager()

    surgery = models.OneToOneField(
        OtSurgery, on_delete=models.PROTECT, related_name="safety_checklist"
    )
    # Phase 1: Sign-In (before induction)
    sign_in_completed = models.BooleanField(default=False)
    sign_in_identity_site_confirmed = models.BooleanField(default=False)
    sign_in_consent_confirmed = models.BooleanField(default=False)
    sign_in_allergy_airway_checked = models.BooleanField(default=False)
    sign_in_anaesthesia_safety_checked = models.BooleanField(default=False)
    sign_in_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ot_sign_in_checklists",
    )
    sign_in_at = models.DateTimeField(null=True, blank=True)

    # Phase 2: Time-Out (before skin incision)
    time_out_completed = models.BooleanField(default=False)
    time_out_team_introduced = models.BooleanField(default=False)
    time_out_procedure_site_confirmed = models.BooleanField(default=False)
    time_out_antibiotic_prophylaxis_confirmed = models.BooleanField(default=False)
    time_out_critical_events_reviewed = models.BooleanField(default=False)
    time_out_sterile_batch_verified = models.ForeignKey(
        OtSterileBatchValidation,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="safety_checklists",
    )
    time_out_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ot_time_out_checklists",
    )
    time_out_at = models.DateTimeField(null=True, blank=True)

    # Phase 3: Sign-Out (before patient leaves OT)
    sign_out_completed = models.BooleanField(default=False)
    sign_out_procedure_recorded = models.BooleanField(default=False)
    sign_out_counts_reconciled = models.BooleanField(default=False)
    sign_out_specimens_labelled = models.BooleanField(default=False)
    sign_out_equipment_issues_notes = models.CharField(max_length=300, blank=True, default="")
    sign_out_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ot_sign_out_checklists",
    )
    sign_out_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "ot_safety_checklists"

    def delete(self, *args, **kwargs):
        raise PermissionError("OtSafetyChecklist records cannot be hard-deleted (POL-11 / FR-OT).")


class OtAnaesthesiaRecord(BaseUUIDModel):
    """Intraoperative anaesthesia record maintained by authorized anaesthetist / doctor."""

    objects = NonDeletableOtManager()

    record_number = models.CharField(max_length=40, unique=True)
    surgery = models.OneToOneField(
        OtSurgery, on_delete=models.PROTECT, related_name="anaesthesia_record"
    )
    anaesthetist = models.ForeignKey(
        DoctorProfile, on_delete=models.PROTECT, related_name="anaesthesia_records"
    )
    anaesthesia_type = models.CharField(
        max_length=28,
        choices=AnaesthesiaType.choices,
        default=AnaesthesiaType.GENERAL,
    )
    induction_at = models.DateTimeField(null=True, blank=True)
    emergence_at = models.DateTimeField(null=True, blank=True)
    airway_device = models.CharField(max_length=120, blank=True, default="")
    monitoring_summary = models.TextField(blank=True, default="")
    medications_administered = models.JSONField(default=list, blank=True)
    iv_fluids_ml = models.PositiveIntegerField(null=True, blank=True)
    estimated_blood_loss_ml = models.PositiveIntegerField(null=True, blank=True)
    complications = models.TextField(blank=True, default="")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recorded_ot_anaesthesia_records",
    )

    class Meta:
        db_table = "ot_anaesthesia_records"

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "OtAnaesthesiaRecord records cannot be hard-deleted (POL-11 / FR-OT)."
        )


class OtOperativeNote(BaseUUIDModel):
    """Surgical operative note synchronized with EMR ClinicalNote and IPD progress notes."""

    objects = NonDeletableOtManager()

    note_number = models.CharField(max_length=40, unique=True)
    surgery = models.OneToOneField(
        OtSurgery, on_delete=models.PROTECT, related_name="operative_note"
    )
    surgeon = models.ForeignKey(
        DoctorProfile, on_delete=models.PROTECT, related_name="ot_operative_notes"
    )
    preop_diagnosis = models.CharField(max_length=300)
    postop_diagnosis = models.CharField(max_length=300)
    procedure_performed = models.TextField()
    operative_findings = models.TextField()
    implants_used = models.TextField(blank=True, default="")
    specimens_collected = models.TextField(blank=True, default="")
    blood_loss_ml = models.PositiveIntegerField(null=True, blank=True)
    complications = models.TextField(blank=True, default="")
    postop_orders = models.TextField(blank=True, default="")
    emr_clinical_note = models.ForeignKey(
        "emr.ClinicalNote",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ot_operative_notes",
    )
    ipd_progress_note = models.ForeignKey(
        AdmissionProgressNote,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ot_operative_notes",
    )
    is_finalized = models.BooleanField(default=True)
    authored_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="authored_ot_operative_notes",
    )
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "ot_operative_notes"
        constraints = [
            models.CheckConstraint(
                condition=~Q(procedure_performed="") & ~Q(operative_findings=""),
                name="ck_ot_op_note_nonblank",
            )
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("OtOperativeNote records cannot be hard-deleted (POL-11 / FR-OT).")


class OtConsumableUsage(BaseUUIDModel):
    """Inventory-contract verified surgical consumable/implant consumption & billing trace."""

    objects = NonDeletableOtManager()

    usage_number = models.CharField(max_length=40, unique=True)
    surgery = models.ForeignKey(
        OtSurgery, on_delete=models.PROTECT, related_name="consumable_usages"
    )
    item_code = models.CharField(max_length=60)
    item_name = models.CharField(max_length=160)
    lot_number = models.CharField(max_length=80)
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    unit_of_measure = models.CharField(max_length=30, default="unit")
    contract_source = models.CharField(max_length=80)
    contract_reference = models.CharField(max_length=120, blank=True, default="")
    service = models.ForeignKey(
        ServiceCatalog,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ot_consumable_usages",
    )
    billing_outbox_event_id = models.UUIDField(null=True, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recorded_ot_consumables",
    )
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "ot_consumable_usages"
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=Decimal("0")) & ~Q(item_code="") & ~Q(lot_number=""),
                name="ck_ot_consumable_valid",
            )
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("OtConsumableUsage records cannot be hard-deleted (POL-11 / FR-OT).")


class OtPostopRecovery(BaseUUIDModel):
    """Post-Anaesthesia Care Unit (PACU) monitoring and ward-return / discharge signoff."""

    objects = NonDeletableOtManager()

    recovery_number = models.CharField(max_length=40, unique=True)
    surgery = models.OneToOneField(
        OtSurgery, on_delete=models.PROTECT, related_name="postop_recovery"
    )
    admitted_to_pacu_at = models.DateTimeField(default=timezone.now)
    aldrete_score = models.PositiveSmallIntegerField(null=True, blank=True)
    pain_score = models.SmallIntegerField(null=True, blank=True)
    vital_signs_snapshot = models.JSONField(default=dict, blank=True)
    bleeding_checked = models.BooleanField(default=False)
    nausea_vomiting_controlled = models.BooleanField(default=False)
    recovery_notes = models.TextField(blank=True, default="")
    disposition = models.CharField(
        max_length=32,
        choices=PostopDisposition.choices,
        null=True,
        blank=True,
    )
    discharged_from_pacu_at = models.DateTimeField(null=True, blank=True)
    discharged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="discharged_ot_recoveries",
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recorded_ot_recoveries",
    )

    class Meta:
        db_table = "ot_postop_recoveries"
        constraints = [
            models.CheckConstraint(
                condition=Q(aldrete_score__isnull=True)
                | (Q(aldrete_score__gte=0) & Q(aldrete_score__lte=10)),
                name="ck_ot_recovery_aldrete_0_10",
            ),
            models.CheckConstraint(
                condition=Q(pain_score__isnull=True)
                | (Q(pain_score__gte=0) & Q(pain_score__lte=10)),
                name="ck_ot_recovery_pain_0_10",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("OtPostopRecovery records cannot be hard-deleted (POL-11 / FR-OT).")


class OtBillingTrace(BaseUUIDModel):
    """Idempotent OT charge ledger linked to canonical billing.charge_requested.v1 outbox."""

    objects = NonDeletableOtManager()

    surgery = models.ForeignKey(
        OtSurgery, on_delete=models.PROTECT, related_name="billing_traces"
    )
    charge_key = models.CharField(max_length=80, validators=[CHARGE_KEY_VALIDATOR])
    service = models.ForeignKey(
        ServiceCatalog, on_delete=models.PROTECT, related_name="ot_billing_traces"
    )
    quantity = models.DecimalField(max_digits=10, decimal_places=3, default=Decimal("1.000"))
    description = models.CharField(max_length=240)
    outbox_event_id = models.UUIDField()
    ordered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ordered_ot_charges",
    )

    class Meta:
        db_table = "ot_billing_traces"
        constraints = [
            models.UniqueConstraint(
                fields=["surgery", "charge_key"],
                name="uq_ot_surgery_charge_key",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=Decimal("0")),
                name="ck_ot_charge_qty_pos",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("OtBillingTrace records cannot be hard-deleted (POL-11 / FR-OT).")


class OtRoomStatusHistory(BaseUUIDModel):
    """Immutable audit ledger of persisted OT room operational status transitions."""

    objects = NonDeletableOtManager()

    ot_room = models.ForeignKey(
        OtRoom,
        on_delete=models.PROTECT,
        related_name="status_history",
    )
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="ot_room_status_history",
    )
    previous_status = models.CharField(
        max_length=24,
        choices=OtRoomStatus.choices,
        null=True,
        blank=True,
    )
    new_status = models.CharField(
        max_length=24,
        choices=OtRoomStatus.choices,
    )
    surgery = models.ForeignKey(
        OtSurgery,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="room_status_history",
    )
    reason = models.CharField(max_length=300, blank=True, default="")
    source_action = models.CharField(max_length=40)
    idempotency_key = models.CharField(max_length=120, null=True, blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ot_room_status_changes",
    )
    recorded_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        db_table = "ot_room_status_history"
        ordering = ["-recorded_at", "-created_at"]
        indexes = [
            models.Index(
                fields=["ot_room", "recorded_at"],
                name="idx_ot_room_hist_room_rec",
            ),
            models.Index(
                fields=["hospital", "recorded_at"],
                name="idx_ot_room_hist_hosp_rec",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["ot_room", "source_action", "idempotency_key"],
                condition=Q(idempotency_key__isnull=False),
                name="uq_ot_room_hist_idem",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "OtRoomStatusHistory records cannot be hard-deleted (POL-11 / FR-OT)."
        )
