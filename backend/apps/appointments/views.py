from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.patients.portal_serializers import (
    PatientPortalRescheduleDecideSerializer,
    PatientPortalRescheduleRequestSerializer,
)
from apps.patients.portal_services import decide_appointment_reschedule_request

from .models import DoctorProfile
from .permissions import AppointmentPortalPermission
from .serializers import (
    AppointmentApproveRequestSerializer,
    AppointmentBookingRequestSerializer,
    AppointmentCancelRequestSerializer,
    AppointmentDetailSerializer,
    AppointmentNoShowRequestSerializer,
    AppointmentRejectRequestSerializer,
    AppointmentReminderRequestSerializer,
    AppointmentRescheduleRequestSerializer,
    DoctorProfileCreateSerializer,
    DoctorProfileSerializer,
    DoctorProfileUpdateSerializer,
    DoctorScheduleCreateSerializer,
    DoctorScheduleSummarySerializer,
    DoctorScheduleUpdateSerializer,
    EligibleStaffUserSerializer,
    PublicDoctorDirectorySerializer,
)
from .services import (
    approve_appointment,
    book_appointment,
    cancel_appointment,
    create_doctor_profile,
    create_doctor_schedule,
    get_appointment_detail_or_404,
    get_appointment_history,
    get_doctor_availability,
    list_appointments_queryset,
    list_bookable_doctors,
    list_doctor_schedules,
    list_eligible_doctor_staff,
    mark_no_show_appointment,
    queue_appointment_reminder,
    reject_appointment,
    reschedule_appointment,
    update_doctor_profile,
    update_doctor_schedule,
)


class DoctorListView(APIView):
    """List or create active doctor profiles and weekly fixed schedules (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    permission_map = {
        "GET": [
            ("FR-APT", "appointment", PermissionAction.VIEW),
            ("FR-ADM", "master_data", PermissionAction.VIEW),
        ],
        "POST": [
            ("FR-APT", "appointment", PermissionAction.CREATE),
            ("FR-ADM", "master_data", PermissionAction.CONFIGURE),
        ],
    }
    allowed_workspaces_map = {
        "GET": ("reception", "doctor", "administration"),
        "POST": ("reception", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-05", "R-03", "R-01"),
        "POST": ("R-05", "R-01"),
    }
    audit_resource_type = "DoctorProfile"

    def get_permission_department_id(self, request):
        if request.method.upper() == "GET":
            return request.query_params.get("department_id") or None
        return None

    @extend_schema(
        summary="List bookable doctors",
        parameters=[
            OpenApiParameter(name="search", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="department_id", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="specialization_id", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="available_only", location=OpenApiParameter.QUERY, required=False, type=bool),
            OpenApiParameter(name="include_inactive_schedules", location=OpenApiParameter.QUERY, required=False, type=bool),
            OpenApiParameter(name="ordering", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="page", location=OpenApiParameter.QUERY, required=False, type=int),
            OpenApiParameter(name="page_size", location=OpenApiParameter.QUERY, required=False, type=int),
        ],
        responses={200: DoctorProfileSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Appointments"],
    )
    def get(self, request):
        queryset = list_bookable_doctors(request)
        return paginate_queryset(queryset, request, DoctorProfileSerializer)

    @extend_schema(
        summary="Create doctor profile",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=DoctorProfileCreateSerializer,
        responses={200: DoctorProfileSerializer, 201: DoctorProfileSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Appointments"],
    )
    def post(self, request):
        serializer = DoctorProfileCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = create_doctor_profile(
            request,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class DoctorEligibleStaffView(APIView):
    """List active staff accounts eligible for doctor profile assignment (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    required_permissions = [
        ("FR-APT", "appointment", PermissionAction.CREATE),
        ("FR-ADM", "master_data", PermissionAction.CONFIGURE),
    ]
    allowed_workspaces = ("reception", "administration")
    allowed_role_codes = ("R-05", "R-01")
    audit_resource_type = "DoctorProfile"

    @extend_schema(
        summary="List staff users eligible for doctor profiles",
        parameters=[
            OpenApiParameter(name="search", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="page", location=OpenApiParameter.QUERY, required=False, type=int),
            OpenApiParameter(name="page_size", location=OpenApiParameter.QUERY, required=False, type=int),
        ],
        responses={200: EligibleStaffUserSerializer(many=True), 401: dict, 403: dict},
        tags=["Appointments"],
    )
    def get(self, request):
        qs = list_eligible_doctor_staff(request)
        return paginate_queryset(qs, request, EligibleStaffUserSerializer)


class DoctorDetailPatchView(APIView):
    """Update an existing DoctorProfile (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    required_permissions = [
        ("FR-APT", "appointment", PermissionAction.UPDATE),
        ("FR-ADM", "master_data", PermissionAction.CONFIGURE),
    ]
    allowed_workspaces = ("reception", "administration")
    allowed_role_codes = ("R-05", "R-01")
    audit_resource_type = "DoctorProfile"

    @extend_schema(
        summary="Update doctor profile",
        request=DoctorProfileUpdateSerializer,
        responses={200: DoctorProfileSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Appointments"],
    )
    def patch(self, request, doctor_id: str):
        serializer = DoctorProfileUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = update_doctor_profile(request, doctor_id, serializer.validated_data)
        return api_success(payload, request=request)


class DoctorScheduleListCreateView(APIView):
    """List or create weekly OPD schedule windows for a doctor (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    permission_map = {
        "GET": [
            ("FR-APT", "appointment", PermissionAction.VIEW),
            ("FR-ADM", "master_data", PermissionAction.VIEW),
        ],
        "POST": [
            ("FR-APT", "appointment", PermissionAction.CREATE),
            ("FR-ADM", "master_data", PermissionAction.CONFIGURE),
        ],
    }
    allowed_workspaces_map = {
        "GET": ("reception", "doctor", "administration"),
        "POST": ("reception", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-05", "R-03", "R-01"),
        "POST": ("R-05", "R-01"),
    }
    audit_resource_type = "DoctorSchedule"

    @extend_schema(
        summary="List schedules for a doctor",
        parameters=[
            OpenApiParameter(name="active_only", location=OpenApiParameter.QUERY, required=False, type=bool),
            OpenApiParameter(name="page", location=OpenApiParameter.QUERY, required=False, type=int),
            OpenApiParameter(name="page_size", location=OpenApiParameter.QUERY, required=False, type=int),
        ],
        responses={200: DoctorScheduleSummarySerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["Appointments"],
    )
    def get(self, request, doctor_id: str):
        qs = list_doctor_schedules(request, doctor_id)
        return paginate_queryset(qs, request, DoctorScheduleSummarySerializer)

    @extend_schema(
        summary="Create weekly schedule window for a doctor",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=DoctorScheduleCreateSerializer,
        responses={200: DoctorScheduleSummarySerializer, 201: DoctorScheduleSummarySerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Appointments"],
    )
    def post(self, request, doctor_id: str):
        serializer = DoctorScheduleCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = create_doctor_schedule(
            request,
            doctor_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class DoctorScheduleDetailPatchView(APIView):
    """Update or deactivate an existing DoctorSchedule (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    required_permissions = [
        ("FR-APT", "appointment", PermissionAction.UPDATE),
        ("FR-ADM", "master_data", PermissionAction.CONFIGURE),
    ]
    allowed_workspaces = ("reception", "administration")
    allowed_role_codes = ("R-05", "R-01")
    audit_resource_type = "DoctorSchedule"

    @extend_schema(
        summary="Update or deactivate doctor schedule",
        request=DoctorScheduleUpdateSerializer,
        responses={200: DoctorScheduleSummarySerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Appointments"],
    )
    def patch(self, request, schedule_id: str):
        serializer = DoctorScheduleUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = update_doctor_schedule(request, schedule_id, serializer.validated_data)
        return api_success(payload, request=request)


class PublicDoctorDirectoryView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(summary="List publicly bookable doctors", responses={200: dict}, tags=["Appointments"])
    def get(self, request):
        queryset = DoctorProfile.objects.filter(is_available_for_booking=True).select_related("user", "department", "specialization")
        return paginate_queryset(queryset, request, PublicDoctorDirectorySerializer)


class AppointmentAvailabilityView(APIView):
    """Compute IST slot availability from DoctorSchedule minus active appointments (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    required_permissions = [("FR-APT", "appointment", PermissionAction.VIEW)]
    allowed_workspaces = ("reception", "doctor")
    allowed_role_codes = ("R-05", "R-03")

    def get_permission_department_id(self, request):
        return request.query_params.get("department_id") or None

    @extend_schema(
        summary="Get doctor slot availability for a date (IST)",
        parameters=[
            OpenApiParameter(name="doctor_id", location=OpenApiParameter.QUERY, required=True, type=str),
            OpenApiParameter(name="date", location=OpenApiParameter.QUERY, required=True, type=str),
            OpenApiParameter(name="department_id", location=OpenApiParameter.QUERY, required=False, type=str),
        ],
        responses={200: dict, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Appointments"],
    )
    def get(self, request):
        payload = get_doctor_availability(request)
        return api_success(payload, request=request)


class AppointmentCollectionView(APIView):
    """List appointments and book scheduled or walk-in appointments (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    permission_map = {
        "GET": [("FR-APT", "appointment", PermissionAction.VIEW)],
        "POST": [("FR-APT", "appointment", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": ("reception", "doctor"),
        "POST": ("reception",),
    }
    allowed_role_codes_map = {
        "GET": ("R-05", "R-03"),
        "POST": ("R-05",),
    }

    def get_permission_department_id(self, request):
        if request.method.upper() == "GET":
            active_grant = getattr(request.auth, "active_grant", None)
            if (
                active_grant is not None
                and active_grant.user_role.role.code == "R-03"
            ):
                return (
                    DoctorProfile.objects.filter(user_id=request.user.id)
                    .values_list("department_id", flat=True)
                    .first()
                )
            return request.query_params.get("department_id") or None
        return None

    @extend_schema(
        summary="List and filter appointments",
        parameters=[
            OpenApiParameter(name="date", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="doctor_id", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="department_id", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="patient_id", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="status", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="search", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="ordering", location=OpenApiParameter.QUERY, required=False, type=str),
            OpenApiParameter(name="page", location=OpenApiParameter.QUERY, required=False, type=int),
            OpenApiParameter(name="page_size", location=OpenApiParameter.QUERY, required=False, type=int),
        ],
        responses={200: AppointmentDetailSerializer(many=True), 400: dict, 401: dict, 403: dict},
        tags=["Appointments"],
    )
    def get(self, request):
        queryset = list_appointments_queryset(request)
        return paginate_queryset(queryset, request, AppointmentDetailSerializer)

    @extend_schema(
        summary="Book scheduled or walk-in appointment",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=AppointmentBookingRequestSerializer,
        responses={
            200: AppointmentDetailSerializer,
            201: AppointmentDetailSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Appointments"],
    )
    def post(self, request):
        serializer = AppointmentBookingRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = book_appointment(
            request,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class AppointmentDetailView(APIView):
    """Retrieve single appointment details (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    required_permissions = [("FR-APT", "appointment", PermissionAction.VIEW)]
    allowed_workspaces = ("reception", "doctor")
    allowed_role_codes = ("R-05", "R-03")

    def get_permission_department_id(self, request):
        grant = getattr(request.auth, "active_grant", None)
        if grant is not None and grant.user_role.role.code == "R-03":
            return DoctorProfile.objects.filter(user_id=request.user.id).values_list("department_id", flat=True).first()
        return None

    @extend_schema(
        summary="Retrieve appointment detail",
        responses={200: AppointmentDetailSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Appointments"],
    )
    def get(self, request, appointment_id: str):
        appt = get_appointment_detail_or_404(request, appointment_id)
        return api_success(AppointmentDetailSerializer(appt).data, request=request)


class AppointmentRescheduleView(APIView):
    """Atomically reschedule a requested or confirmed appointment (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    required_permissions = [("FR-APT", "appointment", PermissionAction.UPDATE)]
    allowed_workspaces = ("reception",)
    allowed_role_codes = ("R-05",)

    @extend_schema(
        summary="Reschedule appointment atomically",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=AppointmentRescheduleRequestSerializer,
        responses={200: AppointmentDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Appointments"],
    )
    def post(self, request, appointment_id: str):
        serializer = AppointmentRescheduleRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = reschedule_appointment(
            request,
            appointment_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class AppointmentCancelView(APIView):
    """Cancel an appointment with mandatory reason and idempotency key (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    required_permissions = [("FR-APT", "appointment", PermissionAction.CANCEL)]
    allowed_workspaces = ("reception",)
    allowed_role_codes = ("R-05",)

    @extend_schema(
        summary="Cancel appointment and release slot",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=AppointmentCancelRequestSerializer,
        responses={200: AppointmentDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Appointments"],
    )
    def post(self, request, appointment_id: str):
        serializer = AppointmentCancelRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = cancel_appointment(
            request,
            appointment_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class AppointmentApproveView(APIView):
    """Approve a pending patient appointment request into confirmed state (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    required_permissions = [("FR-APT", "appointment", PermissionAction.UPDATE)]
    allowed_workspaces = ("reception",)
    allowed_role_codes = ("R-05",)

    @extend_schema(
        summary="Approve pending patient appointment request",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=AppointmentApproveRequestSerializer,
        responses={200: AppointmentDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Appointments"],
    )
    def post(self, request, appointment_id: str):
        serializer = AppointmentApproveRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = approve_appointment(
            request,
            appointment_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class AppointmentRejectView(APIView):
    """Reject a pending patient appointment request with mandatory reason (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    required_permissions = [("FR-APT", "appointment", PermissionAction.CANCEL)]
    allowed_workspaces = ("reception",)
    allowed_role_codes = ("R-05",)

    @extend_schema(
        summary="Reject pending patient appointment request",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=AppointmentRejectRequestSerializer,
        responses={200: AppointmentDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Appointments"],
    )
    def post(self, request, appointment_id: str):
        serializer = AppointmentRejectRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = reject_appointment(
            request,
            appointment_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class AppointmentNoShowView(APIView):
    """Mark a confirmed appointment as no_show and release active slot (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    required_permissions = [("FR-APT", "appointment", PermissionAction.UPDATE)]
    allowed_workspaces = ("reception",)
    allowed_role_codes = ("R-05",)

    @extend_schema(
        summary="Mark confirmed appointment as no-show",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=AppointmentNoShowRequestSerializer,
        responses={200: AppointmentDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Appointments"],
    )
    def post(self, request, appointment_id: str):
        serializer = AppointmentNoShowRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = mark_no_show_appointment(
            request,
            appointment_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class AppointmentReminderView(APIView):
    """Queue an appointment reminder notification via COM IntegrationOutbox (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    required_permissions = [("FR-APT", "appointment", PermissionAction.UPDATE)]
    allowed_workspaces = ("reception",)
    allowed_role_codes = ("R-05",)

    @extend_schema(
        summary="Queue appointment reminder notification",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=AppointmentReminderRequestSerializer,
        responses={200: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Appointments"],
    )
    def post(self, request, appointment_id: str):
        serializer = AppointmentReminderRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = queue_appointment_reminder(
            request,
            appointment_id,
            serializer.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(result.payload, request=request, status=result.status_code)


class AppointmentHistoryView(APIView):
    """Retrieve auditable status transition history for an appointment (`FR-APT`)."""

    permission_classes = [AppointmentPortalPermission]
    required_permissions = [("FR-APT", "appointment", PermissionAction.VIEW)]
    allowed_workspaces = ("reception", "doctor")
    allowed_role_codes = ("R-05", "R-03")

    @extend_schema(
        summary="Get appointment audit history",
        responses={200: dict, 401: dict, 403: dict, 404: dict},
        tags=["Appointments"],
    )
    def get(self, request, appointment_id: str):
        payload = get_appointment_history(request, appointment_id)
        return api_success(payload, request=request)


class AppointmentRescheduleRequestDecideView(APIView):
    """Approve or reject a patient-initiated reschedule request as Receptionist (`FR-APT` / `FR-POR`)."""

    permission_classes = [AppointmentPortalPermission]
    required_permissions = [("FR-APT", "appointment", PermissionAction.APPROVE)]
    allowed_workspaces = ("reception", "administration")
    allowed_role_codes = ("R-05", "R-01")

    @extend_schema(
        summary="Approve or reject a pending patient appointment reschedule request",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=PatientPortalRescheduleDecideSerializer,
        responses={
            200: PatientPortalRescheduleRequestSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Appointments"],
    )
    def post(self, request, request_id: str):
        ser = PatientPortalRescheduleDecideSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        resched_req, _ = decide_appointment_reschedule_request(
            request, request_id, validated_data=ser.validated_data
        )
        return api_success(
            PatientPortalRescheduleRequestSerializer(resched_req).data,
            request=request,
        )
