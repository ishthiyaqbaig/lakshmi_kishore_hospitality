import asyncio
import json
import re
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from asgiref.sync import async_to_sync
from django.conf import settings
from django.core import mail
from django.core.management import call_command
from django.db import transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import Department, HospitalProfile, Tariff
from apps.audit.models import AuditEvent
from apps.iam.models import (
    AccountState,
    IdentityType,
    PasswordRecoveryChallenge,
    Permission,
    PermissionAction,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    UserSession,
    Workspace,
    WorkspaceGrant,
)
from apps.iam.services import admin_save_workspace_grant, has_scoped_permission
from config.asgi import application


@pytest.fixture
def iam_fixture(db):
    now = timezone.now()
    suffix = uuid.uuid4().hex[:10].upper()
    hospital = HospitalProfile.objects.create(
        hospital_code=f"LKSH-TEST-{suffix}",
        hospital_name="Test Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    dept_rec = Department.objects.create(
        hospital=hospital,
        code=f"REC-{suffix}",
        name="Reception",
        is_clinical=False,
    )
    dept_opd = Department.objects.create(
        hospital=hospital,
        code=f"OPD-GEN-{suffix}",
        name="General Medicine",
        is_clinical=True,
    )

    role_rec, _ = Role.objects.get_or_create(
        code="R-05", defaults={"name": "Receptionist"}
    )
    role_doc, _ = Role.objects.get_or_create(code="R-03", defaults={"name": "Doctor"})
    role_pat, _ = Role.objects.get_or_create(code="R-14", defaults={"name": "Patient"})
    role_iam_admin, _ = Role.objects.get_or_create(
        code="R-01", defaults={"name": "Hospital Administrator"}
    )

    perm_pat_create, _ = Permission.objects.get_or_create(
        module_code="FR-PAT",
        resource_code="patient",
        action=PermissionAction.CREATE,
    )
    RolePermission.objects.get_or_create(
        role=role_rec, permission=perm_pat_create, scope_type=ScopeType.DEPARTMENT
    )

    ws_rec, _ = Workspace.objects.get_or_create(
        slug="reception",
        defaults={
            "portal_index": 2,
            "name": "Reception",
            "audience": "staff",
            "requires_grant": True,
        },
    )
    ws_doc, _ = Workspace.objects.get_or_create(
        slug="doctor",
        defaults={
            "portal_index": 3,
            "name": "Doctor",
            "audience": "staff",
            "requires_grant": True,
        },
    )
    ws_pat, _ = Workspace.objects.get_or_create(
        slug="patient",
        defaults={
            "portal_index": 22,
            "name": "Patient",
            "audience": "patient",
            "requires_grant": True,
        },
    )
    ws_pub, _ = Workspace.objects.get_or_create(
        slug="public-website",
        defaults={
            "portal_index": 23,
            "name": "Public Website",
            "audience": "public",
            "requires_grant": False,
        },
    )
    ws_admin, _ = Workspace.objects.get_or_create(
        slug="administration",
        defaults={
            "portal_index": 1,
            "name": "Administration",
            "audience": "staff",
            "requires_grant": True,
        },
    )

    admin_user = User.objects.create_superuser(
        username=f"test.admin.{suffix}",
        password="TestAdmin!Password1",
        first_name="Admin",
    )
    perm_user_admin, _ = Permission.objects.get_or_create(
        module_code="FR-IAM",
        resource_code="users",
        action=PermissionAction.ADMINISTER_ACCESS,
    )
    RolePermission.objects.get_or_create(
        role=role_iam_admin,
        permission=perm_user_admin,
        scope_type=ScopeType.HOSPITAL,
    )
    rec_user = User.objects.create_user(
        username=f"test.reception.{suffix}",
        password="TestStaff!Password1",
        first_name="Rec",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    inactive_user = User.objects.create_user(
        username=f"test.inactive.{suffix}",
        password="TestStaff!Password1",
        first_name="Inactive",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.INVITED,
        is_active=False,
    )
    suspended_user = User.objects.create_user(
        username=f"test.suspended.{suffix}",
        password="TestStaff!Password1",
        first_name="Suspended",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.SUSPENDED,
        is_active=False,
    )
    patient_user = User.objects.create_user(
        username=f"test.patient.{suffix}",
        password="TestPatient!Password1",
        first_name="Patient",
        identity_type=IdentityType.PATIENT,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )

    ur_rec = UserRole.objects.create(
        user=rec_user,
        role=role_rec,
        department=dept_rec,
        valid_from=now - timedelta(hours=1),
        assigned_by=admin_user,
        is_active=True,
    )
    grant_rec = WorkspaceGrant.objects.create(
        user_role=ur_rec,
        workspace=ws_rec,
        valid_from=now - timedelta(hours=1),
        approved_by=admin_user,
    )

    # Extra doc role that is expired
    ur_doc_expired = UserRole.objects.create(
        user=rec_user,
        role=role_doc,
        department=dept_opd,
        valid_from=now - timedelta(days=5),
        valid_until=now - timedelta(days=1),
        assigned_by=admin_user,
        is_active=True,
    )
    grant_doc_expired = WorkspaceGrant.objects.create(
        user_role=ur_doc_expired,
        workspace=ws_doc,
        valid_from=now - timedelta(days=5),
        approved_by=admin_user,
    )

    # Patient grant
    ur_pat = UserRole.objects.create(
        user=patient_user,
        role=role_pat,
        department=None,
        valid_from=now - timedelta(hours=1),
        assigned_by=admin_user,
        is_active=True,
    )
    grant_pat = WorkspaceGrant.objects.create(
        user_role=ur_pat,
        workspace=ws_pat,
        valid_from=now - timedelta(hours=1),
        approved_by=admin_user,
    )
    ur_admin = UserRole.objects.create(
        user=admin_user,
        role=role_iam_admin,
        department=None,
        valid_from=now - timedelta(hours=1),
        assigned_by=admin_user,
        is_active=True,
    )
    grant_admin = WorkspaceGrant.objects.create(
        user_role=ur_admin,
        workspace=ws_admin,
        valid_from=now - timedelta(hours=1),
        approved_by=admin_user,
    )

    return {
        "suffix": suffix,
        "dept_rec": dept_rec,
        "dept_opd": dept_opd,
        "role_rec": role_rec,
        "ws_rec": ws_rec,
        "ws_doc": ws_doc,
        "ws_pat": ws_pat,
        "ws_pub": ws_pub,
        "ws_admin": ws_admin,
        "admin_user": admin_user,
        "role_iam_admin": role_iam_admin,
        "perm_user_admin": perm_user_admin,
        "ur_admin": ur_admin,
        "grant_admin": grant_admin,
        "rec_user": rec_user,
        "inactive_user": inactive_user,
        "suspended_user": suspended_user,
        "patient_user": patient_user,
        "ur_rec": ur_rec,
        "grant_rec": grant_rec,
        "grant_doc_expired": grant_doc_expired,
        "grant_pat": grant_pat,
    }


@pytest.fixture
def iam_admin_client(iam_fixture):
    client = APIClient()
    response = client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["admin_user"].username,
            "password": "TestAdmin!Password1",
            "workspace_slug": "administration",
        },
        format="json",
    )
    assert response.status_code == 200
    return client


@pytest.mark.db
def test_authorized_staff_login_session_restoration_and_logout(iam_fixture):
    client = APIClient()

    # Unauthenticated /me/ must return HTTP 401 (not 403)
    me_anon = client.get("/api/v1/auth/me/")
    assert me_anon.status_code == 401

    res = client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["rec_user"].username,
            "password": "TestStaff!Password1",
            "workspace_slug": "reception",
        },
        format="json",
    )
    assert res.status_code == 200
    body = res.json()["data"]
    assert body["user"]["username"] == iam_fixture["rec_user"].username
    assert body["active_workspace"]["slug"] == "reception"
    assert UserSession.objects.filter(user=iam_fixture["rec_user"], revoked_at__isnull=True).count() == 1
    assert AuditEvent.objects.filter(actor_user=iam_fixture["rec_user"], action="auth.login").exists()

    # Session restoration
    me_res = client.get("/api/v1/auth/me/")
    assert me_res.status_code == 200
    assert me_res.json()["data"]["active_workspace"]["slug"] == "reception"

    # Logout revokes session
    logout_res = client.post("/api/v1/auth/logout/")
    assert logout_res.status_code == 200
    assert UserSession.objects.filter(user=iam_fixture["rec_user"], revoked_at__isnull=True).count() == 0
    assert client.get("/api/v1/auth/me/").status_code == 401


@pytest.mark.db
def test_unified_login_resolves_phone_and_returns_effective_permissions(iam_fixture):
    user = iam_fixture["rec_user"]
    user.email = f"{iam_fixture['suffix'].lower()}@example.test"
    user.phone = f"+9199{iam_fixture['suffix'][:8]}"
    user.save(update_fields=["email", "phone"])
    original_login = user.last_login_at

    client = APIClient()
    response = client.post(
        "/api/v1/auth/unified-login/",
        {"identifier": user.phone, "password": "TestStaff!Password1", "audience": "staff"},
        format="json",
    )
    assert response.status_code == 200
    user.refresh_from_db()
    assert user.last_login_at is not None
    assert original_login is None or user.last_login_at > original_login
    assert AuditEvent.objects.filter(actor_user=user, action="auth.login").exists()

    me = client.get("/api/v1/auth/me/")
    assert me.status_code == 200
    data = me.json()["data"]
    assert data["roles"] == ["R-05"]
    assert {
        "module_code": "FR-PAT",
        "resource_code": "patient",
        "action": "create",
        "scope_type": "department",
    } in data["effective_permissions"]

    invalid = APIClient().post(
        "/api/v1/auth/unified-login/",
        {"identifier": user.username, "password": "WrongPassword!", "audience": "staff"},
        format="json",
    )
    assert invalid.status_code == 401
    user.refresh_from_db()
    successful_login_at = user.last_login_at

    # Shared phone numbers are valid patient data; login must fail closed rather
    # than selecting whichever account happens to be returned first.
    duplicate = User.objects.create_user(
        username=f"test.duplicate.{iam_fixture['suffix']}",
        password="TestPatient!Password1",
        first_name="Duplicate",
        identity_type=IdentityType.PATIENT,
        account_state=AccountState.ACTIVE,
        is_active=True,
        phone=user.phone,
    )
    ambiguous = APIClient().post(
        "/api/v1/auth/unified-login/",
        {"identifier": user.phone, "password": "TestStaff!Password1", "audience": "staff"},
        format="json",
    )
    assert ambiguous.status_code == 401
    assert User.objects.filter(id=duplicate.id).exists()
    user.refresh_from_db()
    assert user.last_login_at == successful_login_at


@pytest.mark.db
def test_unified_login_does_not_enumerate_valid_identifier_without_workspace(iam_fixture):
    user = User.objects.create_user(
        username=f"test.no-grant.{iam_fixture['suffix']}",
        password="TestStaff!Password1",
        first_name="No Grant",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    response = APIClient().post(
        "/api/v1/auth/unified-login/",
        {"identifier": user.username, "password": "TestStaff!Password1", "audience": "staff"},
        format="json",
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert AuditEvent.objects.filter(
        actor_user=user, action="auth.login_failed", reason="no_authorized_workspace"
    ).exists()


@pytest.mark.db
def test_login_endpoints_allow_reauthentication_with_untracked_session(iam_fixture):
    user = iam_fixture["rec_user"]
    credentials = {"username": user.username, "password": "TestStaff!Password1"}

    portal_client = APIClient()
    assert portal_client.login(**credentials)
    portal_response = portal_client.post(
        "/api/v1/auth/login/",
        {**credentials, "workspace_slug": "reception"},
        format="json",
    )
    assert portal_response.status_code == 200
    assert portal_client.get("/api/v1/auth/me/").status_code == 200

    unified_client = APIClient()
    assert unified_client.login(**credentials)
    unified_response = unified_client.post(
        "/api/v1/auth/unified-login/",
        {
            "identifier": user.username,
            "password": credentials["password"],
            "audience": "staff",
        },
        format="json",
    )
    assert unified_response.status_code == 200
    assert unified_client.get("/api/v1/auth/me/").status_code == 200


@pytest.mark.db
def test_invalid_inactive_suspended_and_locked_rejections(iam_fixture):
    client = APIClient()

    # Invalid password (5 attempts trigger lockout)
    for _ in range(5):
        r = client.post(
            "/api/v1/auth/login/",
            {
                "username": iam_fixture["rec_user"].username,
                "password": "WrongPassword!",
                "workspace_slug": "reception",
            },
            format="json",
        )
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"

    iam_fixture["rec_user"].refresh_from_db()
    assert iam_fixture["rec_user"].failed_login_count == 5
    assert iam_fixture["rec_user"].locked_until is not None

    # Even correct password rejected while locked
    locked_res = client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["rec_user"].username,
            "password": "TestStaff!Password1",
            "workspace_slug": "reception",
        },
        format="json",
    )
    assert locked_res.status_code == 401

    # Inactive account rejected generically
    inact_res = client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["inactive_user"].username,
            "password": "TestStaff!Password1",
            "workspace_slug": "reception",
        },
        format="json",
    )
    assert inact_res.status_code == 401

    # Suspended account rejected generically
    susp_res = client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["suspended_user"].username,
            "password": "TestStaff!Password1",
            "workspace_slug": "reception",
        },
        format="json",
    )
    assert susp_res.status_code == 401


@pytest.mark.db
def test_unauthorized_portal_expired_role_revoked_grant_and_patient_isolation(iam_fixture):
    client = APIClient()

    # Expired role assignment cannot authorize doctor portal
    expired_res = client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["rec_user"].username,
            "password": "TestStaff!Password1",
            "workspace_slug": "doctor",
        },
        format="json",
    )
    assert expired_res.status_code == 403
    assert expired_res.json()["error"]["code"] == "WORKSPACE_ACCESS_DENIED"

    # Patient identity cannot authenticate into staff workspace
    pat_to_staff = client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["patient_user"].username,
            "password": "TestPatient!Password1",
            "workspace_slug": "reception",
        },
        format="json",
    )
    assert pat_to_staff.status_code == 403

    # Staff identity cannot authenticate into patient portal
    staff_to_pat = client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["rec_user"].username,
            "password": "TestStaff!Password1",
            "workspace_slug": "patient",
        },
        format="json",
    )
    assert staff_to_pat.status_code == 403

    # Revoked workspace grant cannot authorize access
    iam_fixture["grant_rec"].revoked_at = timezone.now()
    iam_fixture["grant_rec"].save(update_fields=["revoked_at"])
    revoked_res = client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["rec_user"].username,
            "password": "TestStaff!Password1",
            "workspace_slug": "reception",
        },
        format="json",
    )
    assert revoked_res.status_code == 403


@pytest.mark.db
def test_workspace_switching_cross_department_and_nullable_department_scope(iam_fixture):
    isolated_role = Role.objects.create(
        code=f"R-SCOPE-{iam_fixture['suffix']}", name="Isolated department-scope role"
    )
    RolePermission.objects.create(
        role=isolated_role,
        permission=Permission.objects.get(
            module_code="FR-PAT",
            resource_code="patient",
            action=PermissionAction.CREATE,
        ),
        scope_type=ScopeType.DEPARTMENT,
    )
    scoped_user_role = UserRole.objects.create(
        user=iam_fixture["rec_user"],
        role=isolated_role,
        department=iam_fixture["dept_rec"],
        valid_from=timezone.now() - timedelta(hours=1),
        assigned_by=iam_fixture["admin_user"],
        is_active=True,
    )
    scoped_grant = WorkspaceGrant.objects.create(
        user_role=scoped_user_role,
        workspace=iam_fixture["ws_rec"],
        valid_from=timezone.now() - timedelta(hours=1),
        approved_by=iam_fixture["admin_user"],
    )

    # Cross-department check: REC grant cannot access OPD-GEN department scope
    assert has_scoped_permission(
        iam_fixture["rec_user"],
        scoped_grant,
        module_code="FR-PAT",
        resource_code="patient",
        action=PermissionAction.CREATE,
        department_id=iam_fixture["dept_rec"].id,
    )
    # No requested department means hospital scope. A department binding cannot grant it.
    assert not has_scoped_permission(
        iam_fixture["rec_user"],
        scoped_grant,
        module_code="FR-PAT",
        resource_code="patient",
        action=PermissionAction.CREATE,
        department_id=iam_fixture["dept_opd"].id,
    )
    # A department grant must not satisfy a hospital-scope check.
    assert not has_scoped_permission(
        iam_fixture["rec_user"],
        scoped_grant,
        module_code="FR-PAT",
        resource_code="patient",
        action=PermissionAction.CREATE,
        department_id=None,
    )

    # Nullable department MUST NOT accidentally grant department-scoped access
    ur_null_dept = UserRole.objects.create(
        user=iam_fixture["rec_user"],
        role=isolated_role,
        department=None,
        valid_from=timezone.now() - timedelta(hours=1),
        assigned_by=iam_fixture["admin_user"],
        is_active=True,
    )
    grant_null_dept = WorkspaceGrant.objects.create(
        user_role=ur_null_dept,
        workspace=iam_fixture["ws_doc"],
        valid_from=timezone.now() - timedelta(hours=1),
        approved_by=iam_fixture["admin_user"],
    )
    assert not has_scoped_permission(
        iam_fixture["rec_user"],
        grant_null_dept,
        module_code="FR-PAT",
        resource_code="patient",
        action=PermissionAction.CREATE,
        department_id=iam_fixture["dept_opd"].id,
    )

    # Authorized workspace switch vs unauthorized grant switch
    client = APIClient()
    login_res = client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["rec_user"].username,
            "password": "TestStaff!Password1",
            "workspace_slug": "reception",
        },
        format="json",
    )
    assert login_res.status_code == 200

    bad_switch = client.post(
        "/api/v1/auth/workspaces/select/",
        {"grant_id": str(iam_fixture["grant_pat"].id)},
        format="json",
    )
    assert bad_switch.status_code == 403

    ok_switch = client.post(
        "/api/v1/auth/workspaces/select/",
        {"grant_id": str(grant_null_dept.id)},
        format="json",
    )
    assert ok_switch.status_code == 200


@pytest.mark.db
@override_settings(NEXTCARE_ENABLE_DEMO_AUTH_FLOWS=False)
def test_fixed_otp_demo_registration_is_disabled_without_explicit_local_opt_in(iam_fixture):
    before = User.objects.count()

    response = APIClient().post(
        "/api/v1/auth/demo-patient-registration/",
        {"full_name": "Demo Patient", "phone": "9876543210", "otp": "123456"},
        format="json",
    )

    assert response.status_code == 404
    assert User.objects.count() == before


@pytest.mark.db
@override_settings(DEBUG=False, NEXTCARE_ENABLE_DEMO_AUTH_FLOWS=False)
def test_fixed_otp_demo_registration_is_disabled_in_production_configuration(iam_fixture):
    before = User.objects.count()

    response = APIClient().post(
        "/api/v1/auth/demo-patient-registration/",
        {"full_name": "Demo Patient", "phone": "9876543210", "otp": "123456"},
        format="json",
    )

    assert response.status_code == 404
    assert User.objects.count() == before


@pytest.mark.db
@override_settings(NEXTCARE_ENABLE_DEMO_AUTH_FLOWS=True)
def test_local_demo_opt_in_rejects_invalid_otp_without_creating_or_authenticating_user(iam_fixture):
    before = User.objects.count()
    client = APIClient()

    response = client.post(
        "/api/v1/auth/demo-patient-registration/",
        {"full_name": "Demo Patient", "phone": "9876543210", "otp": "000000"},
        format="json",
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_DEMO_OTP"
    assert User.objects.count() == before
    assert "nc_session_token" not in client.session


@pytest.mark.db
@override_settings(NEXTCARE_ENABLE_DEMO_AUTH_FLOWS=True)
def test_local_demo_opt_in_creates_only_an_unusable_password_patient_identity(iam_fixture):
    client = APIClient()

    response = client.post(
        "/api/v1/auth/demo-patient-registration/",
        {"full_name": "Demo Patient", "phone": "9876543210", "otp": "123456"},
        format="json",
    )

    assert response.status_code == 201
    user = User.objects.get(username="9876543210", identity_type=IdentityType.PATIENT)
    assert not user.has_usable_password()
    assert "nc_session_token" not in client.session


@pytest.mark.db
@override_settings(
    NEXTCARE_PASSWORD_RECOVERY_EMAIL_ENABLED=True,
    NEXTCARE_FRONTEND_BASE_URL="https://nextcare.test",
    DEFAULT_FROM_EMAIL="no-reply@nextcare.test",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
def test_email_password_reset_is_single_use_and_revokes_sessions(iam_fixture):
    user = iam_fixture["rec_user"]
    user.email = f"{user.username}@nextcare.test"
    from apps.iam.security_controls import contact_digest
    user.email_recovery_digest = contact_digest("email", user.email)
    user.save(update_fields=["email", "email_recovery_digest", "updated_at"])
    client = APIClient()
    login_response = client.post(
        "/api/v1/auth/login/",
        {"username": user.username, "password": "TestStaff!Password1", "workspace_slug": "reception"},
        format="json",
    )
    assert login_response.status_code == 200
    assert UserSession.objects.filter(user=user, revoked_at__isnull=True).exists()

    response = client.post(
        "/api/v1/auth/password/reset/request/",
        {"identifier": user.email, "channel": "email"},
        format="json",
    )
    assert response.status_code == 202
    assert len(mail.outbox) == 1
    match = re.search(r"challenge=([^&]+)&code=([^\s]+)", mail.outbox[0].body)
    assert match
    challenge_id, code = match.groups()

    verified = client.post(
        "/api/v1/auth/password/reset/verify/",
        {"challenge_id": challenge_id, "code": code},
        format="json",
    )
    assert verified.status_code == 200
    proof = verified.json()["data"]["reset_proof"]
    confirmed = client.post(
        "/api/v1/auth/password/reset/confirm/",
        {"challenge_id": challenge_id, "reset_proof": proof, "new_password": "A safer test passphrase 2026"},
        format="json",
    )
    assert confirmed.status_code == 200
    user.refresh_from_db()
    assert user.check_password("A safer test passphrase 2026")
    assert not UserSession.objects.filter(user=user, revoked_at__isnull=True).exists()
    assert PasswordRecoveryChallenge.objects.get(id=challenge_id).consumed_at is not None

    replay = client.post(
        "/api/v1/auth/password/reset/confirm/",
        {"challenge_id": challenge_id, "reset_proof": proof, "new_password": "A different test passphrase 2026"},
        format="json",
    )
    assert replay.status_code == 400


@pytest.mark.db
def test_csrf_enforcement_and_public_portals_and_audit_immutability(iam_fixture):
    csrf_client = APIClient(enforce_csrf_checks=True)

    # Public portal catalog works anonymously without workspace grant and provides CSRF token
    portals_res = csrf_client.get("/api/v1/auth/portals/")
    assert portals_res.status_code == 200
    public_portals = [p for p in portals_res.json()["data"] if p["slug"] == "public-website"]
    assert len(public_portals) == 1
    assert public_portals[0]["requires_grant"] is False

    # POST login without CSRF token must be rejected (403)
    no_csrf_res = csrf_client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["rec_user"].username,
            "password": "TestStaff!Password1",
            "workspace_slug": "reception",
        },
        format="json",
    )
    assert no_csrf_res.status_code == 403

    # POST login with valid CSRF token succeeds
    csrf_token = csrf_client.cookies["csrftoken"].value
    with_csrf_res = csrf_client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["rec_user"].username,
            "password": "TestStaff!Password1",
            "workspace_slug": "reception",
        },
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert with_csrf_res.status_code == 200

    # Audit events are strictly append-only
    audit_row = AuditEvent.objects.filter(actor_user=iam_fixture["rec_user"]).first()
    assert audit_row is not None
    with pytest.raises(PermissionError):
        audit_row.reason = "tampered"
        audit_row.save()
    with pytest.raises(PermissionError):
        audit_row.delete()
    with pytest.raises(PermissionError):
        AuditEvent.objects.filter(id=audit_row.id).update(reason="tampered")


@pytest.mark.db
@override_settings(DEBUG=True)
def test_seed_demo_idempotency(db):
    before_counts = (
        Role.objects.count(),
        Workspace.objects.count(),
        Department.objects.count(),
        User.objects.count(),
        WorkspaceGrant.objects.count(),
        Tariff.objects.count(),
    )
    call_command("seed_demo", skip_public_website=True)
    first_counts = (
        Role.objects.count(),
        Workspace.objects.count(),
        Department.objects.count(),
        User.objects.count(),
        WorkspaceGrant.objects.count(),
        Tariff.objects.count(),
    )
    retained_permission = Permission.objects.get(
        module_code="FR-PAT", resource_code="patient", action=PermissionAction.VIEW
    )
    legacy_binding, _ = RolePermission.objects.get_or_create(
        role=Role.objects.get(code="R-05"),
        permission=retained_permission,
        scope_type=ScopeType.DEPARTMENT,
    )
    call_command("seed_demo", skip_public_website=True)
    second_counts = (
        Role.objects.count(),
        Workspace.objects.count(),
        Department.objects.count(),
        User.objects.count(),
        WorkspaceGrant.objects.count(),
        Tariff.objects.count(),
    )
    assert first_counts == second_counts
    assert first_counts[0] >= before_counts[0]
    assert first_counts[1] >= before_counts[1]
    assert Role.objects.filter(code="R-01").exists()
    assert Workspace.objects.filter(slug="administration").exists()
    assert RolePermission.objects.filter(id=legacy_binding.id).exists()
    assert RolePermission.objects.filter(
        role=legacy_binding.role,
        permission=retained_permission,
        scope_type=ScopeType.DEPARTMENT,
    ).count() == 1
    portal_account_create = Permission.objects.get(
        module_code="FR-IAM",
        resource_code="patient_portal_account",
        action=PermissionAction.CREATE,
    )
    reception_role = Role.objects.get(code="R-05")
    assert RolePermission.objects.filter(
        role=reception_role,
        permission=portal_account_create,
        scope_type=ScopeType.HOSPITAL,
    ).count() == 1
    assert not RolePermission.objects.filter(
        permission=portal_account_create,
    ).exclude(role=reception_role).exists()
    assert WorkspaceGrant.objects.filter(
        user_role__user__username="demo.billing",
        user_role__role__code="R-10",
        workspace__slug="insurance",
        revoked_at__isnull=True,
    ).exists()


async def _ws_handshake_and_receive(
    path: str, *, headers: list[tuple[bytes, bytes]]
) -> tuple[bool, int | None, list[dict]]:
    """Drive Channels ASGI3 websocket protocol directly without requiring daphne."""
    incoming: asyncio.Queue = asyncio.Queue()
    await incoming.put({"type": "websocket.connect"})
    sent: list[dict] = []
    accepted = False
    close_code = None

    async def receive():
        return await incoming.get()

    async def send(message):
        nonlocal accepted, close_code
        if message["type"] == "websocket.accept":
            accepted = True
        elif message["type"] == "websocket.close":
            close_code = message.get("code")
        elif message["type"] == "websocket.send":
            sent.append(json.loads(message["text"]))

    scope = {
        "type": "websocket",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "scheme": "ws",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8000),
        "subprotocols": [],
    }
    task = asyncio.create_task(application(scope, receive, send))
    await asyncio.sleep(0.15)
    await incoming.put({"type": "websocket.disconnect", "code": 1000})
    await asyncio.wait_for(task, timeout=2.0)
    return accepted, close_code, sent


@pytest.mark.django_db(transaction=True)
def test_websocket_health_origin_and_protected_workspace_auth(transactional_db):
    from django.db import connections

    now = timezone.now()
    suffix = uuid.uuid4().hex[:10].upper()
    hospital = HospitalProfile.objects.create(
        hospital_code=f"LKSH-WS-{suffix}",
        hospital_name="WS Test Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    dept_rec = Department.objects.create(
        hospital=hospital, code=f"REC-WS-{suffix}", name="Reception WS", is_clinical=False
    )
    role_rec = Role.objects.create(code=f"R-05-WS-{suffix}", name="Receptionist WS")
    ws_rec = Workspace.objects.create(
        portal_index=(Workspace.objects.order_by("-portal_index").values_list("portal_index", flat=True).first() or 0) + 1,
        slug=f"reception-ws-{suffix.lower()}",
        name="Reception WS",
        audience="staff",
        requires_grant=True,
    )
    ws_doc = Workspace.objects.create(
        portal_index=ws_rec.portal_index + 1,
        slug=f"doctor-ws-{suffix.lower()}",
        name="Doctor WS",
        audience="staff",
        requires_grant=True,
    )
    admin_user = User.objects.create_superuser(
        username=f"ws.admin.{suffix}", password="TestAdmin!Password1", first_name="Admin"
    )
    rec_user = User.objects.create_user(
        username=f"ws.reception.{suffix}",
        password="TestStaff!Password1",
        first_name="Rec",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    ur_rec = UserRole.objects.create(
        user=rec_user,
        role=role_rec,
        department=dept_rec,
        valid_from=now - timedelta(hours=1),
        assigned_by=admin_user,
        is_active=True,
    )
    WorkspaceGrant.objects.create(
        user_role=ur_rec,
        workspace=ws_rec,
        valid_from=now - timedelta(hours=1),
        approved_by=admin_user,
    )

    client = APIClient()
    login_res = client.post(
        "/api/v1/auth/login/",
        {
            "username": rec_user.username,
            "password": "TestStaff!Password1",
            "workspace_slug": ws_rec.slug,
        },
        format="json",
    )
    assert login_res.status_code == 200
    session_cookie = client.cookies[settings.SESSION_COOKIE_NAME].value
    cookie_header = f"{settings.SESSION_COOKIE_NAME}={session_cookie}".encode("ascii")
    assert ws_doc.slug.startswith("doctor-ws-")
    connections.close_all()

    async def _run():
        # 1. Public /ws/v1/health/ accepts allowed host and sends zero PHI
        accepted, _, msgs = await _ws_handshake_and_receive(
            "/ws/v1/health/",
            headers=[(b"host", b"127.0.0.1:8000"), (b"origin", b"http://127.0.0.1:8000")],
        )
        assert accepted is True
        assert msgs[0]["event_type"] == "system.ws.connected"

        # 2. Invalid origin rejected by AllowedHostsOriginValidator
        bad_origin_ok, _, _ = await _ws_handshake_and_receive(
            "/ws/v1/health/",
            headers=[(b"host", b"127.0.0.1:8000"), (b"origin", b"https://evil.example")],
        )
        assert bad_origin_ok is False

        # 3. Unauthenticated protected channel rejected with 4401
        unauth_ok, unauth_code, _ = await _ws_handshake_and_receive(
            f"/ws/v1/workspace/{ws_rec.slug}/",
            headers=[(b"host", b"127.0.0.1:8000"), (b"origin", b"http://127.0.0.1:8000")],
        )
        assert unauth_ok is False
        assert unauth_code == 4401

        # 4. Authenticated user authorized for reception connects cleanly
        auth_ok, _, ws_msgs = await _ws_handshake_and_receive(
            f"/ws/v1/workspace/{ws_rec.slug}/",
            headers=[
                (b"host", b"127.0.0.1:8000"),
                (b"origin", b"http://127.0.0.1:8000"),
                (b"cookie", cookie_header),
            ],
        )
        assert auth_ok is True
        assert ws_msgs[0]["event_type"] == "workspace.ws.connected"

        # 5. Authenticated reception user rejected on unauthorized doctor channel (4403)
        wrong_ok, wrong_code, _ = await _ws_handshake_and_receive(
            f"/ws/v1/workspace/{ws_doc.slug}/",
            headers=[
                (b"host", b"127.0.0.1:8000"),
                (b"origin", b"http://127.0.0.1:8000"),
                (b"cookie", cookie_header),
            ],
        )
        assert wrong_ok is False
        assert wrong_code == 4403

    async_to_sync(_run)()
    connections.close_all()


@pytest.mark.db
def test_iam_user_list_and_detail_are_authorized_and_redact_credentials(
    iam_fixture, iam_admin_client
):
    users_response = iam_admin_client.get("/api/v1/iam/users/?page_size=100")
    assert users_response.status_code == 200
    rows = users_response.json()["data"]
    target = next(row for row in rows if row["id"] == str(iam_fixture["rec_user"].id))
    assert target["username"] == iam_fixture["rec_user"].username
    assert "password" not in target
    assert "password_hash" not in target
    assert "mfa_enabled" not in target
    assert "session_hash" not in target

    detail_response = iam_admin_client.get(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/"
    )
    assert detail_response.status_code == 200
    assert detail_response.json()["data"] == target
    assert APIClient().get("/api/v1/iam/users/").status_code == 401


@pytest.mark.db
def test_iam_user_endpoints_deny_wrong_workspace_and_missing_permission(iam_fixture):
    WorkspaceGrant.objects.create(
        user_role=iam_fixture["ur_admin"],
        workspace=iam_fixture["ws_rec"],
        valid_from=timezone.now() - timedelta(minutes=1),
        approved_by=iam_fixture["admin_user"],
    )
    wrong_workspace_client = APIClient()
    login_response = wrong_workspace_client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["admin_user"].username,
            "password": "TestAdmin!Password1",
            "workspace_slug": "reception",
        },
        format="json",
    )
    assert login_response.status_code == 200
    assert wrong_workspace_client.get("/api/v1/iam/users/").status_code == 403

    no_access_role, _ = Role.objects.get_or_create(
        code="R-15", defaults={"name": "IAM Read Candidate"}
    )
    no_access_username = f"test.iam-no-access.{iam_fixture['suffix']}"
    no_access_user = User.objects.create_user(
        username=no_access_username,
        password="TestStaff!Password1",
        first_name="No Access",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    no_access_assignment = UserRole.objects.create(
        user=no_access_user,
        role=no_access_role,
        valid_from=timezone.now() - timedelta(minutes=1),
        assigned_by=iam_fixture["admin_user"],
    )
    WorkspaceGrant.objects.create(
        user_role=no_access_assignment,
        workspace=iam_fixture["ws_admin"],
        valid_from=timezone.now() - timedelta(minutes=1),
        approved_by=iam_fixture["admin_user"],
    )
    no_permission_client = APIClient()
    no_permission_login = no_permission_client.post(
        "/api/v1/auth/login/",
        {
            "username": no_access_username,
            "password": "TestStaff!Password1",
            "workspace_slug": "administration",
        },
        format="json",
    )
    assert no_permission_login.status_code == 200
    assert no_permission_client.get("/api/v1/iam/users/").status_code == 403

    reception_client = APIClient()
    reception_login = reception_client.post(
        "/api/v1/auth/login/",
        {
            "username": iam_fixture["rec_user"].username,
            "password": "TestStaff!Password1",
            "workspace_slug": "reception",
        },
        format="json",
    )
    assert reception_login.status_code == 200
    assert reception_client.patch(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/",
        {"first_name": "Unauthorized"},
        format="json",
    ).status_code == 403


@pytest.mark.db
@pytest.mark.parametrize(
    "forbidden_field, value",
    [
        ("password", "ChangedSecret!"),
        ("is_superuser", True),
        ("is_staff", True),
        ("groups", []),
        ("user_permissions", []),
        ("mfa_enabled", True),
        ("role", "R-01"),
        ("permissions", ["FR-IAM:users:administer_access"]),
        ("session_hash", "secret"),
    ],
)
def test_iam_user_patch_rejects_privilege_and_credential_fields(
    iam_fixture, iam_admin_client, forbidden_field, value
):
    response = iam_admin_client.patch(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/",
        {forbidden_field: value},
        format="json",
    )
    assert response.status_code == 400


@pytest.mark.db
def test_iam_user_profile_patch_validates_and_audits(iam_fixture, iam_admin_client):
    duplicate_email = User.objects.create_user(
        username=f"test.email-owner.{iam_fixture['suffix']}",
        password="TestStaff!Password1",
        first_name="Email Owner",
        email=f"taken-{iam_fixture['suffix']}@example.test",
    )
    response = iam_admin_client.patch(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/",
        {
            "first_name": "Updated",
            "email": "New.User@example.test",
            "phone": " 12345 ",
        },
        format="json",
    )
    assert response.status_code == 200
    body = response.json()["data"]
    assert body["first_name"] == "Updated"
    assert body["email"] == "new.user@example.test"
    assert body["phone"] == "12345"
    assert "password" not in body
    assert AuditEvent.objects.filter(
        actor_user=iam_fixture["admin_user"],
        action="iam.user_updated",
        resource_id=iam_fixture["rec_user"].id,
    ).exists()

    duplicate_response = iam_admin_client.patch(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/",
        {"email": duplicate_email.email.upper()},
        format="json",
    )
    assert duplicate_response.status_code == 400
    invalid_response = iam_admin_client.patch(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/",
        {"first_name": ""},
        format="json",
    )
    assert invalid_response.status_code == 400


@pytest.mark.db
def test_iam_user_activation_deactivation_revokes_sessions_and_audits(
    iam_fixture, iam_admin_client
):
    user = iam_fixture["rec_user"]
    session = UserSession.objects.create(
        user=user,
        session_hash=f"tracked-session-to-revoke-{iam_fixture['suffix']}",
        active_grant=iam_fixture["grant_rec"],
        expires_at=timezone.now() + timedelta(hours=1),
    )

    deactivate = iam_admin_client.patch(
        f"/api/v1/iam/users/{user.id}/",
        {"account_state": AccountState.SUSPENDED},
        format="json",
    )
    assert deactivate.status_code == 200
    user.refresh_from_db()
    session.refresh_from_db()
    assert user.account_state == AccountState.SUSPENDED
    assert user.is_active is False
    assert session.revoked_at is not None
    assert session.revoked_reason == "account_deactivated"
    assert AuditEvent.objects.filter(
        actor_user=iam_fixture["admin_user"],
        action="iam.user_state_changed",
        resource_id=user.id,
    ).exists()

    activate = iam_admin_client.patch(
        f"/api/v1/iam/users/{user.id}/",
        {"account_state": AccountState.ACTIVE},
        format="json",
    )
    assert activate.status_code == 200
    user.refresh_from_db()
    assert user.account_state == AccountState.ACTIVE
    assert user.is_active is True
    assert UserSession.objects.get(id=session.id).revoked_at is not None


@pytest.mark.db
def test_iam_user_state_and_session_revocation_roll_back_if_audit_fails(
    iam_fixture, iam_admin_client
):
    user = iam_fixture["rec_user"]
    session = UserSession.objects.create(
        user=user,
        session_hash=f"tracked-session-audit-rollback-{iam_fixture['suffix']}",
        active_grant=iam_fixture["grant_rec"],
        expires_at=timezone.now() + timedelta(hours=1),
    )

    with patch(
        "apps.iam.services._record_audit",
        side_effect=RuntimeError("audit unavailable"),
    ):
        response = iam_admin_client.patch(
            f"/api/v1/iam/users/{user.id}/",
            {"account_state": AccountState.DISABLED},
            format="json",
        )
    assert response.status_code == 500

    user.refresh_from_db()
    session.refresh_from_db()
    assert user.account_state == AccountState.ACTIVE
    assert user.is_active is True
    assert session.revoked_at is None


@pytest.mark.db
def test_iam_admin_creates_active_user_with_initial_access(iam_fixture, iam_admin_client):
    initial_password = "NewStaff!Pass1"
    response = iam_admin_client.post(
        "/api/v1/iam/users/",
        {
            "username": f"new.iam-user.{iam_fixture['suffix']}",
            "first_name": "New",
            "last_name": "Staff",
            "email": f"new.staff.{iam_fixture['suffix']}@example.test",
            "initial_password": initial_password,
            "role_id": str(iam_fixture["role_iam_admin"].id),
            "workspace_id": str(iam_fixture["ws_admin"].id),
        },
        format="json",
    )
    assert response.status_code == 201
    body = response.json()["data"]
    assert body["account_state"] == AccountState.ACTIVE
    assert body["is_active"] is True
    assert "password" not in body
    assert "password_hash" not in body
    user = User.objects.get(id=body["id"])
    assert user.check_password(initial_password)
    assert AuditEvent.objects.filter(
        actor_user=iam_fixture["admin_user"],
        action="iam.user_state_changed",
        resource_id=user.id,
    ).exists()

    duplicate = iam_admin_client.post(
        "/api/v1/iam/users/",
        {
            "username": f"new.iam-user.{iam_fixture['suffix']}",
            "first_name": "Again",
        },
        format="json",
    )
    assert duplicate.status_code == 400
    credential_attempt = iam_admin_client.post(
        "/api/v1/iam/users/",
        {
            "username": f"credential.attempt.{iam_fixture['suffix']}",
            "first_name": "No",
            "password": "Secret!",
        },
        format="json",
    )
    assert credential_attempt.status_code == 400
    assert not User.objects.filter(
        username=f"credential.attempt.{iam_fixture['suffix']}"
    ).exists()


@pytest.mark.db
def test_iam_admin_provisions_staff_user_with_password_role_and_workspace(
    iam_fixture, iam_admin_client
):
    initial_password = "Welcome!2026Test"
    username = f"new.staff-user.{iam_fixture['suffix']}"
    response = iam_admin_client.post(
        "/api/v1/iam/users/",
        {
            "username": username,
            "first_name": "New",
            "last_name": "Staff",
            "email": f"{username}@example.test",
            "initial_password": initial_password,
            "role_id": str(iam_fixture["role_rec"].id),
            "workspace_id": str(iam_fixture["ws_rec"].id),
        },
        format="json",
    )
    assert response.status_code == 201
    body = response.json()["data"]
    assert body["account_state"] == AccountState.ACTIVE
    assert body["is_active"] is True
    assert "password" not in body
    assert "password_hash" not in body
    user = User.objects.get(id=body["id"])
    assert user.check_password(initial_password)
    assert UserRole.objects.filter(user=user, role=iam_fixture["role_rec"]).exists()
    assert WorkspaceGrant.objects.filter(
        user_role__user=user,
        workspace=iam_fixture["ws_rec"],
        revoked_at__isnull=True,
    ).exists()
    assert AuditEvent.objects.filter(
        actor_user=iam_fixture["admin_user"],
        action="iam.user_state_changed",
        resource_id=user.id,
    ).exists()

    duplicate = iam_admin_client.post(
        "/api/v1/iam/users/",
        {
            "username": username,
            "first_name": "Again",
            "initial_password": initial_password,
            "role_id": str(iam_fixture["role_rec"].id),
            "workspace_id": str(iam_fixture["ws_rec"].id),
        },
        format="json",
    )
    assert duplicate.status_code == 400
@pytest.mark.db
def test_iam_user_role_and_workspace_grant_lifecycle_is_audited(iam_fixture, iam_admin_client):
    role, _ = Role.objects.get_or_create(
        code="R-09", defaults={"name": "IAM Lifecycle Test"}
    )
    assign = iam_admin_client.post(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/roles/",
        {
            "role_id": str(role.id),
            "department_id": str(iam_fixture["dept_rec"].id),
            "valid_from": timezone.now().isoformat(),
        },
        format="json",
    )
    assert assign.status_code == 201
    assignment_id = assign.json()["data"]["id"]
    assert assign.json()["data"]["role_code"] == "R-09"

    duplicate_assign = iam_admin_client.post(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/roles/",
        {
            "role_id": str(role.id),
            "department_id": str(iam_fixture["dept_rec"].id),
            "valid_from": assign.json()["data"]["valid_from"],
        },
        format="json",
    )
    assert duplicate_assign.status_code == 409

    grant_response = iam_admin_client.post(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/roles/{assignment_id}/workspaces/",
        {
            "workspace_id": str(iam_fixture["ws_doc"].id),
            "valid_from": timezone.now().isoformat(),
        },
        format="json",
    )
    assert grant_response.status_code == 201
    grant_id = grant_response.json()["data"]["id"]
    assert grant_response.json()["data"]["workspace_slug"] == "doctor"

    duplicate_grant = iam_admin_client.post(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/roles/{assignment_id}/workspaces/",
        {
            "workspace_id": str(iam_fixture["ws_doc"].id),
            "valid_from": timezone.now().isoformat(),
        },
        format="json",
    )
    assert duplicate_grant.status_code == 409

    grant = WorkspaceGrant.objects.get(id=grant_id)
    session = UserSession.objects.create(
        user=iam_fixture["rec_user"],
        session_hash=f"role-removal-session-{iam_fixture['suffix']}",
        active_grant=grant,
        expires_at=timezone.now() + timedelta(hours=1),
    )
    removed = iam_admin_client.delete(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/roles/{assignment_id}/"
    )
    assert removed.status_code == 200
    assert removed.json()["data"]["is_active"] is False
    grant.refresh_from_db()
    session.refresh_from_db()
    assert grant.revoked_at is not None
    assert session.revoked_at is not None
    assert AuditEvent.objects.filter(
        actor_user=iam_fixture["admin_user"],
        action="iam.user_role_revoked",
        resource_id=assignment_id,
    ).exists()
    assert AuditEvent.objects.filter(
        actor_user=iam_fixture["admin_user"],
        action="iam.grant_revoked",
        resource_id=grant.id,
    ).exists()


@pytest.mark.db
def test_iam_workspace_grant_rollback_does_not_disconnect_before_commit(iam_fixture):
    grant = iam_fixture["grant_rec"]
    session = UserSession.objects.create(
        user=iam_fixture["rec_user"],
        session_hash=f"grant-audit-rollback-{iam_fixture['suffix']}",
        active_grant=grant,
        expires_at=timezone.now() + timedelta(hours=1),
    )
    sent_messages = []

    class RecordingChannelLayer:
        async def group_send(self, channel, message):
            sent_messages.append((channel, message))

    with (
        patch("apps.iam.services.get_channel_layer", return_value=RecordingChannelLayer()),
        patch("apps.iam.services._record_audit", side_effect=RuntimeError("audit unavailable")),
        pytest.raises(RuntimeError, match="audit unavailable"),
        transaction.atomic(),
    ):
        admin_save_workspace_grant(
            actor_user=iam_fixture["admin_user"],
            grant=grant,
            revoke=True,
            active_grant=iam_fixture["grant_admin"],
        )

    grant.refresh_from_db()
    session.refresh_from_db()
    assert grant.revoked_at is None
    assert session.revoked_at is None
    assert sent_messages == []


@pytest.mark.db
def test_iam_admin_lists_and_revokes_sessions_without_exposing_hash(iam_fixture, iam_admin_client):
    session = UserSession.objects.create(
        user=iam_fixture["rec_user"],
        session_hash=f"must-never-appear-in-api-{iam_fixture['suffix']}",
        active_grant=iam_fixture["grant_rec"],
        expires_at=timezone.now() + timedelta(hours=1),
    )
    list_response = iam_admin_client.get(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/sessions/"
    )
    assert list_response.status_code == 200
    body = list_response.json()["data"][0]
    assert body["id"] == str(session.id)
    assert "session_hash" not in body
    assert f"must-never-appear-in-api-{iam_fixture['suffix']}" not in list_response.content.decode()

    revoke = iam_admin_client.post(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/sessions/{session.id}/revoke/"
    )
    assert revoke.status_code == 200
    assert revoke.json()["data"]["revoked_at"] is not None
    assert "session_hash" not in revoke.json()["data"]
    assert AuditEvent.objects.filter(
        actor_user=iam_fixture["admin_user"],
        action="iam.session_revoked",
        resource_id=session.id,
    ).exists()

    audit_count = AuditEvent.objects.filter(
        actor_user=iam_fixture["admin_user"],
        action="iam.session_revoked",
        resource_id=session.id,
    ).count()
    repeated_revoke = iam_admin_client.post(
        f"/api/v1/iam/users/{iam_fixture['rec_user'].id}/sessions/{session.id}/revoke/"
    )
    assert repeated_revoke.status_code == 200
    assert AuditEvent.objects.filter(
        actor_user=iam_fixture["admin_user"],
        action="iam.session_revoked",
        resource_id=session.id,
    ).count() == audit_count
