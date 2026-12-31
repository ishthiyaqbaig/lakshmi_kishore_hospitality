import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class NotificationPriority(models.TextChoices):
    NORMAL = "normal", "Normal"
    HIGH = "high", "High"
    URGENT = "urgent", "Urgent"


class Notification(models.Model):
    """Durable recipient-scoped in-app notification without clinical/PHI payloads."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    event_key = models.CharField(max_length=180)
    event_type = models.CharField(max_length=100, db_index=True)
    module_code = models.CharField(max_length=50, blank=True, default="")
    resource_type = models.CharField(max_length=80)
    resource_id = models.UUIDField(null=True, blank=True)
    workspace_slug = models.CharField(
        max_length=60, blank=True, default="", db_index=True
    )
    department_id = models.UUIDField(null=True, blank=True, db_index=True)
    title = models.CharField(max_length=160)
    message = models.CharField(max_length=400)
    priority = models.CharField(
        max_length=20,
        choices=NotificationPriority.choices,
        default=NotificationPriority.NORMAL,
    )
    action_path = models.CharField(max_length=200, blank=True, default="")
    correlation_id = models.UUIDField(null=True, blank=True, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_notifications",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        db_table = "notifications"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["recipient_user", "read_at", "-created_at"],
                name="idx_notif_recip_read_crt",
            ),
            models.Index(
                fields=["recipient_user", "workspace_slug", "-created_at"],
                name="idx_notif_recip_ws_crt",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["recipient_user", "event_key"],
                name="uq_notif_recipient_event_key",
            ),
            models.CheckConstraint(
                condition=~Q(event_key="") & ~Q(title="") & ~Q(message=""),
                name="chk_notif_non_empty",
            ),
        ]

    @property
    def is_read(self) -> bool:
        return self.read_at is not None

    def __str__(self) -> str:
        return f"{self.event_type} -> {self.recipient_user_id} ({self.event_key})"


class NonDeletableComQuerySet(models.QuerySet):
    """Block bulk physical deletion of FR-COM communication audit logs & templates (POL-11)."""

    def delete(self):
        raise PermissionError(
            f"{self.model.__name__} records cannot be hard-deleted (POL-11 / FR-COM)."
        )


class NonDeletableComManager(models.Manager):
    def get_queryset(self):
        return NonDeletableComQuerySet(self.model, using=self._db)


class CommunicationChannel(models.TextChoices):
    IN_APP = "in_app", "In-App Notification"
    SMS = "sms", "SMS Gateway"
    EMAIL = "email", "Email Gateway"
    WHATSAPP = "whatsapp", "WhatsApp Business Gateway"


class TemplateLanguage(models.TextChoices):
    EN = "en", "English"
    HI = "hi", "Hindi"
    TE = "te", "Telugu"
    UR = "ur", "Urdu"


class DeliveryStatus(models.TextChoices):
    SCHEDULED = "scheduled", "Scheduled"
    PENDING = "pending", "Pending Dispatch"
    PROCESSING = "processing", "Processing"
    SENT = "sent", "Accepted by provider"
    CANCELLED = "cancelled", "Cancelled"
    DELIVERED = "delivered", "Delivered"
    FAILED = "failed", "Delivery Failed"
    BLOCKED_PROVIDER_UNAVAILABLE = (
        "blocked_provider_unavailable",
        "Blocked (External Provider Unavailable)",
    )
    BLOCKED_PHI_GUARD = "blocked_phi_guard", "Blocked (Confidential Clinical / PHI Guard)"
    SUPPRESSED_BY_PREFERENCE = "suppressed_by_preference", "Suppressed by User Preference"


class NotificationTemplate(models.Model):
    """Hospital-configured bilingual/regional templates (EN/TE/UR) for FR-COM."""

    objects = NonDeletableComManager()

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey(
        "administration.HospitalProfile",
        on_delete=models.PROTECT,
        related_name="notification_templates",
    )
    template_code = models.CharField(max_length=80)
    event_type = models.CharField(max_length=100, db_index=True)
    language = models.CharField(
        max_length=8,
        choices=TemplateLanguage.choices,
        default=TemplateLanguage.EN,
    )
    channel = models.CharField(
        max_length=16,
        choices=CommunicationChannel.choices,
        default=CommunicationChannel.IN_APP,
    )
    subject_template = models.CharField(max_length=160)
    body_template = models.TextField()
    contains_phi_allowed = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_notification_templates",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_notification_templates",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "com_notification_templates"
        ordering = ["template_code", "language", "channel", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "template_code", "language", "channel"],
                name="uq_com_tpl_hosp_code_lang_ch",
            ),
            models.CheckConstraint(
                condition=~Q(template_code="") & ~Q(subject_template="") & ~Q(body_template=""),
                name="ck_com_tpl_nonblank",
            ),
            models.CheckConstraint(
                condition=Q(channel=CommunicationChannel.IN_APP) | Q(contains_phi_allowed=False),
                name="ck_com_tpl_ext_no_phi",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "NotificationTemplate records cannot be hard-deleted (POL-11 / FR-COM)."
        )


class NotificationPreference(models.Model):
    """Per-user communication channel, regional language & muted-event preferences."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notification_preference",
    )
    preferred_language = models.CharField(
        max_length=8,
        choices=TemplateLanguage.choices,
        default=TemplateLanguage.EN,
    )
    allow_in_app = models.BooleanField(default=True)
    allow_sms = models.BooleanField(default=True)
    allow_email = models.BooleanField(default=True)
    allow_whatsapp = models.BooleanField(default=True)
    email_opt_in = models.BooleanField(default=False)
    sms_opt_in = models.BooleanField(default=False)
    whatsapp_opt_in = models.BooleanField(default=False)
    muted_event_types = models.JSONField(default=list, blank=True)
    quiet_hours_start = models.TimeField(null=True, blank=True)
    quiet_hours_end = models.TimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "com_notification_preferences"


class CommunicationDispatch(models.Model):
    """Auditable multi-channel delivery log with retry & privacy tracking (FR-COM)."""

    objects = NonDeletableComManager()

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dispatch_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        "administration.HospitalProfile",
        on_delete=models.PROTECT,
        related_name="communication_dispatches",
    )
    notification = models.ForeignKey(
        Notification,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="communication_dispatches",
    )
    template = models.ForeignKey(
        NotificationTemplate,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="dispatches",
    )
    template_version = models.PositiveIntegerField(null=True, blank=True)
    dedup_key = models.CharField(max_length=240, unique=True)
    event_type = models.CharField(max_length=100, db_index=True)
    event_key = models.CharField(max_length=180)
    source_module = models.CharField(max_length=50, blank=True, default="")
    resource_type = models.CharField(max_length=80)
    resource_id = models.UUIDField(null=True, blank=True)
    recipient_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="communication_dispatches",
    )
    recipient_patient_id = models.UUIDField(null=True, blank=True, db_index=True)
    channel = models.CharField(max_length=16, choices=CommunicationChannel.choices)
    language = models.CharField(
        max_length=8,
        choices=TemplateLanguage.choices,
        default=TemplateLanguage.EN,
    )
    destination_masked = models.CharField(max_length=120, blank=True, default="")
    rendered_subject = models.CharField(max_length=160)
    rendered_body = models.TextField()
    status = models.CharField(
        max_length=32,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.PENDING,
        db_index=True,
    )
    provider_key = models.CharField(max_length=60, default="fail_closed")
    provider_message_id = models.CharField(max_length=120, blank=True, default="")
    retry_count = models.PositiveIntegerField(default=0)
    max_retries = models.PositiveIntegerField(default=3)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    next_retry_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=80, blank=True, default="")
    last_error_message = models.CharField(max_length=300, blank=True, default="")
    correlation_id = models.UUIDField(null=True, blank=True, db_index=True)
    dispatched_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="dispatched_communications",
    )
    dispatched_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "com_dispatches"
        ordering = ["-created_at", "id"]
        indexes = [
            models.Index(fields=["hospital", "status", "-created_at"], name="idx_com_dsp_stat_crt"),
            models.Index(fields=["event_type", "-created_at"], name="idx_com_dsp_evt_crt"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~Q(dedup_key="") & ~Q(rendered_subject="") & ~Q(rendered_body=""),
                name="ck_com_dsp_nonblank",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "CommunicationDispatch records cannot be hard-deleted (POL-11 / FR-COM)."
        )


class AnnouncementStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SCHEDULED = "scheduled", "Scheduled"
    PUBLISHED = "published", "Published"
    EXPIRED = "expired", "Expired"
    WITHDRAWN = "withdrawn", "Withdrawn"
    ARCHIVED = "archived", "Archived"


class HospitalAnnouncement(models.Model):
    """Auditable hospital-wide or department/workspace announcements (FR-COM)."""

    objects = NonDeletableComManager()

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    announcement_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        "administration.HospitalProfile",
        on_delete=models.PROTECT,
        related_name="hospital_announcements",
    )
    title = models.CharField(max_length=160)
    message = models.CharField(max_length=400)
    language = models.CharField(
        max_length=8,
        choices=TemplateLanguage.choices,
        default=TemplateLanguage.EN,
    )
    target_workspace_slug = models.CharField(max_length=60, blank=True, default="")
    target_department = models.ForeignKey(
        "administration.Department",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="hospital_announcements",
    )
    target_role_codes = models.JSONField(default=list, blank=True)
    priority = models.CharField(
        max_length=20,
        choices=NotificationPriority.choices,
        default=NotificationPriority.NORMAL,
    )
    publish_externally = models.BooleanField(default=False)
    recipient_count = models.PositiveIntegerField(default=0)
    outbox_event_id = models.UUIDField(null=True)
    status = models.CharField(max_length=20, choices=AnnouncementStatus.choices, default=AnnouncementStatus.PUBLISHED)
    scheduled_for = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    scheduled_grant_id = models.UUIDField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True,
        related_name="created_communication_announcements")
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="published_announcements", null=True,
    )
    published_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "com_hospital_announcements"
        ordering = ["-published_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(title="") & ~Q(message=""),
                name="ck_com_ann_nonblank",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "HospitalAnnouncement records cannot be hard-deleted (POL-11 / FR-COM)."
        )


class NotificationTemplateVersion(models.Model):
    """Immutable snapshot of a configured template version."""
    template = models.ForeignKey(NotificationTemplate, on_delete=models.PROTECT, related_name="history")
    version = models.PositiveIntegerField()
    snapshot = models.JSONField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-version"]
        constraints = [models.UniqueConstraint(fields=["template", "version"], name="uq_com_template_version")]


class CommunicationAttempt(models.Model):
    dispatch = models.ForeignKey(CommunicationDispatch, on_delete=models.PROTECT, related_name="attempts")
    number = models.PositiveIntegerField()
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True)
    outcome = models.CharField(max_length=32, default="processing")
    error_code = models.CharField(max_length=80, blank=True, default="")

    class Meta:
        ordering = ["number"]
        constraints = [models.UniqueConstraint(fields=["dispatch", "number"], name="uq_com_attempt_number")]
