from django.http import HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.views import APIView

from apps.administration.models import ServiceCatalog
from apps.audit.models import AuditOutcome
from apps.billing.access import request_hospital_id
from apps.common.audit import record_audit_event
from apps.common.pdf import PdfBinaryRenderer
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import record_permission_department
from apps.opd.models import Encounter

from .models import Medicine, PharmacyBillingServiceMapping, Prescription
from .pdf import render_prescription_pdf
from .permissions import PrescriptionPortalPermission
from .serializers import (
    MedicineCreateSerializer,
    MedicineSerializer,
    MedicineUpdateSerializer,
    PrescriptionAmendSerializer,
    PrescriptionCancelSerializer,
    PrescriptionCreateSerializer,
    PrescriptionEncounterSummarySerializer,
    PrescriptionFinalizeSerializer,
    PrescriptionSerializer,
    PrescriptionUpdateSerializer,
)
from .services import (
    amend_prescription,
    cancel_prescription,
    create_medicine_record,
    create_prescription,
    finalize_prescription,
    get_authorized_prescription,
    list_doctor_rx_encounters,
    list_medicines_queryset,
    list_prescriptions_queryset,
    update_medicine_record,
    update_prescription,
)


def prescription_read_department(request, prescription_id):
    grant = getattr(getattr(request, "auth", None), "active_grant", None)
    if grant and grant.user_role.role.code == "R-06":
        import uuid
        try:
            pk = uuid.UUID(str(prescription_id))
        except (ValueError, TypeError):
            return None
        department = grant.user_role.department
        if not department:
            return None
        exists = Prescription.objects.filter(id=pk, patient__hospital_id=department.hospital_id,
            department__hospital_id=department.hospital_id,
            encounter__department__hospital_id=department.hospital_id).exists()
        return department.id if exists else None
    return record_permission_department(request, Prescription, prescription_id)


class PharmacyBillingMappingSerializer(serializers.Serializer):
    medicine_id = serializers.UUIDField()
    service_code = serializers.CharField(max_length=60)
    is_active = serializers.BooleanField(required=False, default=True)


class PharmacyBillingMappingView(APIView):
    permission_classes = [PrescriptionPortalPermission]
    permission_map = {
        "GET": [("FR-RX", "medicine", PermissionAction.VIEW)],
        "PUT": [("FR-RX", "medicine", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {"GET": ("administration",), "PUT": ("administration",)}
    allowed_role_codes_map = {"GET": ("R-01",), "PUT": ("R-01",)}
    audit_module_code = "FR-PHM"
    audit_resource_type = "PharmacyBillingServiceMapping"

    @extend_schema(responses={200: dict}, tags=["Pharmacy"])
    def get(self, request):
        hospital_id = request_hospital_id(request)
        mappings = (
            PharmacyBillingServiceMapping.objects.filter(hospital_id=hospital_id)
            .select_related("medicine", "service")
            .order_by("medicine__medicine_code")
        )
        medicine_id = (request.query_params.get("medicine_id") or "").strip()
        if medicine_id:
            mappings = mappings.filter(medicine_id=medicine_id)
        return api_success(
            [
                {
                    "id": str(row.id),
                    "medicine_id": str(row.medicine_id),
                    "medicine_code": row.medicine.medicine_code,
                    "medicine_name": row.medicine.generic_name,
                    "service_code": row.service.service_code,
                    "service_name": row.service.name,
                    "is_active": row.is_active,
                }
                for row in mappings
            ],
            request=request,
        )

    @extend_schema(request=PharmacyBillingMappingSerializer, responses={200: dict, 400: dict, 403: dict, 404: dict}, tags=["Pharmacy"])
    def put(self, request):
        serializer = PharmacyBillingMappingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        hospital_id = request_hospital_id(request)
        values = serializer.validated_data
        service_code = values["service_code"].strip()
        want_active = values["is_active"]
        med_qs = Medicine.objects.filter(id=values["medicine_id"])
        svc_qs = ServiceCatalog.objects.select_related("department").filter(
            service_code=service_code
        )
        if want_active:
            med_qs = med_qs.filter(is_active=True)
            svc_qs = svc_qs.filter(is_active=True)
        medicine = med_qs.first()
        service = svc_qs.first()
        if (
            medicine is None
            or service is None
            or (service.department_id and service.department.hospital_id != hospital_id)
        ):
            from apps.common.exceptions import NextCareApiError

            raise NextCareApiError(
                code="PHARMACY_BILLING_MAPPING_INVALID",
                message="Select an active medicine and an active service in the authorized hospital.",
                status_code=404,
            )
        mapping, _ = PharmacyBillingServiceMapping.objects.update_or_create(
            hospital_id=hospital_id,
            medicine=medicine,
            defaults={
                "service": service,
                "is_active": want_active,
                "configured_by_id": request.user.id,
            },
        )
        record_audit_event(
            request=request,
            actor_user=request.user,
            action="pharmacy.billing_service_mapping.configured",
            module_code="FR-PHM",
            resource_type="PharmacyBillingServiceMapping",
            resource_id=mapping.id,
            after_snapshot={
                "medicine_id": str(medicine.id),
                "service_code": service.service_code,
                "is_active": mapping.is_active,
            },
        )
        return api_success(
            {
                "id": str(mapping.id),
                "medicine_id": str(medicine.id),
                "medicine_code": medicine.medicine_code,
                "service_code": service.service_code,
                "is_active": mapping.is_active,
            },
            request=request,
        )


class MedicineCollectionView(APIView):
    """Search active medicines (`GET /api/v1/prescriptions/medicines/`) or create master (`R-01`)."""

    permission_classes = [PrescriptionPortalPermission]
    audit_module_code = "FR-RX"
    audit_resource_type = "Medicine"
    permission_map = {
        "GET": [("FR-RX", "medicine", PermissionAction.VIEW)],
        "POST": [("FR-RX", "medicine", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": ("doctor", "pharmacy", "administration"),
        "POST": ("administration",),
    }
    allowed_role_codes_map = {
        "GET": ("R-03", "R-06", "R-01"),
        "POST": ("R-01",),
    }

    @extend_schema(
        summary="List/search active medicine master",
        responses={200: MedicineSerializer(many=True), 401: dict, 403: dict},
        tags=["Prescriptions"],
    )
    def get(self, request):
        queryset = list_medicines_queryset(request)
        return paginate_queryset(queryset, request, MedicineSerializer)

    @extend_schema(
        summary="Create medicine master entry (Administrator only)",
        request=MedicineCreateSerializer,
        responses={201: MedicineSerializer, 400: dict, 401: dict, 403: dict, 409: dict},
        tags=["Prescriptions"],
    )
    def post(self, request):
        serializer = MedicineCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = create_medicine_record(request, serializer.validated_data)
        return api_success(payload, request=request, status=201)


class MedicineDetailView(APIView):
    """Update medicine master entry (`PATCH /api/v1/prescriptions/medicines/{medicine_id}/`, R-01 only)."""

    permission_classes = [PrescriptionPortalPermission]
    audit_module_code = "FR-RX"
    audit_resource_type = "Medicine"
    required_permissions = [("FR-RX", "medicine", PermissionAction.CONFIGURE)]
    allowed_workspaces = ("administration",)
    allowed_role_codes = ("R-01",)

    @extend_schema(
        summary="Update medicine master entry (Administrator only)",
        request=MedicineUpdateSerializer,
        responses={200: MedicineSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Prescriptions"],
    )
    def patch(self, request, medicine_id: str):
        serializer = MedicineUpdateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        payload = update_medicine_record(request, medicine_id, serializer.validated_data)
        return api_success(payload, request=request)


class PrescriptionEncounterListView(APIView):
    """Authorized assigned-doctor open Encounters lookup for Prescription UI (`GET /api/v1/prescriptions/encounters/`)."""

    permission_classes = [PrescriptionPortalPermission]
    audit_module_code = "FR-RX"
    audit_resource_type = "Encounter"
    required_permissions = [("FR-RX", "prescription", PermissionAction.VIEW)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)

    @extend_schema(
        summary="List assigned doctor encounters eligible for prescription workflow",
        responses={
            200: PrescriptionEncounterSummarySerializer(many=True),
            401: dict,
            403: dict,
        },
        tags=["Prescriptions"],
    )
    def get(self, request):
        rows = list_doctor_rx_encounters(request)
        serializer = PrescriptionEncounterSummarySerializer(rows, many=True)
        return api_success(serializer.data, request=request)


class PrescriptionCollectionView(APIView):
    """List prescriptions (`R-03`/`R-06`) or create draft (`R-03` only)."""

    permission_classes = [PrescriptionPortalPermission]
    audit_module_code = "FR-RX"
    audit_resource_type = "Prescription"
    permission_map = {
        "GET": [("FR-RX", "prescription", PermissionAction.VIEW)],
        "POST": [("FR-RX", "prescription", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ("doctor", "pharmacy"),
        "POST": ("doctor",),
    }
    allowed_role_codes_map = {
        "GET": ("R-03", "R-06"),
        "POST": ("R-03",),
    }

    def get_permission_department_id(self, request):
        if request.method.upper() == "GET":
            grant = getattr(getattr(request, "auth", None), "active_grant", None)
            assigned = getattr(getattr(grant, "user_role", None), "department_id", None)
            return request.query_params.get("department_id") or assigned
        return record_permission_department(request, Encounter, request.data.get("encounter_id") if hasattr(request.data, "get") else None)

    @extend_schema(
        summary="List prescriptions (assigned doctor own rows; pharmacist finalized/cancelled)",
        responses={200: PrescriptionSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Prescriptions"],
    )
    def get(self, request):
        queryset = list_prescriptions_queryset(request)
        return paginate_queryset(queryset, request, PrescriptionSerializer)

    @extend_schema(
        summary="Create draft prescription for assigned active encounter",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=PrescriptionCreateSerializer,
        responses={
            200: PrescriptionSerializer,
            201: PrescriptionSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Prescriptions"],
    )
    def post(self, request):
        serializer = PrescriptionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = create_prescription(
            request,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class PrescriptionDetailView(APIView):
    """Retrieve prescription detail or update draft prescription (`GET/PATCH /api/v1/prescriptions/{prescription_id}/`)."""

    def get_permission_department_id(self, request):
        if request.method.upper() == "GET":
            return prescription_read_department(request, self.kwargs.get("prescription_id"))
        return record_permission_department(request, Prescription, self.kwargs.get("prescription_id"))

    permission_classes = [PrescriptionPortalPermission]
    audit_module_code = "FR-RX"
    audit_resource_type = "Prescription"
    permission_map = {
        "GET": [("FR-RX", "prescription", PermissionAction.VIEW)],
        "PATCH": [("FR-RX", "prescription", PermissionAction.UPDATE)],
    }
    allowed_workspaces_map = {
        "GET": ("doctor", "pharmacy"),
        "PATCH": ("doctor",),
    }
    allowed_role_codes_map = {
        "GET": ("R-03", "R-06"),
        "PATCH": ("R-03",),
    }

    @extend_schema(
        summary="Retrieve prescription detail",
        responses={200: PrescriptionSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Prescriptions"],
    )
    def get(self, request, prescription_id: str):
        prescription = get_authorized_prescription(request, prescription_id)
        return api_success(PrescriptionSerializer(prescription).data, request=request)

    @extend_schema(
        summary="Update draft prescription",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=PrescriptionUpdateSerializer,
        responses={200: PrescriptionSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Prescriptions"],
    )
    def patch(self, request, prescription_id: str):
        serializer = PrescriptionUpdateSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        result = update_prescription(
            request,
            prescription_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class PrescriptionFinalizeView(APIView):
    """Finalize draft prescription (`POST /api/v1/prescriptions/{prescription_id}/finalize/`)."""

    def get_permission_department_id(self, request):
        return record_permission_department(request, Prescription, self.kwargs.get("prescription_id"))

    permission_classes = [PrescriptionPortalPermission]
    audit_module_code = "FR-RX"
    audit_resource_type = "Prescription"
    required_permissions = [("FR-RX", "prescription", PermissionAction.APPROVE)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)

    @extend_schema(
        summary="Finalize draft prescription (assigned doctor with APPROVE permission)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=PrescriptionFinalizeSerializer,
        responses={200: PrescriptionSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Prescriptions"],
    )
    def post(self, request, prescription_id: str):
        serializer = PrescriptionFinalizeSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        result = finalize_prescription(
            request,
            prescription_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class PrescriptionCancelView(APIView):
    """Cancel prescription with mandatory reason preserving history (`POST /api/v1/prescriptions/{prescription_id}/cancel/`)."""

    def get_permission_department_id(self, request):
        return record_permission_department(request, Prescription, self.kwargs.get("prescription_id"))

    permission_classes = [PrescriptionPortalPermission]
    audit_module_code = "FR-RX"
    audit_resource_type = "Prescription"
    required_permissions = [("FR-RX", "prescription", PermissionAction.CANCEL)]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)

    @extend_schema(
        summary="Cancel prescription with mandatory reason",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=PrescriptionCancelSerializer,
        responses={200: PrescriptionSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Prescriptions"],
    )
    def post(self, request, prescription_id: str):
        serializer = PrescriptionCancelSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        result = cancel_prescription(
            request,
            prescription_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class PrescriptionAmendView(APIView):
    """Amend a finalized prescription cleanly by superseding and creating a linked draft (`POST /api/v1/prescriptions/{prescription_id}/amend/`)."""

    permission_classes = [PrescriptionPortalPermission]
    audit_module_code = "FR-RX"
    audit_resource_type = "Prescription"
    required_permissions = [
        ("FR-RX", "prescription", PermissionAction.CREATE),
        ("FR-RX", "prescription", PermissionAction.CANCEL),
    ]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)

    @extend_schema(
        summary="Amend finalized prescription (creates linked draft and marks original cancelled with lineage)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=PrescriptionAmendSerializer,
        responses={200: PrescriptionSerializer, 201: PrescriptionSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Prescriptions"],
    )
    def post(self, request, prescription_id: str):
        serializer = PrescriptionAmendSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        result = amend_prescription(
            request,
            prescription_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class PrescriptionPdfView(APIView):
    """Render authenticated ReportLab PDF for an authorized prescription."""

    def get_permission_department_id(self, request):
        if request.method.upper() == "GET":
            return prescription_read_department(request, self.kwargs.get("prescription_id"))
        return record_permission_department(request, Prescription, self.kwargs.get("prescription_id"))

    permission_classes = [PrescriptionPortalPermission]
    renderer_classes = [PdfBinaryRenderer]
    audit_module_code = "FR-RX"
    audit_resource_type = "Prescription"
    required_permissions = [("FR-RX", "prescription", PermissionAction.VIEW)]
    allowed_workspaces = ("doctor", "pharmacy")
    allowed_role_codes = ("R-03", "R-06")

    @extend_schema(
        summary="Download or preview ReportLab Prescription PDF",
        responses={(200, "application/pdf"): bytes, 401: dict, 403: dict, 404: dict},
        tags=["Prescriptions"],
    )
    def get(self, request, prescription_id: str):
        prescription = get_authorized_prescription(request, prescription_id)
        pdf_bytes = render_prescription_pdf(prescription, language=request.query_params.get("language", "en"))
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=request.active_grant.user_role.role.code,
            action="prescription.pdf_viewed",
            module_code="FR-RX",
            resource_type="Prescription",
            resource_id=prescription.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "prescription_number": prescription.prescription_number,
                "status": prescription.status,
            },
        )
        download_flag = (request.query_params.get("download") or "").lower() == "true"
        disposition = "attachment" if download_flag else "inline"
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = (
            f'{disposition}; filename="{prescription.prescription_number}.pdf"'
        )
        response["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        response["Pragma"] = "no-cache"
        return response
