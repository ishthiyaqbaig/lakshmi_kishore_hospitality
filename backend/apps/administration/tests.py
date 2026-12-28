import asyncio
import json
import logging
import re
import threading
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.core.management import call_command
from django.db import connections, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import (
    Department,
    DocumentNumberSequence,
    HospitalProfile,
    SystemConfiguration,
)
from apps.administration.services import allocate_uhid
from apps.audit.models import AuditEvent, AuditOutcome
from apps.common.realtime import (
    RealtimePayloadError,
    emit_workspace_event,
    validate_realtime_envelope,
)
from apps.iam.management.commands.seed_demo import _resolve_dev_password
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
    UserSession,
    Workspace,
    WorkspaceGrant,
)
from apps.iam.services import active_grants_for_user, has_scoped_permission
from config.asgi import application


@pytest.mark.db
def test_hospital_profile_read_update_authorization_and_atomic_audit(db):
    now = timezone.now()
    suffix = uuid.uuid4().hex[:10].upper()
    profile = HospitalProfile.objects.create(
        hospital_code=f"PROFILE-{suffix}",
        hospital_name="Profile Test Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    profile_department = Department.objects.create(
        hospital=profile,
        code=f"PROFILE-{suffix}-ADM",
        name="Profile Administration",
    )
    role, _ = Role.objects.get_or_create(
        code="R-01", defaults={"name": "Hospital Administrator"}
    )
    permission, _ = Permission.objects.get_or_create(
        module_code="FR-ADM",
        resource_code="master_data",
        action=PermissionAction.VIEW,
    )
    configure, _ = Permission.objects.get_or_create(
        module_code="FR-ADM",
        resource_code="master_data",
        action=PermissionAction.CONFIGURE,
    )
    RolePermission.objects.get_or_create(
        role=role, permission=permission, scope_type=ScopeType.HOSPITAL
    )
    RolePermission.objects.get_or_create(
        role=role, permission=configure, scope_type=ScopeType.HOSPITAL
    )
    admin_user = User.objects.create_superuser(
        username=f"profile-admin-{suffix}",
        password="ProfileAdmin!2026",
        first_name="Profile",
    )
    assignment = UserRole.objects.create(
        user=admin_user,
        role=role,
        department=profile_department,
        valid_from=now - timedelta(minutes=5),
        assigned_by=admin_user,
    )
    workspace, _ = Workspace.objects.get_or_create(
        slug="administration",
        defaults={
            "portal_index": 0,
            "name": "Administration",
            "audience": "staff",
            "requires_grant": True,
        },
    )
    WorkspaceGrant.objects.get_or_create(
        user_role=assignment,
        workspace=workspace,
        defaults={
            "valid_from": now - timedelta(minutes=5),
            "approved_by": admin_user,
        },
    )
    client = _login_client(
        admin_user.username, "administration", password="ProfileAdmin!2026"
    )

    assert APIClient().get("/api/v1/admin/hospital-profile/").status_code == 401
    read = client.get("/api/v1/admin/hospital-profile/")
    assert read.status_code == 200
    assert read.data["data"]["hospital_code"] == f"PROFILE-{suffix}"
    assert client.patch(
        "/api/v1/admin/hospital-profile/",
        {"hospital_code": "CHANGED"},
        format="json",
    ).status_code == 400
    assert client.patch(
        "/api/v1/admin/hospital-profile/",
        {"currency_code": "USD"},
        format="json",
    ).status_code == 400
    assert client.patch(
        "/api/v1/admin/hospital-profile/",
        {"email": "not-an-email"},
        format="json",
    ).status_code == 400

    updated = client.patch(
        "/api/v1/admin/hospital-profile/",
        {
            "address_line": "10 Hospital Road",
            "district": "Kurnool",
            "contact_number": " 9000000000 ",
            "emergency_number": " 108 ",
            "email": "care@example.test",
        },
        format="json",
    )
    assert updated.status_code == 200
    assert updated.data["data"]["contact_number"] == "9000000000"
    audit = AuditEvent.objects.get(
        module_code="FR-ADM",
        action="adm.hospital_profile.updated",
        resource_id=profile.id,
    )
    assert audit.before_snapshot["address_line"] == ""
    assert audit.after_snapshot["address_line"] == "10 Hospital Road"

    profile.refresh_from_db()
    with patch(
        "apps.administration.services.record_audit_event",
        side_effect=RuntimeError("audit unavailable"),
    ):
        failed = client.patch(
            "/api/v1/admin/hospital-profile/",
            {"address_line": "Must Roll Back"},
            format="json",
        )
    assert failed.status_code == 500
    profile.refresh_from_db()
    assert profile.address_line == "10 Hospital Road"

    other_hospital = HospitalProfile.objects.create(
        hospital_code=f"PROFILE-OTHER-{suffix}",
        hospital_name="Other Profile Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
    )
    other_department = Department.objects.create(
        hospital=other_hospital,
        code=f"PROFILE-OTHER-{suffix}-ADM",
        name="Other Administration",
    )
    other_admin = User.objects.create_superuser(
        username=f"profile-other-admin-{suffix}",
        password="OtherProfileAdmin!2026",
        first_name="Other",
        identity_type=IdentityType.STAFF,
    )
    other_assignment = UserRole.objects.create(
        user=other_admin,
        role=role,
        department=other_department,
        valid_from=now - timedelta(minutes=5),
        assigned_by=admin_user,
    )
    WorkspaceGrant.objects.get_or_create(
        user_role=other_assignment,
        workspace=workspace,
        defaults={
            "valid_from": now - timedelta(minutes=5),
            "approved_by": admin_user,
        },
    )
    other_client = _login_client(
        other_admin.username,
        "administration",
        password="OtherProfileAdmin!2026",
    )
    other_read = other_client.get("/api/v1/admin/hospital-profile/")
    assert other_read.status_code == 200
    assert other_read.data["data"]["hospital_code"] == f"PROFILE-OTHER-{suffix}"

    # A department-free grant cannot silently resolve to one hospital when the
    # database contains multiple active hospital profiles.
    unscoped_admin = User.objects.create_superuser(
        username=f"profile-unscoped-admin-{suffix}",
        password="UnscopedProfileAdmin!2026",
        first_name="Unscoped",
    )
    unscoped_assignment = UserRole.objects.create(
        user=unscoped_admin,
        role=role,
        valid_from=now - timedelta(minutes=5),
        assigned_by=admin_user,
    )
    WorkspaceGrant.objects.get_or_create(
        user_role=unscoped_assignment,
        workspace=workspace,
        defaults={
            "valid_from": now - timedelta(minutes=5),
            "approved_by": admin_user,
        },
    )
    unscoped_client = _login_client(
        unscoped_admin.username,
        "administration",
        password="UnscopedProfileAdmin!2026",
    )
    assert unscoped_client.get("/api/v1/admin/hospital-profile/").status_code == 403


def _login_client(username: str, workspace_slug: str, password: str = "NextCareDev!2026") -> APIClient:
    client = APIClient()
    res = client.post(
        "/api/v1/auth/login/",
        {
            "username": username,
            "password": password,
            "workspace_slug": workspace_slug,
        },
        format="json",
    )
    assert res.status_code == 200, res.content
    return client


@pytest.mark.django_db(transaction=True)
def test_concurrent_uhid_allocation_and_rollback_non_reuse():
    DocumentNumberSequence.objects.get_or_create(
        document_type="UHID",
        financial_year="2026-27",
        defaults={"prefix": "NC", "current_value": 1000, "padding_length": 6},
    )

    barrier = threading.Barrier(2)
    results_1: list[str] = []
    results_2: list[str] = []

    def worker(target_list: list[str]):
        connections.close_all()
        try:
            barrier.wait(timeout=5)
            for _ in range(5):
                target_list.append(allocate_uhid())
        finally:
            connections.close_all()

    t1 = threading.Thread(target=worker, args=(results_1,))
    t2 = threading.Thread(target=worker, args=(results_2,))
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    all_uhids = results_1 + results_2
    assert len(all_uhids) == 10
    assert len(set(all_uhids)) == 10
    for uhid in all_uhids:
        assert re.fullmatch(r"NC-\d{4}-\d{6}", uhid), uhid

    seq_before = DocumentNumberSequence.objects.get(
        document_type="UHID", financial_year="2026-27"
    ).current_value
    assert seq_before == 1010

    # Rollback inside enclosing transaction must NOT permanently consume a sequence bump
    with pytest.raises(RuntimeError), transaction.atomic():
        allocate_uhid()
        raise RuntimeError("Simulated registration rollback")

    seq_after = DocumentNumberSequence.objects.get(
        document_type="UHID", financial_year="2026-27"
    ).current_value
    assert seq_after == 1010


@pytest.mark.db
@override_settings(DEBUG=True)
def test_fr_adm_and_fr_iam_17_endpoints_rbac_and_audit(db):
    call_command("seed_demo")

    # Add synthetic R-16 IT Admin, R-15 Auditor, R-12 HR, and R-11 Cashier accounts for negative/positive matrix checks
    admin_user = User.objects.get(username="demo.admin")
    roles = {r.code: r for r in Role.objects.all()}
    workspaces = {w.slug: w for w in Workspace.objects.all()}
    dept_adm = Department.objects.get(code="ADM")
    dept_opd = Department.objects.get(code="OPD-GEN")
    now = timezone.now()

    extra_users = []
    for uname, rcode, ws_slug, dept in [
        ("test.itadmin", "R-16", "administration", None),
        ("test.auditor", "R-15", "management", None),
        ("test.hr", "R-12", "hrms", None),
        ("test.cashier", "R-11", "finance", None),
    ]:
        u = User.objects.create_user(
            username=uname,
            password="NextCareDev!2026",
            identity_type=IdentityType.STAFF,
            account_state=AccountState.ACTIVE,
            is_active=True,
        )
        ur = UserRole.objects.create(
            user=u,
            role=roles[rcode],
            department=dept,
            valid_from=now - timedelta(hours=1),
            assigned_by=admin_user,
            is_active=True,
        )
        WorkspaceGrant.objects.create(
            user_role=ur,
            workspace=workspaces[ws_slug],
            valid_from=now - timedelta(hours=1),
            approved_by=admin_user,
        )
        extra_users.append(u)

    demo_pw = _resolve_dev_password(settings.REPO_ROOT)
    admin_client = _login_client("demo.admin", "administration", password=demo_pw)
    it_client = _login_client("test.itadmin", "administration")
    rec_client = _login_client("demo.reception", "reception", password=demo_pw)
    doc_client = _login_client("demo.doctor", "doctor", password=demo_pw)
    bil_client = _login_client("demo.billing", "billing", password=demo_pw)
    hr_client = _login_client("test.hr", "hrms")
    aud_client = _login_client("test.auditor", "management")
    cash_client = _login_client("test.cashier", "finance")
    pat_client = _login_client("demo.patient", "patient", password=demo_pw)

    # 1. Specializations: GET + POST + RBAC
    spec_res = it_client.post(
        "/api/v1/admin/specializations/",
        {"code": "CARDIO", "name": "Cardiology"},
        format="json",
    )
    assert spec_res.status_code == 201
    cardio_id = spec_res.data["data"]["id"]
    assert rec_client.get("/api/v1/admin/specializations/?search=CARDIO").status_code == 200
    assert rec_client.post(
        "/api/v1/admin/specializations/", {"code": "X", "name": "Nope"}, format="json"
    ).status_code == 403
    assert pat_client.get("/api/v1/admin/specializations/").status_code == 403

    # 2. Departments: GET (R-01, R-16, R-05, R-03, R-10, R-12 allowed; R-14 403) + POST + PATCH (code immutable)
    dept_post = admin_client.post(
        "/api/v1/admin/departments/",
        {
            "code": "CARD",
            "name": "Cardiology OPD",
            "is_clinical": True,
            "allows_appointments": True,
            "specialization_ids": [cardio_id],
        },
        format="json",
    )
    assert dept_post.status_code == 201
    card_id = dept_post.data["data"]["id"]
    assert dept_post.data["data"]["specializations"][0]["code"] == "CARDIO"
    assert (
        AuditEvent.objects.filter(
            module_code="FR-ADM", action="adm.department.created", resource_id=card_id
        ).count()
        == 1
    )

    # Duplicate code rejected 400
    assert (
        admin_client.post(
            "/api/v1/admin/departments/",
            {"code": "CARD", "name": "Duplicate"},
            format="json",
        ).status_code
        == 400
    )

    # PATCH with immutable `code` rejected 400; valid PATCH succeeds + records before/after snapshots
    assert (
        admin_client.patch(
            f"/api/v1/admin/departments/{card_id}/",
            {"code": "MUTATED"},
            format="json",
        ).status_code
        == 400
    )
    dept_patch = it_client.patch(
        f"/api/v1/admin/departments/{card_id}/",
        {"name": "Cardiology & Cath Clinic"},
        format="json",
    )
    assert dept_patch.status_code == 200
    assert dept_patch.data["data"]["name"] == "Cardiology & Cath Clinic"
    audit_upd = AuditEvent.objects.get(
        module_code="FR-ADM", action="adm.department.updated", resource_id=card_id
    )
    assert audit_upd.before_snapshot["name"] == "Cardiology OPD"
    assert audit_upd.after_snapshot["name"] == "Cardiology & Cath Clinic"

    for allowed_client in (rec_client, doc_client, bil_client, hr_client):
        r = allowed_client.get("/api/v1/admin/departments/?active_only=true&search=CARD")
        assert r.status_code == 200
        assert r.data["meta"]["pagination"]["count"] == 1
    assert pat_client.get("/api/v1/admin/departments/").status_code == 403
    assert hr_client.post("/api/v1/admin/departments/", {"code": "X", "name": "Y"}, format="json").status_code == 403

    # 3. Service Catalog: GET + POST + PATCH (service_code immutable)
    svc_post = admin_client.post(
        "/api/v1/admin/service-catalog/",
        {
            "service_code": "REG-OPD-CARD",
            "name": "OPD Card Registration",
            "service_category": "REGISTRATION",
            "department_id": dept_adm.id,
        },
        format="json",
    )
    assert svc_post.status_code == 201
    reg_svc_id = svc_post.data["data"]["id"]
    assert (
        admin_client.patch(
            f"/api/v1/admin/service-catalog/{reg_svc_id}/",
            {"service_code": "OTHER"},
            format="json",
        ).status_code
        == 400
    )
    assert (
        admin_client.patch(
            f"/api/v1/admin/service-catalog/{reg_svc_id}/",
            {"tax_code": "EXEMPT"},
            format="json",
        ).status_code
        == 200
    )
    assert (
        bil_client.get(
            f"/api/v1/admin/service-catalog/?department_id={dept_opd.id}"
        ).status_code
        == 200
    )
    assert (
        bil_client.get("/api/v1/admin/service-catalog/?department_id=not-uuid").status_code
        == 400
    )
    assert pat_client.get("/api/v1/admin/service-catalog/").status_code == 403

    # 4. Tariffs: GET / POST (R-01 only, R-16 403!) / PATCH / resolve (0.00 free vs 422 missing)
    # R-16 cannot write tariffs (R-01 only)
    assert (
        it_client.post(
            "/api/v1/admin/tariffs/",
            {
                "service_id": reg_svc_id,
                "payer_category": "SELF_PAY",
                "unit_price": "50.00",
                "effective_from": now.isoformat(),
            },
            format="json",
        ).status_code
        == 403
    )

    # Unconfigured tariff returns 422 TARIFF_NOT_CONFIGURED (never defaults to 0.00)
    missing_tariff = bil_client.get(
        "/api/v1/admin/tariffs/resolve/?service_code=REG-OPD-CARD&payer_category=SELF_PAY"
    )
    assert missing_tariff.status_code == 422
    assert missing_tariff.data["error"]["code"] == "TARIFF_NOT_CONFIGURED"

    # Negative unit_price fails 400
    assert (
        admin_client.post(
            "/api/v1/admin/tariffs/",
            {
                "service_id": reg_svc_id,
                "payer_category": "SELF_PAY",
                "unit_price": "-10.00",
                "effective_from": now.isoformat(),
            },
            format="json",
        ).status_code
        == 400
    )

    # Create explicit 0.00 free tariff -> resolves cleanly as "0.00" INR
    free_tariff = admin_client.post(
        "/api/v1/admin/tariffs/",
        {
            "service_id": reg_svc_id,
            "payer_category": "SELF_PAY",
            "unit_price": "0.00",
            "effective_from": (now - timedelta(days=1)).isoformat(),
        },
        format="json",
    )
    assert free_tariff.status_code == 201
    tariff_id = free_tariff.data["data"]["id"]

    resolved_free = bil_client.get(
        "/api/v1/admin/tariffs/resolve/?service_code=REG-OPD-CARD&payer_category=SELF_PAY"
    )
    assert resolved_free.status_code == 200
    assert resolved_free.data["data"]["unit_price"] == "0.00"
    assert resolved_free.data["data"]["currency"] == "INR"
    assert cash_client.get(
        "/api/v1/admin/tariffs/resolve/?service_code=REG-OPD-CARD"
    ).status_code == 200
    # R-05 allowed on GET /tariffs/ preview but DENIED 403 on /tariffs/resolve/
    assert rec_client.get("/api/v1/admin/tariffs/").status_code == 200
    assert (
        rec_client.get(
            "/api/v1/admin/tariffs/resolve/?service_code=REG-OPD-CARD"
        ).status_code
        == 403
    )
    assert doc_client.get("/api/v1/admin/tariffs/").status_code == 403
    assert pat_client.get("/api/v1/admin/tariffs/").status_code == 403

    # Patch tariff price to 50.00
    tariff_patch = admin_client.patch(
        f"/api/v1/admin/tariffs/{tariff_id}/",
        {"unit_price": "50.00"},
        format="json",
    )
    assert tariff_patch.status_code == 200
    assert tariff_patch.data["data"]["unit_price"] == "50.00"

    # Unknown service code -> 404
    assert (
        bil_client.get("/api/v1/admin/tariffs/resolve/?service_code=DOES-NOT-EXIST").status_code
        == 404
    )

    # 5. Document Sequences: GET / POST / PATCH (decrement/rollback blocked)
    assert it_client.get("/api/v1/admin/document-sequences/").status_code == 200
    assert bil_client.get("/api/v1/admin/document-sequences/").status_code == 403
    seq_post = admin_client.post(
        "/api/v1/admin/document-sequences/",
        {
            "document_type": "OT_BOOKING",
            "prefix": "OT",
            "financial_year": "2026-27",
            "current_value": 100,
            "padding_length": 6,
        },
        format="json",
    )
    assert seq_post.status_code == 201
    seq_id = seq_post.data["data"]["id"]
    # Decrement / rollback MUST fail 400
    assert (
        admin_client.patch(
            f"/api/v1/admin/document-sequences/{seq_id}/",
            {"current_value": 5},
            format="json",
        ).status_code
        == 400
    )
    seq_patch = it_client.patch(
        f"/api/v1/admin/document-sequences/{seq_id}/",
        {"prefix": "OTB", "padding_length": 7},
        format="json",
    )
    assert seq_patch.status_code == 200
    assert seq_patch.data["data"]["prefix"] == "OTB"
    assert seq_patch.data["data"]["padding_length"] == 7

    # 6. FR-IAM Catalog: R-01, R-15, R-16 allowed; R-05/R-03/R-10/R-14 403 + denied AuditEvent
    for iam_client in (admin_client, aud_client, it_client):
        roles_res = iam_client.get("/api/v1/iam/roles/?page_size=20")
        assert roles_res.status_code == 200
        assert roles_res.data["meta"]["pagination"]["count"] == 17
        perms_res = iam_client.get("/api/v1/iam/permissions/?module_code=FR-ADM")
        assert perms_res.status_code == 200
        assert perms_res.data["meta"]["pagination"]["count"] >= 5

    denied_before = AuditEvent.objects.filter(outcome=AuditOutcome.DENIED).count()
    for denied_client in (rec_client, doc_client, bil_client, pat_client):
        res_403 = denied_client.get("/api/v1/iam/roles/")
        assert res_403.status_code == 403
        assert res_403.data["error"]["code"] == "AUTH_PERMISSION_DENIED"
    assert AuditEvent.objects.filter(outcome=AuditOutcome.DENIED).count() >= denied_before + 4


@pytest.mark.db
@override_settings(DEBUG=True)
def test_cr05_r05_hospital_scope_and_r03_department_isolation(db):
    call_command("seed_demo")

    # Zero legacy DEPARTMENT bindings should remain for R-05 on FR-PAT / FR-APT / FR-QUE / FR-ADM
    assert (
        RolePermission.objects.filter(
            role__code="R-05",
            permission__module_code__in=["FR-PAT", "FR-APT", "FR-QUE", "FR-ADM"],
            scope_type=ScopeType.DEPARTMENT,
        ).count()
        == 0
    )

    rec_user = User.objects.get(username="demo.reception")
    rec_grant = active_grants_for_user(rec_user).filter(workspace__slug="reception").first()
    doc_user = User.objects.get(username="demo.doctor")
    doc_grant = active_grants_for_user(doc_user).filter(workspace__slug="doctor").first()

    dept_opd = Department.objects.get(code="OPD-GEN")
    dept_emer = Department.objects.get(code="EMER")

    # R-05 has HOSPITAL scope on PAT / APT / QUE across departments (e.g. OPD-GEN),
    # while still DENIED on FR-OPD, FR-BIL, FR-IAM, FR-PAY
    for mod, res, act in [
        ("FR-PAT", "patient", "view"),
        ("FR-PAT", "patient", "create"),
        ("FR-PAT", "patient", "update"),
        ("FR-APT", "appointment", "create"),
        ("FR-APT", "appointment", "cancel"),
        ("FR-QUE", "queue_token", "create"),
        ("FR-ADM", "master_data", "view"),
    ]:
        assert has_scoped_permission(
            rec_user,
            rec_grant,
            module_code=mod,
            resource_code=res,
            action=act,
            department_id=dept_opd.id,
        )

    for forbidden in [
        ("FR-OPD", "encounter", "create"),
        ("FR-BIL", "invoice", "create"),
        ("FR-IAM", "users", "administer_access"),
        ("FR-PAY", "payment", "create"),
    ]:
        assert not has_scoped_permission(
            rec_user,
            rec_grant,
            module_code=forbidden[0],
            resource_code=forbidden[1],
            action=forbidden[2],
            department_id=dept_opd.id,
        )

    # R-03 remains strictly DEPARTMENT scoped (allowed on OPD-GEN, denied on EMER)
    assert has_scoped_permission(
        doc_user,
        doc_grant,
        module_code="FR-OPD",
        resource_code="encounter",
        action="create",
        department_id=dept_opd.id,
    )
    assert not has_scoped_permission(
        doc_user,
        doc_grant,
        module_code="FR-OPD",
        resource_code="encounter",
        action="create",
        department_id=dept_emer.id,
    )


async def _drive_ws_session(
    path: str,
    *,
    headers: list[tuple[bytes, bytes]],
    query_string: bytes = b"",
    on_connected=None,
) -> tuple[bool, int | None, list[dict]]:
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
        "query_string": query_string,
        "headers": headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8000),
        "subprotocols": [],
    }
    task = asyncio.create_task(application(scope, receive, send))
    await asyncio.sleep(0.15)
    if on_connected is not None and accepted:
        await on_connected()
        await asyncio.sleep(0.25)
    await incoming.put({"type": "websocket.disconnect", "code": 1000})
    try:
        await asyncio.wait_for(task, timeout=2.5)
    except TimeoutError:
        task.cancel()
    return accepted, close_code, sent


@pytest.mark.django_db(transaction=True)
@override_settings(DEBUG=True)
def test_websocket_department_scope_zero_phi_and_mid_session_revocation(caplog):
    call_command("seed_demo")
    dept_opd = Department.objects.get(code="OPD-GEN")
    dept_emer = Department.objects.get(code="EMER")
    dept_bil = Department.objects.get(code="BIL")
    doc_user = User.objects.get(username="demo.doctor")
    bil_user = User.objects.get(username="demo.billing")

    now = timezone.now()
    SystemConfiguration.objects.update_or_create(
        config_key="queue.approved_counters",
        defaults={
            "config_value": {
                "*": ["Global Counter"],
                "OPD-GEN": ["Counter 1", "OPD Room 1"],
            },
            "effective_from": now - timedelta(hours=1),
            "is_active": True,
        },
    )

    demo_pw = _resolve_dev_password(settings.REPO_ROOT)
    doc_client = _login_client("demo.doctor", "doctor", password=demo_pw)
    doc_cookie = f"{settings.SESSION_COOKIE_NAME}={doc_client.cookies[settings.SESSION_COOKIE_NAME].value}".encode("ascii")
    doc_headers = [
        (b"host", b"127.0.0.1:8000"),
        (b"origin", b"http://127.0.0.1:8000"),
        (b"cookie", doc_cookie),
    ]

    rec_client = _login_client("demo.reception", "reception", password=demo_pw)
    rec_cookie = f"{settings.SESSION_COOKIE_NAME}={rec_client.cookies[settings.SESSION_COOKIE_NAME].value}".encode("ascii")
    rec_headers = [
        (b"host", b"127.0.0.1:8000"),
        (b"origin", b"http://127.0.0.1:8000"),
        (b"cookie", rec_cookie),
    ]

    bil_client = _login_client("demo.billing", "billing", password=demo_pw)
    bil_cookie = f"{settings.SESSION_COOKIE_NAME}={bil_client.cookies[settings.SESSION_COOKIE_NAME].value}".encode("ascii")
    bil_headers = [
        (b"host", b"127.0.0.1:8000"),
        (b"origin", b"http://127.0.0.1:8000"),
        (b"cookie", bil_cookie),
    ]

    logout_client = _login_client("demo.reception", "reception", password=demo_pw)
    logout_cookie = f"{settings.SESSION_COOKIE_NAME}={logout_client.cookies[settings.SESSION_COOKIE_NAME].value}".encode("ascii")
    logout_headers = [
        (b"host", b"127.0.0.1:8000"),
        (b"origin", b"http://127.0.0.1:8000"),
        (b"cookie", logout_cookie),
    ]

    exp_client = _login_client("demo.reception", "reception", password=demo_pw)
    exp_user = User.objects.get(username="demo.reception")
    exp_cookie = f"{settings.SESSION_COOKIE_NAME}={exp_client.cookies[settings.SESSION_COOKIE_NAME].value}".encode("ascii")
    exp_headers = [
        (b"host", b"127.0.0.1:8000"),
        (b"origin", b"http://127.0.0.1:8000"),
        (b"cookie", exp_cookie),
    ]
    connections.close_all()

    valid_envelope = {
        "event_id": str(uuid.uuid4()),
        "event_type": "queue.token.called",
        "schema_version": 1,
        "resource_type": "QueueToken",
        "resource_id": str(uuid.uuid4()),
        "version": 1,
        "occurred_at": now.isoformat(),
        "correlation_id": str(uuid.uuid4()),
        "department_id": str(dept_opd.id),
        "display_token": "Q-001",
        "status": "called",
        "counter_label": "OPD Room 1",
    }

    async def _run():
        # RV-A08.1: Invalid UUID or R-03 cross-department ?department_id= rejected with 4403
        acc_bad, code_bad, _ = await _drive_ws_session(
            "/ws/v1/workspace/doctor/",
            headers=doc_headers,
            query_string=b"department_id=not-a-uuid",
        )
        assert not acc_bad and code_bad == 4403

        acc_wrong_dept, code_wrong_dept, _ = await _drive_ws_session(
            "/ws/v1/workspace/doctor/",
            headers=doc_headers,
            query_string=f"department_id={dept_emer.id}".encode("ascii"),
        )
        assert not acc_wrong_dept and code_wrong_dept == 4403

        # RV-A08.2: R-10 Billing Executive has FR-ADM HOSPITAL reads + FR-BIL/FR-PAY DEPARTMENT scope.
        # Unrelated FR-ADM HOSPITAL permission MUST NOT elevate access to another department.
        acc_bil_cross, code_bil_cross, _ = await _drive_ws_session(
            "/ws/v1/workspace/billing/",
            headers=bil_headers,
            query_string=f"department_id={dept_opd.id}".encode("ascii"),
        )
        assert not acc_bil_cross and code_bil_cross == 4403

        acc_bil_own, _, bil_msgs = await _drive_ws_session(
            "/ws/v1/workspace/billing/",
            headers=bil_headers,
            query_string=f"department_id={dept_bil.id}".encode("ascii"),
        )
        assert acc_bil_own is True
        assert bil_msgs[0]["event_type"] == "workspace.ws.connected"

        # RV-A08.3: R-05 Receptionist preserves HOSPITAL scope for reception clinical queues
        acc_rec_opd, _, _ = await _drive_ws_session(
            "/ws/v1/workspace/reception/",
            headers=rec_headers,
            query_string=f"department_id={dept_opd.id}".encode("ascii"),
        )
        assert acc_rec_opd is True

        # RV-A08.4: Event tagged with another department_id is dropped even without ?department_id=
        layer = get_channel_layer()

        async def _send_billing_events():
            await layer.group_send(
                "workspace_billing",
                {
                    "type": "workspace_event",
                    "payload": {
                        "event_id": str(uuid.uuid4()),
                        "event_type": "billing.invoice.finalized",
                        "schema_version": 1,
                        "resource_type": "invoice",
                        "resource_id": str(uuid.uuid4()),
                        "version": 1,
                        "occurred_at": now.isoformat(),
                        "correlation_id": str(uuid.uuid4()),
                        "department_id": str(dept_opd.id),
                        "status": "final",
                    },
                },
            )
            await asyncio.sleep(0.1)
            await layer.group_send(
                "workspace_billing",
                {
                    "type": "workspace_event",
                    "payload": {
                        "event_id": str(uuid.uuid4()),
                        "event_type": "billing.invoice.finalized",
                        "schema_version": 1,
                        "resource_type": "invoice",
                        "resource_id": str(uuid.uuid4()),
                        "version": 1,
                        "occurred_at": now.isoformat(),
                        "correlation_id": str(uuid.uuid4()),
                        "department_id": str(dept_bil.id),
                        "status": "final",
                    },
                },
            )

        acc_bil_stream, _, bil_stream_msgs = await _drive_ws_session(
            "/ws/v1/workspace/billing/",
            headers=bil_headers,
            on_connected=_send_billing_events,
        )
        assert acc_bil_stream is True
        assert len(bil_stream_msgs) == 2
        assert bil_stream_msgs[1]["department_id"] == str(dept_bil.id)

        # RV-A04 + RV-A08.5: Strict envelope accepted, malformed/PHI rejected silently in logs,
        # and mid-session UserSession revocation closes socket 4403 on next event
        async def _send_doctor_events():
            await layer.group_send(
                "workspace_doctor",
                {"type": "workspace_event", "payload": valid_envelope},
            )
            # Malformed / disallowed payload MUST be dropped without reaching WS client or logs
            await layer.group_send(
                "workspace_doctor",
                {
                    "type": "workspace_event",
                    "payload": {
                        **valid_envelope,
                        "event_id": str(uuid.uuid4()),
                        "counter_label": "Global Counter",
                    },
                },
            )
            await layer.group_send(
                "workspace_doctor",
                {
                    "type": "workspace_event",
                    "payload": {
                        **valid_envelope,
                        "event_id": str(uuid.uuid4()),
                        "patient_name": "SYNTHETIC_PHI_NAME",
                        "counter_label": "Secret Counter John",
                    },
                },
            )
            await asyncio.sleep(0.15)
            await asyncio.to_thread(
                lambda: UserSession.objects.filter(
                    user=doc_user, revoked_at__isnull=True
                ).update(revoked_at=timezone.now(), revoked_reason="security_revoke")
            )
            await layer.group_send(
                "workspace_doctor",
                {
                    "type": "workspace_event",
                    "payload": {
                        **valid_envelope,
                        "event_id": str(uuid.uuid4()),
                        "event_type": "queue.token.recalled",
                    },
                },
            )

        with caplog.at_level(logging.WARNING, logger="nextcare.realtime"):
            acc_ok, code_after_revoke, msgs = await _drive_ws_session(
                "/ws/v1/workspace/doctor/",
                headers=doc_headers,
                query_string=f"department_id={dept_opd.id}".encode("ascii"),
                on_connected=_send_doctor_events,
            )
        assert acc_ok is True
        assert code_after_revoke == 4403
        assert len(msgs) == 2
        assert msgs[0]["event_type"] == "workspace.ws.connected"
        assert msgs[1]["event_type"] == "queue.token.called"
        assert msgs[1]["counter_label"] == "OPD Room 1"
        assert "SYNTHETIC_PHI_NAME" not in caplog.text
        assert "Secret Counter John" not in caplog.text

        # RV-A08.6: Logout triggers immediate force_disconnect 4401
        async def _trigger_logout():
            await asyncio.to_thread(
                lambda: logout_client.post(
                    "/api/v1/auth/logout/",
                    {},
                    format="json",
                    HTTP_X_CSRFTOKEN=logout_client.cookies["csrftoken"].value,
                )
            )

        acc_logout, code_logout, _ = await _drive_ws_session(
            "/ws/v1/workspace/reception/",
            headers=logout_headers,
            on_connected=_trigger_logout,
        )
        assert acc_logout is True
        assert code_logout == 4401

        # RV-A08.7: Mid-session WorkspaceGrant revocation & session expiry close with 4403
        async def _revoke_grant_and_send():
            await asyncio.to_thread(
                lambda: WorkspaceGrant.objects.filter(
                    user_role__user=bil_user,
                    workspace__slug="billing",
                    revoked_at__isnull=True,
                ).update(revoked_at=timezone.now())
            )
            await layer.group_send(
                "workspace_billing",
                {
                    "type": "workspace_event",
                    "payload": {
                        "event_id": str(uuid.uuid4()),
                        "event_type": "billing.invoice.finalized",
                        "schema_version": 1,
                        "resource_type": "invoice",
                        "resource_id": str(uuid.uuid4()),
                        "version": 1,
                        "occurred_at": timezone.now().isoformat(),
                        "correlation_id": str(uuid.uuid4()),
                    },
                },
            )

        acc_grant_rev, code_grant_rev, _ = await _drive_ws_session(
            "/ws/v1/workspace/billing/",
            headers=bil_headers,
            on_connected=_revoke_grant_and_send,
        )
        assert acc_grant_rev is True
        assert code_grant_rev == 4403

        async def _expire_session_and_send():
            await asyncio.to_thread(
                lambda: UserSession.objects.filter(
                    user=exp_user,
                    revoked_at__isnull=True,
                ).update(
                    expires_at=timezone.now() - timedelta(seconds=5)
                )
            )
            await layer.group_send(
                "workspace_reception",
                {
                    "type": "workspace_event",
                    "payload": {
                        **valid_envelope,
                        "event_id": str(uuid.uuid4()),
                    },
                },
            )

        acc_exp, code_exp, _ = await _drive_ws_session(
            "/ws/v1/workspace/reception/",
            headers=exp_headers,
            on_connected=_expire_session_and_send,
        )
        assert acc_exp is True
        assert code_exp == 4403

    async_to_sync(_run)()
    connections.close_all()


@pytest.mark.db
@override_settings(DEBUG=True)
def test_rv_a04_strict_realtime_envelope_validation(db):
    call_command("seed_demo")
    dept_opd = Department.objects.get(code="OPD-GEN")
    now = timezone.now()
    SystemConfiguration.objects.update_or_create(
        config_key="queue.approved_counters",
        defaults={
            "config_value": {"OPD-GEN": ["Counter 1"]},
            "effective_from": now - timedelta(hours=1),
            "is_active": True,
        },
    )

    valid = {
        "event_id": str(uuid.uuid4()),
        "event_type": "queue.token.called",
        "schema_version": 1,
        "resource_type": "QueueToken",
        "resource_id": str(uuid.uuid4()),
        "version": 1,
        "occurred_at": now.isoformat(),
        "correlation_id": str(uuid.uuid4()),
        "department_id": str(dept_opd.id),
        "display_token": "Q-101",
        "status": "called",
        "counter_label": "Counter 1",
    }
    assert validate_realtime_envelope(valid)["counter_label"] == "Counter 1"

    invalid_cases = [
        ("non_dict", ["not", "an", "object"]),
        ("extra_phi_key", {**valid, "patient_name": "Synthetic Patient"}),
        ("missing_required", {k: v for k, v in valid.items() if k != "correlation_id"}),
        ("nested_object", {**valid, "display_token": {"uhid": "NC-2026-001001"}}),
        ("nested_list", {**valid, "department_id": [str(dept_opd.id)]}),
        ("bool_schema_version", {**valid, "schema_version": True}),
        ("unapproved_event_type", {**valid, "event_type": "custom.unapproved.event"}),
        ("unapproved_resource", {**valid, "resource_type": "ClinicalNote"}),
        ("event_resource_mismatch", {**valid, "event_type": "appointment.status_changed"}),
        ("legacy_queue_status_rejected", {**valid, "status": "in_consultation"}),
        ("naive_timestamp", {**valid, "occurred_at": "2026-12-05T10:00:00"}),
        ("unknown_department", {**valid, "department_id": str(uuid.uuid4())}),
        ("pii_display_token", {**valid, "display_token": "JOHNPATIENT"}),
        ("unapproved_status", {**valid, "status": "Patient Name Leak"}),
        ("unapproved_counter", {**valid, "counter_label": "Arbitrary Room 99"}),
    ]
    for label, payload in invalid_cases:
        with pytest.raises(RealtimePayloadError, match=r".+"):
            validate_realtime_envelope(payload), f"Expected failure for {label}"


@pytest.mark.db
@override_settings(DEBUG=True)
def test_f3_counter_metadata_contract_and_regression_matrix(db, caplog):
    """Comprehensive F3-T01..F3-T14 regression covering DEF-05A-04 & DEF-05A-05."""
    import apps.common.realtime as realtime_module

    call_command("seed_demo")
    dept_opd = Department.objects.get(code="OPD-GEN")
    dept_emer = Department.objects.get(code="EMER")
    dept_rec = Department.objects.get(code="REC")
    now = timezone.now()

    # F3-T14: Removed resolver interface symbols must not exist on realtime module
    for removed_attr in (
        "_EXTRA_COUNTER_RESOLVERS",
        "register_counter_allowlist_resolver",
        "clear_counter_allowlist_resolvers",
        "CounterAllowlistResolver",
    ):
        assert not hasattr(realtime_module, removed_attr)

    # F3-T13: Seeded queue.approved_counters preserves existing administrator config
    SystemConfiguration.objects.filter(config_key="queue.approved_counters").update(
        config_value={
            "OPD-GEN": [
                "OPD Room 1",
                "ఓపీడీ గది 1",
                "Bad\tControl",
                " Trailing ",
            ],
            "EMER": "STR-NOT-A-LIST",
            "*" : ["Global Counter"],
            str(dept_rec.id): ["Reception Desk 1"],
        }
    )
    call_command("seed_demo")  # Must preserve admin-configured config_value unchanged
    cfg = SystemConfiguration.objects.get(config_key="queue.approved_counters")
    assert "*" in cfg.config_value  # Preserved untouched (never silently rewritten)

    base = {
        "event_id": str(uuid.uuid4()),
        "schema_version": 1,
        "resource_id": str(uuid.uuid4()),
        "version": 1,
        "occurred_at": now.isoformat(),
        "correlation_id": str(uuid.uuid4()),
    }

    # F3-T01 & F3-T09: Valid configured ASCII and printable Unicode counter in authorized active dept
    for valid_label in ("OPD Room 1", "ఓపీడీ గది 1"):
        res = validate_realtime_envelope(
            {
                **base,
                "department_id": str(dept_opd.id),
                "event_type": "queue.token.called",
                "resource_type": "queue_token",
                "display_token": "Q-OPD-001",
                "status": "called",
                "counter_label": valid_label,
            }
        )
        assert res["counter_label"] == valid_label

    # UUID key lookup preserved cleanly (F3-T01)
    res_rec = validate_realtime_envelope(
        {
            **base,
            "department_id": str(dept_rec.id),
            "event_type": "queue.token.called",
            "resource_type": "queue_token",
            "status": "called",
            "counter_label": "Reception Desk 1",
        }
    )
    assert res_rec["counter_label"] == "Reception Desk 1"

    # F3-T02: OPD-GEN label rejected for EMER
    with pytest.raises(RealtimePayloadError) as exc_t02:
        validate_realtime_envelope(
            {
                **base,
                "department_id": str(dept_emer.id),
                "event_type": "queue.token.called",
                "resource_type": "queue_token",
                "status": "called",
                "counter_label": "OPD Room 1",
            }
        )
    assert exc_t02.value.reason_code == "UNAPPROVED_COUNTER_LABEL"

    # F3-T03: "*" wildcard configuration never authorizes any label
    for target_dept in (dept_opd, dept_emer, dept_rec):
        with pytest.raises(RealtimePayloadError):
            validate_realtime_envelope(
                {
                    **base,
                    "department_id": str(target_dept.id),
                    "event_type": "queue.token.called",
                    "resource_type": "queue_token",
                    "status": "called",
                    "counter_label": "Global Counter",
                }
            )

    # F3-T04: Non-null counter_label with missing or null department_id rejected
    for missing_dept_payload in (
        {**base, "event_type": "queue.token.called", "resource_type": "queue_token", "counter_label": "OPD Room 1"},
        {**base, "department_id": None, "event_type": "queue.token.called", "resource_type": "queue_token", "counter_label": "OPD Room 1"},
    ):
        with pytest.raises(RealtimePayloadError):
            validate_realtime_envelope(missing_dept_payload)

    # F3-T05: Malformed, unknown, or inactive department rejected
    with pytest.raises(RealtimePayloadError):
        validate_realtime_envelope(
            {**base, "department_id": "not-a-uuid", "event_type": "queue.token.called", "resource_type": "queue_token", "counter_label": "OPD Room 1"}
        )
    with pytest.raises(RealtimePayloadError):
        validate_realtime_envelope(
            {**base, "department_id": str(uuid.uuid4()), "event_type": "queue.token.called", "resource_type": "queue_token", "counter_label": "OPD Room 1"}
        )
    dept_rec.is_active = False
    dept_rec.save(update_fields=["is_active"])
    with pytest.raises(RealtimePayloadError):
        validate_realtime_envelope(
            {**base, "department_id": str(dept_rec.id), "event_type": "queue.token.called", "resource_type": "queue_token", "counter_label": "Reception Desk 1"}
        )
    dept_rec.is_active = True
    dept_rec.save(update_fields=["is_active"])

    # F3-T07: Bare string configuration cannot authorize single characters ("S", "T", ...)
    with pytest.raises(RealtimePayloadError):
        validate_realtime_envelope(
            {**base, "department_id": str(dept_emer.id), "event_type": "queue.token.called", "resource_type": "queue_token", "counter_label": "S"}
        )

    # F3-T06: Missing / non-dict SystemConfiguration fails closed
    SystemConfiguration.objects.filter(config_key="queue.approved_counters").update(
        is_active=False
    )
    with pytest.raises(RealtimePayloadError):
        validate_realtime_envelope(
            {**base, "department_id": str(dept_opd.id), "event_type": "queue.token.called", "resource_type": "queue_token", "counter_label": "OPD Room 1"}
        )
    SystemConfiguration.objects.filter(config_key="queue.approved_counters").update(
        is_active=True
    )

    # F3-T08: Control chars, tabs, newlines, null bytes, leading/trailing spaces, >40 chars rejected (and never normalized!)
    for bad_counter in (
        "Bad\tControl",
        "Bad\nNewline",
        "Bad\x00Null",
        " Trailing ",
        " OPD Room 1 ",
        "OPD Room 1 ",
        "X" * 41,
        b"OPD Room 1",
    ):
        with pytest.raises(RealtimePayloadError):
            validate_realtime_envelope(
                {**base, "department_id": str(dept_opd.id), "event_type": "queue.token.called", "resource_type": "queue_token", "counter_label": bad_counter}
            )

    # F3-T10: Approved events without optional counter_label continue working cleanly
    assert (
        validate_realtime_envelope(
            {
                **base,
                "event_type": "queue.token.created",
                "resource_type": "queue_token",
                "status": "waiting",
                "counter_label": None,
            }
        )["counter_label"]
        is None
    )
    assert "counter_label" not in validate_realtime_envelope(
        {
            **base,
            "department_id": str(dept_opd.id),
            "event_type": "queue.token.started",
            "resource_type": "queue_token",
            "status": "in_service",
        }
    )

    # F3-T11: All 6 Sprint 1 queue events + all 8 appointment states remain valid
    queue_matrix = [
        ("queue.token.created", "waiting"),
        ("queue.token.called", "called"),
        ("queue.token.recalled", "recalled"),
        ("queue.token.started", "in_service"),
        ("queue.token.completed", "completed"),
        ("queue.token.skipped", "skipped"),
    ]
    for event_type, status_val in queue_matrix:
        for res_type in ("queue_token", "QueueToken"):
            validated = validate_realtime_envelope(
                {
                    **base,
                    "department_id": str(dept_opd.id),
                    "event_type": event_type,
                    "resource_type": res_type,
                    "display_token": "Q-OPD-001",
                    "status": status_val,
                }
            )
            assert validated["status"] == status_val

    for apt_status in (
        "requested",
        "confirmed",
        "checked_in",
        "waiting",
        "in_consultation",
        "completed",
        "cancelled",
        "no_show",
    ):
        assert (
            validate_realtime_envelope(
                {
                    **base,
                    "department_id": str(dept_opd.id),
                    "event_type": "appointment.status_changed",
                    "resource_type": "appointment",
                    "status": apt_status,
                }
            )["status"]
            == apt_status
        )

    # F3-T12: Producer-side emit_workspace_event rejects bad payloads before channel dispatch
    with pytest.raises(RealtimePayloadError):
        emit_workspace_event(
            "workspace_reception",
            {
                **base,
                "department_id": str(dept_opd.id),
                "event_type": "queue.token.called",
                "resource_type": "queue_token",
                "counter_label": "Arbitrary Secret Counter Patient",
            },
        )
    assert "Arbitrary Secret Counter Patient" not in caplog.text
