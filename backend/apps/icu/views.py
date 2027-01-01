from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.views import APIView

from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import record_permission_department

from .models import (
    IcuClinicalNote,
    IcuDeviceMonitoringRecord,
    IcuEscalationEvent,
    IcuFlowsheetEntry,
    IcuStay,
)
from .permissions import IcuPortalPermission
from .serializers import (
    IcuAdmitSerializer,
    IcuClinicalNoteSerializer,
    IcuDeviceMonitoringRecordSerializer,
    IcuDeviceReadingCreateSerializer,
    IcuDischargeSerializer,
    IcuEscalationAcknowledgeSerializer,
    IcuEscalationCreateSerializer,
    IcuEscalationEventSerializer,
    IcuEscalationResolveSerializer,
    IcuFlowsheetCreateSerializer,
    IcuFlowsheetEntrySerializer,
    IcuNoteCreateSerializer,
    IcuStayDetailSerializer,
    IcuStaySerializer,
    IcuStayStatusUpdateSerializer,
    IcuTransferSerializer,
)
from .services import (
    admit_to_icu,
    create_icu_clinical_note,
    decide_icu_escalation,
    discharge_icu_stay,
    get_authorized_icu_stay,
    get_icu_occupancy_summary,
    get_icu_stay_nursing_summary,
    get_icu_worklist_counts,
    list_icu_stays_queryset,
    raise_icu_escalation,
    record_icu_device_reading,
    record_icu_flowsheet,
    transfer_icu_stay,
    update_icu_stay_status,
)

ICU_READ_WORKSPACES = (
    "icu",
    "ipd",
    "doctor",
    "nursing",
    "emergency",
    "administration",
    "management",
    "billing",
)


class IcuOccupancyView(APIView):
    """Live ICU bed & ventilator occupancy view synchronized with FR-BED and FR-IPD."""

    permission_classes = [IcuPortalPermission]
    permission_map = {"GET": [("FR-ICU", "occupancy", PermissionAction.VIEW)]}
    allowed_workspaces_map = {"GET": ICU_READ_WORKSPACES}
    allowed_role_codes_map = {"GET": ("R-01", "R-02", "R-03", "R-04", "R-10", "R-15")}

    @extend_schema(
        summary="Get live ICU ward/room/bed occupancy synchronized with FR-BED and FR-IPD",
        parameters=[OpenApiParameter(name="ward_id", required=False, type=str)],
        responses={200: dict, 401: dict, 403: dict},
        tags=["ICU"],
    )
    def get(self, request):
        return api_success(get_icu_occupancy_summary(request), request=request)


class IcuWorklistSummaryView(APIView):
    """Compact ICU worklist KPI counts scoped to authorized caller permissions."""

    permission_classes = [IcuPortalPermission]
    permission_map = {"GET": [("FR-ICU", "stay", PermissionAction.VIEW)]}
    allowed_workspaces_map = {"GET": ICU_READ_WORKSPACES}
    allowed_role_codes_map = {"GET": ("R-01", "R-02", "R-03", "R-04", "R-10", "R-15")}

    @extend_schema(
        summary="Get ICU worklist summary counts",
        responses={200: dict, 401: dict, 403: dict},
        tags=["ICU"],
    )
    def get(self, request):
        return api_success(get_icu_worklist_counts(request), request=request)


class IcuStayCollectionView(APIView):
    """List ICU worklist with filters or admit patient to ICU linked with canonical IPD."""

    permission_classes = [IcuPortalPermission]
    permission_map = {
        "GET": [("FR-ICU", "stay", PermissionAction.VIEW)],
        "POST": [("FR-ICU", "stay", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ICU_READ_WORKSPACES,
        "POST": ("icu", "ipd", "doctor", "emergency", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-10", "R-15"),
        "POST": ("R-01", "R-03"),
    }

    @extend_schema(
        summary="List ICU stays / worklist with acuity, ventilator, escalation & search filters",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="acuity_level", required=False, type=str),
            OpenApiParameter(name="isolation_required", required=False, type=bool),
            OpenApiParameter(name="ventilator_dependent", required=False, type=bool),
            OpenApiParameter(name="has_open_escalation", required=False, type=bool),
            OpenApiParameter(name="ward_id", required=False, type=str),
            OpenApiParameter(name="bed_id", required=False, type=str),
            OpenApiParameter(name="department_id", required=False, type=str),
            OpenApiParameter(name="search", required=False, type=str),
        ],
        responses={200: IcuStaySerializer(many=True), 401: dict, 403: dict},
        tags=["ICU"],
    )
    def get(self, request):
        qs = list_icu_stays_queryset(request)
        return paginate_queryset(qs, request, IcuStaySerializer)

    @extend_schema(
        summary="Admit patient to ICU (linked to existing or new canonical IPD Admission)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=IcuAdmitSerializer,
        responses={
            200: IcuStayDetailSerializer,
            201: IcuStayDetailSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["ICU"],
    )
    def post(self, request):
        ser = IcuAdmitSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        status_code, data = admit_to_icu(
            request,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(data, request=request, status=status_code)


class IcuStayDetailView(APIView):
    """Retrieve or update status/acuity of an ICU stay."""

    def get_permission_department_id(self, request):
        return record_permission_department(request, IcuStay, self.kwargs.get("stay_id"))

    permission_classes = [IcuPortalPermission]
    permission_map = {
        "GET": [("FR-ICU", "stay", PermissionAction.VIEW)],
        "PATCH": [("FR-ICU", "stay", PermissionAction.UPDATE)],
    }
    allowed_workspaces_map = {
        "GET": ICU_READ_WORKSPACES,
        "PATCH": ("icu", "ipd", "doctor", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-10", "R-15"),
        "PATCH": ("R-01", "R-03"),
    }

    @extend_schema(
        summary="Get full ICU stay detail",
        responses={200: IcuStayDetailSerializer, 401: dict, 403: dict, 404: dict},
        tags=["ICU"],
    )
    def get(self, request, stay_id):
        _ctx, stay = get_authorized_icu_stay(
            request,
            str(stay_id),
            required_permissions=[("FR-ICU", "stay", PermissionAction.VIEW)],
        )
        return api_success(IcuStayDetailSerializer(stay).data, request=request)

    @extend_schema(
        summary="Update ICU stay acuity, stabilization, or step-down plan",
        request=IcuStayStatusUpdateSerializer,
        responses={200: IcuStayDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["ICU"],
    )
    def patch(self, request, stay_id):
        ser = IcuStayStatusUpdateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            update_icu_stay_status(request, str(stay_id), ser.validated_data),
            request=request,
        )


class IcuStayFlowsheetView(APIView):
    """List or record time-stamped ICU monitoring flowsheets & observations."""

    permission_classes = [IcuPortalPermission]
    permission_map = {
        "GET": [("FR-ICU", "flowsheet", PermissionAction.VIEW)],
        "POST": [("FR-ICU", "flowsheet", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ICU_READ_WORKSPACES,
        "POST": ("icu", "nursing", "doctor", "ipd", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-15"),
        "POST": ("R-01", "R-03", "R-04"),
    }

    @extend_schema(
        summary="List ICU flowsheet entries for a stay",
        responses={200: IcuFlowsheetEntrySerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["ICU"],
    )
    def get(self, request, stay_id):
        _ctx, stay = get_authorized_icu_stay(
            request,
            str(stay_id),
            required_permissions=[("FR-ICU", "flowsheet", PermissionAction.VIEW)],
        )
        qs = IcuFlowsheetEntry.objects.select_related("recorded_by", "bed").filter(icu_stay=stay)
        return paginate_queryset(qs, request, IcuFlowsheetEntrySerializer)

    @extend_schema(
        summary="Record ICU flowsheet entry (syncs NursingAssessment and evaluates configured escalation thresholds)",
        request=IcuFlowsheetCreateSerializer,
        responses={201: IcuFlowsheetEntrySerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["ICU"],
    )
    def post(self, request, stay_id):
        ser = IcuFlowsheetCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            record_icu_flowsheet(request, str(stay_id), ser.validated_data),
            request=request,
            status=201,
        )


class IcuStayDeviceReadingView(APIView):
    """List or record approved bedside ICU device / ventilator monitoring readings."""

    permission_classes = [IcuPortalPermission]
    permission_map = {
        "GET": [("FR-ICU", "device_reading", PermissionAction.VIEW)],
        "POST": [("FR-ICU", "device_reading", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ICU_READ_WORKSPACES,
        "POST": ("icu", "nursing", "doctor", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-15"),
        "POST": ("R-01", "R-03", "R-04"),
    }

    @extend_schema(
        summary="List ICU bedside device / ventilator readings",
        responses={200: IcuDeviceMonitoringRecordSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["ICU"],
    )
    def get(self, request, stay_id):
        _ctx, stay = get_authorized_icu_stay(
            request,
            str(stay_id),
            required_permissions=[("FR-ICU", "device_reading", PermissionAction.VIEW)],
        )
        qs = IcuDeviceMonitoringRecord.objects.select_related("recorded_by").filter(icu_stay=stay)
        return paginate_queryset(qs, request, IcuDeviceMonitoringRecordSerializer)

    @extend_schema(
        summary="Record ICU ventilator/device reading (manual verified or approved vendor spec only)",
        request=IcuDeviceReadingCreateSerializer,
        responses={201: IcuDeviceMonitoringRecordSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["ICU"],
    )
    def post(self, request, stay_id):
        ser = IcuDeviceReadingCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            record_icu_device_reading(request, str(stay_id), ser.validated_data),
            request=request,
            status=201,
        )


class IcuStayNoteView(APIView):
    """List or document ICU clinical & critical nursing notes synchronized with IPD and EMR."""

    permission_classes = [IcuPortalPermission]
    permission_map = {
        "GET": [("FR-ICU", "note", PermissionAction.VIEW)],
        "POST": [("FR-ICU", "note", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ICU_READ_WORKSPACES,
        "POST": ("icu", "doctor", "nursing", "ipd", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-15"),
        "POST": ("R-01", "R-03", "R-04"),
    }

    @extend_schema(
        summary="List ICU clinical notes for a stay",
        responses={200: IcuClinicalNoteSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["ICU"],
    )
    def get(self, request, stay_id):
        _ctx, stay = get_authorized_icu_stay(
            request,
            str(stay_id),
            required_permissions=[("FR-ICU", "note", PermissionAction.VIEW)],
        )
        qs = IcuClinicalNote.objects.select_related("author").filter(icu_stay=stay)
        return paginate_queryset(qs, request, IcuClinicalNoteSerializer)

    @extend_schema(
        summary="Create ICU clinical note synchronized with IPD progress notes and EMR",
        request=IcuNoteCreateSerializer,
        responses={201: IcuClinicalNoteSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["ICU"],
    )
    def post(self, request, stay_id):
        ser = IcuNoteCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            create_icu_clinical_note(request, str(stay_id), ser.validated_data),
            request=request,
            status=201,
        )


class IcuStayNursingSummaryView(APIView):
    """Read-only unified ICU + FR-NUR snapshot (vitals, fluid balance, care tasks, MAR, handovers)."""

    permission_classes = [IcuPortalPermission]
    permission_map = {"GET": [("FR-ICU", "stay", PermissionAction.VIEW)]}
    allowed_workspaces_map = {"GET": ICU_READ_WORKSPACES}
    allowed_role_codes_map = {"GET": ("R-01", "R-02", "R-03", "R-04", "R-15")}

    @extend_schema(
        summary="Get unified ICU and inpatient nursing snapshot (FR-NUR integration)",
        responses={200: dict, 401: dict, 403: dict, 404: dict},
        tags=["ICU"],
    )
    def get(self, request, stay_id):
        return api_success(get_icu_stay_nursing_summary(request, str(stay_id)), request=request)


class IcuStayEscalationView(APIView):
    """List or raise clinical ICU escalations."""

    permission_classes = [IcuPortalPermission]
    permission_map = {
        "GET": [("FR-ICU", "escalation", PermissionAction.VIEW)],
        "POST": [("FR-ICU", "escalation", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ICU_READ_WORKSPACES,
        "POST": ("icu", "nursing", "doctor", "ipd", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-15"),
        "POST": ("R-01", "R-03", "R-04"),
    }

    @extend_schema(
        summary="List clinical escalations for an ICU stay",
        responses={200: IcuEscalationEventSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["ICU"],
    )
    def get(self, request, stay_id):
        _ctx, stay = get_authorized_icu_stay(
            request,
            str(stay_id),
            required_permissions=[("FR-ICU", "escalation", PermissionAction.VIEW)],
        )
        qs = IcuEscalationEvent.objects.select_related(
            "raised_by", "acknowledged_by", "resolved_by"
        ).filter(icu_stay=stay)
        return paginate_queryset(qs, request, IcuEscalationEventSerializer)

    @extend_schema(
        summary="Raise an urgent or critical ICU clinical escalation",
        request=IcuEscalationCreateSerializer,
        responses={201: IcuEscalationEventSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["ICU"],
    )
    def post(self, request, stay_id):
        ser = IcuEscalationCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            raise_icu_escalation(request, str(stay_id), ser.validated_data),
            request=request,
            status=201,
        )


class IcuEscalationAcknowledgeView(APIView):
    """Acknowledge an open ICU clinical escalation."""

    permission_classes = [IcuPortalPermission]
    permission_map = {"POST": [("FR-ICU", "escalation", PermissionAction.APPROVE)]}
    allowed_workspaces_map = {"POST": ("icu", "doctor", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03")}

    @extend_schema(
        summary="Acknowledge an open ICU escalation (R-03 / R-01)",
        request=IcuEscalationAcknowledgeSerializer,
        responses={200: IcuEscalationEventSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["ICU"],
    )
    def post(self, request, escalation_id):
        ser = IcuEscalationAcknowledgeSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            decide_icu_escalation(
                request,
                str(escalation_id),
                action="acknowledge",
                validated_data=ser.validated_data,
            ),
            request=request,
        )


class IcuEscalationResolveView(APIView):
    """Resolve an ICU clinical escalation."""

    permission_classes = [IcuPortalPermission]
    permission_map = {"POST": [("FR-ICU", "escalation", PermissionAction.APPROVE)]}
    allowed_workspaces_map = {"POST": ("icu", "doctor", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03")}

    @extend_schema(
        summary="Resolve an open/acknowledged ICU escalation (R-03 / R-01)",
        request=IcuEscalationResolveSerializer,
        responses={200: IcuEscalationEventSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["ICU"],
    )
    def post(self, request, escalation_id):
        ser = IcuEscalationResolveSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            decide_icu_escalation(
                request,
                str(escalation_id),
                action="resolve",
                validated_data=ser.validated_data,
            ),
            request=request,
        )


class IcuStayTransferView(APIView):
    """Within-ICU bed transfer or step-down transfer to IPD general ward."""

    permission_classes = [IcuPortalPermission]
    permission_map = {"POST": [("FR-ICU", "stay", PermissionAction.TRANSFER)]}
    allowed_workspaces_map = {"POST": ("icu", "ipd", "doctor", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03")}

    @extend_schema(
        summary="Transfer ICU patient (within-ICU bed move or step-down to IPD ward)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=IcuTransferSerializer,
        responses={200: IcuStayDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["ICU"],
    )
    def post(self, request, stay_id):
        ser = IcuTransferSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        status_code, data = transfer_icu_stay(
            request,
            str(stay_id),
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(data, request=request, status=status_code)


class IcuStayDischargeView(APIView):
    """Discharge patient directly from ICU, syncing IPD DischargeSummary, EMR note, and Bed cleaning."""

    permission_classes = [IcuPortalPermission]
    permission_map = {"POST": [("FR-ICU", "stay", PermissionAction.RELEASE)]}
    allowed_workspaces_map = {"POST": ("icu", "ipd", "doctor", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03")}

    @extend_schema(
        summary="Discharge patient from ICU (finalizes IPD Admission, DischargeSummary & releases bed for cleaning)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=IcuDischargeSerializer,
        responses={200: IcuStayDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["ICU"],
    )
    def post(self, request, stay_id):
        ser = IcuDischargeSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        status_code, data = discharge_icu_stay(
            request,
            str(stay_id),
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(data, request=request, status=status_code)
