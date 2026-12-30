from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.administration.models import Department, HospitalProfile
from apps.common.models import BaseUUIDModel


class NonDeletableQualityQuerySet(models.QuerySet):
    """Block physical deletion of FR-QLT quality, grievance, incident, CAPA & audit records (POL-11)."""

    def delete(self):
        raise PermissionError(
            f"{self.model.__name__} records cannot be hard-deleted (POL-11 / FR-QLT)."
        )


class NonDeletableQualityManager(models.Manager):
    def get_queryset(self):
        return NonDeletableQualityQuerySet(self.model, using=self._db)


class AppendOnlyQualityQuerySet(NonDeletableQualityQuerySet):
    """Block both physical deletion and bulk updates on immutable quality history logs."""

    def update(self, **kwargs):
        raise PermissionError(
            f"{self.model.__name__} records are append-only immutable history (POL-11 / FR-QLT)."
        )


class AppendOnlyQualityManager(models.Manager):
    def get_queryset(self):
        return AppendOnlyQualityQuerySet(self.model, using=self._db)


class QualityDomainType(models.TextChoices):
    COMPLAINT = "complaint", "Complaint / Grievance"
    INCIDENT = "incident", "Clinical / Patient-Safety Incident"
    MEDICATION_SAFETY = "medication_safety", "Medication Safety Incident"
    INFECTION_CONTROL = "infection_control", "Infection Control"
    CHECKLIST = "checklist", "Quality Audit Checklist"


class QualitySeverity(models.TextChoices):
    NEAR_MISS = "near_miss", "Near Miss"
    MINOR = "minor", "Minor"
    MODERATE = "moderate", "Moderate"
    MAJOR = "major", "Major"
    CRITICAL_SENTINEL = "critical_sentinel", "Critical / Sentinel Event"


class GrievanceStatus(models.TextChoices):
    REGISTERED = "registered", "Registered"
    ASSIGNED = "assigned", "Assigned"
    UNDER_REVIEW = "under_review", "Under Review"
    RESOLVED = "resolved", "Resolved"
    CLOSED = "closed", "Closed"


class GrievanceSourceChannel(models.TextChoices):
    PORTAL_FEEDBACK = "portal_feedback", "Patient Portal Feedback Escalation"
    PORTAL_DIRECT = "portal_direct", "Patient Portal Direct Complaint"
    FRONT_DESK = "front_desk", "Reception / Help Desk"
    CLINICAL_UNIT = "clinical_unit", "Clinical Unit / Ward"


class IncidentDomain(models.TextChoices):
    CLINICAL_SAFETY = "clinical_safety", "Clinical & Patient Safety"
    MEDICATION_SAFETY = "medication_safety", "Medication / Pharmacy Safety"
    SURGICAL_OT = "surgical_ot", "Perioperative / Surgical Safety"
    ICU_CRITICAL = "icu_critical", "ICU / Critical Care Safety"
    MATERNITY_NEONATAL = "maternity_neonatal", "Maternal / Neonatal Safety"
    EMERGENCY_TRAUMA = "emergency_trauma", "Emergency / Casualty Safety"
    NURSING_CARE = "nursing_care", "Nursing / MAR / Fall Safety"
    DOCUMENTATION_MRD = "documentation_mrd", "Medical Records / Documentation"
    CSSD_STERILE = "cssd_sterile", "Sterile Supply / CSSD (Pending FR-CSSD)"
    HOUSEKEEPING_ENV = "housekeeping_env", "Sanitation / Housekeeping (Pending FR-HSK)"
    DEVICE_EQUIPMENT = "device_equipment", "Medical Device / Equipment (Pending FR-AST)"


class IncidentStatus(models.TextChoices):
    REPORTED = "reported", "Reported"
    ASSIGNED = "assigned", "Assigned"
    UNDER_INVESTIGATION = "under_investigation", "Under Investigation"
    INVESTIGATION_REVIEWED = "investigation_reviewed", "Investigation Reviewed"
    CAPA_PENDING = "capa_pending", "CAPA Pending"
    CLOSED = "closed", "Closed"


class InfectionType(models.TextChoices):
    SSI = "ssi", "Surgical Site Infection (SSI)"
    CLABSI = "clabsi", "Central Line-Associated Bloodstream Infection (CLABSI)"
    CAUTI = "cauti", "Catheter-Associated Urinary Tract Infection (CAUTI)"
    VAP = "vap", "Ventilator-Associated Pneumonia (VAP)"
    MDRO_OUTBREAK = "mdro_outbreak", "MDRO / Cluster Outbreak"
    NEEDLE_STICK = "needle_stick", "Staff Needle-Stick / Sharps Exposure"
    ENVIRONMENTAL_SWAB = "environmental_swab", "OT / ICU Environmental Surveillance"


class InfectionControlStatus(models.TextChoices):
    DETECTED = "detected", "Detected"
    UNDER_SURVEILLANCE = "under_surveillance", "Under Surveillance"
    CONTAINED = "contained", "Contained"
    CLOSED = "closed", "Closed"


class CapaActionType(models.TextChoices):
    CORRECTIVE = "corrective", "Corrective Action"
    PREVENTIVE = "preventive", "Preventive Action"


class CapaStatus(models.TextChoices):
    OPEN = "open", "Open"
    IN_PROGRESS = "in_progress", "In Progress"
    IMPLEMENTED = "implemented", "Implemented"
    VERIFIED = "verified", "Verified"
    CANCELLED = "cancelled", "Cancelled"


class AuditChecklistStatus(models.TextChoices):
    COMPLETED = "completed", "Completed"
    CAPA_REQUIRED = "capa_required", "CAPA Required"


class PendingExternalModule(models.TextChoices):
    NONE = "", "None"
    FR_PHM = "FR-PHM", "Pharmacy Dispense / Batch (Pending FR-PHM)"
    FR_CSSD = "FR-CSSD", "Sterile Supply (Pending FR-CSSD)"
    FR_HSK = "FR-HSK", "Housekeeping (Pending FR-HSK)"
    FR_AST = "FR-AST", "Biomedical / Asset Maintenance (Pending FR-AST)"


class QualityCategoryConfig(BaseUUIDModel):
    """Hospital-configured incident/complaint/infection categories & closure policy (FR-QLT)."""

    objects = NonDeletableQualityManager()

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="quality_categories",
    )
    domain_type = models.CharField(
        max_length=32,
        choices=QualityDomainType.choices,
    )
    category_code = models.CharField(max_length=64)
    name = models.CharField(max_length=160)
    default_severity = models.CharField(
        max_length=24,
        choices=QualitySeverity.choices,
        default=QualitySeverity.MODERATE,
    )
    requires_director_closure = models.BooleanField(default=False)
    require_capa_before_closure = models.BooleanField(default=True)
    sla_target_hours = models.PositiveIntegerField(default=48)
    is_hospital_approved = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_quality_categories",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_quality_categories",
    )

    class Meta:
        db_table = "qlt_category_configs"
        ordering = ["domain_type", "category_code", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "domain_type", "category_code"],
                name="uq_qlt_cat_hosp_domain_code",
            ),
            models.CheckConstraint(
                condition=~Q(category_code="") & ~Q(name="") & Q(sla_target_hours__gte=1),
                name="ck_qlt_cat_nonblank_sla",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "QualityCategoryConfig records cannot be hard-deleted (POL-11 / FR-QLT)."
        )


class QualityGrievance(BaseUUIDModel):
    """Patient feedback/complaint registration, assignment, resolution & authorized closure."""

    objects = NonDeletableQualityManager()

    grievance_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="quality_grievances",
    )
    category_config = models.ForeignKey(
        QualityCategoryConfig,
        on_delete=models.PROTECT,
        related_name="grievances",
    )
    source_channel = models.CharField(
        max_length=24,
        choices=GrievanceSourceChannel.choices,
        default=GrievanceSourceChannel.PORTAL_DIRECT,
    )
    source_portal_feedback = models.ForeignKey(
        "patients.PatientPortalFeedback",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_grievances",
    )
    patient = models.ForeignKey(
        "patients.Patient",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_grievances",
    )
    encounter = models.ForeignKey(
        "opd.Encounter",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_grievances",
    )
    admission = models.ForeignKey(
        "ipd.Admission",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_grievances",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_grievances",
    )
    subject = models.CharField(max_length=200)
    description = models.TextField()
    severity = models.CharField(
        max_length=24,
        choices=QualitySeverity.choices,
        default=QualitySeverity.MODERATE,
    )
    status = models.CharField(
        max_length=24,
        choices=GrievanceStatus.choices,
        default=GrievanceStatus.REGISTERED,
        db_index=True,
    )
    is_confidential = models.BooleanField(default=True)
    sla_due_at = models.DateTimeField()
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submitted_quality_grievances",
    )
    assigned_to_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_quality_grievances",
    )
    assigned_department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_quality_grievances",
    )
    assigned_at = models.DateTimeField(null=True, blank=True)
    resolution_summary = models.TextField(blank=True, default="")
    root_cause_summary = models.TextField(blank=True, default="")
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="resolved_quality_grievances",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="closed_quality_grievances",
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    closure_notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "qlt_grievances"
        ordering = ["-created_at", "id"]
        indexes = [
            models.Index(fields=["hospital", "status", "-created_at"], name="idx_qlt_grv_stat_crt"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~Q(subject="") & ~Q(description=""),
                name="ck_qlt_grv_nonblank",
            ),
            models.UniqueConstraint(
                fields=["source_portal_feedback"],
                condition=Q(source_portal_feedback__isnull=False),
                name="uq_qlt_grv_portal_feedback",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "QualityGrievance records cannot be hard-deleted (POL-11 / FR-QLT)."
        )


class QualityIncident(BaseUUIDModel):
    """Confidential clinical, medication & patient-safety incident lifecycle (FR-QLT)."""

    objects = NonDeletableQualityManager()

    incident_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="quality_incidents",
    )
    category_config = models.ForeignKey(
        QualityCategoryConfig,
        on_delete=models.PROTECT,
        related_name="incidents",
    )
    incident_domain = models.CharField(
        max_length=32,
        choices=IncidentDomain.choices,
        default=IncidentDomain.CLINICAL_SAFETY,
    )
    severity = models.CharField(
        max_length=24,
        choices=QualitySeverity.choices,
        default=QualitySeverity.MODERATE,
        db_index=True,
    )
    status = models.CharField(
        max_length=32,
        choices=IncidentStatus.choices,
        default=IncidentStatus.REPORTED,
        db_index=True,
    )
    is_confidential = models.BooleanField(default=True)
    occurred_at = models.DateTimeField()
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_incidents",
    )
    patient = models.ForeignKey(
        "patients.Patient",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_incidents",
    )
    encounter = models.ForeignKey(
        "opd.Encounter",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_incidents",
    )
    admission = models.ForeignKey(
        "ipd.Admission",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_incidents",
    )
    emergency_visit = models.ForeignKey(
        "emergency.EmergencyVisit",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_incidents",
    )
    icu_stay = models.ForeignKey(
        "icu.IcuStay",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_incidents",
    )
    ot_surgery = models.ForeignKey(
        "operation_theatre.OtSurgery",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_incidents",
    )
    maternity_episode = models.ForeignKey(
        "maternity.MaternityEpisode",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_incidents",
    )
    nursing_assessment = models.ForeignKey(
        "nursing.NursingAssessment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_incidents",
    )
    mar_record = models.ForeignKey(
        "nursing.MedicationAdministrationRecord",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_incidents",
    )
    prescription = models.ForeignKey(
        "prescriptions.Prescription",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_incidents",
    )
    medical_record = models.ForeignKey(
        "medical_records.MedicalRecordIndex",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_incidents",
    )
    pending_external_module = models.CharField(
        max_length=16,
        choices=PendingExternalModule.choices,
        blank=True,
        default=PendingExternalModule.NONE,
    )
    external_reference_code = models.CharField(max_length=80, blank=True, default="")
    title = models.CharField(max_length=200)
    description = models.TextField()
    immediate_containment_taken = models.TextField(blank=True, default="")
    harm_reached_patient = models.BooleanField(default=False)
    is_medication_related = models.BooleanField(default=False)
    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="reported_quality_incidents",
    )
    investigator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_quality_incidents",
    )
    assigned_at = models.DateTimeField(null=True, blank=True)
    root_cause_analysis = models.TextField(blank=True, default="")
    investigation_findings = models.TextField(blank=True, default="")
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_quality_incidents",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="closed_quality_incidents",
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    closure_summary = models.TextField(blank=True, default="")

    class Meta:
        db_table = "qlt_incidents"
        ordering = ["-occurred_at", "-created_at", "id"]
        indexes = [
            models.Index(fields=["hospital", "status", "-occurred_at"], name="idx_qlt_inc_stat_occ"),
            models.Index(fields=["hospital", "severity", "-occurred_at"], name="idx_qlt_inc_sev_occ"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~Q(title="") & ~Q(description=""),
                name="ck_qlt_inc_nonblank",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "QualityIncident records cannot be hard-deleted (POL-11 / FR-QLT)."
        )


class InfectionControlRecord(BaseUUIDModel):
    """Hospital infection surveillance, outbreak containment & exposure tracking (FR-QLT)."""

    objects = NonDeletableQualityManager()

    surveillance_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="infection_control_records",
    )
    category_config = models.ForeignKey(
        QualityCategoryConfig,
        on_delete=models.PROTECT,
        related_name="infection_records",
    )
    infection_type = models.CharField(
        max_length=32,
        choices=InfectionType.choices,
    )
    severity = models.CharField(
        max_length=24,
        choices=QualitySeverity.choices,
        default=QualitySeverity.MODERATE,
    )
    status = models.CharField(
        max_length=24,
        choices=InfectionControlStatus.choices,
        default=InfectionControlStatus.DETECTED,
        db_index=True,
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="infection_control_records",
    )
    patient = models.ForeignKey(
        "patients.Patient",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_infection_records",
    )
    admission = models.ForeignKey(
        "ipd.Admission",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_infection_records",
    )
    icu_stay = models.ForeignKey(
        "icu.IcuStay",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_infection_records",
    )
    ot_surgery = models.ForeignKey(
        "operation_theatre.OtSurgery",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_infection_records",
    )
    maternity_episode = models.ForeignKey(
        "maternity.MaternityEpisode",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_infection_records",
    )
    pending_external_module = models.CharField(
        max_length=16,
        choices=PendingExternalModule.choices,
        blank=True,
        default=PendingExternalModule.NONE,
    )
    external_reference_code = models.CharField(max_length=80, blank=True, default="")
    organism_or_exposure = models.CharField(max_length=160)
    clinical_or_unit_notes = models.TextField()
    isolation_required = models.BooleanField(default=False)
    outbreak_flag = models.BooleanField(default=False)
    detected_at = models.DateTimeField()
    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="reported_infection_records",
    )
    investigator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_infection_records",
    )
    containment_notes = models.TextField(blank=True, default="")
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="closed_infection_records",
    )
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "qlt_infection_control_records"
        ordering = ["-detected_at", "-created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(organism_or_exposure="") & ~Q(clinical_or_unit_notes=""),
                name="ck_qlt_inf_nonblank",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "InfectionControlRecord records cannot be hard-deleted (POL-11 / FR-QLT)."
        )


class QualityAuditTemplate(BaseUUIDModel):
    """Configurable hospital quality audit checklist definitions (FR-QLT)."""

    objects = NonDeletableQualityManager()

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="quality_audit_templates",
    )
    checklist_code = models.CharField(max_length=64)
    title = models.CharField(max_length=200)
    audit_domain = models.CharField(max_length=64)
    items = models.JSONField(default=list)
    is_hospital_approved = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_quality_audit_templates",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_quality_audit_templates",
    )

    class Meta:
        db_table = "qlt_audit_templates"
        ordering = ["checklist_code", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "checklist_code"],
                name="uq_qlt_aud_tpl_hosp_code",
            ),
            models.CheckConstraint(
                condition=~Q(checklist_code="") & ~Q(title="") & ~Q(audit_domain=""),
                name="ck_qlt_aud_tpl_nonblank",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "QualityAuditTemplate records cannot be hard-deleted (POL-11 / FR-QLT)."
        )


class QualityAuditRun(BaseUUIDModel):
    """Completed department/unit quality audit checklist execution & compliance score."""

    objects = NonDeletableQualityManager()

    audit_run_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="quality_audit_runs",
    )
    template = models.ForeignKey(
        QualityAuditTemplate,
        on_delete=models.PROTECT,
        related_name="runs",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="quality_audit_runs",
    )
    icu_stay = models.ForeignKey(
        "icu.IcuStay",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_audit_runs",
    )
    ot_surgery = models.ForeignKey(
        "operation_theatre.OtSurgery",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_audit_runs",
    )
    maternity_episode = models.ForeignKey(
        "maternity.MaternityEpisode",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_audit_runs",
    )
    medical_record = models.ForeignKey(
        "medical_records.MedicalRecordIndex",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_audit_runs",
    )
    template_snapshot = models.JSONField(default=dict, blank=True)
    responses = models.JSONField(default=list)
    score_percent = models.DecimalField(max_digits=5, decimal_places=2)
    non_compliant_count = models.PositiveIntegerField(default=0)
    critical_failure_count = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=24,
        choices=AuditChecklistStatus.choices,
        default=AuditChecklistStatus.COMPLETED,
    )
    findings_summary = models.TextField(blank=True, default="")
    audited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="conducted_quality_audit_runs",
    )
    audited_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "qlt_audit_runs"
        ordering = ["-audited_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(score_percent__gte=0) & Q(score_percent__lte=100),
                name="ck_qlt_aud_run_score_0_100",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "QualityAuditRun records cannot be hard-deleted (POL-11 / FR-QLT)."
        )


class QualityCapaAction(BaseUUIDModel):
    """Corrective & Preventive Action (CAPA) linked to incident, infection, or audit run."""

    objects = NonDeletableQualityManager()

    capa_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="quality_capas",
    )
    grievance = models.ForeignKey(
        QualityGrievance,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="capa_actions",
    )
    incident = models.ForeignKey(
        QualityIncident,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="capa_actions",
    )
    infection_record = models.ForeignKey(
        InfectionControlRecord,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="capa_actions",
    )
    audit_run = models.ForeignKey(
        QualityAuditRun,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="capa_actions",
    )
    action_type = models.CharField(
        max_length=20,
        choices=CapaActionType.choices,
        default=CapaActionType.CORRECTIVE,
    )
    title = models.CharField(max_length=200)
    action_plan = models.TextField()
    owner_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_quality_capas",
    )
    target_department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="quality_capas",
    )
    due_date = models.DateField()
    status = models.CharField(
        max_length=24,
        choices=CapaStatus.choices,
        default=CapaStatus.OPEN,
        db_index=True,
    )
    implementation_notes = models.TextField(blank=True, default="")
    implemented_at = models.DateTimeField(null=True, blank=True)
    verification_notes = models.TextField(blank=True, default="")
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="verified_quality_capas",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_quality_capas",
    )

    class Meta:
        db_table = "qlt_capa_actions"
        ordering = ["due_date", "-created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(title="") & ~Q(action_plan=""),
                name="ck_qlt_capa_nonblank",
            ),
            models.CheckConstraint(
                condition=(
                    Q(grievance__isnull=False)
                    | Q(incident__isnull=False)
                    | Q(infection_record__isnull=False)
                    | Q(audit_run__isnull=False)
                ),
                name="ck_qlt_capa_requires_parent",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "QualityCapaAction records cannot be hard-deleted (POL-11 / FR-QLT)."
        )


class QualityStatusHistory(models.Model):
    """Append-only immutable audit history across grievances, incidents, infections & CAPAs."""

    objects = AppendOnlyQualityManager()

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="quality_status_history",
    )
    entity_type = models.CharField(max_length=48, db_index=True)
    entity_id = models.UUIDField(db_index=True)
    from_status = models.CharField(max_length=32, blank=True, default="")
    to_status = models.CharField(max_length=32)
    action_code = models.CharField(max_length=64)
    actor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="quality_history_entries",
    )
    actor_role_code = models.CharField(max_length=16, blank=True, default="")
    assigned_to_user_id = models.UUIDField(null=True, blank=True)
    reason_or_notes = models.TextField(blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        db_table = "qlt_status_history"
        ordering = ["occurred_at", "id"]
        indexes = [
            models.Index(fields=["entity_type", "entity_id", "occurred_at"], name="idx_qlt_hist_ent"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError(
                "QualityStatusHistory records are append-only immutable history (POL-11 / FR-QLT)."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "QualityStatusHistory records cannot be hard-deleted (POL-11 / FR-QLT)."
        )


class ImmutableMeasurementModel(models.Model):
    """Revisions and corrections create new rows; historic evidence is retained."""
    objects = AppendOnlyQualityManager()
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(default=timezone.now)
    class Meta:
        abstract = True
    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Measurement evidence is immutable; create a revision or correction.")
        return super().save(*args, **kwargs)
    def delete(self, *args, **kwargs):
        raise PermissionError("Measurement evidence cannot be deleted.")


class QualityMeasurementDefinition(ImmutableMeasurementModel):
    hospital = models.ForeignKey(HospitalProfile, on_delete=models.PROTECT)
    department = models.ForeignKey(Department, on_delete=models.PROTECT)
    code = models.SlugField(max_length=64)
    version = models.PositiveIntegerField(default=1)
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    unit = models.CharField(max_length=40)
    target_kind = models.CharField(max_length=12, choices=[('none','No target'),('minimum','Minimum'),('maximum','Maximum'),('range','Range')], default='none')
    lower_target = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    upper_target = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    is_synthetic = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    class Meta:
        ordering = ['code', '-version']
        constraints = [models.UniqueConstraint(fields=['hospital','department','code','version'], name='uq_qlt_measure_version')]


class QualityMeasurementApproval(ImmutableMeasurementModel):
    definition = models.OneToOneField(QualityMeasurementDefinition, on_delete=models.PROTECT, related_name='approval')
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reference = models.CharField(max_length=500)
    rationale = models.TextField()


class QualityMeasurementEntry(ImmutableMeasurementModel):
    definition = models.ForeignKey(QualityMeasurementDefinition, on_delete=models.PROTECT, related_name='entries')
    measured_on = models.DateField()
    value = models.DecimalField(max_digits=18, decimal_places=4)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    supersedes = models.OneToOneField('self', on_delete=models.PROTECT, null=True, blank=True, related_name='correction')
    class Meta:
        ordering = ['measured_on', 'created_at']
