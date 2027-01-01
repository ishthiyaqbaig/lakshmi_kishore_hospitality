from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.views import APIView

from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction

from .permissions import BedPortalPermission
from .serializers import (
    BedAllocationSerializer,
    BedAssignRequestSerializer,
    BedCreateSerializer,
    BedOccupancyBoardSerializer,
    BedPatchSerializer,
    BedReleaseRequestSerializer,
    BedSerializer,
    BedStatusTransitionSerializer,
    BedTransferHistorySerializer,
    BedTransferRequestSerializer,
    RoomCreateSerializer,
    RoomPatchSerializer,
    RoomSerializer,
    WardCreateSerializer,
    WardPatchSerializer,
    WardSerializer,
)
from .services import (
    cancel_bed_reservation,
    create_bed,
    create_room,
    create_ward,
    get_occupancy_board,
    list_bed_history,
    list_pending_admission_handoffs,
    list_rooms,
    list_wards,
    release_bed,
    reserve_or_allocate_bed,
    transfer_bed,
    transition_bed_status,
    update_bed,
    update_room,
    update_ward,
)


class BedOccupancyBoardView(APIView):
    """Ward/Room/Bed occupancy board (`GET /api/v1/beds/occupancy/`)."""

    permission_classes = [BedPortalPermission]
    required_permissions = [("FR-BED", "bed", PermissionAction.VIEW)]
    audit_module_code = "FR-BED"
    audit_resource_type = "Bed"

    @extend_schema(
        summary="Get ward, room, and bed occupancy overview (FR-BED)",
        parameters=[
            OpenApiParameter(name="ward_id", required=False, type=str),
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="isolation_only", required=False, type=bool),
            OpenApiParameter(name="clean_only", required=False, type=bool),
            OpenApiParameter(name="search", required=False, type=str),
        ],
        responses={200: BedOccupancyBoardSerializer, 401: dict, 403: dict},
        tags=["Beds"],
    )
    def get(self, request):
        data = get_occupancy_board(
            request,
            ward_id_raw=request.query_params.get("ward_id"),
            status_filter=request.query_params.get("status"),
            isolation_only=(request.query_params.get("isolation_only") or "").lower() in ("1", "true"),
            clean_only=(request.query_params.get("clean_only") or "").lower() in ("1", "true"),
            search=request.query_params.get("search"),
        )
        return api_success(BedOccupancyBoardSerializer(data).data, request=request)


class BedPendingAdmissionHandoffView(APIView):
    """List pending OPD admission recommendations awaiting bed allocation."""

    permission_classes = [BedPortalPermission]
    required_permissions = [("FR-BED", "bed", PermissionAction.VIEW)]
    audit_module_code = "FR-BED"
    audit_resource_type = "OpdAdmissionRecommendation"

    @extend_schema(
        summary="List OPD admission recommendations awaiting bed allocation (FR-BED / FR-OPD)",
        responses={200: dict, 401: dict, 403: dict},
        tags=["Beds"],
    )
    def get(self, request):
        return api_success(list_pending_admission_handoffs(request), request=request)


class WardCollectionView(APIView):
    """List or configure hospital wards."""

    permission_classes = [BedPortalPermission]
    permission_map = {
        "GET": [("FR-BED", "ward", PermissionAction.VIEW)],
        "POST": [("FR-BED", "ward", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": ("ipd", "administration", "nursing", "doctor", "reception", "emergency", "management"),
        "POST": ("administration", "ipd"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-05"),
        "POST": ("R-01",),
    }

    @extend_schema(
        summary="List wards",
        responses={200: WardSerializer(many=True), 401: dict, 403: dict},
        tags=["Beds"],
    )
    def get(self, request):
        return paginate_queryset(list_wards(request), request, WardSerializer)

    @extend_schema(
        summary="Configure new ward (R-01 Admin)",
        request=WardCreateSerializer,
        responses={201: WardSerializer, 400: dict, 401: dict, 403: dict, 409: dict},
        tags=["Beds"],
    )
    def post(self, request):
        ser = WardCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        ward = create_ward(request, ser.validated_data)
        return api_success(WardSerializer(ward).data, request=request, status=201)


class WardDetailView(APIView):
    """Update ward configuration (R-01 Admin)."""

    permission_classes = [BedPortalPermission]
    required_permissions = [("FR-BED", "ward", PermissionAction.CONFIGURE)]
    allowed_workspaces = ("administration", "ipd")
    allowed_role_codes = ("R-01",)

    @extend_schema(
        summary="Update ward configuration",
        request=WardPatchSerializer,
        responses={200: WardSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Beds"],
    )
    def patch(self, request, ward_id: str):
        ser = WardPatchSerializer(data=request.data or {}, partial=True)
        ser.is_valid(raise_exception=True)
        ward = update_ward(request, ward_id, ser.validated_data)
        return api_success(WardSerializer(ward).data, request=request)


class RoomCollectionView(APIView):
    """List or configure rooms within wards."""

    permission_classes = [BedPortalPermission]
    permission_map = {
        "GET": [("FR-BED", "ward", PermissionAction.VIEW)],
        "POST": [("FR-BED", "ward", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": ("ipd", "administration", "nursing", "doctor", "reception", "emergency", "management"),
        "POST": ("administration", "ipd"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-05"),
        "POST": ("R-01",),
    }

    @extend_schema(
        summary="List rooms",
        parameters=[OpenApiParameter(name="ward_id", required=False, type=str)],
        responses={200: RoomSerializer(many=True), 401: dict, 403: dict},
        tags=["Beds"],
    )
    def get(self, request):
        return paginate_queryset(
            list_rooms(request, ward_id_raw=request.query_params.get("ward_id")),
            request,
            RoomSerializer,
        )

    @extend_schema(
        summary="Create room within ward (R-01 Admin)",
        request=RoomCreateSerializer,
        responses={201: RoomSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Beds"],
    )
    def post(self, request):
        ser = RoomCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        room = create_room(request, ser.validated_data)
        return api_success(RoomSerializer(room).data, request=request, status=201)


class RoomDetailView(APIView):
    """Update room configuration (R-01 Admin)."""

    permission_classes = [BedPortalPermission]
    required_permissions = [("FR-BED", "ward", PermissionAction.CONFIGURE)]
    allowed_workspaces = ("administration", "ipd")
    allowed_role_codes = ("R-01",)

    @extend_schema(
        summary="Update room configuration",
        request=RoomPatchSerializer,
        responses={200: RoomSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Beds"],
    )
    def patch(self, request, room_id: str):
        ser = RoomPatchSerializer(data=request.data or {}, partial=True)
        ser.is_valid(raise_exception=True)
        room = update_room(request, room_id, ser.validated_data)
        return api_success(RoomSerializer(room).data, request=request)


class BedCollectionView(APIView):
    """List or configure beds."""

    permission_classes = [BedPortalPermission]
    permission_map = {
        "GET": [("FR-BED", "bed", PermissionAction.VIEW)],
        "POST": [("FR-BED", "bed", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": ("ipd", "administration", "nursing", "doctor", "reception", "emergency", "management"),
        "POST": ("administration", "ipd"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-03", "R-04", "R-05"),
        "POST": ("R-01",),
    }

    @extend_schema(
        summary="List beds with active allocation summary",
        responses={200: BedSerializer(many=True), 401: dict, 403: dict},
        tags=["Beds"],
    )
    def get(self, request):
        board = get_occupancy_board(
            request,
            ward_id_raw=request.query_params.get("ward_id"),
            status_filter=request.query_params.get("status"),
            isolation_only=(request.query_params.get("isolation_only") or "").lower() in ("1", "true"),
            clean_only=(request.query_params.get("clean_only") or "").lower() in ("1", "true"),
            search=request.query_params.get("search"),
        )
        return api_success(BedSerializer(board["beds"], many=True).data, request=request)

    @extend_schema(
        summary="Configure new bed in a ward room (R-01 Admin)",
        request=BedCreateSerializer,
        responses={201: BedSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Beds"],
    )
    def post(self, request):
        ser = BedCreateSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        bed = create_bed(request, ser.validated_data)
        return api_success(BedSerializer(bed).data, request=request, status=201)


class BedDetailView(APIView):
    """Update bed master metadata (R-01 Admin)."""

    permission_classes = [BedPortalPermission]
    required_permissions = [("FR-BED", "bed", PermissionAction.CONFIGURE)]
    allowed_workspaces = ("administration", "ipd")
    allowed_role_codes = ("R-01",)

    @extend_schema(
        summary="Update bed configuration",
        request=BedPatchSerializer,
        responses={200: BedSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Beds"],
    )
    def patch(self, request, bed_id: str):
        ser = BedPatchSerializer(data=request.data or {}, partial=True)
        ser.is_valid(raise_exception=True)
        bed = update_bed(request, bed_id, ser.validated_data)
        return api_success(BedSerializer(bed).data, request=request)


class BedScopedActionView(APIView):
    """Resolve the target bed's department before evaluating department grants."""
    def get_permission_department_id(self, request):
        import uuid

        from apps.iam.services import active_grants_for_user

        from .models import Bed
        session = getattr(request, "auth", None)
        if not session or not getattr(request.user, "is_authenticated", False):
            return None
        try:
            bed_id = uuid.UUID(str(self.kwargs.get("bed_id")))
        except (TypeError, ValueError):
            return None
        grant = active_grants_for_user(request.user).filter(id=session.active_grant_id).first()
        department = getattr(getattr(grant, "user_role", None), "department", None)
        if department is None:
            return None
        return Bed.objects.filter(id=bed_id, hospital_id=department.hospital_id).values_list(
            "ward__department_id", flat=True
        ).first()


class BedReserveView(BedScopedActionView):
    """Reserve an available clean bed for an upcoming patient."""

    permission_classes = [BedPortalPermission]
    required_permissions = [("FR-BED", "bed", PermissionAction.ALLOCATE)]
    allowed_workspaces = ("ipd", "administration", "nursing", "doctor", "reception", "emergency")
    allowed_role_codes = ("R-01", "R-03", "R-04", "R-05")

    @extend_schema(
        summary="Reserve clean available bed for a patient",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=BedAssignRequestSerializer,
        responses={200: BedAllocationSerializer, 201: BedAllocationSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Beds"],
    )
    def post(self, request, bed_id: str):
        ser = BedAssignRequestSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = reserve_or_allocate_bed(
            request,
            bed_id,
            ser.validated_data,
            mode="reserve",
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class BedAllocateView(BedScopedActionView):
    """Allocate a clean available bed (or confirm matching reservation) exclusively to one patient."""

    permission_classes = [BedPortalPermission]
    required_permissions = [("FR-BED", "bed", PermissionAction.ALLOCATE)]
    allowed_workspaces = ("ipd", "administration", "nursing", "doctor", "reception", "emergency")
    allowed_role_codes = ("R-01", "R-03", "R-04", "R-05")

    @extend_schema(
        summary="Allocate clean available bed exclusively to patient",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=BedAssignRequestSerializer,
        responses={200: BedAllocationSerializer, 201: BedAllocationSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Beds"],
    )
    def post(self, request, bed_id: str):
        ser = BedAssignRequestSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = reserve_or_allocate_bed(
            request,
            bed_id,
            ser.validated_data,
            mode="allocate",
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class BedCancelReservationView(BedScopedActionView):
    """Cancel an active bed reservation and return bed to available."""

    permission_classes = [BedPortalPermission]
    required_permissions = [("FR-BED", "bed", PermissionAction.ALLOCATE)]
    allowed_workspaces = ("ipd", "administration", "nursing", "doctor", "reception", "emergency")
    allowed_role_codes = ("R-01", "R-03", "R-04", "R-05")

    @extend_schema(
        summary="Cancel bed reservation",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=BedReleaseRequestSerializer,
        responses={200: BedSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Beds"],
    )
    def post(self, request, bed_id: str):
        ser = BedReleaseRequestSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = cancel_bed_reservation(
            request,
            bed_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class BedTransferView(BedScopedActionView):
    """Atomically transfer an occupied bed allocation to another clean available bed."""

    permission_classes = [BedPortalPermission]
    required_permissions = [("FR-BED", "bed", PermissionAction.TRANSFER)]
    allowed_workspaces = ("ipd", "administration", "nursing", "doctor", "reception", "emergency")
    allowed_role_codes = ("R-01", "R-03", "R-04", "R-05")

    @extend_schema(
        summary="Atomically transfer patient bed to another clean bed",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=BedTransferRequestSerializer,
        responses={200: BedAllocationSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Beds"],
    )
    def post(self, request, bed_id: str):
        ser = BedTransferRequestSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = transfer_bed(
            request,
            bed_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class BedReleaseView(BedScopedActionView):
    """Release occupied bed into cleaning_required (unclean) state."""

    permission_classes = [BedPortalPermission]
    required_permissions = [("FR-BED", "bed", PermissionAction.RELEASE)]
    allowed_workspaces = ("ipd", "administration", "nursing", "doctor", "emergency")
    allowed_role_codes = ("R-01", "R-03", "R-04")

    @extend_schema(
        summary="Release occupied bed and emit cleaning request (FR-BED -> FR-HSK)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=BedReleaseRequestSerializer,
        responses={200: BedSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Beds"],
    )
    def post(self, request, bed_id: str):
        ser = BedReleaseRequestSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = release_bed(
            request,
            bed_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class BedStatusTransitionView(BedScopedActionView):
    """Controlled cleaning, isolation, and maintenance status transitions."""

    permission_classes = [BedPortalPermission]
    required_permissions = [("FR-BED", "bed", PermissionAction.UPDATE)]
    allowed_workspaces = ("ipd", "administration", "nursing", "emergency")
    allowed_role_codes = ("R-01", "R-04")

    @extend_schema(
        summary="Transition bed cleaning, isolation, or maintenance status",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=BedStatusTransitionSerializer,
        responses={200: BedSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Beds"],
    )
    def post(self, request, bed_id: str):
        ser = BedStatusTransitionSerializer(data=request.data or {})
        ser.is_valid(raise_exception=True)
        code, body = transition_bed_status(
            request,
            bed_id,
            ser.validated_data,
            raw_idempotency_key=request.headers.get("Idempotency-Key"),
        )
        return api_success(body, request=request, status=code)


class BedTransferHistoryListView(APIView):
    """List immutable bed allocation/transfer/cleaning event history."""

    permission_classes = [BedPortalPermission]
    required_permissions = [("FR-BED", "bed", PermissionAction.VIEW)]
    audit_module_code = "FR-BED"
    audit_resource_type = "BedTransferHistory"

    @extend_schema(
        summary="List bed allocation, transfer, and status transition history",
        parameters=[
            OpenApiParameter(name="bed_id", required=False, type=str),
            OpenApiParameter(name="patient_id", required=False, type=str),
        ],
        responses={200: BedTransferHistorySerializer(many=True), 401: dict, 403: dict},
        tags=["Beds"],
    )
    def get(self, request):
        qs = list_bed_history(
            request,
            bed_id_raw=request.query_params.get("bed_id"),
            patient_id_raw=request.query_params.get("patient_id"),
        )
        return paginate_queryset(qs, request, BedTransferHistorySerializer)
