from rest_framework import serializers

from .models import (
    CommunicationChannel,
    CommunicationDispatch,
    HospitalAnnouncement,
    Notification,
    NotificationPreference,
    NotificationPriority,
    NotificationTemplate,
    TemplateLanguage,
)
from .services import (
    APPROVED_NOTIFICATION_EVENT_TYPE_CHOICES,
    is_deep_link_authorized,
)


class NotificationSerializer(serializers.ModelSerializer):
    is_read = serializers.BooleanField(read_only=True)
    deep_link_allowed = serializers.SerializerMethodField()

    class Meta:
        model = Notification
        fields = [
            "id",
            "event_type",
            "event_key",
            "module_code",
            "resource_type",
            "resource_id",
            "workspace_slug",
            "department_id",
            "title",
            "message",
            "priority",
            "action_path",
            "deep_link_allowed",
            "correlation_id",
            "created_at",
            "read_at",
            "is_read",
        ]
        read_only_fields = fields

    def get_deep_link_allowed(self, obj: Notification) -> bool:
        grant = self.context.get("active_grant")
        user = self.context.get("request_user")
        if grant is None or user is None:
            return False
        return is_deep_link_authorized(obj, grant, user)


class NotificationUnreadCountSerializer(serializers.Serializer):
    unread_count = serializers.IntegerField()
    workspace_slug = serializers.CharField()


class NotificationMarkAllReadRequestSerializer(serializers.Serializer):
    event_type = serializers.ChoiceField(
        choices=APPROVED_NOTIFICATION_EVENT_TYPE_CHOICES,
        required=False,
        allow_blank=True,
    )


class NotificationMarkAllReadResponseSerializer(serializers.Serializer):
    updated_count = serializers.IntegerField()
    unread_count = serializers.IntegerField()
    read_at = serializers.DateTimeField()
    workspace_slug = serializers.CharField()


# ---------------------------------------------------------------------------
# FR-COM Serializers
# ---------------------------------------------------------------------------


class NotificationPreferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = NotificationPreference
        fields = [
            "id",
            "user",
            "preferred_language",
            "allow_in_app",
            "allow_sms",
            "allow_email",
            "allow_whatsapp",
            "email_opt_in", "sms_opt_in", "whatsapp_opt_in",
            "muted_event_types",
            "quiet_hours_start",
            "quiet_hours_end",
            "updated_at",
        ]
        read_only_fields = ["id", "user", "updated_at"]


class NotificationPreferenceUpdateSerializer(serializers.Serializer):
    preferred_language = serializers.ChoiceField(choices=TemplateLanguage.choices, required=False)
    allow_in_app = serializers.BooleanField(required=False)
    allow_sms = serializers.BooleanField(required=False)
    allow_email = serializers.BooleanField(required=False)
    allow_whatsapp = serializers.BooleanField(required=False)
    email_opt_in = serializers.BooleanField(required=False)
    sms_opt_in = serializers.BooleanField(required=False)
    whatsapp_opt_in = serializers.BooleanField(required=False)
    muted_event_types = serializers.ListField(
        child=serializers.CharField(max_length=80), required=False
    )
    quiet_hours_start = serializers.TimeField(required=False, allow_null=True)
    quiet_hours_end = serializers.TimeField(required=False, allow_null=True)

    def validate(self, attrs):
        start_present = "quiet_hours_start" in attrs
        end_present = "quiet_hours_end" in attrs
        if start_present != end_present:
            raise serializers.ValidationError(
                "Provide both quiet_hours_start and quiet_hours_end together."
            )
        if start_present and (
            (attrs.get("quiet_hours_start") is None) != (attrs.get("quiet_hours_end") is None)
        ):
            raise serializers.ValidationError(
                "quiet_hours_start and quiet_hours_end must both be set or both null."
            )
        return attrs


class NotificationTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = NotificationTemplate
        fields = [
            "id",
            "hospital",
            "template_code",
            "event_type",
            "language",
            "channel",
            "subject_template",
            "body_template",
            "contains_phi_allowed",
            "is_active",
            "version",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class NotificationTemplateUpsertSerializer(serializers.Serializer):
    template_code = serializers.CharField(max_length=80)
    event_type = serializers.ChoiceField(choices=APPROVED_NOTIFICATION_EVENT_TYPE_CHOICES)
    language = serializers.ChoiceField(choices=TemplateLanguage.choices)
    channel = serializers.ChoiceField(choices=CommunicationChannel.choices)
    subject_template = serializers.CharField(max_length=160)
    body_template = serializers.CharField(max_length=1000)
    is_active = serializers.BooleanField(required=False, default=True)

    def validate_template_code(self, value: str) -> str:
        clean = value.strip().upper()
        if not clean:
            raise serializers.ValidationError("template_code must not be blank.")
        return clean


class CommunicationDispatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = CommunicationDispatch
        fields = [
            "id",
            "dispatch_number",
            "hospital",
            "template",
            "template_version",
            "notification",
            "dedup_key",
            "event_type",
            "event_key",
            "source_module",
            "resource_type",
            "resource_id",
            "recipient_user",
            "recipient_patient_id",
            "channel",
            "language",
            "destination_masked",
            "rendered_subject",
            "rendered_body",
            "status",
            "retry_count",
            "max_retries",
            "provider_key",
            "provider_message_id",
            "last_error_code",
            "last_error_message",
            "dispatched_at",
            "delivered_at",
            "scheduled_at",
            "next_retry_at",
            "correlation_id",
            "dispatched_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class CommunicationDispatchCreateSerializer(serializers.Serializer):
    event_type = serializers.ChoiceField(choices=APPROVED_NOTIFICATION_EVENT_TYPE_CHOICES)
    event_key = serializers.CharField(max_length=120)
    source_module = serializers.CharField(max_length=24, required=False, default="FR-COM")
    resource_type = serializers.CharField(max_length=64, required=False, default="Notification")
    resource_id = serializers.UUIDField(required=False, allow_null=True)
    workspace_slug = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    department_id = serializers.UUIDField(required=False, allow_null=True)
    priority = serializers.ChoiceField(
        choices=NotificationPriority.choices,
        required=False,
        default=NotificationPriority.NORMAL,
    )
    action_path = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    recipient_user_id = serializers.UUIDField(required=False, allow_null=True)
    recipient_patient_id = serializers.UUIDField(required=False, allow_null=True)
    channel = serializers.ChoiceField(choices=CommunicationChannel.choices)
    language = serializers.ChoiceField(
        choices=TemplateLanguage.choices, required=False, allow_null=True, default=None
    )
    template_code = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    context = serializers.DictField(required=False, default=dict)
    subject = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    body = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")
    destination_override = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    scheduled_at = serializers.DateTimeField(required=False, allow_null=True)
    max_retries = serializers.IntegerField(min_value=0, max_value=10, required=False, default=3)

    def validate(self, attrs):
        if attrs.get("recipient_user_id") is None and attrs.get("recipient_patient_id") is None:
            raise serializers.ValidationError("Provide recipient_user_id or recipient_patient_id.")
        tpl_code = (attrs.get("template_code") or "").strip().upper()
        attrs["template_code"] = tpl_code
        if not tpl_code and (
            not (attrs.get("subject") or "").strip() or not (attrs.get("body") or "").strip()
        ):
            raise serializers.ValidationError(
                "Provide template_code or both non-blank subject and body."
            )
        return attrs


class CommunicationDispatchRetrySerializer(serializers.Serializer):
    destination_override = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )


class HospitalAnnouncementSerializer(serializers.ModelSerializer):
    class Meta:
        model = HospitalAnnouncement
        fields = [
            "id",
            "announcement_number",
            "hospital",
            "title",
            "message",
            "language",
            "target_workspace_slug",
            "target_department",
            "target_role_codes",
            "priority",
            "publish_externally",
            "recipient_count",
            "outbox_event_id",
            "status", "scheduled_for", "expires_at", "created_by",
            "published_by",
            "published_at",
            "created_at",
        ]
        read_only_fields = fields


class HospitalAnnouncementCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=160)
    message = serializers.CharField(max_length=400)
    language = serializers.ChoiceField(
        choices=TemplateLanguage.choices, required=False, default=TemplateLanguage.EN
    )
    target_workspace_slug = serializers.CharField(
        max_length=64, required=False, allow_blank=True, default=""
    )
    target_department_id = serializers.UUIDField(required=False, allow_null=True)
    target_role_codes = serializers.ListField(
        child=serializers.CharField(max_length=16), required=False, default=list
    )
    priority = serializers.ChoiceField(
        choices=NotificationPriority.choices,
        required=False,
        default=NotificationPriority.NORMAL,
    )
    publish_externally = serializers.BooleanField(required=False, default=False)
    expires_at = serializers.DateTimeField(required=False, allow_null=True)


class CommunicationEventIngestSerializer(serializers.Serializer):
    event_id = serializers.UUIDField()
    event_type = serializers.ChoiceField(choices=APPROVED_NOTIFICATION_EVENT_TYPE_CHOICES)
    source_module = serializers.CharField(max_length=24, required=False, default="")
    resource_type = serializers.CharField(max_length=64, required=False, default="IntegrationInbox")
    resource_id = serializers.UUIDField(required=False, allow_null=True)
    workspace_slug = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    recipient_user_id = serializers.UUIDField(required=False, allow_null=True)
    recipient_patient_id = serializers.UUIDField(required=False, allow_null=True)
    language = serializers.ChoiceField(
        choices=TemplateLanguage.choices, required=False, allow_null=True, default=None
    )
    channels = serializers.ListField(
        child=serializers.ChoiceField(choices=CommunicationChannel.choices),
        required=False,
        default=lambda: [CommunicationChannel.IN_APP],
    )
    payload = serializers.DictField(required=False, default=dict)


class CommunicationEventIngestResponseSerializer(serializers.Serializer):
    inbox_id = serializers.UUIDField()
    status = serializers.CharField()
    deduplicated = serializers.BooleanField()
    dispatches = serializers.ListField(child=serializers.DictField())


class TemplatePreviewSerializer(serializers.Serializer):
    channel = serializers.ChoiceField(choices=CommunicationChannel.choices)
    subject_template = serializers.CharField(max_length=160)
    body_template = serializers.CharField(max_length=1000)
    context = serializers.DictField(default=dict)


class TemplateHistorySerializer(serializers.Serializer):
    version = serializers.IntegerField()
    snapshot = serializers.JSONField()
    recorded_at = serializers.DateTimeField()
    recorded_by = serializers.UUIDField(source="recorded_by_id")


class AnnouncementTransitionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["publish", "schedule", "withdraw", "archive"])
    scheduled_for = serializers.DateTimeField(required=False)
