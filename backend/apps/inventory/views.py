from uuid import UUID
from datetime import date, datetime, time, timedelta

from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.views import APIView

from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.queries import (
    paginate_queryset,
    parse_bool_param,
    parse_ordering_param,
)
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .models import (
    AdjustmentStatus,
    DepartmentIssueRequest,
    InventoryCategory,
    InventoryItem,
    IssueRequestStatus,
    PhysicalVerificationCount,
    ReservationStatus,
    StockAdjustmentRequest,
    StockBatch,
    StockBatchStatus,
    StockMovement,
    StockMovementType,
    StockReservation,
    StockReturn,
    StockTransfer,
    StockTransferDiscrepancy,
    StockTransferReceipt,
    Store,
    StoreUserAssignment,
)
from .serializers import (
    BatchLifecycleActionSerializer,
    DepartmentIssueRequestApproveSerializer,
    DepartmentIssueRequestCancelSerializer,
    DepartmentIssueRequestCreateSerializer,
    DepartmentIssueRequestRejectSerializer,
    DepartmentIssueRequestSerializer,
    InventoryCategoryCreateSerializer,
    InventoryCategoryPatchSerializer,
    InventoryCategorySerializer,
    InventoryItemCreateSerializer,
    InventoryItemPatchSerializer,
    InventoryItemSerializer,
    PhysicalVerificationCountSerializer,
    PhysicalVerificationCreateSerializer,
    PhysicalVerificationRecountSerializer,
    PhysicalVerificationReviewSerializer,
    StockAdjustmentCreateSerializer,
    StockAdjustmentDecisionSerializer,
    StockAdjustmentRequestSerializer,
    StockBatchSerializer,
    StockIssueConsumeSerializer,
    StockMovementSerializer,
    StockReceiptCreateSerializer,
    StockReservationCreateSerializer,
    StockReservationReleaseSerializer,
    StockReservationSerializer,
    StockReturnCreateSerializer,
    StockReturnSerializer,
    StockTransferCreateSerializer,
    StockTransferDiscrepancyResolveSerializer,
    StockTransferDiscrepancySerializer,
    StockTransferReceiptSerializer,
    StockTransferReceiveSerializer,
    StockTransferSerializer,
    StoreCreateSerializer,
    StorePatchSerializer,
    StoreSerializer,
    StoreUserAssignmentCreateSerializer,
    StoreUserAssignmentSerializer,
)
from .services import (
    activate_scheduled_verification_op,
    approve_department_issue_request_op,
    assert_store_operator_access,
    assign_store_operator,
    batch_lifecycle_action_op,
    has_scoped_permission,
    IST_ZONE,
    build_inventory_alerts,
    build_inventory_overview,
    build_stock_valuation,
    build_transfer_reconciliation,
    cancel_department_issue_request_op,
    create_category,
    ISSUE_REQUEST_APPROVED,
    create_department_issue_request_op,
    create_inventory_item,
    create_physical_verification_op,
    create_stock_reservation_op,
    create_store,
    decide_stock_adjustment_op,
    issue_or_consume_stock_op,
    receive_or_open_stock,
    receive_stock_transfer_op,
    reconcile_stock_ledger,
    reject_department_issue_request_op,
    release_stock_reservation_op,
    request_stock_adjustment_op,
    request_verification_recount_op,
    resolve_inventory_actor,
    resolve_stock_transfer_discrepancy_op,
    return_stock_op,
    review_physical_verification_op,
    revoke_store_operator,
    scope_store_queryset_for_actor,
    submit_physical_verification_op,
    transfer_stock_op,
    update_category,
    update_inventory_item,
    update_store,
)


def _uuid_filter(request, name: str):
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return None
    try:
        return UUID(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError({name: "Must be a valid UUID."}) from exc


class InventoryCategoryListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    permission_map = {
        "GET": [
            ("FR-INV", "items", PermissionAction.VIEW),
            ("FR-INV", "master_data", PermissionAction.VIEW),
        ],
        "POST": [("FR-INV", "master_data", PermissionAction.CONFIGURE)],
    }
    allowed_role_codes = ("R-01", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "InventoryCategory"

    @extend_schema(
        operation_id="api_v1_inventory_categories_list",
        summary="List inventory item categories",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("search", OpenApiTypes.STR, OpenApiParameter.QUERY),
            OpenApiParameter("active_only", OpenApiTypes.BOOL, OpenApiParameter.QUERY),
        ],
        responses={200: InventoryCategorySerializer(many=True), 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        queryset = InventoryCategory.objects.all()
        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(Q(code__icontains=search) | Q(name__icontains=search))
        active_only = parse_bool_param(request, "active_only")
        if active_only is not None:
            queryset = queryset.filter(is_active=active_only)
        return paginate_queryset(queryset.order_by("code"), request, InventoryCategorySerializer)

    @extend_schema(
        operation_id="api_v1_inventory_categories_create",
        summary="Create an inventory category",
        request=InventoryCategoryCreateSerializer,
        responses={201: InventoryCategorySerializer, 400: dict, 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def post(self, request):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[("FR-INV", "master_data", PermissionAction.CONFIGURE)],
            allowed_role_codes=("R-01", "R-13", "R-16"),
            audit_resource_type="InventoryCategory",
        )
        serializer = InventoryCategoryCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cat = create_category(request=request, actor=actor, data=dict(serializer.validated_data))
        return api_success(
            InventoryCategorySerializer(cat).data, request=request, status=status.HTTP_201_CREATED
        )


class InventoryCategoryDetailView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "master_data", PermissionAction.CONFIGURE)]
    allowed_role_codes = ("R-01", "R-13", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "InventoryCategory"

    @extend_schema(
        operation_id="api_v1_inventory_categories_update",
        summary="Update inventory category configuration without changing its code",
        request=InventoryCategoryPatchSerializer,
        responses={200: InventoryCategorySerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def patch(self, request, category_id):
        actor = resolve_inventory_actor(
            request,
            required_permissions=self.required_permissions,
            allowed_role_codes=self.allowed_role_codes,
            audit_resource_type="InventoryCategory",
            audit_resource_id=category_id,
        )
        category = get_object_or_404(InventoryCategory, id=category_id)
        if category.hospital_id and actor.hospital and category.hospital_id != actor.hospital.id:
            raise PermissionDenied("Category belongs to a different hospital.")
        serializer = InventoryCategoryPatchSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = update_category(request=request, category=category, data=dict(serializer.validated_data))
        return api_success(InventoryCategorySerializer(updated).data, request=request)


class StoreListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    permission_map = {
        "GET": [("FR-INV", "stores", PermissionAction.VIEW)],
        "POST": [("FR-INV", "master_data", PermissionAction.CONFIGURE)],
    }
    allowed_role_codes = ("R-01", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "Store"

    @extend_schema(
        operation_id="api_v1_inventory_stores_list",
        summary="List inventory stores",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("search", OpenApiTypes.STR, OpenApiParameter.QUERY),
            OpenApiParameter("active_only", OpenApiTypes.BOOL, OpenApiParameter.QUERY),
            OpenApiParameter("ordering", OpenApiTypes.STR, OpenApiParameter.QUERY),
        ],
        responses={200: StoreSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[("FR-INV", "stores", PermissionAction.VIEW)],
            allowed_role_codes=("R-01", "R-13", "R-15", "R-16"),
            audit_resource_type="Store",
        )
        queryset = scope_store_queryset_for_actor(
            Store.objects.all(),
            actor=actor,
            store_field="",
            request=request,
            allow_hospital_read=True,
        )
        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(store_code__icontains=search)
                | Q(name__icontains=search)
                | Q(location_description__icontains=search)
            )
        active_only = parse_bool_param(request, "active_only")
        if active_only is not None:
            queryset = queryset.filter(is_active=active_only)
        ordering = parse_ordering_param(
            request, allowed=("store_code", "-store_code", "name", "-name"), default="store_code"
        )
        return paginate_queryset(queryset.order_by(ordering), request, StoreSerializer)

    @extend_schema(
        operation_id="api_v1_inventory_stores_create",
        summary="Create an inventory store",
        request=StoreCreateSerializer,
        responses={201: StoreSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def post(self, request):
        resolve_inventory_actor(
            request,
            required_permissions=[("FR-INV", "master_data", PermissionAction.CONFIGURE)],
            allowed_role_codes=("R-01", "R-13", "R-16"),
            audit_resource_type="Store",
        )
        serializer = StoreCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        store = create_store(request=request, data=dict(serializer.validated_data))
        return api_success(StoreSerializer(store).data, request=request, status=status.HTTP_201_CREATED)


class StoreDetailView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    permission_map = {
        "GET": [("FR-INV", "stores", PermissionAction.VIEW)],
        "PATCH": [("FR-INV", "master_data", PermissionAction.CONFIGURE)],
    }
    allowed_role_codes = ("R-01", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "Store"

    @extend_schema(
        operation_id="api_v1_inventory_stores_retrieve",
        summary="Retrieve an inventory store",
        responses={200: StoreSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def get(self, request, store_id):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[("FR-INV", "stores", PermissionAction.VIEW)],
            allowed_role_codes=("R-01", "R-13", "R-15", "R-16"),
            audit_resource_type="Store",
            audit_resource_id=store_id,
        )
        store = get_object_or_404(Store, id=store_id)
        assert_store_operator_access(
            request=request,
            actor=actor,
            store=store,
        )
        return api_success(StoreSerializer(store).data, request=request)

    @extend_schema(
        operation_id="api_v1_inventory_stores_partial_update",
        summary="Update inventory store fields",
        request=StorePatchSerializer,
        responses={200: StoreSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def patch(self, request, store_id):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[("FR-INV", "master_data", PermissionAction.CONFIGURE)],
            allowed_role_codes=("R-01", "R-13", "R-16"),
            audit_resource_type="Store",
            audit_resource_id=store_id,
        )
        store = get_object_or_404(Store, id=store_id)
        assert_store_operator_access(
            request=request,
            actor=actor,
            store=store,
            require_transact=True,
        )
        serializer = StorePatchSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        store = update_store(request=request, store=store, data=dict(serializer.validated_data))
        return api_success(StoreSerializer(store).data, request=request)


class StoreAssignmentListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    permission_map = {
        "GET": [("FR-INV", "stores", PermissionAction.VIEW)],
        "POST": [("FR-INV", "store_assignment", PermissionAction.ADMINISTER_ACCESS)],
    }
    allowed_role_codes = ("R-01", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StoreUserAssignment"

    @extend_schema(
        operation_id="api_v1_inventory_store_assignments_list",
        summary="List operator assignments for an inventory store",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
        ],
        responses={200: StoreUserAssignmentSerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def get(self, request, store_id):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[("FR-INV", "stores", PermissionAction.VIEW)],
            allowed_role_codes=("R-01", "R-13", "R-15", "R-16"),
            audit_resource_type="StoreUserAssignment",
        )
        store = get_object_or_404(Store, id=store_id)
        assert_store_operator_access(
            request=request,
            actor=actor,
            store=store,
        )
        qs = StoreUserAssignment.objects.select_related("store", "user").filter(store=store)
        return paginate_queryset(qs, request, StoreUserAssignmentSerializer)

    @extend_schema(
        operation_id="api_v1_inventory_store_assignments_create",
        summary="Assign an operator to an inventory store (admin/IT only)",
        request=StoreUserAssignmentCreateSerializer,
        responses={201: StoreUserAssignmentSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def post(self, request, store_id):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[("FR-INV", "store_assignment", PermissionAction.ADMINISTER_ACCESS)],
            allowed_role_codes=("R-01", "R-16"),
            audit_resource_type="StoreUserAssignment",
        )
        store = get_object_or_404(Store, id=store_id, is_active=True)
        serializer = StoreUserAssignmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment = assign_store_operator(
            request=request, actor=actor, store=store, data=dict(serializer.validated_data)
        )
        return api_success(
            StoreUserAssignmentSerializer(assignment).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class StoreAssignmentRevokeView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "store_assignment", PermissionAction.ADMINISTER_ACCESS)]
    allowed_role_codes = ("R-01", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StoreUserAssignment"
    serializer_class = StoreUserAssignmentSerializer

    @extend_schema(
        operation_id="api_v1_inventory_store_assignments_revoke",
        summary="Revoke an operator's inventory store assignment",
        request=None,
        responses={200: StoreUserAssignmentSerializer, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request, assignment_id):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[("FR-INV", "store_assignment", PermissionAction.ADMINISTER_ACCESS)],
            allowed_role_codes=("R-01", "R-16"),
            audit_resource_type="StoreUserAssignment",
            audit_resource_id=assignment_id,
        )
        assignment = get_object_or_404(StoreUserAssignment, id=assignment_id)
        updated = revoke_store_operator(request=request, actor=actor, assignment=assignment)
        return api_success(StoreUserAssignmentSerializer(updated).data, request=request)


class InventoryItemListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    permission_map = {
        "GET": [("FR-INV", "items", PermissionAction.VIEW)],
        "POST": [("FR-INV", "master_data", PermissionAction.CONFIGURE)],
    }
    allowed_role_codes = ("R-01", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "InventoryItem"

    @extend_schema(
        operation_id="api_v1_inventory_items_list",
        summary="List inventory items",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("search", OpenApiTypes.STR, OpenApiParameter.QUERY),
            OpenApiParameter("active_only", OpenApiTypes.BOOL, OpenApiParameter.QUERY),
            OpenApiParameter("ordering", OpenApiTypes.STR, OpenApiParameter.QUERY),
        ],
        responses={200: InventoryItemSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        queryset = InventoryItem.objects.all()
        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(item_code__icontains=search)
                | Q(item_name__icontains=search)
                | Q(category__icontains=search)
            )
        active_only = parse_bool_param(request, "active_only")
        if active_only is not None:
            queryset = queryset.filter(is_active=active_only)
        ordering = parse_ordering_param(
            request,
            allowed=("item_code", "-item_code", "item_name", "-item_name"),
            default="item_code",
        )
        return paginate_queryset(queryset.order_by(ordering), request, InventoryItemSerializer)

    @extend_schema(
        operation_id="api_v1_inventory_items_create",
        summary="Create an inventory item",
        request=InventoryItemCreateSerializer,
        responses={201: InventoryItemSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def post(self, request):
        serializer = InventoryItemCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        item = create_inventory_item(request=request, data=dict(serializer.validated_data))
        return api_success(
            InventoryItemSerializer(item).data, request=request, status=status.HTTP_201_CREATED
        )


class InventoryItemDetailView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    permission_map = {
        "GET": [("FR-INV", "items", PermissionAction.VIEW)],
        "PATCH": [("FR-INV", "master_data", PermissionAction.CONFIGURE)],
    }
    allowed_role_codes = ("R-01", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "InventoryItem"

    @extend_schema(
        operation_id="api_v1_inventory_items_retrieve",
        summary="Retrieve an inventory item",
        responses={200: InventoryItemSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def get(self, request, item_id):
        item = get_object_or_404(InventoryItem, id=item_id)
        return api_success(InventoryItemSerializer(item).data, request=request)

    @extend_schema(
        operation_id="api_v1_inventory_items_partial_update",
        summary="Update inventory item fields",
        request=InventoryItemPatchSerializer,
        responses={200: InventoryItemSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def patch(self, request, item_id):
        item = get_object_or_404(InventoryItem, id=item_id)
        serializer = InventoryItemPatchSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        item = update_inventory_item(request=request, item=item, data=dict(serializer.validated_data))
        return api_success(InventoryItemSerializer(item).data, request=request)


class StockBatchListView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "batches", PermissionAction.VIEW)]
    allowed_role_codes = ("R-01", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockBatch"

    @extend_schema(
        operation_id="api_v1_inventory_batches_list",
        summary="List recorded stock batches",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("item_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter(
                "status",
                OpenApiTypes.STR,
                OpenApiParameter.QUERY,
                enum=StockBatchStatus.values,
            ),
        ],
        responses={200: StockBatchSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[("FR-INV", "batches", PermissionAction.VIEW)],
            allowed_role_codes=("R-01", "R-13", "R-15", "R-16"),
            audit_resource_type="StockBatch",
        )
        queryset = scope_store_queryset_for_actor(
            StockBatch.objects.select_related("inventory_item", "store"),
            actor=actor,
            store_field="store",
            request=request,
            allow_hospital_read=True,
        )
        item_id = _uuid_filter(request, "item_id")
        store_id = _uuid_filter(request, "store_id")
        if item_id:
            queryset = queryset.filter(inventory_item_id=item_id)
        if store_id:
            store_obj = get_object_or_404(Store, id=store_id)
            assert_store_operator_access(
                request=request,
                actor=actor,
                store=store_obj,
            )
            queryset = queryset.filter(store_id=store_id)
        status_filter = request.query_params.get("status")
        if status_filter:
            if status_filter not in StockBatchStatus.values:
                raise ValidationError({"status": "Unsupported batch status."})
            queryset = queryset.filter(status=status_filter)
        return paginate_queryset(queryset, request, StockBatchSerializer)


class StockOpeningCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "stock", PermissionAction.CREATE)]
    allowed_role_codes = ("R-01", "R-13", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockBatch"

    @extend_schema(
        operation_id="api_v1_inventory_opening_stock_create",
        summary="Record opening stock balance into a store batch ledger",
        request=StockReceiptCreateSerializer,
        responses={201: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request):
        serializer = StockReceiptCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = receive_or_open_stock(
            request=request, data=dict(serializer.validated_data), is_opening=True
        )
        return api_success(data, request=request, status=code)


class StockReceiptCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "stock", PermissionAction.CREATE)]
    allowed_role_codes = ("R-01", "R-13", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockBatch"

    @extend_schema(
        operation_id="api_v1_inventory_receipts_create",
        summary="Record a store stock receipt and ledger movement",
        request=StockReceiptCreateSerializer,
        responses={201: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request):
        serializer = StockReceiptCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = receive_or_open_stock(
            request=request, data=dict(serializer.validated_data), is_opening=False
        )
        return api_success(data, request=request, status=code)


class StockReservationListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    permission_map = {
        "GET": [
            ("FR-INV", "reservation", PermissionAction.VIEW),
            ("FR-INV", "batches", PermissionAction.VIEW),
        ],
        "POST": [("FR-INV", "reservation", PermissionAction.CREATE)],
    }
    allowed_role_codes = ("R-01", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockReservation"

    @extend_schema(
        operation_id="api_v1_inventory_reservations_list",
        summary="List stock reservations",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("status", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=ReservationStatus.values),
        ],
        responses={200: StockReservationSerializer(many=True), 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[
                ("FR-INV", "reservation", PermissionAction.VIEW),
                ("FR-INV", "batches", PermissionAction.VIEW),
            ],
            allowed_role_codes=("R-01", "R-13", "R-15", "R-16"),
            audit_resource_type="StockReservation",
        )
        qs = scope_store_queryset_for_actor(
            StockReservation.objects.all(),
            actor=actor,
            store_field="store",
            request=request,
            allow_hospital_read=True,
        )
        store_id = _uuid_filter(request, "store_id")
        if store_id:
            store_obj = get_object_or_404(Store, id=store_id)
            assert_store_operator_access(request=request, actor=actor, store=store_obj)
            qs = qs.filter(store_id=store_id)
        st = request.query_params.get("status")
        if st:
            if st not in ReservationStatus.values:
                raise ValidationError({"status": "Unsupported reservation status."})
            qs = qs.filter(status=st)
        return paginate_queryset(qs, request, StockReservationSerializer)

    @extend_schema(
        operation_id="api_v1_inventory_reservations_create",
        summary="Create FEFO or batch-specific stock reservation",
        request=StockReservationCreateSerializer,
        responses={201: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request):
        serializer = StockReservationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = create_stock_reservation_op(
            request=request, data=dict(serializer.validated_data)
        )
        return api_success(data, request=request, status=code)


class StockReservationReleaseView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [
        ("FR-INV", "reservation", PermissionAction.RELEASE),
        ("FR-INV", "reservation", PermissionAction.UPDATE),
    ]
    allowed_role_codes = ("R-01", "R-13", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockReservation"

    @extend_schema(
        operation_id="api_v1_inventory_reservations_release",
        summary="Release an active stock reservation",
        request=StockReservationReleaseSerializer,
        responses={200: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request, reservation_id):
        serializer = StockReservationReleaseSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        code, data = release_stock_reservation_op(
            request=request,
            reservation_id=reservation_id,
            data=dict(serializer.validated_data),
        )
        return api_success(data, request=request, status=code)


class DepartmentIssueRequestListCreateView(APIView):
    def get_permission_department_id(self, request):
        if request.method == "POST":
            data = request.data
            return data.get("requesting_department_id") if hasattr(data, "get") else None
        from apps.iam.services import active_grants_for_user

        session = getattr(request, "auth", None)
        user = getattr(request, "user", None)
        if session is None or user is None or not user.is_authenticated:
            return None
        grant = active_grants_for_user(user).filter(id=session.active_grant_id).first()
        return grant.user_role.department_id if grant else None
    permission_classes = [PortalPermission]
    allowed_workspaces = (
        "supply-chain",
        "doctor",
        "nursing",
        "pharmacy",
        "operation-theatre",
        "icu",
        "emergency",
        "maternity",
        "ipd",
        "laboratory",
        "radiology",
    )
    permission_map = {
        "GET": [("FR-INV", "issue_request", PermissionAction.VIEW)],
        "POST": [("FR-INV", "issue_request", PermissionAction.CREATE)],
    }
    allowed_role_codes = ("R-01", "R-02", "R-03", "R-04", "R-06", "R-07", "R-08", "R-09", "R-13", "R-15")
    audit_module_code = "FR-INV"
    audit_resource_type = "DepartmentIssueRequest"

    @extend_schema(
        operation_id="api_v1_inventory_requests_list",
        summary="List departmental stock requisitions",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("status", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=IssueRequestStatus.values),
        ],
        responses={200: DepartmentIssueRequestSerializer(many=True), 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[("FR-INV", "issue_request", PermissionAction.VIEW)],
            allowed_workspaces=self.allowed_workspaces,
            allowed_role_codes=self.allowed_role_codes,
            audit_resource_type="DepartmentIssueRequest",
        )
        qs = DepartmentIssueRequest.objects.filter(store__hospital=actor.hospital)
        if actor.role_code == "R-13":
            qs = scope_store_queryset_for_actor(
                qs, actor=actor, store_field="store", request=request,
                allow_hospital_read=True,
            )
        elif actor.role_code in ("R-03", "R-04", "R-06", "R-07", "R-08", "R-09"):
            if actor.department_id is None:
                raise PermissionDenied("Department scope is required to list requisitions.")
            qs = qs.filter(requesting_department_id=actor.department_id)
        store_id = _uuid_filter(request, "store_id")
        if store_id:
            store_obj = get_object_or_404(Store, id=store_id)
            if store_obj.hospital_id != actor.hospital.id:
                raise PermissionDenied("Store belongs to a different hospital.")
            if actor.role_code == "R-13":
                assert_store_operator_access(request=request, actor=actor, store=store_obj)
            qs = qs.filter(store_id=store_id)
        st = request.query_params.get("status")
        if st:
            if st not in (*IssueRequestStatus.values, ISSUE_REQUEST_APPROVED):
                raise ValidationError({"status": "Unsupported issue request status."})
            qs = qs.filter(status=st)
        return paginate_queryset(qs, request, DepartmentIssueRequestSerializer)

    @extend_schema(
        operation_id="api_v1_inventory_requests_create",
        summary="Submit a departmental stock requisition",
        request=DepartmentIssueRequestCreateSerializer,
        responses={201: DepartmentIssueRequestSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def post(self, request):
        serializer = DepartmentIssueRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = create_department_issue_request_op(
            request=request, data=dict(serializer.validated_data)
        )
        return api_success(data, request=request, status=code)


class DepartmentIssueRequestApproveView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [
        ("FR-INV", "issue_request", PermissionAction.APPROVE),
        ("FR-INV", "stock", PermissionAction.UPDATE),
    ]
    allowed_role_codes = ("R-01", "R-02", "R-13")
    audit_module_code = "FR-INV"
    audit_resource_type = "DepartmentIssueRequest"

    @extend_schema(
        operation_id="api_v1_inventory_requests_approve",
        summary="Approve a submitted departmental requisition",
        request=DepartmentIssueRequestApproveSerializer,
        responses={200: DepartmentIssueRequestSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request, issue_request_id):
        serializer = DepartmentIssueRequestApproveSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        code, data = approve_department_issue_request_op(
            request=request,
            issue_request_id=issue_request_id,
            note=serializer.validated_data.get("note", ""),
        )
        return api_success(data, request=request, status=code)


class DepartmentIssueRequestCancelView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = (
        "supply-chain",
        "doctor",
        "nursing",
        "pharmacy",
        "operation-theatre",
        "icu",
        "emergency",
        "maternity",
        "ipd",
        "laboratory",
        "radiology",
    )
    required_permissions = [
        ("FR-INV", "issue_request", PermissionAction.CANCEL),
        ("FR-INV", "issue_request", PermissionAction.UPDATE),
        ("FR-INV", "stock", PermissionAction.UPDATE),
    ]
    allowed_role_codes = ("R-01", "R-02", "R-03", "R-04", "R-06", "R-07", "R-08", "R-09", "R-13")
    audit_module_code = "FR-INV"
    audit_resource_type = "DepartmentIssueRequest"

    @extend_schema(
        operation_id="api_v1_inventory_requests_cancel",
        summary="Cancel a submitted or approved departmental requisition",
        request=DepartmentIssueRequestCancelSerializer,
        responses={200: DepartmentIssueRequestSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request, issue_request_id):
        serializer = DepartmentIssueRequestCancelSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        code, data = cancel_department_issue_request_op(
            request=request,
            issue_request_id=issue_request_id,
            reason=serializer.validated_data.get("reason", ""),
        )
        return api_success(data, request=request, status=code)


class DepartmentIssueRequestRejectView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [
        ("FR-INV", "issue_request", PermissionAction.REJECT),
        ("FR-INV", "stock", PermissionAction.UPDATE),
    ]
    allowed_role_codes = ("R-01", "R-02", "R-13")
    audit_module_code = "FR-INV"
    audit_resource_type = "DepartmentIssueRequest"

    @extend_schema(
        operation_id="api_v1_inventory_requests_reject",
        summary="Reject a submitted departmental requisition",
        request=DepartmentIssueRequestRejectSerializer,
        responses={200: DepartmentIssueRequestSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request, issue_request_id):
        serializer = DepartmentIssueRequestRejectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = reject_department_issue_request_op(
            request=request,
            issue_request_id=issue_request_id,
            reason=serializer.validated_data["reason"],
        )
        return api_success(data, request=request, status=code)


class StockIssueCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [
        ("FR-INV", "stock", PermissionAction.UPDATE),
        ("FR-INV", "issue_request", PermissionAction.APPROVE),
    ]
    allowed_role_codes = ("R-01", "R-13", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockMovement"

    @extend_schema(
        operation_id="api_v1_inventory_issues_create",
        summary="Issue stock via FEFO or reservation/requisition",
        request=StockIssueConsumeSerializer,
        responses={201: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request):
        serializer = StockIssueConsumeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = issue_or_consume_stock_op(
            request=request, data=dict(serializer.validated_data), is_consumption=False
        )
        return api_success(data, request=request, status=code)


class StockConsumptionCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "stock", PermissionAction.UPDATE)]
    allowed_role_codes = ("R-01", "R-13", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockMovement"

    @extend_schema(
        operation_id="api_v1_inventory_consumptions_create",
        summary="Record direct departmental stock consumption via FEFO or batch",
        request=StockIssueConsumeSerializer,
        responses={201: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request):
        serializer = StockIssueConsumeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = issue_or_consume_stock_op(
            request=request, data=dict(serializer.validated_data), is_consumption=True
        )
        return api_success(data, request=request, status=code)


class StockTransferListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    permission_map = {
        "GET": [
            ("FR-INV", "stock", PermissionAction.VIEW),
            ("FR-INV", "batches", PermissionAction.VIEW),
        ],
        "POST": [
            ("FR-INV", "stock", PermissionAction.TRANSFER),
            ("FR-INV", "stock", PermissionAction.UPDATE),
        ],
    }
    allowed_role_codes = ("R-01", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockTransfer"

    @extend_schema(
        operation_id="api_v1_inventory_transfers_list",
        summary="List inter-store stock transfers",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("source_store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("destination_store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
        ],
        responses={200: StockTransferSerializer(many=True), 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[
                ("FR-INV", "stock", PermissionAction.VIEW),
                ("FR-INV", "batches", PermissionAction.VIEW),
            ],
            allowed_role_codes=("R-01", "R-13", "R-15", "R-16"),
            audit_resource_type="StockTransfer",
        )
        qs = StockTransfer.objects.filter(source_store__hospital=actor.hospital, destination_store__hospital=actor.hospital)
        src_id = _uuid_filter(request, "source_store_id")
        dst_id = _uuid_filter(request, "destination_store_id")
        if actor.role_code == "R-13":
            assigned_ids = list(
                StoreUserAssignment.objects.filter(
                    user=actor.user, is_active=True, revoked_at__isnull=True, can_view=True
                ).values_list("store_id", flat=True)
            )
            if not assigned_ids:
                record_audit_event(
                    request=request,
                    actor_user=actor.user,
                    actor_role_code=actor.role_code,
                    action="auth.permission_denied",
                    module_code="FR-INV",
                    resource_type="StockTransfer",
                    outcome=AuditOutcome.DENIED,
                    reason="store_assignment_required",
                )
                raise PermissionDenied("Operator has no active inventory store assignments.")
            qs = qs.filter(
                Q(source_store_id__in=assigned_ids) & Q(destination_store_id__in=assigned_ids)
            )
        if src_id:
            assert_store_operator_access(
                request=request, actor=actor, store=get_object_or_404(Store, id=src_id)
            )
            qs = qs.filter(source_store_id=src_id)
        if dst_id:
            assert_store_operator_access(
                request=request, actor=actor, store=get_object_or_404(Store, id=dst_id)
            )
            qs = qs.filter(destination_store_id=dst_id)
        return paginate_queryset(qs, request, StockTransferSerializer)

    @extend_schema(
        operation_id="api_v1_inventory_transfers_create",
        summary="Atomically transfer stock between two authorized stores",
        request=StockTransferCreateSerializer,
        responses={201: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request):
        serializer = StockTransferCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = transfer_stock_op(request=request, data=dict(serializer.validated_data))
        return api_success(data, request=request, status=code)


class StockTransferReceiveView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "stock", PermissionAction.UPDATE)]
    allowed_role_codes = ("R-01", "R-13", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockTransfer"

    @extend_schema(operation_id="api_v1_inventory_transfers_receive", summary="Receive dispatched transfer stock into destination inventory", request=StockTransferReceiveSerializer, responses={201: dict, 400: dict, 403: dict, 404: dict, 409: dict}, tags=["Inventory"])
    def post(self, request, transfer_id):
        serializer = StockTransferReceiveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = receive_stock_transfer_op(request=request, transfer_id=transfer_id, data=dict(serializer.validated_data))
        return api_success(data, request=request, status=code)


class StockTransferReceiptListView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "stock", PermissionAction.VIEW)]
    allowed_role_codes = ("R-01", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockTransferReceipt"

    @extend_schema(responses={200: dict, 403: dict, 404: dict}, tags=["Inventory"])
    def get(self, request, transfer_id):
        actor = resolve_inventory_actor(request, required_permissions=self.required_permissions, allowed_role_codes=self.allowed_role_codes, audit_resource_type=self.audit_resource_type)
        transfer = get_object_or_404(StockTransfer, id=transfer_id)
        assert_store_operator_access(request=request, actor=actor, store=transfer.destination_store)
        return api_success(StockTransferReceiptSerializer(StockTransferReceipt.objects.filter(transfer=transfer), many=True).data, request=request)


class StockTransferDiscrepancyListView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "stock", PermissionAction.VIEW)]
    allowed_role_codes = ("R-01", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockTransferDiscrepancy"

    @extend_schema(responses={200: dict, 403: dict}, tags=["Inventory"])
    def get(self, request):
        actor = resolve_inventory_actor(request, required_permissions=self.required_permissions, allowed_role_codes=self.allowed_role_codes, audit_resource_type=self.audit_resource_type)
        qs = StockTransferDiscrepancy.objects.select_related("transfer__destination_store").filter(transfer__source_store__hospital=actor.hospital, transfer__destination_store__hospital=actor.hospital)
        if actor.role_code == "R-13":
            ids = StoreUserAssignment.objects.filter(user=actor.user, is_active=True, revoked_at__isnull=True, can_view=True).values_list("store_id", flat=True)
            qs = qs.filter(transfer__destination_store_id__in=ids)
        return paginate_queryset(qs, request, StockTransferDiscrepancySerializer)


class StockTransferDiscrepancyResolveView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "stock", PermissionAction.UPDATE)]
    allowed_role_codes = ("R-01", "R-13", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockTransferDiscrepancy"

    @extend_schema(request=StockTransferDiscrepancyResolveSerializer, responses={200: StockTransferDiscrepancySerializer, 400: dict, 403: dict, 404: dict, 409: dict}, tags=["Inventory"])
    def post(self, request, discrepancy_id):
        serializer = StockTransferDiscrepancyResolveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = resolve_stock_transfer_discrepancy_op(request=request, discrepancy_id=discrepancy_id, data=dict(serializer.validated_data))
        return api_success(data, request=request, status=code)


class StockReturnListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    permission_map = {
        "GET": [
            ("FR-INV", "stock", PermissionAction.VIEW),
            ("FR-INV", "batches", PermissionAction.VIEW),
        ],
        "POST": [
            ("FR-INV", "stock", PermissionAction.REVERSE),
            ("FR-INV", "stock", PermissionAction.CREATE),
        ],
    }
    allowed_role_codes = ("R-01", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockReturn"

    @extend_schema(
        operation_id="api_v1_inventory_returns_list",
        summary="List stock returns",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
        ],
        responses={200: StockReturnSerializer(many=True), 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[
                ("FR-INV", "stock", PermissionAction.VIEW),
                ("FR-INV", "batches", PermissionAction.VIEW),
            ],
            allowed_role_codes=("R-01", "R-13", "R-15", "R-16"),
            audit_resource_type="StockReturn",
        )
        qs = scope_store_queryset_for_actor(
            StockReturn.objects.all(),
            actor=actor,
            store_field="store",
            request=request,
            allow_hospital_read=True,
        )
        store_id = _uuid_filter(request, "store_id")
        if store_id:
            assert_store_operator_access(
                request=request, actor=actor, store=get_object_or_404(Store, id=store_id)
            )
            qs = qs.filter(store_id=store_id)
        return paginate_queryset(qs, request, StockReturnSerializer)

    @extend_schema(
        operation_id="api_v1_inventory_returns_create",
        summary="Record stock return with restock, quarantine, or disposal",
        request=StockReturnCreateSerializer,
        responses={201: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request):
        serializer = StockReturnCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = return_stock_op(request=request, data=dict(serializer.validated_data))
        return api_success(data, request=request, status=code)


class _BaseStockBatchLifecycleView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "stock", PermissionAction.UPDATE)]
    allowed_role_codes = ("R-01", "R-13", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockBatch"
    lifecycle_action = ""

    def _handle(self, request, batch_id):
        serializer = BatchLifecycleActionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        code, data = batch_lifecycle_action_op(
            request=request,
            batch_id=batch_id,
            action=self.lifecycle_action,
            reason=serializer.validated_data.get("reason", ""),
        )
        return api_success(data, request=request, status=code)


class StockBatchQuarantineView(_BaseStockBatchLifecycleView):
    lifecycle_action = "quarantine"

    @extend_schema(
        operation_id="api_v1_inventory_batches_quarantine",
        summary="Place a stock batch into quarantine",
        request=BatchLifecycleActionSerializer,
        responses={200: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request, batch_id):
        return self._handle(request, batch_id)


class StockBatchReleaseQuarantineView(_BaseStockBatchLifecycleView):
    lifecycle_action = "release_quarantine"

    @extend_schema(
        operation_id="api_v1_inventory_batches_release_quarantine",
        summary="Release a non-expired batch from quarantine back to available",
        request=BatchLifecycleActionSerializer,
        responses={200: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request, batch_id):
        return self._handle(request, batch_id)


class StockBatchDisposeView(_BaseStockBatchLifecycleView):
    lifecycle_action = "dispose"

    @extend_schema(
        operation_id="api_v1_inventory_batches_dispose",
        summary="Dispose a quarantined, blocked, or expired stock batch",
        request=BatchLifecycleActionSerializer,
        responses={200: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request, batch_id):
        return self._handle(request, batch_id)


def filter_inventory_movements(qs, request):
    item_id = _uuid_filter(request, "item_id")
    batch_id = _uuid_filter(request, "batch_id")
    if item_id:
        qs = qs.filter(inventory_item_id=item_id)
    if batch_id:
        qs = qs.filter(stock_batch_id=batch_id)
    category = request.query_params.get("category")
    if category and category != "all":
        qs = qs.filter(inventory_item__category=category)
    mtype = request.query_params.get("movement_type")
    if mtype:
        if mtype not in StockMovementType.values:
            raise ValidationError({"movement_type": "Unsupported movement_type."})
        qs = qs.filter(movement_type=mtype)
    for name in ("date_from", "date_to"):
        raw = (request.query_params.get(name) or "").strip()
        if raw:
            try:
                day = date.fromisoformat(raw)
                if name == "date_to":
                    day += timedelta(days=1)
                bound = datetime.combine(day, time.min, tzinfo=IST_ZONE)
            except (ValueError, OverflowError) as exc:
                raise ValidationError({name: "Use YYYY-MM-DD format."}) from exc
            qs = qs.filter(**{("occurred_at__gte" if name == "date_from" else "occurred_at__lt"): bound})
    search = (request.query_params.get("search") or "").strip()
    if search:
        qs = qs.filter(Q(movement_number__icontains=search) | Q(reference_number__icontains=search) | Q(reason__icontains=search) | Q(source_module__icontains=search))
    return qs


class StockMovementListView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [
        ("FR-INV", "movement", PermissionAction.VIEW),
        ("FR-INV", "batches", PermissionAction.VIEW),
    ]
    allowed_role_codes = ("R-01", "R-02", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockMovement"

    @extend_schema(
        operation_id="api_v1_inventory_movements_list",
        summary="List immutable stock movement ledger entries",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("item_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("batch_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter(
                "movement_type",
                OpenApiTypes.STR,
                OpenApiParameter.QUERY,
                enum=StockMovementType.values,
            ),
            OpenApiParameter("date_from", OpenApiTypes.DATE, OpenApiParameter.QUERY),
            OpenApiParameter("date_to", OpenApiTypes.DATE, OpenApiParameter.QUERY),
            OpenApiParameter("search", OpenApiTypes.STR, OpenApiParameter.QUERY),
            OpenApiParameter("ordering", OpenApiTypes.STR, OpenApiParameter.QUERY),
        ],
        responses={200: StockMovementSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        actor = resolve_inventory_actor(
            request, require_all=True,
            required_permissions=[
                ("FR-INV", "movement", PermissionAction.VIEW),
                ("FR-INV", "batches", PermissionAction.VIEW),
            ],
            allowed_role_codes=("R-01", "R-02", "R-13", "R-15", "R-16"),
            audit_resource_type="StockMovement",
        )
        qs = scope_store_queryset_for_actor(
            StockMovement.objects.all(),
            actor=actor,
            store_field="store",
            request=request,
            allow_hospital_read=True,
        )
        store_id = _uuid_filter(request, "store_id")
        if store_id:
            store_obj = get_object_or_404(Store, id=store_id)
            assert_store_operator_access(request=request, actor=actor, store=store_obj)
            qs = qs.filter(store_id=store_id)
        qs = filter_inventory_movements(qs, request)
        ordering = parse_ordering_param(
            request,
            allowed=("occurred_at", "-occurred_at", "movement_number", "-movement_number", "total_value", "-total_value"),
            default="-occurred_at",
        )
        return paginate_queryset(qs.order_by(ordering, "-id"), request, StockMovementSerializer)


class PhysicalVerificationListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    permission_map = {
        "GET": [("FR-INV", "verification", PermissionAction.VIEW)],
        "POST": [("FR-INV", "verification", PermissionAction.CREATE)],
    }
    allowed_role_codes = ("R-01", "R-02", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "PhysicalVerificationCount"

    @extend_schema(
        operation_id="api_v1_inventory_verifications_list",
        summary="List physical stock verification sheets",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
        ],
        responses={200: PhysicalVerificationCountSerializer(many=True), 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[("FR-INV", "verification", PermissionAction.VIEW)],
            allowed_role_codes=("R-01", "R-02", "R-13", "R-15", "R-16"),
            audit_resource_type="PhysicalVerificationCount",
        )
        qs = scope_store_queryset_for_actor(
            PhysicalVerificationCount.objects.prefetch_related("lines"),
            actor=actor,
            store_field="store",
            request=request,
            allow_hospital_read=True,
        )
        store_id = _uuid_filter(request, "store_id")
        if store_id:
            assert_store_operator_access(
                request=request, actor=actor, store=get_object_or_404(Store, id=store_id)
            )
            qs = qs.filter(store_id=store_id)
        return paginate_queryset(qs, request, PhysicalVerificationCountSerializer)

    @extend_schema(
        operation_id="api_v1_inventory_verifications_create",
        summary="Record physical verification counts and compute batch variances",
        request=PhysicalVerificationCreateSerializer,
        responses={201: PhysicalVerificationCountSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def post(self, request):
        serializer = PhysicalVerificationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = create_physical_verification_op(
            request=request, data=dict(serializer.validated_data)
        )
        return api_success(data, request=request, status=code)


class PhysicalVerificationActivateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "verification", PermissionAction.UPDATE)]
    allowed_role_codes = ("R-01", "R-13", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "PhysicalVerificationCount"
    @extend_schema(
        request=None,
        responses={200: PhysicalVerificationCountSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request, verification_id):
        code, data = activate_scheduled_verification_op(request=request, verification_id=verification_id)
        return api_success(data, request=request, status=code)


class PhysicalVerificationRecountRequestView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "verification", PermissionAction.APPROVE)]
    allowed_role_codes = ("R-01", "R-02", "R-13", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "PhysicalVerificationCount"
    @extend_schema(
        request=PhysicalVerificationRecountSerializer,
        responses={200: PhysicalVerificationCountSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request, verification_id):
        serializer = PhysicalVerificationRecountSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = request_verification_recount_op(request=request, verification_id=verification_id, reason=serializer.validated_data.get("reason", ""))
        return api_success(data, request=request, status=code)


class _PhysicalVerificationSubmitView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "verification", PermissionAction.UPDATE)]
    allowed_role_codes = ("R-01", "R-13", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "PhysicalVerificationCount"
    recount = False
    @extend_schema(
        request=PhysicalVerificationRecountSerializer,
        responses={200: PhysicalVerificationCountSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request, verification_id):
        serializer = PhysicalVerificationRecountSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = submit_physical_verification_op(request=request, verification_id=verification_id, lines=serializer.validated_data.get("lines", []), recount=self.recount)
        return api_success(data, request=request, status=code)


class PhysicalVerificationSubmitView(_PhysicalVerificationSubmitView):
    """Submit count results captured against the locked baseline."""


class PhysicalVerificationRecountSubmitView(_PhysicalVerificationSubmitView):
    recount = True


class PhysicalVerificationReviewView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    required_permissions = [("FR-INV", "verification", PermissionAction.APPROVE)]
    allowed_role_codes = ("R-01", "R-02", "R-13", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "PhysicalVerificationCount"
    @extend_schema(operation_id="api_v1_inventory_verifications_review", summary="Independently review a submitted count and hand variances to dual-control adjustment approval", request=PhysicalVerificationReviewSerializer, responses={200: PhysicalVerificationCountSerializer}, tags=["Inventory"])
    def post(self, request, verification_id):
        serializer = PhysicalVerificationReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = review_physical_verification_op(request=request, verification_id=verification_id, data=dict(serializer.validated_data))
        return api_success(data, request=request, status=code)


class StockAdjustmentListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain",)
    permission_map = {
        "GET": [("FR-INV", "adjustment", PermissionAction.VIEW)],
        "POST": [("FR-INV", "adjustment", PermissionAction.CREATE)],
    }
    allowed_role_codes = ("R-01", "R-02", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockAdjustmentRequest"

    @extend_schema(
        operation_id="api_v1_inventory_adjustments_list",
        summary="List stock adjustment requests",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("status", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=AdjustmentStatus.values),
        ],
        responses={200: StockAdjustmentRequestSerializer(many=True), 401: dict, 403: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        actor = resolve_inventory_actor(
            request,
            required_permissions=[("FR-INV", "adjustment", PermissionAction.VIEW)],
            allowed_role_codes=("R-01", "R-02", "R-13", "R-15", "R-16"),
            audit_resource_type="StockAdjustmentRequest",
        )
        qs = scope_store_queryset_for_actor(
            StockAdjustmentRequest.objects.all(),
            actor=actor,
            store_field="store",
            request=request,
            allow_hospital_read=True,
        )
        store_id = _uuid_filter(request, "store_id")
        if store_id:
            assert_store_operator_access(
                request=request, actor=actor, store=get_object_or_404(Store, id=store_id)
            )
            qs = qs.filter(store_id=store_id)
        st = request.query_params.get("status")
        if st:
            if st not in AdjustmentStatus.values:
                raise ValidationError({"status": "Unsupported adjustment status."})
            qs = qs.filter(status=st)
        return paginate_queryset(qs, request, StockAdjustmentRequestSerializer)

    @extend_schema(
        operation_id="api_v1_inventory_adjustments_create",
        summary="Request a dual-control stock adjustment",
        request=StockAdjustmentCreateSerializer,
        responses={201: StockAdjustmentRequestSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def post(self, request):
        serializer = StockAdjustmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = request_stock_adjustment_op(
            request=request, data=dict(serializer.validated_data)
        )
        return api_success(data, request=request, status=code)


class _BaseStockAdjustmentDecisionView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "administration", "management")
    required_permissions = [("FR-INV", "adjustment", PermissionAction.APPROVE)]
    allowed_role_codes = ("R-01", "R-02", "R-13")
    audit_module_code = "FR-INV"
    audit_resource_type = "StockAdjustmentRequest"
    decision = ""

    def _handle(self, request, adjustment_id):
        serializer = StockAdjustmentDecisionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        code, data = decide_stock_adjustment_op(
            request=request,
            adjustment_id=adjustment_id,
            decision=self.decision,
            decision_notes=serializer.validated_data.get("decision_notes", ""),
        )
        return api_success(data, request=request, status=code)


class StockAdjustmentApproveView(_BaseStockAdjustmentDecisionView):
    decision = "approve"

    @extend_schema(
        operation_id="api_v1_inventory_adjustments_approve",
        summary="Approve a pending stock adjustment (dual-control)",
        request=StockAdjustmentDecisionSerializer,
        responses={200: StockAdjustmentRequestSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request, adjustment_id):
        return self._handle(request, adjustment_id)


class StockAdjustmentRejectView(_BaseStockAdjustmentDecisionView):
    decision = "reject"

    @extend_schema(
        operation_id="api_v1_inventory_adjustments_reject",
        summary="Reject a pending stock adjustment (dual-control)",
        request=StockAdjustmentDecisionSerializer,
        responses={200: StockAdjustmentRequestSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Inventory"],
    )
    def post(self, request, adjustment_id):
        return self._handle(request, adjustment_id)


class InventoryAlertsView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "management")
    required_permissions = [
        ("FR-INV", "alerts", PermissionAction.VIEW),
        ("FR-INV", "batches", PermissionAction.VIEW),
    ]
    allowed_role_codes = ("R-01", "R-02", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "InventoryAlerts"

    @extend_schema(
        operation_id="api_v1_inventory_alerts_retrieve",
        summary="Retrieve reorder, maximum-level, expiry, and quarantine alerts",
        parameters=[
            OpenApiParameter("store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("expiry_window_days", OpenApiTypes.INT, OpenApiParameter.QUERY),
        ],
        responses={200: dict, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        actor = resolve_inventory_actor(
            request, require_all=True,
            required_permissions=[
                ("FR-INV", "alerts", PermissionAction.VIEW),
                ("FR-INV", "batches", PermissionAction.VIEW),
            ],
            allowed_workspaces=("supply-chain", "management"),
            allowed_role_codes=("R-01", "R-02", "R-13", "R-15", "R-16"),
            audit_resource_type="InventoryAlerts",
        )
        store_id = _uuid_filter(request, "store_id")
        raw_days = request.query_params.get("expiry_window_days", "30")
        try:
            days = int(raw_days)
            if days < 0 or days > 365:
                raise ValueError
        except ValueError as exc:
            raise ValidationError({"expiry_window_days": "Must be an integer between 0 and 365."}) from exc
        alert_type = request.query_params.get("alert_type")
        allowed = {"low_stock": "low_stock_items", "maximum": "maximum_level_breaches", "expired": "expired_batches", "expiring": "near_expiry_batches", "quarantined": "quarantined_batches"}
        if alert_type and alert_type not in allowed:
            raise ValidationError({"alert_type": "Unsupported alert type."})
        data = build_inventory_alerts(actor=actor, store_id=store_id, expiry_window_days=days, category=request.query_params.get("category"))
        if alert_type:
            data = {"as_of_date": data["as_of_date"], "alert_type": alert_type, "results": data[allowed[alert_type]]}
        return api_success(data, request=request)


class InventoryOverviewView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "management")
    required_permissions = [("FR-INV", "stock", PermissionAction.VIEW), ("FR-INV", "batches", PermissionAction.VIEW)]
    allowed_role_codes = ("R-01", "R-02", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "InventoryOverview"
    @extend_schema(operation_id="api_v1_inventory_overview", summary="Authorized inventory overview and operational action queue", parameters=[OpenApiParameter("store", OpenApiTypes.STR, OpenApiParameter.QUERY), OpenApiParameter("category", OpenApiTypes.STR, OpenApiParameter.QUERY), OpenApiParameter("period", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=["7d", "30d", "90d", "365d"])], responses={200: dict}, tags=["Inventory"])
    def get(self, request):
        actor = resolve_inventory_actor(request, require_all=True, required_permissions=self.required_permissions, allowed_workspaces=self.allowed_workspaces, allowed_role_codes=self.allowed_role_codes, audit_resource_type=self.audit_resource_type)
        raw_store, raw_category, raw_period = request.query_params.get("store", "all"), request.query_params.get("category", "all"), request.query_params.get("period", "30d")
        if raw_period not in {"7d", "30d", "90d", "365d"}:
            raise ValidationError({"period": "Use 7d, 30d, 90d, or 365d."})
        store_id = None if raw_store == "all" else _uuid_filter(request, "store")
        if raw_store != "all" and store_id is None:
            raise ValidationError({"store": "Use all or a store UUID."})
        detail = request.query_params.get("detail")
        if detail:
            extra = {
                "active_items": None, "valuation": "valuation",
                **{f"health:{key}": None for key in ("healthy", "low_stock", "out_of_stock", "unclassified")},
                **{f"expiry:{key}": None for key in ("expired", "0_30_days", "31_60_days", "61_90_days")},
                "queue:requests": "issue_request", "queue:transfers": "stock",
                "queue:adjustments": "adjustment", "queue:verifications": "verification",
                "queue:quarantine": None,
            }
            if detail not in extra and not detail.startswith(("category:", "movement:", "movement-id:")):
                raise ValidationError({"detail": "Unsupported dashboard detail."})
            resource = "valuation" if detail.startswith("category:") else "movement" if detail.startswith(("movement:", "movement-id:")) else extra.get(detail)
            if resource:
                resolve_inventory_actor(request, require_all=True, required_permissions=[("FR-INV", resource, PermissionAction.VIEW)], allowed_workspaces=self.allowed_workspaces, allowed_role_codes=self.allowed_role_codes, audit_resource_type=self.audit_resource_type)
        resources = {resource for resource in ("valuation", "movement", "issue_request", "stock", "adjustment", "verification")
                     if has_scoped_permission(actor.user, actor.grant, module_code="FR-INV", resource_code=resource, action=PermissionAction.VIEW)}
        data = build_inventory_overview(actor=actor, store_id=store_id, category=None if raw_category == "all" else raw_category, period_days=int(raw_period[:-1]), detail=detail, resources=resources)
        if detail:
            try:
                page = int(request.query_params.get("page", "1"))
                if page < 1:
                    raise ValueError
            except ValueError as exc:
                raise ValidationError({"page": "Use a positive integer."}) from exc
            rows = data.pop("rows")
            data.update(count=len(rows), results=rows[(page - 1) * 50:page * 50], page=page)
        return api_success(data, request=request)


class InventoryValuationView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "management", "finance")
    required_permissions = [
        ("FR-INV", "valuation", PermissionAction.VIEW),
        ("FR-INV", "batches", PermissionAction.VIEW),
    ]
    allowed_role_codes = ("R-01", "R-02", "R-11", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "InventoryValuation"

    @extend_schema(
        operation_id="api_v1_inventory_valuation_retrieve",
        summary="Retrieve Decimal INR stock valuation breakdown by store and category",
        parameters=[OpenApiParameter("store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY)],
        responses={200: dict, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        actor = resolve_inventory_actor(
            request, require_all=True,
            required_permissions=[
                ("FR-INV", "valuation", PermissionAction.VIEW),
                ("FR-INV", "batches", PermissionAction.VIEW),
            ],
            allowed_workspaces=("supply-chain", "management", "finance"),
            allowed_role_codes=("R-01", "R-02", "R-11", "R-13", "R-15", "R-16"),
            audit_resource_type="InventoryValuation",
        )
        store_id = _uuid_filter(request, "store_id")
        data = build_stock_valuation(actor=actor, store_id=store_id, category=request.query_params.get("category"))
        return api_success(data, request=request)


class InventoryReconciliationView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "management", "finance")
    required_permissions = [
        ("FR-INV", "reconciliation", PermissionAction.VIEW),
        ("FR-INV", "movement", PermissionAction.VIEW),
    ]
    allowed_role_codes = ("R-01", "R-02", "R-11", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "InventoryReconciliation"

    @extend_schema(
        operation_id="api_v1_inventory_reconciliation_retrieve",
        summary="Verify 1:1 reconciliation between stock batch balances and immutable movement sums",
        parameters=[OpenApiParameter("store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY)],
        responses={200: dict, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def get(self, request):
        actor = resolve_inventory_actor(
            request, require_all=True,
            required_permissions=[
                ("FR-INV", "reconciliation", PermissionAction.VIEW),
                ("FR-INV", "movement", PermissionAction.VIEW),
            ],
            allowed_workspaces=("supply-chain", "management", "finance"),
            allowed_role_codes=("R-01", "R-02", "R-11", "R-13", "R-15", "R-16"),
            audit_resource_type="InventoryReconciliation",
        )
        store_id = _uuid_filter(request, "store_id")
        data = reconcile_stock_ledger(actor=actor, store_id=store_id)
        return api_success(data, request=request)


class TransferReconciliationView(InventoryReconciliationView):
    audit_resource_type = "InventoryTransferReconciliation"
    @extend_schema(operation_id="api_v1_inventory_transfers_reconciliation", summary="Reconcile in-transit and unresolved transfer quantities and valuation", parameters=[OpenApiParameter("store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY)], responses={200: dict}, tags=["Inventory"])
    def get(self, request):
        actor = resolve_inventory_actor(request, require_all=True, required_permissions=self.required_permissions, allowed_workspaces=self.allowed_workspaces, allowed_role_codes=self.allowed_role_codes, audit_resource_type=self.audit_resource_type)
        return api_success(build_transfer_reconciliation(actor=actor, store_id=_uuid_filter(request, "store_id")), request=request)


class InventoryExportView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "management", "finance")
    required_permissions = [
        ("FR-INV", "report", PermissionAction.EXPORT),
        ("FR-INV", "stock", PermissionAction.EXPORT),
        ("FR-INV", "movement", PermissionAction.VIEW),
        ("FR-INV", "valuation", PermissionAction.VIEW),
    ]
    allowed_role_codes = ("R-01", "R-02", "R-11", "R-13", "R-15", "R-16")
    audit_module_code = "FR-INV"
    audit_resource_type = "InventoryReport"

    @extend_schema(
        operation_id="api_v1_inventory_report_export",
        summary="Export authorized Inventory report (movements, batches, valuation, reconciliation) as PDF or Excel",
        parameters=[
            OpenApiParameter("file_type", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=["pdf", "xlsx"]),
            OpenApiParameter("store_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
        ],
        responses={200: OpenApiTypes.BINARY, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Inventory"],
    )
    def get(self, request, resource: str):
        if resource not in ("movements", "batches", "valuation", "reconciliation"):
            raise ValidationError({"resource": "Unsupported inventory export resource."})
        fmt = request.query_params.get("file_type", "pdf")
        if fmt not in ("pdf", "xlsx"):
            raise ValidationError({"file_type": "file_type must be pdf or xlsx."})
        actor = resolve_inventory_actor(
            request, require_all=True,
            required_permissions=self.required_permissions,
            allowed_workspaces=self.allowed_workspaces,
            allowed_role_codes=self.allowed_role_codes,
            audit_resource_type=self.audit_resource_type,
        )
        store_id = _uuid_filter(request, "store_id")
        if store_id:
            assert_store_operator_access(actor=actor, store=get_object_or_404(Store, id=store_id))
        if resource == "movements":
            qs = scope_store_queryset_for_actor(StockMovement.objects.select_related("store", "inventory_item").all(), actor=actor, store_field="store", request=request, allow_hospital_read=True)
            if store_id:
                assert_store_operator_access(actor=actor, store=get_object_or_404(Store, id=store_id))
                qs = qs.filter(store_id=store_id)
            qs = filter_inventory_movements(qs, request)
            if qs.count() > 10000:
                raise ValidationError("Narrow the report to at most 10,000 records.")
            headers = ["Movement #", "Type", "Store", "Item", "Qty Delta", "Unit Cost", "Total Value", "Occurred At"]
            rows = [[m.movement_number, m.movement_type, m.store.store_code, m.inventory_item.item_code, str(m.quantity_delta), str(m.unit_cost), str(m.total_value), m.occurred_at.isoformat()] for m in qs.order_by("-occurred_at", "-id")]
        elif resource == "batches":
            qs = scope_store_queryset_for_actor(StockBatch.objects.select_related("store", "inventory_item").all(), actor=actor, store_field="store", request=request, allow_hospital_read=True)
            if store_id:
                qs = qs.filter(store_id=store_id)
            if qs.count() > 10000:
                raise ValidationError("Narrow the report to at most 10,000 records.")
            headers = ["Store", "Item", "Batch #", "Status", "Expiry", "On Hand", "Reserved", "Available", "Unit Cost"]
            rows = [[b.store.store_code, b.inventory_item.item_code, b.batch_number or "", b.status, b.expiry_date.isoformat() if b.expiry_date else "", str(b.quantity_on_hand), str(b.reserved_quantity), str(b.available_quantity), str(b.unit_cost)] for b in qs.order_by("store__store_code", "inventory_item__item_code")]
        elif resource == "valuation":
            val = build_stock_valuation(actor=actor, store_id=store_id, category=request.query_params.get("category"))
            headers = ["Store Code", "Store Name", "Total Value (INR)", "Reserved Value (INR)", "Available Value (INR)"]
            rows = [[r["store_code"], r["store_name"], r["total_value_inr"], r["reserved_value_inr"], r["available_value_inr"]] for r in val["by_store"]]
        else:
            rec = reconcile_stock_ledger(actor=actor, store_id=store_id)
            headers = ["Batch ID", "Store", "Item", "Batch QOH", "Ledger QOH", "Batch Reserved", "Ledger Reserved"]
            rows = [[m["batch_id"], m["store_code"], m["item_code"], m["batch_qoh"], m["ledger_qoh"], m["batch_reserved"], m["ledger_reserved"]] for m in rec["mismatched_batches"]]
            if not rows:
                rows = [["ALL", "ALL", f"Matched {rec['matched_batches']} / {rec['total_batches']}", "-", "-", "-", "-"]]

        from apps.reporting.exports import build_reporting_pdf, build_reporting_xlsx
        import uuid as _uuid

        ref = str(_uuid.uuid4())
        hospital_name = actor.hospital.hospital_name if actor.hospital else "NextCare Hospital"
        kwargs = dict(
            hospital_name=hospital_name,
            report_title=f"Inventory {resource.title()} Report",
            export_reference=ref,
            metadata_rows=[("Filters", request.query_params.urlencode() or "None"), ("Row count", str(len(rows)))],
            sections=[{"title": f"Inventory {resource}", "headers": headers, "rows": rows}],
            privacy_notice="Confidential. Authorized hospital use only.",
        )
        data = build_reporting_pdf(**kwargs, hospital_lines=[]) if fmt == "pdf" else build_reporting_xlsx(**kwargs)
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="inventory.report.exported",
            module_code="FR-INV",
            resource_type="InventoryReport",
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"resource": resource, "format": fmt, "count": len(rows), "reference": ref},
        )
        response = HttpResponse(data, content_type="application/pdf" if fmt == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = f'attachment; filename="inventory-{resource}.{fmt}"'
        response["Cache-Control"] = "no-store"
        return response
