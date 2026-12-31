from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from apps.common.pdf import PdfBinaryRenderer
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import record_permission_department

from .consultation_services import (
    acknowledge_opd_referral,
    cancel_admission_recommendation,
    cancel_medical_certificate,
    cancel_opd_referral,
    create_admission_recommendation,
    create_medical_certificate,
    create_opd_referral,
    get_authorized_certificate_for_pdf,
    get_authorized_encounter_for_summary_pdf,
    get_follow_up_plan,
    list_doctor_referrals,
    list_encounter_admission_recommendations,
    list_encounter_certificates,
    list_encounter_referrals,
    list_referral_targets,
    upsert_follow_up_plan,
)
from .models import Encounter
from .pdf import render_consultation_summary_pdf, render_medical_certificate_pdf
from .permissions import OpdEncounterPortalPermission
from .serializers import (
    OpdAdmissionRecommendationCreateSerializer,
    OpdAdmissionRecommendationSerializer,
    OpdCancelReasonSerializer,
    OpdEncounterDetailSerializer,
    OpdEncounterUpdateSerializer,
    OpdFollowUpPlanSerializer,
    OpdFollowUpPlanUpsertSerializer,
    OpdMedicalCertificateCreateSerializer,
    OpdMedicalCertificateSerializer,
    OpdReferralAcknowledgeSerializer,
    OpdReferralCreateSerializer,
    OpdReferralSerializer,
    OpdReferralTargetsSerializer,
)
from .services import (
    DEFAULT_OPD_READ_PERMISSIONS,
    complete_consultation,
    get_authorized_encounter_for_doctor,
    list_opd_encounters_queryset,
    start_consultation,
    update_opd_encounter,
)


class OpdWorklistView(APIView):
    """Doctor-scoped OPD consultation worklist (`GET /api/v1/opd/worklist/`)."""

    permission_classes = [OpdEncounterPortalPermission]
    required_permissions = [("FR-OPD", "encounter", PermissionAction.VIEW)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "Encounter"

    @extend_schema(
        summary="List OPD consultation worklist for active assigned doctor",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="visit_type", required=False, type=str),
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="date", required=False, type=str),
            OpenApiParameter(name="search", required=False, type=str),
            OpenApiParameter(name="ordering", required=False, type=str),
            OpenApiParameter(name="include_completed", required=False, type=bool),
        ],
        responses={200: OpdEncounterDetailSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["OPD"],
    )
    def get(self, request):
        queryset = list_opd_encounters_queryset(request, worklist_mode=True)
        return paginate_queryset(queryset, request, OpdEncounterDetailSerializer)


class OpdEncounterListView(APIView):
    """Doctor-scoped Encounter list (`GET /api/v1/opd/encounters/`)."""

    permission_classes = [OpdEncounterPortalPermission]
    required_permissions = [("FR-OPD", "encounter", PermissionAction.VIEW)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "Encounter"

    @extend_schema(
        summary="List OPD encounters for active assigned doctor",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="visit_type", required=False, type=str),
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="date", required=False, type=str),
            OpenApiParameter(name="search", required=False, type=str),
            OpenApiParameter(name="ordering", required=False, type=str),
        ],
        responses={200: OpdEncounterDetailSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["OPD"],
    )
    def get(self, request):
        queryset = list_opd_encounters_queryset(request, worklist_mode=False)
        return paginate_queryset(queryset, request, OpdEncounterDetailSerializer)


class OpdEncounterDetailView(APIView):
    """Assigned-doctor Encounter detail and operational notes update (`GET`/`PATCH`)."""

    def get_permission_department_id(self, request):
        return record_permission_department(request, Encounter, self.kwargs.get("encounter_id"))

    permission_classes = [OpdEncounterPortalPermission]
    permission_map = {
        "GET": [("FR-OPD", "encounter", PermissionAction.VIEW)],
        "PATCH": [("FR-OPD", "encounter", PermissionAction.UPDATE)],
    }
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "Encounter"

    @extend_schema(
        summary="Retrieve assigned-doctor OPD encounter detail",
        responses={
            200: OpdEncounterDetailSerializer,
            401: dict,
            403: dict,
            404: dict,
        },
        tags=["OPD"],
    )
    def get(self, request, encounter_id: str):
        encounter, _ = get_authorized_encounter_for_doctor(
            encounter_id,
            request=request,
            required_permissions=DEFAULT_OPD_READ_PERMISSIONS,
        )
        return api_success(
            OpdEncounterDetailSerializer(encounter).data,
            request=request,
            status=200,
        )

    @extend_schema(
        summary="Update non-completed OPD encounter operational notes (reason, follow_up)",
        request=OpdEncounterUpdateSerializer,
        responses={
            200: OpdEncounterDetailSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["OPD"],
    )
    def patch(self, request, encounter_id: str):
        serializer = OpdEncounterUpdateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        encounter = update_opd_encounter(
            request,
            encounter_id,
            serializer.validated_data,
        )
        return api_success(
            OpdEncounterDetailSerializer(encounter).data,
            request=request,
            status=200,
        )


class OpdEncounterStartView(APIView):
    """Assigned-doctor atomic OPD consultation start (`POST /encounters/{id}/start/`)."""

    def get_permission_department_id(self, request):
        return record_permission_department(request, Encounter, self.kwargs.get("encounter_id"))

    permission_classes = [OpdEncounterPortalPermission]
    required_permissions = [("FR-OPD", "encounter", PermissionAction.UPDATE)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "Encounter"

    @extend_schema(
        summary="Start assigned-doctor OPD consultation",
        request=None,
        responses={
            200: OpdEncounterDetailSerializer,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["OPD"],
    )
    def post(self, request, encounter_id: str):
        encounter = start_consultation(encounter_id=encounter_id, request=request)
        return api_success(
            OpdEncounterDetailSerializer(encounter).data,
            request=request,
            status=200,
        )


class OpdEncounterCompleteView(APIView):
    """Assigned-doctor canonical OPD consultation completion + INT-02 billing event."""

    def get_permission_department_id(self, request):
        return record_permission_department(request, Encounter, self.kwargs.get("encounter_id"))

    permission_classes = [OpdEncounterPortalPermission]
    required_permissions = [("FR-OPD", "encounter", PermissionAction.UPDATE)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "Encounter"

    @extend_schema(
        summary="Complete assigned-doctor OPD consultation and emit INT-02 charge outbox",
        request=None,
        responses={
            200: OpdEncounterDetailSerializer,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["OPD"],
    )
    def post(self, request, encounter_id: str):
        encounter = complete_consultation(encounter_id=encounter_id, request=request)
        return api_success(
            OpdEncounterDetailSerializer(encounter).data,
            request=request,
            status=200,
        )


class OpdEncounterSummaryPdfView(APIView):
    """Download/preview official ReportLab OPD Consultation Summary PDF."""

    def get_permission_department_id(self, request):
        return record_permission_department(request, Encounter, self.kwargs.get("encounter_id"))

    permission_classes = [OpdEncounterPortalPermission]
    renderer_classes = [PdfBinaryRenderer, JSONRenderer]
    required_permissions = [("FR-OPD", "encounter", PermissionAction.VIEW)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "Encounter"

    @extend_schema(
        summary="Download OPD consultation summary PDF (FR-OPD)",
        parameters=[OpenApiParameter(name="download", required=False, type=bool)],
        responses={(200, "application/pdf"): OpenApiTypes.BINARY, 401: dict, 403: dict, 404: dict},
        tags=["OPD"],
    )
    def get(self, request, encounter_id: str):
        encounter = get_authorized_encounter_for_summary_pdf(request, encounter_id)
        pdf_bytes = render_consultation_summary_pdf(encounter)
        download = (request.query_params.get("download") or "").strip().lower() in ("1", "true", "yes")
        disp = "attachment" if download else "inline"
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'{disp}; filename="{encounter.encounter_number}-summary.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response


class OpdReferralTargetsView(APIView):
    """List clinical departments and specialist doctors available for internal referral."""

    permission_classes = [OpdEncounterPortalPermission]
    required_permissions = [("FR-OPD", "encounter", PermissionAction.VIEW)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "OpdReferral"

    @extend_schema(
        summary="List active clinical departments and specialists for OPD referral",
        responses={200: OpdReferralTargetsSerializer, 401: dict, 403: dict},
        tags=["OPD"],
    )
    def get(self, request):
        return api_success(list_referral_targets(request), request=request)


class OpdDoctorReferralListView(APIView):
    """List outgoing or incoming specialist referrals for current doctor."""

    permission_classes = [OpdEncounterPortalPermission]
    required_permissions = [("FR-OPD", "encounter", PermissionAction.VIEW)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "OpdReferral"

    @extend_schema(
        summary="List outgoing/incoming specialist referrals for active doctor",
        parameters=[OpenApiParameter(name="direction", required=False, type=str)],
        responses={200: OpdReferralSerializer(many=True), 401: dict, 403: dict},
        tags=["OPD"],
    )
    def get(self, request):
        direction = (request.query_params.get("direction") or "all").strip().lower()
        qs = list_doctor_referrals(request, direction=direction)
        return paginate_queryset(qs, request, OpdReferralSerializer)


class OpdEncounterReferralCollectionView(APIView):
    """List or create specialist referrals on an assigned OPD Encounter."""

    permission_classes = [OpdEncounterPortalPermission]
    permission_map = {
        "GET": [("FR-OPD", "encounter", PermissionAction.VIEW)],
        "POST": [("FR-OPD", "encounter", PermissionAction.UPDATE)],
    }
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "OpdReferral"

    @extend_schema(
        summary="List specialist referrals for an encounter",
        responses={200: OpdReferralSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["OPD"],
    )
    def get(self, request, encounter_id: str):
        return api_success(
            OpdReferralSerializer(list_encounter_referrals(request, encounter_id), many=True).data,
            request=request,
        )

    @extend_schema(
        summary="Create specialist referral during active OPD consultation",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=OpdReferralCreateSerializer,
        responses={200: OpdReferralSerializer, 201: OpdReferralSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["OPD"],
    )
    def post(self, request, encounter_id: str):
        serializer = OpdReferralCreateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        res = create_opd_referral(
            request,
            encounter_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(res.payload, request=request, status=res.status_code)


class OpdReferralCancelView(APIView):
    """Cancel an active OPD specialist referral with mandatory reason."""

    permission_classes = [OpdEncounterPortalPermission]
    required_permissions = [("FR-OPD", "encounter", PermissionAction.UPDATE)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "OpdReferral"

    @extend_schema(
        summary="Cancel active OPD specialist referral",
        request=OpdCancelReasonSerializer,
        responses={200: OpdReferralSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["OPD"],
    )
    def post(self, request, referral_id: str):
        serializer = OpdCancelReasonSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        ref = cancel_opd_referral(request, referral_id, serializer.validated_data)
        return api_success(OpdReferralSerializer(ref).data, request=request)


class OpdReferralAcknowledgeView(APIView):
    """Target specialist or target department R-03 acknowledgement for incoming referrals."""

    permission_classes = [OpdEncounterPortalPermission]
    required_permissions = [("FR-OPD", "encounter", PermissionAction.UPDATE)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "OpdReferral"

    @extend_schema(
        summary="Accept or complete an incoming internal specialist referral",
        request=OpdReferralAcknowledgeSerializer,
        responses={200: OpdReferralSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["OPD"],
    )
    def post(self, request, referral_id: str):
        serializer = OpdReferralAcknowledgeSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        ref = acknowledge_opd_referral(request, referral_id, serializer.validated_data)
        return api_success(OpdReferralSerializer(ref).data, request=request)


class OpdAdmissionRecommendationCollectionView(APIView):
    """List or create inpatient admission recommendation on an assigned OPD Encounter."""

    def get_permission_department_id(self, request):
        return record_permission_department(request, Encounter, self.kwargs.get("encounter_id"))

    permission_classes = [OpdEncounterPortalPermission]
    permission_map = {
        "GET": [("FR-OPD", "encounter", PermissionAction.VIEW)],
        "POST": [("FR-OPD", "encounter", PermissionAction.UPDATE)],
    }
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "OpdAdmissionRecommendation"

    @extend_schema(
        summary="List admission recommendations for an encounter",
        responses={200: OpdAdmissionRecommendationSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["OPD"],
    )
    def get(self, request, encounter_id: str):
        return api_success(
            OpdAdmissionRecommendationSerializer(
                list_encounter_admission_recommendations(request, encounter_id), many=True
            ).data,
            request=request,
        )

    @extend_schema(
        summary="Recommend inpatient admission and emit IPD handoff outbox event",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=OpdAdmissionRecommendationCreateSerializer,
        responses={200: OpdAdmissionRecommendationSerializer, 201: OpdAdmissionRecommendationSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["OPD"],
    )
    def post(self, request, encounter_id: str):
        serializer = OpdAdmissionRecommendationCreateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        res = create_admission_recommendation(
            request,
            encounter_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(res.payload, request=request, status=res.status_code)


class OpdAdmissionRecommendationCancelView(APIView):
    """Cancel recommended inpatient admission with mandatory reason."""

    permission_classes = [OpdEncounterPortalPermission]
    required_permissions = [("FR-OPD", "encounter", PermissionAction.UPDATE)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "OpdAdmissionRecommendation"

    @extend_schema(
        summary="Cancel OPD admission recommendation",
        request=OpdCancelReasonSerializer,
        responses={200: OpdAdmissionRecommendationSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["OPD"],
    )
    def post(self, request, recommendation_id: str):
        serializer = OpdCancelReasonSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        adm = cancel_admission_recommendation(
            request, recommendation_id, serializer.validated_data
        )
        return api_success(OpdAdmissionRecommendationSerializer(adm).data, request=request)


class OpdCertificateCollectionView(APIView):
    """List or issue OPD medical certificates for an assigned Encounter."""

    permission_classes = [OpdEncounterPortalPermission]
    permission_map = {
        "GET": [("FR-OPD", "encounter", PermissionAction.VIEW)],
        "POST": [("FR-OPD", "encounter", PermissionAction.UPDATE)],
    }
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "OpdMedicalCertificate"

    @extend_schema(
        summary="List OPD medical certificates for an encounter",
        responses={200: OpdMedicalCertificateSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["OPD"],
    )
    def get(self, request, encounter_id: str):
        return api_success(
            OpdMedicalCertificateSerializer(
                list_encounter_certificates(request, encounter_id), many=True
            ).data,
            request=request,
        )

    @extend_schema(
        summary="Issue printable OPD medical certificate",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=OpdMedicalCertificateCreateSerializer,
        responses={200: OpdMedicalCertificateSerializer, 201: OpdMedicalCertificateSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["OPD"],
    )
    def post(self, request, encounter_id: str):
        serializer = OpdMedicalCertificateCreateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        res = create_medical_certificate(
            request,
            encounter_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(res.payload, request=request, status=res.status_code)


class OpdCertificateCancelView(APIView):
    """Cancel an issued OPD medical certificate with mandatory reason."""

    permission_classes = [OpdEncounterPortalPermission]
    required_permissions = [("FR-OPD", "encounter", PermissionAction.UPDATE)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "OpdMedicalCertificate"

    @extend_schema(
        summary="Cancel OPD medical certificate",
        request=OpdCancelReasonSerializer,
        responses={200: OpdMedicalCertificateSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["OPD"],
    )
    def post(self, request, certificate_id: str):
        serializer = OpdCancelReasonSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        cert = cancel_medical_certificate(
            request, certificate_id, serializer.validated_data
        )
        return api_success(OpdMedicalCertificateSerializer(cert).data, request=request)


class OpdCertificatePdfView(APIView):
    """Download/preview ReportLab Medical Certificate PDF."""

    permission_classes = [OpdEncounterPortalPermission]
    renderer_classes = [PdfBinaryRenderer, JSONRenderer]
    required_permissions = [("FR-OPD", "encounter", PermissionAction.VIEW)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "OpdMedicalCertificate"

    @extend_schema(
        summary="Download OPD medical certificate PDF (FR-OPD)",
        parameters=[OpenApiParameter(name="download", required=False, type=bool)],
        responses={(200, "application/pdf"): OpenApiTypes.BINARY, 401: dict, 403: dict, 404: dict},
        tags=["OPD"],
    )
    def get(self, request, certificate_id: str):
        cert = get_authorized_certificate_for_pdf(request, certificate_id)
        pdf_bytes = render_medical_certificate_pdf(cert)
        download = (request.query_params.get("download") or "").strip().lower() in ("1", "true", "yes")
        disp = "attachment" if download else "inline"
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'{disp}; filename="{cert.certificate_number}.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response


class OpdFollowUpPlanView(APIView):
    """Retrieve or save structured OPD follow-up plan on an assigned Encounter."""

    permission_classes = [OpdEncounterPortalPermission]
    permission_map = {
        "GET": [("FR-OPD", "encounter", PermissionAction.VIEW)],
        "PUT": [("FR-OPD", "encounter", PermissionAction.UPDATE)],
    }
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    audit_module_code = "FR-OPD"
    audit_resource_type = "OpdFollowUpPlan"

    @extend_schema(
        summary="Get structured OPD follow-up plan",
        responses={200: OpdFollowUpPlanSerializer, 401: dict, 403: dict, 404: dict},
        tags=["OPD"],
    )
    def get(self, request, encounter_id: str):
        return api_success(get_follow_up_plan(request, encounter_id), request=request)

    @extend_schema(
        summary="Create or update structured OPD follow-up plan",
        request=OpdFollowUpPlanUpsertSerializer,
        responses={200: OpdFollowUpPlanSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["OPD"],
    )
    def put(self, request, encounter_id: str):
        serializer = OpdFollowUpPlanUpsertSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        plan = upsert_follow_up_plan(request, encounter_id, serializer.validated_data)
        return api_success(OpdFollowUpPlanSerializer(plan).data, request=request)
