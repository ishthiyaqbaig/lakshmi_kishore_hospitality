from .services import scoped_service_catalog
import uuid

from django.apps import apps as django_apps
from django.db.models import Prefetch, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from apps.common.exceptions import NextCareApiError, api_error
from apps.common.openapi import api_error_schema, api_success_schema
from apps.common.queries import (
    paginate_queryset,
    parse_bool_param,
    parse_ordering_param,
)
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .models import (
    Department,
    DepartmentSpecialization,
    DocumentNumberSequence,
    ServiceCatalog,
    Specialization,
    Tariff,
)
from .serializers import (
    DepartmentCreateSerializer,
    DepartmentPatchSerializer,
    DepartmentSerializer,
    DocumentNumberSequenceCreateSerializer,
    DocumentNumberSequencePatchSerializer,
    DocumentNumberSequenceSerializer,
    HospitalProfilePatchSerializer,
    HospitalProfileSerializer,
    ServiceCatalogCreateSerializer,
    ServiceCatalogPatchSerializer,
    ServiceCatalogSerializer,
    SpecializationCreateSerializer,
    SpecializationPatchSerializer,
    SpecializationSerializer,
    TariffCreateSerializer,
    TariffPatchSerializer,
    TariffResolveSerializer,
    TariffRevisionCreateSerializer,
    TariffSerializer,
)
from .services import (
    active_hospital_for_grant,
    create_department,
    create_document_sequence,
    create_service,
    create_specialization,
    update_specialization,
    create_tariff,
    create_tariff_revision,
    resolve_active_tariff,
    update_department,
    update_document_sequence,
    update_hospital_profile,
    update_service,
    update_tariff,
)


def _get_object_or_404(model, pk, *, resource_name: str):
    queryset = model.objects if hasattr(model, "objects") else model
    instance = queryset.filter(id=pk).first()
    if instance is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message=f"{resource_name} was not found.",
            status_code=404,
        )
    return instance


def _notify_adm_master_changed(
    request,
    *,
    resource_type: str,
    resource_id,
    label: str,
    operation: str,
) -> None:
    if not django_apps.is_installed("apps.notifications"):
        return
    from apps.notifications.services import try_notify_scoped_recipients

    req_id = getattr(request, "request_id", None)
    try_notify_scoped_recipients(
        workspace_slug="administration",
        required_permission=("FR-ADM", "master_data", PermissionAction.VIEW),
        event_type="adm.master_changed",
        event_key=f"adm-{resource_type}-{resource_id}-{operation}-{req_id or uuid.uuid4()}",
        title=f"{label} {operation}",
        message="Administration master configuration was updated.",
        resource_type=resource_type,
        resource_id=resource_id,
        module_code="FR-ADM",
        action_path="/portal/administration",
        correlation_id=req_id,
        created_by=getattr(request, "user", None),
    )


class HospitalProfileView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-ADM", "master_data", PermissionAction.VIEW)],
        "PATCH": [("FR-ADM", "master_data", PermissionAction.CONFIGURE)],
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-16"),
        "PATCH": ("R-01", "R-16"),
    }
    audit_module_code = "FR-ADM"
    audit_resource_type = "HospitalProfile"

    @extend_schema(
        summary="Get active hospital profile",
        responses={200: HospitalProfileSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Administration"],
    )
    def get(self, request):
        try:
            profile = active_hospital_for_grant(
                getattr(request, "active_grant", None)
            )
        except ValidationError:
            return api_error(
                code="RESOURCE_NOT_FOUND",
                message="An active hospital profile is not configured.",
                status_code=404,
                request=request,
            )
        return api_success(HospitalProfileSerializer(profile).data, request=request)

    @extend_schema(
        summary="Update active hospital profile contact and address fields",
        request=HospitalProfilePatchSerializer,
        responses={200: HospitalProfileSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Administration"],
    )
    def patch(self, request):
        try:
            profile = active_hospital_for_grant(
                getattr(request, "active_grant", None)
            )
        except ValidationError:
            return api_error(
                code="RESOURCE_NOT_FOUND",
                message="An active hospital profile is not configured.",
                status_code=404,
                request=request,
            )
        serializer = HospitalProfilePatchSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = update_hospital_profile(
            request=request,
            hospital=profile,
            validated_data=dict(serializer.validated_data),
        )
        _notify_adm_master_changed(
            request,
            resource_type="hospital-profile",
            resource_id=updated.id,
            label="Hospital profile",
            operation="updated",
        )
        return api_success(HospitalProfileSerializer(updated).data, request=request)


class DepartmentListCreateView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-ADM", "departments", PermissionAction.VIEW)],
        "POST": [("FR-ADM", "master_data", PermissionAction.CONFIGURE)],
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-16", "R-05", "R-03", "R-10", "R-12"),
        "POST": ("R-01", "R-16"),
    }
    audit_module_code = "FR-ADM"
    audit_resource_type = "Department"

    @extend_schema(
        summary="List hospital departments",
        responses={200: DepartmentSerializer(many=True), 401: dict, 403: dict},
        tags=["Administration"],
    )
    def get(self, request):
        queryset = Department.objects.filter(hospital=active_hospital_for_grant(request.active_grant)).prefetch_related(
            Prefetch(
                "department_specializations",
                queryset=DepartmentSpecialization.objects.select_related(
                    "specialization"
                ).order_by("specialization__code"),
                to_attr="prefetched_specializations",
            )
        )
        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(code__icontains=search) | Q(name__icontains=search)
            )
        is_clinical = parse_bool_param(request, "is_clinical")
        if is_clinical is not None:
            queryset = queryset.filter(is_clinical=is_clinical)
        allows_appointments = parse_bool_param(request, "allows_appointments")
        if allows_appointments is not None:
            queryset = queryset.filter(allows_appointments=allows_appointments)
        active_only = parse_bool_param(request, "active_only")
        if active_only:
            queryset = queryset.filter(is_active=True)

        ordering = parse_ordering_param(
            request,
            allowed=("code", "-code", "name", "-name"),
            default="code",
        )
        return paginate_queryset(
            queryset.order_by(ordering), request, DepartmentSerializer
        )

    @extend_schema(
        summary="Create hospital department",
        request=DepartmentCreateSerializer,
        responses={201: DepartmentSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Administration"],
    )
    def post(self, request):
        serializer = DepartmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dept = create_department(
            request=request, validated_data=dict(serializer.validated_data)
        )
        _notify_adm_master_changed(
            request,
            resource_type="department",
            resource_id=dept.id,
            label=f"Department {dept.code}",
            operation="created",
        )
        return api_success(
            DepartmentSerializer(dept).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class DepartmentDetailPatchView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-ADM", "master_data", PermissionAction.CONFIGURE)]
    allowed_role_codes = ("R-01", "R-16")
    audit_module_code = "FR-ADM"
    audit_resource_type = "Department"

    @extend_schema(
        summary="Update hospital department",
        request=DepartmentPatchSerializer,
        responses={200: DepartmentSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Administration"],
    )
    def patch(self, request, pk):
        dept = _get_object_or_404(Department.objects.filter(hospital=active_hospital_for_grant(request.active_grant)), pk, resource_name="Department")
        serializer = DepartmentPatchSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = update_department(
            request=request,
            dept=dept,
            validated_data=dict(serializer.validated_data),
        )
        _notify_adm_master_changed(
            request,
            resource_type="department",
            resource_id=updated.id,
            label=f"Department {updated.code}",
            operation="updated",
        )
        return api_success(DepartmentSerializer(updated).data, request=request)


class SpecializationListCreateView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-ADM", "specializations", PermissionAction.VIEW)],
        "POST": [("FR-ADM", "master_data", PermissionAction.CONFIGURE)],
        "PATCH": [("FR-ADM", "master_data", PermissionAction.CONFIGURE)],
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-16", "R-05", "R-03"),
        "POST": ("R-01", "R-16"),
        "PATCH": ("R-01", "R-16"),
    }
    audit_module_code = "FR-ADM"
    audit_resource_type = "Specialization"

    @extend_schema(
        summary="List clinical specializations",
        responses={200: SpecializationSerializer(many=True), 401: dict, 403: dict},
        tags=["Administration"],
    )
    def get(self, request):
        queryset = Specialization.objects.all()
        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(code__icontains=search) | Q(name__icontains=search)
            )
        active_only = parse_bool_param(request, "active_only")
        if active_only:
            queryset = queryset.filter(is_active=True)
        ordering = parse_ordering_param(
            request,
            allowed=("code", "-code", "name", "-name"),
            default="code",
        )
        return paginate_queryset(
            queryset.order_by(ordering), request, SpecializationSerializer
        )

    @extend_schema(
        summary="Create clinical specialization",
        request=SpecializationCreateSerializer,
        responses={201: SpecializationSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Administration"],
    )
    def post(self, request):
        serializer = SpecializationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        spec = create_specialization(
            request=request, validated_data=dict(serializer.validated_data)
        )
        _notify_adm_master_changed(
            request,
            resource_type="specialization",
            resource_id=spec.id,
            label=f"Specialization {spec.code}",
            operation="created",
        )
        return api_success(
            SpecializationSerializer(spec).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(
        summary="Update or activate/deactivate clinical specialization",
        request=SpecializationPatchSerializer,
        responses={200: SpecializationSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Administration"],
    )
    def patch(self, request, pk=None):
        if pk is None:
            return api_error("A specialization id is required.", status_code=status.HTTP_400_BAD_REQUEST, request=request)
        serializer = SpecializationPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            spec = update_specialization(request=request, specialization_id=pk, validated_data=dict(serializer.validated_data))
        except Specialization.DoesNotExist:
            return api_error("Specialization not found.", status_code=status.HTTP_404_NOT_FOUND, request=request)
        _notify_adm_master_changed(request, resource_type="specialization", resource_id=spec.id, label=f"Specialization {spec.code}", operation="updated")
        return api_success(SpecializationSerializer(spec).data, request=request)


class ServiceCatalogListCreateView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-ADM", "service_catalog", PermissionAction.VIEW)],
        "POST": [("FR-ADM", "master_data", PermissionAction.CONFIGURE)],
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-16", "R-10", "R-05", "R-03"),
        "POST": ("R-01", "R-16"),
    }
    audit_module_code = "FR-ADM"
    audit_resource_type = "ServiceCatalog"

    @extend_schema(
        summary="List master service catalog",
        responses={200: ServiceCatalogSerializer(many=True), 401: dict, 403: dict},
        tags=["Administration"],
    )
    def get(self, request):
        queryset = scoped_service_catalog(getattr(request, "active_grant", None)).select_related("department").prefetch_related("departments")
        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(service_code__icontains=search) | Q(name__icontains=search)
            )
        category = (request.query_params.get("service_category") or "").strip()
        if category:
            queryset = queryset.filter(service_category=category)
        dept_id = (request.query_params.get("department_id") or "").strip()
        if dept_id:
            try:
                parsed_dept = uuid.UUID(dept_id)
            except ValueError as exc:
                raise ValidationError(
                    {"department_id": "Must be a valid UUID."}
                ) from exc
            queryset = queryset.filter(Q(department_id=parsed_dept) | Q(departments__id=parsed_dept)).distinct()
        active_only = parse_bool_param(request, "active_only")
        if active_only:
            queryset = queryset.filter(is_active=True)

        ordering = parse_ordering_param(
            request,
            allowed=("service_code", "-service_code", "name", "-name"),
            default="service_code",
        )
        return paginate_queryset(
            queryset.order_by(ordering), request, ServiceCatalogSerializer
        )

    @extend_schema(
        summary="Create master service catalog entry",
        request=ServiceCatalogCreateSerializer,
        responses={201: ServiceCatalogSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Administration"],
    )
    def post(self, request):
        serializer = ServiceCatalogCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        svc = create_service(
            request=request, validated_data=dict(serializer.validated_data)
        )
        _notify_adm_master_changed(
            request,
            resource_type="service_catalog",
            resource_id=svc.id,
            label=f"Service {svc.service_code}",
            operation="created",
        )
        return api_success(
            ServiceCatalogSerializer(svc).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class ServiceCatalogDetailPatchView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-ADM", "master_data", PermissionAction.CONFIGURE)]
    allowed_role_codes = ("R-01", "R-16")
    audit_module_code = "FR-ADM"
    audit_resource_type = "ServiceCatalog"

    @extend_schema(
        summary="Retrieve master service catalog entry",
        responses={200: ServiceCatalogSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Administration"],
    )
    def get(self, request, pk):
        svc = _get_object_or_404(scoped_service_catalog(getattr(request, "active_grant", None)).select_related("department").prefetch_related("departments"), pk, resource_name="ServiceCatalog")
        return api_success(ServiceCatalogSerializer(svc).data, request=request)

    @extend_schema(
        summary="Update master service catalog entry",
        request=ServiceCatalogPatchSerializer,
        responses={200: ServiceCatalogSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Administration"],
    )
    def patch(self, request, pk):
        svc = _get_object_or_404(ServiceCatalog, pk, resource_name="ServiceCatalog")
        serializer = ServiceCatalogPatchSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = update_service(
            request=request,
            svc=svc,
            validated_data=dict(serializer.validated_data),
        )
        _notify_adm_master_changed(
            request,
            resource_type="service_catalog",
            resource_id=updated.id,
            label=f"Service {updated.service_code}",
            operation="updated",
        )
        return api_success(ServiceCatalogSerializer(updated).data, request=request)


class TariffListCreateView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-ADM", "tariff", PermissionAction.VIEW)],
        "POST": [("FR-ADM", "tariff", PermissionAction.CONFIGURE)],
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-10", "R-11", "R-05"),
        "POST": ("R-01",),
    }
    audit_module_code = "FR-ADM"
    audit_resource_type = "Tariff"

    @extend_schema(
        summary="List INR tariffs",
        responses={200: TariffSerializer(many=True), 401: dict, 403: dict},
        tags=["Administration"],
    )
    def get(self, request):
        queryset = Tariff.objects.select_related("service").filter(service__in=scoped_service_catalog(getattr(request, "active_grant", None)))
        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(service__service_code__icontains=search)
        service_code = (request.query_params.get("service_code") or "").strip()
        if service_code:
            queryset = queryset.filter(service__service_code=service_code)
        payer_category = (request.query_params.get("payer_category") or "").strip()
        if payer_category:
            queryset = queryset.filter(payer_category=payer_category)
        active_only = parse_bool_param(request, "active_only")
        if active_only:
            queryset = queryset.filter(is_active=True)

        ordering = parse_ordering_param(
            request,
            allowed=("-effective_from", "effective_from", "unit_price", "-unit_price"),
            default="-effective_from",
        )
        return paginate_queryset(queryset.order_by(ordering), request, TariffSerializer)

    @extend_schema(
        summary="Create INR tariff",
        request=TariffCreateSerializer,
        responses={201: TariffSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Administration"],
    )
    def post(self, request):
        serializer = TariffCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tariff = create_tariff(
            request=request, validated_data=dict(serializer.validated_data)
        )
        _notify_adm_master_changed(
            request,
            resource_type="tariff",
            resource_id=tariff.id,
            label=f"Tariff {tariff.service.service_code}",
            operation="created",
        )
        return api_success(
            TariffSerializer(tariff).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class TariffResolveView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-ADM", "tariff_resolve", PermissionAction.VIEW)]
    allowed_role_codes = ("R-01", "R-10", "R-11")
    audit_module_code = "FR-ADM"
    audit_resource_type = "Tariff"

    @extend_schema(
        summary="Resolve active INR tariff for service code and payer category",
        responses={
            200: TariffResolveSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            422: dict,
        },
        tags=["Administration"],
    )
    def get(self, request):
        service_code = (request.query_params.get("service_code") or "").strip()
        if not service_code:
            raise ValidationError({"service_code": "service_code query param is required."})
        payer_category = (
            request.query_params.get("payer_category") or "SELF_PAY"
        ).strip() or "SELF_PAY"
        raw_at = (request.query_params.get("at") or "").strip()
        lookup_at = None
        if raw_at:
            parsed = parse_datetime(raw_at)
            if parsed is None:
                raise ValidationError({"at": "Must be a valid ISO-8601 datetime."})
            if timezone.is_naive(parsed):
                parsed = timezone.make_aware(parsed, timezone.utc)
            lookup_at = parsed

        tariff = resolve_active_tariff(
            service_code=service_code,
            payer_category=payer_category,
            at=lookup_at,
        )
        return api_success(TariffResolveSerializer(tariff).data, request=request)


class TariffDetailPatchView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-ADM", "tariff", PermissionAction.CONFIGURE)]
    allowed_role_codes = ("R-01",)
    audit_module_code = "FR-ADM"
    audit_resource_type = "Tariff"

    @extend_schema(
        summary="Update INR tariff",
        request=TariffPatchSerializer,
        responses={200: TariffSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Administration"],
    )
    def patch(self, request, pk):
        tariff = _get_object_or_404(Tariff.objects.filter(service__in=scoped_service_catalog(getattr(request, "active_grant", None))), pk, resource_name="Tariff")
        serializer = TariffPatchSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = update_tariff(
            request=request,
            tariff=tariff,
            validated_data=dict(serializer.validated_data),
        )
        _notify_adm_master_changed(
            request,
            resource_type="tariff",
            resource_id=updated.id,
            label=f"Tariff {updated.service.service_code}",
            operation="updated",
        )
        return api_success(TariffSerializer(updated).data, request=request)


class TariffRevisionCreateView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-ADM", "tariff", PermissionAction.CONFIGURE)]
    allowed_role_codes = ("R-01",)
    audit_module_code = "FR-ADM"
    audit_resource_type = "Tariff"

    @extend_schema(
        summary="Schedule a new INR tariff version",
        request=TariffRevisionCreateSerializer,
        responses={201: TariffSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Administration"],
    )
    def post(self, request, pk):
        tariff = _get_object_or_404(Tariff.objects.filter(service__in=scoped_service_catalog(getattr(request, "active_grant", None))), pk, resource_name="Tariff")
        serializer = TariffRevisionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        revision = create_tariff_revision(
            request=request, tariff=tariff, validated_data=dict(serializer.validated_data)
        )
        _notify_adm_master_changed(
            request, resource_type="tariff", resource_id=revision.id,
            label=f"Tariff {revision.service.service_code}", operation="versioned",
        )
        return api_success(TariffSerializer(revision).data, request=request, status=status.HTTP_201_CREATED)


class TariffHistoryView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-ADM", "tariff", PermissionAction.VIEW)]
    allowed_role_codes = ("R-01", "R-10", "R-11", "R-05")
    audit_module_code = "FR-ADM"
    audit_resource_type = "Tariff"

    @extend_schema(
        operation_id="administration_tariff_history_list",
        request=None,
        responses={
            200: api_success_schema("AdministrationTariffHistoryEnvelope", TariffSerializer(many=True)),
            401: api_error_schema(),
            403: api_error_schema(),
            404: api_error_schema(),
        },
        tags=["Administration"],
    )
    def get(self, request, pk):
        tariff = _get_object_or_404(Tariff.objects.filter(service__in=scoped_service_catalog(getattr(request, "active_grant", None))), pk, resource_name="Tariff")
        versions = Tariff.objects.select_related("service").filter(
            service=tariff.service, payer_category=tariff.payer_category
        ).order_by("-effective_from", "-created_at")
        return api_success(TariffSerializer(versions, many=True).data, request=request)


class DocumentSequenceListCreateView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-ADM", "document_sequences", PermissionAction.VIEW)],
        "POST": [("FR-ADM", "document_sequences", PermissionAction.CONFIGURE)],
    }
    allowed_role_codes = ("R-01", "R-16")
    audit_module_code = "FR-ADM"
    audit_resource_type = "DocumentNumberSequence"

    @extend_schema(
        summary="List document number sequences",
        responses={200: DocumentNumberSequenceSerializer(many=True), 401: dict, 403: dict},
        tags=["Administration"],
    )
    def get(self, request):
        queryset = DocumentNumberSequence.objects.all()
        document_type = (request.query_params.get("document_type") or "").strip()
        if document_type:
            queryset = queryset.filter(document_type=document_type)
        financial_year = (request.query_params.get("financial_year") or "").strip()
        if financial_year:
            queryset = queryset.filter(financial_year=financial_year)
        ordering = parse_ordering_param(
            request,
            allowed=("document_type", "-document_type", "financial_year", "-financial_year"),
            default="document_type",
        )
        return paginate_queryset(
            queryset.order_by(ordering, "financial_year"),
            request,
            DocumentNumberSequenceSerializer,
        )

    @extend_schema(
        summary="Create document number sequence",
        request=DocumentNumberSequenceCreateSerializer,
        responses={201: DocumentNumberSequenceSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Administration"],
    )
    def post(self, request):
        serializer = DocumentNumberSequenceCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        seq = create_document_sequence(
            request=request, validated_data=dict(serializer.validated_data)
        )
        _notify_adm_master_changed(
            request,
            resource_type="document_sequence",
            resource_id=seq.id,
            label=f"Sequence {seq.document_type}",
            operation="created",
        )
        return api_success(
            DocumentNumberSequenceSerializer(seq).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class DocumentSequenceDetailPatchView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [
        ("FR-ADM", "document_sequences", PermissionAction.CONFIGURE)
    ]
    allowed_role_codes = ("R-01", "R-16")
    audit_module_code = "FR-ADM"
    audit_resource_type = "DocumentNumberSequence"

    @extend_schema(
        summary="Update document number sequence prefix or padding",
        request=DocumentNumberSequencePatchSerializer,
        responses={
            200: DocumentNumberSequenceSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
        },
        tags=["Administration"],
    )
    def patch(self, request, pk):
        seq = _get_object_or_404(
            DocumentNumberSequence, pk, resource_name="DocumentNumberSequence"
        )
        serializer = DocumentNumberSequencePatchSerializer(
            data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        updated = update_document_sequence(
            request=request,
            seq=seq,
            validated_data=dict(serializer.validated_data),
        )
        _notify_adm_master_changed(
            request,
            resource_type="document_sequence",
            resource_id=updated.id,
            label=f"Sequence {updated.document_type}",
            operation="updated",
        )
        return api_success(
            DocumentNumberSequenceSerializer(updated).data, request=request
        )
