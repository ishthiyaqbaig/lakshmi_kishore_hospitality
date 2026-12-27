import uuid
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIRequestFactory

from apps.administration.models import HospitalProfile
from apps.appointments.models import (
    Appointment,
    AppointmentStatus,
    BookingSource,
    VisitType,
)
from apps.appointments.test_preregistration_booking import (
    _account_with_completed_enrollment,
)
from apps.appointments.tests import seed_appointment_fixtures
from apps.patients.enrollment_services import (
    EnrollmentConflict,
    get_first_visit_verification_status,
    request_first_visit_verification,
)
from apps.patients.enrollment_views import _first_visit_status_payload
from apps.patients.models import Patient


def _first_visit_context():
    fixtures = seed_appointment_fixtures()
    portal_user, _ = _account_with_completed_enrollment(fixtures["hospital"])
    appointment = Appointment.objects.create(
        appointment_number=f"APT-FIRST-{uuid.uuid4().hex[:10].upper()}",
        portal_user=portal_user,
        doctor=fixtures["doc_profile_1"],
        department=fixtures["opd_dept"],
        service=fixtures["svc_gen"],
        service_code=fixtures["svc_gen"].service_code,
        appointment_date=(timezone.localdate() + timedelta(days=14)),
        start_at=timezone.now() + timedelta(days=14),
        end_at=timezone.now() + timedelta(days=14, minutes=15),
        visit_type=VisitType.NEW,
        booking_source=BookingSource.PORTAL,
        status=AppointmentStatus.CONFIRMED,
    )
    request = APIRequestFactory().post("/api/v1/patients/first-visit-verifications/")
    request.user = fixtures["rec_user"]
    request.active_grant = fixtures["rec_grant"]
    request.request_id = str(uuid.uuid4())
    return fixtures, portal_user, appointment, request


@pytest.mark.django_db
def test_reception_first_visit_request_is_idempotent_and_preserves_appointment_provenance():
    fixtures, portal_user, appointment, request = _first_visit_context()
    candidate = fixtures["patient_1"]
    before = (appointment.id, appointment.portal_user_id, appointment.status, appointment.version)

    created, was_created = request_first_visit_verification(
        request,
        appointment_id=appointment.id,
        candidate_patient_id=candidate.id,
        actor=fixtures["rec_user"],
        hospital_id=fixtures["hospital"].id,
        idempotency_key="first-visit-idempotency-001",
    )
    replay, replay_created = request_first_visit_verification(
        request,
        appointment_id=appointment.id,
        candidate_patient_id=candidate.id,
        actor=fixtures["rec_user"],
        hospital_id=fixtures["hospital"].id,
        idempotency_key="first-visit-idempotency-001",
    )

    appointment.refresh_from_db()
    candidate.refresh_from_db()
    status = get_first_visit_verification_status(
        request,
        appointment=appointment,
        actor=fixtures["rec_user"],
        hospital_id=fixtures["hospital"].id,
    )
    assert was_created is True
    assert replay_created is False
    assert replay.id == created.id
    assert status.id == created.id
    assert (appointment.id, appointment.portal_user_id, appointment.status, appointment.version) == before
    assert appointment.patient_id is None
    assert appointment.portal_user_id == portal_user.id
    assert candidate.portal_user_id is None
    assert created.state == "requested"
    status_payload = _first_visit_status_payload(status)
    assert status_payload["candidate_patient_name"] == "Kiran Rao"
    assert status_payload["candidate_patient_uhid"] == candidate.uhid
    assert status_payload["candidate_identity_status"] == "unverified"
    assert status_payload["link_available"] is False
    assert status_payload["link_blocker"] == "FINAL_LINK_POLICY_REQUIRED"


@pytest.mark.django_db
def test_first_visit_request_rejects_actor_without_reception_grant():
    fixtures, _, appointment, request = _first_visit_context()
    request.user = fixtures["doc_user_1"]
    request.active_grant = fixtures["doc1_grant"]

    with pytest.raises(PermissionDenied):
        request_first_visit_verification(
            request,
            appointment_id=appointment.id,
            candidate_patient_id=fixtures["patient_1"].id,
            actor=fixtures["doc_user_1"],
            hospital_id=fixtures["hospital"].id,
            idempotency_key="first-visit-wrong-role-001",
        )
    assert not appointment.first_visit_verification_requests.exists()


@pytest.mark.django_db
def test_first_visit_request_rejects_cross_hospital_and_already_linked_patient():
    fixtures, portal_user, appointment, request = _first_visit_context()
    other_hospital = HospitalProfile.objects.create(
        hospital_code=f"OTHER-{uuid.uuid4().hex[:8].upper()}",
        hospital_name="Synthetic Other Hospital",
        currency_code="INR",
        timezone_name="Asia/Kolkata",
        is_active=True,
    )
    foreign_patient = Patient.objects.create(
        hospital=other_hospital,
        uhid=f"UHID-{uuid.uuid4().hex[:12].upper()}",
        first_name="Synthetic",
        last_name="Foreign",
        age_years_estimate=30,
    )
    with pytest.raises(PermissionDenied):
        request_first_visit_verification(
            request,
            appointment_id=appointment.id,
            candidate_patient_id=foreign_patient.id,
            actor=fixtures["rec_user"],
            hospital_id=fixtures["hospital"].id,
            idempotency_key="first-visit-cross-hospital-001",
        )
    assert not appointment.first_visit_verification_requests.exists()

    linked_candidate = fixtures["patient_2"]
    linked_candidate.portal_user = portal_user
    linked_candidate.save(update_fields=["portal_user"])
    with pytest.raises(EnrollmentConflict):
        request_first_visit_verification(
            request,
            appointment_id=appointment.id,
            candidate_patient_id=linked_candidate.id,
            actor=fixtures["rec_user"],
            hospital_id=fixtures["hospital"].id,
            idempotency_key="first-visit-linked-candidate-001",
        )
    assert not appointment.first_visit_verification_requests.exists()
