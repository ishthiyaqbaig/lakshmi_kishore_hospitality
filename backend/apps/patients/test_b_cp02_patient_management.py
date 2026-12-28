import uuid
from datetime import date, timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import Department, HospitalProfile
from apps.audit.models import AuditEvent, AuditOutcome
from apps.iam.models import (
    AccountState,
    IdentityType,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)
from apps.patients.models import (
    IdentityStatus,
    Patient,
    PatientConsent,
    PatientEmergencyContact,
    PatientGuardian,
    PatientType,
)
from apps.patients.tests import _attach_session, _seed_iam_patient_fixtures


def _register_via_api(client: APIClient, payload: dict, key: str) -> dict:
    resp = client.post(
        "/api/v1/patients/",
        data=payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
    )
    assert resp.status_code == 201, resp.content
    return resp.json()["data"]


@pytest.mark.django_db
def test_patient_search_filter_ordering_pagination_and_detail():
    fx = _seed_iam_patient_fixtures()
    client = APIClient()
    _attach_session(client, fx["rec_user"], fx["rec_grant"])

    p1 = _register_via_api(
        client,
        {
            "first_name": "Arjun",
            "last_name": "Reddy",
            "approximate_age": 34,
            "sex": "male",
            "phone": "9876501111",
            "village": "Tadepalli",
            "district": "Guntur",
            "guardian": {"full_name": "Srinivas Reddy", "relationship": "Father"},
            "emergency_contact": {"contact_name": "Kavitha Reddy", "phone": "9876502222"},
        },
        "cp02-p1",
    )
    assert p1["hospital_name"] == fx["hospital"].hospital_name
    p2 = _register_via_api(
        client,
        {
            "first_name": "Bhavani",
            "last_name": "Prasad",
            "date_of_birth": "1990-04-12",
            "sex": "female",
            "phone": None,
            "district": "Krishna",
        },
        "cp02-p2",
    )
    p3 = _register_via_api(
        client,
        {
            "first_name": "Chaitanya",
            "last_name": "Varma",
            "approximate_age": 52,
            "sex": "male",
            "phone": "9876503333",
            "district": "Guntur",
        },
        "cp02-p3",
    )
    Patient.objects.filter(id=p2["id"]).update(identity_status=IdentityStatus.VERIFIED)

    # Search by partial name & UHID & phone
    r_search_name = client.get("/api/v1/patients/?search=Arjun")
    assert r_search_name.status_code == 200
    assert [row["id"] for row in r_search_name.json()["data"]] == [p1["id"]]

    r_search_uhid = client.get(f"/api/v1/patients/?search={p3['uhid']}")
    assert r_search_uhid.status_code == 200
    assert [row["id"] for row in r_search_uhid.json()["data"]] == [p3["id"]]

    r_search_phone = client.get("/api/v1/patients/?search=9876501111")
    assert r_search_phone.status_code == 200
    assert [row["id"] for row in r_search_phone.json()["data"]] == [p1["id"]]

    # Filter by identity_status
    r_verified = client.get("/api/v1/patients/?identity_status=verified")
    assert r_verified.status_code == 200
    assert [row["id"] for row in r_verified.json()["data"]] == [p2["id"]]

    # Invalid identity_status / ordering -> 400
    assert client.get("/api/v1/patients/?identity_status=bogus").status_code == 400
    assert client.get("/api/v1/patients/?ordering=password").status_code == 400

    # Ordering & pagination
    r_page1 = client.get("/api/v1/patients/?ordering=first_name&page=1&page_size=2")
    assert r_page1.status_code == 200
    body1 = r_page1.json()
    assert [row["first_name"] for row in body1["data"]] == ["Arjun", "Bhavani"]
    assert body1["meta"]["pagination"]["page"] == 1
    assert body1["meta"]["pagination"]["page_size"] == 2
    assert body1["meta"]["pagination"]["count"] == 3
    assert body1["meta"]["pagination"]["total_pages"] == 2
    assert "clinical_notes" not in body1["data"][0]

    r_page2 = client.get("/api/v1/patients/?ordering=first_name&page=2&page_size=2")
    assert r_page2.status_code == 200
    assert [row["first_name"] for row in r_page2.json()["data"]] == ["Chaitanya"]

    # Detail retrieval + 404 handling
    r_detail = client.get(f"/api/v1/patients/{p1['id']}/")
    assert r_detail.status_code == 200
    detail = r_detail.json()["data"]
    assert detail["uhid"] == p1["uhid"]
    assert len(detail["guardians"]) == 1
    assert len(detail["emergency_contacts"]) == 1
    assert detail["consents"] == []

    assert client.get(f"/api/v1/patients/{uuid.uuid4()}/").status_code == 404
    assert client.get("/api/v1/patients/not-a-valid-uuid/").status_code == 404


@pytest.mark.django_db
def test_patient_directory_and_direct_lookup_exclude_other_hospital_records():
    fx = _seed_iam_patient_fixtures()
    client = APIClient()
    _attach_session(client, fx["rec_user"], fx["rec_grant"])

    in_scope = _register_via_api(
        client,
        {"first_name": "InScope", "approximate_age": 30},
        "cp02-hospital-in-scope",
    )
    other_hospital = HospitalProfile.objects.create(
        hospital_code=f"OTHER-{uuid.uuid4().hex[:8]}",
        hospital_name="Other synthetic hospital",
        is_active=False,
    )
    outside_scope = Patient.objects.create(
        hospital=other_hospital,
        uhid=f"OTHER-{uuid.uuid4().hex[:10]}",
        first_name="OutOfScope",
        age_years_estimate=30,
    )

    listing = client.get("/api/v1/patients/?search=InScope")
    assert listing.status_code == 200
    assert [row["id"] for row in listing.json()["data"]] == [in_scope["id"]]
    assert client.get(f"/api/v1/patients/{in_scope['id']}/").status_code == 200
    assert client.get(f"/api/v1/patients/{outside_scope.id}/").status_code == 404


@pytest.mark.django_db
def test_patient_patch_allowlist_immutability_audit_and_contacts():
    fx = _seed_iam_patient_fixtures()
    client = APIClient()
    _attach_session(client, fx["rec_user"], fx["rec_grant"])

    created = _register_via_api(
        client,
        {
            "first_name": "Padma",
            "last_name": "N",
            "approximate_age": 40,
            "phone": "9988776655",
            "district": "Nellore",
            "preferred_language": "en",
        },
        "cp02-patch-1",
    )
    patient_id = created["id"]
    original_uhid = created["uhid"]

    # Attempt to mutate immutable fields -> 400 VALIDATION_ERROR and UHID untouched
    for forbidden_payload in [
        {"uhid": "NC-2099-999999"},
        {"id": str(uuid.uuid4())},
        {"identity_status": "verified"},
        {"unknown_extra_field": "hack"},
    ]:
        r_forbid = client.patch(
            f"/api/v1/patients/{patient_id}/",
            data=forbidden_payload,
            format="json",
        )
        assert r_forbid.status_code == 400
        assert r_forbid.json()["error"]["code"] == "VALIDATION_ERROR"

    assert Patient.objects.get(id=patient_id).uhid == original_uhid

    # Clearing both DOB and approximate_age -> 400
    r_no_age = client.patch(
        f"/api/v1/patients/{patient_id}/",
        data={"date_of_birth": None, "approximate_age": None},
        format="json",
    )
    assert r_no_age.status_code == 400

    # Valid PATCH updating demographics + adding guardian & emergency_contact without auto-consent
    r_ok = client.patch(
        f"/api/v1/patients/{patient_id}/",
        data={
            "first_name": "Padmavathi",
            "phone": "",
            "email": "Padma@Example.com",
            "preferred_language": "te",
            "pin_code": "524001",
            "guardian": {"full_name": "Subba Rao", "relationship": None, "is_legal_guardian": True},
            "emergency_contact": {"contact_name": "Ravi N", "relationship": None, "phone": ""},
        },
        format="json",
    )
    assert r_ok.status_code == 200, r_ok.content
    updated = r_ok.json()["data"]
    assert updated["uhid"] == original_uhid
    assert updated["first_name"] == "Padmavathi"
    assert updated["phone"] is None
    assert updated["email"] == "padma@example.com"
    assert updated["preferred_language"] == "te"
    assert updated["pin_code"] == "524001"
    assert len(updated["guardians"]) == 1
    assert updated["guardians"][0]["relationship"] is None
    assert updated["guardians"][0]["is_legal_guardian"] is True
    assert len(updated["emergency_contacts"]) == 1
    assert updated["emergency_contacts"][0]["phone"] is None
    assert PatientConsent.objects.filter(patient_id=patient_id).count() == 0

    # AuditEvent before/after snapshots recorded
    audit = AuditEvent.objects.get(action="patient.updated", patient_id=patient_id)
    assert audit.outcome == AuditOutcome.SUCCESS
    assert audit.before_snapshot["first_name"] == "Padma"
    assert audit.before_snapshot["phone"] == "9988776655"
    assert audit.after_snapshot["first_name"] == "Padmavathi"
    assert audit.after_snapshot["phone"] is None

    # Deactivating guardian & emergency contact via null keeps non-deletable history intact
    r_clear = client.patch(
        f"/api/v1/patients/{patient_id}/",
        data={"guardian": None, "emergency_contact": None},
        format="json",
    )
    assert r_clear.status_code == 200
    assert r_clear.json()["data"]["guardians"] == []
    assert r_clear.json()["data"]["emergency_contacts"] == []
    assert PatientGuardian.objects.filter(patient_id=patient_id, is_active=False).count() == 1
    assert PatientEmergencyContact.objects.filter(patient_id=patient_id, is_active=False).count() == 1

    # Merged record cannot be patched (409)
    Patient.objects.filter(id=patient_id).update(identity_status=IdentityStatus.MERGED)
    r_merged = client.patch(
        f"/api/v1/patients/{patient_id}/",
        data={"district": "Guntur"},
        format="json",
    )
    assert r_merged.status_code == 409
    assert r_merged.json()["error"]["code"] == "PATIENT_MERGED_IMMUTABLE"


@pytest.mark.django_db
def test_duplicate_candidates_endpoint_filters_masking_and_validation():
    fx = _seed_iam_patient_fixtures()
    client = APIClient()
    _attach_session(client, fx["rec_user"], fx["rec_grant"])

    Patient.objects.create(
        hospital=fx["hospital"],
        uhid="NC-2026-880001",
        patient_type=PatientType.REGULAR,
        first_name="Venkata",
        last_name="Rao",
        date_of_birth=date(1985, 7, 15),
        mobile_primary="9123456789",
        district="Guntur",
    )

    assert client.get("/api/v1/patients/duplicate-candidates/").status_code == 400
    assert client.get("/api/v1/patients/duplicate-candidates/?date_of_birth=bad").status_code == 400

    r_name = client.get("/api/v1/patients/duplicate-candidates/?name=Venkata")
    assert r_name.status_code == 200
    items = r_name.json()["data"]
    assert len(items) == 1
    assert items[0]["uhid"] == "NC-2026-880001"
    assert items[0]["phone_masked"] == "******6789"
    assert items[0]["advisory_only"] is True
    assert "9123456789" not in str(items[0])


@pytest.mark.django_db
def test_b_cp02_rbac_and_department_scope_enforcement():
    fx = _seed_iam_patient_fixtures()
    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], fx["rec_grant"])
    created = _register_via_api(
        rec_client,
        {"first_name": "ScopeCheck", "approximate_age": 30},
        "cp02-scope-1",
    )
    pid = created["id"]

    # 1. Unauthenticated -> 401 across all B-CP02 endpoints
    anon = APIClient()
    assert anon.get("/api/v1/patients/").status_code == 401
    assert anon.get(f"/api/v1/patients/{pid}/").status_code == 401
    assert anon.patch(f"/api/v1/patients/{pid}/", data={"last_name": "X"}, format="json").status_code == 401
    assert anon.get("/api/v1/patients/duplicate-candidates/?name=Scope").status_code == 401

    # 2. Billing & Patient roles -> 403 on all B-CP02 endpoints (even unknown/invalid patient IDs)
    for bad_user, bad_grant in [(fx["bil_user"], fx["bil_grant"]), (fx["pat_user"], fx["pat_grant"])]:
        c = APIClient()
        _attach_session(c, bad_user, bad_grant)
        assert c.get("/api/v1/patients/").status_code == 403
        assert c.get(f"/api/v1/patients/{pid}/").status_code == 403
        assert c.get("/api/v1/patients/not-a-uuid/").status_code == 403
        assert c.patch(f"/api/v1/patients/{pid}/", data={"last_name": "X"}, format="json").status_code == 403
        assert c.get("/api/v1/patients/duplicate-candidates/?name=Scope").status_code == 403

    # 3. Doctor (R-03 DEPARTMENT scoped): can read in own dept, blocked from PATCH, dupes, & other depts
    doc_client = APIClient()
    _attach_session(doc_client, fx["doc_user"], fx["doc_grant"])
    assert doc_client.get("/api/v1/patients/").status_code == 200
    assert doc_client.get(f"/api/v1/patients/{pid}/").status_code == 200
    assert doc_client.patch(f"/api/v1/patients/{pid}/", data={"last_name": "X"}, format="json").status_code == 403
    assert doc_client.get("/api/v1/patients/duplicate-candidates/?name=Scope").status_code == 403

    other_dept, _ = Department.objects.get_or_create(
        code="EMER",
        defaults={"hospital": fx["hospital"], "name": "Emergency", "is_clinical": True},
    )
    assert doc_client.get(f"/api/v1/patients/?department_id={other_dept.id}").status_code == 403
    assert doc_client.get(f"/api/v1/patients/{pid}/?department_id={other_dept.id}").status_code == 403

    # Nullable department R-03 assignment must NOT elevate to hospital-wide read
    doc_null_dept_user = User.objects.create_user(
        username="doc.nulldept",
        password="SyntheticTest!Pass99",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    now = timezone.now()
    ur_null = UserRole.objects.create(
        user=doc_null_dept_user,
        role=fx["doc_grant"].user_role.role,
        department=None,
        valid_from=now - timedelta(days=1),
        assigned_by=fx["rec_user"],
        is_active=True,
    )
    doc_ws = Workspace.objects.get(slug="doctor")
    grant_null = WorkspaceGrant.objects.create(
        user_role=ur_null,
        workspace=doc_ws,
        valid_from=now - timedelta(days=1),
        approved_by=fx["rec_user"],
    )
    null_client = APIClient()
    _attach_session(null_client, doc_null_dept_user, grant_null)
    assert null_client.get("/api/v1/patients/").status_code == 403
    assert AuditEvent.objects.filter(
        actor_user=doc_null_dept_user,
        action="auth.permission_denied",
        module_code="FR-PAT",
        outcome=AuditOutcome.DENIED,
    ).exists()


@pytest.mark.django_db
def test_r05_hospital_wide_patient_scope_and_cross_module_boundaries():
    """Verify R-05 retains approved HOSPITAL scope on FR-PAT across clinical departments while denied on admin/IAM writes."""
    fx = _seed_iam_patient_fixtures()
    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], fx["rec_grant"])

    created = _register_via_api(
        rec_client,
        {"first_name": "HospitalScope", "approximate_age": 41, "district": "Guntur"},
        "cp02-r05-hosp-1",
    )
    pid = created["id"]

    other_dept, _ = Department.objects.get_or_create(
        code="OPD-GEN",
        defaults={"hospital": fx["hospital"], "name": "General Medicine", "is_clinical": True},
    )
    # R-05 (assigned to REC, RolePermission HOSPITAL scope) reads across clinical departments cleanly
    assert rec_client.get(f"/api/v1/patients/?department_id={other_dept.id}").status_code == 200
    assert rec_client.get(f"/api/v1/patients/{pid}/?department_id={other_dept.id}").status_code == 200
    assert (
        rec_client.patch(
            f"/api/v1/patients/{pid}/",
            data={"district": "Prakasam"},
            format="json",
        ).status_code
        == 200
    )
    assert rec_client.get("/api/v1/patients/duplicate-candidates/?name=HospitalScope").status_code == 200

    # R-05 remains strictly denied on FR-ADM writes and FR-IAM role catalog
    assert (
        rec_client.post(
            "/api/v1/admin/departments/",
            data={"code": "TEMP", "name": "Temp"},
            format="json",
        ).status_code
        == 403
    )
    assert rec_client.get("/api/v1/admin/document-sequences/").status_code == 403
    assert rec_client.get("/api/v1/iam/roles/").status_code == 403
