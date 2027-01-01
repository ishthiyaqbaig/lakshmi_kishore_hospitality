import csv
from calendar import monthrange
from datetime import date

from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.views import APIView

from apps.administration.models import Department, HospitalProfile
from apps.billing.access import hospital_id_for_grant
from apps.common.exceptions import NextCareApiError
from apps.common.queries import paginate_queryset, parse_bool_param
from apps.common.responses import api_success
from apps.hr.models import Employee, EmployeeLeaveRecord, LeaveRecordStatus
from apps.iam.models import PermissionAction, RolePermission, ScopeType
from apps.iam.permissions import PortalPermission

from .models import (
    AttendanceCorrection,
    AttendanceRecord,
    AttendanceStatus,
    CorrectionStatus,
    HolidayCalendar,
    ShiftAssignment,
    ShiftAssignmentStatus,
    ShiftDefinition,
)
from .serializers import (
    AttendanceCorrectionCreateSerializer,
    AttendanceCorrectionReviewSerializer,
    AttendanceCorrectionSerializer,
    AttendanceRecordCreateSerializer,
    AttendanceRecordSerializer,
    AttendanceReportSerializer,
    CheckInSerializer,
    HolidayCalendarSerializer,
    ShiftAssignmentCreateSerializer,
    ShiftAssignmentSerializer,
    ShiftDefinitionSerializer,
)
from .services import (
    IST_ZONE,
    assign_shift,
    build_monthly_attendance_report,
    cancel_shift_assignment,
    check_in_employee,
    check_out_employee,
    create_holiday,
    create_shift_definition,
    get_geofence_config,
    record_attendance,
    request_attendance_correction,
    review_attendance_correction,
    update_shift_definition,
)

ATT_WORKSPACES = ("hrms",)


class AttendancePortalView(APIView):
    """FR-ATT access follows the active grant's hospital or department scope."""

    permission_classes = [PortalPermission]
    allowed_workspaces = ATT_WORKSPACES
    allowed_role_codes = ("R-12",)
    audit_module_code = "FR-ATT"

    def get_permission_department_id(self, request):
        return request.query_params.get("department_id") or None


ATT_SCOPE_RELATIONS = {
    "Department": "hospital",
    "Employee": "department",
    "EmployeeLeaveRecord": "employee__department",
    "ShiftDefinition": "department",
    "ShiftAssignment": "department",
    "AttendanceRecord": "department",
    "AttendanceCorrection": "attendance_record__department",
}


def _permission_is_hospital_scoped(request, grant):
    view = (getattr(request, "parser_context", None) or {}).get("view")
    permission_specs = getattr(view, "permission_map", {}).get(request.method, [])
    return any(
        RolePermission.objects.filter(
            role_id=grant.user_role.role_id,
            permission__module_code=module,
            permission__resource_code=resource,
            permission__action=action,
            scope_type=ScopeType.HOSPITAL,
        ).exists()
        for module, resource, action in permission_specs
    )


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
    hospital_scoped = _permission_is_hospital_scoped(request, grant)
    relation = ATT_SCOPE_RELATIONS.get(queryset.model.__name__)
    if relation is None:
        return queryset
    filters = {"hospital_id": hospital_id} if relation == "hospital" else {f"{relation}__hospital_id": hospital_id}
    if department_id is not None and not hospital_scoped:
        filters["id" if relation == "hospital" else f"{relation}__id" if "__" in relation else f"{relation}_id"] = department_id
    scoped = queryset.filter(**filters)
    if hospital_scoped and queryset.model.__name__ == "ShiftDefinition":
        # Null-department shifts are the explicitly shared, hospital-wide catalog.
        scoped = queryset.filter(Q(department__isnull=True) | Q(department__hospital_id=hospital_id))
    return scoped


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


def _assert_scoped_reference(request, instance, *, resource_name: str):
    if instance is None:
        return
    qs = _scope_queryset(request, instance.__class__.objects.filter(id=instance.id))
    if not qs.exists():
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message=f"{resource_name} was not found.",
            status_code=404,
        )


class AttendanceOverviewView(AttendancePortalView):
    audit_module_code = "FR-ATT"
    audit_resource_type = "AttendanceOverview"
    permission_map = {
        "GET": [("FR-ATT", "attendance", PermissionAction.VIEW)],
    }

    @extend_schema(
        tags=["FR-ATT"],
        summary="Get attendance and shift overview metrics",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        today = timezone.now().astimezone(IST_ZONE).date()
        today_qs = _scope_queryset(
            request, AttendanceRecord.objects.filter(attendance_date=today)
        )
        return api_success(
            {
                "date": today.isoformat(),
                "present_today": today_qs.filter(
                    status__in=[AttendanceStatus.PRESENT, AttendanceStatus.ON_DUTY]
                ).count(),
                "late_today": today_qs.filter(status=AttendanceStatus.LATE).count(),
                "on_leave_today": _scope_queryset(request, EmployeeLeaveRecord.objects.filter(
                    status=LeaveRecordStatus.APPROVED,
                    start_date__lte=today,
                    end_date__gte=today,
                )).values("employee_id").distinct().count(),
                "active_shift_definitions": _scope_queryset(request, ShiftDefinition.objects.filter(is_active=True)).count(),
                "active_shift_assignments": _scope_queryset(request, ShiftAssignment.objects.filter(
                    status=ShiftAssignmentStatus.ACTIVE, is_active=True
                )).count(),
                "pending_corrections": _scope_queryset(request, AttendanceCorrection.objects.filter(
                    status=CorrectionStatus.PENDING
                )).count(),
                "geofence": get_geofence_config(),
            },
            request=request,
        )


class ShiftDefinitionListCreateView(AttendancePortalView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ATT_WORKSPACES
    audit_module_code = "FR-ATT"
    audit_resource_type = "ShiftDefinition"
    permission_map = {
        "GET": [("FR-ATT", "shift", PermissionAction.VIEW)],
        "POST": [("FR-ATT", "shift", PermissionAction.CONFIGURE)],
    }

    @extend_schema(
        tags=["FR-ATT"],
        summary="List shift definitions",
        responses=ShiftDefinitionSerializer(many=True),
    )
    def get(self, request):
        qs = _scope_queryset(request, ShiftDefinition.objects.select_related("department").all())
        active_only = parse_bool_param(request, "is_active")
        if active_only is not None:
            qs = qs.filter(is_active=active_only)
        return paginate_queryset(qs, request=request, serializer_class=ShiftDefinitionSerializer)

    @extend_schema(
        tags=["FR-ATT"],
        summary="Create shift definition",
        request=ShiftDefinitionSerializer,
        responses=ShiftDefinitionSerializer,
    )
    def post(self, request):
        serializer = ShiftDefinitionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _assert_scoped_reference(
            request, serializer.validated_data.get("department"), resource_name="Department"
        )
        shift = create_shift_definition(request=request, validated_data=serializer.validated_data)
        return api_success(
            ShiftDefinitionSerializer(shift).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class ShiftDefinitionDetailPatchView(AttendancePortalView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ATT_WORKSPACES
    audit_module_code = "FR-ATT"
    audit_resource_type = "ShiftDefinition"
    permission_map = {
        "GET": [("FR-ATT", "shift", PermissionAction.VIEW)],
        "PATCH": [("FR-ATT", "shift", PermissionAction.CONFIGURE)],
    }

    @extend_schema(tags=["FR-ATT"], summary="Get shift definition", responses=ShiftDefinitionSerializer)
    def get(self, request, pk):
        shift = _get_or_404(request, ShiftDefinition, pk, resource_name="ShiftDefinition")
        return api_success(ShiftDefinitionSerializer(shift).data, request=request)

    @extend_schema(
        tags=["FR-ATT"],
        summary="Update shift definition",
        request=ShiftDefinitionSerializer,
        responses=ShiftDefinitionSerializer,
    )
    def patch(self, request, pk):
        shift = _get_or_404(request, ShiftDefinition, pk, resource_name="ShiftDefinition")
        serializer = ShiftDefinitionSerializer(shift, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        if "department" in serializer.validated_data:
            _assert_scoped_reference(
                request, serializer.validated_data["department"], resource_name="Department"
            )
        updated = update_shift_definition(
            request=request, shift=shift, validated_data=serializer.validated_data
        )
        return api_success(ShiftDefinitionSerializer(updated).data, request=request)


class ShiftAssignmentListCreateView(AttendancePortalView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ATT_WORKSPACES
    audit_module_code = "FR-ATT"
    audit_resource_type = "ShiftAssignment"
    permission_map = {
        "GET": [("FR-ATT", "shift_assignment", PermissionAction.VIEW)],
        "POST": [("FR-ATT", "shift_assignment", PermissionAction.CREATE)],
    }

    @extend_schema(
        tags=["FR-ATT"],
        summary="List shift assignments / duty rosters",
        parameters=[
            OpenApiParameter("employee_id", str),
            OpenApiParameter("department_id", str),
            OpenApiParameter("on_date", str, description="YYYY-MM-DD"),
            OpenApiParameter("status", str),
        ],
        responses=ShiftAssignmentSerializer(many=True),
    )
    def get(self, request):
        qs = _scope_queryset(request, ShiftAssignment.objects.select_related("employee", "shift", "department").all())
        emp_id = request.query_params.get("employee_id")
        if emp_id:
            qs = qs.filter(employee_id=emp_id)
        dept_id = request.query_params.get("department_id")
        if dept_id:
            qs = qs.filter(department_id=dept_id)
        sa_status = request.query_params.get("status")
        if sa_status:
            qs = qs.filter(status=sa_status)
        on_date_str = request.query_params.get("on_date")
        if on_date_str:
            on_date = parse_date(on_date_str)
            if on_date is None:
                raise ValidationError({"on_date": "Date must be formatted as YYYY-MM-DD."})
            qs = qs.filter(effective_from__lte=on_date).filter(
                Q(effective_to__isnull=True) | Q(effective_to__gte=on_date)
            )
        return paginate_queryset(qs, request=request, serializer_class=ShiftAssignmentSerializer)

    @extend_schema(
        tags=["FR-ATT"],
        summary="Assign or reassign a shift to an employee",
        request=ShiftAssignmentCreateSerializer,
        responses=ShiftAssignmentSerializer,
    )
    def post(self, request):
        serializer = ShiftAssignmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        emp = _get_or_404(request, Employee, data["employee"], resource_name="Employee")
        shift = _get_or_404(request, ShiftDefinition, data["shift"], resource_name="ShiftDefinition")
        dept = (
            _get_or_404(request, Department, data["department"], resource_name="Department")
            if data.get("department")
            else emp.department
        )
        assignment = assign_shift(
            request=request,
            employee=emp,
            shift=shift,
            department=dept,
            effective_from=data["effective_from"],
            effective_to=data.get("effective_to"),
            roster_role=data.get("roster_role", ""),
            notes=data.get("notes", ""),
            reassign_existing=data.get("reassign_existing", False),
        )
        return api_success(
            ShiftAssignmentSerializer(assignment).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class ShiftAssignmentCancelView(AttendancePortalView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ATT_WORKSPACES
    audit_module_code = "FR-ATT"
    audit_resource_type = "ShiftAssignment"
    permission_map = {
        "POST": [("FR-ATT", "shift_assignment", PermissionAction.CANCEL)],
    }

    @extend_schema(
        tags=["FR-ATT"],
        summary="Cancel a shift assignment",
        request=None,
        responses=ShiftAssignmentSerializer,
    )
    def post(self, request, pk):
        assignment = _get_or_404(request, ShiftAssignment, pk, resource_name="ShiftAssignment")
        cancelled = cancel_shift_assignment(request=request, assignment=assignment)
        return api_success(ShiftAssignmentSerializer(cancelled).data, request=request)


class HolidayListCreateView(AttendancePortalView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ATT_WORKSPACES
    audit_module_code = "FR-ATT"
    audit_resource_type = "HolidayCalendar"
    permission_map = {
        "GET": [("FR-ATT", "attendance", PermissionAction.VIEW)],
        "POST": [("FR-ATT", "shift", PermissionAction.CONFIGURE)],
    }

    @extend_schema(
        tags=["FR-ATT"],
        summary="List holiday calendar",
        responses=HolidayCalendarSerializer(many=True),
    )
    def get(self, request):
        from apps.billing.access import request_hospital_id

        hospital_id = request_hospital_id(request)
        qs = HolidayCalendar.objects.filter(is_active=True).filter(
            Q(hospital_id=hospital_id) | Q(hospital__isnull=True)
        )
        year = request.query_params.get("year")
        if year is not None:
            if len(year) != 4 or not year.isascii() or not year.isdigit() or year == "0000":
                raise ValidationError({"year": "Use a calendar year from 0001 to 9999."})
            qs = qs.filter(holiday_date__year=int(year))
        return paginate_queryset(qs, request=request, serializer_class=HolidayCalendarSerializer)

    @extend_schema(
        tags=["FR-ATT"],
        summary="Create holiday calendar entry",
        request=HolidayCalendarSerializer,
        responses=HolidayCalendarSerializer,
    )
    def post(self, request):
        from apps.billing.access import request_hospital_id

        serializer = HolidayCalendarSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = {**serializer.validated_data, "hospital_id": request_hospital_id(request)}
        holiday = create_holiday(request=request, validated_data=data)
        return api_success(
            HolidayCalendarSerializer(holiday).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class AttendanceRecordListCreateView(AttendancePortalView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ATT_WORKSPACES
    audit_module_code = "FR-ATT"
    audit_resource_type = "AttendanceRecord"
    permission_map = {
        "GET": [("FR-ATT", "attendance", PermissionAction.VIEW)],
        "POST": [("FR-ATT", "attendance", PermissionAction.CREATE)],
    }

    @extend_schema(
        tags=["FR-ATT"],
        summary="List and filter attendance records",
        parameters=[
            OpenApiParameter("q", str, description="Search employee code or name"),
            OpenApiParameter("employee_id", str),
            OpenApiParameter("department_id", str),
            OpenApiParameter("status", str),
            OpenApiParameter("date_from", str),
            OpenApiParameter("date_to", str),
        ],
        responses=AttendanceRecordSerializer(many=True),
    )
    def get(self, request):
        qs = AttendanceRecord.objects.select_related(
            "employee", "department", "shift_assignment", "shift_assignment__shift"
        ).all()
        qs = _scope_queryset(request, qs)
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(employee__employee_code__icontains=q)
                | Q(employee__first_name__icontains=q)
                | Q(employee__last_name__icontains=q)
            )
        emp_id = request.query_params.get("employee_id")
        if emp_id:
            qs = qs.filter(employee_id=emp_id)
        dept_id = request.query_params.get("department_id")
        if dept_id:
            qs = qs.filter(department_id=dept_id)
        att_status = request.query_params.get("status")
        if att_status and att_status not in AttendanceStatus.values:
            raise ValidationError({"status": "Unsupported attendance status."})
        if att_status:
            qs = qs.filter(status=att_status)
        date_from = parse_date(request.query_params.get("date_from") or "")
        if request.query_params.get("date_from") and date_from is None:
            raise ValidationError({"date_from": "Date must be formatted as YYYY-MM-DD."})
        if date_from:
            qs = qs.filter(attendance_date__gte=date_from)
        date_to = parse_date(request.query_params.get("date_to") or "")
        if request.query_params.get("date_to") and date_to is None:
            raise ValidationError({"date_to": "Date must be formatted as YYYY-MM-DD."})
        if date_from and date_to and date_to < date_from:
            raise ValidationError({"date_to": "End date cannot precede start date."})
        if date_to:
            qs = qs.filter(attendance_date__lte=date_to)
        return paginate_queryset(qs, request=request, serializer_class=AttendanceRecordSerializer)

    @extend_schema(
        tags=["FR-ATT"],
        summary="Record manual attendance",
        request=AttendanceRecordCreateSerializer,
        responses=AttendanceRecordSerializer,
    )
    def post(self, request):
        serializer = AttendanceRecordCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        _assert_scoped_reference(request, data["employee"], resource_name="Employee")
        if data.get("department"):
            data["department"] = _get_or_404(request,
                Department, data["department"], resource_name="Department"
            )
        else:
            data["department"] = _get_or_404(
                request,
                Department,
                data["employee"].department_id,
                resource_name="Department",
            )
        if data.get("shift_assignment"):
            _assert_scoped_reference(
                request, data["shift_assignment"], resource_name="ShiftAssignment"
            )
        rec = record_attendance(request=request, validated_data=data)
        return api_success(
            AttendanceRecordSerializer(rec).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class AttendanceCheckInView(AttendancePortalView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("hrms", "staff_self_service")
    allowed_role_codes = ()
    audit_module_code = "FR-ATT"
    audit_resource_type = "AttendanceRecord"
    permission_map = {
        "POST": [("FR-ATT", "attendance", PermissionAction.CREATE)],
    }

    @extend_schema(
        tags=["FR-ATT"],
        summary="Geofenced employee check-in",
        request=CheckInSerializer,
        responses=AttendanceRecordSerializer,
    )
    def post(self, request):
        serializer = CheckInSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        emp = _get_or_404(request, Employee, data["employee"], resource_name="Employee")
        grant = getattr(request, "active_workspace_grant", None)
        ws_slug = getattr(getattr(grant, "workspace", None), "slug", "")
        if ws_slug == "staff_self_service" and (
            not emp.user_id or str(emp.user_id) != str(request.user.id)
        ):
            raise PermissionDenied("Self check-in is only permitted for your own employee profile.")
        rec = check_in_employee(
            request=request,
            employee=emp,
            latitude=data.get("latitude"),
            longitude=data.get("longitude"),
            allow_exception=data.get("allow_exception", False),
            remarks=data.get("remarks", ""),
        )
        return api_success(
            AttendanceRecordSerializer(rec).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class AttendanceCheckOutView(AttendancePortalView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("hrms", "staff_self_service")
    allowed_role_codes = ()
    audit_module_code = "FR-ATT"
    audit_resource_type = "AttendanceRecord"
    permission_map = {
        "POST": [("FR-ATT", "attendance", PermissionAction.UPDATE)],
    }

    @extend_schema(
        tags=["FR-ATT"],
        summary="Employee check-out with worked & overtime calculation",
        request=None,
        responses=AttendanceRecordSerializer,
    )
    def post(self, request, pk):
        rec = _get_or_404(request, AttendanceRecord, pk, resource_name="AttendanceRecord")
        grant = getattr(request, "active_workspace_grant", None)
        ws_slug = getattr(getattr(grant, "workspace", None), "slug", "")
        if ws_slug == "staff_self_service" and (
            not rec.employee.user_id or str(rec.employee.user_id) != str(request.user.id)
        ):
            raise PermissionDenied("Self check-out is only permitted for your own attendance record.")
        updated = check_out_employee(request=request, record=rec)
        return api_success(AttendanceRecordSerializer(updated).data, request=request)


class AttendanceCorrectionListCreateView(AttendancePortalView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ATT_WORKSPACES
    audit_module_code = "FR-ATT"
    audit_resource_type = "AttendanceCorrection"
    permission_map = {
        "GET": [("FR-ATT", "attendance", PermissionAction.VIEW)],
    }

    @extend_schema(
        tags=["FR-ATT"],
        summary="List attendance correction requests",
        responses=AttendanceCorrectionSerializer(many=True),
    )
    def get(self, request):
        qs = AttendanceCorrection.objects.select_related(
            "attendance_record", "attendance_record__employee"
        ).all()
        qs = _scope_queryset(request, qs)
        corr_status = request.query_params.get("status")
        if corr_status:
            qs = qs.filter(status=corr_status)
        return paginate_queryset(
            qs, request=request, serializer_class=AttendanceCorrectionSerializer
        )


class AttendanceRecordCorrectionRequestView(AttendancePortalView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ATT_WORKSPACES
    audit_module_code = "FR-ATT"
    audit_resource_type = "AttendanceCorrection"
    permission_map = {
        "POST": [("FR-ATT", "attendance", PermissionAction.UPDATE)],
    }

    @extend_schema(
        tags=["FR-ATT"],
        summary="Request correction on an attendance record",
        request=AttendanceCorrectionCreateSerializer,
        responses=AttendanceCorrectionSerializer,
    )
    def post(self, request, pk):
        rec = _get_or_404(request, AttendanceRecord, pk, resource_name="AttendanceRecord")
        serializer = AttendanceCorrectionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        corr = request_attendance_correction(
            request=request,
            record=rec,
            requested_status=data["requested_status"],
            requested_check_in_at=data.get("requested_check_in_at"),
            requested_check_out_at=data.get("requested_check_out_at"),
            reason=data["reason"],
        )
        return api_success(
            AttendanceCorrectionSerializer(corr).data,
            request=request,
            status=status.HTTP_201_CREATED,
        )


class AttendanceCorrectionReviewView(AttendancePortalView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ATT_WORKSPACES
    audit_module_code = "FR-ATT"
    audit_resource_type = "AttendanceCorrection"
    permission_map = {
        "POST": [("FR-ATT", "attendance", PermissionAction.APPROVE)],
    }

    @extend_schema(
        tags=["FR-ATT"],
        summary="Approve or reject an attendance correction",
        request=AttendanceCorrectionReviewSerializer,
        responses=AttendanceCorrectionSerializer,
    )
    def post(self, request, pk):
        corr = _get_or_404(request, AttendanceCorrection, pk, resource_name="AttendanceCorrection")
        serializer = AttendanceCorrectionReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = review_attendance_correction(
            request=request,
            correction=corr,
            decision=serializer.validated_data["status"],
            review_notes=serializer.validated_data.get("review_notes", ""),
        )
        return api_success(AttendanceCorrectionSerializer(updated).data, request=request)


class CsvTextRenderer(BaseRenderer):
    """Allow DRF ?format=csv content negotiation alongside JSON."""

    media_type = "text/csv"
    format = "csv"
    charset = "utf-8"

    def render(self, data, accepted_media_type=None, renderer_context=None):
        return data


class MonthlyAttendanceReportView(AttendancePortalView):
    renderer_classes = [JSONRenderer, CsvTextRenderer]
    audit_module_code = "FR-ATT"
    audit_resource_type = "AttendanceReport"
    permission_map = {
        "GET": [("FR-ATT", "report", PermissionAction.VIEW)],
    }

    @extend_schema(
        tags=["FR-ATT"],
        summary="Monthly or date-range attendance summary report (JSON or CSV)",
        parameters=[
            OpenApiParameter("month", str, description="YYYY-MM (defaults to current month)"),
            OpenApiParameter("department_id", str),
            OpenApiParameter("employee_id", str),
            OpenApiParameter("status", str, description="Filter by attendance status"),
            OpenApiParameter("date_from", str, description="YYYY-MM-DD; pair with date_to"),
            OpenApiParameter("date_to", str, description="YYYY-MM-DD; pair with date_from"),
            OpenApiParameter("format", str, description="json or csv"),
        ],
        responses={
            200: AttendanceReportSerializer,
            (200, "text/csv"): OpenApiTypes.BINARY,
        },
    )
    def get(self, request):
        month_str = (request.query_params.get("month") or "").strip()
        from_str = (request.query_params.get("date_from") or "").strip()
        to_str = (request.query_params.get("date_to") or "").strip()
        if bool(from_str) != bool(to_str):
            raise ValidationError({"date_from": "Provide both date_from and date_to."})
        if from_str and month_str:
            raise ValidationError({"month": "Use either month or a date range, not both."})
        if from_str:
            start_d = parse_date(from_str)
            end_d = parse_date(to_str)
            if start_d is None or end_d is None:
                raise ValidationError({"date_from": "Dates must be formatted as YYYY-MM-DD."})
            if end_d < start_d:
                raise ValidationError({"date_to": "End date cannot precede start date."})
        elif month_str:
            try:
                year_s, month_s = month_str.split("-")
                if not (year_s + month_s).isascii() or not (year_s + month_s).isdigit():
                    raise ValueError
                if len(year_s) != 4 or len(month_s) != 2:
                    raise ValueError
                start_d = date(int(year_s), int(month_s), 1)
            except (ValueError, TypeError) as exc:
                raise ValidationError({"month": "Month must be formatted as YYYY-MM."}) from exc
        else:
            today = timezone.now().astimezone(IST_ZONE).date()
            start_d = today.replace(day=1)

        if not from_str:
            end_d = start_d.replace(day=monthrange(start_d.year, start_d.month)[1])

        status_filter = request.query_params.get("status")
        if status_filter and status_filter not in AttendanceStatus.values:
            raise ValidationError({"status": "Unsupported attendance status."})
        if request.query_params.get("format") not in (None, "", "json", "csv"):
            raise ValidationError({"format": "Format must be json or csv."})

        grant = request.active_grant
        grant_department = getattr(grant.user_role, "department", None)
        hospital_scoped = _permission_is_hospital_scoped(request, grant)
        hospital_id = (
            grant_department.hospital_id
            if grant_department is not None
            else hospital_id_for_grant(grant)
        )
        requested_department_id = request.query_params.get("department_id")
        if grant_department is not None and not hospital_scoped:
            department_id = str(grant_department.id)
            if requested_department_id and requested_department_id != department_id:
                _get_or_404(
                    request, Department, requested_department_id, resource_name="Department"
                )
        elif requested_department_id:
            department_id = str(
                _get_or_404(
                    request, Department, requested_department_id, resource_name="Department"
                ).id
            )
        else:
            department_id = None
        employee_id = request.query_params.get("employee_id")
        if employee_id:
            employee_id = str(
                _get_or_404(request, Employee, employee_id, resource_name="Employee").id
            )
        report = build_monthly_attendance_report(
            start_date=start_d,
            end_date=end_d,
            department_id=department_id,
            employee_id=employee_id,
            status=status_filter,
            hospital_id=hospital_id,
        )
        rows = report["rows"]

        if request.query_params.get("format") == "csv":
            resp = HttpResponse(content_type="text/csv")
            resp["Content-Disposition"] = (
                f'attachment; filename="attendance_report_{start_d.strftime("%Y_%m")}.csv"'
            )
            from apps.reporting.exports import sanitize_spreadsheet_cell

            resp["Cache-Control"] = "private, no-store"
            writer = csv.writer(resp)
            writer.writerow(
                [
                    "Employee Code",
                    "Employee Name",
                    "Department",
                    "Total Days",
                    "Present",
                    "Late",
                    "Departed before shift end",
                    "Half Day",
                    "Absent",
                    "On Leave",
                    "Holiday",
                    "Week Off",
                    "On Duty",
                    "Worked Minutes",
                    "Overtime Minutes",
                    "Approved HR Leave Records",
                ]
            )
            for r in rows:
                writer.writerow(
                    [
                        sanitize_spreadsheet_cell(r["employee_code"]),
                        sanitize_spreadsheet_cell(r["employee_name"]),
                        sanitize_spreadsheet_cell(r["department_name"]),
                        r["total_days"],
                        r["present_days"],
                        r["late_days"],
                        r["early_departure_days"],
                        r["half_days"],
                        r["absent_days"],
                        r["on_leave_days"],
                        r["holiday_days"],
                        r["week_off_days"],
                        r["on_duty_days"],
                        r["total_worked_minutes"],
                        r["total_overtime_minutes"],
                        "; ".join(
                            f"{leave['leave_type']} {leave['start_date']} to {leave['end_date']} ({leave['days_count']} days)"
                            for leave in r["approved_leave_records"]
                        ),
                    ]
                )
            return resp

        return api_success(
            {
                "month": start_d.strftime("%Y-%m") if not from_str else None,
                "start_date": start_d.isoformat(),
                "end_date": end_d.isoformat(),
                "rows": rows,
                "approved_leave_records": report["approved_leave_records"],
            },
            request=request,
        )
