from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from apps.common.queries import paginate_queryset
from apps.common.responses import api_success
from apps.iam.models import PermissionAction

from .permissions import (
    WEBSITE_CMS_ROLE_CODES,
    WEBSITE_CMS_WORKSPACES,
    WEBSITE_TRIAGE_ROLE_CODES,
    WEBSITE_TRIAGE_WORKSPACES,
    WebsitePortalPermission,
)
from .serializers import (
    AdminAppointmentRequestDecideSerializer,
    AdminEnquiryUpdateSerializer,
    AdminPublicAppointmentRequestSerializer,
    AdminPublicEnquirySerializer,
    PublicAppointmentRequestCreateSerializer,
    PublicAppointmentRequestReceiptSerializer,
    PublicDoctorSerializer,
    PublicEnquiryCreateSerializer,
    PublicEnquiryReceiptSerializer,
    PublicOverviewSerializer,
    PublicServiceHighlightSerializer,
    PublicWebsitePageSerializer,
    PublicWebsitePageSummarySerializer,
    WebsitePageCreateSerializer,
    WebsitePageSerializer,
    WebsitePageUpdateSerializer,
    WebsitePublishActionSerializer,
    WebsiteServiceHighlightCreateSerializer,
    WebsiteServiceHighlightSerializer,
    WebsiteServiceHighlightUpdateSerializer,
    WebsiteSettingsSerializer,
    WebsiteSettingsUpdateSerializer,
)
from .services import (
    create_website_page,
    create_website_service,
    decide_admin_appointment_request,
    get_or_init_website_settings,
    get_public_doctor_availability,
    get_public_overview,
    public_landing_mode,
    get_published_page_by_slug,
    list_admin_appointment_requests,
    list_admin_enquiries,
    list_admin_pages,
    list_admin_services,
    list_public_doctors_queryset,
    list_public_services,
    list_published_pages,
    publish_website_page,
    publish_website_service,
    submit_public_appointment_request,
    submit_public_enquiry,
    update_admin_enquiry,
    update_website_page,
    update_website_service,
    update_website_settings,
)


class BasePublicWebsiteView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response


class PublicWebsiteOverviewView(BasePublicWebsiteView):
    """Public landing overview combining approved FR-ADM hospital contact and published CMS data."""

    @extend_schema(
        summary="Get public hospital website overview (FR-WEB)",
        responses={200: PublicOverviewSerializer, 404: dict},
        tags=["Public Website"],
    )
    def get(self, request):
        mode = public_landing_mode()
        if mode == "legacy_schema":
            return api_success({"legacy_defaults": True}, request=request)
        overview = PublicOverviewSerializer(get_public_overview()).data
        if mode == "defaults":
            overview["legacy_defaults"] = True
        return api_success(overview, request=request)


class PublicWebsitePageListView(BasePublicWebsiteView):
    """List published public website CMS pages."""

    @extend_schema(
        summary="List published public website pages (FR-WEB)",
        parameters=[
            OpenApiParameter(name="page_type", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: PublicWebsitePageSummarySerializer(many=True), 404: dict},
        tags=["Public Website"],
    )
    def get(self, request):
        qs = list_published_pages(page_type=request.query_params.get("page_type"))
        return paginate_queryset(qs, request, PublicWebsitePageSummarySerializer)


class PublicWebsitePageDetailView(BasePublicWebsiteView):
    """Retrieve a single published public CMS page by slug (draft/archived return 404)."""

    @extend_schema(
        summary="Get published public website page by slug (FR-WEB)",
        responses={200: PublicWebsitePageSerializer, 404: dict},
        tags=["Public Website"],
    )
    def get(self, request, slug: str):
        page = get_published_page_by_slug(slug)
        return api_success(PublicWebsitePageSerializer(page).data, request=request)


class PublicWebsiteServiceListView(BasePublicWebsiteView):
    """List published public hospital service highlights linked to active FR-ADM masters."""

    @extend_schema(
        summary="List published public hospital services (FR-WEB)",
        parameters=[
            OpenApiParameter(name="department_code", required=False, type=str),
            OpenApiParameter(name="featured_only", required=False, type=bool),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: PublicServiceHighlightSerializer(many=True), 404: dict},
        tags=["Public Website"],
    )
    def get(self, request):
        featured_only = (
            request.query_params.get("featured_only") or ""
        ).strip().lower() in ("1", "true", "yes")
        qs = list_public_services(
            department_code=request.query_params.get("department_code"),
            featured_only=featured_only,
        )
        return paginate_queryset(qs, request, PublicServiceHighlightSerializer)


class PublicWebsiteDoctorListView(BasePublicWebsiteView):
    """Read-only public doctor directory strictly limited to non-PHI booking metadata."""

    @extend_schema(
        summary="List active public bookable doctors (FR-WEB)",
        parameters=[
            OpenApiParameter(name="department_id", required=False, type=str),
            OpenApiParameter(name="specialization_id", required=False, type=str),
            OpenApiParameter(name="search", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: PublicDoctorSerializer(many=True), 404: dict},
        tags=["Public Website"],
    )
    def get(self, request):
        qs = list_public_doctors_queryset(
            department_id=request.query_params.get("department_id"),
            specialization_id=request.query_params.get("specialization_id"),
            search=request.query_params.get("search"),
        )
        return paginate_queryset(qs, request, PublicDoctorSerializer)


class PublicWebsiteDoctorAvailabilityView(BasePublicWebsiteView):
    """Non-PHI public slot availability reused from FR-APT schedule engine."""

    @extend_schema(
        summary="Get public IST availability slots for a bookable doctor (FR-WEB)",
        parameters=[
            OpenApiParameter(name="date", required=True, type=str),
            OpenApiParameter(name="department_id", required=False, type=str),
        ],
        responses={200: dict, 400: dict, 404: dict, 409: dict},
        tags=["Public Website"],
    )
    def get(self, request, doctor_id: str):
        payload = get_public_doctor_availability(request, doctor_id)
        return api_success(payload, request=request)


class PublicIntakeView(BasePublicWebsiteView):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        from django.conf import settings
        from apps.iam.security_controls import source_allowed
        from rest_framework.exceptions import Throttled
        if not source_allowed(request, self.intake_scope, getattr(settings, "NEXTCARE_WEB_INTAKE_LIMIT", 30)):
            raise Throttled(detail="Too many requests. Please try again later.")


class PublicWebsiteEnquiryCreateView(PublicIntakeView):
    intake_scope = "web-enquiry"
    """Submit a public website enquiry/contact request (supports Idempotency-Key)."""

    @extend_schema(
        summary="Submit public hospital website enquiry (FR-WEB)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=False,
                type=str,
            )
        ],
        request=PublicEnquiryCreateSerializer,
        responses={
            200: PublicEnquiryReceiptSerializer,
            201: PublicEnquiryReceiptSerializer,
            400: dict,
            404: dict,
            409: dict,
            424: dict,
        },
        tags=["Public Website"],
    )
    def post(self, request):
        ser = PublicEnquiryCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        enquiry, replayed = submit_public_enquiry(request, ser.validated_data)
        return api_success(
            PublicEnquiryReceiptSerializer(enquiry).data,
            status=200 if replayed else 201,
            request=request,
        )


class PublicWebsiteAppointmentRequestCreateView(PublicIntakeView):
    intake_scope = "web-appointment"
    """Submit an unauthenticated callback/appointment request awaiting Reception confirmation."""

    @extend_schema(
        summary="Submit public website appointment request (FR-WEB)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=False,
                type=str,
            )
        ],
        request=PublicAppointmentRequestCreateSerializer,
        responses={
            200: PublicAppointmentRequestReceiptSerializer,
            201: PublicAppointmentRequestReceiptSerializer,
            400: dict,
            404: dict,
            409: dict,
            424: dict,
        },
        tags=["Public Website"],
    )
    def post(self, request):
        ser = PublicAppointmentRequestCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        req_obj, replayed = submit_public_appointment_request(
            request, ser.validated_data
        )
        return api_success(
            PublicAppointmentRequestReceiptSerializer(req_obj).data,
            status=200 if replayed else 201,
            request=request,
        )


class AdminWebsitePageCollectionView(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {
        "GET": [("FR-WEB", "page", PermissionAction.VIEW)],
        "POST": [("FR-WEB", "page", PermissionAction.CREATE)],
    }
    allowed_workspaces = WEBSITE_CMS_WORKSPACES
    allowed_role_codes = WEBSITE_CMS_ROLE_CODES
    audit_resource_type = "WebsitePage"

    @extend_schema(
        summary="List website CMS pages for staff management (FR-WEB)",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: WebsitePageSerializer(many=True), 401: dict, 403: dict},
        tags=["Website CMS"],
    )
    def get(self, request):
        qs = list_admin_pages(request, status_filter=request.query_params.get("status"))
        return paginate_queryset(qs, request, WebsitePageSerializer)

    @extend_schema(
        summary="Create draft website CMS page (FR-WEB)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=WebsitePageCreateSerializer,
        responses={
            200: WebsitePageSerializer,
            201: WebsitePageSerializer,
            400: dict,
            401: dict,
            403: dict,
            409: dict,
        },
        tags=["Website CMS"],
    )
    def post(self, request):
        ser = WebsitePageCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        page, replayed = create_website_page(request, ser.validated_data)
        return api_success(
            WebsitePageSerializer(page).data,
            status=200 if replayed else 201,
            request=request,
        )


class AdminWebsitePageDetailView(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {
        "PATCH": [("FR-WEB", "page", PermissionAction.UPDATE)],
    }
    allowed_workspaces = WEBSITE_CMS_WORKSPACES
    allowed_role_codes = WEBSITE_CMS_ROLE_CODES
    audit_resource_type = "WebsitePage"

    @extend_schema(
        summary="Update website CMS page content (FR-WEB)",
        request=WebsitePageUpdateSerializer,
        responses={200: WebsitePageSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Website CMS"],
    )
    def patch(self, request, page_id: str):
        ser = WebsitePageUpdateSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        page = update_website_page(request, page_id, ser.validated_data)
        return api_success(WebsitePageSerializer(page).data, request=request)


class AdminWebsitePagePublishView(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {
        "POST": [("FR-WEB", "page", PermissionAction.APPROVE)],
    }
    allowed_workspaces = WEBSITE_CMS_WORKSPACES
    allowed_role_codes = ("R-01", "R-02")
    audit_resource_type = "WebsitePage"

    @extend_schema(
        summary="Publish, unpublish, or archive website CMS page (FR-WEB)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=WebsitePublishActionSerializer,
        responses={200: WebsitePageSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Website CMS"],
    )
    def post(self, request, page_id: str):
        ser = WebsitePublishActionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        extra = {"unpublish": "cancel", "archive": "reverse"}.get(ser.validated_data["action"])
        if extra:
            from apps.iam.permissions import check_portal_permission
            check_portal_permission(request, required_permissions=[("FR-WEB", "publication", extra)],
                allowed_workspaces=WEBSITE_CMS_WORKSPACES, audit_module_code="FR-WEB")
        page, _ = publish_website_page(request, page_id, ser.validated_data["action"])
        return api_success(WebsitePageSerializer(page).data, request=request)


class AdminWebsiteServiceCollectionView(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {
        "GET": [("FR-WEB", "service", PermissionAction.VIEW)],
        "POST": [("FR-WEB", "service", PermissionAction.CREATE)],
    }
    allowed_workspaces = WEBSITE_CMS_WORKSPACES
    allowed_role_codes = WEBSITE_CMS_ROLE_CODES
    audit_resource_type = "WebsiteServiceHighlight"

    @extend_schema(
        summary="List website service highlights for CMS management (FR-WEB)",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: WebsiteServiceHighlightSerializer(many=True), 401: dict, 403: dict},
        tags=["Website CMS"],
    )
    def get(self, request):
        qs = list_admin_services(request, status_filter=request.query_params.get("status"))
        return paginate_queryset(qs, request, WebsiteServiceHighlightSerializer)

    @extend_schema(
        summary="Create draft website service highlight (FR-WEB)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=WebsiteServiceHighlightCreateSerializer,
        responses={
            200: WebsiteServiceHighlightSerializer,
            201: WebsiteServiceHighlightSerializer,
            400: dict,
            401: dict,
            403: dict,
            409: dict,
        },
        tags=["Website CMS"],
    )
    def post(self, request):
        ser = WebsiteServiceHighlightCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        hl, replayed = create_website_service(request, ser.validated_data)
        return api_success(
            WebsiteServiceHighlightSerializer(hl).data,
            status=200 if replayed else 201,
            request=request,
        )


class AdminWebsiteServiceDetailView(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {
        "PATCH": [("FR-WEB", "service", PermissionAction.UPDATE)],
    }
    allowed_workspaces = WEBSITE_CMS_WORKSPACES
    allowed_role_codes = WEBSITE_CMS_ROLE_CODES
    audit_resource_type = "WebsiteServiceHighlight"

    @extend_schema(
        summary="Update website service highlight (FR-WEB)",
        request=WebsiteServiceHighlightUpdateSerializer,
        responses={200: WebsiteServiceHighlightSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Website CMS"],
    )
    def patch(self, request, highlight_id: str):
        ser = WebsiteServiceHighlightUpdateSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        hl = update_website_service(request, highlight_id, ser.validated_data)
        return api_success(WebsiteServiceHighlightSerializer(hl).data, request=request)


class AdminWebsiteServicePublishView(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {
        "POST": [("FR-WEB", "service", PermissionAction.APPROVE)],
    }
    allowed_workspaces = WEBSITE_CMS_WORKSPACES
    allowed_role_codes = ("R-01", "R-02")
    audit_resource_type = "WebsiteServiceHighlight"

    @extend_schema(
        summary="Publish, unpublish, or archive website service highlight (FR-WEB)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=WebsitePublishActionSerializer,
        responses={200: WebsiteServiceHighlightSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
        tags=["Website CMS"],
    )
    def post(self, request, highlight_id: str):
        ser = WebsitePublishActionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        extra = {"unpublish": "cancel", "archive": "reverse"}.get(ser.validated_data["action"])
        if extra:
            from apps.iam.permissions import check_portal_permission
            check_portal_permission(request, required_permissions=[("FR-WEB", "publication", extra)],
                allowed_workspaces=WEBSITE_CMS_WORKSPACES, audit_module_code="FR-WEB")
        hl, _ = publish_website_service(
            request, highlight_id, ser.validated_data["action"]
        )
        return api_success(WebsiteServiceHighlightSerializer(hl).data, request=request)


class AdminWebsiteSettingsView(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {
        "GET": [("FR-WEB", "settings", PermissionAction.VIEW)],
        "PATCH": [("FR-WEB", "settings", PermissionAction.CONFIGURE)],
    }
    allowed_workspaces = WEBSITE_CMS_WORKSPACES
    allowed_role_codes = WEBSITE_CMS_ROLE_CODES
    audit_resource_type = "WebsiteSettings"

    @extend_schema(
        summary="Get website configuration settings with approved FR-ADM hospital contact (FR-WEB)",
        responses={200: WebsiteSettingsSerializer, 401: dict, 403: dict},
        tags=["Website CMS"],
    )
    def get(self, request):
        settings_obj = get_or_init_website_settings(request)
        return api_success(WebsiteSettingsSerializer(settings_obj).data, request=request)

    @extend_schema(
        summary="Update website configuration settings (FR-WEB)",
        request=WebsiteSettingsUpdateSerializer,
        responses={200: WebsiteSettingsSerializer, 400: dict, 401: dict, 403: dict},
        tags=["Website CMS"],
    )
    def patch(self, request):
        ser = WebsiteSettingsUpdateSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        if "status" in ser.validated_data:
            from apps.iam.permissions import check_portal_permission
            check_portal_permission(request, required_permissions=[("FR-WEB", "page", PermissionAction.APPROVE)],
                allowed_workspaces=WEBSITE_CMS_WORKSPACES, allowed_role_codes=("R-01", "R-02"),
                audit_module_code="FR-WEB")
        if ser.validated_data.get("status") in ("draft", "archived"):
            from apps.iam.permissions import check_portal_permission
            action = PermissionAction.CANCEL if ser.validated_data["status"] == "draft" else PermissionAction.REVERSE
            check_portal_permission(request, required_permissions=[("FR-WEB", "publication", action)],
                allowed_workspaces=WEBSITE_CMS_WORKSPACES, audit_module_code="FR-WEB")
        settings_obj = update_website_settings(request, ser.validated_data)
        return api_success(WebsiteSettingsSerializer(settings_obj).data, request=request)


class AdminWebsiteEnquiryListView(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"GET": [("FR-WEB", "enquiry", PermissionAction.VIEW)]}
    allowed_workspaces = WEBSITE_TRIAGE_WORKSPACES
    allowed_role_codes = WEBSITE_TRIAGE_ROLE_CODES
    audit_resource_type = "PublicEnquiry"

    @extend_schema(
        summary="List public website enquiries for staff triage (FR-WEB)",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: AdminPublicEnquirySerializer(many=True), 401: dict, 403: dict},
        tags=["Website CMS"],
    )
    def get(self, request):
        qs = list_admin_enquiries(request, status_filter=request.query_params.get("status"))
        return paginate_queryset(qs, request, AdminPublicEnquirySerializer)


class AdminWebsiteEnquiryUpdateView(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"POST": [("FR-WEB", "enquiry", PermissionAction.UPDATE)]}
    allowed_workspaces = WEBSITE_TRIAGE_WORKSPACES
    allowed_role_codes = ("R-01", "R-02", "R-05")
    audit_resource_type = "PublicEnquiry"

    @extend_schema(
        summary="Update or resolve a public website enquiry (FR-WEB)",
        request=AdminEnquiryUpdateSerializer,
        responses={200: AdminPublicEnquirySerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["Website CMS"],
    )
    def post(self, request, enquiry_id: str):
        ser = AdminEnquiryUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        enq = update_admin_enquiry(request, enquiry_id, ser.validated_data)
        return api_success(AdminPublicEnquirySerializer(enq).data, request=request)


class AdminWebsiteAppointmentRequestListView(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"GET": [("FR-WEB", "appointment_request", PermissionAction.VIEW)]}
    allowed_workspaces = WEBSITE_TRIAGE_WORKSPACES
    allowed_role_codes = WEBSITE_TRIAGE_ROLE_CODES
    audit_resource_type = "PublicAppointmentRequest"

    @extend_schema(
        summary="List public website appointment requests for Reception triage (FR-WEB)",
        parameters=[
            OpenApiParameter(name="status", required=False, type=str),
            OpenApiParameter(name="page", required=False, type=int),
            OpenApiParameter(name="page_size", required=False, type=int),
        ],
        responses={200: AdminPublicAppointmentRequestSerializer(many=True), 401: dict, 403: dict},
        tags=["Website CMS"],
    )
    def get(self, request):
        qs = list_admin_appointment_requests(
            request, status_filter=request.query_params.get("status")
        )
        return paginate_queryset(qs, request, AdminPublicAppointmentRequestSerializer)


class AdminWebsiteAppointmentRequestDecideView(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"POST": [("FR-WEB", "appointment_request", PermissionAction.APPROVE)]}
    allowed_workspaces = WEBSITE_TRIAGE_WORKSPACES
    allowed_role_codes = ("R-01", "R-05")
    audit_resource_type = "PublicAppointmentRequest"

    @extend_schema(
        summary="Triage or link a public website appointment request to a FR-APT booking (FR-WEB)",
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                location=OpenApiParameter.HEADER,
                required=True,
                type=str,
            )
        ],
        request=AdminAppointmentRequestDecideSerializer,
        responses={
            200: AdminPublicAppointmentRequestSerializer,
            400: dict,
            401: dict,
            403: dict,
            404: dict,
            409: dict,
            422: dict,
        },
        tags=["Website CMS"],
    )
    def post(self, request, req_id: str):
        ser = AdminAppointmentRequestDecideSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        req_obj, _ = decide_admin_appointment_request(request, req_id, ser.validated_data)
        return api_success(
            AdminPublicAppointmentRequestSerializer(req_obj).data, request=request
        )
