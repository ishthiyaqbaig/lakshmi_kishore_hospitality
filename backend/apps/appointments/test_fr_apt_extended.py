import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from django.db import close_old_connections
from rest_framework.test import APIClient

from apps.appointments.models import Appointment, AppointmentStatus
from apps.appointments.test_queue_checkin import _grant_que_permissions
from apps.appointments.tests import _attach_session, _ist_iso, seed_appointment_fixtures
from apps.audit.models import AuditEvent
from apps.common.exceptions import NextCareApiError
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
from apps.integration.models import IntegrationOutbox
from apps.notifications.models import Notification
from apps.opd.services import ensure_encounter
from apps.patients.models import IdentityStatus


def _attach_patient_portal_user(fx):
    pat_user = fx["pat_user"]
    role_pat = Role.objects.get(code="R-14")
    perm_own, _ = Permission.objects.get_or_create(
        module_code="FR-POR",
        resource_code="own_records",
        action=PermissionAction.VIEW,
    )
    RolePermission.objects.get_or_create(
        role=role_pat,
        permission=perm_own,
        scope_type=ScopeType.SELF,
    )
    fx["patient_1"].portal_user = pat_user
    fx["patient_1"].identity_status = IdentityStatus.VERIFIED
    fx["patient_1"].save(update_fields=["portal_user", "identity_status"])
    client = APIClient()
    _attach_session(client, pat_user, fx["pat_grant"])
    return client


def _grant_admin_master_data(fx):
    from django.utils import timezone

    now = timezone.now()
    r01, _ = Role.objects.get_or_create(code="R-01", defaults={"name": "Hospital Administrator"})
    for act in (PermissionAction.VIEW, PermissionAction.CONFIGURE):
        p, _ = Permission.objects.get_or_create(
            module_code="FR-ADM", resource_code="master_data", action=act
        )
        RolePermission.objects.get_or_create(role=r01, permission=p, scope_type=ScopeType.HOSPITAL)
    ws_admin, _ = Workspace.objects.get_or_create(
        slug="administration",
        defaults={"portal_index": 0, "name": "Administration", "audience": "staff"},
    )
    adm_user = User.objects.create_user(
        username="apt.admin.tester",
        password="synthetic-password-only",
        first_name="Admin",
        last_name="Tester",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    ur = UserRole.objects.create(
        user=adm_user, role=r01, valid_from=now, assigned_by=adm_user, is_active=True
    )
    grant = WorkspaceGrant.objects.create(
        user_role=ur, workspace=ws_admin, valid_from=now, approved_by=adm_user
    )
    return adm_user, grant


@pytest.mark.django_db
def test_doctor_profile_and_schedule_crud_overlap_and_rbac():
    from django.utils import timezone

    fx = seed_appointment_fixtures()
    adm_user, adm_grant = _grant_admin_master_data(fx)

    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    adm = APIClient()
    _attach_session(adm, adm_user, adm_grant)
    doc_client = APIClient()
    _attach_session(doc_client, fx["doc_user_1"], fx["doc1_grant"])

    # R-01 Admin can manage doctors/schedules via FR-ADM:master_data, but CANNOT book appointments (403)
    assert (
        adm.post(
            "/api/v1/appointments/",
            data={
                "patient_id": str(fx["patient_1"].id),
                "doctor_id": str(fx["doc_profile_1"].id),
                "department_id": str(fx["opd_dept"].id),
                "start_at": _ist_iso(date(2026, 12, 7), 9, 0),
                "service_code": "CONS-OPD-GEN",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="adm-book-denied",
        ).status_code
        == 403
    )

    # Non-R-03 staff user (billing) is excluded from eligible-staff and rejected 400
    assert (
        adm.post(
            "/api/v1/appointments/doctors/",
            data={
                "user_id": str(fx["bil_user"].id),
                "registration_number": "APMC-BIL-BAD",
                "department_id": str(fx["opd_dept"].id),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="doc-non-r03",
        ).status_code
        == 400
    )

    # Create a new active clinical staff account WITH R-03 role in OPD-GEN
    new_staff = User.objects.create_user(
        username="dr.new.clinical",
        password="synthetic-password-only",
        first_name="Sita",
        last_name="Devi",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    r03 = Role.objects.get(code="R-03")
    UserRole.objects.create(
        user=new_staff,
        role=r03,
        department=fx["opd_dept"],
        valid_from=timezone.now(),
        assigned_by=adm_user,
        is_active=True,
    )

    elig = adm.get("/api/v1/appointments/doctors/eligible-staff/?search=Sita")
    assert elig.status_code == 200
    assert [u["id"] for u in elig.json()["data"]] == [str(new_staff.id)]

    # Mismatched clinical department (Cardiology vs OPD-GEN R-03) rejected 400
    assert (
        adm.post(
            "/api/v1/appointments/doctors/",
            data={
                "user_id": str(new_staff.id),
                "registration_number": "APMC-WRONG-DEPT",
                "department_id": str(fx["cardio_dept"].id),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="doc-wrong-dept",
        ).status_code
        == 400
    )

    # Non-clinical REC department rejected 400
    bad_dept = adm.post(
        "/api/v1/appointments/doctors/",
        data={
            "user_id": str(new_staff.id),
            "registration_number": "APMC-NEW-01",
            "department_id": str(fx["rec_dept"].id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="doc-bad-dept",
    )
    assert bad_dept.status_code == 400

    # Doctor R-03 blocked from creating DoctorProfile / DoctorSchedule (403)
    doc_create_denied = doc_client.post(
        "/api/v1/appointments/doctors/",
        data={
            "user_id": str(new_staff.id),
            "registration_number": "APMC-NEW-01",
            "department_id": str(fx["opd_dept"].id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="doc-denied-create",
    )
    assert doc_create_denied.status_code == 403

    # Create DoctorProfile as Admin with Idempotency-Key + replay
    payload = {
        "user_id": str(new_staff.id),
        "registration_number": "APMC-NEW-01",
        "department_id": str(fx["opd_dept"].id),
        "consultation_duration_minutes": 20,
        "consultation_room_label": "OPD Room 2",
        "default_service_code": "CONS-OPD-GEN",
        "is_available_for_booking": True,
    }
    created = adm.post(
        "/api/v1/appointments/doctors/",
        data=payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="doc-create-1",
    )
    assert created.status_code == 201
    doc_id = created.json()["data"]["id"]
    replay = adm.post(
        "/api/v1/appointments/doctors/",
        data=payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="doc-create-1",
    )
    assert replay.status_code == 200
    assert replay.json()["data"]["id"] == doc_id

    # Create weekly DoctorSchedule + overlap check (409)
    s1 = rec.post(
        f"/api/v1/appointments/doctors/{doc_id}/schedules/",
        data={
            "weekday": 3,
            "start_time": "10:00",
            "end_time": "12:00",
            "slot_duration_minutes": 20,
            "effective_from": "2026-12-01",
            "is_active": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="sched-create-1",
    )
    assert s1.status_code == 201
    sched_id = s1.json()["data"]["id"]

    overlap = rec.post(
        f"/api/v1/appointments/doctors/{doc_id}/schedules/",
        data={
            "weekday": 3,
            "start_time": "11:00",
            "end_time": "13:00",
            "slot_duration_minutes": 20,
            "effective_from": "2026-12-01",
            "is_active": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="sched-overlap-1",
    )
    assert overlap.status_code == 409
    assert overlap.json()["error"]["code"] == "SCHEDULE_WINDOW_OVERLAP"

    # Wednesday 2026-12-09 has 6 available slots (10:00..12:00 @ 20m)
    avail = rec.get(f"/api/v1/appointments/availability/?doctor_id={doc_id}&date=2026-12-09")
    assert avail.status_code == 200
    assert len(avail.json()["data"]["slots"]) == 6
    assert all(s["status"] == "available" for s in avail.json()["data"]["slots"])

    # Pause doctor booking -> slots become 'blocked'
    paused = adm.patch(
        f"/api/v1/appointments/doctors/{doc_id}/",
        data={"is_available_for_booking": False},
        format="json",
    )
    assert paused.status_code == 200
    avail_blocked = rec.get(
        f"/api/v1/appointments/availability/?doctor_id={doc_id}&date=2026-12-09"
    )
    assert all(s["status"] == "blocked" for s in avail_blocked.json()["data"]["slots"])

    # Deactivate schedule -> 0 slots generated
    deact = rec.patch(
        f"/api/v1/appointments/schedules/{sched_id}/",
        data={"is_active": False},
        format="json",
    )
    assert deact.status_code == 200
    assert deact.json()["data"]["is_active"] is False
    avail_empty = rec.get(
        f"/api/v1/appointments/availability/?doctor_id={doc_id}&date=2026-12-09"
    )
    assert avail_empty.json()["data"]["slots"] == []
    assert AuditEvent.objects.filter(
        module_code="FR-APT", resource_type__in=("DoctorProfile", "DoctorSchedule")
    ).count() >= 4


@pytest.mark.django_db
def test_patient_request_pending_until_reception_approval_or_rejection_and_history():
    fx = seed_appointment_fixtures()
    pat = _attach_patient_portal_user(fx)
    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    doc = APIClient()
    _attach_session(doc, fx["doc_user_1"], fx["doc1_grant"])
    cardio_doc = APIClient()
    _attach_session(cardio_doc, fx["doc_user_2"], fx["doc2_grant"])

    mon = date(2026, 12, 7)

    # Patient lists doctors and availability
    docs_res = pat.get("/api/v1/patient/doctors/")
    assert docs_res.status_code == 200
    assert len(docs_res.json()["data"]) >= 1

    avail_res = pat.get(
        f"/api/v1/patient/availability/?doctor_id={fx['doc_profile_1'].id}&date=2026-12-07"
    )
    assert avail_res.status_code == 200

    # Patient submits two slot requests -> MUST stay 'requested' (never auto-approved)
    req_1 = pat.post(
        "/api/v1/patient/appointments/",
        data={
            "doctor_id": str(fx["doc_profile_1"].id),
            "start_at": _ist_iso(mon, 9, 0),
            "visit_type": "new",
            "remarks": "Headache review",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="pat-req-1",
    )
    assert req_1.status_code == 201
    appt_1_id = req_1.json()["data"]["id"]
    assert req_1.json()["data"]["status"] == AppointmentStatus.REQUESTED
    assert req_1.json()["data"]["booking_source"] == "portal"

    # Duplicate same-patient pending request on same slot blocked 409
    dup_req = pat.post(
        "/api/v1/patient/appointments/",
        data={
            "doctor_id": str(fx["doc_profile_1"].id),
            "start_at": _ist_iso(mon, 9, 0),
            "visit_type": "new",
            "remarks": "Headache review",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="pat-req-dup",
    )
    assert dup_req.status_code == 409

    req_2 = pat.post(
        "/api/v1/patient/appointments/",
        data={
            "doctor_id": str(fx["doc_profile_1"].id),
            "start_at": _ist_iso(mon, 9, 15),
            "visit_type": "follow_up",
            "remarks": "Lab follow up",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="pat-req-2",
    )
    assert req_2.status_code == 201
    appt_2_id = req_2.json()["data"]["id"]

    # Reception in-app notification & outbox emitted for apt.requested
    assert Notification.objects.filter(
        event_type="apt.requested", resource_id=uuid.UUID(appt_1_id)
    ).exists()
    assert IntegrationOutbox.objects.filter(
        aggregate_id=uuid.UUID(appt_1_id),
        payload__template_code="apt_requested",
    ).exists()

    # Check-in, queue token linking, and direct ensure_encounter MUST block unapproved 'requested' (409)
    _grant_que_permissions()
    premature_checkin = rec.post(
        f"/api/v1/appointments/{appt_1_id}/check-in/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY="premature-ci-1",
    )
    assert premature_checkin.status_code == 409

    premature_queue = rec.post(
        "/api/v1/queue/tokens/",
        data={
            "patient_id": str(fx["patient_1"].id),
            "department_id": str(fx["opd_dept"].id),
            "doctor_id": str(fx["doc_profile_1"].id),
            "appointment_id": appt_1_id,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="premature-q-1",
    )
    assert premature_queue.status_code == 409
    assert premature_queue.json()["error"]["code"] == "APPOINTMENT_INVALID_TRANSITION"

    with pytest.raises(NextCareApiError) as enc_exc:
        ensure_encounter(uuid.UUID(appt_1_id), actor_user=fx["rec_user"])
    assert enc_exc.value.status_code == 409

    # Patient & Doctor R-03 CANNOT approve or reject (403)
    assert (
        pat.post(
            f"/api/v1/appointments/{appt_1_id}/approve/",
            data={},
            format="json",
            HTTP_IDEMPOTENCY_KEY="pat-app-denied",
        ).status_code
        == 403
    )
    assert (
        doc.post(
            f"/api/v1/appointments/{appt_1_id}/approve/",
            data={},
            format="json",
            HTTP_IDEMPOTENCY_KEY="doc-app-denied",
        ).status_code
        == 403
    )

    # Reception approves req_1 -> CONFIRMED, notifies patient/doctor/reception, audits approval
    approve_res = rec.post(
        f"/api/v1/appointments/{appt_1_id}/approve/",
        data={"remarks": "Approved for morning OPD"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="rec-app-1",
    )
    assert approve_res.status_code == 200
    assert approve_res.json()["data"]["status"] == AppointmentStatus.CONFIRMED
    assert approve_res.json()["data"]["approved_by_id"] == str(fx["rec_user"].id)

    # Patient portal user received confirmed notification (zero PHI)
    assert Notification.objects.filter(
        recipient_user=fx["pat_user"],
        event_type="apt.confirmed",
        resource_id=uuid.UUID(appt_1_id),
    ).exists()

    # Reject requires non-blank reason (400), then transitions appt_2 -> REJECTED
    bad_reject = rec.post(
        f"/api/v1/appointments/{appt_2_id}/reject/",
        data={"reason": "   "},
        format="json",
        HTTP_IDEMPOTENCY_KEY="rec-rej-blank",
    )
    assert bad_reject.status_code == 400

    reject_res = rec.post(
        f"/api/v1/appointments/{appt_2_id}/reject/",
        data={"reason": "Doctor attending urgent OT"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="rec-rej-2",
    )
    assert reject_res.status_code == 200
    assert reject_res.json()["data"]["status"] == AppointmentStatus.REJECTED
    assert reject_res.json()["data"]["reject_reason"] == "Doctor attending urgent OT"

    # Cannot approve an already rejected appointment (409)
    assert (
        rec.post(
            f"/api/v1/appointments/{appt_2_id}/approve/",
            data={},
            format="json",
            HTTP_IDEMPOTENCY_KEY="rec-app-after-rej",
        ).status_code
        == 409
    )

    # Reminder idempotency replay vs distinct reminder key + No-show + History
    rem_res = rec.post(
        f"/api/v1/appointments/{appt_1_id}/remind/",
        data={"channel": "in_app"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="rec-remind-1",
    )
    assert rem_res.status_code == 200
    rem_replay = rec.post(
        f"/api/v1/appointments/{appt_1_id}/remind/",
        data={"channel": "in_app"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="rec-remind-1",
    )
    assert rem_replay.status_code == 200
    assert (
        IntegrationOutbox.objects.filter(
            aggregate_id=uuid.UUID(appt_1_id), payload__template_code="apt_reminder"
        ).count()
        == 1
    )
    assert (
        Notification.objects.filter(
            recipient_user=fx["pat_user"],
            resource_id=uuid.UUID(appt_1_id),
            event_key__startswith="apt-reminder-pat-",
        ).count()
        == 1
    )

    rem_res_2 = rec.post(
        f"/api/v1/appointments/{appt_1_id}/remind/",
        data={"channel": "in_app"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="rec-remind-2",
    )
    assert rem_res_2.status_code == 200
    assert (
        IntegrationOutbox.objects.filter(
            aggregate_id=uuid.UUID(appt_1_id), payload__template_code="apt_reminder"
        ).count()
        == 2
    )
    assert (
        Notification.objects.filter(
            recipient_user=fx["pat_user"],
            resource_id=uuid.UUID(appt_1_id),
            event_key__startswith="apt-reminder-pat-",
        ).count()
        == 2
    )

    hist_rec = rec.get(f"/api/v1/appointments/{appt_1_id}/history/")
    assert hist_rec.status_code == 200
    actions = [e["action"] for e in hist_rec.json()["data"]["events"]]
    assert "appointment.requested" in actions
    assert "appointment.approved" in actions
    assert "appointment.reminder_queued" in actions

    # Department scope enforced on history (Cardiology R-03 blocked on OPD-GEN appointment)
    assert doc.get(f"/api/v1/appointments/{appt_1_id}/history/").status_code == 200
    assert cardio_doc.get(f"/api/v1/appointments/{appt_1_id}/history/").status_code == 403

    # No-show releases slot cleanly
    ns_res = rec.post(
        f"/api/v1/appointments/{appt_1_id}/no-show/",
        data={"reason": "Patient did not arrive within grace window"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="rec-noshow-1",
    )
    assert ns_res.status_code == 200
    assert ns_res.json()["data"]["status"] == AppointmentStatus.NO_SHOW

    # Cross-patient self-cancel blocked (404) & own self-cancel works on fresh request
    other_appt = Appointment.objects.create(
        appointment_number="APT-2026-998877",
        patient=fx["patient_2"],
        doctor=fx["doc_profile_1"],
        department=fx["opd_dept"],
        schedule=fx["sched_1"],
        service=fx["svc_gen"],
        service_code="CONS-OPD-GEN",
        appointment_date=mon,
        start_at=Appointment.objects.get(id=appt_1_id).start_at,
        end_at=Appointment.objects.get(id=appt_1_id).end_at,
        status=AppointmentStatus.REQUESTED,
    )
    assert (
        pat.post(
            f"/api/v1/patient/appointments/{other_appt.id}/cancel/",
            data={"reason": "Not mine"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="pat-cancel-other",
        ).status_code
        == 404
    )

    own_req = pat.post(
        "/api/v1/patient/appointments/",
        data={
            "doctor_id": str(fx["doc_profile_1"].id),
            "start_at": _ist_iso(mon, 9, 30),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="pat-req-3",
    ).json()["data"]
    self_cancel = pat.post(
        f"/api/v1/patient/appointments/{own_req['id']}/cancel/",
        data={"reason": "Unable to travel"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="pat-cancel-own-3",
    )
    assert self_cancel.status_code == 200
    assert self_cancel.json()["data"]["status"] == AppointmentStatus.CANCELLED


@pytest.mark.django_db(transaction=True)
def test_concurrent_approve_vs_counter_booking_allows_single_pg_winner():
    """Simultaneous approval of pending patient request and counter booking allow exactly 1 winner."""
    fx = seed_appointment_fixtures()
    pat = _attach_patient_portal_user(fx)
    mon = date(2026, 12, 7)

    req_res = pat.post(
        "/api/v1/patient/appointments/",
        data={
            "doctor_id": str(fx["doc_profile_1"].id),
            "start_at": _ist_iso(mon, 10, 30),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="conc-pat-req",
    )
    assert req_res.status_code == 201
    pending_id = req_res.json()["data"]["id"]

    def worker(kind: str):
        close_old_connections()
        c = APIClient()
        _attach_session(c, fx["rec_user"], fx["rec_grant"])
        if kind == "approve":
            return c.post(
                f"/api/v1/appointments/{pending_id}/approve/",
                data={},
                format="json",
                HTTP_IDEMPOTENCY_KEY="conc-approve-1",
            )
        return c.post(
            "/api/v1/appointments/",
            data={
                "patient_id": str(fx["patient_2"].id),
                "doctor_id": str(fx["doc_profile_1"].id),
                "department_id": str(fx["opd_dept"].id),
                "start_at": _ist_iso(mon, 10, 30),
                "end_at": _ist_iso(mon, 10, 45),
                "service_code": "CONS-OPD-GEN",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="conc-counter-1",
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        resps = list(pool.map(worker, ["approve", "book"]))

    codes = sorted(r.status_code for r in resps)
    assert codes in ([200, 409], [201, 409])
    loser = next(r for r in resps if r.status_code == 409)
    assert loser.json()["error"]["code"] == "APPOINTMENT_SLOT_UNAVAILABLE"
    assert (
        Appointment.objects.filter(
            doctor=fx["doc_profile_1"], status=AppointmentStatus.CONFIRMED
        ).count()
        == 1
    )


@pytest.mark.django_db(transaction=True)
def test_concurrent_doctor_schedule_overlap_allows_single_pg_winner():
    """Simultaneous overlapping DoctorSchedule POSTs for the same doctor allow only 1 winner."""
    fx = seed_appointment_fixtures()
    doc_id = fx["doc_profile_1"].id

    def attempt_sched(idx: int):
        close_old_connections()
        c = APIClient()
        _attach_session(c, fx["rec_user"], fx["rec_grant"])
        return c.post(
            f"/api/v1/appointments/doctors/{doc_id}/schedules/",
            data={
                "weekday": 4,
                "start_time": "10:00" if idx == 1 else "11:00",
                "end_time": "12:00" if idx == 1 else "13:00",
                "slot_duration_minutes": 15,
                "effective_from": "2026-12-01",
                "is_active": True,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"conc-sched-{idx}",
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        resps = list(pool.map(attempt_sched, [1, 2]))

    codes = sorted(r.status_code for r in resps)
    assert codes == [201, 409]
    loser = next(r for r in resps if r.status_code == 409)
    assert loser.json()["error"]["code"] == "SCHEDULE_WINDOW_OVERLAP"
