from typing import Any

from apps.audit.models import AuditEvent, AuditOutcome


def client_ip_from_request(request) -> str | None:
    """Extract client IP address from request headers or socket metadata."""
    if request is None:
        return None
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def audit_scope(request, actor_user=None):
    grant = getattr(request, "active_grant", None) if request else None
    if grant is None and request is not None:
        grant = getattr(getattr(request, "auth", None), "active_grant", None)
    department = getattr(getattr(grant, "user_role", None), "department", None) if grant else None
    if department:
        return department.hospital_id, department.id
    if actor_user is not None and getattr(actor_user, "is_authenticated", False):
        from apps.iam.models import UserRole
        hospitals = list(UserRole.objects.filter(user=actor_user, department__isnull=False, is_active=True)
            .values_list("department__hospital_id", flat=True).distinct()[:2])
        if len(hospitals) == 1:
            return hospitals[0], None
    return None, None


def record_audit_event(
    *,
    request=None,
    actor_user=None,
    actor_role_code: str = "",
    action: str,
    module_code: str,
    resource_type: str,
    resource_id=None,
    patient_id=None,
    correlation_id=None,
    outcome: str = AuditOutcome.SUCCESS,
    reason: str = "",
    before_snapshot: dict[str, Any] | None = None,
    after_snapshot: dict[str, Any] | None = None,
) -> AuditEvent:
    """Create an immutable AuditEvent record for domain mutations or security denials."""
    user = actor_user
    if user is None and request is not None:
        candidate = getattr(request, "user", None)
        if candidate is not None and getattr(candidate, "is_authenticated", False):
            user = candidate

    role_code = actor_role_code
    if not role_code and request is not None:
        session = getattr(request, "auth", None)
        active_grant = getattr(session, "active_grant", None) if session else None
        if active_grant is not None:
            role_code = active_grant.user_role.role.code

    hospital_id, department_id = audit_scope(request, user)
    return AuditEvent.objects.create(
        hospital_id=hospital_id, department_id=department_id,
        correlation_id=correlation_id,
        actor_user=user,
        actor_role_code=role_code,
        action=action,
        module_code=module_code,
        resource_type=resource_type,
        resource_id=resource_id,
        patient_id=patient_id,
        outcome=outcome,
        reason=reason,
        before_snapshot=before_snapshot,
        after_snapshot=after_snapshot,
        ip_address=client_ip_from_request(request),
        user_agent=(
            request.META.get("HTTP_USER_AGENT", "")[:500]
            if request is not None
            else ""
        ),
        request_id=getattr(request, "request_id", None) if request is not None else None,
    )
