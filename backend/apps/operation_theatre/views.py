from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.views import APIView

from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction

from .permissions import OtPortalPermission
from .serializers import (
    OtAnaesthesiaCreateSerializer,
    OtAnaesthesiaRecordSerializer,
    OtBillingTraceSerializer,
    OtCancelSerializer,
    OtChargePostSerializer,
    OtCompleteProcedureSerializer,
    OtConsentVerifySerializer,
    OtConsumableConsumeSerializer,
    OtConsumableUsageSerializer,
    OtOperativeNoteCreateSerializer,
    OtOperativeNoteSerializer,
    OtPostopRecoverySerializer,
    OtPreopAssessmentCreateSerializer,
    OtPreopAssessmentSerializer,
    OtRecoveryCreateSerializer,
    OtRecoveryDischargeSerializer,
    OtRescheduleSerializer,
    OtRoomCreateSerializer,
    OtRoomSerializer,
    OtRoomStatusHistorySerializer,
    OtRoomUpdateSerializer,
    OtSafetyChecklistSerializer,
    OtSafetyChecklistUpdateSerializer,
    OtSterileBatchValidationSerializer,
    OtSterileBatchVerifySerializer,
    OtSurgeryCreateSerializer,
    OtSurgeryDetailSerializer,
    OtSurgeryReassignSerializer,
    OtSurgerySerializer,
)
from .services import (
    cancel_surgery,
    check_ot_availability,
    complete_surgery,
    consume_ot_consumable,
    create_operative_note,
    create_ot_room,
    discharge_from_recovery,
    get_authorized_ot_surgery,
    get_ot_room,
    get_ot_utilization_report,
    list_ot_room_status_history_queryset,
    list_ot_rooms_queryset,
    list_ot_surgeries_queryset,
    mark_ot_room_cleaned,
    post_ot_charge,
    reassign_surgery,
    record_anaesthesia,
    record_postop_recovery,
    record_preop_assessment,
    reschedule_surgery,
    schedule_surgery,
    start_surgery,
    update_ot_room,
    update_safety_checklist,
    verify_sterile_batch_for_surgery,
    verify_surgical_consent,
)

OT_READ_WORKSPACES = (
    "operation-theatre",
    "doctor",
    "ipd",
    "nursing",
    "administration",
    "management",
    "billing",
)


class OtRoomCollectionView(APIView):
    """List or configure Operating Theatre rooms."""

    permission_classes = [OtPortalPermission]
    permission_map = {
        "GET": [("FR-OT", "room", PermissionAction.VIEW)],
        "POST": [("FR-OT", "room", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": OT_READ_WORKSPACES,
        "POST": ("operation-theatre", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-10", "R-15"),
        "POST": ("R-01",),
    }

    @extend_schema(
        summary="List Operating Theatre rooms with cleaning/status filters",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="room_type", required=False, type=str),
            OpenApiParameter(name="is_active", required=False, type=bool),
        ],
        responses={200: OtRoomSerializer(many=True), 401: dict, 403: dict},
        tags=["Operation Theatre"],
    )
    def get(self, request):
        qs = list_ot_rooms_queryset(request)
        return paginate_queryset(qs, request, OtRoomSerializer)

    @extend_schema(
        summary="Create Operating Theatre room (R-01)",
        request=OtRoomCreateSerializer,
        responses={201: OtRoomSerializer, 400: dict, 401: dict, 403: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request):
        ser = OtRoomCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(create_ot_room(request, ser.validated_data), request=request, status=201)


class OtRoomDetailView(APIView):
    """Retrieve or update OT room metadata or operational status."""

    def get_permission_department_id(self, request):
        from apps.iam.permissions import record_permission_department

        from .models import OtRoom

        return record_permission_department(request, OtRoom, self.kwargs.get("room_id"))

    permission_classes = [OtPortalPermission]
    permission_map = {
        "GET": [("FR-OT", "room", PermissionAction.VIEW)],
        "PATCH": [("FR-OT", "room", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": OT_READ_WORKSPACES,
        "PATCH": ("operation-theatre", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-10", "R-15"),
        "PATCH": ("R-01", "R-04"),
    }

    @extend_schema(
        summary="Get Operating Theatre room detail",
        responses={200: OtRoomSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Operation Theatre"],
    )
    def get(self, request, room_id):
        return api_success(get_ot_room(request, str(room_id)), request=request)

    @extend_schema(
        summary="Update OT room configuration or status",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=False,
                type=str,
            )
        ],
        request=OtRoomUpdateSerializer,
        responses={200: OtRoomSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def patch(self, request, room_id):
        ser = OtRoomUpdateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            update_ot_room(
                request,
                str(room_id),
                ser.validated_data,
                raw_idempotency_key=request.headers.get("Idempotency-Key"),
            ),
            request=request,
        )


class OtRoomMarkCleanedView(APIView):
    """Mark an OT room cleaned and certified ready for next surgical procedure."""

    def get_permission_department_id(self, request):
        from apps.iam.permissions import record_permission_department

        from .models import OtRoom

        return record_permission_department(request, OtRoom, self.kwargs.get("room_id"))

    permission_classes = [OtPortalPermission]
    permission_map = {"POST": [("FR-OT", "room", PermissionAction.UPDATE)]}
    allowed_workspaces_map = {"POST": ("operation-theatre", "nursing", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-04")}

    @extend_schema(
        summary="Mark OT room cleaned and available (R-01 / R-04)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=False,
                type=str,
            )
        ],
        request=None,
        responses={200: OtRoomSerializer, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, room_id):
        return api_success(
            mark_ot_room_cleaned(
                request,
                str(room_id),
                raw_idempotency_key=request.headers.get("Idempotency-Key"),
            ),
            request=request,
        )


class OtRoomHistoryView(APIView):
    """List immutable persisted operational status history for an OT room."""

    permission_classes = [OtPortalPermission]
    permission_map = {"GET": [("FR-OT", "room", PermissionAction.VIEW)]}
    allowed_workspaces_map = {"GET": OT_READ_WORKSPACES}
    allowed_role_codes_map = {"GET": ("R-01", "R-02", "R-03", "R-04", "R-10", "R-15")}

    @extend_schema(
        summary="List OT room status transition history",
        parameters=[
            OpenApiParameter(name="date_from", required=False, type=str),
            OpenApiParameter(name="date_to", required=False, type=str),
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: OtRoomStatusHistorySerializer(many=True), 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Operation Theatre"],
    )
    def get(self, request, room_id):
        qs = list_ot_room_status_history_queryset(request, room_id_raw=str(room_id))
        return paginate_queryset(qs, request, OtRoomStatusHistorySerializer)


class OtRoomHistoryCollectionView(APIView):
    """List immutable OT room status transition history across authorized rooms."""

    permission_classes = [OtPortalPermission]
    permission_map = {"GET": [("FR-OT", "room", PermissionAction.VIEW)]}
    allowed_workspaces_map = {"GET": OT_READ_WORKSPACES}
    allowed_role_codes_map = {"GET": ("R-01", "R-02", "R-03", "R-04", "R-10", "R-15")}

    @extend_schema(
        summary="List OT room status transition history collection",
        parameters=[
            OpenApiParameter(name="ot_room_id", required=False, type=str),
            OpenApiParameter(name="date_from", required=False, type=str),
            OpenApiParameter(name="date_to", required=False, type=str),
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: OtRoomStatusHistorySerializer(many=True), 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Operation Theatre"],
    )
    def get(self, request):
        qs = list_ot_room_status_history_queryset(request)
        return paginate_queryset(qs, request, OtRoomStatusHistorySerializer)


class OtAvailabilityView(APIView):
    """Check OT room & primary surgeon/anaesthetist schedule conflicts before booking."""

    def get_permission_department_id(self, request):
        from apps.iam.permissions import assigned_list_department

        return assigned_list_department(request)

    permission_classes = [OtPortalPermission]
    permission_map = {"GET": [("FR-OT", "surgery", PermissionAction.VIEW)]}
    allowed_workspaces_map = {"GET": OT_READ_WORKSPACES}
    allowed_role_codes_map = {"GET": ("R-01", "R-02", "R-03", "R-04", "R-15")}

    @extend_schema(
        summary="Check OT room and surgeon availability over [start_at, end_at)",
        parameters=[
            OpenApiParameter(name="start_at", required=True, type=str),
            OpenApiParameter(name="end_at", required=True, type=str),
            OpenApiParameter(name="ot_room_id", required=False, type=str),
            OpenApiParameter(name="doctor_id", required=False, type=str),
        ],
        responses={200: dict, 400: dict, 401: dict, 403: dict},
        tags=["Operation Theatre"],
    )
    def get(self, request):
        return api_success(check_ot_availability(request), request=request)


class OtSurgeryCollectionView(APIView):
    """List OT surgery worklist or schedule a new surgery with conflict protection."""

    def get_permission_department_id(self, request):
        from apps.iam.permissions import record_permission_department

        from .models import OtRoom

        if request.method in ("GET", "HEAD"):
            from apps.iam.permissions import assigned_list_department

            return assigned_list_department(request)
        if request.method == "POST" and hasattr(request.data, "get"):
            return record_permission_department(request, OtRoom, request.data.get("ot_room_id"))
        return None

    permission_classes = [OtPortalPermission]
    permission_map = {
        "GET": [("FR-OT", "surgery", PermissionAction.VIEW)],
        "POST": [("FR-OT", "surgery", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": OT_READ_WORKSPACES,
        "POST": ("operation-theatre", "doctor", "ipd", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-10", "R-15"),
        "POST": ("R-01", "R-03"),
    }

    @extend_schema(
        summary="List OT surgeries / worklist with filters",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="urgency", required=False, type=str),
            OpenApiParameter(name="ot_room_id", required=False, type=str),
            OpenApiParameter(name="surgeon_id", required=False, type=str),
            OpenApiParameter(name="department_id", required=False, type=str),
            OpenApiParameter(name="date_from", required=False, type=str),
            OpenApiParameter(name="date_to", required=False, type=str),
            OpenApiParameter(name="search", required=False, type=str),
        ],
        responses={200: OtSurgerySerializer(many=True), 401: dict, 403: dict},
        tags=["Operation Theatre"],
    )
    def get(self, request):
        qs = list_ot_surgeries_queryset(request)
        return paginate_queryset(qs, request, OtSurgerySerializer)

    @extend_schema(
        summary="Schedule OT surgery with DB room & surgeon conflict prevention",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=OtSurgeryCreateSerializer,
        responses={
            200: OtSurgeryDetailSerializer,
            201: OtSurgeryDetailSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Operation Theatre"],
    )
    def post(self, request):
        ser = OtSurgeryCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        status_code, data = schedule_surgery(
            request,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(data, request=request, status=status_code)


class _ScopedSurgeryView(APIView):
    def get_permission_department_id(self, request):
        from apps.iam.permissions import record_permission_department

        from .models import OtSurgery

        return record_permission_department(request, OtSurgery, self.kwargs.get("surgery_id"))


class OtSurgeryDetailView(_ScopedSurgeryView):
    """Retrieve complete OT surgical case details."""

    permission_classes = [OtPortalPermission]
    permission_map = {"GET": [("FR-OT", "surgery", PermissionAction.VIEW)]}
    allowed_workspaces_map = {"GET": OT_READ_WORKSPACES}
    allowed_role_codes_map = {"GET": ("R-01", "R-02", "R-03", "R-04", "R-10", "R-15")}

    @extend_schema(
        summary="Get full OT surgery detail",
        responses={200: OtSurgeryDetailSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Operation Theatre"],
    )
    def get(self, request, surgery_id):
        _ctx, surgery = get_authorized_ot_surgery(
            request,
            str(surgery_id),
            required_permissions=[("FR-OT", "surgery", PermissionAction.VIEW)],
        )
        return api_success(OtSurgeryDetailSerializer(surgery).data, request=request)


class OtSurgeryVerifyConsentView(_ScopedSurgeryView):
    """Verify valid, non-withdrawn PatientConsent for surgical procedure."""

    permission_classes = [OtPortalPermission]
    permission_map = {"POST": [("FR-OT", "consent", PermissionAction.APPROVE)]}
    allowed_workspaces_map = {"POST": ("operation-theatre", "doctor", "nursing", "ipd", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03", "R-04")}

    @extend_schema(
        summary="Verify surgical PatientConsent",
        request=OtConsentVerifySerializer,
        responses={200: OtSurgeryDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtConsentVerifySerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            verify_surgical_consent(request, str(surgery_id), ser.validated_data),
            request=request,
        )


class OtPreopAssessmentView(_ScopedSurgeryView):
    """Retrieve or record pre-operative fitness & allergy assessment."""

    permission_classes = [OtPortalPermission]
    permission_map = {
        "GET": [("FR-OT", "preop", PermissionAction.VIEW)],
        "POST": [("FR-OT", "preop", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": OT_READ_WORKSPACES,
        "POST": ("operation-theatre", "doctor", "nursing", "ipd", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-15"),
        "POST": ("R-01", "R-03", "R-04"),
    }

    @extend_schema(
        summary="Get pre-operative assessment",
        responses={200: OtPreopAssessmentSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Operation Theatre"],
    )
    def get(self, request, surgery_id):
        _ctx, surgery = get_authorized_ot_surgery(
            request,
            str(surgery_id),
            required_permissions=[("FR-OT", "preop", PermissionAction.VIEW)],
        )
        preop = getattr(surgery, "preop_assessment", None)
        return api_success(
            OtPreopAssessmentSerializer(preop).data if preop else None,
            request=request,
        )

    @extend_schema(
        summary="Record pre-operative assessment with EMR allergy snapshot",
        request=OtPreopAssessmentCreateSerializer,
        responses={201: OtPreopAssessmentSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtPreopAssessmentCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            record_preop_assessment(request, str(surgery_id), ser.validated_data),
            request=request,
            status=201,
        )


class OtSterileBatchVerifyView(_ScopedSurgeryView):
    """Validate CSSD sterile instrument batch (fails closed without approved contract)."""

    permission_classes = [OtPortalPermission]
    permission_map = {"POST": [("FR-OT", "sterile_batch", PermissionAction.APPROVE)]}
    allowed_workspaces_map = {"POST": ("operation-theatre", "nursing", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03", "R-04")}

    @extend_schema(
        summary="Verify CSSD sterile batch for OT surgery (fail-closed)",
        request=OtSterileBatchVerifySerializer,
        responses={201: OtSterileBatchValidationSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 424: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtSterileBatchVerifySerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            verify_sterile_batch_for_surgery(request, str(surgery_id), ser.validated_data),
            request=request,
            status=201,
        )


class OtSafetyChecklistView(_ScopedSurgeryView):
    """Retrieve or update WHO Surgical Safety Checklist (Sign-In, Time-Out, Sign-Out)."""

    permission_classes = [OtPortalPermission]
    permission_map = {
        "GET": [("FR-OT", "checklist", PermissionAction.VIEW)],
        "POST": [("FR-OT", "checklist", PermissionAction.UPDATE)],
    }
    allowed_workspaces_map = {
        "GET": OT_READ_WORKSPACES,
        "POST": ("operation-theatre", "doctor", "nursing", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-15"),
        "POST": ("R-01", "R-03", "R-04"),
    }

    @extend_schema(
        summary="Get WHO Surgical Safety Checklist",
        responses={200: OtSafetyChecklistSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Operation Theatre"],
    )
    def get(self, request, surgery_id):
        _ctx, surgery = get_authorized_ot_surgery(
            request,
            str(surgery_id),
            required_permissions=[("FR-OT", "checklist", PermissionAction.VIEW)],
        )
        checklist = getattr(surgery, "safety_checklist", None)
        return api_success(
            OtSafetyChecklistSerializer(checklist).data if checklist else None,
            request=request,
        )

    @extend_schema(
        summary="Record WHO Surgical Safety Checklist phase (Sign-In, Time-Out, Sign-Out)",
        request=OtSafetyChecklistUpdateSerializer,
        responses={200: OtSafetyChecklistSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtSafetyChecklistUpdateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            update_safety_checklist(request, str(surgery_id), ser.validated_data),
            request=request,
        )


class OtSurgeryStartView(_ScopedSurgeryView):
    """Start surgery and transition OT room to IN_USE after passing all mandatory safety gates."""

    permission_classes = [OtPortalPermission]
    permission_map = {"POST": [("FR-OT", "surgery", PermissionAction.UPDATE)]}
    allowed_workspaces_map = {"POST": ("operation-theatre", "doctor", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03")}

    @extend_schema(
        summary="Start OT surgery (enforces consent, fitness, CSSD sterile batch & WHO Sign-In/Time-Out)",
        request=None,
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        responses={200: OtSurgeryDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        status_code, data = start_surgery(
            request,
            str(surgery_id),
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(data, request=request, status=status_code)


class OtAnaesthesiaView(_ScopedSurgeryView):
    """Retrieve or record intraoperative anaesthesia record (R-03 / R-01)."""

    permission_classes = [OtPortalPermission]
    permission_map = {
        "GET": [("FR-OT", "anaesthesia", PermissionAction.VIEW)],
        "POST": [("FR-OT", "anaesthesia", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": OT_READ_WORKSPACES,
        "POST": ("operation-theatre", "doctor", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-15"),
        "POST": ("R-01", "R-03"),
    }

    @extend_schema(
        summary="Get OT anaesthesia record",
        responses={200: OtAnaesthesiaRecordSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Operation Theatre"],
    )
    def get(self, request, surgery_id):
        _ctx, surgery = get_authorized_ot_surgery(
            request,
            str(surgery_id),
            required_permissions=[("FR-OT", "anaesthesia", PermissionAction.VIEW)],
        )
        rec = getattr(surgery, "anaesthesia_record", None)
        return api_success(
            OtAnaesthesiaRecordSerializer(rec).data if rec else None, request=request
        )

    @extend_schema(
        summary="Record intraoperative anaesthesia (R-03 / R-01)",
        request=OtAnaesthesiaCreateSerializer,
        responses={201: OtAnaesthesiaRecordSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtAnaesthesiaCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            record_anaesthesia(request, str(surgery_id), ser.validated_data),
            request=request,
            status=201,
        )


class OtOperativeNoteView(_ScopedSurgeryView):
    """Retrieve or author finalized operative note synced to EMR and IPD."""

    permission_classes = [OtPortalPermission]
    permission_map = {
        "GET": [("FR-OT", "operative_note", PermissionAction.VIEW)],
        "POST": [("FR-OT", "operative_note", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": OT_READ_WORKSPACES,
        "POST": ("operation-theatre", "doctor", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-15"),
        "POST": ("R-01", "R-03"),
    }

    @extend_schema(
        summary="Get operative note",
        responses={200: OtOperativeNoteSerializer, 401: dict, 403: dict, 404: dict},
        tags=["Operation Theatre"],
    )
    def get(self, request, surgery_id):
        _ctx, surgery = get_authorized_ot_surgery(
            request,
            str(surgery_id),
            required_permissions=[("FR-OT", "operative_note", PermissionAction.VIEW)],
        )
        note = getattr(surgery, "operative_note", None)
        return api_success(OtOperativeNoteSerializer(note).data if note else None, request=request)

    @extend_schema(
        summary="Author operative note synced to EMR ClinicalNote and IPD progress notes",
        request=OtOperativeNoteCreateSerializer,
        responses={201: OtOperativeNoteSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtOperativeNoteCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            create_operative_note(request, str(surgery_id), ser.validated_data),
            request=request,
            status=201,
        )


class OtConsumableView(_ScopedSurgeryView):
    """Record inventory-verified surgical consumable usage."""

    permission_classes = [OtPortalPermission]
    permission_map = {"POST": [("FR-OT", "consumable", PermissionAction.CREATE)]}
    allowed_workspaces_map = {"POST": ("operation-theatre", "nursing", "doctor", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03", "R-04")}

    @extend_schema(
        summary="Record inventory-contract verified surgical consumable usage",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key", location=OpenApiParameter.HEADER, required=True, type=str
            )
        ],
        request=OtConsumableConsumeSerializer,
        responses={201: OtConsumableUsageSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 424: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtConsumableConsumeSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            consume_ot_consumable(request, str(surgery_id), ser.validated_data),
            request=request,
            status=201,
        )


class OtChargeView(_ScopedSurgeryView):
    """Idempotently post approved OT service/procedure billing charge."""

    permission_classes = [OtPortalPermission]
    permission_map = {"POST": [("FR-OT", "charge", PermissionAction.CREATE)]}
    allowed_workspaces_map = {"POST": ("operation-theatre", "billing", "doctor", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03", "R-10")}

    @extend_schema(
        summary="Idempotently post OT billing charge via approved ServiceCatalog & Tariff",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=OtChargePostSerializer,
        responses={200: OtBillingTraceSerializer, 201: OtBillingTraceSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 422: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtChargePostSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        status_code, data = post_ot_charge(
            request,
            str(surgery_id),
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(data, request=request, status=status_code)


class OtSurgeryCompleteView(_ScopedSurgeryView):
    """Complete OT procedure after WHO Sign-Out, mark OT room cleaning_required, and move to PACU."""

    permission_classes = [OtPortalPermission]
    permission_map = {"POST": [("FR-OT", "surgery", PermissionAction.UPDATE)]}
    allowed_workspaces_map = {"POST": ("operation-theatre", "doctor", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03")}

    @extend_schema(
        summary="Complete surgery into PACU recovery (requires WHO Sign-Out)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=OtCompleteProcedureSerializer,
        responses={200: OtSurgeryDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtCompleteProcedureSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        status_code, data = complete_surgery(
            request,
            str(surgery_id),
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(data, request=request, status=status_code)


class OtRecoveryView(_ScopedSurgeryView):
    """Retrieve or update Post-Anaesthesia Care Unit (PACU) recovery monitoring."""

    permission_classes = [OtPortalPermission]
    permission_map = {
        "GET": [("FR-OT", "recovery", PermissionAction.VIEW)],
        "POST": [("FR-OT", "recovery", PermissionAction.UPDATE)],
    }
    allowed_workspaces_map = {
        "GET": OT_READ_WORKSPACES,
        "POST": ("operation-theatre", "nursing", "doctor", "administration"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-15"),
        "POST": ("R-01", "R-03", "R-04"),
    }

    @extend_schema(
        summary="Get PACU postoperative recovery record",
        responses={200: OtPostopRecoverySerializer, 401: dict, 403: dict, 404: dict},
        tags=["Operation Theatre"],
    )
    def get(self, request, surgery_id):
        _ctx, surgery = get_authorized_ot_surgery(
            request,
            str(surgery_id),
            required_permissions=[("FR-OT", "recovery", PermissionAction.VIEW)],
        )
        rec = getattr(surgery, "postop_recovery", None)
        return api_success(
            OtPostopRecoverySerializer(rec).data if rec else None, request=request
        )

    @extend_schema(
        summary="Record/update PACU recovery monitoring (Aldrete, pain score, bleeding)",
        request=OtRecoveryCreateSerializer,
        responses={200: OtPostopRecoverySerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtRecoveryCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            record_postop_recovery(request, str(surgery_id), ser.validated_data),
            request=request,
        )


class OtRecoveryDischargeView(_ScopedSurgeryView):
    """Discharge patient from PACU recovery to IPD ward / day-care (ICU handoff deferred)."""

    permission_classes = [OtPortalPermission]
    permission_map = {"POST": [("FR-OT", "recovery", PermissionAction.RELEASE)]}
    allowed_workspaces_map = {"POST": ("operation-theatre", "doctor", "ipd", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03")}

    @extend_schema(
        summary="Discharge patient from PACU recovery",
        request=OtRecoveryDischargeSerializer,
        responses={200: OtSurgeryDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 424: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtRecoveryDischargeSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        return api_success(
            discharge_from_recovery(request, str(surgery_id), ser.validated_data),
            request=request,
        )


class OtSurgeryCancelView(_ScopedSurgeryView):
    """Cancel a scheduled/pre-op surgery and free the theatre/surgeon exclusion slot."""

    permission_classes = [OtPortalPermission]
    permission_map = {"POST": [("FR-OT", "surgery", PermissionAction.CANCEL)]}
    allowed_workspaces_map = {"POST": ("operation-theatre", "doctor", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03")}

    @extend_schema(
        summary="Cancel OT surgery",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=OtCancelSerializer,
        responses={200: OtSurgeryDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtCancelSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        status_code, data = cancel_surgery(
            request,
            str(surgery_id),
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(data, request=request, status=status_code)


class OtSurgeryRescheduleView(_ScopedSurgeryView):
    """Reschedule OT surgery room/time with PostgreSQL conflict validation."""

    permission_classes = [OtPortalPermission]
    permission_map = {"POST": [("FR-OT", "surgery", PermissionAction.UPDATE)]}
    allowed_workspaces_map = {"POST": ("operation-theatre", "doctor", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03")}

    @extend_schema(
        summary="Reschedule OT surgery",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=OtRescheduleSerializer,
        responses={200: OtSurgeryDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtRescheduleSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        status_code, data = reschedule_surgery(
            request,
            str(surgery_id),
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(data, request=request, status=status_code)


class OtSurgeryReassignView(_ScopedSurgeryView):
    """Reassign primary surgeon, anaesthetist, or OT team members with conflict validation."""

    permission_classes = [OtPortalPermission]
    permission_map = {"POST": [("FR-OT", "surgery", PermissionAction.UPDATE)]}
    allowed_workspaces_map = {"POST": ("operation-theatre", "doctor", "administration")}
    allowed_role_codes_map = {"POST": ("R-01", "R-03")}

    @extend_schema(
        summary="Reassign OT surgical team (primary surgeon, anaesthetist, team members)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=OtSurgeryReassignSerializer,
        responses={200: OtSurgeryDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Operation Theatre"],
    )
    def post(self, request, surgery_id):
        ser = OtSurgeryReassignSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        status_code, data = reassign_surgery(
            request,
            str(surgery_id),
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(data, request=request, status=status_code)


class OtUtilizationReportView(APIView):
    """Aggregate persisted OT room and surgery utilization metrics."""

    permission_classes = [OtPortalPermission]
    permission_map = {"GET": [("FR-OT", "surgery", PermissionAction.VIEW)]}
    allowed_workspaces_map = {"GET": OT_READ_WORKSPACES}
    allowed_role_codes_map = {"GET": ("R-01", "R-02", "R-03", "R-04", "R-15")}

    @extend_schema(
        summary="Get Operation Theatre utilization report by room and date range",
        parameters=[
            OpenApiParameter(name="date_from", required=False, type=str),
            OpenApiParameter(name="date_to", required=False, type=str),
            OpenApiParameter(name="ot_room_id", required=False, type=str),
            OpenApiParameter(name="department_id", required=False, type=str),
        ],
        responses={200: dict, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Operation Theatre"],
    )
    def get(self, request):
        return api_success(get_ot_utilization_report(request), request=request)
