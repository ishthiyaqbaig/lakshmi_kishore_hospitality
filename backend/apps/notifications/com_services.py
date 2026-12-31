from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any

from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone
from redis.exceptions import RedisError
from rest_framework.exceptions import PermissionDenied

from apps.administration.models import Department, HospitalProfile
from apps.administration.services import allocate_sequence_number
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    execute_idempotent_operation,
    validate_idempotency_key,
)
from apps.common.realtime import emit_workspace_event, validate_realtime_envelope
from apps.iam.models import (
    AccountState,
    IdentityType,
    PermissionAction,
    Role,
    RolePermission,
    ScopeType,
    User,
    Workspace,
    WorkspaceGrant,
)
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.integration.models import (
    InboxStatus,
    IntegrationInbox,
    IntegrationOutbox,
    OutboxStatus,
)
from apps.integration.services import schedule_outbox_dispatch
from apps.patients.models import IdentityStatus, Patient

from .adapters import (
    assert_external_channel_gateway_available,
    get_external_channel_adapter,
)
from .contracts import APPROVED_DEFAULT_TEMPLATES, FR_COM_SUBSCRIBED_DOMAIN_EVENTS
from .models import (
    CommunicationChannel,
    CommunicationDispatch,
    DeliveryStatus,
    HospitalAnnouncement,
    AnnouncementStatus,
    Notification,
    NotificationPreference,
    NotificationPriority,
    NotificationTemplate,
    NotificationTemplateVersion,
    TemplateLanguage,
)
from .services import (
    APPROVED_NOTIFICATION_EVENT_TYPES,
    create_notifications_for_users,
    notify_scoped_recipients,
    validate_safe_notification_copy,
)

logger = logging.getLogger("nextcare.notifications.com")

CRITICAL_NON_MUTABLE_EVENTS = frozenset(
    {
        "lab.result_critical",
        "er.triage_critical",
        "emr.allergy_changed",
        "sys.processing_failure",
    }
)

CLINICAL_PHI_FORBIDDEN_RE = re.compile(
    r"(?:\bicd[- ]?10\b|\bdiagnosis\s*:|\bprovisional diagnosis\b|\bchief complaint\b|"
    r"\bhba1c\b|\bhiv\b|\breactive\b|\bmalignancy\b|\bcarcinoma\b|\bbiopsy\b|"
    r"\bprescription\s*:|\bdosage\s*:|\bclinical note\b|\bultrasound impression\b|"
    r"\bct impression\b|\bmri impression\b|\bblood group\b|\ballergy\s*:|\bspo2\b|"
    r"\b\d+\s?(?:mg|mcg|ml)\b)",
    re.IGNORECASE,
)

TEMPLATE_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")
SAFE_STRUCTURED_PLACEHOLDERS = frozenset(
    {
        "ref",
        "date",
        "time",
        "department",
        "token",
        "counter",
        "receipt",
        "amount",
        "item_code",
        "store",
        "asset_code",
        "visit_date",
    }
)
SAFE_ANNOUNCEMENT_PLACEHOLDERS = frozenset({"subject", "summary"})
SAFE_EXTERNAL_TEMPLATE_PLACEHOLDERS = (
    SAFE_STRUCTURED_PLACEHOLDERS | SAFE_ANNOUNCEMENT_PLACEHOLDERS
)
SAFE_SCALAR_VALUE_RE = re.compile(r"^[A-Za-z0-9_.:/\-,@#() ]+$")

ROLE_DISPATCH_EVENT_PREFIXES: dict[str, tuple[str, ...]] = {
    "R-05": ("apt.", "que.", "pat.", "opd.", "rur.", "tel."),
    "R-10": ("bil.", "pay.", "ins.", "gov."),
    "R-11": ("bil.", "pay."),
    "R-13": ("rx.", "inv."),
}

TRUSTED_EVENT_INGEST_ROLES = frozenset({"R-01", "R-02"})


@dataclass(frozen=True)
class ComActorContext:
    user: User
    grant: Any
    role_code: str
    workspace_slug: str
    hospital: HospitalProfile
    department_id: uuid.UUID | None
    is_hospital_scoped: bool


def parse_uuid_or_404(raw_id: Any, label: str = "Resource") -> uuid.UUID:
    if isinstance(raw_id, uuid.UUID):
        return raw_id
    try:
        return uuid.UUID(str(raw_id))
    except (TypeError, ValueError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message=f"{label} was not found.", status_code=404
        ) from exc


def resolve_hospital(request=None, *, required_status: int = 409) -> HospitalProfile:
    grant = getattr(request, "active_grant", None) if request is not None else None
    dept = getattr(getattr(grant, "user_role", None), "department", None)
    if dept is not None and dept.hospital_id is not None and dept.hospital.is_active:
        return dept.hospital
    hospitals = list(HospitalProfile.objects.filter(is_active=True).order_by("created_at")[:2])
    hospital = hospitals[0] if len(hospitals) == 1 else None
    if hospital is None:
        raise NextCareApiError(
            code="HOSPITAL_NOT_CONFIGURED",
            message="No active HospitalProfile is configured.",
            status_code=required_status,
        )
    return hospital


def resolve_com_actor_context(
    request,
    *,
    required_permissions: list[tuple[str, str, str]],
    audit_resource_type: str = "CommunicationDispatch",
    audit_resource_id: uuid.UUID | None = None,
    require_all: bool = False,
    allowed_roles: frozenset[str] | None = None,
) -> ComActorContext:
    user = request.user
    session = getattr(request, "auth", None)
    supplied_grant = getattr(request, "active_grant", None)
    grant_id = getattr(supplied_grant, "id", None) or getattr(session, "active_grant_id", None)
    grant = active_grants_for_user(user).filter(id=grant_id).first() if grant_id else None
    if grant is None or not user.is_active:
        raise PermissionDenied("Active workspace grant is missing or revoked.")

    hospital = resolve_hospital(type("ScopedRequest", (), {"active_grant": grant})())
    role = grant.user_role.role
    role_code = role.code
    # Scope is determined for the requested actions, never an unrelated permission.
    is_hospital_scoped = all(
        RolePermission.objects.filter(role_id=role.id, permission__module_code=mod,
            permission__resource_code=res, permission__action=act,
            scope_type=ScopeType.HOSPITAL).exists()
        for mod, res, act in required_permissions
    )

    # Existing hospital-wide configuration and event ingestion require hospital scope.
    perm_checks = [
        has_scoped_permission(user, grant, module_code=mod, resource_code=res, action=act)
        for mod, res, act in required_permissions
    ]
    authorized = all(perm_checks) if require_all else any(perm_checks)
    if allowed_roles is not None and role_code not in allowed_roles:
        authorized = False
    if not authorized:
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-COM",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason="missing_communication_permission",
        )
        raise PermissionDenied("Required FR-COM permission is not granted.")

    return ComActorContext(
        user=user,
        grant=grant,
        role_code=role_code,
        workspace_slug=grant.workspace.slug,
        hospital=hospital,
        department_id=grant.user_role.department_id,
        is_hospital_scoped=is_hospital_scoped,
    )


def _idempotency_lock_key(scope: str, actor_user_id: uuid.UUID, key: str) -> int:
    digest = hashlib.sha256(f"{scope}:{actor_user_id}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _execute_serialized_idempotent(
    *,
    scope: str,
    actor: ComActorContext,
    raw_idempotency_key: str | None,
    payload: Any,
    work_fn,
) -> tuple[int, Any, bool]:
    clean_key = validate_idempotency_key(raw_idempotency_key)
    lock_key = _idempotency_lock_key(scope, actor.user.id, clean_key)

    def _verify_grant_active() -> None:
        if not active_grants_for_user(actor.user).filter(id=actor.grant.id).exists():
            raise PermissionDenied("Active workspace grant is missing or revoked.")

    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])
        return execute_idempotent_operation(
            scope=scope,
            actor_user=actor.user,
            raw_idempotency_key=clean_key,
            payload=payload,
            work_fn=work_fn,
            pre_replay_check=_verify_grant_active,
        )


def _emit_com_outbox(
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    payload: dict[str, Any],
    correlation_id: uuid.UUID,
    occurred_at=None,
    event_id: uuid.UUID | None = None,
) -> IntegrationOutbox:
    now = occurred_at or timezone.now()
    outbox = IntegrationOutbox.objects.create(
        event_id=uuid.UUID(str(payload["event_id"])) if payload.get("event_id") else event_id or uuid.uuid4(),
        event_type=event_type,
        schema_version=1,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
        occurred_at=now,
        available_at=now,
        correlation_id=correlation_id,
    )
    transaction.on_commit(lambda oid=outbox.id: schedule_outbox_dispatch(oid))
    return outbox


def _safe_emit_com_realtime(
    *,
    event_type: str,
    resource_type: str,
    resource_id: uuid.UUID,
    version: int,
    status_value: str,
    correlation_id: uuid.UUID,
    occurred_at=None,
) -> None:
    try:
        payload: dict[str, Any] = {
            "event_id": str(uuid.uuid4()),
            "event_type": event_type,
            "schema_version": 1,
            "resource_type": resource_type,
            "resource_id": str(resource_id),
            "version": max(1, int(version)),
            "status": status_value,
            "occurred_at": (occurred_at or timezone.now()).isoformat(),
            "correlation_id": str(correlation_id),
        }
        envelope = validate_realtime_envelope(payload)
        emit_workspace_event("workspace_administration", envelope)
    except (RedisError, Exception):
        logger.warning(
            "FR-COM realtime dispatch skipped after non-fatal error",
            extra={"resource_id": str(resource_id), "event_type": event_type},
            exc_info=True,
        )


def validate_external_message_privacy(*, subject: str, body: str) -> tuple[str, str]:
    """Validate external SMS/Email/WhatsApp message contains zero clinical/PHI/secret leaks."""
    try:
        clean_subject, clean_body = validate_safe_notification_copy(title=subject, message=body)
    except ValueError as exc:
        raise NextCareApiError(
            code="EXTERNAL_PHI_PROHIBITED",
            message=str(exc),
            status_code=400,
        ) from exc
    combined = f"{clean_subject}\n{clean_body}"
    if CLINICAL_PHI_FORBIDDEN_RE.search(combined):
        raise NextCareApiError(
            code="EXTERNAL_PHI_PROHIBITED",
            message=(
                "External SMS/Email/WhatsApp messages must not contain confidential clinical "
                "details (diagnosis, lab values, medications, or clinical notes)."
            ),
            status_code=400,
        )
    return clean_subject, clean_body


def mask_destination(channel: str, raw_destination: str) -> str:
    clean = (raw_destination or "").strip()
    if not clean:
        return ""
    if channel == CommunicationChannel.EMAIL and "@" in clean:
        local, domain = clean.split("@", 1)
        head = local[:2] if len(local) >= 2 else local[:1]
        return f"{head}***@{domain}"
    if len(clean) >= 4:
        return f"{'*' * max(2, len(clean) - 4)}{clean[-4:]}"
    return "***"


def render_safe_template(template_str: str, context: dict[str, Any]) -> str:
    rendered = template_str
    for key, val in context.items():
        rendered = rendered.replace("{" + str(key) + "}", str(val))
    return rendered.strip()


def _extract_template_placeholders(text: str) -> set[str]:
    cleaned_no_valid = TEMPLATE_PLACEHOLDER_RE.sub("", text or "")
    if "{" in cleaned_no_valid or "}" in cleaned_no_valid:
        raise NextCareApiError(
            code="EXTERNAL_PHI_PROHIBITED",
            message="Malformed template placeholder syntax is not allowed on external channels.",
            status_code=400,
        )
    return set(TEMPLATE_PLACEHOLDER_RE.findall(text or ""))


def _validate_external_template_definition(
    *, subject_template: str, body_template: str
) -> set[str]:
    placeholders = _extract_template_placeholders(subject_template) | _extract_template_placeholders(
        body_template
    )
    disallowed = placeholders - SAFE_EXTERNAL_TEMPLATE_PLACEHOLDERS
    if disallowed:
        raise NextCareApiError(
            code="EXTERNAL_PHI_PROHIBITED",
            message=(
                "External templates may use only allowlisted non-clinical placeholders; "
                f"disallowed placeholders: {', '.join(sorted(disallowed))}."
            ),
            status_code=400,
        )
    sample_subject = TEMPLATE_PLACEHOLDER_RE.sub("REF1", subject_template)
    sample_body = TEMPLATE_PLACEHOLDER_RE.sub("REF1", body_template)
    validate_external_message_privacy(subject=sample_subject, body=sample_body)
    return placeholders


def _validate_and_render_external_template(
    *, template: NotificationTemplate, context: dict[str, Any]
) -> tuple[str, str]:
    if template.contains_phi_allowed:
        raise NextCareApiError(
            code="EXTERNAL_PHI_PROHIBITED",
            message="Templates permitting PHI cannot be used on external channels.",
            status_code=400,
        )
    required_keys = _validate_external_template_definition(
        subject_template=template.subject_template,
        body_template=template.body_template,
    )
    extra_keys = {str(k) for k in context} - SAFE_EXTERNAL_TEMPLATE_PLACEHOLDERS
    if extra_keys:
        raise NextCareApiError(
            code="EXTERNAL_PHI_PROHIBITED",
            message=(
                "External dispatch context contains unapproved fields: "
                f"{', '.join(sorted(extra_keys))}."
            ),
            status_code=400,
        )
    missing_keys = required_keys - {str(k) for k in context}
    if missing_keys:
        raise NextCareApiError(
            code="EXTERNAL_TEMPLATE_CONTEXT_INCOMPLETE",
            message=(
                "Missing required template placeholders for external dispatch: "
                f"{', '.join(sorted(missing_keys))}."
            ),
            status_code=400,
        )

    sanitized_ctx: dict[str, str] = {}
    for key in required_keys:
        raw_val = context.get(key)
        if raw_val is None or isinstance(raw_val, (bool, dict, list, tuple)):
            raise NextCareApiError(
                code="EXTERNAL_PHI_PROHIBITED",
                message=f"Placeholder '{key}' must be a scalar non-clinical value.",
                status_code=400,
            )
        val_str = str(raw_val).strip()
        max_len = 120 if key in SAFE_ANNOUNCEMENT_PLACEHOLDERS else 64
        if not val_str or len(val_str) > max_len or "\n" in val_str or "\r" in val_str:
            raise NextCareApiError(
                code="EXTERNAL_PHI_PROHIBITED",
                message=f"Placeholder '{key}' must be 1..{max_len} single-line characters.",
                status_code=400,
            )
        if "{" in val_str or "}" in val_str:
            raise NextCareApiError(
                code="EXTERNAL_PHI_PROHIBITED",
                message=f"Placeholder '{key}' must not contain template braces.",
                status_code=400,
            )
        if (
            key in SAFE_STRUCTURED_PLACEHOLDERS
            and key not in ("department", "store")
            and not SAFE_SCALAR_VALUE_RE.match(val_str)
        ):
                raise NextCareApiError(
                    code="EXTERNAL_PHI_PROHIBITED",
                    message=(
                        f"Placeholder '{key}' must match safe structured identifier/date characters."
                    ),
                    status_code=400,
                )
        sanitized_ctx[key] = val_str

    subject = render_safe_template(template.subject_template, sanitized_ctx)
    body_text = render_safe_template(template.body_template, sanitized_ctx)
    if TEMPLATE_PLACEHOLDER_RE.search(subject) or TEMPLATE_PLACEHOLDER_RE.search(body_text):
        raise NextCareApiError(
            code="EXTERNAL_TEMPLATE_CONTEXT_INCOMPLETE",
            message="Unrendered placeholders remain in external communication message.",
            status_code=400,
        )
    return validate_external_message_privacy(subject=subject, body=body_text)


def _validate_and_render_in_app_template(
    *, template: NotificationTemplate, context: dict[str, Any]
) -> tuple[str, str]:
    """Render in-app templates without silently leaking unresolved placeholders."""
    required_keys = _extract_template_placeholders(template.subject_template) | _extract_template_placeholders(
        template.body_template
    )
    disallowed = required_keys - SAFE_EXTERNAL_TEMPLATE_PLACEHOLDERS
    if disallowed:
        raise NextCareApiError(
            code="INVALID_TEMPLATE_VARIABLE",
            message=f"Unsupported in-app template variables: {', '.join(sorted(disallowed))}.",
            status_code=400,
        )
    missing_keys = required_keys - {str(k) for k in context}
    if missing_keys:
        raise NextCareApiError(
            code="TEMPLATE_CONTEXT_INCOMPLETE",
            message=f"Missing required template variables: {', '.join(sorted(missing_keys))}.",
            status_code=400,
        )
    subject = render_safe_template(template.subject_template, context)
    body_text = render_safe_template(template.body_template, context)
    return validate_safe_notification_copy(title=subject, message=body_text)


def _validate_in_app_template_definition(*, subject_template: str, body_template: str) -> None:
    placeholders = _extract_template_placeholders(subject_template) | _extract_template_placeholders(body_template)
    disallowed = placeholders - SAFE_EXTERNAL_TEMPLATE_PLACEHOLDERS
    if disallowed:
        raise NextCareApiError(
            code="INVALID_TEMPLATE_VARIABLE",
            message=f"Unsupported in-app template variables: {', '.join(sorted(disallowed))}.",
            status_code=400,
        )


def _assert_dispatch_event_allowed_for_actor(
    *, request, actor: ComActorContext, event_type: str
) -> None:
    if actor.role_code in TRUSTED_EVENT_INGEST_ROLES:
        return
    allowed_prefixes = ROLE_DISPATCH_EVENT_PREFIXES.get(actor.role_code, ())
    if allowed_prefixes and event_type.startswith(allowed_prefixes):
        return
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action="auth.permission_denied",
        module_code="FR-COM",
        resource_type="CommunicationDispatch",
        outcome=AuditOutcome.DENIED,
        reason="unauthorized_event_type_for_role",
        after_snapshot={"event_type": event_type},
    )
    raise PermissionDenied(
        f"Role '{actor.role_code}' is not authorized to dispatch '{event_type}'."
    )


def _assert_trusted_source_module(*, source_module: str, event_type: str) -> str:
    clean_src = (source_module or "").strip().upper()
    if not clean_src:
        raise NextCareApiError(
            code="UNTRUSTED_EVENT_SOURCE",
            message="source_module is required for trusted domain event ingestion.",
            status_code=400,
        )
    allowed_sources: set[str] = set()
    evt_prefix = event_type.split(".", 1)[0].upper()
    allowed_sources.update({evt_prefix, f"FR-{evt_prefix}"})
    for mod_key, evts in FR_COM_SUBSCRIBED_DOMAIN_EVENTS.items():
        if event_type in evts:
            allowed_sources.update({mod_key.upper(), f"FR-{mod_key.upper()}"})
    if clean_src not in allowed_sources:
        raise NextCareApiError(
            code="UNTRUSTED_EVENT_SOURCE",
            message=(
                f"source_module '{clean_src}' is not authorized producer for '{event_type}'."
            ),
            status_code=400,
        )
    return clean_src


def _user_belongs_to_hospital(user: User, hospital: HospitalProfile) -> bool:
    if Patient.objects.filter(portal_user=user, hospital=hospital).exclude(identity_status=IdentityStatus.MERGED).exists():
        return True
    grants = active_grants_for_user(user).select_related("user_role__department")
    for grant in grants:
        department = grant.user_role.department
        if department is not None:
            if department.hospital_id == hospital.id:
                return True
        elif HospitalProfile.objects.filter(is_active=True).count() == 1 and hospital.is_active:
            # A department-free grant has no explicit hospital assignment.
            return HospitalProfile.objects.filter(pk=hospital.pk, is_active=True).exists()
    return False


def seed_default_templates_for_hospital(
    *, hospital: HospitalProfile, actor_user: User
) -> int:
    """Idempotently seed approved EN/TE/UR default communication templates for a hospital."""
    created_count = 0
    for item in APPROVED_DEFAULT_TEMPLATES:
        for ch in (
            CommunicationChannel.IN_APP,
            CommunicationChannel.SMS,
            CommunicationChannel.EMAIL,
            CommunicationChannel.WHATSAPP,
        ):
            _, created = NotificationTemplate.objects.get_or_create(
                hospital=hospital,
                template_code=item["template_code"],
                language=item["language"],
                channel=ch,
                defaults={
                    "event_type": item["event_type"],
                    "subject_template": item["subject_template"],
                    "body_template": item["body_template"],
                    "contains_phi_allowed": False,
                    "is_active": True,
                    "created_by": actor_user,
                    "updated_by": actor_user,
                },
            )
            if created:
                created_count += 1
    return created_count


# ---------------------------------------------------------------------------
# User Preferences (Self-Service per User)
# ---------------------------------------------------------------------------


def get_or_create_user_preference(user: User) -> NotificationPreference:
    pref, _ = NotificationPreference.objects.get_or_create(user=user)
    return pref


def update_user_preference(request, data: dict[str, Any]) -> NotificationPreference:
    pref = get_or_create_user_preference(request.user)
    muted = list(data.get("muted_event_types") or [])
    invalid = [et for et in muted if et not in APPROVED_NOTIFICATION_EVENT_TYPES]
    if invalid:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Unsupported muted_event_types: {', '.join(invalid)}.",
            status_code=400,
        )
    disallowed_mute = [et for et in muted if et in CRITICAL_NON_MUTABLE_EVENTS]
    if disallowed_mute:
        raise NextCareApiError(
            code="CRITICAL_ALERT_NON_MUTABLE",
            message="Safety-critical clinical and system alerts cannot be muted.",
            status_code=409,
        )
    with transaction.atomic():
        pref = NotificationPreference.objects.select_for_update().get(id=pref.id)
        if "preferred_language" in data:
            pref.preferred_language = data["preferred_language"]
        if "allow_in_app" in data:
            pref.allow_in_app = bool(data["allow_in_app"])
        if "allow_sms" in data:
            pref.allow_sms = bool(data["allow_sms"])
        if "allow_email" in data:
            pref.allow_email = bool(data["allow_email"])
        if "allow_whatsapp" in data:
            pref.allow_whatsapp = bool(data["allow_whatsapp"])
        for field in ("email_opt_in", "sms_opt_in"):
            if field in data:
                setattr(pref, field, bool(data[field]))
        if "whatsapp_opt_in" in data:
            pref.whatsapp_opt_in = bool(data["whatsapp_opt_in"])
        if "muted_event_types" in data:
            pref.muted_event_types = muted
        if "quiet_hours_start" in data:
            pref.quiet_hours_start = data["quiet_hours_start"]
        if "quiet_hours_end" in data:
            pref.quiet_hours_end = data["quiet_hours_end"]
        pref.save()

        grant = getattr(request, "active_grant", None)
        role_code = grant.user_role.role.code if grant else ""
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=role_code,
            action="com.preference.updated",
            module_code="FR-COM",
            resource_type="NotificationPreference",
            resource_id=pref.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "preferred_language": pref.preferred_language,
                "allow_sms": pref.allow_sms,
                "allow_email": pref.allow_email,
                "allow_whatsapp": pref.allow_whatsapp,
            },
        )
    return pref


# ---------------------------------------------------------------------------
# Templates (EN / TE / UR)
# ---------------------------------------------------------------------------


def list_templates_queryset(request):
    actor = resolve_com_actor_context(
        request,
        required_permissions=[("FR-COM", "template", PermissionAction.VIEW)],
        audit_resource_type="NotificationTemplate",
    )
    qs = NotificationTemplate.objects.filter(hospital=actor.hospital)
    if lang := (request.query_params.get("language") or "").strip():
        qs = qs.filter(language=lang)
    if ch := (request.query_params.get("channel") or "").strip():
        qs = qs.filter(channel=ch)
    if evt := (request.query_params.get("event_type") or "").strip():
        qs = qs.filter(event_type=evt)
    return qs.order_by("template_code", "language", "channel", "id")


def upsert_notification_template(
    request, data: dict[str, Any]
) -> tuple[NotificationTemplate, bool]:
    actor = resolve_com_actor_context(
        request,
        required_permissions=[("FR-COM", "template", PermissionAction.CONFIGURE)],
        audit_resource_type="NotificationTemplate",
    )
    if data["event_type"] not in APPROVED_NOTIFICATION_EVENT_TYPES:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Unsupported event_type '{data['event_type']}'.",
            status_code=400,
        )
    _assert_dispatch_event_allowed_for_actor(
        request=request, actor=actor, event_type=data["event_type"]
    )
    dest_override = (data.get("destination_override") or "").strip()
    if dest_override and not has_scoped_permission(
        actor.user,
        actor.grant,
        module_code="FR-COM",
        resource_code="template",
        action=PermissionAction.CONFIGURE,
    ):
        raise PermissionDenied(
            "Only authorized FR-COM administrators may override registered recipient destinations."
        )
    if data["channel"] != CommunicationChannel.IN_APP:
        _validate_external_template_definition(
            subject_template=data["subject_template"],
            body_template=data["body_template"],
        )
    else:
        _validate_in_app_template_definition(
            subject_template=data["subject_template"],
            body_template=data["body_template"],
        )

    payload_for_hash = {
        "template_code": data["template_code"],
        "event_type": data["event_type"],
        "language": data["language"],
        "channel": data["channel"],
        "subject_template": data["subject_template"].strip(),
        "body_template": data["body_template"].strip(),
        "is_active": bool(data.get("is_active", True)),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        obj = (
            NotificationTemplate.objects.select_for_update()
            .filter(
                hospital=actor.hospital,
                template_code=data["template_code"],
                language=data["language"],
                channel=data["channel"],
            )
            .first()
        )
        def snapshot(template):
            NotificationTemplateVersion.objects.get_or_create(
                template=template, version=template.version,
                defaults={"recorded_by": template.updated_by, "snapshot": {
                    field: getattr(template, field) for field in (
                        "template_code", "event_type", "language", "channel",
                        "subject_template", "body_template", "is_active",
                    )
                }},
            )

        created = False
        if obj is None:
            obj = NotificationTemplate.objects.create(
                hospital=actor.hospital,
                template_code=data["template_code"],
                event_type=data["event_type"],
                language=data["language"],
                channel=data["channel"],
                subject_template=data["subject_template"].strip(),
                body_template=data["body_template"].strip(),
                contains_phi_allowed=False,
                is_active=bool(data.get("is_active", True)),
                created_by=actor.user,
                updated_by=actor.user,
            )
            created = True
        else:
            snapshot(obj)
            obj.event_type = data["event_type"]
            obj.subject_template = data["subject_template"].strip()
            obj.body_template = data["body_template"].strip()
            obj.is_active = bool(data.get("is_active", True))
            obj.version += 1
            obj.updated_by = actor.user
            obj.save()
        snapshot(obj)

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="com.template.configured",
            module_code="FR-COM",
            resource_type="NotificationTemplate",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "template_code": obj.template_code,
                "language": obj.language,
                "channel": obj.channel,
                "version": obj.version,
            },
        )
        return (201 if created else 200), {"template_id": str(obj.id), "created": created}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-COM:template:configure",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return NotificationTemplate.objects.get(id=body["template_id"]), (
        replayed or not body.get("created", False)
    )


# ---------------------------------------------------------------------------
# Delivery Dispatch, Failure Handling & Retries
# ---------------------------------------------------------------------------


def hospital_default_language(hospital):
    from apps.administration.models import SystemConfiguration
    now = timezone.now()
    config = SystemConfiguration.objects.filter(config_key="FR_COM_LANGUAGE_" + str(hospital.id),
        effective_from__lte=now).filter(Q(effective_to__isnull=True) | Q(effective_to__gt=now)).first()
    value = config.config_value.get("language") if config and isinstance(config.config_value, dict) else None
    return value if value in TemplateLanguage.values else TemplateLanguage.EN


def _resolve_recipient_and_preferences(
    *,
    hospital: HospitalProfile,
    recipient_user_id: uuid.UUID | None,
    recipient_patient_id: uuid.UUID | None,
    requested_language: str | None,
    channel: str,
) -> tuple[User | None, Patient | None, NotificationPreference | None, str, str]:
    rec_user = None
    if recipient_user_id is not None:
        rec_user = User.objects.filter(
            id=recipient_user_id, is_active=True, account_state=AccountState.ACTIVE
        ).first()
        if rec_user is None or not _user_belongs_to_hospital(rec_user, hospital):
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Recipient user was not found.", status_code=404
            )
    rec_patient = None
    if recipient_patient_id is not None:
        rec_patient = Patient.objects.filter(
            id=recipient_patient_id, hospital=hospital
        ).first()
        if rec_patient is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Recipient patient was not found.", status_code=404
            )
        if rec_patient.identity_status == IdentityStatus.MERGED:
            raise NextCareApiError(
                code="PATIENT_MERGED_CANONICAL_REQUIRED",
                message="Merged patient records cannot receive direct dispatches.",
                status_code=409,
            )
        if (
            rec_user is not None
            and rec_patient.portal_user_id is not None
            and rec_patient.portal_user_id != rec_user.id
        ):
            raise NextCareApiError(
                code="RECIPIENT_MISMATCH",
                message="recipient_user_id does not match the patient portal user.",
                status_code=409,
            )
        if (
            rec_user is None
            and rec_patient.portal_user_id is not None
            and rec_patient.portal_user.is_active
        ):
            rec_user = rec_patient.portal_user

    pref = NotificationPreference.objects.filter(user=rec_user).first() if rec_user else None

    lang = requested_language or ""
    if not lang and pref is not None:
        lang = pref.preferred_language
    if not lang and rec_patient is not None and rec_patient.preferred_language in TemplateLanguage.values:
        lang = rec_patient.preferred_language
    if lang not in TemplateLanguage.values:
        lang = hospital_default_language(hospital)

    raw_dest = ""
    if channel == CommunicationChannel.EMAIL:
        raw_dest = (
            (rec_patient.email if rec_patient and rec_patient.email else "")
            or (rec_user.email if rec_user and rec_user.email else "")
        )
    elif channel in (CommunicationChannel.SMS, CommunicationChannel.WHATSAPP):
        raw_dest = (
            (
                (rec_patient.mobile_primary or rec_patient.mobile_secondary or "")
                if rec_patient
                else ""
            )
            or (rec_user.phone if rec_user and rec_user.phone else "")
        )

    return rec_user, rec_patient, pref, lang, raw_dest


def _is_suppressed_by_preference(
    *, pref: NotificationPreference | None, channel: str, event_type: str
) -> bool:
    consent_field = {CommunicationChannel.EMAIL: "email_opt_in", CommunicationChannel.SMS: "sms_opt_in",
                     CommunicationChannel.WHATSAPP: "whatsapp_opt_in"}.get(channel)
    if consent_field and (pref is None or not getattr(pref, consent_field)):
        return True
    if event_type in CRITICAL_NON_MUTABLE_EVENTS or pref is None:
        return False
    if event_type in (pref.muted_event_types or []):
        return True
    if channel == CommunicationChannel.IN_APP:
        return not pref.allow_in_app
    if channel == CommunicationChannel.SMS:
        return not pref.allow_sms
    if channel == CommunicationChannel.EMAIL:
        return not pref.allow_email
    if channel == CommunicationChannel.WHATSAPP:
        return not pref.allow_whatsapp or not pref.whatsapp_opt_in
    return False


def _attempt_external_delivery(
    *,
    dispatch: CommunicationDispatch,
    raw_destination: str,
    correlation_id: uuid.UUID,
) -> None:
    now = timezone.now()
    from .adapters import hospital_channel_enabled, unavailable
    adapter = get_external_channel_adapter(dispatch.channel)
    dispatch.provider_key = getattr(adapter, "adapter_key", "fail_closed")
    dispatch.dispatched_at = now
    try:
        if getattr(dispatch, "hospital_id", None) and not hospital_channel_enabled(dispatch.hospital_id, dispatch.channel):
            raise unavailable(dispatch.channel)
        result = adapter.send(
            channel=dispatch.channel,
            destination=raw_destination,
            subject=dispatch.rendered_subject,
            body=dispatch.rendered_body,
            language=dispatch.language,
            correlation_id=correlation_id,
            template_code=dispatch.template.template_code if dispatch.template_id else "",
        )
        dispatch.provider_message_id = str((result or {}).get("provider_message_id") or "")[:120]
        confirmed = (result or {}).get("delivery_confirmed") is True
        dispatch.status = DeliveryStatus.DELIVERED if confirmed else DeliveryStatus.SENT
        dispatch.delivered_at = now if confirmed else None
        dispatch.last_error_code = ""
        dispatch.last_error_message = ""
        dispatch.next_retry_at = None
    except NextCareApiError as exc:
        dispatch.status = (
            DeliveryStatus.BLOCKED_PROVIDER_UNAVAILABLE
            if exc.status_code == 424
            else DeliveryStatus.FAILED
        )
        dispatch.last_error_code = exc.code[:80]
        dispatch.last_error_message = exc.message[:300]
        dispatch.next_retry_at = now + timezone.timedelta(minutes=5) if exc.code == "RATE_LIMITED" else None
    except Exception:
        dispatch.status = DeliveryStatus.FAILED
        dispatch.last_error_code = "SUBMISSION_UNKNOWN"
        dispatch.last_error_message = "Submission outcome unknown; reconcile with provider before retry."
        dispatch.next_retry_at = None


def list_dispatches_queryset(request):
    actor = resolve_com_actor_context(
        request,
        required_permissions=[("FR-COM", "dispatch", PermissionAction.VIEW)],
        audit_resource_type="CommunicationDispatch",
    )
    qs = CommunicationDispatch.objects.select_related(
        "template", "notification", "recipient_user"
    ).filter(hospital=actor.hospital)
    if not actor.is_hospital_scoped:
        qs = qs.filter(Q(dispatched_by=actor.user) | Q(recipient_user=actor.user))
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    if ch := (request.query_params.get("channel") or "").strip():
        qs = qs.filter(channel=ch)
    if evt := (request.query_params.get("event_type") or "").strip():
        qs = qs.filter(event_type=evt)
    if search := (request.query_params.get("search") or "").strip():
        qs = qs.filter(Q(dispatch_number__icontains=search) | Q(event_type__icontains=search))
    from django.utils.dateparse import parse_date
    from rest_framework.exceptions import ValidationError
    for key, lookup in (("from", "created_at__date__gte"), ("through", "created_at__date__lte")):
        if value := request.query_params.get(key):
            parsed = parse_date(value)
            if parsed is None:
                raise ValidationError({key: "Use an ISO date."})
            qs = qs.filter(**{lookup: parsed})
    return qs.order_by("-created_at", "id")


def create_communication_dispatch(
    request, data: dict[str, Any]
) -> tuple[CommunicationDispatch, bool]:
    actor = resolve_com_actor_context(
        request,
        required_permissions=[("FR-COM", "dispatch", PermissionAction.CREATE)],
        audit_resource_type="CommunicationDispatch",
    )
    scheduled_at = data.get("scheduled_at")
    if scheduled_at and (scheduled_at <= timezone.now() or data["channel"] == CommunicationChannel.IN_APP):
        raise NextCareApiError(code="INVALID_SCHEDULE", message="Schedule a future external delivery only.", status_code=400)
    if data["event_type"] not in APPROVED_NOTIFICATION_EVENT_TYPES:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Unsupported event_type '{data['event_type']}'.",
            status_code=400,
        )
    _assert_dispatch_event_allowed_for_actor(
        request=request, actor=actor, event_type=data["event_type"]
    )
    dest_override = (data.get("destination_override") or "").strip()
    if dest_override and not has_scoped_permission(
        actor.user,
        actor.grant,
        module_code="FR-COM",
        resource_code="template",
        action=PermissionAction.CONFIGURE,
    ):
        raise PermissionDenied(
            "Only authorized FR-COM administrators may override registered recipient destinations."
        )

    rec_user, rec_patient, pref, lang, raw_dest = _resolve_recipient_and_preferences(
        hospital=actor.hospital,
        recipient_user_id=data.get("recipient_user_id"),
        recipient_patient_id=data.get("recipient_patient_id"),
        requested_language=data.get("language") or None,
        channel=data["channel"],
    )
    if rec_user is None and rec_patient is None:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Provide recipient_user_id or recipient_patient_id.",
            status_code=400,
        )

    template = None
    ctx = dict(data.get("context") or {})
    if data["channel"] != CommunicationChannel.IN_APP and not data.get("template_code"):
        raise NextCareApiError(
            code="EXTERNAL_TEMPLATE_REQUIRED",
            message="External SMS/Email/WhatsApp dispatches require an approved non-PHI template_code.",
            status_code=400,
        )
    if data.get("template_code"):
        norm_tpl_code = data["template_code"].strip().upper()
        template = (
            NotificationTemplate.objects.filter(
                hospital=actor.hospital,
                template_code=norm_tpl_code,
                channel=data["channel"],
                language=lang,
                is_active=True,
            ).first()
            or NotificationTemplate.objects.filter(
                hospital=actor.hospital,
                template_code=norm_tpl_code,
                channel=data["channel"],
                language=TemplateLanguage.EN,
                is_active=True,
            ).first()
        )
        if template is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Matching active notification template was not found.",
                status_code=404,
            )
        if template.event_type != data["event_type"]:
            raise NextCareApiError(
                code="TEMPLATE_EVENT_MISMATCH",
                message="Selected notification template does not match dispatch event_type.",
                status_code=409,
            )
        if data["channel"] != CommunicationChannel.IN_APP:
            subject, body_text = _validate_and_render_external_template(
                template=template, context=ctx
            )
        else:
            subject, body_text = _validate_and_render_in_app_template(
                template=template, context=ctx
            )
    else:
        subject = (data.get("subject") or "").strip()
        body_text = (data.get("body") or "").strip()

    if data["channel"] == CommunicationChannel.IN_APP:
        try:
            subject, body_text = validate_safe_notification_copy(title=subject, message=body_text)
        except ValueError as exc:
            raise NextCareApiError(
                code="VALIDATION_ERROR", message=str(exc), status_code=400
            ) from exc

    if dest_override and dest_override != raw_dest:
        raise NextCareApiError(code="DESTINATION_MISMATCH",
            message="Queued delivery requires the recipient's registered contact.", status_code=400)
    effective_dest = raw_dest
    if (
        data["channel"] != CommunicationChannel.IN_APP
        and not effective_dest
        and not _is_suppressed_by_preference(
            pref=pref, channel=data["channel"], event_type=data["event_type"]
        )
    ):
        raise NextCareApiError(
            code="DESTINATION_MISSING",
            message=f"Recipient contact destination is required for {data['channel']} dispatch.",
            status_code=400,
        )

    payload_for_hash = {
        "event_type": data["event_type"],
        "event_key": data["event_key"],
        "channel": data["channel"],
        "language": lang,
        "recipient_user_id": str(rec_user.id) if rec_user else None,
        "recipient_patient_id": str(rec_patient.id) if rec_patient else None,
        "subject": subject,
        "body": body_text,
        "scheduled_at": scheduled_at,
    }

    def _work() -> tuple[int, dict[str, Any]]:
        dedup_key = f"{data['event_key']}:{data['channel']}:{rec_user.id if rec_user else rec_patient.id}"
        existing = CommunicationDispatch.objects.filter(dedup_key=dedup_key).first()
        if existing is not None:
            return 200, {"dispatch_id": str(existing.id), "reused": True}

        dsp_num, _, _ = allocate_sequence_number(
            "COM_DISPATCH", default_prefix="COMDSP", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()

        suppressed = _is_suppressed_by_preference(
            pref=pref, channel=data["channel"], event_type=data["event_type"]
        )
        linked_notif = None
        initial_status = (
            DeliveryStatus.SUPPRESSED_BY_PREFERENCE if suppressed else DeliveryStatus.PENDING
        )

        try:
            with transaction.atomic():
                dispatch = CommunicationDispatch.objects.create(
                    dispatch_number=dsp_num,
                    hospital=actor.hospital,
                    template=template,
                    template_version=template.version if template else None,
                    dedup_key=dedup_key,
                    event_type=data["event_type"],
                    event_key=data["event_key"],
                    source_module=(data.get("source_module") or "FR-COM").strip(),
                    resource_type=data["resource_type"],
                    resource_id=data.get("resource_id"),
                    recipient_user=rec_user,
                    recipient_patient_id=rec_patient.id if rec_patient else None,
                    channel=data["channel"],
                    language=lang,
                    destination_masked=mask_destination(data["channel"], effective_dest),
                    rendered_subject=subject[:160],
                    rendered_body=body_text,
                    status=DeliveryStatus.SCHEDULED if scheduled_at and not suppressed else initial_status,
                    scheduled_at=scheduled_at,
                    max_retries=data.get("max_retries", 3),
                    correlation_id=corr_id,
                    dispatched_by=actor.user,
                )
        except IntegrityError as exc:
            if "dedup_key" in str(exc) or "uq_" in str(exc):
                existing_row = CommunicationDispatch.objects.get(dedup_key=dedup_key)
                return 200, {"dispatch_id": str(existing_row.id), "reused": True}
            raise

        if not suppressed:
            if data["channel"] == CommunicationChannel.IN_APP:
                if rec_user is None:
                    dispatch.status = DeliveryStatus.FAILED
                    dispatch.last_error_code = "NO_PORTAL_USER"
                    dispatch.last_error_message = "In-app notification requires active User account."
                else:
                    notifs = create_notifications_for_users(
                        record_delivery=False,
                        recipient_users=[rec_user],
                        event_type=data["event_type"],
                        event_key=data["event_key"],
                        title=subject[:160],
                        message=body_text[:400],
                        resource_type=data["resource_type"],
                        resource_id=data.get("resource_id"),
                        module_code=(data.get("source_module") or "FR-COM").strip(),
                        workspace_slug=(data.get("workspace_slug") or ""),
                        department_id=data.get("department_id"),
                        priority=data.get("priority", NotificationPriority.NORMAL),
                        action_path=data.get("action_path") or "",
                        correlation_id=corr_id,
                        created_by=actor.user,
                    )
                    if notifs:
                        linked_notif = notifs[0]
                        dispatch.notification = linked_notif
                        dispatch.status = DeliveryStatus.DELIVERED
                        dispatch.provider_key = "internal_notifications"
                        dispatch.dispatched_at = now
                        dispatch.delivered_at = now
                    else:
                        dispatch.status = DeliveryStatus.FAILED
                        dispatch.last_error_code = "IN_APP_SKIPPED"
                        dispatch.last_error_message = "Recipient user is inactive."
            else:
                # The periodic worker resolves registered contact details after commit.
                # External calls must never run inside the business transaction.
                dispatch.status = DeliveryStatus.SCHEDULED if scheduled_at else DeliveryStatus.PENDING
            dispatch.save()

        if dispatch.status in (DeliveryStatus.FAILED, DeliveryStatus.BLOCKED_PROVIDER_UNAVAILABLE):
            _emit_com_outbox(
                event_type="com.dispatch.failed.v1",
                aggregate_type="CommunicationDispatch",
                aggregate_id=dispatch.id,
                payload={
                    "dispatch_id": str(dispatch.id),
                    "dispatch_number": dispatch.dispatch_number,
                    "channel": dispatch.channel,
                    "status": dispatch.status,
                    "error_code": dispatch.last_error_code,
                },
                correlation_id=corr_id,
                occurred_at=now,
            )

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="com.dispatch.recorded",
            module_code="FR-COM",
            resource_type="CommunicationDispatch",
            resource_id=dispatch.id,
            outcome=(
                AuditOutcome.SUCCESS
                if dispatch.status in (DeliveryStatus.PENDING, DeliveryStatus.DELIVERED, DeliveryStatus.SENT, DeliveryStatus.SUPPRESSED_BY_PREFERENCE)
                else AuditOutcome.FAILURE
            ),
            after_snapshot={
                "dispatch_number": dispatch.dispatch_number,
                "channel": dispatch.channel,
                "status": dispatch.status,
            },
        )
        transaction.on_commit(
            lambda did=dispatch.id, st=dispatch.status, crid=corr_id, ts=now: _safe_emit_com_realtime(
                event_type="com.dispatch.updated",
                resource_type="com_dispatch",
                resource_id=did,
                version=1,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
        return 201, {"dispatch_id": str(dispatch.id), "reused": False}

    status_code, body, replayed = _execute_serialized_idempotent(
        scope="FR-COM:dispatch:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    obj = CommunicationDispatch.objects.select_related(
        "template", "notification", "recipient_user"
    ).get(id=body["dispatch_id"])
    return obj, (replayed or bool(body.get("reused", False)) or status_code == 200)


def retry_communication_dispatch(
    request, dispatch_id_raw: str, data: dict[str, Any]
) -> CommunicationDispatch:
    did = parse_uuid_or_404(dispatch_id_raw, "CommunicationDispatch")
    actor = resolve_com_actor_context(
        request,
        required_permissions=[("FR-COM", "dispatch", PermissionAction.UPDATE)],
        audit_resource_type="CommunicationDispatch",
        audit_resource_id=did,
    )
    obj = CommunicationDispatch.objects.filter(id=did, hospital=actor.hospital).first()
    if obj is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Communication dispatch was not found.", status_code=404
        )
    if not actor.is_hospital_scoped and obj.dispatched_by_id != actor.user.id:
        raise PermissionDenied("Only the dispatcher may retry this delivery.")

    with transaction.atomic():
        locked = CommunicationDispatch.objects.select_for_update().get(id=obj.id)
        if locked.last_error_code == "SUBMISSION_UNKNOWN":
            raise NextCareApiError(code="RECONCILIATION_REQUIRED", message="Reconcile the provider outcome before retrying.", status_code=409)
        if locked.status == DeliveryStatus.DELIVERED:
            return CommunicationDispatch.objects.select_related(
                "template", "notification", "recipient_user"
            ).get(id=locked.id)
        if locked.status not in (
            DeliveryStatus.FAILED,
            DeliveryStatus.BLOCKED_PROVIDER_UNAVAILABLE,
        ):
            raise NextCareApiError(
                code="INVALID_DISPATCH_STATE",
                message=f"Dispatches in status '{locked.status}' cannot be retried.",
                status_code=409,
            )
        if locked.retry_count >= locked.max_retries:
            raise NextCareApiError(
                code="MAX_RETRIES_EXCEEDED",
                message=f"Retry limit ({locked.max_retries}) exceeded for dispatch '{locked.dispatch_number}'.",
                status_code=409,
            )

        validate_external_message_privacy(
            subject=locked.rendered_subject, body=locked.rendered_body
        )
        rec_patient = (
            Patient.objects.filter(id=locked.recipient_patient_id, hospital=actor.hospital).first()
            if locked.recipient_patient_id
            else None
        )
        raw_dest = (data.get("destination_override") or "").strip()
        if raw_dest and not has_scoped_permission(
            actor.user,
            actor.grant,
            module_code="FR-COM",
            resource_code="template",
            action=PermissionAction.CONFIGURE,
        ):
            raise PermissionDenied(
                "Only authorized FR-COM administrators may override recipient destinations on retry."
            )
        if locked.template_id is None or locked.template.contains_phi_allowed:
            raise NextCareApiError(
                code="EXTERNAL_TEMPLATE_REQUIRED",
                message="External retry requires an approved non-PHI template.",
                status_code=409,
            )
        registered_destination = ""
        if rec_patient is not None:
            registered_destination = (
                rec_patient.email if locked.channel == CommunicationChannel.EMAIL
                else (rec_patient.mobile_primary or rec_patient.mobile_secondary or "")
            ) or ""
        elif locked.recipient_user_id is not None:
            registered_destination = (
                locked.recipient_user.email if locked.channel == CommunicationChannel.EMAIL
                else (locked.recipient_user.phone or "")
            ) or ""
        if raw_dest and raw_dest != registered_destination:
            raise NextCareApiError(code="INVALID_DESTINATION",
                message="Retry must use the registered recipient destination.", status_code=400)

        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        now = timezone.now()
        locked.status = DeliveryStatus.PENDING
        locked.next_retry_at = None
        locked.retry_count += 1
        locked.save(update_fields=["status", "next_retry_at", "retry_count", "updated_at"])

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="com.dispatch.retried",
            module_code="FR-COM",
            resource_type="CommunicationDispatch",
            resource_id=locked.id,
            outcome=(
                AuditOutcome.SUCCESS
                if locked.status == DeliveryStatus.DELIVERED
                else AuditOutcome.FAILURE
            ),
            after_snapshot={
                "retry_count": locked.retry_count,
                "status": locked.status,
            },
        )
        transaction.on_commit(
            lambda dsp_id=locked.id, rc=locked.retry_count, st=locked.status, crid=corr_id, ts=now: _safe_emit_com_realtime(
                event_type="com.dispatch.updated",
                resource_type="com_dispatch",
                resource_id=dsp_id,
                version=rc + 1,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return CommunicationDispatch.objects.select_related(
        "template", "notification", "recipient_user"
    ).get(id=locked.id)


# ---------------------------------------------------------------------------
# Hospital Announcements & Canonical Multi-Module Event Ingestion
# ---------------------------------------------------------------------------


def list_announcements_queryset(request):
    actor = resolve_com_actor_context(
        request,
        required_permissions=[("FR-COM", "announcement", PermissionAction.VIEW)],
        audit_resource_type="HospitalAnnouncement",
    )
    qs = HospitalAnnouncement.objects.select_related("target_department").filter(
        hospital=actor.hospital
    )
    if not actor.is_hospital_scoped:
        qs = qs.filter(Q(target_department__isnull=True) | Q(target_department_id=actor.department_id))
    return qs.order_by("-published_at", "id")


def publish_hospital_announcement(
    request, data: dict[str, Any], *, existing_id=None, staff=False
) -> tuple[HospitalAnnouncement, bool]:
    actor = resolve_com_actor_context(
        request,
        required_permissions=[("FR-COM", "staff_announcement" if staff else "announcement", PermissionAction.CREATE)],
        audit_resource_type="HospitalAnnouncement",
    )
    title, message = validate_external_message_privacy(
        subject=data["title"], body=data["message"]
    )
    if data.get("publish_externally"):
        raise NextCareApiError(code="EXTERNAL_ANNOUNCEMENT_REQUIRES_WORKFLOW",
            message="External announcement publication is not configured.", status_code=424)
    target_dept = None
    if data.get("target_department_id") is not None:
        target_dept = Department.objects.filter(
            id=data["target_department_id"], hospital=actor.hospital, is_active=True
        ).first()
        if target_dept is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Target department was not found.", status_code=404
            )

    target_ws = (data.get("target_workspace_slug") or "").strip()
    if staff and (actor.workspace_slug != "hrms" or target_ws != "hrms" or data.get("target_role_codes")):
        raise PermissionDenied()
    if target_ws and not Workspace.objects.filter(slug=target_ws, is_enabled=True).exists():
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message=f"Target workspace '{target_ws}' was not found or is disabled.",
            status_code=404,
        )
    if not actor.is_hospital_scoped and (target_dept is None or target_dept.id != actor.department_id):
        raise PermissionDenied("Department-scoped publishers must target their own department.")
    target_roles = [r.strip() for r in (data.get("target_role_codes") or []) if r.strip()]
    if target_roles:
        valid_roles = set(Role.objects.filter(code__in=target_roles).values_list("code", flat=True))
        invalid_roles = sorted(set(target_roles) - valid_roles)
        if invalid_roles:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message=f"Unknown target_role_codes: {', '.join(invalid_roles)}.",
                status_code=400,
            )

    payload_for_hash = {
        "existing_id": str(existing_id) if existing_id else None,
        "title": title,
        "message": message,
        "language": data["language"],
        "target_workspace_slug": target_ws,
        "target_department_id": str(target_dept.id) if target_dept else None,
        "target_role_codes": target_roles,
    }

    def _work() -> tuple[int, dict[str, Any]]:
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        evt_id = uuid.uuid4()

        if existing_id:
            ann = HospitalAnnouncement.objects.select_for_update().get(pk=existing_id, hospital=actor.hospital)
            if ann.status not in (AnnouncementStatus.DRAFT, AnnouncementStatus.SCHEDULED):
                raise NextCareApiError(code="INVALID_ANNOUNCEMENT_STATE", message="Announcement cannot be published.", status_code=409)
            if ann.expires_at and ann.expires_at <= now:
                raise NextCareApiError(code="ANNOUNCEMENT_EXPIRED", message="Expiry has passed.", status_code=409)
            ann.title, ann.message, ann.language = title, message, data["language"]
            ann.target_workspace_slug, ann.target_department, ann.target_role_codes = target_ws, target_dept, target_roles
            ann.priority, ann.published_by, ann.published_at = data["priority"], actor.user, now
            ann.status, ann.outbox_event_id = AnnouncementStatus.PUBLISHED, evt_id
            ann.save()
        else:
            ann_num, _, _ = allocate_sequence_number("COM_ANNOUNCEMENT", default_prefix="ANN", default_padding=6)
            ann = HospitalAnnouncement.objects.create(
                announcement_number=ann_num, hospital=actor.hospital, title=title, message=message,
                language=data["language"], target_workspace_slug=target_ws, target_department=target_dept,
                target_role_codes=target_roles, priority=data["priority"],
                publish_externally=bool(data.get("publish_externally", False)),
                outbox_event_id=evt_id, created_by=actor.user, published_by=actor.user, published_at=now,
            )

        # Fan out into canonical internal Notification infrastructure without competing system
        created_notifs: list[Notification] = []
        from .services import resolve_scoped_recipients
        if staff:
            seen = set()
            for slug in Workspace.objects.filter(is_enabled=True).exclude(slug="patient").values_list("slug", flat=True):
                users = resolve_scoped_recipients(workspace_slug=slug,
                    department_id=target_dept.id if target_dept else None, hospital_id=actor.hospital.id)
                users = [u for u in users if u.identity_type == IdentityType.STAFF and u.id not in seen]
                seen.update(u.id for u in users)
                created_notifs.extend(create_notifications_for_users(record_delivery=False, recipient_users=users,
                    event_type="com.hospital_announcement", event_key=f"com-ann-{ann.id}", title=title, message=message,
                    resource_type="HospitalAnnouncement", resource_id=ann.id, module_code="FR-COM",
                    workspace_slug=slug, department_id=target_dept.id if target_dept else None,
                    priority=data["priority"], action_path=f"/portal/{slug}", correlation_id=corr_id,
                    created_by=actor.user, hospital_id=actor.hospital.id))
        else:
            if target_ws == "patient":
                if "R-14" not in target_roles or target_dept is not None or not actor.is_hospital_scoped:
                    raise PermissionDenied("Patient announcements require hospital scope and explicit patient role without department targeting.")
                patient_user_ids = Patient.objects.filter(hospital=actor.hospital).exclude(identity_status=IdentityStatus.MERGED).values("portal_user_id")
                users = []
                for user in User.objects.filter(id__in=patient_user_ids, is_active=True, account_state=AccountState.ACTIVE):
                    if active_grants_for_user(user).filter(workspace__slug="patient", user_role__role__code="R-14").exists():
                        users.append(user)
            elif target_ws:
                users = resolve_scoped_recipients(workspace_slug=target_ws,
                    department_id=target_dept.id if target_dept else None,
                    role_codes=target_roles or None, hospital_id=actor.hospital.id)
            else:
                users = []
                for slug in Workspace.objects.filter(is_enabled=True).values_list("slug", flat=True):
                    if slug == "patient" and "R-14" not in target_roles:
                        continue
                    users.extend(resolve_scoped_recipients(workspace_slug=slug,
                        department_id=target_dept.id if target_dept else None,
                        role_codes=target_roles or None, hospital_id=actor.hospital.id))
                users = [u for u in users if u.identity_type != IdentityType.PATIENT or "R-14" in target_roles]
            if target_ws == "hrms":
                users = [u for u in users if u.identity_type == IdentityType.STAFF]
            created_notifs = create_notifications_for_users(record_delivery=False,
                recipient_users=users, event_type="com.hospital_announcement", event_key=f"com-ann-{ann.id}",
                title=title, message=message, resource_type="HospitalAnnouncement", resource_id=ann.id,
                module_code="FR-COM", workspace_slug=target_ws,
                department_id=target_dept.id if target_dept else None, priority=data["priority"],
                action_path=f"/portal/{target_ws}" if target_ws else "", correlation_id=corr_id, created_by=actor.user)
        ann.recipient_count = len(created_notifs)
        ann.save(update_fields=["recipient_count"])

        _emit_com_outbox(
            event_type="com.announcement.published.v1",
            aggregate_type="HospitalAnnouncement",
            aggregate_id=ann.id,
            payload={
                "announcement_id": str(ann.id),
                "announcement_number": ann.announcement_number,
                "recipient_count": ann.recipient_count,
                "language": ann.language,
            },
            correlation_id=corr_id,
            occurred_at=now,
            event_id=evt_id,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="com.announcement.published",
            module_code="FR-COM",
            resource_type="HospitalAnnouncement",
            resource_id=ann.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "announcement_number": ann.announcement_number,
                "recipient_count": ann.recipient_count,
            },
        )
        transaction.on_commit(
            lambda aid=ann.id, crid=corr_id, ts=now: _safe_emit_com_realtime(
                event_type="com.announcement.published",
                resource_type="com_announcement",
                resource_id=aid,
                version=1,
                status_value="published",
                correlation_id=crid,
                occurred_at=ts,
            )
        )
        return 201, {"announcement_id": str(ann.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-COM:announcement:publish",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return HospitalAnnouncement.objects.get(id=body["announcement_id"]), replayed


@transaction.atomic
def consume_in_app_outbox(outbox_id) -> bool:
    """Consume locally published requests using the producer's scoped recipient lookup."""
    event = IntegrationOutbox.objects.select_for_update().get(pk=outbox_id)
    payload = event.payload
    if (
        not isinstance(payload, dict)
        or event.schema_version != 1
        or payload.get("event_id") != str(event.event_id)
        or payload.get("event_type") != event.event_type
        or payload.get("correlation_id") != str(event.correlation_id)
    ):
        raise NextCareApiError(
            code="INVALID_EVENT_ENVELOPE", message="Notification envelope mismatch.", status_code=409
        )
    if event.event_type == "communications.notification_requested.v1":
        from apps.appointments.services import (
            deliver_appointment_notification as deliver,
        )

        template = payload.get("template_code", "")
        event_type = template.replace("apt_", "apt.", 1) if isinstance(template, str) else ""
        valid = (
            event.aggregate_type == "Appointment"
            and payload.get("preferred_channel") == "in_app"
            and event_type in FR_COM_SUBSCRIBED_DOMAIN_EVENTS["APT"]
            and template.startswith("apt_")
        )
        source = "FR-APT"
    elif event.event_type == "inv.low_stock_alert":
        from apps.inventory.services import deliver_low_stock_notification as deliver

        event_type = event.event_type
        source = "FR-INV"
        valid = (
            event.aggregate_type == "InventoryItem"
            and payload.get("inventory_item_id") == str(event.aggregate_id)
            and payload.get("store_id")
        )
    else:
        raise NextCareApiError(
            code="UNTRUSTED_EVENT_SOURCE", message="Unsupported notification request.", status_code=400
        )
    if not valid or payload.get("source_module") != source:
        raise NextCareApiError(
            code="UNTRUSTED_EVENT_SOURCE", message="Unsupported notification request.", status_code=400
        )
    _assert_trusted_source_module(source_module=source, event_type=event_type)
    digest = hashlib.sha256(json.dumps(
        [str(event.aggregate_id), payload], sort_keys=True, separators=(",", ":")
    ).encode()).hexdigest()
    inbox, created = IntegrationInbox.objects.get_or_create(
        consumer_name="FR-COM", event_id=event.event_id,
        defaults={
            "event_type": event_type, "payload_sha256": digest,
            "payload": {"resource_id": str(event.aggregate_id), "source_module": source},
            "correlation_id": event.correlation_id,
        },
    )
    if not created:
        if inbox.payload_sha256 != digest or inbox.status != InboxStatus.PROCESSED:
            raise NextCareApiError(
                code="EVENT_PAYLOAD_MISMATCH", message="Notification replay conflict.", status_code=409
            )
        return False
    deliver(event, event_type)
    inbox.status = InboxStatus.PROCESSED
    inbox.processed_at = timezone.now()
    inbox.save(update_fields=["status", "processed_at"])
    event.status = OutboxStatus.PUBLISHED
    event.published_at = inbox.processed_at
    event.save(update_fields=["status", "published_at"])
    return True


def notification_template_context(notification, hospital):
    """Build only approved structured variables from the scoped source record."""
    context = {"ref": str(notification.resource_id or notification.id)}
    if not notification.resource_id:
        return context
    if notification.event_type.startswith("apt."):
        from apps.appointments.models import Appointment
        row = Appointment.objects.select_related("department").filter(pk=notification.resource_id,
            department__hospital=hospital).first()
        if row:
            from zoneinfo import ZoneInfo
            local = row.start_at.astimezone(ZoneInfo("Asia/Kolkata"))
            context.update(ref=row.appointment_number, date=local.date().isoformat(),
                time=local.strftime("%H:%M"), department=row.department.name)
    elif notification.event_type.startswith("que."):
        from apps.appointments.models import QueueToken
        row = QueueToken.objects.select_related("department").filter(pk=notification.resource_id,
            department__hospital=hospital).first()
        if row:
            context.update(token=row.token_number, department=row.department.name, counter=row.counter_label)
    elif notification.event_type == "pay.payment_recorded":
        from apps.payments.models import Payment
        row = Payment.objects.filter(pk=notification.resource_id, invoice__hospital=hospital).first()
        if row:
            context.update(receipt=row.receipt_number, amount=str(row.amount))
    elif notification.event_type == "ast.maintenance_alert":
        from apps.assets.models import Asset, MaintenancePlan, CalibrationRecord, MaintenanceWorkOrder, BreakdownRecord
        models = {"MaintenancePlan": MaintenancePlan, "CalibrationRecord": CalibrationRecord,
                  "MaintenanceWorkOrder": MaintenanceWorkOrder, "BreakdownRecord": BreakdownRecord}
        model = models.get(notification.resource_type)
        if model:
            row = model.objects.select_related("asset__current_department").filter(pk=notification.resource_id,
                asset__current_department__hospital=hospital).first()
            if row:
                context.update(asset_code=row.asset.asset_code, department=row.asset.current_department.name)
    elif notification.event_type == "inv.low_stock_alert":
        from apps.inventory.models import InventoryItem, Store
        parts = notification.event_key.split(":")
        if len(parts) == 4 and parts[0] == "inv.low_stock":
            try:
                store_id = uuid.UUID(parts[1])
            except ValueError:
                store_id = None
            store = Store.objects.filter(pk=store_id, hospital=hospital).first() if store_id else None
            item = InventoryItem.objects.filter(pk=notification.resource_id).first()
            if store and item:
                context.update(item_code=item.item_code, store=store.name)
    elif notification.event_type == "opd.followup_reminder":
        from apps.opd.models import OpdFollowUpPlan
        row = OpdFollowUpPlan.objects.select_related("department").filter(pk=notification.resource_id,
            department__hospital=hospital).first()
        if row:
            context.update(date=row.follow_up_date.isoformat(), department=row.department.name)
    return context


def record_domain_delivery(notification, *, hospital_id=None, in_app=True, in_app_template=None):
    """A delivery is one validated, durable notification per recipient and event key."""
    module = notification.module_code.removeprefix("FR-")
    if notification.event_type not in FR_COM_SUBSCRIBED_DOMAIN_EVENTS.get(module, ()):
        return
    _assert_trusted_source_module(
        source_module=notification.module_code, event_type=notification.event_type
    )
    if hospital_id:
        hospital = HospitalProfile.objects.get(pk=hospital_id, is_active=True)
        if notification.department_id and not Department.objects.filter(pk=notification.department_id, hospital=hospital).exists():
            raise NextCareApiError(code="HOSPITAL_SCOPE_MISMATCH", message="Department does not belong to hospital.", status_code=409)
    elif notification.department_id:
        hospital = Department.objects.get(pk=notification.department_id).hospital
    else:
        hospitals = list(HospitalProfile.objects.filter(is_active=True)[:2])
        if len(hospitals) != 1:
            raise NextCareApiError(
                code="HOSPITAL_SCOPE_REQUIRED", message="Ambiguous notification scope.", status_code=409
            )
        hospital = hospitals[0]
    if in_app:
        number, _, _ = allocate_sequence_number(
            "COM_DISPATCH", default_prefix="COMDSP", default_padding=6
        )
        CommunicationDispatch.objects.create(
            dispatch_number=number, hospital=hospital, notification=notification,
            dedup_key=f"notification:{notification.id}", template=in_app_template,
            template_version=in_app_template.version if in_app_template else None, event_type=notification.event_type,
            event_key=notification.event_key, source_module=notification.module_code,
            resource_type=notification.resource_type, resource_id=notification.resource_id,
            recipient_user_id=notification.recipient_user_id, channel=CommunicationChannel.IN_APP,
            rendered_subject=notification.title, rendered_body=notification.message,
            status=DeliveryStatus.DELIVERED, provider_key="internal_notifications",
            dispatched_by=notification.created_by, delivered_at=notification.created_at,
            correlation_id=notification.correlation_id,
        )

    pref = NotificationPreference.objects.filter(user_id=notification.recipient_user_id).first()
    if not pref:
        return
    for channel in (CommunicationChannel.EMAIL, CommunicationChannel.SMS, CommunicationChannel.WHATSAPP):
        if _is_suppressed_by_preference(pref=pref, channel=channel, event_type=notification.event_type):
            continue
        language = pref.preferred_language
        templates = NotificationTemplate.objects.filter(hospital=hospital, event_type=notification.event_type,
            channel=channel, is_active=True).order_by("template_code")
        template = templates.filter(language=language).first() or templates.filter(language=TemplateLanguage.EN).first()
        status = DeliveryStatus.PENDING
        subject, body = "Communication configuration required", "An approved channel template is required."
        if template:
            try:
                available = notification_template_context(notification, hospital)
                required = _extract_template_placeholders(template.subject_template) | _extract_template_placeholders(template.body_template)
                subject, body = _validate_and_render_external_template(template=template,
                    context={key: available[key] for key in required if key in available})
            except NextCareApiError:
                status = DeliveryStatus.BLOCKED_PHI_GUARD
                subject, body = "Communication configuration required", "Template variables require configuration."
        else:
            status = DeliveryStatus.BLOCKED_PROVIDER_UNAVAILABLE
        number, _, _ = allocate_sequence_number("COM_DISPATCH", default_prefix="COMDSP", default_padding=6)
        key = hashlib.sha256((str(notification.recipient_user_id) + ":" + notification.event_key + ":" + channel).encode()).hexdigest()
        CommunicationDispatch.objects.get_or_create(dedup_key="domain:" + key,
            defaults={"dispatch_number": number, "hospital": hospital, "notification": notification if in_app else None,
                "template": template, "template_version": template.version if template else None,
                "event_type": notification.event_type, "event_key": notification.event_key,
                "source_module": notification.module_code, "resource_type": notification.resource_type,
                "resource_id": notification.resource_id, "recipient_user_id": notification.recipient_user_id,
                "channel": channel, "language": template.language if template else language,
                "rendered_subject": subject[:160], "rendered_body": body, "status": status,
                "last_error_code": "" if status == DeliveryStatus.PENDING else "TEMPLATE_CONFIGURATION_REQUIRED",
                "correlation_id": notification.correlation_id})


def ingest_domain_communication_event(
    request, data: dict[str, Any]
) -> dict[str, Any]:
    """Ingest canonical versioned domain events (APT/QUE/LAB/RAD/PAY/INV/AST) via IntegrationInbox."""
    actor = resolve_com_actor_context(
        request,
        required_permissions=[
            ("FR-COM", "dispatch", PermissionAction.CREATE),
            ("FR-COM", "template", PermissionAction.CONFIGURE),
        ],
        require_all=True,
        allowed_roles=TRUSTED_EVENT_INGEST_ROLES,
        audit_resource_type="IntegrationInbox",
    )
    event_id = data["event_id"]
    event_type = data["event_type"]
    if event_type not in APPROVED_NOTIFICATION_EVENT_TYPES:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Unsupported communication event_type '{event_type}'.",
            status_code=400,
        )
    trusted_source = _assert_trusted_source_module(
        source_module=data.get("source_module") or "",
        event_type=event_type,
    )
    target_ws = (data.get("workspace_slug") or "").strip()
    if target_ws and not Workspace.objects.filter(slug=target_ws, is_enabled=True).exists():
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message=f"Target workspace '{target_ws}' was not found or is disabled.",
            status_code=404,
        )

    rec_user = None
    if data.get("recipient_user_id") is not None:
        rec_user = User.objects.filter(
            id=data["recipient_user_id"], is_active=True, account_state=AccountState.ACTIVE
        ).first()
        if rec_user is None or not _user_belongs_to_hospital(rec_user, actor.hospital):
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Recipient user was not found.", status_code=404
            )
    rec_patient = None
    if data.get("recipient_patient_id") is not None:
        rec_patient = Patient.objects.filter(
            id=data["recipient_patient_id"], hospital=actor.hospital
        ).first()
        if rec_patient is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Recipient patient was not found.", status_code=404
            )
        if rec_patient.identity_status == IdentityStatus.MERGED:
            raise NextCareApiError(
                code="PATIENT_MERGED_CANONICAL_REQUIRED",
                message="Merged patient records cannot receive direct dispatches.",
                status_code=409,
            )
        if (
            rec_user is not None
            and rec_patient.portal_user_id is not None
            and rec_patient.portal_user_id != rec_user.id
        ):
            raise NextCareApiError(
                code="RECIPIENT_MISMATCH",
                message="recipient_user_id does not match the patient portal user.",
                status_code=409,
            )
        if (
            rec_user is None
            and rec_patient.portal_user_id is not None
            and rec_patient.portal_user.is_active
        ):
            rec_user = rec_patient.portal_user

    raw_payload = dict(data.get("payload") or {})
    canonical_hash_obj = {
        "event_type": event_type,
        "source_module": trusted_source,
        "workspace_slug": target_ws,
        "recipient_user_id": str(rec_user.id) if rec_user else None,
        "recipient_patient_id": str(rec_patient.id) if rec_patient else None,
        "payload": raw_payload,
        "channels": list(data.get("channels") or [CommunicationChannel.IN_APP]),
        "language": data.get("language") or TemplateLanguage.EN,
        "resource_type": data.get("resource_type"),
        "resource_id": data.get("resource_id"),
    }
    payload_sha = hashlib.sha256(
        json.dumps(canonical_hash_obj, sort_keys=True, default=str).encode()
    ).hexdigest()

    existing_inbox = IntegrationInbox.objects.filter(
        consumer_name="FR-COM", event_id=event_id
    ).first()
    if existing_inbox is not None:
        if existing_inbox.payload_sha256 != payload_sha or existing_inbox.event_type != event_type:
            raise NextCareApiError(
                code="EVENT_PAYLOAD_MISMATCH",
                message="Duplicate event_id supplied with conflicting payload or event_type.",
                status_code=409,
            )
        return {
            "inbox_id": str(existing_inbox.id),
            "status": existing_inbox.status,
            "deduplicated": True,
            "dispatches": [],
        }

    with transaction.atomic():
        inbox, created = IntegrationInbox.objects.get_or_create(
            consumer_name="FR-COM",
            event_id=event_id,
            defaults={
                "event_type": event_type,
                "idempotency_key": None,
                "payload_sha256": payload_sha,
                "payload": raw_payload,
                "status": InboxStatus.RECEIVED,
                "correlation_id": getattr(request, "request_id", None) or uuid.uuid4(),
            },
        )
        if not created:
            if inbox.payload_sha256 != payload_sha or inbox.event_type != event_type:
                raise NextCareApiError(
                    code="EVENT_PAYLOAD_MISMATCH",
                    message="Duplicate event_id supplied with conflicting payload or event_type.",
                    status_code=409,
                )
            return {
                "inbox_id": str(inbox.id),
                "status": inbox.status,
                "deduplicated": True,
                "dispatches": [],
            }

        dispatches_out: list[dict[str, Any]] = []
        channels = list(data.get("channels") or [CommunicationChannel.IN_APP])
        pref = NotificationPreference.objects.filter(user=rec_user).first() if rec_user else None
        pref_lang = data.get("language") or (pref.preferred_language if pref else hospital_default_language(actor.hospital))

        for ch in channels:
            dedup_key = f"inbox-{event_id}:{ch}"
            try:
                with transaction.atomic():
                    tpl = (
                        NotificationTemplate.objects.filter(
                            hospital=actor.hospital,
                            event_type=event_type,
                            channel=ch,
                            language=pref_lang,
                            is_active=True,
                        ).first()
                        or NotificationTemplate.objects.filter(
                            hospital=actor.hospital,
                            event_type=event_type,
                            channel=ch,
                            language=TemplateLanguage.EN,
                            is_active=True,
                        ).first()
                    )
                    if ch != CommunicationChannel.IN_APP:
                        if tpl is None:
                            raise NextCareApiError(
                                code="EXTERNAL_TEMPLATE_REQUIRED",
                                message=f"No approved active {ch} template exists for '{event_type}'.",
                                status_code=400,
                            )
                        subject, body_text = _validate_and_render_external_template(
                            template=tpl, context=raw_payload
                        )
                    else:
                        if tpl is not None:
                            subject = render_safe_template(tpl.subject_template, raw_payload)
                            body_text = render_safe_template(tpl.body_template, raw_payload)
                        else:
                            subject = f"NextCare Event: {event_type}"
                            body_text = str(raw_payload.get("summary") or f"Notification for {event_type}.")
                        try:
                            subject, body_text = validate_safe_notification_copy(
                                title=subject, message=body_text
                            )
                        except ValueError as exc:
                            raise NextCareApiError(
                                code="VALIDATION_ERROR", message=str(exc), status_code=400
                            ) from exc

                    dsp_num, _, _ = allocate_sequence_number(
                        "COM_DISPATCH", default_prefix="COMDSP", default_padding=6
                    )
                    suppressed = _is_suppressed_by_preference(
                        pref=pref, channel=ch, event_type=event_type
                    )
                    dispatch = CommunicationDispatch.objects.create(
                        dispatch_number=dsp_num,
                        hospital=actor.hospital,
                        template=tpl,
                        template_version=tpl.version if tpl else None,
                        dedup_key=dedup_key,
                        event_type=event_type,
                        event_key=f"evt-{event_id}",
                        source_module=trusted_source,
                        resource_type=data.get("resource_type") or "IntegrationInbox",
                        resource_id=data.get("resource_id") or inbox.id,
                        recipient_user=rec_user,
                        recipient_patient_id=rec_patient.id if rec_patient else None,
                        channel=ch,
                        language=pref_lang,
                        rendered_subject=subject[:160],
                        rendered_body=body_text,
                        status=(
                            DeliveryStatus.SUPPRESSED_BY_PREFERENCE
                            if suppressed
                            else DeliveryStatus.PENDING
                        ),
                        correlation_id=inbox.correlation_id,
                        dispatched_by=actor.user,
                    )
                    if suppressed:
                        pass
                    elif ch == CommunicationChannel.IN_APP:
                        if rec_user is not None:
                            notifs = create_notifications_for_users(
                                record_delivery=False,
                                recipient_users=[rec_user],
                                event_type=event_type,
                                event_key=f"com-evt-{event_id}",
                                title=subject[:160],
                                message=body_text[:400],
                                resource_type=dispatch.resource_type,
                                resource_id=dispatch.resource_id,
                                module_code=trusted_source,
                                workspace_slug=target_ws,
                                correlation_id=inbox.correlation_id,
                                created_by=actor.user,
                            )
                            if notifs:
                                dispatch.notification = notifs[0]
                                dispatch.status = DeliveryStatus.DELIVERED
                                dispatch.provider_key = "internal_notifications"
                                dispatch.delivered_at = timezone.now()
                                dispatch.save()
                        elif target_ws:
                            notifs = notify_scoped_recipients(
                                record_delivery=False,
                                workspace_slug=target_ws,
                                event_type=event_type,
                                event_key=f"com-evt-{event_id}",
                                title=subject[:160],
                                message=body_text[:400],
                                resource_type=dispatch.resource_type,
                                resource_id=dispatch.resource_id,
                                module_code=trusted_source,
                                correlation_id=inbox.correlation_id,
                                created_by=actor.user,
                            )
                            dispatch.status = (
                                DeliveryStatus.DELIVERED if notifs else DeliveryStatus.FAILED
                            )
                            dispatch.save()
                    else:
                        dest = (
                            (
                                rec_patient.email
                                if ch == CommunicationChannel.EMAIL
                                else (rec_patient.mobile_primary or rec_patient.mobile_secondary or "")
                            )
                            if rec_patient
                            else ""
                        ) or (
                            rec_user.email
                            if rec_user and ch == CommunicationChannel.EMAIL
                            else (rec_user.phone or "" if rec_user else "")
                        )
                        dispatch.destination_masked = mask_destination(ch, dest)
                        # Delivery is submitted by the worker after this transaction commits.
                        dispatch.save()
                    dispatches_out.append(
                        {"id": str(dispatch.id), "channel": ch, "status": dispatch.status}
                    )
            except NextCareApiError as exc:
                dispatches_out.append(
                    {"id": None, "channel": ch, "status": DeliveryStatus.BLOCKED_PHI_GUARD, "error_code": exc.code}
                )

        inbox.status = InboxStatus.PROCESSED
        inbox.processed_at = timezone.now()
        inbox.save(update_fields=["status", "processed_at"])

    return {
        "inbox_id": str(inbox.id),
        "status": inbox.status,
        "deduplicated": False,
        "dispatches": dispatches_out,
    }


def try_notify_with_com_isolation(**kwargs) -> list[Notification]:
    """Savepoint-isolated wrapper guaranteeing communication failures never roll back callers."""
    try:
        with transaction.atomic():
            return notify_scoped_recipients(**kwargs)
    except Exception:
        logger.warning(
            "FR-COM notification dispatch skipped after isolated error",
            extra={"event_type": kwargs.get("event_type")},
            exc_info=True,
        )
        return []
