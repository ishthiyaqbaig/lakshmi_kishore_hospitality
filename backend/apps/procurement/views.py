from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.views import APIView

from apps.inventory.models import Store
from apps.administration.models import Department
from apps.administration.services import active_hospital_for_grant
from apps.common.exceptions import api_error
from apps.common.queries import paginate_queryset, parse_bool_param
from apps.common.responses import api_success
from apps.iam.models import PermissionAction, RolePermission, ScopeType
from apps.iam.permissions import PortalPermission
from apps.iam.services import active_grants_for_user
from apps.notifications.models import NotificationPriority
from apps.notifications.services import try_notify_scoped_recipients

from .contracts import (
    get_ap_pending_handoffs_contract,
    get_procurement_summary_for_reporting,
)
from .models import (
    AccountsPayableHandoff,
    GoodsReceipt,
    ProcurementApprovalPolicy,
    PurchaseOrder,
    PurchaseRequisition,
    PurchaseReturn,
    PurchaseReturnLine,
    RequestForQuotation,
    Supplier,
    SupplierInvoice,
    SupplierQuotation,
)
from .serializers import (
    AccountsPayableHandoffSerializer,
    ApprovalDecisionSerializer,
    GoodsReceiptCreateSerializer,
    GoodsReceiptInspectionSerializer,
    GoodsReceiptSerializer,
    ProcurementApprovalPolicyCreateSerializer,
    ProcurementApprovalPolicySerializer,
    ProcurementApprovalPolicyUpdateSerializer,
    PurchaseOrderCreateSerializer,
    PurchaseOrderSerializer,
    PurchaseRequisitionCreateSerializer,
    PurchaseRequisitionSerializer,
    PurchaseReturnCreateSerializer,
    PurchaseReturnDispatchSerializer,
    PurchaseReturnSerializer,
    QuotationComparisonSerializer,
    RejectDecisionSerializer,
    RequestForQuotationCreateSerializer,
    RequestForQuotationSerializer,
    SupplierCreateSerializer,
    SupplierInvoiceCreateSerializer,
    SupplierInvoiceMatchSerializer,
    SupplierInvoiceSerializer,
    SupplierPatchSerializer,
    SupplierQuotationCreateSerializer,
    SupplierQuotationSerializer,
    SupplierSerializer,
)
from .services import (
    ProcurementPolicyPending,
    _execute_optional_idempotent,
    _resolve_hospital,
    approve_policy,
    approve_record,
    cancel_record,
    close_rfq,
    compare_quotations,
    compare_supplier_invoice,
    create_approval_policy,
    visible_approval_policies,
    create_goods_receipt,
    create_purchase_order,
    create_purchase_return,
    create_quotation,
    create_requisition,
    create_rfq,
    create_supplier,
    create_supplier_invoice,
    dispatch_purchase_return,
    handoff_supplier_invoice_to_ap,
    inspect_goods_receipt,
    post_goods_receipt_to_inventory,
    reject_record,
    select_quotation,
    submit_purchase_order,
    submit_requisition,
    update_supplier,
)

ROLES = ("R-01", "R-02", "R-11", "R-13", "R-15", "R-16")
WORKSPACE = ("supply-chain",)


def _policy_pending_response(request, exc):
    return api_error(
        code="PROCUREMENT_POLICY_PENDING",
        message=str(exc),
        status_code=status.HTTP_409_CONFLICT,
        request=request,
    )


def _authorized_department_id(request, resource_code, action):
    grant = getattr(request, "active_grant", None)
    if grant is None:
        raise PermissionDenied("An active workspace grant is required.")
    scope_types = set(
        RolePermission.objects.filter(
            role=grant.user_role.role,
            permission__module_code="FR-PRO",
            permission__resource_code=resource_code,
            permission__action=action,
        ).values_list("scope_type", flat=True)
    )
    if ScopeType.HOSPITAL in scope_types:
        return None
    if ScopeType.DEPARTMENT in scope_types:
        department_id = grant.user_role.department_id
        if department_id is not None:
            return department_id
    raise PermissionDenied("An authorized department assignment is required.")


def _require_hospital_scope(request, resource_code, action):
    if _authorized_department_id(request, resource_code, action) is not None:
        raise PermissionDenied("This shared resource requires hospital-scoped permission.")


def _grant_department_for_permission(request):
    grant_id = getattr(request.auth, "active_grant_id", None)
    if not grant_id or not request.user.is_authenticated:
        return None
    grant = active_grants_for_user(request.user).filter(id=grant_id).first()
    return grant.user_role.department_id if grant else None


class RequisitionDepartmentScopeMixin:
    def get_permission_department_id(self, request):
        if request.method == "POST" and request.data.get("department_id"):
            return request.data["department_id"]

        requisition_id = getattr(self, "kwargs", {}).get("requisition_id")
        if requisition_id:
            return (
                PurchaseRequisition.objects.filter(id=requisition_id)
                .values_list("department_id", flat=True)
                .first()
            )

        requested_department_id = request.query_params.get("department_id")
        if requested_department_id:
            return requested_department_id

        return _grant_department_for_permission(request)


class RequisitionReferenceScopeMixin:
    def get_permission_department_id(self, request):
        requisition_id = (
            request.data.get("requisition_id")
            if request.method == "POST"
            else request.query_params.get("requisition_id")
        )
        requisition_id = requisition_id or getattr(self, "kwargs", {}).get("requisition_id")
        if not requisition_id and getattr(self, "kwargs", {}).get("rfq_id"):
            requisition_id = (
                RequestForQuotation.objects.filter(id=self.kwargs["rfq_id"])
                .values_list("requisition_id", flat=True)
                .first()
            )
        if not requisition_id and getattr(self, "kwargs", {}).get("quotation_id"):
            requisition_id = (
                SupplierQuotation.objects.filter(id=self.kwargs["quotation_id"])
                .values_list("requisition_id", flat=True)
                .first()
            )
        if requisition_id:
            return (
                PurchaseRequisition.objects.filter(id=requisition_id)
                .values_list("department_id", flat=True)
                .first()
            )
        return _grant_department_for_permission(request)


class PurchaseOrderReferenceScopeMixin:
    def get_permission_department_id(self, request):
        order_id = getattr(self, "kwargs", {}).get("order_id")
        if order_id:
            return (
                PurchaseOrder.objects.filter(id=order_id)
                .values_list("requisition__department_id", flat=True)
                .first()
            )
        if request.method == "POST":
            requisition_id = request.data.get("requisition_id")
            if requisition_id:
                return (
                    PurchaseRequisition.objects.filter(id=requisition_id)
                    .values_list("department_id", flat=True)
                    .first()
                )
            quotation_id = request.data.get("quotation_id")
            if quotation_id:
                return (
                    SupplierQuotation.objects.filter(id=quotation_id)
                    .values_list("requisition__department_id", flat=True)
                    .first()
                )
        return _grant_department_for_permission(request)


class GoodsReceiptDepartmentScopeMixin:
    def get_permission_department_id(self, request):
        receipt_id = getattr(self, "kwargs", {}).get("receipt_id")
        if receipt_id:
            return (
                GoodsReceipt.objects.filter(id=receipt_id)
                .values_list("purchase_order__requisition__department_id", flat=True)
                .first()
            )

        purchase_order_id = (
            request.data.get("purchase_order_id")
            if request.method == "POST"
            else request.query_params.get("purchase_order_id")
        )
        if purchase_order_id:
            return (
                PurchaseOrder.objects.filter(id=purchase_order_id)
                .values_list("requisition__department_id", flat=True)
                .first()
            )
        return _grant_department_for_permission(request)


class SupplierInvoiceDepartmentScopeMixin:
    def get_permission_department_id(self, request):
        invoice_id = getattr(self, "kwargs", {}).get("invoice_id")
        if invoice_id:
            return (
                SupplierInvoice.objects.filter(id=invoice_id)
                .values_list("purchase_order__requisition__department_id", flat=True)
                .first()
            )

        purchase_order_id = (
            request.data.get("purchase_order_id")
            if request.method == "POST"
            else request.query_params.get("purchase_order_id")
        )
        if purchase_order_id:
            return (
                PurchaseOrder.objects.filter(id=purchase_order_id)
                .values_list("requisition__department_id", flat=True)
                .first()
            )
        return _grant_department_for_permission(request)


class ApprovalPolicyListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "administration")
    allowed_role_codes = ("R-01", "R-02", "R-13", "R-15", "R-16")
    permission_map = {
        "GET": [("FR-PRO", "approval_policies", PermissionAction.VIEW)],
        "POST": [("FR-PRO", "approval_policies", PermissionAction.CONFIGURE)],
    }
    audit_module_code = "FR-PRO"
    audit_resource_type = "ProcurementApprovalPolicy"

    @extend_schema(
        operation_id="api_v1_procurement_approval_policies_list",
        summary="List configurable procurement approval policies",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
        ],
        responses={200: ProcurementApprovalPolicySerializer(many=True), 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def get(self, request):
        _require_hospital_scope(request, "approval_policies", PermissionAction.VIEW)
        return paginate_queryset(
            visible_approval_policies(request).select_related("departmentalapprovalversion"), request, ProcurementApprovalPolicySerializer
        )

    @extend_schema(
        operation_id="api_v1_procurement_approval_policies_create",
        summary="Configure a pending procurement approval policy (requires separate approver)",
        request=ProcurementApprovalPolicyCreateSerializer,
        responses={201: ProcurementApprovalPolicySerializer, 400: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def post(self, request):
        _require_hospital_scope(request, "approval_policies", PermissionAction.CONFIGURE)
        serializer = ProcurementApprovalPolicyCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = _execute_optional_idempotent(
            request=request,
            scope="procurement.policy.create",
            payload=request.data,
            require_key=True,
            work_fn=lambda: (
                status.HTTP_201_CREATED,
                ProcurementApprovalPolicySerializer(
                    create_approval_policy(request=request, data=dict(serializer.validated_data))
                ).data,
            ),
        )
        return api_success(data, request=request, status=code)

class ApprovalPolicyDetailView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "administration")
    allowed_role_codes = ("R-01", "R-02", "R-13", "R-15", "R-16")
    permission_map = {
        "GET": [("FR-PRO", "approval_policies", PermissionAction.VIEW)],
        "PATCH": [("FR-PRO", "approval_policies", PermissionAction.CONFIGURE)],
        "DELETE": [("FR-PRO", "approval_policies", PermissionAction.CONFIGURE)],
    }
    audit_module_code = "FR-PRO"
    audit_resource_type = "ProcurementApprovalPolicy"

    @extend_schema(
        operation_id="api_v1_procurement_approval_policy_retrieve",
        summary="Retrieve a procurement approval policy",
        responses={200: ProcurementApprovalPolicySerializer, 401: dict, 403: dict, 404: dict},
        tags=["Procurement"],
    )
    def get(self, request, policy_id):
        _require_hospital_scope(request, "approval_policies", PermissionAction.VIEW)
        policy = get_object_or_404(visible_approval_policies(request), id=policy_id)
        return api_success(ProcurementApprovalPolicySerializer(policy).data, request=request)

    @extend_schema(
        operation_id="api_v1_procurement_approval_policy_update",
        summary="Update a procurement approval policy and return it to pending approval",
        request=ProcurementApprovalPolicyUpdateSerializer,
        responses={200: ProcurementApprovalPolicySerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Procurement"],
    )
    def patch(self, request, policy_id):
        _require_hospital_scope(request, "approval_policies", PermissionAction.CONFIGURE)
        policy = get_object_or_404(visible_approval_policies(request), id=policy_id)
        from apps.procurement.services import is_adm_managed_policy
        if is_adm_managed_policy(policy):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Managed policies must be changed through Administration.")
        serializer = ProcurementApprovalPolicyUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        for field, value in serializer.validated_data.items():
            setattr(policy, field, value)
        policy.is_approved = False
        policy.approved_by = None
        policy.approved_at = None
        policy.configured_by = request.user
        policy.save()
        return api_success(ProcurementApprovalPolicySerializer(policy).data, request=request)

    @extend_schema(
        operation_id="api_v1_procurement_approval_policy_deactivate",
        summary="Deactivate a procurement approval policy",
        responses={200: ProcurementApprovalPolicySerializer, 401: dict, 403: dict, 404: dict},
        tags=["Procurement"],
    )
    def delete(self, request, policy_id):
        _require_hospital_scope(request, "approval_policies", PermissionAction.CONFIGURE)
        policy = get_object_or_404(visible_approval_policies(request), id=policy_id)
        from apps.procurement.services import is_adm_managed_policy
        if is_adm_managed_policy(policy):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Managed policies must be changed through Administration.")
        policy.is_active = False
        policy.is_approved = False
        policy.approved_by = None
        policy.approved_at = None
        policy.save(update_fields=["is_active", "is_approved", "approved_by", "approved_at", "updated_at"])
        return api_success(ProcurementApprovalPolicySerializer(policy).data, request=request)


class ApprovalPolicyApproveView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "administration", "management")
    allowed_role_codes = ("R-01", "R-02", "R-16")
    required_permissions = [("FR-PRO", "approval_policies", PermissionAction.APPROVE)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "ProcurementApprovalPolicy"

    @extend_schema(
        operation_id="api_v1_procurement_approval_policies_approve",
        summary="Approve a configured procurement policy under maker-checker separation",
        request=ApprovalDecisionSerializer,
        responses={200: ProcurementApprovalPolicySerializer, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Procurement"],
    )
    def post(self, request, policy_id):
        _require_hospital_scope(request, "approval_policies", PermissionAction.APPROVE)
        policy = get_object_or_404(visible_approval_policies(request), id=policy_id)
        from apps.procurement.services import is_adm_managed_policy
        if is_adm_managed_policy(policy):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Activate managed policies through Administration.")
        serializer = ApprovalDecisionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        code, data = _execute_optional_idempotent(
            request=request,
            scope=f"procurement.policy.approve:{policy_id}",
            payload=request.data or {},
            require_key=True,
            work_fn=lambda: (
                status.HTTP_200_OK,
                ProcurementApprovalPolicySerializer(
                    approve_policy(
                        request=request,
                        policy=policy,
                        notes=serializer.validated_data.get("notes", ""),
                    )
                ).data,
            ),
        )
        return api_success(data, request=request, status=code)


class ApprovalPolicyRequestApprovalView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "administration", "management")
    allowed_role_codes = ("R-01", "R-02", "R-13", "R-15", "R-16")
    permission_map = {"POST": [("FR-PRO", "approval_policies", PermissionAction.CONFIGURE)]}
    audit_module_code = "FR-PRO"
    audit_resource_type = "ProcurementApprovalPolicy"

    @extend_schema(
        operation_id="api_v1_procurement_approval_policy_request_approval",
        summary="Request approval for a pending procurement policy",
        request=None,
        responses={202: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Procurement"],
    )
    def post(self, request, policy_id):
        _require_hospital_scope(request, "approval_policies", PermissionAction.CONFIGURE)
        policy = get_object_or_404(visible_approval_policies(request), id=policy_id)
        if policy.is_approved:
            return api_error(code="POLICY_ALREADY_APPROVED", message="This policy is already approved.", status_code=409, request=request)
        created = try_notify_scoped_recipients(
            workspace_slug="supply-chain",
            event_type="procurement.policy.approval_requested",
            event_key=f"procurement-policy-approval:{policy.id}",
            title="Procurement policy approval requested",
            message=f"{policy.policy_code} requires administrator approval.",
            resource_type="ProcurementApprovalPolicy",
            resource_id=policy.id,
            module_code="FR-PRO",
            role_codes=("R-01", "R-02"),
            priority=NotificationPriority.HIGH,
            action_path="/portal/supply-chain?section=purchase-orders&view=policy",
            created_by=request.user,
        )
        return api_success({"requested": True, "notifications_created": len(created)}, request=request, status=202)


class SupplierListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    permission_map = {
        "GET": [("FR-PRO", "suppliers", PermissionAction.VIEW)],
        "POST": [("FR-PRO", "suppliers", PermissionAction.CREATE)],
    }
    audit_module_code = "FR-PRO"
    audit_resource_type = "Supplier"

    @extend_schema(
        operation_id="api_v1_procurement_suppliers_list",
        summary="List and search procurement suppliers",
        parameters=[
            OpenApiParameter("search", OpenApiTypes.STR, OpenApiParameter.QUERY),
            OpenApiParameter("active_only", OpenApiTypes.BOOL, OpenApiParameter.QUERY),
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
        ],
        responses={200: SupplierSerializer(many=True), 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def get(self, request):
        _require_hospital_scope(request, "suppliers", PermissionAction.VIEW)
        hospital = active_hospital_for_grant(getattr(request, "active_grant", None))
        queryset = Supplier.objects.filter(Q(hospital=hospital) | Q(hospital__isnull=True))
        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(supplier_code__icontains=search)
                | Q(name__icontains=search)
                | Q(contact_name__icontains=search)
            )
        active_only = parse_bool_param(request, "active_only")
        if active_only is not None:
            queryset = queryset.filter(is_active=active_only)
        return paginate_queryset(queryset, request, SupplierSerializer)

    @extend_schema(
        operation_id="api_v1_procurement_suppliers_create",
        summary="Create a procurement supplier record",
        request=SupplierCreateSerializer,
        responses={201: SupplierSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def post(self, request):
        _require_hospital_scope(request, "suppliers", PermissionAction.CREATE)
        serializer = SupplierCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code, data = _execute_optional_idempotent(
            request=request,
            scope="procurement.supplier.create",
            payload=request.data,
            work_fn=lambda: (
                status.HTTP_201_CREATED,
                SupplierSerializer(
                    create_supplier(request=request, data=dict(serializer.validated_data))
                ).data,
            ),
        )
        return api_success(data, request=request, status=code)


class SupplierDetailView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    permission_map = {
        "GET": [("FR-PRO", "suppliers", PermissionAction.VIEW)],
        "PATCH": [
            ("FR-PRO", "suppliers", PermissionAction.UPDATE),
            ("FR-PRO", "suppliers", PermissionAction.CREATE),
        ],
    }
    audit_module_code = "FR-PRO"
    audit_resource_type = "Supplier"

    @extend_schema(
        operation_id="api_v1_procurement_suppliers_retrieve",
        summary="Retrieve supplier master details",
        responses={200: SupplierSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Procurement"],
    )
    def get(self, request, supplier_id):
        _require_hospital_scope(request, "suppliers", PermissionAction.VIEW)
        supplier = get_object_or_404(Supplier, id=supplier_id)
        return api_success(SupplierSerializer(supplier).data, request=request)

    @extend_schema(
        operation_id="api_v1_procurement_suppliers_partial_update",
        summary="Update supplier details or active status",
        request=SupplierPatchSerializer,
        responses={200: SupplierSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Procurement"],
    )
    def patch(self, request, supplier_id):
        try:
            _require_hospital_scope(request, "suppliers", PermissionAction.UPDATE)
        except PermissionDenied:
            _require_hospital_scope(request, "suppliers", PermissionAction.CREATE)
        supplier = get_object_or_404(Supplier, id=supplier_id)
        serializer = SupplierPatchSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = update_supplier(
            request=request, supplier=supplier, data=dict(serializer.validated_data)
        )
        return api_success(SupplierSerializer(updated).data, request=request)


def _visible_requisitions(request):
    hospital = active_hospital_for_grant(getattr(request, "active_grant", None))
    return PurchaseRequisition.objects.filter(department__hospital=hospital) if hospital else PurchaseRequisition.objects.none()


class RequisitionDepartmentLookupView(APIView):
    def get_permission_department_id(self, request):
        return _grant_department_for_permission(request)

    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "requisitions", PermissionAction.VIEW)]

    @extend_schema(summary="List authorized departments for requisition entry", responses={200: dict}, tags=["Procurement"])
    def get(self, request):
        department_id = _authorized_department_id(request, "requisitions", PermissionAction.VIEW)
        hospital = active_hospital_for_grant(getattr(request, "active_grant", None))
        departments = Department.objects.filter(hospital=hospital, is_active=True) if hospital else Department.objects.none()
        if department_id is not None:
            departments = departments.filter(id=department_id)
        data = [{"id": str(d.id), "code": d.code, "name": d.name} for d in departments.order_by("code")]
        return api_success(data, request=request)


class PurchaseRequisitionListCreateView(RequisitionDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    permission_map = {
        "GET": [("FR-PRO", "requisitions", PermissionAction.VIEW)],
        "POST": [("FR-PRO", "requisitions", PermissionAction.CREATE)],
    }
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseRequisition"

    @extend_schema(
        operation_id="api_v1_procurement_requisitions_list",
        summary="List purchase requisitions",
        parameters=[
            OpenApiParameter("department_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("status", OpenApiTypes.STR, OpenApiParameter.QUERY),
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
        ],
        responses={200: PurchaseRequisitionSerializer(many=True), 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def get(self, request):
        authorized_department_id = _authorized_department_id(
            request, "requisitions", PermissionAction.VIEW
        )
        queryset = _visible_requisitions(request).select_related(
            "department", "requested_by"
        ).prefetch_related("lines")
        requested_department_id = request.query_params.get("department_id")
        if (
            authorized_department_id is not None
            and requested_department_id
            and str(requested_department_id) != str(authorized_department_id)
        ):
            raise PermissionDenied("Requisitions are limited to your authorized department.")
        if authorized_department_id is not None:
            queryset = queryset.filter(department_id=authorized_department_id)
        elif requested_department_id:
            queryset = queryset.filter(department_id=requested_department_id)
        status_filter = request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        return paginate_queryset(queryset, request, PurchaseRequisitionSerializer)

    @extend_schema(
        operation_id="api_v1_procurement_requisitions_create",
        summary="Create a purchase requisition",
        request=PurchaseRequisitionCreateSerializer,
        responses={201: PurchaseRequisitionSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def post(self, request):
        serializer = PurchaseRequisitionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        authorized_department_id = _authorized_department_id(
            request, "requisitions", PermissionAction.CREATE
        )
        if (
            authorized_department_id is not None
            and str(serializer.validated_data["department_id"]) != str(authorized_department_id)
        ):
            raise PermissionDenied("Requisitions can only be created for your authorized department.")
        hospital = active_hospital_for_grant(getattr(request, "active_grant", None))
        if not hospital or not Department.objects.filter(
            id=serializer.validated_data["department_id"], hospital=hospital, is_active=True
        ).exists():
            raise PermissionDenied("Select an active department in your hospital.")
        code, data = _execute_optional_idempotent(
            request=request,
            scope="procurement.requisition.create",
            payload=request.data,
            work_fn=lambda: (
                status.HTTP_201_CREATED,
                PurchaseRequisitionSerializer(
                    create_requisition(request=request, data=dict(serializer.validated_data))
                ).data,
            ),
        )
        return api_success(data, request=request, status=code)


class PurchaseRequisitionDetailView(RequisitionDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "requisitions", PermissionAction.VIEW)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseRequisition"

    @extend_schema(
        operation_id="api_v1_procurement_requisitions_retrieve",
        summary="Retrieve a purchase requisition",
        responses={200: PurchaseRequisitionSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Procurement"],
    )
    def get(self, request, requisition_id):
        authorized_department_id = _authorized_department_id(
            request, "requisitions", PermissionAction.VIEW
        )
        queryset = _visible_requisitions(request).select_related(
            "department", "requested_by"
        ).prefetch_related("lines")
        if authorized_department_id is not None:
            queryset = queryset.filter(department_id=authorized_department_id)
        requisition = get_object_or_404(queryset, id=requisition_id)
        return api_success(PurchaseRequisitionSerializer(requisition).data, request=request)


class PurchaseRequisitionSubmitView(RequisitionDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "requisitions", PermissionAction.UPDATE)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseRequisition"

    @extend_schema(
        operation_id="api_v1_procurement_requisitions_submit_create",
        summary="Submit a requisition into the approval workflow",
        request=None,
        responses={200: PurchaseRequisitionSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def post(self, request, requisition_id):
        authorized_department_id = _authorized_department_id(
            request, "requisitions", PermissionAction.UPDATE
        )
        queryset = _visible_requisitions(request)
        if authorized_department_id is not None:
            queryset = queryset.filter(department_id=authorized_department_id)
        requisition = get_object_or_404(queryset, id=requisition_id)
        try:
            requisition = submit_requisition(request=request, requisition=requisition)
        except ProcurementPolicyPending as exc:
            return _policy_pending_response(request, exc)
        return api_success(PurchaseRequisitionSerializer(requisition).data, request=request)


class PurchaseRequisitionApproveView(RequisitionDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "requisitions", PermissionAction.APPROVE)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseRequisition"

    @extend_schema(
        operation_id="api_v1_procurement_requisitions_approve_create",
        summary="Approve a purchase requisition under approved policy & maker-checker rules",
        request=ApprovalDecisionSerializer,
        responses={200: PurchaseRequisitionSerializer, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Procurement"],
    )
    def post(self, request, requisition_id):
        authorized_department_id = _authorized_department_id(
            request, "requisitions", PermissionAction.APPROVE
        )
        queryset = _visible_requisitions(request)
        if authorized_department_id is not None:
            queryset = queryset.filter(department_id=authorized_department_id)
        requisition = get_object_or_404(queryset, id=requisition_id)
        serializer = ApprovalDecisionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        try:
            code, data = _execute_optional_idempotent(
                request=request,
                scope=f"procurement.requisition.approve:{requisition_id}",
                payload=request.data or {},
                work_fn=lambda: (
                    status.HTTP_200_OK,
                    PurchaseRequisitionSerializer(
                        approve_record(
                            request=request,
                            record=requisition,
                            record_type="Requisition",
                            decision_notes=serializer.validated_data.get("notes", ""),
                        )
                    ).data,
                ),
            )
            return api_success(data, request=request, status=code)
        except ProcurementPolicyPending as exc:
            return _policy_pending_response(request, exc)


class PurchaseRequisitionRejectView(RequisitionDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [
        ("FR-PRO", "requisitions", PermissionAction.REJECT),
        ("FR-PRO", "requisitions", PermissionAction.APPROVE),
    ]
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseRequisition"

    @extend_schema(
        operation_id="api_v1_procurement_requisitions_reject",
        summary="Reject a submitted purchase requisition",
        request=RejectDecisionSerializer,
        responses={200: PurchaseRequisitionSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Procurement"],
    )
    def post(self, request, requisition_id):
        authorized_department_id = _authorized_department_id(
            request, "requisitions", PermissionAction.APPROVE
        )
        queryset = _visible_requisitions(request)
        if authorized_department_id is not None:
            queryset = queryset.filter(department_id=authorized_department_id)
        requisition = get_object_or_404(queryset, id=requisition_id)
        serializer = RejectDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = reject_record(
            request=request, record=requisition, reason=serializer.validated_data["reason"]
        )
        return api_success(PurchaseRequisitionSerializer(updated).data, request=request)


class PurchaseRequisitionCancelView(RequisitionDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "requisitions", PermissionAction.UPDATE)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseRequisition"

    @extend_schema(
        operation_id="api_v1_procurement_requisitions_cancel",
        summary="Cancel a draft or submitted purchase requisition",
        request=ApprovalDecisionSerializer,
        responses={200: PurchaseRequisitionSerializer, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Procurement"],
    )
    def post(self, request, requisition_id):
        authorized_department_id = _authorized_department_id(
            request, "requisitions", PermissionAction.UPDATE
        )
        queryset = _visible_requisitions(request)
        if authorized_department_id is not None:
            queryset = queryset.filter(department_id=authorized_department_id)
        requisition = get_object_or_404(queryset, id=requisition_id)
        serializer = ApprovalDecisionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        updated = cancel_record(
            request=request,
            record=requisition,
            reason=serializer.validated_data.get("notes", ""),
        )
        return api_success(PurchaseRequisitionSerializer(updated).data, request=request)


class RfqListCreateView(RequisitionReferenceScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    permission_map = {
        "GET": [("FR-PRO", "quotations", PermissionAction.VIEW)],
        "POST": [("FR-PRO", "quotations", PermissionAction.CREATE)],
    }
    audit_module_code = "FR-PRO"
    audit_resource_type = "RequestForQuotation"

    @extend_schema(
        operation_id="api_v1_procurement_rfqs_list",
        summary="List Request for Quotation (RFQ) records",
        parameters=[
            OpenApiParameter("requisition_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
        ],
        responses={200: RequestForQuotationSerializer(many=True), 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def get(self, request):
        authorized_department_id = _authorized_department_id(
            request, "quotations", PermissionAction.VIEW
        )
        qs = RequestForQuotation.objects.filter(requisition__in=_visible_requisitions(request)).select_related(
            "requisition"
        ).prefetch_related("invited_suppliers")
        req_id = request.query_params.get("requisition_id")
        if req_id:
            qs = qs.filter(requisition_id=req_id)
        status_filter = request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)
        if authorized_department_id is not None:
            qs = qs.filter(requisition__department_id=authorized_department_id)
        return paginate_queryset(qs, request, RequestForQuotationSerializer)

    @extend_schema(
        operation_id="api_v1_procurement_rfqs_create",
        summary="Issue an RFQ soliciting supplier quotations for a requisition",
        request=RequestForQuotationCreateSerializer,
        responses={201: RequestForQuotationSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def post(self, request):
        serializer = RequestForQuotationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        authorized_department_id = _authorized_department_id(
            request, "quotations", PermissionAction.CREATE
        )
        if authorized_department_id is not None and not PurchaseRequisition.objects.filter(
            id=serializer.validated_data["requisition_id"],
            department_id=authorized_department_id,
        ).exists():
            raise PermissionDenied("RFQs are limited to your authorized department.")
        if not _visible_requisitions(request).filter(id=serializer.validated_data["requisition_id"]).exists():
            raise PermissionDenied("Select a requisition in your hospital.")
        hospital = active_hospital_for_grant(getattr(request, "active_grant", None))
        supplier_ids = set(serializer.validated_data.get("invited_supplier_ids", []))
        if Supplier.objects.filter(id__in=supplier_ids, is_active=True).filter(
            Q(hospital=hospital) | Q(hospital__isnull=True)
        ).count() != len(supplier_ids):
            raise PermissionDenied("Select active suppliers available to your hospital.")
        code, data = _execute_optional_idempotent(
            request=request, scope="procurement.rfq.create", payload=request.data,
            work_fn=lambda: (status.HTTP_201_CREATED, RequestForQuotationSerializer(
                create_rfq(request=request, data=dict(serializer.validated_data))
            ).data),
        )
        return api_success(data, request=request, status=code)


class RfqCloseView(RequisitionReferenceScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "quotations", PermissionAction.CREATE)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "RequestForQuotation"

    @extend_schema(
        operation_id="api_v1_procurement_rfqs_close",
        summary="Close an issued RFQ after quotation capture",
        request=None,
        responses={200: RequestForQuotationSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Procurement"],
    )
    def post(self, request, rfq_id):
        authorized_department_id = _authorized_department_id(
            request, "quotations", PermissionAction.CREATE
        )
        qs = RequestForQuotation.objects.filter(requisition__in=_visible_requisitions(request))
        if authorized_department_id is not None:
            qs = qs.filter(requisition__department_id=authorized_department_id)
        rfq = get_object_or_404(qs, id=rfq_id)
        updated = close_rfq(request=request, rfq=rfq)
        return api_success(RequestForQuotationSerializer(updated).data, request=request)


class SupplierQuotationListCreateView(RequisitionReferenceScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    permission_map = {
        "GET": [("FR-PRO", "quotations", PermissionAction.VIEW)],
        "POST": [("FR-PRO", "quotations", PermissionAction.CREATE)],
    }
    audit_module_code = "FR-PRO"
    audit_resource_type = "SupplierQuotation"

    @extend_schema(
        operation_id="api_v1_procurement_quotations_list",
        summary="List supplier quotations",
        parameters=[
            OpenApiParameter("requisition_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
        ],
        responses={200: SupplierQuotationSerializer(many=True), 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def get(self, request):
        authorized_department_id = _authorized_department_id(
            request, "quotations", PermissionAction.VIEW
        )
        queryset = SupplierQuotation.objects.filter(requisition__in=_visible_requisitions(request)).select_related(
            "supplier", "requisition", "rfq"
        ).prefetch_related("lines__requisition_line")
        requisition_id = request.query_params.get("requisition_id")
        if requisition_id:
            if authorized_department_id is not None and not PurchaseRequisition.objects.filter(
                id=requisition_id, department_id=authorized_department_id
            ).exists():
                raise PermissionDenied("Quotations are limited to your authorized department.")
            queryset = queryset.filter(requisition_id=requisition_id)
        elif authorized_department_id is not None:
            queryset = queryset.filter(requisition__department_id=authorized_department_id)
        selected = parse_bool_param(request, "selected")
        if selected is not None:
            queryset = queryset.filter(is_selected=selected)
        return paginate_queryset(queryset, request, SupplierQuotationSerializer)

    @extend_schema(
        operation_id="api_v1_procurement_quotations_create",
        summary="Record a supplier quotation",
        request=SupplierQuotationCreateSerializer,
        responses={201: SupplierQuotationSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def post(self, request):
        serializer = SupplierQuotationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        authorized_department_id = _authorized_department_id(
            request, "quotations", PermissionAction.CREATE
        )
        if authorized_department_id is not None and not PurchaseRequisition.objects.filter(
            id=serializer.validated_data["requisition_id"],
            department_id=authorized_department_id,
        ).exists():
            raise PermissionDenied("Quotations can only be recorded for your authorized department.")
        if not _visible_requisitions(request).filter(id=serializer.validated_data["requisition_id"]).exists():
            raise PermissionDenied("Select a requisition in your hospital.")
        hospital = active_hospital_for_grant(getattr(request, "active_grant", None))
        if not Supplier.objects.filter(id=serializer.validated_data["supplier_id"], is_active=True).filter(
            Q(hospital=hospital) | Q(hospital__isnull=True)
        ).exists():
            raise PermissionDenied("Select an active supplier available to your hospital.")
        code, data = _execute_optional_idempotent(
            request=request, scope="procurement.quotation.create", payload=request.data,
            work_fn=lambda: (status.HTTP_201_CREATED, SupplierQuotationSerializer(
                create_quotation(request=request, data=dict(serializer.validated_data))
            ).data),
        )
        return api_success(data, request=request, status=code)


class QuotationSelectView(RequisitionReferenceScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "quotations", PermissionAction.CREATE)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "SupplierQuotation"

    @extend_schema(
        operation_id="api_v1_procurement_quotations_select",
        summary="Manually mark a supplier quotation as selected after review",
        request=None,
        responses={200: SupplierQuotationSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Procurement"],
    )
    def post(self, request, quotation_id):
        authorized_department_id = _authorized_department_id(
            request, "quotations", PermissionAction.CREATE
        )
        qs = SupplierQuotation.objects.filter(requisition__in=_visible_requisitions(request))
        if authorized_department_id is not None:
            qs = qs.filter(requisition__department_id=authorized_department_id)
        quotation = get_object_or_404(qs, id=quotation_id)
        updated = select_quotation(request=request, quotation=quotation)
        return api_success(SupplierQuotationSerializer(updated).data, request=request)


class QuotationComparisonView(RequisitionReferenceScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "quotations", PermissionAction.VIEW)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "SupplierQuotation"

    @extend_schema(
        operation_id="api_v1_procurement_quotations_compare_retrieve",
        summary="Compare quotation line prices for a requisition",
        description="Provides a side-by-side price comparison only; it does not select or award a supplier.",
        responses={200: QuotationComparisonSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Procurement"],
    )
    def get(self, request, requisition_id):
        authorized_department_id = _authorized_department_id(
            request, "quotations", PermissionAction.VIEW
        )
        queryset = _visible_requisitions(request)
        if authorized_department_id is not None:
            queryset = queryset.filter(department_id=authorized_department_id)
        requisition = get_object_or_404(queryset, id=requisition_id)
        return api_success(compare_quotations(requisition), request=request)


def _visible_purchase_orders(request):
    hospital = active_hospital_for_grant(getattr(request, "active_grant", None))
    if not hospital:
        return PurchaseOrder.objects.none()
    return PurchaseOrder.objects.filter(
        Q(requisition__department__hospital=hospital)
        | Q(requisition__isnull=True, supplier__hospital=hospital)
    )


class PurchaseOrderListCreateView(PurchaseOrderReferenceScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    permission_map = {
        "GET": [("FR-PRO", "purchase_orders", PermissionAction.VIEW)],
        "POST": [("FR-PRO", "purchase_orders", PermissionAction.CREATE)],
    }
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseOrder"

    @extend_schema(
        operation_id="api_v1_procurement_orders_list",
        summary="List purchase orders",
        parameters=[
            OpenApiParameter("status", OpenApiTypes.STR, OpenApiParameter.QUERY),
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
        ],
        responses={200: PurchaseOrderSerializer(many=True), 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def get(self, request):
        authorized_department_id = _authorized_department_id(
            request, "purchase_orders", PermissionAction.VIEW
        )
        queryset = _visible_purchase_orders(request).select_related(
            "supplier", "requisition", "quotation", "target_store"
        ).prefetch_related("lines")
        if authorized_department_id is not None:
            queryset = queryset.filter(requisition__department_id=authorized_department_id)
        status_filter = request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        return paginate_queryset(queryset, request, PurchaseOrderSerializer)

    @extend_schema(
        operation_id="api_v1_procurement_orders_create",
        summary="Create a draft purchase order",
        description="Creates a draft only; no supplier award or order approval is inferred.",
        request=PurchaseOrderCreateSerializer,
        responses={201: PurchaseOrderSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def post(self, request):
        serializer = PurchaseOrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        authorized_department_id = _authorized_department_id(
            request, "purchase_orders", PermissionAction.CREATE
        )
        hospital = active_hospital_for_grant(getattr(request, "active_grant", None))
        data = serializer.validated_data
        supplier = Supplier.objects.filter(id=data["supplier_id"], is_active=True).filter(
            Q(hospital=hospital) | Q(hospital__isnull=True)
        ).first()
        if not hospital or not supplier:
            raise PermissionDenied("Select a supplier available to your hospital.")
        requisition_id = data.get("requisition_id")
        quotation_id = data.get("quotation_id")
        if requisition_id and not _visible_requisitions(request).filter(id=requisition_id).exists():
            raise PermissionDenied("Select a requisition in your hospital.")
        if quotation_id and not SupplierQuotation.objects.filter(
            id=quotation_id, requisition__in=_visible_requisitions(request)
        ).exists():
            raise PermissionDenied("Select a quotation in your hospital.")
        if not requisition_id and not quotation_id and supplier.hospital_id != hospital.id:
            raise PermissionDenied("Unlinked orders require a supplier assigned to your hospital.")
        if data.get("target_store_id") and not Store.objects.filter(
            id=data["target_store_id"], is_active=True
        ).filter(Q(hospital=hospital) | Q(hospital__isnull=True)).exists():
            raise PermissionDenied("Select a store available to your hospital.")
        if authorized_department_id is not None:
            requisition_id = serializer.validated_data.get("requisition_id")
            quotation_id = serializer.validated_data.get("quotation_id")
            if requisition_id:
                in_scope = PurchaseRequisition.objects.filter(
                    id=requisition_id, department_id=authorized_department_id
                ).exists()
            elif quotation_id:
                in_scope = SupplierQuotation.objects.filter(
                    id=quotation_id, requisition__department_id=authorized_department_id
                ).exists()
            else:
                in_scope = False
            if not in_scope:
                raise PermissionDenied(
                    "Purchase orders require a requisition from your authorized department."
                )
        code, data = _execute_optional_idempotent(
            request=request,
            scope="procurement.order.create",
            payload=request.data,
            work_fn=lambda: (
                status.HTTP_201_CREATED,
                PurchaseOrderSerializer(
                    create_purchase_order(request=request, data=dict(serializer.validated_data))
                ).data,
            ),
        )
        return api_success(data, request=request, status=code)


class PurchaseOrderDetailView(PurchaseOrderReferenceScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "purchase_orders", PermissionAction.VIEW)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseOrder"

    @extend_schema(
        operation_id="api_v1_procurement_orders_retrieve",
        summary="Retrieve a purchase order and its lines",
        responses={200: PurchaseOrderSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Procurement"],
    )
    def get(self, request, order_id):
        authorized_department_id = _authorized_department_id(
            request, "purchase_orders", PermissionAction.VIEW
        )
        queryset = _visible_purchase_orders(request).select_related(
            "supplier", "requisition", "quotation", "target_store"
        ).prefetch_related("lines")
        if authorized_department_id is not None:
            queryset = queryset.filter(requisition__department_id=authorized_department_id)
        order = get_object_or_404(queryset, id=order_id)
        return api_success(PurchaseOrderSerializer(order).data, request=request)


class PurchaseOrderSubmitView(PurchaseOrderReferenceScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "purchase_orders", PermissionAction.UPDATE)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseOrder"

    @extend_schema(
        operation_id="api_v1_procurement_orders_submit_create",
        summary="Submit a draft purchase order for approval",
        request=None,
        responses={200: PurchaseOrderSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def post(self, request, order_id):
        authorized_department_id = _authorized_department_id(
            request, "purchase_orders", PermissionAction.UPDATE
        )
        queryset = _visible_purchase_orders(request)
        if authorized_department_id is not None:
            queryset = queryset.filter(requisition__department_id=authorized_department_id)
        order = get_object_or_404(queryset, id=order_id)
        order = submit_purchase_order(request=request, order=order)
        return api_success(PurchaseOrderSerializer(order).data, request=request)


class PurchaseOrderApproveView(PurchaseOrderReferenceScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "purchase_orders", PermissionAction.APPROVE)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseOrder"

    @extend_schema(
        operation_id="api_v1_procurement_orders_approve_create",
        summary="Approve a purchase order under approved policy & maker-checker rules",
        request=ApprovalDecisionSerializer,
        responses={200: PurchaseOrderSerializer, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Procurement"],
    )
    def post(self, request, order_id):
        authorized_department_id = _authorized_department_id(
            request, "purchase_orders", PermissionAction.APPROVE
        )
        queryset = _visible_purchase_orders(request)
        if authorized_department_id is not None:
            queryset = queryset.filter(requisition__department_id=authorized_department_id)
        order = get_object_or_404(queryset, id=order_id)
        serializer = ApprovalDecisionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        try:
            code, data = _execute_optional_idempotent(
                request=request,
                scope=f"procurement.order.approve:{order_id}",
                payload=request.data or {},
                work_fn=lambda: (
                    status.HTTP_200_OK,
                    PurchaseOrderSerializer(
                        approve_record(
                            request=request,
                            record=order,
                            record_type="Purchase order",
                            decision_notes=serializer.validated_data.get("notes", ""),
                        )
                    ).data,
                ),
            )
            return api_success(data, request=request, status=code)
        except ProcurementPolicyPending as exc:
            return _policy_pending_response(request, exc)


class PurchaseOrderRejectView(PurchaseOrderReferenceScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [
        ("FR-PRO", "purchase_orders", PermissionAction.REJECT),
        ("FR-PRO", "purchase_orders", PermissionAction.APPROVE),
    ]
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseOrder"

    @extend_schema(
        operation_id="api_v1_procurement_orders_reject",
        summary="Reject a pending purchase order",
        request=RejectDecisionSerializer,
        responses={200: PurchaseOrderSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Procurement"],
    )
    def post(self, request, order_id):
        authorized_department_id = _authorized_department_id(
            request, "purchase_orders", PermissionAction.APPROVE
        )
        queryset = _visible_purchase_orders(request)
        if authorized_department_id is not None:
            queryset = queryset.filter(requisition__department_id=authorized_department_id)
        order = get_object_or_404(queryset, id=order_id)
        serializer = RejectDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = reject_record(
            request=request, record=order, reason=serializer.validated_data["reason"]
        )
        return api_success(PurchaseOrderSerializer(updated).data, request=request)


class PurchaseOrderCancelView(PurchaseOrderReferenceScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "purchase_orders", PermissionAction.UPDATE)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseOrder"

    @extend_schema(
        operation_id="api_v1_procurement_orders_cancel",
        summary="Cancel an unreceived purchase order",
        request=ApprovalDecisionSerializer,
        responses={200: PurchaseOrderSerializer, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Procurement"],
    )
    def post(self, request, order_id):
        authorized_department_id = _authorized_department_id(
            request, "purchase_orders", PermissionAction.UPDATE
        )
        queryset = _visible_purchase_orders(request)
        if authorized_department_id is not None:
            queryset = queryset.filter(requisition__department_id=authorized_department_id)
        order = get_object_or_404(queryset, id=order_id)
        serializer = ApprovalDecisionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        updated = cancel_record(
            request=request,
            record=order,
            reason=serializer.validated_data.get("notes", ""),
        )
        return api_success(PurchaseOrderSerializer(updated).data, request=request)


class GoodsReceiptStoreLookupView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "goods_receipts", PermissionAction.CREATE)]

    @extend_schema(summary="List hospital stores available for goods receipts", responses={200: dict}, tags=["Procurement"])
    def get(self, request):
        department_id = _authorized_department_id(request, "goods_receipts", PermissionAction.CREATE)
        hospital = active_hospital_for_grant(getattr(request, "active_grant", None))
        stores = Store.objects.filter(hospital=hospital, is_active=True) if hospital else Store.objects.none()
        if department_id:
            stores = stores.filter(Q(department_id=department_id) | Q(department__isnull=True))
        return api_success([{"id": str(s.id), "store_code": s.store_code, "name": s.name} for s in stores], request=request)


class GoodsReceiptListCreateView(GoodsReceiptDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    permission_map = {
        "GET": [("FR-PRO", "goods_receipts", PermissionAction.VIEW)],
        "POST": [("FR-PRO", "goods_receipts", PermissionAction.CREATE)],
    }
    audit_module_code = "FR-PRO"
    audit_resource_type = "GoodsReceipt"

    @extend_schema(
        operation_id="api_v1_procurement_goods_receipts_list",
        summary="List procurement goods receipts",
        parameters=[
            OpenApiParameter("purchase_order_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
        ],
        responses={200: GoodsReceiptSerializer(many=True), 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def get(self, request):
        authorized_department_id = _authorized_department_id(
            request, "goods_receipts", PermissionAction.VIEW
        )
        queryset = GoodsReceipt.objects.filter(purchase_order__in=_visible_purchase_orders(request)).select_related(
            "purchase_order__supplier", "received_by", "target_store"
        ).prefetch_related("lines__purchase_order_line")
        purchase_order_id = request.query_params.get("purchase_order_id")
        if purchase_order_id:
            if authorized_department_id is not None and not _visible_purchase_orders(request).filter(
                id=purchase_order_id, requisition__department_id=authorized_department_id
            ).exists():
                raise PermissionDenied("Goods receipts are limited to your authorized department.")
            queryset = queryset.filter(purchase_order_id=purchase_order_id)
        elif authorized_department_id is not None:
            queryset = queryset.filter(
                purchase_order__requisition__department_id=authorized_department_id
            )
        inspection_status = request.query_params.get("inspection_status")
        if inspection_status:
            queryset = queryset.filter(lines__inspection_status=inspection_status).distinct()
        return paginate_queryset(queryset, request, GoodsReceiptSerializer)

    @extend_schema(
        operation_id="api_v1_procurement_goods_receipts_create",
        summary="Record goods receipt quantities awaiting inspection",
        request=GoodsReceiptCreateSerializer,
        responses={201: GoodsReceiptSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def post(self, request):
        serializer = GoodsReceiptCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        authorized_department_id = _authorized_department_id(
            request, "goods_receipts", PermissionAction.CREATE
        )
        if authorized_department_id is not None and not _visible_purchase_orders(request).filter(
            id=serializer.validated_data["purchase_order_id"],
            requisition__department_id=authorized_department_id,
        ).exists():
            raise PermissionDenied(
                "Goods receipts require a purchase order from your authorized department."
            )
        if not _visible_purchase_orders(request).filter(id=serializer.validated_data["purchase_order_id"]).exists():
            raise PermissionDenied("Select a purchase order in your hospital.")
        store_id = serializer.validated_data.get("target_store_id")
        hospital = active_hospital_for_grant(getattr(request, "active_grant", None))
        stores = Store.objects.filter(id=store_id, hospital=hospital, is_active=True)
        if authorized_department_id is not None:
            stores = stores.filter(Q(department_id=authorized_department_id) | Q(department__isnull=True))
        if store_id and not stores.exists():
            raise PermissionDenied("Select an active store in your hospital.")
        code, data = _execute_optional_idempotent(
            request=request,
            scope="procurement.grn.create",
            payload=request.data,
            # A receipt creates an immutable GRN and contributes to the PO's
            # cumulative received quantity.  It must therefore be retriable
            # only with the caller's stable operation key; otherwise a network
            # retry could create a second receipt before the client sees 201.
            require_key=True,
            work_fn=lambda: (
                status.HTTP_201_CREATED,
                GoodsReceiptSerializer(
                    create_goods_receipt(request=request, data=dict(serializer.validated_data))
                ).data,
            ),
        )
        return api_success(data, request=request, status=code)


class GoodsReceiptDetailView(GoodsReceiptDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "goods_receipts", PermissionAction.VIEW)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "GoodsReceipt"

    @extend_schema(
        operation_id="api_v1_procurement_goods_receipts_retrieve",
        summary="Retrieve a goods receipt and inspection records",
        responses={200: GoodsReceiptSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Procurement"],
    )
    def get(self, request, receipt_id):
        authorized_department_id = _authorized_department_id(
            request, "goods_receipts", PermissionAction.VIEW
        )
        queryset = GoodsReceipt.objects.filter(purchase_order__in=_visible_purchase_orders(request)).select_related(
            "purchase_order__supplier", "received_by", "target_store"
        ).prefetch_related("lines__purchase_order_line")
        if authorized_department_id is not None:
            queryset = queryset.filter(
                purchase_order__requisition__department_id=authorized_department_id
            )
        receipt = get_object_or_404(queryset, id=receipt_id)
        return api_success(GoodsReceiptSerializer(receipt).data, request=request)


class GoodsReceiptInspectView(GoodsReceiptDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "inspections", PermissionAction.CREATE)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "GoodsReceipt"

    @extend_schema(
        operation_id="api_v1_procurement_goods_receipts_inspect_create",
        summary="Inspect GRN lines (pass, partial accept, quarantine, reject) and post accepted items via FR-INV",
        request=GoodsReceiptInspectionSerializer,
        responses={200: GoodsReceiptSerializer, 400: dict, 401: dict, 403: dict, 409: dict},
        tags=["Procurement"],
    )
    def post(self, request, receipt_id):
        authorized_department_id = _authorized_department_id(
            request, "inspections", PermissionAction.CREATE
        )
        queryset = GoodsReceipt.objects.filter(purchase_order__in=_visible_purchase_orders(request))
        if authorized_department_id is not None:
            queryset = queryset.filter(
                purchase_order__requisition__department_id=authorized_department_id
            )
        receipt = get_object_or_404(queryset, id=receipt_id)
        serializer = GoodsReceiptInspectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        def _work():
            updated = inspect_goods_receipt(
                request=request,
                receipt=receipt,
                lines_data=serializer.validated_data["lines"],
                post_to_inventory=serializer.validated_data.get("post_to_inventory", True),
            )
            updated.refresh_from_db()
            return status.HTTP_200_OK, GoodsReceiptSerializer(updated).data

        code, data = _execute_optional_idempotent(
            request=request,
            scope=f"procurement.grn.inspect:{receipt_id}",
            payload=request.data,
            work_fn=_work,
        )
        return api_success(data, request=request, status=code)


class GoodsReceiptPostInventoryView(GoodsReceiptDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "goods_receipts", PermissionAction.CREATE)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "GoodsReceipt"

    @extend_schema(
        operation_id="api_v1_procurement_goods_receipts_post_inventory",
        summary="Post accepted GRN line quantities exactly once through INT-04C FR-INV contract",
        request=None,
        responses={200: GoodsReceiptSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Procurement"],
    )
    def post(self, request, receipt_id):
        authorized_department_id = _authorized_department_id(
            request, "goods_receipts", PermissionAction.CREATE
        )
        queryset = GoodsReceipt.objects.filter(purchase_order__in=_visible_purchase_orders(request))
        if authorized_department_id is not None:
            queryset = queryset.filter(
                purchase_order__requisition__department_id=authorized_department_id
            )
        receipt = get_object_or_404(queryset, id=receipt_id)
        code, data = _execute_optional_idempotent(
            request=request,
            scope=f"procurement.grn.post_inventory:{receipt_id}",
            payload={},
            require_key=True,
            work_fn=lambda: (
                status.HTTP_200_OK,
                GoodsReceiptSerializer(
                    post_goods_receipt_to_inventory(request=request, receipt=receipt)
                ).data,
            ),
        )
        return api_success(data, request=request, status=code)


class PurchaseReturnOptionsView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [
        ("FR-PRO", "returns", PermissionAction.CREATE),
        ("FR-PRO", "goods_receipts", PermissionAction.VIEW),
    ]

    def get_permission_department_id(self, request):
        return GoodsReceipt.objects.filter(id=self.kwargs["receipt_id"]).values_list(
            "purchase_order__requisition__department_id", flat=True
        ).first()

    @extend_schema(summary="Get remaining returnable quantities for a receipt", responses={200: dict}, tags=["Procurement"])
    def get(self, request, receipt_id):
        try:
            department_id = _authorized_department_id(request, "returns", PermissionAction.CREATE)
        except PermissionDenied:
            department_id = _authorized_department_id(request, "goods_receipts", PermissionAction.CREATE)
        receipts = GoodsReceipt.objects.filter(purchase_order__in=_visible_purchase_orders(request))
        if department_id is not None:
            receipts = receipts.filter(purchase_order__requisition__department_id=department_id)
        receipt = get_object_or_404(receipts, id=receipt_id)
        lines = list(receipt.lines.select_related("purchase_order_line").order_by("id"))
        used = {
            (r["goods_receipt_line_id"], r["return_source"]): r["total"]
            for r in PurchaseReturnLine.objects.filter(goods_receipt_line__in=lines)
            .values("goods_receipt_line_id", "return_source").annotate(total=Sum("quantity_returned"))
        }
        options = []
        for line in lines:
            if line.inspection_status == "pending":
                continue
            capacities = {
                "rejected": line.rejected_quantity,
                "quarantined": line.quarantined_quantity,
            }
            if line.inventory_posted and line.inventory_batch_id:
                capacities["accepted"] = line.effective_accepted_quantity()
            sources = {source: str(max(capacity - used.get((line.id, source), 0), 0))
                       for source, capacity in capacities.items() if capacity - used.get((line.id, source), 0) > 0}
            if sources:
                options.append({"id": str(line.id), "description": line.purchase_order_line.description,
                                "unit_of_measure": line.purchase_order_line.unit_of_measure, "sources": sources})
        return api_success(options, request=request)


class PurchaseReturnDepartmentScopeMixin:
    def get_permission_department_id(self, request):
        return_id = getattr(self, "kwargs", {}).get("return_id")
        if return_id:
            return (
                PurchaseReturn.objects.filter(id=return_id)
                .values_list("purchase_order__requisition__department_id", flat=True)
                .first()
            )
        grn_id = (
            request.data.get("goods_receipt_id")
            if request.method == "POST"
            else request.query_params.get("goods_receipt_id")
        )
        if grn_id:
            return (
                GoodsReceipt.objects.filter(id=grn_id)
                .values_list("purchase_order__requisition__department_id", flat=True)
                .first()
            )
        return _grant_department_for_permission(request)


class PurchaseReturnListCreateView(PurchaseReturnDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    permission_map = {
        "GET": [
            ("FR-PRO", "returns", PermissionAction.VIEW),
            ("FR-PRO", "goods_receipts", PermissionAction.VIEW),
        ],
        "POST": [
            ("FR-PRO", "returns", PermissionAction.CREATE),
            ("FR-PRO", "goods_receipts", PermissionAction.CREATE),
        ],
    }
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseReturn"

    @extend_schema(
        operation_id="api_v1_procurement_returns_list",
        summary="List supplier purchase returns",
        parameters=[
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
        ],
        responses={200: PurchaseReturnSerializer(many=True), 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def get(self, request):
        try:
            authorized_department_id = _authorized_department_id(
                request, "returns", PermissionAction.VIEW
            )
        except PermissionDenied:
            authorized_department_id = _authorized_department_id(
                request, "goods_receipts", PermissionAction.VIEW
            )
        qs = PurchaseReturn.objects.filter(purchase_order__in=_visible_purchase_orders(request)).select_related(
            "goods_receipt", "purchase_order", "supplier"
        ).prefetch_related("lines__goods_receipt_line__purchase_order_line")
        if authorized_department_id is not None:
            qs = qs.filter(purchase_order__requisition__department_id=authorized_department_id)
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        if request.query_params.get("goods_receipt_id"):
            qs = qs.filter(goods_receipt_id=request.query_params["goods_receipt_id"])
        return paginate_queryset(qs, request, PurchaseReturnSerializer)

    @extend_schema(
        operation_id="api_v1_procurement_returns_create",
        summary="Create a supplier purchase return (rejected, quarantined, or posted accepted stock)",
        request=PurchaseReturnCreateSerializer,
        responses={201: PurchaseReturnSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Procurement"],
    )
    def post(self, request):
        serializer = PurchaseReturnCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            authorized_department_id = _authorized_department_id(
                request, "returns", PermissionAction.CREATE
            )
        except PermissionDenied:
            authorized_department_id = _authorized_department_id(
                request, "goods_receipts", PermissionAction.CREATE
            )
        if not GoodsReceipt.objects.filter(purchase_order__in=_visible_purchase_orders(request),
                                          id=serializer.validated_data["goods_receipt_id"]).exists():
            raise PermissionDenied("Select a goods receipt in your hospital.")
        if authorized_department_id is not None and not GoodsReceipt.objects.filter(
            id=serializer.validated_data["goods_receipt_id"],
            purchase_order__requisition__department_id=authorized_department_id,
        ).exists():
            raise PermissionDenied("Purchase returns are limited to your authorized department.")
        code, data = _execute_optional_idempotent(
            request=request,
            scope="procurement.return.create",
            payload=request.data,
            require_key=True,
            work_fn=lambda: (
                status.HTTP_201_CREATED,
                PurchaseReturnSerializer(
                    create_purchase_return(request=request, data=dict(serializer.validated_data))
                ).data,
            ),
        )
        return api_success(data, request=request, status=code)


class PurchaseReturnDetailView(PurchaseReturnDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [
        ("FR-PRO", "returns", PermissionAction.VIEW),
        ("FR-PRO", "goods_receipts", PermissionAction.VIEW),
    ]
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseReturn"

    @extend_schema(
        operation_id="api_v1_procurement_returns_retrieve",
        summary="Retrieve a supplier purchase return",
        responses={200: PurchaseReturnSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Procurement"],
    )
    def get(self, request, return_id):
        try:
            authorized_department_id = _authorized_department_id(
                request, "returns", PermissionAction.VIEW
            )
        except PermissionDenied:
            authorized_department_id = _authorized_department_id(
                request, "goods_receipts", PermissionAction.VIEW
            )
        qs = PurchaseReturn.objects.filter(purchase_order__in=_visible_purchase_orders(request)).select_related(
            "goods_receipt", "purchase_order", "supplier"
        ).prefetch_related("lines__goods_receipt_line__purchase_order_line")
        if authorized_department_id is not None:
            qs = qs.filter(purchase_order__requisition__department_id=authorized_department_id)
        ret = get_object_or_404(qs, id=return_id)
        return api_success(PurchaseReturnSerializer(ret).data, request=request)


class PurchaseReturnDispatchView(PurchaseReturnDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [
        ("FR-PRO", "returns", PermissionAction.UPDATE),
        ("FR-PRO", "goods_receipts", PermissionAction.CREATE),
    ]
    audit_module_code = "FR-PRO"
    audit_resource_type = "PurchaseReturn"

    @extend_schema(
        operation_id="api_v1_procurement_returns_dispatch",
        summary="Dispatch a purchase return to supplier (with exact-once FR-INV reversal for accepted goods)",
        request=PurchaseReturnDispatchSerializer,
        responses={200: PurchaseReturnSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Procurement"],
    )
    def post(self, request, return_id):
        try:
            authorized_department_id = _authorized_department_id(
                request, "returns", PermissionAction.UPDATE
            )
        except PermissionDenied:
            authorized_department_id = _authorized_department_id(
                request, "goods_receipts", PermissionAction.CREATE
            )
        qs = PurchaseReturn.objects.filter(purchase_order__in=_visible_purchase_orders(request))
        if authorized_department_id is not None:
            qs = qs.filter(purchase_order__requisition__department_id=authorized_department_id)
        ret = get_object_or_404(qs, id=return_id)
        serializer = PurchaseReturnDispatchSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        code, data = _execute_optional_idempotent(
            request=request,
            scope=f"procurement.return.dispatch:{return_id}",
            payload=request.data or {},
            require_key=True,
            work_fn=lambda: (
                status.HTTP_200_OK,
                PurchaseReturnSerializer(
                    dispatch_purchase_return(
                        request=request,
                        purchase_return=ret,
                        dispatch_reference=serializer.validated_data.get("dispatch_reference", ""),
                    )
                ).data,
            ),
        )
        return api_success(data, request=request, status=code)


class SupplierInvoiceListCreateView(SupplierInvoiceDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    permission_map = {
        "GET": [("FR-PRO", "supplier_invoices", PermissionAction.VIEW)],
        "POST": [("FR-PRO", "supplier_invoices", PermissionAction.CREATE)],
    }
    audit_module_code = "FR-PRO"
    audit_resource_type = "SupplierInvoice"

    @extend_schema(
        operation_id="api_v1_procurement_supplier_invoices_list",
        summary="List supplier invoice records",
        parameters=[
            OpenApiParameter("purchase_order_id", OpenApiTypes.UUID, OpenApiParameter.QUERY),
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
        ],
        responses={200: SupplierInvoiceSerializer(many=True), 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def get(self, request):
        authorized_department_id = _authorized_department_id(
            request, "supplier_invoices", PermissionAction.VIEW
        )
        queryset = SupplierInvoice.objects.select_related(
            "supplier", "purchase_order"
        ).prefetch_related("lines__purchase_order_line")
        purchase_order_id = request.query_params.get("purchase_order_id")
        if purchase_order_id:
            if authorized_department_id is not None and not PurchaseOrder.objects.filter(
                id=purchase_order_id, requisition__department_id=authorized_department_id
            ).exists():
                raise PermissionDenied("Supplier invoices are limited to your authorized department.")
            queryset = queryset.filter(purchase_order_id=purchase_order_id)
        elif authorized_department_id is not None:
            queryset = queryset.filter(
                purchase_order__requisition__department_id=authorized_department_id
            )
        return paginate_queryset(queryset, request, SupplierInvoiceSerializer)

    @extend_schema(
        operation_id="api_v1_procurement_supplier_invoices_create",
        summary="Record a supplier invoice for three-way matching",
        request=SupplierInvoiceCreateSerializer,
        responses={201: SupplierInvoiceSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def post(self, request):
        serializer = SupplierInvoiceCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        authorized_department_id = _authorized_department_id(
            request, "supplier_invoices", PermissionAction.CREATE
        )
        if authorized_department_id is not None and not PurchaseOrder.objects.filter(
            id=serializer.validated_data["purchase_order_id"],
            requisition__department_id=authorized_department_id,
        ).exists():
            raise PermissionDenied(
                "Supplier invoices require a purchase order from your authorized department."
            )
        code, data = _execute_optional_idempotent(
            request=request,
            scope="procurement.supplier_invoice.create",
            payload=request.data,
            work_fn=lambda: (
                status.HTTP_201_CREATED,
                SupplierInvoiceSerializer(
                    create_supplier_invoice(request=request, data=dict(serializer.validated_data))
                ).data,
            ),
        )
        return api_success(data, request=request, status=code)


class SupplierInvoiceMatchView(SupplierInvoiceDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = WORKSPACE
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "supplier_invoices", PermissionAction.VIEW)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "SupplierInvoice"

    @extend_schema(
        operation_id="api_v1_procurement_supplier_invoices_match_retrieve",
        summary="Compare supplier invoice, purchase order, and accepted receipt values",
        responses={200: SupplierInvoiceMatchSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Procurement"],
    )
    def get(self, request, invoice_id):
        authorized_department_id = _authorized_department_id(
            request, "supplier_invoices", PermissionAction.VIEW
        )
        queryset = SupplierInvoice.objects.select_related(
            "purchase_order", "supplier"
        ).prefetch_related("purchase_order__lines", "lines__purchase_order_line")
        if authorized_department_id is not None:
            queryset = queryset.filter(
                purchase_order__requisition__department_id=authorized_department_id
            )
        invoice = get_object_or_404(queryset, id=invoice_id)
        return api_success(compare_supplier_invoice(invoice), request=request)


class SupplierInvoiceApHandoffView(SupplierInvoiceDepartmentScopeMixin, APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "finance")
    allowed_role_codes = ("R-01", "R-02", "R-11", "R-13", "R-16")
    required_permissions = [
        ("FR-PRO", "supplier_invoices", PermissionAction.APPROVE),
        ("FR-PRO", "supplier_invoices", PermissionAction.CREATE),
    ]
    audit_module_code = "FR-PRO"
    audit_resource_type = "AccountsPayableHandoff"

    @extend_schema(
        operation_id="api_v1_procurement_supplier_invoices_handoff_ap",
        summary="Publish verified exact-match supplier invoice to AP handoff queue (pending FR-FIN)",
        request=ApprovalDecisionSerializer,
        responses={201: AccountsPayableHandoffSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Procurement"],
    )
    def post(self, request, invoice_id):
        authorized_department_id = _authorized_department_id(
            request, "supplier_invoices", PermissionAction.CREATE
        )
        qs = SupplierInvoice.objects.all()
        if authorized_department_id is not None:
            qs = qs.filter(purchase_order__requisition__department_id=authorized_department_id)
        invoice = get_object_or_404(qs, id=invoice_id)
        serializer = ApprovalDecisionSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        code, data = _execute_optional_idempotent(
            request=request,
            scope=f"procurement.supplier_invoice.handoff_ap:{invoice_id}",
            payload=request.data or {},
            require_key=True,
            work_fn=lambda: (
                status.HTTP_201_CREATED,
                AccountsPayableHandoffSerializer(
                    handoff_supplier_invoice_to_ap(
                        request=request,
                        invoice=invoice,
                        notes=serializer.validated_data.get("notes", ""),
                    )
                ).data,
            ),
        )
        return api_success(data, request=request, status=code)


class ApHandoffListView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "finance", "management")
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "supplier_invoices", PermissionAction.VIEW)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "AccountsPayableHandoff"

    @extend_schema(
        operation_id="api_v1_procurement_ap_handoffs_list",
        summary="List pending Finance AP handoff contracts",
        responses={200: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def get(self, request):
        _require_hospital_scope(request, "supplier_invoices", PermissionAction.VIEW)
        hospital = _resolve_hospital(request)
        return api_success(
            get_ap_pending_handoffs_contract(hospital_id=hospital.id if hospital else None),
            request=request,
        )


class ProcurementSummaryReportView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "management", "finance")
    allowed_role_codes = ROLES
    required_permissions = [
        ("FR-PRO", "reports", PermissionAction.VIEW),
        ("FR-PRO", "purchase_orders", PermissionAction.VIEW),
    ]
    audit_module_code = "FR-PRO"
    audit_resource_type = "ProcurementReport"

    @extend_schema(
        operation_id="api_v1_procurement_reports_summary",
        summary="Retrieve procurement volume, commitments, inspection, return & AP handoff summary",
        responses={200: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def get(self, request):
        dept_id = _authorized_department_id(request, "purchase_orders", PermissionAction.VIEW)
        hospital = _resolve_hospital(request)
        return api_success(
            get_procurement_summary_for_reporting(
                hospital_id=hospital.id if hospital else None,
                department_id=dept_id,
            ),
            request=request,
        )


class ProcurementReconciliationView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "management", "finance")
    allowed_role_codes = ROLES
    required_permissions = [
        ("FR-PRO", "reports", PermissionAction.VIEW),
        ("FR-PRO", "supplier_invoices", PermissionAction.VIEW),
    ]
    audit_module_code = "FR-PRO"
    audit_resource_type = "ProcurementReconciliation"

    @extend_schema(
        operation_id="api_v1_procurement_reconciliation_retrieve",
        summary="Retrieve end-to-end PO -> GRN -> FR-INV -> Invoice -> AP reconciliation metrics",
        responses={200: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def get(self, request):
        dept_id = _authorized_department_id(request, "supplier_invoices", PermissionAction.VIEW)
        hospital = _resolve_hospital(request)
        summary = get_procurement_summary_for_reporting(
            hospital_id=hospital.id if hospital else None,
            department_id=dept_id,
        )
        ap_data = (
            get_ap_pending_handoffs_contract(hospital_id=hospital.id if hospital else None)
            if dept_id is None
            else {"pending_count": None, "handoffs": []}
        )
        handoff_count = AccountsPayableHandoff.objects.count()
        return api_success(
            {
                "summary": summary,
                "ap_handoff_total": handoff_count,
                "pending_ap_handoffs": ap_data["pending_count"],
                "ap_handoffs": ap_data["handoffs"],
            },
            request=request,
        )


class ProcurementExportView(APIView):
    def get_permission_department_id(self, request):
        return _grant_department_for_permission(request)

    permission_classes = [PortalPermission]
    allowed_workspaces = ("supply-chain", "management", "finance")
    allowed_role_codes = ROLES
    required_permissions = [("FR-PRO", "reports", PermissionAction.VIEW)]
    audit_module_code = "FR-PRO"
    audit_resource_type = "ProcurementReport"

    @extend_schema(
        operation_id="api_v1_procurement_report_export",
        summary="Export authorized Procurement records as PDF or Excel",
        parameters=[
            OpenApiParameter("file_type", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=["pdf", "xlsx"]),
            OpenApiParameter("date_from", OpenApiTypes.DATE, OpenApiParameter.QUERY),
            OpenApiParameter("date_to", OpenApiTypes.DATE, OpenApiParameter.QUERY),
        ],
        responses={200: OpenApiTypes.BINARY, 400: dict, 401: dict, 403: dict},
        tags=["Procurement"],
    )
    def get(self, request, resource: str):
        if resource not in ("requisitions", "orders", "goods-receipts", "returns", "supplier-invoices"):
            raise ValidationError({"resource": "Unsupported procurement export resource."})
        fmt = request.query_params.get("file_type", "pdf")
        if fmt not in ("pdf", "xlsx"):
            raise ValidationError({"file_type": "file_type must be pdf or xlsx."})
        from rest_framework import serializers

        class ExportDatesSerializer(serializers.Serializer):
            date_from = serializers.DateField(required=False)
            date_to = serializers.DateField(required=False)

            def validate(self, attrs):
                if attrs.get("date_from") and attrs.get("date_to") and attrs["date_from"] > attrs["date_to"]:
                    raise ValidationError({"date_to": "Must be on or after date_from."})
                return attrs

        dates = ExportDatesSerializer(data=request.query_params)
        dates.is_valid(raise_exception=True)
        date_from = dates.validated_data.get("date_from")
        date_to = dates.validated_data.get("date_to")

        def in_period(queryset, field):
            if date_from:
                queryset = queryset.filter(**{field + "__gte": date_from})
            if date_to:
                queryset = queryset.filter(**{field + "__lte": date_to})
            return queryset

        dept_id = _authorized_department_id(request, "purchase_orders", PermissionAction.VIEW)
        hospital = active_hospital_for_grant(getattr(request, "active_grant", None))
        if hospital is None:
            raise PermissionDenied("An active hospital assignment is required.")
        visible_orders = _visible_purchase_orders(request)

        if resource == "requisitions":
            qs = _visible_requisitions(request).select_related("department")
            qs = in_period(qs, "created_at__date")
            if dept_id:
                qs = qs.filter(department_id=dept_id)
            headers = ["Requisition #", "Department", "Status", "Needed By", "Justification"]
            rows = [[r.requisition_number, r.department.name, r.status, str(r.needed_by or ""), r.justification[:80]] for r in qs[:10000]]
        elif resource == "orders":
            qs = in_period(visible_orders.select_related("supplier"), "created_at__date")
            if dept_id:
                qs = qs.filter(requisition__department_id=dept_id)
            headers = ["PO #", "Supplier", "Status", "Receipt Status", "Total Amount"]
            rows = [[o.po_number, o.supplier.name, o.status, o.receipt_status, str(o.total_amount)] for o in qs[:10000]]
        elif resource == "goods-receipts":
            qs = GoodsReceipt.objects.select_related("purchase_order").filter(purchase_order__in=visible_orders)
            qs = in_period(qs, "received_at__date")
            if dept_id:
                qs = qs.filter(purchase_order__requisition__department_id=dept_id)
            headers = ["GRN #", "PO #", "Status", "Delivery Ref", "Received At"]
            rows = [[g.grn_number, g.purchase_order.po_number, g.status, g.delivery_reference, g.received_at.isoformat()] for g in qs[:10000]]
        elif resource == "returns":
            qs = PurchaseReturn.objects.select_related("supplier", "purchase_order").filter(purchase_order__in=visible_orders)
            qs = in_period(qs, "created_at__date")
            if dept_id:
                qs = qs.filter(purchase_order__requisition__department_id=dept_id)
            headers = ["Return #", "PO #", "Supplier", "Status", "Reason"]
            rows = [[r.return_number, r.purchase_order.po_number, r.supplier.name, r.status, r.reason[:80]] for r in qs[:10000]]
        else:
            qs = SupplierInvoice.objects.select_related("supplier", "purchase_order").filter(purchase_order__in=visible_orders)
            qs = in_period(qs, "invoice_date")
            if dept_id:
                qs = qs.filter(purchase_order__requisition__department_id=dept_id)
            headers = ["Invoice #", "PO #", "Supplier", "Match Status", "Submitted Amount"]
            rows = [[i.invoice_number, i.purchase_order.po_number, i.supplier.name, i.match_status, str(i.submitted_amount)] for i in qs[:10000]]

        from apps.reporting.exports import build_reporting_pdf, build_reporting_xlsx
        from apps.common.audit import record_audit_event
        from apps.audit.models import AuditOutcome
        import uuid as _uuid

        ref = str(_uuid.uuid4())
        hospital_name = hospital.hospital_name if hospital else "NextCare Hospital"
        kwargs = dict(
            hospital_name=hospital_name,
            report_title=f"Procurement {resource.replace('-', ' ').title()} Report",
            export_reference=ref,
            metadata_rows=[("Row count", str(len(rows))), ("From", str(date_from or "All dates")), ("To", str(date_to or "All dates"))],
            sections=[{"title": f"Procurement {resource}", "headers": headers, "rows": rows}],
            privacy_notice="Confidential. Authorized hospital use only.",
        )
        data = build_reporting_pdf(**kwargs, hospital_lines=[]) if fmt == "pdf" else build_reporting_xlsx(**kwargs)
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=request.active_grant.user_role.role.code,
            action="procurement.report.exported",
            module_code="FR-PRO",
            resource_type="ProcurementReport",
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"resource": resource, "format": fmt, "count": len(rows), "date_from": str(date_from or ""), "date_to": str(date_to or ""), "reference": ref},
        )
        response = HttpResponse(data, content_type="application/pdf" if fmt == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = f'attachment; filename="procurement-{resource}.{fmt}"'
        response["Cache-Control"] = "no-store"
        return response
