"""Authenticated MFA management and password-verified login challenge."""
import base64
import secrets
from uuid import UUID
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.db import transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from apps.common.audit import record_audit_event
from apps.common.exceptions import api_error
from apps.common.responses import api_success
from .models import MfaDevice, User
from .mfa import check_totp, finish_login, new_recovery_codes, seal, verify_factor


def failure(request):
    return api_error(code="MFA_INVALID", message="Unable to verify the authentication code.", status_code=403, request=request)


@method_decorator(csrf_protect, name="dispatch")
class MfaLoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        result = finish_login(request, str(request.data.get("code", ""))[:100])
        if not result:
            return failure(request)
        user, grant, _ = result
        ws = grant.workspace
        return api_success({"user": {"id": str(user.id), "username": user.username,
            "full_name": user.full_name, "identity_type": user.identity_type},
            "active_workspace": {"grant_id": str(grant.id), "slug": ws.slug, "name": ws.name,
            "portal_index": ws.portal_index, "audience": ws.audience,
            "role_code": grant.user_role.role.code}}, request=request)


@method_decorator(csrf_protect, name="dispatch")
class MfaDeviceView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        device = MfaDevice.objects.filter(user=request.user, verified_at__isnull=False, revoked_at__isnull=True).first()
        return api_success({"enabled": bool(device), "verified_at": device.verified_at if device else None,
            "configured": bool(getattr(settings, "NEXTCARE_MFA_ENCRYPTION_KEY", ""))}, request=request)

    def post(self, request):
        from .security_controls import source_allowed
        if not source_allowed(request, "mfa_enroll", 30):
            return failure(request)
        if not request.user.check_password(str(request.data.get("password", ""))):
            return failure(request)
        if not getattr(settings, "NEXTCARE_MFA_ENCRYPTION_KEY", ""):
            return api_error(code="MFA_NOT_CONFIGURED", message="MFA encryption is not configured.", status_code=424, request=request)
        with transaction.atomic():
            User.objects.select_for_update().get(id=request.user.id)
            if MfaDevice.objects.filter(user=request.user, verified_at__isnull=False, revoked_at__isnull=True).exists():
                return api_error(code="MFA_ALREADY_ENROLLED", message="An authenticator is already enrolled.", status_code=409, request=request)
            secret = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
            MfaDevice.objects.filter(user=request.user, verified_at__isnull=True, revoked_at__isnull=True).update(revoked_at=timezone.now())
            device = MfaDevice.objects.create(user=request.user, method="totp", secret_ref=seal(secret))
        uri = "otpauth://totp/" + quote("NextCare:" + request.user.username, safe="") + "?secret=" + secret + "&issuer=NextCare"
        return api_success({"device_id": str(device.id), "secret": secret, "otpauth_uri": uri}, request=request)


@method_decorator(csrf_protect, name="dispatch")
class MfaVerifyEnrollmentView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            device_id = UUID(str(request.data.get("device_id", "")))
        except (ValueError, TypeError, AttributeError):
            return failure(request)
        with transaction.atomic():
            device = MfaDevice.objects.select_for_update().filter(user=request.user, verified_at__isnull=True,
                revoked_at__isnull=True, id=device_id).first()
            if not device or device.enrollment_attempts >= 5 or device.created_at < timezone.now() - timedelta(minutes=10):
                return failure(request)
            if not check_totp(device, str(request.data.get("code", ""))):
                device.enrollment_attempts += 1
                device.save(update_fields=["enrollment_attempts"])
                return failure(request)
            device.verified_at = timezone.now()
            device.save(update_fields=["verified_at"])
            request.user.mfa_enabled = True
            request.user.save(update_fields=["mfa_enabled", "updated_at"])
            request.auth.auth_strength = "mfa"
            request.auth.save(update_fields=["auth_strength"])
            codes = new_recovery_codes(device)
            record_audit_event(request=request, action="auth.mfa_enrolled", module_code="FR-IAM",
                resource_type="MfaDevice", resource_id=device.id)
        return api_success({"recovery_codes": codes}, request=request)


@method_decorator(csrf_protect, name="dispatch")
class MfaRecoveryCodesView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        from .security_controls import source_allowed
        if not source_allowed(request, "mfa_recovery_codes", 30) or request.auth.auth_strength != "mfa":
            return failure(request)
        with transaction.atomic():
            device = MfaDevice.objects.select_for_update().filter(user=request.user, verified_at__isnull=False,
                revoked_at__isnull=True).first()
            if not device or not verify_factor(request.user, str(request.data.get("code", ""))):
                return failure(request)
            codes = new_recovery_codes(device)
            record_audit_event(request=request, action="auth.mfa_recovery_codes_rotated", module_code="FR-IAM",
                resource_type="MfaDevice", resource_id=device.id)
        return api_success({"recovery_codes": codes}, request=request)
