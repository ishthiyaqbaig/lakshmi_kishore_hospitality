from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from django.test import SimpleTestCase, override_settings
from django.urls import resolve
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIRequestFactory

from apps.iam.models import IdentityType
from apps.iam.permissions import PortalPermission
from apps.patients.enrollment_services import (
    ApprovedHospitalEnrollmentPolicy,
    EnrollmentPolicyUnavailable,
    list_first_visit_verification_queue,
    request_patient_portal_enrollment,
    review_first_visit_verification,
)
from apps.patients.enrollment_views import (
    FirstVisitClinicalLinkView,
    FirstVisitVerificationQueueView,
    FirstVisitVerificationView,
    PatientEnrollmentStaffPermission,
    PatientIdentityVerificationRequestView,
    PatientPortalEnrollmentRequestView,
)


class PatientEnrollmentApiBoundaryTests(SimpleTestCase):
    def test_enrollment_service_passes_authenticated_request_to_policy_adapter(self):
        hospital_id = uuid4()
        patient_id = uuid4()
        actor = SimpleNamespace(id=uuid4())
        request = SimpleNamespace(id="request-context")
        patient = SimpleNamespace(
            id=patient_id,
            hospital_id=hospital_id,
            identity_status="verified",
            merged_into_patient_id=None,
            portal_user_id=None,
        )
        enrollment = SimpleNamespace(
            id=uuid4(),
            state="requested",
            requested_at="2026-12-30T10:00:00Z",
            full_clean=Mock(),
        )
        policy = SimpleNamespace(
            policy_version="synthetic-policy-v1",
            authorize_enrollment_request=Mock(),
        )
        enrollment_rows = SimpleNamespace(
            filter=Mock(return_value=SimpleNamespace(first=lambda: None)),
            create=Mock(return_value=enrollment),
        )
        locked_patient_query = SimpleNamespace(get=Mock(return_value=patient))

        with (
            patch("apps.patients.enrollment_services._get_policy", return_value=policy),
            patch("apps.patients.enrollment_services.hash_idempotency_key", return_value="hash"),
            patch("apps.patients.enrollment_services.request_fingerprint", return_value="fingerprint"),
            patch("apps.patients.enrollment_services.transaction.atomic", return_value=nullcontext()),
            patch("apps.patients.enrollment_services.Patient.objects.select_for_update", return_value=locked_patient_query),
            patch("apps.patients.enrollment_services.PatientPortalEnrollmentRequest.objects", enrollment_rows),
            patch("apps.patients.enrollment_services.record_audit_event"),
        ):
            result, created = request_patient_portal_enrollment(
                request,
                patient=patient,
                actor=actor,
                hospital_id=hospital_id,
                idempotency_key="request-1",
            )

        self.assertIs(result, enrollment)
        self.assertTrue(created)
        policy.authorize_enrollment_request.assert_called_once_with(
            actor=actor,
            request=request,
            patient=patient,
            hospital_id=hospital_id,
        )

    @override_settings(PATIENT_ENROLLMENT_POLICY_VERSION="synthetic-policy-v1")
    def test_reception_enrollment_request_policy_uses_existing_hospital_scoped_patient_update(self):
        hospital_id = uuid4()
        grant_id = uuid4()
        grant = SimpleNamespace(id=grant_id, hospital_id=hospital_id)
        actor = SimpleNamespace(
            id=uuid4(),
            is_authenticated=True,
            identity_type=IdentityType.STAFF,
            is_active=True,
        )
        request = SimpleNamespace(active_grant=SimpleNamespace(id=grant_id))
        queryset = SimpleNamespace(
            filter=lambda **kwargs: SimpleNamespace(first=lambda: grant if kwargs == {
                "id": grant_id,
                "hospital_id": hospital_id,
                "workspace__slug": "reception",
                "user_role__role__code": "R-05",
            } else None)
        )
        with (
            patch("apps.iam.services.active_grants_for_user", return_value=queryset),
            patch("apps.iam.services.has_scoped_permission", return_value=True) as permission,
        ):
            ApprovedHospitalEnrollmentPolicy().authorize_enrollment_request(
                actor=actor,
                request=request,
                patient=SimpleNamespace(hospital_id=hospital_id),
                hospital_id=hospital_id,
            )
        permission.assert_called_once_with(
            actor,
            grant,
            module_code="FR-PAT",
            resource_code="patient",
            action="update",
            department_id=None,
        )

    @override_settings(PATIENT_ENROLLMENT_POLICY_VERSION="synthetic-policy-v1")
    def test_reception_enrollment_policy_rejects_cross_hospital_patient(self):
        hospital_id = uuid4()
        with self.assertRaises(PermissionDenied):
            ApprovedHospitalEnrollmentPolicy().authorize_enrollment_request(
                actor=SimpleNamespace(
                    is_authenticated=True,
                    identity_type=IdentityType.STAFF,
                    is_active=True,
                ),
                request=SimpleNamespace(active_grant=None),
                patient=SimpleNamespace(hospital_id=uuid4()),
                hospital_id=hospital_id,
            )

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
            resolve("/api/v1/patients/enrollments/").func.view_class,
            PatientPortalEnrollmentRequestView,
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

    def test_enrollment_status_returns_only_persisted_operational_fields(self):
        patient_id = uuid4()
        hospital_id = uuid4()
        requested_at = "2026-12-30T10:00:00Z"
        patient = SimpleNamespace(id=patient_id, hospital_id=hospital_id)
        record = SimpleNamespace(id=uuid4(), state="requested", requested_at=requested_at)
        request = APIRequestFactory().get(
            "/api/v1/patients/enrollments/",
            {"patient_id": str(patient_id)},
        )
        request.active_grant = SimpleNamespace(
            workspace=SimpleNamespace(slug="reception"),
            user_role=SimpleNamespace(role=SimpleNamespace(code="R-05")),
        )
        with (
            patch.object(PatientPortalEnrollmentRequestView, "permission_classes", []),
            patch("apps.patients.enrollment_views.get_patient_detail_or_404", return_value=patient),
            patch("apps.patients.enrollment_views.get_patient_portal_enrollment_status", return_value=record),
            patch("apps.patients.enrollment_views.record_audit_event"),
        ):
            response = PatientPortalEnrollmentRequestView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["data"],
            {
                "enrollment_request_id": str(record.id),
                "state": "requested",
                "requested_at": requested_at,
            },
        )
        self.assertNotIn("username", response.data["data"])
        self.assertNotIn("portal_user_id", response.data["data"])

    def test_enrollment_status_reports_no_request_without_inventing_state(self):
        patient_id = uuid4()
        patient = SimpleNamespace(id=patient_id, hospital_id=uuid4())
        request = APIRequestFactory().get(
            "/api/v1/patients/enrollments/",
            {"patient_id": str(patient_id)},
        )
        with (
            patch.object(PatientPortalEnrollmentRequestView, "permission_classes", []),
            patch("apps.patients.enrollment_views.get_patient_detail_or_404", return_value=patient),
            patch("apps.patients.enrollment_views.get_patient_portal_enrollment_status", return_value=None),
            patch("apps.patients.enrollment_views.record_audit_event"),
        ):
            response = PatientPortalEnrollmentRequestView.as_view()(request)
        self.assertEqual(
            response.data["data"],
            {"enrollment_request_id": None, "state": None, "requested_at": None},
        )

    def test_enrollment_status_keeps_provisioning_request_id_reception_scoped(self):
        patient_id = uuid4()
        patient = SimpleNamespace(id=patient_id, hospital_id=uuid4())
        record = SimpleNamespace(id=uuid4(), state="requested", requested_at="2026-12-30T10:00:00Z")
        request = APIRequestFactory().get(
            "/api/v1/patients/enrollments/",
            {"patient_id": str(patient_id)},
        )
        request.active_grant = SimpleNamespace(
            workspace=SimpleNamespace(slug="doctor"),
            user_role=SimpleNamespace(role=SimpleNamespace(code="R-03")),
        )
        with (
            patch.object(PatientPortalEnrollmentRequestView, "permission_classes", []),
            patch("apps.patients.enrollment_views.get_patient_detail_or_404", return_value=patient),
            patch("apps.patients.enrollment_views.get_patient_portal_enrollment_status", return_value=record),
            patch("apps.patients.enrollment_views.record_audit_event"),
        ):
            response = PatientPortalEnrollmentRequestView.as_view()(request)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["data"]["enrollment_request_id"])
        self.assertEqual(response.data["data"]["state"], "requested")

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
