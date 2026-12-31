"""Audited, scoped account unlock."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.views import APIView

from apps.common.audit import record_audit_event
from apps.common.responses import api_success

from .models import PermissionAction
from .permissions import PortalPermission
from .services import scoped_iam_users


class UserUnlockView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-IAM", "users", PermissionAction.ADMINISTER_ACCESS)]
    allowed_workspaces = ("administration",)
    audit_module_code = "FR-IAM"

    def post(self, request, user_id):
        reason = serializers.CharField(max_length=500).run_validation(request.data.get("reason"))
        with transaction.atomic():
            user = get_object_or_404(scoped_iam_users(getattr(request, "active_grant", None)).select_for_update(), id=user_id)
            user.failed_login_count = 0
            user.last_failed_login_at = None
            user.locked_until = None
            user.save(update_fields=["failed_login_count", "last_failed_login_at", "locked_until", "updated_at"])
            record_audit_event(request=request, action="iam.user_unlocked", module_code="FR-IAM",
                resource_type="User", resource_id=user.id, reason=reason)
        return api_success({"unlocked": True}, request=request)
