import secrets
import uuid
from datetime import timedelta

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.contrib.auth import login, logout
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.module_loading import import_string

from apps.audit.models import AuditEvent, AuditOutcome
from apps.common.audit import record_audit_event

from .authentication import hash_session_token
from .models import (
    AccountState,
    BreakGlassEligibility,
    BreakGlassEvent,
    BreakGlassPolicy,
    IdentityType,
    PasswordRecoveryChallenge,
    PasswordRecoveryChannel,
    PatientEnrollmentChallenge,
    PatientEnrollmentPurpose,
    PermissionAction,
    PortalAudience,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    UserSession,
    Workspace,
    WorkspaceGrant,
)

RECOVERY_MAX_ATTEMPTS = 5
RECOVERY_MAX_REQUESTS_PER_WINDOW = 3
BREAK_GLASS_DURATION = timedelta(minutes=30)
BREAK_GLASS_ELIGIBLE_ROLE_CODES = ("R-03", "R-04")


class PasswordRecoveryError(Exception):
    """A deliberately non-enumerating password recovery failure."""


def _recovery_user_for_identifier(identifier: str, channel: str) -> User | None:
    value = (identifier or "").strip()
    if not value:
        return None
    candidates = User.objects.filter(
        Q(username__iexact=value) | Q(email__iexact=value) | Q(phone=value)
    ).distinct()
    if candidates.count() != 1:
        return None
    user = candidates.first()
    if not user or not user.is_active or user.account_state != AccountState.ACTIVE:
        return None
    import hmac

    from .security_controls import contact_digest
    if channel == PasswordRecoveryChannel.EMAIL:
        value, verified = user.email, user.email_recovery_digest
    elif channel == PasswordRecoveryChannel.MOBILE:
        value, verified = user.phone, user.phone_recovery_digest
    else:
        return None
    if not value or not verified or not hmac.compare_digest(verified, contact_digest(channel, value)):
        return None
    return user


def _deliver_password_recovery(*, channel: str, recipient: str, challenge_id, code: str) -> None:
    """Use approved configuration-backed delivery only; no fallback credentials."""
    if channel == PasswordRecoveryChannel.EMAIL:
        if (
            not getattr(settings, "NEXTCARE_PASSWORD_RECOVERY_EMAIL_ENABLED", False)
            or not getattr(settings, "NEXTCARE_FRONTEND_BASE_URL", "")
            or not getattr(settings, "DEFAULT_FROM_EMAIL", "")
        ):
            raise PasswordRecoveryError("email delivery is not configured")
        reset_url = (
            f"{settings.NEXTCARE_FRONTEND_BASE_URL.rstrip('/')}/login"
            f"?recovery_challenge={challenge_id}&code={code}"
        )
        sent = send_mail(
            subject="NextCare password reset",
            message=(
                "A password reset was requested for your NextCare account. "
                f"Use this single-use link within {getattr(settings, 'NEXTCARE_RECOVERY_EXPIRY_MINUTES', 15)} minutes: {reset_url}"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[recipient],
            fail_silently=False,
        )
        if sent != 1:
            raise PasswordRecoveryError("email delivery did not confirm acceptance")
        return

    sender_path = getattr(settings, "NEXTCARE_PASSWORD_RECOVERY_SMS_SENDER", "").strip()
    if not sender_path:
        raise PasswordRecoveryError("SMS delivery is not configured")
    sender = import_string(sender_path)
    sender(recipient=recipient, code=code, expires_in_seconds=300)


def request_password_recovery(request, *, identifier: str, channel: str) -> uuid.UUID:
    """Create and deliver one recovery challenge without exposing account existence."""
    from .security_controls import source_allowed
    if not source_allowed(request, "recovery", getattr(settings, "NEXTCARE_RECOVERY_SOURCE_LIMIT", 30)):
        _record_audit(request, action="auth.password_recovery_requested", resource_type="PasswordRecovery", outcome=AuditOutcome.DENIED, reason="source_rate_limited")
        return uuid.uuid4()
    user = _recovery_user_for_identifier(identifier, channel)
    if user is None:
        _record_audit(request, action="auth.password_recovery_requested", resource_type="PasswordRecovery", outcome=AuditOutcome.DENIED, reason="unmatched_identifier")
        return uuid.uuid4()

    now = timezone.now()
    recent_count = PasswordRecoveryChallenge.objects.filter(
        user=user, created_at__gte=now - timedelta(minutes=getattr(settings, "NEXTCARE_RECOVERY_WINDOW_MINUTES", 15))
    ).count()
    if recent_count >= getattr(settings, "NEXTCARE_RECOVERY_MAX_REQUESTS", RECOVERY_MAX_REQUESTS_PER_WINDOW):
        _record_audit(request, actor_user=user, action="auth.password_recovery_requested", resource_type="PasswordRecovery", outcome=AuditOutcome.DENIED, reason="rate_limited")
        return uuid.uuid4()

    code = secrets.token_urlsafe(32) if channel == PasswordRecoveryChannel.EMAIL else f"{secrets.randbelow(1_000_000):06d}"
    recipient = user.email if channel == PasswordRecoveryChannel.EMAIL else user.phone
    try:
        with transaction.atomic():
            User.objects.select_for_update().get(id=user.id)
            recent_count = PasswordRecoveryChallenge.objects.filter(user=user,
                created_at__gte=now - timedelta(minutes=getattr(settings, "NEXTCARE_RECOVERY_WINDOW_MINUTES", 15))).count()
            if recent_count >= getattr(settings, "NEXTCARE_RECOVERY_MAX_REQUESTS", RECOVERY_MAX_REQUESTS_PER_WINDOW):
                _record_audit(request, actor_user=user, action="auth.password_recovery_requested", resource_type="PasswordRecovery", outcome=AuditOutcome.DENIED, reason="rate_limited")
                return uuid.uuid4()
            PasswordRecoveryChallenge.objects.filter(
                user=user, consumed_at__isnull=True, invalidated_at__isnull=True
            ).update(invalidated_at=now)
            challenge = PasswordRecoveryChallenge.objects.create(
                user=user,
                channel=channel,
                secret_hash=make_password(code),
                expires_at=now + timedelta(minutes=getattr(settings, "NEXTCARE_RECOVERY_EXPIRY_MINUTES", 15)),
                requested_ip=_client_ip(request),
            )
            _deliver_password_recovery(
                channel=channel, recipient=recipient, challenge_id=challenge.id, code=code
            )
            _record_audit(request, actor_user=user, action="auth.password_recovery_requested", resource_type="PasswordRecovery", resource_id=challenge.id)
            return challenge.id
    except Exception:
        # Preserve non-enumeration and do not leave an actionable challenge when
        # delivery is unavailable or rejected.
        _record_audit(request, actor_user=user, action="auth.password_recovery_delivery_failed", resource_type="PasswordRecovery", outcome=AuditOutcome.FAILURE)
        return uuid.uuid4()


def verify_password_recovery(request, *, challenge_id, code: str) -> str:
    from .security_controls import source_allowed
    if not source_allowed(request, "recovery_verify", getattr(settings, "NEXTCARE_RECOVERY_VERIFY_SOURCE_LIMIT", 60)):
        raise PasswordRecoveryError("invalid challenge")
    now = timezone.now()
    proof = None
    with transaction.atomic():
        challenge = PasswordRecoveryChallenge.objects.select_for_update().filter(id=challenge_id).first()
        if (
            challenge is not None and challenge.consumed_at is None
            and challenge.invalidated_at is None and challenge.expires_at > now
            and challenge.attempt_count < getattr(settings, "NEXTCARE_RECOVERY_MAX_ATTEMPTS", RECOVERY_MAX_ATTEMPTS)
        ):
            if not check_password(code, challenge.secret_hash):
                challenge.attempt_count += 1
                if challenge.attempt_count >= getattr(settings, "NEXTCARE_RECOVERY_MAX_ATTEMPTS", RECOVERY_MAX_ATTEMPTS):
                    challenge.invalidated_at = now
                challenge.save(update_fields=["attempt_count", "invalidated_at"])
                _record_audit(request, actor_user=challenge.user, action="auth.password_recovery_verify_failed", resource_type="PasswordRecovery", resource_id=challenge.id, outcome=AuditOutcome.FAILURE)
            else:
                proof = secrets.token_urlsafe(32)
                challenge.verified_at = now
                challenge.reset_proof_hash = make_password(proof)
                challenge.save(update_fields=["verified_at", "reset_proof_hash"])
                _record_audit(request, actor_user=challenge.user, action="auth.password_recovery_verified", resource_type="PasswordRecovery", resource_id=challenge.id)
    if proof is None:
        raise PasswordRecoveryError("invalid challenge")
    return proof


def confirm_password_recovery(request, *, challenge_id, reset_proof: str, new_password: str) -> None:
    now = timezone.now()
    with transaction.atomic():
        challenge = PasswordRecoveryChallenge.objects.select_for_update().select_related("user").filter(id=challenge_id).first()
        if (
            challenge is None
            or challenge.verified_at is None
            or challenge.consumed_at is not None
            or challenge.invalidated_at is not None
            or challenge.expires_at <= now
            or not challenge.reset_proof_hash
            or not check_password(reset_proof, challenge.reset_proof_hash)
        ):
            raise PasswordRecoveryError("invalid reset proof")
        validate_password(new_password, challenge.user)
        challenge.user.set_password(new_password)
        challenge.user.password_changed_at = now
        challenge.user.failed_login_count = 0
        challenge.user.last_failed_login_at = None
        challenge.user.locked_until = None
        challenge.user.save(update_fields=["password", "password_changed_at", "failed_login_count", "last_failed_login_at", "locked_until", "updated_at"])
        UserSession.objects.filter(user=challenge.user, revoked_at__isnull=True).update(
            revoked_at=now, revoked_reason="password_reset"
        )
        challenge.consumed_at = now
        challenge.reset_proof_hash = ""
        challenge.save(update_fields=["consumed_at", "reset_proof_hash"])
        _record_audit(request, actor_user=challenge.user, action="auth.password_reset", resource_type="PasswordRecovery", resource_id=challenge.id)
        def notify():
            from .security_controls import contact_digest
            user = challenge.user
            try:
                if user.email and user.email_recovery_digest == contact_digest("email", user.email) and getattr(settings, "NEXTCARE_PASSWORD_RECOVERY_EMAIL_ENABLED", False):
                    send_mail("NextCare password changed", "Your NextCare password was changed. Contact your administrator if this was unexpected.",
                        settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=False)
                elif user.phone and user.phone_recovery_digest == contact_digest("mobile", user.phone):
                    sender = getattr(settings, "NEXTCARE_SECURITY_NOTIFICATION_SENDER", "")
                    if not sender:
                        raise RuntimeError("Security notification delivery is not configured")
                    import_string(sender)(recipient=user.phone, message="Your NextCare password was changed.")
            except Exception:
                _record_audit(None, actor_user=user, action="auth.password_reset_notification_failed", resource_type="PasswordRecovery", resource_id=challenge.id, outcome=AuditOutcome.FAILURE)
        transaction.on_commit(notify)

# Explicit mapping from V4 workspace slugs to the operational permission tuples
# evaluated for department-scoped WebSocket authorization. Unrelated hospital-wide
# permissions (e.g., R-10's FR-ADM catalog reads) NEVER elevate another domain's
# department-restricted streams (RV-A08).
WORKSPACE_REALTIME_PERMISSIONS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "administration": (
        ("FR-ADM", "master_data", PermissionAction.CONFIGURE),
        ("FR-IAM", "roles", PermissionAction.VIEW),
    ),
    "management": (("FR-SYS", "audit", PermissionAction.VIEW),),
    "reception": (
        ("FR-PAT", "patient", PermissionAction.VIEW),
        ("FR-APT", "appointment", PermissionAction.VIEW),
        ("FR-QUE", "queue_token", PermissionAction.VIEW),
    ),
    "doctor": (
        ("FR-OPD", "encounter", PermissionAction.CREATE),
        ("FR-OPD", "encounter", PermissionAction.VIEW),
        ("FR-OPD", "encounter", PermissionAction.UPDATE),
        ("FR-PAT", "patient", PermissionAction.VIEW),
    ),
    "emergency": (
        ("FR-ER", "visit", PermissionAction.VIEW),
        ("FR-OPD", "encounter", PermissionAction.CREATE),
        ("FR-PAT", "patient", PermissionAction.VIEW),
    ),
    "laboratory": (
        ("FR-LAB", "lab_result", PermissionAction.CREATE),
        ("FR-LAB", "lab_result", PermissionAction.RELEASE),
    ),
    "pharmacy": (("FR-PHM", "dispensation", PermissionAction.DISPENSE),),
    "billing": (
        ("FR-BIL", "invoice", PermissionAction.CREATE),
        ("FR-PAY", "payment", PermissionAction.CREATE),
    ),
    "finance": (("FR-ADM", "tariff_resolve", PermissionAction.VIEW),),
    "hrms": (("FR-HR", "staff", PermissionAction.VIEW),),
    "ipd": (
        ("FR-BED", "bed", PermissionAction.VIEW),
        ("FR-IPD", "admission", PermissionAction.VIEW),
    ),
    "medical-records": (
        ("FR-MRD", "record_index", PermissionAction.VIEW),
        ("FR-MRD", "record_request", PermissionAction.VIEW),
    ),
    "patient": (("FR-POR", "own_records", PermissionAction.VIEW),),
}

MAX_FAILED_LOGINS = getattr(settings, "NEXTCARE_MAX_FAILED_LOGINS", 5)
LOCKOUT_MINUTES = getattr(settings, "NEXTCARE_LOGIN_LOCKOUT_MINUTES", 15)


def _client_ip(request) -> str | None:
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def _record_audit(
    request,
    *,
    actor_user=None,
    actor_role_code: str = "",
    action: str,
    resource_type: str,
    resource_id=None,
    patient_id=None,
    outcome: str = AuditOutcome.SUCCESS,
    reason: str = "",
):
    from apps.common.audit import audit_scope
    hospital_id, department_id = audit_scope(request, actor_user)
    request_id = getattr(request, "request_id", None) if request is not None else None
    AuditEvent.objects.create(
        hospital_id=hospital_id, department_id=department_id,
        actor_user=actor_user,
        actor_role_code=actor_role_code,
        action=action,
        module_code="FR-IAM",
        resource_type=resource_type,
        resource_id=resource_id,
        patient_id=patient_id,
        outcome=outcome,
        reason=reason,
        ip_address=_client_ip(request) if request is not None else None,
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:500] if request else ""),
        request_id=request_id,
    )


class BreakGlassError(Exception):
    pass


class PatientEnrollmentError(Exception):
    pass


def deliver_patient_enrollment_sms(*, identifier: str, hospital=None):
    """Create and submit enrollment OTP through the approved IAM SMS sender."""
    sender_path = getattr(settings, "NEXTCARE_PASSWORD_RECOVERY_SMS_SENDER", "").strip()
    if not sender_path:
        raise PatientEnrollmentError("SMS delivery is not configured")
    challenge_id, code = create_patient_enrollment_challenge(identifier=identifier, hospital=hospital)
    challenge = PatientEnrollmentChallenge.objects.get(id=challenge_id)
    sender = import_string(sender_path)
    try:
        result = sender(recipient=challenge.enrollment_identifier, code=code, expires_in_seconds=300)
        reference = result.get("id", "") if isinstance(result, dict) else ""
    except Exception as exc:
        PatientEnrollmentChallenge.objects.filter(id=challenge_id).update(delivery_status="failed", invalidated_at=timezone.now())
        raise PatientEnrollmentError("SMS delivery failed") from exc
    PatientEnrollmentChallenge.objects.filter(id=challenge_id).update(delivery_status="submitted", provider_reference=reference)
    return challenge_id


def create_patient_enrollment_challenge(*, identifier: str, hospital=None):
    """Create a hashed, purpose-bound enrollment OTP; delivery is ENR-03."""
    normalized = "".join(ch for ch in str(identifier) if ch.isdigit())
    if len(normalized) != 10:
        raise PatientEnrollmentError("invalid enrollment identifier")
    now = timezone.now()
    code = f"{secrets.randbelow(1_000_000):06d}"
    with transaction.atomic():
        active = PatientEnrollmentChallenge.objects.select_for_update().filter(
            enrollment_identifier=normalized,
            purpose=PatientEnrollmentPurpose.ACCOUNT_ENROLLMENT,
            consumed_at__isnull=True,
            invalidated_at__isnull=True,
        ).first()
        if active and active.expires_at > now:
            raise PatientEnrollmentError("active enrollment challenge exists")
        if active:
            active.invalidated_at = now
            active.save(update_fields=["invalidated_at"])
        challenge = PatientEnrollmentChallenge.objects.create(
            enrollment_identifier=normalized,
            purpose=PatientEnrollmentPurpose.ACCOUNT_ENROLLMENT,
            otp_hash=make_password(code),
            hospital=hospital,
            expires_at=now + timedelta(minutes=5),
        )
    return challenge.id, code


def verify_patient_enrollment_challenge(*, challenge_id, identifier: str, otp: str, hospital=None):
    normalized = "".join(ch for ch in str(identifier) if ch.isdigit())
    now = timezone.now()
    with transaction.atomic():
        challenge = PatientEnrollmentChallenge.objects.select_for_update().filter(id=challenge_id).first()
        if not challenge or challenge.delivery_status != "submitted" or challenge.enrollment_identifier != normalized or challenge.purpose != PatientEnrollmentPurpose.ACCOUNT_ENROLLMENT or challenge.hospital_id != getattr(hospital, "id", None) or challenge.consumed_at or challenge.invalidated_at or challenge.expires_at <= now or challenge.verified_at or challenge.attempt_count >= challenge.max_attempts:
            raise PatientEnrollmentError("invalid enrollment challenge")
        if not check_password(str(otp), challenge.otp_hash):
            challenge.attempt_count += 1
            if challenge.attempt_count >= challenge.max_attempts:
                challenge.invalidated_at = now
            challenge.save(update_fields=["attempt_count", "invalidated_at"])
            raise PatientEnrollmentError("invalid enrollment challenge")
        challenge.verified_at = now
        challenge.save(update_fields=["verified_at"])
    return challenge.id


def consume_patient_enrollment_challenge(*, challenge_id, identifier: str, hospital=None):
    normalized = "".join(ch for ch in str(identifier) if ch.isdigit())
    with transaction.atomic():
        challenge = PatientEnrollmentChallenge.objects.select_for_update().filter(id=challenge_id).first()
        if not challenge or challenge.enrollment_identifier != normalized or challenge.purpose != PatientEnrollmentPurpose.ACCOUNT_ENROLLMENT or challenge.hospital_id != getattr(hospital, "id", None) or not challenge.verified_at or challenge.consumed_at or challenge.invalidated_at or challenge.expires_at <= timezone.now():
            raise PatientEnrollmentError("invalid enrollment challenge")
        challenge.consumed_at = timezone.now()
        challenge.save(update_fields=["consumed_at"])
    return challenge.id


def require_verified_patient_enrollment(user: User, *, hospital=None) -> PatientEnrollmentChallenge:
    """Resolve durable completed enrollment evidence, distinct from OTP expiry."""
    if not user or not user.is_active or user.account_state != AccountState.ACTIVE or user.identity_type != IdentityType.PATIENT:
        raise PatientEnrollmentError("patient enrollment is not active")
    challenge = PatientEnrollmentChallenge.objects.filter(
        enrolled_user=user, purpose=PatientEnrollmentPurpose.ACCOUNT_ENROLLMENT,
        delivery_status="submitted", verified_at__isnull=False,
        invalidated_at__isnull=True, revoked_at__isnull=True,
    ).order_by("-verified_at").first()
    if challenge is None or (hospital is not None and challenge.hospital_id != hospital.id):
        raise PatientEnrollmentError("verified patient enrollment is required")
    return challenge


def create_unlinked_patient_portal_account(*, challenge_id, identifier: str, otp: str, first_name: str, last_name: str = "", password: str, hospital=None, request=None):
    """Create a restricted IAM patient identity without a clinical Patient record."""
    if not first_name.strip():
        raise PatientEnrollmentError("invalid registration details")
    validate_password(password)
    normalized = "".join(ch for ch in str(identifier) if ch.isdigit())
    with transaction.atomic():
        verify_patient_enrollment_challenge(challenge_id=challenge_id, identifier=normalized, otp=otp, hospital=hospital)
        challenge = PatientEnrollmentChallenge.objects.select_for_update().get(id=challenge_id)
        if User.objects.filter(phone=normalized).exists() or User.objects.filter(username=normalized).exists():
            raise PatientEnrollmentError("account cannot be created")
        user = User.objects.create_user(
            username=normalized,
            first_name=first_name.strip(),
            last_name=last_name.strip(),
            phone=normalized,
            identity_type=IdentityType.PATIENT,
            account_state=AccountState.ACTIVE,
            is_active=True,
            password=password,
        )
        challenge.enrolled_user = user
        challenge.save(update_fields=["enrolled_user"])
        consume_patient_enrollment_challenge(challenge_id=challenge.id, identifier=normalized, hospital=hospital)
        _record_audit(request, actor_user=user, action="auth.patient_enrollment_account_created", resource_type="PatientPortalAccount", resource_id=user.id)
    return user


class BreakGlassEligibilityRequired(BreakGlassError):
    pass


class BreakGlassDisabled(BreakGlassError):
    pass


BREAK_GLASS_CATEGORIES = frozenset(
    {
        "demographics", "encounters", "allergies", "medications",
        "diagnoses", "observations", "results", "documents",
    }
)


def break_glass_enabled() -> bool:
    return bool(getattr(settings, "NEXTCARE_ENABLE_BREAK_GLASS", False))


def break_glass_governance_approved(policy_id):
    from .break_glass_governance import BreakGlassGovernanceApproval
    return BreakGlassGovernanceApproval.objects.filter(policy_id=policy_id, revoked_at__isnull=True).exists()


def hospital_break_glass_governance_approved(hospital_id):
    if not hospital_id:
        return False
    from .break_glass_governance import BreakGlassGovernanceApproval
    return BreakGlassGovernanceApproval.objects.filter(
        policy__hospital_id=hospital_id, policy__status="published",
        policy__enabled=True, revoked_at__isnull=True,
    ).exists()


def _break_glass_session(request, user: User) -> UserSession:
    session = getattr(request, "auth", None)
    if (
        not isinstance(session, UserSession)
        or session.user_id != user.id
        or session.revoked_at is not None
        or session.expires_at <= timezone.now()
    ):
        raise BreakGlassError("A valid tracked session is required.")
    return session


@transaction.atomic
def activate_break_glass(request, *, patient_id, reason_code: str, reason_text: str, encounter_id=None, step_up_password: str):
    """Create a patient-, session-, role- and policy-bound read-only grant."""
    from apps.patients.models import Patient

    user = request.user
    if not break_glass_enabled():
        raise BreakGlassDisabled("Emergency access is disabled by deployment configuration.")
    if not user.is_active or user.account_state != AccountState.ACTIVE:
        raise BreakGlassError("An active account is required.")
    session = _break_glass_session(request, user)
    now = timezone.now()
    # Serialize requests per clinician so concurrent clicks cannot create two grants.
    User.objects.select_for_update().get(id=user.id)
    grant = (
        active_grants_for_user(user)
        .filter(id=session.active_grant_id, user_role__role__code="R-03", workspace__slug="doctor")
        .select_related("user_role__role", "user_role__department__hospital", "workspace")
        .first()
    )
    if not grant:
        raise BreakGlassError("An active Doctor workspace grant is required.")
    hospital_id = grant.user_role.department.hospital_id if grant.user_role.department_id else None
    if (
        hospital_id is None
        or not grant.user_role.department.is_active
        or not grant.user_role.department.is_clinical
    ):
        raise BreakGlassError("A valid clinical department scope is required.")
    if not has_scoped_permission(user, grant, module_code="FR-IAM", resource_code="break_glass",
                                 action=PermissionAction.ADMINISTER, department_id=grant.user_role.department_id):
        raise BreakGlassError("Emergency issuance permission is required.")
    eligibility = BreakGlassEligibility.objects.select_for_update().filter(
        user_role=grant.user_role, revoked_at__isnull=True
    ).first()
    if eligibility is None:
        raise BreakGlassEligibilityRequired("Individual emergency-access eligibility is required.")
    policy = (
        BreakGlassPolicy.objects.select_for_update()
        .filter(hospital_id=hospital_id, status="published", enabled=True)
        .first()
    )
    if policy is None or not break_glass_governance_approved(policy.id) or "R-03" not in policy.eligible_role_codes:
        raise BreakGlassError("No published emergency-access policy authorizes this role.")
    categories = list(dict.fromkeys(policy.allowed_record_categories or []))
    actions = list(dict.fromkeys(policy.allowed_actions or []))
    if (
        policy.cross_hospital_enabled
        or policy.reauthentication_mode != "password"
        or not 1 <= policy.duration_minutes <= 60
        or not 1 <= policy.review_deadline_hours <= 24
        or not categories
        or not set(categories).issubset(BREAK_GLASS_CATEGORIES)
        or actions != ["read"]
        or bool(policy.notification_recipient_groups)
        or policy.escalation_after_hours is not None
    ):
        raise BreakGlassError(
            "The policy requests an unsupported or unconfigured emergency-access capability."
        )
    allowed_reasons = {
        "life_threatening_emergency", "unconscious_patient",
        "critical_deterioration", "emergency_consultation",
    }
    if reason_code not in allowed_reasons or not reason_text.strip():
        raise BreakGlassError("Emergency reason and justification are required.")
    if not user.check_password(step_up_password):
        _record_audit(request, actor_user=user, actor_role_code=grant.user_role.role.code, action="break_glass.activation_denied", resource_type="BreakGlassEvent", outcome=AuditOutcome.DENIED, reason="step_up_failed")
        raise BreakGlassError("Step-up verification failed.")
    patient = Patient.objects.select_related("hospital").filter(id=patient_id).first()
    if patient is None or patient.hospital_id != hospital_id:
        _record_audit(request, actor_user=user, actor_role_code=grant.user_role.role.code, action="break_glass.activation_denied", resource_type="Patient", resource_id=patient_id, outcome=AuditOutcome.DENIED, reason="cross_hospital_or_missing_patient")
        raise BreakGlassError("Emergency access is limited to a patient in your hospital.")
    from apps.emergency.models import ACTIVE_ER_VISIT_STATUSES, EmergencyVisit
    visits = EmergencyVisit.objects.filter(hospital_id=hospital_id, patient_id=patient.id,
        encounter__patient_id=patient.id, status__in=ACTIVE_ER_VISIT_STATUSES, is_temporary_identity=False)
    if patient.identity_status != "verified":
        raise BreakGlassError("A verified patient identity is required.")
    if encounter_id:
        visits = visits.filter(encounter_id=encounter_id)
    visit = visits.first()
    if not visit:
        raise BreakGlassError("An active patient-specific emergency encounter is required.")
    encounter_id = visit.encounter_id
    active = BreakGlassEvent.objects.select_for_update().filter(
        user=user, patient_id=patient.id, revoked_at__isnull=True,
        ended_at__isnull=True, expires_at__gt=now,
    ).first()
    if active:
        raise BreakGlassError("An active emergency grant already exists for this patient.")
    event = BreakGlassEvent.objects.create(
        user=user, user_role=grant.user_role, user_session=session,
        workspace_grant=grant, policy=policy, policy_version=policy.version,
        request_audit_id=getattr(request, "break_glass_request_audit_id", None),
        allowed_record_categories=categories, allowed_actions=actions,
        policy_duration_minutes=policy.duration_minutes,
        reauthentication_mode=policy.reauthentication_mode,
        review_deadline_at=now + timedelta(hours=policy.review_deadline_hours),
        justification=reason_text.strip(), hospital_id=patient.hospital_id,
        patient_id=patient.id, reason_code=reason_code, reason_text=reason_text.strip(),
        encounter_id=encounter_id, step_up_verified_at=now, started_at=now,
        expires_at=now + timedelta(minutes=policy.duration_minutes),
    )
    audit = record_audit_event(
        request=request, actor_user=user, actor_role_code="R-03",
        action="break_glass.activated", module_code="FR-IAM",
        resource_type="BreakGlassEvent", resource_id=event.id,
        patient_id=patient.id, outcome=AuditOutcome.SUCCESS,
        reason=reason_code,
        after_snapshot={"policy_id": str(policy.id), "policy_version": policy.version},
    )
    event.activation_audit_id = audit.id
    event.save(update_fields=["activation_audit_id"])
    return event


def active_break_glass_for_request(
    request, *, patient_id, hospital_id, record_categories, action="read"
) -> BreakGlassEvent | None:
    """Authorize an explicit read category against the immutable grant snapshot."""
    if not break_glass_enabled() or not request or request.method != "GET":
        return None
    session = getattr(request, "auth", None)
    user = getattr(request, "user", None)
    if (
        not isinstance(session, UserSession)
        or not user
        or not user.is_authenticated
        or not user.is_active
        or user.account_state != AccountState.ACTIVE
        or session.user_id != user.id
        or session.revoked_at is not None
        or session.expires_at <= timezone.now()
    ):
        return None
    now = timezone.now()
    grant = active_grants_for_user(user).filter(
        id=session.active_grant_id, workspace__slug="doctor", user_role__role__code="R-03"
    ).select_related("user_role__department").first()
    if (
        not grant
        or not grant.user_role.department_id
        or not grant.user_role.department.is_active
        or not grant.user_role.department.is_clinical
    ):
        return None
    if str(grant.user_role.department.hospital_id) != str(hospital_id):
        return None
    if not has_scoped_permission(user, grant, module_code="FR-IAM", resource_code="break_glass",
                                 action=PermissionAction.ADMINISTER, department_id=grant.user_role.department_id):
        return None
    if not BreakGlassEligibility.objects.filter(user_role=grant.user_role, revoked_at__isnull=True).exists():
        return None
    requested_categories = {record_categories} if isinstance(record_categories, str) else set(record_categories or [])
    if not requested_categories or not requested_categories.issubset(BREAK_GLASS_CATEGORIES):
        return None
    expired_event = BreakGlassEvent.objects.filter(
        user=user, user_session=session, patient_id=patient_id,
        hospital_id=hospital_id, ended_at__isnull=True, revoked_at__isnull=True,
        expires_at__lte=now, expiry_audit_id__isnull=True,
    ).first()
    if expired_event is not None:
        record_break_glass_expiry(expired_event_id=expired_event.id, request=request)
    event = (
        BreakGlassEvent.objects.filter(
            user=user, user_role=grant.user_role, user_session=session,
            workspace_grant=grant, patient_id=patient_id, hospital_id=hospital_id,
            ended_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now,
        )
        .filter(Q(user_role__valid_until__isnull=True) | Q(user_role__valid_until__gt=now))
        .first()
    )
    if not event:
        return None
    from apps.emergency.models import ACTIVE_ER_VISIT_STATUSES, EmergencyVisit
    if not event.encounter_id or not EmergencyVisit.objects.filter(
        encounter_id=event.encounter_id, patient_id=patient_id, hospital_id=hospital_id,
        patient__identity_status="verified", is_temporary_identity=False,
        status__in=ACTIVE_ER_VISIT_STATUSES
    ).exists():
        return None
    if (
        not event.step_up_verified_at
        or event.policy_id is None
        or not break_glass_governance_approved(event.policy_id)
        or event.policy_version is None
        or event.workspace_grant_id != grant.id
        or event.reauthentication_mode != "password"
        or action not in event.allowed_actions
        or not requested_categories.issubset(set(event.allowed_record_categories or []))
    ):
        record_audit_event(
            request=request, actor_user=user, actor_role_code="R-03",
            action="break_glass.clinical_record_access_denied", module_code="FR-IAM",
            resource_type="BreakGlassEvent", resource_id=event.id,
            patient_id=event.patient_id, outcome=AuditOutcome.DENIED,
            reason=f"{action}:{','.join(sorted(requested_categories))}",
        )
        return None
    record_audit_event(
        request=request, actor_user=user, actor_role_code="R-03",
        action="break_glass.clinical_record_accessed", module_code="FR-IAM",
        resource_type="BreakGlassEvent", resource_id=event.id,
        patient_id=event.patient_id, outcome=AuditOutcome.SUCCESS,
        reason=f"{action}:{','.join(sorted(requested_categories))}",
    )
    return event


@transaction.atomic
def record_break_glass_expiry(*, expired_event_id, request=None) -> None:
    event = (
        BreakGlassEvent.objects.select_for_update()
        .filter(id=expired_event_id, expires_at__lte=timezone.now(), expiry_audit_id__isnull=True)
        .first()
    )
    if event is None:
        return
    audit = record_audit_event(
        request=request, actor_user=getattr(request, "user", None) if request else None,
        action="break_glass.expired", module_code="FR-IAM",
        resource_type="BreakGlassEvent", resource_id=event.id,
        patient_id=event.patient_id, outcome=AuditOutcome.SUCCESS,
        reason="grant_expired",
    )
    event.expiry_audit_id = audit.id
    event.save(update_fields=["expiry_audit_id"])


@transaction.atomic
def end_break_glass(request, *, event: BreakGlassEvent, reason: str, revoked: bool = False) -> BreakGlassEvent:
    now = timezone.now()
    locked = BreakGlassEvent.objects.select_for_update().get(id=event.id)
    if locked.ended_at is None:
        locked.ended_at = now
        locked.ended_reason = "revoked" if revoked else "ended"
        if revoked:
            locked.revoked_at = now
            locked.revoked_by = request.user
            locked.revocation_reason = reason
        locked.save(update_fields=["ended_at", "ended_reason", "revoked_at", "revoked_by", "revocation_reason"])
        audit = record_audit_event(
            request=request, actor_user=request.user,
            action="break_glass.revoked" if revoked else "break_glass.ended",
            module_code="FR-IAM", resource_type="BreakGlassEvent",
            resource_id=locked.id, patient_id=locked.patient_id,
            outcome=AuditOutcome.SUCCESS, reason=reason,
        )
        if revoked:
            locked.revocation_audit_id = audit.id
            locked.save(update_fields=["revocation_audit_id"])
        else:
            locked.end_audit_id = audit.id
            locked.save(update_fields=["end_audit_id"])
    return locked


def active_grants_for_user(user: User):
    now = timezone.now()
    return (
        WorkspaceGrant.objects.select_related(
            "workspace", "user_role__role", "user_role__department"
        )
        .filter(
            user_role__user=user,
            user_role__is_active=True,
            user_role__role__is_active=True,
            user_role__valid_from__lte=now,
            revoked_at__isnull=True,
            valid_from__lte=now,
            workspace__is_enabled=True,
        )
        .filter(Q(user_role__valid_until__isnull=True) | Q(user_role__valid_until__gt=now))
        .filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now))
    )


def has_scoped_permission(
    user: User,
    grant: WorkspaceGrant | None,
    *,
    module_code: str,
    resource_code: str,
    action: str,
    department_id=None,
) -> bool:
    """Enforce custom IAM RBAC and prevent nullable departments from becoming hospital-wide."""
    if not user or not user.is_active or user.account_state != AccountState.ACTIVE:
        return False
    if grant is None or grant.revoked_at is not None:
        return False

    from .role_policy import grant_bindings
    bindings = grant_bindings(grant, module_code=module_code, resource_code=resource_code, action=action)
    for binding in bindings:
        if binding.scope_type == ScopeType.HOSPITAL:
            return True
        if binding.scope_type == ScopeType.DEPARTMENT:
            assigned_dept_id = grant.user_role.department_id
            # A department grant only authorizes a concrete matching department.
            # A null requested department means hospital scope and needs an
            # explicit hospital-scoped RolePermission binding.
            if (
                assigned_dept_id is not None
                and department_id is not None
                and str(assigned_dept_id) == str(department_id)
            ):
                return True
        if binding.scope_type == ScopeType.SELF and user.identity_type == IdentityType.PATIENT:
            return True
    return False


def is_workspace_department_authorized(
    user: User,
    grant: WorkspaceGrant | None,
    *,
    workspace_slug: str,
    department_id: str | None = None,
) -> bool:
    """Enforce centralized least-privilege workspace & department scope for WebSockets.

    - Rejects unauthenticated/inactive users or grants outside `workspace_slug`.
    - When `department_id` is omitted, an active grant on `workspace_slug` suffices.
    - When `department_id` is supplied, grants assigned directly to that department
      are permitted; otherwise ONLY roles holding `ScopeType.HOSPITAL` on a
      mapped operational permission belonging to `workspace_slug` are elevated.
    """
    if not user or not user.is_authenticated or not user.is_active:
        return False
    if user.account_state != AccountState.ACTIVE or grant is None:
        return False
    if grant.workspace.slug != workspace_slug:
        return False

    if department_id is None:
        return True

    try:
        normalized_dept = str(uuid.UUID(str(department_id)))
    except (TypeError, ValueError):
        return False

    assigned_dept = grant.user_role.department_id
    if assigned_dept is not None and str(assigned_dept) == normalized_dept:
        return True

    # Hospital-wide permission never authorizes a different hospital's channel.
    from apps.administration.models import Department, HospitalProfile

    if assigned_dept is None:
        hospitals = list(HospitalProfile.objects.filter(is_active=True).values_list("pk", flat=True)[:2])
        if len(hospitals) != 1:
            return False
        site = hospitals[0]
    else:
        site = grant.user_role.department.hospital_id
    if not Department.objects.filter(pk=normalized_dept, hospital_id=site, is_active=True).exists():
        return False

    domain_perms = WORKSPACE_REALTIME_PERMISSIONS.get(workspace_slug)
    if not domain_perms:
        return False

    return any(
        RolePermission.objects.filter(
            role=grant.user_role.role,
            permission__module_code=mod,
            permission__resource_code=res,
            permission__action=act,
            scope_type=ScopeType.HOSPITAL,
        ).exists()
        for mod, res, act in domain_perms
    )


class LoginError(Exception):
    def __init__(self, code: str, message: str, status_code: int):
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def authenticate_portal_login(
    request, *, username: str, password: str, workspace_slug: str
) -> tuple[User, WorkspaceGrant, UserSession]:
    """Centralized authentication validating user state, lockout, audience, and grant."""
    from .security_controls import source_allowed
    if not source_allowed(request, "login", getattr(settings, "NEXTCARE_LOGIN_SOURCE_LIMIT", 60)):
        _record_audit(request, action="auth.login_failed", resource_type="User", outcome=AuditOutcome.DENIED, reason="source_rate_limited")
        raise LoginError("INVALID_CREDENTIALS", "Invalid credentials.", 401)
    now = timezone.now()
    normalized_username = username.strip()

    workspace = Workspace.objects.filter(slug=workspace_slug, is_enabled=True).first()
    if workspace is None or not workspace.requires_grant:
        raise LoginError(
            "INVALID_WORKSPACE",
            "Requested workspace does not accept authenticated sign-in.",
            400,
        )

    user = User.objects.filter(username=normalized_username).first()
    if user is None:
        _record_audit(
            request,
            action="auth.login_failed",
            resource_type="Workspace",
            resource_id=workspace.id,
            outcome=AuditOutcome.FAILURE,
            reason="unknown_username",
        )
        raise LoginError("INVALID_CREDENTIALS", "Invalid credentials.", 401)

    if user.locked_until and user.locked_until > now:
        _record_audit(
            request,
            actor_user=user,
            action="auth.login_failed",
            resource_type="User",
            resource_id=user.id,
            outcome=AuditOutcome.DENIED,
            reason="account_locked",
        )
        raise LoginError("INVALID_CREDENTIALS", "Invalid credentials.", 401)

    if not user.check_password(password):
        with transaction.atomic():
            locked_user = User.objects.select_for_update().get(id=user.id)
            if locked_user.locked_until and locked_user.locked_until > now:
                raise LoginError("INVALID_CREDENTIALS", "Invalid credentials.", 401)
            if (not locked_user.last_failed_login_at or
                locked_user.last_failed_login_at <= now - timedelta(minutes=LOCKOUT_MINUTES)):
                locked_user.failed_login_count = 0
            locked_user.failed_login_count += 1
            locked_user.last_failed_login_at = now
            if locked_user.failed_login_count >= MAX_FAILED_LOGINS:
                locked_user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            else:
                locked_user.locked_until = None
            locked_user.save(update_fields=["failed_login_count", "last_failed_login_at", "locked_until", "updated_at"])
            user = locked_user
        _record_audit(
            request,
            actor_user=user,
            action="auth.login_failed",
            resource_type="User",
            resource_id=user.id,
            outcome=AuditOutcome.FAILURE,
            reason="invalid_password",
        )
        raise LoginError("INVALID_CREDENTIALS", "Invalid credentials.", 401)

    if not user.is_active or user.account_state != AccountState.ACTIVE:
        _record_audit(
            request,
            actor_user=user,
            action="auth.login_failed",
            resource_type="User",
            resource_id=user.id,
            outcome=AuditOutcome.DENIED,
            reason=f"account_state:{user.account_state}",
        )
        raise LoginError("INVALID_CREDENTIALS", "Invalid credentials.", 401)

    # Separate patient identities from staff portals and vice versa.
    if user.identity_type == IdentityType.PATIENT and workspace.audience != PortalAudience.PATIENT:
        _record_audit(
            request,
            actor_user=user,
            action="auth.portal_login_denied",
            resource_type="Workspace",
            resource_id=workspace.id,
            outcome=AuditOutcome.DENIED,
            reason="patient_attempted_staff_portal",
        )
        raise LoginError(
            "WORKSPACE_ACCESS_DENIED",
            "You are not authorized for the requested workspace.",
            403,
        )

    if user.identity_type == IdentityType.STAFF and workspace.audience == PortalAudience.PATIENT:
        _record_audit(
            request,
            actor_user=user,
            action="auth.portal_login_denied",
            resource_type="Workspace",
            resource_id=workspace.id,
            outcome=AuditOutcome.DENIED,
            reason="staff_attempted_patient_portal",
        )
        raise LoginError(
            "WORKSPACE_ACCESS_DENIED",
            "You are not authorized for the requested workspace.",
            403,
        )

    matching_grant = (
        active_grants_for_user(user).filter(workspace__slug=workspace_slug).first()
    )
    if matching_grant is None:
        _record_audit(
            request,
            actor_user=user,
            action="auth.portal_login_denied",
            resource_type="Workspace",
            resource_id=workspace.id,
            outcome=AuditOutcome.DENIED,
            reason=f"no_active_grant:{workspace_slug}",
        )
        raise LoginError(
            "WORKSPACE_ACCESS_DENIED",
            "You are not authorized for the requested workspace.",
            403,
        )

    from .mfa import begin_login, needs_factor
    if needs_factor(user, matching_grant):
        begin_login(request, user, matching_grant)
        raise LoginError("MFA_REQUIRED", "Enter your authenticator or recovery code.", 403)
    return issue_authenticated_session(request, user, matching_grant)


def issue_authenticated_session(request, user, matching_grant, auth_strength="password"):
    now = timezone.now()
    workspace = matching_grant.workspace
    workspace_slug = workspace.slug
    user.failed_login_count = 0
    user.last_failed_login_at = None
    user.locked_until = None
    user.last_login_at = now
    user.save(update_fields=["failed_login_count", "last_failed_login_at", "locked_until", "last_login_at", "updated_at"])

    login(request, user)
    request.session.cycle_key()

    raw_session_token = secrets.token_urlsafe(32)
    session_age = (
        getattr(settings, "NEXTCARE_PATIENT_SESSION_MAX_AGE_SECONDS", 43200)
        if user.identity_type == IdentityType.PATIENT
        else getattr(settings, "NEXTCARE_STAFF_SESSION_MAX_AGE_SECONDS", 28800)
    )
    user_session = UserSession.objects.create(
        user=user,
        session_hash=hash_session_token(raw_session_token),
        active_grant=matching_grant,
        auth_strength=auth_strength,
        ip_address=_client_ip(request),
        user_agent=request.META.get("HTTP_USER_AGENT", "")[:500],
        expires_at=now + timedelta(seconds=session_age),
    )

    request.session["nc_session_token"] = raw_session_token
    request.session["active_grant_id"] = str(matching_grant.id)
    request.session["active_workspace_slug"] = workspace_slug
    request.session.set_expiry(session_age)
    get_token(request)

    _record_audit(
        request,
        actor_user=user,
        actor_role_code=matching_grant.user_role.role.code,
        action="auth.login",
        resource_type="Workspace",
        resource_id=workspace.id,
        outcome=AuditOutcome.SUCCESS,
    )
    return user, matching_grant, user_session


def authenticate_unified_login(
    request, *, identifier: str, password: str, audience: str
) -> tuple[User, WorkspaceGrant, UserSession]:
    """Sign in by supported account identifier and select an authorized workspace.

    This intentionally never invents a role: the selected workspace is an existing,
    active grant for the authenticated identity and is then processed by the same
    lockout, session rotation and audit path as portal login.
    """
    from .security_controls import source_allowed
    if not source_allowed(request, "unified_lookup", getattr(settings, "NEXTCARE_LOGIN_SOURCE_LIMIT", 60)):
        _record_audit(request, action="auth.login_failed", resource_type="User", outcome=AuditOutcome.DENIED, reason="source_rate_limited")
        raise LoginError("INVALID_CREDENTIALS", "Invalid credentials.", 401)
    normalized_identifier = identifier.strip()
    candidates = User.objects.filter(
        Q(username__iexact=normalized_identifier)
        | Q(email__iexact=normalized_identifier)
        | Q(phone=normalized_identifier)
        | Q(hr_employee__employee_code__iexact=normalized_identifier)
        | Q(patient_profile__uhid__iexact=normalized_identifier)
    ).distinct()
    # Ambiguous shared identifiers fail closed. Never select an arbitrary account.
    if candidates.count() != 1:
        _record_audit(request, action="auth.login_failed", resource_type="User", outcome=AuditOutcome.FAILURE, reason="unmatched_identifier")
        raise LoginError("INVALID_CREDENTIALS", "Invalid credentials.", 401)
    user = candidates.first()

    grants = active_grants_for_user(user).filter(
        workspace__audience=audience or user.identity_type,
        workspace__is_enabled=True,
        workspace__requires_grant=True,
    ).select_related("workspace").order_by("workspace__portal_index")
    grant = grants.first()
    if grant is None:
        # Do not disclose that an otherwise valid identifier exists without an
        # authorized workspace. Unified login uses non-enumerating failures.
        _record_audit(
            request,
            action="auth.login_failed",
            resource_type="User",
            resource_id=user.id,
            outcome=AuditOutcome.DENIED,
            reason="no_authorized_workspace",
        )
        raise LoginError(
            "INVALID_CREDENTIALS",
            "Invalid credentials.",
            401,
        )
    return authenticate_portal_login(
        request,
        username=user.username,
        password=password,
        workspace_slug=grant.workspace.slug,
    )


def logout_session(request) -> None:
    raw_token = request.session.get("nc_session_token")
    now = timezone.now()
    if raw_token:
        session_hash = hash_session_token(raw_token)
        UserSession.objects.filter(
            user=request.user,
            session_hash=session_hash,
            revoked_at__isnull=True,
        ).update(revoked_at=now, revoked_reason="user_logout")
        channel_layer = get_channel_layer()
        if channel_layer is not None:
            async_to_sync(channel_layer.group_send)(
                f"session_{session_hash[:24]}",
                {"type": "force_disconnect", "code": 4401},
            )

    _record_audit(
        request,
        actor_user=request.user,
        action="auth.logout",
        resource_type="UserSession",
        outcome=AuditOutcome.SUCCESS,
    )
    logout(request)


def select_workspace_grant(request, *, grant_id) -> WorkspaceGrant:
    grant = active_grants_for_user(request.user).filter(id=grant_id).first()
    if grant is None:
        _record_audit(
            request,
            actor_user=request.user,
            action="auth.workspace_switch_denied",
            resource_type="WorkspaceGrant",
            resource_id=grant_id,
            outcome=AuditOutcome.DENIED,
            reason="unauthorized_grant_switch",
        )
        raise PermissionDenied("Workspace grant not found or unauthorized.")

    from .mfa import needs_factor
    if needs_factor(request.user, grant) and getattr(request.auth, "auth_strength", "") != "mfa":
        raise PermissionDenied("Sign in again with multifactor authentication.")
    raw_token = request.session.get("nc_session_token")
    if raw_token:
        UserSession.objects.filter(
            user=request.user,
            session_hash=hash_session_token(raw_token),
            revoked_at__isnull=True,
        ).update(active_grant=grant)

    request.session["active_grant_id"] = str(grant.id)
    request.session["active_workspace_slug"] = grant.workspace.slug

    _record_audit(
        request,
        actor_user=request.user,
        actor_role_code=grant.user_role.role.code,
        action="auth.workspace_switched",
        resource_type="Workspace",
        resource_id=grant.workspace.id,
        outcome=AuditOutcome.SUCCESS,
    )
    return grant


def scoped_iam_users(grant):
    from apps.administration.services import active_hospital_for_grant
    hospital = active_hospital_for_grant(grant)
    return _hospital_users(hospital)


def _hospital_users(hospital):
    from django.db.models import Exists, OuterRef

    from apps.administration.models import HospitalProfile
    matching = UserRole.objects.filter(user_id=OuterRef("pk"), department__hospital=hospital)
    other = UserRole.objects.filter(user_id=OuterRef("pk"), department__isnull=False).exclude(department__hospital=hospital)
    qs = User.objects.annotate(_in_hospital=Exists(matching), _other_hospital=Exists(other))
    if HospitalProfile.objects.filter(is_active=True).count() == 1:
        legacy = UserRole.objects.filter(user_id=OuterRef("pk"), department__isnull=True)
        qs = qs.annotate(_legacy=Exists(legacy)).filter(Q(_in_hospital=True) | Q(_legacy=True))
    else:
        qs = qs.filter(_in_hospital=True)
    return qs.filter(_other_hospital=False)


def assert_assignment_hospital(department, grant):
    from apps.administration.models import HospitalProfile
    from apps.administration.services import active_hospital_for_grant
    hospital = active_hospital_for_grant(grant)
    if department is None:
        if HospitalProfile.objects.filter(is_active=True).count() != 1:
            raise PermissionDenied("A hospital department is required.")
    elif department.hospital_id != hospital.id:
        raise PermissionDenied("Department is outside the active hospital.")


IAM_ADMIN_ROLE_CODES: tuple[str, ...] = ("R-01",)


def _assert_iam_admin_actor(
    actor_user: User | None, *, active_grant: WorkspaceGrant | None = None
) -> str:
    """Enforce least-privilege IAM administer_access authorization before grant/state mutation."""
    if (
        not actor_user
        or not actor_user.is_authenticated
        or not actor_user.is_active
        or actor_user.account_state != AccountState.ACTIVE
    ):
        raise PermissionDenied("Authorized active IAM administrator required.")

    if actor_user.is_superuser:
        if active_grant is not None and active_grant.user_role.user_id == actor_user.id:
            return active_grant.user_role.role.code
        return "R-16"

    if active_grant is not None:
        if (
            active_grant.user_role.user_id == actor_user.id
            and active_grant.workspace.slug == "administration"
            and active_grant.user_role.role.code in IAM_ADMIN_ROLE_CODES
            and has_scoped_permission(
                actor_user,
                active_grant,
                module_code="FR-IAM",
                resource_code="users",
                action=PermissionAction.ADMINISTER_ACCESS,
            )
        ):
            return active_grant.user_role.role.code
        raise PermissionDenied("FR-IAM:users:administer_access permission required.")

    if actor_user.is_staff:
        for staff_grant in active_grants_for_user(actor_user).filter(
            workspace__slug="administration",
            user_role__role__code__in=IAM_ADMIN_ROLE_CODES,
        ):
            if has_scoped_permission(
                actor_user,
                staff_grant,
                module_code="FR-IAM",
                resource_code="users",
                action=PermissionAction.ADMINISTER_ACCESS,
            ):
                return staff_grant.user_role.role.code

    raise PermissionDenied("FR-IAM:users:administer_access permission required.")


def _emit_iam_grant_changed(
    *,
    affected_user: User,
    event_key: str,
    resource_type: str,
    resource_id: uuid.UUID,
    message: str,
    actor_user: User,
    request=None,
) -> None:
    """Dispatch strictly zero-secret user-scoped `iam.grant_changed` notification."""
    from apps.notifications.services import try_notify_users

    try_notify_users(
        recipient_users=[affected_user],
        event_type="iam.grant_changed",
        event_key=event_key,
        title="Workspace access updated",
        message=message,
        resource_type=resource_type,
        resource_id=resource_id,
        module_code="FR-IAM",
        workspace_slug="",
        correlation_id=(getattr(request, "request_id", None) if request is not None else None),
        created_by=actor_user,
    )


def _revoke_grant_sessions(grant: WorkspaceGrant, *, reason: str) -> None:
    now = timezone.now()
    session_hashes = tuple(
        UserSession.objects.filter(active_grant=grant, revoked_at__isnull=True).values_list(
            "session_hash", flat=True
        )
    )
    if not session_hashes:
        return
    UserSession.objects.filter(active_grant=grant, revoked_at__isnull=True).update(
        revoked_at=now, revoked_reason=reason
    )
    _schedule_session_disconnect(session_hashes)


def _revoke_user_sessions(user: User, *, reason: str) -> None:
    """Atomically revoke all tracked sessions and disconnect sockets after commit."""
    now = timezone.now()
    session_hashes = tuple(
        UserSession.objects.filter(user=user, revoked_at__isnull=True).values_list(
            "session_hash", flat=True
        )
    )
    if not session_hashes:
        return

    UserSession.objects.filter(
        user=user, revoked_at__isnull=True
    ).update(revoked_at=now, revoked_reason=reason)

    _schedule_session_disconnect(session_hashes)


def _schedule_session_disconnect(session_hashes: tuple[str, ...]) -> None:
    def disconnect_sessions():
        try:
            channel_layer = get_channel_layer()
            if channel_layer is None:
                return
            for session_hash in session_hashes:
                async_to_sync(channel_layer.group_send)(
                    f"session_{session_hash[:24]}",
                    {"type": "force_disconnect", "code": 4403},
                )
        except Exception:
            # Persistent revocation is authoritative if realtime disconnect fails.
            pass

    transaction.on_commit(disconnect_sessions)


def admin_save_user_role(
    *,
    actor_user: User | None,
    user_role: UserRole,
    active_grant: WorkspaceGrant | None = None,
    request=None,
) -> UserRole:
    """Create a user-role assignment with an immutable IAM audit event."""
    actor_role_code = _assert_iam_admin_actor(actor_user, active_grant=active_grant)
    assert_assignment_hospital(user_role.department, active_grant)
    assert actor_user is not None
    with transaction.atomic():
        user_role.assigned_by = actor_user
        user_role.save()
        _record_audit(
            request,
            actor_user=actor_user,
            actor_role_code=actor_role_code,
            action="iam.user_role_assigned",
            resource_type="UserRole",
            resource_id=user_role.id,
            outcome=AuditOutcome.SUCCESS,
            reason=f"role:{user_role.role.code}",
        )
    return user_role


def admin_revoke_user_role(
    *,
    actor_user: User | None,
    user_role: UserRole,
    active_grant: WorkspaceGrant | None = None,
    request=None,
) -> UserRole:
    """Deactivate an assignment, revoke its workspace grants, and audit atomically."""
    actor_role_code = _assert_iam_admin_actor(actor_user, active_grant=active_grant)
    assert actor_user is not None
    with transaction.atomic():
        locked_role = UserRole.objects.select_for_update().select_related("role").get(
            id=user_role.id
        )
        if not locked_role.is_active:
            return locked_role
        grants = list(
            WorkspaceGrant.objects.select_for_update()
            .filter(user_role=locked_role, revoked_at__isnull=True)
            .select_related("workspace", "user_role__role", "user_role__user")
        )
        for grant in grants:
            admin_save_workspace_grant(
                actor_user=actor_user,
                grant=grant,
                change=True,
                revoke=True,
                active_grant=active_grant,
                request=request,
            )
        locked_role.is_active = False
        locked_role.save(update_fields=["is_active"])
        _record_audit(
            request,
            actor_user=actor_user,
            actor_role_code=actor_role_code,
            action="iam.user_role_revoked",
            resource_type="UserRole",
            resource_id=locked_role.id,
            outcome=AuditOutcome.SUCCESS,
            reason=f"role:{locked_role.role.code}",
        )
    return locked_role


def admin_revoke_user_session(
    *,
    actor_user: User | None,
    user: User,
    user_session: UserSession,
    active_grant: WorkspaceGrant | None = None,
    request=None,
) -> UserSession:
    """Revoke one tracked session without returning or recording its token hash."""
    actor_role_code = _assert_iam_admin_actor(actor_user, active_grant=active_grant)
    assert actor_user is not None
    with transaction.atomic():
        session = UserSession.objects.select_for_update().get(id=user_session.id, user=user)
        if session.revoked_at is not None:
            return session
        session.revoked_at = timezone.now()
        session.revoked_reason = "administrator_revocation"
        session.save(update_fields=["revoked_at", "revoked_reason"])
        _record_audit(
            request,
            actor_user=actor_user,
            actor_role_code=actor_role_code,
            action="iam.session_revoked",
            resource_type="UserSession",
            resource_id=session.id,
            outcome=AuditOutcome.SUCCESS,
            reason="administrator_revocation",
        )
        if session.session_hash:
            _schedule_session_disconnect((session.session_hash,))
    return session


def admin_save_workspace_grant(
    *,
    actor_user: User | None,
    grant: WorkspaceGrant,
    change: bool = True,
    revoke: bool = False,
    active_grant: WorkspaceGrant | None = None,
    request=None,
    version_key: str | None = None,
) -> WorkspaceGrant:
    """Create, update, or revoke a WorkspaceGrant with audit trail and user notification."""
    actor_role_code = _assert_iam_admin_actor(actor_user, active_grant=active_grant)
    assert actor_user is not None

    if revoke and grant.revoked_at is None:
        grant.revoked_at = timezone.now()
    action = "revoked" if grant.revoked_at is not None else ("updated" if change else "granted")
    ver = version_key or getattr(request, "request_id", None) or uuid.uuid4().hex[:12]

    with transaction.atomic():
        grant.save()
        if action == "revoked":
            _revoke_grant_sessions(grant, reason="grant_revoked")
        _record_audit(
            request,
            actor_user=actor_user,
            actor_role_code=actor_role_code,
            action=f"iam.grant_{action}",
            resource_type="WorkspaceGrant",
            resource_id=grant.id,
            outcome=AuditOutcome.SUCCESS,
            reason=f"workspace:{grant.workspace.slug}",
        )
        _emit_iam_grant_changed(
            affected_user=grant.user_role.user,
            event_key=f"iam-grant-{grant.id}-{action}-{ver}",
            resource_type="workspace_grant",
            resource_id=grant.id,
            message="Workspace portal access permissions were updated by an administrator.",
            actor_user=actor_user,
            request=request,
        )
    return grant


def admin_delete_workspace_grant(
    *,
    actor_user: User | None,
    grant: WorkspaceGrant,
    active_grant: WorkspaceGrant | None = None,
    request=None,
    version_key: str | None = None,
) -> None:
    """Delete a WorkspaceGrant through authorized IAM admin path with audit & notification."""
    actor_role_code = _assert_iam_admin_actor(actor_user, active_grant=active_grant)
    assert actor_user is not None
    grant_id = grant.id
    affected_user = grant.user_role.user
    workspace_slug = grant.workspace.slug
    ver = version_key or getattr(request, "request_id", None) or uuid.uuid4().hex[:12]

    with transaction.atomic():
        _revoke_grant_sessions(grant, reason="grant_deleted")
        grant.delete()
        _record_audit(
            request,
            actor_user=actor_user,
            actor_role_code=actor_role_code,
            action="iam.grant_deleted",
            resource_type="WorkspaceGrant",
            resource_id=grant_id,
            outcome=AuditOutcome.SUCCESS,
            reason=f"workspace:{workspace_slug}",
        )
        _emit_iam_grant_changed(
            affected_user=affected_user,
            event_key=f"iam-grant-{grant_id}-deleted-{ver}",
            resource_type="workspace_grant",
            resource_id=grant_id,
            message="Workspace portal access permissions were removed by an administrator.",
            actor_user=actor_user,
            request=request,
        )


def admin_save_user_state(
    *,
    actor_user: User | None,
    target_user: User,
    previous_state: str | None = None,
    previous_is_active: bool | None = None,
    change: bool = True,
    active_grant: WorkspaceGrant | None = None,
    request=None,
    version_key: str | None = None,
) -> User:
    """Persist authorized User account/state mutation with audit trail and notification."""
    actor_role_code = _assert_iam_admin_actor(actor_user, active_grant=active_grant)
    assert actor_user is not None
    ver = version_key or getattr(request, "request_id", None) or uuid.uuid4().hex[:12]

    with transaction.atomic():
        target_user.clean()
        target_user.save()
        state_changed = (
            not change
            or previous_state != target_user.account_state
            or previous_is_active != target_user.is_active
        )
        was_active = (
            previous_is_active is True
            or (previous_is_active is None and previous_state == AccountState.ACTIVE)
        )
        if was_active and not target_user.is_active:
            _revoke_user_sessions(target_user, reason="account_deactivated")
        _record_audit(
            request,
            actor_user=actor_user,
            actor_role_code=actor_role_code,
            action="iam.user_state_changed" if state_changed else "iam.user_updated",
            resource_type="User",
            resource_id=target_user.id,
            outcome=AuditOutcome.SUCCESS,
            reason=f"account_state:{target_user.account_state}",
        )
        if state_changed:
            action = "created" if not change else f"state_{target_user.account_state}"
            _emit_iam_grant_changed(
                affected_user=target_user,
                event_key=f"iam-user-{target_user.id}-{action}-{ver}",
                resource_type="user",
                resource_id=target_user.id,
                message="Your workspace account access state was updated by an administrator.",
                actor_user=actor_user,
                request=request,
            )
    return target_user
