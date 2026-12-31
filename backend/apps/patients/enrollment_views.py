"""PAT HTTP boundary for policy-gated patient Portal enrollment operations."""

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import PermissionDenied
from rest_framework.views import APIView

from apps.appointments.models import Appointment
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import api_error
from apps.common.responses import api_success
from apps.iam.models import IdentityType, PermissionAction
from apps.iam.permissions import PortalPermission
from apps.iam.services import (
    PatientEnrollmentError,
    PatientEnrollmentUnavailable,
    provision_patient_portal_account_for_verified_patient,
)

from .dependencies import validate_idempotency_key_header
from .enrollment_serializers import (
    FirstVisitVerificationQueueItemSerializer,
    FirstVisitVerificationRequestSerializer,
    FirstVisitVerificationReviewSerializer,
    FirstVisitVerificationStatusSerializer,
    MyFirstVisitVerificationSerializer,
    PatientIdentityVerificationDecisionResponseSerializer,
    PatientIdentityVerificationDecisionSerializer,
    PatientIdentityVerificationRequestSerializer,
    PatientIdentityVerificationResponseSerializer,
    PatientPortalEnrollmentRequestSerializer,
    PatientPortalEnrollmentResponseSerializer,
    PatientPortalEnrollmentStatusQuerySerializer,
    PatientPortalEnrollmentStatusSerializer,
    PatientPortalProvisionResponseSerializer,
)
from .enrollment_services import (
    EnrollmentConflict,
    EnrollmentPolicyUnavailable,
    confirm_first_visit_account_ownership,
    decide_identity_verification,
    first_visit_link_eligibility,
    get_first_visit_verification_status,
    get_patient_portal_enrollment_status,
    link_verified_first_visit_patient,
    list_first_visit_verification_queue,
    list_my_first_visit_verifications,
    request_first_visit_verification,
    request_identity_verification,
    request_patient_portal_enrollment,
    review_first_visit_verification,
)
from .services import get_patient_detail_or_404

IDEMPOTENCY_PARAMETER = OpenApiParameter(
    name="Idempotency-Key",
    location=OpenApiParameter.HEADER,
    required=True,
    type=str,
    description="Client-generated key; retries must use the same key and payload.",
)


def _grant_hospital_id(grant):
    if grant is None:
        return None
    department = getattr(getattr(grant, "user_role", None), "department", None)
    department_hospital_id = getattr(department, "hospital_id", None)
    if grant.hospital_id and department_hospital_id and grant.hospital_id != department_hospital_id:
        return None
    return grant.hospital_id or department_hospital_id


class PatientEnrollmentStaffPermission(PortalPermission):
    """Require an active IAM grant, existing PAT update scope, and staff identity.

    This is only a coarse HTTP gate. The configured enrollment policy adapter
    remains responsible for deciding which staff roles may verify or enroll.
    """

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        if getattr(request.user, "identity_type", None) != IdentityType.STAFF:
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="auth.permission_denied",
                module_code="FR-PAT",
                resource_type="PatientEnrollment",
                outcome=AuditOutcome.DENIED,
                reason="staff_identity_required",
            )
            raise PermissionDenied("Active staff identity is required.")
        return True


class _PatientEnrollmentStaffView(APIView):
    permission_classes = [PatientEnrollmentStaffPermission]
    permission_map = {
        "POST": [("FR-PAT", "patient", PermissionAction.UPDATE)],
    }
    audit_module_code = "FR-PAT"
    audit_resource_type = "PatientEnrollment"

    @staticmethod
    def _domain_error(request, exc):
        if isinstance(exc, EnrollmentPolicyUnavailable):
            return api_error(
                code="PATIENT_ENROLLMENT_POLICY_UNAVAILABLE",
                message="Patient enrollment policy is not available.",
                status_code=503,
                request=request,
                retryable=False,
            )
        if isinstance(exc, EnrollmentConflict):
            return api_error(
                code="PATIENT_ENROLLMENT_CONFLICT",
                message=str(exc),
                status_code=409,
                request=request,
                retryable=False,
            )
        return None


class PatientIdentityVerificationRequestView(_PatientEnrollmentStaffView):
    @extend_schema(
        summary="Request authorized verification of a registered patient identity",
        parameters=[IDEMPOTENCY_PARAMETER],
        request=PatientIdentityVerificationRequestSerializer,
        responses={201: PatientIdentityVerificationResponseSerializer, 200: PatientIdentityVerificationResponseSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 503: dict},
        tags=["Patients"],
    )
    def post(self, request, patient_id: str):
        serializer = PatientIdentityVerificationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        patient = get_patient_detail_or_404(patient_id, request)
        try:
            record, created = request_identity_verification(
                request,
                patient=patient,
                actor=request.user,
                hospital_id=patient.hospital_id,
                idempotency_key=validate_idempotency_key_header(
                    request.headers.get("Idempotency-Key")
                ),
                evidence_references=serializer.validated_data["evidence_references"],
            )
        except (EnrollmentConflict, EnrollmentPolicyUnavailable) as exc:
            return self._domain_error(request, exc)
        response_data = {
            "id": record.id,
            "patient_id": record.patient_id,
            "hospital_id": record.hospital_id,
            "state": record.state,
            "created": created,
            "requested_at": record.requested_at,
        }
        return api_success(
            PatientIdentityVerificationResponseSerializer(response_data).data,
            request=request,
            status=201 if created else 200,
        )


class PatientIdentityVerificationDecisionView(_PatientEnrollmentStaffView):
    @extend_schema(
        summary="Record an authorized patient identity-verification decision",
        parameters=[IDEMPOTENCY_PARAMETER],
        request=PatientIdentityVerificationDecisionSerializer,
        responses={200: PatientIdentityVerificationDecisionResponseSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 503: dict},
        tags=["Patients"],
    )
    def post(self, request, patient_id: str, verification_request_id: str):
        serializer = PatientIdentityVerificationDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        patient = get_patient_detail_or_404(patient_id, request)
        try:
            record = decide_identity_verification(
                request,
                verification_request_id=verification_request_id,
                patient_id=patient.id,
                actor=request.user,
                hospital_id=patient.hospital_id,
                outcome=serializer.validated_data["outcome"],
                decision_code=serializer.validated_data["decision_code"],
                idempotency_key=validate_idempotency_key_header(
                    request.headers.get("Idempotency-Key")
                ),
            )
        except (EnrollmentConflict, EnrollmentPolicyUnavailable) as exc:
            return self._domain_error(request, exc)
        response_data = {
            "id": record.id,
            "patient_id": record.patient_id,
            "hospital_id": record.hospital_id,
            "state": record.state,
            "decision_code": record.decision_code,
            "policy_version": record.policy_version,
            "decided_at": record.decided_at,
        }
        return api_success(
            PatientIdentityVerificationDecisionResponseSerializer(response_data).data,
            request=request,
        )


class PatientPortalEnrollmentRequestView(_PatientEnrollmentStaffView):
    permission_map = {
        "GET": [("FR-PAT", "patient", PermissionAction.VIEW)],
        "POST": [("FR-PAT", "patient", PermissionAction.UPDATE)],
    }
    allowed_workspaces_map = {
        "POST": ("reception",),
        "GET": ("reception", "doctor", "emergency"),
    }
    allowed_role_codes_map = {
        "POST": ("R-05",),
        "GET": ("R-05", "R-03"),
    }

    @extend_schema(
        summary="Read the latest Patient Portal enrollment request state",
        responses={200: PatientPortalEnrollmentStatusSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Patients"],
    )
    def get(self, request):
        serializer = PatientPortalEnrollmentStatusQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        patient = get_patient_detail_or_404(str(serializer.validated_data["patient_id"]), request)
        record = get_patient_portal_enrollment_status(patient=patient)
        grant = getattr(request, "active_grant", None)
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=getattr(getattr(getattr(grant, "user_role", None), "role", None), "code", None),
            action="patient.portal_enrollment.status_viewed",
            module_code="FR-PAT",
            resource_type="PatientPortalEnrollmentRequest",
            resource_id=record.id if record else patient.id,
            patient_id=patient.id,
            outcome=AuditOutcome.SUCCESS,
        )
        response_data = {
            "enrollment_request_id": (
                record.id
                if record
                and grant is not None
                and grant.workspace.slug == "reception"
                and grant.user_role.role.code == "R-05"
                else None
            ),
            "state": record.state if record else None,
            "requested_at": record.requested_at if record else None,
        }
        return api_success(
            PatientPortalEnrollmentStatusSerializer(response_data).data,
            request=request,
        )

    @extend_schema(
        summary="Request Patient Portal enrollment for a verified patient",
        parameters=[IDEMPOTENCY_PARAMETER],
        request=PatientPortalEnrollmentRequestSerializer,
        responses={201: PatientPortalEnrollmentResponseSerializer, 200: PatientPortalEnrollmentResponseSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 503: dict},
        tags=["Patients"],
    )
    def post(self, request):
        serializer = PatientPortalEnrollmentRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        patient = get_patient_detail_or_404(str(serializer.validated_data["patient_id"]), request)
        try:
            record, created = request_patient_portal_enrollment(
                request,
                patient=patient,
                actor=request.user,
                hospital_id=patient.hospital_id,
                idempotency_key=validate_idempotency_key_header(
                    request.headers.get("Idempotency-Key")
                ),
            )
        except (EnrollmentConflict, EnrollmentPolicyUnavailable) as exc:
            return self._domain_error(request, exc)
        response_data = {
            "id": record.id,
            "patient_id": record.patient_id,
            "hospital_id": record.hospital_id,
            "state": record.state,
            "created": created,
            "requested_at": record.requested_at,
        }
        return api_success(
            PatientPortalEnrollmentResponseSerializer(response_data).data,
            request=request,
            status=201 if created else 200,
        )


class PatientPortalProvisionView(APIView):
    """Provision a single verified PAT record under an authorized Reception grant."""

    permission_classes = [PortalPermission]
    permission_map = {
        "POST": [("FR-IAM", "patient_portal_account", PermissionAction.CREATE)],
    }
    allowed_workspaces = ("reception",)
    allowed_role_codes = ("R-05",)

    @extend_schema(
        summary="Provision an inactive Patient Portal account for a verified Patient",
        parameters=[IDEMPOTENCY_PARAMETER],
        responses={201: PatientPortalProvisionResponseSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 503: dict},
        tags=["Patients"],
    )
    def post(self, request, enrollment_request_id):
        try:
            idempotency_key = validate_idempotency_key_header(
                request.headers.get("Idempotency-Key")
            )
            result = provision_patient_portal_account_for_verified_patient(
                request,
                enrollment_request_id=enrollment_request_id,
                actor=request.user,
                idempotency_key=idempotency_key,
            )
        except PatientEnrollmentUnavailable as exc:
            return api_error(
                code="PATIENT_ENROLLMENT_POLICY_UNAVAILABLE",
                message=str(exc),
                status_code=503,
                request=request,
                retryable=False,
            )
        except PatientEnrollmentError as exc:
            return api_error(
                code="PATIENT_PORTAL_PROVISIONING_REJECTED",
                message=str(exc),
                status_code=409,
                request=request,
                retryable=False,
            )
        response_data = {
            "enrollment_request_id": result["enrollment_request_id"],
            "patient_id": result["patient_id"],
            "state": result["state"],
            "username": result["username"],
            "activation_credential": result["activation_credential"],
            "created": result["created"],
        }
        return api_success(
            PatientPortalProvisionResponseSerializer(response_data).data,
            request=request,
            status=201 if result["created"] else 200,
        )


class FirstVisitVerificationView(_PatientEnrollmentStaffView):
    """Reception request/status for a pre-registration appointment's first visit."""

    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-APT", "appointment", PermissionAction.VIEW)],
        "POST": [("FR-APT", "appointment", PermissionAction.UPDATE)],
    }
    allowed_workspaces = ("reception",)
    allowed_role_codes = ("R-05",)
    audit_module_code = "FR-PAT"
    audit_resource_type = "FirstVisitVerificationRequest"

    def get_permission_department_id(self, request):
        return (
            Appointment.objects.filter(id=self.kwargs.get("appointment_id"))
            .values_list("department_id", flat=True)
            .first()
        )


    @extend_schema(
        summary="Get first-visit identity-verification status for a pre-registration appointment",
        responses={200: FirstVisitVerificationStatusSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Patients"],
    )
    def get(self, request, appointment_id: str):
        grant = request.active_grant
        hospital_id = _grant_hospital_id(grant)
        appointment = (
            Appointment.objects.select_related("department")
            .filter(id=appointment_id)
            .first()
        )
        if appointment is None or hospital_id is None or appointment.department.hospital_id != hospital_id:
            return api_error(
                code="FIRST_VISIT_VERIFICATION_NOT_FOUND",
                message="First-visit verification status is not available.",
                status_code=404,
                request=request,
                retryable=False,
            )
        record = get_first_visit_verification_status(
            request,
            appointment=appointment,
            actor=request.user,
            hospital_id=hospital_id,
        )
        if record is None:
            return api_error(
                code="FIRST_VISIT_VERIFICATION_NOT_FOUND",
                message="No first-visit verification request exists for this appointment.",
                status_code=404,
                request=request,
                retryable=False,
            )
        return api_success(
            FirstVisitVerificationStatusSerializer(_first_visit_status_payload(record)).data,
            request=request,
        )

    @extend_schema(
        summary="Initiate a first-visit verification request for a selected clinical Patient",
        parameters=[IDEMPOTENCY_PARAMETER],
        request=FirstVisitVerificationRequestSerializer,
        responses={201: FirstVisitVerificationStatusSerializer, 200: FirstVisitVerificationStatusSerializer, 400: dict, 401: dict, 403: dict, 409: dict},
        tags=["Patients"],
    )
    def post(self, request, appointment_id: str):
        serializer = FirstVisitVerificationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        grant = request.active_grant
        hospital_id = _grant_hospital_id(grant)
        appointment = (
            Appointment.objects.select_related("department")
            .filter(id=appointment_id)
            .first()
        )
        if appointment is None or hospital_id is None or appointment.department.hospital_id != hospital_id:
            return api_error(
                code="APPOINTMENT_NOT_FOUND",
                message="Appointment is not available in this hospital context.",
                status_code=404,
                request=request,
                retryable=False,
            )
        try:
            record, created = request_first_visit_verification(
                request,
                appointment_id=appointment.id,
                candidate_patient_id=serializer.validated_data["candidate_patient_id"],
                actor=request.user,
                hospital_id=hospital_id,
                idempotency_key=validate_idempotency_key_header(
                    request.headers.get("Idempotency-Key")
                ),
            )
        except (EnrollmentConflict, EnrollmentPolicyUnavailable) as exc:
            return self._domain_error(request, exc)
        response_data = _first_visit_status_payload(record)
        response_data["created"] = created
        return api_success(
            FirstVisitVerificationStatusSerializer(response_data).data,
            request=request,
            status=201 if created else 200,
        )


class FirstVisitVerificationQueueView(_PatientEnrollmentStaffView):
    """Hospital-scoped pending queue; policy adapter makes the verifier decision."""

    permission_classes = [PatientEnrollmentStaffPermission]
    permission_map = {"GET": [("FR-PAT", "identity-verification", PermissionAction.VIEW)]}
    allowed_workspaces = ("administration",)
    allowed_role_codes = ("R-01",)
    audit_module_code = "FR-PAT"
    audit_resource_type = "FirstVisitVerificationRequest"

    @extend_schema(
        summary="List first-visit verification requests authorized for the active verifier",
        responses={200: FirstVisitVerificationQueueItemSerializer(many=True), 401: dict, 403: dict, 503: dict},
        tags=["Patients"],
    )
    def get(self, request):
        hospital_id = _grant_hospital_id(getattr(request, "active_grant", None))
        if hospital_id is None:
            return api_error(
                code="PATIENT_ENROLLMENT_POLICY_UNAVAILABLE",
                message="An active hospital-scoped verifier grant is required.",
                status_code=503,
                request=request,
                retryable=False,
            )
        try:
            records = list_first_visit_verification_queue(
                request=request, actor=request.user, hospital_id=hospital_id
            )
        except EnrollmentPolicyUnavailable as exc:
            return self._domain_error(request, exc)
        payload = []
        for record in records:
            item = _first_visit_status_payload(record)
            item["link_available"], item["link_blocker"] = first_visit_link_eligibility(
                request=request,
                actor=request.user,
                record=record,
                hospital_id=hospital_id,
            )
            item["appointment_number"] = record.appointment.appointment_number
            item["portal_user_id"] = record.portal_user_id
            item["evidence_references"] = record.evidence_references
            payload.append(item)
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="patient.first_visit_verification.queue_item_viewed",
                module_code="FR-PAT",
                resource_type="FirstVisitVerificationRequest",
                resource_id=record.id,
                patient_id=record.candidate_patient_id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "hospital_id": str(hospital_id),
                    "appointment_id": str(record.appointment_id),
                },
            )
        return api_success(
            FirstVisitVerificationQueueItemSerializer(payload, many=True).data,
            request=request,
        )


class FirstVisitVerificationReviewView(_PatientEnrollmentStaffView):
    """Separately authorized verifier review; policy adapter owns verifier rules."""

    permission_map = {"POST": [("FR-PAT", "identity-verification", PermissionAction.DECIDE)]}
    allowed_workspaces = ("administration",)
    allowed_role_codes = ("R-01",)

    def get_permission_department_id(self, request):
        # The approved ENR-07A permission is hospital scoped, never implicitly
        # satisfied by a department assignment.
        return None

    @extend_schema(
        summary="Record a separately authorized first-visit identity and account-ownership review",
        parameters=[IDEMPOTENCY_PARAMETER],
        request=FirstVisitVerificationReviewSerializer,
        responses={200: FirstVisitVerificationStatusSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 503: dict},
        tags=["Patients"],
    )
    def post(self, request, verification_id: str):
        serializer = FirstVisitVerificationReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = None
        from .models import FirstVisitVerificationRequest

        record = (
            FirstVisitVerificationRequest.objects.select_related("appointment__department")
            .filter(id=verification_id)
            .first()
        )
        grant_hospital_id = _grant_hospital_id(request.active_grant)
        if record is None or grant_hospital_id is None or record.hospital_id != grant_hospital_id:
            return api_error(
                code="FIRST_VISIT_VERIFICATION_NOT_FOUND",
                message="First-visit verification request is not available.",
                status_code=404,
                request=request,
                retryable=False,
            )
        try:
            record = review_first_visit_verification(
                request,
                verification_id=verification_id,
                actor=request.user,
                hospital_id=record.hospital_id,
                outcome=serializer.validated_data["outcome"],
                decision_code=serializer.validated_data["decision_code"],
                evidence_references=serializer.validated_data["evidence_references"],
                idempotency_key=validate_idempotency_key_header(
                    request.headers.get("Idempotency-Key")
                ),
            )
        except (EnrollmentConflict, EnrollmentPolicyUnavailable) as exc:
            return self._domain_error(request, exc)
        return api_success(
            FirstVisitVerificationStatusSerializer(_first_visit_status_payload(record)).data,
            request=request,
        )


class FirstVisitClinicalLinkView(_PatientEnrollmentStaffView):
    """Complete the policy-approved final link for a reviewed first visit."""

    permission_map = {
        "POST": [("FR-PAT", "identity-linkage", PermissionAction.FINALIZE)],
    }
    allowed_workspaces = ("administration",)
    allowed_role_codes = ("R-01",)
    audit_module_code = "FR-PAT"
    audit_resource_type = "FirstVisitVerificationRequest"

    def get_permission_department_id(self, request):
        return None

    @extend_schema(
        summary="Complete policy-authorized first-visit clinical Patient linkage",
        parameters=[IDEMPOTENCY_PARAMETER],
        responses={200: FirstVisitVerificationStatusSerializer, 401: dict, 403: dict, 404: dict, 409: dict, 503: dict},
        tags=["Patients"],
    )
    def post(self, request, verification_id: str):
        from .models import FirstVisitVerificationRequest

        grant_hospital_id = _grant_hospital_id(getattr(request, "active_grant", None))
        record = (
            FirstVisitVerificationRequest.objects.select_related("appointment__department")
            .filter(id=verification_id)
            .first()
        )
        if (
            record is None
            or grant_hospital_id is None
            or record.hospital_id != grant_hospital_id
            or record.appointment.department.hospital_id != grant_hospital_id
        ):
            return api_error(
                code="FIRST_VISIT_VERIFICATION_NOT_FOUND",
                message="First-visit verification request is not available.",
                status_code=404,
                request=request,
                retryable=False,
            )
        try:
            record = link_verified_first_visit_patient(
                request,
                verification_id=record.id,
                actor=request.user,
                hospital_id=grant_hospital_id,
                idempotency_key=validate_idempotency_key_header(
                    request.headers.get("Idempotency-Key")
                ),
            )
        except (EnrollmentConflict, EnrollmentPolicyUnavailable) as exc:
            return self._domain_error(request, exc)
        return api_success(
            FirstVisitVerificationStatusSerializer(_first_visit_status_payload(record)).data,
            request=request,
        )


class MyFirstVisitVerificationQueueView(APIView):
    """Restricted Patient view of only their own first-visit verification state."""

    permission_classes = [PortalPermission]
    allowed_workspaces = ("patient",)
    restricted_patient_operation = "first_visit.verification_status.view"
    audit_module_code = "FR-PAT"
    audit_resource_type = "FirstVisitVerificationRequest"

    @extend_schema(
        summary="List first-visit verification status for the authenticated Patient account",
        responses={200: MyFirstVisitVerificationSerializer(many=True), 401: dict, 403: dict},
        tags=["Patients"],
    )
    def get(self, request):
        grant = getattr(request, "active_grant", None)
        hospital_id = _grant_hospital_id(grant)
        if hospital_id is None:
            return api_error(
                code="FIRST_VISIT_VERIFICATION_NOT_FOUND",
                message="First-visit verification status is not available.",
                status_code=404,
                request=request,
                retryable=False,
            )
        records = list_my_first_visit_verifications(
            request=request, actor=request.user, hospital_id=hospital_id
        )
        payload = [
            {
                "id": record.id,
                "appointment_id": record.appointment_id,
                "appointment_number": record.appointment.appointment_number,
                "state": record.state,
                "account_owner_confirmed": record.portal_account_owner_confirmed_at is not None,
                "account_owner_confirmed_at": record.portal_account_owner_confirmed_at,
            }
            for record in records
        ]
        for record in records:
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="patient.first_visit.account_ownership_status.viewed",
                module_code="FR-PAT",
                resource_type="FirstVisitVerificationRequest",
                resource_id=record.id,
                outcome=AuditOutcome.ALLOWED,
                after_snapshot={"hospital_id": str(hospital_id)},
            )
        return api_success(MyFirstVisitVerificationSerializer(payload, many=True).data, request=request)


class ConfirmFirstVisitAccountOwnershipView(APIView):
    """R-14 self-confirmation of control over the authenticated Portal account."""

    permission_classes = [PortalPermission]
    allowed_workspaces = ("patient",)
    restricted_patient_operation = "first_visit.account_ownership.confirm"
    audit_module_code = "FR-PAT"
    audit_resource_type = "FirstVisitVerificationRequest"

    @extend_schema(
        summary="Confirm control of the authenticated Patient Portal account for a first visit",
        responses={200: MyFirstVisitVerificationSerializer, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Patients"],
    )
    def post(self, request, verification_id: str):
        grant = getattr(request, "active_grant", None)
        hospital_id = _grant_hospital_id(grant)
        if hospital_id is None:
            return api_error(
                code="FIRST_VISIT_VERIFICATION_NOT_FOUND",
                message="First-visit verification status is not available.",
                status_code=404,
                request=request,
                retryable=False,
            )
        try:
            record = confirm_first_visit_account_ownership(
                request=request,
                verification_id=verification_id,
                actor=request.user,
                hospital_id=hospital_id,
            )
        except (EnrollmentConflict, EnrollmentPolicyUnavailable) as exc:
            return api_error(
                code="FIRST_VISIT_VERIFICATION_CONFLICT",
                message=str(exc),
                status_code=409,
                request=request,
                retryable=False,
            )
        payload = {
            "id": record.id,
            "appointment_id": record.appointment_id,
            "appointment_number": record.appointment.appointment_number,
            "state": record.state,
            "account_owner_confirmed": True,
            "account_owner_confirmed_at": record.portal_account_owner_confirmed_at,
        }
        return api_success(MyFirstVisitVerificationSerializer(payload).data, request=request)


def _first_visit_status_payload(record):
    patient = record.candidate_patient
    patient_name = " ".join(
        part for part in (patient.first_name, patient.middle_name, patient.last_name) if part
    )
    return {
        "id": record.id,
        "appointment_id": record.appointment_id,
        "candidate_patient_id": record.candidate_patient_id,
        "candidate_patient_name": patient_name,
        "candidate_patient_uhid": patient.uhid,
        "candidate_identity_status": patient.identity_status,
        "hospital_id": record.hospital_id,
        "state": record.state,
        "requested_by_id": record.requested_by_id,
        "requested_at": record.requested_at,
        "reviewed_by_id": record.reviewed_by_id,
        "reviewed_at": record.reviewed_at,
        "decision_code": record.decision_code,
        "policy_version": record.policy_version,
        "portal_account_owner_confirmed_at": record.portal_account_owner_confirmed_at,
        "link_available": False,
        "link_blocker": "FINAL_LINK_POLICY_REQUIRED",
        "linked_by_id": record.linked_by_id,
        "linked_at": record.linked_at,
    }
