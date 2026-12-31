"""Synthetic end-to-end and race acceptance for ENR-07A/07B."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from django.db import close_old_connections
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import HospitalProfile
from apps.appointments.models import Appointment, AppointmentStatus
from apps.appointments.test_preregistration_booking import _booking_data
from apps.appointments.tests import seed_appointment_fixtures
from apps.audit.models import AuditEvent
from apps.emr.models import (
    ClinicalNote,
    ClinicalNoteVersion,
    NoteStatus,
    NoteVersionApprovalStatus,
)
from apps.iam.models import (
    Permission,
    PermissionAction,
    RolePermission,
    ScopeType,
    User,
    UserSession,
)
from apps.iam.services import active_grants_for_user
from apps.opd.models import Encounter, EncounterStatus
from apps.patients.enrollment_services import (
    CanonicalIamPatientGrantTransition,
    EnrollmentConflict,
    link_verified_first_visit_patient,
)
from apps.patients.models import Patient
from apps.patients.test_first_visit_linkage import _link_context, _SyntheticPolicy
from apps.patients.test_first_visit_verification import _r01_verifier


def _login(client: APIClient, username: str, password: str, workspace: str):
    response = client.post(
        "/api/v1/auth/unified-login/",
        {
            "identifier": username,
            "password": password,
            "audience": "patient" if workspace == "patient" else "staff",
        },
        format="json",
    )
    assert response.status_code == 200, response.content
    return response


@pytest.mark.django_db(transaction=True)
def test_continuous_enrollment_to_linked_patient_portal_acceptance():
    fixtures = seed_appointment_fixtures()
    hospital = fixtures["hospital"]
    actor = User.objects.create_superuser(
        username=f"enr-e2e-iam-{uuid4().hex[:8]}",
        password="Synthetic!IamActorPassword91",
        first_name="Synthetic IAM actor",
    )
    phone = "9" + str(uuid4().int % 1_000_000_000).zfill(9)
    password = "Synthetic!PatientPassword91"
    delivered = Mock(return_value={"id": "synthetic-provider-reference"})
    patient_client = APIClient()

    with (
        override_settings(
            NEXTCARE_HOSPITAL_CODE=hospital.hospital_code,
            NEXTCARE_PASSWORD_RECOVERY_SMS_SENDER="synthetic.sender",
            NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME=actor.username,
            PATIENT_ENROLLMENT_POLICY_APPROVED=True,
            PATIENT_ENROLLMENT_POLICY_VERSION="synthetic-approved-enr-07a-v1",
            PATIENT_FINAL_LINKAGE_ENABLED=True,
        ),
        patch("apps.iam.services.import_string", return_value=delivered),
        patch("apps.iam.services._emit_iam_grant_changed"),
    ):
        requested_otp = patient_client.post(
            "/api/v1/auth/patient/enrollment/otp/request/", {"phone": phone}, format="json"
        )
        assert requested_otp.status_code == 202, requested_otp.content
        challenge_id = requested_otp.json()["data"]["challenge_id"]
        otp = delivered.call_args.kwargs["code"]
        verified_otp = patient_client.post(
            "/api/v1/auth/patient/enrollment/otp/verify/",
            {"challenge_id": challenge_id, "phone": phone, "otp": otp},
            format="json",
        )
        assert verified_otp.status_code == 200, verified_otp.content
        completed = patient_client.post(
            "/api/v1/auth/patient/enrollment/complete/",
            {
                "challenge_id": challenge_id,
                "phone": phone,
                "otp": otp,
                "first_name": "Synthetic",
                "last_name": "LinkedPatient",
                "password": password,
            },
            format="json",
        )
        assert completed.status_code == 201, completed.content
        portal_user = User.objects.get(phone=phone)
        restricted_grant = active_grants_for_user(portal_user).get(workspace__slug="patient")
        own_records_permission, _ = Permission.objects.get_or_create(
            module_code="FR-POR",
            resource_code="own_records",
            action=PermissionAction.VIEW,
        )
        RolePermission.objects.get_or_create(
            role=restricted_grant.user_role.role,
            permission=own_records_permission,
            scope_type=ScopeType.SELF,
        )

        _login(patient_client, phone, password, "patient")
        old_session = UserSession.objects.filter(user=portal_user).latest("created_at")
        assert patient_client.get("/api/v1/patient/clinical-records/").status_code in {401, 403}

        departments = patient_client.get("/api/v1/appointments/patient/departments/")
        doctors = patient_client.get("/api/v1/appointments/patient/doctors/")
        assert departments.status_code == doctors.status_code == 200
        booking = _booking_data(fixtures)
        availability = patient_client.get(
            "/api/v1/appointments/patient/availability/",
            {
                "doctor_id": str(booking["doctor_id"]),
                "department_id": str(booking["department_id"]),
                "date": booking["start_at"].date().isoformat(),
            },
        )
        assert availability.status_code == 200, availability.content
        requested = patient_client.post(
            "/api/v1/appointments/patient/requests/",
            {
                "doctor_id": str(booking["doctor_id"]),
                "department_id": str(booking["department_id"]),
                "start_at": booking["start_at"].isoformat(),
                "visit_type": booking["visit_type"],
                "remarks": booking["remarks"],
                "service_code": booking["service_code"],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"enr-e2e-book-{uuid4().hex}",
        )
        assert requested.status_code == 201, requested.content
        appointment = Appointment.objects.get(portal_user=portal_user)
        assert appointment.patient_id is None
        assert appointment.status == AppointmentStatus.REQUESTED

        reception_client = APIClient()
        _login(
            reception_client,
            fixtures["rec_user"].username,
            "synthetic-dev-password-only",
            "reception",
        )
        approved_appointment = reception_client.post(
            f"/api/v1/appointments/{appointment.id}/approve/",
            {"remarks": "Synthetic first visit"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"enr-e2e-approval-{uuid4().hex}",
        )
        assert approved_appointment.status_code == 200, approved_appointment.content
        appointment.refresh_from_db()
        provenance = (appointment.id, appointment.portal_user_id, appointment.status)
        assert appointment.patient_id is None

        create_permission, _ = Permission.objects.get_or_create(
            module_code="FR-PAT",
            resource_code="patient",
            action=PermissionAction.CREATE,
        )
        RolePermission.objects.get_or_create(
            role=fixtures["rec_grant"].user_role.role,
            permission=create_permission,
            scope_type=ScopeType.HOSPITAL,
        )

        registered = reception_client.post(
            "/api/v1/patients/",
            {"first_name": "Synthetic", "last_name": "LinkedPatient", "approximate_age": 35},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"enr-e2e-pat-{uuid4().hex}",
        )
        assert registered.status_code == 201, registered.content
        patient_id = registered.json()["data"]["id"]
        clinical_patient = Patient.objects.get(id=patient_id)
        assert clinical_patient.uhid
        assert clinical_patient.identity_status == "unverified"
        assert clinical_patient.portal_user_id is None

        first_visit = reception_client.post(
            f"/api/v1/patients/first-visit-appointments/{appointment.id}/verification/",
            {"candidate_patient_id": str(clinical_patient.id)},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"enr-e2e-first-visit-{uuid4().hex}",
        )
        assert first_visit.status_code == 201, first_visit.content
        verification_id = first_visit.json()["data"]["id"]

        owner_confirmed = patient_client.post(
            f"/api/v1/patients/first-visit-verifications/{verification_id}/confirm-account-ownership/",
            {},
            format="json",
        )
        assert owner_confirmed.status_code == 200, owner_confirmed.content

        verifier, _ = _r01_verifier(fixtures)
        verifier_client = APIClient()
        _login(verifier_client, verifier.username, "synthetic-verifier-password", "administration")
        queue = verifier_client.get("/api/v1/patients/first-visit-verifications/pending/")
        assert queue.status_code == 200, queue.content
        assert any(row["id"] == verification_id for row in queue.json()["data"])
        decision = verifier_client.post(
            f"/api/v1/patients/first-visit-verifications/{verification_id}/review/",
            {
                "outcome": "verified",
                "decision_code": "APPROVED",
                "evidence_references": ["opaque-synthetic-reference:enr-e2e-1"],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"enr-e2e-review-{uuid4().hex}",
        )
        assert decision.status_code == 200, decision.content
        clinical_patient.refresh_from_db()
        assert clinical_patient.identity_status == "verified"

        linked = verifier_client.post(
            f"/api/v1/patients/first-visit-verifications/{verification_id}/link/",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"enr-e2e-link-{uuid4().hex}",
        )
        assert linked.status_code == 200, linked.content
        clinical_patient.refresh_from_db()
        appointment.refresh_from_db()
        assert (appointment.id, appointment.portal_user_id, appointment.status) == provenance
        assert appointment.patient_id == clinical_patient.id
        assert clinical_patient.portal_user_id == portal_user.id
        grant = active_grants_for_user(portal_user).get(workspace__slug="patient")
        assert grant.access_class == "clinical"
        old_session.refresh_from_db()
        assert old_session.revoked_at is not None

        _login(patient_client, phone, password, "patient")
        profile = patient_client.get("/api/v1/patient/me/")
        assert profile.status_code == 200, profile.content
        assert profile.json()["data"]["id"] == str(clinical_patient.id)

        own_encounter = Encounter.objects.create(
            encounter_number=f"ENC-ENR-E2E-{uuid4().hex[:10].upper()}",
            patient=clinical_patient,
            department=fixtures["opd_dept"],
            doctor=fixtures["doc_profile_1"],
            appointment=appointment,
            status=EncounterStatus.COMPLETED,
            completed_at=timezone.now(),
            created_by=fixtures["doc_user_1"],
        )
        note = ClinicalNote.objects.create(
            encounter=own_encounter,
            patient=clinical_patient,
            note_status=NoteStatus.FINAL,
            created_by=fixtures["doc_user_1"],
            finalized_by=fixtures["doc_user_1"],
            finalized_at=timezone.now(),
        )
        ClinicalNoteVersion.objects.create(
            clinical_note=note,
            version_number=1,
            content={"summary": "Synthetic released record"},
            author=fixtures["doc_user_1"],
            approval_status=NoteVersionApprovalStatus.APPROVED,
        )
        other_patient = fixtures["patient_1"]
        other_encounter = Encounter.objects.create(
            encounter_number=f"ENC-ENR-OTHER-{uuid4().hex[:8].upper()}",
            patient=other_patient,
            department=fixtures["opd_dept"],
            doctor=fixtures["doc_profile_1"],
            status=EncounterStatus.COMPLETED,
            completed_at=timezone.now(),
            created_by=fixtures["doc_user_1"],
        )
        records = patient_client.get("/api/v1/patient/clinical-records/")
        assert records.status_code == 200, records.content
        body = records.json()["data"]
        assert body["patient_id"] == str(clinical_patient.id)
        assert own_encounter.encounter_number in str(body)
        assert "Synthetic released record" in str(body)
        assert other_encounter.encounter_number not in str(body)
        other_patient_records = patient_client.get(
            "/api/v1/patient/clinical-records/",
            {"patient_id": str(other_patient.id), "hospital_id": str(hospital.id)},
        )
        assert other_patient_records.status_code == 403, other_patient_records.content
        other_hospital = HospitalProfile.objects.create(
            hospital_code=f"ENR-E2E-OTHER-{uuid4().hex[:8]}",
            hospital_name="Synthetic Other Hospital",
        )
        cross_hospital_patient = Patient.objects.create(
            hospital=other_hospital,
            uhid=f"ENR-E2E-FOREIGN-{uuid4().hex[:8]}",
            first_name="Foreign",
            last_name="Patient",
            age_years_estimate=29,
        )
        cross_hospital_records = patient_client.get(
            "/api/v1/patient/clinical-records/",
            {"patient_id": str(cross_hospital_patient.id)},
        )
        assert cross_hospital_records.status_code == 403, cross_hospital_records.content
        assert AuditEvent.objects.filter(
            resource_id=verification_id,
            action="patient.first_visit_clinical_link.completed",
        ).exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_final_link_attempts_produce_one_consistent_linkage(monkeypatch):
    from apps.patients import enrollment_services

    fixtures, portal_user, appointment, patient, record, actor, request = _link_context()
    service_actor = User.objects.create_superuser(
        username=f"enr-concurrent-iam-{uuid4().hex[:8]}",
        password="Synthetic!IamActorPassword91",
        first_name="Synthetic IAM actor",
    )
    monkeypatch.setattr(
        enrollment_services,
        "_get_policy",
        lambda: _SyntheticPolicy(authorized_actor_id=actor.id),
    )
    monkeypatch.setattr(
        enrollment_services,
        "_get_patient_grant_transition",
        CanonicalIamPatientGrantTransition,
    )
    barrier = Barrier(2)

    def attempt(key: str):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return link_verified_first_visit_patient(
                request,
                verification_id=record.id,
                actor=actor,
                hospital_id=patient.hospital_id,
                idempotency_key=key,
            )
        except EnrollmentConflict:
            return "conflict"
        finally:
            close_old_connections()

    with override_settings(
        PATIENT_FINAL_LINKAGE_ENABLED=True,
        NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME=service_actor.username,
    ), ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, ("race-link-a", "race-link-b")))

    assert sum(result != "conflict" for result in results) == 1
    assert results.count("conflict") == 1
    patient.refresh_from_db()
    appointment.refresh_from_db()
    record.refresh_from_db()
    assert patient.portal_user_id == portal_user.id
    assert appointment.patient_id == patient.id
    assert appointment.portal_user_id == portal_user.id
    assert record.linked_at is not None
    grant = active_grants_for_user(portal_user).get(workspace__slug="patient")
    assert grant.access_class == "clinical"
    assert AuditEvent.objects.filter(
        resource_id=record.id, action="patient.first_visit_clinical_link.completed"
    ).count() == 1
    assert AuditEvent.objects.filter(
        action="patient.first_visit_clinical_link.denied", patient_id=patient.id
    ).count() == 1
