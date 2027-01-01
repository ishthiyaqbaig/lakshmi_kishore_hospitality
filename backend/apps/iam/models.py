import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.db.models import F, Q


class IdentityType(models.TextChoices):
    STAFF = "staff", "Staff"
    PATIENT = "patient", "Patient"


class AccountState(models.TextChoices):
    INVITED = "invited", "Invited"
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspended"
    DISABLED = "disabled", "Disabled"


class PermissionAction(models.TextChoices):
    VIEW = "view", "View"
    CREATE = "create", "Create"
    UPDATE = "update", "Update"
    SUBMIT = "submit", "Submit"
    APPROVE = "approve", "Approve"
    REJECT = "reject", "Reject"
    DECIDE = "decide", "Decide"
    FINALIZE = "finalize", "Finalize"
    RELEASE = "release", "Release"
    DISPENSE = "dispense", "Dispense"
    ADMINISTER = "administer", "Administer"
    ALLOCATE = "allocate", "Allocate"
    TRANSFER = "transfer", "Transfer"
    CANCEL = "cancel", "Cancel"
    REVERSE = "reverse", "Reverse"
    PRINT = "print", "Print"
    EXPORT = "export", "Export"
    CONFIGURE = "configure", "Configure"
    ADMINISTER_ACCESS = "administer_access", "Administer Access"


class ScopeType(models.TextChoices):
    HOSPITAL = "hospital", "Hospital"
    DEPARTMENT = "department", "Department"
    ASSIGNED_PATIENT = "assigned_patient", "Assigned Patient"
    SELF = "self", "Self"


class PortalAudience(models.TextChoices):
    STAFF = "staff", "Staff"
    PATIENT = "patient", "Patient"
    PUBLIC = "public", "Public"


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, username: str, password: str | None = None, **extra_fields):
        if not username or not username.strip():
            raise ValueError("Users must have a username")
        email = extra_fields.get("email")
        if email and str(email).strip():
            extra_fields["email"] = self.normalize_email(str(email).strip()).lower()
        else:
            extra_fields["email"] = None

        user = self.model(username=username.strip(), **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, username: str, password: str | None = None, **extra_fields):
        extra_fields.setdefault("identity_type", IdentityType.STAFF)
        extra_fields.setdefault("account_state", AccountState.ACTIVE)
        extra_fields.setdefault("is_active", True)
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        return self.create_user(username, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """Centralized NextCare identity backing all V4 staff portals and Patient Portal.

    Note: Django's built-in PermissionsMixin (groups/user_permissions) applies only to
    Django Admin superuser/maintenance; all NextCare business authorization uses
    iam.Role, iam.Permission, iam.RolePermission, iam.UserRole, and iam.WorkspaceGrant.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    username = models.CharField(max_length=150, unique=True)
    email = models.EmailField(max_length=254, null=True, blank=True)
    phone = models.CharField(max_length=20, null=True, blank=True, db_index=True)
    email_recovery_digest = models.CharField(max_length=64, blank=True, default="")
    phone_recovery_digest = models.CharField(max_length=64, blank=True, default="")
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100, blank=True, default="")
    identity_type = models.CharField(
        max_length=20, choices=IdentityType.choices, default=IdentityType.STAFF
    )
    account_state = models.CharField(
        max_length=20, choices=AccountState.choices, default=AccountState.INVITED
    )
    is_active = models.BooleanField(default=False)
    is_staff = models.BooleanField(default=False)
    is_superuser = models.BooleanField(default=False)
    mfa_enabled = models.BooleanField(default=False)
    last_login_at = models.DateTimeField(null=True, blank=True)
    password_changed_at = models.DateTimeField(null=True, blank=True)
    failed_login_count = models.PositiveIntegerField(default=0)
    last_failed_login_at = models.DateTimeField(null=True, blank=True)
    locked_until = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = ["first_name"]

    class Meta:
        db_table = "iam_users"
        constraints = [
            models.UniqueConstraint(
                fields=["email"],
                condition=Q(email__isnull=False) & ~Q(email=""),
                name="uq_iam_users_email_present",
            )
        ]
        indexes = [
            models.Index(fields=["is_active", "locked_until"], name="idx_iam_users_active_lock"),
        ]

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    def clean(self):
        super().clean()
        self.username = self.username.strip()
        if self.email is not None:
            cleaned = self.email.strip().lower()
            self.email = cleaned or None
        if self.account_state != AccountState.ACTIVE:
            self.is_active = False

    def __str__(self) -> str:
        return f"{self.username} ({self.identity_type})"


class Role(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, default="")
    is_system_role = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "iam_roles"
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.code} - {self.name}"


class Permission(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    module_code = models.CharField(max_length=50)
    resource_code = models.CharField(max_length=80)
    action = models.CharField(max_length=30, choices=PermissionAction.choices)
    description = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_permissions"
        constraints = [
            models.UniqueConstraint(
                fields=["module_code", "resource_code", "action"],
                name="uq_iam_perm_mod_res_act",
            )
        ]

    def __str__(self) -> str:
        return f"{self.module_code}:{self.resource_code}:{self.action}"


class RolePermission(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="role_permissions")
    permission = models.ForeignKey(
        Permission, on_delete=models.CASCADE, related_name="role_bindings"
    )
    scope_type = models.CharField(
        max_length=30, choices=ScopeType.choices, default=ScopeType.DEPARTMENT
    )
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_role_permissions",
    )

    class Meta:
        db_table = "iam_role_permissions"
        constraints = [
            models.UniqueConstraint(
                fields=["role", "permission", "scope_type"],
                name="uq_iam_role_perm_scope",
            )
        ]


class Workspace(models.Model):
    """Canonical registry of the 24 V4 portal experiences (public website requires no grant)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    portal_index = models.PositiveSmallIntegerField(unique=True)
    slug = models.SlugField(max_length=60, unique=True)
    name = models.CharField(max_length=100)
    audience = models.CharField(
        max_length=20, choices=PortalAudience.choices, default=PortalAudience.STAFF
    )
    accent_hex = models.CharField(max_length=7, default="#087F80")
    requires_grant = models.BooleanField(default=True)
    is_enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "iam_workspaces"
        ordering = ["portal_index"]

    def __str__(self) -> str:
        return f"[{self.portal_index}] {self.name} ({self.slug})"


class UserRole(models.Model):
    """Effective-dated role and optional department assignment for a user."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="user_roles")
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="user_assignments")
    department = models.ForeignKey(
        "administration.Department",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="role_assignments",
    )
    valid_from = models.DateTimeField()
    valid_until = models.DateTimeField(null=True, blank=True)
    assigned_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="assigned_user_roles"
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_user_roles"
        indexes = [
            models.Index(fields=["user", "valid_until"], name="idx_iam_ur_user_until"),
            models.Index(fields=["role", "department"], name="idx_iam_ur_role_dept"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(valid_until__isnull=True) | Q(valid_until__gt=F("valid_from")),
                name="ck_iam_user_role_validity",
            )
        ]


class WorkspaceGrant(models.Model):
    """Explicit authorization linking a UserRole assignment to an accessible V4 portal."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user_role = models.ForeignKey(
        UserRole, on_delete=models.CASCADE, related_name="workspace_grants"
    )
    workspace = models.ForeignKey(
        Workspace, on_delete=models.PROTECT, related_name="grants"
    )
    valid_from = models.DateTimeField()
    valid_until = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="approved_workspace_grants"
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    access_class = models.CharField(max_length=16, default="clinical")
    hospital = models.ForeignKey(
        "administration.HospitalProfile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="workspace_grants",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_workspace_grants"
        constraints = [
            models.UniqueConstraint(
                fields=["user_role", "workspace"],
                condition=Q(revoked_at__isnull=True),
                name="uq_iam_active_grant_role_ws",
            ),
            models.CheckConstraint(
                condition=Q(valid_until__isnull=True) | Q(valid_until__gt=F("valid_from")),
                name="ck_iam_grant_validity",
            ),
            models.CheckConstraint(
                condition=Q(access_class__in=["clinical", "restricted"]),
                name="ck_iam_grant_access_class",
            ),
            models.CheckConstraint(
                condition=~Q(access_class="restricted") | Q(hospital__isnull=False),
                name="ck_iam_restricted_grant_hospital",
            ),
        ]


class UserSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sessions")
    session_hash = models.CharField(max_length=255, unique=True)
    active_grant = models.ForeignKey(
        WorkspaceGrant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="active_sessions",
    )
    auth_strength = models.CharField(max_length=30, default="password")
    permission_version = models.PositiveIntegerField(default=1)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)
    expires_at = models.DateTimeField(db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=120, blank=True, default="")

    class Meta:
        db_table = "iam_user_sessions"


class StaffInvitation(models.Model):
    """Schema reservation for staff activation workflow (not enforced in Task 02)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="invitations")
    token_digest = models.CharField(max_length=128, unique=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="issued_invitations"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_staff_invitations"


class MfaDevice(models.Model):
    """Schema reservation for future MFA enrollment/verification (not active in Task 02)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="mfa_devices")
    method = models.CharField(max_length=30)
    label = models.CharField(max_length=100, blank=True, default="")
    secret_ref = models.CharField(max_length=255)
    enrollment_attempts = models.PositiveSmallIntegerField(default=0)
    last_counter = models.BigIntegerField(default=-1)
    recovery_hashes = models.JSONField(default=list)
    verified_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_mfa_devices"


class PasswordRecoveryChannel(models.TextChoices):
    EMAIL = "email", "Email"
    MOBILE = "mobile", "Mobile"


class PasswordRecoveryChallenge(models.Model):
    """Single-use, delivery-backed password recovery challenge.

    Only a password hash of the OTP/token and reset proof are stored.  The raw
    values exist only in the delivery message or the caller's one-time response.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="password_recovery_challenges")
    channel = models.CharField(max_length=12, choices=PasswordRecoveryChannel.choices)
    secret_hash = models.CharField(max_length=255)
    reset_proof_hash = models.CharField(max_length=255, blank=True, default="")
    expires_at = models.DateTimeField(db_index=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    invalidated_at = models.DateTimeField(null=True, blank=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    requested_ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_password_recovery_challenges"
        indexes = [
            models.Index(fields=["user", "created_at"], name="idx_iam_recovery_user_created"),
            models.Index(fields=["expires_at", "consumed_at"], name="idx_iam_recovery_expiry_used"),
        ]


class PatientEnrollmentPurpose(models.TextChoices):
    ACCOUNT_ENROLLMENT = "account_enrollment", "Patient account enrollment"


class PatientEnrollmentChallenge(models.Model):
    """Purpose-bound, single-use enrollment challenge; OTP is never stored plaintext."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    enrollment_identifier = models.CharField(max_length=32, db_index=True)
    purpose = models.CharField(max_length=32, choices=PatientEnrollmentPurpose.choices)
    otp_hash = models.CharField(max_length=255)
    hospital = models.ForeignKey(
        "administration.HospitalProfile", on_delete=models.PROTECT,
        related_name="patient_enrollment_challenges", null=True, blank=True,
    )
    expires_at = models.DateTimeField(db_index=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    resend_count = models.PositiveSmallIntegerField(default=0)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    invalidated_at = models.DateTimeField(null=True, blank=True)
    delivery_status = models.CharField(max_length=16, default="pending")
    provider_reference = models.CharField(max_length=255, blank=True, default="")
    enrolled_user = models.ForeignKey(
        "User", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="created_enrollment_challenges",
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_patient_enrollment_challenges"
        constraints = [
            models.CheckConstraint(condition=models.Q(max_attempts__gt=0), name="ck_iam_enroll_max_attempts_pos"),
            models.CheckConstraint(condition=models.Q(attempt_count__lte=models.F("max_attempts")), name="ck_iam_enroll_attempts_lte_max"),
            models.UniqueConstraint(
                fields=["enrollment_identifier", "purpose"],
                condition=models.Q(consumed_at__isnull=True, invalidated_at__isnull=True),
                name="uq_iam_enroll_active_identifier_purpose",
            ),
        ]
        indexes = [
            models.Index(fields=["enrollment_identifier", "purpose", "created_at"], name="idx_iam_enroll_ident_created"),
            models.Index(fields=["expires_at", "consumed_at", "invalidated_at"], name="idx_iam_enroll_lifecycle"),
        ]


class PatientPortalActivationChallenge(models.Model):
    """One-time, in-person Patient Portal activation credential (digest only)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        "User", on_delete=models.CASCADE, related_name="patient_portal_activations"
    )
    patient_id = models.UUIDField(db_index=True)
    hospital = models.ForeignKey(
        "administration.HospitalProfile",
        on_delete=models.PROTECT,
        related_name="patient_portal_activations",
    )
    enrollment_request_id = models.UUIDField(db_index=True)
    idempotency_key_hash = models.CharField(max_length=64)
    credential_hash = models.CharField(max_length=64, unique=True)
    policy_version = models.CharField(max_length=80)
    issued_by = models.ForeignKey(
        "User", on_delete=models.PROTECT, related_name="issued_patient_portal_activations"
    )
    expires_at = models.DateTimeField(db_index=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    consumed_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_patient_portal_activation_challenges"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(max_attempts__gt=0),
                name="ck_iam_portal_activation_attempts_pos",
            ),
            models.CheckConstraint(
                condition=models.Q(attempt_count__lte=models.F("max_attempts")),
                name="ck_iam_portal_activation_attempts_lte_max",
            ),
            models.UniqueConstraint(
                fields=["patient_id"],
                condition=models.Q(consumed_at__isnull=True, revoked_at__isnull=True),
                name="uq_iam_patient_portal_activation_open",
            ),
            models.UniqueConstraint(
                fields=["hospital", "idempotency_key_hash"],
                name="uq_iam_patient_portal_activation_key",
            ),
        ]
        indexes = [
            models.Index(
                fields=["user", "expires_at", "consumed_at"],
                name="idx_iam_portal_activation_user",
            ),
        ]


class BreakGlassEligibility(models.Model):
    """An explicit, individually approved emergency-access eligibility grant."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user_role = models.OneToOneField(UserRole, on_delete=models.PROTECT, related_name="break_glass_eligibility")
    granted_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="granted_break_glass_eligibilities")
    granted_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="revoked_break_glass_eligibilities")

    class Meta:
        db_table = "iam_break_glass_eligibilities"


from .break_glass_governance import BreakGlassGovernanceApproval  # noqa: E402,F401


class BreakGlassEvent(models.Model):
    """Patient-specific, temporary and independently reviewable emergency access."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="break_glass_events"
    )
    user_role = models.ForeignKey(UserRole, on_delete=models.PROTECT, related_name="break_glass_events", null=True, blank=True)
    user_session = models.ForeignKey(UserSession, on_delete=models.SET_NULL, related_name="break_glass_events", null=True, blank=True)
    hospital = models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT, related_name="break_glass_events", null=True, blank=True)
    workspace_grant = models.ForeignKey(
        WorkspaceGrant, on_delete=models.PROTECT, null=True, blank=True,
        related_name="break_glass_events",
    )
    policy = models.ForeignKey(
        "iam.BreakGlassPolicy", on_delete=models.PROTECT, null=True, blank=True,
        related_name="grant_events",
    )
    policy_version = models.PositiveIntegerField(null=True, blank=True)
    allowed_record_categories = models.JSONField(default=list, blank=True)
    allowed_actions = models.JSONField(default=list, blank=True)
    policy_duration_minutes = models.PositiveIntegerField(null=True, blank=True)
    reauthentication_mode = models.CharField(max_length=40, blank=True, default="")
    review_deadline_at = models.DateTimeField(null=True, blank=True)
    justification = models.TextField(blank=True, default="")
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="revoked_break_glass_events",
    )
    revocation_reason = models.TextField(blank=True, default="")
    activation_audit_id = models.UUIDField(null=True, blank=True)
    end_audit_id = models.UUIDField(null=True, blank=True)
    revocation_audit_id = models.UUIDField(null=True, blank=True)
    expiry_audit_id = models.UUIDField(null=True, blank=True)
    request_audit_id = models.UUIDField(null=True, blank=True)
    patient_id = models.UUIDField(db_index=True)
    reason_code = models.CharField(max_length=40)
    reason_text = models.TextField()
    encounter_id = models.UUIDField(null=True, blank=True)
    step_up_verified_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_reason = models.CharField(max_length=40, blank=True, default="")
    reviewed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_break_glass_events",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_outcome = models.CharField(max_length=30, blank=True, default="")

    class Meta:
        db_table = "iam_break_glass_events"
        indexes = [
            models.Index(fields=["user", "started_at"], name="idx_iam_bg_user_start"),
            models.Index(fields=["patient_id", "started_at"], name="idx_iam_bg_pat_start"),
        ]

    def save(self, *args, **kwargs):
        """Keep authorization snapshots immutable after grant creation."""
        if not self._state.adding:
            previous = type(self).objects.filter(pk=self.pk).values(
                "user_id", "user_role_id", "user_session_id", "workspace_grant_id",
                "hospital_id", "patient_id", "reason_code", "justification",
                "policy_id", "policy_version", "allowed_record_categories",
                "allowed_actions", "policy_duration_minutes", "reauthentication_mode",
                "review_deadline_at", "started_at", "expires_at",
            ).first()
            if previous:
                for field, old_value in previous.items():
                    if getattr(self, field) != old_value:
                        raise ValueError("Break-Glass grant authorization snapshots are immutable.")
        return super().save(*args, **kwargs)


class BreakGlassPolicy(models.Model):
    """Hospital policy; grants snapshot its effective scope at activation."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey("administration.HospitalProfile", on_delete=models.PROTECT, related_name="break_glass_policies")
    version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=16, default="draft")
    enabled = models.BooleanField(default=True)
    eligible_role_codes = models.JSONField(default=list)
    duration_minutes = models.PositiveIntegerField()
    review_deadline_hours = models.PositiveIntegerField()
    allowed_record_categories = models.JSONField(default=list)
    allowed_actions = models.JSONField(default=list)
    reauthentication_mode = models.CharField(max_length=40, default="password")
    notification_recipient_groups = models.JSONField(default=list)
    escalation_after_hours = models.PositiveIntegerField(null=True, blank=True)
    cross_hospital_enabled = models.BooleanField(default=False)
    submitted_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="submitted_break_glass_policies")
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="approved_break_glass_policies")
    approved_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="published_break_glass_policies")
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "iam_break_glass_policies"
        constraints = [models.UniqueConstraint(fields=["hospital"], condition=models.Q(status="published"), name="uq_iam_one_published_bg_policy")]


class MfaLoginChallenge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    grant = models.ForeignKey(WorkspaceGrant, on_delete=models.CASCADE)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)


class RecoveryContactChallenge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="recovery_contact_challenges")
    channel = models.CharField(max_length=10, choices=PasswordRecoveryChannel.choices)
    contact_digest = models.CharField(max_length=64)
    code_hash = models.CharField(max_length=255)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_recovery_contact_challenges"

from .role_policy_models import HospitalRolePermission  # noqa: E402,F401
