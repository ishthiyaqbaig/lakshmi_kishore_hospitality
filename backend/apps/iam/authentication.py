import hashlib
import uuid
from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import AccountState, IdentityType, UserSession


def _restricted_patient_request_allowed(method: str, path: str) -> bool:
    """Allow only account-scoped endpoints until a clinical PAT link exists."""
    exact = {
        ("GET", "/api/v1/auth/me/"),
        ("GET", "/api/v1/auth/csrf/"),
        ("GET", "/api/v1/auth/patient/enrollment-status/"),
        ("POST", "/api/v1/auth/logout/"),
        ("GET", "/api/v1/auth/workspaces/"),
        ("POST", "/api/v1/auth/workspaces/select/"),
        ("GET", "/api/v1/notifications/"),
        ("GET", "/api/v1/notifications/unread-count/"),
        ("POST", "/api/v1/notifications/read-all/"),
        ("GET", "/api/v1/appointments/patient/departments/"),
        ("GET", "/api/v1/appointments/patient/doctors/"),
        ("GET", "/api/v1/appointments/patient/availability/"),
        ("POST", "/api/v1/appointments/patient/requests/"),
        ("GET", "/api/v1/appointments/patient/requests/status/"),
        ("GET", "/api/v1/appointments/patient/reschedule-requests/"),
    }
    if (method.upper(), path) in exact:
        return True
    prefix, suffix = "/api/v1/notifications/", "/read/"
    if method.upper() == "POST" and path.startswith(prefix) and path.endswith(suffix):
        candidate = path[len(prefix) : -len(suffix)]
        try:
            uuid.UUID(candidate)
        except (TypeError, ValueError):
            return False
        return "/" not in candidate
    request_prefix = "/api/v1/appointments/patient/requests/"
    for action in ("cancel", "reschedule"):
        suffix = f"/{action}/"
        if method.upper() == "POST" and path.startswith(request_prefix) and path.endswith(suffix):
            candidate = path[len(request_prefix) : -len(suffix)]
            try:
                uuid.UUID(candidate)
            except (TypeError, ValueError):
                return False
            return "/" not in candidate
    ownership_prefix = "/api/v1/patients/first-visit-verifications/"
    ownership_suffix = "/confirm-account-ownership/"
    if (
        method.upper() == "POST"
        and path.startswith(ownership_prefix)
        and path.endswith(ownership_suffix)
    ):
        candidate = path[len(ownership_prefix) : -len(ownership_suffix)]
        try:
            uuid.UUID(candidate)
        except (TypeError, ValueError):
            return False
        return "/" not in candidate
    return False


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

        if user.identity_type == IdentityType.PATIENT and grant.access_class == "restricted":
            if not _restricted_patient_request_allowed(request.method, request.path):
                from apps.audit.models import AuditOutcome
                from apps.common.audit import record_audit_event

                # Authentication is still in progress here. Passing DRF's
                # Request wrapper to audit_scope would read request.auth,
                # re-enter this authenticator, and recurse until a 500.
                # Use the underlying Django request and preserve the verified
                # grant explicitly so the denial remains hospital-scoped.
                audit_request = request._request
                audit_request.active_grant = grant
                record_audit_event(
                    request=audit_request,
                    actor_user=user,
                    actor_role_code=grant.user_role.role.code,
                    action="auth.permission_denied",
                    module_code="FR-IAM",
                    resource_type="WorkspaceGrant",
                    resource_id=grant.id,
                    outcome=AuditOutcome.DENIED,
                    reason="restricted_patient_operation_not_allowed",
                )
                raise AuthenticationFailed(
                    "Restricted Patient Portal access is limited to account operations."
                )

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
