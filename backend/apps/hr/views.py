from django.db.models import Count, Q
from django.http import FileResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.views import APIView

from apps.administration.models import Department, HospitalProfile
from apps.audit.models import AuditOutcome
from apps.billing.access import hospital_id_for_grant
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.queries import paginate_queryset, parse_bool_param
from apps.common.responses import api_success
from apps.iam.models import PermissionAction, RolePermission, ScopeType
from apps.iam.permissions import PortalPermission
from apps.iam.services import has_scoped_permission

from .models import (
    Designation,
    Employee,
    EmployeeDocument,
    EmployeeEmergencyContact,
    EmployeeLeaveRecord,
    EmployeeLifecycleEvent,
    EmployeePerformanceReview,
    EmployeeQualification,
    EmployeeTrainingRecord,
    EmploymentStatus,
    EmploymentType,
    OnboardingRecord,
    OnboardingStatus,
    ProfessionalCredential,
    RecruitmentRecord,
    RecruitmentStatus,
)
from .serializers import (
    DesignationSerializer,
    EmployeeCreateSerializer,
    EmployeeDetailSerializer,
    EmployeeDocumentSerializer,
    EmployeeDocumentUploadSerializer,
    EmployeeEmergencyContactSerializer,
    EmployeeLeaveRecordSerializer,
    EmployeeLifecycleEventSerializer,
    EmployeeLifecycleTransitionSerializer,
    EmployeePatchSerializer,
    EmployeePerformanceReviewSerializer,
    EmployeeQualificationSerializer,
    EmployeeSummarySerializer,
    EmployeeTrainingRecordSerializer,
    EmploymentTypeSerializer,
    HireCandidateSerializer,
    OnboardingRecordSerializer,
    ProfessionalCredentialSerializer,
    RecruitmentRecordSerializer,
    VerifyCredentialSerializer,
)
from .services import (
    create_credential,
    create_designation,
    create_emergency_contact,
    create_employment_type,
    create_leave_record,
    create_performance_review,
    create_qualification,
    create_recruitment_record,
    create_training_record,
    get_expiring_credentials_queryset,
    hire_candidate_and_create_onboarding,
    register_employee,
    transition_employee_lifecycle,
    update_designation,
    update_employee,
    update_leave_record,
    update_onboarding_record,
    update_recruitment_record,
    validate_and_upload_employee_document,
    verify_credential,
)

HR_WORKSPACES = ("hrms", "administration")


HR_SCOPE_RELATIONS = {
    "Department": "hospital",
    "Employee": "department",
    "Designation": "department",
    "RecruitmentRecord": "department",
    "OnboardingRecord": "employee__department",
    "EmployeeDocument": "employee__department",
    "EmployeeEmergencyContact": "employee__department",
    "EmployeeLeaveRecord": "employee__department",
    "EmployeeLifecycleEvent": "employee__department",
    "EmployeePerformanceReview": "employee__department",
    "EmployeeQualification": "employee__department",
    "EmployeeTrainingRecord": "employee__department",
    "ProfessionalCredential": "employee__department",
}


def _scope_queryset(request, queryset):
    grant = getattr(request, "active_grant", None)
    if grant is None:
        raise PermissionDenied("An active hospital-scoped grant is required.")
    department = getattr(getattr(grant, "user_role", None), "department", None)
    if department is not None:
        hospital_id, department_id = department.hospital_id, department.id
    else:
        try:
            hospital_id = hospital_id_for_grant(grant)
        except Exception as exc:
            raise PermissionDenied("The active hospital scope could not be resolved.") from exc
        department_id = None
    if not HospitalProfile.objects.filter(id=hospital_id, is_active=True).exists():
        raise PermissionDenied("The active grant does not resolve to an active hospital.")
    view = (getattr(request, "parser_context", None) or {}).get("view")
    permission_specs = getattr(view, "permission_map", {}).get(request.method, [])
    hospital_scoped = any(
        RolePermission.objects.filter(
            role_id=grant.user_role.role_id,
            permission__module_code=module,
            permission__resource_code=resource,
            permission__action=action,
            scope_type=ScopeType.HOSPITAL,
        ).exists()
        for module, resource, action in permission_specs
    )
    relation = HR_SCOPE_RELATIONS.get(queryset.model.__name__)
    if relation is None:
        return queryset
    filters = {"hospital_id": hospital_id} if relation == "hospital" else {f"{relation}__hospital_id": hospital_id}
    if department_id is not None and not hospital_scoped:
        filters["id" if relation == "hospital" else f"{relation}__id" if "__" in relation else f"{relation}_id"] = department_id
    scoped = queryset.filter(**filters)
    if hospital_scoped and queryset.model.__name__ == "Designation":
        scoped = queryset.filter(Q(department__isnull=True) | Q(department__hospital_id=hospital_id))
    return scoped


def _assert_scoped_reference(request, instance, *, resource_name: str):
    if instance is None:
        return
    if not _scope_queryset(request, instance.__class__.objects.filter(id=instance.id)).exists():
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message=f"{resource_name} was not found.",
            status_code=404,
        )


def _get_or_404(request, model_or_qs, pk, *, resource_name: str):
    qs = model_or_qs if hasattr(model_or_qs, "filter") else model_or_qs.objects
    qs = _scope_queryset(request, qs)
    instance = qs.filter(id=pk).first()
    if instance is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message=f"{resource_name} was not found.",
            status_code=404,
        )
    return instance


def _can_view_confidential(request) -> bool:
    grant = getattr(request, "active_grant", None)
    if grant is None:
        return False
    return has_scoped_permission(
        request.user,
        grant,
        module_code="FR-HR",
        resource_code="employee_confidential",
        action=PermissionAction.VIEW,
    )


class HrOverviewView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "HrOverview"
    permission_map = {
        "GET": [("FR-HR", "employee", PermissionAction.VIEW)],
    }

    @extend_schema(
        tags=["FR-HR"],
        summary="Get HR overview metrics and alerts",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        employees = _scope_queryset(request, Employee.objects.all())
        total_employees = employees.count()
        active_employees = employees.filter(
            is_active=True,
            employment_status__in=[EmploymentStatus.ACTIVE, EmploymentStatus.PROBATION],
        ).count()
        on_probation = employees.filter(
            employment_status=EmploymentStatus.PROBATION, is_active=True
        ).count()
        on_leave = employees.filter(
            employment_status=EmploymentStatus.ON_LEAVE, is_active=True
        ).count()
        expiring_credentials_count = _scope_queryset(
            request, get_expiring_credentials_queryset(within_days=30, include_expired=True)
        ).count()
        pending_onboarding = _scope_queryset(request, OnboardingRecord.objects.filter(
            status__in=[OnboardingStatus.PENDING, OnboardingStatus.IN_PROGRESS]
        )).count()
        open_recruitments = _scope_queryset(request, RecruitmentRecord.objects.exclude(
            status__in=[
                RecruitmentStatus.HIRED,
                RecruitmentStatus.REJECTED,
                RecruitmentStatus.WITHDRAWN,
            ]
        )).count()
        by_department = list(
            employees.filter(is_active=True)
            .values("department__code", "department__name")
            .annotate(count=Count("id"))
            .order_by("department__name")
        )
        return api_success(
            {
                "total_employees": total_employees,
                "active_employees": active_employees,
                "on_probation": on_probation,
                "on_leave": on_leave,
                "expiring_credentials_30d": expiring_credentials_count,
                "pending_onboarding": pending_onboarding,
                "open_recruitments": open_recruitments,
                "department_headcount": [
                    {
                        "department_code": row["department__code"],
                        "department_name": row["department__name"],
                        "count": row["count"],
                    }
                    for row in by_department
                ],
            },
            request=request,
        )


class DesignationListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "Designation"
    permission_map = {
        "GET": [("FR-HR", "master_data", PermissionAction.VIEW)],
        "POST": [("FR-HR", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(tags=["FR-HR"], summary="List designations", responses=DesignationSerializer(many=True))
    def get(self, request):
        qs = _scope_queryset(request, Designation.objects.select_related("department").all())
        active_only = parse_bool_param(request, "is_active")
        if active_only is not None:
            qs = qs.filter(is_active=active_only)
        dept_id = request.query_params.get("department_id")
        if dept_id:
            qs = qs.filter(department_id=dept_id)
        return paginate_queryset(
            qs, request=request, serializer_class=DesignationSerializer
        )

    @extend_schema(
        tags=["FR-HR"],
        summary="Create designation",
        request=DesignationSerializer,
        responses=DesignationSerializer,
    )
    def post(self, request):
        serializer = DesignationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _assert_scoped_reference(
            request, serializer.validated_data.get("department"), resource_name="Department"
        )
        desig = create_designation(request=request, validated_data=serializer.validated_data)
        return api_success(
            DesignationSerializer(desig).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class DesignationDetailPatchView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "Designation"
    permission_map = {
        "GET": [("FR-HR", "master_data", PermissionAction.VIEW)],
        "PATCH": [("FR-HR", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(tags=["FR-HR"], summary="Get designation", responses=DesignationSerializer)
    def get(self, request, pk):
        desig = _get_or_404(request, Designation, pk, resource_name="Designation")
        return api_success(DesignationSerializer(desig).data, request=request)

    @extend_schema(
        tags=["FR-HR"],
        summary="Update designation",
        request=DesignationSerializer,
        responses=DesignationSerializer,
    )
    def patch(self, request, pk):
        desig = _get_or_404(request, Designation, pk, resource_name="Designation")
        serializer = DesignationSerializer(desig, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        _assert_scoped_reference(
            request, serializer.validated_data.get("department"), resource_name="Department"
        )
        updated = update_designation(
            request=request, designation=desig, validated_data=serializer.validated_data
        )
        return api_success(DesignationSerializer(updated).data, request=request)


class EmploymentTypeListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "EmploymentType"
    permission_map = {
        "GET": [("FR-HR", "master_data", PermissionAction.VIEW)],
        "POST": [("FR-HR", "master_data", PermissionAction.CONFIGURE)],
    }

    @extend_schema(tags=["FR-HR"], summary="List employment types", responses=EmploymentTypeSerializer(many=True))
    def get(self, request):
        qs = EmploymentType.objects.all()
        active_only = parse_bool_param(request, "is_active")
        if active_only is not None:
            qs = qs.filter(is_active=active_only)
        return paginate_queryset(
            qs, request=request, serializer_class=EmploymentTypeSerializer
        )

    @extend_schema(
        tags=["FR-HR"],
        summary="Create employment type",
        request=EmploymentTypeSerializer,
        responses=EmploymentTypeSerializer,
    )
    def post(self, request):
        serializer = EmploymentTypeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        emp_type = create_employment_type(
            request=request, validated_data=serializer.validated_data
        )
        return api_success(
            EmploymentTypeSerializer(emp_type).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class EmployeeListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "Employee"
    permission_map = {
        "GET": [("FR-HR", "employee", PermissionAction.VIEW)],
        "POST": [("FR-HR", "employee", PermissionAction.CREATE)],
    }

    @extend_schema(
        tags=["FR-HR"],
        summary="List and search employees",
        parameters=[
            OpenApiParameter("q", str, description="Search by code, name, phone, or email"),
            OpenApiParameter("department_id", str, description="Filter by department UUID"),
            OpenApiParameter("employment_status", str, description="Filter by employment status"),
            OpenApiParameter("is_active", bool, description="Filter by active flag"),
        ],
        responses=EmployeeSummarySerializer(many=True),
    )
    def get(self, request):
        qs = Employee.objects.select_related(
            "department", "designation", "employment_type", "user"
        ).all()
        qs = _scope_queryset(request, qs)
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(employee_code__icontains=q)
                | Q(first_name__icontains=q)
                | Q(last_name__icontains=q)
                | Q(phone__icontains=q)
                | Q(work_email__icontains=q)
            )
        dept_id = request.query_params.get("department_id")
        if dept_id:
            qs = qs.filter(department_id=dept_id)
        emp_status = request.query_params.get("employment_status")
        if emp_status:
            qs = qs.filter(employment_status=emp_status)
        is_active = parse_bool_param(request, "is_active")
        if is_active is not None:
            qs = qs.filter(is_active=is_active)

        return paginate_queryset(
            qs, request=request, serializer_class=EmployeeSummarySerializer
        )

    @extend_schema(
        tags=["FR-HR"],
        summary="Register a new employee",
        request=EmployeeCreateSerializer,
        responses=EmployeeDetailSerializer,
    )
    def post(self, request):
        serializer = EmployeeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _assert_scoped_reference(
            request, serializer.validated_data.get("department"), resource_name="Department"
        )
        _assert_scoped_reference(
            request, serializer.validated_data.get("designation"), resource_name="Designation"
        )
        _assert_scoped_reference(
            request, serializer.validated_data.get("reporting_manager"), resource_name="Employee"
        )
        emp = register_employee(request=request, validated_data=serializer.validated_data)
        return api_success(
            EmployeeDetailSerializer(
                emp, context={"can_view_confidential": _can_view_confidential(request)}
            ).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class EmployeeDetailPatchView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "Employee"
    permission_map = {
        "GET": [("FR-HR", "employee", PermissionAction.VIEW)],
        "PATCH": [("FR-HR", "employee", PermissionAction.UPDATE)],
    }

    @extend_schema(tags=["FR-HR"], summary="Get employee profile", responses=EmployeeDetailSerializer)
    def get(self, request, pk):
        emp = _get_or_404(request,
            Employee.objects.select_related(
                "department",
                "designation",
                "employment_type",
                "user",
                "reporting_manager",
            ),
            pk,
            resource_name="Employee",
        )
        return api_success(
            EmployeeDetailSerializer(
                emp, context={"can_view_confidential": _can_view_confidential(request)}
            ).data,
            request=request,
        )

    @extend_schema(
        tags=["FR-HR"],
        summary="Update employee profile",
        request=EmployeePatchSerializer,
        responses=EmployeeDetailSerializer,
    )
    def patch(self, request, pk):
        emp = _get_or_404(request, Employee, pk, resource_name="Employee")
        serializer = EmployeePatchSerializer(emp, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        _assert_scoped_reference(
            request, serializer.validated_data.get("department"), resource_name="Department"
        )
        _assert_scoped_reference(
            request, serializer.validated_data.get("designation"), resource_name="Designation"
        )
        _assert_scoped_reference(
            request, serializer.validated_data.get("reporting_manager"), resource_name="Employee"
        )
        updated = update_employee(
            request=request, employee=emp, validated_data=serializer.validated_data
        )
        return api_success(
            EmployeeDetailSerializer(
                updated, context={"can_view_confidential": _can_view_confidential(request)}
            ).data,
            request=request,
        )


class EmployeeLifecycleListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "EmployeeLifecycleEvent"
    permission_map = {
        "GET": [("FR-HR", "employee", PermissionAction.VIEW)],
        "POST": [("FR-HR", "employee", PermissionAction.UPDATE)],
    }

    @extend_schema(
        tags=["FR-HR"],
        summary="List employee lifecycle history",
        responses=EmployeeLifecycleEventSerializer(many=True),
    )
    def get(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        qs = EmployeeLifecycleEvent.objects.select_related(
            "from_department", "to_department", "from_designation", "to_designation"
        ).filter(employee=emp)
        qs = _scope_queryset(request, qs)
        return paginate_queryset(
            qs, request=request, serializer_class=EmployeeLifecycleEventSerializer
        )

    @extend_schema(
        tags=["FR-HR"],
        summary="Record employee transfer, designation change, separation, or reactivation",
        request=EmployeeLifecycleTransitionSerializer,
        responses=EmployeeDetailSerializer,
    )
    def post(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        serializer = EmployeeLifecycleTransitionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        to_dept = (
            _get_or_404(request, Department, data["to_department"], resource_name="Department")
            if data.get("to_department")
            else None
        )
        to_desig = (
            _get_or_404(request, Designation, data["to_designation"], resource_name="Designation")
            if data.get("to_designation")
            else None
        )
        updated = transition_employee_lifecycle(
            request=request,
            employee=emp,
            event_type=data["event_type"],
            effective_date=data["effective_date"],
            to_department=to_dept,
            to_designation=to_desig,
            to_status=data.get("to_status") or None,
            reason=data.get("reason", ""),
        )
        return api_success(
            EmployeeDetailSerializer(
                updated, context={"can_view_confidential": _can_view_confidential(request)}
            ).data,
            request=request,
        )


class EmployeeDocumentListUploadView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    audit_module_code = "FR-HR"
    audit_resource_type = "EmployeeDocument"
    permission_map = {
        "GET": [("FR-HR", "document", PermissionAction.VIEW)],
        "POST": [("FR-HR", "document", PermissionAction.CREATE)],
    }

    @extend_schema(
        tags=["FR-HR"],
        summary="List employee documents",
        responses=EmployeeDocumentSerializer(many=True),
    )
    def get(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        qs = EmployeeDocument.objects.filter(employee=emp)
        qs = _scope_queryset(request, qs)
        if not _can_view_confidential(request):
            qs = qs.filter(is_confidential=False)
        return paginate_queryset(
            qs, request=request, serializer_class=EmployeeDocumentSerializer
        )

    @extend_schema(
        tags=["FR-HR"],
        summary="Upload or replace an employee document",
        request=EmployeeDocumentUploadSerializer,
        responses=EmployeeDocumentSerializer,
    )
    def post(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        serializer = EmployeeDocumentUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        replaces_doc = (
            _get_or_404(request,
                EmployeeDocument, data["replaces_document"], resource_name="EmployeeDocument"
            )
            if data.get("replaces_document")
            else None
        )
        doc = validate_and_upload_employee_document(
            request=request,
            employee=emp,
            uploaded_file=data["file"],
            document_type=data["document_type"],
            title=data["title"],
            is_confidential=data.get("is_confidential", True),
            replaces_document=replaces_doc,
            notes=data.get("notes", ""),
        )
        return api_success(
            EmployeeDocumentSerializer(doc).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class EmployeeDocumentDownloadView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "EmployeeDocument"
    permission_map = {
        "GET": [("FR-HR", "document", PermissionAction.VIEW)],
    }

    @extend_schema(
        tags=["FR-HR"],
        summary="Authorized download of an employee document",
        responses={200: OpenApiTypes.BINARY},
    )
    def get(self, request, document_id):
        doc = _get_or_404(request, EmployeeDocument, document_id, resource_name="EmployeeDocument")
        if doc.is_confidential and not _can_view_confidential(request):
            record_audit_event(
                request=request,
                actor_user=request.user,
                action="hr.employee_document.download_denied",
                module_code="FR-HR",
                resource_type="EmployeeDocument",
                resource_id=doc.id,
                outcome=AuditOutcome.DENIED,
                reason="confidential_document_forbidden",
            )
            raise PermissionDenied("Confidential HR document access is restricted.")

        record_audit_event(
            request=request,
            actor_user=request.user,
            action="hr.employee_document.downloaded",
            module_code="FR-HR",
            resource_type="EmployeeDocument",
            resource_id=doc.id,
            after_snapshot={"employee_id": str(doc.employee_id), "version": doc.version},
        )
        response = FileResponse(
            doc.file.open("rb"),
            as_attachment=True,
            filename=doc.original_filename,
            content_type=doc.mime_type or "application/octet-stream",
        )
        response["X-Content-Type-Options"] = "nosniff"
        return response


class EmployeeQualificationListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "EmployeeQualification"
    permission_map = {
        "GET": [("FR-HR", "employee", PermissionAction.VIEW)],
        "POST": [("FR-HR", "employee", PermissionAction.UPDATE)],
    }

    @extend_schema(tags=["FR-HR"], summary="List employee qualifications", responses=EmployeeQualificationSerializer(many=True))
    def get(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        qs = EmployeeQualification.objects.filter(employee=emp)
        qs = _scope_queryset(request, qs)
        return paginate_queryset(
            qs, request=request, serializer_class=EmployeeQualificationSerializer
        )

    @extend_schema(
        tags=["FR-HR"],
        summary="Add employee qualification",
        request=EmployeeQualificationSerializer,
        responses=EmployeeQualificationSerializer,
    )
    def post(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        serializer = EmployeeQualificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        qual = create_qualification(
            request=request, employee=emp, validated_data=serializer.validated_data
        )
        return api_success(
            EmployeeQualificationSerializer(qual).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class EmployeeCredentialListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "ProfessionalCredential"
    permission_map = {
        "GET": [("FR-HR", "credential", PermissionAction.VIEW)],
        "POST": [("FR-HR", "credential", PermissionAction.CREATE)],
    }

    @extend_schema(tags=["FR-HR"], summary="List employee professional credentials", responses=ProfessionalCredentialSerializer(many=True))
    def get(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        qs = ProfessionalCredential.objects.select_related(
            "employee", "employee__department"
        ).filter(employee=emp)
        qs = _scope_queryset(request, qs)
        return paginate_queryset(
            qs, request=request, serializer_class=ProfessionalCredentialSerializer
        )

    @extend_schema(
        tags=["FR-HR"],
        summary="Add employee professional credential",
        request=ProfessionalCredentialSerializer,
        responses=ProfessionalCredentialSerializer,
    )
    def post(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        serializer = ProfessionalCredentialSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cred = create_credential(
            request=request, employee=emp, validated_data=serializer.validated_data
        )
        return api_success(
            ProfessionalCredentialSerializer(cred).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class CredentialVerifyView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "ProfessionalCredential"
    permission_map = {
        "POST": [("FR-HR", "credential", PermissionAction.APPROVE)],
    }

    @extend_schema(
        tags=["FR-HR"],
        summary="Verify or reject a professional credential",
        request=VerifyCredentialSerializer,
        responses=ProfessionalCredentialSerializer,
    )
    def post(self, request, credential_id):
        cred = _get_or_404(request,
            ProfessionalCredential, credential_id, resource_name="ProfessionalCredential"
        )
        serializer = VerifyCredentialSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = verify_credential(
            request=request,
            credential=cred,
            verification_status=serializer.validated_data["verification_status"],
            notes=serializer.validated_data.get("notes", ""),
        )
        return api_success(ProfessionalCredentialSerializer(updated).data, request=request)


class ExpiringCredentialsListView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "ProfessionalCredential"
    permission_map = {
        "GET": [("FR-HR", "credential", PermissionAction.VIEW)],
    }

    @extend_schema(
        tags=["FR-HR"],
        summary="Track expiring or expired professional credentials",
        parameters=[
            OpenApiParameter("within_days", int, description="Days window (default 30)"),
            OpenApiParameter("include_expired", bool, description="Include already expired (default true)"),
        ],
        responses=ProfessionalCredentialSerializer(many=True),
    )
    def get(self, request):
        try:
            within_days = int(request.query_params.get("within_days", "30"))
        except ValueError:
            within_days = 30
        within_days = max(0, min(within_days, 365))
        include_expired = parse_bool_param(request, "include_expired")
        if include_expired is None:
            include_expired = True
        qs = get_expiring_credentials_queryset(
            within_days=within_days, include_expired=include_expired
        )
        return paginate_queryset(
            qs, request=request, serializer_class=ProfessionalCredentialSerializer
        )


class RecruitmentListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "RecruitmentRecord"
    permission_map = {
        "GET": [("FR-HR", "recruitment", PermissionAction.VIEW)],
        "POST": [("FR-HR", "recruitment", PermissionAction.CREATE)],
    }

    @extend_schema(tags=["FR-HR"], summary="List recruitment records", responses=RecruitmentRecordSerializer(many=True))
    def get(self, request):
        qs = RecruitmentRecord.objects.select_related(
            "department", "designation", "employment_type"
        ).all()
        qs = _scope_queryset(request, qs)
        rec_status = request.query_params.get("status")
        if rec_status:
            qs = qs.filter(status=rec_status)
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(requisition_code__icontains=q)
                | Q(candidate_name__icontains=q)
                | Q(candidate_phone__icontains=q)
            )
        return paginate_queryset(
            qs, request=request, serializer_class=RecruitmentRecordSerializer
        )

    @extend_schema(
        tags=["FR-HR"],
        summary="Create recruitment record",
        request=RecruitmentRecordSerializer,
        responses=RecruitmentRecordSerializer,
    )
    def post(self, request):
        serializer = RecruitmentRecordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _assert_scoped_reference(
            request, serializer.validated_data.get("department"), resource_name="Department"
        )
        _assert_scoped_reference(
            request, serializer.validated_data.get("designation"), resource_name="Designation"
        )
        rec = create_recruitment_record(
            request=request, validated_data=serializer.validated_data
        )
        return api_success(
            RecruitmentRecordSerializer(rec).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class RecruitmentDetailPatchView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "RecruitmentRecord"
    permission_map = {
        "GET": [("FR-HR", "recruitment", PermissionAction.VIEW)],
        "PATCH": [("FR-HR", "recruitment", PermissionAction.UPDATE)],
    }

    @extend_schema(tags=["FR-HR"], summary="Get recruitment record", responses=RecruitmentRecordSerializer)
    def get(self, request, pk):
        rec = _get_or_404(request, RecruitmentRecord, pk, resource_name="RecruitmentRecord")
        return api_success(RecruitmentRecordSerializer(rec).data, request=request)

    @extend_schema(
        tags=["FR-HR"],
        summary="Update recruitment record",
        request=RecruitmentRecordSerializer,
        responses=RecruitmentRecordSerializer,
    )
    def patch(self, request, pk):
        rec = _get_or_404(request, RecruitmentRecord, pk, resource_name="RecruitmentRecord")
        serializer = RecruitmentRecordSerializer(rec, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        _assert_scoped_reference(
            request, serializer.validated_data.get("department"), resource_name="Department"
        )
        _assert_scoped_reference(
            request, serializer.validated_data.get("designation"), resource_name="Designation"
        )
        updated = update_recruitment_record(
            request=request, record=rec, validated_data=serializer.validated_data
        )
        return api_success(RecruitmentRecordSerializer(updated).data, request=request)


class RecruitmentHireView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "RecruitmentRecord"
    permission_map = {
        "POST": [("FR-HR", "recruitment", PermissionAction.APPROVE)],
    }

    @extend_schema(
        tags=["FR-HR"],
        summary="Hire candidate into Employee + OnboardingRecord",
        request=HireCandidateSerializer,
        responses=OnboardingRecordSerializer,
    )
    def post(self, request, pk):
        rec = _get_or_404(request, RecruitmentRecord, pk, resource_name="RecruitmentRecord")
        serializer = HireCandidateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        _, onboarding = hire_candidate_and_create_onboarding(
            request=request,
            recruitment=rec,
            joining_date=data["joining_date"],
            phone=data.get("phone") or None,
            iam_access_requested=data.get("iam_access_requested", False),
        )
        return api_success(
            OnboardingRecordSerializer(onboarding).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class OnboardingListView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "OnboardingRecord"
    permission_map = {
        "GET": [("FR-HR", "onboarding", PermissionAction.VIEW)],
    }

    @extend_schema(tags=["FR-HR"], summary="List onboarding records", responses=OnboardingRecordSerializer(many=True))
    def get(self, request):
        qs = OnboardingRecord.objects.select_related(
            "employee", "employee__department"
        ).all()
        qs = _scope_queryset(request, qs)
        ob_status = request.query_params.get("status")
        if ob_status:
            qs = qs.filter(status=ob_status)
        return paginate_queryset(
            qs, request=request, serializer_class=OnboardingRecordSerializer
        )


class OnboardingDetailPatchView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "OnboardingRecord"
    permission_map = {
        "GET": [("FR-HR", "onboarding", PermissionAction.VIEW)],
        "PATCH": [("FR-HR", "onboarding", PermissionAction.UPDATE)],
    }

    @extend_schema(tags=["FR-HR"], summary="Get onboarding record", responses=OnboardingRecordSerializer)
    def get(self, request, pk):
        ob = _get_or_404(request, OnboardingRecord, pk, resource_name="OnboardingRecord")
        return api_success(OnboardingRecordSerializer(ob).data, request=request)

    @extend_schema(
        tags=["FR-HR"],
        summary="Update onboarding checklist/status",
        request=OnboardingRecordSerializer,
        responses=OnboardingRecordSerializer,
    )
    def patch(self, request, pk):
        ob = _get_or_404(request, OnboardingRecord, pk, resource_name="OnboardingRecord")
        serializer = OnboardingRecordSerializer(ob, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = update_onboarding_record(
            request=request, onboarding=ob, validated_data=serializer.validated_data
        )
        return api_success(OnboardingRecordSerializer(updated).data, request=request)


class EmployeeLeaveRecordListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "EmployeeLeaveRecord"
    permission_map = {
        "GET": [("FR-HR", "leave_record", PermissionAction.VIEW)],
        "POST": [("FR-HR", "leave_record", PermissionAction.CREATE)],
    }

    @extend_schema(tags=["FR-HR"], summary="List employee leave records", responses=EmployeeLeaveRecordSerializer(many=True))
    def get(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        qs = EmployeeLeaveRecord.objects.filter(employee=emp)
        qs = _scope_queryset(request, qs)
        response = paginate_queryset(qs, request=request, serializer_class=EmployeeLeaveRecordSerializer)
        decisions = {
            action: has_scoped_permission(
                request.user, request.active_grant, module_code="FR-HR", resource_code="leave_record",
                action=action, department_id=emp.department_id,
            ) for action in ("approve", "reject")
        }
        editors = {str(pk): uid for pk, uid in qs.values_list("pk", "updated_by_id")}
        for row in response.data["data"]:
            independent = (row["status"] == "recorded" and emp.user_id != request.user.pk
                           and str(row["recorded_by_id"]) != str(request.user.pk)
                           and editors.get(str(row["id"])) != request.user.pk)
            for action, allowed in decisions.items():
                row["can_" + action] = independent and allowed
        return response

    @extend_schema(
        tags=["FR-HR"],
        summary="Create employee leave record",
        request=EmployeeLeaveRecordSerializer,
        responses=EmployeeLeaveRecordSerializer,
    )
    def post(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        serializer = EmployeeLeaveRecordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        leave = create_leave_record(
            request=request, employee=emp, validated_data=serializer.validated_data
        )
        return api_success(
            EmployeeLeaveRecordSerializer(leave).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class EmployeeLeaveRecordPatchView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "EmployeeLeaveRecord"
    permission_map = {
        "PATCH": [("FR-HR", "leave_record", PermissionAction.UPDATE)],
    }

    @extend_schema(
        tags=["FR-HR"],
        summary="Update employee leave record",
        request=EmployeeLeaveRecordSerializer,
        responses=EmployeeLeaveRecordSerializer,
    )
    def patch(self, request, pk):
        leave = _get_or_404(request, EmployeeLeaveRecord, pk, resource_name="EmployeeLeaveRecord")
        serializer = EmployeeLeaveRecordSerializer(leave, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = update_leave_record(
            request=request, leave=leave, validated_data=serializer.validated_data
        )
        return api_success(EmployeeLeaveRecordSerializer(updated).data, request=request)


class EmployeeTrainingListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "EmployeeTrainingRecord"
    permission_map = {
        "GET": [("FR-HR", "employee", PermissionAction.VIEW)],
        "POST": [("FR-HR", "employee", PermissionAction.UPDATE)],
    }

    @extend_schema(tags=["FR-HR"], summary="List employee training records", responses=EmployeeTrainingRecordSerializer(many=True))
    def get(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        qs = EmployeeTrainingRecord.objects.filter(employee=emp)
        qs = _scope_queryset(request, qs)
        return paginate_queryset(
            qs, request=request, serializer_class=EmployeeTrainingRecordSerializer
        )

    @extend_schema(
        tags=["FR-HR"],
        summary="Add employee training record",
        request=EmployeeTrainingRecordSerializer,
        responses=EmployeeTrainingRecordSerializer,
    )
    def post(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        serializer = EmployeeTrainingRecordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        training = create_training_record(
            request=request, employee=emp, validated_data=serializer.validated_data
        )
        return api_success(
            EmployeeTrainingRecordSerializer(training).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class EmployeePerformanceListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "EmployeePerformanceReview"
    permission_map = {
        "GET": [("FR-HR", "performance", PermissionAction.VIEW)],
        "POST": [("FR-HR", "performance", PermissionAction.CREATE)],
    }

    @extend_schema(tags=["FR-HR"], summary="List employee performance reviews", responses=EmployeePerformanceReviewSerializer(many=True))
    def get(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        qs = EmployeePerformanceReview.objects.select_related("reviewer_employee").filter(
            employee=emp
        )
        qs = _scope_queryset(request, qs)
        return paginate_queryset(
            qs, request=request, serializer_class=EmployeePerformanceReviewSerializer
        )

    @extend_schema(
        tags=["FR-HR"],
        summary="Create employee performance review",
        request=EmployeePerformanceReviewSerializer,
        responses=EmployeePerformanceReviewSerializer,
    )
    def post(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        serializer = EmployeePerformanceReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        review = create_performance_review(
            request=request, employee=emp, validated_data=serializer.validated_data
        )
        return api_success(
            EmployeePerformanceReviewSerializer(review).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class EmployeeEmergencyContactListCreateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "EmployeeEmergencyContact"
    permission_map = {
        "GET": [("FR-HR", "employee", PermissionAction.VIEW)],
        "POST": [("FR-HR", "employee", PermissionAction.UPDATE)],
    }

    @extend_schema(tags=["FR-HR"], summary="List employee emergency contacts", responses=EmployeeEmergencyContactSerializer(many=True))
    def get(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        qs = EmployeeEmergencyContact.objects.filter(employee=emp)
        qs = _scope_queryset(request, qs)
        return paginate_queryset(
            qs, request=request, serializer_class=EmployeeEmergencyContactSerializer
        )

    @extend_schema(
        tags=["FR-HR"],
        summary="Add employee emergency contact",
        request=EmployeeEmergencyContactSerializer,
        responses=EmployeeEmergencyContactSerializer,
    )
    def post(self, request, employee_id):
        emp = _get_or_404(request, Employee, employee_id, resource_name="Employee")
        serializer = EmployeeEmergencyContactSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        contact = create_emergency_contact(
            request=request, employee=emp, validated_data=serializer.validated_data
        )
        return api_success(
            EmployeeEmergencyContactSerializer(contact).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class EmployeeLeaveApproveView(APIView):
    """Maker-checker approval for employee leave records (HR-007)."""

    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "EmployeeLeaveRecord"
    permission_map = {"POST": [("FR-HR", "leave_record", PermissionAction.APPROVE)]}

    def post(self, request, pk):
        from .models import LeaveRecordStatus

        leave = _get_or_404(request, EmployeeLeaveRecord, pk, resource_name="EmployeeLeaveRecord")
        if leave.status != LeaveRecordStatus.RECORDED:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message=f"Leave record in status '{leave.status}' cannot be approved.",
                status_code=409,
            )
        if leave.recorded_by_id and str(leave.recorded_by_id) == str(request.user.id):
            raise NextCareApiError(
                code="MAKER_CHECKER_VIOLATION",
                message="Maker-checker separation prevents approving your own recorded leave.",
                status_code=403,
            )
        if leave.employee.user_id and str(leave.employee.user_id) == str(request.user.id):
            raise NextCareApiError(
                code="MAKER_CHECKER_VIOLATION",
                message="Employee cannot approve their own leave record.",
                status_code=403,
            )
        updated = update_leave_record(
            request=request,
            leave=leave,
            validated_data={"status": LeaveRecordStatus.APPROVED},
        )
        return api_success(EmployeeLeaveRecordSerializer(updated).data, request=request)


class EmployeeLeaveRejectView(APIView):
    """Maker-checker rejection for employee leave records (HR-007)."""

    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "EmployeeLeaveRecord"
    permission_map = {"POST": [("FR-HR", "leave_record", PermissionAction.REJECT)]}

    def post(self, request, pk):
        from .models import LeaveRecordStatus

        leave = _get_or_404(request, EmployeeLeaveRecord, pk, resource_name="EmployeeLeaveRecord")
        if leave.status != LeaveRecordStatus.RECORDED:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message=f"Leave record in status '{leave.status}' cannot be rejected.",
                status_code=409,
            )
        reason = (request.data.get("reason") or "").strip()
        if not reason:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message="A rejection reason is required.",
                status_code=400,
            )
        updated = update_leave_record(
            request=request,
            leave=leave,
            validated_data={
                "status": LeaveRecordStatus.REJECTED,
                "notes": f"{leave.notes}\nRejection reason: {reason}".strip(),
            },
        )
        return api_success(EmployeeLeaveRecordSerializer(updated).data, request=request)


class EmployeeExportCsvView(APIView):
    """Hospital-scoped, formula-neutralized CSV export of employee directory (HR-015)."""

    permission_classes = [PortalPermission]
    allowed_workspaces = HR_WORKSPACES
    audit_module_code = "FR-HR"
    audit_resource_type = "Employee"
    permission_map = {"GET": [("FR-HR", "employee", PermissionAction.VIEW)]}

    def get(self, request):
        import csv
        from io import StringIO

        from django.http import HttpResponse

        from apps.audit.models import AuditOutcome
        from apps.common.audit import record_audit_event
        from apps.reporting.exports import sanitize_spreadsheet_cell

        qs = _scope_queryset(
            request,
            Employee.objects.select_related("department", "designation", "employment_type").order_by("employee_code"),
        )
        buf = StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Employee Code", "Full Name", "Department", "Designation", "Employment Type", "Status", "Joining Date"])
        rows = list(qs)
        for e in rows:
            writer.writerow([
                sanitize_spreadsheet_cell(e.employee_code),
                sanitize_spreadsheet_cell(f"{e.first_name} {e.last_name}".strip()),
                sanitize_spreadsheet_cell(e.department.name if e.department_id else ""),
                sanitize_spreadsheet_cell(e.designation.title if e.designation_id else ""),
                sanitize_spreadsheet_cell(e.employment_type.name if e.employment_type_id else ""),
                sanitize_spreadsheet_cell(e.employment_status),
                sanitize_spreadsheet_cell(e.joining_date.isoformat() if e.joining_date else ""),
            ])
        record_audit_event(
            request=request,
            actor_user=request.user,
            action="hr.employees.exported_csv",
            module_code="FR-HR",
            resource_type="Employee",
            resource_id=request.user.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"row_count": len(rows)},
        )
        resp = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="hr-employees.csv"'
        resp["Cache-Control"] = "no-store"
        return resp
