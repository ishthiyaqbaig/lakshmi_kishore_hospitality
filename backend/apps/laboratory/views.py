import uuid
from datetime import date

from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema
from rest_framework.views import APIView

from apps.administration.models import Department, ServiceCatalog, Tariff
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.pagination import NextCarePageNumberPagination
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.services import active_grants_for_user

from .models import (
    LabOrder,
    LabOrderItem,
    LabOrderStatus,
    LabReport,
    LabReportStatus,
    LabReportVersion,
    LabResult,
    LabSample,
    LabSampleStatus,
    LabTest,
    LabTestCategory,
    LabTestPackage,
)
from .pdf import render_lab_report_pdf, render_sample_label_pdf
from .permissions import LaboratoryPortalPermission
from .serializers import (
    LabBillingServiceSerializer,
    LabCriticalAcknowledgementResultSerializer,
    LabCriticalAcknowledgementSerializer,
    LabDashboardSummarySerializer,
    LabOrderCreateSerializer,
    LabOrderSerializer,
    LabReportCorrectionResultSerializer,
    LabReportCorrectionSerializer,
    LabReportSerializer,
    LabResultAmendSerializer,
    LabResultApprovalSerializer,
    LabResultCreateSerializer,
    LabResultHistorySerializer,
    LabResultRevisionSerializer,
    LabResultSerializer,
    LabResultUpdateSerializer,
    LabResultVerifySerializer,
    LabSampleCollectSerializer,
    LabSampleEventSerializer,
    LabSampleSerializer,
    LabTestCategorySerializer,
    LabTestPackageSerializer,
    LabTestSerializer,
    LabTransitionReasonSerializer,
    LabTurnaroundRowSerializer,
    LabWorkloadRowSerializer,
)
from .services import (
    accept_sample,
    acknowledge_critical_result,
    amend_released_result,
    approve_report,
    approve_result,
    cancel_lab_order,
    collect_sample,
    correct_report,
    create_lab_order,
    dashboard_summary,
    enter_result,
    hospital_id_for_grant,
    list_turnaround_summary,
    receive_sample,
    recollect_sample,
    reject_sample,
    release_report,
    start_sample_processing,
    update_draft_result,
    verify_result,
)


class LabAPIView(APIView):
    permission_classes = [LaboratoryPortalPermission]
    audit_module_code = "FR-LAB"

    def get_grant(self):
        grant = getattr(self.request, "active_grant", None)
        if grant is None:
            session = getattr(self.request, "auth", None)
            if session:
                grant = active_grants_for_user(self.request.user).filter(id=session.active_grant_id).first()
        if grant is None:
            raise NextCareApiError(code="WORKSPACE_GRANT_REQUIRED", message="An active laboratory workspace grant is required.", status_code=403)
        return grant

    def get_hospital_id(self):
        return hospital_id_for_grant(self.get_grant())

    def get_department_id(self):
        return self.get_grant().user_role.department_id

    def get_role_code(self):
        return self.get_grant().user_role.role.code

    def get_permission_department_id(self, request):
        session = getattr(request, "auth", None)
        if not session:
            return None
        grant = active_grants_for_user(request.user).filter(id=session.active_grant_id).first()
        return grant.user_role.department_id if grant else None

    def scoped_orders(self):
        qs = LabOrder.objects.filter(hospital_id=self.get_hospital_id()).select_related("patient", "encounter", "ordered_by", "ordering_department", "lab_department").prefetch_related("items")
        if self.get_role_code() == "R-03":
            return qs.filter(ordering_department_id=self.get_department_id(), ordered_by_id=self.request.user.id)
        return qs.filter(lab_department_id=self.get_department_id())

    def scoped_samples(self):
        return (
            LabSample.objects.filter(hospital_id=self.get_hospital_id(), order_item__order__lab_department_id=self.get_department_id())
            .exclude(order_item__order__status=LabOrderStatus.CANCELLED)
            .select_related("order_item__order__patient", "order_item__order", "order_item__test", "order_item__assigned_technician", "collected_by")
            .prefetch_related("results")
        )

    def scoped_results(self):
        qs = LabResult.objects.filter(order_item__order__hospital_id=self.get_hospital_id()).select_related("order_item__order__patient", "order_item__test", "sample").prefetch_related("critical_acknowledgements__acknowledged_by")
        if self.get_role_code() == "R-03":
            return qs.filter(order_item__order__ordering_department_id=self.get_department_id(), order_item__order__ordered_by_id=self.request.user.id)
        return qs.filter(order_item__order__lab_department_id=self.get_department_id())

    def scoped_reports(self):
        qs = LabReport.objects.filter(hospital_id=self.get_hospital_id()).select_related("order__patient", "order__lab_department").prefetch_related("versions")
        if self.get_role_code() == "R-03":
            return qs.filter(order__ordering_department_id=self.get_department_id(), order__ordered_by_id=self.request.user.id)
        return qs.filter(order__lab_department_id=self.get_department_id())


def _audit_catalogue(request, action, resource_type, resource_id, after):
    record_audit_event(
        request=request,
        actor_user=request.user,
        action=action,
        module_code="FR-LAB",
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot=after,
    )


def _paginate(request, queryset, serializer_class):
    paginator = NextCarePageNumberPagination()
    page = paginator.paginate_queryset(queryset, request)
    return paginator.get_paginated_response(serializer_class(page, many=True).data)


def _lab_schema(
    operation_id,
    response,
    *,
    request=None,
    parameters=None,
    success_status=200,
):
    success_statuses = (
        success_status if isinstance(success_status, tuple) else (success_status,)
    )
    responses = {status: response for status in success_statuses}
    responses.update({status: dict for status in (400, 401, 403, 404, 422)})
    return extend_schema(
        operation_id=operation_id,
        request=request,
        responses=responses,
        parameters=parameters or [],
        tags=["Laboratory"],
    )


def _parse_optional_uuid(request, param_name):
    raw = (request.query_params.get(param_name) or "").strip()
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise NextCareApiError(code="INVALID_UUID", message=f"Query parameter '{param_name}' must be a valid UUID.", status_code=400) from exc


def _search_order_queryset(qs, search):
    if not search:
        return qs
    return qs.filter(
        Q(order_number__icontains=search)
        | Q(patient__uhid__icontains=search)
        | Q(patient__first_name__icontains=search)
        | Q(patient__last_name__icontains=search)
        | Q(items__test_name_snapshot__icontains=search)
        | Q(items__test_code_snapshot__icontains=search)
    ).distinct()


# Client-approved baseline R-07 and R-08 role bindings in seed_demo / ROLE_MODULE_ACTION_MATRIX.csv
LAB_TECH_CAPABILITY = ("FR-LAB", "lab_result", PermissionAction.CREATE)
LAB_APPROVER_CAPABILITY = ("FR-LAB", "lab_result", PermissionAction.RELEASE)


class LabDashboardView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-07", "R-08")
    required_permissions = [
        ("FR-LAB", "lab_workspace", PermissionAction.VIEW),
        LAB_TECH_CAPABILITY,
        LAB_APPROVER_CAPABILITY,
    ]

    @_lab_schema(
        "lab_dashboard_retrieve",
        LabDashboardSummarySerializer,
    )
    def get(self, request):
        return api_success(dashboard_summary(hospital_id=self.get_hospital_id(), department_id=self.get_department_id()), request=request)


class LabTestCategoryListCreateView(LabAPIView):
    allowed_workspaces_map = {"GET": ("laboratory", "doctor", "administration"), "POST": ("laboratory", "administration")}
    allowed_role_codes_map = {"GET": ("R-01", "R-03", "R-07", "R-08"), "POST": ("R-01", "R-08")}
    permission_map = {
        "GET": [("FR-LAB", "lab_test", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY],
        "POST": [("FR-LAB", "lab_test", PermissionAction.CONFIGURE), LAB_APPROVER_CAPABILITY],
    }

    @_lab_schema(
        "lab_test_category_list",
        LabTestCategorySerializer(many=True),
        parameters=[
            OpenApiParameter("active", bool),
            OpenApiParameter("page", int),
            OpenApiParameter("page_size", int),
        ],
    )
    def get(self, request):
        qs = LabTestCategory.objects.filter(hospital_id=self.get_hospital_id())
        if request.query_params.get("active") in ("true", "false"):
            qs = qs.filter(is_active=request.query_params["active"] == "true")
        return _paginate(request, qs, LabTestCategorySerializer)

    @_lab_schema(
        "lab_test_category_create",
        LabTestCategorySerializer,
        request=LabTestCategorySerializer,
        success_status=201,
    )
    def post(self, request):
        serializer = LabTestCategorySerializer(data=request.data, context={"hospital_id": self.get_hospital_id()})
        serializer.is_valid(raise_exception=True)
        category = serializer.save(hospital_id=self.get_hospital_id(), created_by=request.user)
        _audit_catalogue(request, "lab.test_category.created", "LabTestCategory", category.id, {"code": category.code, "name": category.name})
        return api_success(LabTestCategorySerializer(category).data, request=request, status=201)


class LabTestCategoryDetailView(LabAPIView):
    allowed_workspaces = ("administration", "laboratory")
    allowed_role_codes = ("R-01", "R-08")
    required_permissions = [("FR-LAB", "lab_test", PermissionAction.CONFIGURE), LAB_APPROVER_CAPABILITY]

    @_lab_schema(
        "lab_test_category_update",
        LabTestCategorySerializer,
        request=LabTestCategorySerializer,
    )
    def patch(self, request, category_id):
        category = get_object_or_404(LabTestCategory, id=category_id, hospital_id=self.get_hospital_id())
        serializer = LabTestCategorySerializer(category, data=request.data, partial=True, context={"hospital_id": self.get_hospital_id()})
        serializer.is_valid(raise_exception=True)
        category = serializer.save(updated_by=request.user)
        _audit_catalogue(request, "lab.test_category.updated", "LabTestCategory", category.id, {"code": category.code, "name": category.name, "is_active": category.is_active})
        return api_success(LabTestCategorySerializer(category).data, request=request)


class LabBillingServiceListView(LabAPIView):
    allowed_workspaces = ("laboratory", "administration")
    allowed_role_codes = ("R-01", "R-08")
    required_permissions = [("FR-LAB", "lab_test", PermissionAction.VIEW), LAB_APPROVER_CAPABILITY]

    @_lab_schema(
        "lab_billing_service_list",
        LabBillingServiceSerializer(many=True),
    )
    def get(self, request):
        qs = ServiceCatalog.objects.filter(service_category__iexact="LABORATORY", is_active=True).filter(
            Q(department__hospital_id=self.get_hospital_id()) | Q(department__isnull=True)
        ).order_by("service_code")
        now = timezone.now()
        rows = []
        for service in qs:
            tariffs = Tariff.objects.filter(service=service, effective_from__lte=now).filter(Q(effective_to__isnull=True) | Q(effective_to__gt=now)).order_by("payer_category")
            rows.append({
                "id": str(service.id),
                "service_code": service.service_code,
                "name": service.name,
                "tax_code": service.tax_code,
                "tariff_options": [{"payer_category": tariff.payer_category, "unit_price": str(tariff.unit_price)} for tariff in tariffs],
            })
        return api_success(rows, request=request)


class LabTestListCreateView(LabAPIView):
    allowed_workspaces_map = {"GET": ("laboratory", "doctor", "administration"), "POST": ("laboratory", "administration")}
    allowed_role_codes_map = {"GET": ("R-01", "R-03", "R-07", "R-08"), "POST": ("R-01", "R-08")}
    permission_map = {
        "GET": [("FR-LAB", "lab_test", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY],
        "POST": [("FR-LAB", "lab_test", PermissionAction.CONFIGURE), LAB_APPROVER_CAPABILITY],
    }

    @_lab_schema(
        "lab_test_list",
        LabTestSerializer(many=True),
        parameters=[
            OpenApiParameter("search", str),
            OpenApiParameter("category", str),
            OpenApiParameter("active", bool),
            OpenApiParameter("page", int),
            OpenApiParameter("page_size", int),
        ],
    )
    def get(self, request):
        qs = LabTest.objects.filter(hospital_id=self.get_hospital_id()).select_related("category", "service")
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(test_code__icontains=search) | Q(test_name__icontains=search) | Q(sample_type__icontains=search))
        if request.query_params.get("category"):
            qs = qs.filter(category_id=request.query_params["category"])
        if request.query_params.get("active") in ("true", "false"):
            qs = qs.filter(is_active=request.query_params["active"] == "true")
        return _paginate(request, qs, LabTestSerializer)

    @_lab_schema(
        "lab_test_create",
        LabTestSerializer,
        request=LabTestSerializer,
        success_status=201,
    )
    def post(self, request):
        serializer = LabTestSerializer(data=request.data, context={"hospital_id": self.get_hospital_id()})
        serializer.is_valid(raise_exception=True)
        test = serializer.save(hospital_id=self.get_hospital_id(), created_by=request.user)
        _audit_catalogue(request, "lab.test.created", "LabTest", test.id, {"test_code": test.test_code, "test_name": test.test_name})
        return api_success(LabTestSerializer(test).data, request=request, status=201)


class LabTestDetailView(LabAPIView):
    allowed_workspaces_map = {"GET": ("laboratory", "doctor", "administration"), "PATCH": ("laboratory", "administration")}
    allowed_role_codes_map = {"GET": ("R-01", "R-03", "R-07", "R-08"), "PATCH": ("R-01", "R-08")}
    permission_map = {"GET": [("FR-LAB", "lab_test", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY], "PATCH": [("FR-LAB", "lab_test", PermissionAction.CONFIGURE), LAB_APPROVER_CAPABILITY]}

    @_lab_schema("lab_test_retrieve", LabTestSerializer)
    def get(self, request, test_id):
        test = get_object_or_404(LabTest.objects.select_related("category", "service"), id=test_id, hospital_id=self.get_hospital_id())
        return api_success(LabTestSerializer(test).data, request=request)

    @_lab_schema(
        "lab_test_update",
        LabTestSerializer,
        request=LabTestSerializer,
    )
    def patch(self, request, test_id):
        test = get_object_or_404(LabTest, id=test_id, hospital_id=self.get_hospital_id())
        serializer = LabTestSerializer(test, data=request.data, partial=True, context={"hospital_id": self.get_hospital_id()})
        serializer.is_valid(raise_exception=True)
        test = serializer.save(updated_by=request.user)
        _audit_catalogue(request, "lab.test.updated", "LabTest", test.id, {"test_code": test.test_code, "test_name": test.test_name, "is_active": test.is_active})
        return api_success(LabTestSerializer(test).data, request=request)


class LabTestPackageListCreateView(LabAPIView):
    allowed_workspaces_map = {"GET": ("laboratory", "doctor", "administration"), "POST": ("laboratory", "administration")}
    allowed_role_codes_map = {"GET": ("R-01", "R-03", "R-07", "R-08"), "POST": ("R-01", "R-08")}
    permission_map = {
        "GET": [("FR-LAB", "lab_test", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY],
        "POST": [("FR-LAB", "lab_test", PermissionAction.CONFIGURE), LAB_APPROVER_CAPABILITY],
    }

    @_lab_schema(
        "lab_test_package_list",
        LabTestPackageSerializer(many=True),
        parameters=[
            OpenApiParameter("page", int),
            OpenApiParameter("page_size", int),
        ],
    )
    def get(self, request):
        qs = LabTestPackage.objects.filter(hospital_id=self.get_hospital_id()).prefetch_related("items__test")
        return _paginate(request, qs, LabTestPackageSerializer)

    @_lab_schema(
        "lab_test_package_create",
        LabTestPackageSerializer,
        request=LabTestPackageSerializer,
        success_status=201,
    )
    def post(self, request):
        serializer = LabTestPackageSerializer(data=request.data, context={"hospital_id": self.get_hospital_id()})
        serializer.is_valid(raise_exception=True)
        package = serializer.save(hospital_id=self.get_hospital_id(), created_by=request.user)
        _audit_catalogue(request, "lab.test_package.created", "LabTestPackage", package.id, {"package_code": package.package_code, "package_name": package.package_name})
        return api_success(LabTestPackageSerializer(package).data, request=request, status=201)


class LabTestPackageDetailView(LabAPIView):
    allowed_workspaces = ("laboratory", "administration")
    allowed_role_codes = ("R-01", "R-08")
    required_permissions = [("FR-LAB", "lab_test", PermissionAction.CONFIGURE), LAB_APPROVER_CAPABILITY]

    @_lab_schema(
        "lab_test_package_update",
        LabTestPackageSerializer,
        request=LabTestPackageSerializer,
    )
    def patch(self, request, package_id):
        package = get_object_or_404(LabTestPackage, id=package_id, hospital_id=self.get_hospital_id())
        serializer = LabTestPackageSerializer(package, data=request.data, partial=True, context={"hospital_id": self.get_hospital_id()})
        serializer.is_valid(raise_exception=True)
        package = serializer.save(updated_by=request.user)
        _audit_catalogue(request, "lab.test_package.updated", "LabTestPackage", package.id, {"package_code": package.package_code, "package_name": package.package_name, "is_active": package.is_active})
        return api_success(LabTestPackageSerializer(package).data, request=request)


class LabOrderListCreateView(LabAPIView):
    allowed_workspaces_map = {"GET": ("laboratory", "doctor"), "POST": ("doctor",)}
    allowed_role_codes_map = {"GET": ("R-03", "R-07", "R-08"), "POST": ("R-03",)}
    permission_map = {
        "GET": [("FR-LAB", "lab_order", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY],
        "POST": [("FR-LAB", "lab_order", PermissionAction.CREATE)],
    }

    @_lab_schema(
        "lab_order_list",
        LabOrderSerializer(many=True),
        parameters=[
            OpenApiParameter("search", str),
            OpenApiParameter("status", str),
            OpenApiParameter("priority", str),
            OpenApiParameter("encounter_id", str),
            OpenApiParameter("patient_id", str),
            OpenApiParameter("date_from", str),
            OpenApiParameter("date_to", str),
            OpenApiParameter("page", int),
            OpenApiParameter("page_size", int),
        ],
    )
    def get(self, request):
        qs = self.scoped_orders()
        qs = _search_order_queryset(qs, request.query_params.get("search", "").strip())
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        if request.query_params.get("priority"):
            qs = qs.filter(priority=request.query_params["priority"])
        encounter_id = _parse_optional_uuid(request, "encounter_id")
        if encounter_id:
            qs = qs.filter(encounter_id=encounter_id)
        patient_id = _parse_optional_uuid(request, "patient_id")
        if patient_id:
            qs = qs.filter(patient_id=patient_id)
        if request.query_params.get("date_from"):
            qs = qs.filter(ordered_at__date__gte=request.query_params["date_from"])
        if request.query_params.get("date_to"):
            qs = qs.filter(ordered_at__date__lte=request.query_params["date_to"])
        return _paginate(request, qs.distinct(), LabOrderSerializer)

    @_lab_schema(
        "lab_order_create",
        LabOrderSerializer,
        request=LabOrderCreateSerializer,
        success_status=(200, 201),
    )
    def post(self, request):
        serializer = LabOrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        grant = self.get_grant()
        department_id = grant.user_role.department_id
        data = serializer.validated_data
        ordering_department_id = data.get("ordering_department_id") or department_id
        if not ordering_department_id:
            raise NextCareApiError(code="DEPARTMENT_REQUIRED", message="The active grant must have a department.", status_code=422)
        if str(ordering_department_id) != str(department_id):
            raise NextCareApiError(code="DEPARTMENT_SCOPE_DENIED", message="Orders must originate from the active department.", status_code=403)
        key = request.headers.get("Idempotency-Key", "").strip()
        lab_department_id = data.get("lab_department_id")
        if not lab_department_id:
            default_lab_department = Department.objects.filter(hospital_id=self.get_hospital_id(), code__iexact="LAB", is_active=True).first()
            if default_lab_department is None:
                raise NextCareApiError(code="LAB_DEPARTMENT_NOT_CONFIGURED", message="Configure a laboratory department before placing investigation orders.", status_code=422)
            lab_department_id = default_lab_department.id
        order, created = create_lab_order(
            hospital_id=self.get_hospital_id(), actor=request.user, patient_id=data["patient_id"],
            encounter_id=data.get("encounter_id"), ordering_department_id=ordering_department_id,
            lab_department_id=lab_department_id, test_ids=data.get("test_ids", []),
            package_ids=data.get("package_ids", []), priority=data["priority"],
            clinical_notes=data.get("clinical_notes", ""), idempotency_key=key, request=request,
        )
        return api_success(LabOrderSerializer(order).data, request=request, status=201 if created else 200)


class LabOrderDetailView(LabAPIView):
    allowed_workspaces = ("laboratory", "doctor")
    allowed_role_codes = ("R-03", "R-07", "R-08")
    required_permissions = [("FR-LAB", "lab_order", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY]

    @_lab_schema("lab_order_retrieve", LabOrderSerializer)
    def get(self, request, order_id):
        order = get_object_or_404(self.scoped_orders(), id=order_id)
        return api_success(LabOrderSerializer(order).data, request=request)


class LabOrderCancelView(LabAPIView):
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    required_permissions = [("FR-LAB", "lab_order", PermissionAction.CANCEL)]

    @_lab_schema(
        "lab_order_cancel",
        LabOrderSerializer,
        request=LabTransitionReasonSerializer,
    )
    def post(self, request, order_id):
        order = get_object_or_404(self.scoped_orders(), id=order_id)
        serializer = LabTransitionReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = cancel_lab_order(order, actor=request.user, reason=serializer.validated_data.get("reason", ""), request=request)
        return api_success(LabOrderSerializer(updated).data, request=request)


class LabSampleListView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-07", "R-08")
    required_permissions = [("FR-LAB", "lab_sample", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY]

    @_lab_schema(
        "lab_sample_list",
        LabSampleSerializer(many=True),
        parameters=[
            OpenApiParameter("search", str),
            OpenApiParameter("status", str),
            OpenApiParameter("date_from", str),
            OpenApiParameter("date_to", str),
            OpenApiParameter("page", int),
            OpenApiParameter("page_size", int),
        ],
    )
    def get(self, request):
        qs = self.scoped_samples()
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(barcode__icontains=search) | Q(sample_number__icontains=search) | Q(order_item__order__order_number__icontains=search) | Q(order_item__order__patient__uhid__icontains=search) | Q(order_item__test_name_snapshot__icontains=search))
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        if request.query_params.get("date_from"):
            qs = qs.filter(created_at__date__gte=request.query_params["date_from"])
        if request.query_params.get("date_to"):
            qs = qs.filter(created_at__date__lte=request.query_params["date_to"])
        return _paginate(request, qs, LabSampleSerializer)


class LabSampleHistoryView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-07", "R-08")
    required_permissions = [("FR-LAB", "lab_sample", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY]

    @_lab_schema(
        "lab_sample_history_list",
        LabSampleEventSerializer(many=True),
    )
    def get(self, request, sample_id):
        sample = get_object_or_404(self.scoped_samples(), id=sample_id)
        events = sample.events.select_related("actor").order_by("occurred_at", "id")
        return api_success(LabSampleEventSerializer(events, many=True).data, request=request)


class LabSampleDetailView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-07", "R-08")
    required_permissions = [("FR-LAB", "lab_sample", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY]

    @_lab_schema("lab_sample_retrieve", LabSampleSerializer)
    def get(self, request, sample_id):
        sample = get_object_or_404(self.scoped_samples(), id=sample_id)
        return api_success(LabSampleSerializer(sample).data, request=request)


class LabSampleCollectView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-07",)
    required_permissions = [("FR-LAB", "lab_sample", PermissionAction.CREATE), LAB_TECH_CAPABILITY]

    @_lab_schema(
        "lab_sample_collect",
        LabSampleSerializer,
        request=LabSampleCollectSerializer,
    )
    def post(self, request, sample_id):
        sample = get_object_or_404(self.scoped_samples(), id=sample_id)
        serializer = LabSampleCollectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = collect_sample(sample, actor=request.user, request=request, **serializer.validated_data)
        return api_success(LabSampleSerializer(updated).data, request=request)


class LabSampleReceiveView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-07",)
    required_permissions = [("FR-LAB", "lab_sample", PermissionAction.UPDATE), LAB_TECH_CAPABILITY]

    @_lab_schema("lab_sample_receive", LabSampleSerializer)
    def post(self, request, sample_id):
        sample = get_object_or_404(self.scoped_samples(), id=sample_id)
        return api_success(LabSampleSerializer(receive_sample(sample, actor=request.user, request=request)).data, request=request)


class LabSampleAcceptView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-07",)
    required_permissions = [("FR-LAB", "lab_sample", PermissionAction.UPDATE), LAB_TECH_CAPABILITY]

    @_lab_schema("lab_sample_accept", LabSampleSerializer)
    def post(self, request, sample_id):
        sample = get_object_or_404(self.scoped_samples(), id=sample_id)
        return api_success(LabSampleSerializer(accept_sample(sample, actor=request.user, request=request)).data, request=request)


class LabSampleRejectView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-07",)
    required_permissions = [("FR-LAB", "lab_sample", PermissionAction.REJECT), LAB_TECH_CAPABILITY]

    @_lab_schema(
        "lab_sample_reject",
        LabSampleSerializer,
        request=LabTransitionReasonSerializer,
    )
    def post(self, request, sample_id):
        sample = get_object_or_404(self.scoped_samples(), id=sample_id)
        serializer = LabTransitionReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = reject_sample(sample, actor=request.user, reason=serializer.validated_data.get("reason", ""), request=request)
        return api_success(LabSampleSerializer(updated).data, request=request)


class LabSampleRecollectView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-07",)
    required_permissions = [("FR-LAB", "lab_sample", PermissionAction.CREATE), LAB_TECH_CAPABILITY]

    @_lab_schema(
        "lab_sample_recollect",
        LabSampleSerializer,
        success_status=201,
    )
    def post(self, request, sample_id):
        sample = get_object_or_404(self.scoped_samples(), id=sample_id)
        replacement = recollect_sample(sample, actor=request.user, request=request)
        return api_success(LabSampleSerializer(replacement).data, request=request, status=201)


class LabSampleLabelPdfView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-07", "R-08")
    required_permissions = [("FR-LAB", "lab_sample", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY]

    @extend_schema(
        operation_id="lab_sample_label_download",
        responses={200: OpenApiTypes.BINARY, 401: dict, 403: dict, 404: dict},
        tags=["Laboratory"],
    )
    def get(self, request, sample_id):
        sample = get_object_or_404(self.scoped_samples(), id=sample_id)
        response = HttpResponse(render_sample_label_pdf(sample), content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="{sample.sample_number}.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response


class LabProcessingWorklistView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-07",)
    required_permissions = [("FR-LAB", "lab_sample", PermissionAction.VIEW), LAB_TECH_CAPABILITY]

    @_lab_schema(
        "lab_processing_worklist_list",
        LabSampleSerializer(many=True),
        parameters=[
            OpenApiParameter("page", int),
            OpenApiParameter("page_size", int),
        ],
    )
    def get(self, request):
        qs = self.scoped_samples().filter(status__in=[LabSampleStatus.ACCEPTED, LabSampleStatus.PROCESSING])
        return _paginate(request, qs, LabSampleSerializer)


class LabStartProcessingView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-07",)
    required_permissions = [("FR-LAB", "lab_sample", PermissionAction.UPDATE), LAB_TECH_CAPABILITY]

    @_lab_schema("lab_sample_start_processing", LabSampleSerializer)
    def post(self, request, sample_id):
        sample = get_object_or_404(self.scoped_samples(), id=sample_id)
        updated = start_sample_processing(sample, actor=request.user, request=request)
        return api_success(LabSampleSerializer(updated).data, request=request)


class LabResultListCreateView(LabAPIView):
    allowed_workspaces_map = {"GET": ("laboratory",), "POST": ("laboratory",)}
    allowed_role_codes_map = {"GET": ("R-07", "R-08"), "POST": ("R-07",)}
    permission_map = {
        "GET": [("FR-LAB", "lab_result", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY],
        "POST": [("FR-LAB", "lab_result", PermissionAction.CREATE)],
    }

    @_lab_schema(
        "lab_result_list",
        LabResultSerializer(many=True),
        parameters=[
            OpenApiParameter("status", str),
            OpenApiParameter("search", str),
            OpenApiParameter("page", int),
            OpenApiParameter("page_size", int),
        ],
    )
    def get(self, request):
        qs = self.scoped_results()
        status = request.query_params.get("status", "")
        if status == "verification_queue":
            qs = qs.filter(status__in=["submitted", "amended"])
        elif status == "approval_queue":
            qs = qs.filter(status="verified")
        elif status:
            qs = qs.filter(status=status)
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(order_item__order__order_number__icontains=search) | Q(order_item__order__patient__uhid__icontains=search) | Q(order_item__test_name_snapshot__icontains=search))
        return _paginate(request, qs, LabResultSerializer)

    @_lab_schema(
        "lab_result_create",
        LabResultSerializer,
        request=LabResultCreateSerializer,
        success_status=201,
    )
    def post(self, request):
        serializer = LabResultCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        from .models import LabOrderItem
        order_item = get_object_or_404(LabOrderItem.objects.select_related("order", "test"), id=data["order_item_id"], order__hospital_id=self.get_hospital_id(), order__lab_department_id=self.get_department_id())
        sample = get_object_or_404(LabSample.objects.filter(hospital_id=self.get_hospital_id(), order_item=order_item, order_item__order__lab_department_id=self.get_department_id()), id=data["sample_id"])
        result = enter_result(order_item=order_item, sample=sample, actor=request.user, result_value=data["result_value"], numeric_value=data.get("numeric_value"), unit=data.get("unit", ""), processing_notes=data.get("processing_notes", ""), request=request)
        return api_success(LabResultSerializer(result).data, request=request, status=201)


class LabResultDetailView(LabAPIView):
    allowed_workspaces_map = {"GET": ("laboratory",), "PATCH": ("laboratory",)}
    allowed_role_codes_map = {"GET": ("R-07", "R-08"), "PATCH": ("R-07",)}
    permission_map = {
        "GET": [("FR-LAB", "lab_result", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY],
        "PATCH": [("FR-LAB", "lab_result", PermissionAction.UPDATE), LAB_TECH_CAPABILITY],
    }

    @_lab_schema("lab_result_retrieve", LabResultSerializer)
    def get(self, request, result_id):
        result = get_object_or_404(self.scoped_results(), id=result_id)
        return api_success(LabResultSerializer(result).data, request=request)

    @_lab_schema(
        "lab_result_update",
        LabResultSerializer,
        request=LabResultUpdateSerializer,
    )
    def patch(self, request, result_id):
        result = get_object_or_404(self.scoped_results(), id=result_id)
        serializer = LabResultUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = update_draft_result(result, actor=request.user, changes=serializer.validated_data, request=request)
        return api_success(LabResultSerializer(updated).data, request=request)


class LabResultHistoryView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-07", "R-08")
    required_permissions = [("FR-LAB", "lab_result", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY]

    @_lab_schema(
        "lab_result_history_retrieve",
        LabResultHistorySerializer,
    )
    def get(self, request, result_id):
        result = get_object_or_404(self.scoped_results(), id=result_id)
        revisions = result.revisions.select_related("changed_by").all()
        approvals = result.approvals.select_related("approver").all()
        return api_success({
            "revisions": LabResultRevisionSerializer(revisions, many=True).data,
            "verification_decisions": LabResultApprovalSerializer(approvals, many=True).data,
        }, request=request)


class LabResultAmendView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-08",)
    required_permissions = [("FR-LAB", "lab_result", PermissionAction.UPDATE), LAB_APPROVER_CAPABILITY]

    @_lab_schema(
        "lab_result_amend",
        LabResultSerializer,
        request=LabResultAmendSerializer,
    )
    def post(self, request, result_id):
        result = get_object_or_404(self.scoped_results(), id=result_id)
        serializer = LabResultAmendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        reason = data.pop("correction_reason")
        updated = amend_released_result(result, actor=request.user, changes=data, correction_reason=reason, request=request)
        return api_success(LabResultSerializer(updated).data, request=request)


class LabResultApproveView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-08",)
    required_permissions = [("FR-LAB", "lab_result", PermissionAction.RELEASE)]

    @_lab_schema("lab_result_approve", LabResultSerializer)
    def post(self, request, result_id):
        result = get_object_or_404(self.scoped_results(), id=result_id)
        updated = approve_result(result, actor=request.user, request=request)
        return api_success(LabResultSerializer(updated).data, request=request)


class LabResultVerifyView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-08",)
    required_permissions = [("FR-LAB", "lab_result", PermissionAction.APPROVE), LAB_APPROVER_CAPABILITY]

    @_lab_schema(
        "lab_result_verify",
        LabResultSerializer,
        request=LabResultVerifySerializer,
    )
    def post(self, request, result_id):
        result = get_object_or_404(self.scoped_results(), id=result_id)
        serializer = LabResultVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = verify_result(
            result,
            actor=request.user,
            request=request,
            decision=serializer.validated_data["decision"],
            reason=serializer.validated_data.get("reason", ""),
        )
        return api_success(LabResultSerializer(updated).data, request=request)


class LabReportListView(LabAPIView):
    allowed_workspaces = ("laboratory", "doctor")
    allowed_role_codes = ("R-03", "R-07", "R-08")
    required_permissions = [("FR-LAB", "lab_report", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY]

    @_lab_schema(
        "lab_report_list",
        LabReportSerializer(many=True),
        parameters=[
            OpenApiParameter("status", str),
            OpenApiParameter("encounter_id", str),
            OpenApiParameter("patient_id", str),
            OpenApiParameter("search", str),
            OpenApiParameter("page", int),
            OpenApiParameter("page_size", int),
        ],
    )
    def get(self, request):
        qs = self.scoped_reports()
        if self.get_role_code() == "R-03":
            qs = qs.filter(released_at__isnull=False)
        if request.query_params.get("status") and self.get_role_code() != "R-03":
            qs = qs.filter(status=request.query_params["status"])
        encounter_id = _parse_optional_uuid(request, "encounter_id")
        if encounter_id:
            qs = qs.filter(order__encounter_id=encounter_id)
        patient_id = _parse_optional_uuid(request, "patient_id")
        if patient_id:
            qs = qs.filter(order__patient_id=patient_id)
        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(report_number__icontains=search) | Q(order__order_number__icontains=search) | Q(order__patient__uhid__icontains=search))
        paginator = NextCarePageNumberPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(LabReportSerializer(page, many=True, context={"released_only": self.get_role_code() == "R-03"}).data)


class LabReportDetailView(LabAPIView):
    allowed_workspaces = ("laboratory", "doctor")
    allowed_role_codes = ("R-03", "R-07", "R-08")
    required_permissions = [("FR-LAB", "lab_report", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY]

    @_lab_schema("lab_report_retrieve", LabReportSerializer)
    def get(self, request, report_id):
        report = get_object_or_404(self.scoped_reports(), id=report_id)
        if self.get_role_code() == "R-03" and report.released_at is None:
            raise NextCareApiError(code="REPORT_NOT_RELEASED", message="The report is not available to this clinical workspace.", status_code=404)
        return api_success(LabReportSerializer(report, context={"released_only": self.get_role_code() == "R-03"}).data, request=request)


class LabReportApproveView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-08",)
    required_permissions = [("FR-LAB", "lab_report", PermissionAction.APPROVE), LAB_APPROVER_CAPABILITY]

    @_lab_schema("lab_report_approve", LabReportSerializer)
    def post(self, request, report_id):
        report = get_object_or_404(self.scoped_reports(), id=report_id)
        updated = approve_report(report, actor=request.user, request=request)
        return api_success(LabReportSerializer(updated).data, request=request)


class LabReportReleaseView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-08",)
    required_permissions = [("FR-LAB", "lab_report", PermissionAction.RELEASE), LAB_APPROVER_CAPABILITY]

    @_lab_schema("lab_report_release", LabReportSerializer)
    def post(self, request, report_id):
        report = get_object_or_404(self.scoped_reports(), id=report_id)
        updated = release_report(report, actor=request.user, request=request)
        return api_success(LabReportSerializer(updated).data, request=request)


class LabReportCorrectView(LabAPIView):
    allowed_workspaces = ("laboratory",)
    allowed_role_codes = ("R-08",)
    required_permissions = [("FR-LAB", "lab_report", PermissionAction.UPDATE), LAB_APPROVER_CAPABILITY]

    @_lab_schema(
        "lab_report_correct",
        LabReportCorrectionResultSerializer,
        request=LabReportCorrectionSerializer,
        success_status=201,
    )
    def post(self, request, report_id):
        report = get_object_or_404(self.scoped_reports(), id=report_id)
        serializer = LabReportCorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        version = correct_report(report, actor=request.user, reason=serializer.validated_data["correction_reason"], request=request)
        return api_success({"report_id": str(report.id), "version": version.version, "status": version.status}, request=request, status=201)


class LabReportPdfView(LabAPIView):
    allowed_workspaces = ("laboratory", "doctor")
    allowed_role_codes = ("R-03", "R-07", "R-08")
    required_permissions = [("FR-LAB", "lab_report", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY]

    @extend_schema(
        operation_id="lab_report_pdf_download",
        parameters=[OpenApiParameter("version", int)],
        responses={200: OpenApiTypes.BINARY, 401: dict, 403: dict, 404: dict},
        tags=["Laboratory"],
    )
    def get(self, request, report_id):
        report = get_object_or_404(self.scoped_reports(), id=report_id)
        if self.get_role_code() == "R-03":
            version = report.versions.filter(status=LabReportStatus.RELEASED).order_by("-version").first()
            if version is None:
                raise NextCareApiError(code="REPORT_NOT_RELEASED", message="Only released reports are available to this workspace.", status_code=404)
        else:
            raw_version = request.query_params.get("version")
            if raw_version is None or raw_version == "":
                version_number = report.current_version
            else:
                try:
                    version_number = int(raw_version)
                except (TypeError, ValueError) as exc:
                    raise NextCareApiError(code="INVALID_VERSION", message="Report version must be a positive integer.", status_code=400) from exc
                if version_number < 1:
                    raise NextCareApiError(code="INVALID_VERSION", message="Report version must be a positive integer.", status_code=400)
            version = get_object_or_404(LabReportVersion, report=report, version=version_number)
        response = HttpResponse(render_lab_report_pdf(report, version), content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="{report.report_number}-v{version.version}.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response


class LabCriticalResultListView(LabAPIView):
    allowed_workspaces = ("laboratory", "doctor")
    allowed_role_codes = ("R-03", "R-07", "R-08")
    required_permissions = [("FR-LAB", "lab_critical", PermissionAction.VIEW), LAB_TECH_CAPABILITY, LAB_APPROVER_CAPABILITY]

    @_lab_schema(
        "lab_critical_result_list",
        LabResultSerializer(many=True),
        parameters=[
            OpenApiParameter("encounter_id", str),
            OpenApiParameter("patient_id", str),
            OpenApiParameter("page", int),
            OpenApiParameter("page_size", int),
        ],
    )
    def get(self, request):
        qs = self.scoped_results().filter(is_critical=True).select_related("order_item__order__ordered_by")
        encounter_id = _parse_optional_uuid(request, "encounter_id")
        if encounter_id:
            qs = qs.filter(order_item__order__encounter_id=encounter_id)
        patient_id = _parse_optional_uuid(request, "patient_id")
        if patient_id:
            qs = qs.filter(order_item__order__patient_id=patient_id)
        return _paginate(request, qs, LabResultSerializer)


class LabCriticalAcknowledgeView(LabAPIView):
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)
    required_permissions = [("FR-LAB", "lab_critical", PermissionAction.UPDATE)]

    @_lab_schema(
        "lab_critical_result_acknowledge",
        LabCriticalAcknowledgementResultSerializer,
        request=LabCriticalAcknowledgementSerializer,
        success_status=201,
    )
    def post(self, request, result_id):
        result = get_object_or_404(self.scoped_results().filter(is_critical=True), id=result_id)
        serializer = LabCriticalAcknowledgementSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        acknowledgement = acknowledge_critical_result(result, actor=request.user, note=serializer.validated_data.get("note", ""), request=request)
        return api_success({"id": str(acknowledgement.id), "result_id": str(result.id), "acknowledged_at": acknowledgement.acknowledged_at}, request=request, status=201)


class LabWorkloadView(LabAPIView):
    allowed_workspaces = ("laboratory", "administration")
    allowed_role_codes = ("R-01", "R-08")
    required_permissions = [("FR-LAB", "lab_report", PermissionAction.EXPORT), LAB_APPROVER_CAPABILITY]

    @_lab_schema(
        "lab_workload_list",
        LabWorkloadRowSerializer(many=True),
    )
    def get(self, request):
        qs = LabOrderItem.objects.filter(order__hospital_id=self.get_hospital_id())
        if self.get_department_id():
            qs = qs.filter(order__lab_department_id=self.get_department_id())
        rows = qs.values(
            "assigned_technician_id",
            "assigned_technician__first_name",
            "assigned_technician__last_name",
        ).annotate(
            total_items=Count("id"),
            pending_items=Count("id", filter=Q(status__in=["ordered", "collected", "processing", "result_entered"])),
            completed_items=Count("id", filter=Q(status__in=["verified", "approved", "released"])),
        ).order_by("assigned_technician__last_name", "assigned_technician__first_name")
        return api_success(list(rows), request=request)


class LabTurnaroundView(LabAPIView):
    allowed_workspaces = ("laboratory", "administration")
    allowed_role_codes = ("R-01", "R-08")
    required_permissions = [("FR-LAB", "lab_report", PermissionAction.EXPORT), LAB_APPROVER_CAPABILITY]

    @_lab_schema(
        "lab_turnaround_list",
        LabTurnaroundRowSerializer(many=True),
        parameters=[
            OpenApiParameter("date_from", str),
            OpenApiParameter("date_to", str),
        ],
    )
    def get(self, request):
        try:
            date_from = date.fromisoformat(request.query_params["date_from"]) if request.query_params.get("date_from") else None
            date_to = date.fromisoformat(request.query_params["date_to"]) if request.query_params.get("date_to") else None
        except ValueError as exc:
            raise NextCareApiError(code="INVALID_DATE", message="Dates must use YYYY-MM-DD.", status_code=400) from exc
        return api_success(list_turnaround_summary(hospital_id=self.get_hospital_id(), department_id=self.get_department_id(), date_from=date_from, date_to=date_to), request=request)
