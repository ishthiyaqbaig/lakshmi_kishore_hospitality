import uuid

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import Department, HospitalProfile, Specialization
from apps.appointments.models import DoctorProfile
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent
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
from apps.opd.models import Encounter, EncounterStatus
from apps.opd.tests import _grant_opd_permissions
from apps.patients.models import IdentityStatus, Patient, PatientType

from .models import BloodRequest
from .views import BloodRequestInput


def _bbk_perm():
    perm, _ = Permission.objects.get_or_create(
        module_code="FR-BBK",
        resource_code="blood_request",
        action=PermissionAction.VIEW,
        defaults={"description": "View hospital blood bank request queue"},
    )
    return perm


def _bbk_workspace():
    ws, _ = Workspace.objects.get_or_create(
        slug="blood-bank",
        defaults={"portal_index": 12, "name": "Blood Bank", "requires_grant": True},
    )
    return ws


def _provision_bbk_actor(
    *,
    username: str,
    role_code: str,
    role_name: str,
    approver: User,
    department: Department | None = None,
    scope_type: str | None = ScopeType.HOSPITAL,
    grant_bbk_perm: bool = True,
    revoked: bool = False,
):
    now = timezone.now()
    user, _ = User.objects.get_or_create(
        username=username,
        defaults={
            "first_name": username,
            "last_name": "Test",
            "identity_type": IdentityType.STAFF,
            "account_state": AccountState.ACTIVE,
            "is_active": True,
        },
    )
    role, _ = Role.objects.get_or_create(code=role_code, defaults={"name": role_name})
    if grant_bbk_perm and scope_type is not None:
        RolePermission.objects.get_or_create(
            role=role,
            permission=_bbk_perm(),
            scope_type=scope_type,
        )
    user_role = UserRole.objects.create(
        user=user,
        role=role,
        department=department,
        valid_from=now,
        assigned_by=approver,
        is_active=True,
    )
    grant = WorkspaceGrant.objects.create(
        user_role=user_role,
        workspace=_bbk_workspace(),
        valid_from=now,
        approved_by=approver,
        revoked_at=now if revoked else None,
    )
    client = APIClient()
    _attach_session(client, user, grant)
    return user, grant, client


def test_invalid_intake_rejects_nonpositive_overmax_and_blank_inputs():
    base = {
        "component": "Packed red cells",
        "quantity": 1,
        "indication": "Synthetic anemia referral",
        "priority": "routine",
        "submission_id": uuid.uuid4(),
    }
    for bad in (
        {**base, "quantity": 0},
        {**base, "quantity": -2},
        {**base, "quantity": 32768},
        {**base, "component": "   "},
        {**base, "indication": "\t\n"},
        {**base, "priority": "stat"},
    ):
        serializer = BloodRequestInput(data=bad)
        assert not serializer.is_valid(), f"Expected rejection for {bad}"


def test_anonymous_queue_access_denied():
    assert APIClient().get("/api/v1/blood-bank/requests/").status_code in (401, 403)


@pytest.mark.django_db
def test_assigned_doctor_intake_replay_audit_and_validation_guards():
    fixtures = seed_appointment_fixtures()
    _grant_opd_permissions()
    encounter = Encounter.objects.create(
        encounter_number="ENC-BBK-TEST",
        patient=fixtures["patient_1"],
        doctor=fixtures["doc_profile_1"],
        department=fixtures["opd_dept"],
        created_by=fixtures["doc_user_1"],
        status=EncounterStatus.IN_PROGRESS,
    )
    completed_encounter = Encounter.objects.create(
        encounter_number="ENC-BBK-CLOSED",
        patient=fixtures["patient_1"],
        doctor=fixtures["doc_profile_1"],
        department=fixtures["opd_dept"],
        created_by=fixtures["doc_user_1"],
        status=EncounterStatus.COMPLETED,
    )
    doctor = APIClient()
    _attach_session(doctor, fixtures["doc_user_1"], fixtures["doc1_grant"])
    peer = APIClient()
    _attach_session(peer, fixtures["doc_user_2"], fixtures["doc2_grant"])

    path = f"/api/v1/blood-bank/encounters/{encounter.id}/requests/"
    sub_id = str(uuid.uuid4())
    data = {
        "component": "Packed red cells",
        "quantity": 1,
        "indication": "Synthetic referral",
        "priority": "routine",
        "submission_id": sub_id,
    }

    assert peer.post(path, data, format="json").status_code in (403, 404)
    assert doctor.get(f"/api/v1/blood-bank/encounters/{uuid.uuid4()}/requests/").status_code == 404
    assert doctor.post("/api/v1/blood-bank/encounters/not-a-uuid/requests/", data, format="json").status_code == 404
    assert (
        doctor.post(
            f"/api/v1/blood-bank/encounters/{completed_encounter.id}/requests/",
            {**data, "submission_id": str(uuid.uuid4())},
            format="json",
        ).status_code
        == 409
    )

    first = doctor.post(path, data, format="json")
    assert first.status_code == 201, first.data
    replay = doctor.post(path, data, format="json")
    assert replay.status_code == 200
    assert first.data["data"]["id"] == replay.data["data"]["id"]
    assert first.data["data"]["status"] == "pending_review"
    assert doctor.post(path, {**data, "quantity": 2}, format="json").status_code == 409
    assert BloodRequest.objects.count() == 1
    assert AuditEvent.objects.filter(
        action="bbk.request.created",
        module_code="FR-BBK",
        resource_type="BloodRequest",
        resource_id=first.data["data"]["id"],
    ).exists()

    urgent_res = doctor.post(
        path,
        {
            "component": "Fresh frozen plasma",
            "quantity": 2,
            "indication": "Acute bleed risk",
            "priority": "urgent",
            "submission_id": str(uuid.uuid4()),
        },
        format="json",
    )
    assert urgent_res.status_code == 201
    filtered = doctor.get(f"{path}?priority=urgent&search=plasma")
    assert filtered.status_code == 200
    assert filtered.data["meta"]["pagination"]["count"] == 1
    assert doctor.get(f"{path}?priority=invalid").status_code == 400


@pytest.mark.django_db
def test_blood_bank_queue_authorization_filtering_and_hospital_isolation():
    fixtures = seed_appointment_fixtures()
    # Ensure a clean single-hospital precondition even when --reuse-db carries prior rows;
    # pytest-django rolls back this update at test teardown.
    HospitalProfile.objects.exclude(id=fixtures["hospital"].id).update(is_active=False)
    _grant_opd_permissions()
    approver = fixtures["rec_user"]
    enc_a = Encounter.objects.create(
        encounter_number="ENC-BBK-H1",
        patient=fixtures["patient_1"],
        doctor=fixtures["doc_profile_1"],
        department=fixtures["opd_dept"],
        created_by=fixtures["doc_user_1"],
        status=EncounterStatus.IN_PROGRESS,
    )
    doc_client = APIClient()
    _attach_session(doc_client, fixtures["doc_user_1"], fixtures["doc1_grant"])
    assert (
        doc_client.post(
            f"/api/v1/blood-bank/encounters/{enc_a.id}/requests/",
            {
                "component": "Platelets",
                "quantity": 2,
                "indication": "Thrombocytopenia review",
                "priority": "urgent",
                "submission_id": str(uuid.uuid4()),
            },
            format="json",
        ).status_code
        == 201
    )

    # Single-hospital deployment allows seeded R-17 & R-01 grants even when department=None
    _, _, r17_null_dept = _provision_bbk_actor(
        username="bbk.officer.1", role_code="R-17", role_name="Blood Bank Officer", approver=approver, department=None
    )
    _, _, r01_null_dept = _provision_bbk_actor(
        username="bbk.admin.1", role_code="R-01", role_name="Hospital Administrator", approver=approver, department=None
    )
    assert r17_null_dept.get("/api/v1/blood-bank/requests/").status_code == 200
    r01_res = r01_null_dept.get("/api/v1/blood-bank/requests/?priority=urgent&search=Platelets")
    assert r01_res.status_code == 200
    assert r01_res.data["meta"]["pagination"]["count"] == 1
    assert r17_null_dept.get("/api/v1/blood-bank/requests/?priority=bad").status_code == 400

    # Prohibited roles (R-16 IT Admin and R-03 Doctor) rejected even with blood-bank grant
    _, _, prohibited_role = _provision_bbk_actor(
        username="bbk.wrong.role", role_code="R-16", role_name="IT Administrator", approver=approver, department=None
    )
    assert prohibited_role.get("/api/v1/blood-bank/requests/").status_code == 403

    r03_bbk_perm_role, _ = Role.objects.get_or_create(code="R-03", defaults={"name": "Doctor"})
    RolePermission.objects.get_or_create(role=r03_bbk_perm_role, permission=_bbk_perm(), scope_type=ScopeType.HOSPITAL)
    _, _, doctor_in_bbk = _provision_bbk_actor(
        username="bbk.doc.role", role_code="R-03", role_name="Doctor", approver=approver, department=fixtures["opd_dept"]
    )
    assert doctor_in_bbk.get("/api/v1/blood-bank/requests/").status_code == 403

    # R-17 Blood Bank Officer cannot submit OPD encounter requests
    assert (
        r17_null_dept.post(
            f"/api/v1/blood-bank/encounters/{enc_a.id}/requests/",
            {
                "component": "Platelets",
                "quantity": 1,
                "indication": "Unauthorized role intake",
                "priority": "routine",
                "submission_id": str(uuid.uuid4()),
            },
            format="json",
        ).status_code
        == 403
    )

    # Department-scoped binding cannot bypass ScopeType.HOSPITAL requirement
    dept_role, _ = Role.objects.get_or_create(code="R-17", defaults={"name": "Blood Bank Officer"})
    RolePermission.objects.filter(role=dept_role, permission=_bbk_perm()).delete()
    _, _, dept_only_r17 = _provision_bbk_actor(
        username="bbk.dept.scope",
        role_code="R-17",
        role_name="Blood Bank Officer",
        approver=approver,
        department=fixtures["opd_dept"],
        scope_type=ScopeType.DEPARTMENT,
    )
    assert dept_only_r17.get("/api/v1/blood-bank/requests/").status_code == 403

    # Restore HOSPITAL scope for R-17 and verify revoked grant denial
    RolePermission.objects.get_or_create(role=dept_role, permission=_bbk_perm(), scope_type=ScopeType.HOSPITAL)
    _, _, revoked_client = _provision_bbk_actor(
        username="bbk.revoked", role_code="R-17", role_name="Blood Bank Officer", approver=approver, department=fixtures["opd_dept"], revoked=True
    )
    # NextCareSessionAuthentication rejects sessions whose active grant is revoked (401).
    assert revoked_client.get("/api/v1/blood-bank/requests/").status_code == 401

    # Multi-hospital isolation: second active hospital makes department=None fail closed
    hospital_b = HospitalProfile.objects.create(hospital_code="LKSH-B", hospital_name="Second Hospital", is_active=True)
    dept_b = Department.objects.create(hospital=hospital_b, code="OPD-B", name="OPD B", is_clinical=True, allows_appointments=True, is_active=True)
    patient_b = Patient.objects.create(hospital=hospital_b, uhid="H2-0001", patient_type=PatientType.REGULAR, first_name="HospitalB", last_name="Patient", age_years_estimate=30, identity_status=IdentityStatus.VERIFIED)
    spec_b, _ = Specialization.objects.get_or_create(code="GEN", defaults={"name": "General"})
    doc_b_user = User.objects.create_user(username="doc.h2", first_name="DocB", identity_type=IdentityType.STAFF, account_state=AccountState.ACTIVE, is_active=True)
    doc_b_profile = DoctorProfile.objects.create(user=doc_b_user, registration_number="REG-H2-1", department=dept_b, specialization=spec_b)
    enc_b = Encounter.objects.create(encounter_number="ENC-BBK-H2", patient=patient_b, doctor=doc_b_profile, department=dept_b, created_by=doc_b_user, status=EncounterStatus.IN_PROGRESS)
    BloodRequest.objects.create(encounter=enc_b, requested_by=doc_b_user, component="Cryoprecipitate", quantity=1, indication="H2 isolated request", priority="routine", submission_id=uuid.uuid4())

    # Wrong workspace rejected even for R-17 holding FR-BBK view permission
    doctor_ws, _ = Workspace.objects.get_or_create(
        slug="doctor",
        defaults={"portal_index": 3, "name": "Doctor", "requires_grant": True},
    )
    wrong_ws_role = UserRole.objects.create(
        user=fixtures["rec_user"],
        role=dept_role,
        department=fixtures["opd_dept"],
        valid_from=timezone.now(),
        assigned_by=approver,
        is_active=True,
    )
    wrong_ws_grant = WorkspaceGrant.objects.create(
        user_role=wrong_ws_role,
        workspace=doctor_ws,
        valid_from=timezone.now(),
        approved_by=approver,
    )
    wrong_ws_client = APIClient()
    _attach_session(wrong_ws_client, fixtures["rec_user"], wrong_ws_grant)
    assert wrong_ws_client.get("/api/v1/blood-bank/requests/").status_code == 403

    # Multi-page queue pagination (page=1&page_size=2 and page=2&page_size=2)
    for idx in range(2):
        BloodRequest.objects.create(
            encounter=enc_a,
            requested_by=fixtures["doc_user_1"],
            component=f"Cryoprecipitate {idx}",
            quantity=1,
            indication="Pagination coverage",
            priority="routine",
            submission_id=uuid.uuid4(),
        )

    assert r17_null_dept.get("/api/v1/blood-bank/requests/").status_code == 403
    _, _, r17_hosp_a = _provision_bbk_actor(
        username="bbk.hosp.a", role_code="R-17", role_name="Blood Bank Officer", approver=approver, department=fixtures["opd_dept"]
    )
    page_1 = r17_hosp_a.get("/api/v1/blood-bank/requests/?page=1&page_size=2")
    page_2 = r17_hosp_a.get("/api/v1/blood-bank/requests/?page=2&page_size=2")
    assert page_1.status_code == 200
    assert page_2.status_code == 200
    assert page_1.data["meta"]["pagination"]["count"] == 3
    assert page_1.data["meta"]["pagination"]["total_pages"] == 2
    assert page_1.data["meta"]["pagination"]["next"] is not None
    assert page_2.data["meta"]["pagination"]["previous"] is not None
    page_1_ids = {row["id"] for row in page_1.data["data"]}
    page_2_ids = {row["id"] for row in page_2.data["data"]}
    assert page_1_ids.isdisjoint(page_2_ids)

    isolated = r17_hosp_a.get("/api/v1/blood-bank/requests/")
    assert isolated.status_code == 200
    returned_encounters = [row["encounter_number"] for row in isolated.data["data"]]
    assert "ENC-BBK-H1" in returned_encounters
    assert "ENC-BBK-H2" not in returned_encounters

    # Inactive UserRole denied
    _, inactive_ur_grant, inactive_ur_client = _provision_bbk_actor(
        username="bbk.inactive.role", role_code="R-17", role_name="Blood Bank Officer", approver=approver, department=fixtures["opd_dept"]
    )
    inactive_ur_grant.user_role.is_active = False
    inactive_ur_grant.user_role.save(update_fields=["is_active"])
    # NextCareSessionAuthentication rejects sessions whose UserRole is inactive (401).
    assert inactive_ur_client.get("/api/v1/blood-bank/requests/").status_code == 401

    # Inactive HospitalProfile attached to UserRole.department denied
    hospital_b.is_active = False
    hospital_b.save(update_fields=["is_active"])
    _, _, inactive_hosp_client = _provision_bbk_actor(
        username="bbk.inactive.hosp", role_code="R-17", role_name="Blood Bank Officer", approver=approver, department=dept_b
    )
    assert inactive_hosp_client.get("/api/v1/blood-bank/requests/").status_code == 403


@pytest.mark.django_db
def test_blood_bank_invalid_patient_hospital_and_maternity_integration_fail_closed():
    fixtures = seed_appointment_fixtures()
    HospitalProfile.objects.exclude(id=fixtures["hospital"].id).update(is_active=False)
    _grant_opd_permissions()
    approver = fixtures["rec_user"]

    hosp_other = HospitalProfile.objects.create(
        hospital_code="LKSH-EXT", hospital_name="External Hospital", is_active=True
    )
    foreign_patient = Patient.objects.create(
        hospital=hosp_other,
        uhid="EXT-0009",
        patient_type=PatientType.REGULAR,
        first_name="Foreign",
        last_name="Patient",
        age_years_estimate=28,
        identity_status=IdentityStatus.VERIFIED,
    )
    mismatched_enc = Encounter.objects.create(
        encounter_number="ENC-BBK-MISMATCH",
        patient=foreign_patient,
        doctor=fixtures["doc_profile_1"],
        department=fixtures["opd_dept"],
        created_by=fixtures["doc_user_1"],
        status=EncounterStatus.IN_PROGRESS,
    )
    doctor = APIClient()
    _attach_session(doctor, fixtures["doc_user_1"], fixtures["doc1_grant"])
    HospitalProfile.objects.filter(id=hosp_other.id).update(is_active=False)

    assert doctor.get(f"/api/v1/blood-bank/encounters/{mismatched_enc.id}/requests/").status_code == 403
    mismatch_post = doctor.post(
        f"/api/v1/blood-bank/encounters/{mismatched_enc.id}/requests/",
        {
            "component": "PRBC",
            "quantity": 1,
            "indication": "Cross hospital mismatch",
            "priority": "urgent",
            "submission_id": str(uuid.uuid4()),
        },
        format="json",
    )
    assert mismatch_post.status_code == 403
    assert BloodRequest.objects.filter(encounter=mismatched_enc).count() == 0

    # Nonexistent live units endpoint returns 404 (fulfillment remains fail-closed)
    _, _, r17_client = _provision_bbk_actor(
        username="bbk.officer.int",
        role_code="R-17",
        role_name="Blood Bank Officer",
        approver=approver,
        department=fixtures["opd_dept"],
    )
    assert r17_client.get("/api/v1/blood-bank/units/").status_code == 404

    # Hospital-matched encounter intake surfaces in R-17 queue with pending_review & fails 424 on maternity issue readiness
    enc_ok = Encounter.objects.create(
        encounter_number="ENC-BBK-MAT-INT",
        patient=fixtures["patient_1"],
        doctor=fixtures["doc_profile_1"],
        department=fixtures["opd_dept"],
        created_by=fixtures["doc_user_1"],
        status=EncounterStatus.IN_PROGRESS,
    )
    intake = doctor.post(
        f"/api/v1/blood-bank/encounters/{enc_ok.id}/requests/",
        {
            "component": "Packed Red Blood Cells (PRBC)",
            "quantity": 2,
            "indication": "Obstetric hemorrhage standby",
            "priority": "urgent",
            "submission_id": str(uuid.uuid4()),
        },
        format="json",
    )
    assert intake.status_code == 201
    queue_res = r17_client.get("/api/v1/blood-bank/requests/?search=ENC-BBK-MAT-INT")
    assert queue_res.status_code == 200
    assert queue_res.data["meta"]["pagination"]["count"] == 1
    row = queue_res.data["data"][0]
    assert row["status"] == "pending_review"
    assert row["encounter_id"] == str(enc_ok.id)
    assert row["encounter_status"] == EncounterStatus.IN_PROGRESS
    assert row["department_code"] == fixtures["opd_dept"].code
    assert row["department_name"] == fixtures["opd_dept"].name
    assert row["updated_at"] is not None
    assert row["tracking"]["current_stage"] == "intake_recorded"
    assert row["tracking"]["fulfillment_blocked"] is True
    assert row["tracking"]["next_gate"] == "clinical_governance_and_lab_screening"
    assert "inventory_custody_unavailable" in row["tracking"]["blocked_gates"]
    assert "fr_lab_screening_contract_unavailable" in row["tracking"]["blocked_gates"]
    assert "transfusion_release_policy_pending" in row["tracking"]["blocked_gates"]

    # Department search and validated status query filtering
    dept_search = r17_client.get(
        f"/api/v1/blood-bank/requests/?search={fixtures['opd_dept'].code}&status=pending_review"
    )
    assert dept_search.status_code == 200
    assert dept_search.data["meta"]["pagination"]["count"] == 1
    assert r17_client.get("/api/v1/blood-bank/requests/?status=issued").status_code == 400
    assert (
        r17_client.post(
            "/api/v1/blood-bank/requests/",
            {"component": "PRBC", "quantity": 1},
            format="json",
        ).status_code
        == 405
    )

    # Zero active hospitals fails closed (403)
    HospitalProfile.objects.update(is_active=False)
    _, _, r17_zero_hosp = _provision_bbk_actor(
        username="bbk.zero.hosp",
        role_code="R-17",
        role_name="Blood Bank Officer",
        approver=approver,
        department=None,
    )
    assert r17_zero_hosp.get("/api/v1/blood-bank/requests/").status_code == 403
