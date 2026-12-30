"""TOTP enrollment and single-use authentication challenges."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import timedelta

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone

from apps.common.audit import record_audit_event
from apps.audit.models import AuditOutcome
from .models import MfaDevice, MfaLoginChallenge, AccountState


def cipher():
    key = getattr(settings, "NEXTCARE_MFA_ENCRYPTION_KEY", "")
    if not key:
        raise ImproperlyConfigured("MFA encryption key is not configured.")
    return Fernet(key.encode())


def seal(secret):
    return cipher().encrypt(secret.encode()).decode()


def unseal(value):
    return cipher().decrypt(value.encode()).decode()


def totp(secret, counter):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 15
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7fffffff
    return f"{value % 1000000:06d}"


def check_totp(device, code):
    try:
        secret = unseal(device.secret_ref)
    except (InvalidToken, ImproperlyConfigured, ValueError):
        return False
    current = int(time.time()) // 30
    for counter in (current, current - 1, current + 1):
        if counter > device.last_counter and hmac.compare_digest(totp(secret, counter), str(code)):
            device.last_counter = counter
            device.save(update_fields=["last_counter"])
            return True
    return False


def new_recovery_codes(device):
    codes = [secrets.token_hex(8) for _ in range(8)]
    device.recovery_hashes = [make_password(code) for code in codes]
    device.save(update_fields=["recovery_hashes"])
    return codes


def verify_factor(user, code):
    device = MfaDevice.objects.select_for_update().filter(user=user, method="totp", verified_at__isnull=False, revoked_at__isnull=True).first()
    if not device:
        return False
    if check_totp(device, code):
        return True
    for index, hashed in enumerate(device.recovery_hashes):
        if check_password(str(code), hashed):
            device.recovery_hashes = device.recovery_hashes[:index] + device.recovery_hashes[index + 1:]
            device.save(update_fields=["recovery_hashes"])
            return True
    return False


def privileged(grant):
    from .models import RolePermission
    sensitive = getattr(settings, "NEXTCARE_MFA_SENSITIVE_PERMISSIONS", [
        ("FR-IAM", "users", "administer_access"), ("FR-IAM", "roles", "configure"), ("FR-ADM", "master_data", "configure"),
        ("FR-SYS", "backup", "configure"), ("FR-SYS", "restore", "approve"),
        ("FR-FIN", "expense", "approve"), ("FR-IAM", "break_glass", "approve"),
    ])
    from .role_policy import grant_bindings
    return any((b.permission.module_code, b.permission.resource_code, b.permission.action) in sensitive
        for b in grant_bindings(grant))



def needs_factor(user, grant):
    return (MfaDevice.objects.filter(user=user, verified_at__isnull=False, revoked_at__isnull=True).exists()
            or user.mfa_enabled or
            (getattr(settings, "NEXTCARE_MFA_ENFORCE_PRIVILEGED", False) and privileged(grant)))


def begin_login(request, user, grant):
    request.session.cycle_key()
    challenge = MfaLoginChallenge.objects.create(user=user, grant=grant,
        expires_at=timezone.now() + timedelta(minutes=5))
    request.session["nc_mfa_challenge"] = str(challenge.id)


def finish_login(request, code):
    from .services import active_grants_for_user, issue_authenticated_session
    challenge_id = request.session.get("nc_mfa_challenge")
    if not challenge_id:
        return None
    result = None
    with transaction.atomic():
        challenge = MfaLoginChallenge.objects.select_for_update().filter(id=challenge_id).first()
        now = timezone.now()
        if challenge and not challenge.consumed_at and challenge.expires_at > now and challenge.attempts < 5:
            user = challenge.user
            grant = active_grants_for_user(user).filter(id=challenge.grant_id).first()
            if user.is_active and user.account_state == AccountState.ACTIVE and grant and verify_factor(user, code):
                challenge.consumed_at = now
                challenge.save(update_fields=["consumed_at"])
                result = (user, grant)
            else:
                challenge.attempts += 1
                challenge.save(update_fields=["attempts"])
                record_audit_event(actor_user=user, action="auth.mfa_failed", module_code="FR-IAM",
                    resource_type="MfaLoginChallenge", resource_id=challenge.id, outcome=AuditOutcome.FAILURE)
    if result:
        request.session.pop("nc_mfa_challenge", None)
        return issue_authenticated_session(request, *result, auth_strength="mfa")
    return None
