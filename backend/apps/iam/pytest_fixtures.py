import uuid
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import Department, HospitalProfile
from apps.iam.models import (
    AccountState,
    IdentityType,
    Permission,
    PermissionAction,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)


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

