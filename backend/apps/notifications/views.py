import uuid

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from apps.common.pagination import NextCarePageNumberPagination
from apps.common.queries import paginate_queryset, parse_bool_param
from apps.common.responses import api_success
from apps.iam.permissions import check_portal_permission

from .com_services import (
    create_communication_dispatch,
    get_or_create_user_preference,
    ingest_domain_communication_event,
    list_announcements_queryset,
    list_dispatches_queryset,
    list_templates_queryset,
    publish_hospital_announcement,
    retry_communication_dispatch,
    update_user_preference,
    upsert_notification_template,
)
from .models import (
    CommunicationChannel,
    DeliveryStatus,
    NotificationPriority,
    TemplateLanguage,
)
from .serializers import (
    CommunicationDispatchCreateSerializer,
    CommunicationDispatchRetrySerializer,
    CommunicationDispatchSerializer,
    CommunicationEventIngestResponseSerializer,
    CommunicationEventIngestSerializer,
    HospitalAnnouncementCreateSerializer,
    HospitalAnnouncementSerializer,
    NotificationMarkAllReadRequestSerializer,
    NotificationMarkAllReadResponseSerializer,
    NotificationPreferenceSerializer,
    NotificationPreferenceUpdateSerializer,
    NotificationSerializer,
    NotificationTemplateSerializer,
    NotificationTemplateUpsertSerializer,
    NotificationUnreadCountSerializer,
)
from .services import (
    APPROVED_NOTIFICATION_EVENT_TYPES,
    mark_all_notifications_read,
    mark_notification_read,
    scoped_notifications_queryset,
)


def _require_active_notification_grant(request):
    return check_portal_permission(
        request,
        audit_module_code="FR-SYS",
        audit_resource_type="Notification",
    )


class NotificationListView(APIView):
    """List durable recipient-scoped in-app notifications (`GET /api/v1/notifications/`)."""

    @extend_schema(
        summary="List authenticated user notifications within active workspace scope",
        parameters=[
            OpenApiParameter(name="unread_only", required=False, type=OpenApiTypes.BOOL),
            OpenApiParameter(name="event_type", required=False, type=OpenApiTypes.STR),
            OpenApiParameter(name="priority", required=False, type=OpenApiTypes.STR),
            OpenApiParameter(name="page", required=False, type=OpenApiTypes.INT),
            OpenApiParameter(name="page_size", required=False, type=OpenApiTypes.INT),
        ],
        responses={200: NotificationSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Notifications"],
    )
    def get(self, request):
        grant = _require_active_notification_grant(request)
        queryset = scoped_notifications_queryset(request.user, grant)

        unread_only = parse_bool_param(request, "unread_only")
        if unread_only is True:
            queryset = queryset.filter(read_at__isnull=True)
        elif unread_only is False:
            queryset = queryset.filter(read_at__isnull=False)

        raw_event_type = (request.query_params.get("event_type") or "").strip()
        if raw_event_type:
            if raw_event_type not in APPROVED_NOTIFICATION_EVENT_TYPES:
                raise ValidationError({"event_type": f"Unsupported event_type '{raw_event_type}'."})
            queryset = queryset.filter(event_type=raw_event_type)

        raw_priority = (request.query_params.get("priority") or "").strip()
        if raw_priority:
            if raw_priority not in NotificationPriority.values:
                raise ValidationError({"priority": f"Unsupported priority '{raw_priority}'."})
            queryset = queryset.filter(priority=raw_priority)

        if search := (request.query_params.get("search") or "").strip():
            from django.db.models import Q
            queryset = queryset.filter(Q(title__icontains=search) | Q(message__icontains=search))

        paginator = NextCarePageNumberPagination()
        page = paginator.paginate_queryset(queryset, request)
        serializer = NotificationSerializer(
            page,
            many=True,
            context={"active_grant": grant, "request_user": request.user},
        )
        return paginator.get_paginated_response(serializer.data)


class NotificationUnreadCountView(APIView):
    """Return server-authoritative unread notification count (`GET /api/v1/notifications/unread-count/`)."""

    @extend_schema(
        summary="Get unread notification count for active user and workspace",
        responses={200: NotificationUnreadCountSerializer, 401: dict, 403: dict},
        tags=["Notifications"],
    )
    def get(self, request):
        grant = _require_active_notification_grant(request)
        unread_count = (
            scoped_notifications_queryset(request.user, grant)
            .filter(read_at__isnull=True)
            .count()
        )
        return api_success(
            {"unread_count": int(unread_count), "workspace_slug": grant.workspace.slug},
            request=request,
        )


class NotificationMarkReadView(APIView):
    """Mark a single notification as read (`POST /api/v1/notifications/{id}/read/`)."""

    @extend_schema(
        summary="Mark one scoped notification as read",
        request=None,
        responses={200: NotificationSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Notifications"],
    )
    def post(self, request, notification_id: uuid.UUID):
        grant = _require_active_notification_grant(request)
        notif = mark_notification_read(
            request, grant=grant, notification_id=notification_id
        )
        payload = NotificationSerializer(
            notif, context={"active_grant": grant, "request_user": request.user}
        ).data
        return api_success(payload, request=request)


class NotificationMarkAllReadView(APIView):
    """Mark all currently scoped unread notifications as read (`POST /api/v1/notifications/read-all/`)."""

    @extend_schema(
        summary="Mark all accessible unread notifications as read",
        request=NotificationMarkAllReadRequestSerializer,
        responses={200: NotificationMarkAllReadResponseSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Notifications"],
    )
    def post(self, request):
        grant = _require_active_notification_grant(request)
        serializer = NotificationMarkAllReadRequestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        payload = mark_all_notifications_read(
            request,
            grant=grant,
            event_type=serializer.validated_data.get("event_type"),
        )
        return api_success(payload, request=request)


# ---------------------------------------------------------------------------
# FR-COM Endpoints (Extending /api/v1/notifications/)
# ---------------------------------------------------------------------------


class NotificationPreferenceView(APIView):
    """Get or update authenticated user's notification channel & language preferences."""

    @extend_schema(
        summary="Get authenticated user notification preferences",
        responses={200: NotificationPreferenceSerializer, 401: dict, 403: dict},
        tags=["Communication"],
    )
    def get(self, request):
        _require_active_notification_grant(request)
        pref = get_or_create_user_preference(request.user)
        return api_success(NotificationPreferenceSerializer(pref).data, request=request)

    @extend_schema(
        summary="Update authenticated user notification preferences",
        request=NotificationPreferenceUpdateSerializer,
        responses={200: NotificationPreferenceSerializer, 400: dict, 401: dict, 403: dict, 409: dict},
        tags=["Communication"],
    )
    def put(self, request):
        _require_active_notification_grant(request)
        serializer = NotificationPreferenceUpdateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        pref = update_user_preference(request, serializer.validated_data)
        return api_success(NotificationPreferenceSerializer(pref).data, request=request)


class NotificationTemplateCollectionView(APIView):
    """List or configure multilingual (EN/TE/UR) notification templates."""

    @extend_schema(
        summary="List communication notification templates",
        parameters=[
            OpenApiParameter(name="language", required=False, type=OpenApiTypes.STR, enum=TemplateLanguage.values),
            OpenApiParameter(name="channel", required=False, type=OpenApiTypes.STR, enum=CommunicationChannel.values),
            OpenApiParameter(name="event_type", required=False, type=OpenApiTypes.STR),
            OpenApiParameter(name="page", required=False, type=OpenApiTypes.INT),
            OpenApiParameter(name="page_size", required=False, type=OpenApiTypes.INT),
        ],
        responses={200: NotificationTemplateSerializer(many=True), 401: dict, 403: dict},
        tags=["Communication"],
    )
    def get(self, request):
        qs = list_templates_queryset(request)
        return paginate_queryset(qs, request, NotificationTemplateSerializer)

    @extend_schema(
        summary="Create or update a communication notification template",
        request=NotificationTemplateUpsertSerializer,
        responses={200: NotificationTemplateSerializer, 201: NotificationTemplateSerializer, 400: dict, 401: dict, 403: dict, 409: dict},
        tags=["Communication"],
    )
    def post(self, request):
        serializer = NotificationTemplateUpsertSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        tpl, replayed = upsert_notification_template(request, serializer.validated_data)
        return api_success(
            NotificationTemplateSerializer(tpl).data,
            request=request,
            status=200 if replayed else 201,
        )


class CommunicationDispatchCollectionView(APIView):
    """List or create auditable multi-channel communication dispatches."""

    @extend_schema(
        summary="List communication dispatches",
        parameters=[
            OpenApiParameter(name="status", required=False, type=OpenApiTypes.STR, enum=DeliveryStatus.values),
            OpenApiParameter(name="channel", required=False, type=OpenApiTypes.STR, enum=CommunicationChannel.values),
            OpenApiParameter(name="event_type", required=False, type=OpenApiTypes.STR),
            OpenApiParameter(name="page", required=False, type=OpenApiTypes.INT),
            OpenApiParameter(name="page_size", required=False, type=OpenApiTypes.INT),
        ],
        responses={200: CommunicationDispatchSerializer(many=True), 401: dict, 403: dict},
        tags=["Communication"],
    )
    def get(self, request):
        qs = list_dispatches_queryset(request)
        return paginate_queryset(qs, request, CommunicationDispatchSerializer)

    @extend_schema(
        summary="Create and attempt an idempotent communication dispatch",
        request=CommunicationDispatchCreateSerializer,
        responses={200: CommunicationDispatchSerializer, 201: CommunicationDispatchSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Communication"],
    )
    def post(self, request):
        serializer = CommunicationDispatchCreateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        dispatch, replayed = create_communication_dispatch(request, serializer.validated_data)
        return api_success(
            CommunicationDispatchSerializer(dispatch).data,
            request=request,
            status=200 if replayed else 201,
        )


class CommunicationDispatchRetryView(APIView):
    """Retry a failed or provider-blocked communication dispatch."""

    @extend_schema(
        summary="Retry failed or blocked communication dispatch",
        request=CommunicationDispatchRetrySerializer,
        responses={200: CommunicationDispatchSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Communication"],
    )
    def post(self, request, dispatch_id: str):
        serializer = CommunicationDispatchRetrySerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        dispatch = retry_communication_dispatch(
            request, dispatch_id, serializer.validated_data
        )
        return api_success(CommunicationDispatchSerializer(dispatch).data, request=request)


class HospitalAnnouncementCollectionView(APIView):
    """List or publish hospital-wide or scoped staff announcements."""

    @extend_schema(
        summary="List hospital announcements",
        parameters=[
            OpenApiParameter(name="page", required=False, type=OpenApiTypes.INT),
            OpenApiParameter(name="page_size", required=False, type=OpenApiTypes.INT),
        ],
        responses={200: HospitalAnnouncementSerializer(many=True), 401: dict, 403: dict},
        tags=["Communication"],
    )
    def get(self, request):
        qs = list_announcements_queryset(request)
        return paginate_queryset(qs, request, HospitalAnnouncementSerializer)

    @extend_schema(
        summary="Publish hospital announcement via canonical notifications",
        request=HospitalAnnouncementCreateSerializer,
        responses={200: HospitalAnnouncementSerializer, 201: HospitalAnnouncementSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 424: dict},
        tags=["Communication"],
    )
    def post(self, request):
        serializer = HospitalAnnouncementCreateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        ann, replayed = publish_hospital_announcement(request, serializer.validated_data)
        return api_success(
            HospitalAnnouncementSerializer(ann).data,
            request=request,
            status=200 if replayed else 201,
        )


class CommunicationEventIngestView(APIView):
    """Ingest canonical cross-module events via IntegrationInbox into communication dispatches."""

    @extend_schema(
        summary="Ingest domain event for multi-channel communication dispatch",
        request=CommunicationEventIngestSerializer,
        responses={200: CommunicationEventIngestResponseSerializer, 201: CommunicationEventIngestResponseSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Communication"],
    )
    def post(self, request):
        serializer = CommunicationEventIngestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        result = ingest_domain_communication_event(request, serializer.validated_data)
        return api_success(
            result,
            request=request,
            status=200 if result.get("deduplicated") else 201,
        )


class TemplateHistoryView(APIView):
    @extend_schema(responses={200: dict}, tags=["Communication"])
    def get(self, request, template_id):
        from apps.iam.models import PermissionAction

        from .com_services import resolve_com_actor_context
        from .serializers import TemplateHistorySerializer
        actor = resolve_com_actor_context(request, required_permissions=[("FR-COM", "template", PermissionAction.CONFIGURE)])
        from django.shortcuts import get_object_or_404

        from .models import NotificationTemplate
        template = get_object_or_404(NotificationTemplate, pk=template_id, hospital=actor.hospital)
        return api_success(TemplateHistorySerializer(template.history.all(), many=True).data, request=request)


class TemplatePreviewView(APIView):
    @extend_schema(request=None, responses={200: dict}, tags=["Communication"])
    def post(self, request):
        from apps.iam.models import PermissionAction

        from .com_services import (
            _validate_and_render_external_template,
            _validate_and_render_in_app_template,
            resolve_com_actor_context,
        )
        from .models import NotificationTemplate
        from .serializers import TemplatePreviewSerializer
        resolve_com_actor_context(request, required_permissions=[("FR-COM", "template", PermissionAction.CONFIGURE)])
        serializer = TemplatePreviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        template = NotificationTemplate(subject_template=data["subject_template"], body_template=data["body_template"], channel=data["channel"])
        render = _validate_and_render_in_app_template if data["channel"] == CommunicationChannel.IN_APP else _validate_and_render_external_template
        subject, body = render(template=template, context=data["context"])
        return api_success({"subject": subject, "body": body}, request=request)


class CommunicationOverviewView(APIView):
    @extend_schema(responses={200: dict}, tags=["Communication"])
    def get(self, request):
        from django.db.models import (
            Avg,
            Count,
            DurationField,
            ExpressionWrapper,
            F,
            Sum,
        )
        from django.db.models.functions import TruncDate
        qs = list_dispatches_queryset(request)
        def counts(field):
            return list(qs.order_by().values(field).annotate(count=Count("id")).order_by(field))
        trend = list(qs.order_by().annotate(day=TruncDate("created_at")).values("day").annotate(count=Count("id")).order_by("day"))
        from apps.iam.models import PermissionAction

        from .com_services import resolve_com_actor_context
        from .models import AnnouncementStatus, DeliveryStatus, HospitalAnnouncement
        actor = resolve_com_actor_context(request, required_permissions=[("FR-COM", "dispatch", PermissionAction.VIEW)])
        attempts = qs.filter(attempts__isnull=False).values("attempts__outcome", "attempts__error_code").annotate(
            count=Count("attempts", distinct=True)).order_by("attempts__outcome", "attempts__error_code")
        template_usage = qs.filter(template__isnull=False).values("template__template_code").annotate(count=Count("id")).order_by("-count")
        duration = qs.filter(delivered_at__isnull=False, dispatched_at__isnull=False).aggregate(
            value=Avg(ExpressionWrapper(F("delivered_at") - F("dispatched_at"), output_field=DurationField())))["value"]
        retries = qs.aggregate(total=Sum("retry_count"))["total"] or 0
        return api_success({"total": qs.count(), "notifications": qs.filter(notification__isnull=False).values("notification_id").distinct().count(),
            "unread": qs.filter(notification__read_at__isnull=True, notification__isnull=False).values("notification_id").distinct().count(),
            "scheduled_announcements": HospitalAnnouncement.objects.filter(hospital=actor.hospital, status=AnnouncementStatus.SCHEDULED).count() if actor.is_hospital_scoped else None,
            "pending": qs.filter(status=DeliveryStatus.PENDING).count(),
            "processing": qs.filter(status=DeliveryStatus.PROCESSING).count(),
            "scheduled": qs.filter(status=DeliveryStatus.SCHEDULED).count(),
            "sent": qs.filter(status=DeliveryStatus.SENT).count(), "delivered": qs.filter(status=DeliveryStatus.DELIVERED).count(),
            "failed": qs.filter(status=DeliveryStatus.FAILED).count(),
            "configuration_required": qs.filter(status=DeliveryStatus.BLOCKED_PROVIDER_UNAVAILABLE).count(),
            "by_status": counts("status"), "by_channel": counts("channel"), "by_event": counts("event_type"), "trend": trend,
            "attempt_outcomes": list(attempts), "template_usage": list(template_usage), "retry_count": retries,
            "average_delivery_seconds": duration.total_seconds() if duration else None}, request=request)


class ProviderHealthView(APIView):
    @extend_schema(responses={200: dict}, tags=["Communication"])
    def get(self, request):
        from apps.iam.models import PermissionAction

        from .adapters import (
            FailClosedExternalChannelAdapter,
            channel_config,
            get_external_channel_adapter,
            hospital_channel_enabled,
        )
        from .com_services import resolve_com_actor_context
        actor = resolve_com_actor_context(request, required_permissions=[("FR-COM", "template", PermissionAction.CONFIGURE)])
        result = []
        for channel in ("email", "sms", "whatsapp"):
            cfg = channel_config(channel)
            adapter = get_external_channel_adapter(channel)
            result.append({"channel": channel, "enabled": bool(cfg.get("enabled")) and hospital_channel_enabled(actor.hospital.id, channel),
                           "configured": not isinstance(adapter, FailClosedExternalChannelAdapter),
                           "provider": adapter.adapter_key if not isinstance(adapter, FailClosedExternalChannelAdapter) else ""})
        return api_success(result, request=request)


    @extend_schema(request=None, responses={200: dict}, tags=["Communication"])
    def put(self, request):
        from django.db import transaction
        from django.utils import timezone
        from rest_framework.exceptions import ValidationError

        from apps.administration.models import SystemConfiguration
        from apps.common.audit import record_audit_event
        from apps.iam.models import PermissionAction

        from .adapters import (
            FailClosedExternalChannelAdapter,
            get_external_channel_adapter,
        )
        from .com_services import resolve_com_actor_context
        actor = resolve_com_actor_context(request, required_permissions=[("FR-COM", "template", PermissionAction.CONFIGURE)])
        channel, enabled = request.data.get("channel"), request.data.get("enabled")
        if channel not in ("email", "sms", "whatsapp") or not isinstance(enabled, bool):
            raise ValidationError("Provide a channel and a boolean enabled value.")
        if enabled and isinstance(get_external_channel_adapter(channel), FailClosedExternalChannelAdapter):
            raise ValidationError("The approved deployment provider must be configured first.")
        with transaction.atomic():
            cfg, _ = SystemConfiguration.objects.select_for_update().get_or_create(
                config_key="FR_COM_CHANNELS_" + str(actor.hospital.id),
                defaults={"config_value": {}, "effective_from": timezone.now(), "description": "FR-COM hospital channel controls"})
            values = dict(cfg.config_value)
            values[channel] = enabled
            cfg.config_value, cfg.version = values, cfg.version + 1
            cfg.save()
            record_audit_event(request=request, actor_user=actor.user, actor_role_code=actor.role_code,
                action="com.provider.configured", module_code="FR-COM", resource_type="SystemConfiguration",
                resource_id=cfg.id, after_snapshot={"channel": channel, "enabled": enabled})
        return api_success({"channel": channel, "enabled": enabled}, request=request)


class DispatchDetailView(APIView):
    @extend_schema(responses={200: dict}, tags=["Communication"])
    def get(self, request, dispatch_id):
        from django.shortcuts import get_object_or_404
        row = get_object_or_404(list_dispatches_queryset(request), pk=dispatch_id)
        data = dict(CommunicationDispatchSerializer(row).data)
        data["attempts"] = list(row.attempts.values("number", "started_at", "finished_at", "outcome", "error_code"))
        return api_success(data, request=request)

    @extend_schema(responses={200: CommunicationDispatchSerializer}, tags=["Communication"])
    def delete(self, request, dispatch_id):
        from django.db import transaction
        from django.shortcuts import get_object_or_404
        from rest_framework.exceptions import ValidationError

        from apps.audit.models import AuditOutcome
        from apps.common.audit import record_audit_event
        from apps.iam.models import PermissionAction

        from .com_services import resolve_com_actor_context
        from .models import CommunicationDispatch
        actor = resolve_com_actor_context(request, required_permissions=[("FR-COM", "dispatch", PermissionAction.UPDATE)])
        with transaction.atomic():
            row = get_object_or_404(CommunicationDispatch.objects.select_for_update(), pk=dispatch_id, hospital=actor.hospital)
            if not actor.is_hospital_scoped and row.dispatched_by_id != actor.user.id:
                from rest_framework.exceptions import PermissionDenied
                raise PermissionDenied()
            if row.status not in (DeliveryStatus.PENDING, DeliveryStatus.SCHEDULED):
                raise ValidationError("Only pending or scheduled deliveries can be cancelled.")
            row.status = DeliveryStatus.CANCELLED
            row.next_retry_at = None
            row.save()
            record_audit_event(request=request, actor_user=actor.user, actor_role_code=actor.role_code,
                action="com.dispatch.cancelled", module_code="FR-COM", resource_type="CommunicationDispatch",
                resource_id=row.id, outcome=AuditOutcome.SUCCESS)
        return api_success(CommunicationDispatchSerializer(row).data, request=request)


class DeliveryReceiptView(APIView):
    authentication_classes = []
    permission_classes = []
    @extend_schema(request=None, responses={200: dict, 403: dict}, tags=["Communication"])
    def post(self, request, channel):
        import hashlib
        import hmac
        import time

        from django.db import transaction
        from rest_framework.exceptions import PermissionDenied, ValidationError

        from .adapters import channel_config
        from .models import CommunicationDispatch
        cfg = channel_config(channel)
        secret = cfg.get("callback_secret", "")
        stamp = request.headers.get("X-NextCare-Timestamp", "")
        signature = request.headers.get("X-NextCare-Signature", "")
        try:
            fresh = abs(time.time() - int(stamp)) <= 300
        except ValueError:
            fresh = False
        expected = hmac.new(str(secret).encode(), stamp.encode() + b"." + request.body, hashlib.sha256).hexdigest()
        if not secret or not fresh or not hmac.compare_digest(expected, signature):
            raise PermissionDenied("Invalid receipt signature.")
        ref = request.data.get("provider_message_id")
        import uuid
        try:
            dispatch_id = uuid.UUID(str(request.data.get("correlation_id", "")))
        except ValueError as exc:
            raise ValidationError("A valid correlation_id is required.") from exc
        status_value = request.data.get("status")
        if not isinstance(ref, str) or not ref or status_value not in ("delivered", "failed"):
            raise ValidationError("Invalid receipt.")
        with transaction.atomic():
            from django.shortcuts import get_object_or_404
            row = get_object_or_404(CommunicationDispatch.objects.select_for_update(), pk=dispatch_id, channel=channel,
                                   provider_message_id=ref, provider_key="django_smtp" if channel == "email" else cfg.get("provider", ""))
            if row.status == DeliveryStatus.SENT:
                from django.utils import timezone
                row.status = status_value
                row.delivered_at = timezone.now() if status_value == "delivered" else None
                row.last_error_code = "" if status_value == "delivered" else "PROVIDER_FAILED"
                row.save()
                from apps.common.audit import record_audit_event
                record_audit_event(action="com.dispatch.receipt", module_code="FR-COM",
                    resource_type="CommunicationDispatch", resource_id=row.id, after_snapshot={"status": row.status})
            elif row.status != status_value:
                raise ValidationError("Receipt conflicts with current state.")
        return api_success({"status": row.status}, request=request)


class CommunicationOptionsView(APIView):
    @extend_schema(responses={200: dict}, tags=["Communication"])
    def get(self, request):
        from apps.iam.models import PermissionAction

        from .com_services import (
            SAFE_EXTERNAL_TEMPLATE_PLACEHOLDERS,
            resolve_com_actor_context,
        )
        actor = resolve_com_actor_context(request, required_permissions=[("FR-COM", "template", PermissionAction.CONFIGURE)])
        from apps.administration.models import Department
        from apps.iam.models import Role, Workspace
        departments = Department.objects.filter(hospital=actor.hospital, is_active=True)
        if not actor.is_hospital_scoped:
            departments = departments.filter(pk=actor.department_id)
        return api_success({"departments": list(departments.values("id", "name")),
            "workspaces": list(Workspace.objects.filter(is_enabled=True).values_list("slug", flat=True)),
            "roles": list(Role.objects.filter(is_active=True).values_list("code", flat=True)),
            "events": sorted(APPROVED_NOTIFICATION_EVENT_TYPES),
            "languages": TemplateLanguage.choices, "channels": CommunicationChannel.choices,
            "variables": sorted(SAFE_EXTERNAL_TEMPLATE_PLACEHOLDERS), "statuses": DeliveryStatus.choices}, request=request)


class AnnouncementDraftView(APIView):
    @extend_schema(request=HospitalAnnouncementCreateSerializer, responses={200: HospitalAnnouncementSerializer}, tags=["Communication"])
    def post(self, request):
        from .announcement_services import save_draft
        serializer = HospitalAnnouncementCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return api_success(HospitalAnnouncementSerializer(save_draft(request, serializer.validated_data)).data, request=request, status=201)

    @extend_schema(request=HospitalAnnouncementCreateSerializer, responses={200: HospitalAnnouncementSerializer}, tags=["Communication"])
    def put(self, request, announcement_id):
        from .announcement_services import save_draft
        serializer = HospitalAnnouncementCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return api_success(HospitalAnnouncementSerializer(save_draft(request, serializer.validated_data, announcement_id)).data, request=request)


class AnnouncementTransitionView(APIView):
    @extend_schema(request=None, responses={200: HospitalAnnouncementSerializer}, tags=["Communication"])
    def post(self, request, announcement_id):
        from .announcement_services import transition
        from .serializers import AnnouncementTransitionSerializer
        serializer = AnnouncementTransitionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        row = transition(request, announcement_id, serializer.validated_data["action"], serializer.validated_data.get("scheduled_for"))
        return api_success(HospitalAnnouncementSerializer(row).data, request=request)


class AnnouncementHistoryView(APIView):
    @extend_schema(responses={200: dict}, tags=["Communication"])
    def get(self, request, announcement_id):
        from apps.audit.models import AuditEvent
        from apps.iam.models import PermissionAction

        from .announcement_services import actor_for, scoped_row
        actor = actor_for(request, PermissionAction.VIEW)
        row = scoped_row(actor, announcement_id)
        events = AuditEvent.objects.filter(module_code="FR-COM", resource_type="HospitalAnnouncement", resource_id=row.id)
        return api_success(list(events.order_by("-event_time").values("action", "event_time", "actor_user_id", "after_snapshot")), request=request)


class CommunicationReportExportView(APIView):
    """Export scoped operational metadata without message content or destinations."""
    @extend_schema(request=None, responses={200: dict}, tags=["Communication"])
    def post(self, request):
        from apps.audit.models import AuditOutcome
        from apps.common.audit import record_audit_event
        from apps.iam.models import PermissionAction

        from .com_services import resolve_com_actor_context
        actor = resolve_com_actor_context(request, required_permissions=[("FR-COM", "report", PermissionAction.EXPORT)])
        qs = list_dispatches_queryset(request)
        fields = ("dispatch_number", "event_type", "channel", "status", "retry_count", "created_at", "dispatched_at", "delivered_at", "last_error_code")
        rows = list(qs.values(*fields)[:1001])
        if len(rows) > 1000:
            raise ValidationError("Narrow the reporting period to at most 1,000 records.")
        record_audit_event(request=request, actor_user=actor.user, actor_role_code=actor.role_code,
            action="com.report.exported", module_code="FR-COM", resource_type="CommunicationDispatch",
            outcome=AuditOutcome.SUCCESS, after_snapshot={"record_count": len(rows)})
        return api_success({"fields": fields, "rows": rows}, request=request)


class StaffCommunicationView(APIView):
    """HRMS-only access to staff announcements and their delivery history."""

    def actor(self, request, action):
        from rest_framework.exceptions import PermissionDenied

        from .com_services import resolve_com_actor_context
        actor = resolve_com_actor_context(request, required_permissions=[("FR-COM", "staff_announcement", action)])
        if actor.workspace_slug != "hrms":
            raise PermissionDenied("An HRMS grant is required.")
        return actor

    def row(self, actor, pk):
        from django.shortcuts import get_object_or_404

        from .models import HospitalAnnouncement
        qs = HospitalAnnouncement.objects.filter(hospital=actor.hospital, target_workspace_slug="hrms")
        if not actor.is_hospital_scoped:
            qs = qs.filter(target_department_id=actor.department_id)
        return get_object_or_404(qs, pk=pk)

    def get(self, request, pk=None, operation=None):

        from apps.administration.models import Department
        from apps.iam.models import IdentityType, PermissionAction

        from .models import HospitalAnnouncement, Notification
        from .serializers import HospitalAnnouncementSerializer, TemplateLanguage
        actor = self.actor(request, PermissionAction.VIEW)
        if operation == "options":
            depts = Department.objects.filter(hospital=actor.hospital, is_active=True)
            if not actor.is_hospital_scoped:
                depts = depts.filter(pk=actor.department_id)
            return api_success({"departments": list(depts.values("id", "name")),
                "languages": TemplateLanguage.choices, "workspaces": ["hrms"], "roles": []}, request=request)
        if operation == "history":
            ids = HospitalAnnouncement.objects.filter(hospital=actor.hospital, target_workspace_slug="hrms")
            if not actor.is_hospital_scoped:
                ids = ids.filter(target_department_id=actor.department_id)
            rows = Notification.objects.filter(module_code="FR-COM", event_type="com.hospital_announcement",
                resource_type="HospitalAnnouncement", resource_id__in=ids.values("id"),
                recipient_user__identity_type=IdentityType.STAFF)
            from .serializers import NotificationSerializer
            return paginate_queryset(rows, request, NotificationSerializer)
        if pk:
            row = self.row(actor, pk)
            if operation == "audit":
                from apps.audit.models import AuditEvent
                events = AuditEvent.objects.filter(module_code="FR-COM", resource_type="HospitalAnnouncement",
                    resource_id=row.id).order_by("-event_time").values("action", "event_time", "actor_user_id", "after_snapshot")
                return api_success(list(events), request=request)
            return api_success(HospitalAnnouncementSerializer(row).data, request=request)
        rows = HospitalAnnouncement.objects.filter(hospital=actor.hospital, target_workspace_slug="hrms")
        if not actor.is_hospital_scoped:
            rows = rows.filter(target_department_id=actor.department_id)
        return paginate_queryset(rows.order_by("-created_at"), request, HospitalAnnouncementSerializer)

    def post(self, request, pk=None, operation=None):
        from rest_framework.exceptions import ValidationError

        from apps.iam.models import PermissionAction

        from .announcement_services import save_draft, transition
        from .serializers import (
            AnnouncementTransitionSerializer,
            HospitalAnnouncementCreateSerializer,
        )
        actor = self.actor(request, PermissionAction.UPDATE if pk else PermissionAction.CREATE)
        if pk:
            self.row(actor, pk)
            serializer = AnnouncementTransitionSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            row = transition(request, pk, serializer.validated_data["action"], serializer.validated_data.get("scheduled_for"), staff=True)
        else:
            data = request.data.copy()
            if data.get("target_workspace_slug", "hrms") != "hrms" or data.get("target_role_codes"):
                raise ValidationError("Staff communications must target HRMS without role overrides.")
            data["target_workspace_slug"] = "hrms"
            serializer = HospitalAnnouncementCreateSerializer(data=data)
            serializer.is_valid(raise_exception=True)
            row = save_draft(request, serializer.validated_data, staff=True)
        from .serializers import HospitalAnnouncementSerializer
        return api_success(HospitalAnnouncementSerializer(row).data, request=request, status=200 if pk else 201)

    def put(self, request, pk):
        from rest_framework.exceptions import ValidationError

        from apps.iam.models import PermissionAction

        from .announcement_services import save_draft
        from .serializers import (
            HospitalAnnouncementCreateSerializer,
            HospitalAnnouncementSerializer,
        )
        actor = self.actor(request, PermissionAction.UPDATE)
        self.row(actor, pk)
        data = request.data.copy()
        if data.get("target_workspace_slug", "hrms") != "hrms" or data.get("target_role_codes"):
            raise ValidationError("Staff communications must target HRMS without role overrides.")
        data["target_workspace_slug"] = "hrms"
        serializer = HospitalAnnouncementCreateSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        return api_success(HospitalAnnouncementSerializer(save_draft(request, serializer.validated_data, pk, staff=True)).data, request=request)


class CommunicationReminderConfigView(APIView):
    """Hospital-wide operational reminder settings used by the scheduled worker."""

    def actor(self, request):
        from rest_framework.exceptions import PermissionDenied

        from apps.iam.models import PermissionAction

        from .com_services import resolve_com_actor_context
        actor = resolve_com_actor_context(request, required_permissions=[("FR-COM", "template", PermissionAction.CONFIGURE)])
        if not actor.is_hospital_scoped:
            raise PermissionDenied("Hospital scope is required for reminder configuration.")
        return actor

    def get(self, request):
        from .reminder_config import reminder_settings
        actor = self.actor(request)
        return api_success(reminder_settings(actor.hospital.id), request=request)

    def put(self, request):
        from django.db import transaction
        from django.utils import timezone
        from rest_framework import serializers

        from apps.administration.models import SystemConfiguration
        from apps.audit.models import AuditOutcome
        from apps.common.audit import record_audit_event
        class SettingsSerializer(serializers.Serializer):
            appointment_minutes = serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=525600), max_length=20)
            followup_days = serializers.IntegerField(min_value=-1, max_value=365)
            maintenance_days = serializers.IntegerField(min_value=-1, max_value=365)
        actor = self.actor(request)
        serializer = SettingsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = dict(serializer.validated_data)
        values["appointment_minutes"] = sorted(set(values["appointment_minutes"]))
        with transaction.atomic():
            cfg, created = SystemConfiguration.objects.select_for_update().get_or_create(
                config_key="FR_COM_REMINDERS_" + str(actor.hospital.id),
                defaults={"config_value": values, "effective_from": timezone.now(),
                          "description": "FR-COM hospital reminder settings"})
            if not created:
                cfg.config_value = values
                cfg.version += 1
                cfg.effective_from = timezone.now()
                cfg.effective_to = None
                cfg.save()
            record_audit_event(request=request, actor_user=actor.user, actor_role_code=actor.role_code,
                action="com.reminders.configured", module_code="FR-COM", resource_type="SystemConfiguration",
                resource_id=cfg.id, outcome=AuditOutcome.SUCCESS, after_snapshot=values)
        return api_success(values, request=request)


class CommunicationConfigurationHistoryView(APIView):
    def get(self, request):
        from rest_framework.exceptions import PermissionDenied

        from apps.audit.models import AuditEvent
        from apps.iam.models import PermissionAction

        from .com_services import resolve_com_actor_context
        actor = resolve_com_actor_context(request, required_permissions=[("FR-COM", "template", PermissionAction.CONFIGURE)])
        if not actor.is_hospital_scoped:
            raise PermissionDenied()
        from apps.administration.models import SystemConfiguration
        ids = SystemConfiguration.objects.filter(config_key__in=[
            "FR_COM_CHANNELS_" + str(actor.hospital.id), "FR_COM_REMINDERS_" + str(actor.hospital.id)
        ]).values("id")
        rows = AuditEvent.objects.filter(module_code="FR-COM", resource_type="SystemConfiguration",
            resource_id__in=ids).order_by("-event_time").values("action", "event_time", "actor_user_id", "after_snapshot")[:100]
        return api_success(list(rows), request=request)


class CommunicationDiagnosticsView(APIView):
    def get(self, request):
        from django.conf import settings
        from django.db.models import Count, Max
        from rest_framework.exceptions import PermissionDenied

        from apps.iam.models import PermissionAction

        from .com_services import resolve_com_actor_context
        from .models import CommunicationAttempt, CommunicationDispatch
        actor = resolve_com_actor_context(request, required_permissions=[("FR-COM", "template", PermissionAction.CONFIGURE)])
        if not actor.is_hospital_scoped:
            raise PermissionDenied()
        statuses = list(CommunicationDispatch.objects.filter(hospital=actor.hospital)
            .values("status").annotate(count=Count("id")).order_by("status"))
        last = CommunicationAttempt.objects.filter(dispatch__hospital=actor.hospital).aggregate(value=Max("started_at"))["value"]
        schedules = getattr(settings, "CELERY_BEAT_SCHEDULE", {})
        return api_success({"delivery_statuses": statuses, "last_attempt_at": last,
            "registered_schedules": [key for key in ("process-com-deliveries", "process-com-reminders", "process-com-announcements") if key in schedules],
            "worker_health": "unverified"}, request=request)
