import uuid
from collections.abc import Callable
from functools import wraps

from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework.permissions import BasePermission

from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event

from .models import AccountState
from .services import (
    active_grants_for_user,
    has_scoped_permission,
    restricted_patient_operation_allowed,
)


def record_permission_department(request, model, record_id):
    """Resolve a target's department inside the authenticated grant's hospital.

    An absent or invalid target supplies no department permission. The source
    service remains responsible for object ownership and validation.
    """
    user = getattr(request, "user", None)
    session = getattr(request, "auth", None)
    if not user or not getattr(user, "is_authenticated", False) or session is None:
        return None
    try:
        record_id = uuid.UUID(str(record_id))
    except (ValueError, TypeError, AttributeError):
        return None
    grant = active_grants_for_user(user).filter(id=session.active_grant_id).select_related(
        "user_role__department"
    ).first()
    department = getattr(getattr(grant, "user_role", None), "department", None)
    if department is None:
        return None
    return model.objects.filter(
        id=record_id, department__hospital_id=department.hospital_id
    ).values_list("department_id", flat=True).first()


def check_portal_permission(
    request,
    *,
    required_permissions: list[tuple[str, str, str]] | None = None,
    allowed_workspaces: tuple[str, ...] | list[str] | None = None,
    allowed_role_codes: tuple[str, ...] | list[str] | None = None,
    department_id=None,
    audit_module_code: str = "FR-IAM",
    audit_resource_type: str = "Workspace",
    restricted_patient_operation: str | None = None,
):
    """Verify active session, active workspace grant, workspace/role bounds, and RBAC."""
    user = getattr(request, "user", None)
    session = getattr(request, "auth", None)
    if (
        not user
        or not getattr(user, "is_authenticated", False)
        or not user.is_active
        or user.account_state != AccountState.ACTIVE
        or session is None
    ):
        raise AuthenticationFailed("Authentication credentials were invalid or missing.")

    grant = active_grants_for_user(user).filter(id=session.active_grant_id).first()
    if grant is None:
        record_audit_event(
            request=request,
            actor_user=user,
            action="auth.permission_denied",
            module_code=audit_module_code,
            resource_type=audit_resource_type,
            outcome=AuditOutcome.DENIED,
            reason="inactive_or_revoked_grant",
        )
        raise PermissionDenied("Active workspace grant is missing, expired, or revoked.")

    role_code = grant.user_role.role.code

    if grant.access_class == "restricted":
        operation = restricted_patient_operation
        if operation is None and audit_module_code == "FR-SYS" and audit_resource_type == "Notification":
            operation = "notifications.read"
        if required_permissions or not operation or not restricted_patient_operation_allowed(grant, operation):
            record_audit_event(
                request=request,
                actor_user=user,
                actor_role_code=role_code,
                action="auth.permission_denied",
                module_code=audit_module_code,
                resource_type=audit_resource_type,
                resource_id=grant.workspace_id,
                outcome=AuditOutcome.DENIED,
                reason="restricted_patient_operation_not_allowed",
            )
            raise PermissionDenied("Restricted Patient Portal access does not permit this operation.")

    if allowed_workspaces and grant.workspace.slug not in allowed_workspaces:
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code=audit_module_code,
            resource_type=audit_resource_type,
            resource_id=grant.workspace_id,
            outcome=AuditOutcome.DENIED,
            reason=f"workspace_forbidden:{grant.workspace.slug}",
        )
        raise PermissionDenied("Workspace is not authorized for this operation.")

    if allowed_role_codes and role_code not in allowed_role_codes:
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code=audit_module_code,
            resource_type=audit_resource_type,
            resource_id=grant.workspace_id,
            outcome=AuditOutcome.DENIED,
            reason=f"role_forbidden:{role_code}",
        )
        raise PermissionDenied("Role is not authorized for this operation.")

    if required_permissions:
        authorized = any(
            has_scoped_permission(
                user,
                grant,
                module_code=mod,
                resource_code=res,
                action=act,
                department_id=department_id,
            )
            for mod, res, act in required_permissions
        )
        if not authorized:
            perms_label = ",".join(
                f"{m}:{r}:{a}" for m, r, a in required_permissions
            )
            record_audit_event(
                request=request,
                actor_user=user,
                actor_role_code=role_code,
                action="auth.permission_denied",
                module_code=audit_module_code,
                resource_type=audit_resource_type,
                resource_id=grant.workspace_id,
                outcome=AuditOutcome.DENIED,
                reason=f"missing_permission:{perms_label}",
            )
            raise PermissionDenied("Required permission scope is not granted.")

    request.active_grant = grant
    return grant


class PortalPermission(BasePermission):
    """DRF permission class enforcing centralized IAM workspace, role, and RBAC scopes.

    Views configure any subset of:
    - `permission_map`: dict[str, list[tuple[str, str, str]]] keyed by HTTP method
    - `required_permissions`: list[tuple[str, str, str]]
    - `allowed_workspaces` / `allowed_workspaces_map`
    - `allowed_role_codes` / `allowed_role_codes_map`
    - `audit_module_code`: str (defaults to "FR-IAM")
    - `audit_resource_type`: str (defaults to "Workspace")
    """

    def has_permission(self, request, view) -> bool:
        method = request.method.upper()
        perm_map = getattr(view, "permission_map", None) or {}
        permission_getter = getattr(view, "get_required_permissions", None)
        required_permissions = (
            permission_getter(request)
            if callable(permission_getter)
            else perm_map.get(method, getattr(view, "required_permissions", None))
        )

        ws_map = getattr(view, "allowed_workspaces_map", None) or {}
        allowed_workspaces = ws_map.get(
            method, getattr(view, "allowed_workspaces", None)
        )

        role_map = getattr(view, "allowed_role_codes_map", None) or {}
        allowed_role_codes = role_map.get(
            method, getattr(view, "allowed_role_codes", None)
        )

        dept_id = None
        dept_getter = getattr(view, "get_permission_department_id", None)
        if callable(dept_getter):
            dept_id = dept_getter(request)

        check_portal_permission(
            request,
            required_permissions=required_permissions,
            allowed_workspaces=allowed_workspaces,
            allowed_role_codes=allowed_role_codes,
            department_id=dept_id,
            audit_module_code=getattr(view, "audit_module_code", "FR-IAM"),
            audit_resource_type=getattr(view, "audit_resource_type", "Workspace"),
            restricted_patient_operation=getattr(view, "restricted_patient_operation", None),
        )
        return True


def require_portal_permission(
    *,
    required_permissions: list[tuple[str, str, str]] | None = None,
    allowed_workspaces: tuple[str, ...] | list[str] | None = None,
    allowed_role_codes: tuple[str, ...] | list[str] | None = None,
    department_id_getter: Callable | None = None,
    audit_module_code: str = "FR-IAM",
    audit_resource_type: str = "Workspace",
    restricted_patient_operation: str | None = None,
):
    """Decorator enforcing check_portal_permission on DRF or function views."""

    def decorator(view_func):
        @wraps(view_func)
        def wrapper(*args, **kwargs):
            request = args[1] if len(args) > 1 and hasattr(args[1], "user") else args[0]
            dept_id = department_id_getter(request) if department_id_getter else None
            check_portal_permission(
                request,
                required_permissions=required_permissions,
                allowed_workspaces=allowed_workspaces,
                allowed_role_codes=allowed_role_codes,
                department_id=dept_id,
                audit_module_code=audit_module_code,
                audit_resource_type=audit_resource_type,
                restricted_patient_operation=restricted_patient_operation,
            )
            return view_func(*args, **kwargs)

        return wrapper

    return decorator
