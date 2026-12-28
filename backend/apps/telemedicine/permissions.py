from uuid import UUID

from rest_framework.permissions import BasePermission

from apps.iam.permissions import check_portal_permission

from .models import TelemedicineConsultation
from .services import resolve_hospital

TEL_READ_WORKSPACES = (
    "doctor",
    "reception",
    "administration",
    "management",
    "nursing",
    "billing",
    "medical-records",
    "quality",
    "patient",
)
TEL_BOOKING_WORKSPACES = (
    "reception",
    "administration",
    "management",
    "doctor",
    "patient",
)
TEL_ADMIN_WORKSPACES = ("administration", "management")
TEL_STAFF_BOOKING_WORKSPACES = ("reception", "administration", "management")
TEL_DOCTOR_WORKSPACE = ("doctor",)
TEL_PARTICIPANT_WORKSPACES = ("doctor", "patient", "nursing", "reception")

TEL_READ_ROLES = ("R-01", "R-02", "R-03", "R-04", "R-05", "R-10", "R-14", "R-15")
TEL_BOOKING_ROLES = ("R-01", "R-02", "R-03", "R-05", "R-14")
TEL_STAFF_APPROVE_ROLES = ("R-01", "R-02", "R-05")
TEL_CONFIG_ROLES = ("R-01", "R-02")
TEL_DOCTOR_ROLES = ("R-03",)
TEL_PARTICIPANT_ROLES = ("R-03", "R-14", "R-04", "R-05")


class TelemedicinePortalPermission(BasePermission):
    """Method-aware RBAC and workspace check across staff and patient telemedicine portals."""

    def has_permission(self, request, view) -> bool:
        method = request.method.upper()
        perm_map = getattr(view, "permission_map", None) or {}
        required_permissions = perm_map.get(
            method, getattr(view, "required_permissions", None)
        )
        ws_map = getattr(view, "allowed_workspaces_map", None) or {}
        allowed_workspaces = ws_map.get(
            method, getattr(view, "allowed_workspaces", TEL_READ_WORKSPACES)
        )
        role_map = getattr(view, "allowed_role_codes_map", None) or {}
        allowed_role_codes = role_map.get(
            method, getattr(view, "allowed_role_codes", TEL_READ_ROLES)
        )
        # Establish the authenticated workspace grant and role before looking
        # up a consultation. The lookup is then constrained to that grant's
        # hospital, and its stored department (never request data) supplies the
        # scope for the existing IAM permission check below.
        check_portal_permission(
            request,
            allowed_workspaces=allowed_workspaces,
            allowed_role_codes=allowed_role_codes,
            audit_module_code="FR-TEL",
            audit_resource_type=getattr(view, "audit_resource_type", "TelemedicineConsultation"),
        )

        grant = request.active_grant
        target_department_id = grant.user_role.department_id
        consultation_id = getattr(view, "kwargs", {}).get("consultation_id")
        if consultation_id:
            # A malformed or foreign-hospital identifier does not provide
            # department scope. Service-level lookup still returns its normal
            # not-found response after the permission gate where applicable.
            try:
                consultation_uuid = UUID(str(consultation_id))
            except (TypeError, ValueError):
                consultation_uuid = None
            consultation_department_id = None
            if consultation_uuid is not None:
                consultation_department_id = (
                    TelemedicineConsultation.objects.filter(
                        id=consultation_uuid,
                        hospital_id=resolve_hospital(request).id,
                    )
                    .values_list("department_id", flat=True)
                    .first()
                )
            if consultation_department_id is not None:
                target_department_id = consultation_department_id

        request.tel_target_department_id = target_department_id
        if required_permissions:
            check_portal_permission(
                request,
                required_permissions=required_permissions,
                allowed_workspaces=allowed_workspaces,
                allowed_role_codes=allowed_role_codes,
                department_id=target_department_id,
                audit_module_code="FR-TEL",
                audit_resource_type=getattr(view, "audit_resource_type", "TelemedicineConsultation"),
            )
        return True
