import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.administration.models import HospitalProfile


class AppendOnlyDeleteGuardQuerySet(models.QuerySet):
    """Block bulk physical deletion of patient identity and consent records."""

    def delete(self):
        raise PermissionError(
            f"{self.model.__name__} records cannot be hard-deleted (POL-11 / FR-PAT)."
        )


class NonDeletableManager(models.Manager):
    def get_queryset(self):
        return AppendOnlyDeleteGuardQuerySet(self.model, using=self._db)


class NonDeletableModelMixin(models.Model):
    """Enforce non-destructive retention on patient identity and related records."""

    objects = NonDeletableManager()

    class Meta:
        abstract = True

    def delete(self, *args, **kwargs):
        raise PermissionError(
            f"{self.__class__.__name__} records cannot be hard-deleted (POL-11 / FR-PAT)."
        )


class PatientType(models.TextChoices):
    REGULAR = "regular", "Regular"
    TEMPORARY = "temporary", "Temporary"


class SexAtRegistration(models.TextChoices):
    MALE = "male", "Male"
    FEMALE = "female", "Female"
    OTHER = "other", "Other"
    UNSPECIFIED = "unspecified", "Unspecified"


class PreferredLanguage(models.TextChoices):
    EN = "en", "English"
    TE = "te", "Telugu"


class IdentityStatus(models.TextChoices):
    UNVERIFIED = "unverified", "Unverified"
    VERIFIED = "verified", "Verified"
    MERGED = "merged", "Merged"


class PatientIdentityVerificationState(models.TextChoices):
    REQUESTED = "requested", "Requested"
    VERIFIED = "verified", "Verified"
    REJECTED = "rejected", "Rejected"
    REVOKED = "revoked", "Revoked"


class FirstVisitVerificationState(models.TextChoices):
    REQUESTED = "requested", "Requested"
    VERIFIED = "verified", "Verified"
    REJECTED = "rejected", "Rejected"


class PatientPortalEnrollmentState(models.TextChoices):
    REQUESTED = "requested", "Requested"
    ACTIVATION_PENDING = "activation_pending", "Activation Pending"
    ACTIVE = "active", "Active"
    DENIED = "denied", "Denied"
    REVOKED = "revoked", "Revoked"


class RegistrationSource(models.TextChoices):
    COUNTER = "counter", "Counter"
    RURAL = "rural", "Rural Outreach"
    ER = "er", "Emergency"
    PORTAL = "portal", "Patient Portal"
    IMPORT = "import", "Approved Import"


class BloodGroup(models.TextChoices):
    A_POS = "A+", "A+"
    A_NEG = "A-", "A-"
    B_POS = "B+", "B+"
    B_NEG = "B-", "B-"
    AB_POS = "AB+", "AB+"
    AB_NEG = "AB-", "AB-"
    O_POS = "O+", "O+"
    O_NEG = "O-", "O-"


class ConsentStatus(models.TextChoices):
    GRANTED = "granted", "Granted"
    DENIED = "denied", "Denied"
    WITHDRAWN = "withdrawn", "Withdrawn"


class MergeStatus(models.TextChoices):
    APPROVED = "approved", "Approved"
    EXECUTED = "executed", "Executed"
    REVERSED = "reversed", "Reversed"


class ReferralSourceType(models.TextChoices):
    SELF = "self", "Self / Walk-in"
    DOCTOR = "doctor", "Referring Doctor"
    CLINIC_HOSPITAL = "clinic_hospital", "Referring Clinic / Hospital"
    OUTREACH_CAMP = "outreach_camp", "Rural / Health Camp"
    GOVERNMENT_SCHEME = "government_scheme", "Government Scheme / Programme"
    OTHER = "other", "Other"


class IdentifierVerificationSource(models.TextChoices):
    NONE = "none", "Unverified"
    MANUAL_STAFF_SIGHTING = "manual_staff_sighting", "Manual Staff Sighting"
    EXTERNAL_ABDM = "external_abdm", "External ABDM Verification"


class Patient(NonDeletableModelMixin):
    """Canonical permanent patient identity across all hospital encounters (`FR-PAT`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="patients"
    )
    uhid = models.CharField(max_length=30)
    patient_type = models.CharField(
        max_length=20, choices=PatientType.choices, default=PatientType.REGULAR
    )
    first_name = models.CharField(max_length=100, null=True, blank=True)
    middle_name = models.CharField(max_length=100, null=True, blank=True)
    last_name = models.CharField(max_length=100, null=True, blank=True)
    normalized_name = models.CharField(max_length=310, blank=True, default="")
    date_of_birth = models.DateField(null=True, blank=True)
    age_years_estimate = models.PositiveSmallIntegerField(null=True, blank=True)
    sex_at_registration = models.CharField(
        max_length=20, choices=SexAtRegistration.choices, null=True, blank=True
    )
    gender_identity = models.CharField(max_length=40, null=True, blank=True)
    blood_group = models.CharField(
        max_length=5, choices=BloodGroup.choices, null=True, blank=True
    )
    mobile_primary = models.CharField(max_length=20, null=True, blank=True)
    mobile_secondary = models.CharField(max_length=20, null=True, blank=True)
    email = models.EmailField(max_length=254, null=True, blank=True)
    preferred_language = models.CharField(
        max_length=10, choices=PreferredLanguage.choices, default=PreferredLanguage.EN
    )
    address_line_1 = models.CharField(max_length=200, null=True, blank=True)
    address_line_2 = models.CharField(max_length=200, null=True, blank=True)
    village_or_locality = models.CharField(max_length=120, null=True, blank=True)
    mandal_or_taluk = models.CharField(max_length=120, null=True, blank=True)
    district = models.CharField(max_length=100, null=True, blank=True)
    state = models.CharField(max_length=100, null=True, blank=True)
    pin_code = models.CharField(max_length=6, null=True, blank=True)
    identity_status = models.CharField(
        max_length=20, choices=IdentityStatus.choices, default=IdentityStatus.UNVERIFIED
    )
    merged_into_patient = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="merged_sources",
    )
    registered_at = models.DateTimeField(default=timezone.now)
    registration_source = models.CharField(
        max_length=30,
        choices=RegistrationSource.choices,
        default=RegistrationSource.COUNTER,
    )
    is_assisted_registration = models.BooleanField(default=False)
    shared_phone_belongs_to = models.CharField(max_length=80, null=True, blank=True)
    referral_source_type = models.CharField(
        max_length=40,
        choices=ReferralSourceType.choices,
        null=True,
        blank=True,
    )
    referring_party_name = models.CharField(max_length=160, null=True, blank=True)
    referring_contact = models.CharField(max_length=20, null=True, blank=True)
    referral_notes = models.TextField(null=True, blank=True)
    portal_user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="patient_profile",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by_id = models.UUIDField(null=True, blank=True, db_index=True)
    updated_by_id = models.UUIDField(null=True, blank=True, db_index=True)

    class Meta:
        db_table = "patients"
        ordering = ["-registered_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "uhid"],
                name="uq_patients_hospital_uhid",
            ),
            models.CheckConstraint(
                condition=Q(merged_into_patient__isnull=True)
                | ~Q(merged_into_patient=F("id")),
                name="ck_patients_no_self_merge",
            ),
            models.CheckConstraint(
                condition=~Q(patient_type=PatientType.REGULAR)
                | Q(date_of_birth__isnull=False)
                | Q(age_years_estimate__isnull=False),
                name="ck_patients_regular_dob_or_age",
            ),
            models.CheckConstraint(
                condition=~Q(patient_type=PatientType.REGULAR)
                | (Q(first_name__isnull=False) & ~Q(first_name="")),
                name="ck_patients_regular_first_name",
            ),
            models.CheckConstraint(
                condition=Q(age_years_estimate__isnull=True)
                | (Q(age_years_estimate__gte=0) & Q(age_years_estimate__lte=130)),
                name="ck_patients_age_range",
            ),
            models.CheckConstraint(
                condition=Q(pin_code__isnull=True)
                | Q(pin_code="")
                | Q(pin_code__regex=r"^[0-9]{6}$"),
                name="ck_patients_pin_code_format",
            ),
        ]
        indexes = [
            models.Index(fields=["normalized_name"], name="idx_patients_norm_name"),
            models.Index(fields=["mobile_primary"], name="idx_patients_mobile"),
            models.Index(
                fields=["district", "village_or_locality"],
                name="idx_patients_geo",
            ),
            models.Index(fields=["merged_into_patient"], name="idx_patients_merged_to"),
        ]

    @property
    def full_name(self) -> str:
        parts = [self.first_name or "", self.middle_name or "", self.last_name or ""]
        return " ".join(p.strip() for p in parts if p and p.strip())

    def clean(self):
        super().clean()
        if self.patient_type == PatientType.REGULAR:
            if not (self.first_name and self.first_name.strip()):
                raise ValidationError({"first_name": "First name is required for regular registration."})
            if self.date_of_birth is None and self.age_years_estimate is None:
                raise ValidationError(
                    {"date_of_birth": "Provide date_of_birth or approximate_age for regular registration."}
                )
        if self.date_of_birth and self.date_of_birth > timezone.localdate():
            raise ValidationError({"date_of_birth": "Date of birth cannot be in the future."})
        if self.age_years_estimate is not None and not (0 <= self.age_years_estimate <= 130):
            raise ValidationError({"age_years_estimate": "Approximate age must be between 0 and 130."})
        if self.merged_into_patient_id and self.merged_into_patient_id == self.id:
            raise ValidationError({"merged_into_patient": "Patient cannot merge into itself."})
        if self.portal_user_id is not None:
            from apps.iam.models import IdentityType

            if getattr(self.portal_user, "identity_type", None) != IdentityType.PATIENT:
                raise ValidationError(
                    {"portal_user": "Only patient accounts may be linked to a Patient record."}
                )

    def save(self, *args, **kwargs):
        self.normalized_name = " ".join(self.full_name.lower().split())[:310]
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.uhid} - {self.full_name or 'Unnamed'}"


class PatientIdentityVerificationRequest(NonDeletableModelMixin):
    """Auditable identity-verification request; policy decides whether it may advance."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="identity_verification_requests"
    )
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="patient_verification_requests"
    )
    state = models.CharField(
        max_length=16,
        choices=PatientIdentityVerificationState.choices,
        default=PatientIdentityVerificationState.REQUESTED,
        db_index=True,
    )
    # Opaque references only. Never place identity documents, OTPs, or credential material here.
    evidence_references = models.JSONField(default=list, blank=True)
    idempotency_key_hash = models.CharField(max_length=64)
    request_fingerprint = models.CharField(max_length=64)
    decision_idempotency_key_hash = models.CharField(max_length=64, blank=True, default="")
    decision_fingerprint = models.CharField(max_length=64, blank=True, default="")
    decision_code = models.CharField(max_length=64, blank=True, default="")
    policy_version = models.CharField(max_length=80, blank=True, default="")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="patient_identity_verification_requests",
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="patient_identity_verification_decisions",
    )
    requested_at = models.DateTimeField(default=timezone.now)
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "pat_identity_verification_requests"
        ordering = ["-requested_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "idempotency_key_hash"],
                name="uq_pat_verify_request_key",
            ),
            models.UniqueConstraint(
                fields=["patient"],
                condition=Q(state=PatientIdentityVerificationState.REQUESTED),
                name="uq_pat_verify_pending_patient",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        state=PatientIdentityVerificationState.REQUESTED,
                        decided_by__isnull=True,
                        decided_at__isnull=True,
                        decision_code="",
                        policy_version="",
                        decision_idempotency_key_hash="",
                        decision_fingerprint="",
                    )
                    | Q(
                        state__in=[
                            PatientIdentityVerificationState.VERIFIED,
                            PatientIdentityVerificationState.REJECTED,
                            PatientIdentityVerificationState.REVOKED,
                        ],
                        decided_by__isnull=False,
                        decided_at__isnull=False,
                        decision_code__gt="",
                        policy_version__gt="",
                        decision_idempotency_key_hash__gt="",
                        decision_fingerprint__gt="",
                    )
                ),
                name="ck_pat_verify_decision_state",
            ),
        ]

    def clean(self):
        super().clean()
        if self.patient_id and self.hospital_id and self.patient.hospital_id != self.hospital_id:
            raise ValidationError({"hospital": "Verification hospital must match the patient hospital."})
        if not isinstance(self.evidence_references, list) or any(
            not isinstance(reference, str) or not reference.strip()
            for reference in self.evidence_references
        ):
            raise ValidationError({"evidence_references": "Use non-empty opaque reference strings."})


class FirstVisitVerificationRequest(NonDeletableModelMixin):
    """Reception intake for a separately reviewed first-visit identity proof.

    This record never links an IAM account. Account ownership and clinical
    identity decisions require the configured policy adapter before review.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    appointment = models.ForeignKey(
        "appointments.Appointment",
        on_delete=models.PROTECT,
        related_name="first_visit_verification_requests",
    )
    portal_user = models.ForeignKey(
        "iam.User",
        on_delete=models.PROTECT,
        related_name="first_visit_verification_requests",
    )
    candidate_patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="first_visit_verification_requests",
    )
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="first_visit_verification_requests",
    )
    state = models.CharField(
        max_length=16,
        choices=FirstVisitVerificationState.choices,
        default=FirstVisitVerificationState.REQUESTED,
        db_index=True,
    )
    idempotency_key_hash = models.CharField(max_length=64)
    request_fingerprint = models.CharField(max_length=64)
    decision_idempotency_key_hash = models.CharField(max_length=64, blank=True, default="")
    decision_fingerprint = models.CharField(max_length=64, blank=True, default="")
    decision_code = models.CharField(max_length=64, blank=True, default="")
    evidence_references = models.JSONField(default=list, blank=True)
    policy_version = models.CharField(max_length=80, blank=True, default="")
    portal_account_owner_confirmed_at = models.DateTimeField(null=True, blank=True)
    linked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="first_visit_clinical_links_completed",
    )
    linked_at = models.DateTimeField(null=True, blank=True)
    linkage_policy_version = models.CharField(max_length=80, blank=True, default="")
    linkage_idempotency_key_hash = models.CharField(max_length=64, blank=True, default="")
    linkage_fingerprint = models.CharField(max_length=64, blank=True, default="")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="first_visit_verification_requests_initiated",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="first_visit_verification_requests_reviewed",
    )
    requested_at = models.DateTimeField(default=timezone.now)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "pat_first_visit_verification_requests"
        ordering = ["-requested_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "idempotency_key_hash"],
                name="uq_pat_first_visit_request_key",
            ),
            models.UniqueConstraint(
                fields=["appointment"],
                condition=Q(state=FirstVisitVerificationState.REQUESTED),
                name="uq_pat_first_visit_open_appt",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        state=FirstVisitVerificationState.REQUESTED,
                        reviewed_by__isnull=True,
                        reviewed_at__isnull=True,
                        decision_code="",
                        policy_version="",
                        decision_idempotency_key_hash="",
                        decision_fingerprint="",
                    )
                    | Q(
                        state__in=[
                            FirstVisitVerificationState.VERIFIED,
                            FirstVisitVerificationState.REJECTED,
                        ],
                        reviewed_by__isnull=False,
                        reviewed_at__isnull=False,
                        decision_code__gt="",
                        policy_version__gt="",
                        decision_idempotency_key_hash__gt="",
                        decision_fingerprint__gt="",
                    )
                ),
                name="ck_pat_first_visit_review_state",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        linked_by__isnull=True,
                        linked_at__isnull=True,
                        linkage_policy_version="",
                        linkage_idempotency_key_hash="",
                        linkage_fingerprint="",
                    )
                    | Q(
                        state=FirstVisitVerificationState.VERIFIED,
                        linked_by__isnull=False,
                        linked_at__isnull=False,
                        linkage_policy_version__gt="",
                        linkage_idempotency_key_hash__gt="",
                        linkage_fingerprint__gt="",
                    )
                ),
                name="ck_pat_first_visit_link_state",
            ),
        ]

    def clean(self):
        super().clean()
        if self.hospital_id and self.candidate_patient_id and self.candidate_patient.hospital_id != self.hospital_id:
            raise ValidationError({"candidate_patient": "Patient must belong to the request hospital."})
        if self.hospital_id and self.appointment_id and self.appointment.department.hospital_id != self.hospital_id:
            raise ValidationError({"appointment": "Appointment must belong to the request hospital."})
        if self.appointment_id and self.portal_user_id and self.appointment.portal_user_id != self.portal_user_id:
            raise ValidationError({"portal_user": "Portal account must be the appointment's original account."})


class PatientPortalEnrollmentRequest(NonDeletableModelMixin):
    """Patient Portal enrollment state without provisioning or linking an IAM account."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="portal_enrollment_requests"
    )
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="patient_portal_enrollment_requests"
    )
    state = models.CharField(
        max_length=24,
        choices=PatientPortalEnrollmentState.choices,
        default=PatientPortalEnrollmentState.REQUESTED,
        db_index=True,
    )
    idempotency_key_hash = models.CharField(max_length=64)
    request_fingerprint = models.CharField(max_length=64)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="patient_portal_enrollment_requests",
    )
    requested_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "pat_portal_enrollment_requests"
        ordering = ["-requested_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "idempotency_key_hash"],
                name="uq_pat_enrollment_request_key",
            ),
            models.UniqueConstraint(
                fields=["patient"],
                condition=Q(
                    state__in=[
                        PatientPortalEnrollmentState.REQUESTED,
                        PatientPortalEnrollmentState.ACTIVATION_PENDING,
                        PatientPortalEnrollmentState.ACTIVE,
                    ]
                ),
                name="uq_pat_enrollment_open_patient",
            ),
        ]

    def clean(self):
        super().clean()
        if self.patient_id and self.hospital_id and self.patient.hospital_id != self.hospital_id:
            raise ValidationError({"hospital": "Enrollment hospital must match the patient hospital."})
        if self.patient_id and (
            self.patient.identity_status == IdentityStatus.MERGED
            or self.patient.merged_into_patient_id is not None
        ):
            raise ValidationError({"patient": "Merged patient records cannot be enrolled."})


class PatientIdentifier(NonDeletableModelMixin):
    """Verified or alias external identifiers preserved across merges."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="identifiers"
    )
    identifier_type = models.CharField(max_length=30)
    identifier_value = models.CharField(max_length=100)
    issuing_authority = models.CharField(max_length=100, null=True, blank=True)
    is_verified = models.BooleanField(default=False)
    verification_source = models.CharField(
        max_length=40,
        choices=IdentifierVerificationSource.choices,
        default=IdentifierVerificationSource.NONE,
    )
    verified_by_id = models.UUIDField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    valid_from = models.DateField(null=True, blank=True)
    valid_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "patient_identifiers"
        constraints = [
            models.UniqueConstraint(
                F("identifier_type"),
                Coalesce("issuing_authority", Value("")),
                F("identifier_value"),
                condition=~Q(identifier_value="") & Q(is_active=True),
                name="uq_pat_identifier_active",
            )
        ]
        indexes = [
            models.Index(
                fields=["patient", "identifier_type"], name="idx_pat_ident_pat_type"
            )
        ]


class PatientGuardian(NonDeletableModelMixin):
    """Patient guardian / attendant record created ONLY when supplied (`CR-02`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="guardians"
    )
    guardian_name = models.CharField(max_length=160)
    relationship = models.CharField(max_length=40, null=True, blank=True)
    mobile = models.CharField(max_length=20, null=True, blank=True)
    email = models.EmailField(max_length=254, null=True, blank=True)
    address = models.TextField(null=True, blank=True)
    is_primary = models.BooleanField(default=False)
    is_legal_guardian = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "patient_guardians"
        constraints = [
            models.CheckConstraint(
                condition=~Q(guardian_name=""),
                name="ck_pat_guardian_name_nonempty",
            )
        ]
        indexes = [
            models.Index(
                fields=["patient", "is_primary"], name="idx_pat_guardian_primary"
            )
        ]


class PatientEmergencyContact(NonDeletableModelMixin):
    """Emergency notification contact distinct from guardian & legal consent (`CR-02`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="emergency_contacts"
    )
    contact_name = models.CharField(max_length=160)
    relationship = models.CharField(max_length=40, null=True, blank=True)
    phone = models.CharField(max_length=20, null=True, blank=True)
    priority_order = models.PositiveSmallIntegerField(default=1)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "patient_emergency_contacts"
        ordering = ["priority_order", "created_at"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(contact_name=""),
                name="ck_pat_ec_name_nonempty",
            ),
            models.CheckConstraint(
                condition=Q(priority_order__gte=1),
                name="ck_pat_ec_priority_pos",
            ),
        ]
        indexes = [
            models.Index(
                fields=["patient", "priority_order"], name="idx_pat_ec_priority"
            )
        ]


class PatientConsent(NonDeletableModelMixin):
    """Explicit auditable consent record (never inferred from contacts/guardians)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="consents"
    )
    consent_type = models.CharField(max_length=50)
    consent_status = models.CharField(max_length=20, choices=ConsentStatus.choices)
    captured_at = models.DateTimeField(default=timezone.now)
    captured_by_id = models.UUIDField(null=True, blank=True)
    witness_name = models.CharField(max_length=160, null=True, blank=True)
    document_id = models.UUIDField(null=True, blank=True)
    valid_until = models.DateTimeField(null=True, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    withdrawal_reason = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "patient_consents"
        constraints = [
            models.CheckConstraint(
                condition=Q(consent_status__in=ConsentStatus.values),
                name="ck_pat_consent_status_valid",
            )
        ]
        indexes = [
            models.Index(
                fields=["patient", "consent_type", "captured_at"],
                name="idx_pat_consent_type_time",
            )
        ]


class PatientIdentityMerge(NonDeletableModelMixin):
    """Non-destructive segregated-duty patient merge lineage (Phase 6 FR-MRD execution)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source_patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="merge_as_source"
    )
    target_patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="merge_as_target"
    )
    match_reason = models.CharField(max_length=40)
    evidence_summary = models.TextField()
    requested_by_id = models.UUIDField()
    approved_by_id = models.UUIDField()
    approved_at = models.DateTimeField()
    merge_status = models.CharField(max_length=20, choices=MergeStatus.choices)
    executed_at = models.DateTimeField(null=True, blank=True)
    reversal_of = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reversals",
    )
    reversal_reason = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "patient_identity_merges"
        constraints = [
            models.CheckConstraint(
                condition=~Q(source_patient=F("target_patient")),
                name="ck_pat_merge_distinct_patients",
            ),
            models.CheckConstraint(
                condition=~Q(requested_by_id=F("approved_by_id")),
                name="ck_pat_merge_distinct_actors",
            ),
            models.UniqueConstraint(
                fields=["source_patient"],
                condition=Q(merge_status__in=[MergeStatus.APPROVED, MergeStatus.EXECUTED]),
                name="uq_pat_merge_active_source",
            ),
        ]


class PortalDelegationRelationship(models.TextChoices):
    PARENT = "parent", "Parent"
    LEGAL_GUARDIAN = "legal_guardian", "Legal Guardian"
    SPOUSE = "spouse", "Spouse"
    CHILD = "child", "Adult Child / Caregiver"
    CAREGIVER = "caregiver", "Authorized Caregiver"


class PortalDelegationStatus(models.TextChoices):
    PENDING_CONSENT = "pending_consent", "Pending Consent / Verification"
    ACTIVE = "active", "Active"
    REVOKED = "revoked", "Revoked"
    EXPIRED = "expired", "Expired"


class PortalDelegationVerificationStatus(models.TextChoices):
    PENDING = "pending", "Pending Verification"
    VERIFIED = "verified", "Verified"
    REJECTED = "rejected", "Rejected"


class RescheduleRequestStatus(models.TextChoices):
    PENDING = "pending", "Pending Receptionist Approval"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    CANCELLED = "cancelled", "Cancelled"


class PortalFeedbackCategory(models.TextChoices):
    CONSULTATION = "consultation", "Doctor Consultation"
    NURSING = "nursing", "Nursing Care"
    DIAGNOSTICS = "diagnostics", "Laboratory & Radiology"
    BILLING = "billing", "Billing & Refunds"
    FACILITY = "facility", "Hospital Facility"
    GENERAL = "general", "General Experience"


class PatientPortalActivity(NonDeletableModelMixin):
    """Server-side activity & 15-day released-result inactivity expiry state (FR-POR)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.OneToOneField(
        Patient, on_delete=models.PROTECT, related_name="portal_activity"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="portal_activities",
    )
    last_active_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_result_viewed_at = models.DateTimeField(null=True, blank=True)
    inactivity_window_days = models.PositiveSmallIntegerField(default=15)
    reactivated_at = models.DateTimeField(null=True, blank=True)
    reactivated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reactivated_portal_activities",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "patient_portal_activities"
        constraints = [
            models.CheckConstraint(
                condition=Q(inactivity_window_days__gte=1),
                name="ck_pat_por_activity_days_pos",
            )
        ]

    def __str__(self) -> str:
        return f"PortalActivity({self.patient_id}, last={self.last_active_at.isoformat()})"


class PatientPortalDelegation(NonDeletableModelMixin):
    """Verified guardian/dependent consent delegation with granular scopes & revocation (FR-POR)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="portal_delegations"
    )
    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="portal_delegations"
    )
    guardian_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="dependent_portal_delegations",
    )
    guardian_record = models.ForeignKey(
        PatientGuardian,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="portal_delegations",
    )
    consent_record = models.ForeignKey(
        PatientConsent,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="portal_delegations",
    )
    relationship = models.CharField(
        max_length=32, choices=PortalDelegationRelationship.choices
    )
    verification_status = models.CharField(
        max_length=20,
        choices=PortalDelegationVerificationStatus.choices,
        default=PortalDelegationVerificationStatus.PENDING,
    )
    status = models.CharField(
        max_length=20,
        choices=PortalDelegationStatus.choices,
        default=PortalDelegationStatus.PENDING_CONSENT,
    )
    scope_clinical = models.BooleanField(default=True)
    scope_appointments = models.BooleanField(default=True)
    scope_billing = models.BooleanField(default=True)
    valid_from = models.DateTimeField(default=timezone.now)
    valid_until = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="verified_portal_delegations",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_portal_delegations",
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    revocation_reason = models.CharField(max_length=300, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_portal_delegations",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "patient_portal_delegations"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["guardian_user", "status"], name="idx_pat_por_del_guard_stat"
            ),
            models.Index(
                fields=["patient", "status"], name="idx_pat_por_del_pat_stat"
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["patient", "guardian_user"],
                condition=Q(
                    status__in=[
                        PortalDelegationStatus.PENDING_CONSENT,
                        PortalDelegationStatus.ACTIVE,
                    ]
                ),
                name="uq_pat_por_active_delegation",
            ),
            models.CheckConstraint(
                condition=~Q(status=PortalDelegationStatus.ACTIVE)
                | (
                    Q(verification_status=PortalDelegationVerificationStatus.VERIFIED)
                    & Q(verified_at__isnull=False)
                    & Q(consent_record__isnull=False)
                ),
                name="ck_pat_por_delegation_active_verified",
            ),
        ]


class PatientAppointmentRescheduleRequest(NonDeletableModelMixin):
    """Patient-initiated appointment reschedule awaiting Receptionist approval (FR-POR / FR-APT)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request_number = models.CharField(max_length=40, unique=True)
    appointment = models.ForeignKey(
        "appointments.Appointment",
        on_delete=models.PROTECT,
        related_name="reschedule_requests",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="appointment_reschedule_requests",
    )
    portal_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="pre_registration_appointment_reschedule_requests",
    )
    requested_doctor = models.ForeignKey(
        "appointments.DoctorProfile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    requested_department = models.ForeignKey(
        "administration.Department",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    requested_start_at = models.DateTimeField()
    requested_end_at = models.DateTimeField()
    reason = models.CharField(max_length=300)
    status = models.CharField(
        max_length=20,
        choices=RescheduleRequestStatus.choices,
        default=RescheduleRequestStatus.PENDING,
        db_index=True,
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="requested_appointment_reschedules",
    )
    requested_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="decided_appointment_reschedules",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_remarks = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "patient_appointment_reschedule_requests"
        ordering = ["-requested_at", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(patient__isnull=False, portal_user__isnull=True)
                | Q(patient__isnull=True, portal_user__isnull=False),
                name="ck_pat_apt_resched_exactly_one_owner",
            ),
            models.UniqueConstraint(
                fields=["appointment"],
                condition=Q(status=RescheduleRequestStatus.PENDING),
                name="uq_pat_apt_pending_reschedule",
            ),
            models.CheckConstraint(
                condition=Q(requested_end_at__gt=F("requested_start_at")),
                name="ck_pat_apt_resched_end_after_start",
            ),
            models.CheckConstraint(
                condition=~Q(reason=""),
                name="ck_pat_apt_resched_reason_nonblank",
            ),
        ]

    def clean(self):
        super().clean()
        if bool(self.patient_id) == bool(self.portal_user_id):
            raise ValidationError("Exactly one Patient or pre-registration Portal account is required.")
        if self.appointment_id:
            if self.patient_id is not None and self.appointment.patient_id != self.patient_id:
                raise ValidationError({"appointment": "Appointment must belong to the selected Patient."})
            if self.portal_user_id is not None and (
                self.appointment.portal_user_id != self.portal_user_id
                or self.appointment.patient_id is not None
            ):
                raise ValidationError({"appointment": "Appointment must belong to the selected pre-registration account."})


class PatientPortalFeedback(NonDeletableModelMixin):
    """Patient feedback & follow-up experience record scoped to own visits (FR-POR)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    feedback_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile, on_delete=models.PROTECT, related_name="portal_feedbacks"
    )
    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="portal_feedbacks"
    )
    encounter = models.ForeignKey(
        "opd.Encounter",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="portal_feedbacks",
    )
    doctor = models.ForeignKey(
        "appointments.DoctorProfile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="portal_feedbacks",
    )
    rating = models.PositiveSmallIntegerField()
    category = models.CharField(
        max_length=30,
        choices=PortalFeedbackCategory.choices,
        default=PortalFeedbackCategory.GENERAL,
    )
    comments = models.TextField(blank=True, default="")
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submitted_portal_feedbacks",
    )
    submitted_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "patient_portal_feedbacks"
        ordering = ["-submitted_at", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(rating__gte=1) & Q(rating__lte=5),
                name="ck_pat_por_feedback_rating_1_5",
            )
        ]
