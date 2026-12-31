from django.conf import settings
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.common.responses import api_success

from .models import BreakGlassEvent, PermissionAction
from .serializers import BreakGlassGrantSerializer
from .services import (
    active_grants_for_user,
    has_scoped_permission,
    hospital_break_glass_governance_approved,
)


def oversight_capabilities(request):
    grant = active_grants_for_user(request.user).filter(
        id=getattr(request.auth, "active_grant_id", None), workspace__slug="administration"
    ).first()
    dept = grant.user_role.department if grant else None
    enabled = bool(dept and request.user.is_active and getattr(settings, "NEXTCARE_ENABLE_BREAK_GLASS_ADMIN_ACCESS", False)
                   and hospital_break_glass_governance_approved(dept.hospital_id))
    def allowed(resource, action):
        return enabled and has_scoped_permission(request.user, grant, module_code="FR-IAM",
                                                 resource_code=resource, action=action)
    return (dept.hospital_id if enabled else None), {
        "monitor": allowed("break_glass_grant", PermissionAction.VIEW),
        "detail": allowed("break_glass_grant_detail", PermissionAction.VIEW),
        "revoke": allowed("break_glass_grant", PermissionAction.CANCEL),
        "history": allowed("break_glass_event_history", PermissionAction.VIEW),
        "review": allowed("break_glass_review", PermissionAction.APPROVE),
        "justification": allowed("break_glass_justification", PermissionAction.VIEW),
    }


def oversight_projection(event, capabilities):
    data = dict(BreakGlassGrantSerializer(event).data)
    if not capabilities["justification"]:
        data.pop("justification", None)
        data.pop("reason_code", None)
    return data


class BreakGlassOversightCapabilitiesView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request):
        _, capabilities = oversight_capabilities(request)
        return api_success(capabilities, request=request)


class BreakGlassGrantDetailView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request, event_id):
        hospital, capabilities = oversight_capabilities(request)
        if not hospital or not capabilities["detail"]:
            raise PermissionDenied("Grant monitoring permission is required.")
        event = BreakGlassEvent.objects.filter(id=event_id, hospital_id=hospital).first()
        if not event:
            raise NotFound()
        from apps.common.audit import record_audit_event
        record_audit_event(request=request, action="break_glass.grant_viewed", module_code="FR-IAM",
            resource_type="BreakGlassEvent", resource_id=event.id)
        return api_success(oversight_projection(event, capabilities), request=request)
