from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.administration.models import Department, HospitalProfile
from apps.common.models import BaseUUIDModel
from apps.opd.models import Encounter
from apps.patients.models import Patient, PatientConsent


class NonDeletableMrdQuerySet(models.QuerySet):
    """Block bulk hard deletion on FR-MRD medical records (POL-11)."""

    def delete(self):
        raise PermissionError(
            f"{self.model.__name__} records cannot be hard-deleted (POL-11 / FR-MRD)."
        )


class NonDeletableMrdManager(models.Manager):
    def get_queryset(self):
        return NonDeletableMrdQuerySet(self.model, using=self._db)


class AppendOnlyMrdQuerySet(NonDeletableMrdQuerySet):
    """Block both bulk updates and deletes on append-only MRD audit/amendment logs."""

    def update(self, **kwargs):
        raise PermissionError(
            f"{self.model.__name__} records are append-only and cannot be updated (POL-11 / FR-MRD)."
        )


class AppendOnlyMrdManager(models.Manager):
    def get_queryset(self):
        return AppendOnlyMrdQuerySet(self.model, using=self._db)


class MrdRecordSourceType(models.TextChoices):
    OPD_ENCOUNTER = "opd_encounter", "OPD Encounter Record"
    IPD_ADMISSION = "ipd_admission", "IPD Admission Chart"
    ER_VISIT = "er_visit", "Emergency / Casualty Record"
    PATIENT_DOSSIER = "patient_dossier", "Master Patient Dossier"
    HISTORICAL_SCAN = "historical_scan", "Historical Archived Chart"


class MrdRecordStatus(models.TextChoices):
    ACTIVE_INCOMPLETE = "active_incomplete", "Active / Incomplete"
    PENDING_VERIFICATION = "pending_verification", "Pending MRD Verification"
    VERIFIED_COMPLETE = "verified_complete", "Verified Complete"
    RELEASED = "released", "Released Copy Issued"
    ARCHIVED = "archived", "Archived Under Retention Policy"
    RETENTION_HOLD = "retention_hold", "Retention / Legal Hold"


class MrdCompletenessStatus(models.TextChoices):
    INCOMPLETE = "incomplete", "Incomplete"
    PARTIALLY_COMPLETE = "partially_complete", "Partially Complete"
    COMPLETE = "complete", "Complete"


class DischargeTrackingStatus(models.TextChoices):
    NOT_APPLICABLE = "not_applicable", "Not Applicable (Outpatient / Dossier)"
    PENDING_DISCHARGE = "pending_discharge", "Active Inpatient / Pending Clinical Discharge"
    AWAITING_CHART_ASSEMBLY = "awaiting_chart_assembly", "Discharged / Awaiting Chart Assembly"
    DEFICIENCY_FLAGGED = "deficiency_flagged", "Deficiency Flagged by MRD"
    COMPLETE_VERIFIED = "complete_verified", "Discharge Record Complete & Verified"


class MrdDocumentCategory(models.TextChoices):
    DISCHARGE_SUMMARY = "discharge_summary", "Discharge Summary"
    OPD_CASE_SHEET = "opd_case_sheet", "OPD Case Sheet"
    IPD_CASE_FILE = "ipd_case_file", "Inpatient Case File"
    CONSENT_FORM = "consent_form", "Signed Consent Form"
    INVESTIGATION_REPORT = "investigation_report", "Diagnostic Investigation Report"
    MLC_RECORD = "mlc_record", "Medico-Legal (MLC) Record"
    BIRTH_SUMMARY = "birth_summary", "Birth / Newborn Record"
    DEATH_SUMMARY = "death_summary", "Death Summary / Cause Documentation"
    REFERRAL_LETTER = "referral_letter", "Referral / Transfer Letter"
    EXTERNAL_SCAN = "external_scan", "External Scanned Document"
    OTHER = "other", "Other Clinical Record"


class MrdDocumentStorageStatus(models.TextChoices):
    CANONICAL_LINK_ONLY = "canonical_link_only", "Canonical Clinical Reference Only"
    PENDING_DOCUMENT_SERVICE = "pending_document_service", "Pending DocumentFile Service"
    STORED_EXTERNAL = "stored_external", "Stored in Authorized DocumentFile Service"
    REJECTED = "rejected", "Rejected"


class MrdRequestPurpose(models.TextChoices):
    PATIENT_COPY = "patient_copy", "Patient / Authorized Guardian Copy"
    INSURANCE_CLAIM = "insurance_claim", "Insurance / TPA Claim Verification"
    MEDICOLEGAL = "medicolegal", "Medico-Legal / Court Authority"
    REFERRAL_TRANSFER = "referral_transfer", "Clinical Referral / Transfer"
    CLINICAL_REVIEW = "clinical_review", "Internal Clinical Review"
    INTERNAL_AUDIT = "internal_audit", "Internal Quality / Compliance Audit"


class MrdRequestScope(models.TextChoices):
    FULL_RECORD = "full_record", "Complete Indexed Record"
    DISCHARGE_SUMMARY = "discharge_summary", "Discharge Summary"
    CLINICAL_NOTES = "clinical_notes", "Clinical Notes & Diagnoses"
    DIAGNOSTIC_REPORTS = "diagnostic_reports", "Released Diagnostic Summaries"
    ADMISSION_SUMMARY = "admission_summary", "Admission & Course Summary"


class MrdRequestStatus(models.TextChoices):
    SUBMITTED = "submitted", "Submitted"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    RELEASED = "released", "Released"
    CANCELLED = "cancelled", "Cancelled"


class MrdCompletenessDecision(models.TextChoices):
    INCOMPLETE = "incomplete", "Incomplete / Deficiencies Found"
    COMPLETE = "complete", "Complete"
    WAIVED_WITH_NOTE = "waived_with_note", "Exception Noted by MRD"


class MrdAccessType(models.TextChoices):
    INDEX_SEARCH = "index_search", "Index Search"
    RECORD_VIEW = "record_view", "Record Detail View"
    DOCUMENT_VIEW = "document_view", "Document Classification View"
    DOCUMENT_DOWNLOAD = "document_download", "Private Document Download"
    UPLOAD_ATTEMPT = "upload_attempt", "Scanned Upload Attempt"
    REQUEST_CREATE = "request_create", "Record Request Submitted"
    REQUEST_APPROVE = "request_approve", "Record Request Decided"
    REQUEST_RELEASE = "request_release", "Authorized Record Release"
    RECORD_EXPORT = "record_export", "Official Record Export"
    COMPLETENESS_CHECK = "completeness_check", "Completeness Check"
    AMENDMENT_CREATE = "amendment_create", "Immutable Amendment Recorded"
    RETENTION_ASSIGN = "retention_assign", "Retention / Legal Hold Action"
    MORTUARY_CLEARANCE = "mortuary_clearance", "Mortuary Clearance Action"


class MrdMortuaryClearanceStatus(models.TextChoices):
    PENDING_REVIEW = "pending_review", "Pending MRD Review"
    BLOCKED = "blocked", "Blocked Pending Documentation / Verification"
    CLEARED = "cleared", "Cleared by MRD for FR-MOR Handoff"
    REVOKED = "revoked", "Revoked / Superseded"


class MrdRetentionPolicy(BaseUUIDModel):
    """Hospital-configured record retention rule; MRD never hardcodes statutory durations."""

    objects = NonDeletableMrdManager()

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="mrd_retention_policies",
    )
    policy_code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    record_category = models.CharField(
        max_length=24, choices=MrdRecordSourceType.choices
    )
    retention_years = models.PositiveSmallIntegerField()
    policy_basis = models.CharField(max_length=240)
    requires_legal_hold_review = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="approved_mrd_retention_policies",
    )
    approved_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_mrd_retention_policies",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_mrd_retention_policies",
    )

    class Meta:
        db_table = "mrd_retention_policies"
        ordering = ["policy_code", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "policy_code"],
                name="uq_mrd_retention_hospital_code",
            ),
            models.CheckConstraint(
                condition=Q(retention_years__gte=1),
                name="ck_mrd_retention_years_pos",
            ),
            models.CheckConstraint(
                condition=~Q(policy_code="") & ~Q(name="") & ~Q(policy_basis=""),
                name="ck_mrd_retention_nonblank",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "MrdRetentionPolicy records cannot be hard-deleted (POL-11 / FR-MRD)."
        )

    def __str__(self) -> str:
        return f"{self.policy_code} ({self.retention_years}y)"


class MedicalRecordIndex(BaseUUIDModel):
    """Central FR-MRD medical record index anchored on canonical Patient/Encounter/Admission."""

    objects = NonDeletableMrdManager()

    record_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="mrd_records",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="mrd_records",
    )
    encounter = models.ForeignKey(
        Encounter,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_records",
    )
    admission = models.ForeignKey(
        "ipd.Admission",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_records",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_records",
    )
    record_source_type = models.CharField(
        max_length=24, choices=MrdRecordSourceType.choices
    )
    record_status = models.CharField(
        max_length=24,
        choices=MrdRecordStatus.choices,
        default=MrdRecordStatus.ACTIVE_INCOMPLETE,
    )
    completeness_status = models.CharField(
        max_length=24,
        choices=MrdCompletenessStatus.choices,
        default=MrdCompletenessStatus.INCOMPLETE,
    )
    discharge_tracking_status = models.CharField(
        max_length=32,
        choices=DischargeTrackingStatus.choices,
        default=DischargeTrackingStatus.NOT_APPLICABLE,
    )
    completeness_notes = models.TextField(blank=True, default="")
    retention_policy = models.ForeignKey(
        MrdRetentionPolicy,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="indexed_records",
    )
    retention_until = models.DateField(null=True, blank=True)
    is_legal_hold = models.BooleanField(default=False)
    legal_hold_reason = models.CharField(max_length=300, blank=True, default="")
    legal_hold_set_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_legal_holds_set",
    )
    legal_hold_set_at = models.DateTimeField(null=True, blank=True)
    is_mlc = models.BooleanField(default=False)
    mlc_number = models.CharField(max_length=60, blank=True, default="")
    storage_location_label = models.CharField(max_length=120, blank=True, default="")
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_archived_records",
    )
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_mrd_records",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_mrd_records",
    )

    class Meta:
        db_table = "mrd_record_index"
        ordering = ["-created_at", "id"]
        indexes = [
            models.Index(fields=["patient", "record_status"], name="idx_mrd_pat_status"),
            models.Index(fields=["department", "record_status"], name="idx_mrd_dept_status"),
            models.Index(
                fields=["discharge_tracking_status", "completeness_status"],
                name="idx_mrd_disch_comp",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["encounter"],
                condition=Q(encounter__isnull=False),
                name="uq_mrd_index_encounter",
            ),
            models.UniqueConstraint(
                fields=["admission"],
                condition=Q(admission__isnull=False),
                name="uq_mrd_index_admission",
            ),
            models.CheckConstraint(
                condition=Q(is_legal_hold=False) | ~Q(legal_hold_reason=""),
                name="ck_mrd_index_legal_hold_reason",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="ck_mrd_index_version_pos",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "MedicalRecordIndex records cannot be hard-deleted (POL-11 / FR-MRD)."
        )

    def __str__(self) -> str:
        return f"{self.record_number} ({self.record_status})"


class MrdDocumentRecord(BaseUUIDModel):
    """Classified MRD document metadata & pending Developer A DocumentFile linkage."""

    objects = NonDeletableMrdManager()

    document_number = models.CharField(max_length=40, unique=True)
    record = models.ForeignKey(
        MedicalRecordIndex,
        on_delete=models.PROTECT,
        related_name="documents",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="mrd_documents",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_documents",
    )
    document_category = models.CharField(
        max_length=32, choices=MrdDocumentCategory.choices
    )
    title = models.CharField(max_length=200)
    classification_tags = models.JSONField(default=list, blank=True)
    source_reference_type = models.CharField(max_length=60, blank=True, default="")
    source_reference_id = models.UUIDField(null=True, blank=True)
    document_file_id = models.UUIDField(null=True, blank=True)
    storage_status = models.CharField(
        max_length=32,
        choices=MrdDocumentStorageStatus.choices,
        default=MrdDocumentStorageStatus.CANONICAL_LINK_ONLY,
    )
    original_filename = models.CharField(max_length=180, blank=True, default="")
    mime_type = models.CharField(max_length=80, blank=True, default="")
    file_size_bytes = models.BigIntegerField(null=True, blank=True)
    sha256_checksum = models.CharField(max_length=64, blank=True, default="")
    is_confidential = models.BooleanField(default=False)
    classified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="classified_mrd_documents",
    )
    classified_at = models.DateTimeField(default=timezone.now)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "mrd_document_records"
        ordering = ["-classified_at", "id"]
        indexes = [
            models.Index(
                fields=["record", "document_category"],
                name="idx_mrd_doc_rec_cat",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~Q(title=""),
                name="ck_mrd_doc_title_nonblank",
            ),
            models.CheckConstraint(
                condition=Q(file_size_bytes__isnull=True) | Q(file_size_bytes__gt=0),
                name="ck_mrd_doc_size_pos",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "MrdDocumentRecord records cannot be hard-deleted (POL-11 / FR-MRD)."
        )


class MrdRecordRequest(BaseUUIDModel):
    """Formal medical record copy/release request with auditable approval & export."""

    objects = NonDeletableMrdManager()

    request_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="mrd_requests",
    )
    record = models.ForeignKey(
        MedicalRecordIndex,
        on_delete=models.PROTECT,
        related_name="release_requests",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="mrd_requests",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_requests",
    )
    requester_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="submitted_mrd_requests",
    )
    requester_name = models.CharField(max_length=160)
    requester_type = models.CharField(
        max_length=32, choices=MrdRequestPurpose.choices
    )
    requested_scope = models.CharField(
        max_length=32,
        choices=MrdRequestScope.choices,
        default=MrdRequestScope.FULL_RECORD,
    )
    justification = models.TextField()
    consent_record = models.ForeignKey(
        PatientConsent,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_requests",
    )
    identity_verified = models.BooleanField(default=False)
    authority_verified = models.BooleanField(default=False)
    status = models.CharField(
        max_length=20,
        choices=MrdRequestStatus.choices,
        default=MrdRequestStatus.SUBMITTED,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_mrd_requests",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    decision_notes = models.TextField(blank=True, default="")
    released_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="released_mrd_requests",
    )
    released_at = models.DateTimeField(null=True, blank=True)
    release_notes = models.TextField(blank=True, default="")
    export_count = models.PositiveIntegerField(default=0)
    last_exported_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_mrd_requests",
    )

    class Meta:
        db_table = "mrd_record_requests"
        ordering = ["-created_at", "id"]
        indexes = [
            models.Index(fields=["record", "status"], name="idx_mrd_req_rec_status"),
            models.Index(fields=["patient", "status"], name="idx_mrd_req_pat_status"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~Q(requester_name="") & ~Q(justification=""),
                name="ck_mrd_req_nonblank",
            ),
            models.CheckConstraint(
                condition=~Q(status="released")
                | (
                    Q(released_by__isnull=False)
                    & Q(released_at__isnull=False)
                    & Q(identity_verified=True)
                    & Q(authority_verified=True)
                ),
                name="ck_mrd_req_released_meta",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "MrdRecordRequest records cannot be hard-deleted (POL-11 / FR-MRD)."
        )


class MrdCompletenessCheck(BaseUUIDModel):
    """Immutable snapshot of record & discharge completeness verification."""

    objects = AppendOnlyMrdManager()

    check_number = models.CharField(max_length=40, unique=True)
    record = models.ForeignKey(
        MedicalRecordIndex,
        on_delete=models.PROTECT,
        related_name="completeness_checks",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="mrd_completeness_checks",
    )
    decision = models.CharField(
        max_length=24, choices=MrdCompletenessDecision.choices
    )
    checklist_snapshot = models.JSONField(default=dict)
    missing_items = models.JSONField(default=list)
    deficiency_notes = models.TextField(blank=True, default="")
    discharge_summary_present = models.BooleanField(default=False)
    discharge_summary_finalized = models.BooleanField(default=False)
    checked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="performed_mrd_completeness_checks",
    )
    checked_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "mrd_completeness_checks"
        ordering = ["-checked_at", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError(
                "MrdCompletenessCheck records are append-only and cannot be modified (POL-11 / FR-MRD)."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "MrdCompletenessCheck records cannot be hard-deleted (POL-11 / FR-MRD)."
        )


class MrdRecordAmendment(BaseUUIDModel):
    """Append-only immutable amendment log for FR-MRD record corrections."""

    objects = AppendOnlyMrdManager()

    amendment_number = models.CharField(max_length=40, unique=True)
    record = models.ForeignKey(
        MedicalRecordIndex,
        on_delete=models.PROTECT,
        related_name="amendments",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="mrd_amendments",
    )
    version_number = models.PositiveIntegerField()
    amendment_reason = models.TextField()
    previous_snapshot = models.JSONField(default=dict)
    new_snapshot = models.JSONField(default=dict)
    emr_note_version = models.ForeignKey(
        "emr.ClinicalNoteVersion",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_amendment_links",
    )
    amended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="mrd_amendments_authored",
    )
    amended_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "mrd_record_amendments"
        ordering = ["version_number", "amended_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["record", "version_number"],
                name="uq_mrd_amendment_rec_ver",
            ),
            models.CheckConstraint(
                condition=Q(version_number__gte=1) & ~Q(amendment_reason=""),
                name="ck_mrd_amendment_meta",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError(
                "MrdRecordAmendment records are append-only and cannot be modified (POL-11 / FR-MRD)."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "MrdRecordAmendment records cannot be hard-deleted (POL-11 / FR-MRD)."
        )


class MrdAccessAuditLog(BaseUUIDModel):
    """Append-only MRD record access, download, release, and export audit log."""

    objects = AppendOnlyMrdManager()

    hospital = models.ForeignKey(
        "administration.HospitalProfile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_access_audit_logs",
    )
    record = models.ForeignKey(
        MedicalRecordIndex,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="access_logs",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_access_logs",
    )
    actor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="mrd_access_logs",
    )
    actor_role_code = models.CharField(max_length=50)
    workspace_slug = models.CharField(max_length=60)
    access_type = models.CharField(max_length=32, choices=MrdAccessType.choices)
    outcome = models.CharField(max_length=20, default="success")
    details = models.JSONField(default=dict, blank=True)
    accessed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "mrd_access_audit_logs"
        ordering = ["-accessed_at", "id"]
        indexes = [
            models.Index(
                fields=["record", "accessed_at"],
                name="idx_mrd_acc_rec_time",
            ),
            models.Index(
                fields=["patient", "accessed_at"],
                name="idx_mrd_acc_pat_time",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError(
                "MrdAccessAuditLog records are append-only and cannot be modified (POL-11 / FR-MRD)."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "MrdAccessAuditLog records cannot be hard-deleted (POL-11 / FR-MRD)."
        )


class MrdMortuaryClearance(BaseUUIDModel):
    """Pre-mortuary record & death documentation clearance contract for Developer D FR-MOR."""

    objects = NonDeletableMrdManager()

    clearance_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="mrd_mortuary_clearances",
    )
    record = models.ForeignKey(
        MedicalRecordIndex,
        on_delete=models.PROTECT,
        related_name="mortuary_clearances",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="mrd_mortuary_clearances",
    )
    encounter = models.ForeignKey(
        Encounter,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_mortuary_clearances",
    )
    admission = models.ForeignKey(
        "ipd.Admission",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_mortuary_clearances",
    )
    emergency_visit = models.ForeignKey(
        "emergency.EmergencyVisit",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mrd_mortuary_clearances",
    )
    clearance_status = models.CharField(
        max_length=24,
        choices=MrdMortuaryClearanceStatus.choices,
        default=MrdMortuaryClearanceStatus.PENDING_REVIEW,
    )
    blocking_reasons = models.JSONField(default=list, blank=True)
    death_documentation_verified = models.BooleanField(default=False)
    identity_verified = models.BooleanField(default=False)
    mlc_clearance_verified = models.BooleanField(default=False)
    clearance_notes = models.TextField(blank=True, default="")
    cleared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cleared_mrd_mortuary_records",
    )
    cleared_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_mrd_mortuary_clearances",
    )

    class Meta:
        db_table = "mrd_mortuary_clearances"
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["record"],
                condition=Q(
                    clearance_status__in=[
                        MrdMortuaryClearanceStatus.PENDING_REVIEW,
                        MrdMortuaryClearanceStatus.BLOCKED,
                        MrdMortuaryClearanceStatus.CLEARED,
                    ]
                ),
                name="uq_mrd_mortuary_active_record",
            ),
            models.CheckConstraint(
                condition=~Q(clearance_status=MrdMortuaryClearanceStatus.CLEARED)
                | (
                    Q(cleared_by__isnull=False)
                    & Q(cleared_at__isnull=False)
                    & Q(death_documentation_verified=True)
                    & Q(identity_verified=True)
                ),
                name="ck_mrd_mortuary_cleared_meta",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "MrdMortuaryClearance records cannot be hard-deleted (POL-11 / FR-MRD)."
        )
