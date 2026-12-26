from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from apps.common.pdf import PdfBinaryRenderer
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction

from .pdf import render_mrd_release_export_pdf
from .permissions import (
    MRD_AUDIT_ROLE_CODES,
    MRD_CORE_ROLE_CODES,
    MRD_READ_ROLE_CODES,
    MRD_READ_WORKSPACES,
    MRD_REQUEST_SUBMIT_ROLE_CODES,
    MRD_REQUEST_SUBMIT_WORKSPACES,
    MRD_STAFF_WORKSPACES,
    MrdPortalPermission,
)
from .serializers import (
    MedicalRecordDetailSerializer,
    MedicalRecordIndexCreateSerializer,
    MedicalRecordIndexSerializer,
    MrdAccessAuditLogSerializer,
    MrdCompletenessCheckCreateSerializer,
    MrdCompletenessCheckSerializer,
    MrdDocumentCreateSerializer,
    MrdDocumentRecordSerializer,
    MrdDocumentUploadSerializer,
    MrdMortuaryClearanceCreateSerializer,
    MrdMortuaryClearanceDecideSerializer,
    MrdMortuaryClearanceSerializer,
    MrdRecordAmendmentCreateSerializer,
    MrdRecordAmendmentSerializer,
    MrdRecordExportSerializer,
    MrdRecordRequestCreateSerializer,
    MrdRecordRequestDecideSerializer,
    MrdRecordRequestReleaseSerializer,
    MrdRecordRequestSerializer,
    MrdRetentionActionSerializer,
    MrdRetentionPolicySerializer,
    MrdRetentionPolicyUpsertSerializer,
)
from .services import (
    classify_record_document,
    create_medical_record_index,
    create_mortuary_clearance,
    create_record_amendment,
    decide_mortuary_clearance,
    decide_mrd_request,
    download_private_document_fail_closed,
    export_released_record,
    get_medical_record_detail,
    list_access_audit_logs_queryset,
    list_medical_records_queryset,
    list_mortuary_clearances_queryset,
    list_mrd_requests_queryset,
    list_record_amendments,
    list_record_documents,
    list_retention_policies,
    manage_record_retention,
    release_mrd_request,
    resolve_mrd_record_department,
    run_record_completeness_check,
    submit_mrd_request,
    upload_scanned_document_fail_closed,
    upsert_retention_policy,
)


class MrdRecordCollectionView(APIView):
    """Search central medical record index or index a canonical patient/encounter/admission chart."""

    permission_classes = [MrdPortalPermission]
    audit_resource_type = "MedicalRecordIndex"
    permission_map = {
        "GET": [("FR-MRD", "record_index", PermissionAction.VIEW)],
        "POST": [("FR-MRD", "record_index", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": MRD_READ_WORKSPACES,
        "POST": MRD_STAFF_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": MRD_READ_ROLE_CODES,
        "POST": MRD_CORE_ROLE_CODES,
    }

    @extend_schema(
        summary="Search central medical record index (FR-MRD)",
        parameters=[
            OpenApiParameter(name="search", required=False, type=str),
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="uhid", required=False, type=str),
            OpenApiParameter(name="encounter_number", required=False, type=str),
            OpenApiParameter(name="admission_number", required=False, type=str),
            OpenApiParameter(name="department_id", required=False, type=str),
            OpenApiParameter(name="record_status", required=False, type=str),
            OpenApiParameter(name="completeness_status", required=False, type=str),
            OpenApiParameter(name="discharge_tracking_status", required=False, type=str),
            OpenApiParameter(name="is_legal_hold", required=False, type=bool),
            OpenApiParameter(name="is_mlc", required=False, type=bool),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: MedicalRecordIndexSerializer(many=True), 401: dict, 403: dict},
        tags=["Medical Records"],
    )
    def get(self, request):
        qs = list_medical_records_queryset(request)
        return paginate_queryset(qs, request, MedicalRecordIndexSerializer)

    @extend_schema(
        summary="Create central medical record index entry (FR-MRD)",
        request=MedicalRecordIndexCreateSerializer,
        responses={
            200: MedicalRecordIndexSerializer,
            201: MedicalRecordIndexSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Medical Records"],
    )
    def post(self, request):
        ser = MedicalRecordIndexCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        record, replayed = create_medical_record_index(request, ser.validated_data)
        return api_success(
            MedicalRecordIndexSerializer(record).data,
            request=request,
            status=200 if replayed else 201,
        )


class MrdRecordDetailView(APIView):
    """Retrieve audited central medical record dossier (patient, merge lineage, clinical, docs)."""

    permission_classes = [MrdPortalPermission]
    audit_resource_type = "MedicalRecordIndex"
    required_permissions = [("FR-MRD", "record_index", PermissionAction.VIEW)]
    allowed_workspaces = MRD_READ_WORKSPACES
    allowed_role_codes = MRD_READ_ROLE_CODES

    @extend_schema(
        summary="Get central medical record dossier (FR-MRD)",
        responses={200: MedicalRecordDetailSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Medical Records"],
    )
    def get_permission_department_id(self, request):
        return resolve_mrd_record_department(request, self.kwargs["record_id"])

    def get(self, request, record_id: str):
        detail = get_medical_record_detail(request, record_id)
        return api_success(MedicalRecordDetailSerializer(detail).data, request=request)


class MrdDocumentCollectionView(APIView):
    """List or classify medical record documents."""

    permission_classes = [MrdPortalPermission]
    audit_resource_type = "MrdDocumentRecord"
    permission_map = {
        "GET": [("FR-MRD", "document", PermissionAction.VIEW)],
        "POST": [("FR-MRD", "document", PermissionAction.CREATE)],
    }
    allowed_workspaces = MRD_STAFF_WORKSPACES
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-15"),
        "POST": MRD_CORE_ROLE_CODES,
    }

    @extend_schema(
        summary="List classified documents for a medical record (FR-MRD)",
        parameters=[
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: MrdDocumentRecordSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["Medical Records"],
    )
    def get(self, request, record_id: str):
        qs = list_record_documents(request, record_id)
        return paginate_queryset(qs, request, MrdDocumentRecordSerializer)

    @extend_schema(
        summary="Classify medical record document or fail-closed DocumentFile link (FR-MRD)",
        request=MrdDocumentCreateSerializer,
        responses={
            200: MrdDocumentRecordSerializer,
            201: MrdDocumentRecordSerializer,
            400: dict,
            403: dict,
            404: dict,
            424: dict,
        },
        tags=["Medical Records"],
    )
    def post(self, request, record_id: str):
        ser = MrdDocumentCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        doc, replayed = classify_record_document(request, record_id, ser.validated_data)
        return api_success(
            MrdDocumentRecordSerializer(doc).data,
            request=request,
            status=200 if replayed else 201,
        )


class MrdDocumentUploadView(APIView):
    """Scanned document upload gated strictly behind Developer A's DocumentFile service."""

    permission_classes = [MrdPortalPermission]
    parser_classes = [MultiPartParser, FormParser]
    audit_resource_type = "MrdDocumentRecord"
    required_permissions = [("FR-MRD", "document", PermissionAction.CREATE)]
    allowed_workspaces = MRD_STAFF_WORKSPACES
    allowed_role_codes = MRD_CORE_ROLE_CODES

    @extend_schema(
        summary="Upload scanned medical record document via DocumentFile service (FR-MRD)",
        request={"multipart/form-data": MrdDocumentUploadSerializer},
        responses={
            201: MrdDocumentRecordSerializer,
            400: dict,
            403: dict,
            404: dict,
            415: dict,
            424: dict,
        },
        tags=["Medical Records"],
    )
    def post(self, request, record_id: str):
        ser = MrdDocumentUploadSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        upload_scanned_document_fail_closed(request, record_id, ser.validated_data)
        return api_success({"status": "uploaded"}, request=request, status=201)


class MrdDocumentDownloadView(APIView):
    """Private document binary download gated by RBAC, audit, and DocumentFile service."""

    permission_classes = [MrdPortalPermission]
    renderer_classes = [JSONRenderer, PdfBinaryRenderer]
    audit_resource_type = "MrdDocumentRecord"
    required_permissions = [("FR-MRD", "document", PermissionAction.VIEW)]
    allowed_workspaces = MRD_STAFF_WORKSPACES
    allowed_role_codes = ("R-01", "R-02", "R-15")

    @extend_schema(
        summary="Download private medical record document via DocumentFile service (FR-MRD)",
        responses={
            (200, "application/pdf"): OpenApiTypes.BINARY,
            401: dict,
            403: dict,
            404: dict,
            424: dict,
        },
        tags=["Medical Records"],
    )
    def get(self, request, document_id: str):
        download_private_document_fail_closed(request, document_id)
        return api_success({"status": "ok"}, request=request)


class MrdCompletenessCheckView(APIView):
    """Evaluate record completeness & inpatient discharge tracking status against EMR/IPD."""

    permission_classes = [MrdPortalPermission]
    audit_resource_type = "MedicalRecordIndex"
    required_permissions = [("FR-MRD", "completeness", PermissionAction.CREATE)]
    allowed_workspaces = MRD_STAFF_WORKSPACES
    allowed_role_codes = MRD_CORE_ROLE_CODES

    @extend_schema(
        summary="Run medical record completeness & discharge tracking check (FR-MRD)",
        request=MrdCompletenessCheckCreateSerializer,
        responses={
            200: MrdCompletenessCheckSerializer,
            201: MrdCompletenessCheckSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Medical Records"],
    )
    def post(self, request, record_id: str):
        ser = MrdCompletenessCheckCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        chk, replayed = run_record_completeness_check(
            request, record_id, ser.validated_data
        )
        return api_success(
            MrdCompletenessCheckSerializer(chk).data,
            request=request,
            status=200 if replayed else 201,
        )


class MrdAmendmentCollectionView(APIView):
    """List or record immutable FR-MRD record amendments."""

    permission_classes = [MrdPortalPermission]
    audit_resource_type = "MrdRecordAmendment"
    permission_map = {
        "GET": [("FR-MRD", "amendment", PermissionAction.VIEW)],
        "POST": [("FR-MRD", "amendment", PermissionAction.CREATE)],
    }
    allowed_workspaces = MRD_STAFF_WORKSPACES
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-15"),
        "POST": MRD_CORE_ROLE_CODES,
    }

    @extend_schema(
        summary="List immutable medical record amendments (FR-MRD)",
        parameters=[
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: MrdRecordAmendmentSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["Medical Records"],
    )
    def get(self, request, record_id: str):
        qs = list_record_amendments(request, record_id)
        return paginate_queryset(qs, request, MrdRecordAmendmentSerializer)

    @extend_schema(
        summary="Record immutable amendment entry on a medical record (FR-MRD)",
        request=MrdRecordAmendmentCreateSerializer,
        responses={
            200: MrdRecordAmendmentSerializer,
            201: MrdRecordAmendmentSerializer,
            400: dict,
            403: dict,
            404: dict,
        },
        tags=["Medical Records"],
    )
    def post(self, request, record_id: str):
        ser = MrdRecordAmendmentCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        amend, replayed = create_record_amendment(
            request, record_id, ser.validated_data
        )
        return api_success(
            MrdRecordAmendmentSerializer(amend).data,
            request=request,
            status=200 if replayed else 201,
        )


class MrdRetentionPolicyCollectionView(APIView):
    """List or configure hospital-approved MRD retention policies."""

    permission_classes = [MrdPortalPermission]
    audit_resource_type = "MrdRetentionPolicy"
    permission_map = {
        "GET": [("FR-MRD", "retention_policy", PermissionAction.VIEW)],
        "POST": [("FR-MRD", "retention_policy", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces = MRD_STAFF_WORKSPACES
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-15"),
        "POST": MRD_CORE_ROLE_CODES,
    }

    @extend_schema(
        summary="List configured MRD retention policies (FR-MRD)",
        parameters=[
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: MrdRetentionPolicySerializer(many=True), 401: dict, 403: dict},
        tags=["Medical Records"],
    )
    def get(self, request):
        qs = list_retention_policies(request)
        return paginate_queryset(qs, request, MrdRetentionPolicySerializer)

    @extend_schema(
        summary="Create or update hospital-configured MRD retention policy (FR-MRD)",
        request=MrdRetentionPolicyUpsertSerializer,
        responses={
            200: MrdRetentionPolicySerializer,
            201: MrdRetentionPolicySerializer,
            400: dict,
            403: dict,
        },
        tags=["Medical Records"],
    )
    def post(self, request):
        ser = MrdRetentionPolicyUpsertSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        policy, existing_or_replay = upsert_retention_policy(request, ser.validated_data)
        return api_success(
            MrdRetentionPolicySerializer(policy).data,
            request=request,
            status=200 if existing_or_replay else 201,
        )


class MrdRecordRetentionActionView(APIView):
    """Assign configured retention policy, manage legal hold, or archive record."""

    permission_classes = [MrdPortalPermission]
    audit_resource_type = "MedicalRecordIndex"
    required_permissions = [("FR-MRD", "record_index", PermissionAction.UPDATE)]
    allowed_workspaces = MRD_STAFF_WORKSPACES
    allowed_role_codes = MRD_CORE_ROLE_CODES

    @extend_schema(
        summary="Assign retention policy, legal hold, or archive a medical record (FR-MRD)",
        request=MrdRetentionActionSerializer,
        responses={200: MedicalRecordIndexSerializer, 400: dict, 403: dict, 404: dict, 409: dict, 422: dict},
        tags=["Medical Records"],
    )
    def post(self, request, record_id: str):
        ser = MrdRetentionActionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        record, _ = manage_record_retention(request, record_id, ser.validated_data)
        return api_success(MedicalRecordIndexSerializer(record).data, request=request)


class MrdRequestCollectionView(APIView):
    """List or submit medical record copy/release requests."""

    permission_classes = [MrdPortalPermission]
    audit_resource_type = "MrdRecordRequest"
    permission_map = {
        "GET": [("FR-MRD", "record_request", PermissionAction.VIEW)],
        "POST": [("FR-MRD", "record_request", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": MRD_READ_WORKSPACES,
        "POST": MRD_REQUEST_SUBMIT_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": MRD_READ_ROLE_CODES,
        "POST": MRD_REQUEST_SUBMIT_ROLE_CODES,
    }

    @extend_schema(
        summary="List medical record release requests (FR-MRD)",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="record_id", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: MrdRecordRequestSerializer(many=True), 401: dict, 403: dict},
        tags=["Medical Records"],
    )
    def get(self, request):
        qs = list_mrd_requests_queryset(request)
        return paginate_queryset(qs, request, MrdRecordRequestSerializer)

    @extend_schema(
        summary="Submit medical record copy/release request (FR-MRD)",
        request=MrdRecordRequestCreateSerializer,
        responses={
            200: MrdRecordRequestSerializer,
            201: MrdRecordRequestSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Medical Records"],
    )
    def post(self, request):
        ser = MrdRecordRequestCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        req_obj, replayed = submit_mrd_request(request, ser.validated_data)
        return api_success(
            MrdRecordRequestSerializer(req_obj).data,
            request=request,
            status=200 if replayed else 201,
        )


class MrdRequestDecideView(APIView):
    """Approve or reject a submitted medical record release request."""

    permission_classes = [MrdPortalPermission]
    audit_resource_type = "MrdRecordRequest"
    required_permissions = [
        ("FR-MRD", "record_request", PermissionAction.APPROVE),
        ("FR-MRD", "record_request", PermissionAction.REJECT),
    ]
    allowed_workspaces = MRD_STAFF_WORKSPACES
    allowed_role_codes = MRD_CORE_ROLE_CODES

    @extend_schema(
        summary="Approve or reject medical record request (FR-MRD)",
        request=MrdRecordRequestDecideSerializer,
        responses={200: MrdRecordRequestSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Medical Records"],
    )
    def post(self, request, request_id: str):
        ser = MrdRecordRequestDecideSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        req_obj, _ = decide_mrd_request(request, request_id, ser.validated_data)
        return api_success(MrdRecordRequestSerializer(req_obj).data, request=request)


class MrdRequestReleaseView(APIView):
    """Authorize release of an approved medical record request."""

    permission_classes = [MrdPortalPermission]
    audit_resource_type = "MrdRecordRequest"
    required_permissions = [("FR-MRD", "record_request", PermissionAction.RELEASE)]
    allowed_workspaces = MRD_STAFF_WORKSPACES
    allowed_role_codes = MRD_CORE_ROLE_CODES

    @extend_schema(
        summary="Authorize medical record release after verification (FR-MRD)",
        request=MrdRecordRequestReleaseSerializer,
        responses={
            200: MrdRecordRequestSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Medical Records"],
    )
    def post(self, request, request_id: str):
        ser = MrdRecordRequestReleaseSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        req_obj, _ = release_mrd_request(request, request_id, ser.validated_data)
        return api_success(MrdRecordRequestSerializer(req_obj).data, request=request)


class MrdRequestExportView(APIView):
    """Export released medical record bundle (JSON or ReportLab PDF)."""

    permission_classes = [MrdPortalPermission]
    renderer_classes = [JSONRenderer, PdfBinaryRenderer]
    audit_resource_type = "MrdRecordRequest"
    required_permissions = [("FR-MRD", "record_index", PermissionAction.EXPORT)]
    allowed_workspaces = MRD_STAFF_WORKSPACES
    allowed_role_codes = MRD_CORE_ROLE_CODES

    @extend_schema(
        summary="Export released medical record bundle as JSON or PDF (FR-MRD)",
        parameters=[
            OpenApiParameter(
                name="export_format",
                required=False,
                type=str,
                enum=["json", "pdf"],
            )
        ],
        responses={
            (200, "application/json"): MrdRecordExportSerializer,
            (200, "application/pdf"): OpenApiTypes.BINARY,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Medical Records"],
    )
    def get(self, request, request_id: str):
        payload = export_released_record(request, request_id)
        fmt = (request.query_params.get("export_format") or "").strip().lower()
        accept_hdr = (request.headers.get("Accept") or "").lower()
        if fmt == "pdf" or "application/pdf" in accept_hdr:
            pdf_bytes = render_mrd_release_export_pdf(payload)
            resp = HttpResponse(pdf_bytes, content_type="application/pdf")
            resp["Content-Disposition"] = (
                f'attachment; filename="{payload["request"].request_number}-release.pdf"'
            )
            resp["Cache-Control"] = "private, no-store"
            return resp
        return api_success(MrdRecordExportSerializer(payload).data, request=request)


class MrdAccessAuditLogListView(APIView):
    """Read-only immutable MRD record access, download, release, and export audit log."""

    permission_classes = [MrdPortalPermission]
    audit_resource_type = "MrdAccessAuditLog"
    required_permissions = [("FR-MRD", "access_audit", PermissionAction.VIEW)]
    allowed_workspaces = MRD_STAFF_WORKSPACES
    allowed_role_codes = MRD_AUDIT_ROLE_CODES

    @extend_schema(
        summary="List immutable MRD access and release audit logs (FR-MRD)",
        parameters=[
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="record_id", required=False, type=str),
            OpenApiParameter(name="access_type", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: MrdAccessAuditLogSerializer(many=True), 401: dict, 403: dict},
        tags=["Medical Records"],
    )
    def get(self, request):
        qs = list_access_audit_logs_queryset(request)
        return paginate_queryset(qs, request, MrdAccessAuditLogSerializer)


class MrdMortuaryClearanceCollectionView(APIView):
    """List or evaluate pre-mortuary MRD clearance contracts for Developer D FR-MOR."""

    permission_classes = [MrdPortalPermission]
    audit_resource_type = "MrdMortuaryClearance"
    permission_map = {
        "GET": [("FR-MRD", "mortuary_clearance", PermissionAction.VIEW)],
        "POST": [("FR-MRD", "mortuary_clearance", PermissionAction.APPROVE)],
    }
    allowed_workspaces = MRD_STAFF_WORKSPACES
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-15"),
        "POST": MRD_CORE_ROLE_CODES,
    }

    @extend_schema(
        summary="List pre-mortuary MRD clearance records (FR-MRD / FR-MOR contract)",
        parameters=[
            OpenApiParameter(name="clearance_status", required=False, type=str),
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: MrdMortuaryClearanceSerializer(many=True), 401: dict, 403: dict},
        tags=["Medical Records"],
    )
    def get(self, request):
        qs = list_mortuary_clearances_queryset(request)
        return paginate_queryset(qs, request, MrdMortuaryClearanceSerializer)

    @extend_schema(
        summary="Evaluate and create pre-mortuary MRD clearance record (FR-MRD / FR-MOR contract)",
        request=MrdMortuaryClearanceCreateSerializer,
        responses={
            200: MrdMortuaryClearanceSerializer,
            201: MrdMortuaryClearanceSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Medical Records"],
    )
    def post(self, request):
        ser = MrdMortuaryClearanceCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        clr, replayed = create_mortuary_clearance(request, ser.validated_data)
        return api_success(
            MrdMortuaryClearanceSerializer(clr).data,
            request=request,
            status=200 if replayed else 201,
        )


class MrdMortuaryClearanceDecideView(APIView):
    """Re-evaluate/clear, block, or revoke a pre-mortuary MRD clearance contract."""

    permission_classes = [MrdPortalPermission]
    audit_resource_type = "MrdMortuaryClearance"
    required_permissions = [("FR-MRD", "mortuary_clearance", PermissionAction.APPROVE)]
    allowed_workspaces = MRD_STAFF_WORKSPACES
    allowed_role_codes = MRD_CORE_ROLE_CODES

    @extend_schema(
        summary="Decide pre-mortuary MRD clearance state (FR-MRD / FR-MOR contract)",
        request=MrdMortuaryClearanceDecideSerializer,
        responses={200: MrdMortuaryClearanceSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Medical Records"],
    )
    def post(self, request, clearance_id: str):
        ser = MrdMortuaryClearanceDecideSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        clr, _ = decide_mortuary_clearance(request, clearance_id, ser.validated_data)
        return api_success(MrdMortuaryClearanceSerializer(clr).data, request=request)
