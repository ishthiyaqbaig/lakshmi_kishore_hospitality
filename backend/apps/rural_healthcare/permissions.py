from rest_framework.permissions import BasePermission

from apps.iam.permissions import check_portal_permission

RUR_STAFF_WORKSPACES = (
    "reception",
    "administration",
    "management",
    "doctor",
    "nursing",
)
RUR_READ_WORKSPACES = (
    "reception",
    "administration",
    "management",
    "doctor",
    "nursing",
    "billing",
    "medical-records",
    "quality",
)
RUR_ADMIN_GOV_WORKSPACES = ("administration", "management", "reception")

RUR_ASSISTED_ROLE_CODES = ("R-01", "R-02", "R-05", "R-03", "R-04")
RUR_READ_ROLE_CODES = ("R-01", "R-02", "R-03", "R-04", "R-05", "R-10", "R-15")
RUR_CONFIG_ROLE_CODES = ("R-01", "R-02")
RUR_ADMIN_ROLE_CODES = ("R-01", "R-02", "R-05")


class RuralPortalPermission(BasePermission):
    """Method-aware RBAC & workspace enforcement for FR-RUR workflows."""

    def has_permission(self, request, view) -> bool:
        method = request.method.upper()
        perm_map = getattr(view, "permission_map", None) or {}
        required_permissions = perm_map.get(
            method, getattr(view, "required_permissions", None)
        )
        ws_map = getattr(view, "allowed_workspaces_map", None) or {}
        allowed_workspaces = ws_map.get(
            method, getattr(view, "allowed_workspaces", RUR_STAFF_WORKSPACES)
        )
        role_map = getattr(view, "allowed_role_codes_map", None) or {}
        allowed_role_codes = role_map.get(
            method, getattr(view, "allowed_role_codes", RUR_ASSISTED_ROLE_CODES)
        )
        # Establish the active workspace and role first. Views that operate on
        # department-scoped resources may then resolve a canonical department
        # from same-hospital database state before IAM evaluates the permission.
        check_portal_permission(
            request,
            allowed_workspaces=allowed_workspaces,
            allowed_role_codes=allowed_role_codes,
            audit_module_code="FR-RUR",
            audit_resource_type=getattr(view, "audit_resource_type", "RuralCamp"),
        )
        department_getter = getattr(view, "get_permission_department_id", None)
        department_id = department_getter(request) if callable(department_getter) else None
        if required_permissions:
            check_portal_permission(
                request,
                required_permissions=required_permissions,
                allowed_workspaces=allowed_workspaces,
                allowed_role_codes=allowed_role_codes,
                department_id=department_id,
                audit_module_code="FR-RUR",
                audit_resource_type=getattr(view, "audit_resource_type", "RuralCamp"),
            )
        return True
