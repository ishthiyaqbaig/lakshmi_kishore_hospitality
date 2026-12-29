from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.test import SimpleTestCase, override_settings
from django.urls import resolve
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIRequestFactory

from apps.iam.models import IdentityType
from apps.iam.permissions import PortalPermission
from apps.patients.enrollment_services import (
    EnrollmentPolicyUnavailable,
    list_first_visit_verification_queue,
    review_first_visit_verification,
)
from apps.patients.enrollment_views import (
    FirstVisitClinicalLinkView,
    FirstVisitVerificationQueueView,
    FirstVisitVerificationView,
    PatientEnrollmentStaffPermission,
    PatientIdentityVerificationRequestView,
)


class PatientEnrollmentApiBoundaryTests(SimpleTestCase):
    def test_enrollment_permission_rejects_patient_identity_even_with_coarse_grant(self):
        permission = PatientEnrollmentStaffPermission()
        request = SimpleNamespace(user=SimpleNamespace(identity_type=IdentityType.PATIENT))
        view = SimpleNamespace()
        with (
            patch.object(PortalPermission, "has_permission", return_value=True),
            patch("apps.patients.enrollment_views.record_audit_event") as audit,
            self.assertRaises(PermissionDenied),
        ):
            permission.has_permission(request, view)
        audit.assert_called_once()

    @override_settings(PATIENT_ENROLLMENT_POLICY_PROVIDER=None)
    def test_missing_policy_is_returned_as_structured_service_unavailable(self):
        patient_id = uuid4()
        hospital_id = uuid4()
        patient = SimpleNamespace(
            id=patient_id,
            hospital_id=hospital_id,
            identity_status="unverified",
            merged_into_patient_id=None,
        )
        request = APIRequestFactory().post(
            "/api/v1/patients/identity-verifications/",
            {"evidence_references": []},
            format="json",
            HTTP_IDEMPOTENCY_KEY="verification-test-1",
        )
        with (
            patch.object(PatientIdentityVerificationRequestView, "permission_classes", []),
            patch("apps.patients.enrollment_views.get_patient_detail_or_404", return_value=patient),
            patch("apps.patients.enrollment_services._audit_denial"),
        ):
            response = PatientIdentityVerificationRequestView.as_view()(
                request, patient_id=str(patient_id)
            )
        self.assertEqual(response.status_code, 503, response.data)
        self.assertEqual(response.data["error"]["code"], "PATIENT_ENROLLMENT_POLICY_UNAVAILABLE")

    def test_routes_are_registered_under_the_pat_namespace(self):
        self.assertEqual(
            resolve("/api/v1/patients/enrollments/").url_name,
            "patients-portal-enrollment-request",
        )
        self.assertEqual(
            resolve("/api/v1/patients/00000000-0000-0000-0000-000000000001/identity-verifications/").url_name,
            "patients-identity-verification-request",
        )
        self.assertEqual(
            resolve("/api/v1/patients/first-visit-verifications/pending/").func.view_class,
            FirstVisitVerificationQueueView,
        )
        self.assertEqual(
            resolve(
                "/api/v1/patients/00000000-0000-0000-0000-000000000001/identity-verifications/00000000-0000-0000-0000-000000000002/decision/"
            ).url_name,
            "patients-identity-verification-decision",
        )
        self.assertEqual(
            resolve(
                "/api/v1/patients/first-visit-appointments/00000000-0000-0000-0000-000000000001/verification/"
            ).func.view_class,
            FirstVisitVerificationView,
        )
        self.assertEqual(
            resolve(
                "/api/v1/patients/first-visit-verifications/00000000-0000-0000-0000-000000000001/link/"
            ).func.view_class,
            FirstVisitClinicalLinkView,
        )

    def test_reception_link_policy_blocker_uses_structured_service_unavailable(self):
        response = FirstVisitClinicalLinkView._domain_error(
            SimpleNamespace(), EnrollmentPolicyUnavailable("approval required")
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["error"]["code"], "PATIENT_ENROLLMENT_POLICY_UNAVAILABLE")

    def test_verifier_queue_policy_blocker_uses_structured_service_unavailable(self):
        response = FirstVisitVerificationQueueView._domain_error(
            SimpleNamespace(), EnrollmentPolicyUnavailable("approval required")
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["error"]["code"], "PATIENT_ENROLLMENT_POLICY_UNAVAILABLE")

    @override_settings(PATIENT_ENROLLMENT_POLICY_PROVIDER=None)
    def test_first_visit_review_stays_fail_closed_without_approved_policy(self):
        with (
            patch("apps.patients.enrollment_services._audit_denial"),
            self.assertRaises(EnrollmentPolicyUnavailable),
        ):
            review_first_visit_verification(
                SimpleNamespace(),
                verification_id=uuid4(),
                actor=SimpleNamespace(id=uuid4()),
                hospital_id=uuid4(),
                outcome="verified",
                decision_code="synthetic-decision",
                evidence_references=["synthetic-evidence-reference"],
                idempotency_key="review-test-01",
            )

    @override_settings(PATIENT_ENROLLMENT_POLICY_PROVIDER=None)
    def test_verifier_queue_is_unavailable_without_approved_policy(self):
        with self.assertRaises(EnrollmentPolicyUnavailable):
            list_first_visit_verification_queue(
                request=SimpleNamespace(),
                actor=SimpleNamespace(id=uuid4()),
                hospital_id=uuid4(),
            )
