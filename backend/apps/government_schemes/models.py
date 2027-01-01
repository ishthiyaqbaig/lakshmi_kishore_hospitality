from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.administration.models import HospitalProfile, ServiceCatalog
from apps.billing.models import Invoice
from apps.common.models import BaseUUIDModel
from apps.insurance.models import InsurerMaster
from apps.ipd.models import Admission
from apps.opd.models import Encounter
from apps.patients.models import Patient
from apps.payments.models import Payment
from apps.rural_healthcare.models import GovernmentSchemeInfo, RuralConcessionTag


class NonDeletableGovQuerySet(models.QuerySet):
    """Block bulk physical deletion of auditable FR-GOV scheme records (POL-11)."""

    def delete(self):
        raise PermissionError(
            f"{self.model.__name__} records cannot be hard-deleted (POL-11 / FR-GOV)."
        )


class NonDeletableGovManager(models.Manager):
    def get_queryset(self):
        return NonDeletableGovQuerySet(self.model, using=self._db)


class GovSchemeCategory(models.TextChoices):
    CENTRAL_HEALTH = "central_health", "Central Government Health Scheme (e.g. AB-PMJAY / CGHS)"
    STATE_HEALTH = "state_health", "State Assurance Health Scheme (e.g. Aarogyasri)"
    STATE_EMPLOYEE = "state_employee", "State Employee / Pensioner Health Scheme (EHS)"
    MATERNAL_CHILD = "maternal_child", "Maternal & Child Health Welfare Scheme"
    SENIOR_CITIZEN = "senior_citizen", "Senior Citizen / BPL Welfare Scheme"


class GovBeneficiaryVerificationStatus(models.TextChoices):
    DOCUMENTED_UNVERIFIED = "documented_unverified", "Documented (Unverified)"
    MANUAL_CARD_SIGHTED = "manual_card_sighted", "Manual Card / Ration Document Sighted"
    PENDING_EXTERNAL_PORTAL = "pending_external_portal", "Pending External Scheme Portal"
    VERIFIED_EXTERNAL_PORTAL = "verified_external_portal", "Verified via Official Scheme Portal"
    REJECTED = "rejected", "Rejected"


class GovAuthStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SUBMITTED = "submitted", "Submitted to Scheme Desk / Portal"
    QUERY_RAISED = "query_raised", "Query Raised"
    APPROVED = "approved", "Approved"
    PARTIALLY_APPROVED = "partially_approved", "Partially Approved"
    REJECTED = "rejected", "Rejected"
    CANCELLED = "cancelled", "Cancelled"


class GovClaimStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SUBMITTED = "submitted", "Submitted"
    UNDER_REVIEW = "under_review", "Under Scheme Audit / Review"
    QUERY_RAISED = "query_raised", "Query Raised"
    APPROVED = "approved", "Approved for Settlement"
    REJECTED = "rejected", "Rejected"
    RESUBMITTED = "resubmitted", "Resubmitted"
    SETTLED = "settled", "Settled"


class GovClaimDocumentCategory(models.TextChoices):
    SCHEME_CARD = "scheme_card", "Beneficiary Scheme / Ration / PM-JAY Card"
    ID_PROOF = "id_proof", "Government Identity Proof"
    PREAUTH_APPROVAL = "preauth_approval", "Pre-Authorization Approval Letter"
    CLINICAL_NOTES = "clinical_notes", "Clinical / Operative Notes"
    DISCHARGE_SUMMARY = "discharge_summary", "Signed Discharge Summary"
    DIAGNOSTIC_REPORT = "diagnostic_report", "Lab / Radiology Evidence"
    FINAL_INVOICE = "final_invoice", "Itemized Final Invoice"
    QUERY_RESPONSE = "query_response", "Scheme Query Clarification"


class GovSettlementFinancePostingStatus(models.TextChoices):
    PENDING_FR_FIN_POSTING = "pending_fr_fin_posting", "Pending FR-FIN Ledger Posting"
    POSTED = "posted", "Posted to Finance Ledger"


class GovSchemeRuleConfig(BaseUUIDModel):
    """Hospital-configured FR-GOV operational rules linked 1:1 to FR-RUR GovernmentSchemeInfo."""

    objects = NonDeletableGovManager()

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="gov_scheme_rules",
    )
    scheme_info = models.OneToOneField(
        GovernmentSchemeInfo,
        on_delete=models.PROTECT,
        related_name="gov_rule_config",
    )
    linked_insurer = models.ForeignKey(
        InsurerMaster,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="gov_scheme_rules",
    )
    scheme_category = models.CharField(
        max_length=24,
        choices=GovSchemeCategory.choices,
        default=GovSchemeCategory.STATE_HEALTH,
    )
    payer_category = models.CharField(max_length=40, default="GOVT_SCHEME")
    coverage_cap_per_family_annual = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    coverage_cap_per_episode = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    default_patient_copay_pct = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0.00")
    )
    preauth_required = models.BooleanField(default=True)
    supports_cashless = models.BooleanField(default=True)
    external_gateway_key = models.CharField(max_length=60, default="fail_closed")
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    rules_metadata = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    effective_from = models.DateField(null=True, blank=True)
    effective_to = models.DateField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_gov_scheme_rules",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_gov_scheme_rules",
    )

    class Meta:
        db_table = "gov_scheme_rules"
        ordering = ["scheme_info__scheme_code", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(coverage_cap_per_family_annual__gte=Decimal("0.00"))
                    & Q(coverage_cap_per_episode__gte=Decimal("0.00"))
                    & Q(default_patient_copay_pct__gte=Decimal("0.00"))
                    & Q(default_patient_copay_pct__lte=Decimal("100.00"))
                    & ~Q(payer_category="")
                    & (Q(effective_to__isnull=True) | Q(effective_to__gte=F("effective_from")))
                ),
                name="ck_gov_rule_limits_and_dates",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "GovSchemeRuleConfig records cannot be hard-deleted (POL-11 / FR-GOV)."
        )


class GovTreatmentPackage(BaseUUIDModel):
    """Hospital-configured government scheme treatment package & approved tariff schedule."""

    objects = NonDeletableGovManager()

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="gov_treatment_packages",
    )
    scheme_info = models.ForeignKey(
        GovernmentSchemeInfo,
        on_delete=models.PROTECT,
        related_name="gov_treatment_packages",
    )
    package_code = models.CharField(max_length=40)
    package_name_en = models.CharField(max_length=200)
    package_name_te = models.CharField(max_length=200, blank=True, default="")
    procedure_category = models.CharField(max_length=80, blank=True, default="GENERAL")
    linked_service = models.ForeignKey(
        ServiceCatalog,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="gov_treatment_packages",
    )
    approved_package_rate = models.DecimalField(max_digits=14, decimal_places=2)
    default_copay_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    expected_los_days = models.PositiveIntegerField(default=0)
    preauth_mandatory = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    effective_from = models.DateField(null=True, blank=True)
    effective_to = models.DateField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_gov_packages",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_gov_packages",
    )

    class Meta:
        db_table = "gov_treatment_packages"
        ordering = ["package_code", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "scheme_info", "package_code"],
                name="uq_gov_pkg_hosp_scheme_code",
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(package_code="")
                    & ~Q(package_name_en="")
                    & Q(approved_package_rate__gt=Decimal("0.00"))
                    & Q(default_copay_amount__gte=Decimal("0.00"))
                ),
                name="ck_gov_pkg_rates_positive",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "GovTreatmentPackage records cannot be hard-deleted (POL-11 / FR-GOV)."
        )


class GovTreatmentPackageVersion(BaseUUIDModel):
    """Immutable version history ledger for GovTreatmentPackage (GOV-008)."""

    objects = NonDeletableGovManager()

    package = models.ForeignKey(
        GovTreatmentPackage,
        on_delete=models.PROTECT,
        related_name="versions",
    )
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="gov_package_versions",
    )
    version_number = models.PositiveIntegerField()
    approved_package_rate = models.DecimalField(max_digits=14, decimal_places=2)
    default_copay_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    effective_from = models.DateField(null=True, blank=True)
    effective_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    change_reason = models.TextField(blank=True, default="")
    snapshot_json = models.JSONField(default=dict, blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="gov_package_versions_changed",
    )

    class Meta:
        db_table = "gov_treatment_package_versions"
        ordering = ["-version_number", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["package", "version_number"],
                name="uq_gov_pkg_version_num",
            ),
        ]


class GovBeneficiaryEnrollment(BaseUUIDModel):
    """Beneficiary scheme enrollment & documented eligibility (never unverified-approved)."""

    objects = NonDeletableGovManager()

    beneficiary_record_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="gov_beneficiaries",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="gov_beneficiaries",
    )
    scheme_info = models.ForeignKey(
        GovernmentSchemeInfo,
        on_delete=models.PROTECT,
        related_name="gov_beneficiaries",
    )
    rural_concession_tag = models.ForeignKey(
        RuralConcessionTag,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="gov_beneficiary_enrollments",
    )
    beneficiary_scheme_id = models.CharField(max_length=80)
    family_card_number = models.CharField(max_length=80, blank=True, default="")
    household_head_name = models.CharField(max_length=160, blank=True, default="")
    beneficiary_category = models.CharField(max_length=40, blank=True, default="")
    valid_from = models.DateField()
    valid_to = models.DateField()
    annual_utilized_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    verification_status = models.CharField(
        max_length=32,
        choices=GovBeneficiaryVerificationStatus.choices,
        default=GovBeneficiaryVerificationStatus.DOCUMENTED_UNVERIFIED,
    )
    is_eligibility_verified = models.BooleanField(default=False)
    external_reference = models.CharField(max_length=120, blank=True, default="")
    remarks = models.TextField(blank=True, default="")
    checked_at = models.DateTimeField()
    checked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="checked_gov_beneficiaries",
    )
    is_active = models.BooleanField(default=True)
    effective_from = models.DateField(null=True, blank=True)
    effective_to = models.DateField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "gov_beneficiaries"
        ordering = ["-checked_at", "id"]
        indexes = [
            models.Index(
                fields=["hospital", "patient", "is_active"], name="idx_gov_ben_pat_active"
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "scheme_info", "beneficiary_scheme_id", "patient"],
                name="uq_gov_ben_hosp_scheme_card_pat",
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(beneficiary_scheme_id="")
                    & Q(valid_to__gte=F("valid_from"))
                    & Q(annual_utilized_amount__gte=Decimal("0.00"))
                ),
                name="ck_gov_ben_dates_and_util",
            ),
            models.CheckConstraint(
                condition=Q(is_eligibility_verified=False)
                | Q(verification_status=GovBeneficiaryVerificationStatus.VERIFIED_EXTERNAL_PORTAL),
                name="ck_gov_ben_no_unverified_verify",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "GovBeneficiaryEnrollment records cannot be hard-deleted (POL-11 / FR-GOV)."
        )


class GovSchemeAuthorization(BaseUUIDModel):
    """Scheme pre-authorization / package blocking request (`FR-GOV`)."""

    objects = NonDeletableGovManager()

    authorization_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="gov_authorizations",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="gov_authorizations",
    )
    scheme_info = models.ForeignKey(
        GovernmentSchemeInfo,
        on_delete=models.PROTECT,
        related_name="gov_authorizations",
    )
    beneficiary = models.ForeignKey(
        GovBeneficiaryEnrollment,
        on_delete=models.PROTECT,
        related_name="authorizations",
    )
    package = models.ForeignKey(
        GovTreatmentPackage,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="authorizations",
    )
    admission = models.ForeignKey(
        Admission,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="gov_authorizations",
    )
    encounter = models.ForeignKey(
        Encounter,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="gov_authorizations",
    )
    is_cashless_requested = models.BooleanField(default=True)
    requested_amount = models.DecimalField(max_digits=14, decimal_places=2)
    approved_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    govt_auth_reference = models.CharField(max_length=120, blank=True, default="")
    clinical_justification = models.TextField()
    status = models.CharField(
        max_length=24,
        choices=GovAuthStatus.choices,
        default=GovAuthStatus.DRAFT,
    )
    submitted_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="decided_gov_authorizations",
    )
    decision_notes = models.TextField(blank=True, default="")
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_gov_authorizations",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_gov_authorizations",
    )

    class Meta:
        db_table = "gov_authorizations"
        ordering = ["-created_at", "id"]
        indexes = [
            models.Index(fields=["hospital", "patient", "status"], name="idx_gov_auth_pat_stat"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(requested_amount__gt=Decimal("0.00"))
                & Q(approved_amount__gte=Decimal("0.00"))
                & ~Q(clinical_justification=""),
                name="ck_gov_auth_amounts_nonblank",
            ),
            models.CheckConstraint(
                condition=~Q(
                    status__in=(GovAuthStatus.APPROVED, GovAuthStatus.PARTIALLY_APPROVED)
                )
                | Q(approved_amount__gt=Decimal("0.00")),
                name="ck_gov_auth_approved_amount",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "GovSchemeAuthorization records cannot be hard-deleted (POL-11 / FR-GOV)."
        )


class GovSchemeClaim(BaseUUIDModel):
    """Government scheme claim anchored to Patient, Scheme, Beneficiary & canonical Invoice."""

    objects = NonDeletableGovManager()

    claim_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="gov_claims",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="gov_claims",
    )
    scheme_info = models.ForeignKey(
        GovernmentSchemeInfo,
        on_delete=models.PROTECT,
        related_name="gov_claims",
    )
    beneficiary = models.ForeignKey(
        GovBeneficiaryEnrollment,
        on_delete=models.PROTECT,
        related_name="claims",
    )
    package = models.ForeignKey(
        GovTreatmentPackage,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="claims",
    )
    admission = models.ForeignKey(
        Admission,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="gov_claims",
    )
    encounter = models.ForeignKey(
        Encounter,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="gov_claims",
    )
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.PROTECT,
        related_name="gov_claims",
    )
    authorization = models.ForeignKey(
        GovSchemeAuthorization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="claims",
    )
    claimed_amount = models.DecimalField(max_digits=14, decimal_places=2)
    approved_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    patient_contribution_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    contribution_collected_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    disallowed_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    settled_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    receivable_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    status = models.CharField(
        max_length=24,
        choices=GovClaimStatus.choices,
        default=GovClaimStatus.DRAFT,
    )
    resubmission_count = models.PositiveIntegerField(default=0)
    portal_claim_reference = models.CharField(max_length=120, blank=True, default="")
    rejection_reason = models.TextField(blank=True, default="")
    submitted_at = models.DateTimeField(null=True, blank=True)
    settled_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_gov_claims",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_gov_claims",
    )

    class Meta:
        db_table = "gov_claims"
        ordering = ["-created_at", "id"]
        indexes = [
            models.Index(fields=["hospital", "patient", "status"], name="idx_gov_clm_pat_stat"),
            models.Index(fields=["hospital", "scheme_info", "status"], name="idx_gov_clm_sch_stat"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["invoice"],
                name="uq_gov_one_claim_per_invoice",
            ),
            models.CheckConstraint(
                condition=(
                    Q(claimed_amount__gt=Decimal("0.00"))
                    & Q(approved_amount__gte=Decimal("0.00"))
                    & Q(patient_contribution_amount__gte=Decimal("0.00"))
                    & Q(contribution_collected_amount__gte=Decimal("0.00"))
                    & Q(disallowed_amount__gte=Decimal("0.00"))
                    & Q(settled_amount__gte=Decimal("0.00"))
                    & Q(receivable_amount__gte=Decimal("0.00"))
                ),
                name="ck_gov_claim_amounts_non_neg",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "GovSchemeClaim records cannot be hard-deleted (POL-11 / FR-GOV)."
        )


class GovClaimStatusEvent(BaseUUIDModel):
    """Immutable append-only status & financial snapshot log for FR-GOV claims."""

    objects = NonDeletableGovManager()

    claim = models.ForeignKey(
        GovSchemeClaim,
        on_delete=models.PROTECT,
        related_name="history_events",
    )
    from_status = models.CharField(max_length=24, blank=True, default="")
    to_status = models.CharField(max_length=24)
    event_type = models.CharField(max_length=40)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="gov_claim_history_events",
    )
    notes = models.TextField(blank=True, default="")
    snapshot_json = models.JSONField(default=dict)
    occurred_at = models.DateTimeField()

    class Meta:
        db_table = "gov_claim_history"
        ordering = ["occurred_at", "id"]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "GovClaimStatusEvent records cannot be hard-deleted (POL-11 / FR-GOV)."
        )


class GovClaimDocument(BaseUUIDModel):
    """Scheme claim document references bound to canonical EMR ClinicalNote / MRD index."""

    objects = NonDeletableGovManager()

    document_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="gov_claim_documents",
    )
    claim = models.ForeignKey(
        GovSchemeClaim,
        on_delete=models.PROTECT,
        related_name="documents",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="gov_claim_documents",
    )
    document_category = models.CharField(
        max_length=32, choices=GovClaimDocumentCategory.choices
    )
    title = models.CharField(max_length=180)
    file_name = models.CharField(max_length=200, blank=True, default="")
    mime_type = models.CharField(max_length=80, blank=True, default="")
    emr_clinical_note_id = models.UUIDField(null=True, blank=True)
    mrd_record_index_id = models.UUIDField(null=True, blank=True)
    external_document_file_id = models.UUIDField(null=True, blank=True)
    verification_status = models.CharField(
        max_length=24,
        choices=[
            ("pending_review", "Pending Review"),
            ("verified", "Verified"),
            ("rejected", "Rejected"),
        ],
        default="pending_review",
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="verified_gov_claim_documents",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_notes = models.TextField(blank=True, default="")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="uploaded_gov_claim_documents",
    )

    class Meta:
        db_table = "gov_claim_documents"
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(title=""),
                name="ck_gov_doc_title_nonblank",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "GovClaimDocument records cannot be hard-deleted (POL-11 / FR-GOV)."
        )


class GovSchemeSettlement(BaseUUIDModel):
    """Single atomic settlement record per FR-GOV claim (prevents duplicate settlement)."""

    objects = NonDeletableGovManager()

    settlement_number = models.CharField(max_length=40, unique=True)
    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="gov_settlements",
    )
    claim = models.OneToOneField(
        GovSchemeClaim,
        on_delete=models.PROTECT,
        related_name="settlement",
    )
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.PROTECT,
        related_name="gov_settlements",
    )
    scheme_info = models.ForeignKey(
        GovernmentSchemeInfo,
        on_delete=models.PROTECT,
        related_name="gov_settlements",
    )
    approved_amount_snapshot = models.DecimalField(max_digits=14, decimal_places=2)
    settled_amount = models.DecimalField(max_digits=14, decimal_places=2)
    tds_or_deduction_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    disallowed_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    patient_contribution_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    treasury_payment_reference = models.CharField(max_length=120)
    settlement_date = models.DateField()
    finance_posting_status = models.CharField(
        max_length=32,
        choices=GovSettlementFinancePostingStatus.choices,
        default=GovSettlementFinancePostingStatus.PENDING_FR_FIN_POSTING,
    )
    is_reversed = models.BooleanField(default=False)
    reversal_reason = models.TextField(blank=True, default="")
    reversed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reversed_gov_settlements",
    )
    reversed_at = models.DateTimeField(null=True, blank=True)
    outbox_event_id = models.UUIDField()
    settled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="settled_gov_claims",
    )
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "gov_settlements"
        ordering = ["-settlement_date", "-created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(settled_amount__gt=Decimal("0.00"))
                    & Q(approved_amount_snapshot__gte=F("settled_amount"))
                    & Q(tds_or_deduction_amount__gte=Decimal("0.00"))
                    & Q(disallowed_amount__gte=Decimal("0.00"))
                    & Q(patient_contribution_amount__gte=Decimal("0.00"))
                    & ~Q(treasury_payment_reference="")
                ),
                name="ck_gov_settlement_amounts_ref",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "GovSchemeSettlement records cannot be hard-deleted (POL-11 / FR-GOV)."
        )


class GovPatientContributionTrace(BaseUUIDModel):
    """Links patient contribution payments 1:1 to canonical FR-PAY Payment records."""

    objects = NonDeletableGovManager()

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="gov_contribution_traces",
    )
    claim = models.ForeignKey(
        GovSchemeClaim,
        on_delete=models.PROTECT,
        related_name="contribution_traces",
    )
    payment = models.OneToOneField(
        Payment,
        on_delete=models.PROTECT,
        related_name="gov_contribution_trace",
    )
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recorded_gov_contributions",
    )

    class Meta:
        db_table = "gov_contribution_traces"
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=Decimal("0.00")),
                name="ck_gov_contrib_amount_pos",
            ),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "GovPatientContributionTrace records cannot be hard-deleted (POL-11 / FR-GOV)."
        )



class GovExternalRequestType(models.TextChoices):
    ELIGIBILITY_VERIFY = "eligibility_verify", "External Eligibility Verification"
    AUTHORIZATION_SUBMIT = "authorization_submit", "External Authorization Submission"
    CLAIM_SUBMIT = "claim_submit", "External Claim Submission"


class GovExternalRequestStatus(models.TextChoices):
    PENDING_INTERFACE = "pending_interface", "Pending Approved External Interface"
    FAILED_UNAVAILABLE = "failed_unavailable", "Failed — External Portal Unavailable"
    RECONCILED = "reconciled", "Locally Reconciled (Not Externally Verified)"


class GovExternalRequestLog(BaseUUIDModel):
    """Auditable local tracking for external government scheme interface attempts (GOV-023)."""

    objects = NonDeletableGovManager()

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    hospital = models.ForeignKey(
        HospitalProfile,
        on_delete=models.PROTECT,
        related_name="gov_external_request_logs",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="gov_external_request_logs",
    )
    beneficiary = models.ForeignKey(
        GovBeneficiaryEnrollment,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="external_request_logs",
    )
    authorization = models.ForeignKey(
        GovSchemeAuthorization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="external_request_logs",
    )
    request_type = models.CharField(
        max_length=30,
        choices=GovExternalRequestType.choices,
        default=GovExternalRequestType.ELIGIBILITY_VERIFY,
    )
    external_reference_id = models.CharField(max_length=120, blank=True, default="")
    status = models.CharField(
        max_length=30,
        choices=GovExternalRequestStatus.choices,
        default=GovExternalRequestStatus.PENDING_INTERFACE,
    )
    attempt_count = models.PositiveIntegerField(default=1)
    last_error_code = models.CharField(max_length=80, blank=True, default="")
    last_error_message = models.TextField(blank=True, default="")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="gov_external_requests_initiated",
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    last_attempted_at = models.DateTimeField(auto_now=True)
    reconciled_at = models.DateTimeField(null=True, blank=True)
    reconciliation_notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "gov_external_request_logs"
        ordering = ["-requested_at", "id"]
        indexes = [
            models.Index(fields=["hospital", "status"], name="idx_gov_ext_hosp_status"),
            models.Index(fields=["hospital", "patient"], name="idx_gov_ext_hosp_pat"),
        ]
