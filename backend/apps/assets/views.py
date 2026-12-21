from django.db.models import Prefetch, Q
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.views import APIView

from apps.administration.models import HospitalProfile
from apps.administration.services import allocate_sequence_number
from apps.common.exceptions import NextCareApiError
from apps.common.queries import paginate_queryset, parse_bool_param
from apps.common.responses import api_success
from apps.iam.models import PermissionAction, RolePermission, ScopeType, UserRole
from apps.iam.permissions import PortalPermission
from apps.iam.services import has_scoped_permission

from .models import (
    Asset,
    AssetCategory,
    AssetDisposalRecord,
    AssetStatus,
    AssetTransfer,
    AssetVerification,
    AssetVerificationResult,
    BreakdownRecord,
    CalibrationRecord,
    MaintenancePlan,
    MaintenanceWorkOrder,
    WarrantyAmcContract,
)
from .serializers import (
    AssetAllocateSerializer,
    AssetAllocationSerializer,
    AssetCategorySerializer,
    AssetDisposalRecordSerializer,
    AssetDisposalRejectSerializer,
    AssetSerializer,
    AssetStatusHistorySerializer,
    AssetStatusTransitionSerializer,
    AssetTransferSerializer,
    AssetUpdateSerializer,
    AssetVerificationResultSerializer,
    AssetVerificationSerializer,
    BreakdownCreateSerializer,
    BreakdownRecordSerializer,
    CalibrationRecordSerializer,
    MaintenancePlanSerializer,
    MaintenanceWorkOrderSerializer,
    WarrantyAmcContractSerializer,
    WarrantyAmcContractUpdateSerializer,
    WorkOrderCloseSerializer,
)
from .services import (
    active_hospital_user_ids,
    allocate_asset,
    approve_asset_disposal,
    approve_asset_transfer,
    assert_employee_hospital_scope,
    asset_belongs_to_hospital,
    build_asset_dashboard_summary,
    calculate_depreciation_preview,
    close_work_order,
    export_asset_register_csv,
    full_clean_drf,
    generate_due_preventive_work_orders,
    is_multi_hospital_deployment,
    receive_asset_transfer,
    record_calibration,
    register_asset,
    reject_asset_disposal,
    reject_asset_transfer,
    report_breakdown,
    transition_asset_status,
    unallocated_asset_hospital_q,
    update_asset,
    update_contract,
)


def _get_or_404(model_or_qs, pk, label: str = "Record"):
    qs = model_or_qs if hasattr(model_or_qs, "filter") else model_or_qs.objects
    obj = qs.filter(pk=pk).first()
    if obj is None:
        raise NotFound(f"{label} not found.")
    return obj


def _has_ast_perm(request, resource: str, action: str) -> bool:
    grant = getattr(request, "active_grant", None)
    return has_scoped_permission(
        user=request.user,
        grant=grant,
        module_code="FR-AST",
        resource_code=resource,
        action=action,
        department_id=getattr(getattr(grant, "user_role", None), "department_id", None),
    )


def _resolve_ast_scope(request, resource: str, action: str):
    """Return (scoped_department_id, scoped_hospital_id); fail closed on ambiguous scope."""
    grant = getattr(request, "active_grant", None)
    if grant is None:
        raise PermissionDenied("Active workspace grant is required.")
    user_role = grant.user_role
    grant_dept = user_role.department

    if grant_dept is not None:
        if not HospitalProfile.objects.filter(id=grant_dept.hospital_id, is_active=True).exists():
            raise PermissionDenied("Active hospital-linked department is required.")
        hospital_id = grant_dept.hospital_id
    else:
        active_hospital_ids = list(
            HospitalProfile.objects.filter(is_active=True)
            .order_by("created_at")
            .values_list("id", flat=True)[:2]
        )
        if len(active_hospital_ids) != 1:
            raise PermissionDenied(
                "Hospital scope could not be resolved; a hospital-linked department is required."
            )
        hospital_id = active_hospital_ids[0]

    scopes = set(
        RolePermission.objects.filter(
            role=user_role.role,
            permission__module_code="FR-AST",
            permission__resource_code=resource,
            permission__action=action,
        ).values_list("scope_type", flat=True)
    )
    if ScopeType.HOSPITAL in scopes:
        return None, hospital_id
    if ScopeType.DEPARTMENT in scopes:
        if grant_dept is None:
            raise PermissionDenied(
                "Department-scoped AST role requires an assigned department on the grant."
            )
        return grant_dept.id, hospital_id
    raise PermissionDenied("Required FR-AST permission scope is not granted.")


def _scoped_assets_qs(request, resource: str = "asset", action: str = PermissionAction.VIEW):
    dept_id, hosp_id = _resolve_ast_scope(request, resource, action)
    qs = Asset.objects.select_related(
        "category", "current_department", "responsible_employee"
    ).prefetch_related(
        Prefetch(
            "calibrations",
            queryset=CalibrationRecord.objects.order_by("-calibration_date", "-created_at"),
        )
    )
    if dept_id is not None:
        qs = qs.filter(current_department_id=dept_id)
    elif hosp_id is not None:
        qs = qs.filter(unallocated_asset_hospital_q(hosp_id))
    return qs


def _assert_asset_in_scope(request, asset: Asset, resource: str, action: str) -> None:
    dept_id, hosp_id = _resolve_ast_scope(request, resource, action)
    if dept_id is not None and asset.current_department_id != dept_id:
        raise PermissionDenied("Asset is outside your assigned department scope.")
    if hosp_id is not None and not asset_belongs_to_hospital(asset, hosp_id):
        raise PermissionDenied("Asset belongs to a different hospital.")


def _verification_hospital_q(hosp_id) -> Q:
    if not is_multi_hospital_deployment():
        return Q(department__hospital_id=hosp_id) | Q(department__isnull=True)
    hosp_users = active_hospital_user_ids(hosp_id)
    return Q(department__hospital_id=hosp_id) | Q(
        department__isnull=True,
        verified_by_id__in=hosp_users,
    ) | Q(
        department__isnull=True,
        verified_by_id__isnull=True,
        created_by_id__in=hosp_users,
    )


def _assert_verification_in_scope(
    request, verification: AssetVerification, resource: str, action: str
) -> None:
    dept_id, hosp_id = _resolve_ast_scope(request, resource, action)
    if dept_id is not None and verification.department_id != dept_id:
        raise PermissionDenied("Verification belongs to a different department.")
    if verification.department is not None:
        if hosp_id is not None and verification.department.hospital_id != hosp_id:
            raise PermissionDenied("Verification belongs to a different hospital.")
        return
    if hosp_id is not None and is_multi_hospital_deployment():
        owner_id = verification.verified_by_id or verification.created_by_id
        if not owner_id or not active_hospital_user_ids(hosp_id).filter(user_id=owner_id).exists():
            raise PermissionDenied("Department-less verification belongs to a different hospital.")


class AssetOverviewView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration", "finance"]
    audit_module_code = "FR-AST"
    audit_resource_type = "AssetDashboard"
    permission_map = {"GET": [("FR-AST", "asset", PermissionAction.VIEW)]}

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(responses={200: OpenApiTypes.OBJECT}, tags=["Assets (FR-AST)"])
    def get(self, request):
        dept_id, hosp_id = _resolve_ast_scope(request, "asset", PermissionAction.VIEW)
        return api_success(
            build_asset_dashboard_summary(department_id=dept_id, hospital_id=hosp_id),
            request=request,
        )


class AssetCategoryListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "AssetCategory"
    permission_map = {
        "GET": [("FR-AST", "master_data", PermissionAction.VIEW)],
        "POST": [("FR-AST", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(responses={200: AssetCategorySerializer(many=True)}, tags=["Assets (FR-AST)"])
    def get(self, request):
        qs = AssetCategory.objects.all()
        active = parse_bool_param(request, "is_active")
        if active is not None:
            qs = qs.filter(is_active=active)
        return paginate_queryset(qs, request=request, serializer_class=AssetCategorySerializer)

    @extend_schema(
        request=AssetCategorySerializer,
        responses={201: AssetCategorySerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request):
        ser = AssetCategorySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        instance = AssetCategory(
            **ser.validated_data,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        full_clean_drf(instance)
        instance.save()
        return api_success(
            AssetCategorySerializer(instance).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class AssetListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration", "finance"]
    audit_module_code = "FR-AST"
    audit_resource_type = "Asset"
    permission_map = {
        "GET": [("FR-AST", "asset", PermissionAction.VIEW)],
        "POST": [("FR-AST", "asset", PermissionAction.CREATE)],
    }

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        parameters=[
            OpenApiParameter("search", OpenApiTypes.STR),
            OpenApiParameter("category_id", OpenApiTypes.UUID),
            OpenApiParameter("department_id", OpenApiTypes.UUID),
            OpenApiParameter("operational_status", OpenApiTypes.STR),
        ],
        responses={200: AssetSerializer(many=True)},
        tags=["Assets (FR-AST)"],
    )
    def get(self, request):
        qs = _scoped_assets_qs(request, "asset", PermissionAction.VIEW)
        q = request.query_params.get("search")
        if q:
            qs = qs.filter(
                Q(asset_code__icontains=q)
                | Q(asset_tag_number__icontains=q)
                | Q(serial_number__icontains=q)
                | Q(barcode_value__icontains=q)
                | Q(name__icontains=q)
            )
        cat_id = request.query_params.get("category_id")
        if cat_id:
            qs = qs.filter(category_id=cat_id)
        dept_id = request.query_params.get("department_id")
        if dept_id:
            qs = qs.filter(current_department_id=dept_id)
        op_status = request.query_params.get("operational_status")
        if op_status:
            qs = qs.filter(operational_status=op_status)
        return paginate_queryset(qs, request=request, serializer_class=AssetSerializer)

    @extend_schema(request=AssetSerializer, responses={201: AssetSerializer}, tags=["Assets (FR-AST)"])
    def post(self, request):
        ser = AssetSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        dept_id, hosp_id = _resolve_ast_scope(request, "asset", PermissionAction.CREATE)
        target_dept = ser.validated_data.get("current_department")
        if dept_id is not None and (target_dept is None or target_dept.id != dept_id):
            raise PermissionDenied("Department-scoped users may only register assets in their department.")
        if hosp_id is not None and target_dept is not None and target_dept.hospital_id != hosp_id:
            raise PermissionDenied("Target department belongs to a different hospital.")
        if (
            target_dept is None
            and hosp_id is not None
            and is_multi_hospital_deployment()
            and UserRole.objects.filter(
                user=request.user, is_active=True, department__isnull=False
            )
            .exclude(department__hospital_id=hosp_id)
            .exists()
        ):
            raise PermissionDenied(
                "An initial department is required when registering an asset from a multi-hospital account."
            )
        assert_employee_hospital_scope(
            hosp_id,
            ser.validated_data.get("responsible_employee"),
            label="Responsible employee",
        )
        asset = register_asset(
            validated_data=ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(
            AssetSerializer(asset).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class AssetDetailView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration", "finance"]
    allowed_workspaces_map = {
        "GET": ["facilities", "administration", "finance"],
        "PATCH": ["facilities", "administration"],
    }
    audit_module_code = "FR-AST"
    audit_resource_type = "Asset"
    permission_map = {
        "GET": [("FR-AST", "asset", PermissionAction.VIEW)],
        "PATCH": [("FR-AST", "asset", PermissionAction.UPDATE)],
    }

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(responses={200: OpenApiTypes.OBJECT}, tags=["Assets (FR-AST)"])
    def get(self, request, asset_id):
        asset = _get_or_404(
            Asset.objects.select_related("category", "current_department", "responsible_employee"),
            asset_id,
            "Asset",
        )
        _assert_asset_in_scope(request, asset, "asset", PermissionAction.VIEW)
        data = AssetSerializer(asset).data
        data["depreciation_preview"] = calculate_depreciation_preview(asset)
        data["status_history"] = AssetStatusHistorySerializer(
            asset.status_history.all()[:20], many=True
        ).data
        data["allocations"] = AssetAllocationSerializer(
            asset.allocations.select_related("department").all()[:20], many=True
        ).data
        data["transfers"] = AssetTransferSerializer(
            asset.transfers.select_related("source_department", "destination_department").all()[:20],
            many=True,
        ).data
        data["work_orders"] = MaintenanceWorkOrderSerializer(
            asset.work_orders.all()[:20], many=True
        ).data
        data["breakdowns"] = BreakdownRecordSerializer(
            asset.breakdowns.all()[:20], many=True
        ).data
        data["calibrations"] = CalibrationRecordSerializer(
            asset.calibrations.all()[:20], many=True
        ).data
        return api_success(data, request=request)

    @extend_schema(
        request=AssetUpdateSerializer,
        responses={200: AssetSerializer},
        tags=["Assets (FR-AST)"],
    )
    def patch(self, request, asset_id):
        asset = _get_or_404(
            Asset.objects.select_related("category", "current_department", "responsible_employee"),
            asset_id,
            "Asset",
        )
        _assert_asset_in_scope(request, asset, "asset", PermissionAction.UPDATE)
        ser = AssetUpdateSerializer(asset, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        updated = update_asset(
            asset=asset,
            validated_data=ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(AssetSerializer(updated).data, request=request)


class AssetAllocateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "AssetAllocation"
    permission_map = {"POST": [("FR-AST", "asset", PermissionAction.UPDATE)]}

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        request=AssetAllocateSerializer,
        responses={201: AssetAllocationSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request, asset_id):
        asset = _get_or_404(
            Asset.objects.select_related("current_department"), asset_id, "Asset"
        )
        _assert_asset_in_scope(request, asset, "asset", PermissionAction.UPDATE)
        ser = AssetAllocateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        target_dept = ser.validated_data["department"]
        dept_id, hosp_id = _resolve_ast_scope(request, "asset", PermissionAction.UPDATE)
        if dept_id is not None and target_dept.id != dept_id:
            raise PermissionDenied("Department-scoped users may only allocate assets to their department.")
        if hosp_id is not None and target_dept.hospital_id != hosp_id:
            raise PermissionDenied("Target department belongs to a different hospital.")
        assert_employee_hospital_scope(
            hosp_id,
            ser.validated_data.get("responsible_employee"),
            label="Responsible employee",
        )
        if (
            asset.current_department is not None
            and asset.current_department.hospital_id != target_dept.hospital_id
        ):
            raise NextCareApiError(
                code="cross_hospital_allocation",
                message="Asset cannot be allocated across different hospitals.",
                status_code=409,
            )
        alloc = allocate_asset(
            asset=asset,
            **ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(
            AssetAllocationSerializer(alloc).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class AssetStatusTransitionView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "Asset"
    permission_map = {"POST": [("FR-AST", "asset", PermissionAction.UPDATE)]}

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        request=AssetStatusTransitionSerializer,
        responses={200: AssetSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request, asset_id):
        asset = _get_or_404(
            Asset.objects.select_related("current_department"), asset_id, "Asset"
        )
        _assert_asset_in_scope(request, asset, "asset", PermissionAction.UPDATE)
        ser = AssetStatusTransitionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        updated = transition_asset_status(
            asset=asset,
            **ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(AssetSerializer(updated).data, request=request)


class AssetRegisterCsvExportView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration", "finance"]
    audit_module_code = "FR-AST"
    audit_resource_type = "Asset"
    permission_map = {"GET": [("FR-AST", "report", PermissionAction.VIEW)]}

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(responses={200: OpenApiTypes.STR}, tags=["Assets (FR-AST)"])
    def get(self, request):
        qs = _scoped_assets_qs(request, "report", PermissionAction.VIEW)
        resp = HttpResponse(export_asset_register_csv(qs), content_type="text/csv")
        resp["Content-Disposition"] = 'attachment; filename="lksh-asset-register.csv"'
        return resp


class AssetTransferListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "AssetTransfer"
    permission_map = {
        "GET": [("FR-AST", "transfer", PermissionAction.VIEW)],
        "POST": [("FR-AST", "transfer", PermissionAction.CREATE)],
    }

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(responses={200: AssetTransferSerializer(many=True)}, tags=["Assets (FR-AST)"])
    def get(self, request):
        dept_id, hosp_id = _resolve_ast_scope(request, "transfer", PermissionAction.VIEW)
        qs = AssetTransfer.objects.select_related(
            "asset", "source_department", "destination_department"
        ).all()
        if dept_id is not None:
            qs = qs.filter(
                Q(source_department_id=dept_id)
                | Q(destination_department_id=dept_id)
                | Q(asset__current_department_id=dept_id)
            )
        elif hosp_id is not None:
            qs = qs.filter(destination_department__hospital_id=hosp_id)
        return paginate_queryset(qs, request=request, serializer_class=AssetTransferSerializer)

    @extend_schema(
        request=AssetTransferSerializer,
        responses={201: AssetTransferSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request):
        ser = AssetTransferSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        asset = ser.validated_data["asset"]
        _assert_asset_in_scope(request, asset, "transfer", PermissionAction.CREATE)
        if asset.operational_status in {AssetStatus.RETIRED, AssetStatus.DISPOSED}:
            raise NextCareApiError(
                code="asset_ineligible",
                message="Retired or disposed assets cannot be transferred.",
                status_code=409,
            )
        source_dept = ser.validated_data.get("source_department") or asset.current_department
        dest_dept = ser.validated_data["destination_department"]
        _, hosp_id = _resolve_ast_scope(request, "transfer", PermissionAction.CREATE)
        if hosp_id is not None and dest_dept.hospital_id != hosp_id:
            raise PermissionDenied("Destination department belongs to a different hospital.")
        if source_dept is not None and source_dept.hospital_id != dest_dept.hospital_id:
            raise NextCareApiError(
                code="cross_hospital_transfer",
                message="Asset transfers across different hospitals are not permitted.",
                status_code=409,
            )
        tx_num, _, _ = allocate_sequence_number("AST_XFER", default_prefix="ASTX", default_padding=6)
        transfer = AssetTransfer.objects.create(
            transfer_number=tx_num,
            asset=asset,
            source_department=source_dept,
            destination_department=dest_dept,
            source_location=ser.validated_data.get("source_location") or asset.location_label,
            destination_location=ser.validated_data["destination_location"],
            reason=ser.validated_data["reason"],
            requested_by_id=request.user.id,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        return api_success(
            AssetTransferSerializer(transfer).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class AssetTransferActionView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "AssetTransfer"
    permission_map = {"POST": [("FR-AST", "transfer", PermissionAction.UPDATE)]}

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        operation_id="ast_transfer_action",
        request=None,
        responses={200: AssetTransferSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request, transfer_id, action_name):
        transfer = _get_or_404(
            AssetTransfer.objects.select_related("asset__current_department", "destination_department"),
            transfer_id,
            "AssetTransfer",
        )
        if action_name == "approve":
            if not _has_ast_perm(request, "transfer", PermissionAction.APPROVE):
                raise PermissionDenied("Transfer approval permission required.")
            _assert_asset_in_scope(request, transfer.asset, "transfer", PermissionAction.APPROVE)
            updated = approve_asset_transfer(
                transfer=transfer, actor_user=request.user, request=request
            )
        elif action_name == "reject":
            if not _has_ast_perm(request, "transfer", PermissionAction.APPROVE):
                raise PermissionDenied("Transfer rejection permission required.")
            _assert_asset_in_scope(request, transfer.asset, "transfer", PermissionAction.APPROVE)
            updated = reject_asset_transfer(
                transfer=transfer,
                reason=str(request.data.get("reason") or ""),
                actor_user=request.user,
                request=request,
            )
        elif action_name == "receive":
            dept_id, hosp_id = _resolve_ast_scope(request, "transfer", PermissionAction.UPDATE)
            if dept_id is not None and transfer.destination_department_id != dept_id:
                raise PermissionDenied("Transfer destination is outside your assigned department.")
            if hosp_id is not None and transfer.destination_department.hospital_id != hosp_id:
                raise PermissionDenied("Transfer belongs to a different hospital.")
            updated = receive_asset_transfer(
                transfer=transfer, actor_user=request.user, request=request
            )
        else:
            raise NotFound("Unknown transfer action.")
        return api_success(AssetTransferSerializer(updated).data, request=request)


def _filter_by_asset_scope(qs, request, resource: str, action: str = PermissionAction.VIEW):
    dept_id, hosp_id = _resolve_ast_scope(request, resource, action)
    if dept_id is not None:
        return qs.filter(asset__current_department_id=dept_id)
    if hosp_id is not None:
        if not is_multi_hospital_deployment():
            return qs.filter(
                Q(asset__current_department__hospital_id=hosp_id)
                | Q(asset__current_department__isnull=True)
            )
        return qs.filter(
            Q(asset__current_department__hospital_id=hosp_id)
            | Q(
                asset__current_department__isnull=True,
                asset__created_by_id__in=active_hospital_user_ids(hosp_id),
            )
        )
    return qs


class MaintenancePlanListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "MaintenancePlan"
    permission_map = {
        "GET": [("FR-AST", "maintenance", PermissionAction.VIEW)],
        "POST": [("FR-AST", "maintenance", PermissionAction.CREATE)],
    }

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(responses={200: MaintenancePlanSerializer(many=True)}, tags=["Assets (FR-AST)"])
    def get(self, request):
        qs = _filter_by_asset_scope(
            MaintenancePlan.objects.select_related("asset").all(),
            request,
            "maintenance",
            PermissionAction.VIEW,
        )
        return paginate_queryset(qs, request=request, serializer_class=MaintenancePlanSerializer)

    @extend_schema(
        request=MaintenancePlanSerializer,
        responses={201: MaintenancePlanSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request):
        ser = MaintenancePlanSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        asset = ser.validated_data["asset"]
        _assert_asset_in_scope(request, asset, "maintenance", PermissionAction.CREATE)
        _, hosp_id = _resolve_ast_scope(request, "maintenance", PermissionAction.CREATE)
        assert_employee_hospital_scope(
            hosp_id,
            ser.validated_data.get("assigned_technician"),
            label="Assigned technician",
        )
        if asset.operational_status in {AssetStatus.RETIRED, AssetStatus.DISPOSED}:
            raise NextCareApiError(
                code="asset_ineligible",
                message="Maintenance plans cannot be scheduled for retired or disposed assets.",
                status_code=409,
            )
        instance = MaintenancePlan(
            **ser.validated_data,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        full_clean_drf(instance)
        instance.save()
        return api_success(
            MaintenancePlanSerializer(instance).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class GenerateDuePreventiveWorkOrdersView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "MaintenanceWorkOrder"
    permission_map = {"POST": [("FR-AST", "maintenance", PermissionAction.CREATE)]}

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        request=None,
        responses={201: MaintenanceWorkOrderSerializer(many=True)},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request):
        dept_id, hosp_id = _resolve_ast_scope(request, "maintenance", PermissionAction.CREATE)
        orders = generate_due_preventive_work_orders(
            department_id=dept_id,
            hospital_id=hosp_id,
            actor_user=request.user,
            request=request,
        )
        return api_success(
            MaintenanceWorkOrderSerializer(orders, many=True).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class BreakdownListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "BreakdownRecord"
    permission_map = {
        "GET": [("FR-AST", "maintenance", PermissionAction.VIEW)],
        "POST": [("FR-AST", "maintenance", PermissionAction.CREATE)],
    }

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(responses={200: BreakdownRecordSerializer(many=True)}, tags=["Assets (FR-AST)"])
    def get(self, request):
        qs = _filter_by_asset_scope(
            BreakdownRecord.objects.select_related("asset").all(),
            request,
            "maintenance",
            PermissionAction.VIEW,
        )
        return paginate_queryset(qs, request=request, serializer_class=BreakdownRecordSerializer)

    @extend_schema(
        request=BreakdownCreateSerializer,
        responses={201: BreakdownRecordSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request):
        ser = BreakdownCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        _assert_asset_in_scope(
            request, ser.validated_data["asset"], "maintenance", PermissionAction.CREATE
        )
        bd = report_breakdown(
            **ser.validated_data, actor_user=request.user, request=request
        )
        return api_success(
            BreakdownRecordSerializer(bd).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class WorkOrderListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "MaintenanceWorkOrder"
    permission_map = {
        "GET": [("FR-AST", "maintenance", PermissionAction.VIEW)],
        "POST": [("FR-AST", "maintenance", PermissionAction.CREATE)],
    }

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        responses={200: MaintenanceWorkOrderSerializer(many=True)},
        tags=["Assets (FR-AST)"],
    )
    def get(self, request):
        qs = _filter_by_asset_scope(
            MaintenanceWorkOrder.objects.select_related("asset").all(),
            request,
            "maintenance",
            PermissionAction.VIEW,
        )
        return paginate_queryset(
            qs, request=request, serializer_class=MaintenanceWorkOrderSerializer
        )

    @extend_schema(
        request=MaintenanceWorkOrderSerializer,
        responses={201: MaintenanceWorkOrderSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request):
        ser = MaintenanceWorkOrderSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        asset = ser.validated_data["asset"]
        _assert_asset_in_scope(request, asset, "maintenance", PermissionAction.CREATE)
        _, hosp_id = _resolve_ast_scope(request, "maintenance", PermissionAction.CREATE)
        assert_employee_hospital_scope(
            hosp_id,
            ser.validated_data.get("assigned_technician"),
            label="Assigned technician",
        )
        if asset.operational_status in {AssetStatus.RETIRED, AssetStatus.DISPOSED}:
            raise NextCareApiError(
                code="asset_ineligible",
                message="Work orders cannot be created for retired or disposed assets.",
                status_code=409,
            )
        breakdown = ser.validated_data.get("breakdown")
        if breakdown is not None and breakdown.asset_id != asset.id:
            raise NextCareApiError(
                code="asset_mismatch",
                message="Breakdown does not belong to the selected asset.",
                status_code=400,
            )
        plan = ser.validated_data.get("maintenance_plan")
        if plan is not None and plan.asset_id != asset.id:
            raise NextCareApiError(
                code="asset_mismatch",
                message="Maintenance plan does not belong to the selected asset.",
                status_code=400,
            )
        wo_num = ser.validated_data.get("work_order_number") or allocate_sequence_number(
            "AST_WO", default_prefix="WO", default_padding=6
        )[0]
        wo = MaintenanceWorkOrder.objects.create(
            **{**ser.validated_data, "work_order_number": wo_num},
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        return api_success(
            MaintenanceWorkOrderSerializer(wo).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class WorkOrderCloseView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "MaintenanceWorkOrder"
    permission_map = {"POST": [("FR-AST", "maintenance", PermissionAction.UPDATE)]}

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        request=WorkOrderCloseSerializer,
        responses={200: MaintenanceWorkOrderSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request, work_order_id):
        wo = _get_or_404(
            MaintenanceWorkOrder.objects.select_related("asset__current_department"),
            work_order_id,
            "MaintenanceWorkOrder",
        )
        _assert_asset_in_scope(request, wo.asset, "maintenance", PermissionAction.UPDATE)
        ser = WorkOrderCloseSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        closed = close_work_order(
            work_order=wo,
            **ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(MaintenanceWorkOrderSerializer(closed).data, request=request)


class CalibrationListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "CalibrationRecord"
    permission_map = {
        "GET": [("FR-AST", "calibration", PermissionAction.VIEW)],
        "POST": [("FR-AST", "calibration", PermissionAction.CREATE)],
    }

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(responses={200: CalibrationRecordSerializer(many=True)}, tags=["Assets (FR-AST)"])
    def get(self, request):
        qs = _filter_by_asset_scope(
            CalibrationRecord.objects.select_related("asset").all(),
            request,
            "calibration",
            PermissionAction.VIEW,
        )
        return paginate_queryset(qs, request=request, serializer_class=CalibrationRecordSerializer)

    @extend_schema(
        request=CalibrationRecordSerializer,
        responses={201: CalibrationRecordSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request):
        ser = CalibrationRecordSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        _assert_asset_in_scope(
            request, ser.validated_data["asset"], "calibration", PermissionAction.CREATE
        )
        cal = record_calibration(
            validated_data=ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(
            CalibrationRecordSerializer(cal).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class WarrantyAmcContractListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "WarrantyAmcContract"
    permission_map = {
        "GET": [("FR-AST", "contract", PermissionAction.VIEW)],
        "POST": [("FR-AST", "contract", PermissionAction.CREATE)],
    }

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        responses={200: WarrantyAmcContractSerializer(many=True)},
        tags=["Assets (FR-AST)"],
    )
    def get(self, request):
        qs = _filter_by_asset_scope(
            WarrantyAmcContract.objects.select_related("asset").all(),
            request,
            "contract",
            PermissionAction.VIEW,
        )
        return paginate_queryset(qs, request=request, serializer_class=WarrantyAmcContractSerializer)

    @extend_schema(
        request=WarrantyAmcContractSerializer,
        responses={201: WarrantyAmcContractSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request):
        ser = WarrantyAmcContractSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        _assert_asset_in_scope(
            request, ser.validated_data["asset"], "contract", PermissionAction.CREATE
        )
        instance = WarrantyAmcContract(
            **ser.validated_data,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        full_clean_drf(instance)
        instance.save()
        return api_success(
            WarrantyAmcContractSerializer(instance).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class WarrantyAmcContractDetailView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "WarrantyAmcContract"
    permission_map = {
        "GET": [("FR-AST", "contract", PermissionAction.VIEW)],
        "PATCH": [("FR-AST", "contract", PermissionAction.CREATE)],
    }

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        responses={200: WarrantyAmcContractSerializer},
        tags=["Assets (FR-AST)"],
    )
    def get(self, request, contract_id):
        contract = _get_or_404(
            WarrantyAmcContract.objects.select_related("asset__current_department"),
            contract_id,
            "WarrantyAmcContract",
        )
        _assert_asset_in_scope(request, contract.asset, "contract", PermissionAction.VIEW)
        return api_success(WarrantyAmcContractSerializer(contract).data, request=request)

    @extend_schema(
        request=WarrantyAmcContractUpdateSerializer,
        responses={200: WarrantyAmcContractSerializer},
        tags=["Assets (FR-AST)"],
    )
    def patch(self, request, contract_id):
        contract = _get_or_404(
            WarrantyAmcContract.objects.select_related("asset__current_department"),
            contract_id,
            "WarrantyAmcContract",
        )
        _assert_asset_in_scope(request, contract.asset, "contract", PermissionAction.CREATE)
        ser = WarrantyAmcContractUpdateSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        updated = update_contract(
            contract=contract,
            validated_data=ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(WarrantyAmcContractSerializer(updated).data, request=request)


class AssetVerificationListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "AssetVerification"
    permission_map = {
        "GET": [("FR-AST", "verification", PermissionAction.VIEW)],
        "POST": [("FR-AST", "verification", PermissionAction.CREATE)],
    }

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        responses={200: AssetVerificationSerializer(many=True)},
        tags=["Assets (FR-AST)"],
    )
    def get(self, request):
        dept_id, hosp_id = _resolve_ast_scope(request, "verification", PermissionAction.VIEW)
        qs = AssetVerification.objects.prefetch_related("results__asset").all()
        if dept_id is not None:
            qs = qs.filter(department_id=dept_id)
        elif hosp_id is not None:
            qs = qs.filter(_verification_hospital_q(hosp_id))
        return paginate_queryset(qs, request=request, serializer_class=AssetVerificationSerializer)

    @extend_schema(
        request=AssetVerificationSerializer,
        responses={201: AssetVerificationSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request):
        ser = AssetVerificationSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        dept_id, hosp_id = _resolve_ast_scope(request, "verification", PermissionAction.CREATE)
        target_dept = ser.validated_data.get("department")
        if dept_id is not None and (target_dept is None or target_dept.id != dept_id):
            raise PermissionDenied("Department-scoped users may only create verifications for their department.")
        if hosp_id is not None and target_dept is not None and target_dept.hospital_id != hosp_id:
            raise PermissionDenied("Verification department belongs to a different hospital.")
        if (
            target_dept is None
            and hosp_id is not None
            and is_multi_hospital_deployment()
            and UserRole.objects.filter(
                user=request.user, is_active=True, department__isnull=False
            )
            .exclude(department__hospital_id=hosp_id)
            .exists()
        ):
            raise PermissionDenied(
                "A verification department is required from a multi-hospital account."
            )
        v = AssetVerification.objects.create(
            **ser.validated_data,
            verified_by_id=request.user.id,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        return api_success(
            AssetVerificationSerializer(v).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class AssetVerificationResultCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration"]
    audit_module_code = "FR-AST"
    audit_resource_type = "AssetVerificationResult"
    permission_map = {"POST": [("FR-AST", "verification", PermissionAction.CREATE)]}

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        request=AssetVerificationResultSerializer,
        responses={201: AssetVerificationResultSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request):
        ser = AssetVerificationResultSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        verification = ser.validated_data["verification"]
        _assert_verification_in_scope(
            request, verification, "verification", PermissionAction.CREATE
        )
        asset = ser.validated_data.get("asset")
        if asset is not None:
            _assert_asset_in_scope(request, asset, "verification", PermissionAction.CREATE)
        res = AssetVerificationResult.objects.create(**ser.validated_data)
        return api_success(
            AssetVerificationResultSerializer(res).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class AssetDisposalListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration", "finance"]
    audit_module_code = "FR-AST"
    audit_resource_type = "AssetDisposalRecord"
    permission_map = {
        "GET": [("FR-AST", "disposal", PermissionAction.VIEW)],
        "POST": [("FR-AST", "disposal", PermissionAction.CREATE)],
    }

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        responses={200: AssetDisposalRecordSerializer(many=True)},
        tags=["Assets (FR-AST)"],
    )
    def get(self, request):
        qs = _filter_by_asset_scope(
            AssetDisposalRecord.objects.select_related("asset").all(),
            request,
            "disposal",
            PermissionAction.VIEW,
        )
        return paginate_queryset(qs, request=request, serializer_class=AssetDisposalRecordSerializer)

    @extend_schema(
        request=AssetDisposalRecordSerializer,
        responses={201: AssetDisposalRecordSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request):
        ser = AssetDisposalRecordSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        asset = ser.validated_data["asset"]
        _assert_asset_in_scope(request, asset, "disposal", PermissionAction.CREATE)
        if asset.operational_status == AssetStatus.DISPOSED:
            raise NextCareApiError(
                code="asset_already_disposed",
                message="Asset is already disposed.",
                status_code=409,
            )
        disp_num, _, _ = allocate_sequence_number("AST_DISP", default_prefix="ASTD", default_padding=6)
        disp = AssetDisposalRecord.objects.create(
            **ser.validated_data,
            disposal_number=disp_num,
            book_value_at_disposal=asset.net_book_value,
            requested_by_id=request.user.id,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        return api_success(
            AssetDisposalRecordSerializer(disp).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class AssetDisposalApproveView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration", "finance"]
    audit_module_code = "FR-AST"
    audit_resource_type = "AssetDisposalRecord"
    permission_map = {"POST": [("FR-AST", "disposal", PermissionAction.APPROVE)]}

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        operation_id="ast_disposal_approve",
        request=None,
        responses={200: AssetDisposalRecordSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request, disposal_id):
        disp = _get_or_404(
            AssetDisposalRecord.objects.select_related("asset__current_department"),
            disposal_id,
            "AssetDisposalRecord",
        )
        _assert_asset_in_scope(request, disp.asset, "disposal", PermissionAction.APPROVE)
        approved = approve_asset_disposal(
            disposal=disp, actor_user=request.user, request=request
        )
        return api_success(AssetDisposalRecordSerializer(approved).data, request=request)


class AssetDisposalRejectView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["facilities", "administration", "finance"]
    audit_module_code = "FR-AST"
    audit_resource_type = "AssetDisposalRecord"
    permission_map = {"POST": [("FR-AST", "disposal", PermissionAction.APPROVE)]}

    def get_permission_department_id(self, request):
        grant = getattr(request, "active_grant", None)
        return getattr(getattr(grant, "user_role", None), "department_id", None)

    @extend_schema(
        operation_id="ast_disposal_reject",
        request=AssetDisposalRejectSerializer,
        responses={200: AssetDisposalRecordSerializer},
        tags=["Assets (FR-AST)"],
    )
    def post(self, request, disposal_id):
        disp = _get_or_404(
            AssetDisposalRecord.objects.select_related("asset__current_department"),
            disposal_id,
            "AssetDisposalRecord",
        )
        _assert_asset_in_scope(request, disp.asset, "disposal", PermissionAction.APPROVE)
        ser = AssetDisposalRejectSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        rejected = reject_asset_disposal(
            disposal=disp,
            reason=ser.validated_data["reason"],
            actor_user=request.user,
            request=request,
        )
        return api_success(AssetDisposalRecordSerializer(rejected).data, request=request)
