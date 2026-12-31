from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from apps.common.pdf import PdfBinaryRenderer
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction

from .pdf import render_ipd_discharge_summary_pdf
from .permissions import IpdPortalPermission, ipd_permission_department
from .serializers import (
    AdmissionBedTransferSerializer,
    AdmissionChargeCreateSerializer,
    AdmissionChargeRecordSerializer,
    AdmissionCreateSerializer,
    AdmissionProgressNoteCreateSerializer,
    AdmissionProgressNoteSerializer,
    AdmissionRecommendationInboxSerializer,
    AdmissionSerializer,
    AdmissionTeamAddSerializer,
    AdmissionTeamMemberSerializer,
    CompleteDischargeSerializer,
    DailyBedChargeCreateSerializer,
    InitiateDischargeSerializer,
    InpatientOrderCreateSerializer,
    InpatientOrderSerializer,
    InpatientOrderStatusPatchSerializer,
)
from .services import (
    acknowledge_opd_recommendation,
    add_progress_note,
    add_team_member,
    admit_patient,
    complete_discharge,
    create_inpatient_order,
    get_authorized_admission,
    get_authorized_discharge_pdf_admission,
    initiate_discharge,
    list_admission_charges,
    list_admission_recommendations,
    list_admissions,
    list_inpatient_orders,
    list_progress_notes,
    post_admission_charge,
    post_daily_bed_charge,
    transfer_inpatient_bed,
    update_inpatient_order_status,
)


class AdmissionListCreateView(APIView):
    """List inpatient admissions or admit a patient (`GET,POST /api/v1/ipd/admissions/`)."""

    def get_permission_department_id(self, request):
        if request.method == "GET":
            return ipd_permission_department(
                request, department_id=request.query_params.get("department_id"), use_assigned=True
            )
        data = request.data if isinstance(request.data, dict) else {}
        if data.get("department_id"):
            return ipd_permission_department(request, department_id=data["department_id"])
        if data.get("admission_recommendation_id"):
            return ipd_permission_department(request, recommendation_id=data["admission_recommendation_id"])
        return ipd_permission_department(request, use_assigned=True)


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    permission_map = {
        "GET": [("FR-IPD", "admission", PermissionAction.VIEW)],
        "POST": [("FR-IPD", "admission", PermissionAction.CREATE)],
    }

    @extend_schema(
        summary="List inpatient admissions (FR-IPD)",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="department_id", required=False, type=str),
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="search", required=False, type=str),
        ],
        responses={200: AdmissionSerializer(many=True), 401: dict, 403: dict},
        tags=["IPD"],
    )
    def get(self, request):
        qs = list_admissions(
            request,
            status_filter=request.query_params.get("status"),
            department_id=request.query_params.get("department_id"),
            patient_id=request.query_params.get("patient_id"),
            search=request.query_params.get("search"),
        )
        return paginate_queryset(qs, request, AdmissionSerializer)

    @extend_schema(
        summary="Admit patient from OPD recommendation, ER referral, or direct IPD (FR-IPD)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=AdmissionCreateSerializer,
        responses={
            200: AdmissionSerializer,
            201: AdmissionSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["IPD"],
    )
    def post(self, request):
        ser = AdmissionCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = admit_patient(
            request,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class AdmissionRecommendationInboxView(APIView):
    """List OPD admission recommendations received by the active IPD scope."""

    def get_permission_department_id(self, request):
        return ipd_permission_department(request, use_assigned=True)


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    permission_map = {"GET": [("FR-IPD", "admission", PermissionAction.VIEW)]}

    @extend_schema(
        summary="List incoming OPD admission recommendations for IPD",
        parameters=[OpenApiParameter(name="status", required=False, type=str)],
        responses={200: AdmissionRecommendationInboxSerializer(many=True), 401: dict, 403: dict},
        tags=["IPD"],
    )
    def get(self, request):
        qs = list_admission_recommendations(request, status_filter=request.query_params.get("status"))
        return paginate_queryset(qs, request, AdmissionRecommendationInboxSerializer)


class AdmissionDetailView(APIView):
    """Retrieve full inpatient admission record (`GET /api/v1/ipd/admissions/<id>/`)."""

    def get_permission_department_id(self, request):
        return ipd_permission_department(request, admission_id=self.kwargs.get("admission_id"))


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    required_permissions = [("FR-IPD", "admission", PermissionAction.VIEW)]

    @extend_schema(
        summary="Get inpatient admission details (FR-IPD)",
        responses={200: AdmissionSerializer, 401: dict, 403: dict, 404: dict},
        tags=["IPD"],
    )
    def get(self, request, admission_id: str):
        _ctx, adm = get_authorized_admission(request, admission_id)
        return api_success(AdmissionSerializer(adm).data, request=request)


class AdmissionTeamCollectionView(APIView):
    """Assign treating clinical team member to an active admission."""

    def get_permission_department_id(self, request):
        return ipd_permission_department(request, admission_id=self.kwargs.get("admission_id"))


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    permission_map = {
        "POST": [("FR-IPD", "admission", PermissionAction.UPDATE)],
    }

    @extend_schema(
        summary="Assign treating doctor or ward nurse to an inpatient admission",
        request=AdmissionTeamAddSerializer,
        responses={201: AdmissionTeamMemberSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["IPD"],
    )
    def post(self, request, admission_id: str):
        ser = AdmissionTeamAddSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        member = add_team_member(request, admission_id, ser.validated_data)
        return api_success(AdmissionTeamMemberSerializer(member).data, request=request, status=201)


class AdmissionTransferBedView(APIView):
    """Atomically transfer an inpatient between beds using FR-BED (`POST .../transfer-bed/`)."""

    def get_permission_department_id(self, request):
        return ipd_permission_department(request, admission_id=self.kwargs.get("admission_id"))


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    permission_map = {
        "POST": [("FR-IPD", "admission", PermissionAction.TRANSFER)],
    }
    allowed_workspaces = ("ipd", "doctor", "nursing", "administration")
    allowed_role_codes = ("R-01", "R-03", "R-04")

    @extend_schema(
        summary="Atomically transfer inpatient to another clean bed",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=AdmissionBedTransferSerializer,
        responses={200: AdmissionSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["IPD"],
    )
    def post(self, request, admission_id: str):
        ser = AdmissionBedTransferSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = transfer_inpatient_bed(
            request,
            admission_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class AdmissionProgressNoteCollectionView(APIView):
    """List or record inpatient ward round / nursing progress notes."""

    def get_permission_department_id(self, request):
        return ipd_permission_department(request, admission_id=self.kwargs.get("admission_id"))


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    permission_map = {
        "GET": [("FR-IPD", "admission", PermissionAction.VIEW)],
        "POST": [("FR-IPD", "progress_note", PermissionAction.CREATE)],
    }

    @extend_schema(
        summary="List inpatient progress notes",
        responses={200: AdmissionProgressNoteSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["IPD"],
    )
    def get(self, request, admission_id: str):
        return paginate_queryset(list_progress_notes(request, admission_id), request, AdmissionProgressNoteSerializer)

    @extend_schema(
        summary="Record inpatient clinical/nursing progress note (optionally mirrored to EMR)",
        request=AdmissionProgressNoteCreateSerializer,
        responses={201: AdmissionProgressNoteSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["IPD"],
    )
    def post(self, request, admission_id: str):
        ser = AdmissionProgressNoteCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        note = add_progress_note(request, admission_id, ser.validated_data)
        return api_success(AdmissionProgressNoteSerializer(note).data, request=request, status=201)


class AdmissionOrderCollectionView(APIView):
    """List or place inpatient clinical & specialty orders."""

    def get_permission_department_id(self, request):
        return ipd_permission_department(request, admission_id=self.kwargs.get("admission_id"))


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    permission_map = {
        "GET": [("FR-IPD", "admission", PermissionAction.VIEW)],
        "POST": [("FR-IPD", "order", PermissionAction.CREATE)],
    }
    allowed_workspaces = ("ipd", "doctor", "nursing", "icu", "operation-theatre", "maternity", "administration")
    allowed_role_codes = ("R-01", "R-03", "R-04")

    @extend_schema(
        summary="List inpatient clinical orders",
        responses={200: InpatientOrderSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["IPD"],
    )
    def get(self, request, admission_id: str):
        return paginate_queryset(list_inpatient_orders(request, admission_id), request, InpatientOrderSerializer)

    @extend_schema(
        summary="Place inpatient order (Lab/Radiology/Pharmacy/Nursing/ICU/OT/Maternity)",
        request=InpatientOrderCreateSerializer,
        responses={201: InpatientOrderSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 422: dict},
        tags=["IPD"],
    )
    def post(self, request, admission_id: str):
        ser = InpatientOrderCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        order = create_inpatient_order(request, admission_id, ser.validated_data)
        return api_success(InpatientOrderSerializer(order).data, request=request, status=201)


class InpatientOrderDetailView(APIView):
    """Update inpatient order execution status."""

    def get_permission_department_id(self, request):
        return ipd_permission_department(request, order_id=self.kwargs.get("order_id"))


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    permission_map = {
        "PATCH": [("FR-IPD", "order", PermissionAction.UPDATE)],
    }

    @extend_schema(
        summary="Update inpatient order status",
        request=InpatientOrderStatusPatchSerializer,
        responses={200: InpatientOrderSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["IPD"],
    )
    def patch(self, request, order_id: str):
        ser = InpatientOrderStatusPatchSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        order = update_inpatient_order_status(request, order_id, ser.validated_data)
        return api_success(InpatientOrderSerializer(order).data, request=request)


class AdmissionChargeCollectionView(APIView):
    """List or post approved inpatient service charges."""

    def get_permission_department_id(self, request):
        return ipd_permission_department(request, admission_id=self.kwargs.get("admission_id"))


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    permission_map = {
        "GET": [("FR-IPD", "admission", PermissionAction.VIEW)],
        "POST": [("FR-IPD", "charge", PermissionAction.CREATE)],
    }
    allowed_workspaces = ("ipd", "doctor", "nursing", "billing", "administration")
    allowed_role_codes = ("R-01", "R-03", "R-04", "R-10")

    @extend_schema(
        summary="List inpatient billing charge records",
        responses={200: AdmissionChargeRecordSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["IPD"],
    )
    def get(self, request, admission_id: str):
        return paginate_queryset(list_admission_charges(request, admission_id), request, AdmissionChargeRecordSerializer)

    @extend_schema(
        summary="Post an idempotent approved inpatient billing charge",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=AdmissionChargeCreateSerializer,
        responses={200: AdmissionChargeRecordSerializer, 201: AdmissionChargeRecordSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 422: dict},
        tags=["IPD"],
    )
    def post(self, request, admission_id: str):
        ser = AdmissionChargeCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = post_admission_charge(
            request,
            admission_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class AdmissionDailyBedChargeView(APIView):
    """Post idempotent daily bed charge for an active admission."""

    def get_permission_department_id(self, request):
        return ipd_permission_department(request, admission_id=self.kwargs.get("admission_id"))


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    permission_map = {
        "POST": [("FR-IPD", "charge", PermissionAction.CREATE)],
    }
    allowed_workspaces = ("ipd", "doctor", "nursing", "billing", "administration")
    allowed_role_codes = ("R-01", "R-03", "R-04", "R-10")

    @extend_schema(
        summary="Post idempotent daily bed charge (FR-IPD -> FR-BIL)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=DailyBedChargeCreateSerializer,
        responses={200: AdmissionChargeRecordSerializer, 201: AdmissionChargeRecordSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 422: dict},
        tags=["IPD"],
    )
    def post(self, request, admission_id: str):
        ser = DailyBedChargeCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = post_daily_bed_charge(
            request,
            admission_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class AdmissionInitiateDischargeView(APIView):
    """Initiate discharge readiness workflow (`POST .../initiate-discharge/`)."""

    def get_permission_department_id(self, request):
        return ipd_permission_department(request, admission_id=self.kwargs.get("admission_id"))


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    permission_map = {
        "POST": [("FR-IPD", "admission", PermissionAction.UPDATE)],
    }
    allowed_workspaces = ("ipd", "doctor", "administration")
    allowed_role_codes = ("R-01", "R-03")

    @extend_schema(
        summary="Initiate inpatient discharge workflow",
        request=InitiateDischargeSerializer,
        responses={200: AdmissionSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["IPD"],
    )
    def post(self, request, admission_id: str):
        ser = InitiateDischargeSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        adm = initiate_discharge(request, admission_id, ser.validated_data)
        return api_success(AdmissionSerializer(adm).data, request=request)


class AdmissionCompleteDischargeView(APIView):
    """Finalize authorized discharge, summary, EMR note, and bed cleaning release."""

    def get_permission_department_id(self, request):
        return ipd_permission_department(request, admission_id=self.kwargs.get("admission_id"))


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    permission_map = {
        "POST": [("FR-IPD", "admission", PermissionAction.RELEASE)],
    }
    allowed_workspaces = ("ipd", "doctor", "administration")
    allowed_role_codes = ("R-01", "R-03")

    @extend_schema(
        summary="Complete inpatient discharge, finalize summary, and release bed for cleaning",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=CompleteDischargeSerializer,
        responses={200: AdmissionSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["IPD"],
    )
    def post(self, request, admission_id: str):
        ser = CompleteDischargeSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = complete_discharge(
            request,
            admission_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class AdmissionDischargeSummaryPdfView(APIView):
    """Download A4 Inpatient Discharge Summary PDF."""

    def get_permission_department_id(self, request):
        return ipd_permission_department(request, admission_id=self.kwargs.get("admission_id"))


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    renderer_classes = [PdfBinaryRenderer, JSONRenderer]
    required_permissions = [("FR-IPD", "admission", PermissionAction.VIEW)]

    @extend_schema(
        summary="Download Inpatient Discharge Summary PDF (FR-IPD)",
        parameters=[OpenApiParameter(name="download", required=False, type=bool)],
        responses={(200, "application/pdf"): OpenApiTypes.BINARY, 401: dict, 403: dict, 404: dict},
        tags=["IPD"],
    )
    def get(self, request, admission_id: str):
        adm = get_authorized_discharge_pdf_admission(request, admission_id)
        pdf_bytes = render_ipd_discharge_summary_pdf(adm)
        download = (request.query_params.get("download") or "").strip().lower() in ("1", "true", "yes")
        disp = "attachment" if download else "inline"
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Content-Disposition"] = f'{disp}; filename="{adm.admission_number}-discharge.pdf"'
        resp["Cache-Control"] = "private, no-store"
        return resp


class OpdRecommendationAcknowledgeView(APIView):
    """Acknowledge a pending OPD admission recommendation before bed/admission completion."""

    def get_permission_department_id(self, request):
        return ipd_permission_department(request, recommendation_id=self.kwargs.get("recommendation_id"))


    permission_classes = [IpdPortalPermission]
    audit_module_code = "FR-IPD"
    audit_resource_type = "Admission"
    permission_map = {
        "POST": [("FR-IPD", "admission", PermissionAction.CREATE)],
    }

    @extend_schema(
        summary="Acknowledge pending OPD admission recommendation (FR-OPD -> FR-IPD)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=None,
        responses={200: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["IPD"],
    )
    def post(self, request, recommendation_id: str):
        code, body = acknowledge_opd_recommendation(
            request,
            recommendation_id,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)
