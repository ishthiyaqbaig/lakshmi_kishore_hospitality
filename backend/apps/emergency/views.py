from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.views import APIView

from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction

from .models import (
    EmergencyBillingException,
    EmergencyClinicalAssessment,
    EmergencyStatOrder,
)
from .permissions import EmergencyPortalPermission
from .serializers import (
    EmergencyBillingExceptionCreateSerializer,
    EmergencyBillingExceptionSerializer,
    EmergencyClinicalAssessmentCreateSerializer,
    EmergencyClinicalAssessmentSerializer,
    EmergencyDispositionSerializer,
    EmergencyObservationBedAssignSerializer,
    EmergencyReconcileRequestSerializer,
    EmergencyReconciliationDecisionSerializer,
    EmergencyReconciliationRecordSerializer,
    EmergencyStatOrderCancelSerializer,
    EmergencyStatOrderCreateSerializer,
    EmergencyStatOrderSerializer,
    EmergencyTriageCreateSerializer,
    EmergencyTriageSerializer,
    EmergencyVisitDetailSerializer,
    EmergencyVisitRegisterSerializer,
    EmergencyVisitSerializer,
)
from .services import (
    assign_er_observation_bed,
    cancel_er_stat_order,
    create_er_billing_exception,
    decide_er_reconciliation,
    execute_er_disposition,
    get_er_visit_detail,
    initiate_er_reconciliation,
    list_er_visits_queryset,
    place_er_stat_order,
    record_er_clinical_assessment,
    record_er_triage,
    register_er_visit,
    resolve_er_actor_context,
)

ER_READ_WORKSPACES = (
    "emergency",
    "doctor",
    "nursing",
    "ipd",
    "reception",
    "administration",
    "management",
    "billing",
)


class EmergencyVisitCollectionView(APIView):
    """List ER worklist or register a new Emergency & Casualty visit (`FR-ER`)."""

    def get_permission_department_id(self, request):
        from apps.iam.permissions import assigned_list_department

        if request.method in ("GET", "HEAD"):
            return request.query_params.get("department_id") or assigned_list_department(request)
        return None

    permission_classes = [EmergencyPortalPermission]
    permission_map = {
        "GET": [("FR-ER", "visit", PermissionAction.VIEW)],
        "POST": [("FR-ER", "visit", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ER_READ_WORKSPACES,
        "POST": ("emergency", "reception", "doctor", "nursing", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-05", "R-10", "R-15"),
        "POST": ("R-01", "R-03", "R-04", "R-05"),
    }

    @extend_schema(
        summary="List Emergency & Casualty visits / worklist with search & triage filters",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="triage_category", required=False, type=str),
            OpenApiParameter(name="reconciliation_status", required=False, type=str),
            OpenApiParameter(name="is_temporary_identity", required=False, type=bool),
            OpenApiParameter(name="is_mlc", required=False, type=bool),
            OpenApiParameter(name="search", required=False, type=str),
            OpenApiParameter(name="department_id", required=False, type=str),
        ],
        responses={200: EmergencyVisitSerializer(many=True), 401: dict, 403: dict},
        tags=["Emergency"],
    )
    def get(self, request):
        qs = list_er_visits_queryset(request)
        return paginate_queryset(qs, request, EmergencyVisitSerializer)

    @extend_schema(
        summary="Register ER visit (permanent or temporary unidentified patient)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=EmergencyVisitRegisterSerializer,
        responses={
            200: EmergencyVisitDetailSerializer,
            201: EmergencyVisitDetailSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Emergency"],
    )
    def post(self, request):
        ser = EmergencyVisitRegisterSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = register_er_visit(
            request,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class EmergencyVisitDetailView(APIView):
    """Retrieve complete Emergency visit state, triage history, orders, and reconciliation."""

    permission_classes = [EmergencyPortalPermission]
    permission_map = {"GET": [("FR-ER", "visit", PermissionAction.VIEW)]}
    allowed_workspaces = ER_READ_WORKSPACES
    allowed_role_codes = ("R-01", "R-02", "R-03", "R-04", "R-05", "R-10", "R-15")

    @extend_schema(
        summary="Get Emergency visit detail",
        responses={200: EmergencyVisitDetailSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Emergency"],
    )
    def get(self, request, visit_id: str):
        visit = get_er_visit_detail(request, visit_id)
        return api_success(EmergencyVisitDetailSerializer(visit).data, request=request)


class EmergencyTriageView(APIView):
    """Record ER triage / re-triage with configurable priority & linked NursingAssessment."""

    permission_classes = [EmergencyPortalPermission]
    permission_map = {"POST": [("FR-ER", "triage", PermissionAction.CREATE)]}
    allowed_workspaces = ("emergency", "nursing", "doctor", "administration")
    allowed_role_codes = ("R-01", "R-03", "R-04")

    @extend_schema(
        summary="Record ER triage or re-triage vitals and priority",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=EmergencyTriageCreateSerializer,
        responses={
            200: EmergencyTriageSerializer,
            201: EmergencyTriageSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Emergency"],
    )
    def post(self, request, visit_id: str):
        ser = EmergencyTriageCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = record_er_triage(
            request,
            visit_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class EmergencyAssessmentView(APIView):
    """List or record ER clinical assessments & treatment synced to canonical EMR."""

    permission_classes = [EmergencyPortalPermission]
    permission_map = {
        "GET": [("FR-ER", "assessment", PermissionAction.VIEW)],
        "POST": [("FR-ER", "assessment", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ER_READ_WORKSPACES,
        "POST": ("emergency", "doctor", "nursing", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-15"),
        "POST": ("R-01", "R-03", "R-04"),
    }

    @extend_schema(
        summary="List ER clinical assessments",
        responses={200: EmergencyClinicalAssessmentSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["Emergency"],
    )
    def get(self, request, visit_id: str):
        visit = get_er_visit_detail(request, visit_id)
        resolve_er_actor_context(
            request,
            required_permissions=[("FR-ER", "assessment", PermissionAction.VIEW)],
            target_department_id=visit.department_id,
        )
        qs = EmergencyClinicalAssessment.objects.select_related(
            "recorded_by", "clinician"
        ).filter(emergency_visit=visit)
        return paginate_queryset(qs, request, EmergencyClinicalAssessmentSerializer)

    @extend_schema(
        summary="Record ER clinical assessment and treatment",
        request=EmergencyClinicalAssessmentCreateSerializer,
        responses={201: EmergencyClinicalAssessmentSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Emergency"],
    )
    def post(self, request, visit_id: str):
        ser = EmergencyClinicalAssessmentCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        assessment = record_er_clinical_assessment(request, visit_id, ser.validated_data)
        return api_success(
            EmergencyClinicalAssessmentSerializer(assessment).data, request=request, status=201
        )


class EmergencyObservationBedView(APIView):
    """Assign clean ER holding / observation trolley bed (`FR-BED` contract)."""

    permission_classes = [EmergencyPortalPermission]
    permission_map = {"POST": [("FR-ER", "visit", PermissionAction.UPDATE)]}
    allowed_workspaces = ("emergency", "doctor", "nursing", "ipd", "administration")
    allowed_role_codes = ("R-01", "R-03", "R-04")

    @extend_schema(
        summary="Allocate clean ER observation bed to emergency visit",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=EmergencyObservationBedAssignSerializer,
        responses={200: EmergencyVisitDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Emergency"],
    )
    def post(self, request, visit_id: str):
        ser = EmergencyObservationBedAssignSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = assign_er_observation_bed(
            request,
            visit_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class EmergencyBillingExceptionView(APIView):
    """List or approve emergency billing exceptions permitting urgent STAT care without advance billing."""

    def get_permission_department_id(self, request):
        from apps.iam.permissions import record_permission_department

        from .models import EmergencyVisit

        return record_permission_department(request, EmergencyVisit, self.kwargs.get("visit_id"))

    permission_classes = [EmergencyPortalPermission]
    permission_map = {
        "GET": [("FR-ER", "billing_exception", PermissionAction.VIEW)],
        "POST": [("FR-ER", "billing_exception", PermissionAction.APPROVE)],
    }
    allowed_workspaces_map = {
        "GET": ER_READ_WORKSPACES,
        "POST": ("emergency", "doctor", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-10", "R-15"),
        "POST": ("R-01", "R-03"),
    }

    @extend_schema(
        summary="List ER billing exceptions for a visit",
        responses={200: EmergencyBillingExceptionSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["Emergency"],
    )
    def get(self, request, visit_id: str):
        visit = get_er_visit_detail(request, visit_id)
        resolve_er_actor_context(
            request,
            required_permissions=[("FR-ER", "billing_exception", PermissionAction.VIEW)],
            target_department_id=visit.department_id,
        )
        qs = EmergencyBillingException.objects.select_related("approved_by").filter(
            emergency_visit=visit
        )
        return paginate_queryset(qs, request, EmergencyBillingExceptionSerializer)

    @extend_schema(
        summary="Approve emergency billing exception for urgent ER STAT workflow",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=EmergencyBillingExceptionCreateSerializer,
        responses={200: EmergencyBillingExceptionSerializer, 201: EmergencyBillingExceptionSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Emergency"],
    )
    def post(self, request, visit_id: str):
        ser = EmergencyBillingExceptionCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = create_er_billing_exception(
            request,
            visit_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class EmergencyStatOrderCollectionView(APIView):
    """List or place ER STAT laboratory, radiology, medication, or procedure orders."""

    def get_permission_department_id(self, request):
        from apps.iam.permissions import record_permission_department

        from .models import EmergencyVisit

        return record_permission_department(request, EmergencyVisit, self.kwargs.get("visit_id"))

    permission_classes = [EmergencyPortalPermission]
    permission_map = {
        "GET": [("FR-ER", "stat_order", PermissionAction.VIEW)],
        "POST": [("FR-ER", "stat_order", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ER_READ_WORKSPACES,
        "POST": ("emergency", "doctor", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-15"),
        "POST": ("R-01", "R-03"),
    }

    @extend_schema(
        summary="List ER STAT orders for a visit",
        responses={200: EmergencyStatOrderSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["Emergency"],
    )
    def get(self, request, visit_id: str):
        visit = get_er_visit_detail(request, visit_id)
        resolve_er_actor_context(
            request,
            required_permissions=[("FR-ER", "stat_order", PermissionAction.VIEW)],
            target_department_id=visit.department_id,
        )
        qs = EmergencyStatOrder.objects.select_related("ordered_by").filter(emergency_visit=visit)
        return paginate_queryset(qs, request, EmergencyStatOrderSerializer)

    @extend_schema(
        summary="Place STAT emergency Lab / Radiology / Medication / Procedure order",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=EmergencyStatOrderCreateSerializer,
        responses={200: EmergencyStatOrderSerializer, 201: EmergencyStatOrderSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Emergency"],
    )
    def post(self, request, visit_id: str):
        ser = EmergencyStatOrderCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = place_er_stat_order(
            request,
            visit_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class EmergencyStatOrderCancelView(APIView):
    """Cancel an ER STAT order with mandatory audit reason."""

    def get_permission_department_id(self, request):
        from apps.iam.permissions import record_permission_department

        from .models import EmergencyStatOrder

        return record_permission_department(request, EmergencyStatOrder, self.kwargs.get("order_id"))

    permission_classes = [EmergencyPortalPermission]
    permission_map = {"POST": [("FR-ER", "stat_order", PermissionAction.UPDATE)]}
    allowed_workspaces = ("emergency", "doctor", "administration")
    allowed_role_codes = ("R-01", "R-03")

    @extend_schema(
        summary="Cancel ER STAT order",
        request=EmergencyStatOrderCancelSerializer,
        responses={200: EmergencyStatOrderSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Emergency"],
    )
    def post(self, request, order_id: str):
        ser = EmergencyStatOrderCancelSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        order = cancel_er_stat_order(request, order_id, ser.validated_data)
        return api_success(EmergencyStatOrderSerializer(order).data, request=request)


class EmergencyReconcileView(APIView):
    """Initiate temporary ER identity reconciliation (promote in-place or request merge)."""

    def get_permission_department_id(self, request):
        from apps.iam.permissions import record_permission_department

        from .models import EmergencyVisit

        return record_permission_department(request, EmergencyVisit, self.kwargs.get("visit_id"))

    permission_classes = [EmergencyPortalPermission]
    permission_map = {"POST": [("FR-ER", "reconciliation", PermissionAction.CREATE)]}
    allowed_workspaces = ("emergency", "reception", "doctor", "nursing", "administration")
    allowed_role_codes = ("R-01", "R-03", "R-04", "R-05")

    @extend_schema(
        summary="Initiate temporary-to-permanent patient reconciliation",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=EmergencyReconcileRequestSerializer,
        responses={200: EmergencyReconciliationRecordSerializer, 201: EmergencyReconciliationRecordSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Emergency"],
    )
    def post(self, request, visit_id: str):
        ser = EmergencyReconcileRequestSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = initiate_er_reconciliation(
            request,
            visit_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class EmergencyReconciliationDecisionView(APIView):
    """Approve or reject temporary-to-permanent patient merge (segregated duty enforced)."""

    def get_permission_department_id(self, request):
        from uuid import UUID

        from apps.iam.permissions import record_permission_department

        from .models import EmergencyReconciliationRecord, EmergencyVisit

        try:
            key = UUID(str(self.kwargs.get("reconciliation_id")))
        except ValueError:
            return None
        visit = EmergencyReconciliationRecord.objects.filter(pk=key).values_list(
            "emergency_visit_id", flat=True
        ).first()
        return record_permission_department(request, EmergencyVisit, visit)

    permission_classes = [EmergencyPortalPermission]
    permission_map = {"POST": [("FR-ER", "reconciliation", PermissionAction.APPROVE)]}
    allowed_workspaces = ("emergency", "reception", "doctor", "administration")
    allowed_role_codes = ("R-01", "R-03", "R-05")

    @extend_schema(
        summary="Approve or reject ER temporary-to-permanent merge (distinct approver required)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=EmergencyReconciliationDecisionSerializer,
        responses={200: EmergencyReconciliationRecordSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Emergency"],
    )
    def post(self, request, reconciliation_id: str):
        ser = EmergencyReconciliationDecisionSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = decide_er_reconciliation(
            request,
            reconciliation_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class EmergencyDispositionView(APIView):
    """Complete ER disposition: admit to IPD, refer internal/external, discharge, LAMA, absconded, expired."""

    def get_permission_department_id(self, request):
        from apps.iam.permissions import record_permission_department

        from .models import EmergencyVisit

        return record_permission_department(request, EmergencyVisit, self.kwargs.get("visit_id"))

    permission_classes = [EmergencyPortalPermission]
    permission_map = {"POST": [("FR-ER", "disposition", PermissionAction.CREATE)]}
    allowed_workspaces = ("emergency", "doctor", "ipd", "administration")
    allowed_role_codes = ("R-01", "R-03")

    @extend_schema(
        summary="Execute final ER visit disposition (IPD admission, referral, or discharge)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=EmergencyDispositionSerializer,
        responses={200: EmergencyVisitDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Emergency"],
    )
    def post(self, request, visit_id: str):
        ser = EmergencyDispositionSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = execute_er_disposition(
            request,
            visit_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)
