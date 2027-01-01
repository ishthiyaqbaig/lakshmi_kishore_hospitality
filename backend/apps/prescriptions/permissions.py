from apps.iam.permissions import PortalPermission, check_portal_permission
from apps.iam.services import active_grants_for_user


class PrescriptionPortalPermission(PortalPermission):
    """Centralized IAM PortalPermission configured for FR-RX Doctor & Pharmacy workflows."""

    audit_module_code = "FR-RX"
    audit_resource_type = "Prescription"

    def _resolve_department_id(self, request, view):
        dept_getter = getattr(view, "get_permission_department_id", None)
        if callable(dept_getter):
            explicit_dept_id = dept_getter(request)
            if explicit_dept_id is not None:
                return explicit_dept_id
        user = getattr(request, "user", None)
        session = getattr(request, "auth", None)
        if (
            not user
            or not getattr(user, "is_authenticated", False)
            or session is None
        ):
            return None
        grant = (
            active_grants_for_user(user)
            .filter(id=getattr(session, "active_grant_id", None))
            .select_related("user_role")
            .first()
        )
        return grant.user_role.department_id if grant else None

    def has_permission(self, request, view) -> bool:
        method = request.method.upper()
        perm_map = getattr(view, "permission_map", None) or {}
        required_permissions = perm_map.get(
            method, getattr(view, "required_permissions", None)
        )

        ws_map = getattr(view, "allowed_workspaces_map", None) or {}
        allowed_workspaces = ws_map.get(
            method, getattr(view, "allowed_workspaces", None)
        )

        role_map = getattr(view, "allowed_role_codes_map", None) or {}
        allowed_role_codes = role_map.get(
            method, getattr(view, "allowed_role_codes", None)
        )

        dept_id = self._resolve_department_id(request, view)

        check_portal_permission(
            request,
            required_permissions=required_permissions,
            allowed_workspaces=allowed_workspaces,
            allowed_role_codes=allowed_role_codes,
            department_id=dept_id,
            audit_module_code=getattr(view, "audit_module_code", "FR-IAM"),
            audit_resource_type=getattr(view, "audit_resource_type", "Workspace"),
        )
        return True


class PharmacyPortalPermission(PrescriptionPortalPermission):
    """Centralized IAM PortalPermission configured for FR-PHM Pharmacy workflows."""

    audit_module_code = "FR-PHM"
    audit_resource_type = "Prescription"
