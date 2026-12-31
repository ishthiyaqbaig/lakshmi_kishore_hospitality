from uuid import UUID

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import PermissionDenied
from rest_framework.views import APIView

from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.pagination import NextCarePageNumberPagination
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .dependencies import validate_idempotency_key_header
from .models import Patient, PatientPortalDelegation, PortalDelegationStatus
from .portal_serializers import (
    PatientPortalDelegationSerializer,
    PatientPortalDelegationVerifySerializer,
    PatientPortalResultStatusSerializer,
)
from .portal_services import staff_reactivate_portal_access, verify_portal_delegation
from .serializers import (
    ConsentInputSerializer,
    ConsentOutputSerializer,
    ConsentWithdrawSerializer,
    DuplicateCandidateSerializer,
    EmergencyContactInputSerializer,
    EmergencyContactOutputSerializer,
    EmergencyContactPatchSerializer,
    GuardianInputSerializer,
    GuardianOutputSerializer,
    GuardianPatchSerializer,
    IdentifierInputSerializer,
    IdentifierOutputSerializer,
    IdentifierPatchSerializer,
    PatientDetailSerializer,
    PatientPatchRequestSerializer,
    PatientRegistrationRequestSerializer,
    PatientSummarySerializer,
)
from .services import (
    enforce_doctor_department_patient_scope,
    get_patient_detail_or_404,
    list_patients_queryset,
    register_patient,
    search_duplicate_candidates,
    update_patient,
)
from .subresources import (
    capture_patient_consent,
    create_patient_emergency_contact,
    create_patient_guardian,
    create_patient_identifier,
    list_patient_consents,
    list_patient_emergency_contacts,
    list_patient_guardians,
    list_patient_identifiers,
    update_patient_emergency_contact,
    update_patient_guardian,
    update_patient_identifier,
    withdraw_patient_consent,
)


class PatientCollectionView(APIView):
    """Patient search and registration endpoints (`FR-PAT` / `P01-B-CP01`, `P01-B-CP02`)."""

    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-PAT", "patient", PermissionAction.VIEW)],
        "POST": [("FR-PAT", "patient", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ("reception", "doctor", "emergency"),
        "POST": ("reception",),
    }
    allowed_role_codes_map = {
        "GET": ("R-05", "R-03"),
        "POST": ("R-05",),
    }
    audit_module_code = "FR-PAT"
    audit_resource_type = "Patient"

    def get_permission_department_id(self, request):
        requested = request.query_params.get("department_id")
        if requested:
            return requested
        session = getattr(request, "auth", None)
        grant = getattr(session, "active_grant", None)
        if request.method == "GET" and grant and grant.user_role.role.code == "R-03":
            return grant.user_role.department_id
        return None

    @extend_schema(
        summary="Search patient directory",
        parameters=[
            OpenApiParameter(name="search", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(
                name="identity_status", location=OpenApiParameter.QUERY, required=False, type=str
            ),
            OpenApiParameter(name="ordering", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="page", location=OpenApiParameter.QUERY, required=False, type=int),
            OpenApiParameter(name="page_size", location=OpenApiParameter.QUERY, required=False, type=int),
        ],
        responses={200: PatientSummarySerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Patients"],
    )
    def get(self, request):
        queryset = list_patients_queryset(request)
        return paginate_queryset(queryset, request, PatientSummarySerializer)

    @extend_schema(
        summary="Register patient with permanent UHID",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
                description="Mandatory client-generated idempotency key (1..120 printable ASCII).",
            )
        ],
        request=PatientRegistrationRequestSerializer,
        responses={
            200: PatientDetailSerializer,
            201: PatientDetailSerializer,
            400: dict,
            401: dict,
            403: dict,
            409: dict,
        },
        tags=["Patients"],
    )
    def post(self, request):
        idempotency_key = validate_idempotency_key_header(
            request.headers.get("Idempotency-Key")
        )

        serializer = PatientRegistrationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = register_patient(
            request,
            serializer.validated_data,
            idempotency_key=idempotency_key,
        )

        return api_success(
            result.payload,
            request=request,
            status=result.status_code,
        )


class PatientDetailView(APIView):
    """Patient detail & permitted update endpoints (`FR-PAT` / `P01-B-CP02`)."""

    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-PAT", "patient", PermissionAction.VIEW)],
        "PATCH": [("FR-PAT", "patient", PermissionAction.UPDATE)],
    }
    allowed_workspaces_map = {
        "GET": ("reception", "doctor", "emergency"),
        "PATCH": ("reception",),
    }
    allowed_role_codes_map = {
        "GET": ("R-05", "R-03"),
        "PATCH": ("R-05",),
    }
    audit_module_code = "FR-PAT"
    audit_resource_type = "Patient"

    def get_permission_department_id(self, request):
        if request.method != "GET":
            return None
        requested = request.query_params.get("department_id")
        if requested:
            return requested
        grant = getattr(getattr(request, "auth", None), "active_grant", None)
        if grant and grant.user_role.role.code == "R-03":
            return grant.user_role.department_id
        return None

    @extend_schema(
        summary="Retrieve patient detail",
        responses={200: PatientDetailSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Patients"],
    )
    def get(self, request, patient_id: str):
        patient = get_patient_detail_or_404(patient_id, request)
        enforce_doctor_department_patient_scope(request, patient)
        return api_success(PatientDetailSerializer(patient).data, request=request)

    @extend_schema(
        summary="Update permitted patient demographics and contacts",
        request=PatientPatchRequestSerializer,
        responses={200: PatientDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Patients"],
    )
    def patch(self, request, patient_id: str):
        serializer = PatientPatchRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = update_patient(
            request,
            patient_id_raw=patient_id,
            validated_data=serializer.validated_data,
        )
        return api_success(updated, request=request)


class PatientDuplicateCandidatesView(APIView):
    """Standalone advisory duplicate lookup (`GET /api/v1/patients/duplicate-candidates/`)."""

    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-PAT", "patient", PermissionAction.VIEW)],
    }
    allowed_workspaces_map = {
        "GET": ("reception",),
    }
    allowed_role_codes_map = {
        "GET": ("R-05",),
    }
    audit_module_code = "FR-PAT"
    audit_resource_type = "Patient"

    @extend_schema(
        summary="Check advisory duplicate patient candidates",
        parameters=[
            OpenApiParameter(name="name", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="phone", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(
                name="date_of_birth", location=OpenApiParameter.QUERY, required=False, type=str
            ),
            OpenApiParameter(name="page", location=OpenApiParameter.QUERY, required=False, type=int),
            OpenApiParameter(name="page_size", location=OpenApiParameter.QUERY, required=False, type=int),
        ],
        responses={200: DuplicateCandidateSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Patients"],
    )
    def get(self, request):
        candidates = search_duplicate_candidates(request)
        paginator = NextCarePageNumberPagination()
        page = paginator.paginate_queryset(candidates, request)
        serializer = DuplicateCandidateSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class SubresourcePortalPermission(PortalPermission):
    """Enforce mandatory department_id query param for R-03 Doctors on sub-resource reads."""

    def has_permission(self, request, view) -> bool:
        super().has_permission(request, view)
        if request.method.upper() == "GET":
            auth_session = getattr(request, "auth", None)
            active_grant = getattr(auth_session, "active_grant", None) if auth_session else None
            if active_grant and active_grant.user_role.role.code == "R-03":
                raw_dept = (request.query_params.get("department_id") or "").strip()
                if not raw_dept:
                    record_audit_event(
                        request=request,
                        actor_user=getattr(request, "user", None),
                        actor_role_code="R-03",
                        action="auth.permission_denied",
                        module_code="FR-PAT",
                        resource_type=getattr(view, "audit_resource_type", "Patient"),
                        outcome=AuditOutcome.DENIED,
                        reason="missing_department_id_for_r03",
                    )
                    raise PermissionDenied(
                        "department_id query parameter is required for Doctor sub-resource access."
                    )
        return True


class _PatientSubresourceBaseView(APIView):
    """Shared RBAC policy for FR-PAT patient sub-resource endpoints (approved R-05/R-03 IAM scope)."""

    permission_classes = [SubresourcePortalPermission]
    permission_map = {
        "GET": [("FR-PAT", "patient", PermissionAction.VIEW)],
        "POST": [("FR-PAT", "patient", PermissionAction.UPDATE)],
        "PATCH": [("FR-PAT", "patient", PermissionAction.UPDATE)],
    }
    allowed_workspaces_map = {
        "GET": ("reception", "doctor", "emergency"),
        "POST": ("reception",),
        "PATCH": ("reception",),
    }
    allowed_role_codes_map = {
        "GET": ("R-05", "R-03"),
        "POST": ("R-05",),
        "PATCH": ("R-05",),
    }
    audit_module_code = "FR-PAT"

    def get_permission_department_id(self, request):
        if request.method.upper() == "GET":
            return request.query_params.get("department_id") or None
        return None


_IDEMPOTENCY_HEADER_PARAM = OpenApiParameter(
    name="Idempotency-Key",
    location=OpenApiParameter.HEADER,
    required=True,
    type=str,
    description="Mandatory client-generated idempotency key (1..120 printable ASCII).",
)


class PatientGuardianCollectionView(_PatientSubresourceBaseView):
    audit_resource_type = "PatientGuardian"

    @extend_schema(
        summary="List patient guardians",
        parameters=[
            OpenApiParameter(
                name="include_inactive",
                location=OpenApiParameter.QUERY,
                required=False,
                type=bool,
            )
        ],
        responses={200: GuardianOutputSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["Patients"],
    )
    def get(self, request, patient_id: str):
        return api_success(list_patient_guardians(request, patient_id), request=request)

    @extend_schema(
        summary="Add guardian to patient",
        parameters=[_IDEMPOTENCY_HEADER_PARAM],
        request=GuardianInputSerializer,
        responses={200: GuardianOutputSerializer, 201: GuardianOutputSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Patients"],
    )
    def post(self, request, patient_id: str):
        idempotency_key = validate_idempotency_key_header(
            request.headers.get("Idempotency-Key")
        )
        serializer = GuardianInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = create_patient_guardian(
            request,
            patient_id_raw=patient_id,
            validated_data=serializer.validated_data,
            idempotency_key=idempotency_key,
        )
        return api_success(result.payload, request=request, status=result.status_code)


class PatientGuardianDetailView(_PatientSubresourceBaseView):
    audit_resource_type = "PatientGuardian"

    @extend_schema(
        summary="Update or deactivate patient guardian",
        request=GuardianPatchSerializer,
        responses={200: GuardianOutputSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Patients"],
    )
    def patch(self, request, patient_id: str, guardian_id: str):
        serializer = GuardianPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = update_patient_guardian(
            request,
            patient_id_raw=patient_id,
            guardian_id_raw=guardian_id,
            validated_data=serializer.validated_data,
        )
        return api_success(updated, request=request)


class PatientEmergencyContactCollectionView(_PatientSubresourceBaseView):
    audit_resource_type = "PatientEmergencyContact"

    @extend_schema(
        summary="List prioritized emergency contacts",
        parameters=[
            OpenApiParameter(
                name="include_inactive",
                location=OpenApiParameter.QUERY,
                required=False,
                type=bool,
            )
        ],
        responses={200: EmergencyContactOutputSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["Patients"],
    )
    def get(self, request, patient_id: str):
        return api_success(list_patient_emergency_contacts(request, patient_id), request=request)

    @extend_schema(
        summary="Add prioritized emergency contact",
        parameters=[_IDEMPOTENCY_HEADER_PARAM],
        request=EmergencyContactInputSerializer,
        responses={200: EmergencyContactOutputSerializer, 201: EmergencyContactOutputSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Patients"],
    )
    def post(self, request, patient_id: str):
        idempotency_key = validate_idempotency_key_header(
            request.headers.get("Idempotency-Key")
        )
        serializer = EmergencyContactInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = create_patient_emergency_contact(
            request,
            patient_id_raw=patient_id,
            validated_data=serializer.validated_data,
            idempotency_key=idempotency_key,
        )
        return api_success(result.payload, request=request, status=result.status_code)


class PatientEmergencyContactDetailView(_PatientSubresourceBaseView):
    audit_resource_type = "PatientEmergencyContact"

    @extend_schema(
        summary="Update or deactivate emergency contact",
        request=EmergencyContactPatchSerializer,
        responses={200: EmergencyContactOutputSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Patients"],
    )
    def patch(self, request, patient_id: str, contact_id: str):
        serializer = EmergencyContactPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = update_patient_emergency_contact(
            request,
            patient_id_raw=patient_id,
            contact_id_raw=contact_id,
            validated_data=serializer.validated_data,
        )
        return api_success(updated, request=request)


class PatientIdentifierCollectionView(_PatientSubresourceBaseView):
    audit_resource_type = "PatientIdentifier"

    @extend_schema(
        summary="List patient external identifiers",
        parameters=[
            OpenApiParameter(
                name="include_inactive",
                location=OpenApiParameter.QUERY,
                required=False,
                type=bool,
            )
        ],
        responses={200: IdentifierOutputSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["Patients"],
    )
    def get(self, request, patient_id: str):
        return api_success(list_patient_identifiers(request, patient_id), request=request)

    @extend_schema(
        summary="Add external identifier to patient",
        parameters=[_IDEMPOTENCY_HEADER_PARAM],
        request=IdentifierInputSerializer,
        responses={200: IdentifierOutputSerializer, 201: IdentifierOutputSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Patients"],
    )
    def post(self, request, patient_id: str):
        idempotency_key = validate_idempotency_key_header(
            request.headers.get("Idempotency-Key")
        )
        serializer = IdentifierInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = create_patient_identifier(
            request,
            patient_id_raw=patient_id,
            validated_data=serializer.validated_data,
            idempotency_key=idempotency_key,
        )
        return api_success(result.payload, request=request, status=result.status_code)


class PatientIdentifierDetailView(_PatientSubresourceBaseView):
    audit_resource_type = "PatientIdentifier"

    @extend_schema(
        summary="Verify, update, or deactivate patient identifier",
        request=IdentifierPatchSerializer,
        responses={200: IdentifierOutputSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Patients"],
    )
    def patch(self, request, patient_id: str, identifier_id: str):
        serializer = IdentifierPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = update_patient_identifier(
            request,
            patient_id_raw=patient_id,
            identifier_id_raw=identifier_id,
            validated_data=serializer.validated_data,
        )
        return api_success(updated, request=request)


class PatientConsentCollectionView(_PatientSubresourceBaseView):
    audit_resource_type = "PatientConsent"

    @extend_schema(
        summary="List patient consent ledger",
        responses={200: ConsentOutputSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["Patients"],
    )
    def get(self, request, patient_id: str):
        return api_success(list_patient_consents(request, patient_id), request=request)

    @extend_schema(
        summary="Capture explicit patient consent",
        parameters=[_IDEMPOTENCY_HEADER_PARAM],
        request=ConsentInputSerializer,
        responses={200: ConsentOutputSerializer, 201: ConsentOutputSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Patients"],
    )
    def post(self, request, patient_id: str):
        idempotency_key = validate_idempotency_key_header(
            request.headers.get("Idempotency-Key")
        )
        serializer = ConsentInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = capture_patient_consent(
            request,
            patient_id_raw=patient_id,
            validated_data=serializer.validated_data,
            idempotency_key=idempotency_key,
        )
        return api_success(result.payload, request=request, status=result.status_code)


class PatientConsentWithdrawView(_PatientSubresourceBaseView):
    audit_resource_type = "PatientConsent"

    @extend_schema(
        summary="Withdraw granted patient consent",
        parameters=[_IDEMPOTENCY_HEADER_PARAM],
        request=ConsentWithdrawSerializer,
        responses={200: ConsentOutputSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Patients"],
    )
    def post(self, request, patient_id: str, consent_id: str):
        idempotency_key = validate_idempotency_key_header(
            request.headers.get("Idempotency-Key")
        )
        serializer = ConsentWithdrawSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = withdraw_patient_consent(
            request,
            patient_id_raw=patient_id,
            consent_id_raw=consent_id,
            validated_data=serializer.validated_data,
            idempotency_key=idempotency_key,
        )
        return api_success(result.payload, request=request, status=result.status_code)


class PatientDelegationStaffVerifyView(APIView):
    """Authorized staff verification of guardian relationship & consent for portal delegation (FR-POR)."""

    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-POR", "delegation", PermissionAction.APPROVE)],
        "POST": [("FR-POR", "delegation", PermissionAction.APPROVE)],
    }
    allowed_workspaces = ("reception", "administration")
    allowed_role_codes = ("R-01", "R-05")
    audit_module_code = "FR-POR"
    audit_resource_type = "PatientPortalDelegation"

    @extend_schema(
        summary="Verify or reject a patient portal delegation request as authorized staff (FR-POR)",
        parameters=[_IDEMPOTENCY_HEADER_PARAM],
        request=PatientPortalDelegationVerifySerializer,
        responses={200: PatientPortalDelegationSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Patients"],
    )
    def post(self, request, delegation_id: str):
        ser = PatientPortalDelegationVerifySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        delegation, _ = verify_portal_delegation(
            request, delegation_id, validated_data=ser.validated_data
        )
        return api_success(PatientPortalDelegationSerializer(delegation).data, request=request)

    @extend_schema(
        summary="List pending patient portal delegation requests for one authorized patient (FR-POR)",
        parameters=[OpenApiParameter(name="patient_id", required=True, type=str)],
        responses={200: PatientPortalDelegationSerializer(many=True), 400: dict, 403: dict},
        tags=["Patients"],
    )
    def get(self, request):
        patient_id = request.query_params.get("patient_id", "").strip()
        if not patient_id:
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"patient_id": "This query parameter is required."})
        try:
            patient_uuid = UUID(patient_id)
        except ValueError as exc:
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"patient_id": "Must be a valid UUID."}) from exc
        from .services import _resolve_active_hospital

        try:
            patient = Patient.objects.get(
                id=patient_uuid, hospital=_resolve_active_hospital(request)
            )
        except (Patient.DoesNotExist, ValueError):
            return api_success([], request=request)
        delegations = PatientPortalDelegation.objects.select_related(
            "patient", "guardian_user", "guardian_record", "consent_record"
        ).filter(
            hospital=patient.hospital,
            patient=patient,
            status=PortalDelegationStatus.PENDING_CONSENT,
        ).order_by("created_at", "id")
        from apps.common.audit import record_audit_event

        record_audit_event(
            request=request,
            action="fr_por.delegation.pending_list_viewed",
            module_code="FR-POR",
            resource_type="PatientPortalDelegation",
            resource_id=patient.id,
            after_snapshot={"pending_count": delegations.count()},
        )
        return paginate_queryset(delegations, request, PatientPortalDelegationSerializer)


class PatientPortalStaffReactivateView(APIView):
    """Authorized staff reactivation of expired 15-day patient portal result access (FR-POR)."""

    permission_classes = [PortalPermission]
    required_permissions = [("FR-POR", "portal_access", PermissionAction.APPROVE)]
    allowed_workspaces = ("reception", "administration")
    allowed_role_codes = ("R-01", "R-05")
    audit_module_code = "FR-POR"
    audit_resource_type = "PatientPortalActivity"

    @extend_schema(
        summary="Reactivate patient portal released-result access window after 15-day inactivity (FR-POR)",
        request=None,
        responses={200: PatientPortalResultStatusSerializer, 403: dict, 404: dict},
        tags=["Patients"],
    )
    def post(self, request, patient_id: str):
        return api_success(
            staff_reactivate_portal_access(request, patient_id), request=request
        )
