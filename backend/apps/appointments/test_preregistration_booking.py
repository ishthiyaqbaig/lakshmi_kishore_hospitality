import uuid
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth.hashers import make_password
from django.utils import timezone
from rest_framework.test import APIRequestFactory

from apps.appointments.models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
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
    User,
)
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
    return user, challenge


def _request(user):
    request = APIRequestFactory().post("/internal/preregistration-booking/")
    request.user = user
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
