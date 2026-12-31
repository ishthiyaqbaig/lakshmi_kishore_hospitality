import uuid

from django.conf import settings
from django.db import models


class AuditOutcome(models.TextChoices):
    SUCCESS = "success", "Success"
    DENIED = "denied", "Denied"
    FAILURE = "failure", "Failure"


class AppendOnlyAuditQuerySet(models.QuerySet):
    """Prevent bulk update or delete on append-only audit records via ORM."""

    def update(self, **kwargs):
        raise PermissionError("AuditEvent records are append-only and cannot be updated.")

    def delete(self):
        raise PermissionError("AuditEvent records are append-only and cannot be deleted.")


class AuditEventManager(models.Manager):
    def get_queryset(self):
        return AppendOnlyAuditQuerySet(self.model, using=self._db)


class AuditEvent(models.Model):
    """Append-only audit event ledger (modifications and deletions blocked)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_time = models.DateTimeField(auto_now_add=True, db_index=True)
    actor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="audit_events",
    )
    actor_role_code = models.CharField(max_length=50, blank=True, default="")
    action = models.CharField(max_length=80)
    module_code = models.CharField(max_length=50, db_index=True)
    resource_type = models.CharField(max_length=80)
    resource_id = models.UUIDField(null=True, blank=True)
    hospital_id = models.UUIDField(null=True, blank=True, db_index=True)
    department_id = models.UUIDField(null=True, blank=True, db_index=True)
    patient_id = models.UUIDField(null=True, blank=True, db_index=True)
    outcome = models.CharField(
        max_length=20, choices=AuditOutcome.choices, default=AuditOutcome.SUCCESS
    )
    reason = models.TextField(blank=True, default="")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=500, blank=True, default="")
    request_id = models.UUIDField(null=True, blank=True, db_index=True)
    correlation_id = models.UUIDField(null=True, blank=True, db_index=True)
    before_snapshot = models.JSONField(null=True, blank=True)
    after_snapshot = models.JSONField(null=True, blank=True)
    source_system = models.CharField(max_length=60, default="nextcare")

    objects = AuditEventManager()

    class Meta:
        db_table = "audit_events"
        indexes = [
            models.Index(fields=["resource_type", "resource_id"], name="idx_audit_resource"),
            models.Index(fields=["module_code", "event_time"], name="idx_audit_mod_time"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("AuditEvent records are append-only and cannot be modified.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("AuditEvent records are append-only and cannot be deleted.")


class SystemBackupStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    RUNNING = "running", "Running"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"


class SystemBackupRun(models.Model):
    """Execution history for encrypted FR-SYS backup artifacts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    idempotency_key = models.CharField(max_length=180, unique=True)
    trigger = models.CharField(max_length=16, choices=(("manual", "Manual"), ("scheduled", "Scheduled")))
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="system_backup_runs"
    )
    status = models.CharField(max_length=16, choices=SystemBackupStatus.choices, default=SystemBackupStatus.QUEUED)
    storage_alias = models.CharField(max_length=80, blank=True, default="")
    object_name = models.CharField(max_length=500, blank=True, default="")
    source_database = models.CharField(max_length=128, blank=True, default="")
    byte_size = models.PositiveBigIntegerField(null=True, blank=True)
    sha256 = models.CharField(max_length=64, blank=True, default="")
    authentication_tag = models.CharField(max_length=64, blank=True, default="")
    document_manifest = models.JSONField(default=list, blank=True)
    retention_expires_at = models.DateTimeField(null=True, blank=True)
    last_verified_at = models.DateTimeField(null=True, blank=True)
    verification_status = models.CharField(max_length=16, blank=True, default="pending")
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    failure_code = models.CharField(max_length=80, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "sys_backup_runs"
        ordering = ["-created_at", "id"]
        indexes = [models.Index(fields=["status", "created_at"], name="idx_sys_backup_status")]


class SystemBackupSchedule(models.Model):
    """Explicit operator-configured recurring backup schedule; no retention deletes."""

    schedule_key = models.CharField(max_length=40, unique=True, default="default")
    enabled = models.BooleanField(default=False)
    interval_seconds = models.PositiveIntegerField(null=True, blank=True)
    retention_days = models.PositiveIntegerField(null=True, blank=True)
    next_run_at = models.DateTimeField(null=True, blank=True)
    configured_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="system_backup_schedules"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "sys_backup_schedules"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(enabled=False)
                | models.Q(interval_seconds__gte=60, interval_seconds__isnull=False),
                name="ck_sys_backup_schedule_interval",
            ),
            models.CheckConstraint(
                condition=models.Q(retention_days__isnull=True) | models.Q(retention_days__gte=1),
                name="ck_sys_backup_schedule_retention",
            ),
        ]


class SystemRestoreStatus(models.TextChoices):
    PENDING_APPROVAL = "pending_approval", "Pending Approval"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    RUNNING = "running", "Running"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"


class SystemRestoreRequest(models.Model):
    """Two-person controlled restore request and execution evidence."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    idempotency_key = models.CharField(max_length=180, unique=True)
    backup = models.ForeignKey(SystemBackupRun, on_delete=models.PROTECT, related_name="restore_requests")
    target_key = models.CharField(max_length=100)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="system_restore_requests"
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="system_restore_approvals",
    )
    status = models.CharField(
        max_length=24, choices=SystemRestoreStatus.choices, default=SystemRestoreStatus.PENDING_APPROVAL
    )
    approval_reason = models.CharField(max_length=500, blank=True, default="")
    requested_at = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    verification_evidence = models.JSONField(default=dict, blank=True)
    failure_code = models.CharField(max_length=80, blank=True, default="")

    class Meta:
        db_table = "sys_restore_requests"
        ordering = ["-requested_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(approved_by__isnull=True)
                | ~models.Q(approved_by=models.F("requested_by")),
                name="ck_sys_restore_separate_approver",
            )
        ]
        indexes = [models.Index(fields=["status", "requested_at"], name="idx_sys_restore_status")]



class ComplianceEvidenceStatus(models.TextChoices):
    REGISTERED = "registered", "Registered"
    VERIFIED = "verified", "Verified"
    DISPOSAL_REQUESTED = "disposal_requested", "Disposal Requested"
    DISPOSED = "disposed", "Disposed"


class NonDeletableComplianceQuerySet(models.QuerySet):
    def delete(self):
        raise PermissionError("ComplianceEvidenceRecord records cannot be hard-deleted.")


class NonDeletableComplianceManager(models.Manager):
    def get_queryset(self):
        return NonDeletableComplianceQuerySet(self.model, using=self._db)


class ComplianceEvidenceRecord(models.Model):
    """Security and compliance evidence register with gated retention/disposal workflow."""

    objects = NonDeletableComplianceManager()

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey(
        "administration.HospitalProfile",
        on_delete=models.PROTECT,
        related_name="compliance_evidence_records",
    )
    evidence_number = models.CharField(max_length=40, unique=True)
    title = models.CharField(max_length=200)
    category = models.CharField(max_length=40, default="security")
    source_module = models.CharField(max_length=30, default="FR-SYS")
    source_reference = models.CharField(max_length=160, blank=True, default="")
    owner_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_compliance_evidence",
    )
    status = models.CharField(
        max_length=30,
        choices=ComplianceEvidenceStatus.choices,
        default=ComplianceEvidenceStatus.REGISTERED,
    )
    retention_policy_code = models.CharField(max_length=60, blank=True, default="")
    retention_days = models.PositiveIntegerField(null=True, blank=True)
    retention_expires_at = models.DateTimeField(null=True, blank=True)
    disposal_reason = models.TextField(blank=True, default="")
    disposal_requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="compliance_disposals_requested",
    )
    disposal_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="compliance_disposals_approved",
    )
    disposed_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="compliance_evidence_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "audit_compliance_evidence"
        ordering = ["-created_at", "id"]
        indexes = [
            models.Index(fields=["hospital", "status"], name="idx_cmp_ev_hosp_status"),
            models.Index(fields=["hospital", "category"], name="idx_cmp_ev_hosp_cat"),
        ]
