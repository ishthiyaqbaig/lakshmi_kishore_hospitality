from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.views import APIView

from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import record_permission_department
from apps.opd.models import Encounter

from .models import NursingAssessment
from .permissions import NursingPortalPermission
from .serializers import (
    NursingAssessmentCompleteSerializer,
    NursingAssessmentCreateSerializer,
    NursingAssessmentSerializer,
    NursingAssessmentUpdateSerializer,
    NursingWorklistItemSerializer,
)
from .services import (
    complete_nursing_assessment,
    create_nursing_assessment,
    get_authorized_nursing_assessment,
    list_nursing_assessments_queryset,
    list_nursing_worklist,
    update_nursing_assessment,
)


class NursingWorklistView(APIView):
    """Department-scoped outpatient Nursing worklist (`GET /api/v1/nursing/worklist/`)."""

    permission_classes = [NursingPortalPermission]
    audit_module_code = "FR-NUR"
    audit_resource_type = "NursingWorklist"
    required_permissions = [("FR-NUR", "worklist", PermissionAction.VIEW)]
    allowed_workspaces = ("nursing",)
    allowed_role_codes = ("R-04",)

    def get_permission_department_id(self, request):
        return request.query_params.get("department_id") or None

    @extend_schema(
        summary="List department outpatient Nursing worklist",
        responses={200: NursingWorklistItemSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Nursing"],
    )
    def get(self, request):
        rows = list_nursing_worklist(request)
        serializer = NursingWorklistItemSerializer(rows, many=True)
        return api_success(serializer.data, request=request)


class NursingAssessmentCollectionView(APIView):
    """List or create NursingAssessment records (`GET/POST /api/v1/nursing/assessments/`)."""

    permission_classes = [NursingPortalPermission]
    audit_module_code = "FR-NUR"
    audit_resource_type = "NursingAssessment"
    permission_map = {
        "GET": [("FR-NUR", "assessment", PermissionAction.VIEW)],
        "POST": [("FR-NUR", "assessment", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ("nursing", "doctor"),
        "POST": ("nursing",),
    }
    allowed_role_codes_map = {
        "GET": ("R-04", "R-03"),
        "POST": ("R-04",),
    }

    def get_permission_department_id(self, request):
        if request.method.upper() == "GET":
            return request.query_params.get("department_id") or None
        return record_permission_department(request, Encounter, request.data.get("encounter_id") if hasattr(request.data, "get") else None)

    @extend_schema(
        summary="List nursing assessments (department-scoped for R-04; assigned-doctor completed only for R-03)",
        responses={200: NursingAssessmentSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Nursing"],
    )
    def get(self, request):
        queryset = list_nursing_assessments_queryset(request)
        return paginate_queryset(queryset, request, NursingAssessmentSerializer)

    @extend_schema(
        summary="Create a draft outpatient nursing assessment",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=NursingAssessmentCreateSerializer,
        responses={
            200: NursingAssessmentSerializer,
            201: NursingAssessmentSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Nursing"],
    )
    def post(self, request):
        serializer = NursingAssessmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = create_nursing_assessment(
            request,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class NursingAssessmentDetailView(APIView):
    """Retrieve or update a draft NursingAssessment (`GET/PATCH /api/v1/nursing/assessments/{assessment_id}/`)."""

    def get_permission_department_id(self, request):
        return record_permission_department(request, NursingAssessment, self.kwargs.get("assessment_id"))

    permission_classes = [NursingPortalPermission]
    audit_module_code = "FR-NUR"
    audit_resource_type = "NursingAssessment"
    permission_map = {
        "GET": [("FR-NUR", "assessment", PermissionAction.VIEW)],
        "PATCH": [("FR-NUR", "assessment", PermissionAction.UPDATE)],
    }
    allowed_workspaces_map = {
        "GET": ("nursing", "doctor"),
        "PATCH": ("nursing",),
    }
    allowed_role_codes_map = {
        "GET": ("R-04", "R-03"),
        "PATCH": ("R-04",),
    }

    @extend_schema(
        summary="Retrieve nursing assessment detail",
        responses={200: NursingAssessmentSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Nursing"],
    )
    def get(self, request, assessment_id: str):
        assessment = get_authorized_nursing_assessment(request, assessment_id)
        return api_success(NursingAssessmentSerializer(assessment).data, request=request)

    @extend_schema(
        summary="Update a draft nursing assessment",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=NursingAssessmentUpdateSerializer,
        responses={200: NursingAssessmentSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Nursing"],
    )
    def patch(self, request, assessment_id: str):
        serializer = NursingAssessmentUpdateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        result = update_nursing_assessment(
            request,
            assessment_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class NursingAssessmentCompleteView(APIView):
    """Complete a draft NursingAssessment and confirm handoff (`POST /api/v1/nursing/assessments/{assessment_id}/complete/`)."""

    def get_permission_department_id(self, request):
        return record_permission_department(request, NursingAssessment, self.kwargs.get("assessment_id"))

    permission_classes = [NursingPortalPermission]
    audit_module_code = "FR-NUR"
    audit_resource_type = "NursingAssessment"
    required_permissions = [("FR-NUR", "assessment", PermissionAction.UPDATE)]
    allowed_workspaces = ("nursing",)
    allowed_role_codes = ("R-04",)

    @extend_schema(
        summary="Complete nursing assessment and confirm doctor handoff",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=NursingAssessmentCompleteSerializer,
        responses={200: NursingAssessmentSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Nursing"],
    )
    def post(self, request, assessment_id: str):
        serializer = NursingAssessmentCompleteSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        result = complete_nursing_assessment(
            request,
            assessment_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)
