"""Explicit, audited administrator reset of a scoped user's authenticator."""
from datetime import timedelta

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.views import APIView

from apps.common.audit import record_audit_event
from apps.common.exceptions import api_error
from apps.common.responses import api_success
from .models import MfaDevice, MfaLoginChallenge, PermissionAction, User, UserSession
from .permissions import PortalPermission
from .services import scoped_iam_users


class AdminMfaResetView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-IAM", "users", PermissionAction.ADMINISTER_ACCESS)]
    allowed_workspaces = ("administration",)
    audit_module_code = "FR-IAM"

    def post(self, request, user_id):
        reason = serializers.CharField(max_length=500).run_validation(request.data.get("reason"))
        session = request.auth
        if (not session or session.auth_strength != "mfa" or
                session.created_at < timezone.now() - timedelta(minutes=15) or user_id == request.user.id):
            return api_error(code="STEP_UP_REQUIRED", message="A separate recently MFA-authenticated administrator is required.",
                status_code=403, request=request)
        with transaction.atomic():
            target = get_object_or_404(scoped_iam_users(getattr(request, "active_grant", None)).select_for_update(), id=user_id)
            now = timezone.now()
            MfaDevice.objects.filter(user=target, revoked_at__isnull=True).update(revoked_at=now)
            MfaLoginChallenge.objects.filter(user=target, consumed_at__isnull=True).update(consumed_at=now)
            UserSession.objects.filter(user=target, revoked_at__isnull=True).update(revoked_at=now, revoked_reason="mfa_reset")
            target.mfa_enabled = False
            target.save(update_fields=["mfa_enabled", "updated_at"])
            record_audit_event(request=request, action="auth.mfa_admin_reset", module_code="FR-IAM",
                resource_type="User", resource_id=target.id, reason=reason)
        return api_success({"reset": True}, request=request)
