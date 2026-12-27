from types import SimpleNamespace

from django.test import SimpleTestCase, override_settings
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.patients.enrollment_serializers import (
    PatientIdentityVerificationDecisionSerializer,
    PatientIdentityVerificationRequestSerializer,
    PatientPortalEnrollmentRequestSerializer,
)
from apps.patients.enrollment_services import (
    EnrollmentConflict,
    EnrollmentPolicyUnavailable,
    _get_policy,
    hash_idempotency_key,
    request_fingerprint,
    validate_enrollment_transition,
    validate_evidence_reference_shape,
    validate_idempotent_retry,
    validate_patient_hospital_scope,
    validate_verification_transition,
)
from apps.patients.models import (
    FirstVisitVerificationRequest,
    PatientIdentityVerificationRequest,
    PatientPortalEnrollmentRequest,
)


class PatientEnrollmentFoundationTests(SimpleTestCase):
    def test_idempotency_hash_is_stable_and_rejects_malformed_keys(self):
        self.assertEqual(hash_idempotency_key("enroll-001"), hash_idempotency_key("enroll-001"))
        self.assertNotEqual(hash_idempotency_key("enroll-001"), hash_idempotency_key("enroll-002"))
        with self.assertRaises(ValidationError):
            hash_idempotency_key(" ")
        self.assertEqual(request_fingerprint({"patient": "a", "hospital": "b"}), request_fingerprint({"hospital": "b", "patient": "a"}))

    def test_reused_idempotency_key_cannot_cross_patient_or_payload(self):
        validate_idempotent_retry(
            existing_patient_id="patient-a",
            existing_fingerprint="same",
            requested_patient_id="patient-a",
            requested_fingerprint="same",
        )
        with self.assertRaises(EnrollmentConflict):
            validate_idempotent_retry(
                existing_patient_id="patient-a",
                existing_fingerprint="same",
                requested_patient_id="patient-b",
                requested_fingerprint="same",
            )

    def test_evidence_reference_validation_matches_transport_limits(self):
        self.assertEqual(
            validate_evidence_reference_shape(["  opaque-ref-01  "]), ["opaque-ref-01"]
        )
        with self.assertRaises(ValidationError):
            validate_evidence_reference_shape(["   "])
        with self.assertRaises(ValidationError):
            validate_evidence_reference_shape(["x" * 501])
        with self.assertRaises(ValidationError):
            validate_evidence_reference_shape(["ref"] * 65)
        with self.assertRaises(ValidationError):
            validate_evidence_reference_shape("opaque-ref-01")

    def test_hospital_and_merged_patient_context_fail_closed(self):
        patient = SimpleNamespace(
            hospital_id="hospital-a", identity_status="unverified", merged_into_patient_id=None
        )
        with self.assertRaises(PermissionDenied):
            validate_patient_hospital_scope(patient, "hospital-b")
        patient.hospital_id = "hospital-a"
        patient.identity_status = "merged"
        with self.assertRaises(EnrollmentConflict):
            validate_patient_hospital_scope(patient, "hospital-a")

    def test_verification_and_enrollment_state_transitions_reject_skips(self):
        validate_verification_transition("requested", "verified")
        with self.assertRaises(EnrollmentConflict):
            validate_verification_transition("verified", "rejected")
        with self.assertRaises(EnrollmentConflict):
            validate_enrollment_transition("requested", "active")
        validate_enrollment_transition("activation_pending", "active")

    def test_models_declare_database_idempotency_and_open_request_constraints(self):
        verification_constraints = {constraint.name for constraint in PatientIdentityVerificationRequest._meta.constraints}
        enrollment_constraints = {constraint.name for constraint in PatientPortalEnrollmentRequest._meta.constraints}
        first_visit_constraints = {constraint.name for constraint in FirstVisitVerificationRequest._meta.constraints}
        self.assertIn("uq_pat_verify_request_key", verification_constraints)
        self.assertIn("uq_pat_verify_pending_patient", verification_constraints)
        self.assertIn("uq_pat_enrollment_request_key", enrollment_constraints)
        self.assertIn("uq_pat_enrollment_open_patient", enrollment_constraints)
        self.assertIn("uq_pat_first_visit_request_key", first_visit_constraints)
        self.assertIn("uq_pat_first_visit_open_appt", first_visit_constraints)
        self.assertIn("ck_pat_first_visit_review_state", first_visit_constraints)

    def test_proposed_serializers_validate_shape_without_choosing_evidence_types(self):
        request = PatientIdentityVerificationRequestSerializer(
            data={"evidence_references": ["opaque-ref-01"]}
        )
        self.assertTrue(request.is_valid(), request.errors)
        self.assertFalse(
            PatientIdentityVerificationRequestSerializer(
                data={"evidence_references": [""]}
            ).is_valid()
        )
        self.assertTrue(
            PatientIdentityVerificationDecisionSerializer(
                data={"outcome": "verified", "decision_code": "owner-approved-code"}
            ).is_valid()
        )
        self.assertFalse(
            PatientIdentityVerificationDecisionSerializer(
                data={"outcome": "pending", "decision_code": "x"}
            ).is_valid()
        )
        self.assertFalse(
            PatientPortalEnrollmentRequestSerializer(data={"patient_id": "not-a-uuid"}).is_valid()
        )

    @override_settings(PATIENT_ENROLLMENT_POLICY_PROVIDER=None)
    def test_unconfigured_hospital_policy_blocks_verification_and_enrollment_operations(self):
        with self.assertRaises(EnrollmentPolicyUnavailable):
            _get_policy()

    @override_settings(
        PATIENT_ENROLLMENT_POLICY_PROVIDER="apps.patients.test_first_visit_verification.UnusedPolicy",
        PATIENT_ENROLLMENT_POLICY_APPROVED=False,
    )
    def test_configured_provider_cannot_activate_draft_identity_policy(self):
        with self.assertRaises(EnrollmentPolicyUnavailable):
            _get_policy()

    def test_final_clinical_linkage_is_disabled_by_default(self):
        from django.conf import settings

        self.assertFalse(settings.PATIENT_FINAL_LINKAGE_ENABLED)
