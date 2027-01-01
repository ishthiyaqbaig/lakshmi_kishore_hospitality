from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import (
    AccountState,
    BreakGlassEvent,
    BreakGlassPolicy,
    Role,
    User,
    UserRole,
    UserSession,
    Workspace,
    WorkspaceGrant,
)


class DemoPatientRegistrationRequestSerializer(serializers.Serializer):
    otp = serializers.CharField()
    full_name = serializers.CharField()
    phone = serializers.CharField()


class LoginRequestSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    workspace_slug = serializers.SlugField(max_length=60)


class UnifiedLoginRequestSerializer(serializers.Serializer):
    """Email/username sign-in that lets the server select an authorised grant."""

    identifier = serializers.CharField(max_length=254)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    audience = serializers.ChoiceField(
        choices=("patient", "staff"), required=False, default=None
    )


class PatientEnrollmentOtpRequestSerializer(serializers.Serializer):
    phone = serializers.RegexField(regex=r"^\d{10}$", max_length=10, trim_whitespace=True)


class PatientEnrollmentOtpResendSerializer(serializers.Serializer):
    challenge_id = serializers.UUIDField()
    phone = serializers.RegexField(regex=r"^\d{10}$", max_length=10, trim_whitespace=True)


class PatientEnrollmentOtpVerifySerializer(PatientEnrollmentOtpResendSerializer):
    otp = serializers.RegexField(
        regex=r"^\d{6}$", write_only=True, min_length=6, max_length=6, trim_whitespace=True
    )


class PatientEnrollmentCompleteSerializer(PatientEnrollmentOtpVerifySerializer):
    first_name = serializers.CharField(min_length=2, max_length=100, trim_whitespace=True)
    last_name = serializers.CharField(max_length=100, required=False, allow_blank=True, trim_whitespace=True)
    password = serializers.CharField(write_only=True, min_length=15, max_length=128, trim_whitespace=False)

    def validate_password(self, value):
        try:
            validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages)) from exc
        return value


class PatientEnrollmentOtpResponseSerializer(serializers.Serializer):
    challenge_id = serializers.UUIDField()
    accepted = serializers.BooleanField()
    message = serializers.CharField()


class PatientEnrollmentOtpVerifiedResponseSerializer(serializers.Serializer):
    challenge_id = serializers.UUIDField()
    verified = serializers.BooleanField()


class PatientEnrollmentCompleteResponseSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    username = serializers.CharField()
    enrollment_status = serializers.ChoiceField(choices=("restricted",))
    workspace_slug = serializers.ChoiceField(choices=("patient",))


class PatientPortalActivationSerializer(serializers.Serializer):
    activation_credential = serializers.CharField(
        min_length=32, max_length=128, trim_whitespace=False, write_only=True
    )
    password = serializers.CharField(
        min_length=15, max_length=128, trim_whitespace=False, write_only=True
    )

    def validate_password(self, value):
        try:
            validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages)) from exc
        return value


class PatientPortalActivationResponseSerializer(serializers.Serializer):
    activated = serializers.BooleanField()
    username = serializers.CharField()


class PasswordResetRequestSerializer(serializers.Serializer):
    identifier = serializers.CharField(max_length=254)
    channel = serializers.ChoiceField(choices=("email", "mobile"))


class PasswordResetVerifySerializer(serializers.Serializer):
    challenge_id = serializers.UUIDField()
    code = serializers.CharField(max_length=128, trim_whitespace=True)


class PasswordResetConfirmSerializer(serializers.Serializer):
    challenge_id = serializers.UUIDField()
    reset_proof = serializers.CharField(max_length=128, trim_whitespace=True)
    new_password = serializers.CharField(write_only=True, min_length=15, max_length=128)


class PasswordResetRequestResponseSerializer(serializers.Serializer):
    accepted = serializers.BooleanField()
    challenge_id = serializers.UUIDField()
    message = serializers.CharField()


class PasswordResetVerifyResponseSerializer(serializers.Serializer):
    reset_proof = serializers.CharField()


class PasswordResetConfirmResponseSerializer(serializers.Serializer):
    reset = serializers.BooleanField()


class BreakGlassActivateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    reason_code = serializers.ChoiceField(choices=(
        "life_threatening_emergency", "unconscious_patient",
        "critical_deterioration", "emergency_consultation",
    ))
    reason_text = serializers.CharField(min_length=10, max_length=2000, trim_whitespace=True)
    encounter_id = serializers.UUIDField(required=False, allow_null=True)
    step_up_password = serializers.CharField(write_only=True, trim_whitespace=False)
    confirm_emergency_need = serializers.BooleanField()

    def validate_confirm_emergency_need(self, value):
        if not value:
            raise serializers.ValidationError("Emergency-care confirmation is required.")
        return value


class BreakGlassEndSerializer(serializers.Serializer):
    reason = serializers.ChoiceField(choices=(
        "clinician_ended", "patient_care_handoff", "access_no_longer_needed",
    ))


class BreakGlassReviewSerializer(serializers.Serializer):
    outcome = serializers.ChoiceField(choices=("valid", "clarification_required", "policy_violation", "security_incident", "escalated"))
    notes = serializers.CharField(max_length=2000, required=False, allow_blank=True)


class BreakGlassRevokeSerializer(serializers.Serializer):
    reason = serializers.ChoiceField(choices=(
        "policy_review", "security_concern", "access_no_longer_needed",
    ))


class BreakGlassEndResponseSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=("ended",))
    ended_at = serializers.DateTimeField()


class BreakGlassReviewResponseSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    review_outcome = serializers.ChoiceField(
        choices=("valid", "clarification_required", "policy_violation", "security_incident", "escalated")
    )
    reviewed_at = serializers.DateTimeField()


class BreakGlassAuditEventSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    event_time = serializers.DateTimeField()
    action = serializers.CharField()
    outcome = serializers.CharField()
    actor_role_code = serializers.CharField()
    reason = serializers.CharField()


class BreakGlassGrantSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()
    doctor_id = serializers.UUIDField(source="user_id", read_only=True)
    hospital_id = serializers.UUIDField(read_only=True, allow_null=True)
    user_session_id = serializers.UUIDField(read_only=True, allow_null=True)
    workspace_grant_id = serializers.UUIDField(read_only=True, allow_null=True)
    policy_id = serializers.UUIDField(read_only=True, allow_null=True)
    class Meta:
        model = BreakGlassEvent
        fields = (
            "id", "patient_id", "hospital_id", "doctor_id", "user_session_id",
            "workspace_grant_id", "status", "reason_code", "justification",
            "started_at", "expires_at", "ended_at", "revoked_at",
            "revocation_reason", "policy_id", "policy_version",
            "allowed_record_categories", "allowed_actions", "review_deadline_at",
            "activation_audit_id", "end_audit_id", "revocation_audit_id",
            "expiry_audit_id", "request_audit_id", "reviewed_at", "review_outcome",
        )
        read_only_fields = fields

    @extend_schema_field(serializers.ChoiceField(choices=("active", "ended", "expired", "revoked")))
    def get_status(self, event):
        if event.revoked_at:
            return "revoked"
        if event.ended_at:
            return "ended"
        from django.utils import timezone
        return "expired" if event.expires_at <= timezone.now() else "active"

class BreakGlassPolicyWriteSerializer(serializers.Serializer):
    eligible_role_codes = serializers.ListField(child=serializers.CharField(max_length=60), min_length=1)
    duration_minutes = serializers.IntegerField(min_value=1, max_value=60)
    review_deadline_hours = serializers.IntegerField(min_value=1, max_value=24)
    allowed_record_categories = serializers.ListField(child=serializers.CharField(max_length=60), min_length=1)
    allowed_actions = serializers.ListField(child=serializers.CharField(max_length=30), min_length=1)
    reauthentication_mode = serializers.ChoiceField(choices=("password",))
    notification_recipient_groups = serializers.ListField(child=serializers.CharField(max_length=80), required=False, default=list)
    escalation_after_hours = serializers.IntegerField(min_value=1, max_value=720, required=False, allow_null=True)
    enabled = serializers.BooleanField(required=False, default=True)
    def to_internal_value(self, data):
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({key: "Unsupported policy field." for key in unknown})
        return super().to_internal_value(data)

    def validate_eligible_role_codes(self, value):
        if set(value) != {"R-03"}:
            raise serializers.ValidationError("Only the Doctor role is supported for emergency issuance.")
        return ["R-03"]

    def validate_allowed_record_categories(self, value):
        allowed = {
            "demographics", "encounters", "allergies", "medications",
            "diagnoses", "observations", "results", "documents",
        }
        invalid = set(value) - allowed
        if invalid:
            raise serializers.ValidationError(
                "Unsupported record categories: " + ", ".join(sorted(invalid))
            )
        return list(dict.fromkeys(value))

    def validate_allowed_actions(self, value):
        if set(value) != {"read"}:
            raise serializers.ValidationError(
                "Emergency access currently supports only the read action."
            )
        return ["read"]

    def validate(self, attrs):
        if attrs.get("notification_recipient_groups") or attrs.get("escalation_after_hours") is not None:
            raise serializers.ValidationError("Notification and escalation execution are not supported.")
        if (
            attrs.get("escalation_after_hours")
            and attrs["escalation_after_hours"] > attrs["review_deadline_hours"]
        ):
            raise serializers.ValidationError(
                {"escalation_after_hours": "Must not exceed review_deadline_hours."}
            )
        return attrs

class BreakGlassPolicySerializer(serializers.ModelSerializer):
    governance_approved = serializers.SerializerMethodField()

    def get_governance_approved(self, policy) -> bool:
        from .services import break_glass_governance_approved
        return break_glass_governance_approved(policy.id)

    hospital_id = serializers.UUIDField(read_only=True)
    status = serializers.ChoiceField(
        choices=("draft", "submitted", "approved", "published", "superseded"),
        read_only=True,
    )
    class Meta:
        model = BreakGlassPolicy
        fields = ("governance_approved", "id", "hospital_id", "version", "status", "enabled", "eligible_role_codes", "duration_minutes", "review_deadline_hours", "allowed_record_categories", "allowed_actions", "reauthentication_mode", "notification_recipient_groups", "escalation_after_hours", "cross_hospital_enabled", "created_at", "updated_at", "submitted_at", "approved_at", "published_at")


class WorkspaceSelectSerializer(serializers.Serializer):
    grant_id = serializers.UUIDField()


class WorkspaceGrantSummarySerializer(serializers.Serializer):
    grant_id = serializers.UUIDField()
    workspace_slug = serializers.SlugField()
    workspace_name = serializers.CharField()
    portal_index = serializers.IntegerField()
    role_code = serializers.CharField()
    department_id = serializers.UUIDField(allow_null=True)
    hospital_id = serializers.UUIDField(allow_null=True)
    access_class = serializers.CharField()


class PortalSummarySerializer(serializers.Serializer):
    index = serializers.IntegerField()
    slug = serializers.SlugField()
    name = serializers.CharField()
    audience = serializers.CharField()
    accent = serializers.CharField()
    requires_grant = serializers.BooleanField()


class RoleCatalogSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    is_active = serializers.BooleanField(read_only=True)


class PermissionCatalogSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    module_code = serializers.CharField(read_only=True)
    resource_code = serializers.CharField(read_only=True)
    action = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)


class UserSummarySerializer(serializers.ModelSerializer):
    """Explicit, credential-free representation for IAM user administration."""

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "email",
            "phone",
            "first_name",
            "last_name",
            "identity_type",
            "account_state",
            "is_active",
            "last_login_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class UserProfilePatchSerializer(serializers.Serializer):
    """Allow only safe profile fields and existing account-state values."""

    first_name = serializers.CharField(max_length=100, required=False, allow_blank=False)
    last_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    email = serializers.EmailField(max_length=254, required=False, allow_blank=True, allow_null=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, allow_null=True)
    account_state = serializers.ChoiceField(
        choices=tuple(
            (value, label)
            for value, label in AccountState.choices
            if value != AccountState.INVITED
        ),
        required=False,
    )

    def to_internal_value(self, data):
        allowed = set(self.fields)
        supplied = set(data) if hasattr(data, "keys") else set()
        forbidden = supplied - allowed
        if forbidden:
            raise serializers.ValidationError(
                {field: "This field cannot be changed through this API." for field in sorted(forbidden)}
            )
        return super().to_internal_value(data)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("At least one permitted field is required.")

        if "email" in attrs:
            email = (attrs["email"] or "").strip().lower()
            attrs["email"] = email or None
            duplicate = User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk)
            if email and duplicate.exists():
                raise serializers.ValidationError({"email": "A user with this email already exists."})

        if "phone" in attrs and attrs["phone"] is not None:
            attrs["phone"] = attrs["phone"].strip()

        return attrs


class UserCreateSerializer(serializers.Serializer):
    """Provision a staff identity, role assignment, and workspace grant as one unit."""

    username = serializers.CharField(max_length=150, trim_whitespace=True)
    first_name = serializers.CharField(max_length=100, allow_blank=False)
    last_name = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    email = serializers.EmailField(max_length=254, required=False, allow_blank=True, allow_null=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, allow_null=True)
    initial_password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        min_length=12,
        max_length=256,
        style={"input_type": "password"},
    )
    role_id = serializers.UUIDField()
    workspace_id = serializers.UUIDField()
    department_id = serializers.UUIDField(required=False, allow_null=True)

    def to_internal_value(self, data):
        allowed = set(self.fields)
        supplied = set(data) if hasattr(data, "keys") else set()
        forbidden = supplied - allowed
        if forbidden:
            raise serializers.ValidationError(
                {field: "This field cannot be supplied during IAM user creation." for field in sorted(forbidden)}
            )
        return super().to_internal_value(data)

    def validate(self, attrs):
        username = attrs["username"].strip()
        if not username:
            raise serializers.ValidationError({"username": "This field may not be blank."})
        if User.objects.filter(username=username).exists():
            raise serializers.ValidationError({"username": "A user with this username already exists."})
        attrs["username"] = username

        if "email" in attrs:
            email = (attrs["email"] or "").strip().lower()
            attrs["email"] = email or None
            if email and User.objects.filter(email__iexact=email).exists():
                raise serializers.ValidationError({"email": "A user with this email already exists."})
        if attrs.get("phone") is not None:
            attrs["phone"] = attrs["phone"].strip()
        if not any(char.isalpha() for char in attrs["initial_password"]) or not any(
            char.isdigit() for char in attrs["initial_password"]
        ):
            raise serializers.ValidationError(
                {"initial_password": "Use at least one letter and one number."}
            )

        role = Role.objects.filter(id=attrs["role_id"], is_active=True).first()
        if role is None:
            raise serializers.ValidationError({"role_id": "Active role not found."})
        attrs["role"] = role

        workspace = Workspace.objects.filter(
            id=attrs["workspace_id"],
            is_enabled=True,
            requires_grant=True,
            audience="staff",
        ).first()
        if workspace is None:
            raise serializers.ValidationError(
                {"workspace_id": "Enabled staff workspace not found."}
            )
        attrs["workspace"] = workspace

        if attrs.get("department_id"):
            from apps.administration.models import Department

            department = Department.objects.filter(
                id=attrs["department_id"], is_active=True
            ).first()
            if department is None:
                raise serializers.ValidationError(
                    {"department_id": "Active department not found."}
                )
            attrs["department"] = department
        else:
            attrs["department"] = None
        return attrs


class UserRoleAssignmentSummarySerializer(serializers.ModelSerializer):
    role_code = serializers.CharField(source="role.code", read_only=True)
    role_name = serializers.CharField(source="role.name", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True, allow_null=True)

    class Meta:
        model = UserRole
        fields = (
            "id",
            "role",
            "role_code",
            "role_name",
            "department",
            "department_name",
            "valid_from",
            "valid_until",
            "is_active",
            "assigned_by",
            "created_at",
        )
        read_only_fields = fields


class UserRoleAssignmentCreateSerializer(serializers.Serializer):
    role_id = serializers.UUIDField()
    department_id = serializers.UUIDField(required=False, allow_null=True)
    valid_from = serializers.DateTimeField()
    valid_until = serializers.DateTimeField(required=False, allow_null=True)

    def validate(self, attrs):
        role = Role.objects.filter(id=attrs["role_id"], is_active=True).first()
        if role is None:
            raise serializers.ValidationError({"role_id": "Active role not found."})
        attrs["role"] = role
        if attrs.get("valid_until") and attrs["valid_until"] <= attrs["valid_from"]:
            raise serializers.ValidationError({"valid_until": "Must be later than valid_from."})
        if attrs.get("department_id"):
            from apps.administration.models import Department

            department = Department.objects.filter(id=attrs["department_id"], is_active=True).first()
            if department is None:
                raise serializers.ValidationError({"department_id": "Active department not found."})
            attrs["department"] = department
        else:
            attrs["department"] = None
        return attrs


class AdminWorkspaceGrantSummarySerializer(serializers.ModelSerializer):
    workspace_slug = serializers.CharField(source="workspace.slug", read_only=True)
    workspace_name = serializers.CharField(source="workspace.name", read_only=True)

    class Meta:
        model = WorkspaceGrant
        fields = (
            "id",
            "workspace",
            "workspace_slug",
            "workspace_name",
            "hospital_id",
            "access_class",
            "valid_from",
            "valid_until",
            "approved_by",
            "revoked_at",
            "created_at",
        )
        read_only_fields = fields


class WorkspaceGrantCreateSerializer(serializers.Serializer):
    workspace_id = serializers.UUIDField()
    valid_from = serializers.DateTimeField()
    valid_until = serializers.DateTimeField(required=False, allow_null=True)

    def validate(self, attrs):
        from .models import Workspace

        workspace = Workspace.objects.filter(id=attrs["workspace_id"], is_enabled=True).first()
        if workspace is None or not workspace.requires_grant:
            raise serializers.ValidationError({"workspace_id": "Enabled authenticated workspace not found."})
        attrs["workspace"] = workspace
        if attrs.get("valid_until") and attrs["valid_until"] <= attrs["valid_from"]:
            raise serializers.ValidationError({"valid_until": "Must be later than valid_from."})
        return attrs


class AdminWorkspaceCatalogSerializer(serializers.ModelSerializer):
    class Meta:
        model = Workspace
        fields = ("id", "portal_index", "slug", "name", "audience", "requires_grant")
        read_only_fields = fields


class UserSessionSummarySerializer(serializers.ModelSerializer):
    workspace_slug = serializers.CharField(
        source="active_grant.workspace.slug", read_only=True, allow_null=True
    )

    class Meta:
        model = UserSession
        fields = (
            "id",
            "workspace_slug",
            "auth_strength",
            "created_at",
            "last_seen_at",
            "expires_at",
            "revoked_at",
            "revoked_reason",
        )
        read_only_fields = fields
