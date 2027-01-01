from django.db.models import F, Q
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.views import APIView

from apps.administration.services import allocate_sequence_number
from apps.audit.models import AuditOutcome
from apps.billing.access import request_hospital_id
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.pdf import PdfBinaryRenderer
from apps.common.queries import paginate_queryset, parse_bool_param
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission
from apps.iam.services import has_scoped_permission

from .models import (
    EmployeeCompensation,
    EmployeeDeductionAdvance,
    EmployeePayrollProfile,
    PayrollAccountingBatch,
    PayrollEmployeeRecord,
    PayrollPayment,
    PayrollPeriod,
    PayrollRun,
    SalaryComponent,
    SalaryStructure,
    SalaryStructureComponent,
    StatutoryConfiguration,
)
from .pdf import render_payslip_pdf
from .serializers import (
    AssignCompensationSerializer,
    EmployeeCompensationSerializer,
    EmployeeDeductionAdvanceSerializer,
    EmployeePayrollProfileSerializer,
    PayrollAccountingBatchSerializer,
    PayrollEmployeeRecordSerializer,
    PayrollPaymentSerializer,
    PayrollPeriodSerializer,
    PayrollRunCreateSerializer,
    PayrollRunRejectSerializer,
    PayrollRunSerializer,
    RecordPayrollPaymentSerializer,
    SalaryComponentSerializer,
    SalaryStructureComponentSerializer,
    SalaryStructureComponentUpsertSerializer,
    SalaryStructureSerializer,
    StatutoryConfigurationSerializer,
)
from .services import (
    approve_payroll_run,
    assign_employee_compensation,
    build_payroll_dashboard_summary,
    calculate_payroll_run,
    export_payroll_register_csv,
    full_clean_drf,
    record_payroll_payment,
    reject_payroll_run,
    submit_payroll_run,
)


def _get_or_404(model_or_qs, pk, label: str = "Record"):
    qs = model_or_qs if hasattr(model_or_qs, "filter") else model_or_qs.objects
    obj = qs.filter(pk=pk).first()
    if obj is None:
        raise NotFound(f"{label} not found.")
    return obj


def _has_prl_perm(request, resource: str, action: str) -> bool:
    grant = getattr(request, "active_grant", None)
    return has_scoped_permission(
        user=request.user,
        grant=grant,
        module_code="FR-PRL",
        resource_code=resource,
        action=action,
        department_id=getattr(grant, "department_id", None),
    )


class PayrollOverviewView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "PayrollDashboard"
    permission_map = {
        "GET": [("FR-PRL", "payroll_run", PermissionAction.VIEW)],
    }

    @extend_schema(responses={200: OpenApiTypes.OBJECT}, tags=["Payroll (FR-PRL)"])
    def get(self, request):
        return api_success(build_payroll_dashboard_summary(request_hospital_id(request)), request=request)


class SalaryComponentListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "SalaryComponent"
    permission_map = {
        "GET": [("FR-PRL", "master_data", PermissionAction.VIEW)],
        "POST": [("FR-PRL", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(
        parameters=[
            OpenApiParameter("is_active", OpenApiTypes.BOOL),
            OpenApiParameter("component_type", OpenApiTypes.STR),
        ],
        responses={200: SalaryComponentSerializer(many=True)},
        tags=["Payroll (FR-PRL)"],
    )
    def get(self, request):
        qs = SalaryComponent.objects.all()
        active = parse_bool_param(request, "is_active")
        if active is not None:
            qs = qs.filter(is_active=active)
        comp_type = request.query_params.get("component_type")
        if comp_type:
            qs = qs.filter(component_type=comp_type)
        return paginate_queryset(qs, request=request, serializer_class=SalaryComponentSerializer)

    @extend_schema(
        request=SalaryComponentSerializer,
        responses={201: SalaryComponentSerializer},
        tags=["Payroll (FR-PRL)"],
    )
    def post(self, request):
        ser = SalaryComponentSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        instance = SalaryComponent(
            **ser.validated_data,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        full_clean_drf(instance)
        instance.save()
        record_audit_event(
            request=request,
            actor_user=request.user,
            action="PAYROLL_COMPONENT_CREATED",
            module_code="FR-PRL",
            resource_type="SalaryComponent",
            resource_id=str(instance.id),
            outcome=AuditOutcome.SUCCESS,
            reason=f"Created salary component {instance.code}",
        )
        return api_success(
            SalaryComponentSerializer(instance).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class SalaryStructureListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "SalaryStructure"
    permission_map = {
        "GET": [("FR-PRL", "master_data", PermissionAction.VIEW)],
        "POST": [("FR-PRL", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(
        responses={200: SalaryStructureSerializer(many=True)},
        tags=["Payroll (FR-PRL)"],
    )
    def get(self, request):
        qs = SalaryStructure.objects.select_related(
            "designation", "employment_type"
        ).prefetch_related("components__component")
        active = parse_bool_param(request, "is_active")
        if active is not None:
            qs = qs.filter(is_active=active)
        return paginate_queryset(qs, request=request, serializer_class=SalaryStructureSerializer)

    @extend_schema(
        request=SalaryStructureSerializer,
        responses={201: SalaryStructureSerializer},
        tags=["Payroll (FR-PRL)"],
    )
    def post(self, request):
        ser = SalaryStructureSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        instance = SalaryStructure(
            **ser.validated_data,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        full_clean_drf(instance)
        instance.save()
        return api_success(
            SalaryStructureSerializer(instance).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class SalaryStructureComponentUpsertView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "SalaryStructureComponent"
    permission_map = {
        "POST": [("FR-PRL", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(
        request=SalaryStructureComponentUpsertSerializer,
        responses={201: SalaryStructureComponentSerializer},
        tags=["Payroll (FR-PRL)"],
    )
    def post(self, request, structure_id):
        structure = _get_or_404(SalaryStructure, structure_id, "SalaryStructure")
        ser = SalaryStructureComponentUpsertSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        component = _get_or_404(
            SalaryComponent, ser.validated_data["component_id"], "SalaryComponent"
        )
        link, _ = SalaryStructureComponent.objects.update_or_create(
            structure=structure,
            component=component,
            defaults={
                "calculation_method": ser.validated_data["calculation_method"],
                "value": ser.validated_data["value"],
                "display_order": ser.validated_data["display_order"],
                "updated_by_id": request.user.id,
            },
        )
        return api_success(
            SalaryStructureComponentSerializer(link).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class StatutoryConfigurationListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "StatutoryConfiguration"
    permission_map = {
        "GET": [("FR-PRL", "master_data", PermissionAction.VIEW)],
        "POST": [("FR-PRL", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(
        responses={200: StatutoryConfigurationSerializer(many=True)},
        tags=["Payroll (FR-PRL)"],
    )
    def get(self, request):
        qs = StatutoryConfiguration.objects.all()
        active = parse_bool_param(request, "is_active")
        if active is not None:
            qs = qs.filter(is_active=active)
        return paginate_queryset(
            qs, request=request, serializer_class=StatutoryConfigurationSerializer
        )

    @extend_schema(
        request=StatutoryConfigurationSerializer,
        responses={201: StatutoryConfigurationSerializer},
        tags=["Payroll (FR-PRL)"],
    )
    def post(self, request):
        ser = StatutoryConfigurationSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        instance = StatutoryConfiguration(
            **ser.validated_data,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        full_clean_drf(instance)
        instance.save()
        record_audit_event(
            request=request,
            actor_user=request.user,
            action="PAYROLL_STATUTORY_CONFIG_CREATED",
            module_code="FR-PRL",
            resource_type="StatutoryConfiguration",
            resource_id=str(instance.id),
            outcome=AuditOutcome.SUCCESS,
            reason=f"Configured statutory rule {instance.code}",
        )
        return api_success(
            StatutoryConfigurationSerializer(instance).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class EmployeePayrollProfileListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "EmployeePayrollProfile"
    permission_map = {
        "GET": [("FR-PRL", "profile", PermissionAction.VIEW)],
        "POST": [("FR-PRL", "profile", PermissionAction.CREATE)],
    }

    @extend_schema(
        parameters=[OpenApiParameter("search", OpenApiTypes.STR)],
        responses={200: EmployeePayrollProfileSerializer(many=True)},
        tags=["Payroll (FR-PRL)"],
    )
    def get(self, request):
        hospital_id = request_hospital_id(request)
        qs = EmployeePayrollProfile.objects.select_related(
            "employee", "employee__department"
        ).filter(employee__department__hospital_id=hospital_id)
        q = request.query_params.get("search")
        if q:
            qs = qs.filter(
                Q(payroll_code__icontains=q)
                | Q(employee__employee_code__icontains=q)
                | Q(employee__first_name__icontains=q)
                | Q(employee__last_name__icontains=q)
            )
        return paginate_queryset(
            qs, request=request, serializer_class=EmployeePayrollProfileSerializer
        )

    @extend_schema(
        request=EmployeePayrollProfileSerializer,
        responses={201: EmployeePayrollProfileSerializer},
        tags=["Payroll (FR-PRL)"],
    )
    def post(self, request):
        ser = EmployeePayrollProfileSerializer(data=request.data)
        field = ser.fields["employee"]
        field.queryset = field.queryset.filter(department__hospital_id=request_hospital_id(request))
        ser.is_valid(raise_exception=True)
        instance = EmployeePayrollProfile(
            **ser.validated_data,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        full_clean_drf(instance)
        instance.save()
        record_audit_event(
            request=request,
            actor_user=request.user,
            action="PAYROLL_PROFILE_CREATED",
            module_code="FR-PRL",
            resource_type="EmployeePayrollProfile",
            resource_id=str(instance.id),
            outcome=AuditOutcome.SUCCESS,
            reason=f"Created payroll profile {instance.payroll_code}",
        )
        return api_success(
            EmployeePayrollProfileSerializer(instance).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class EmployeePayrollProfileDetailPatchView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "EmployeePayrollProfile"
    permission_map = {
        "GET": [("FR-PRL", "profile", PermissionAction.VIEW)],
        "PATCH": [("FR-PRL", "profile", PermissionAction.UPDATE)],
    }

    def get(self, request, profile_id):
        hospital_id = request_hospital_id(request)
        obj = (
            EmployeePayrollProfile.objects.select_related("employee", "employee__department")
            .filter(id=profile_id, employee__department__hospital_id=hospital_id)
            .first()
        )
        if obj is None:
            raise NotFound("EmployeePayrollProfile not found.")
        return api_success(EmployeePayrollProfileSerializer(obj).data, request=request)

    def patch(self, request, profile_id):
        hospital_id = request_hospital_id(request)
        obj = (
            EmployeePayrollProfile.objects.select_related("employee", "employee__department")
            .filter(id=profile_id, employee__department__hospital_id=hospital_id)
            .first()
        )
        if obj is None:
            raise NotFound("EmployeePayrollProfile not found.")
        ser = EmployeePayrollProfileSerializer(obj, data=request.data, partial=True)
        # A profile's historical payments cannot move to a different employee.
        field = ser.fields["employee"]
        field.queryset = field.queryset.filter(pk=obj.employee_id, department__hospital_id=hospital_id)
        ser.is_valid(raise_exception=True)
        for k, v in ser.validated_data.items():
            setattr(obj, k, v)
        obj.updated_by_id = request.user.id
        full_clean_drf(obj)
        obj.save()
        record_audit_event(
            request=request,
            actor_user=request.user,
            action="PAYROLL_PROFILE_UPDATED",
            module_code="FR-PRL",
            resource_type="EmployeePayrollProfile",
            resource_id=str(obj.id),
            outcome=AuditOutcome.SUCCESS,
            reason=f"Updated payroll profile {obj.payroll_code}",
        )
        return api_success(EmployeePayrollProfileSerializer(obj).data, request=request)


class EmployeeCompensationListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "EmployeeCompensation"
    permission_map = {
        "GET": [("FR-PRL", "compensation", PermissionAction.VIEW)],
        "POST": [("FR-PRL", "compensation", PermissionAction.UPDATE)],
    }

    @extend_schema(
        parameters=[OpenApiParameter("employee_id", OpenApiTypes.UUID)],
        responses={200: EmployeeCompensationSerializer(many=True)},
        tags=["Payroll (FR-PRL)"],
    )
    def get(self, request):
        qs = EmployeeCompensation.objects.select_related("employee", "salary_structure").filter(
            employee__department__hospital_id=request_hospital_id(request)
        )
        emp_id = request.query_params.get("employee_id")
        if emp_id:
            qs = qs.filter(employee_id=emp_id)
        return paginate_queryset(
            qs, request=request, serializer_class=EmployeeCompensationSerializer
        )

    @extend_schema(
        request=AssignCompensationSerializer,
        responses={201: EmployeeCompensationSerializer},
        tags=["Payroll (FR-PRL)"],
    )
    def post(self, request):
        ser = AssignCompensationSerializer(data=request.data)
        field = ser.fields["employee_id"]
        field.queryset = field.queryset.filter(department__hospital_id=request_hospital_id(request))
        ser.is_valid(raise_exception=True)
        comp = assign_employee_compensation(
            **ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(
            EmployeeCompensationSerializer(comp).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class EmployeeDeductionAdvanceListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "EmployeeDeductionAdvance"
    permission_map = {
        "GET": [("FR-PRL", "compensation", PermissionAction.VIEW)],
        "POST": [("FR-PRL", "compensation", PermissionAction.UPDATE)],
    }

    @extend_schema(
        responses={200: EmployeeDeductionAdvanceSerializer(many=True)},
        tags=["Payroll (FR-PRL)"],
    )
    def get(self, request):
        qs = EmployeeDeductionAdvance.objects.select_related("employee").filter(
            employee__department__hospital_id=request_hospital_id(request)
        )
        return paginate_queryset(
            qs, request=request, serializer_class=EmployeeDeductionAdvanceSerializer
        )

    @extend_schema(
        request=EmployeeDeductionAdvanceSerializer,
        responses={201: EmployeeDeductionAdvanceSerializer},
        tags=["Payroll (FR-PRL)"],
    )
    def post(self, request):
        ser = EmployeeDeductionAdvanceSerializer(data=request.data)
        field = ser.fields["employee"]
        field.queryset = field.queryset.filter(department__hospital_id=request_hospital_id(request))
        ser.is_valid(raise_exception=True)
        instance = EmployeeDeductionAdvance(
            **ser.validated_data,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        full_clean_drf(instance)
        instance.save()
        return api_success(
            EmployeeDeductionAdvanceSerializer(instance).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class PayrollPeriodListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "PayrollPeriod"
    permission_map = {
        "GET": [("FR-PRL", "payroll_run", PermissionAction.VIEW)],
        "POST": [("FR-PRL", "payroll_run", PermissionAction.CREATE)],
    }

    @extend_schema(
        responses={200: PayrollPeriodSerializer(many=True)},
        tags=["Payroll (FR-PRL)"],
    )
    def get(self, request):
        qs = PayrollPeriod.objects.filter(hospital_id=request_hospital_id(request))
        return paginate_queryset(qs, request=request, serializer_class=PayrollPeriodSerializer)

    @extend_schema(
        request=PayrollPeriodSerializer,
        responses={201: PayrollPeriodSerializer},
        tags=["Payroll (FR-PRL)"],
    )
    def post(self, request):
        ser = PayrollPeriodSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        instance = PayrollPeriod(
            hospital_id=request_hospital_id(request),
            **ser.validated_data,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        full_clean_drf(instance)
        instance.save()
        return api_success(
            PayrollPeriodSerializer(instance).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class PayrollRunListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "PayrollRun"
    permission_map = {
        "GET": [("FR-PRL", "payroll_run", PermissionAction.VIEW)],
        "POST": [("FR-PRL", "payroll_run", PermissionAction.CREATE)],
    }

    @extend_schema(
        responses={200: PayrollRunSerializer(many=True)},
        tags=["Payroll (FR-PRL)"],
    )
    def get(self, request):
        hospital_id = request_hospital_id(request)
        qs = (
            PayrollRun.objects.select_related("period")
            .filter(period__hospital_id=hospital_id)
        )
        return paginate_queryset(qs, request=request, serializer_class=PayrollRunSerializer)

    @extend_schema(
        request=PayrollRunCreateSerializer,
        responses={201: PayrollRunSerializer},
        tags=["Payroll (FR-PRL)"],
    )
    def post(self, request):
        ser = PayrollRunCreateSerializer(data=request.data)
        field = ser.fields["period_id"]
        field.queryset = field.queryset.filter(hospital_id=request_hospital_id(request))
        ser.is_valid(raise_exception=True)
        period = ser.validated_data["period"]
        is_adjustment = ser.validated_data["is_adjustment_run"]
        if not is_adjustment and PayrollRun.objects.filter(
            period=period, is_adjustment_run=False
        ).exclude(status="rejected").exists():
            raise NextCareApiError(
                code="duplicate_payroll_run",
                message="A non-rejected regular payroll run already exists for this period.",
                status_code=409,
            )
        run_number, _, _ = allocate_sequence_number("PRL_RUN", default_prefix="PRL", default_padding=6)
        run = PayrollRun.objects.create(
            run_number=run_number,
            period=period,
            is_adjustment_run=is_adjustment,
            notes=ser.validated_data.get("notes", ""),
            prepared_by_id=request.user.id,
            created_by_id=request.user.id,
            updated_by_id=request.user.id,
        )
        return api_success(
            PayrollRunSerializer(run).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class PayrollRunActionView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "PayrollRun"
    permission_map = {
        "POST": [("FR-PRL", "payroll_run", PermissionAction.UPDATE)],
    }

    @extend_schema(
        operation_id="prl_run_action",
        request=PayrollRunRejectSerializer,
        responses={200: PayrollRunSerializer},
        tags=["Payroll (FR-PRL)"],
    )
    def post(self, request, run_id, action_name):
        run = _get_or_404(
            PayrollRun.objects.select_related("period").filter(period__hospital_id=request_hospital_id(request)),
            run_id, "PayrollRun",
        )
        if run.employee_records.exclude(employee__department__hospital_id=run.period.hospital_id).exists():
            raise PermissionDenied("Resolve payroll record ownership before changing this run.")
        if action_name == "calculate":
            updated = calculate_payroll_run(
                payroll_run=run, actor_user=request.user, request=request
            )
        elif action_name == "submit":
            updated = submit_payroll_run(
                payroll_run=run, actor_user=request.user, request=request
            )
        elif action_name == "approve":
            if not _has_prl_perm(request, "payroll_run", PermissionAction.APPROVE):
                raise PermissionDenied("Payroll approval permission required.")
            updated = approve_payroll_run(
                payroll_run=run, actor_user=request.user, request=request
            )
        elif action_name == "reject":
            if not _has_prl_perm(request, "payroll_run", PermissionAction.REJECT):
                raise PermissionDenied("Payroll rejection permission required.")
            ser = PayrollRunRejectSerializer(data=request.data)
            ser.is_valid(raise_exception=True)
            updated = reject_payroll_run(
                payroll_run=run,
                reason=ser.validated_data["reason"],
                actor_user=request.user,
                request=request,
            )
        else:
            raise NotFound("Unknown payroll run action.")
        return api_success(PayrollRunSerializer(updated).data, request=request)


class PayrollRunRegisterExportView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "PayrollRun"
    permission_map = {
        "GET": [("FR-PRL", "report", PermissionAction.VIEW)],
    }

    @extend_schema(responses={200: OpenApiTypes.STR}, tags=["Payroll (FR-PRL)"])
    def get(self, request, run_id):
        hospital_id = request_hospital_id(request)
        run = _get_or_404(PayrollRun.objects.filter(period__hospital_id=hospital_id), run_id, "PayrollRun")
        if run.employee_records.exclude(employee__department__hospital_id=hospital_id).exists():
            raise NotFound("PayrollRun not found.")
        csv_content = export_payroll_register_csv(run)
        resp = HttpResponse(csv_content, content_type="text/csv")
        resp["Cache-Control"] = "private, no-store"
        resp["Content-Disposition"] = f'attachment; filename="{run.run_number}-register.csv"'
        return resp


def _hospital_records(queryset, request):
    hospital_id = request_hospital_id(request)
    return queryset.filter(
        employee__department__hospital_id=hospital_id,
        period__hospital_id=hospital_id,
        payroll_run__period_id=F("period_id"),
    )


class PayrollEmployeeRecordListView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance", "staff_self_service"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "PayrollEmployeeRecord"
    permission_map = {
        "GET": [("FR-PRL", "payslip", PermissionAction.VIEW)],
    }

    @extend_schema(
        parameters=[
            OpenApiParameter("payroll_run_id", OpenApiTypes.UUID),
            OpenApiParameter("employee_id", OpenApiTypes.UUID),
        ],
        responses={200: PayrollEmployeeRecordSerializer(many=True)},
        tags=["Payroll (FR-PRL)"],
    )
    def get(self, request):
        qs = _hospital_records(PayrollEmployeeRecord.objects.all(), request).select_related(
            "payroll_run",
            "period",
            "employee",
            "employee__department",
            "employee__designation",
        )
        if not _has_prl_perm(request, "payroll_run", PermissionAction.VIEW):
            qs = qs.filter(employee__user_id=request.user.id)
        run_id = request.query_params.get("payroll_run_id")
        if run_id:
            qs = qs.filter(payroll_run_id=run_id)
        emp_id = request.query_params.get("employee_id")
        if emp_id:
            qs = qs.filter(employee_id=emp_id)
        return paginate_queryset(
            qs, request=request, serializer_class=PayrollEmployeeRecordSerializer
        )


class PayrollPayslipPdfView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance", "staff_self_service"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "PayrollEmployeeRecord"
    renderer_classes = [PdfBinaryRenderer]
    permission_map = {
        "GET": [("FR-PRL", "payslip", PermissionAction.VIEW)],
    }

    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY}, tags=["Payroll (FR-PRL)"])
    def get(self, request, record_id):
        record = _get_or_404(
            _hospital_records(PayrollEmployeeRecord.objects.all(), request).select_related(
                "payroll_run",
                "period",
                "employee",
                "employee__department",
                "employee__designation",
            ),
            record_id,
            "PayrollEmployeeRecord",
        )
        can_view_all = _has_prl_perm(request, "payroll_run", PermissionAction.VIEW)
        if not can_view_all and record.employee.user_id != request.user.id:
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="PAYSLIP_ACCESS_DENIED",
                module_code="FR-PRL",
                resource_type="PayrollEmployeeRecord",
                resource_id=str(record.id),
                outcome=AuditOutcome.DENIED,
                reason="Attempted to download another employee's payslip.",
            )
            raise PermissionDenied("You may only download your own payslip.")
        pdf_bytes = render_payslip_pdf(record)
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Cache-Control"] = "private, no-store"
        resp["Content-Disposition"] = f'inline; filename="{record.payslip_number}.pdf"'
        return resp


class PayrollPaymentListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "PayrollPayment"
    permission_map = {
        "GET": [("FR-PRL", "payment", PermissionAction.VIEW)],
        "POST": [("FR-PRL", "payment", PermissionAction.CREATE)],
    }

    @extend_schema(
        responses={200: PayrollPaymentSerializer(many=True)},
        tags=["Payroll (FR-PRL)"],
    )
    def get(self, request):
        qs = PayrollPayment.objects.select_related(
            "payroll_record", "payroll_record__employee", "payroll_run"
        ).filter(
            payroll_record__employee__department__hospital_id=request_hospital_id(request),
            payroll_record__period__hospital_id=request_hospital_id(request),
            payroll_run_id=F("payroll_record__payroll_run_id"),
            payroll_run__period_id=F("payroll_record__period_id"),
        )
        return paginate_queryset(qs, request=request, serializer_class=PayrollPaymentSerializer)

    @extend_schema(
        request=RecordPayrollPaymentSerializer,
        responses={201: PayrollPaymentSerializer},
        tags=["Payroll (FR-PRL)"],
    )
    def post(self, request):
        ser = RecordPayrollPaymentSerializer(data=request.data)
        field = ser.fields["payroll_record_id"]
        field.queryset = _hospital_records(field.queryset, request)
        ser.is_valid(raise_exception=True)
        payment = record_payroll_payment(
            **ser.validated_data,
            actor_user=request.user,
            request=request,
        )
        return api_success(
            PayrollPaymentSerializer(payment).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class PayrollAccountingBatchListView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ["hrms", "finance"]
    audit_module_code = "FR-PRL"
    audit_resource_type = "PayrollAccountingBatch"
    permission_map = {
        "GET": [("FR-PRL", "report", PermissionAction.VIEW)],
    }

    @extend_schema(
        responses={200: PayrollAccountingBatchSerializer(many=True)},
        tags=["Payroll (FR-PRL)"],
    )
    def get(self, request):
        qs = PayrollAccountingBatch.objects.select_related("payroll_run").filter(
            hospital_id=request_hospital_id(request)
        )
        return paginate_queryset(
            qs, request=request, serializer_class=PayrollAccountingBatchSerializer
        )
