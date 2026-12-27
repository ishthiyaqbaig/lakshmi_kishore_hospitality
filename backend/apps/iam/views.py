from django.conf import settings
from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import Q
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView

from apps.administration.models import HospitalProfile
from apps.audit.models import AuditEvent, AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import api_error
from apps.common.openapi import api_error_schema, api_success_schema
from apps.common.queries import (
    paginate_queryset,
    parse_bool_param,
    parse_ordering_param,
)
from apps.common.responses import api_success

from .constants import V4_PORTALS
from .models import (
    AccountState,
    BreakGlassEligibility,
    BreakGlassEvent,
    BreakGlassPolicy,
    IdentityType,
    PatientEnrollmentChallenge,
    Permission,
    PermissionAction,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    UserSession,
    Workspace,
    WorkspaceGrant,
)
from .permissions import PortalPermission, check_portal_permission
from .serializers import (
    AdminWorkspaceCatalogSerializer,
    AdminWorkspaceGrantSummarySerializer,
    BreakGlassActivateSerializer,
    BreakGlassAuditEventSerializer,
    BreakGlassEndResponseSerializer,
    BreakGlassEndSerializer,
    BreakGlassGrantSerializer,
    BreakGlassPolicySerializer,
    BreakGlassPolicyWriteSerializer,
    BreakGlassReviewResponseSerializer,
    BreakGlassReviewSerializer,
    DemoPatientRegistrationRequestSerializer,
    LoginRequestSerializer,
    PasswordResetConfirmResponseSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestResponseSerializer,
    PasswordResetRequestSerializer,
    PasswordResetVerifyResponseSerializer,
    PasswordResetVerifySerializer,
    PatientEnrollmentCompleteResponseSerializer,
    PatientEnrollmentCompleteSerializer,
    PatientEnrollmentOtpRequestSerializer,
    PatientEnrollmentOtpResendSerializer,
    PatientEnrollmentOtpResponseSerializer,
    PatientEnrollmentOtpVerifiedResponseSerializer,
    PatientEnrollmentOtpVerifySerializer,
    PermissionCatalogSerializer,
    PortalSummarySerializer,
    RoleCatalogSerializer,
    UnifiedLoginRequestSerializer,
    UserCreateSerializer,
    UserProfilePatchSerializer,
    UserRoleAssignmentCreateSerializer,
    UserRoleAssignmentSummarySerializer,
    UserSessionSummarySerializer,
    UserSummarySerializer,
    WorkspaceGrantCreateSerializer,
    WorkspaceGrantSummarySerializer,
    WorkspaceSelectSerializer,
)
from .services import (
    BreakGlassDisabled,
    BreakGlassError,
    LoginError,
    PasswordRecoveryError,
    PatientEnrollmentError,
    PatientEnrollmentUnavailable,
    activate_break_glass,
    active_grants_for_user,
    admin_revoke_user_role,
    admin_revoke_user_session,
    admin_save_user_role,
    admin_save_user_state,
    admin_save_workspace_grant,
    authenticate_portal_login,
    authenticate_unified_login,
    break_glass_enabled,
    confirm_password_recovery,
    create_unlinked_patient_portal_account,
    end_break_glass,
    logout_session,
    request_password_recovery,
    request_patient_enrollment_otp,
    resend_patient_enrollment_otp,
    select_workspace_grant,
    verify_password_recovery,
    verify_patient_enrollment_challenge,
)


def _configured_patient_enrollment_hospital():
    """Use the deployment's configured tenant; never accept one from a client."""
    code = str(getattr(settings, "NEXTCARE_HOSPITAL_CODE", "")).strip()
    if not code:
        return None
    return HospitalProfile.objects.filter(hospital_code=code, is_active=True).first()


def _effective_permissions_for_grant(grant):
    """Return only permission bindings effective for the selected grant scope."""
    if grant is None:
        return []
    if grant.access_class == "restricted":
        # Account-scoped operations use explicit endpoint contracts, never the
        # R-14 clinical RolePermission catalogue.
        return []
    bindings = RolePermission.objects.select_related("permission").filter(
        role=grant.user_role.role
    )
    if grant.user_role.department_id:
        bindings = bindings.filter(
            Q(scope_type=ScopeType.HOSPITAL)
            | Q(scope_type=ScopeType.DEPARTMENT)
            | Q(scope_type=ScopeType.SELF)
        )
    else:
        bindings = bindings.filter(
            Q(scope_type=ScopeType.HOSPITAL) | Q(scope_type=ScopeType.SELF)
        )
    if grant.user_role.user.identity_type != "patient":
        bindings = bindings.exclude(scope_type=ScopeType.SELF)
    return [
        {
            "module_code": binding.permission.module_code,
            "resource_code": binding.permission.resource_code,
            "action": binding.permission.action,
            "scope_type": binding.scope_type,
        }
        for binding in bindings.order_by(
            "permission__module_code",
            "permission__resource_code",
            "permission__action",
            "scope_type",
        )
    ]


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfBootstrapView(APIView):
    """Issue the CSRF cookie required before an unauthenticated login POST."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        summary="Issue CSRF bootstrap cookie",
        responses={200: OpenApiTypes.OBJECT},
        tags=["Auth"],
    )
    def get(self, request):
        return api_success({"csrf_token": get_token(request)}, request=request)


class PublicPortalCatalogView(APIView):
    """Non-sensitive V4 portal list for the gateway shell (no user grants exposed)."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        summary="List V4 portal definitions",
        responses={200: PortalSummarySerializer(many=True)},
        tags=["Auth"],
    )
    def get(self, request):
        get_token(request)
        if Workspace.objects.exists():
            portals = [
                {
                    "index": ws.portal_index,
                    "slug": ws.slug,
                    "name": ws.name,
                    "audience": ws.audience,
                    "accent": ws.accent_hex,
                    "requires_grant": ws.requires_grant,
                }
                for ws in Workspace.objects.filter(is_enabled=True).order_by("portal_index")
            ]
        else:
            portals = V4_PORTALS
        return api_success(portals, request=request)


class DemoPatientRegistrationView(APIView):
    """Create a persisted patient identity for an explicitly enabled local demo only."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        summary="Register a demo patient",
        request=DemoPatientRegistrationRequestSerializer,
        responses={201: dict, 400: dict},
        tags=["Auth"],
    )
    def post(self, request):
        if not settings.NEXTCARE_ENABLE_DEMO_AUTH_FLOWS:
            # Do not expose an operational-looking OTP flow outside a deliberate
            # local demonstration. Real account recovery requires an approved
            # reset-delivery policy and provider integration.
            return api_error(
                code="RESOURCE_NOT_FOUND",
                message="Resource was not found.",
                status_code=404,
                request=request,
            )
        if str(request.data.get("otp", "")) != "123456":
            return api_error(code="INVALID_DEMO_OTP", message="Use the demo OTP 123456.", status_code=400, request=request)
        full_name = str(request.data.get("full_name", "")).strip()
        phone = str(request.data.get("phone", "")).strip()
        if len(full_name) < 2 or not phone.isdigit() or len(phone) != 10:
            return api_error(code="INVALID_PATIENT_DETAILS", message="Provide a name and valid 10-digit mobile number.", status_code=400, request=request)
        now = timezone.now()
        first_name, _, last_name = full_name.partition(" ")
        with transaction.atomic():
            user = User.objects.filter(username=phone, identity_type="patient").first()
            if user is None:
                user = User.objects.create_user(
                    username=phone,
                    first_name=first_name,
                    last_name=last_name,
                    phone=phone,
                    identity_type="patient",
                    account_state=AccountState.ACTIVE,
                    is_active=True,
                )
            else:
                user.first_name = first_name
                user.last_name = last_name
                user.phone = phone
                user.account_state = AccountState.ACTIVE
                user.is_active = True
            user.last_login_at = now
            user.save(update_fields=["first_name", "last_name", "phone", "account_state", "is_active", "last_login_at", "updated_at"])
            role = Role.objects.get(code="R-14")
            workspace = Workspace.objects.get(slug="patient")
            approver = User.objects.filter(username="demo.admin").first() or user
            assignment, _ = UserRole.objects.get_or_create(
                user=user,
                role=role,
                department=None,
                defaults={"valid_from": now, "assigned_by": approver, "is_active": True},
            )
            WorkspaceGrant.objects.get_or_create(
                user_role=assignment,
                workspace=workspace,
                defaults={"valid_from": now, "approved_by": approver},
            )
        return api_success(
            {"username": user.username, "phone": user.phone, "created_at": user.created_at, "last_login_at": user.last_login_at},
            request=request,
            status=201,
        )


@method_decorator(csrf_protect, name="dispatch")
class LoginView(APIView):
    """Centralized authentication endpoint serving all V4 department-specific logins."""

    permission_classes = [AllowAny]
    # A stale/expired session cookie must never block a fresh credential login.
    # The submitted credentials are the only authentication input for this endpoint.
    authentication_classes = []

    @extend_schema(
        summary="Authenticate user into requested V4 portal",
        request=LoginRequestSerializer,
        responses={200: dict, 400: dict, 401: dict, 403: dict},
        tags=["Auth"],
    )
    def post(self, request):
        serializer = LoginRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            user, matching_grant, _ = authenticate_portal_login(
                request,
                username=serializer.validated_data["username"],
                password=serializer.validated_data["password"],
                workspace_slug=serializer.validated_data["workspace_slug"],
            )
        except LoginError as exc:
            return api_error(
                code=exc.code,
                message=exc.message,
                status_code=exc.status_code,
                request=request,
            )

        workspace = matching_grant.workspace
        return api_success(
            {
                "user": {
                    "id": str(user.id),
                    "username": user.username,
                    "full_name": user.full_name,
                    "identity_type": user.identity_type,
                },
                "active_workspace": {
                    "grant_id": str(matching_grant.id),
                    "slug": workspace.slug,
                    "name": workspace.name,
                    "portal_index": workspace.portal_index,
                    "audience": workspace.audience,
                    "role_code": matching_grant.user_role.role.code,
                    "role_name": matching_grant.user_role.role.name,
                    "department_id": (
                        str(matching_grant.user_role.department_id)
                        if matching_grant.user_role.department_id
                        else None
                    ),
                    "department_name": (
                        matching_grant.user_role.department.name
                        if matching_grant.user_role.department
                        else None
                    ),
                },
            },
            request=request,
        )


@method_decorator(csrf_protect, name="dispatch")
class UnifiedLoginView(APIView):
    """Email/username login that resolves a user's authorised default workspace."""

    permission_classes = [AllowAny]
    # See LoginView: do not attempt to validate a pre-existing session here.
    authentication_classes = []

    @extend_schema(
        summary="Authenticate and resolve an authorised default workspace",
        request=UnifiedLoginRequestSerializer,
        responses={200: dict, 400: dict, 401: dict, 403: dict},
        tags=["Auth"],
    )
    def post(self, request):
        serializer = UnifiedLoginRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user, matching_grant, _ = authenticate_unified_login(
                request,
                identifier=serializer.validated_data["identifier"],
                password=serializer.validated_data["password"],
                audience=serializer.validated_data["audience"],
            )
        except LoginError as exc:
            return api_error(code=exc.code, message=exc.message, status_code=exc.status_code, request=request)
        workspace = matching_grant.workspace
        return api_success({
            "user": {"id": str(user.id), "username": user.username, "full_name": user.full_name, "identity_type": user.identity_type},
            "active_workspace": {"grant_id": str(matching_grant.id), "slug": workspace.slug, "name": workspace.name, "portal_index": workspace.portal_index, "audience": workspace.audience, "role_code": matching_grant.user_role.role.code},
        }, request=request)


@method_decorator(csrf_protect, name="dispatch")
class PasswordResetRequestView(APIView):
    """Start reset without leaking whether the requested account exists."""

    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="iam_password_recovery_request",
        request=PasswordResetRequestSerializer,
        responses={
            202: api_success_schema("PasswordRecoveryRequestEnvelope", PasswordResetRequestResponseSerializer()),
            400: api_error_schema(),
            403: api_error_schema(),
        },
        tags=["Auth"],
    )
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        challenge_id = request_password_recovery(request, **serializer.validated_data)
        return api_success(
            {"accepted": True, "challenge_id": str(challenge_id), "message": "If the account is eligible, recovery instructions have been sent."},
            request=request,
            status=202,
        )


@method_decorator(csrf_protect, name="dispatch")
class PasswordResetVerifyView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="iam_password_recovery_verify",
        request=PasswordResetVerifySerializer,
        responses={
            200: api_success_schema("PasswordRecoveryVerifyEnvelope", PasswordResetVerifyResponseSerializer()),
            400: api_error_schema(),
            403: api_error_schema(),
        },
        tags=["Auth"],
    )
    def post(self, request):
        serializer = PasswordResetVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            proof = verify_password_recovery(request, **serializer.validated_data)
        except PasswordRecoveryError:
            return api_error(code="INVALID_RECOVERY_CHALLENGE", message="Recovery verification could not be completed.", status_code=400, request=request)
        return api_success({"reset_proof": proof}, request=request)


@method_decorator(csrf_protect, name="dispatch")
class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="iam_password_recovery_confirm",
        request=PasswordResetConfirmSerializer,
        responses={
            200: api_success_schema("PasswordRecoveryConfirmEnvelope", PasswordResetConfirmResponseSerializer()),
            400: api_error_schema(),
            403: api_error_schema(),
        },
        tags=["Auth"],
    )
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            confirm_password_recovery(request, **serializer.validated_data)
        except PasswordRecoveryError:
            return api_error(code="INVALID_RECOVERY_CHALLENGE", message="Password reset could not be completed.", status_code=400, request=request)
        return api_success({"reset": True}, request=request)


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="End authenticated session",
        request=None,
        responses={200: dict, 401: dict},
        tags=["Auth"],
    )
    def post(self, request):
        logout_session(request)
        return api_success({"logged_out": True}, request=request)


@method_decorator(csrf_protect, name="dispatch")
class BreakGlassActivateView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)

    @extend_schema(
        operation_id="iam_break_glass_grant_create",
        request=BreakGlassActivateSerializer,
        responses={
            201: api_success_schema("BreakGlassGrantCreateEnvelope", BreakGlassGrantSerializer()),
            400: api_error_schema(),
            401: api_error_schema(),
            403: api_error_schema(),
            503: api_error_schema(),
        },
        tags=["IAM Break-Glass"],
    )
    def post(self, request):
        serializer = BreakGlassActivateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        request_audit = record_audit_event(
            request=request, actor_user=request.user, actor_role_code="R-03",
            action="break_glass.requested", module_code="FR-IAM",
            resource_type="Patient", resource_id=serializer.validated_data["patient_id"],
            patient_id=serializer.validated_data["patient_id"],
            outcome=AuditOutcome.SUCCESS, reason=serializer.validated_data["reason_code"],
        )
        request.break_glass_request_audit_id = request_audit.id
        try:
            event = activate_break_glass(request, **{key: value for key, value in serializer.validated_data.items() if key != "confirm_emergency_need"})
        except BreakGlassDisabled as exc:
            record_audit_event(request=request, actor_user=request.user, actor_role_code="R-03", action="break_glass.activation_denied", module_code="FR-IAM", resource_type="BreakGlassEvent", outcome=AuditOutcome.DENIED, reason="feature_disabled")
            return api_error(code="BREAK_GLASS_DISABLED", message=str(exc), status_code=503, request=request)
        except BreakGlassError as exc:
            record_audit_event(request=request, actor_user=request.user, actor_role_code="R-03", action="break_glass.activation_denied", module_code="FR-IAM", resource_type="BreakGlassEvent", outcome=AuditOutcome.DENIED, reason="activation_denied")
            return api_error(code="BREAK_GLASS_DENIED", message=str(exc), status_code=403, request=request)
        return api_success(BreakGlassGrantSerializer(event).data, request=request, status=201)


class BreakGlassActiveView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="iam_break_glass_active_grants_list",
        request=None,
        responses={200: api_success_schema("BreakGlassActiveGrantsEnvelope", BreakGlassGrantSerializer(many=True)), 401: api_error_schema(), 403: api_error_schema()},
        tags=["IAM Break-Glass"],
    )
    def get(self, request):
        session = getattr(request, "auth", None)
        grant = active_grants_for_user(request.user).filter(
            id=getattr(session, "active_grant_id", None)
        ).select_related("workspace", "user_role__role", "user_role__department").first()
        if grant is None:
            return api_error(code="BREAK_GLASS_ACCESS_FORBIDDEN", message="An active authorized workspace grant is required.", status_code=403, request=request)
        if grant.workspace.slug == "doctor" and grant.user_role.role.code == "R-03":
            queryset = BreakGlassEvent.objects.filter(
                user=request.user, user_session=session,
                workspace_grant=grant,
                policy__isnull=False, policy_version__isnull=False,
                ended_at__isnull=True, revoked_at__isnull=True,
                expires_at__gt=timezone.now(),
            ).order_by("-started_at", "id") if break_glass_enabled() else BreakGlassEvent.objects.none()
        else:
            record_audit_event(request=request, actor_user=request.user, action="break_glass.monitor_denied", module_code="FR-IAM", resource_type="BreakGlassEvent", outcome=AuditOutcome.DENIED, reason="grant_monitoring_permission_not_approved")
            return api_error(code="BREAK_GLASS_ADMIN_PERMISSION_NOT_APPROVED", message="Administrative grant monitoring requires an approved grant-specific IAM permission.", status_code=403, request=request)
        return paginate_queryset(queryset, request, BreakGlassGrantSerializer)


class BreakGlassGrantMineView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)

    @extend_schema(
        operation_id="iam_break_glass_my_grants_list",
        request=None,
        responses={200: api_success_schema("BreakGlassMyGrantsEnvelope", BreakGlassGrantSerializer(many=True)), 401: api_error_schema(), 403: api_error_schema()},
        tags=["IAM Break-Glass"],
    )
    def get(self, request):
        department = request.active_grant.user_role.department
        if department is None:
            return api_error(code="BREAK_GLASS_HOSPITAL_SCOPE_REQUIRED", message="A clinical hospital scope is required.", status_code=403, request=request)
        queryset = BreakGlassEvent.objects.filter(
            user=request.user, hospital_id=department.hospital_id
        ).order_by("-started_at", "id")
        return paginate_queryset(queryset, request, BreakGlassGrantSerializer)


@method_decorator(csrf_protect, name="dispatch")
class BreakGlassGrantRevokeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="iam_break_glass_grant_revoke",
        request=None,
        responses={401: api_error_schema(), 403: api_error_schema()},
        tags=["IAM Break-Glass"],
    )
    def post(self, request, event_id):
        record_audit_event(request=request, actor_user=request.user, action="break_glass.revocation_denied", module_code="FR-IAM", resource_type="BreakGlassEvent", outcome=AuditOutcome.DENIED, reason="grant_revocation_permission_not_approved")
        return api_error(code="BREAK_GLASS_ADMIN_PERMISSION_NOT_APPROVED", message="Administrative grant revocation requires an approved grant-specific IAM permission.", status_code=403, request=request)


class BreakGlassGrantEventsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="iam_break_glass_grant_events_list",
        request=None,
        responses={200: api_success_schema("BreakGlassGrantEventsEnvelope", BreakGlassAuditEventSerializer(many=True)), 401: api_error_schema(), 403: api_error_schema(), 404: api_error_schema()},
        tags=["IAM Break-Glass"],
    )
    def get(self, request, event_id):
        event = get_object_or_404(BreakGlassEvent, id=event_id)
        current = active_grants_for_user(request.user).filter(
            id=getattr(request.auth, "active_grant_id", None)
        ).select_related("workspace", "user_role__role", "user_role__department").first()
        owns_as_doctor = bool(
            event.user_id == request.user.id
            and current
            and current.workspace.slug == "doctor"
            and current.user_role.role.code == "R-03"
            and event.workspace_grant_id == current.id
        )
        if not owns_as_doctor:
            return api_error(code="BREAK_GLASS_EVENT_FORBIDDEN", message="Grant event history is not available to this account.", status_code=403, request=request)
        events = AuditEvent.objects.filter(
            module_code="FR-IAM", resource_type="BreakGlassEvent", resource_id=event.id
        ).order_by("event_time", "id").values(
            "id", "event_time", "action", "outcome", "actor_role_code", "reason"
        )
        return paginate_queryset(events, request, BreakGlassAuditEventSerializer)


@method_decorator(csrf_protect, name="dispatch")
class BreakGlassEndView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="iam_break_glass_grant_end",
        request=BreakGlassEndSerializer,
        responses={200: api_success_schema("BreakGlassGrantEndEnvelope", BreakGlassEndResponseSerializer()), 400: api_error_schema(), 401: api_error_schema(), 403: api_error_schema(), 404: api_error_schema()},
        tags=["IAM Break-Glass"],
    )
    def post(self, request, event_id):
        session = getattr(request, "auth", None)
        grant = active_grants_for_user(request.user).filter(
            id=getattr(session, "active_grant_id", None), workspace__slug="doctor",
            user_role__role__code="R-03",
        ).first()
        if grant is None:
            return api_error(code="BREAK_GLASS_ACCESS_FORBIDDEN", message="An active Doctor workspace grant is required.", status_code=403, request=request)
        if not grant.user_role.department_id:
            return api_error(code="BREAK_GLASS_HOSPITAL_SCOPE_REQUIRED", message="A clinical department scope is required.", status_code=403, request=request)
        event = get_object_or_404(
            BreakGlassEvent, id=event_id, user=request.user,
            user_session=session, user_role__role__code="R-03",
            hospital_id=grant.user_role.department.hospital_id,
        )
        if event.workspace_grant_id not in (None, grant.id):
            return api_error(code="BREAK_GLASS_EVENT_FORBIDDEN", message="This grant is bound to a different Doctor workspace assignment.", status_code=403, request=request)
        serializer = BreakGlassEndSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event = end_break_glass(request, event=event, reason=serializer.validated_data["reason"])
        return api_success({"id": str(event.id), "status": "ended", "ended_at": event.ended_at}, request=request)


@method_decorator(csrf_protect, name="dispatch")
class BreakGlassReviewView(APIView):
    """Independent retrospective review; an actor can never review their own event."""

    permission_classes = [PortalPermission]
    required_permissions = [("FR-IAM", "users", PermissionAction.ADMINISTER_ACCESS)]
    allowed_workspaces = ("administration",)

    @extend_schema(
        operation_id="iam_break_glass_grant_review",
        request=BreakGlassReviewSerializer,
        responses={200: api_success_schema("BreakGlassGrantReviewEnvelope", BreakGlassReviewResponseSerializer()), 400: api_error_schema(), 401: api_error_schema(), 403: api_error_schema(), 404: api_error_schema(), 409: api_error_schema()},
        tags=["IAM Break-Glass"],
    )
    def post(self, request, event_id):
        department = getattr(request.active_grant.user_role, "department", None)
        if department is None:
            return api_error(code="BREAK_GLASS_HOSPITAL_SCOPE_REQUIRED", message="A hospital-scoped administration grant is required.", status_code=403, request=request)
        event = get_object_or_404(BreakGlassEvent, id=event_id, hospital_id=department.hospital_id)
        if event.user_id == request.user.id:
            return api_error(code="BREAK_GLASS_SELF_REVIEW_FORBIDDEN", message="Emergency access cannot be reviewed by the clinician who activated it.", status_code=403, request=request)
        if event.reviewed_at is not None:
            return api_error(code="BREAK_GLASS_ALREADY_REVIEWED", message="Emergency access has already been reviewed.", status_code=409, request=request)
        serializer = BreakGlassReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event.reviewed_by = request.user
        event.reviewed_at = timezone.now()
        event.review_outcome = serializer.validated_data["outcome"]
        event.save(update_fields=["reviewed_by", "reviewed_at", "review_outcome"])
        record_audit_event(request=request, actor_user=request.user, action="break_glass.reviewed", module_code="FR-IAM", resource_type="BreakGlassEvent", resource_id=event.id, patient_id=event.patient_id, outcome=AuditOutcome.SUCCESS, reason=serializer.validated_data["outcome"])
        return api_success({"id": str(event.id), "review_outcome": event.review_outcome, "reviewed_at": event.reviewed_at}, request=request)


class BreakGlassPolicyBaseView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-IAM", "users", PermissionAction.ADMINISTER_ACCESS)]
    allowed_workspaces = ("administration",)

    def qs(self, request):
        department = getattr(request.active_grant.user_role, "department", None)
        return BreakGlassPolicy.objects.filter(hospital_id=department.hospital_id) if department else BreakGlassPolicy.objects.none()


class BreakGlassPolicyActiveView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("doctor",)
    allowed_role_codes = ("R-03",)

    @extend_schema(
        operation_id="iam_break_glass_policy_active_retrieve",
        request=None,
        responses={200: api_success_schema("BreakGlassActivePolicyEnvelope", BreakGlassPolicySerializer(allow_null=True)), 401: api_error_schema(), 403: api_error_schema()},
        tags=["IAM Break-Glass"],
    )
    def get(self, request):
        if not break_glass_enabled():
            return api_success(None, request=request)
        from .services import active_grants_for_user
        session = getattr(request, "auth", None)
        grant = active_grants_for_user(request.user).filter(id=getattr(session, "active_grant_id", None)).select_related("user_role__department").first()
        hospital_id = grant.user_role.department.hospital_id if grant and grant.user_role.department_id else None
        policy = BreakGlassPolicy.objects.filter(hospital_id=hospital_id, status="published", enabled=True).first() if hospital_id else None
        return api_success(BreakGlassPolicySerializer(policy).data if policy else None, request=request)


@method_decorator(csrf_protect, name="dispatch")
class BreakGlassPolicyListView(BreakGlassPolicyBaseView):
    @extend_schema(
        operation_id="iam_break_glass_policies_list",
        request=None,
        responses={200: api_success_schema("BreakGlassPoliciesListEnvelope", BreakGlassPolicySerializer(many=True)), 401: api_error_schema(), 403: api_error_schema()},
        tags=["IAM Break-Glass"],
    )
    def get(self, request):
        return api_success(BreakGlassPolicySerializer(self.qs(request).order_by("-version"), many=True).data, request=request)

    @extend_schema(
        operation_id="iam_break_glass_policy_create",
        request=BreakGlassPolicyWriteSerializer,
        responses={201: api_success_schema("BreakGlassPolicyCreateEnvelope", BreakGlassPolicySerializer()), 400: api_error_schema(), 401: api_error_schema(), 403: api_error_schema()},
        tags=["IAM Break-Glass"],
    )
    def post(self, request):
        department = getattr(request.active_grant.user_role, "department", None)
        if not department:
            return api_error(code="BREAK_GLASS_HOSPITAL_SCOPE_REQUIRED", message="Active administration grant requires a hospital department scope.", status_code=403, request=request)
        serializer = BreakGlassPolicyWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            latest = self.qs(request).select_for_update().order_by("-version").first()
            policy = BreakGlassPolicy.objects.create(hospital_id=department.hospital_id, version=(latest.version + 1 if latest else 1), status="draft", cross_hospital_enabled=False, **serializer.validated_data)
        record_audit_event(request=request, actor_user=request.user, action="break_glass.policy_created", module_code="FR-IAM", resource_type="BreakGlassPolicy", resource_id=policy.id, outcome=AuditOutcome.SUCCESS)
        return api_success(BreakGlassPolicySerializer(policy).data, request=request, status=201)


@method_decorator(csrf_protect, name="dispatch")
class BreakGlassPolicyDetailView(BreakGlassPolicyBaseView):
    @extend_schema(
        operation_id="iam_break_glass_policy_update",
        request=BreakGlassPolicyWriteSerializer(partial=True),
        responses={200: api_success_schema("BreakGlassPolicyUpdateEnvelope", BreakGlassPolicySerializer()), 400: api_error_schema(), 401: api_error_schema(), 403: api_error_schema(), 404: api_error_schema(), 409: api_error_schema()},
        tags=["IAM Break-Glass"],
    )
    def patch(self, request, policy_id):
        policy = get_object_or_404(self.qs(request), id=policy_id)
        if policy.status != "draft":
            return api_error(code="BREAK_GLASS_POLICY_LOCKED", message="Only draft policies may be changed.", status_code=409, request=request)
        serializer = BreakGlassPolicyWriteSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        for field, value in serializer.validated_data.items():
            setattr(policy, field, value)
        policy.save()
        record_audit_event(request=request, actor_user=request.user, action="break_glass.policy_updated", module_code="FR-IAM", resource_type="BreakGlassPolicy", resource_id=policy.id, outcome=AuditOutcome.SUCCESS)
        return api_success(BreakGlassPolicySerializer(policy).data, request=request)


@method_decorator(csrf_protect, name="dispatch")
class BreakGlassPolicyLifecycleView(BreakGlassPolicyBaseView):
    expected_status = next_status = action_name = ""

    @extend_schema(
        request=None,
        responses={200: api_success_schema("BreakGlassPolicyLifecycleEnvelope", BreakGlassPolicySerializer()), 401: api_error_schema(), 403: api_error_schema(), 404: api_error_schema(), 409: api_error_schema()},
        tags=["IAM Break-Glass"],
    )
    def post(self, request, policy_id):
        with transaction.atomic():
            policy = get_object_or_404(self.qs(request).select_for_update(), id=policy_id)
            if policy.status != self.expected_status:
                return api_error(code="BREAK_GLASS_POLICY_TRANSITION_INVALID", message=f"Policy must be {self.expected_status} before it can be {self.next_status}.", status_code=409, request=request)
            if self.next_status == "approved" and policy.submitted_by_id == request.user.id:
                return api_error(code="BREAK_GLASS_POLICY_SELF_APPROVAL_FORBIDDEN", message="The submitting administrator cannot approve this policy.", status_code=403, request=request)
            now = timezone.now()
            policy.status = self.next_status
            if self.next_status == "submitted":
                policy.submitted_by, policy.submitted_at = request.user, now
            elif self.next_status == "approved":
                policy.approved_by, policy.approved_at = request.user, now
            else:
                BreakGlassPolicy.objects.filter(hospital_id=policy.hospital_id, status="published").exclude(id=policy.id).update(status="superseded")
                policy.published_by, policy.published_at = request.user, now
            policy.save()
        record_audit_event(request=request, actor_user=request.user, action=f"break_glass.policy_{self.action_name}", module_code="FR-IAM", resource_type="BreakGlassPolicy", resource_id=policy.id, outcome=AuditOutcome.SUCCESS)
        return api_success(BreakGlassPolicySerializer(policy).data, request=request)


class BreakGlassPolicySubmitView(BreakGlassPolicyLifecycleView):
    expected_status, next_status, action_name = "draft", "submitted", "submitted"

class BreakGlassPolicyApproveView(BreakGlassPolicyLifecycleView):
    expected_status, next_status, action_name = "submitted", "approved", "approved"

class BreakGlassPolicyPublishView(BreakGlassPolicyLifecycleView):
    expected_status, next_status, action_name = "approved", "published", "published"


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Get current user and active workspace",
        responses={200: dict, 401: dict},
        tags=["Auth"],
    )
    def get(self, request):
        active_grant_id = request.session.get("active_grant_id")
        active_grant = None
        if active_grant_id:
            active_grant = (
                active_grants_for_user(request.user).filter(id=active_grant_id).first()
            )
        if request.user.identity_type == IdentityType.PATIENT:
            active_grant = check_portal_permission(
                request,
                allowed_workspaces=("patient",),
                allowed_role_codes=("R-14",),
                restricted_patient_operation="account_profile.view",
                audit_module_code="FR-IAM",
                audit_resource_type="PatientAccountProfile",
            )
        return api_success(
            {
                "id": str(request.user.id),
                "username": request.user.username,
                "full_name": request.user.full_name,
                "identity_type": request.user.identity_type,
                "account_profile": (
                    {
                        "id": str(request.user.id),
                        "full_name": request.user.full_name,
                        "mobile": request.user.phone,
                        "email": request.user.email,
                        "account_state": request.user.account_state,
                        "access_class": active_grant.access_class if active_grant else None,
                        "clinical_linked": hasattr(request.user, "patient_profile"),
                    }
                    if request.user.identity_type == "patient"
                    else None
                ),
                "last_login_at": request.user.last_login_at,
                "roles": list(
                    active_grants_for_user(request.user)
                    .values_list("user_role__role__code", flat=True)
                    .distinct()
                ),
                "effective_permissions": _effective_permissions_for_grant(active_grant),
                "active_workspace": (
                    {
                        "grant_id": str(active_grant.id),
                        "slug": active_grant.workspace.slug,
                        "name": active_grant.workspace.name,
                        "portal_index": active_grant.workspace.portal_index,
                        "audience": active_grant.workspace.audience,
                        "role_code": active_grant.user_role.role.code,
                        "role_name": active_grant.user_role.role.name,
                        "department_id": (
                            str(active_grant.user_role.department_id)
                            if active_grant.user_role.department_id
                            else None
                        ),
                        "department_name": (
                            active_grant.user_role.department.name
                            if active_grant.user_role.department
                            else None
                        ),
                    }
                    if active_grant
                    else None
                ),
            },
            request=request,
        )


class PatientEnrollmentOtpRequestView(APIView):
    """Submit a random OTP to the configured tenant's phone enrollment flow."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @method_decorator(csrf_protect)
    @extend_schema(
        summary="Request a Patient Portal enrollment OTP",
        request=PatientEnrollmentOtpRequestSerializer,
        responses={202: PatientEnrollmentOtpResponseSerializer, 400: dict},
        tags=["Auth"],
    )
    def post(self, request):
        serializer = PatientEnrollmentOtpRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        challenge_id = request_patient_enrollment_otp(
            request,
            identifier=serializer.validated_data["phone"],
            hospital=_configured_patient_enrollment_hospital(),
        )
        return api_success(
            {
                "challenge_id": challenge_id,
                "accepted": True,
                "message": "If enrollment is eligible and delivery is available, a code will be sent.",
            },
            request=request,
            status=202,
        )


class PatientEnrollmentOtpResendView(APIView):
    """Resend without disclosing whether a phone or challenge is eligible."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @method_decorator(csrf_protect)
    @extend_schema(
        summary="Resend a Patient Portal enrollment OTP",
        request=PatientEnrollmentOtpResendSerializer,
        responses={202: PatientEnrollmentOtpResponseSerializer, 400: dict},
        tags=["Auth"],
    )
    def post(self, request):
        serializer = PatientEnrollmentOtpResendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        accepted = resend_patient_enrollment_otp(
            request,
            challenge_id=serializer.validated_data["challenge_id"],
            identifier=serializer.validated_data["phone"],
            hospital=_configured_patient_enrollment_hospital(),
        )
        return api_success(
            {
                "challenge_id": serializer.validated_data["challenge_id"],
                "accepted": accepted,
                "message": "If the request is eligible and delivery is available, a code will be sent.",
            },
            request=request,
            status=202,
        )


class PatientEnrollmentOtpVerifyView(APIView):
    """Verify the phone challenge without creating an IAM or clinical account."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @method_decorator(csrf_protect)
    @extend_schema(
        summary="Verify a Patient Portal enrollment OTP",
        request=PatientEnrollmentOtpVerifySerializer,
        responses={200: PatientEnrollmentOtpVerifiedResponseSerializer, 400: dict},
        tags=["Auth"],
    )
    def post(self, request):
        serializer = PatientEnrollmentOtpVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            verify_patient_enrollment_challenge(
                challenge_id=serializer.validated_data["challenge_id"],
                identifier=serializer.validated_data["phone"],
                otp=serializer.validated_data["otp"],
                hospital=_configured_patient_enrollment_hospital(),
                request=request,
            )
        except PatientEnrollmentError:
            return api_error(
                code="PATIENT_ENROLLMENT_INVALID",
                message="The enrollment code is invalid or expired.",
                status_code=400,
                request=request,
            )
        return api_success(
            {
                "challenge_id": serializer.validated_data["challenge_id"],
                "verified": True,
            },
            request=request,
        )


class PatientEnrollmentCompleteView(APIView):
    """Complete phone verification and restricted IAM grant provisioning."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @method_decorator(csrf_protect)
    @extend_schema(
        summary="Complete Patient Portal account enrollment",
        request=PatientEnrollmentCompleteSerializer,
        responses={201: PatientEnrollmentCompleteResponseSerializer, 400: dict, 503: dict},
        tags=["Auth"],
    )
    def post(self, request):
        serializer = PatientEnrollmentCompleteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        hospital = _configured_patient_enrollment_hospital()
        if hospital is None:
            return api_error(
                code="PATIENT_ENROLLMENT_UNAVAILABLE",
                message="Patient account enrollment is temporarily unavailable.",
                status_code=503,
                request=request,
            )
        try:
            user = create_unlinked_patient_portal_account(
                challenge_id=values["challenge_id"],
                identifier=values["phone"],
                otp=values["otp"],
                first_name=values["first_name"],
                last_name=values.get("last_name", ""),
                password=values["password"],
                hospital=hospital,
                request=request,
            )
        except PatientEnrollmentUnavailable:
            return api_error(
                code="PATIENT_ENROLLMENT_UNAVAILABLE",
                message="Patient account enrollment is temporarily unavailable.",
                status_code=503,
                request=request,
            )
        except PatientEnrollmentError:
            return api_error(
                code="PATIENT_ENROLLMENT_INVALID",
                message="The enrollment request could not be completed.",
                status_code=400,
                request=request,
            )
        return api_success(
            {
                "user_id": user.id,
                "username": user.username,
                "enrollment_status": "restricted",
                "workspace_slug": "patient",
            },
            request=request,
            status=201,
        )


class PatientEnrollmentStatusView(APIView):
    """Return only the authenticated patient's own enrollment/link state."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Get the authenticated patient's enrollment and portal-link status",
        responses={200: dict, 401: dict, 403: dict},
        tags=["Auth"],
    )
    def get(self, request):
        from apps.patients.models import Patient

        grant = check_portal_permission(
            request,
            allowed_workspaces=("patient",),
            allowed_role_codes=("R-14",),
            restricted_patient_operation="enrollment_status.view",
            audit_module_code="FR-IAM",
            audit_resource_type="PatientEnrollmentStatus",
        )
        linked = Patient.objects.filter(portal_user_id=request.user.id).exists()
        challenge = PatientEnrollmentChallenge.objects.filter(
            enrolled_user=request.user,
            **({"hospital_id": grant.hospital_id} if grant.access_class == "restricted" else {}),
        ).order_by("-created_at").first()
        status = "linked" if linked else "restricted" if grant.access_class == "restricted" else "unlinked"
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=grant.user_role.role.code,
            action="iam.patient_enrollment_status_viewed",
            module_code="FR-IAM",
            resource_type="PatientEnrollmentStatus",
            resource_id=request.user.id,
            outcome=AuditOutcome.SUCCESS,
        )
        return api_success(
            {
                "status": status,
                "access_class": grant.access_class,
                "clinical_linked": linked,
                "verified": bool(challenge and challenge.verified_at),
                "grant_active": grant.revoked_at is None,
            },
            request=request,
        )


class WorkspaceListView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="List authorized workspace grants",
        responses={200: WorkspaceGrantSummarySerializer(many=True), 401: dict},
        tags=["Auth"],
    )
    def get(self, request):
        grants = active_grants_for_user(request.user)
        if request.user.identity_type == IdentityType.PATIENT:
            active_session = getattr(request, "auth", None)
            active_id = getattr(active_session, "active_grant_id", None)
            current_grant = grants.filter(id=active_id).first() if active_id else None
            if current_grant and current_grant.access_class == "restricted":
                grants = grants.filter(id=current_grant.id)
        data = [
            {
                "grant_id": str(g.id),
                "workspace_slug": g.workspace.slug,
                "workspace_name": g.workspace.name,
                "portal_index": g.workspace.portal_index,
                "role_code": g.user_role.role.code,
                "department_id": (
                    str(g.user_role.department_id) if g.user_role.department_id else None
                ),
                "hospital_id": str(g.hospital_id) if g.hospital_id else None,
                "access_class": g.access_class,
            }
            for g in grants
        ]
        return api_success(data, request=request)


class WorkspaceSelectView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Switch active workspace grant",
        request=WorkspaceSelectSerializer,
        responses={200: dict, 401: dict, 403: dict},
        tags=["Auth"],
    )
    def post(self, request):
        serializer = WorkspaceSelectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        grant = select_workspace_grant(
            request, grant_id=serializer.validated_data["grant_id"]
        )
        return api_success(
            {
                "grant_id": str(grant.id),
                "workspace_slug": grant.workspace.slug,
                "workspace_name": grant.workspace.name,
                "portal_index": grant.workspace.portal_index,
                "role_code": grant.user_role.role.code,
                "department_id": (
                    str(grant.user_role.department_id)
                    if grant.user_role.department_id
                    else None
                ),
                "hospital_id": str(grant.hospital_id) if grant.hospital_id else None,
                "access_class": grant.access_class,
            },
            request=request,
        )


class RoleListView(APIView):
    """List authoritative NextCare roles for IAM oversight (R-01, R-15, R-16)."""

    permission_classes = [PortalPermission]
    required_permissions = [("FR-IAM", "roles", PermissionAction.VIEW)]
    allowed_role_codes = ("R-01", "R-15", "R-16")
    audit_module_code = "FR-IAM"
    audit_resource_type = "Role"

    @extend_schema(
        summary="List IAM roles",
        responses={200: RoleCatalogSerializer(many=True), 401: dict, 403: dict},
        tags=["IAM"],
    )
    def get(self, request):
        queryset = Role.objects.all()
        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(Q(code__icontains=search) | Q(name__icontains=search))
        is_active = parse_bool_param(request, "is_active")
        if is_active is not None:
            queryset = queryset.filter(is_active=is_active)
        ordering = parse_ordering_param(
            request,
            allowed=("code", "-code", "name", "-name"),
            default="code",
        )
        queryset = queryset.order_by(ordering)
        return paginate_queryset(queryset, request, RoleCatalogSerializer)


class PermissionListView(APIView):
    """List granular module/resource/action permissions for IAM oversight (R-01, R-15, R-16)."""

    permission_classes = [PortalPermission]
    required_permissions = [("FR-IAM", "permissions", PermissionAction.VIEW)]
    allowed_role_codes = ("R-01", "R-15", "R-16")
    audit_module_code = "FR-IAM"
    audit_resource_type = "Permission"

    @extend_schema(
        summary="List IAM permissions",
        responses={200: PermissionCatalogSerializer(many=True), 401: dict, 403: dict},
        tags=["IAM"],
    )
    def get(self, request):
        queryset = Permission.objects.all()
        module_code = (request.query_params.get("module_code") or "").strip()
        if module_code:
            queryset = queryset.filter(module_code=module_code)
        resource_code = (request.query_params.get("resource_code") or "").strip()
        if resource_code:
            queryset = queryset.filter(resource_code=resource_code)
        action = (request.query_params.get("action") or "").strip()
        if action:
            queryset = queryset.filter(action=action)
        ordering = parse_ordering_param(
            request,
            allowed=("module_code", "-module_code", "resource_code", "action"),
            default="module_code",
        )
        queryset = queryset.order_by(ordering, "resource_code", "action")
        return paginate_queryset(queryset, request, PermissionCatalogSerializer)


class UserListView(APIView):
    """List user profiles only for an authorized Administration IAM administrator."""

    permission_classes = [PortalPermission]
    required_permissions = [
        ("FR-IAM", "users", PermissionAction.ADMINISTER_ACCESS),
    ]
    allowed_workspaces = ("administration",)
    audit_module_code = "FR-IAM"
    audit_resource_type = "User"

    @extend_schema(
        summary="List IAM user profiles",
        responses={200: UserSummarySerializer(many=True), 401: dict, 403: dict},
        tags=["IAM"],
    )
    def get(self, request):
        queryset = User.objects.all().order_by("-created_at", "-id")
        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(username__icontains=search)
                | Q(email__icontains=search)
                | Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
            )
        account_state = (request.query_params.get("account_state") or "").strip()
        if account_state:
            if account_state not in AccountState.values:
                return api_error(
                    code="VALIDATION_ERROR",
                    message="Unsupported account_state.",
                    status_code=400,
                    request=request,
                )
            queryset = queryset.filter(account_state=account_state)
        return paginate_queryset(queryset, request, UserSummarySerializer)

    @extend_schema(
        summary="Provision an active IAM staff identity with role and workspace access",
        request=UserCreateSerializer,
        responses={201: UserSummarySerializer, 400: dict, 401: dict, 403: dict, 409: dict},
        tags=["IAM"],
    )
    def post(self, request):
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data.copy()
        initial_password = values.pop("initial_password")
        role = values.pop("role")
        workspace = values.pop("workspace")
        department = values.pop("department")
        values.pop("role_id")
        values.pop("workspace_id")
        values.pop("department_id", None)
        target_user = User(
            **values,
            identity_type="staff",
            account_state=AccountState.ACTIVE,
            is_active=True,
        )
        target_user.set_password(initial_password)
        target_user.password_changed_at = timezone.now()
        try:
            with transaction.atomic():
                created = admin_save_user_state(
                    actor_user=request.user,
                    target_user=target_user,
                    change=False,
                    active_grant=getattr(request, "active_grant", None),
                    request=request,
                )
                assignment = admin_save_user_role(
                    actor_user=request.user,
                    user_role=UserRole(
                        user=created,
                        role=role,
                        department=department,
                        valid_from=timezone.now(),
                        is_active=True,
                        assigned_by=request.user,
                    ),
                    active_grant=getattr(request, "active_grant", None),
                    request=request,
                )
                admin_save_workspace_grant(
                    actor_user=request.user,
                    grant=WorkspaceGrant(
                        user_role=assignment,
                        workspace=workspace,
                        valid_from=timezone.now(),
                        approved_by=request.user,
                    ),
                    change=False,
                    active_grant=getattr(request, "active_grant", None),
                    request=request,
                )
        except IntegrityError:
            return api_error(
                code="CONFLICT",
                message="A user with this username or email already exists.",
                status_code=409,
                request=request,
            )
        return api_success(UserSummarySerializer(created).data, request=request, status=201)


class UserDetailView(APIView):
    """Read or safely update one IAM user without exposing credentials or grants."""

    permission_classes = [PortalPermission]
    required_permissions = [
        ("FR-IAM", "users", PermissionAction.ADMINISTER_ACCESS),
    ]
    allowed_workspaces = ("administration",)
    audit_module_code = "FR-IAM"
    audit_resource_type = "User"

    @extend_schema(
        summary="Get IAM user profile",
        responses={200: UserSummarySerializer, 401: dict, 403: dict, 404: dict},
        tags=["IAM"],
    )
    def get(self, request, user_id):
        target_user = get_object_or_404(User, id=user_id)
        return api_success(UserSummarySerializer(target_user).data, request=request)

    @extend_schema(
        summary="Update safe IAM user profile or account state",
        request=UserProfilePatchSerializer,
        responses={200: UserSummarySerializer, 400: dict, 401: dict, 403: dict, 404: dict},
        tags=["IAM"],
    )
    def patch(self, request, user_id):
        with transaction.atomic():
            target_user = get_object_or_404(
                User.objects.select_for_update(), id=user_id
            )
            serializer = UserProfilePatchSerializer(
                data=request.data,
                instance=target_user,
                partial=True,
            )
            serializer.is_valid(raise_exception=True)

            previous_state = target_user.account_state
            previous_is_active = target_user.is_active
            for field, value in serializer.validated_data.items():
                if field == "account_state":
                    target_user.account_state = value
                    target_user.is_active = value == AccountState.ACTIVE
                else:
                    setattr(target_user, field, value)

            updated = admin_save_user_state(
                actor_user=request.user,
                target_user=target_user,
                previous_state=previous_state,
                previous_is_active=previous_is_active,
                active_grant=getattr(request, "active_grant", None),
                request=request,
            )
        return api_success(UserSummarySerializer(updated).data, request=request)


class IAMAccessAdminAPIView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [
        ("FR-IAM", "users", PermissionAction.ADMINISTER_ACCESS),
    ]
    allowed_workspaces = ("administration",)
    audit_module_code = "FR-IAM"
    audit_resource_type = "User"


class UserRoleBreakGlassEligibilityView(IAMAccessAdminAPIView):
    """Administrators approve or revoke a named clinician's eligibility only."""

    eligible_role_codes = {"R-03", "R-04"}

    def _assignment(self, user_id, user_role_id):
        return get_object_or_404(UserRole.objects.select_related("user", "role"), id=user_role_id, user_id=user_id)

    def get(self, request, user_id, user_role_id):
        assignment = self._assignment(user_id, user_role_id)
        try:
            eligibility = BreakGlassEligibility.objects.filter(user_role=assignment).first()
        except DatabaseError:
            # The endpoint is deployed alongside its migration.  Returning a
            # controlled response keeps account administration usable while a
            # shared environment is being upgraded.
            return api_error(
                code="BREAK_GLASS_MIGRATION_PENDING",
                message="Emergency-access controls are unavailable until the IAM migration is applied.",
                status_code=503,
                request=request,
            )
        return api_success({"eligible": bool(eligibility and eligibility.revoked_at is None), "role_code": assignment.role.code, "granted_at": eligibility.granted_at if eligibility else None, "revoked_at": eligibility.revoked_at if eligibility else None}, request=request)

    @transaction.atomic
    def post(self, request, user_id, user_role_id):
        assignment = self._assignment(user_id, user_role_id)
        if assignment.role.code not in self.eligible_role_codes or not assignment.is_active:
            return api_error(code="BREAK_GLASS_ROLE_INELIGIBLE", message="Only an active Doctor or Nurse role can receive emergency-access eligibility.", status_code=400, request=request)
        eligibility, created = BreakGlassEligibility.objects.select_for_update().get_or_create(user_role=assignment, defaults={"granted_by": request.user})
        if not created and eligibility.revoked_at is not None:
            eligibility.revoked_at = None
            eligibility.revoked_by = None
            eligibility.granted_by = request.user
            eligibility.save(update_fields=["revoked_at", "revoked_by", "granted_by"])
        record_audit_event(request=request, actor_user=request.user, action="break_glass.eligibility_granted", module_code="FR-IAM", resource_type="UserRole", resource_id=assignment.id, outcome=AuditOutcome.SUCCESS, reason=assignment.role.code)
        return api_success({"eligible": True, "role_code": assignment.role.code, "granted_at": eligibility.granted_at}, request=request, status=201)

    @transaction.atomic
    def delete(self, request, user_id, user_role_id):
        assignment = self._assignment(user_id, user_role_id)
        eligibility = BreakGlassEligibility.objects.select_for_update().filter(user_role=assignment, revoked_at__isnull=True).first()
        if eligibility is None:
            return api_success({"eligible": False, "role_code": assignment.role.code}, request=request)
        now = timezone.now()
        eligibility.revoked_at = now
        eligibility.revoked_by = request.user
        eligibility.save(update_fields=["revoked_at", "revoked_by"])
        BreakGlassEvent.objects.filter(user_role=assignment, ended_at__isnull=True, expires_at__gt=now).update(ended_at=now, ended_reason="eligibility_revoked")
        record_audit_event(request=request, actor_user=request.user, action="break_glass.eligibility_revoked", module_code="FR-IAM", resource_type="UserRole", resource_id=assignment.id, outcome=AuditOutcome.SUCCESS, reason=assignment.role.code)
        return api_success({"eligible": False, "role_code": assignment.role.code, "revoked_at": now}, request=request)


class AdminWorkspaceCatalogView(IAMAccessAdminAPIView):
    @extend_schema(
        summary="List workspaces eligible for an IAM access grant",
        responses={200: AdminWorkspaceCatalogSerializer(many=True), 401: dict, 403: dict},
        tags=["IAM"],
    )
    def get(self, request):
        workspaces = Workspace.objects.filter(
            is_enabled=True, requires_grant=True
        ).order_by("portal_index")
        return paginate_queryset(workspaces, request, AdminWorkspaceCatalogSerializer)


class UserRoleAssignmentsView(IAMAccessAdminAPIView):
    @extend_schema(
        summary="List IAM role assignments for a user",
        responses={200: UserRoleAssignmentSummarySerializer(many=True), 401: dict, 403: dict},
        tags=["IAM"],
    )
    def get(self, request, user_id):
        user = get_object_or_404(User, id=user_id)
        queryset = UserRole.objects.filter(user=user).select_related("role", "department", "assigned_by").order_by("-created_at", "id")
        return paginate_queryset(queryset, request, UserRoleAssignmentSummarySerializer)

    @extend_schema(
        summary="Assign an IAM role to a user",
        request=UserRoleAssignmentCreateSerializer,
        responses={201: UserRoleAssignmentSummarySerializer, 400: dict, 401: dict, 403: dict, 409: dict},
        tags=["IAM"],
    )
    def post(self, request, user_id):
        user = get_object_or_404(User, id=user_id)
        serializer = UserRoleAssignmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        try:
            with transaction.atomic():
                User.objects.select_for_update().get(id=user.id)
                duplicate = UserRole.objects.filter(
                    user=user,
                    role=values["role"],
                    department=values["department"],
                    valid_from=values["valid_from"],
                    valid_until=values.get("valid_until"),
                    is_active=True,
                ).exists()
                if duplicate:
                    return api_error(
                        code="CONFLICT",
                        message="This user-role assignment already exists.",
                        status_code=409,
                        request=request,
                    )
                assignment = admin_save_user_role(
                    actor_user=request.user,
                    user_role=UserRole(
                        user=user,
                        role=values["role"],
                        department=values["department"],
                        valid_from=values["valid_from"],
                        valid_until=values.get("valid_until"),
                        is_active=True,
                        assigned_by=request.user,
                    ),
                    active_grant=getattr(request, "active_grant", None),
                    request=request,
                )
        except IntegrityError:
            return api_error(
                code="CONFLICT",
                message="The user-role assignment conflicts with existing data.",
                status_code=409,
                request=request,
            )
        return api_success(
            UserRoleAssignmentSummarySerializer(assignment).data,
            request=request,
            status=201,
        )


class UserRoleAssignmentDetailView(IAMAccessAdminAPIView):
    @extend_schema(
        summary="Remove an IAM role assignment from a user",
        responses={200: UserRoleAssignmentSummarySerializer, 401: dict, 403: dict, 404: dict},
        tags=["IAM"],
    )
    def delete(self, request, user_id, user_role_id):
        user = get_object_or_404(User, id=user_id)
        assignment = get_object_or_404(
            UserRole.objects.select_related("role"), id=user_role_id, user=user
        )
        revoked = admin_revoke_user_role(
            actor_user=request.user,
            user_role=assignment,
            active_grant=getattr(request, "active_grant", None),
            request=request,
        )
        return api_success(UserRoleAssignmentSummarySerializer(revoked).data, request=request)


class UserWorkspaceGrantsView(IAMAccessAdminAPIView):
    @extend_schema(
        summary="List workspace grants for a user-role assignment",
        responses={200: AdminWorkspaceGrantSummarySerializer(many=True), 401: dict, 403: dict},
        tags=["IAM"],
    )
    def get(self, request, user_id, user_role_id):
        user = get_object_or_404(User, id=user_id)
        assignment = get_object_or_404(UserRole, id=user_role_id, user=user)
        queryset = WorkspaceGrant.objects.filter(user_role=assignment).select_related("workspace", "approved_by").order_by("workspace__portal_index", "id")
        return paginate_queryset(queryset, request, AdminWorkspaceGrantSummarySerializer)

    @extend_schema(
        summary="Grant a workspace to a user-role assignment",
        request=WorkspaceGrantCreateSerializer,
        responses={201: AdminWorkspaceGrantSummarySerializer, 400: dict, 401: dict, 403: dict, 409: dict},
        tags=["IAM"],
    )
    def post(self, request, user_id, user_role_id):
        user = get_object_or_404(User, id=user_id)
        assignment = get_object_or_404(UserRole, id=user_role_id, user=user, is_active=True)
        serializer = WorkspaceGrantCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        try:
            with transaction.atomic():
                UserRole.objects.select_for_update().get(id=assignment.id, is_active=True)
                if WorkspaceGrant.objects.filter(
                    user_role=assignment,
                    workspace=values["workspace"],
                    revoked_at__isnull=True,
                ).exists():
                    return api_error(
                        code="CONFLICT",
                        message="An active grant already exists for this workspace.",
                        status_code=409,
                        request=request,
                    )
                grant = admin_save_workspace_grant(
                    actor_user=request.user,
                    grant=WorkspaceGrant(
                        user_role=assignment,
                        workspace=values["workspace"],
                        valid_from=values["valid_from"],
                        valid_until=values.get("valid_until"),
                        approved_by=request.user,
                    ),
                    change=False,
                    active_grant=getattr(request, "active_grant", None),
                    request=request,
                )
        except IntegrityError:
            return api_error(
                code="CONFLICT",
                message="The workspace grant conflicts with existing data.",
                status_code=409,
                request=request,
            )
        return api_success(
            AdminWorkspaceGrantSummarySerializer(grant).data,
            request=request,
            status=201,
        )


class UserWorkspaceGrantDetailView(IAMAccessAdminAPIView):
    @extend_schema(
        summary="Revoke a user workspace grant",
        responses={200: AdminWorkspaceGrantSummarySerializer, 401: dict, 403: dict, 404: dict},
        tags=["IAM"],
    )
    def delete(self, request, user_id, user_role_id, grant_id):
        user = get_object_or_404(User, id=user_id)
        assignment = get_object_or_404(UserRole, id=user_role_id, user=user)
        grant = get_object_or_404(WorkspaceGrant, id=grant_id, user_role=assignment)
        saved = admin_save_workspace_grant(
            actor_user=request.user,
            grant=grant,
            change=True,
            revoke=True,
            active_grant=getattr(request, "active_grant", None),
            request=request,
        )
        return api_success(AdminWorkspaceGrantSummarySerializer(saved).data, request=request)


class UserSessionsView(IAMAccessAdminAPIView):
    @extend_schema(
        summary="List a user's tracked sessions without exposing token secrets",
        responses={200: UserSessionSummarySerializer(many=True), 401: dict, 403: dict, 404: dict},
        tags=["IAM"],
    )
    def get(self, request, user_id):
        user = get_object_or_404(User, id=user_id)
        queryset = UserSession.objects.filter(user=user).select_related("active_grant__workspace").order_by("-created_at", "id")
        return paginate_queryset(queryset, request, UserSessionSummarySerializer)


class UserSessionRevokeView(IAMAccessAdminAPIView):
    @extend_schema(
        summary="Revoke a user's tracked session",
        request=None,
        responses={200: UserSessionSummarySerializer, 401: dict, 403: dict, 404: dict},
        tags=["IAM"],
    )
    def post(self, request, user_id, session_id):
        user = get_object_or_404(User, id=user_id)
        session = get_object_or_404(UserSession, id=session_id, user=user)
        revoked = admin_revoke_user_session(
            actor_user=request.user,
            user=user,
            user_session=session,
            active_grant=getattr(request, "active_grant", None),
            request=request,
        )
        return api_success(UserSessionSummarySerializer(revoked).data, request=request)
