import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import (
    Department,
    DocumentNumberSequence,
    HospitalProfile,
    ServiceCatalog,
    Specialization,
)
from apps.appointments.models import (
    Appointment,
    AppointmentStatus,
    DoctorProfile,
    DoctorSchedule,
)
from apps.appointments.services import require_clinical_patient_for_appointment
from apps.audit.models import AuditEvent, AuditOutcome


def test_pre_registration_appointment_cannot_cross_clinical_boundary():
    class DepartmentStub:
        hospital_id = uuid.uuid4()

    class AppointmentStub:
        patient_id = None
        department = DepartmentStub()

    with pytest.raises(Exception, match="Clinical patient verification is required"):
        require_clinical_patient_for_appointment(AppointmentStub())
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
from apps.iam.services import hash_session_token
from apps.integration.models import IntegrationOutbox
from apps.patients.models import IdentityStatus, Patient, PatientType

IST_ZONE = ZoneInfo("Asia/Kolkata")


def _attach_session(client: APIClient, user: User, grant: WorkspaceGrant) -> UserSession:
    raw_token = f"tok-{uuid.uuid4()}"
    user_session = UserSession.objects.create(
        user=user,
        session_hash=hash_session_token(raw_token),
        active_grant=grant,
        expires_at=timezone.now() + timedelta(hours=2),
    )
    client.force_login(user)
    session = client.session
    session["nc_session_token"] = raw_token
    session["active_grant_id"] = str(grant.id)
    session["active_workspace_slug"] = grant.workspace.slug
    session.save()
    return user_session


def seed_appointment_fixtures():
    now = timezone.now()
    hospital, _ = HospitalProfile.objects.get_or_create(
        hospital_code="LKSH",
        defaults={
            "hospital_name": "LKSH Demo",
            "currency_code": "INR",
            "timezone_name": "Asia/Kolkata",
            "is_active": True,
        },
    )
    DocumentNumberSequence.objects.get_or_create(
        document_type="APPOINTMENT",
        financial_year="2026-27",
        defaults={"prefix": "APT", "current_value": 1000, "padding_length": 6},
    )

    rec_dept, _ = Department.objects.get_or_create(
        code="REC",
        defaults={
            "hospital": hospital,
            "name": "Reception & Front Office",
            "is_clinical": False,
            "allows_appointments": False,
            "is_active": True,
        },
    )
    opd_dept, _ = Department.objects.get_or_create(
        code="OPD-GEN",
        defaults={
            "hospital": hospital,
            "name": "General Medicine",
            "is_clinical": True,
            "allows_appointments": True,
            "is_active": True,
        },
    )
    cardio_dept, _ = Department.objects.get_or_create(
        code="OPD-CARD",
        defaults={
            "hospital": hospital,
            "name": "Cardiology",
            "is_clinical": True,
            "allows_appointments": True,
            "is_active": True,
        },
    )
    bil_dept, _ = Department.objects.get_or_create(
        code="BIL",
        defaults={
            "hospital": hospital,
            "name": "Billing",
            "is_clinical": False,
            "allows_appointments": False,
            "is_active": True,
        },
    )

    spec_gen, _ = Specialization.objects.get_or_create(
        code="GEN-MED", defaults={"name": "General Medicine", "is_active": True}
    )
    spec_card, _ = Specialization.objects.get_or_create(
        code="CARDIO", defaults={"name": "Cardiology", "is_active": True}
    )

    svc_gen, _ = ServiceCatalog.objects.get_or_create(
        service_code="CONS-OPD-GEN",
        defaults={
            "name": "General Medicine OPD Consultation",
            "service_category": "CONSULTATION",
            "department": opd_dept,
            "is_active": True,
        },
    )
    svc_card, _ = ServiceCatalog.objects.get_or_create(
        service_code="CONS-OPD-CARD",
        defaults={
            "name": "Cardiology OPD Consultation",
            "service_category": "CONSULTATION",
            "department": cardio_dept,
            "is_active": True,
        },
    )

    ws_rec, _ = Workspace.objects.get_or_create(
        slug="reception",
        defaults={"portal_index": 2, "name": "Reception", "audience": "staff", "requires_grant": True},
    )
    ws_doc, _ = Workspace.objects.get_or_create(
        slug="doctor",
        defaults={"portal_index": 3, "name": "Doctor", "audience": "staff", "requires_grant": True},
    )
    ws_bil, _ = Workspace.objects.get_or_create(
        slug="billing",
        defaults={"portal_index": 14, "name": "Billing", "audience": "staff", "requires_grant": True},
    )
    ws_pat, _ = Workspace.objects.get_or_create(
        slug="patient",
        defaults={"portal_index": 22, "name": "Patient", "audience": "patient", "requires_grant": True},
    )

    r05, _ = Role.objects.get_or_create(code="R-05", defaults={"name": "Receptionist", "is_system_role": True})
    r03, _ = Role.objects.get_or_create(code="R-03", defaults={"name": "Clinician", "is_system_role": True})
    r10, _ = Role.objects.get_or_create(code="R-10", defaults={"name": "Billing Clerk", "is_system_role": True})
    r14, _ = Role.objects.get_or_create(code="R-14", defaults={"name": "Patient", "is_system_role": True})

    perms = {}
    for act in (
        PermissionAction.VIEW,
        PermissionAction.CREATE,
        PermissionAction.UPDATE,
        PermissionAction.APPROVE,
        PermissionAction.CANCEL,
    ):
        perms[act], _ = Permission.objects.get_or_create(
            module_code="FR-APT", resource_code="appointment", action=act
        )
        RolePermission.objects.get_or_create(
            role=r05, permission=perms[act], scope_type=ScopeType.HOSPITAL
        )
    RolePermission.objects.get_or_create(
        role=r03, permission=perms[PermissionAction.VIEW], scope_type=ScopeType.DEPARTMENT
    )

    admin_user = User.objects.create_user(
        username=f"adm_{uuid.uuid4().hex[:6]}",
        password="synthetic-dev-password-only",
        first_name="Demo",
        last_name="Admin",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )

    rec_user = User.objects.create_user(
        username=f"rec_{uuid.uuid4().hex[:6]}",
        password="synthetic-dev-password-only",
        first_name="Front",
        last_name="Desk",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    rec_role = UserRole.objects.create(
        user=rec_user,
        role=r05,
        department=rec_dept,
        valid_from=now,
        assigned_by=admin_user,
        is_active=True,
    )
    rec_grant = WorkspaceGrant.objects.create(
        user_role=rec_role, workspace=ws_rec, valid_from=now, approved_by=admin_user
    )

    doc_user_1 = User.objects.create_user(
        username=f"doc1_{uuid.uuid4().hex[:6]}",
        password="synthetic-dev-password-only",
        first_name="Arjun",
        last_name="Sharma",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    doc1_role = UserRole.objects.create(
        user=doc_user_1,
        role=r03,
        department=opd_dept,
        valid_from=now,
        assigned_by=admin_user,
        is_active=True,
    )
    doc1_grant = WorkspaceGrant.objects.create(
        user_role=doc1_role, workspace=ws_doc, valid_from=now, approved_by=admin_user
    )

    doc_user_2 = User.objects.create_user(
        username=f"doc2_{uuid.uuid4().hex[:6]}",
        password="synthetic-dev-password-only",
        first_name="Meera",
        last_name="Nair",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    doc2_role = UserRole.objects.create(
        user=doc_user_2,
        role=r03,
        department=cardio_dept,
        valid_from=now,
        assigned_by=admin_user,
        is_active=True,
    )
    doc2_grant = WorkspaceGrant.objects.create(
        user_role=doc2_role, workspace=ws_doc, valid_from=now, approved_by=admin_user
    )

    bil_user = User.objects.create_user(
        username=f"bil_{uuid.uuid4().hex[:6]}",
        password="synthetic-dev-password-only",
        first_name="Cash",
        last_name="Billing",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    bil_role = UserRole.objects.create(
        user=bil_user,
        role=r10,
        department=bil_dept,
        valid_from=now,
        assigned_by=admin_user,
        is_active=True,
    )
    bil_grant = WorkspaceGrant.objects.create(
        user_role=bil_role, workspace=ws_bil, valid_from=now, approved_by=admin_user
    )

    pat_user = User.objects.create_user(
        username=f"patuser_{uuid.uuid4().hex[:6]}",
        password="synthetic-dev-password-only",
        first_name="Portal",
        last_name="Patient",
        identity_type=IdentityType.PATIENT,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    pat_role = UserRole.objects.create(
        user=pat_user,
        role=r14,
        department=None,
        valid_from=now,
        assigned_by=admin_user,
        is_active=True,
    )
    pat_grant = WorkspaceGrant.objects.create(
        user_role=pat_role, workspace=ws_pat, valid_from=now, approved_by=admin_user
    )

    doc_profile_1 = DoctorProfile.objects.create(
        user=doc_user_1,
        registration_number=f"MED-{uuid.uuid4().hex[:8].upper()}",
        department=opd_dept,
        specialization=spec_gen,
        consultation_duration_minutes=15,
        consultation_room_label="OPD Room 1",
        default_service=svc_gen,
        is_available_for_booking=True,
    )
    doc_profile_2 = DoctorProfile.objects.create(
        user=doc_user_2,
        registration_number=f"CARD-{uuid.uuid4().hex[:8].upper()}",
        department=cardio_dept,
        specialization=spec_card,
        consultation_duration_minutes=15,
        consultation_room_label="Cardio Room 2",
        default_service=svc_card,
        is_available_for_booking=True,
    )

    # Monday = 1 (2026-12-07 is a Monday)
    sched_1 = DoctorSchedule.objects.create(
        doctor=doc_profile_1,
        department=opd_dept,
        weekday=1,
        start_time=time(9, 0),
        end_time=time(11, 0),
        slot_duration_minutes=15,
        effective_from=date(2026, 1, 1),
        is_active=True,
    )
    # Tuesday = 2 (2026-12-08 is a Tuesday)
    sched_1_tue = DoctorSchedule.objects.create(
        doctor=doc_profile_1,
        department=opd_dept,
        weekday=2,
        start_time=time(10, 0),
        end_time=time(12, 0),
        slot_duration_minutes=15,
        effective_from=date(2026, 1, 1),
        is_active=True,
    )
    sched_2 = DoctorSchedule.objects.create(
        doctor=doc_profile_2,
        department=cardio_dept,
        weekday=1,
        start_time=time(14, 0),
        end_time=time(16, 0),
        slot_duration_minutes=15,
        effective_from=date(2026, 1, 1),
        is_active=True,
    )

    patient_1 = Patient.objects.create(
        hospital=hospital,
        uhid=f"NC-2026-{uuid.uuid4().int % 900000 + 100000}",
        patient_type=PatientType.REGULAR,
        first_name="Kiran",
        last_name="Rao",
        age_years_estimate=34,
        preferred_language="en",
        identity_status=IdentityStatus.UNVERIFIED,
    )
    patient_2 = Patient.objects.create(
        hospital=hospital,
        uhid=f"NC-2026-{uuid.uuid4().int % 900000 + 100000}",
        patient_type=PatientType.REGULAR,
        first_name="Lakshmi",
        last_name="Devi",
        age_years_estimate=42,
        preferred_language="te",
        identity_status=IdentityStatus.UNVERIFIED,
    )
    merged_patient = Patient.objects.create(
        hospital=hospital,
        uhid=f"NC-2026-{uuid.uuid4().int % 900000 + 100000}",
        patient_type=PatientType.REGULAR,
        first_name="Old",
        last_name="Alias",
        age_years_estimate=50,
        identity_status=IdentityStatus.MERGED,
        merged_into_patient=patient_1,
    )

    return {
        "hospital": hospital,
        "rec_dept": rec_dept,
        "opd_dept": opd_dept,
        "cardio_dept": cardio_dept,
        "svc_gen": svc_gen,
        "svc_card": svc_card,
        "rec_user": rec_user,
        "rec_grant": rec_grant,
        "doc_user_1": doc_user_1,
        "doc1_grant": doc1_grant,
        "doc_user_2": doc_user_2,
        "doc2_grant": doc2_grant,
        "bil_user": bil_user,
        "bil_grant": bil_grant,
        "pat_user": pat_user,
        "pat_grant": pat_grant,
        "doc_profile_1": doc_profile_1,
        "doc_profile_2": doc_profile_2,
        "sched_1": sched_1,
        "sched_1_tue": sched_1_tue,
        "sched_2": sched_2,
        "patient_1": patient_1,
        "patient_2": patient_2,
        "merged_patient": merged_patient,
    }


def _ist_iso(d: date, h: int, m: int) -> str:
    return datetime(d.year, d.month, d.day, h, m, tzinfo=IST_ZONE).isoformat()


@pytest.mark.django_db
def test_doctor_list_schedule_validation_and_availability():
    fx = seed_appointment_fixtures()
    client = APIClient()
    _attach_session(client, fx["rec_user"], fx["rec_grant"])

    # Invalid schedule checks at model validation level
    bad_sched = DoctorSchedule(
        doctor=fx["doc_profile_1"],
        department=fx["opd_dept"],
        weekday=9,
        start_time=time(11, 0),
        end_time=time(9, 0),
        slot_duration_minutes=0,
        effective_from=date(2026, 12, 10),
        effective_to=date(2026, 12, 1),
    )
    with pytest.raises(DjangoValidationError):
        bad_sched.clean()

    # Cross-department schedule check rejected
    cross_sched = DoctorSchedule(
        doctor=fx["doc_profile_1"],
        department=fx["cardio_dept"],
        weekday=3,
        start_time=time(9, 0),
        end_time=time(11, 0),
        slot_duration_minutes=15,
        effective_from=date(2026, 1, 1),
    )
    with pytest.raises(DjangoValidationError):
        cross_sched.clean()

    # List bookable doctors
    doc_res = client.get("/api/v1/appointments/doctors/?search=Arjun")
    assert doc_res.status_code == 200
    docs = doc_res.json()["data"]
    assert len(docs) == 1
    assert docs[0]["id"] == str(fx["doc_profile_1"].id)
    assert docs[0]["default_service_code"] == "CONS-OPD-GEN"
    assert len(docs[0]["schedules"]) == 2

    # Availability on Monday 2026-12-07 (09:00..11:00 @ 15m = 8 available slots)
    avail = client.get(
        f"/api/v1/appointments/availability/?doctor_id={fx['doc_profile_1'].id}&date=2026-12-07"
    )
    assert avail.status_code == 200
    avail_data = avail.json()["data"]
    assert avail_data["timezone"] == "Asia/Kolkata"
    assert len(avail_data["slots"]) == 8
    assert avail_data["slots"][0]["start_ist"] == "09:00"
    assert avail_data["slots"][0]["status"] == "available"
    assert avail_data["slots"][-1]["end_ist"] == "11:00"

    # Non-scheduled day (Sunday 2026-12-06) returns 0 slots
    sun_avail = client.get(
        f"/api/v1/appointments/availability/?doctor_id={fx['doc_profile_1'].id}&date=2026-12-06"
    )
    assert sun_avail.status_code == 200
    assert sun_avail.json()["data"]["slots"] == []


@pytest.mark.django_db
def test_booking_walk_in_schedule_validation_overlap_and_idempotency():
    fx = seed_appointment_fixtures()
    client = APIClient()
    _attach_session(client, fx["rec_user"], fx["rec_grant"])

    mon = date(2026, 12, 7)

    # 1. Missing and invalid Idempotency-Key fail closed
    base_payload = {
        "patient_id": str(fx["patient_1"].id),
        "doctor_id": str(fx["doc_profile_1"].id),
        "department_id": str(fx["opd_dept"].id),
        "start_at": _ist_iso(mon, 9, 0),
        "end_at": _ist_iso(mon, 9, 15),
        "visit_type": "new",
        "booking_source": "counter",
        "remarks": "Fever and cough",
        "service_code": "CONS-OPD-GEN",
    }
    missing_key_res = client.post("/api/v1/appointments/", data=base_payload, format="json")
    assert missing_key_res.status_code == 400
    assert missing_key_res.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"

    bad_key_res = client.post(
        "/api/v1/appointments/",
        data=base_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="bad key with spaces",
    )
    assert bad_key_res.status_code == 400
    assert bad_key_res.json()["error"]["code"] == "IDEMPOTENCY_KEY_INVALID"

    # 2. Booking outside doctor schedule rejected
    out_of_hours = dict(base_payload)
    out_of_hours["start_at"] = _ist_iso(mon, 13, 0)
    out_of_hours["end_at"] = _ist_iso(mon, 13, 15)
    ooh_res = client.post(
        "/api/v1/appointments/",
        data=out_of_hours,
        format="json",
        HTTP_IDEMPOTENCY_KEY="apt-ooh-1",
    )
    assert ooh_res.status_code == 400
    assert ooh_res.json()["error"]["code"] == "OUTSIDE_DOCTOR_SCHEDULE"

    # 3. Unaligned slot for scheduled booking rejected
    unaligned = dict(base_payload)
    unaligned["start_at"] = _ist_iso(mon, 9, 5)
    unaligned["end_at"] = _ist_iso(mon, 9, 20)
    unaligned_res = client.post(
        "/api/v1/appointments/",
        data=unaligned,
        format="json",
        HTTP_IDEMPOTENCY_KEY="apt-unaligned-1",
    )
    assert unaligned_res.status_code == 400
    assert unaligned_res.json()["error"]["code"] == "INVALID_APPOINTMENT_SLOT"

    # 4. Inactive/invalid service code rejected
    bad_svc = dict(base_payload)
    bad_svc["service_code"] = "FAKE-SERVICE"
    bad_svc_res = client.post(
        "/api/v1/appointments/",
        data=bad_svc,
        format="json",
        HTTP_IDEMPOTENCY_KEY="apt-bad-svc-1",
    )
    assert bad_svc_res.status_code == 400

    # 5. Merged patient rejected cleanly
    merged_payload = dict(base_payload)
    merged_payload["patient_id"] = str(fx["merged_patient"].id)
    merged_res = client.post(
        "/api/v1/appointments/",
        data=merged_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="apt-merged-1",
    )
    assert merged_res.status_code == 409
    assert merged_res.json()["error"]["code"] == "PATIENT_IDENTITY_MERGED"

    # 6. Successful scheduled booking
    ok_res = client.post(
        "/api/v1/appointments/",
        data=base_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="apt-book-1",
    )
    assert ok_res.status_code == 201
    appt_data = ok_res.json()["data"]
    assert appt_data["appointment_number"].startswith("APT-2026-")
    assert appt_data["status"] == "confirmed"
    assert appt_data["booking_source"] == "counter"
    assert appt_data["service_code"] == "CONS-OPD-GEN"
    assert appt_data["uhid"] == fx["patient_1"].uhid

    # Audit and INT-10A outbox created cleanly
    assert AuditEvent.objects.filter(
        action="appointment.booked", resource_id=uuid.UUID(appt_data["id"]), outcome=AuditOutcome.SUCCESS
    ).exists()
    assert IntegrationOutbox.objects.filter(
        aggregate_type="Appointment",
        aggregate_id=uuid.UUID(appt_data["id"]),
        event_type="communications.notification_requested.v1",
    ).exists()

    from apps.integration.models import InboxStatus, IntegrationInbox, OutboxStatus
    from apps.notifications.com_services import consume_in_app_outbox
    from apps.notifications.models import CommunicationDispatch

    event = IntegrationOutbox.objects.get(
        aggregate_id=appt_data["id"], event_type="communications.notification_requested.v1"
    )
    assert event.status == OutboxStatus.PUBLISHED
    assert IntegrationInbox.objects.get(
        consumer_name="FR-COM", event_id=event.event_id
    ).status == InboxStatus.PROCESSED
    dispatched = CommunicationDispatch.objects.filter(
        resource_id=appt_data["id"], event_type="apt.confirmed"
    )
    assert dispatched.filter(notification__isnull=False).exists()
    count = dispatched.count()
    assert consume_in_app_outbox(event.id) is False
    assert dispatched.count() == count

    # 7. Same-key replay returns 200 without duplicating appointment or audit
    replay_res = client.post(
        "/api/v1/appointments/",
        data=base_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="apt-book-1",
    )
    assert replay_res.status_code == 200
    assert replay_res.json()["data"]["id"] == appt_data["id"]
    assert Appointment.objects.count() == 1

    # 8. Same-key changed payload -> 409 IDEMPOTENCY_PAYLOAD_CONFLICT
    changed = dict(base_payload)
    changed["start_at"] = _ist_iso(mon, 9, 15)
    changed["end_at"] = _ist_iso(mon, 9, 30)
    conflict_res = client.post(
        "/api/v1/appointments/",
        data=changed,
        format="json",
        HTTP_IDEMPOTENCY_KEY="apt-book-1",
    )
    assert conflict_res.status_code == 409
    assert conflict_res.json()["error"]["code"] == "IDEMPOTENCY_PAYLOAD_CONFLICT"

    # 9. Different-key overlapping booking rejected with 409 APPOINTMENT_SLOT_UNAVAILABLE
    overlap_payload = dict(base_payload)
    overlap_payload["patient_id"] = str(fx["patient_2"].id)
    overlap_res = client.post(
        "/api/v1/appointments/",
        data=overlap_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="apt-overlap-diff-key",
    )
    assert overlap_res.status_code == 409
    assert overlap_res.json()["error"]["code"] == "APPOINTMENT_SLOT_UNAVAILABLE"

    # 10. Walk-in booking (omits end_at, derives 15-min duration inside schedule) on open 09:30 slot
    walkin_payload = {
        "patient_id": str(fx["patient_2"].id),
        "doctor_id": str(fx["doc_profile_1"].id),
        "department_id": str(fx["opd_dept"].id),
        "start_at": _ist_iso(mon, 9, 30),
        "visit_type": "urgent",
        "booking_source": "walk_in",
        "remarks": "Acute fever walk-in",
        "service_code": "CONS-OPD-GEN",
    }
    walkin_res = client.post(
        "/api/v1/appointments/",
        data=walkin_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="apt-walkin-1",
    )
    assert walkin_res.status_code == 201
    walkin_data = walkin_res.json()["data"]
    assert walkin_data["booking_source"] == "walk_in"
    assert walkin_data["visit_type"] == "urgent"

    # Availability now marks 09:00 and 09:30 as booked
    avail_after = client.get(
        f"/api/v1/appointments/availability/?doctor_id={fx['doc_profile_1'].id}&date=2026-12-07"
    ).json()["data"]["slots"]
    by_start = {s["start_ist"]: s["status"] for s in avail_after}
    assert by_start["09:00"] == "booked"
    assert by_start["09:15"] == "available"
    assert by_start["09:30"] == "booked"

    # Historical protection: direct hard delete blocked
    appt_obj = Appointment.objects.get(id=appt_data["id"])
    with pytest.raises(PermissionError):
        appt_obj.delete()


@pytest.mark.django_db
def test_reschedule_rollback_cancellation_slot_release_and_audit():
    fx = seed_appointment_fixtures()
    client = APIClient()
    _attach_session(client, fx["rec_user"], fx["rec_grant"])

    mon = date(2026, 12, 7)
    tue = date(2026, 12, 8)

    # Book appt_a at 09:00 and appt_b at 09:15 on Monday
    r_a = client.post(
        "/api/v1/appointments/",
        data={
            "patient_id": str(fx["patient_1"].id),
            "doctor_id": str(fx["doc_profile_1"].id),
            "department_id": str(fx["opd_dept"].id),
            "start_at": _ist_iso(mon, 9, 0),
            "end_at": _ist_iso(mon, 9, 15),
            "service_code": "CONS-OPD-GEN",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="rs-a-book",
    )
    assert r_a.status_code == 201
    appt_a_id = r_a.json()["data"]["id"]

    r_b = client.post(
        "/api/v1/appointments/",
        data={
            "patient_id": str(fx["patient_2"].id),
            "doctor_id": str(fx["doc_profile_1"].id),
            "department_id": str(fx["opd_dept"].id),
            "start_at": _ist_iso(mon, 9, 15),
            "end_at": _ist_iso(mon, 9, 30),
            "service_code": "CONS-OPD-GEN",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="rs-b-book",
    )
    assert r_b.status_code == 201

    # Failed reschedule onto occupied 09:15 slot rolls back completely
    fail_rs = client.post(
        f"/api/v1/appointments/{appt_a_id}/reschedule/",
        data={"new_start_at": _ist_iso(mon, 9, 15), "new_end_at": _ist_iso(mon, 9, 30)},
        format="json",
        HTTP_IDEMPOTENCY_KEY="rs-fail-overlap",
    )
    assert fail_rs.status_code == 409
    assert fail_rs.json()["error"]["code"] == "APPOINTMENT_SLOT_UNAVAILABLE"
    appt_a = Appointment.objects.get(id=appt_a_id)
    assert appt_a.start_at.astimezone(IST_ZONE).strftime("%H:%M") == "09:00"
    assert appt_a.version == 1

    # Failed reschedule outside doctor schedule rolls back completely
    fail_ooh = client.post(
        f"/api/v1/appointments/{appt_a_id}/reschedule/",
        data={"new_start_at": _ist_iso(tue, 8, 0), "new_end_at": _ist_iso(tue, 8, 15)},
        format="json",
        HTTP_IDEMPOTENCY_KEY="rs-fail-ooh",
    )
    assert fail_ooh.status_code == 400
    appt_a.refresh_from_db()
    assert appt_a.appointment_date == mon

    # Successful reschedule to Tuesday 10:00..10:15
    ok_rs = client.post(
        f"/api/v1/appointments/{appt_a_id}/reschedule/",
        data={
            "new_start_at": _ist_iso(tue, 10, 0),
            "new_end_at": _ist_iso(tue, 10, 15),
            "reason": "Patient requested Tuesday morning",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="rs-ok-1",
    )
    assert ok_rs.status_code == 200
    assert ok_rs.json()["data"]["appointment_date"] == "2026-12-08"
    assert ok_rs.json()["data"]["version"] == 2

    # Idempotent reschedule replay returns 200 without bumping version again
    replay_rs = client.post(
        f"/api/v1/appointments/{appt_a_id}/reschedule/",
        data={
            "new_start_at": _ist_iso(tue, 10, 0),
            "new_end_at": _ist_iso(tue, 10, 15),
            "reason": "Patient requested Tuesday morning",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="rs-ok-1",
    )
    assert replay_rs.status_code == 200
    assert replay_rs.json()["data"]["version"] == 2

    # Monday 09:00 is now released and available for another booking
    avail_mon = client.get(
        f"/api/v1/appointments/availability/?doctor_id={fx['doc_profile_1'].id}&date=2026-12-07"
    ).json()["data"]["slots"]
    assert avail_mon[0]["start_ist"] == "09:00"
    assert avail_mon[0]["status"] == "available"

    # Cancel blank reason -> 400
    blank_cancel = client.post(
        f"/api/v1/appointments/{appt_a_id}/cancel/",
        data={"reason": "   "},
        format="json",
        HTTP_IDEMPOTENCY_KEY="cancel-blank",
    )
    assert blank_cancel.status_code == 400

    # Cancel missing Idempotency-Key -> 400 IDEMPOTENCY_KEY_REQUIRED
    nokey_cancel = client.post(
        f"/api/v1/appointments/{appt_a_id}/cancel/",
        data={"reason": "Patient unavailable"},
        format="json",
    )
    assert nokey_cancel.status_code == 400
    assert nokey_cancel.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"

    # Successful cancel
    ok_cancel = client.post(
        f"/api/v1/appointments/{appt_a_id}/cancel/",
        data={"reason": "Patient called to cancel"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="cancel-ok-1",
    )
    assert ok_cancel.status_code == 200
    assert ok_cancel.json()["data"]["status"] == AppointmentStatus.CANCELLED
    assert ok_cancel.json()["data"]["cancel_reason"] == "Patient called to cancel"

    # Same-key replay of cancel -> 200
    replay_cancel = client.post(
        f"/api/v1/appointments/{appt_a_id}/cancel/",
        data={"reason": "Patient called to cancel"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="cancel-ok-1",
    )
    assert replay_cancel.status_code == 200

    # Different-key repeat cancel -> 409 APPOINTMENT_INVALID_TRANSITION
    repeat_cancel = client.post(
        f"/api/v1/appointments/{appt_a_id}/cancel/",
        data={"reason": "Second attempt"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="cancel-ok-2",
    )
    assert repeat_cancel.status_code == 409
    assert repeat_cancel.json()["error"]["code"] == "APPOINTMENT_INVALID_TRANSITION"

    # Released Tuesday 10:00 slot can now be rebooked cleanly while cancelled row stays preserved
    rebook = client.post(
        "/api/v1/appointments/",
        data={
            "patient_id": str(fx["patient_2"].id),
            "doctor_id": str(fx["doc_profile_1"].id),
            "department_id": str(fx["opd_dept"].id),
            "start_at": _ist_iso(tue, 10, 0),
            "end_at": _ist_iso(tue, 10, 15),
            "service_code": "CONS-OPD-GEN",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="rebook-tue-1",
    )
    assert rebook.status_code == 201
    assert Appointment.objects.filter(id=appt_a_id, status=AppointmentStatus.CANCELLED).exists()
    assert AuditEvent.objects.filter(action="appointment.rescheduled", resource_id=uuid.UUID(appt_a_id)).exists()
    assert AuditEvent.objects.filter(action="appointment.cancelled", resource_id=uuid.UUID(appt_a_id)).exists()


@pytest.mark.django_db
def test_rbac_department_isolation_and_unauthenticated_denials():
    fx = seed_appointment_fixtures()
    mon = date(2026, 12, 7)

    # 1. Unauthenticated -> 401
    anon = APIClient()
    assert anon.get("/api/v1/appointments/").status_code == 401
    assert anon.get("/api/v1/appointments/doctors/").status_code == 401

    # Seed one OPD-GEN appt and one Cardiology appt via R-05 reception
    rec = APIClient()
    _attach_session(rec, fx["rec_user"], fx["rec_grant"])
    opd_appt = rec.post(
        "/api/v1/appointments/",
        data={
            "patient_id": str(fx["patient_1"].id),
            "doctor_id": str(fx["doc_profile_1"].id),
            "department_id": str(fx["opd_dept"].id),
            "start_at": _ist_iso(mon, 9, 0),
            "end_at": _ist_iso(mon, 9, 15),
            "service_code": "CONS-OPD-GEN",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="rbac-opd-1",
    ).json()["data"]
    cardio_appt = rec.post(
        "/api/v1/appointments/",
        data={
            "patient_id": str(fx["patient_2"].id),
            "doctor_id": str(fx["doc_profile_2"].id),
            "department_id": str(fx["cardio_dept"].id),
            "start_at": _ist_iso(mon, 14, 0),
            "end_at": _ist_iso(mon, 14, 15),
            "service_code": "CONS-OPD-CARD",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="rbac-cardio-1",
    ).json()["data"]

    # 2. R-03 Doctor (OPD-GEN) can read own department list/detail/availability, blocked on Cardiology & writes
    doc = APIClient()
    _attach_session(doc, fx["doc_user_1"], fx["doc1_grant"])
    own_list = doc.get("/api/v1/appointments/")
    assert own_list.status_code == 200
    assert [a["id"] for a in own_list.json()["data"]] == [opd_appt["id"]]

    # A colleague in the same department must not be readable by this doctor.
    peer_user = User.objects.create_user(
        username=f"doc_peer_{uuid.uuid4().hex[:6]}",
        password="synthetic-dev-password-only",
        first_name="Peer",
        last_name="Doctor",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    peer_role = UserRole.objects.create(
        user=peer_user,
        role=fx["doc1_grant"].user_role.role,
        department=fx["opd_dept"],
        valid_from=timezone.now(),
        assigned_by=fx["doc_user_1"],
        is_active=True,
    )
    WorkspaceGrant.objects.create(
        user_role=peer_role,
        workspace=fx["doc1_grant"].workspace,
        valid_from=timezone.now(),
        approved_by=fx["doc_user_1"],
    )
    peer_profile = DoctorProfile.objects.create(
        user=peer_user,
        registration_number=f"MED-PEER-{uuid.uuid4().hex[:8].upper()}",
        department=fx["opd_dept"],
        specialization=fx["doc_profile_1"].specialization,
        default_service=fx["svc_gen"],
    )
    peer_appointment = Appointment.objects.create(
        appointment_number=f"APT-PEER-{uuid.uuid4().hex[:8].upper()}",
        patient=fx["patient_2"],
        doctor=peer_profile,
        department=fx["opd_dept"],
        service=fx["svc_gen"],
        service_code=fx["svc_gen"].service_code,
        appointment_date=date(2027, 1, 4),
        start_at=datetime(2027, 1, 4, 9, 0, tzinfo=IST_ZONE),
        end_at=datetime(2027, 1, 4, 9, 15, tzinfo=IST_ZONE),
        status=AppointmentStatus.CONFIRMED,
    )
    same_department_list = doc.get("/api/v1/appointments/?page_size=100")
    assert same_department_list.status_code == 200
    assert {a["id"] for a in same_department_list.json()["data"]} == {opd_appt["id"]}
    assert (
        doc.get(f"/api/v1/appointments/?doctor_id={peer_profile.id}").status_code
        == 403
    )
    assert doc.get(f"/api/v1/appointments/{peer_appointment.id}/").status_code == 403
    assert AuditEvent.objects.filter(
        action="auth.permission_denied",
        resource_id=peer_profile.id,
        outcome=AuditOutcome.DENIED,
    ).exists()
    assert peer_appointment.status == AppointmentStatus.CONFIRMED

    assert doc.get(f"/api/v1/appointments/{opd_appt['id']}/").status_code == 200
    assert doc.get(f"/api/v1/appointments/{cardio_appt['id']}/").status_code == 403
    assert (
        doc.get(
            f"/api/v1/appointments/availability/?doctor_id={fx['doc_profile_2'].id}&date=2026-12-07"
        ).status_code
        == 403
    )

    # Doctor cannot book/reschedule/cancel
    assert (
        doc.post(
            "/api/v1/appointments/",
            data={
                "patient_id": str(fx["patient_1"].id),
                "doctor_id": str(fx["doc_profile_1"].id),
                "department_id": str(fx["opd_dept"].id),
                "start_at": _ist_iso(mon, 9, 15),
                "end_at": _ist_iso(mon, 9, 30),
                "service_code": "CONS-OPD-GEN",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="doc-write-denied",
        ).status_code
        == 403
    )

    original_department_id = fx["doc1_grant"].user_role.department_id
    for mismatched_department_id in (None, fx["cardio_dept"].id):
        fx["doc1_grant"].user_role.department_id = mismatched_department_id
        fx["doc1_grant"].user_role.save(update_fields=["department"])
        assert doc.get("/api/v1/appointments/").status_code == 403
    fx["doc1_grant"].user_role.department_id = original_department_id
    fx["doc1_grant"].user_role.save(update_fields=["department"])
    fx["doc_user_1"].is_active = False
    fx["doc_user_1"].save(update_fields=["is_active"])
    assert doc.get("/api/v1/appointments/").status_code == 401
    fx["doc_user_1"].is_active = True
    fx["doc_user_1"].save(update_fields=["is_active"])
    assert (
        doc.post(
            f"/api/v1/appointments/{opd_appt['id']}/cancel/",
            data={"reason": "Doctor attempt"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="doc-cancel-denied",
        ).status_code
        == 403
    )

    # 3. Billing R-10 and Patient R-14 blocked completely
    bil = APIClient()
    _attach_session(bil, fx["bil_user"], fx["bil_grant"])
    assert bil.get("/api/v1/appointments/").status_code == 403

    pat = APIClient()
    _attach_session(pat, fx["pat_user"], fx["pat_grant"])
    assert pat.get("/api/v1/appointments/").status_code == 403

    assert AuditEvent.objects.filter(
        action="auth.permission_denied", module_code="FR-APT", outcome=AuditOutcome.DENIED
    ).exists()


@pytest.mark.django_db
def test_reception_appointment_reads_and_writes_are_hospital_scoped():
    fx = seed_appointment_fixtures()
    reception = APIClient()
    _attach_session(reception, fx["rec_user"], fx["rec_grant"])

    other_hospital = HospitalProfile.objects.create(
        hospital_code=f"APT-OTHER-{uuid.uuid4().hex[:6]}",
        hospital_name="Other Synthetic Hospital",
    )
    other_department = Department.objects.create(
        hospital=other_hospital,
        code=f"APT-OTHER-DEPT-{uuid.uuid4().hex[:6]}",
        name="Other Synthetic OPD",
        is_clinical=True,
        allows_appointments=True,
        is_active=True,
    )
    other_service = ServiceCatalog.objects.create(
        service_code=f"APT-OTHER-SVC-{uuid.uuid4().hex[:6]}",
        name="Synthetic consultation",
        service_category="CONSULTATION",
        department=other_department,
        is_active=True,
    )
    other_doctor_user = User.objects.create_user(
        username=f"other_doc_{uuid.uuid4().hex[:6]}",
        password="synthetic-dev-password-only",
        first_name="Other",
        last_name="Doctor",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    other_doctor = DoctorProfile.objects.create(
        user=other_doctor_user,
        registration_number=f"APT-OTHER-{uuid.uuid4().hex[:8].upper()}",
        department=other_department,
        default_service=other_service,
    )
    other_schedule = DoctorSchedule.objects.create(
        doctor=other_doctor,
        department=other_department,
        weekday=1,
        start_time=time(10, 0),
        end_time=time(12, 0),
        slot_duration_minutes=15,
        effective_from=date(2027, 1, 1),
        is_active=True,
    )
    other_patient = Patient.objects.create(
        hospital=other_hospital,
        uhid=f"APT-OTHER-{uuid.uuid4().hex[:10]}",
        first_name="Other",
        last_name="Patient",
        age_years_estimate=28,
    )
    start_at = datetime(2027, 1, 4, 9, 0, tzinfo=IST_ZONE)
    other_appointment = Appointment.objects.create(
        appointment_number=f"APT-OTHER-{uuid.uuid4().hex[:8]}",
        patient=other_patient,
        doctor=other_doctor,
        department=other_department,
        service=other_service,
        service_code=other_service.service_code,
        appointment_date=start_at.date(),
        start_at=start_at,
        end_at=start_at + timedelta(minutes=15),
        status=AppointmentStatus.CONFIRMED,
    )

    listed = reception.get("/api/v1/appointments/?page_size=100")
    assert listed.status_code == 200
    assert str(other_appointment.id) not in {
        item["id"] for item in listed.json()["data"]
    }

    doctors = reception.get("/api/v1/appointments/doctors/?page_size=100")
    assert doctors.status_code == 200
    assert str(other_doctor.id) not in {item["id"] for item in doctors.json()["data"]}

    availability = reception.get(
        "/api/v1/appointments/availability/"
        f"?doctor_id={other_doctor.id}&date=2027-01-04"
    )
    assert availability.status_code == 403

    schedule_list = reception.get(
        f"/api/v1/appointments/doctors/{other_doctor.id}/schedules/"
    )
    assert schedule_list.status_code == 403
    schedule_update = reception.patch(
        f"/api/v1/appointments/schedules/{other_schedule.id}/",
        data={"is_active": False},
        format="json",
    )
    assert schedule_update.status_code == 403

    detail = reception.get(f"/api/v1/appointments/{other_appointment.id}/")
    assert detail.status_code == 403

    cancel = reception.post(
        f"/api/v1/appointments/{other_appointment.id}/cancel/",
        data={"reason": "Unauthorized cross-hospital attempt"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"cross-hospital-cancel-{uuid.uuid4().hex}",
    )
    assert cancel.status_code == 403
    other_appointment.refresh_from_db()
    assert other_appointment.status == AppointmentStatus.CONFIRMED

    cross_hospital_booking = reception.post(
        "/api/v1/appointments/",
        data={
            "patient_id": str(other_patient.id),
            "doctor_id": str(other_doctor.id),
            "department_id": str(other_department.id),
            "start_at": start_at.isoformat(),
            "end_at": (start_at + timedelta(minutes=15)).isoformat(),
            "service_code": other_service.service_code,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"cross-hospital-book-{uuid.uuid4().hex}",
    )
    assert cross_hospital_booking.status_code == 403

    foreign_patient_local_doctor = reception.post(
        "/api/v1/appointments/",
        data={
            "patient_id": str(other_patient.id),
            "doctor_id": str(fx["doc_profile_1"].id),
            "department_id": str(fx["opd_dept"].id),
            "start_at": _ist_iso(date(2027, 1, 4), 9, 0),
            "end_at": _ist_iso(date(2027, 1, 4), 9, 15),
            "service_code": "CONS-OPD-GEN",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"cross-hospital-patient-{uuid.uuid4().hex}",
    )
    assert foreign_patient_local_doctor.status_code == 409
    assert foreign_patient_local_doctor.json()["error"]["code"] == "APPOINTMENT_INVALID_CONTEXT"
