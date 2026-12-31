from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission
from apps.iam.services import active_grants_for_user


class IpdPortalPermission(PortalPermission):
    """Fail-closed RBAC + active workspace grant enforcement for FR-IPD."""

    permission_map = {
        "GET": [("FR-IPD", "admission", PermissionAction.VIEW)],
        "POST": [("FR-IPD", "admission", PermissionAction.CREATE)],
        "PATCH": [("FR-IPD", "admission", PermissionAction.UPDATE)],
    }
    allowed_workspaces_map = {
        "GET": (
            "ipd",
            "nursing",
            "doctor",
            "emergency",
            "icu",
            "operation-theatre",
            "maternity",
            "billing",
            "administration",
            "management",
        ),
        "POST": ("ipd", "doctor", "nursing", "emergency", "administration"),
        "PATCH": ("ipd", "doctor", "nursing", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-05", "R-10"),
        "POST": ("R-01", "R-03", "R-04", "R-05"),
        "PATCH": ("R-01", "R-03", "R-04"),
    }



def ipd_permission_grant(request):
    """Return only the active grant bound to this authenticated session."""
    user = getattr(request, "user", None)
    session = getattr(request, "auth", None)
    if not user or not getattr(user, "is_authenticated", False) or session is None:
        return None
    return active_grants_for_user(user).select_related(
        "user_role__role", "user_role__department"
    ).filter(id=session.active_grant_id).first()


def ipd_permission_department(request, *, admission_id=None, order_id=None,
                              recommendation_id=None, department_id=None,
                              use_assigned=False):
    """Resolve a concrete target only inside the grant's hospital.

    Unresolvable targets confer no department permission. Services still
    validate ownership and the requested operation independently.
    """
    import uuid

    from apps.administration.models import Department
    from apps.opd.models import OpdAdmissionRecommendation

    from .models import Admission, InpatientOrder

    grant = ipd_permission_grant(request)
    assigned = getattr(getattr(grant, "user_role", None), "department", None)
    if assigned is None:
        return None
    hospital_id = assigned.hospital_id

    def parsed(value):
        try:
            return uuid.UUID(str(value))
        except (ValueError, TypeError, AttributeError):
            return None

    if admission_id is not None:
        return Admission.objects.filter(
            id=parsed(admission_id), hospital_id=hospital_id,
            department__hospital_id=hospital_id,
        ).values_list("department_id", flat=True).first()
    if order_id is not None:
        return InpatientOrder.objects.filter(
            id=parsed(order_id), admission__hospital_id=hospital_id,
            department__hospital_id=hospital_id,
        ).values_list("department_id", flat=True).first()
    if recommendation_id is not None:
        return OpdAdmissionRecommendation.objects.filter(
            id=parsed(recommendation_id), patient__hospital_id=hospital_id,
            recommended_department__hospital_id=hospital_id,
        ).values_list("recommended_department_id", flat=True).first()
    if department_id is not None:
        return Department.objects.filter(
            id=parsed(department_id), hospital_id=hospital_id
        ).values_list("id", flat=True).first()
    if use_assigned:
        from .services import HOSPITAL_SCOPED_IPD_ROLES
        if grant.user_role.role.code not in HOSPITAL_SCOPED_IPD_ROLES:
            return assigned.id
    return None
