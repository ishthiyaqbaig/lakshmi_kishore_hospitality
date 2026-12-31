import logging
import re
import uuid
from collections.abc import Iterable
from datetime import UTC

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from redis.exceptions import RedisError
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.realtime import RealtimePayloadError, emit_workspace_event
from apps.iam.models import (
    AccountState,
    RolePermission,
    ScopeType,
    User,
    WorkspaceGrant,
)
from apps.iam.services import (
    WORKSPACE_REALTIME_PERMISSIONS,
    active_grants_for_user,
    has_scoped_permission,
)

from .models import Notification, NotificationPriority

logger = logging.getLogger("nextcare.notifications")

APPROVED_NOTIFICATION_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "adm.master_changed",
        "web.enquiry_received",
        "por.patient_context_alert",
        "iam.grant_changed",
        "sys.processing_failure",
        "pat.registered",
        "apt.requested",
        "apt.confirmed",
        "apt.reminder",
        "apt.rejected",
        "apt.rescheduled",
        "apt.cancelled",
        "que.checked_in",
        "que.called",
        "que.recalled",
        "que.cancelled",
        "rur.token_announced",
        "nur.completed",
        "opd.completed",
        "opd.followup_reminder",
        "opd.referral",
        "opd.admission_recommended",
        "emr.allergy_changed",
        "rx.finalized",
        "bil.charge_ready",
        "bil.invoice_finalized",
        "bil.charge_reconciliation_required",
        "pay.payment_recorded",
        "pay.refund_requested",
        "pay.refund_approved",
        "pay.refund_rejected",
        "pay.refund_completed",
        "lab.order_created",
        "lab.report_released",
        "lab.result_critical",
        "rad.report_released",
        "com.hospital_announcement",
        "inv.low_stock_alert",
        "ast.maintenance_alert",
        "bed.cleaning_requested",
        "bed.allocated",
        "bed.released",
        "ipd.admitted",
        "ipd.discharge_initiated",
        "ipd.discharged",
        "nur.mar_exception",
        "nur.senior_approval_requested",
        "nur.senior_approval_decided",
        "nur.shift_handover",
        "er.registered",
        "er.triage_critical",
        "er.stat_order_created",
        "er.reconciliation_requested",
        "er.reconciled",
        "er.disposition_completed",
        "mrd.request_submitted",
        "mrd.request_decided",
        "mrd.record_released",
        "mrd.completeness_deficiency",
        "mrd.mortuary_clearance_updated",
        "rur.camp_registered",
        "rur.downtime_conflict",
        "rur.referral_created",
        "tel.booking_requested",
        "tel.session_ready",
        "tel.session_completed",
        "ins.claim_submitted",
        "ins.claim_settled",
        "gov.claim_submitted",
        "gov.claim_settled",
        "qlt.grievance_assigned",
        "qlt.incident_reported",
        "qlt.incident_assigned",
        "qlt.capa_assigned",
        "qlt.infection_alert",
        "qlt.incident_closed",
        "amb.request_created",
        "amb.dispatched",
        "amb.trip_completed",
        "amb.trip_cancelled",
        "amb.maintenance_due",
        "amb.document_expiry",
    }
)

APPROVED_NOTIFICATION_EVENT_TYPE_CHOICES: tuple[tuple[str, str], ...] = tuple(
    (evt, evt) for evt in sorted(APPROVED_NOTIFICATION_EVENT_TYPES)
)

EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_PATTERN = re.compile(r"(?:\+\d{7,15}|\b[6-9]\d{9}\b)")
FORBIDDEN_COPY_TOKENS = ("password", "secret", "csrf", "nc_session_token")


def _normalize_optional_uuid(raw_value: uuid.UUID | str | None, *, field_name: str) -> uuid.UUID | None:
    if raw_value is None or raw_value == "":
        return None
    if isinstance(raw_value, uuid.UUID):
        return raw_value
    try:
        return uuid.UUID(str(raw_value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid UUID for '{field_name}'.") from exc


def validate_safe_action_path(raw_path: str | None) -> str:
    """Validate optional internal V4 portal path (blocks external URLs and control chars)."""
    path = (raw_path or "").strip()
    if not path:
        return ""
    if (
        not path.startswith("/")
        or path.startswith("//")
        or "\r" in path
        or "\n" in path
        or len(path) > 200
    ):
        raise ValueError("action_path must be an internal relative path up to 200 chars.")
    return path


def validate_safe_notification_copy(*, title: str, message: str) -> tuple[str, str]:
    """Ensure notification titles/messages stay concise, non-empty, and free of contact/secret leaks."""
    clean_title = (title or "").strip()
    clean_message = (message or "").strip()
    if not clean_title or len(clean_title) > 160:
        raise ValueError("Notification title must be 1..160 non-whitespace characters.")
    if not clean_message or len(clean_message) > 400:
        raise ValueError("Notification message must be 1..400 non-whitespace characters.")

    combined = f"{clean_title}\n{clean_message}"
    if EMAIL_PATTERN.search(combined) or PHONE_PATTERN.search(combined):
        raise ValueError("Notification preview text must not contain email addresses or phone numbers.")
    lowered = combined.lower()
    if any(token in lowered for token in FORBIDDEN_COPY_TOKENS):
        raise ValueError("Notification preview text must not contain credential markers.")
    return clean_title, clean_message


def user_group_name(user_id: uuid.UUID | str, workspace_slug: str = "") -> str:
    uid = uuid.UUID(str(user_id))
    clean_slug = (workspace_slug or "").strip()
    if clean_slug:
        return f"user_{uid}_ws_{clean_slug}"
    return f"user_{uid}"


def _safe_emit_notifications_ws(notifications: list[Notification]) -> None:
    """Broadcast strictly zero-PHI notification.created envelopes after transaction commit."""
    now_iso = timezone.now().astimezone(UTC).isoformat()
    for notif in notifications:
        payload: dict = {
            "event_id": str(uuid.uuid4()),
            "event_type": "notification.created",
            "schema_version": 1,
            "resource_type": "notification",
            "resource_id": str(notif.id),
            "version": 1,
            "occurred_at": (notif.created_at.astimezone(UTC).isoformat() if notif.created_at else now_iso),
            "correlation_id": str(notif.correlation_id or uuid.uuid4()),
            "status": "read" if notif.is_read else "unread",
        }
        if notif.department_id is not None:
            payload["department_id"] = str(notif.department_id)
        group = user_group_name(notif.recipient_user_id, notif.workspace_slug)
        try:
            emit_workspace_event(group, payload)
        except (OSError, ConnectionError, TimeoutError, RedisError, RealtimePayloadError):
            logger.warning(
                "Unable to dispatch realtime notification event; REST refresh remains authoritative",
                extra={
                    "notification_id": str(notif.id),
                    "recipient_user_id": str(notif.recipient_user_id),
                    "event_type": notif.event_type,
                },
                exc_info=True,
            )


def resolve_scoped_recipients(
    *,
    workspace_slug: str,
    department_id: uuid.UUID | str | None = None,
    role_codes: tuple[str, ...] | list[str] | None = None,
    required_permission: tuple[str, str, str] | None = None,
    exclude_user_ids: Iterable[uuid.UUID | str] | None = None,
    hospital_id: uuid.UUID | str | None = None,
) -> list[User]:
    """Resolve active, granted users eligible for notifications inside workspace/department scope."""
    clean_slug = (workspace_slug or "").strip()
    if not clean_slug:
        raise ValueError("workspace_slug is required for server-side recipient resolution.")

    dept_uuid = _normalize_optional_uuid(department_id, field_name="department_id")
    excluded: set[uuid.UUID] = set()
    if exclude_user_ids:
        for uid in exclude_user_ids:
            norm = _normalize_optional_uuid(uid, field_name="exclude_user_ids")
            if norm is not None:
                excluded.add(norm)

    now = timezone.now()
    grants_qs = (
        WorkspaceGrant.objects.select_related(
            "workspace",
            "user_role__user",
            "user_role__role",
            "user_role__department",
        )
        .filter(
            workspace__slug=clean_slug,
            workspace__is_enabled=True,
            revoked_at__isnull=True,
            valid_from__lte=now,
            user_role__is_active=True,
            user_role__role__is_active=True,
            user_role__valid_from__lte=now,
            user_role__user__is_active=True,
            user_role__user__account_state=AccountState.ACTIVE,
        )
        .filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now))
        .filter(Q(user_role__valid_until__isnull=True) | Q(user_role__valid_until__gt=now))
        .order_by("user_role__user__username", "user_role__user_id")
    )
    if hospital_id is not None:
        grants_qs = grants_qs.filter(user_role__department__hospital_id=hospital_id)
    if role_codes:
        grants_qs = grants_qs.filter(user_role__role__code__in=list(role_codes))

    eligible_by_id: dict[uuid.UUID, User] = {}
    domain_perms = WORKSPACE_REALTIME_PERMISSIONS.get(clean_slug, ())

    for grant in grants_qs:
        user = grant.user_role.user
        if user.id in excluded or user.id in eligible_by_id:
            continue

        if required_permission is not None:
            mod, res, act = required_permission
            if not has_scoped_permission(
                user,
                grant,
                module_code=mod,
                resource_code=res,
                action=act,
                department_id=dept_uuid or (grant.user_role.department_id if hospital_id is not None else None),
            ):
                continue
        elif dept_uuid is not None:
            assigned_dept_id = grant.user_role.department_id
            matches_dept = assigned_dept_id is not None and assigned_dept_id == dept_uuid
            if not matches_dept:
                has_hospital_scope = bool(domain_perms) and any(
                    RolePermission.objects.filter(
                        role=grant.user_role.role,
                        permission__module_code=mod,
                        permission__resource_code=res,
                        permission__action=act,
                        scope_type=ScopeType.HOSPITAL,
                    ).exists()
                    for mod, res, act in domain_perms
                )
                if not has_hospital_scope:
                    continue

        eligible_by_id[user.id] = user

    return list(eligible_by_id.values())


def create_notifications_for_users(
    *,
    recipient_users: Iterable[User],
    event_type: str,
    event_key: str,
    title: str,
    message: str,
    resource_type: str,
    resource_id: uuid.UUID | str | None = None,
    module_code: str = "",
    workspace_slug: str = "",
    department_id: uuid.UUID | str | None = None,
    priority: str = NotificationPriority.NORMAL,
    action_path: str = "",
    correlation_id: uuid.UUID | str | None = None,
    created_by: User | None = None,
    record_delivery: bool = True,
    hospital_id: uuid.UUID | str | None = None,
) -> list[Notification]:
    """Persist durable recipient-scoped notifications idempotently and dispatch WS on commit."""
    clean_event_type = (event_type or "").strip()
    if clean_event_type not in APPROVED_NOTIFICATION_EVENT_TYPES:
        raise ValueError(f"Unsupported notification event_type '{event_type}'.")

    clean_event_key = (event_key or "").strip()
    if not clean_event_key or len(clean_event_key) > 180:
        raise ValueError("event_key must be 1..180 non-whitespace characters.")

    clean_resource_type = (resource_type or "").strip()
    if not clean_resource_type or len(clean_resource_type) > 80:
        raise ValueError("resource_type must be 1..80 non-whitespace characters.")

    if priority not in NotificationPriority.values:
        raise ValueError(f"Unsupported notification priority '{priority}'.")

    clean_title, clean_message = validate_safe_notification_copy(title=title, message=message)
    clean_action_path = validate_safe_action_path(action_path)
    norm_res_id = _normalize_optional_uuid(resource_id, field_name="resource_id")
    norm_dept_id = _normalize_optional_uuid(department_id, field_name="department_id")
    norm_corr_id = _normalize_optional_uuid(correlation_id, field_name="correlation_id")

    seen_ids: set[uuid.UUID] = set()
    active_recipients: list[User] = []
    for candidate in recipient_users:
        if (
            candidate is None
            or not candidate.is_active
            or candidate.account_state != AccountState.ACTIVE
            or candidate.id in seen_ids
        ):
            continue
        seen_ids.add(candidate.id)
        active_recipients.append(candidate)

    if not active_recipients:
        return []

    created_rows: list[Notification] = []
    result_rows: list[Notification] = []

    from .com_services import (
        _is_suppressed_by_preference,
        _validate_and_render_in_app_template,
        hospital_default_language,
        notification_template_context,
        record_domain_delivery,
    )
    from .contracts import FR_COM_SUBSCRIBED_DOMAIN_EVENTS
    from .models import (
        CommunicationChannel,
        CommunicationDispatch,
        NotificationPreference,
        NotificationTemplate,
    )

    subscribed = record_delivery and clean_event_type in FR_COM_SUBSCRIBED_DOMAIN_EVENTS.get(
        (module_code or "").removeprefix("FR-"), ()
    )
    with transaction.atomic():
        for recipient in active_recipients:
            pref = NotificationPreference.objects.filter(user=recipient).first() if subscribed else None
            if subscribed and _is_suppressed_by_preference(
                pref=pref, channel=CommunicationChannel.IN_APP, event_type=clean_event_type,
            ):
                if pref and (pref.email_opt_in or pref.sms_opt_in or pref.whatsapp_opt_in):
                    pending = Notification(recipient_user=recipient, event_key=clean_event_key, event_type=clean_event_type,
                        module_code=module_code, resource_type=clean_resource_type, resource_id=norm_res_id,
                        title=clean_title, message=clean_message, department_id=norm_dept_id,
                        correlation_id=norm_corr_id, created_by=created_by)
                    record_domain_delivery(pending, hospital_id=hospital_id, in_app=False)
                continue
            rendered_title, rendered_message = clean_title, clean_message
            in_app_template = None
            existing = Notification.objects.filter(recipient_user=recipient, event_key=clean_event_key).first() if subscribed else None
            if existing:
                previous = CommunicationDispatch.objects.filter(notification=existing, channel=CommunicationChannel.IN_APP).first()
                if previous and previous.template_id:
                    # Preserve the original rendered version on replay after template edits.
                    rendered_title, rendered_message = existing.title, existing.message
            elif subscribed:
                from apps.administration.models import Department, HospitalProfile
                hospital = HospitalProfile.objects.filter(pk=hospital_id, is_active=True).first() if hospital_id else None
                if hospital is None and norm_dept_id:
                    hospital = Department.objects.select_related("hospital").filter(pk=norm_dept_id).values_list("hospital_id", flat=True).first()
                    hospital = HospitalProfile.objects.filter(pk=hospital, is_active=True).first() if hospital else None
                if hospital:
                    language = pref.preferred_language if pref else hospital_default_language(hospital)
                    templates = NotificationTemplate.objects.filter(hospital=hospital, event_type=clean_event_type,
                        channel=CommunicationChannel.IN_APP, is_active=True).order_by("template_code")
                    in_app_template = templates.filter(language=language).first() or templates.filter(language="en").first()
                    if in_app_template:
                        candidate = Notification(recipient_user=recipient, event_key=clean_event_key, event_type=clean_event_type,
                            module_code=module_code, resource_type=clean_resource_type, resource_id=norm_res_id,
                            department_id=norm_dept_id, title=clean_title, message=clean_message)
                        context = notification_template_context(candidate, hospital)
                        rendered_title, rendered_message = _validate_and_render_in_app_template(template=in_app_template, context=context)
            try:
                with transaction.atomic():
                    notif, created = Notification.objects.get_or_create(
                        recipient_user=recipient,
                        event_key=clean_event_key,
                        defaults={
                            "event_type": clean_event_type,
                            "module_code": (module_code or "").strip()[:50],
                            "resource_type": clean_resource_type,
                            "resource_id": norm_res_id,
                            "workspace_slug": (workspace_slug or "").strip()[:60],
                            "department_id": norm_dept_id,
                            "title": rendered_title,
                            "message": rendered_message,
                            "priority": priority,
                            "action_path": clean_action_path,
                            "correlation_id": norm_corr_id,
                            "created_by": created_by,
                        },
                    )
            except IntegrityError:
                notif = Notification.objects.get(
                    recipient_user=recipient,
                    event_key=clean_event_key,
                )
                created = False

            if subscribed and not created and (
                notif.event_type != clean_event_type or notif.module_code != module_code
                or notif.resource_id != norm_res_id or notif.resource_type != clean_resource_type
                or notif.title != rendered_title or notif.message != rendered_message
                or notif.workspace_slug != workspace_slug or notif.department_id != norm_dept_id
                or notif.action_path != clean_action_path or notif.priority != priority
            ):
                raise NextCareApiError(
                    code="EVENT_PAYLOAD_MISMATCH", message="Notification key reused.", status_code=409
                )
            if subscribed and created:
                record_domain_delivery(notif, hospital_id=hospital_id, in_app_template=in_app_template)
            result_rows.append(notif)
            if created:
                created_rows.append(notif)

        if created_rows:
            dispatched = list(created_rows)
            transaction.on_commit(lambda rows=dispatched: _safe_emit_notifications_ws(rows))

    return result_rows


def notify_scoped_recipients(
    *,
    workspace_slug: str,
    event_type: str,
    event_key: str,
    title: str,
    message: str,
    resource_type: str,
    resource_id: uuid.UUID | str | None = None,
    module_code: str = "",
    department_id: uuid.UUID | str | None = None,
    role_codes: tuple[str, ...] | list[str] | None = None,
    required_permission: tuple[str, str, str] | None = None,
    exclude_user_ids: Iterable[uuid.UUID | str] | None = None,
    priority: str = NotificationPriority.NORMAL,
    action_path: str = "",
    correlation_id: uuid.UUID | str | None = None,
    created_by: User | None = None,
    record_delivery: bool = True,
    hospital_id: uuid.UUID | str | None = None,
) -> list[Notification]:
    """Resolve active workspace/department recipients server-side and persist notifications."""
    recipients = resolve_scoped_recipients(
        workspace_slug=workspace_slug,
        department_id=department_id,
        role_codes=role_codes,
        required_permission=required_permission,
        exclude_user_ids=exclude_user_ids,
        hospital_id=hospital_id,
    )
    return create_notifications_for_users(
        recipient_users=recipients,
        event_type=event_type,
        event_key=event_key,
        title=title,
        message=message,
        resource_type=resource_type,
        resource_id=resource_id,
        module_code=module_code,
        workspace_slug=workspace_slug,
        department_id=department_id,
        priority=priority,
        action_path=action_path,
        correlation_id=correlation_id,
        created_by=created_by,
        record_delivery=record_delivery,
        hospital_id=hospital_id,
    )


def try_notify_scoped_recipients(**kwargs) -> list[Notification]:
    """Best-effort savepoint-isolated wrapper preserving outer transactions on failure."""
    try:
        with transaction.atomic():
            return notify_scoped_recipients(**kwargs)
    except Exception:
        logger.warning(
            "Persistent notification creation deferred after non-fatal error",
            extra={"event_type": kwargs.get("event_type"), "event_key": kwargs.get("event_key")},
            exc_info=True,
        )
        return []


def try_notify_users(**kwargs) -> list[Notification]:
    """Best-effort savepoint-isolated wrapper for explicit recipient-list notifications."""
    try:
        with transaction.atomic():
            return create_notifications_for_users(**kwargs)
    except Exception:
        logger.warning(
            "Persistent user notification creation deferred after non-fatal error",
            extra={"event_type": kwargs.get("event_type"), "event_key": kwargs.get("event_key")},
            exc_info=True,
        )
        return []


def _user_holds_hospital_scope_for_workspace(grant: WorkspaceGrant) -> bool:
    domain_perms = WORKSPACE_REALTIME_PERMISSIONS.get(grant.workspace.slug, ())
    if not domain_perms:
        return False
    return any(
        RolePermission.objects.filter(
            role=grant.user_role.role,
            permission__module_code=mod,
            permission__resource_code=res,
            permission__action=act,
            scope_type=ScopeType.HOSPITAL,
        ).exists()
        for mod, res, act in domain_perms
    )


def scoped_notifications_queryset(user: User, grant: WorkspaceGrant):
    """Return recipient notifications constrained to the active granted workspace and department."""
    qs = Notification.objects.filter(recipient_user=user).filter(
        Q(workspace_slug="") | Q(workspace_slug=grant.workspace.slug)
    )
    from .models import AnnouncementStatus, HospitalAnnouncement
    visible_announcements = HospitalAnnouncement.objects.filter(status=AnnouncementStatus.PUBLISHED).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())).values("id")
    qs = qs.exclude(Q(resource_type="HospitalAnnouncement") & ~Q(resource_id__in=visible_announcements))
    if grant.workspace.slug == "patient" or _user_holds_hospital_scope_for_workspace(grant):
        return qs
    assigned_dept_id = grant.user_role.department_id
    if assigned_dept_id is not None:
        return qs.filter(Q(department_id__isnull=True) | Q(department_id=assigned_dept_id))
    return qs.filter(department_id__isnull=True)


def is_deep_link_authorized(notif: Notification, grant: WorkspaceGrant, user: User) -> bool:
    """Recheck whether opening the notification deep link is currently permitted."""
    if not notif.action_path:
        return False

    target_slug = notif.workspace_slug
    parts = [segment for segment in notif.action_path.strip("/").split("/") if segment]
    if len(parts) >= 2 and parts[0] == "portal":
        portal_slug = parts[1]
        if target_slug and target_slug != portal_slug:
            return False
        target_slug = portal_slug

    if target_slug and target_slug != grant.workspace.slug:
        has_alt = active_grants_for_user(user).filter(workspace__slug=target_slug).exists()
        if not has_alt:
            return False
    return not (
        notif.department_id is not None
        and grant.workspace.slug != "patient"
        and not _user_holds_hospital_scope_for_workspace(grant)
        and grant.user_role.department_id != notif.department_id
    )


def mark_notification_read(
    request, *, grant: WorkspaceGrant, notification_id: uuid.UUID
) -> Notification:
    """Mark one recipient-scoped notification as read idempotently."""
    with transaction.atomic():
        notif = (
            scoped_notifications_queryset(request.user, grant)
            .select_for_update()
            .filter(id=notification_id)
            .first()
        )
        if notif is None:
            raise Http404("Notification not found.")

        if notif.read_at is None:
            notif.read_at = timezone.now()
            notif.save(update_fields=["read_at"])
            record_audit_event(
                request=request,
                actor_user=request.user,
                actor_role_code=grant.user_role.role.code,
                action="notification.read",
                module_code="FR-SYS",
                resource_type="Notification",
                resource_id=notif.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "event_type": notif.event_type,
                    "read_at": notif.read_at.isoformat(),
                },
            )
    return notif


def mark_all_notifications_read(
    request, *, grant: WorkspaceGrant, event_type: str | None = None
) -> dict:
    """Mark all currently accessible unread notifications as read in one transaction."""
    clean_event_type = (event_type or "").strip()
    if clean_event_type and clean_event_type not in APPROVED_NOTIFICATION_EVENT_TYPES:
        raise ValidationError({"event_type": f"Unsupported event_type '{clean_event_type}'."})

    now = timezone.now()
    with transaction.atomic():
        qs = scoped_notifications_queryset(request.user, grant).filter(read_at__isnull=True)
        if clean_event_type:
            qs = qs.filter(event_type=clean_event_type)
        updated_count = qs.update(read_at=now)
        remaining_unread = scoped_notifications_queryset(request.user, grant).filter(
            read_at__isnull=True
        ).count()
        if updated_count > 0:
            record_audit_event(
                request=request,
                actor_user=request.user,
                actor_role_code=grant.user_role.role.code,
                action="notification.read_all",
                module_code="FR-SYS",
                resource_type="Notification",
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "updated_count": updated_count,
                    "workspace_slug": grant.workspace.slug,
                    "event_type": clean_event_type or None,
                },
            )

    return {
        "updated_count": int(updated_count),
        "unread_count": int(remaining_unread),
        "read_at": now.isoformat(),
        "workspace_slug": grant.workspace.slug,
    }


def notify_patient_event(*, patient_id, hospital_id, department_id, **kwargs):
    """Resolve the linked portal identity from the canonical hospital patient record."""
    from apps.patients.models import IdentityStatus, Patient
    patient = Patient.objects.select_related("portal_user").filter(pk=patient_id, hospital_id=hospital_id).exclude(
        identity_status=IdentityStatus.MERGED).first()
    if not patient or not patient.portal_user_id:
        return []
    return try_notify_users(recipient_users=[patient.portal_user], workspace_slug="patient",
                            department_id=department_id, hospital_id=hospital_id, **kwargs)


def notify_asset_alert(*, department, event_key, resource_id, resource_type, message, assigned_user_id=None, created_by=None):
    if not department:
        return []
    users = resolve_scoped_recipients(workspace_slug="facilities", department_id=department.id,
        hospital_id=department.hospital_id, required_permission=("FR-AST", "maintenance", "view"))
    if assigned_user_id:
        users = [user for user in users if user.id == assigned_user_id]
    return try_notify_users(recipient_users=users, event_type="ast.maintenance_alert", event_key=event_key,
        title="Equipment maintenance alert", message=message, resource_type=resource_type, resource_id=resource_id,
        module_code="FR-AST", workspace_slug="facilities", department_id=department.id,
        hospital_id=department.hospital_id, action_path="/portal/facilities", created_by=created_by)
