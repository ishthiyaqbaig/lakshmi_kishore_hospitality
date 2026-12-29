import uuid
from datetime import timedelta

import pytest
from django.test import override_settings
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
from apps.audit.models import AuditEvent
from apps.iam.models import (
    IdentityType,
    Permission,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)
from apps.iam.services import active_grants_for_user
from apps.patients.enrollment_services import (
    EnrollmentConflict,
    confirm_first_visit_account_ownership,
    first_visit_link_eligibility,
    get_first_visit_verification_status,
    link_verified_first_visit_patient,
    list_first_visit_verification_queue,
    request_first_visit_verification,
    review_first_visit_verification,
)
from apps.patients.enrollment_views import _first_visit_status_payload
from apps.patients.models import Patient


class _SyntheticApprovedPolicy:
    policy_version = "synthetic-enr-07a-v1"

    def __init__(self, verifier_id):
        self.verifier_id = verifier_id

    def authorize_first_visit_verification_queue(self, *, actor, hospital_id, **_):
        if actor.id != self.verifier_id:
            raise PermissionDenied("Synthetic verifier permission denied.")

    def authorize_first_visit_verification_review(self, *, actor, request_record, **_):
        if actor.id != self.verifier_id or actor.id == request_record.requested_by_id:
            raise PermissionDenied("Synthetic verifier permission denied.")

    def validate_first_visit_verification_evidence(self, *, references, **_):
        if not references or any(not ref.startswith("synthetic-ref:") for ref in references):
            raise PermissionDenied("Synthetic evidence reference rejected.")

    def verify_portal_account_ownership(self, **_):
        return True

    def validate_first_visit_decision_code(self, *, decision_code, **_):
        return decision_code == "SYNTHETIC_VERIFIED"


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


def _r01_verifier(fixtures, *, permission_actions=("view", "decide", "finalize")):
    verifier = User.objects.create_user(
        username=f"enr-r01-{uuid.uuid4().hex[:8]}",
        password="synthetic-verifier-password",
        first_name="Synthetic Verifier",
        identity_type=IdentityType.STAFF,
        account_state="active",
        is_active=True,
    )
    role, _ = Role.objects.get_or_create(
        code="R-01", defaults={"name": "Hospital Administrator", "is_system_role": True}
    )
    user_role = UserRole.objects.create(
        user=verifier,
        role=role,
        valid_from=timezone.now() - timedelta(minutes=1),
        assigned_by=fixtures["rec_user"],
        is_active=True,
    )
    workspace, _ = Workspace.objects.get_or_create(
        slug="administration",
        defaults={
            "portal_index": 1,
            "name": "Administration",
            "audience": "staff",
            "requires_grant": True,
        },
    )
    grant = WorkspaceGrant.objects.create(
        user_role=user_role,
        workspace=workspace,
        hospital=fixtures["hospital"],
        valid_from=timezone.now() - timedelta(minutes=1),
        approved_by=fixtures["rec_user"],
    )
    for action in permission_actions:
        if action == "finalize":
            resource = "identity-linkage"
        else:
            resource = "identity-verification"
        permission, _ = Permission.objects.get_or_create(
            module_code="FR-PAT", resource_code=resource, action=action
        )
        RolePermission.objects.get_or_create(
            role=role,
            permission=permission,
            scope_type=ScopeType.HOSPITAL,
        )
    request = APIRequestFactory().get("/api/v1/patients/first-visit-verifications/pending/")
    request.user = verifier
    request.active_grant = grant
    request.request_id = str(uuid.uuid4())
    return verifier, request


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


@pytest.mark.django_db
def test_authorized_verifier_queue_and_decision_path_are_policy_scoped(monkeypatch):
    fixtures, _, appointment, request = _first_visit_context()
    candidate = fixtures["patient_1"]
    record, created = request_first_visit_verification(
        request,
        appointment_id=appointment.id,
        candidate_patient_id=candidate.id,
        actor=fixtures["rec_user"],
        hospital_id=fixtures["hospital"].id,
        idempotency_key="first-visit-verifier-flow-01",
    )
    verifier = fixtures["doc_user_1"]
    policy = _SyntheticApprovedPolicy(verifier.id)
    monkeypatch.setattr("apps.patients.enrollment_services._get_policy", lambda: policy)

    queue = list_first_visit_verification_queue(
        request=request, actor=verifier, hospital_id=fixtures["hospital"].id
    )
    assert created is True
    assert [item.id for item in queue] == [record.id]
    with pytest.raises(PermissionDenied):
        list_first_visit_verification_queue(
            request=request,
            actor=fixtures["rec_user"],
            hospital_id=fixtures["hospital"].id,
        )
    with pytest.raises(PermissionDenied):
        review_first_visit_verification(
            request,
            verification_id=record.id,
            actor=fixtures["rec_user"],
            hospital_id=fixtures["hospital"].id,
            outcome="verified",
            decision_code="SYNTHETIC_VERIFIED",
            evidence_references=["synthetic-ref:proof-1"],
            idempotency_key="first-visit-self-review-01",
        )

    reviewed = review_first_visit_verification(
        request,
        verification_id=record.id,
        actor=verifier,
        hospital_id=fixtures["hospital"].id,
        outcome="verified",
        decision_code="SYNTHETIC_VERIFIED",
        evidence_references=["synthetic-ref:proof-1"],
        idempotency_key="first-visit-verifier-decision-01",
    )
    candidate.refresh_from_db()
    assert reviewed.state == "verified"
    assert reviewed.reviewed_by_id == verifier.id
    assert reviewed.evidence_references == ["synthetic-ref:proof-1"]
    assert candidate.identity_status == "verified"
    assert appointment.patient_id is None
    assert appointment.portal_user_id == record.portal_user_id


@pytest.mark.django_db
def test_approved_hospital_policy_requires_r01_scope_and_r14_account_confirmation():
    fixtures, portal_user, appointment, reception_request = _first_visit_context()
    record, created = request_first_visit_verification(
        reception_request,
        appointment_id=appointment.id,
        candidate_patient_id=fixtures["patient_1"].id,
        actor=fixtures["rec_user"],
        hospital_id=fixtures["hospital"].id,
        idempotency_key="approved-policy-r01-flow",
    )
    verifier, verifier_request = _r01_verifier(fixtures)
    owner_grant = active_grants_for_user(portal_user).filter(
        workspace__slug="patient", hospital_id=fixtures["hospital"].id
    ).first()
    owner_request = APIRequestFactory().post(
        f"/api/v1/patients/first-visit-verifications/{record.id}/confirm-account-ownership/"
    )
    owner_request.user = portal_user
    owner_request.active_grant = owner_grant
    owner_request.request_id = str(uuid.uuid4())
    with override_settings(
        PATIENT_ENROLLMENT_POLICY_APPROVED=True,
        PATIENT_ENROLLMENT_POLICY_VERSION="synthetic-approved-enr-07a-v1",
    ):
        queue = list_first_visit_verification_queue(
            request=verifier_request,
            actor=verifier,
            hospital_id=fixtures["hospital"].id,
        )
        assert created is True
        assert [row.id for row in queue] == [record.id]
        with pytest.raises(PermissionDenied, match="account ownership"):
            review_first_visit_verification(
                verifier_request,
                verification_id=record.id,
                actor=verifier,
                hospital_id=fixtures["hospital"].id,
                outcome="verified",
                decision_code="APPROVED",
                evidence_references=["opaque-evidence-reference:synthetic-1"],
                idempotency_key="approved-policy-before-owner-confirmation",
            )

        confirmed = confirm_first_visit_account_ownership(
            request=owner_request,
            verification_id=record.id,
            actor=portal_user,
            hospital_id=fixtures["hospital"].id,
        )
        assert confirmed.portal_account_owner_confirmed_at is not None
        reviewed = review_first_visit_verification(
            verifier_request,
            verification_id=record.id,
            actor=verifier,
            hospital_id=fixtures["hospital"].id,
            outcome="verified",
            decision_code="approved",
            evidence_references=["opaque-evidence-reference:synthetic-1"],
            idempotency_key="approved-policy-after-owner-confirmation",
        )

    assert reviewed.state == "verified"
    assert reviewed.decision_code == "APPROVED"
    assert reviewed.policy_version == "synthetic-approved-enr-07a-v1"
    assert reviewed.reviewed_by_id == verifier.id
    assert appointment.patient_id is None
    assert appointment.portal_user_id == portal_user.id


@pytest.mark.django_db
def test_approved_policy_rejects_r01_without_explicit_hospital_decision_permission():
    fixtures, _, appointment, reception_request = _first_visit_context()
    record, _ = request_first_visit_verification(
        reception_request,
        appointment_id=appointment.id,
        candidate_patient_id=fixtures["patient_1"].id,
        actor=fixtures["rec_user"],
        hospital_id=fixtures["hospital"].id,
        idempotency_key="approved-policy-missing-decide",
    )
    verifier, verifier_request = _r01_verifier(fixtures, permission_actions=("view",))
    with override_settings(
        PATIENT_ENROLLMENT_POLICY_APPROVED=True,
        PATIENT_ENROLLMENT_POLICY_VERSION="synthetic-approved-enr-07a-v1",
    ), pytest.raises(PermissionDenied, match="explicit hospital-scoped"):
        review_first_visit_verification(
            verifier_request,
            verification_id=record.id,
            actor=verifier,
            hospital_id=fixtures["hospital"].id,
            outcome="rejected",
            decision_code="EVIDENCE_INSUFFICIENT",
            evidence_references=["opaque-evidence-reference:synthetic-2"],
            idempotency_key="approved-policy-deny-missing-decide",
        )


@pytest.mark.django_db
def test_approved_policy_final_link_transitions_iam_and_preserves_appointment_provenance():
    fixtures, portal_user, appointment, reception_request = _first_visit_context()
    candidate = fixtures["patient_1"]
    record, _ = request_first_visit_verification(
        reception_request,
        appointment_id=appointment.id,
        candidate_patient_id=candidate.id,
        actor=fixtures["rec_user"],
        hospital_id=fixtures["hospital"].id,
        idempotency_key="approved-policy-final-link-request",
    )
    verifier, verifier_request = _r01_verifier(fixtures)
    owner_grant = active_grants_for_user(portal_user).filter(
        workspace__slug="patient", hospital_id=fixtures["hospital"].id
    ).first()
    owner_request = APIRequestFactory().post("/api/v1/patients/first-visit-verifications/mine/")
    owner_request.user = portal_user
    owner_request.active_grant = owner_grant
    owner_request.request_id = str(uuid.uuid4())
    service_actor = User.objects.create_superuser(
        username=f"enr-iam-transition-{uuid.uuid4().hex[:8]}",
        password="synthetic-iam-service-password",
        first_name="Synthetic IAM Service",
    )
    with override_settings(
        PATIENT_ENROLLMENT_POLICY_APPROVED=True,
        PATIENT_ENROLLMENT_POLICY_VERSION="synthetic-approved-enr-07a-v1",
        PATIENT_FINAL_LINKAGE_ENABLED=True,
        NEXTCARE_PATIENT_RESTRICTED_GRANT_ACTOR_USERNAME=service_actor.username,
    ):
        confirm_first_visit_account_ownership(
            request=owner_request,
            verification_id=record.id,
            actor=portal_user,
            hospital_id=fixtures["hospital"].id,
        )
        reviewed = review_first_visit_verification(
            verifier_request,
            verification_id=record.id,
            actor=verifier,
            hospital_id=fixtures["hospital"].id,
            outcome="verified",
            decision_code="APPROVED",
            evidence_references=["opaque-evidence-reference:synthetic-final-link"],
            idempotency_key="approved-policy-final-link-decision",
        )
        assert first_visit_link_eligibility(
            request=verifier_request,
            actor=verifier,
            record=reviewed,
            hospital_id=fixtures["hospital"].id,
        ) == (True, "")
        linked = link_verified_first_visit_patient(
            verifier_request,
            verification_id=record.id,
            actor=verifier,
            hospital_id=fixtures["hospital"].id,
            idempotency_key="approved-policy-final-link-execute",
        )

    appointment.refresh_from_db()
    candidate.refresh_from_db()
    record.refresh_from_db()
    grants = list(active_grants_for_user(portal_user).filter(workspace__slug="patient"))
    assert candidate.portal_user_id == portal_user.id
    assert appointment.patient_id == candidate.id
    assert appointment.portal_user_id == portal_user.id
    assert appointment.status == "confirmed"
    assert record.id == linked.id
    assert record.linked_by_id == verifier.id and record.linked_at is not None
    assert len(grants) == 1 and grants[0].access_class == "clinical"
    actions = set(
        AuditEvent.objects.filter(module_code="FR-PAT", resource_id=record.id).values_list("action", flat=True)
    )
    assert {
        "patient.first_visit.account_ownership_confirmed",
        "patient.first_visit_verification.verified",
        "patient.first_visit_clinical_link.completed",
    }.issubset(actions)


@pytest.mark.django_db
def test_my_first_visit_status_and_confirmation_are_account_scoped():
    fixtures, portal_user, appointment, reception_request = _first_visit_context()
    record, _ = request_first_visit_verification(
        reception_request,
        appointment_id=appointment.id,
        candidate_patient_id=fixtures["patient_1"].id,
        actor=fixtures["rec_user"],
        hospital_id=fixtures["hospital"].id,
        idempotency_key="owner-status-confirm",
    )
    from apps.patients.enrollment_services import list_my_first_visit_verifications

    owner_grant = active_grants_for_user(portal_user).filter(
        workspace__slug="patient", hospital_id=fixtures["hospital"].id
    ).first()
    owner_request = APIRequestFactory().get("/api/v1/patients/first-visit-verifications/mine/")
    owner_request.user = portal_user
    owner_request.active_grant = owner_grant
    owner_request.request_id = str(uuid.uuid4())
    assert [item.id for item in list_my_first_visit_verifications(
        request=owner_request, actor=portal_user, hospital_id=fixtures["hospital"].id
    )] == [record.id]

    other_user, _ = _account_with_completed_enrollment(fixtures["hospital"])
    with pytest.raises(PermissionDenied):
        confirm_first_visit_account_ownership(
            request=owner_request,
            verification_id=record.id,
            actor=other_user,
            hospital_id=fixtures["hospital"].id,
        )
