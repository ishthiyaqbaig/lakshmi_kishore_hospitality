import uuid
from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIRequestFactory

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
from apps.audit.models import AuditEvent, AuditOutcome
from apps.iam.models import User
from apps.iam.services import active_grants_for_user, restricted_patient_grant_is_valid
from apps.patients.enrollment_services import (
    CanonicalIamPatientGrantTransition,
    EnrollmentConflict,
    EnrollmentPolicyUnavailable,
    link_verified_first_visit_patient,
)
from apps.patients.models import (
    FirstVisitVerificationRequest,
    FirstVisitVerificationState,
    IdentityStatus,
    PatientIdentityMerge,
)


class _SyntheticPolicy:
    policy_version = "synthetic-enr-07a-v1"

    def __init__(self, *, authorized_actor_id, ownership_proven=True):
        self.authorized_actor_id = authorized_actor_id
        self.ownership_proven = ownership_proven

    def authorize_first_visit_clinical_link(self, **context):
        if context["actor"].id != self.authorized_actor_id:
            raise PermissionDenied("Synthetic actor is not approved for final linkage.")
        if context["hospital_id"] != context["patient"].hospital_id:
            raise PermissionDenied("Synthetic policy hospital mismatch.")

    def validate_first_visit_clinical_link(self, **context):
        if not context["evidence_references"] or context["decision_policy_version"] != self.policy_version:
            raise EnrollmentConflict("Synthetic identity decision is not current.")

    def verify_portal_account_ownership(self, **context):
        return self.ownership_proven


class _SyntheticIamTransition:
    """Test adapter only; production PAT code has no direct IAM grant writes."""

    atomic_with_caller = True

    def __init__(self, *, fail=False):
        self.fail = fail
        self.calls = 0

    def transition_restricted_patient_to_linked_patient(self, **context):
        self.calls += 1
        if self.fail:
            raise RuntimeError("synthetic IAM transition failure")
        grant = context["restricted_grant"]
        grant.access_class = "clinical"
        grant.save(update_fields=["access_class"])


def _link_context():
    fixtures = seed_appointment_fixtures()
    portal_user, _ = _account_with_completed_enrollment(fixtures["hospital"])
    appointment = Appointment.objects.create(
        appointment_number=f"APT-LINK-{uuid.uuid4().hex[:10].upper()}",
        portal_user=portal_user,
        doctor=fixtures["doc_profile_1"],
        department=fixtures["opd_dept"],
        service=fixtures["svc_gen"],
        service_code=fixtures["svc_gen"].service_code,
        appointment_date=timezone.localdate() + timedelta(days=14),
        start_at=timezone.now() + timedelta(days=14),
        end_at=timezone.now() + timedelta(days=14, minutes=15),
        visit_type=VisitType.NEW,
        booking_source=BookingSource.PORTAL,
        status=AppointmentStatus.CONFIRMED,
    )
    patient = fixtures["patient_1"]
    patient.identity_status = IdentityStatus.VERIFIED
    patient.save(update_fields=["identity_status"])
    verifier = fixtures["doc_user_1"]
    record = FirstVisitVerificationRequest.objects.create(
        appointment=appointment,
        portal_user=portal_user,
        candidate_patient=patient,
        hospital=fixtures["hospital"],
        state=FirstVisitVerificationState.VERIFIED,
        idempotency_key_hash=uuid.uuid4().hex * 2,
        request_fingerprint=uuid.uuid4().hex * 2,
        decision_idempotency_key_hash=uuid.uuid4().hex * 2,
        decision_fingerprint=uuid.uuid4().hex * 2,
        decision_code="synthetic-verified",
        evidence_references=["synthetic-evidence-ref"],
        policy_version="synthetic-enr-07a-v1",
        requested_by=fixtures["rec_user"],
        reviewed_by=verifier,
        reviewed_at=timezone.now(),
    )
    final_actor = fixtures["doc_user_2"]
    request = APIRequestFactory().post("/internal/patients/first-visit-link/")
    request.user = final_actor
    request.request_id = str(uuid.uuid4())
    return fixtures, portal_user, appointment, patient, record, final_actor, request


def _configure(monkeypatch, *, actor, ownership=True, transition=None):
    from apps.patients import enrollment_services

    policy = _SyntheticPolicy(authorized_actor_id=actor.id, ownership_proven=ownership)
    adapter = transition or _SyntheticIamTransition()
    monkeypatch.setattr(enrollment_services, "_get_policy", lambda: policy)
    monkeypatch.setattr(enrollment_services, "_get_patient_grant_transition", lambda: adapter)
    return adapter


@pytest.mark.django_db
def test_final_link_is_disabled_without_formal_runtime_gate(monkeypatch):
    _, _, _, patient, record, actor, request = _link_context()
    _configure(monkeypatch, actor=actor)
    with (
        override_settings(PATIENT_FINAL_LINKAGE_ENABLED=False),
        pytest.raises(EnrollmentPolicyUnavailable),
    ):
        link_verified_first_visit_patient(
            request,
            verification_id=record.id,
            actor=actor,
            hospital_id=patient.hospital_id,
            idempotency_key="disabled-link",
        )
    patient.refresh_from_db()
    assert patient.portal_user_id is None


@pytest.mark.django_db
def test_authorized_link_is_atomic_preserves_appointment_and_is_idempotent(monkeypatch):
    _, portal_user, appointment, patient, record, actor, request = _link_context()
    from apps.patients import enrollment_services

    iam_service_actor = User.objects.create_superuser(
        username=f"enr-link-iam-{uuid.uuid4().hex[:8]}",
        password="synthetic-iam-service-password",
        first_name="Synthetic IAM Service",
    )
    policy = _SyntheticPolicy(authorized_actor_id=actor.id)
    monkeypatch.setattr(enrollment_services, "_get_policy", lambda: policy)
    monkeypatch.setattr(
        enrollment_services,
        "_get_patient_grant_transition",
        CanonicalIamPatientGrantTransition,
    )
    original = (appointment.id, appointment.portal_user_id, appointment.status, appointment.version)
    with override_settings(
        PATIENT_FINAL_LINKAGE_ENABLED=True,
        NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME=iam_service_actor.username,
    ):
        linked = link_verified_first_visit_patient(
            request,
            verification_id=record.id,
            actor=actor,
            hospital_id=patient.hospital_id,
            idempotency_key="approved-link-001",
        )
        replay = link_verified_first_visit_patient(
            request,
            verification_id=record.id,
            actor=actor,
            hospital_id=patient.hospital_id,
            idempotency_key="approved-link-001",
        )
    appointment.refresh_from_db()
    patient.refresh_from_db()
    record.refresh_from_db()
    assert linked.id == replay.id == record.id
    assert (appointment.id, appointment.portal_user_id, appointment.status, appointment.version) == original
    assert appointment.patient_id == patient.id
    assert patient.portal_user_id == portal_user.id
    assert record.linked_by_id == actor.id
    assert record.linked_at is not None
    grants = list(active_grants_for_user(portal_user).filter(workspace__slug="patient"))
    assert len(grants) == 1
    assert grants[0].access_class == "clinical"
    assert grants[0].hospital_id == patient.hospital_id
    assert not restricted_patient_grant_is_valid(grants[0])
    with (
        override_settings(PATIENT_FINAL_LINKAGE_ENABLED=True),
        pytest.raises(EnrollmentConflict),
    ):
        link_verified_first_visit_patient(
            request,
            verification_id=record.id,
            actor=actor,
            hospital_id=patient.hospital_id,
            idempotency_key="different-link-key",
        )


@pytest.mark.django_db
def test_unauthorized_actor_and_unproven_account_ownership_are_denied(monkeypatch):
    fixtures, _, _, patient, record, actor, request = _link_context()
    _configure(monkeypatch, actor=fixtures["rec_user"])
    with (
        override_settings(PATIENT_FINAL_LINKAGE_ENABLED=True),
        pytest.raises(PermissionDenied),
    ):
        link_verified_first_visit_patient(
            request,
            verification_id=record.id,
            actor=actor,
            hospital_id=patient.hospital_id,
            idempotency_key="unauthorized-link",
        )

    _, portal_user, appointment, patient, record, actor, request = _link_context()
    _configure(monkeypatch, actor=actor, ownership=False)
    with (
        override_settings(PATIENT_FINAL_LINKAGE_ENABLED=True),
        pytest.raises(PermissionDenied),
    ):
        link_verified_first_visit_patient(
            request,
            verification_id=record.id,
            actor=actor,
            hospital_id=patient.hospital_id,
            idempotency_key="unproven-owner-link",
        )
    patient.refresh_from_db()
    appointment.refresh_from_db()
    assert patient.portal_user_id is None
    assert appointment.patient_id is None


@pytest.mark.django_db
def test_unapproved_or_self_reviewed_verification_cannot_link(monkeypatch):
    _, _, _, patient, record, actor, request = _link_context()
    _configure(monkeypatch, actor=actor)
    record.reviewed_by = record.requested_by
    record.save(update_fields=["reviewed_by"])
    with (
        override_settings(PATIENT_FINAL_LINKAGE_ENABLED=True),
        pytest.raises(EnrollmentConflict),
    ):
        link_verified_first_visit_patient(
            request,
            verification_id=record.id,
            actor=actor,
            hospital_id=patient.hospital_id,
            idempotency_key="self-reviewed-link",
        )


@pytest.mark.django_db
def test_unverified_patient_and_cross_hospital_scope_are_rejected(monkeypatch):
    fixtures, _, appointment, patient, record, actor, request = _link_context()
    _configure(monkeypatch, actor=actor)
    patient.identity_status = IdentityStatus.UNVERIFIED
    patient.save(update_fields=["identity_status"])
    with override_settings(PATIENT_FINAL_LINKAGE_ENABLED=True):
        with pytest.raises(EnrollmentConflict):
            link_verified_first_visit_patient(
                request,
                verification_id=record.id,
                actor=actor,
                hospital_id=patient.hospital_id,
                idempotency_key="unverified-patient-link",
            )
        with pytest.raises(PermissionDenied):
            link_verified_first_visit_patient(
                request,
                verification_id=record.id,
                actor=actor,
                hospital_id=uuid.uuid4(),
                idempotency_key="cross-hospital-link",
            )
        patient.identity_status = IdentityStatus.VERIFIED
        patient.save(update_fields=["identity_status"])
        PatientIdentityMerge.objects.create(
            source_patient=patient,
            target_patient=fixtures["patient_2"],
            match_reason="synthetic-review",
            evidence_summary="synthetic unresolved merge review",
            requested_by_id=fixtures["rec_user"].id,
            approved_by_id=fixtures["doc_user_1"].id,
            approved_at=timezone.now(),
            merge_status="approved",
        )
        with pytest.raises(EnrollmentConflict):
            link_verified_first_visit_patient(
                request,
                verification_id=record.id,
                actor=actor,
                hospital_id=patient.hospital_id,
                idempotency_key="merge-conflict-link",
            )
    appointment.refresh_from_db()
    assert appointment.patient_id is None


@pytest.mark.django_db
def test_failed_iam_transition_rolls_back_patient_appointment_and_audit_state(monkeypatch):
    _, portal_user, appointment, patient, record, actor, request = _link_context()
    _configure(monkeypatch, actor=actor, transition=_SyntheticIamTransition(fail=True))
    with (
        override_settings(PATIENT_FINAL_LINKAGE_ENABLED=True),
        pytest.raises(RuntimeError, match="synthetic IAM transition failure"),
    ):
        link_verified_first_visit_patient(
            request,
            verification_id=record.id,
            actor=actor,
            hospital_id=patient.hospital_id,
            idempotency_key="rollback-link-001",
        )
    patient.refresh_from_db()
    appointment.refresh_from_db()
    record.refresh_from_db()
    assert patient.portal_user_id is None
    assert appointment.patient_id is None
    assert appointment.portal_user_id == portal_user.id
    assert record.linked_at is None
    assert record.linked_by_id is None
    assert AuditEvent.objects.filter(
        module_code="FR-PAT",
        action="patient.first_visit_clinical_link.denied",
        resource_id=patient.id,
        outcome=AuditOutcome.DENIED,
    ).exists()
