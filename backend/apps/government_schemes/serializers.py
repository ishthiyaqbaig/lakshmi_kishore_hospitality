from decimal import Decimal

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.payments.models import PaymentMethod

from .models import (
    GovAuthStatus,
    GovBeneficiaryEnrollment,
    GovBeneficiaryVerificationStatus,
    GovClaimDocument,
    GovClaimDocumentCategory,
    GovClaimStatus,
    GovClaimStatusEvent,
    GovPatientContributionTrace,
    GovSchemeAuthorization,
    GovSchemeCategory,
    GovSchemeClaim,
    GovSchemeRuleConfig,
    GovSchemeSettlement,
    GovSettlementFinancePostingStatus,
    GovTreatmentPackage,
)


class GovSchemeRuleSerializer(serializers.ModelSerializer):
    scheme_code = serializers.CharField(source="scheme_info.scheme_code", read_only=True)
    name_en = serializers.CharField(source="scheme_info.name_en", read_only=True)
    name_te = serializers.CharField(source="scheme_info.name_te", read_only=True)
    official_authority = serializers.CharField(
        source="scheme_info.official_authority", read_only=True
    )
    eligibility_summary_en = serializers.CharField(
        source="scheme_info.eligibility_summary_en", read_only=True
    )
    eligibility_summary_te = serializers.CharField(
        source="scheme_info.eligibility_summary_te", read_only=True
    )
    required_documents = serializers.JSONField(
        source="scheme_info.required_documents", read_only=True
    )
    helpline_number = serializers.CharField(source="scheme_info.helpline_number", read_only=True)
    linked_insurer_code = serializers.SerializerMethodField()

    class Meta:
        model = GovSchemeRuleConfig
        fields = [
            "id",
            "hospital",
            "scheme_info",
            "scheme_code",
            "name_en",
            "name_te",
            "official_authority",
            "eligibility_summary_en",
            "eligibility_summary_te",
            "required_documents",
            "helpline_number",
            "linked_insurer",
            "linked_insurer_code",
            "scheme_category",
            "payer_category",
            "coverage_cap_per_family_annual",
            "coverage_cap_per_episode",
            "default_patient_copay_pct",
            "preauth_required",
            "supports_cashless",
            "external_gateway_key",
            "effective_from",
            "effective_to",
            "rules_metadata",
            "is_active",
            "version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_linked_insurer_code(self, obj: GovSchemeRuleConfig) -> str | None:
        return obj.linked_insurer.insurer_code if obj.linked_insurer_id else None


class GovSchemeRuleUpsertSerializer(serializers.Serializer):
    scheme_info_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    scheme_code = serializers.CharField(required=False, max_length=40, default="")
    name_en = serializers.CharField(required=False, allow_blank=True, max_length=180, default="")
    name_te = serializers.CharField(required=False, allow_blank=True, max_length=180, default="")
    official_authority = serializers.CharField(
        required=False, allow_blank=True, max_length=160, default=""
    )
    eligibility_summary_en = serializers.CharField(required=False, allow_blank=True, default="")
    eligibility_summary_te = serializers.CharField(required=False, allow_blank=True, default="")
    required_documents = serializers.ListField(
        child=serializers.CharField(max_length=120), required=False, default=list
    )
    helpline_number = serializers.CharField(
        required=False, allow_blank=True, max_length=30, default=""
    )
    linked_insurer_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    scheme_category = serializers.ChoiceField(
        choices=GovSchemeCategory.choices, default=GovSchemeCategory.STATE_HEALTH
    )
    payer_category = serializers.CharField(max_length=40, default="GOVT_SCHEME")
    coverage_cap_per_family_annual = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00"), default=Decimal("0.00")
    )
    coverage_cap_per_episode = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00"), default=Decimal("0.00")
    )
    default_patient_copay_pct = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal("0.00"),
        max_value=Decimal("100.00"),
        default=Decimal("0.00"),
    )
    preauth_required = serializers.BooleanField(default=True)
    supports_cashless = serializers.BooleanField(default=True)
    effective_from = serializers.DateField()
    effective_to = serializers.DateField(required=False, allow_null=True, default=None)
    rules_metadata = serializers.DictField(required=False, default=dict)
    is_active = serializers.BooleanField(default=True)

    def validate(self, attrs):
        if not attrs.get("scheme_info_id") and not (attrs.get("scheme_code") or "").strip():
            raise serializers.ValidationError(
                {"scheme_code": "Provide either scheme_info_id or scheme_code."}
            )
        if not attrs.get("scheme_info_id"):
            if not (attrs.get("name_en") or "").strip():
                raise serializers.ValidationError(
                    {"name_en": "name_en is required when registering a new scheme."}
                )
            if not (attrs.get("official_authority") or "").strip():
                raise serializers.ValidationError(
                    {"official_authority": "official_authority is required for a new scheme."}
                )
            if not (attrs.get("eligibility_summary_en") or "").strip():
                raise serializers.ValidationError(
                    {"eligibility_summary_en": "eligibility_summary_en is required."}
                )
        if attrs.get("effective_to") is not None and attrs["effective_to"] < attrs["effective_from"]:
            raise serializers.ValidationError(
                {"effective_to": "effective_to must be on or after effective_from."}
            )
        attrs["scheme_code"] = (attrs.get("scheme_code") or "").strip().upper()
        return attrs


class GovBeneficiaryReviewSerializer(serializers.Serializer):
    verification_status = serializers.ChoiceField(
        choices=(
            (GovBeneficiaryVerificationStatus.DOCUMENTED_UNVERIFIED, "Documented (Unverified)"),
            (GovBeneficiaryVerificationStatus.MANUAL_CARD_SIGHTED, "Manual Card Sighted"),
            (GovBeneficiaryVerificationStatus.REJECTED, "Rejected"),
        )
    )
    review_notes = serializers.CharField(min_length=3, max_length=2000)


class GovTreatmentPackageSerializer(serializers.ModelSerializer):
    scheme_code = serializers.CharField(source="scheme_info.scheme_code", read_only=True)
    linked_service_code = serializers.SerializerMethodField()

    class Meta:
        model = GovTreatmentPackage
        fields = [
            "id",
            "hospital",
            "scheme_info",
            "scheme_code",
            "package_code",
            "package_name_en",
            "package_name_te",
            "procedure_category",
            "linked_service",
            "linked_service_code",
            "approved_package_rate",
            "default_copay_amount",
            "expected_los_days",
            "preauth_mandatory",
            "is_active",
            "version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_linked_service_code(self, obj: GovTreatmentPackage) -> str | None:
        return obj.linked_service.service_code if obj.linked_service_id else None


class GovTreatmentPackageUpsertSerializer(serializers.Serializer):
    scheme_info_id = serializers.UUIDField()
    package_code = serializers.CharField(max_length=40)
    package_name_en = serializers.CharField(max_length=200)
    package_name_te = serializers.CharField(required=False, allow_blank=True, max_length=200, default="")
    procedure_category = serializers.CharField(
        required=False, allow_blank=True, max_length=80, default="GENERAL"
    )
    linked_service_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    approved_package_rate = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.01")
    )
    default_copay_amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00"), default=Decimal("0.00")
    )
    expected_los_days = serializers.IntegerField(min_value=0, default=0)
    preauth_mandatory = serializers.BooleanField(default=True)
    is_active = serializers.BooleanField(default=True)

    def validate_package_code(self, value: str) -> str:
        clean = value.strip().upper()
        if not clean:
            raise serializers.ValidationError("package_code must be non-blank.")
        return clean


class GovBeneficiarySerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    scheme_code = serializers.CharField(source="scheme_info.scheme_code", read_only=True)

    class Meta:
        model = GovBeneficiaryEnrollment
        fields = [
            "id",
            "beneficiary_record_number",
            "hospital",
            "patient",
            "patient_uhid",
            "scheme_info",
            "scheme_code",
            "rural_concession_tag",
            "beneficiary_scheme_id",
            "family_card_number",
            "household_head_name",
            "beneficiary_category",
            "valid_from",
            "valid_to",
            "annual_utilized_amount",
            "verification_status",
            "is_eligibility_verified",
            "external_reference",
            "remarks",
            "checked_at",
            "checked_by",
            "is_active",
            "version",
            "created_at",
        ]
        read_only_fields = fields


class GovBeneficiaryCreateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    scheme_info_id = serializers.UUIDField()
    rural_concession_tag_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    beneficiary_scheme_id = serializers.CharField(max_length=80)
    family_card_number = serializers.CharField(
        required=False, allow_blank=True, max_length=80, default=""
    )
    household_head_name = serializers.CharField(
        required=False, allow_blank=True, max_length=160, default=""
    )
    beneficiary_category = serializers.CharField(
        required=False, allow_blank=True, max_length=40, default=""
    )
    valid_from = serializers.DateField()
    valid_to = serializers.DateField()
    verification_status = serializers.ChoiceField(
        choices=GovBeneficiaryVerificationStatus.choices,
        default=GovBeneficiaryVerificationStatus.DOCUMENTED_UNVERIFIED,
    )
    external_reference = serializers.CharField(
        required=False, allow_blank=True, max_length=120, default=""
    )
    remarks = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if attrs["valid_to"] < attrs["valid_from"]:
            raise serializers.ValidationError({"valid_to": "valid_to must be on or after valid_from."})
        if attrs["verification_status"] != GovBeneficiaryVerificationStatus.DOCUMENTED_UNVERIFIED:
            raise serializers.ValidationError(
                {"verification_status": "Create the beneficiary as unverified; use the reviewer action to record a local review."}
            )
        if not attrs["beneficiary_scheme_id"].strip():
            raise serializers.ValidationError(
                {"beneficiary_scheme_id": "beneficiary_scheme_id must be non-blank."}
            )
        return attrs


class GovSchemeAuthSerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    scheme_code = serializers.CharField(source="scheme_info.scheme_code", read_only=True)
    decision_origin = serializers.SerializerMethodField()

    class Meta:
        model = GovSchemeAuthorization
        fields = [
            "id",
            "authorization_number",
            "hospital",
            "patient",
            "patient_uhid",
            "scheme_info",
            "scheme_code",
            "beneficiary",
            "package",
            "admission",
            "encounter",
            "is_cashless_requested",
            "requested_amount",
            "approved_amount",
            "govt_auth_reference",
            "clinical_justification",
            "status",
            "submitted_at",
            "decided_at",
            "decided_by",
            "decision_notes",
            "decision_origin",
            "version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_decision_origin(self, obj: GovSchemeAuthorization) -> str:
        return "local_hospital_review_only"


class GovSchemeAuthCreateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    beneficiary_id = serializers.UUIDField()
    package_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    admission_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    encounter_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    is_cashless_requested = serializers.BooleanField(default=True)
    requested_amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.01")
    )
    clinical_justification = serializers.CharField(min_length=3)


class GovSchemeAuthDecideSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=(
            ("query_raised", "Query Raised"),
            ("approved", "Approved"),
            ("partially_approved", "Partially Approved"),
            ("rejected", "Rejected"),
            ("cancelled", "Cancelled"),
        )
    )
    approved_amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        default=Decimal("0.00"),
    )
    govt_auth_reference = serializers.CharField(
        required=False, allow_blank=True, max_length=120, default=""
    )
    decision_notes = serializers.CharField(required=False, allow_blank=True, default="")


class GovClaimDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = GovClaimDocument
        fields = [
            "id",
            "document_number",
            "claim",
            "patient",
            "document_category",
            "title",
            "file_name",
            "mime_type",
            "emr_clinical_note_id",
            "mrd_record_index_id",
            "external_document_file_id",
            "uploaded_by",
            "created_at",
        ]
        read_only_fields = fields


class GovClaimDocumentCreateSerializer(serializers.Serializer):
    document_category = serializers.ChoiceField(choices=GovClaimDocumentCategory.choices)
    title = serializers.CharField(max_length=180, min_length=2)
    file_name = serializers.CharField(required=False, allow_blank=True, max_length=200, default="")
    mime_type = serializers.CharField(required=False, allow_blank=True, max_length=80, default="")
    emr_clinical_note_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    mrd_record_index_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    external_document_file_id = serializers.UUIDField(
        required=False, allow_null=True, default=None
    )


class GovClaimStatusEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = GovClaimStatusEvent
        fields = [
            "id",
            "from_status",
            "to_status",
            "event_type",
            "actor",
            "notes",
            "snapshot_json",
            "occurred_at",
        ]
        read_only_fields = fields


class GovSchemeSettlementSerializer(serializers.ModelSerializer):
    settlement_origin = serializers.SerializerMethodField()

    class Meta:
        model = GovSchemeSettlement
        fields = [
            "id",
            "settlement_number",
            "claim",
            "invoice",
            "scheme_info",
            "approved_amount_snapshot",
            "settled_amount",
            "tds_or_deduction_amount",
            "disallowed_amount",
            "patient_contribution_amount",
            "treasury_payment_reference",
            "settlement_date",
            "finance_posting_status",
            "settlement_origin",
            "outbox_event_id",
            "notes",
            "created_at",
        ]
        read_only_fields = fields

    def get_settlement_origin(self, obj: GovSchemeSettlement) -> str:
        return "recorded_settlement_advice_only"


class GovPatientContributionTraceSerializer(serializers.ModelSerializer):
    payment_number = serializers.CharField(source="payment.payment_number", read_only=True)
    receipt_number = serializers.CharField(source="payment.receipt_number", read_only=True)

    class Meta:
        model = GovPatientContributionTrace
        fields = [
            "id",
            "payment",
            "payment_number",
            "receipt_number",
            "amount",
            "created_at",
        ]
        read_only_fields = fields


class GovSchemeClaimSerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    invoice_number = serializers.CharField(source="invoice.invoice_number", read_only=True)
    scheme_code = serializers.CharField(source="scheme_info.scheme_code", read_only=True)
    documents = GovClaimDocumentSerializer(many=True, read_only=True)
    history_events = GovClaimStatusEventSerializer(many=True, read_only=True)
    contribution_traces = GovPatientContributionTraceSerializer(many=True, read_only=True)
    settlement = serializers.SerializerMethodField()
    submission_origin = serializers.SerializerMethodField()
    review_origin = serializers.SerializerMethodField()

    class Meta:
        model = GovSchemeClaim
        fields = [
            "id",
            "claim_number",
            "hospital",
            "patient",
            "patient_uhid",
            "scheme_info",
            "scheme_code",
            "beneficiary",
            "package",
            "admission",
            "encounter",
            "invoice",
            "invoice_number",
            "authorization",
            "claimed_amount",
            "approved_amount",
            "patient_contribution_amount",
            "contribution_collected_amount",
            "disallowed_amount",
            "settled_amount",
            "receivable_amount",
            "status",
            "resubmission_count",
            "portal_claim_reference",
            "rejection_reason",
            "submitted_at",
            "settled_at",
            "version",
            "documents",
            "history_events",
            "contribution_traces",
            "settlement",
            "submission_origin",
            "review_origin",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    @extend_schema_field(GovSchemeSettlementSerializer(allow_null=True))
    def get_settlement(self, obj: GovSchemeClaim):
        try:
            settlement = obj.settlement
        except GovSchemeSettlement.DoesNotExist:
            return None
        return GovSchemeSettlementSerializer(settlement).data if settlement else None

    def get_submission_origin(self, obj: GovSchemeClaim) -> str:
        return "local_hospital_record_only"

    def get_review_origin(self, obj: GovSchemeClaim) -> str:
        return "local_hospital_review_only"


class GovSchemeClaimCreateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    beneficiary_id = serializers.UUIDField()
    invoice_id = serializers.UUIDField()
    package_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    admission_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    encounter_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    authorization_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    claimed_amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.01")
    )


class GovSchemeClaimSubmitSerializer(serializers.Serializer):
    portal_claim_reference = serializers.CharField(
        required=False, allow_blank=True, max_length=120, default=""
    )
    submit_to_external_portal = serializers.BooleanField(default=False)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class GovSchemeClaimReviewSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=(
            ("under_review", "Under Review"),
            ("query_raised", "Query Raised"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
        )
    )
    approved_amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        default=Decimal("0.00"),
    )
    patient_contribution_amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        default=Decimal("0.00"),
    )
    disallowed_amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        default=Decimal("0.00"),
    )
    portal_claim_reference = serializers.CharField(
        required=False, allow_blank=True, max_length=120, default=""
    )
    reason_or_notes = serializers.CharField(required=False, allow_blank=True, default="")


class GovSchemeClaimResubmitSerializer(serializers.Serializer):
    claimed_amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.01"), required=False
    )
    portal_claim_reference = serializers.CharField(
        required=False, allow_blank=True, max_length=120, default=""
    )
    notes = serializers.CharField(min_length=3)


class GovContributionCollectSerializer(serializers.Serializer):
    amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.01")
    )
    payment_method = serializers.ChoiceField(choices=PaymentMethod.choices)
    transaction_reference = serializers.CharField(
        required=False, allow_blank=True, max_length=120, default=""
    )
    notes = serializers.CharField(required=False, allow_blank=True, max_length=250, default="")


class GovSchemeClaimSettleSerializer(serializers.Serializer):
    settled_amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.01")
    )
    tds_or_deduction_amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        default=Decimal("0.00"),
    )
    disallowed_amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        default=Decimal("0.00"),
    )
    treasury_payment_reference = serializers.CharField(max_length=120, min_length=2)
    settlement_date = serializers.DateField()
    post_to_finance = serializers.BooleanField(default=False)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class GovEnumSchemaCoverageSerializer(serializers.Serializer):
    """Explicit OpenAPI enum coverage anchor for FR-GOV model choices."""

    scheme_category = serializers.ChoiceField(choices=GovSchemeCategory.choices)
    beneficiary_verification_status = serializers.ChoiceField(
        choices=GovBeneficiaryVerificationStatus.choices
    )
    auth_status = serializers.ChoiceField(choices=GovAuthStatus.choices)
    claim_status = serializers.ChoiceField(choices=GovClaimStatus.choices)
    document_category = serializers.ChoiceField(choices=GovClaimDocumentCategory.choices)
    finance_posting_status = serializers.ChoiceField(
        choices=GovSettlementFinancePostingStatus.choices
    )



class GovSchemeLifecycleActionSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")


class GovTreatmentPackagePatchSerializer(serializers.Serializer):
    package_name_en = serializers.CharField(required=False, max_length=200)
    package_name_te = serializers.CharField(required=False, allow_blank=True, max_length=200)
    procedure_category = serializers.CharField(required=False, allow_blank=True, max_length=80)
    approved_package_rate = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.01"), required=False
    )
    default_copay_amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00"), required=False
    )
    expected_los_days = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    preauth_mandatory = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)


class GovBeneficiaryPatchSerializer(serializers.Serializer):
    family_card_number = serializers.CharField(required=False, allow_blank=True, max_length=80)
    household_head_name = serializers.CharField(required=False, allow_blank=True, max_length=160)
    beneficiary_category = serializers.CharField(required=False, allow_blank=True, max_length=60)
    valid_from = serializers.DateField(required=False)
    valid_to = serializers.DateField(required=False)
    external_reference = serializers.CharField(required=False, allow_blank=True, max_length=120)
    remarks = serializers.CharField(required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)


class GovSchemeAuthResubmitSerializer(serializers.Serializer):
    requested_amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.01"), required=False
    )
    clinical_justification = serializers.CharField(min_length=3)
    package_id = serializers.UUIDField(required=False, allow_null=True)



class GovExternalRequestLogSerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)

    class Meta:
        from .models import GovExternalRequestLog

        model = GovExternalRequestLog
        fields = [
            "id",
            "hospital",
            "patient",
            "patient_uhid",
            "beneficiary",
            "authorization",
            "request_type",
            "external_reference_id",
            "status",
            "attempt_count",
            "last_error_code",
            "last_error_message",
            "requested_by",
            "requested_at",
            "last_attempted_at",
            "reconciled_at",
            "reconciliation_notes",
        ]
        read_only_fields = fields


class GovExternalRequestReconcileSerializer(serializers.Serializer):
    external_reference_id = serializers.CharField(required=False, allow_blank=True, max_length=120, default="")
    reconciliation_notes = serializers.CharField(min_length=3, max_length=1000)



class GovTreatmentPackageVersionSerializer(serializers.ModelSerializer):
    changed_by_username = serializers.CharField(source="changed_by.username", read_only=True)

    class Meta:
        from .models import GovTreatmentPackageVersion

        model = GovTreatmentPackageVersion
        fields = [
            "id",
            "package",
            "version_number",
            "approved_package_rate",
            "default_copay_amount",
            "effective_from",
            "effective_to",
            "is_active",
            "change_reason",
            "snapshot_json",
            "changed_by",
            "changed_by_username",
            "created_at",
        ]
        read_only_fields = fields


class GovClaimDocumentVerifySerializer(serializers.Serializer):
    verification_status = serializers.ChoiceField(choices=["verified", "rejected"])
    verification_notes = serializers.CharField(required=False, allow_blank=True, max_length=1000, default="")


class GovSettlementReverseSerializer(serializers.Serializer):
    reversal_reason = serializers.CharField(min_length=3, max_length=1000)
