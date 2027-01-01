"""Verify possession of a recovery channel from an authenticated session."""
import secrets
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.module_loading import import_string
from django.views.decorators.csrf import csrf_protect
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.common.audit import record_audit_event
from apps.common.exceptions import api_error
from apps.common.responses import api_success

from .models import PasswordRecoveryChannel, RecoveryContactChallenge, User
from .security_controls import contact_digest, source_allowed


def invalid(request):
    return api_error(code="RECOVERY_CONTACT_INVALID", message="Unable to verify recovery channel.", status_code=400, request=request)


@method_decorator(csrf_protect, name="dispatch")
class RecoveryContactView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        import hmac
        return api_success({channel: bool(value and digest and hmac.compare_digest(digest, contact_digest(channel, value)))
            for channel, value, digest in [("email", user.email, user.email_recovery_digest),
                ("mobile", user.phone, user.phone_recovery_digest)]}, request=request)

    def post(self, request):
        if not source_allowed(request, "contact", getattr(settings, "NEXTCARE_RECOVERY_SOURCE_LIMIT", 30)):
            return invalid(request)
        if not request.user.check_password(str(request.data.get("password", ""))):
            return invalid(request)
        channel = request.data.get("channel")
        if channel not in PasswordRecoveryChannel.values:
            return invalid(request)
        recipient = request.user.email if channel == "email" else request.user.phone
        if not recipient:
            return invalid(request)
        code = f"{secrets.randbelow(1_000_000):06d}"
        try:
            with transaction.atomic():
                challenge = RecoveryContactChallenge.objects.create(user=request.user, channel=channel,
                    contact_digest=contact_digest(channel, recipient), code_hash=make_password(code),
                    expires_at=timezone.now() + timedelta(minutes=5))
                if channel == "email":
                    if not getattr(settings, "NEXTCARE_PASSWORD_RECOVERY_EMAIL_ENABLED", False) or not settings.DEFAULT_FROM_EMAIL:
                        raise ValueError("delivery not configured")
                    if send_mail("Verify NextCare recovery email", f"Your verification code is {code}. It expires in 5 minutes.",
                        settings.DEFAULT_FROM_EMAIL, [recipient], fail_silently=False) != 1:
                        raise ValueError("delivery failed")
                else:
                    sender = getattr(settings, "NEXTCARE_PASSWORD_RECOVERY_SMS_SENDER", "")
                    if not sender:
                        raise ValueError("delivery not configured")
                    import_string(sender)(recipient=recipient, code=code, expires_in_seconds=300)
        except Exception:
            return api_error(code="DELIVERY_UNAVAILABLE", message="Recovery channel delivery is not configured or unavailable.", status_code=424, request=request)
        return api_success({"challenge_id": str(challenge.id)}, request=request)


@method_decorator(csrf_protect, name="dispatch")
class RecoveryContactVerifyView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not source_allowed(request, "contact_verify", getattr(settings, "NEXTCARE_RECOVERY_VERIFY_SOURCE_LIMIT", 60)):
            return invalid(request)
        try:
            challenge_id = UUID(str(request.data.get("challenge_id", "")))
        except (ValueError, TypeError):
            return invalid(request)
        with transaction.atomic():
            challenge = RecoveryContactChallenge.objects.select_for_update().filter(id=challenge_id, user=request.user).first()
            if not challenge or challenge.consumed_at or challenge.expires_at <= timezone.now() or challenge.attempts >= 5:
                return invalid(request)
            user = User.objects.select_for_update().get(id=request.user.id)
            value = user.email if challenge.channel == "email" else user.phone
            if not value or contact_digest(challenge.channel, value) != challenge.contact_digest or not check_password(str(request.data.get("code", "")), challenge.code_hash):
                challenge.attempts += 1
                challenge.save(update_fields=["attempts"])
                return invalid(request)
            field = "email_recovery_digest" if challenge.channel == "email" else "phone_recovery_digest"
            setattr(user, field, challenge.contact_digest)
            user.save(update_fields=[field, "updated_at"])
            challenge.consumed_at = timezone.now()
            challenge.save(update_fields=["consumed_at"])
            record_audit_event(request=request, action="auth.recovery_channel_verified", module_code="FR-IAM",
                resource_type="User", resource_id=user.id, after_snapshot={"channel": challenge.channel})
        return api_success({"verified": True}, request=request)
