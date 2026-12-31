from rest_framework.permissions import BasePermission

from apps.iam.permissions import check_portal_permission
from apps.iam.services import active_grants_for_user

QLT_CORE_WORKSPACES = ("quality", "administration", "management")
QLT_REPORT_WORKSPACES = (
    "quality",
    "administration",
    "management",
    "reception",
    "doctor",
    "nursing",
    "emergency",
    "ipd",
    "icu",
    "operation-theatre",
    "maternity",
    "pharmacy",
    "medical-records",
)
QLT_COMPLAINT_WORKSPACES = QLT_REPORT_WORKSPACES + ("patient",)
QLT_READ_WORKSPACES = QLT_REPORT_WORKSPACES

QLT_CORE_ROLE_CODES = ("R-01", "R-02")
QLT_READ_ROLE_CODES = ("R-01", "R-02", "R-15")
QLT_STAFF_WORKFLOW_ROLES = ("R-01", "R-02", "R-03", "R-04", "R-05", "R-06")
QLT_COMPLAINT_SUBMIT_ROLES = ("R-01", "R-02", "R-03", "R-04", "R-05", "R-10", "R-14")
QLT_AUDIT_CHECKLIST_ROLES = ("R-01", "R-02", "R-03", "R-04", "R-15")


class QualityPortalPermission(BasePermission):
    """Method-aware RBAC and workspace checks for FR-QLT Quality & Incident Management."""

    def has_permission(self, request, view) -> bool:
        method = request.method.upper()
        perm_map = getattr(view, "permission_map", None) or {}
        required_permissions = perm_map.get(
            method, getattr(view, "required_permissions", None)
        )
        ws_map = getattr(view, "allowed_workspaces_map", None) or {}
        allowed_workspaces = ws_map.get(
            method, getattr(view, "allowed_workspaces", QLT_CORE_WORKSPACES)
        )
        role_map = getattr(view, "allowed_role_codes_map", None) or {}
        allowed_role_codes = role_map.get(
            method, getattr(view, "allowed_role_codes", QLT_CORE_ROLE_CODES)
        )
        check_portal_permission(
            request,
            required_permissions=required_permissions,
            allowed_workspaces=allowed_workspaces,
            allowed_role_codes=allowed_role_codes,
            department_id=quality_permission_department(request),
            audit_module_code="FR-QLT",
            audit_resource_type=getattr(view, "audit_resource_type", "QualityIncident"),
        )
        return True


def quality_permission_department(request):
    """Check the requested department, or the active assignment for scoped lists.

    This does not authorize individual records; service querysets and mutations
    retain their ownership, confidentiality and hospital checks.
    """
    session = getattr(request, "auth", None)
    grant = getattr(request, "active_grant", None)
    if grant is None and session is not None:
        grant = active_grants_for_user(request.user).filter(id=session.active_grant_id).first()
    requested = request.query_params.get("department_id")
    if request.method in ("POST", "PUT", "PATCH"):
        requested = request.data.get("department_id") or requested
    return requested or (grant.user_role.department_id if grant else None)
