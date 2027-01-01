import csv

from django.db.models import Q
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.views import APIView

from apps.common.exceptions import NextCareApiError
from apps.common.queries import paginate_queryset, parse_bool_param
from apps.common.responses import api_success
from apps.hr.models import Employee
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .models import (
    AssemblyStatus,
    CssdInstrument,
    CssdInstrumentCategory,
    CssdInstrumentSet,
    CssdRecall,
    CssdReceipt,
    CssdReturn,
    CycleStatus,
    DecontaminationStatus,
    DecontaminationWorkOrder,
    SetAssemblyPackage,
    SterileDistribution,
    SterilizationBatch,
    SterilizationEquipment,
)
from .serializers import (
    BatchReleaseSerializer,
    CssdInstrumentCategorySerializer,
    CssdInstrumentSerializer,
    CssdInstrumentSetSerializer,
    CssdInstrumentSetUpdateSerializer,
    CssdInstrumentUpdateSerializer,
    CssdRecallAdvanceSerializer,
    CssdRecallCreateSerializer,
    CssdRecallSerializer,
    CssdReceiptSerializer,
    CssdReturnSerializer,
    DecontaminationAdvanceSerializer,
    DecontaminationWorkOrderSerializer,
    SetAssemblyPackageSerializer,
    SterileDistributionAcknowledgeSerializer,
    SterileDistributionSerializer,
    SterilizationBatchCreateSerializer,
    SterilizationBatchSerializer,
    SterilizationCycleAdvanceSerializer,
    SterilizationEquipmentSerializer,
    SterilizationEquipmentUpdateSerializer,
)
from .services import (
    acknowledge_distribution,
    advance_decontamination,
    advance_recall,
    advance_sterilization_cycle,
    assemble_and_package_set,
    create_equipment,
    create_instrument,
    create_instrument_category,
    create_instrument_set,
    create_sterilization_batch,
    distribute_sterile_package,
    expire_package,
    initiate_recall,
    receive_dirty_instruments,
    record_return_and_reprocess,
    release_or_reject_batch,
    resolve_cssd_hospital_id,
    update_equipment,
    update_instrument,
    update_instrument_set,
)

CSSD_WORKSPACES = ("facilities", "administration", "operation-theatre")


def _get_or_404(model_or_qs, pk, *, resource_name: str):
    qs = model_or_qs if hasattr(model_or_qs, "filter") else model_or_qs.objects
    instance = qs.filter(id=pk).first()
    if instance is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message=f"{resource_name} was not found.",
            status_code=404,
        )
    return instance


def _csv_cell(value) -> str:
    text = str(value if value is not None else "")
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{text}"
    return text


def _scope_packages(qs, hospital_id):
    if hospital_id is None:
        return qs
    return qs.filter(
        Q(decontamination_order__isnull=True)
        | Q(decontamination_order__receipt__source_department__hospital_id=hospital_id)
    )


class CssdOverviewView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "CssdOverview"
    permission_map = {
        "GET": [("FR-CSSD", "dashboard", PermissionAction.VIEW)],
    }

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Get CSSD dashboard metrics",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        hospital_id = resolve_cssd_hospital_id(request)
        receipts = CssdReceipt.objects.all()
        decons = DecontaminationWorkOrder.objects.all()
        packages = _scope_packages(SetAssemblyPackage.objects.all(), hospital_id)
        batches = SterilizationBatch.objects.all()
        recalls = CssdRecall.objects.all()
        if hospital_id is not None:
            receipts = receipts.filter(source_department__hospital_id=hospital_id)
            decons = decons.filter(receipt__source_department__hospital_id=hospital_id)
            batches = batches.filter(
                Q(packages__isnull=True)
                | Q(packages__decontamination_order__isnull=True)
                | Q(
                    packages__decontamination_order__receipt__source_department__hospital_id=hospital_id
                )
            ).distinct()
            recalls = recalls.filter(
                Q(batch__packages__isnull=True)
                | Q(batch__packages__decontamination_order__isnull=True)
                | Q(
                    batch__packages__decontamination_order__receipt__source_department__hospital_id=hospital_id
                )
            ).distinct()

        return api_success(
            {
                "dirty_receipts": receipts.count(),
                "pending_decontamination": decons.filter(
                    status__in=[
                        DecontaminationStatus.PENDING,
                        DecontaminationStatus.IN_PROGRESS,
                        DecontaminationStatus.REPROCESSING_REQUIRED,
                    ]
                ).count(),
                "packaged_awaiting_cycle": packages.filter(
                    assembly_status=AssemblyStatus.PACKAGED
                ).count(),
                "active_cycles": batches.filter(
                    cycle_status__in=[CycleStatus.CREATED, CycleStatus.LOADED, CycleStatus.RUNNING]
                ).count(),
                "batches_awaiting_release": batches.filter(
                    cycle_status__in=[CycleStatus.COMPLETED, CycleStatus.MONITORING_PENDING]
                ).count(),
                "failed_batches": batches.filter(
                    cycle_status__in=[CycleStatus.FAILED, CycleStatus.REJECTED]
                ).count(),
                "available_sterile_packages": packages.filter(
                    assembly_status=AssemblyStatus.STERILE_STORED
                ).count(),
                "issued_packages": packages.filter(
                    assembly_status=AssemblyStatus.ISSUED
                ).count(),
                "recalled_or_quarantined": packages.filter(
                    assembly_status__in=[AssemblyStatus.RECALLED, AssemblyStatus.QUARANTINED]
                ).count(),
                "open_recalls": recalls.exclude(status="closed").count(),
            },
            request=request,
        )


class CssdCategoryListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "CssdInstrumentCategory"
    permission_map = {
        "GET": [("FR-CSSD", "master_data", PermissionAction.VIEW)],
        "POST": [("FR-CSSD", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(tags=["FR-CSSD"], summary="List instrument categories", responses=CssdInstrumentCategorySerializer(many=True))
    def get(self, request):
        qs = CssdInstrumentCategory.objects.all()
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(code__icontains=q) | Q(name__icontains=q))
        is_active = parse_bool_param(request, "is_active")
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        return paginate_queryset(qs, request=request, serializer_class=CssdInstrumentCategorySerializer)

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Create instrument category",
        request=CssdInstrumentCategorySerializer,
        responses=CssdInstrumentCategorySerializer,
    )
    def post(self, request):
        serializer = CssdInstrumentCategorySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cat = create_instrument_category(request=request, validated_data=serializer.validated_data)
        return api_success(
            CssdInstrumentCategorySerializer(cat).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class CssdInstrumentListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "CssdInstrument"
    permission_map = {
        "GET": [("FR-CSSD", "master_data", PermissionAction.VIEW)],
        "POST": [("FR-CSSD", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(tags=["FR-CSSD"], summary="List CSSD instruments", responses=CssdInstrumentSerializer(many=True))
    def get(self, request):
        qs = CssdInstrument.objects.select_related("category").all()
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(instrument_code__icontains=q) | Q(name__icontains=q))
        st = (request.query_params.get("processing_status") or "").strip()
        if st:
            qs = qs.filter(processing_status=st)
        is_active = parse_bool_param(request, "is_active")
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        return paginate_queryset(qs, request=request, serializer_class=CssdInstrumentSerializer)

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Create CSSD instrument",
        request=CssdInstrumentSerializer,
        responses=CssdInstrumentSerializer,
    )
    def post(self, request):
        serializer = CssdInstrumentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        inst = create_instrument(request=request, validated_data=serializer.validated_data)
        return api_success(
            CssdInstrumentSerializer(inst).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class CssdInstrumentDetailView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "CssdInstrument"
    permission_map = {
        "GET": [("FR-CSSD", "master_data", PermissionAction.VIEW)],
        "PATCH": [("FR-CSSD", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Retrieve a CSSD instrument",
        responses=CssdInstrumentSerializer,
    )
    def get(self, request, pk):
        inst = _get_or_404(
            CssdInstrument.objects.select_related("category"), pk, resource_name="CssdInstrument"
        )
        return api_success(CssdInstrumentSerializer(inst).data, request=request)

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Update a CSSD instrument",
        request=CssdInstrumentUpdateSerializer,
        responses=CssdInstrumentSerializer,
    )
    def patch(self, request, pk):
        inst = _get_or_404(CssdInstrument, pk, resource_name="CssdInstrument")
        serializer = CssdInstrumentUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = update_instrument(
            request=request, instrument=inst, validated_data=serializer.validated_data
        )
        return api_success(CssdInstrumentSerializer(updated).data, request=request)


class CssdInstrumentSetListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "CssdInstrumentSet"
    permission_map = {
        "GET": [("FR-CSSD", "master_data", PermissionAction.VIEW)],
        "POST": [("FR-CSSD", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(tags=["FR-CSSD"], summary="List instrument sets", responses=CssdInstrumentSetSerializer(many=True))
    def get(self, request):
        qs = CssdInstrumentSet.objects.select_related("category").prefetch_related(
            "items", "items__instrument"
        ).all()
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(set_code__icontains=q) | Q(name__icontains=q))
        is_active = parse_bool_param(request, "is_active")
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        return paginate_queryset(qs, request=request, serializer_class=CssdInstrumentSetSerializer)

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Create instrument set with composition items",
        request=CssdInstrumentSetSerializer,
        responses=CssdInstrumentSetSerializer,
    )
    def post(self, request):
        serializer = CssdInstrumentSetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        items_data = data.pop("items", [])
        iset = create_instrument_set(
            request=request, validated_data=data, items_data=items_data
        )
        return api_success(
            CssdInstrumentSetSerializer(iset).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class CssdInstrumentSetDetailView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "CssdInstrumentSet"
    permission_map = {
        "GET": [("FR-CSSD", "master_data", PermissionAction.VIEW)],
        "PATCH": [("FR-CSSD", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Retrieve an instrument set",
        responses=CssdInstrumentSetSerializer,
    )
    def get(self, request, pk):
        iset = _get_or_404(
            CssdInstrumentSet.objects.select_related("category").prefetch_related(
                "items", "items__instrument"
            ),
            pk,
            resource_name="CssdInstrumentSet",
        )
        return api_success(CssdInstrumentSetSerializer(iset).data, request=request)

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Update an instrument set",
        request=CssdInstrumentSetUpdateSerializer,
        responses=CssdInstrumentSetSerializer,
    )
    def patch(self, request, pk):
        iset = _get_or_404(CssdInstrumentSet, pk, resource_name="CssdInstrumentSet")
        serializer = CssdInstrumentSetUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        items_data = data.pop("items", None)
        updated = update_instrument_set(
            request=request,
            instrument_set=iset,
            validated_data=data,
            items_data=items_data,
        )
        return api_success(CssdInstrumentSetSerializer(updated).data, request=request)


class CssdEquipmentListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "SterilizationEquipment"
    permission_map = {
        "GET": [("FR-CSSD", "master_data", PermissionAction.VIEW)],
        "POST": [("FR-CSSD", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(tags=["FR-CSSD"], summary="List sterilization equipment", responses=SterilizationEquipmentSerializer(many=True))
    def get(self, request):
        qs = SterilizationEquipment.objects.all()
        st = (request.query_params.get("operational_status") or "").strip()
        if st:
            qs = qs.filter(operational_status=st)
        is_active = parse_bool_param(request, "is_active")
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        return paginate_queryset(qs, request=request, serializer_class=SterilizationEquipmentSerializer)

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Register sterilization equipment",
        request=SterilizationEquipmentSerializer,
        responses=SterilizationEquipmentSerializer,
    )
    def post(self, request):
        serializer = SterilizationEquipmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        eq = create_equipment(request=request, validated_data=serializer.validated_data)
        return api_success(
            SterilizationEquipmentSerializer(eq).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class SterilizationEquipmentDetailView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "SterilizationEquipment"
    permission_map = {
        "GET": [("FR-CSSD", "master_data", PermissionAction.VIEW)],
        "PATCH": [("FR-CSSD", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Retrieve sterilization equipment",
        responses=SterilizationEquipmentSerializer,
    )
    def get(self, request, pk):
        eq = _get_or_404(SterilizationEquipment, pk, resource_name="SterilizationEquipment")
        return api_success(SterilizationEquipmentSerializer(eq).data, request=request)

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Update sterilization equipment",
        request=SterilizationEquipmentUpdateSerializer,
        responses=SterilizationEquipmentSerializer,
    )
    def patch(self, request, pk):
        eq = _get_or_404(SterilizationEquipment, pk, resource_name="SterilizationEquipment")
        serializer = SterilizationEquipmentUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = update_equipment(
            request=request, equipment=eq, validated_data=serializer.validated_data
        )
        return api_success(SterilizationEquipmentSerializer(updated).data, request=request)


class CssdReceiptListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "CssdReceipt"
    permission_map = {
        "GET": [("FR-CSSD", "receipt", PermissionAction.VIEW)],
        "POST": [("FR-CSSD", "receipt", PermissionAction.CREATE)],
    }

    @extend_schema(tags=["FR-CSSD"], summary="List dirty instrument receipts", responses=CssdReceiptSerializer(many=True))
    def get(self, request):
        hospital_id = resolve_cssd_hospital_id(request)
        qs = CssdReceipt.objects.select_related(
            "source_department", "instrument_set", "instrument"
        ).all()
        if hospital_id is not None:
            qs = qs.filter(source_department__hospital_id=hospital_id)
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(receipt_code__icontains=q)
                | Q(source_location__icontains=q)
                | Q(instrument_set__name__icontains=q)
                | Q(instrument_set__set_code__icontains=q)
            )
        return paginate_queryset(qs, request=request, serializer_class=CssdReceiptSerializer)

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Receive dirty instruments (idempotent on source_event_id)",
        request=CssdReceiptSerializer,
        responses=CssdReceiptSerializer,
    )
    def post(self, request):
        serializer = CssdReceiptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        receipt, _, created = receive_dirty_instruments(
            request=request, validated_data=serializer.validated_data
        )
        return api_success(
            CssdReceiptSerializer(receipt).data,
            request=request,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class DecontaminationListView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "DecontaminationWorkOrder"
    permission_map = {
        "GET": [("FR-CSSD", "decontamination", PermissionAction.VIEW)],
    }

    @extend_schema(tags=["FR-CSSD"], summary="List decontamination work orders", responses=DecontaminationWorkOrderSerializer(many=True))
    def get(self, request):
        hospital_id = resolve_cssd_hospital_id(request)
        qs = DecontaminationWorkOrder.objects.select_related(
            "receipt", "receipt__instrument_set", "receipt__source_department", "assigned_employee"
        ).all()
        if hospital_id is not None:
            qs = qs.filter(receipt__source_department__hospital_id=hospital_id)
        st = request.query_params.get("status")
        if st:
            qs = qs.filter(status=st)
        return paginate_queryset(qs, request=request, serializer_class=DecontaminationWorkOrderSerializer)


class DecontaminationAdvanceView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "DecontaminationWorkOrder"
    permission_map = {
        "POST": [("FR-CSSD", "decontamination", PermissionAction.UPDATE)],
    }

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Advance decontamination & inspection status",
        request=DecontaminationAdvanceSerializer,
        responses=DecontaminationWorkOrderSerializer,
    )
    def post(self, request, pk):
        order = _get_or_404(
            DecontaminationWorkOrder, pk, resource_name="DecontaminationWorkOrder"
        )
        serializer = DecontaminationAdvanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        emp = (
            _get_or_404(Employee, data["assigned_employee"], resource_name="Employee")
            if data.get("assigned_employee")
            else None
        )
        updated = advance_decontamination(
            request=request,
            order=order,
            to_status=data["status"],
            assigned_employee=emp,
            workstation=data.get("workstation"),
            cleaning_method=data.get("cleaning_method"),
            inspection_notes=data.get("inspection_notes", ""),
            rejection_reason=data.get("rejection_reason", ""),
        )
        return api_success(DecontaminationWorkOrderSerializer(updated).data, request=request)


class SetAssemblyPackageListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "SetAssemblyPackage"
    permission_map = {
        "GET": [("FR-CSSD", "packaging", PermissionAction.VIEW)],
        "POST": [("FR-CSSD", "packaging", PermissionAction.CREATE)],
    }

    @extend_schema(
        tags=["FR-CSSD"],
        summary="List assembled & packaged sets / sterile storage",
        parameters=[OpenApiParameter("assembly_status", str)],
        responses=SetAssemblyPackageSerializer(many=True),
    )
    def get(self, request):
        hospital_id = resolve_cssd_hospital_id(request)
        qs = _scope_packages(
            SetAssemblyPackage.objects.select_related(
                "instrument_set", "decontamination_order__receipt__source_department"
            )
            .prefetch_related("sterilization_batches")
            .all(),
            hospital_id,
        )
        st = request.query_params.get("assembly_status")
        if st:
            qs = qs.filter(assembly_status=st)
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(package_code__icontains=q)
                | Q(instrument_set__set_code__icontains=q)
                | Q(instrument_set__name__icontains=q)
            )
        return paginate_queryset(qs, request=request, serializer_class=SetAssemblyPackageSerializer)

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Assemble and package an instrument set",
        request=SetAssemblyPackageSerializer,
        responses=SetAssemblyPackageSerializer,
    )
    def post(self, request):
        serializer = SetAssemblyPackageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        verified_ids = data.pop("verified_item_ids", None)
        allow_exc = data.pop("allow_incomplete_exception", False)
        pkg = assemble_and_package_set(
            request=request,
            validated_data=data,
            verified_item_ids=verified_ids,
            allow_incomplete_exception=allow_exc,
        )
        return api_success(
            SetAssemblyPackageSerializer(pkg).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class SetAssemblyPackageExpireView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "SetAssemblyPackage"
    permission_map = {
        "POST": [("FR-CSSD", "packaging", PermissionAction.CREATE)],
    }

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Mark an instrument package as expired",
        request=None,
        responses=SetAssemblyPackageSerializer,
    )
    def post(self, request, pk):
        pkg = _get_or_404(SetAssemblyPackage, pk, resource_name="SetAssemblyPackage")
        updated = expire_package(request=request, package=pkg)
        return api_success(SetAssemblyPackageSerializer(updated).data, request=request)


class SterilizationBatchListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "SterilizationBatch"
    permission_map = {
        "GET": [("FR-CSSD", "sterilization", PermissionAction.VIEW)],
        "POST": [("FR-CSSD", "sterilization", PermissionAction.CREATE)],
    }

    @extend_schema(tags=["FR-CSSD"], summary="List sterilization batches", responses=SterilizationBatchSerializer(many=True))
    def get(self, request):
        hospital_id = resolve_cssd_hospital_id(request)
        qs = SterilizationBatch.objects.select_related("equipment", "operator").prefetch_related(
            "packages"
        ).all()
        if hospital_id is not None:
            qs = qs.filter(
                Q(packages__isnull=True)
                | Q(packages__decontamination_order__isnull=True)
                | Q(
                    packages__decontamination_order__receipt__source_department__hospital_id=hospital_id
                )
            ).distinct()
        st = request.query_params.get("cycle_status")
        if st:
            qs = qs.filter(cycle_status=st)
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(batch_code__icontains=q) | Q(equipment__name__icontains=q))
        return paginate_queryset(qs, request=request, serializer_class=SterilizationBatchSerializer)

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Create sterilization cycle batch",
        request=SterilizationBatchCreateSerializer,
        responses=SterilizationBatchSerializer,
    )
    def post(self, request):
        serializer = SterilizationBatchCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        eq = _get_or_404(
            SterilizationEquipment, data["equipment"], resource_name="SterilizationEquipment"
        )
        op = (
            _get_or_404(Employee, data["operator"], resource_name="Employee")
            if data.get("operator")
            else None
        )
        batch = create_sterilization_batch(
            request=request,
            equipment=eq,
            sterilization_method=data["sterilization_method"],
            package_ids=data["package_ids"],
            operator=op,
        )
        return api_success(
            SterilizationBatchSerializer(batch).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class SterilizationCycleAdvanceView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "SterilizationBatch"
    permission_map = {
        "POST": [("FR-CSSD", "sterilization", PermissionAction.UPDATE)],
    }

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Advance sterilization cycle and record monitoring evidence",
        request=SterilizationCycleAdvanceSerializer,
        responses=SterilizationBatchSerializer,
    )
    def post(self, request, pk):
        batch = _get_or_404(SterilizationBatch, pk, resource_name="SterilizationBatch")
        serializer = SterilizationCycleAdvanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        updated = advance_sterilization_cycle(
            request=request,
            batch=batch,
            cycle_status=data["cycle_status"],
            physical_params_ok=data.get("physical_params_ok"),
            chemical_indicator_result=data.get("chemical_indicator_result"),
            biological_indicator_result=data.get("biological_indicator_result"),
            monitoring_notes=data.get("monitoring_notes", ""),
        )
        return api_success(SterilizationBatchSerializer(updated).data, request=request)


class SterilizationBatchReleaseView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "SterilizationBatch"
    permission_map = {
        "POST": [("FR-CSSD", "sterilization", PermissionAction.RELEASE)],
    }

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Release or reject a sterilization batch",
        request=BatchReleaseSerializer,
        responses=SterilizationBatchSerializer,
    )
    def post(self, request, pk):
        batch = _get_or_404(SterilizationBatch, pk, resource_name="SterilizationBatch")
        serializer = BatchReleaseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        updated = release_or_reject_batch(
            request=request,
            batch=batch,
            decision=data["decision"],
            remarks=data.get("remarks", ""),
            rejection_reason=data.get("rejection_reason", ""),
        )
        return api_success(SterilizationBatchSerializer(updated).data, request=request)


class SterileDistributionListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "SterileDistribution"
    permission_map = {
        "GET": [("FR-CSSD", "distribution", PermissionAction.VIEW)],
        "POST": [("FR-CSSD", "distribution", PermissionAction.CREATE)],
    }

    @extend_schema(tags=["FR-CSSD"], summary="List sterile distributions", responses=SterileDistributionSerializer(many=True))
    def get(self, request):
        hospital_id = resolve_cssd_hospital_id(request)
        qs = SterileDistribution.objects.select_related(
            "package", "batch", "destination_department", "issued_by", "received_by"
        ).all()
        if hospital_id is not None:
            qs = qs.filter(destination_department__hospital_id=hospital_id)
        ack = parse_bool_param(request, "acknowledged")
        if ack is True:
            qs = qs.filter(acknowledged_at__isnull=False)
        elif ack is False:
            qs = qs.filter(acknowledged_at__isnull=True)
        return paginate_queryset(qs, request=request, serializer_class=SterileDistributionSerializer)

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Issue a released sterile package to a department",
        request=SterileDistributionSerializer,
        responses=SterileDistributionSerializer,
    )
    def post(self, request):
        serializer = SterileDistributionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dist = distribute_sterile_package(request=request, validated_data=serializer.validated_data)
        return api_success(
            SterileDistributionSerializer(dist).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class SterileDistributionAcknowledgeView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "SterileDistribution"
    permission_map = {
        "POST": [("FR-CSSD", "distribution", PermissionAction.CREATE)],
    }

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Acknowledge receipt of an issued sterile package",
        request=SterileDistributionAcknowledgeSerializer,
        responses=SterileDistributionSerializer,
    )
    def post(self, request, pk):
        dist = _get_or_404(SterileDistribution, pk, resource_name="SterileDistribution")
        serializer = SterileDistributionAcknowledgeSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        emp = (
            _get_or_404(Employee, data["received_by"], resource_name="Employee")
            if data.get("received_by")
            else None
        )
        updated = acknowledge_distribution(
            request=request,
            distribution=dist,
            received_by=emp,
            remarks=data.get("remarks", ""),
        )
        return api_success(SterileDistributionSerializer(updated).data, request=request)


class CssdReturnListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "CssdReturn"
    permission_map = {
        "GET": [("FR-CSSD", "distribution", PermissionAction.VIEW)],
        "POST": [("FR-CSSD", "distribution", PermissionAction.CREATE)],
    }

    @extend_schema(tags=["FR-CSSD"], summary="List CSSD returns", responses=CssdReturnSerializer(many=True))
    def get(self, request):
        hospital_id = resolve_cssd_hospital_id(request)
        qs = CssdReturn.objects.select_related("package", "returning_department").all()
        if hospital_id is not None:
            qs = qs.filter(returning_department__hospital_id=hospital_id)
        return paginate_queryset(qs, request=request, serializer_class=CssdReturnSerializer)

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Record returned sterile package and optionally trigger reprocessing",
        request=CssdReturnSerializer,
        responses=CssdReturnSerializer,
    )
    def post(self, request):
        serializer = CssdReturnSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ret = record_return_and_reprocess(request=request, validated_data=serializer.validated_data)
        return api_success(
            CssdReturnSerializer(ret).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class CssdRecallListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "CssdRecall"
    permission_map = {
        "GET": [("FR-CSSD", "recall", PermissionAction.VIEW)],
        "POST": [("FR-CSSD", "recall", PermissionAction.APPROVE)],
    }

    @extend_schema(tags=["FR-CSSD"], summary="List sterilization batch recalls", responses=CssdRecallSerializer(many=True))
    def get(self, request):
        hospital_id = resolve_cssd_hospital_id(request)
        qs = CssdRecall.objects.select_related("batch").all()
        if hospital_id is not None:
            qs = qs.filter(
                Q(batch__packages__isnull=True)
                | Q(batch__packages__decontamination_order__isnull=True)
                | Q(
                    batch__packages__decontamination_order__receipt__source_department__hospital_id=hospital_id
                )
            ).distinct()
        st = (request.query_params.get("status") or "").strip()
        if st:
            qs = qs.filter(status=st)
        return paginate_queryset(qs, request=request, serializer_class=CssdRecallSerializer)

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Initiate a sterilization batch recall",
        request=CssdRecallCreateSerializer,
        responses=CssdRecallSerializer,
    )
    def post(self, request):
        serializer = CssdRecallCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        batch = _get_or_404(SterilizationBatch, data["batch"], resource_name="SterilizationBatch")
        recall = initiate_recall(request=request, batch=batch, reason=data["reason"])
        return api_success(
            CssdRecallSerializer(recall).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class CssdRecallAdvanceView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "CssdRecall"
    permission_map = {
        "POST": [("FR-CSSD", "recall", PermissionAction.APPROVE)],
    }

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Advance recall disposition status",
        request=CssdRecallAdvanceSerializer,
        responses=CssdRecallSerializer,
    )
    def post(self, request, pk):
        recall = _get_or_404(CssdRecall, pk, resource_name="CssdRecall")
        serializer = CssdRecallAdvanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        updated = advance_recall(
            request=request,
            recall=recall,
            status=data["status"],
            disposition_notes=data.get("disposition_notes", ""),
        )
        return api_success(CssdRecallSerializer(updated).data, request=request)


class CssdTraceabilityView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "CssdTraceability"
    permission_map = {
        "GET": [("FR-CSSD", "traceability", PermissionAction.VIEW)],
    }

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Trace package, batch, distribution, and recall lineage",
        parameters=[OpenApiParameter("q", str, description="Package code or Batch code")],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        hospital_id = resolve_cssd_hospital_id(request)
        q = (request.query_params.get("q") or "").strip()
        pkgs = _scope_packages(
            SetAssemblyPackage.objects.select_related(
                "instrument_set",
                "decontamination_order",
                "decontamination_order__receipt",
            ).prefetch_related(
                "sterilization_batches",
                "sterilization_batches__recalls",
                "distributions",
                "distributions__destination_department",
                "returns",
                "returns__returning_department",
            ),
            hospital_id,
        )
        if q:
            pkgs = pkgs.filter(
                Q(package_code__icontains=q)
                | Q(sterilization_batches__batch_code__icontains=q)
                | Q(instrument_set__set_code__icontains=q)
                | Q(instrument_set__name__icontains=q)
                | Q(decontamination_order__receipt__receipt_code__icontains=q)
            ).distinct()
        results = []
        for p in pkgs[:50]:
            batches = []
            recalls = []
            for b in p.sterilization_batches.all():
                batches.append(
                    {
                        "batch_code": b.batch_code,
                        "sterilization_method": b.sterilization_method,
                        "cycle_status": b.cycle_status,
                        "physical_params_ok": b.physical_params_ok,
                        "chemical_indicator_result": b.chemical_indicator_result,
                        "biological_indicator_result": b.biological_indicator_result,
                        "released_at": b.released_at,
                    }
                )
                for rec in b.recalls.all():
                    recalls.append(
                        {
                            "recall_code": rec.recall_code,
                            "status": rec.status,
                            "reason": rec.reason,
                            "initiated_at": rec.initiated_at,
                        }
                    )
            dists = [
                {
                    "distribution_code": d.distribution_code,
                    "destination_department__name": d.destination_department.name,
                    "issued_at": d.issued_at,
                    "acknowledged_at": d.acknowledged_at,
                }
                for d in p.distributions.all()
            ]
            rets = [
                {
                    "return_code": r.return_code,
                    "returning_department__name": r.returning_department.name,
                    "return_condition": r.return_condition,
                    "returned_at": r.returned_at,
                    "reprocessing_triggered": r.reprocessing_triggered,
                }
                for r in p.returns.all()
            ]
            results.append(
                {
                    "package_code": p.package_code,
                    "instrument_set": p.instrument_set.name,
                    "assembly_status": p.assembly_status,
                    "expiry_date": p.expiry_date,
                    "receipt_code": (
                        p.decontamination_order.receipt.receipt_code
                        if p.decontamination_order
                        else None
                    ),
                    "decontamination_order": (
                        {
                            "order_code": p.decontamination_order.order_code,
                            "status": p.decontamination_order.status,
                            "workstation": p.decontamination_order.workstation,
                            "completed_at": p.decontamination_order.completed_at,
                        }
                        if p.decontamination_order
                        else None
                    ),
                    "batches": batches,
                    "distributions": dists,
                    "returns": rets,
                    "recalls": recalls,
                }
            )
        return api_success(results, request=request)


class CssdReportExportView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = CSSD_WORKSPACES
    audit_module_code = "FR-CSSD"
    audit_resource_type = "CssdReport"
    permission_map = {
        "GET": [("FR-CSSD", "traceability", PermissionAction.VIEW)],
    }

    @extend_schema(
        tags=["FR-CSSD"],
        summary="Export sterilization batches report (CSV)",
        responses={200: OpenApiTypes.BINARY},
    )
    def get(self, request):
        hospital_id = resolve_cssd_hospital_id(request)
        qs = SterilizationBatch.objects.select_related("equipment").all()
        if hospital_id is not None:
            qs = qs.filter(
                Q(packages__isnull=True)
                | Q(packages__decontamination_order__isnull=True)
                | Q(
                    packages__decontamination_order__receipt__source_department__hospital_id=hospital_id
                )
            ).distinct()
        resp = HttpResponse(content_type="text/csv")
        resp["Content-Disposition"] = 'attachment; filename="cssd_sterilization_batches.csv"'
        writer = csv.writer(resp)
        writer.writerow(
            [
                "Batch Code",
                "Equipment",
                "Method",
                "Cycle Status",
                "Physical OK",
                "Chemical Indicator",
                "Biological Indicator",
                "Released At",
            ]
        )
        for b in qs:
            writer.writerow(
                [
                    _csv_cell(b.batch_code),
                    _csv_cell(b.equipment.name),
                    _csv_cell(b.sterilization_method),
                    _csv_cell(b.cycle_status),
                    b.physical_params_ok,
                    _csv_cell(b.chemical_indicator_result),
                    _csv_cell(b.biological_indicator_result),
                    b.released_at.isoformat() if b.released_at else "",
                ]
            )
        return resp
