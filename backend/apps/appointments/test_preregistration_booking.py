import uuid
from datetime import datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth.hashers import make_password
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APIRequestFactory

from apps.administration.models import Department, HospitalProfile
from apps.appointments.models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    DoctorProfile,
    VisitType,
)
from apps.appointments.services import create_preregistration_appointment
from apps.appointments.tests import seed_appointment_fixtures
from apps.audit.models import AuditEvent, AuditOutcome
from apps.common.exceptions import NextCareApiError
from apps.iam.models import (
    AccountState,
    IdentityType,
    PatientEnrollmentChallenge,
    PatientEnrollmentPurpose,
    Role,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)
from apps.iam.services import create_unlinked_patient_portal_account
from apps.notifications.models import Notification
from apps.patients.models import Patient

IST = ZoneInfo("Asia/Kolkata")


def _account_with_completed_enrollment(hospital):
    phone = "91" + f"{uuid.uuid4().int % 10_000_000_000:010d}"
    user = User.objects.create_user(
        username=phone,
        phone=phone,
        password="synthetic-enrollment-password",
        first_name="Synthetic",
        last_name="Portal Patient",
        identity_type=IdentityType.PATIENT,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    verified_at = timezone.now() - timedelta(days=10)
    challenge = PatientEnrollmentChallenge.objects.create(
        enrollment_identifier=phone,
        purpose=PatientEnrollmentPurpose.ACCOUNT_ENROLLMENT,
        otp_hash=make_password("not-used-by-booking"),
        hospital=hospital,
        expires_at=verified_at + timedelta(minutes=5),
        verified_at=verified_at,
        consumed_at=verified_at,
        delivery_status="submitted",
        enrolled_user=user,
    )
    patient_role = Role.objects.get(code="R-14")
    assigned_by = User.objects.filter(identity_type=IdentityType.STAFF).first()
    user_role = UserRole.objects.create(
        user=user,
        role=patient_role,
        valid_from=verified_at,
        assigned_by=assigned_by,
        is_active=True,
    )
    grant = WorkspaceGrant.objects.create(
        user_role=user_role,
        workspace=Workspace.objects.get(slug="patient"),
        hospital=hospital,
        access_class="restricted",
        valid_from=verified_at,
        approved_by=user_role.assigned_by,
    )
    user._restricted_patient_test_grant = grant
    return user, challenge


def _account_from_canonical_enrollment_completion(hospital):
    phone = "91" + f"{uuid.uuid4().int % 10_000_000_000:010d}"
    challenge = PatientEnrollmentChallenge.objects.create(
        enrollment_identifier=phone,
        purpose=PatientEnrollmentPurpose.ACCOUNT_ENROLLMENT,
        otp_hash=make_password("314159"),
        hospital=hospital,
        expires_at=timezone.now() + timedelta(minutes=5),
        delivery_status="submitted",
    )
    actor = User.objects.create_superuser(
        username=f"enrollment-actor-{uuid.uuid4().hex[:10]}",
        password="synthetic-service-actor-password",
        first_name="Synthetic IAM Service Actor",
    )
    with (
        override_settings(
            NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME=actor.username
        ),
        patch("apps.iam.services._emit_iam_grant_changed"),
    ):
        user = create_unlinked_patient_portal_account(
            challenge_id=challenge.id,
            identifier=phone,
            otp="314159",
            first_name="Synthetic",
            last_name="Portal Patient",
            password="synthetic-enrollment-password",
            hospital=hospital,
        )
    challenge.refresh_from_db()
    assert challenge.consumed_at is not None
    assert challenge.enrolled_user_id == user.id
    return user, challenge


def _request(user):
    request = APIRequestFactory().post("/internal/preregistration-booking/")
    request.user = user
    grant = getattr(user, "_restricted_patient_test_grant", None)
    request.active_grant = grant
    request.auth = SimpleNamespace(active_grant_id=getattr(grant, "id", None))
    request.request_id = str(uuid.uuid4())
    return request


def _booking_data(fx):
    today = timezone.localdate()
    days_until_monday = (7 - today.weekday()) % 7 or 7
    booking_day = today + timedelta(days=days_until_monday)
    return {
        "doctor_id": fx["doc_profile_1"].id,
        "department_id": fx["opd_dept"].id,
        "start_at": datetime.combine(booking_day, time(9, 0), tzinfo=IST),
        "end_at": None,
        "visit_type": VisitType.NEW,
        "remarks": "Synthetic pre-registration request",
        "service_code": fx["svc_gen"].service_code,
    }


@pytest.mark.django_db
def test_preregistration_booking_creates_pending_account_owned_request_and_replay_is_idempotent():
    fx = seed_appointment_fixtures()
    user, challenge = _account_with_completed_enrollment(fx["hospital"])
    before_patients = Patient.objects.count()
    data = _booking_data(fx)

    created = create_preregistration_appointment(
        _request(user), data, raw_idempotency_key="enr-prereg-book-1"
    )
    replay = create_preregistration_appointment(
        _request(user), data, raw_idempotency_key="enr-prereg-book-1"
    )

    appointment = Appointment.objects.get(portal_user=user)
    assert created.status_code == 201
    assert replay.status_code == 200
    assert replay.payload["id"] == created.payload["id"]
    assert appointment.patient_id is None
    assert appointment.portal_user_id == user.id
    assert appointment.status == AppointmentStatus.REQUESTED
    assert appointment.booking_source == BookingSource.PORTAL
    assert appointment.visit_type == VisitType.NEW
    assert Patient.objects.count() == before_patients
    audit = AuditEvent.objects.filter(action="appointment.requested", resource_id=appointment.id)
    assert audit.count() == 1
    assert audit.get().actor_user_id == user.id
    assert audit.get().outcome == AuditOutcome.SUCCESS
    challenge.refresh_from_db()
    assert challenge.consumed_at is not None


@pytest.mark.django_db
def test_preregistration_booking_rejects_unverified_enrollment():
    fx = seed_appointment_fixtures()
    user = User.objects.create_user(
        username="919800000001",
        phone="919800000001",
        password="synthetic-enrollment-password",
        identity_type=IdentityType.PATIENT,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    with pytest.raises(NextCareApiError) as error:
        create_preregistration_appointment(
            _request(user), _booking_data(fx), raw_idempotency_key="enr-prereg-book-2"
        )
    assert error.value.code == "PATIENT_ENROLLMENT_REQUIRED"
    assert not Appointment.objects.filter(portal_user=user).exists()


@pytest.mark.django_db
def test_preregistration_booking_rejects_cross_hospital_resources():
    fx = seed_appointment_fixtures()
    from apps.administration.models import HospitalProfile

    other_hospital = HospitalProfile.objects.create(
        hospital_code="OTHER-" + timezone.now().strftime("%H%M%S%f")[-8:],
        hospital_name="Synthetic Other Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
        is_active=True,
    )
    user, _ = _account_with_completed_enrollment(other_hospital)
    with pytest.raises(NextCareApiError) as error:
        create_preregistration_appointment(
            _request(user), _booking_data(fx), raw_idempotency_key="enr-prereg-book-3"
        )
    assert error.value.code == "HOSPITAL_SCOPE_DENIED"
    assert not Appointment.objects.filter(portal_user=user).exists()


@pytest.mark.django_db
def test_preregistration_booking_rejects_linked_patient_and_does_not_reassign():
    fx = seed_appointment_fixtures()
    user, _ = _account_with_completed_enrollment(fx["hospital"])
    fx["patient_1"].portal_user = user
    fx["patient_1"].save(update_fields=["portal_user"])
    with pytest.raises(NextCareApiError) as error:
        create_preregistration_appointment(
            _request(user), _booking_data(fx), raw_idempotency_key="enr-prereg-book-4"
        )
    assert error.value.code == "CLINICAL_BOOKING_REQUIRED"
    assert fx["patient_1"].portal_user_id == user.id
    assert not Appointment.objects.filter(portal_user=user).exists()


@pytest.mark.django_db
def test_preregistration_booking_rejects_duplicate_pending_slot_with_new_key():
    fx = seed_appointment_fixtures()
    user, _ = _account_with_completed_enrollment(fx["hospital"])
    data = _booking_data(fx)
    create_preregistration_appointment(
        _request(user), data, raw_idempotency_key="enr-prereg-book-5a"
    )
    with pytest.raises(NextCareApiError) as error:
        create_preregistration_appointment(
            _request(user), data, raw_idempotency_key="enr-prereg-book-5b"
        )
    assert error.value.code == "APPOINTMENT_DUPLICATE_REQUEST"
    assert Appointment.objects.filter(portal_user=user).count() == 1


@pytest.mark.django_db
def test_restricted_account_can_discover_request_and_read_own_status_then_reception_approves():
    fx = seed_appointment_fixtures()
    user, _ = _account_from_canonical_enrollment_completion(fx["hospital"])
    another_user, _ = _account_with_completed_enrollment(fx["hospital"])
    patient_client = APIClient()
    login = patient_client.post(
        "/api/v1/auth/login/",
        {
            "username": user.username,
            "password": "synthetic-enrollment-password",
            "workspace_slug": "patient",
        },
        format="json",
    )
    assert login.status_code == 200

    departments = patient_client.get("/api/v1/appointments/patient/departments/")
    doctors = patient_client.get("/api/v1/appointments/patient/doctors/")
    assert departments.status_code == 200
    assert doctors.status_code == 200
    assert all(row["department_id"] for row in doctors.json()["data"])

    data = _booking_data(fx)
    availability = patient_client.get(
        "/api/v1/appointments/patient/availability/",
        {
            "doctor_id": str(data["doctor_id"]),
            "department_id": str(data["department_id"]),
            "date": data["start_at"].date().isoformat(),
        },
    )
    assert availability.status_code == 200
    assert any(slot["status"] == "available" for slot in availability.json()["data"]["slots"])

    ownership_override = patient_client.post(
        "/api/v1/appointments/patient/requests/",
        {
            "doctor_id": str(data["doctor_id"]),
            "department_id": str(data["department_id"]),
            "start_at": data["start_at"].isoformat(),
            "patient_id": str(fx["patient_1"].id),
            "hospital_id": str(fx["hospital"].id),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="restricted-api-booking-ownership-override",
    )
    assert ownership_override.status_code == 400

    request_response = patient_client.post(
        "/api/v1/appointments/patient/requests/",
        {
            "doctor_id": str(data["doctor_id"]),
            "department_id": str(data["department_id"]),
            "start_at": data["start_at"].isoformat(),
            "visit_type": data["visit_type"],
            "remarks": data["remarks"],
            "service_code": data["service_code"],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="restricted-api-booking-1",
    )
    assert request_response.status_code == 201
    appointment = Appointment.objects.get(portal_user=user)
    assert Notification.objects.filter(
        recipient_user=user, resource_id=appointment.id, event_type="apt.requested"
    ).exists()
    assert not Notification.objects.filter(
        recipient_user=another_user, resource_id=appointment.id
    ).exists()
    assert appointment.patient_id is None
    assert appointment.portal_user_id == user.id
    assert appointment.status == AppointmentStatus.REQUESTED
    replay = patient_client.post(
        "/api/v1/appointments/patient/requests/",
        {
            "doctor_id": str(data["doctor_id"]),
            "department_id": str(data["department_id"]),
            "start_at": data["start_at"].isoformat(),
            "visit_type": data["visit_type"],
            "remarks": data["remarks"],
            "service_code": data["service_code"],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="restricted-api-booking-1",
    )
    assert replay.status_code == 200
    assert Appointment.objects.filter(portal_user=user).count() == 1

    own_status = patient_client.get("/api/v1/appointments/patient/requests/status/")
    assert own_status.status_code == 200
    status_rows = own_status.json()["data"]
    assert len(status_rows) == 1
    assert status_rows[0]["id"] == str(appointment.id)
    assert "portal_user_id" not in status_rows[0]
    assert "patient_id" not in status_rows[0]

    another_user, _ = _account_with_completed_enrollment(fx["hospital"])
    another_client = APIClient()
    another_login = another_client.post(
        "/api/v1/auth/login/",
        {
            "username": another_user.username,
            "password": "synthetic-enrollment-password",
            "workspace_slug": "patient",
        },
        format="json",
    )
    assert another_login.status_code == 200
    assert another_client.get(
        "/api/v1/appointments/patient/requests/status/"
    ).json()["data"] == []

    assert patient_client.get("/api/v1/appointments/").status_code == 401
    assert patient_client.get("/api/v1/patients/").status_code == 401

    receptionist = APIClient()
    reception_login = receptionist.post(
        "/api/v1/auth/login/",
        {
            "username": fx["rec_user"].username,
            "password": "synthetic-dev-password-only",
            "workspace_slug": "reception",
        },
        format="json",
    )
    assert reception_login.status_code == 200
    approval = receptionist.post(
        f"/api/v1/appointments/{appointment.id}/approve/",
        {"remarks": "Synthetic pre-registration request approved"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="restricted-api-approve-1",
    )
    assert approval.status_code == 200
    appointment.refresh_from_db()
    assert appointment.status == AppointmentStatus.CONFIRMED
    assert appointment.patient_id is None
    assert appointment.portal_user_id == user.id
    assert appointment.approved_by_id == fx["rec_user"].id
    assert Notification.objects.filter(
        recipient_user=user, resource_id=appointment.id, event_type="apt.confirmed"
    ).exists()

    own_status_after_approval = patient_client.get(
        "/api/v1/appointments/patient/requests/status/"
    )
    assert own_status_after_approval.status_code == 200
    assert own_status_after_approval.json()["data"][0]["status"] == AppointmentStatus.CONFIRMED


@pytest.mark.django_db
def test_restricted_appointment_api_hides_other_account_and_rejects_cross_hospital_doctor():
    fx = seed_appointment_fixtures()
    user, _ = _account_with_completed_enrollment(fx["hospital"])
    patient_client = APIClient()
    login = patient_client.post(
        "/api/v1/auth/login/",
        {
            "username": user.username,
            "password": "synthetic-enrollment-password",
            "workspace_slug": "patient",
        },
        format="json",
    )
    assert login.status_code == 200

    outsider_hospital = HospitalProfile.objects.create(
        hospital_code="RPA-XH-" + uuid.uuid4().hex[:8],
        hospital_name="Synthetic Other Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
        is_active=True,
    )
    outsider_department = Department.objects.create(
        hospital=outsider_hospital,
        code="RPA-XD-" + uuid.uuid4().hex[:8],
        name="Synthetic Other Department",
        is_clinical=True,
        allows_appointments=True,
        is_active=True,
    )
    outsider_user = User.objects.create_user(
        username="rpa-cross-doctor-" + uuid.uuid4().hex[:8],
        password="synthetic-doctor-password",
        first_name="Synthetic",
        last_name="Outside Doctor",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    outsider_doctor = DoctorProfile.objects.create(
        user=outsider_user,
        registration_number="RPA-XR-" + uuid.uuid4().hex[:8],
        department=outsider_department,
        is_available_for_booking=True,
    )
    cross_hospital = patient_client.get(
        "/api/v1/appointments/patient/availability/",
        {
            "doctor_id": str(outsider_doctor.id),
            "date": timezone.localdate().isoformat(),
        },
    )
    assert cross_hospital.status_code == 404

    other_user, _ = _account_with_completed_enrollment(fx["hospital"])
    other_client = APIClient()
    other_login = other_client.post(
        "/api/v1/auth/login/",
        {
            "username": other_user.username,
            "password": "synthetic-enrollment-password",
            "workspace_slug": "patient",
        },
        format="json",
    )
    assert other_login.status_code == 200
    other_status = other_client.get("/api/v1/appointments/patient/requests/status/")
    assert other_status.status_code == 200
    assert other_status.json()["data"] == []


@pytest.mark.django_db
def test_restricted_account_can_cancel_own_request_but_not_another_accounts_and_releases_slot():
    fx = seed_appointment_fixtures()
    owner, _ = _account_from_canonical_enrollment_completion(fx["hospital"])
    other, _ = _account_from_canonical_enrollment_completion(fx["hospital"])

    def login_patient(user):
        client = APIClient()
        response = client.post(
            "/api/v1/auth/login/",
            {"username": user.username, "password": "synthetic-enrollment-password", "workspace_slug": "patient"},
            format="json",
        )
        assert response.status_code == 200
        return client

    owner_client = login_patient(owner)
    other_client = login_patient(other)
    data = _booking_data(fx)
    created = owner_client.post(
        "/api/v1/appointments/patient/requests/",
        {"doctor_id": str(data["doctor_id"]), "department_id": str(data["department_id"]), "start_at": data["start_at"].isoformat(), "service_code": data["service_code"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY="lifecycle-cancel-create",
    )
    assert created.status_code == 201
    appt_id = created.json()["data"]["id"]

    denied = other_client.post(
        f"/api/v1/appointments/patient/requests/{appt_id}/cancel/",
        {"reason": "Synthetic unauthorized cancel"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="lifecycle-cancel-denied",
    )
    assert denied.status_code == 404
    appointment = Appointment.objects.get(id=appt_id)
    assert appointment.status == AppointmentStatus.REQUESTED
    assert appointment.portal_user_id == owner.id

    cancelled = owner_client.post(
        f"/api/v1/appointments/patient/requests/{appt_id}/cancel/",
        {"reason": "Synthetic schedule change"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="lifecycle-cancel-owner",
    )
    assert cancelled.status_code == 200
    appointment.refresh_from_db()
    assert appointment.status == AppointmentStatus.CANCELLED
    assert appointment.patient_id is None
    assert appointment.portal_user_id == owner.id
    assert appointment.cancelled_by_id == owner.id
    assert AuditEvent.objects.filter(action="appointment.cancelled", resource_id=appointment.id, outcome=AuditOutcome.SUCCESS).exists()
    assert Notification.objects.filter(recipient_user=owner, resource_id=appointment.id, event_type="apt.cancelled").exists()

    slots = owner_client.get(
        "/api/v1/appointments/patient/availability/",
        {"doctor_id": str(data["doctor_id"]), "department_id": str(data["department_id"]), "date": data["start_at"].date().isoformat()},
    )
    assert slots.status_code == 200
    available_slot = next(
        slot
        for slot in slots.json()["data"]["slots"]
        if datetime.fromisoformat(slot["start_at"]) == data["start_at"]
    )
    assert available_slot["status"] == "available"


@pytest.mark.django_db
def test_restricted_reschedule_request_is_owned_visible_to_reception_and_decision_preserves_provenance():
    fx = seed_appointment_fixtures()
    user, _ = _account_from_canonical_enrollment_completion(fx["hospital"])
    patient_client = APIClient()
    login = patient_client.post(
        "/api/v1/auth/login/",
        {"username": user.username, "password": "synthetic-enrollment-password", "workspace_slug": "patient"},
        format="json",
    )
    assert login.status_code == 200
    data = _booking_data(fx)
    create_response = patient_client.post(
        "/api/v1/appointments/patient/requests/",
        {"doctor_id": str(data["doctor_id"]), "department_id": str(data["department_id"]), "start_at": data["start_at"].isoformat(), "service_code": data["service_code"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY="lifecycle-reschedule-create",
    )
    assert create_response.status_code == 201
    appointment_id = create_response.json()["data"]["id"]
    new_start = data["start_at"] + timedelta(minutes=30)
    reschedule = patient_client.post(
        f"/api/v1/appointments/patient/requests/{appointment_id}/reschedule/",
        {"new_doctor_id": str(data["doctor_id"]), "new_department_id": str(data["department_id"]), "new_start_at": new_start.isoformat(), "reason": "Synthetic request to change time"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="lifecycle-reschedule-submit",
    )
    assert reschedule.status_code == 201, reschedule.content
    request_id = reschedule.json()["data"]["id"]
    assert reschedule.json()["data"]["portal_user_id"] == str(user.id)
    assert Appointment.objects.get(id=appointment_id).start_at == data["start_at"]

    own_requests = patient_client.get("/api/v1/appointments/patient/reschedule-requests/")
    assert own_requests.status_code == 200
    assert [row["id"] for row in own_requests.json()["data"]] == [request_id]

    receptionist = APIClient()
    reception_login = receptionist.post(
        "/api/v1/auth/login/",
        {"username": fx["rec_user"].username, "password": "synthetic-dev-password-only", "workspace_slug": "reception"},
        format="json",
    )
    assert reception_login.status_code == 200
    pending = receptionist.get("/api/v1/appointments/reschedule-requests/")
    assert pending.status_code == 200, pending.content
    assert [row["id"] for row in pending.json()["data"]] == [request_id]

    decision = receptionist.post(
        f"/api/v1/appointments/reschedule-requests/{request_id}/decide/",
        {"decision": "approve", "remarks": "Synthetic approval"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="lifecycle-reschedule-decision",
    )
    assert decision.status_code == 200, decision.content
    appointment = Appointment.objects.get(id=appointment_id)
    assert appointment.start_at == new_start
    assert appointment.portal_user_id == user.id
    assert appointment.patient_id is None
    assert decision.json()["data"]["status"] == "approved"
    assert Notification.objects.filter(recipient_user=user, resource_id=uuid.UUID(request_id), event_type="apt.rescheduled").exists()


@pytest.mark.django_db
def test_reception_rejection_preserves_preregistration_provenance_and_notifies_only_owner():
    fx = seed_appointment_fixtures()
    owner, _ = _account_from_canonical_enrollment_completion(fx["hospital"])
    other, _ = _account_from_canonical_enrollment_completion(fx["hospital"])
    patient_client = APIClient()
    assert patient_client.post(
        "/api/v1/auth/login/",
        {"username": owner.username, "password": "synthetic-enrollment-password", "workspace_slug": "patient"},
        format="json",
    ).status_code == 200
    data = _booking_data(fx)
    created = patient_client.post(
        "/api/v1/appointments/patient/requests/",
        {"doctor_id": str(data["doctor_id"]), "department_id": str(data["department_id"]), "start_at": data["start_at"].isoformat(), "service_code": data["service_code"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY="lifecycle-reject-create",
    )
    assert created.status_code == 201
    appointment_id = created.json()["data"]["id"]
    receptionist = APIClient()
    assert receptionist.post(
        "/api/v1/auth/login/",
        {"username": fx["rec_user"].username, "password": "synthetic-dev-password-only", "workspace_slug": "reception"},
        format="json",
    ).status_code == 200
    response = receptionist.post(
        f"/api/v1/appointments/{appointment_id}/reject/",
        {"reason": "Synthetic appointment cannot be accommodated"},
        format="json",
        HTTP_IDEMPOTENCY_KEY="lifecycle-reject-decision",
    )
    assert response.status_code == 200
    appointment = Appointment.objects.get(id=appointment_id)
    assert appointment.status == AppointmentStatus.REJECTED
    assert appointment.patient_id is None
    assert appointment.portal_user_id == owner.id
    assert Notification.objects.filter(recipient_user=owner, resource_id=appointment.id, event_type="apt.rejected").exists()
    assert not Notification.objects.filter(recipient_user=other, resource_id=appointment.id).exists()
