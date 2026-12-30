from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.views import APIView

from apps.appointments.services import get_doctor_availability
from apps.common.audit import AuditOutcome, record_audit_event
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.emr.serializers import ClinicalNoteCreateSerializer
from apps.iam.models import PermissionAction

from .permissions import (
    TEL_ADMIN_WORKSPACES,
    TEL_BOOKING_ROLES,
    TEL_BOOKING_WORKSPACES,
    TEL_CONFIG_ROLES,
    TEL_DOCTOR_ROLES,
    TEL_DOCTOR_WORKSPACE,
    TEL_PARTICIPANT_ROLES,
    TEL_PARTICIPANT_WORKSPACES,
    TEL_READ_ROLES,
    TEL_READ_WORKSPACES,
    TEL_STAFF_APPROVE_ROLES,
    TEL_STAFF_BOOKING_WORKSPACES,
    TelemedicinePortalPermission,
)
from .serializers import (
    DoctorTelemedicineConsultationDetailSerializer,
    TelemedicineBookingCreateSerializer,
    TelemedicineCancelSerializer,
    TelemedicineCompleteSerializer,
    TelemedicineConsentCaptureSerializer,
    TelemedicineConsentRecordSerializer,
    TelemedicineConsentWithdrawSerializer,
    TelemedicineConsultationSerializer,
    TelemedicineEnumSchemaCoverageSerializer,
    TelemedicineFollowUpCreateSerializer,
    TelemedicineFollowUpPlanSerializer,
    TelemedicineJoinTokenResponseSerializer,
    TelemedicinePrescriptionCreateSerializer,
    TelemedicineProviderConfigSerializer,
    TelemedicineProviderConfigUpsertSerializer,
)
from .services import (
    approve_telemedicine_booking,
    book_telemedicine_consultation,
    cancel_telemedicine_session,
    capture_telemedicine_consent,
    complete_telemedicine_session,
    create_telemedicine_prescription,
    get_telemedicine_consultation_detail,
    issue_participant_join_token,
    list_patient_telemedicine_history,
    list_provider_configs,
    list_telemedicine_consents,
    list_telemedicine_consultations_queryset,
    record_telemedicine_clinical_note,
    schedule_telemedicine_follow_up,
    start_telemedicine_session,
    upsert_provider_config,
    withdraw_telemedicine_consent,
)


class TelemedicineAvailabilityView(APIView):
    """Doctor slot availability for teleconsultations (reuses FR-APT availability engine)."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "DoctorSchedule"
    required_permissions = [("FR-TEL", "availability", PermissionAction.VIEW)]
    allowed_workspaces = TEL_READ_WORKSPACES
    allowed_role_codes = TEL_READ_ROLES

    @extend_schema(
        summary="Get teleconsultation doctor slot availability (reuses FR-APT)",
        parameters=[
            OpenApiParameter(name="doctor_id", required=True, type=str),
            OpenApiParameter(name="date", required=True, type=str),
            OpenApiParameter(name="department_id", required=False, type=str),
        ],
        responses={200: dict, 400: dict, 403: dict, 404: dict},
        tags=["Telemedicine"],
    )
    def get(self, request):
        data = get_doctor_availability(request)
        return api_success(data, request=request)


class TelemedicineProviderCollectionView(APIView):
    """List or configure hospital video provider metadata & regulatory approval status."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "TelemedicineProviderConfig"
    permission_map = {
        "GET": [("FR-TEL", "provider_config", PermissionAction.VIEW)],
        "POST": [("FR-TEL", "provider_config", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": TEL_READ_WORKSPACES,
        "POST": TEL_ADMIN_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": TEL_READ_ROLES,
        "POST": TEL_CONFIG_ROLES,
    }

    @extend_schema(
        summary="List telemedicine video provider & regulatory configs (FR-TEL)",
        parameters=[
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: TelemedicineProviderConfigSerializer(many=True), 403: dict},
        tags=["Telemedicine"],
    )
    def get(self, request):
        qs = list_provider_configs(request)
        return paginate_queryset(qs, request, TelemedicineProviderConfigSerializer)

    @extend_schema(
        summary="Configure telemedicine video provider & regulatory reference (FR-TEL)",
        request=TelemedicineProviderConfigUpsertSerializer,
        responses={
            200: TelemedicineProviderConfigSerializer,
            201: TelemedicineProviderConfigSerializer,
            400: dict,
            403: dict,
        },
        tags=["Telemedicine"],
    )
    def post(self, request):
        ser = TelemedicineProviderConfigUpsertSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        cfg, existing_or_replay = upsert_provider_config(request, ser.validated_data)
        return api_success(
            TelemedicineProviderConfigSerializer(cfg).data,
            request=request,
            status=200 if existing_or_replay else 201,
        )


class TelemedicineConsentCollectionView(APIView):
    """List or capture purpose-specific telemedicine consent via canonical FR-PAT PatientConsent."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "PatientConsent"
    permission_map = {
        "GET": [("FR-TEL", "consent", PermissionAction.VIEW)],
        "POST": [("FR-TEL", "consent", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": TEL_READ_WORKSPACES,
        "POST": TEL_BOOKING_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": TEL_READ_ROLES,
        "POST": TEL_BOOKING_ROLES,
    }

    @extend_schema(
        summary="List purpose-specific telemedicine consent records (FR-TEL / FR-PAT)",
        parameters=[
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: TelemedicineConsentRecordSerializer(many=True), 403: dict},
        tags=["Telemedicine"],
    )
    def get(self, request):
        qs = list_telemedicine_consents(request)
        return paginate_queryset(qs, request, TelemedicineConsentRecordSerializer)

    @extend_schema(
        summary="Capture granted telemedicine consent record (FR-TEL / FR-PAT)",
        request=TelemedicineConsentCaptureSerializer,
        responses={
            200: TelemedicineConsentRecordSerializer,
            201: TelemedicineConsentRecordSerializer,
            400: dict,
            403: dict,
            404: dict,
        },
        tags=["Telemedicine"],
    )
    def post(self, request):
        ser = TelemedicineConsentCaptureSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        consent, replayed = capture_telemedicine_consent(request, ser.validated_data)
        return api_success(
            TelemedicineConsentRecordSerializer(consent).data,
            request=request,
            status=200 if replayed else 201,
        )


class TelemedicineConsentWithdrawView(APIView):
    """Withdraw teleconsultation consent and revoke active participant tokens immediately."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "PatientConsent"
    required_permissions = [("FR-TEL", "consent", PermissionAction.CREATE)]
    allowed_workspaces = TEL_BOOKING_WORKSPACES
    allowed_role_codes = TEL_BOOKING_ROLES

    @extend_schema(
        summary="Withdraw telemedicine consent and revoke session tokens (FR-TEL)",
        request=TelemedicineConsentWithdrawSerializer,
        responses={200: TelemedicineConsentRecordSerializer, 400: dict, 403: dict, 404: dict},
        tags=["Telemedicine"],
    )
    def post(self, request, consent_id: str):
        ser = TelemedicineConsentWithdrawSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        consent = withdraw_telemedicine_consent(request, consent_id, ser.validated_data)
        return api_success(TelemedicineConsentRecordSerializer(consent).data, request=request)


class TelemedicineBookingCreateView(APIView):
    """Book scheduled or patient-requested teleconsultation reusing FR-APT slots."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "TelemedicineConsultation"
    required_permissions = [("FR-TEL", "booking", PermissionAction.CREATE)]
    allowed_workspaces = TEL_BOOKING_WORKSPACES
    allowed_role_codes = TEL_BOOKING_ROLES

    @extend_schema(
        summary="Book teleconsultation backed by FR-APT Appointment & PatientConsent (FR-TEL)",
        request=TelemedicineBookingCreateSerializer,
        responses={
            200: TelemedicineConsultationSerializer,
            201: TelemedicineConsultationSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Telemedicine"],
    )
    def post(self, request):
        ser = TelemedicineBookingCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        consult, replayed = book_telemedicine_consultation(request, ser.validated_data)
        return api_success(
            TelemedicineConsultationSerializer(consult).data,
            request=request,
            status=200 if replayed else 201,
        )


class TelemedicineBookingApproveView(APIView):
    """Receptionist/staff approval for portal-requested teleconsultations."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "TelemedicineConsultation"
    required_permissions = [("FR-TEL", "booking", PermissionAction.APPROVE)]
    allowed_workspaces = TEL_STAFF_BOOKING_WORKSPACES
    allowed_role_codes = TEL_STAFF_APPROVE_ROLES

    @extend_schema(
        summary="Approve requested teleconsultation booking (reception/admin only)",
        request=None,
        responses={200: TelemedicineConsultationSerializer, 403: dict, 404: dict, 409: dict},
        tags=["Telemedicine"],
    )
    def post(self, request, consultation_id: str):
        consult = approve_telemedicine_booking(request, consultation_id)
        return api_success(TelemedicineConsultationSerializer(consult).data, request=request)


class TelemedicineSessionCollectionView(APIView):
    """List scoped teleconsultation sessions."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "TelemedicineConsultation"
    required_permissions = [("FR-TEL", "session", PermissionAction.VIEW)]
    allowed_workspaces = TEL_READ_WORKSPACES
    allowed_role_codes = TEL_READ_ROLES

    @extend_schema(
        summary="List teleconsultations scoped to caller portal/department/patient (FR-TEL)",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={
            200: TelemedicineConsultationSerializer(many=True),
            403: dict,
            404: dict,
        },
        tags=["Telemedicine"],
    )
    def get(self, request):
        qs = list_telemedicine_consultations_queryset(request)
        return paginate_queryset(qs, request, TelemedicineConsultationSerializer)


class TelemedicineSessionDetailView(APIView):
    """Retrieve a single authorized teleconsultation record."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "TelemedicineConsultation"
    required_permissions = [("FR-TEL", "session", PermissionAction.VIEW)]
    allowed_workspaces = TEL_READ_WORKSPACES
    allowed_role_codes = TEL_READ_ROLES

    @extend_schema(
        summary="Get teleconsultation detail without leaking session join secrets (FR-TEL)",
        responses={200: TelemedicineConsultationSerializer, 403: dict, 404: dict},
        tags=["Telemedicine"],
    )
    def get(self, request, consultation_id: str):
        consult = get_telemedicine_consultation_detail(request, consultation_id)
        active_role_code = request.active_grant.user_role.role.code
        if active_role_code == "R-03" and consult.doctor.user_id == request.user.id:
            contact = consult.patient.mobile_primary
            record_audit_event(
                request=request,
                actor_user=request.user,
                actor_role_code=active_role_code,
                action="tel.patient_contact.viewed",
                module_code="FR-TEL",
                resource_type="Patient",
                resource_id=consult.patient_id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={"contact_available": bool(contact)},
            )
            return api_success(
                DoctorTelemedicineConsultationDetailSerializer(consult).data,
                request=request,
            )
        return api_success(TelemedicineConsultationSerializer(consult).data, request=request)


class TelemedicineSessionStartView(APIView):
    """Assigned R-03 practitioner starts live session via documented video-provider adapter."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "TelemedicineConsultation"
    required_permissions = [("FR-TEL", "session", PermissionAction.CREATE)]
    allowed_workspaces = TEL_DOCTOR_WORKSPACE
    allowed_role_codes = TEL_DOCTOR_ROLES

    @extend_schema(
        summary="Start teleconsultation session (fails closed 424 when provider/regulatory unready)",
        request=None,
        responses={
            200: TelemedicineConsultationSerializer,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
            424: dict,
        },
        tags=["Telemedicine"],
    )
    def post(self, request, consultation_id: str):
        consult = start_telemedicine_session(request, consultation_id)
        return api_success(TelemedicineConsultationSerializer(consult).data, request=request)


class TelemedicineJoinTokenView(APIView):
    """Issue short-lived scoped participant join token for authorized participants."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "TelemedicineConsultation"
    required_permissions = [("FR-TEL", "session", PermissionAction.VIEW)]
    allowed_workspaces = TEL_PARTICIPANT_WORKSPACES
    allowed_role_codes = TEL_PARTICIPANT_ROLES

    @extend_schema(
        summary="Issue short-lived participant join access token (FR-TEL)",
        request=None,
        responses={
            200: TelemedicineJoinTokenResponseSerializer,
            403: dict,
            404: dict,
            409: dict,
            424: dict,
        },
        tags=["Telemedicine"],
    )
    def post(self, request, consultation_id: str):
        payload = issue_participant_join_token(request, consultation_id)
        return api_success(
            TelemedicineJoinTokenResponseSerializer(payload).data, request=request
        )


class TelemedicineClinicalNoteView(APIView):
    """Record canonical FR-EMR clinical note anchored to active teleconsultation Encounter."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "TelemedicineConsultation"
    required_permissions = [("FR-TEL", "clinical_note", PermissionAction.CREATE)]
    allowed_workspaces = TEL_DOCTOR_WORKSPACE
    allowed_role_codes = TEL_DOCTOR_ROLES

    @extend_schema(
        summary="Record canonical EMR clinical note for teleconsultation Encounter (FR-TEL / FR-EMR)",
        request=ClinicalNoteCreateSerializer,
        responses={200: dict, 201: dict, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Telemedicine"],
    )
    def post(self, request, consultation_id: str):
        ser = ClinicalNoteCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        code, payload = record_telemedicine_clinical_note(
            request, consultation_id, ser.validated_data
        )
        return api_success(payload, request=request, status=code)


class TelemedicinePrescriptionView(APIView):
    """Create canonical FR-RX prescription anchored to active teleconsultation Encounter."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "TelemedicineConsultation"
    required_permissions = [("FR-TEL", "prescription", PermissionAction.CREATE)]
    allowed_workspaces = TEL_DOCTOR_WORKSPACE
    allowed_role_codes = TEL_DOCTOR_ROLES

    @extend_schema(
        summary="Create canonical Prescription on teleconsultation Encounter (FR-TEL / FR-RX)",
        request=TelemedicinePrescriptionCreateSerializer,
        responses={200: dict, 201: dict, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Telemedicine"],
    )
    def post(self, request, consultation_id: str):
        ser = TelemedicinePrescriptionCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        code, payload = create_telemedicine_prescription(
            request, consultation_id, ser.validated_data
        )
        return api_success(payload, request=request, status=code)


class TelemedicineSessionCompleteView(APIView):
    """Complete live teleconsultation, finalize notes, schedule optional follow-up & bill once."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "TelemedicineConsultation"
    required_permissions = [("FR-TEL", "session", PermissionAction.CREATE)]
    allowed_workspaces = TEL_DOCTOR_WORKSPACE
    allowed_role_codes = TEL_DOCTOR_ROLES

    @extend_schema(
        summary="Complete teleconsultation, finalize EMR notes & emit single billing charge (FR-TEL)",
        request=TelemedicineCompleteSerializer,
        responses={
            200: TelemedicineConsultationSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Telemedicine"],
    )
    def post(self, request, consultation_id: str):
        ser = TelemedicineCompleteSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        consult = complete_telemedicine_session(
            request, consultation_id, ser.validated_data
        )
        return api_success(TelemedicineConsultationSerializer(consult).data, request=request)


class TelemedicineSessionCancelView(APIView):
    """Cancel an unstarted teleconsultation booking & free its FR-APT doctor slot."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "TelemedicineConsultation"
    required_permissions = [("FR-TEL", "booking", PermissionAction.UPDATE)]
    allowed_workspaces = TEL_BOOKING_WORKSPACES
    allowed_role_codes = TEL_BOOKING_ROLES

    @extend_schema(
        summary="Cancel scheduled/requested teleconsultation booking (FR-TEL)",
        request=TelemedicineCancelSerializer,
        responses={200: TelemedicineConsultationSerializer, 400: dict, 403: dict, 404: dict, 409: dict},
        tags=["Telemedicine"],
    )
    def post(self, request, consultation_id: str):
        ser = TelemedicineCancelSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        consult = cancel_telemedicine_session(request, consultation_id, ser.validated_data)
        return api_success(TelemedicineConsultationSerializer(consult).data, request=request)


class TelemedicineFollowUpView(APIView):
    """Schedule canonical OPD follow-up guidance linked to the teleconsultation Encounter."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "OpdFollowUpPlan"
    required_permissions = [("FR-TEL", "follow_up", PermissionAction.CREATE)]
    allowed_workspaces = TEL_DOCTOR_WORKSPACE
    allowed_role_codes = TEL_DOCTOR_ROLES

    @extend_schema(
        summary="Schedule canonical OpdFollowUpPlan for teleconsultation (FR-TEL / FR-OPD)",
        request=TelemedicineFollowUpCreateSerializer,
        responses={
            200: TelemedicineFollowUpPlanSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Telemedicine"],
    )
    def post(self, request, consultation_id: str):
        ser = TelemedicineFollowUpCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        plan = schedule_telemedicine_follow_up(
            request, consultation_id, ser.validated_data
        )
        return api_success(TelemedicineFollowUpPlanSerializer(plan).data, request=request)


class TelemedicineHistoryView(APIView):
    """Longitudinal patient teleconsultation history."""

    permission_classes = [TelemedicinePortalPermission]
    audit_resource_type = "TelemedicineConsultation"
    required_permissions = [("FR-TEL", "session", PermissionAction.VIEW)]
    allowed_workspaces = TEL_READ_WORKSPACES
    allowed_role_codes = TEL_READ_ROLES

    @extend_schema(
        summary="List longitudinal patient teleconsultation history (FR-TEL)",
        parameters=[
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={
            200: TelemedicineConsultationSerializer(many=True),
            400: dict,
            403: dict,
            404: dict,
        },
        tags=["Telemedicine"],
    )
    def get(self, request):
        qs = list_patient_telemedicine_history(request)
        return paginate_queryset(qs, request, TelemedicineConsultationSerializer)


class TelemedicineSchemaMetaView(APIView):
    """Internal unused reference anchor; keeps enum registry deterministic."""

    permission_classes = [TelemedicinePortalPermission]
    required_permissions = [("FR-TEL", "session", PermissionAction.VIEW)]
    allowed_workspaces = TEL_ADMIN_WORKSPACES
    allowed_role_codes = TEL_CONFIG_ROLES

    @extend_schema(exclude=True, responses={200: TelemedicineEnumSchemaCoverageSerializer})
    def get(self, request):
        return api_success({}, request=request)
