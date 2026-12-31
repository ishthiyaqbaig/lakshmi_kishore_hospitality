from __future__ import annotations

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.views import APIView

from apps.common.pagination import NextCarePageNumberPagination
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction

from .models import (
    CapaStatus,
    GrievanceStatus,
    IncidentDomain,
    IncidentStatus,
    InfectionControlStatus,
    InfectionType,
    QualityDomainType,
    QualitySeverity,
)
from .permissions import (
    QLT_AUDIT_CHECKLIST_ROLES,
    QLT_COMPLAINT_SUBMIT_ROLES,
    QLT_COMPLAINT_WORKSPACES,
    QLT_CORE_ROLE_CODES,
    QLT_CORE_WORKSPACES,
    QLT_READ_ROLE_CODES,
    QLT_READ_WORKSPACES,
    QLT_STAFF_WORKFLOW_ROLES,
    QualityPortalPermission,
)
from .serializers import (
    InfectionControlCreateSerializer,
    InfectionControlRecordSerializer,
    InfectionControlStatusUpdateSerializer,
    QualityAuditRunCreateSerializer,
    QualityAuditRunSerializer,
    QualityAuditTemplateSerializer,
    QualityAuditTemplateUpsertSerializer,
    QualityCapaActionSerializer,
    QualityCapaCreateSerializer,
    QualityCapaStatusUpdateSerializer,
    QualityCategoryConfigSerializer,
    QualityCategoryUpsertSerializer,
    QualityGrievanceAssignSerializer,
    QualityGrievanceCloseSerializer,
    QualityGrievanceCreateSerializer,
    QualityGrievanceResolveSerializer,
    QualityGrievanceSerializer,
    QualityIncidentAssignSerializer,
    QualityIncidentCloseSerializer,
    QualityIncidentCreateSerializer,
    QualityIncidentInvestigateSerializer,
    QualityIncidentSerializer,
    QualityStatusHistorySerializer,
)
from .services import (
    assign_grievance,
    assign_incident_investigator,
    close_grievance,
    close_incident,
    create_capa_action,
    get_grievance_history,
    get_incident_history,
    get_quality_indicators,
    investigate_incident,
    list_audit_runs_queryset,
    list_audit_templates_queryset,
    list_capas_queryset,
    list_categories_queryset,
    list_grievances_queryset,
    list_incidents_queryset,
    list_infections_queryset,
    record_infection_control,
    register_grievance,
    report_incident,
    resolve_grievance,
    submit_audit_run,
    update_capa_status,
    update_infection_status,
    upsert_audit_template,
    upsert_quality_category,
)


def _is_patient_caller(request) -> bool:
    grant = getattr(request, "active_grant", None)
    return bool(grant is not None and grant.user_role.role.code == "R-14")


class QualityCategoryCollectionView(APIView):
    """List or configure baseline/hospital-approved incident/complaint/infection categories & closure policies."""

    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityCategoryConfig"
    permission_map = {
        "GET": [("FR-QLT", "category", PermissionAction.VIEW)],
        "POST": [("FR-QLT", "category", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": QLT_COMPLAINT_WORKSPACES,
        "POST": QLT_CORE_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": QLT_COMPLAINT_SUBMIT_ROLES + ("R-15",),
        "POST": QLT_CORE_ROLE_CODES,
    }

    @extend_schema(
        summary="List approved FR-QLT categories and policies",
        parameters=[
            OpenApiParameter(name="domain_type", required=False, type=OpenApiTypes.STR, enum=QualityDomainType.values),
            OpenApiParameter(name="page", required=False, type=OpenApiTypes.INT),
            OpenApiParameter(name="page_size", required=False, type=OpenApiTypes.INT),
        ],
        responses={200: QualityCategoryConfigSerializer(many=True), 401: dict, 403: dict},
        tags=["Quality"],
    )
    def get(self, request):
        return paginate_queryset(
            list_categories_queryset(request), request, QualityCategoryConfigSerializer
        )

    @extend_schema(
        summary="Create or update approved quality category configuration",
        request=QualityCategoryUpsertSerializer,
        responses={200: QualityCategoryConfigSerializer, 201: QualityCategoryConfigSerializer, 400: dict, 403: dict, 409: dict},
        tags=["Quality"],
    )
    def post(self, request):
        ser = QualityCategoryUpsertSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        cat, replayed = upsert_quality_category(request, ser.validated_data)
        return api_success(
            QualityCategoryConfigSerializer(cat).data,
            request=request,
            status=200 if replayed else 201,
        )


class QualityGrievanceCollectionView(APIView):
    """List or register patient feedback escalations and complaints (FR-QLT)."""

    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityGrievance"
    permission_map = {
        "GET": [("FR-QLT", "grievance", PermissionAction.VIEW)],
        "POST": [("FR-QLT", "grievance", PermissionAction.CREATE)],
    }
    allowed_workspaces = QLT_COMPLAINT_WORKSPACES
    allowed_role_codes = QLT_COMPLAINT_SUBMIT_ROLES + ("R-15",)

    @extend_schema(
        summary="List scoped quality grievances and complaints",
        parameters=[
            OpenApiParameter(name="department_id", type=OpenApiTypes.STR, description="Authorized department UUID; hospital-scoped callers may use unassigned for records without a department."),
            OpenApiParameter(name="record_id", type=OpenApiTypes.UUID, description="Exact record lookup within the same authorized queryset."),
            OpenApiParameter(name="state", type=OpenApiTypes.STR, enum=["open", "closed"]),
            OpenApiParameter(name="category_id", type=OpenApiTypes.UUID),
            OpenApiParameter(name="date_from", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="date_to", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="resolved_from", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="resolved_to", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="priority", type=OpenApiTypes.STR, enum=["unresolved"], description="Current state, independent of reporting dates."),
            OpenApiParameter(name="status", required=False, type=OpenApiTypes.STR, enum=GrievanceStatus.values),
            OpenApiParameter(name="severity", required=False, type=OpenApiTypes.STR, enum=QualitySeverity.values),
            OpenApiParameter(name="page", required=False, type=OpenApiTypes.INT),
            OpenApiParameter(name="page_size", required=False, type=OpenApiTypes.INT),
        ],
        responses={200: QualityGrievanceSerializer(many=True), 401: dict, 403: dict},
        tags=["Quality"],
    )
    def get(self, request):
        paginator = NextCarePageNumberPagination()
        page = paginator.paginate_queryset(list_grievances_queryset(request), request)
        ser = QualityGrievanceSerializer(
            page,
            many=True,
            context={"redact_internal": _is_patient_caller(request)},
        )
        return paginator.get_paginated_response(ser.data)

    @extend_schema(
        summary="Register complaint/grievance or escalate PatientPortalFeedback",
        request=QualityGrievanceCreateSerializer,
        responses={200: QualityGrievanceSerializer, 201: QualityGrievanceSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Quality"],
    )
    def post(self, request):
        ser = QualityGrievanceCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        grv, replayed = register_grievance(request, ser.validated_data)
        return api_success(
            QualityGrievanceSerializer(
                grv, context={"redact_internal": _is_patient_caller(request)}
            ).data,
            request=request,
            status=200 if replayed else 201,
        )


class QualityGrievanceAssignView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityGrievance"
    required_permissions = [("FR-QLT", "grievance", PermissionAction.UPDATE)]
    allowed_workspaces = QLT_CORE_WORKSPACES
    allowed_role_codes = QLT_CORE_ROLE_CODES

    @extend_schema(
        summary="Assign grievance to responsible staff owner",
        request=QualityGrievanceAssignSerializer,
        responses={200: QualityGrievanceSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Quality"],
    )
    def post(self, request, grievance_id: str):
        ser = QualityGrievanceAssignSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        grv = assign_grievance(request, grievance_id, ser.validated_data)
        return api_success(QualityGrievanceSerializer(grv).data, request=request)


class QualityGrievanceResolveView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityGrievance"
    required_permissions = [
        ("FR-QLT", "grievance", PermissionAction.UPDATE),
        ("FR-QLT", "grievance", PermissionAction.APPROVE),
    ]
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = QLT_STAFF_WORKFLOW_ROLES

    @extend_schema(
        summary="Record grievance resolution & root cause summary",
        request=QualityGrievanceResolveSerializer,
        responses={200: QualityGrievanceSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Quality"],
    )
    def post(self, request, grievance_id: str):
        ser = QualityGrievanceResolveSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        grv = resolve_grievance(request, grievance_id, ser.validated_data)
        return api_success(QualityGrievanceSerializer(grv).data, request=request)


class QualityGrievanceCloseView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityGrievance"
    required_permissions = [("FR-QLT", "grievance", PermissionAction.APPROVE)]
    allowed_workspaces = QLT_CORE_WORKSPACES
    allowed_role_codes = QLT_CORE_ROLE_CODES

    @extend_schema(
        summary="Authorize final grievance closure after CAPA verification",
        request=QualityGrievanceCloseSerializer,
        responses={200: QualityGrievanceSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Quality"],
    )
    def post(self, request, grievance_id: str):
        ser = QualityGrievanceCloseSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        grv = close_grievance(request, grievance_id, ser.validated_data)
        return api_success(QualityGrievanceSerializer(grv).data, request=request)


class QualityGrievanceHistoryView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityStatusHistory"
    required_permissions = [("FR-QLT", "grievance", PermissionAction.VIEW)]
    allowed_workspaces = QLT_COMPLAINT_WORKSPACES
    allowed_role_codes = QLT_COMPLAINT_SUBMIT_ROLES + ("R-15",)

    @extend_schema(
        summary="List immutable audit history for a grievance",
        responses={200: QualityStatusHistorySerializer(many=True), 403: dict, 404: dict},
        tags=["Quality"],
    )
    def get(self, request, grievance_id: str):
        paginator = NextCarePageNumberPagination()
        page = paginator.paginate_queryset(get_grievance_history(request, grievance_id), request)
        ser = QualityStatusHistorySerializer(
            page,
            many=True,
            context={"redact_internal": _is_patient_caller(request)},
        )
        return paginator.get_paginated_response(ser.data)


class QualityIncidentCollectionView(APIView):
    """Confidential clinical, medication & patient-safety incident reporting & worklist."""

    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityIncident"
    permission_map = {
        "GET": [("FR-QLT", "incident", PermissionAction.VIEW)],
        "POST": [("FR-QLT", "incident", PermissionAction.CREATE)],
    }
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = QLT_STAFF_WORKFLOW_ROLES + ("R-15",)

    @extend_schema(
        summary="List confidential quality/patient-safety incidents within authorized scope",
        parameters=[
            OpenApiParameter(name="department_id", type=OpenApiTypes.STR, description="Authorized department UUID; hospital-scoped callers may use unassigned for records without a department."),
            OpenApiParameter(name="record_id", type=OpenApiTypes.UUID, description="Exact record lookup within the same authorized queryset."),
            OpenApiParameter(name="state", type=OpenApiTypes.STR, enum=["open", "closed"]),
            OpenApiParameter(name="category_id", type=OpenApiTypes.UUID),
            OpenApiParameter(name="date_from", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="date_to", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="closed_from", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="closed_to", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="priority", type=OpenApiTypes.STR, enum=["critical_unresolved"], description="Current state, independent of reporting dates."),
            OpenApiParameter(name="status", required=False, type=OpenApiTypes.STR, enum=IncidentStatus.values),
            OpenApiParameter(name="severity", required=False, type=OpenApiTypes.STR, enum=QualitySeverity.values),
            OpenApiParameter(name="incident_domain", required=False, type=OpenApiTypes.STR, enum=IncidentDomain.values),
            OpenApiParameter(name="page", required=False, type=OpenApiTypes.INT),
            OpenApiParameter(name="page_size", required=False, type=OpenApiTypes.INT),
        ],
        responses={200: QualityIncidentSerializer(many=True), 401: dict, 403: dict},
        tags=["Quality"],
    )
    def get(self, request):
        return paginate_queryset(
            list_incidents_queryset(request), request, QualityIncidentSerializer
        )

    @extend_schema(
        summary="Report clinical, medication, or patient-safety incident",
        request=QualityIncidentCreateSerializer,
        responses={200: QualityIncidentSerializer, 201: QualityIncidentSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Quality"],
    )
    def post(self, request):
        ser = QualityIncidentCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        inc, replayed = report_incident(request, ser.validated_data)
        return api_success(
            QualityIncidentSerializer(inc).data,
            request=request,
            status=200 if replayed else 201,
        )


class QualityIncidentAssignView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityIncident"
    required_permissions = [("FR-QLT", "incident", PermissionAction.UPDATE)]
    allowed_workspaces = QLT_CORE_WORKSPACES
    allowed_role_codes = QLT_CORE_ROLE_CODES

    @extend_schema(
        summary="Assign incident investigator",
        request=QualityIncidentAssignSerializer,
        responses={200: QualityIncidentSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Quality"],
    )
    def post(self, request, incident_id: str):
        ser = QualityIncidentAssignSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        inc = assign_incident_investigator(request, incident_id, ser.validated_data)
        return api_success(QualityIncidentSerializer(inc).data, request=request)


class QualityIncidentInvestigateView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityIncident"
    required_permissions = [
        ("FR-QLT", "incident", PermissionAction.UPDATE),
        ("FR-QLT", "incident", PermissionAction.APPROVE),
    ]
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = QLT_STAFF_WORKFLOW_ROLES

    @extend_schema(
        summary="Record root cause analysis & investigation findings",
        request=QualityIncidentInvestigateSerializer,
        responses={200: QualityIncidentSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Quality"],
    )
    def post(self, request, incident_id: str):
        ser = QualityIncidentInvestigateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        inc = investigate_incident(request, incident_id, ser.validated_data)
        return api_success(QualityIncidentSerializer(inc).data, request=request)


class QualityIncidentCloseView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityIncident"
    required_permissions = [("FR-QLT", "incident", PermissionAction.APPROVE)]
    allowed_workspaces = QLT_CORE_WORKSPACES
    allowed_role_codes = QLT_CORE_ROLE_CODES

    @extend_schema(
        summary="Authorize final incident closure after CAPA verification",
        request=QualityIncidentCloseSerializer,
        responses={200: QualityIncidentSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Quality"],
    )
    def post(self, request, incident_id: str):
        ser = QualityIncidentCloseSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        inc = close_incident(request, incident_id, ser.validated_data)
        return api_success(QualityIncidentSerializer(inc).data, request=request)


class QualityIncidentHistoryView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityStatusHistory"
    required_permissions = [("FR-QLT", "incident", PermissionAction.VIEW)]
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = QLT_STAFF_WORKFLOW_ROLES + ("R-15",)

    @extend_schema(
        summary="List immutable audit history for a confidential incident",
        responses={200: QualityStatusHistorySerializer(many=True), 403: dict, 404: dict},
        tags=["Quality"],
    )
    def get(self, request, incident_id: str):
        return paginate_queryset(
            get_incident_history(request, incident_id),
            request,
            QualityStatusHistorySerializer,
        )


class InfectionControlCollectionView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "InfectionControlRecord"
    permission_map = {
        "GET": [("FR-QLT", "infection_control", PermissionAction.VIEW)],
        "POST": [("FR-QLT", "infection_control", PermissionAction.CREATE)],
    }
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = QLT_STAFF_WORKFLOW_ROLES + ("R-15",)

    @extend_schema(
        summary="List infection-control & HAI surveillance records",
        parameters=[
            OpenApiParameter(name="department_id", type=OpenApiTypes.STR, description="Authorized department UUID; hospital-scoped callers may use unassigned for records without a department."),
            OpenApiParameter(name="record_id", type=OpenApiTypes.UUID, description="Exact record lookup within the same authorized queryset."),
            OpenApiParameter(name="state", type=OpenApiTypes.STR, enum=["open", "closed"]),
            OpenApiParameter(name="category_id", type=OpenApiTypes.UUID),
            OpenApiParameter(name="date_from", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="date_to", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="priority", type=OpenApiTypes.STR, enum=["review"], description="Current state, independent of reporting dates."),
            OpenApiParameter(name="status", required=False, type=OpenApiTypes.STR, enum=InfectionControlStatus.values),
            OpenApiParameter(name="infection_type", required=False, type=OpenApiTypes.STR, enum=InfectionType.values),
            OpenApiParameter(name="page", required=False, type=OpenApiTypes.INT),
            OpenApiParameter(name="page_size", required=False, type=OpenApiTypes.INT),
        ],
        responses={200: InfectionControlRecordSerializer(many=True), 403: dict},
        tags=["Quality"],
    )
    def get(self, request):
        return paginate_queryset(
            list_infections_queryset(request), request, InfectionControlRecordSerializer
        )

    @extend_schema(
        summary="Record HAI surveillance or exposure incident",
        request=InfectionControlCreateSerializer,
        responses={200: InfectionControlRecordSerializer, 201: InfectionControlRecordSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Quality"],
    )
    def post(self, request):
        ser = InfectionControlCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        rec, replayed = record_infection_control(request, ser.validated_data)
        return api_success(
            InfectionControlRecordSerializer(rec).data,
            request=request,
            status=200 if replayed else 201,
        )


class InfectionControlStatusUpdateView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "InfectionControlRecord"
    required_permissions = [
        ("FR-QLT", "infection_control", PermissionAction.UPDATE),
        ("FR-QLT", "infection_control", PermissionAction.APPROVE),
    ]
    allowed_workspaces = QLT_CORE_WORKSPACES + ("nursing", "icu", "operation-theatre")
    allowed_role_codes = ("R-01", "R-02", "R-03", "R-04")

    @extend_schema(
        summary="Update surveillance/containment status or authorize closure",
        request=InfectionControlStatusUpdateSerializer,
        responses={200: InfectionControlRecordSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Quality"],
    )
    def post(self, request, infection_id: str):
        ser = InfectionControlStatusUpdateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        rec = update_infection_status(request, infection_id, ser.validated_data)
        return api_success(InfectionControlRecordSerializer(rec).data, request=request)


class QualityCapaCollectionView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityCapaAction"
    permission_map = {
        "GET": [("FR-QLT", "capa", PermissionAction.VIEW)],
        "POST": [("FR-QLT", "capa", PermissionAction.CREATE)],
    }
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = QLT_STAFF_WORKFLOW_ROLES + ("R-15",)

    @extend_schema(
        summary="List CAPA actions",
        parameters=[
            OpenApiParameter(name="department_id", type=OpenApiTypes.STR, description="Authorized department UUID; hospital-scoped callers may use unassigned for records without a department."),
            OpenApiParameter(name="record_id", type=OpenApiTypes.UUID, description="Exact record lookup within the same authorized queryset."),
            OpenApiParameter(name="state", type=OpenApiTypes.STR, enum=["open", "closed"]),
            OpenApiParameter(name="date_from", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="date_to", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="priority", type=OpenApiTypes.STR, enum=["overdue","awaiting_verification"], description="Current state, independent of reporting dates."),
            OpenApiParameter(name="ageing", type=OpenApiTypes.STR, enum=["not_overdue", "1_7_days", "8_14_days", "15_30_days", "over_30_days"]),
            OpenApiParameter(name="status", required=False, type=OpenApiTypes.STR, enum=CapaStatus.values),
            OpenApiParameter(name="incident_id", required=False, type=OpenApiTypes.UUID),
            OpenApiParameter(name="page", required=False, type=OpenApiTypes.INT),
            OpenApiParameter(name="page_size", required=False, type=OpenApiTypes.INT),
        ],
        responses={200: QualityCapaActionSerializer(many=True), 403: dict},
        tags=["Quality"],
    )
    def get(self, request):
        return paginate_queryset(
            list_capas_queryset(request), request, QualityCapaActionSerializer
        )

    @extend_schema(
        summary="Create CAPA linked to grievance, incident, infection, or audit run",
        request=QualityCapaCreateSerializer,
        responses={200: QualityCapaActionSerializer, 201: QualityCapaActionSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Quality"],
    )
    def post(self, request):
        ser = QualityCapaCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        capa, replayed = create_capa_action(request, ser.validated_data)
        return api_success(
            QualityCapaActionSerializer(capa).data,
            request=request,
            status=200 if replayed else 201,
        )


class QualityCapaStatusUpdateView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityCapaAction"
    required_permissions = [
        ("FR-QLT", "capa", PermissionAction.UPDATE),
        ("FR-QLT", "capa", PermissionAction.APPROVE),
    ]
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = QLT_STAFF_WORKFLOW_ROLES

    @extend_schema(
        summary="Update CAPA implementation progress or verify effectiveness (SoD)",
        request=QualityCapaStatusUpdateSerializer,
        responses={200: QualityCapaActionSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Quality"],
    )
    def post(self, request, capa_id: str):
        ser = QualityCapaStatusUpdateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        capa = update_capa_status(request, capa_id, ser.validated_data)
        return api_success(QualityCapaActionSerializer(capa).data, request=request)


class QualityAuditTemplateCollectionView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityAuditTemplate"
    permission_map = {
        "GET": [("FR-QLT", "audit_checklist", PermissionAction.VIEW)],
        "POST": [("FR-QLT", "audit_checklist", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": QLT_READ_WORKSPACES,
        "POST": QLT_CORE_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": QLT_AUDIT_CHECKLIST_ROLES,
        "POST": QLT_CORE_ROLE_CODES,
    }

    @extend_schema(
        summary="List configurable quality audit checklist templates",
        parameters=[
            OpenApiParameter(name="audit_domain", required=False, type=OpenApiTypes.STR),
            OpenApiParameter(name="page", required=False, type=OpenApiTypes.INT),
            OpenApiParameter(name="page_size", required=False, type=OpenApiTypes.INT),
        ],
        responses={200: QualityAuditTemplateSerializer(many=True), 403: dict},
        tags=["Quality"],
    )
    def get(self, request):
        return paginate_queryset(
            list_audit_templates_queryset(request), request, QualityAuditTemplateSerializer
        )

    @extend_schema(
        summary="Create or update weighted quality audit checklist template",
        request=QualityAuditTemplateUpsertSerializer,
        responses={200: QualityAuditTemplateSerializer, 201: QualityAuditTemplateSerializer, 400: dict, 403: dict},
        tags=["Quality"],
    )
    def post(self, request):
        ser = QualityAuditTemplateUpsertSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        tpl, replayed = upsert_audit_template(request, ser.validated_data)
        return api_success(
            QualityAuditTemplateSerializer(tpl).data,
            request=request,
            status=200 if replayed else 201,
        )


class QualityAuditRunCollectionView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityAuditRun"
    permission_map = {
        "GET": [("FR-QLT", "audit_checklist", PermissionAction.VIEW)],
        "POST": [("FR-QLT", "audit_checklist", PermissionAction.CREATE)],
    }
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = QLT_AUDIT_CHECKLIST_ROLES

    @extend_schema(
        summary="List completed quality audit checklist runs",
        parameters=[
            OpenApiParameter(name="department_id", type=OpenApiTypes.STR, description="Authorized department UUID; hospital-scoped callers may use unassigned for records without a department."),
            OpenApiParameter(name="record_id", type=OpenApiTypes.UUID, description="Exact record lookup within the same authorized queryset."),
            OpenApiParameter(name="date_from", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="date_to", type=OpenApiTypes.DATE, description="Inclusive Asia/Kolkata date boundary; not combinable with priority or ageing."),
            OpenApiParameter(name="page", required=False, type=OpenApiTypes.INT),
            OpenApiParameter(name="page_size", required=False, type=OpenApiTypes.INT),
        ],
        responses={200: QualityAuditRunSerializer(many=True), 403: dict},
        tags=["Quality"],
    )
    def get(self, request):
        return paginate_queryset(
            list_audit_runs_queryset(request), request, QualityAuditRunSerializer
        )

    @extend_schema(
        summary="Submit weighted department quality audit checklist run",
        request=QualityAuditRunCreateSerializer,
        responses={200: QualityAuditRunSerializer, 201: QualityAuditRunSerializer, 400: dict, 403: dict, 404: dict},
        tags=["Quality"],
    )
    def post(self, request):
        ser = QualityAuditRunCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        run, replayed = submit_audit_run(request, ser.validated_data)
        return api_success(
            QualityAuditRunSerializer(run).data,
            request=request,
            status=200 if replayed else 201,
        )


class QualityIndicatorReportView(APIView):
    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityIndicatorReport"
    required_permissions = [("FR-QLT", "indicator_report", PermissionAction.VIEW)]
    allowed_workspaces = QLT_READ_WORKSPACES
    allowed_role_codes = QLT_READ_ROLE_CODES

    @extend_schema(
        summary="Get aggregate quality, incident, infection, CAPA & feedback indicator KPIs",
        parameters=[
            OpenApiParameter(name="department_id", required=False, type=OpenApiTypes.UUID),
            OpenApiParameter(name="date_from", required=False, type=OpenApiTypes.DATE),
            OpenApiParameter(name="date_to", required=False, type=OpenApiTypes.DATE),
        ],
        responses={200: dict, 400: dict, 403: dict, 404: dict},
        tags=["Quality"],
    )
    def get(self, request):
        return api_success(get_quality_indicators(request), request=request)



class QualityAuditTemplateLifecycleView(APIView):
    """Activate or retire a quality audit checklist template without altering historical runs."""

    permission_classes = [QualityPortalPermission]
    audit_resource_type = "QualityAuditTemplate"
    required_permissions = [("FR-QLT", "audit_checklist", PermissionAction.CONFIGURE)]
    allowed_workspaces = QLT_CORE_WORKSPACES
    allowed_role_codes = QLT_CORE_ROLE_CODES

    @extend_schema(
        summary="Activate or retire a quality audit checklist template",
        responses={200: QualityAuditTemplateSerializer, 400: dict, 403: dict, 404: dict},
        tags=["Quality"],
    )
    def post(self, request, template_id: str, action_name: str):
        from django.db import transaction

        from apps.audit.models import AuditOutcome
        from apps.common.audit import record_audit_event
        from apps.common.exceptions import NextCareApiError

        from .models import QualityAuditTemplate
        from .services import parse_uuid_or_404, resolve_quality_actor_context

        if action_name not in {"activate", "retire"}:
            raise NextCareApiError(
                code="INVALID_TEMPLATE_ACTION",
                message="Supported template actions are activate and retire.",
                status_code=400,
            )
        actor = resolve_quality_actor_context(
            request, required_permissions=[("FR-QLT", "audit_checklist", PermissionAction.CONFIGURE)]
        )
        tpl_uuid = parse_uuid_or_404(template_id, "QualityAuditTemplate")
        with transaction.atomic():
            tpl = (
                QualityAuditTemplate.objects.select_for_update()
                .filter(id=tpl_uuid, hospital=actor.hospital)
                .first()
            )
            if tpl is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Checklist template not found.", status_code=404
                )
            before_active = tpl.is_active
            tpl.is_active = action_name == "activate"
            tpl.updated_by = actor.user
            tpl.save(update_fields=["is_active", "updated_by", "updated_at"])
            record_audit_event(
                request=request,
                actor_user=actor.user,
                actor_role_code=actor.role_code,
                action=f"qlt.audit_template.{action_name}",
                module_code="FR-QLT",
                resource_type="QualityAuditTemplate",
                resource_id=tpl.id,
                outcome=AuditOutcome.SUCCESS,
                before_snapshot={"is_active": before_active},
                after_snapshot={"is_active": tpl.is_active, "version": tpl.version},
            )
        return api_success(QualityAuditTemplateSerializer(tpl).data, request=request)
