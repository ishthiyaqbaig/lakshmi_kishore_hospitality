from django.db import transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.views import APIView

from apps.common.audit import record_audit_event
from apps.common.responses import api_success

from .break_glass_governance import BreakGlassGovernanceApproval
from .models import BreakGlassPolicy, PermissionAction
from .permissions import PortalPermission
from .services import has_scoped_permission


class ReasonInput(serializers.Serializer):
    reason = serializers.CharField(max_length=250)


@method_decorator(csrf_protect, name="dispatch")
class BreakGlassGovernanceView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {"GET": [("FR-IAM", "break_glass_governance", PermissionAction.VIEW)],
                      "POST": [("FR-IAM", "break_glass_governance", PermissionAction.APPROVE)],
                      "DELETE": [("FR-IAM", "break_glass_governance", PermissionAction.APPROVE)]}
    allowed_workspaces = ("administration",)

    def policy(self, request, policy_id):
        dept = request.active_grant.user_role.department
        if not dept:
            raise PermissionDenied("A hospital assignment is required.")
        policy = BreakGlassPolicy.objects.filter(id=policy_id, hospital_id=dept.hospital_id).first()
        if not policy:
            raise NotFound()
        return policy

    def get(self, request, policy_id):
        policy = self.policy(request, policy_id)
        row = BreakGlassGovernanceApproval.objects.filter(policy=policy).first()
        return api_success({"approved": bool(row and not row.revoked_at),
            "can_approve": has_scoped_permission(request.user, request.active_grant, module_code="FR-IAM",
                resource_code="break_glass_governance", action=PermissionAction.APPROVE),
            "approved_at": row.approved_at if row else None}, request=request)

    @transaction.atomic
    def post(self, request, policy_id):
        policy = self.policy(request, policy_id)
        policy = BreakGlassPolicy.objects.select_for_update().get(id=policy.id)
        data = ReasonInput(data=request.data)
        data.is_valid(raise_exception=True)
        if policy.status not in ("approved", "published") or not policy.enabled:
            raise ValidationError("Only an approved or published enabled policy can receive clinical governance approval.")
        if request.user.id in (policy.submitted_by_id, policy.approved_by_id, policy.published_by_id):
            raise PermissionDenied("Clinical governance approval must be independent of policy preparation.")
        from .services import BREAK_GLASS_CATEGORIES
        if (not (1 <= policy.duration_minutes <= 60 and 1 <= policy.review_deadline_hours <= 24)
            or policy.eligible_role_codes != ["R-03"] or policy.allowed_actions != ["read"]
            or not policy.allowed_record_categories
            or not set(policy.allowed_record_categories).issubset(BREAK_GLASS_CATEGORIES)
            or policy.cross_hospital_enabled or policy.reauthentication_mode != "password"
            or policy.notification_recipient_groups or policy.escalation_after_hours is not None):
            raise ValidationError("Policy exceeds the supported emergency access contract.")
        if BreakGlassGovernanceApproval.objects.filter(policy=policy).exists():
            raise ValidationError("A governance decision already exists. Publish a new policy version.")
        row = BreakGlassGovernanceApproval.objects.create(policy=policy, approved_by=request.user, reason=data.validated_data["reason"])
        record_audit_event(request=request, action="break_glass.governance_approved", module_code="FR-IAM",
            resource_type="BreakGlassPolicy", resource_id=policy.id, reason=row.reason)
        return api_success({"approved": True, "approved_at": row.approved_at}, request=request, status=201)

    @transaction.atomic
    def delete(self, request, policy_id):
        policy = self.policy(request, policy_id)
        data = ReasonInput(data=request.data)
        data.is_valid(raise_exception=True)
        row = BreakGlassGovernanceApproval.objects.select_for_update().filter(policy=policy).first()
        if not row:
            raise NotFound()
        if not row.revoked_at:
            row.revoked_at, row.revoked_by = timezone.now(), request.user
            row.save(update_fields=["revoked_at", "revoked_by"])
            record_audit_event(request=request, action="break_glass.governance_revoked", module_code="FR-IAM",
                resource_type="BreakGlassPolicy", resource_id=policy.id, reason=data.validated_data["reason"])
        return api_success({"approved": False}, request=request)
