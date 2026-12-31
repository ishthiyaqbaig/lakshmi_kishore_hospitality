import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import Department, HospitalProfile
from apps.audit.models import AuditEvent
from apps.iam.models import (
    AccountState,
    BreakGlassEvent,
    BreakGlassEligibility,
    BreakGlassPolicy,
    Permission,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    UserSession,
    Workspace,
    WorkspaceGrant,
)
from apps.iam.services import active_break_glass_for_request
from apps.patients.models import Patient


@pytest.fixture
def break_glass_context(db):
    suffix = uuid.uuid4().hex[:10].upper()
    now = timezone.now()
    hospital = HospitalProfile.objects.create(
        hospital_code=f"BG-{suffix}", hospital_name="Break Glass Test Hospital"
    )
    department = Department.objects.create(
        hospital=hospital, code=f"OPD-{suffix}", name="General Medicine",
        is_clinical=True,
    )
    doctor_role, _ = Role.objects.get_or_create(
        code="R-03", defaults={"name": "Doctor"}
    )
    admin_role, _ = Role.objects.get_or_create(
        code="R-01", defaults={"name": "Hospital Administrator"}
    )
    doctor_ws, _ = Workspace.objects.get_or_create(
        slug="doctor", defaults={"portal_index": 3, "name": "Doctor", "audience": "staff", "requires_grant": True}
    )
    admin_ws, _ = Workspace.objects.get_or_create(
        slug="administration", defaults={"portal_index": 1, "name": "Administration", "audience": "staff", "requires_grant": True}
    )
    doctor = User.objects.create_user(
        username=f"bg.doctor.{suffix}", password="TestDoctor!Password1",
        first_name="Doctor", identity_type="staff", account_state=AccountState.ACTIVE,
        is_active=True,
    )
    doctor_assignment = UserRole.objects.create(
        user=doctor, role=doctor_role, department=department,
        valid_from=now - timedelta(hours=1), assigned_by=doctor, is_active=True,
    )
    doctor_grant = WorkspaceGrant.objects.create(
        user_role=doctor_assignment, workspace=doctor_ws,
        valid_from=now - timedelta(hours=1), approved_by=doctor,
    )
    patient = Patient.objects.create(
        hospital=hospital, uhid=f"BG-{suffix}", first_name="Synthetic",
        age_years_estimate=30, identity_status="verified",
    )
    policy = BreakGlassPolicy.objects.create(
        hospital=hospital, version=1, status="published", enabled=True,
        eligible_role_codes=["R-03"], duration_minutes=30,
        review_deadline_hours=24,
        allowed_record_categories=["allergies", "encounters"],
        allowed_actions=["read"], reauthentication_mode="password",
        cross_hospital_enabled=False,
    )
    client = APIClient()
    response = client.post(
        "/api/v1/auth/login/",
        {"username": doctor.username, "password": "TestDoctor!Password1", "workspace_slug": "doctor"},
        format="json",
    )
    assert response.status_code == 200
    session = doctor.sessions.order_by("-created_at").first()
    admin = User.objects.create_user(
        username=f"bg.admin.{suffix}", password="TestAdmin!Password1",
        first_name="Admin", identity_type="staff", account_state=AccountState.ACTIVE,
        is_active=True,
    )
    admin_assignment = UserRole.objects.create(
        user=admin, role=admin_role, department=department,
        valid_from=now - timedelta(hours=1), assigned_by=admin, is_active=True,
    )
    admin_grant = WorkspaceGrant.objects.create(
        user_role=admin_assignment, workspace=admin_ws,
        valid_from=now - timedelta(hours=1), approved_by=admin,
    )
    permission, _ = Permission.objects.get_or_create(
        module_code="FR-IAM", resource_code="users", action="administer_access"
    )
    RolePermission.objects.get_or_create(
        role=admin_role, permission=permission, scope_type=ScopeType.HOSPITAL
    )
    from apps.iam.break_glass_governance import BreakGlassGovernanceApproval
    from apps.emergency.models import EmergencyVisit, ErVisitStatus
    from apps.opd.models import Encounter, EncounterStatus
    from apps.iam.models import PermissionAction
    BreakGlassGovernanceApproval.objects.create(policy=policy, approved_by=admin, reason="Synthetic test approval")
    permission, _ = Permission.objects.get_or_create(module_code="FR-IAM", resource_code="break_glass", action="administer")
    RolePermission.objects.get_or_create(role=doctor_role, permission=permission, scope_type=ScopeType.DEPARTMENT)
    encounter = Encounter.objects.create(encounter_number="BG-ENC-" + suffix, patient=patient,
        department=department, status=EncounterStatus.IN_PROGRESS, created_by=doctor)
    EmergencyVisit.objects.create(visit_number="BG-ER-" + suffix, hospital=hospital, department=department,
        patient=patient, encounter=encounter, chief_complaint="Synthetic emergency",
        status=ErVisitStatus.REGISTERED, created_by=doctor, updated_by=doctor)
    for action in ("view", "administer_access"):
        permission, _ = Permission.objects.get_or_create(module_code="FR-IAM", resource_code="break_glass_eligibility", action=action)
        RolePermission.objects.get_or_create(role=admin_role, permission=permission, scope_type=ScopeType.HOSPITAL)
    BreakGlassEligibility.objects.create(user_role=doctor_assignment, granted_by=admin)
    return {
        "client": client, "hospital": hospital, "department": department,
        "doctor": doctor, "doctor_grant": doctor_grant, "session": session,
        "patient": patient, "policy": policy, "admin": admin,
        "admin_grant": admin_grant,
    }


@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=True)
def test_doctor_grant_snapshots_policy_and_enforces_read_category(break_glass_context):
    fx = break_glass_context
    response = fx["client"].post(
        "/api/v1/iam/break-glass/grants/",
        {
            "patient_id": str(fx["patient"].id),
            "reason_code": "life_threatening_emergency",
            "reason_text": "Patient cannot provide their current allergy history.",
            "step_up_password": "TestDoctor!Password1",
            "confirm_emergency_need": True,
        },
        format="json",
    )
    assert response.status_code == 201
    event = BreakGlassEvent.objects.get(id=response.json()["data"]["id"])
    assert event.workspace_grant_id == fx["doctor_grant"].id
    assert event.policy_id == fx["policy"].id
    assert event.policy_version == 1
    assert event.allowed_record_categories == ["allergies", "encounters"]
    assert event.allowed_actions == ["read"]
    assert event.activation_audit_id
    assert AuditEvent.objects.filter(id=event.activation_audit_id).exists()
    history = fx["client"].get("/api/v1/iam/break-glass/grants/mine/")
    events = fx["client"].get(f"/api/v1/iam/break-glass/grants/{event.id}/events/")
    assert history.status_code == 200 and any(row["id"] == str(event.id) for row in history.json()["data"])
    assert events.status_code == 200
    assert any(row["action"] == "break_glass.activated" for row in events.json()["data"])
    event.allowed_record_categories = ["documents"]
    with pytest.raises(ValueError, match="authorization snapshots are immutable"):
        event.save()
    event.refresh_from_db()

    # A later policy edit cannot expand the already-created grant snapshot.
    BreakGlassPolicy.objects.filter(id=fx["policy"].id).update(
        allowed_record_categories=["demographics", "allergies", "encounters", "documents"]
    )
    request = SimpleNamespace(user=fx["doctor"], auth=fx["session"], method="GET", META={})
    assert active_break_glass_for_request(
        request, patient_id=fx["patient"].id, hospital_id=fx["hospital"].id,
        record_categories=("allergies",), action="read",
    ) == event
    assert active_break_glass_for_request(
        request, patient_id=fx["patient"].id, hospital_id=fx["hospital"].id,
        record_categories=("documents",), action="read",
    ) is None
    assert active_break_glass_for_request(
        request, patient_id=uuid.uuid4(), hospital_id=fx["hospital"].id,
        record_categories=("allergies",), action="read",
    ) is None
    assert active_break_glass_for_request(
        request, patient_id=fx["patient"].id, hospital_id=uuid.uuid4(),
        record_categories=("allergies",), action="read",
    ) is None
    other_session = UserSession.objects.create(
        user=fx["doctor"], session_hash=uuid.uuid4().hex,
        active_grant=fx["doctor_grant"], expires_at=timezone.now() + timedelta(hours=1),
    )
    request.auth = other_session
    assert active_break_glass_for_request(
        request, patient_id=fx["patient"].id, hospital_id=fx["hospital"].id,
        record_categories=("allergies",), action="read",
    ) is None
    assert active_break_glass_for_request(
        request, patient_id=fx["patient"].id, hospital_id=fx["hospital"].id,
        record_categories=("allergies",), action="write",
    ) is None
    assert active_break_glass_for_request(
        request, patient_id=fx["patient"].id, hospital_id=fx["hospital"].id,
        record_categories=("unmapped_route",), action="read",
    ) is None
    request.auth = fx["session"]
    request.method = "POST"
    assert active_break_glass_for_request(
        request, patient_id=fx["patient"].id, hospital_id=fx["hospital"].id,
        record_categories=("allergies",), action="read",
    ) is None


@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=True)
def test_expiry_is_enforced_and_audited_once(break_glass_context):
    fx = break_glass_context
    response = fx["client"].post(
        "/api/v1/iam/break-glass/grants/",
        {
            "patient_id": str(fx["patient"].id),
            "reason_code": "life_threatening_emergency",
            "reason_text": "Patient cannot provide their current allergy history.",
            "step_up_password": "TestDoctor!Password1",
            "confirm_emergency_need": True,
        },
        format="json",
    )
    event = BreakGlassEvent.objects.get(id=response.json()["data"]["id"])
    BreakGlassEvent.objects.filter(id=event.id).update(expires_at=timezone.now() - timedelta(seconds=1))
    request = SimpleNamespace(user=fx["doctor"], auth=fx["session"], method="GET", META={})
    assert active_break_glass_for_request(
        request, patient_id=fx["patient"].id, hospital_id=fx["hospital"].id,
        record_categories=("allergies",), action="read",
    ) is None
    event.refresh_from_db()
    assert event.expiry_audit_id
    assert AuditEvent.objects.filter(id=event.expiry_audit_id, action="break_glass.expired").exists()


@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=False)
def test_break_glass_is_disabled_by_default_and_does_not_activate(break_glass_context):
    fx = break_glass_context
    response = fx["client"].post(
        "/api/v1/iam/break-glass/grants/",
        {
            "patient_id": str(fx["patient"].id),
            "reason_code": "life_threatening_emergency",
            "reason_text": "Patient cannot provide their current allergy history.",
            "step_up_password": "TestDoctor!Password1",
            "confirm_emergency_need": True,
        },
        format="json",
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "BREAK_GLASS_DISABLED"
    assert not BreakGlassEvent.objects.filter(user=fx["doctor"]).exists()


@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=True)
def test_activation_requires_enabled_policy_and_nonempty_justification(break_glass_context):
    fx = break_glass_context
    payload = {
        "patient_id": str(fx["patient"].id),
        "reason_code": "life_threatening_emergency",
        "reason_text": "Patient cannot provide their current allergy history.",
        "step_up_password": "TestDoctor!Password1",
        "confirm_emergency_need": True,
    }
    fx["policy"].enabled = False
    fx["policy"].save(update_fields=["enabled"])
    assert fx["client"].post(
        "/api/v1/iam/break-glass/grants/", payload, format="json"
    ).status_code == 403
    fx["policy"].enabled = True
    fx["policy"].save(update_fields=["enabled"])
    payload["reason_text"] = "          "
    assert fx["client"].post(
        "/api/v1/iam/break-glass/grants/", payload, format="json"
    ).status_code == 400
    assert not BreakGlassEvent.objects.filter(user=fx["doctor"]).exists()


@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=True)
def test_activation_rejects_wrong_role_missing_grant_and_inactive_session(break_glass_context):
    fx = break_glass_context
    payload = {
        "patient_id": str(fx["patient"].id),
        "reason_code": "life_threatening_emergency",
        "reason_text": "Patient cannot provide their current allergy history.",
        "step_up_password": "TestDoctor!Password1",
        "confirm_emergency_need": True,
    }
    r04, _ = Role.objects.get_or_create(code="R-04", defaults={"name": "Nurse"})
    UserRole.objects.filter(id=fx["doctor_grant"].user_role_id).update(role=r04)
    assert fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json").status_code == 403
    UserRole.objects.filter(id=fx["doctor_grant"].user_role_id).update(role=fx["doctor_grant"].user_role.role)
    WorkspaceGrant.objects.filter(id=fx["doctor_grant"].id).update(revoked_at=timezone.now())
    # Revoked grants now invalidate the session at authentication time.
    assert fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json").status_code == 401

    # A revoked or expired tracked session is rejected by authentication before grant creation.
    fx["doctor_grant"].refresh_from_db()
    WorkspaceGrant.objects.filter(id=fx["doctor_grant"].id).update(revoked_at=None)
    UserSession.objects.filter(id=fx["session"].id).update(revoked_at=timezone.now())
    assert fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json").status_code == 401
    assert not BreakGlassEvent.objects.filter(user=fx["doctor"]).exists()


@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=True)
def test_reception_r05_cannot_activate_doctor_break_glass_grant(break_glass_context):
    fx = break_glass_context
    reception_role, _ = Role.objects.get_or_create(code="R-05", defaults={"name": "Reception"})
    reception_workspace, _ = Workspace.objects.get_or_create(
        slug="reception",
        defaults={"portal_index": 5, "name": "Reception", "audience": "staff", "requires_grant": True},
    )
    receptionist = User.objects.create_user(
        username=f"bg.reception.{uuid.uuid4().hex[:10]}",
        password="TestReception!Password1",
        first_name="Reception",
        identity_type="staff",
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    assignment = UserRole.objects.create(
        user=receptionist,
        role=reception_role,
        department=fx["department"],
        valid_from=timezone.now() - timedelta(hours=1),
        assigned_by=receptionist,
        is_active=True,
    )
    WorkspaceGrant.objects.create(
        user_role=assignment,
        workspace=reception_workspace,
        valid_from=timezone.now() - timedelta(hours=1),
        approved_by=receptionist,
    )
    client = APIClient()
    login = client.post(
        "/api/v1/auth/login/",
        {"username": receptionist.username, "password": "TestReception!Password1", "workspace_slug": "reception"},
        format="json",
    )
    assert login.status_code == 200
    response = client.post(
        "/api/v1/iam/break-glass/grants/",
        {
            "patient_id": str(fx["patient"].id),
            "reason_code": "life_threatening_emergency",
            "reason_text": "Patient cannot provide their current allergy history.",
            "step_up_password": "TestReception!Password1",
            "confirm_emergency_need": True,
        },
        format="json",
    )
    assert response.status_code == 403
    assert not BreakGlassEvent.objects.filter(user=receptionist).exists()


@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=True)
def test_activation_rejects_policy_without_r03_supported_reauth_or_same_hospital_patient(break_glass_context):
    fx = break_glass_context
    payload = {
        "patient_id": str(fx["patient"].id),
        "reason_code": "life_threatening_emergency",
        "reason_text": "Patient cannot provide their current allergy history.",
        "step_up_password": "TestDoctor!Password1",
        "confirm_emergency_need": True,
    }
    fx["policy"].eligible_role_codes = ["R-04"]
    fx["policy"].save(update_fields=["eligible_role_codes"])
    assert fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json").status_code == 403
    fx["policy"].eligible_role_codes = ["R-03"]
    fx["policy"].reauthentication_mode = "totp"
    fx["policy"].save(update_fields=["eligible_role_codes", "reauthentication_mode"])
    assert fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json").status_code == 403
    fx["policy"].reauthentication_mode = "password"
    fx["policy"].save(update_fields=["reauthentication_mode"])
    other_hospital = HospitalProfile.objects.create(
        hospital_code=f"BG-OTHER-{uuid.uuid4().hex[:8].upper()}",
        hospital_name="Other Synthetic Hospital",
    )
    other_patient = Patient.objects.create(
        hospital=other_hospital, uhid=f"BG-OTHER-{uuid.uuid4().hex[:8].upper()}",
        first_name="Synthetic", age_years_estimate=40,
    )
    payload["patient_id"] = str(other_patient.id)
    assert fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json").status_code == 403
    assert not BreakGlassEvent.objects.filter(user=fx["doctor"]).exists()


@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=True)
def test_duplicate_grant_is_rejected_and_own_grant_can_be_ended(break_glass_context):
    fx = break_glass_context
    payload = {
        "patient_id": str(fx["patient"].id),
        "reason_code": "life_threatening_emergency",
        "reason_text": "Patient cannot provide their current allergy history.",
        "step_up_password": "TestDoctor!Password1",
        "confirm_emergency_need": True,
    }
    first = fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json")
    duplicate = fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json")
    assert first.status_code == 201
    assert duplicate.status_code == 403
    end = fx["client"].post(
        f"/api/v1/iam/break-glass/grants/{first.json()['data']['id']}/end/",
        {"reason": "patient_care_handoff"}, format="json",
    )
    assert end.status_code == 200
    event = BreakGlassEvent.objects.get(id=first.json()["data"]["id"])
    assert event.ended_at is not None
    assert event.end_audit_id


@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=True)
def test_admin_revoke_stays_closed_until_grant_specific_permission_is_approved(break_glass_context):
    fx = break_glass_context
    response = fx["client"].post(
        "/api/v1/iam/break-glass/grants/",
        {
            "patient_id": str(fx["patient"].id),
            "reason_code": "life_threatening_emergency",
            "reason_text": "Patient cannot provide their current allergy history.",
            "step_up_password": "TestDoctor!Password1",
            "confirm_emergency_need": True,
        },
        format="json",
    )
    event_id = response.json()["data"]["id"]
    admin_client = APIClient()
    admin_login = admin_client.post(
        "/api/v1/auth/login/",
        {"username": fx["admin"].username, "password": "TestAdmin!Password1", "workspace_slug": "administration"},
        format="json",
    )
    assert admin_login.status_code == 200
    revoke = admin_client.post(
        f"/api/v1/iam/break-glass/grants/{event_id}/revoke/",
        {"reason": "security_concern"},
        format="json",
    )
    assert revoke.status_code == 403
    assert revoke.json()["error"]["code"] == "BREAK_GLASS_ADMIN_PERMISSION_NOT_APPROVED"
    event = BreakGlassEvent.objects.get(id=event_id)
    assert event.revoked_at is None
    assert AuditEvent.objects.filter(
        actor_user=fx["admin"], action="break_glass.revocation_denied",
        outcome="denied",
    ).exists()


@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=True)
def test_individual_eligibility_revocation_denies_activation_and_existing_reads(break_glass_context):
    fx = break_glass_context
    payload = {"patient_id": str(fx["patient"].id), "reason_code": "life_threatening_emergency",
        "reason_text": "Synthetic emergency justification", "step_up_password": "TestDoctor!Password1",
        "confirm_emergency_need": True}
    response = fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json")
    assert response.status_code == 201
    admin = APIClient()
    assert admin.post("/api/v1/auth/login/", {"username": fx["admin"].username,
        "password": "TestAdmin!Password1", "workspace_slug": "administration"}, format="json").status_code == 200
    assignment_id = fx["doctor_grant"].user_role_id
    url = f"/api/v1/iam/users/{fx['doctor'].id}/roles/{assignment_id}/break-glass-eligibility/"
    assert admin.delete(url, {"reason": "Synthetic revocation"}, format="json").status_code == 200
    request = SimpleNamespace(user=fx["doctor"], auth=fx["session"], method="GET", META={})
    assert active_break_glass_for_request(request, patient_id=fx["patient"].id,
        hospital_id=fx["hospital"].id, record_categories=("allergies",)) is None
    assert fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json").status_code == 403
    assert AuditEvent.objects.filter(action="break_glass.activation_denied").exists()


@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=True, NEXTCARE_ENABLE_BREAK_GLASS_ADMIN_ACCESS=True)
def test_oversight_requires_separate_permissions_and_hospital_scope(break_glass_context):
    fx = break_glass_context
    payload = {"patient_id": str(fx["patient"].id), "reason_code": "life_threatening_emergency",
        "reason_text": "Synthetic emergency justification", "step_up_password": "TestDoctor!Password1",
        "confirm_emergency_need": True}
    activated = fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json")
    assert activated.status_code == 201
    event_id = activated.json()["data"]["id"]
    admin = APIClient()
    assert admin.post("/api/v1/auth/login/", {"username": fx["admin"].username,
        "password": "TestAdmin!Password1", "workspace_slug": "administration"}, format="json").status_code == 200
    active = "/api/v1/iam/break-glass/grants/active/"
    revoke = f"/api/v1/iam/break-glass/grants/{event_id}/revoke/"
    history = f"/api/v1/iam/break-glass/grants/{event_id}/events/"
    assert admin.get(active).status_code == 403
    assert admin.post(revoke, {"reason": "security_concern"}, format="json").status_code == 403
    role = fx["admin_grant"].user_role.role
    for resource, action in (("break_glass_grant", "view"), ("break_glass_grant", "cancel"),
                             ("break_glass_event_history", "view")):
        permission, _ = Permission.objects.get_or_create(module_code="FR-IAM", resource_code=resource, action=action)
        RolePermission.objects.get_or_create(role=role, permission=permission, scope_type=ScopeType.HOSPITAL)
    assert admin.get(active).status_code == 200
    assert event_id in {row["id"] for row in admin.get(active).json()["data"]}
    assert admin.get(history).status_code == 200
    from apps.iam.break_glass_governance import BreakGlassGovernanceApproval
    decision = BreakGlassGovernanceApproval.objects.get(policy=fx["policy"])
    decision.revoked_at = timezone.now()
    decision.save(update_fields=["revoked_at"])
    assert admin.get(active).status_code == 403
    assert admin.post(revoke, {"reason": "security_concern"}, format="json").status_code == 403
    decision.revoked_at = None
    decision.save(update_fields=["revoked_at"])
    foreign = HospitalProfile.objects.create(hospital_code="BG-FOREIGN-" + uuid.uuid4().hex[:8],
        hospital_name="Synthetic foreign")
    original = BreakGlassEvent.objects.get(id=event_id)
    original.pk = uuid.uuid4()
    original.hospital = foreign
    original.save(force_insert=True)
    assert admin.get(f"/api/v1/iam/break-glass/grants/{original.id}/events/").status_code == 404
    assert admin.post(f"/api/v1/iam/break-glass/grants/{original.id}/revoke/",
        {"reason": "security_concern"}, format="json").status_code == 404
    assert admin.post(revoke, {"reason": "security_concern"}, format="json").status_code == 200
    assert BreakGlassEvent.objects.get(id=event_id).revoked_at is not None
    assert AuditEvent.objects.filter(action="break_glass.revoked", resource_id=event_id).exists()

@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=True, NEXTCARE_ENABLE_BREAK_GLASS_ADMIN_ACCESS=True)
def test_governance_gate_role_only_and_permission_revocation(break_glass_context):
    fx = break_glass_context
    from apps.iam.break_glass_governance import BreakGlassGovernanceApproval
    payload = {"patient_id": str(fx["patient"].id), "reason_code": "life_threatening_emergency",
        "reason_text": "Synthetic emergency justification", "step_up_password": "TestDoctor!Password1",
        "confirm_emergency_need": True}
    approval = BreakGlassGovernanceApproval.objects.get(policy=fx["policy"])
    approval.revoked_at = timezone.now()
    approval.save(update_fields=["revoked_at"])
    assert fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json").status_code == 403
    approval.revoked_at = None
    approval.save(update_fields=["revoked_at"])
    eligibility = BreakGlassEligibility.objects.get(user_role=fx["doctor_grant"].user_role)
    eligibility.revoked_at = timezone.now()
    eligibility.save(update_fields=["revoked_at"])
    assert fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json").status_code == 403
    eligibility.revoked_at = None
    eligibility.save(update_fields=["revoked_at"])
    activated = fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json")
    assert activated.status_code == 201
    event_id = activated.json()["data"]["id"]
    request = SimpleNamespace(user=fx["doctor"], auth=fx["session"], method="GET", META={})
    assert active_break_glass_for_request(request, patient_id=fx["patient"].id,
        hospital_id=fx["hospital"].id, record_categories=("financial",)) is None
    assert active_break_glass_for_request(request, patient_id=uuid.uuid4(),
        hospital_id=fx["hospital"].id, record_categories=("allergies",)) is None
    revoked = fx["client"].post(f"/api/v1/iam/break-glass/grants/{event_id}/revoke/",
        {"reason": "access_no_longer_needed"}, format="json")
    assert revoked.status_code == 200
    assert fx["client"].post(f"/api/v1/iam/break-glass/grants/{event_id}/revoke/",
        {"reason": "access_no_longer_needed"}, format="json").status_code == 200
    assert active_break_glass_for_request(request, patient_id=fx["patient"].id,
        hospital_id=fx["hospital"].id, record_categories=("allergies",)) is None


@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=True, NEXTCARE_ENABLE_BREAK_GLASS_ADMIN_ACCESS=True)
def test_clinical_governance_and_review_require_distinct_permissions(break_glass_context):
    fx = break_glass_context
    admin = APIClient()
    assert admin.post("/api/v1/auth/login/", {"username": fx["admin"].username,
        "password": "TestAdmin!Password1", "workspace_slug": "administration"}, format="json").status_code == 200
    policy = BreakGlassPolicy.objects.create(hospital=fx["hospital"], version=2, status="approved",
        enabled=True, eligible_role_codes=["R-03"], duration_minutes=30, review_deadline_hours=24,
        allowed_record_categories=["allergies"], allowed_actions=["read"], approved_by=fx["doctor"])
    path = f"/api/v1/iam/break-glass/policies/{policy.id}/"
    assert admin.post(path + "publish/").status_code == 403
    assert admin.post(path + "governance/", {"reason": "Synthetic review"}, format="json").status_code == 403
    role = fx["admin_grant"].user_role.role
    for resource, action in (("break_glass_governance", "view"), ("break_glass_governance", "approve")):
        permission, _ = Permission.objects.get_or_create(module_code="FR-IAM", resource_code=resource, action=action)
        RolePermission.objects.get_or_create(role=role, permission=permission, scope_type=ScopeType.HOSPITAL)
    assert admin.post(path + "governance/", {"reason": "Synthetic review"}, format="json").status_code == 201
    assert admin.post(path + "publish/").status_code == 200
    assert admin.post(f"/api/v1/iam/break-glass/grants/{uuid.uuid4()}/review/",
        {"outcome": "valid"}, format="json").status_code == 403

@pytest.mark.django_db
@override_settings(NEXTCARE_ENABLE_BREAK_GLASS=True, NEXTCARE_ENABLE_BREAK_GLASS_ADMIN_ACCESS=True)
def test_review_is_separate_and_general_audit_cannot_read_grant_history(break_glass_context):
    fx = break_glass_context
    payload = {"patient_id": str(fx["patient"].id), "reason_code": "life_threatening_emergency",
        "reason_text": "Synthetic emergency justification", "step_up_password": "TestDoctor!Password1",
        "confirm_emergency_need": True}
    response = fx["client"].post("/api/v1/iam/break-glass/grants/", payload, format="json")
    assert response.status_code == 201
    event_id = response.json()["data"]["id"]
    admin = APIClient()
    assert admin.post("/api/v1/auth/login/", {"username": fx["admin"].username,
        "password": "TestAdmin!Password1", "workspace_slug": "administration"}, format="json").status_code == 200
    review = f"/api/v1/iam/break-glass/grants/{event_id}/review/"
    assert admin.post(review, {"outcome": "valid"}, format="json").status_code == 403
    role = fx["admin_grant"].user_role.role
    for module, resource, action in (("FR-IAM", "break_glass_review", "approve"), ("FR-SYS", "audit", "view")):
        permission, _ = Permission.objects.get_or_create(module_code=module, resource_code=resource, action=action)
        RolePermission.objects.get_or_create(role=role, permission=permission, scope_type=ScopeType.HOSPITAL)
    assert admin.post(review, {"outcome": "valid"}, format="json").status_code == 200
    assert admin.post(review, {"outcome": "valid"}, format="json").status_code == 409
    event = BreakGlassEvent.objects.get(id=event_id)
    assert event.reviewed_by_id == fx["admin"].id and event.reviewed_at
    assert AuditEvent.objects.filter(action="break_glass.reviewed", resource_id=event_id).exists()
    audit = admin.get("/api/v1/audit/events/", {"action": "break_glass"})
    assert audit.status_code == 200 and audit.json()["data"] == []
    assert admin.get(f"/api/v1/iam/break-glass/grants/{event_id}/events/").status_code == 404
