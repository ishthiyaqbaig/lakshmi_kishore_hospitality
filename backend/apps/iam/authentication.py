import hashlib
from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import AccountState, IdentityType, UserSession


class NextCareSessionScheme(OpenApiAuthenticationExtension):
    target_class = "apps.iam.authentication.NextCareSessionAuthentication"
    name = "cookieAuth"

    def get_security_definition(self, auto_schema):
        return {
            "type": "apiKey",
            "in": "cookie",
            "name": "nextcare_sessionid",
        }


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class NextCareSessionAuthentication(SessionAuthentication):
    """Session authentication returning HTTP 401 on missing/revoked sessions and honoring CSRF."""

    def authenticate_header(self, request):
        return "Session"

    def authenticate(self, request):
        result = super().authenticate(request)
        if result is None:
            return None

        user, _ = result
        if not user.is_active or user.account_state != AccountState.ACTIVE:
            raise AuthenticationFailed("User account is inactive.")

        raw_token = request._request.session.get("nc_session_token")
        if not raw_token:
            raise AuthenticationFailed("Session tracking record is missing.")

        now = timezone.now()
        user_session = UserSession.objects.filter(
            user=user,
            session_hash=hash_session_token(raw_token),
        ).first()
        if (
            user_session is None
            or user_session.revoked_at is not None
            or user_session.expires_at <= now
        ):
            raise AuthenticationFailed("Session has expired or been revoked.")

        from .mfa import needs_factor
        from .services import active_grants_for_user
        grant = active_grants_for_user(user).filter(id=user_session.active_grant_id).first()
        if grant is None or (needs_factor(user, grant) and user_session.auth_strength != "mfa"):
            raise AuthenticationFailed("Session has expired or been revoked.")

        idle_seconds = (
            getattr(settings, "NEXTCARE_PATIENT_SESSION_IDLE_SECONDS", 1800)
            if user.identity_type == IdentityType.PATIENT
            else getattr(settings, "NEXTCARE_STAFF_SESSION_IDLE_SECONDS", 900)
        )
        if user_session.last_seen_at + timedelta(seconds=idle_seconds) <= now:
            user_session.revoked_at = now
            user_session.revoked_reason = "inactivity_timeout"
            user_session.save(update_fields=["revoked_at", "revoked_reason"])
            raise AuthenticationFailed("Session has expired or been revoked.")

        user_session.last_seen_at = now
        user_session.save(update_fields=["last_seen_at"])
        request._request._nc_session_deadline = min(
            user_session.expires_at, user_session.last_seen_at + timedelta(seconds=idle_seconds)
        )
        return (user, user_session)
