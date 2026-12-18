import asyncio
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from unittest.mock import patch

import pytest
from asgiref.sync import sync_to_async
from django.conf import settings as django_settings
from django.db import close_old_connections, connections
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import Department, HospitalProfile, SystemConfiguration
from apps.appointments.models import (
    Appointment,
    AppointmentStatus,
    QueueToken,
    QueueTokenStatus,
)
from apps.appointments.tests import (
    IST_ZONE,
    _attach_session,
    seed_appointment_fixtures,
)
from apps.audit.models import AuditEvent, AuditOutcome
from apps.common.realtime import validate_realtime_envelope_async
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
from apps.opd.services import ensure_encounter
from apps.patients.models import Patient
from apps.patients.tests import _seed_iam_patient_fixtures
from config.asgi import application


def _grant_que_permissions():
    r05 = Role.objects.get(code="R-05")
    r03 = Role.objects.get(code="R-03")
    for act in (
        PermissionAction.VIEW,
        PermissionAction.CREATE,
        PermissionAction.UPDATE,
        PermissionAction.CANCEL,
    ):
        p, _ = Permission.objects.get_or_create(
            module_code="FR-QUE", resource_code="queue_token", action=act
        )
        RolePermission.objects.get_or_create(
            role=r05, permission=p, scope_type=ScopeType.HOSPITAL
        )
        if act in (PermissionAction.VIEW, PermissionAction.UPDATE):
            RolePermission.objects.get_or_create(
                role=r03, permission=p, scope_type=ScopeType.DEPARTMENT
            )


def _grant_opd_encounter_permissions():
    r03 = Role.objects.get(code="R-03")
    for action in (
        PermissionAction.VIEW,
        PermissionAction.CREATE,
        PermissionAction.UPDATE,
    ):
        permission, _ = Permission.objects.get_or_create(
            module_code="FR-OPD", resource_code="encounter", action=action
        )
        RolePermission.objects.get_or_create(
            role=r03,
            permission=permission,
            scope_type=ScopeType.DEPARTMENT,
        )


def _seed_approved_counters(opd_dept, rec_dept):
    SystemConfiguration.objects.update_or_create(
        config_key="queue.approved_counters",
        defaults={
            "config_value": {
                opd_dept.code: ["OPD Room 1", "Counter 1"],
                rec_dept.code: ["Reception Desk 1"],
            },
            "description": "Test approved counters",
            "effective_from": timezone.now(),
            "is_active": True,
        },
    )


def _seed_confirmed_appointment(
    fx, *, hour: int = 9, minute: int = 0, patient=None, doctor=None, dept=None
):
    mon = date(2026, 12, 7)
    pat = patient or fx["patient_1"]
    doc = doctor or fx["doc_profile_1"]
    dpt = dept or fx["opd_dept"]
    sched = fx["sched_1"] if doc.id == fx["doc_profile_1"].id else fx["sched_2"]
    return Appointment.objects.create(
        appointment_number=f"APT-2026-{uuid.uuid4().int % 900000 + 100000}",
        patient=pat,
        doctor=doc,
        department=dpt,
        schedule=sched,
        service=fx["svc_gen"],
        service_code="CONS-OPD-GEN",
        appointment_date=mon,
        start_at=datetime(mon.year, mon.month, mon.day, hour, minute, tzinfo=IST_ZONE),
        end_at=datetime(mon.year, mon.month, mon.day, hour, minute + 15, tzinfo=IST_ZONE),
        status=AppointmentStatus.CONFIRMED,
        remarks="Persistent fever",
    )


@pytest.mark.django_db
def test_ensure_encounter_and_atomic_checkin_idempotency_and_rollback():
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])

    # Direct internal ensure_encounter creates one canonical Encounter and reuses on repeat
    appt_direct = _seed_confirmed_appointment(fx, hour=9, minute=0)
    enc_1 = ensure_encounter(appt_direct.id, actor_user=fx["rec_user"])
    enc_2 = ensure_encounter(str(appt_direct.id), actor_user=fx["rec_user"])
    assert enc_1.id == enc_2.id
    assert enc_1.status == EncounterStatus.DRAFT
    assert enc_1.patient_id == appt_direct.patient_id
    assert enc_1.doctor_id == appt_direct.doctor_id
    assert enc_1.department_id == appt_direct.department_id
    assert Encounter.objects.filter(appointment=appt_direct).count() == 1
    with pytest.raises(PermissionError):
        enc_1.delete()

    # Rollback when token allocation fails during check-in (no Encounter or Token persists)
    appt_rb = _seed_confirmed_appointment(fx, hour=9, minute=15, patient=fx["patient_2"])
    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], fx["rec_grant"])

    with patch(
        "apps.appointments.queue_services.allocate_queue_token",
        side_effect=RuntimeError("Simulated token allocation failure"),
    ):
        rb_res = rec_client.post(
            f"/api/v1/appointments/{appt_rb.id}/check-in/",
            data={},
            format="json",
            HTTP_IDEMPOTENCY_KEY="checkin-rb-1",
        )
    assert rb_res.status_code == 500

    appt_rb.refresh_from_db()
    assert appt_rb.status == AppointmentStatus.CONFIRMED
    assert not Encounter.objects.filter(appointment=appt_rb).exists()
    assert not QueueToken.objects.filter(appointment=appt_rb).exists()

    # Successful atomic check-in creates Encounter + QueueToken + transitions appointment
    ok = rec_client.post(
        f"/api/v1/appointments/{appt_rb.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="checkin-ok-1",
    )
    assert ok.status_code == 200
    body = ok.json()["data"]
    assert body["appointment_id"] == str(appt_rb.id)
    assert body["display_token"].startswith("Q-OPD-GEN-")
    assert body["encounter"]["status"] == EncounterStatus.DRAFT
    assert body["queue_token"]["status"] == QueueTokenStatus.WAITING
    assert body["queue_token"]["counter_label"] == "OPD Room 1"
    assert Encounter.objects.filter(id=body["encounter_id"], appointment=appt_rb).exists()
    assert QueueToken.objects.filter(
        id=body["token_id"], encounter_id=body["encounter_id"]
    ).exists()

    # Same-key replay returns exact same IDs without duplicates
    replay = rec_client.post(
        f"/api/v1/appointments/{appt_rb.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="checkin-ok-1",
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["encounter_id"] == body["encounter_id"]
    assert replay.json()["data"]["token_id"] == body["token_id"]
    assert Encounter.objects.filter(appointment=appt_rb).count() == 1
    assert QueueToken.objects.filter(appointment=appt_rb).count() == 1

    # Different-key repeat check-in fails 409 APPOINTMENT_INVALID_TRANSITION
    repeat_diff = rec_client.post(
        f"/api/v1/appointments/{appt_rb.id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="checkin-ok-2",
    )
    assert repeat_diff.status_code == 409
    assert repeat_diff.json()["error"]["code"] == "APPOINTMENT_INVALID_TRANSITION"


@pytest.mark.django_db(transaction=True)
def test_pat_registration_to_apt_queue_opd_live_api_integration():
    """Exercise the real PAT -> APT -> QUE -> OPD APIs and persisted relationships."""
    fx = seed_appointment_fixtures()
    _seed_iam_patient_fixtures()
    _grant_que_permissions()
    _grant_opd_encounter_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])

    reception = APIClient()
    _attach_session(reception, fx["rec_user"], fx["rec_grant"])
    patient_name = f"QUEE2E{uuid.uuid4().hex[:10].upper()}"
    registration_payload = {
        "first_name": patient_name,
        "last_name": "Integration",
        "approximate_age": 37,
        "sex": "female",
        "phone": None,
        "email": None,
    }
    registration_idempotency_key = f"que-e2e-pat-{uuid.uuid4().hex}"
    registered = reception.post(
        "/api/v1/patients/",
        data=registration_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=registration_idempotency_key,
    )
    assert registered.status_code == 201, registered.content
    patient_data = registered.json()["data"]
    patient_id = patient_data["id"]
    patient = Patient.objects.get(id=patient_id)
    assert patient.hospital_id == fx["hospital"].id
    assert patient.mobile_primary is None
    assert patient.email is None
    print(
        "QUE_E2E registration",
        registered.status_code,
        {key: patient_data[key] for key in ("id", "uhid", "first_name", "phone", "email")},
    )

    # Appointment Management uses listPatientsApi -> GET /patients/?search=... .
    searched = reception.get(
        "/api/v1/patients/",
        {"search": patient_name, "page_size": 20},
    )
    assert searched.status_code == 200, searched.content
    found = [row for row in searched.json()["data"] if row["id"] == patient_id]
    assert len(found) == 1
    assert found[0]["uhid"] == patient_data["uhid"]
    assert Patient.objects.filter(uhid=patient_data["uhid"]).count() == 1
    print(
        "QUE_E2E patient_search",
        searched.status_code,
        [{key: row[key] for key in ("id", "uhid", "full_name")} for row in found],
    )

    # Book through the same collection API used by Appointment Management.
    today = timezone.localdate()
    days_to_monday = (7 - today.weekday()) % 7 or 7
    appointment_date = today + timedelta(days=days_to_monday)
    start_at = datetime.combine(appointment_date, time(9, 0), tzinfo=IST_ZONE)
    end_at = datetime.combine(appointment_date, time(9, 15), tzinfo=IST_ZONE)
    booking_payload = {
        "patient_id": patient_id,
        "doctor_id": str(fx["doc_profile_1"].id),
        "department_id": str(fx["opd_dept"].id),
        "start_at": start_at.isoformat(),
        "end_at": end_at.isoformat(),
        "visit_type": "new",
        "booking_source": "counter",
        "service_code": "CONS-OPD-GEN",
    }
    booked = reception.post(
        "/api/v1/appointments/",
        data=booking_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"que-e2e-apt-{uuid.uuid4().hex}",
    )
    assert booked.status_code == 201, booked.content
    appointment_data = booked.json()["data"]
    appointment_id = appointment_data["id"]
    assert appointment_data["patient_id"] == patient_id
    assert Appointment.objects.get(id=appointment_id).patient_id == patient.id
    print(
        "QUE_E2E appointment_booking",
        booked.status_code,
        {key: appointment_data[key] for key in ("id", "patient_id", "doctor_id", "department_id", "status")},
    )

    # An invalid counter is rejected atomically before an Encounter or token persists.
    rejected = reception.post(
        f"/api/v1/appointments/{appointment_id}/check-in/",
        data={"counter_label": "Not an approved counter"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"que-e2e-bad-checkin-{uuid.uuid4().hex}",
    )
    assert rejected.status_code == 400
    appointment = Appointment.objects.get(id=appointment_id)
    assert appointment.status == AppointmentStatus.CONFIRMED
    assert not Encounter.objects.filter(appointment_id=appointment_id).exists()
    assert not QueueToken.objects.filter(appointment_id=appointment_id).exists()

    checked_in = reception.post(
        f"/api/v1/appointments/{appointment_id}/check-in/",
        data={"counter_label": "OPD Room 1"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"que-e2e-checkin-{uuid.uuid4().hex}",
    )
    assert checked_in.status_code == 200, checked_in.content
    checkin_data = checked_in.json()["data"]
    token_id = checkin_data["token_id"]
    encounter_id = checkin_data["encounter_id"]
    assert checkin_data["appointment_id"] == appointment_id
    assert checkin_data["queue_token"]["patient_id"] == patient_id
    assert checkin_data["queue_token"]["appointment_id"] == appointment_id
    assert checkin_data["queue_token"]["encounter_id"] == encounter_id
    assert checkin_data["queue_token"]["status"] == QueueTokenStatus.WAITING
    print(
        "QUE_E2E appointment_checkin",
        checked_in.status_code,
        {
            "appointment_id": checkin_data["appointment_id"],
            "encounter_id": checkin_data["encounter_id"],
            "token_id": checkin_data["token_id"],
            "patient_id": checkin_data["queue_token"]["patient_id"],
            "queue_appointment_id": checkin_data["queue_token"]["appointment_id"],
            "queue_encounter_id": checkin_data["queue_token"]["encounter_id"],
            "display_token": checkin_data["queue_token"]["display_token"],
            "status": checkin_data["queue_token"]["status"],
        },
    )

    appointment.refresh_from_db()
    token = QueueToken.objects.select_related("patient", "appointment", "encounter").get(
        id=token_id
    )
    encounter = Encounter.objects.select_related("patient", "appointment").get(
        id=encounter_id
    )
    assert appointment.status == AppointmentStatus.CHECKED_IN
    assert token.patient_id == patient.id
    assert token.appointment_id == appointment.id
    assert token.encounter_id == encounter.id
    assert encounter.patient_id == patient.id
    assert encounter.appointment_id == appointment.id
    assert QueueToken.objects.filter(appointment_id=appointment_id).count() == 1
    assert Encounter.objects.filter(appointment_id=appointment_id).count() == 1
    assert Patient.objects.filter(id=patient_id).count() == 1

    doctor = APIClient()
    _attach_session(doctor, fx["doc_user_1"], fx["doc1_grant"])
    doctor_queue = doctor.get(
        "/api/v1/queue/tokens/",
        {
            "department_id": str(fx["opd_dept"].id),
            "doctor_id": str(fx["doc_profile_1"].id),
            "patient_id": patient_id,
        },
    )
    assert doctor_queue.status_code == 200, doctor_queue.content
    doctor_tokens = doctor_queue.json()["data"]
    assert [row["id"] for row in doctor_tokens] == [token_id]
    assert doctor_tokens[0]["patient_id"] == patient_id
    assert doctor_tokens[0]["appointment_id"] == appointment_id
    print(
        "QUE_E2E doctor_queue",
        doctor_queue.status_code,
        [{key: row[key] for key in ("id", "patient_id", "appointment_id", "encounter_id", "status")} for row in doctor_tokens],
    )

    other_doctor = APIClient()
    _attach_session(other_doctor, fx["doc_user_2"], fx["doc2_grant"])
    assert (
        other_doctor.get(
            "/api/v1/queue/tokens/",
            {"department_id": str(fx["opd_dept"].id)},
        ).status_code
        == 403
    )

    opd_worklist = doctor.get(
        "/api/v1/opd/worklist/",
        {"patient_id": patient_id},
    )
    assert opd_worklist.status_code == 200, opd_worklist.content
    worklist_rows = opd_worklist.json()["data"]
    assert len(worklist_rows) == 1
    worklist_item = worklist_rows[0]
    assert worklist_item["id"] == encounter_id
    assert worklist_item["patient_id"] == patient_id
    assert worklist_item["appointment_id"] == appointment_id
    assert worklist_item["queue_token_id"] == token_id
    assert worklist_item["queue_token_status"] == QueueTokenStatus.WAITING
    print(
        "QUE_E2E opd_worklist",
        opd_worklist.status_code,
        {key: worklist_item[key] for key in ("id", "patient_id", "appointment_id", "queue_token_id", "queue_token_status")},
    )

    # Reception calls first; the authorized doctor then starts/completes through QUE's
    # OPD-delegating APIs and the existing state transition contract.
    called = reception.post(
        f"/api/v1/queue/tokens/{token_id}/call/",
        data={"counter_label": "OPD Room 1", "expected_version": token.version},
        format="json",
    )
    assert called.status_code == 200, called.content
    assert called.json()["data"]["status"] == QueueTokenStatus.CALLED
    token.refresh_from_db()

    started = doctor.post(
        f"/api/v1/queue/tokens/{token_id}/start/",
        data={"expected_version": token.version},
        format="json",
    )
    assert started.status_code == 200, started.content
    assert started.json()["data"]["status"] == QueueTokenStatus.IN_SERVICE
    encounter.refresh_from_db()
    appointment.refresh_from_db()
    token.refresh_from_db()
    assert encounter.status == EncounterStatus.IN_PROGRESS
    assert appointment.status == AppointmentStatus.IN_CONSULTATION
    assert token.status == QueueTokenStatus.IN_SERVICE

    completed = doctor.post(
        f"/api/v1/queue/tokens/{token_id}/complete/",
        data={"expected_version": token.version},
        format="json",
    )
    assert completed.status_code == 200, completed.content
    assert completed.json()["data"]["status"] == QueueTokenStatus.COMPLETED
    encounter.refresh_from_db()
    appointment.refresh_from_db()
    token.refresh_from_db()
    assert encounter.status == EncounterStatus.COMPLETED
    assert appointment.status == AppointmentStatus.COMPLETED
    assert token.status == QueueTokenStatus.COMPLETED
    assert token.patient_id == patient.id
    assert token.appointment_id == appointment.id
    assert token.encounter_id == encounter.id

    # A receptionist scoped to another hospital cannot discover the patient or check in its visit.
    suffix = uuid.uuid4().hex[:8].upper()
    other_hospital = HospitalProfile.objects.create(
        hospital_code=f"ITG-{suffix}",
        hospital_name="Isolated Integration Test Hospital",
        is_active=True,
    )
    other_reception_department = Department.objects.create(
        hospital=other_hospital,
        code=f"REC-{suffix}",
        name="Other Hospital Reception",
        is_clinical=False,
        allows_appointments=False,
        is_active=True,
    )
    other_reception_user = User.objects.create_user(
        username=f"rec-{suffix.lower()}",
        password="synthetic-dev-password-only",
        first_name="Synthetic",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    other_role = UserRole.objects.create(
        user=other_reception_user,
        role=Role.objects.get(code="R-05"),
        department=other_reception_department,
        valid_from=timezone.now() - timedelta(minutes=1),
        assigned_by=fx["rec_user"],
        is_active=True,
    )
    other_grant = WorkspaceGrant.objects.create(
        user_role=other_role,
        workspace=Workspace.objects.get(slug="reception"),
        valid_from=timezone.now() - timedelta(minutes=1),
        approved_by=fx["rec_user"],
    )
    other_reception = APIClient()
    _attach_session(other_reception, other_reception_user, other_grant)
    cross_hospital_search = other_reception.get(
        "/api/v1/patients/",
        {"search": patient_name, "page_size": 20},
    )
    assert cross_hospital_search.status_code == 200
    assert cross_hospital_search.json()["data"] == []
    assert other_reception.get(f"/api/v1/patients/{patient_id}/").status_code == 404
    assert (
        other_reception.post(
            f"/api/v1/appointments/{appointment_id}/check-in/",
            data={},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"que-e2e-cross-hospital-{uuid.uuid4().hex}",
        ).status_code
        == 403
    )

    # The same staff identity may have a grant at another hospital. Replaying the
    # original PAT idempotency key there must not disclose the cached patient body.
    same_actor_other_role = UserRole.objects.create(
        user=fx["rec_user"],
        role=Role.objects.get(code="R-05"),
        department=other_reception_department,
        valid_from=timezone.now() - timedelta(minutes=1),
        assigned_by=fx["rec_user"],
        is_active=True,
    )
    same_actor_other_grant = WorkspaceGrant.objects.create(
        user_role=same_actor_other_role,
        workspace=Workspace.objects.get(slug="reception"),
        valid_from=timezone.now() - timedelta(minutes=1),
        approved_by=fx["rec_user"],
    )
    same_actor_other_hospital = APIClient()
    _attach_session(same_actor_other_hospital, fx["rec_user"], same_actor_other_grant)
    assert (
        same_actor_other_hospital.post(
            "/api/v1/patients/",
            data=registration_payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=registration_idempotency_key,
        ).status_code
        == 404
    )


@pytest.mark.django_db(transaction=True)
def test_concurrent_checkin_and_concurrent_token_numbering_under_pg():
    """Real multi-threaded PostgreSQL tests for concurrent check-in & token sequencing."""
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    appt = _seed_confirmed_appointment(fx, hour=9, minute=30)

    def do_checkin(idx: int):
        close_old_connections()
        try:
            c = APIClient()
            _attach_session(c, fx["rec_user"], fx["rec_grant"])
            return c.post(
                f"/api/v1/appointments/{appt.id}/check-in/",
                data={},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"pg-conc-checkin-{idx}",
            )
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(do_checkin, [1, 2]))

    statuses = sorted(r.status_code for r in responses)
    assert statuses == [200, 409]
    assert Encounter.objects.filter(appointment=appt).count() == 1
    assert QueueToken.objects.filter(appointment=appt).count() == 1

    # Concurrent distinct walk-in token creation produces unique monotonic token numbers
    def do_walkin_token(idx: int):
        close_old_connections()
        try:
            c = APIClient()
            _attach_session(c, fx["rec_user"], fx["rec_grant"])
            pat = fx["patient_1"] if idx == 1 else fx["patient_2"]
            return c.post(
                "/api/v1/queue/tokens/",
                data={
                    "patient_id": str(pat.id),
                    "department_id": str(fx["opd_dept"].id),
                    "doctor_id": str(fx["doc_profile_1"].id),
                    "priority": 3,
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"pg-walkin-tok-{idx}",
            )
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        tok_res = list(pool.map(do_walkin_token, [1, 2]))

    assert [r.status_code for r in tok_res] == [201, 201]
    nums = [r.json()["data"]["display_token"] for r in tok_res]
    assert len(set(nums)) == 2


@pytest.mark.django_db
def test_queue_lifecycle_skip_recall_opd_delegation_counter_allowlist_and_display():
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    appt = _seed_confirmed_appointment(fx, hour=10, minute=0)

    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    doc_opd = APIClient()
    _attach_session(doc_opd, fx["doc_user_1"], fx["doc1_grant"])
    doc_cardio = APIClient()
    _attach_session(doc_cardio, fx["doc_user_2"], fx["doc2_grant"])

    ci_res = rec.post(
        f"/api/v1/appointments/{appt.id}/check-in/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY="lifecycle-ci-1",
    )
    assert ci_res.status_code == 200
    token_id = ci_res.json()["data"]["token_id"]
    enc_id = ci_res.json()["data"]["encounter_id"]

    # Untrusted / patient-PHI / cross-department counter_label rejected WITHOUT echo
    for bad_label in (
        "FreeTextRoom99",
        "Reception Desk 1",
        f"{fx['patient_1'].first_name} Rao",
        fx["patient_1"].uhid,
    ):
        bad_call = rec.post(
            f"/api/v1/queue/tokens/{token_id}/call/",
            data={"counter_label": bad_label},
            format="json",
        )
        assert bad_call.status_code == 400
        assert bad_label not in str(bad_call.content)

    # Invalid transition waiting -> complete rejected 409
    assert (
        doc_opd.post(
            f"/api/v1/queue/tokens/{token_id}/complete/", data={}, format="json"
        ).status_code
        == 409
    )

    # Valid call with approved counter_label
    call_res = rec.post(
        f"/api/v1/queue/tokens/{token_id}/call/",
        data={"counter_label": "Counter 1"},
        format="json",
    )
    assert call_res.status_code == 200
    assert call_res.json()["data"]["status"] == QueueTokenStatus.CALLED
    assert call_res.json()["data"]["counter_label"] == "Counter 1"

    # Skip with mandatory reason -> skipped
    assert (
        rec.post(
            f"/api/v1/queue/tokens/{token_id}/skip/",
            data={"reason": "   "},
            format="json",
        ).status_code
        == 400
    )
    skip_res = rec.post(
        f"/api/v1/queue/tokens/{token_id}/skip/",
        data={"reason": "Patient temporarily stepped out"},
        format="json",
    )
    assert skip_res.status_code == 200
    assert skip_res.json()["data"]["status"] == QueueTokenStatus.SKIPPED

    # Skipped token can be recalled (nonterminal 'recalled')
    recall_res = rec.post(
        f"/api/v1/queue/tokens/{token_id}/recall/",
        data={"counter_label": "OPD Room 1"},
        format="json",
    )
    assert recall_res.status_code == 200
    assert recall_res.json()["data"]["status"] == QueueTokenStatus.RECALLED
    assert recall_res.json()["data"]["counter_label"] == "OPD Room 1"

    # Safe display board exposes zero PHI (no patient name, no UHID)
    display = rec.get(f"/api/v1/queue/display/?department_id={fx['opd_dept'].id}")
    assert display.status_code == 200
    disp_data = display.json()["data"]
    assert len(disp_data["tokens"]) == 1
    row = disp_data["tokens"][0]
    assert set(row.keys()) == {
        "id",
        "token_number",
        "display_token",
        "status",
        "priority",
        "counter_label",
        "updated_at",
    }
    assert fx["patient_1"].first_name not in str(disp_data)
    assert fx["patient_1"].uhid not in str(disp_data)

    # Secondary board path also resolves cleanly
    board_res = rec.get(f"/api/v1/queue/boards/{fx['opd_dept'].id}/display/")
    assert board_res.status_code == 200
    assert board_res.json()["data"]["tokens"][0]["display_token"] == row["display_token"]

    # Reception (R-05) cannot start or complete clinical consultation (403)
    assert (
        rec.post(f"/api/v1/queue/tokens/{token_id}/start/", data={}, format="json").status_code
        == 403
    )
    # Cross-department doctor (Cardiology R-03) blocked (403)
    assert doc_cardio.get(f"/api/v1/queue/tokens/{token_id}/").status_code == 403
    assert (
        doc_cardio.post(
            f"/api/v1/queue/tokens/{token_id}/start/", data={}, format="json"
        ).status_code
        == 403
    )

    # OPD Doctor (R-03) starts consultation -> delegates to Encounter + Appointment
    start_res = doc_opd.post(f"/api/v1/queue/tokens/{token_id}/start/", data={}, format="json")
    assert start_res.status_code == 200
    assert start_res.json()["data"]["status"] == QueueTokenStatus.IN_SERVICE
    enc = Encounter.objects.get(id=enc_id)
    assert enc.status == EncounterStatus.IN_PROGRESS
    appt.refresh_from_db()
    assert appt.status == AppointmentStatus.IN_CONSULTATION

    # OPD Doctor (R-03) completes token -> Encounter completed + Appointment completed
    comp_res = doc_opd.post(
        f"/api/v1/queue/tokens/{token_id}/complete/", data={}, format="json"
    )
    assert comp_res.status_code == 200
    assert comp_res.json()["data"]["status"] == QueueTokenStatus.COMPLETED
    enc.refresh_from_db()
    appt.refresh_from_db()
    assert enc.status == EncounterStatus.COMPLETED
    assert appt.status == AppointmentStatus.COMPLETED

    # Completed token cannot be recalled/started
    assert (
        rec.post(
            f"/api/v1/queue/tokens/{token_id}/recall/", data={}, format="json"
        ).status_code
        == 409
    )
    assert AuditEvent.objects.filter(
        action="auth.permission_denied", module_code="FR-QUE", outcome=AuditOutcome.DENIED
    ).exists()


async def _drive_ws(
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
    close_code: int | None = None

    async def receive():
        return await incoming.get()

    async def send(message: dict):
        nonlocal accepted, close_code
        msg_type = message["type"]
        if msg_type == "websocket.accept":
            accepted = True
        elif msg_type == "websocket.close":
            close_code = message.get("code")
        elif msg_type == "websocket.send":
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
@override_settings(
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
)
def test_websocket_queue_scoping_zero_phi_and_rest_resync():
    """Live ASGI WebSocket test verifying workspace/department scope & zero-PHI events."""
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])
    appt = _seed_confirmed_appointment(fx, hour=10, minute=30)

    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    doc_opd = APIClient()
    _attach_session(doc_opd, fx["doc_user_1"], fx["doc1_grant"])
    doc_cardio = APIClient()
    _attach_session(doc_cardio, fx["doc_user_2"], fx["doc2_grant"])

    cookie_name = django_settings.SESSION_COOKIE_NAME
    rec_headers = [
        (b"host", b"127.0.0.1:8000"),
        (b"origin", b"http://127.0.0.1:8000"),
        (b"cookie", f"{cookie_name}={rec.cookies[cookie_name].value}".encode("ascii")),
    ]
    doc1_headers = [
        (b"host", b"127.0.0.1:8000"),
        (b"origin", b"http://127.0.0.1:8000"),
        (b"cookie", f"{cookie_name}={doc_opd.cookies[cookie_name].value}".encode("ascii")),
    ]
    doc2_headers = [
        (b"host", b"127.0.0.1:8000"),
        (b"origin", b"http://127.0.0.1:8000"),
        (b"cookie", f"{cookie_name}={doc_cardio.cookies[cookie_name].value}".encode("ascii")),
    ]
    connections.close_all()

    async def _run():
        base_headers = [
            (b"host", b"127.0.0.1:8000"),
            (b"origin", b"http://127.0.0.1:8000"),
        ]
        # Anonymous client with valid origin rejected 4401 by WorkspaceNotificationConsumer
        acc_anon, code_anon, _ = await _drive_ws(
            "/ws/v1/workspace/reception/", headers=base_headers
        )
        assert acc_anon is False
        assert code_anon == 4401

        # Cross-department request rejected 4403
        acc_cross, code_cross, _ = await _drive_ws(
            "/ws/v1/workspace/doctor/",
            headers=doc2_headers,
            query_string=f"department_id={fx['opd_dept'].id}".encode("ascii"),
        )
        assert acc_cross is False
        assert code_cross == 4403

        ci_result = {}

        async def _trigger_checkin():
            res = await sync_to_async(
                lambda: rec.post(
                    f"/api/v1/appointments/{appt.id}/check-in/",
                    data={"counter_label": "OPD Room 1"},
                    format="json",
                    HTTP_IDEMPOTENCY_KEY="ws-ci-live-1",
                ),
                thread_sensitive=True,
            )()
            ci_result["res"] = res

        # Reception WS receives appointment.status_changed + queue.token.created (+ notification.created wakeup) without PHI
        acc_rec, _, rec_msgs = await _drive_ws(
            "/ws/v1/workspace/reception/",
            headers=rec_headers,
            on_connected=_trigger_checkin,
        )
        assert acc_rec is True
        assert ci_result["res"].status_code == 200
        display_tok = ci_result["res"].json()["data"]["display_token"]

        domain_msgs = [
            m for m in rec_msgs if m.get("event_type") != "workspace.ws.connected"
        ]
        domain_events = {m["event_type"] for m in domain_msgs}
        assert {"appointment.status_changed", "queue.token.created"}.issubset(
            domain_events
        )
        assert domain_events <= {
            "appointment.status_changed",
            "queue.token.created",
            "notification.created",
        }
        for m in domain_msgs:
            await validate_realtime_envelope_async(m)
            assert fx["patient_1"].first_name not in str(m)
            assert fx["patient_1"].uhid not in str(m)

        # Concurrently connect OPD doctor & Cardiology doctor while /call/ triggers on OPD token
        token_id = ci_result["res"].json()["data"]["token_id"]

        async def _trigger_call():
            res = await sync_to_async(
                lambda: rec.post(
                    f"/api/v1/queue/tokens/{token_id}/call/",
                    data={"counter_label": "Counter 1"},
                    format="json",
                ),
                thread_sensitive=True,
            )()
            assert res.status_code == 200

        (acc_doc1, _, doc1_msgs), (acc_doc2, _, doc2_msgs) = await asyncio.gather(
            _drive_ws(
                "/ws/v1/workspace/doctor/",
                headers=doc1_headers,
                query_string=f"department_id={fx['opd_dept'].id}".encode("ascii"),
                on_connected=_trigger_call,
            ),
            _drive_ws(
                "/ws/v1/workspace/doctor/",
                headers=doc2_headers,
                query_string=f"department_id={fx['cardio_dept'].id}".encode("ascii"),
            ),
        )
        assert acc_doc1 is True
        assert any(m.get("event_type") == "queue.token.called" for m in doc1_msgs)
        assert acc_doc2 is True
        assert all(
            m.get("event_type") == "workspace.ws.connected" for m in doc2_msgs
        )

        # REST resync remains authoritative
        resync = await sync_to_async(
            lambda: rec.get(f"/api/v1/queue/display/?department_id={fx['opd_dept'].id}"),
            thread_sensitive=True,
        )()
        assert resync.status_code == 200
        assert resync.json()["data"]["tokens"][0]["display_token"] == display_tok
        assert resync.json()["data"]["tokens"][0]["status"] == QueueTokenStatus.CALLED

    asyncio.run(_run())


@pytest.mark.django_db
def test_queue_cancel_priority_ordering_departments_search_and_public_display():
    fx = seed_appointment_fixtures()
    _grant_que_permissions()
    _seed_approved_counters(fx["opd_dept"], fx["rec_dept"])

    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    doc_opd = APIClient()
    _attach_session(doc_opd, fx["doc_user_1"], fx["doc1_grant"])
    doc_cardio = APIClient()
    _attach_session(doc_cardio, fx["doc_user_2"], fx["doc2_grant"])
    anon = APIClient()

    # 1. Clinical departments metadata is R-05 hospital-wide and R-03 department-scoped
    depts_rec = rec.get("/api/v1/queue/departments/")
    assert depts_rec.status_code == 200
    dept_codes = {d["code"]: d for d in depts_rec.json()["data"]}
    assert "OPD-GEN" in dept_codes
    assert dept_codes["OPD-GEN"]["approved_counters"] == ["Counter 1", "OPD Room 1"]
    depts_doc = doc_opd.get("/api/v1/queue/departments/")
    assert depts_doc.status_code == 200
    assert [d["code"] for d in depts_doc.json()["data"]] == ["OPD-GEN"]

    # 2. Urgent appointment check-in defaults to priority 2, routine walk-in defaults to priority 3
    urgent_appt = _seed_confirmed_appointment(fx, hour=11, minute=0)
    urgent_appt.visit_type = "urgent"
    urgent_appt.save(update_fields=["visit_type"])

    ci_urgent = rec.post(
        f"/api/v1/appointments/{urgent_appt.id}/check-in/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY="que-prio-ci-1",
    )
    assert ci_urgent.status_code == 200
    tok_urgent_id = ci_urgent.json()["data"]["token_id"]
    assert ci_urgent.json()["data"]["queue_token"]["priority"] == 2

    tok_routine = rec.post(
        "/api/v1/queue/tokens/",
        data={
            "patient_id": str(fx["patient_2"].id),
            "department_id": str(fx["opd_dept"].id),
            "doctor_id": str(fx["doc_profile_1"].id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="que-prio-walkin-2",
    )
    assert tok_routine.status_code == 201
    tok_routine_id = tok_routine.json()["data"]["id"]
    assert tok_routine.json()["data"]["priority"] == 3

    # Priority-first ordering places P2 urgent ahead of P3 normal; search filters cleanly
    listed = rec.get(f"/api/v1/queue/tokens/?department_id={fx['opd_dept'].id}&active_only=true")
    assert listed.status_code == 200
    assert [r["id"] for r in listed.json()["data"]] == [tok_urgent_id, tok_routine_id]
    searched = rec.get(f"/api/v1/queue/tokens/?search={fx['patient_2'].uhid}")
    assert searched.status_code == 200
    assert [r["id"] for r in searched.json()["data"]] == [tok_routine_id]

    # 3. Priority escalation & version conflict enforcement
    escalate = doc_opd.post(
        f"/api/v1/queue/tokens/{tok_routine_id}/priority/",
        data={"priority": 1, "reason": "Acute chest distress", "expected_version": 1},
        format="json",
    )
    assert escalate.status_code == 200
    assert escalate.json()["data"]["priority"] == 1
    assert escalate.json()["data"]["version"] == 2

    # Stale version conflict 409; cross-department R-03 blocked 403
    assert (
        doc_opd.post(
            f"/api/v1/queue/tokens/{tok_routine_id}/priority/",
            data={"priority": 3, "expected_version": 1},
            format="json",
        ).status_code
        == 409
    )
    assert (
        doc_cardio.post(
            f"/api/v1/queue/tokens/{tok_routine_id}/priority/",
            data={"priority": 4, "expected_version": 2},
            format="json",
        ).status_code
        == 403
    )

    reordered = rec.get(f"/api/v1/queue/tokens/?department_id={fx['opd_dept'].id}&active_only=true")
    assert [r["id"] for r in reordered.json()["data"]] == [tok_routine_id, tok_urgent_id]

    # Call escalated P1 token so public display splits Now Serving vs Waiting Next
    assert (
        rec.post(
            f"/api/v1/queue/tokens/{tok_routine_id}/call/",
            data={"counter_label": "Counter 1", "expected_version": 2},
            format="json",
        ).status_code
        == 200
    )

    # 4. Unauthenticated public display exposes zero PHI and rejects non-clinical depts
    assert anon.get("/api/v1/queue/tokens/").status_code == 401
    assert anon.get(f"/api/v1/queue/tokens/{tok_routine_id}/").status_code == 401
    assert (
        anon.get(f"/api/v1/queue/public-display/?department_id={fx['rec_dept'].id}").status_code
        == 404
    )
    pub = anon.get(f"/api/v1/queue/public-display/?department_id={fx['opd_dept'].id}")
    assert pub.status_code == 200
    pub_data = pub.json()["data"]
    assert pub_data["department_code"] == "OPD-GEN"
    assert len(pub_data["now_serving"]) == 1
    assert len(pub_data["waiting_next"]) == 1
    assert pub_data["summary"]["called"] == 1
    assert pub_data["summary"]["waiting"] == 1
    for section in ("now_serving", "waiting_next", "tokens"):
        for item in pub_data[section]:
            assert set(item.keys()) == {
                "display_token",
                "status",
                "counter_label",
            }
    pub_dump = str(pub_data)
    for forbidden in (
        fx["patient_1"].first_name,
        fx["patient_1"].uhid,
        fx["patient_2"].first_name,
        fx["patient_2"].uhid,
        "Acute chest distress",
        str(tok_routine_id),
        str(tok_urgent_id),
    ):
        assert forbidden not in pub_dump

    # 5. Queue token cancellation: R-03 denied 403, R-05 cancels with reason & frees active constraint
    assert (
        doc_opd.post(
            f"/api/v1/queue/tokens/{tok_urgent_id}/cancel/",
            data={"reason": "Doctor cannot cancel", "expected_version": 1},
            format="json",
        ).status_code
        == 403
    )
    assert (
        rec.post(
            f"/api/v1/queue/tokens/{tok_urgent_id}/cancel/",
            data={"reason": "   ", "expected_version": 1},
            format="json",
        ).status_code
        == 400
    )
    cancel_res = rec.post(
        f"/api/v1/queue/tokens/{tok_urgent_id}/cancel/",
        data={"reason": "Patient left OPD waiting area", "expected_version": 1},
        format="json",
        HTTP_IDEMPOTENCY_KEY="que-cancel-idemp-1",
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["data"]["status"] == QueueTokenStatus.CANCELLED
    assert cancel_res.json()["data"]["cancel_reason"] == "Patient left OPD waiting area"
    assert AuditEvent.objects.filter(
        action="queue.token.cancelled", module_code="FR-QUE", outcome=AuditOutcome.SUCCESS
    ).exists()

    # Same-key replay returns 200 without failing version conflict
    replay_cancel = rec.post(
        f"/api/v1/queue/tokens/{tok_urgent_id}/cancel/",
        data={"reason": "Patient left OPD waiting area", "expected_version": 1},
        format="json",
        HTTP_IDEMPOTENCY_KEY="que-cancel-idemp-1",
    )
    assert replay_cancel.status_code == 200
    assert replay_cancel.json()["data"]["version"] == cancel_res.json()["data"]["version"]

    # Cancelled token leaves public display cleanly and cannot be recalled
    assert (
        rec.post(
            f"/api/v1/queue/tokens/{tok_urgent_id}/recall/",
            data={},
            format="json",
        ).status_code
        == 409
    )
    pub_after_cancel = anon.get(f"/api/v1/queue/public-display/?department_id={fx['opd_dept'].id}")
    pub_after_cancel_data = pub_after_cancel.json()["data"]
    assert len(pub_after_cancel_data["waiting_next"]) == 0
    assert all(
        item["display_token"] != cancel_res.json()["data"]["display_token"]
        for section in ("now_serving", "waiting_next", "tokens")
        for item in pub_after_cancel_data[section]
    )

