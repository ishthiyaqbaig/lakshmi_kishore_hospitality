import uuid

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from apps.administration.models import Department
from apps.common.pdf import PdfBinaryRenderer
from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction

from .models import AssistedTelemedicineRequest, HealthCamp, RuralReferralTrack
from .pdf import render_rural_assist_card_pdf
from .permissions import (
    RUR_ADMIN_GOV_WORKSPACES,
    RUR_ADMIN_ROLE_CODES,
    RUR_ASSISTED_ROLE_CODES,
    RUR_CONFIG_ROLE_CODES,
    RUR_READ_ROLE_CODES,
    RUR_READ_WORKSPACES,
    RUR_STAFF_WORKSPACES,
    RuralPortalPermission,
)
from .serializers import (
    AssistedRuralPatientCreateSerializer,
    AssistedRuralPatientResponseSerializer,
    AssistedTelemedicineCreateSerializer,
    AssistedTelemedicineRequestSerializer,
    DowntimeItemReconcileSerializer,
    DowntimeSyncBatchCreateSerializer,
    DowntimeSyncBatchSerializer,
    DowntimeSyncItemSerializer,
    GovernmentSchemeInfoSerializer,
    GovernmentSchemeInfoUpsertSerializer,
    HealthCampCreateSerializer,
    HealthCampEnrollSerializer,
    HealthCampRegistrationSerializer,
    HealthCampSerializer,
    HealthCampUpdateSerializer,
    RegionalAnnouncementRequestSerializer,
    RuralConcessionReviewSerializer,
    RuralConcessionTagCreateSerializer,
    RuralConcessionTagSerializer,
    RuralReferralCreateSerializer,
    RuralReferralTrackSerializer,
    RuralReferralUpdateSerializer,
    VillageReportRowSerializer,
)
from .services import (
    build_village_wise_report,
    create_assisted_rural_patient,
    create_assisted_telemedicine_request,
    create_concession_tag,
    create_health_camp,
    create_rural_referral,
    dispatch_assisted_telemedicine_fail_closed,
    enroll_patient_in_camp,
    generate_regional_token_announcement,
    get_patient_regional_instructions,
    get_rural_assist_card_pdf_data,
    list_concession_tags_queryset,
    list_downtime_batches_queryset,
    list_government_schemes,
    list_health_camps_queryset,
    list_rural_referrals_queryset,
    reconcile_downtime_item,
    resolve_hospital,
    review_concession_tag,
    submit_downtime_sync_batch,
    update_health_camp,
    update_rural_referral,
    upsert_government_scheme_info,
)


def _active_rural_grant_department_id(request):
    grant = getattr(request, "active_grant", None)
    return getattr(getattr(grant, "user_role", None), "department_id", None)


def _verified_rural_department_id(request, raw_department_id):
    try:
        department_id = uuid.UUID(str(raw_department_id))
    except (TypeError, ValueError):
        return None
    return Department.objects.filter(
        id=department_id,
        hospital=resolve_hospital(request),
        is_active=True,
    ).values_list("id", flat=True).first()


class AssistedRuralPatientCreateView(APIView):
    """Assisted rural registration without requiring email or smartphone."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "Patient"
    required_permissions = [("FR-RUR", "assisted_patient", PermissionAction.CREATE)]
    allowed_workspaces = ("reception", "administration", "management")
    allowed_role_codes = RUR_ADMIN_ROLE_CODES

    @extend_schema(
        summary="Register rural/assisted patient without email or smartphone (FR-RUR)",
        request=AssistedRuralPatientCreateSerializer,
        responses={
            200: AssistedRuralPatientResponseSerializer,
            201: AssistedRuralPatientResponseSerializer,
            400: dict,
            403: dict,
            404: dict,
        },
        tags=["Rural Healthcare"],
    )
    def post(self, request):
        ser = AssistedRuralPatientCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        body, replayed = create_assisted_rural_patient(request, ser.validated_data)
        return api_success(
            AssistedRuralPatientResponseSerializer(body).data,
            request=request,
            status=200 if replayed else 201,
        )


class GovernmentSchemeInfoCollectionView(APIView):
    """List or configure approved government healthcare scheme information."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "GovernmentSchemeInfo"
    permission_map = {
        "GET": [("FR-RUR", "scheme_info", PermissionAction.VIEW)],
        "POST": [("FR-RUR", "scheme_info", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces_map = {
        "GET": RUR_READ_WORKSPACES,
        "POST": RUR_ADMIN_GOV_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": RUR_READ_ROLE_CODES,
        "POST": RUR_CONFIG_ROLE_CODES,
    }

    @extend_schema(
        summary="List approved hospital government scheme information (FR-RUR)",
        parameters=[
            OpenApiParameter(name="is_active", required=False, type=bool),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: GovernmentSchemeInfoSerializer(many=True), 401: dict, 403: dict},
        tags=["Rural Healthcare"],
    )
    def get(self, request):
        qs = list_government_schemes(request)
        return paginate_queryset(qs, request, GovernmentSchemeInfoSerializer)

    @extend_schema(
        summary="Configure approved government scheme reference info (FR-RUR)",
        request=GovernmentSchemeInfoUpsertSerializer,
        responses={
            200: GovernmentSchemeInfoSerializer,
            201: GovernmentSchemeInfoSerializer,
            400: dict,
            403: dict,
        },
        tags=["Rural Healthcare"],
    )
    def post(self, request):
        ser = GovernmentSchemeInfoUpsertSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, existing_or_replay = upsert_government_scheme_info(
            request, ser.validated_data
        )
        return api_success(
            GovernmentSchemeInfoSerializer(obj).data,
            request=request,
            status=200 if existing_or_replay else 201,
        )


class HealthCampCollectionView(APIView):
    """List or create rural health camp outreach sessions."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "HealthCamp"
    permission_map = {
        "GET": [("FR-RUR", "camp", PermissionAction.VIEW)],
        "POST": [("FR-RUR", "camp", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": RUR_READ_WORKSPACES,
        "POST": RUR_STAFF_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": RUR_READ_ROLE_CODES,
        "POST": RUR_ASSISTED_ROLE_CODES,
    }

    def get_permission_department_id(self, request):
        if request.method.upper() == "GET":
            return _active_rural_grant_department_id(request)
        return _verified_rural_department_id(request, request.data.get("department_id"))

    @extend_schema(
        summary="List rural health camps (FR-RUR)",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="district", required=False, type=str),
            OpenApiParameter(name="village", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: HealthCampSerializer(many=True), 401: dict, 403: dict},
        tags=["Rural Healthcare"],
    )
    def get(self, request):
        qs = list_health_camps_queryset(request)
        return paginate_queryset(qs, request, HealthCampSerializer)

    @extend_schema(
        summary="Create rural health camp session (FR-RUR)",
        request=HealthCampCreateSerializer,
        responses={200: HealthCampSerializer, 201: HealthCampSerializer, 400: dict, 403: dict, 404: dict},
        tags=["Rural Healthcare"],
    )
    def post(self, request):
        ser = HealthCampCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        camp, replayed = create_health_camp(request, ser.validated_data)
        return api_success(
            HealthCampSerializer(camp).data,
            request=request,
            status=200 if replayed else 201,
        )


class HealthCampDetailView(APIView):
    """Update status or notes on a rural health camp."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "HealthCamp"
    required_permissions = [("FR-RUR", "camp", PermissionAction.UPDATE)]
    allowed_workspaces = RUR_STAFF_WORKSPACES
    allowed_role_codes = RUR_ASSISTED_ROLE_CODES

    def get_permission_department_id(self, request):
        try:
            camp_id = uuid.UUID(str(self.kwargs.get("camp_id")))
        except (TypeError, ValueError):
            return None
        return HealthCamp.objects.filter(
            id=camp_id,
            hospital=resolve_hospital(request),
        ).values_list("department_id", flat=True).first()

    @extend_schema(
        summary="Update rural health camp status/notes (FR-RUR)",
        request=HealthCampUpdateSerializer,
        responses={200: HealthCampSerializer, 400: dict, 403: dict, 404: dict},
        tags=["Rural Healthcare"],
    )
    def patch(self, request, camp_id: str):
        ser = HealthCampUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        camp = update_health_camp(request, camp_id, ser.validated_data)
        return api_success(HealthCampSerializer(camp).data, request=request)


class HealthCampEnrollView(APIView):
    """Enroll an existing patient into a rural health camp."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "HealthCampRegistration"
    required_permissions = [("FR-RUR", "camp", PermissionAction.CREATE)]
    allowed_workspaces = RUR_STAFF_WORKSPACES
    allowed_role_codes = RUR_ASSISTED_ROLE_CODES

    def get_permission_department_id(self, request):
        try:
            camp_id = uuid.UUID(str(self.kwargs.get("camp_id")))
        except (TypeError, ValueError):
            return None
        return HealthCamp.objects.filter(
            id=camp_id,
            hospital=resolve_hospital(request),
        ).values_list("department_id", flat=True).first()

    @extend_schema(
        summary="Enroll patient into rural health camp (FR-RUR)",
        request=HealthCampEnrollSerializer,
        responses={
            200: HealthCampRegistrationSerializer,
            201: HealthCampRegistrationSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Rural Healthcare"],
    )
    def post(self, request, camp_id: str):
        ser = HealthCampEnrollSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        reg, replayed = enroll_patient_in_camp(request, camp_id, ser.validated_data)
        return api_success(
            HealthCampRegistrationSerializer(reg).data,
            request=request,
            status=200 if replayed else 201,
        )


class RuralReferralCollectionView(APIView):
    """List or create rural outreach hospital referrals."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "RuralReferralTrack"
    permission_map = {
        "GET": [("FR-RUR", "referral", PermissionAction.VIEW)],
        "POST": [("FR-RUR", "referral", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": RUR_READ_WORKSPACES,
        "POST": RUR_STAFF_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": RUR_READ_ROLE_CODES,
        "POST": RUR_ASSISTED_ROLE_CODES,
    }

    def get_permission_department_id(self, request):
        if request.method.upper() == "GET":
            return _active_rural_grant_department_id(request)
        raw_department_id = request.data.get("department_id")
        if raw_department_id:
            return _verified_rural_department_id(request, raw_department_id)
        raw_camp_id = request.data.get("camp_id")
        if raw_camp_id:
            try:
                camp_id = uuid.UUID(str(raw_camp_id))
            except (TypeError, ValueError):
                return None
            return HealthCamp.objects.filter(
                id=camp_id,
                hospital=resolve_hospital(request),
            ).values_list("department_id", flat=True).first()
        return _verified_rural_department_id(
            request, request.data.get("target_department_id")
        )

    @extend_schema(
        summary="List rural hospital referral tracking records (FR-RUR)",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: RuralReferralTrackSerializer(many=True), 401: dict, 403: dict},
        tags=["Rural Healthcare"],
    )
    def get(self, request):
        qs = list_rural_referrals_queryset(request)
        return paginate_queryset(qs, request, RuralReferralTrackSerializer)

    @extend_schema(
        summary="Create tracked rural referral into hospital department (FR-RUR)",
        request=RuralReferralCreateSerializer,
        responses={
            200: RuralReferralTrackSerializer,
            201: RuralReferralTrackSerializer,
            400: dict,
            403: dict,
            404: dict,
        },
        tags=["Rural Healthcare"],
    )
    def post(self, request):
        ser = RuralReferralCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        ref, replayed = create_rural_referral(request, ser.validated_data)
        return api_success(
            RuralReferralTrackSerializer(ref).data,
            request=request,
            status=200 if replayed else 201,
        )


class RuralReferralDetailView(APIView):
    """Update hospital arrival or completion status for a rural referral."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "RuralReferralTrack"
    required_permissions = [("FR-RUR", "referral", PermissionAction.UPDATE)]
    allowed_workspaces = RUR_STAFF_WORKSPACES
    allowed_role_codes = RUR_ASSISTED_ROLE_CODES

    def get_permission_department_id(self, request):
        try:
            referral_id = uuid.UUID(str(self.kwargs.get("referral_id")))
        except (TypeError, ValueError):
            return None
        referral = RuralReferralTrack.objects.filter(
            id=referral_id,
            hospital=resolve_hospital(request),
        ).only("department_id", "target_department_id").first()
        department_id = _active_rural_grant_department_id(request)
        if referral is not None and department_id in (
            referral.department_id,
            referral.target_department_id,
        ):
            return department_id
        return None

    @extend_schema(
        summary="Update rural referral tracking status/linkage (FR-RUR)",
        request=RuralReferralUpdateSerializer,
        responses={200: RuralReferralTrackSerializer, 400: dict, 403: dict, 404: dict},
        tags=["Rural Healthcare"],
    )
    def patch(self, request, referral_id: str):
        ser = RuralReferralUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        ref = update_rural_referral(request, referral_id, ser.validated_data)
        return api_success(RuralReferralTrackSerializer(ref).data, request=request)


class RuralConcessionCollectionView(APIView):
    """List or record documented concession/government scheme tags."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "RuralConcessionTag"
    permission_map = {
        "GET": [("FR-RUR", "concession_tag", PermissionAction.VIEW)],
        "POST": [("FR-RUR", "concession_tag", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": RUR_READ_WORKSPACES,
        "POST": RUR_STAFF_WORKSPACES,
    }
    allowed_role_codes_map = {
        "GET": RUR_READ_ROLE_CODES,
        "POST": RUR_ASSISTED_ROLE_CODES,
    }

    @extend_schema(
        summary="List rural concession and scheme tags (FR-RUR)",
        parameters=[
            OpenApiParameter(name="patient_id", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: RuralConcessionTagSerializer(many=True), 401: dict, 403: dict},
        tags=["Rural Healthcare"],
    )
    def get(self, request):
        qs = list_concession_tags_queryset(request)
        return paginate_queryset(qs, request, RuralConcessionTagSerializer)

    @extend_schema(
        summary="Tag patient for concession or scheme eligibility documentation (FR-RUR)",
        request=RuralConcessionTagCreateSerializer,
        responses={200: RuralConcessionTagSerializer, 201: RuralConcessionTagSerializer, 400: dict, 403: dict, 404: dict},
        tags=["Rural Healthcare"],
    )
    def post(self, request):
        ser = RuralConcessionTagCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        tag, replayed = create_concession_tag(request, ser.validated_data)
        return api_success(
            RuralConcessionTagSerializer(tag).data,
            request=request,
            status=200 if replayed else 201,
        )


class RuralConcessionReviewView(APIView):
    """Review concession tag; fails closed on external FR-GOV verification when unavailable."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "RuralConcessionTag"
    required_permissions = [("FR-RUR", "concession_tag", PermissionAction.APPROVE)]
    allowed_workspaces = ("administration", "management", "billing", "reception")
    allowed_role_codes = ("R-01", "R-02", "R-10")

    @extend_schema(
        summary="Review concession tag or gate external FR-GOV verification (FR-RUR)",
        request=RuralConcessionReviewSerializer,
        responses={200: RuralConcessionTagSerializer, 400: dict, 403: dict, 404: dict, 424: dict},
        tags=["Rural Healthcare"],
    )
    def post(self, request, tag_id: str):
        ser = RuralConcessionReviewSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        tag = review_concession_tag(request, tag_id, ser.validated_data)
        return api_success(RuralConcessionTagSerializer(tag).data, request=request)


class AssistedTelemedicineCollectionView(APIView):
    """Create consented assisted telemedicine facilitation requests."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "AssistedTelemedicineRequest"
    required_permissions = [("FR-RUR", "telemedicine_assist", PermissionAction.CREATE)]
    allowed_workspaces = RUR_STAFF_WORKSPACES
    allowed_role_codes = RUR_ASSISTED_ROLE_CODES

    def get_permission_department_id(self, request):
        """Resolve the requested department inside the authenticated hospital."""
        raw_department_id = request.data.get("department_id")
        try:
            department_id = uuid.UUID(str(raw_department_id))
        except (TypeError, ValueError):
            return None
        return Department.objects.filter(
            id=department_id,
            hospital=resolve_hospital(request),
            is_active=True,
        ).values_list("id", flat=True).first()

    @extend_schema(
        summary="Create consented assisted telemedicine intake request (FR-RUR / FR-TEL)",
        request=AssistedTelemedicineCreateSerializer,
        responses={
            200: AssistedTelemedicineRequestSerializer,
            201: AssistedTelemedicineRequestSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Rural Healthcare"],
    )
    def post(self, request):
        ser = AssistedTelemedicineCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        req_obj, replayed = create_assisted_telemedicine_request(
            request, ser.validated_data
        )
        return api_success(
            AssistedTelemedicineRequestSerializer(req_obj).data,
            request=request,
            status=200 if replayed else 201,
        )


class AssistedTelemedicineDispatchView(APIView):
    """Fail-closed FR-TEL session dispatch endpoint when apps.telemedicine is unavailable."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "AssistedTelemedicineRequest"
    required_permissions = [("FR-RUR", "telemedicine_assist", PermissionAction.CREATE)]
    allowed_workspaces = RUR_STAFF_WORKSPACES
    allowed_role_codes = RUR_ASSISTED_ROLE_CODES

    def get_permission_department_id(self, request):
        """Resolve the stored request department within the active hospital."""
        raw_request_id = self.kwargs.get("request_id")
        try:
            request_id = uuid.UUID(str(raw_request_id))
        except (TypeError, ValueError):
            return None
        return AssistedTelemedicineRequest.objects.filter(
            id=request_id,
            hospital=resolve_hospital(request),
        ).values_list("department_id", flat=True).first()

    @extend_schema(
        summary="Dispatch assisted telemedicine session to FR-TEL (fails closed 424 when unavailable)",
        request=None,
        responses={200: dict, 403: dict, 404: dict, 424: dict},
        tags=["Rural Healthcare"],
    )
    def post(self, request, request_id: str):
        consult = dispatch_assisted_telemedicine_fail_closed(request, request_id)
        return api_success(
            {
                "status": "dispatched",
                "telemedicine_consultation_id": str(consult.id),
                "consultation_number": consult.consultation_number,
            },
            request=request,
        )


class RegionalInstructionsView(APIView):
    """Retrieve EN/TE regional patient instructions & printable document links."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "Patient"
    required_permissions = [("FR-RUR", "assisted_patient", PermissionAction.VIEW)]
    allowed_workspaces = RUR_READ_WORKSPACES
    allowed_role_codes = RUR_READ_ROLE_CODES

    @extend_schema(
        summary="Get bilingual EN/TE patient instructions & printable links (FR-RUR)",
        responses={200: dict, 403: dict, 404: dict},
        tags=["Rural Healthcare"],
    )
    def get(self, request, patient_id: str):
        payload = get_patient_regional_instructions(request, patient_id)
        return api_success(payload, request=request)


class RegionalAnnouncementView(APIView):
    """Generate EN/TE queue token announcement & fail-closed FR-COM SMS gate."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "QueueToken"
    required_permissions = [("FR-RUR", "assisted_patient", PermissionAction.VIEW)]
    allowed_workspaces = RUR_READ_WORKSPACES
    allowed_role_codes = RUR_READ_ROLE_CODES

    @extend_schema(
        summary="Generate bilingual queue announcement or gate FR-COM external delivery (FR-RUR)",
        request=RegionalAnnouncementRequestSerializer,
        responses={200: dict, 400: dict, 403: dict, 404: dict, 424: dict},
        tags=["Rural Healthcare"],
    )
    def post(self, request):
        ser = RegionalAnnouncementRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        payload = generate_regional_token_announcement(request, ser.validated_data)
        return api_success(payload, request=request)


class RuralAssistCardPdfView(APIView):
    """Download/preview printable Rural Assisted Care & Referral Card PDF."""

    permission_classes = [RuralPortalPermission]
    renderer_classes = [PdfBinaryRenderer, JSONRenderer]
    audit_resource_type = "Patient"
    required_permissions = [("FR-RUR", "assisted_patient", PermissionAction.VIEW)]
    allowed_workspaces = RUR_READ_WORKSPACES
    allowed_role_codes = RUR_READ_ROLE_CODES

    @extend_schema(
        summary="Download printable Rural Assisted Care & Referral Card PDF (FR-RUR)",
        responses={(200, "application/pdf"): OpenApiTypes.BINARY, 403: dict, 404: dict},
        tags=["Rural Healthcare"],
    )
    def get(self, request, patient_id: str):
        card_data = get_rural_assist_card_pdf_data(request, patient_id)
        pdf_bytes = render_rural_assist_card_pdf(card_data)
        resp = HttpResponse(pdf_bytes, content_type="application/pdf")
        resp["Content-Disposition"] = (
            f'attachment; filename="{card_data["patient"].uhid}-assist-card.pdf"'
        )
        resp["Cache-Control"] = "private, no-store"
        return resp


class DowntimeSyncBatchCollectionView(APIView):
    """List or reconcile offline / low-bandwidth outreach batches."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "DowntimeSyncBatch"
    permission_map = {
        "GET": [("FR-RUR", "downtime_batch", PermissionAction.VIEW)],
        "POST": [("FR-RUR", "downtime_batch", PermissionAction.CREATE)],
    }
    allowed_workspaces_map = {
        "GET": RUR_READ_WORKSPACES,
        "POST": ("reception", "administration", "management"),
    }
    allowed_role_codes_map = {
        "GET": ("R-01", "R-02", "R-05", "R-15"),
        "POST": RUR_ADMIN_ROLE_CODES,
    }

    @extend_schema(
        summary="List low-bandwidth downtime sync batches (FR-RUR)",
        parameters=[
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: DowntimeSyncBatchSerializer(many=True), 401: dict, 403: dict},
        tags=["Rural Healthcare"],
    )
    def get(self, request):
        qs = list_downtime_batches_queryset(request)
        return paginate_queryset(qs, request, DowntimeSyncBatchSerializer)

    @extend_schema(
        summary="Submit offline downtime batch with idempotent canonical reconciliation (FR-RUR)",
        request=DowntimeSyncBatchCreateSerializer,
        responses={
            200: DowntimeSyncBatchSerializer,
            201: DowntimeSyncBatchSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Rural Healthcare"],
    )
    def post(self, request):
        ser = DowntimeSyncBatchCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        batch, replayed = submit_downtime_sync_batch(request, ser.validated_data)
        return api_success(
            DowntimeSyncBatchSerializer(batch).data,
            request=request,
            status=200 if replayed else 201,
        )


class DowntimeItemReconcileView(APIView):
    """Manually reconcile a flagged conflict entry from an offline batch."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "DowntimeSyncItem"
    required_permissions = [("FR-RUR", "downtime_batch", PermissionAction.APPROVE)]
    allowed_workspaces = ("reception", "administration", "management")
    allowed_role_codes = RUR_ADMIN_ROLE_CODES

    @extend_schema(
        summary="Manually reconcile conflict_review_required downtime item (FR-RUR)",
        request=DowntimeItemReconcileSerializer,
        responses={
            200: DowntimeSyncItemSerializer,
            400: dict,
            403: dict,
            404: dict,
            409: dict,
        },
        tags=["Rural Healthcare"],
    )
    def post(self, request, item_id: str):
        ser = DowntimeItemReconcileSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        item, _ = reconcile_downtime_item(request, item_id, ser.validated_data)
        return api_success(DowntimeSyncItemSerializer(item).data, request=request)


class VillageReportView(APIView):
    """Village/mandal/district-wise rural healthcare coverage & referral report."""

    permission_classes = [RuralPortalPermission]
    audit_resource_type = "VillageReport"
    required_permissions = [("FR-RUR", "report", PermissionAction.VIEW)]
    allowed_workspaces = RUR_READ_WORKSPACES
    allowed_role_codes = RUR_READ_ROLE_CODES

    @extend_schema(
        summary="Get village-wise rural healthcare, camp & referral summary (FR-RUR)",
        parameters=[
            OpenApiParameter(name="district", required=False, type=str),
            OpenApiParameter(name="mandal", required=False, type=str),
            OpenApiParameter(name="village", required=False, type=str),
        ],
        responses={200: VillageReportRowSerializer(many=True), 401: dict, 403: dict},
        tags=["Rural Healthcare"],
    )
    def get(self, request):
        rows = build_village_wise_report(request)
        return api_success(VillageReportRowSerializer(rows, many=True).data, request=request)
