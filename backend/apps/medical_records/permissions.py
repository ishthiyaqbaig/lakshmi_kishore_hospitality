from rest_framework.permissions import BasePermission

from apps.iam.permissions import check_portal_permission

MRD_STAFF_WORKSPACES = ("medical-records", "administration", "management")
MRD_READ_WORKSPACES = ("medical-records", "administration", "management", "doctor", "reception")
MRD_REQUEST_SUBMIT_WORKSPACES = (
    "medical-records",
    "administration",
    "management",
    "doctor",
    "reception",
)

MRD_CORE_ROLE_CODES = ("R-01", "R-02")
MRD_READ_ROLE_CODES = ("R-01", "R-02", "R-15", "R-03", "R-05")
MRD_REQUEST_SUBMIT_ROLE_CODES = ("R-01", "R-02", "R-03", "R-05")
MRD_AUDIT_ROLE_CODES = ("R-01", "R-02", "R-15")


class MrdPortalPermission(BasePermission):
    """Method-aware RBAC & workspace enforcement for FR-MRD endpoints."""

    def has_permission(self, request, view) -> bool:
        method = request.method.upper()
        perm_map = getattr(view, "permission_map", None) or {}
        required_permissions = perm_map.get(
            method, getattr(view, "required_permissions", None)
        )
        ws_map = getattr(view, "allowed_workspaces_map", None) or {}
        allowed_workspaces = ws_map.get(
            method, getattr(view, "allowed_workspaces", MRD_STAFF_WORKSPACES)
        )
        role_map = getattr(view, "allowed_role_codes_map", None) or {}
        allowed_role_codes = role_map.get(
            method, getattr(view, "allowed_role_codes", MRD_CORE_ROLE_CODES)
        )
        department_getter = getattr(view, "get_permission_department_id", None)
        department_id = None
        if callable(department_getter) and required_permissions:
            check_portal_permission(
                request,
                allowed_workspaces=allowed_workspaces,
                allowed_role_codes=allowed_role_codes,
                audit_module_code="FR-MRD",
                audit_resource_type=getattr(view, "audit_resource_type", "MedicalRecordIndex"),
            )
            department_id = department_getter(request)
        check_portal_permission(
            request,
            required_permissions=required_permissions,
            allowed_workspaces=allowed_workspaces,
            allowed_role_codes=allowed_role_codes,
            department_id=department_id,
            audit_module_code="FR-MRD",
            audit_resource_type=getattr(view, "audit_resource_type", "MedicalRecordIndex"),
        )
        return True
