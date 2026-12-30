import re
import time

import pytest
from cryptography.fernet import Fernet
from django.core import mail
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .test_security_integration import iam_fixture, iam_admin_client
from .mfa import seal, totp, check_totp
from .models import MfaDevice, PasswordRecoveryChallenge
from .services import verify_password_recovery, PasswordRecoveryError


@pytest.mark.db
def test_totp_login_requires_factor_and_rejects_replay(iam_fixture):
    user = iam_fixture["rec_user"]
    secret = "JBSWY3DPEHPK3PXP"
    with override_settings(NEXTCARE_MFA_ENCRYPTION_KEY=Fernet.generate_key().decode()):
        device = MfaDevice.objects.create(user=user, method="totp", secret_ref=seal(secret), verified_at=timezone.now())
        client = APIClient()
        credentials = {"username": user.username, "password": "TestStaff!Password1", "workspace_slug": "reception"}
        assert client.post("/api/v1/auth/login/", credentials, format="json").status_code == 403
        code = totp(secret, int(time.time()) // 30)
        assert client.post("/api/v1/auth/mfa/login/", {"code": code}, format="json").status_code == 200
        device.refresh_from_db()
        assert not check_totp(device, code)
        second = APIClient()
        assert second.post("/api/v1/auth/login/", credentials, format="json").status_code == 403
        assert second.post("/api/v1/auth/mfa/login/", {"code": code}, format="json").status_code == 403


@pytest.mark.db
@override_settings(NEXTCARE_PASSWORD_RECOVERY_EMAIL_ENABLED=True, NEXTCARE_FRONTEND_BASE_URL="https://nextcare.test",
    DEFAULT_FROM_EMAIL="no-reply@nextcare.test", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_recovery_requires_possession_and_invalidates_changed_contact(iam_fixture):
    user = iam_fixture["rec_user"]
    user.email = "synthetic@nextcare.test"
    user.save(update_fields=["email"])
    client = APIClient()
    client.post("/api/v1/auth/password/reset/request/", {"identifier": user.email, "channel": "email"}, format="json")
    assert not hasattr(mail, "outbox") or not mail.outbox
    assert client.post("/api/v1/auth/login/", {"username": user.username, "password": "TestStaff!Password1",
        "workspace_slug": "reception"}, format="json").status_code == 200
    started = client.post("/api/v1/auth/recovery/contact/", {"channel": "email", "password": "TestStaff!Password1"}, format="json")
    assert started.status_code == 200
    code = re.search(r"code is (\d+)", mail.outbox[-1].body).group(1)
    assert client.post("/api/v1/auth/recovery/contact/verify/", {"challenge_id": started.json()["data"]["challenge_id"], "code": code}, format="json").status_code == 200
    user.refresh_from_db()
    assert user.email_recovery_digest
    user.email = "changed@nextcare.test"
    user.save(update_fields=["email"])
    assert client.get("/api/v1/auth/recovery/contact/").json()["data"]["email"] is False


@pytest.mark.db
def test_recovery_failed_attempts_are_persisted(iam_fixture):
    from django.contrib.auth.hashers import make_password
    from datetime import timedelta
    challenge = PasswordRecoveryChallenge.objects.create(user=iam_fixture["rec_user"], channel="email",
        secret_hash=make_password("correct"), expires_at=timezone.now() + timedelta(minutes=15))
    for _ in range(5):
        with pytest.raises(PasswordRecoveryError):
            verify_password_recovery(None, challenge_id=challenge.id, code="incorrect")
    challenge.refresh_from_db()
    assert challenge.attempt_count == 5 and challenge.invalidated_at is not None


@pytest.mark.db
def test_enrollment_recovery_codes_and_admin_reset_require_step_up(iam_fixture, iam_admin_client):
    user = iam_fixture["rec_user"]
    client = APIClient()
    credentials = {"username": user.username, "password": "TestStaff!Password1", "workspace_slug": "reception"}
    with override_settings(NEXTCARE_MFA_ENCRYPTION_KEY=Fernet.generate_key().decode()):
        assert client.post("/api/v1/auth/login/", credentials, format="json").status_code == 200
        started = client.post("/api/v1/auth/mfa/device/", {"password": credentials["password"]}, format="json")
        assert started.status_code == 200
        data = started.json()["data"]
        code = totp(data["secret"], int(time.time()) // 30)
        verified = client.post("/api/v1/auth/mfa/enrollment/verify/", {"device_id": data["device_id"], "code": code}, format="json")
        assert verified.status_code == 200
        recovery = verified.json()["data"]["recovery_codes"][0]
        another = APIClient()
        assert another.post("/api/v1/auth/login/", credentials, format="json").status_code == 403
        assert another.post("/api/v1/auth/mfa/login/", {"code": recovery}, format="json").status_code == 200
        reset_path = "/api/v1/iam/users/" + str(user.id) + "/mfa/reset/"
        assert iam_admin_client.post(reset_path, {"reason": "Synthetic recovery"}, format="json").status_code == 403
        iam_fixture["admin_user"].sessions.filter(revoked_at__isnull=True).update(auth_strength="mfa")
        assert iam_admin_client.post(reset_path, {"reason": "Synthetic recovery"}, format="json").status_code == 200
        assert another.get("/api/v1/auth/me/").status_code == 401
        assert not MfaDevice.objects.filter(user=user, revoked_at__isnull=True).exists()


@pytest.mark.db
def test_login_lockout_is_temporary_and_admin_unlock_is_audited(iam_fixture, iam_admin_client):
    from datetime import timedelta
    from apps.audit.models import AuditEvent
    user = iam_fixture["rec_user"]
    client = APIClient()
    credentials = {"username": user.username, "password": "wrong", "workspace_slug": "reception"}
    for _ in range(5):
        assert client.post("/api/v1/auth/login/", credentials, format="json").status_code == 401
    user.refresh_from_db()
    assert user.locked_until and user.locked_until > timezone.now()
    user.last_failed_login_at = timezone.now() - timedelta(minutes=16)
    user.locked_until = timezone.now() - timedelta(minutes=1)
    user.save(update_fields=["last_failed_login_at", "locked_until"])
    assert client.post("/api/v1/auth/login/", credentials, format="json").status_code == 401
    user.refresh_from_db()
    assert user.failed_login_count == 1 and user.locked_until is None
    response = iam_admin_client.post("/api/v1/iam/users/" + str(user.id) + "/unlock/", {"reason": "Synthetic test"}, format="json")
    assert response.status_code == 200
    assert AuditEvent.objects.filter(action="iam.user_unlocked", resource_id=user.id).exists()
