from decimal import ROUND_HALF_UP, Decimal

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.payroll.models import PayrollPaymentMode
from apps.procurement.models import Supplier

from .models import (
    FinancePettyCashMovementType,
    FinanceAccount,
    FinanceBankAccount,
    FinanceBankStatementLine,
    FinanceContraVoucher,
    FinanceCostCentre,
    FinanceExpenseApprovalAttempt,
    FinanceExpenseApprovalAuthority,
    FinanceExpenseApprovalDecision,
    FinanceExpenseApprovalStage,
    FinanceExpenseAuthorityRequest,
    FinanceExpenseCategory,
    FinanceExpenseDraft,
    FinanceExpenseEvidence,
    FinanceExpenseEvidencePolicy,
    FinanceExpenseEvidenceType,
    FinanceExpensePayout,
    FinanceExpensePayoutStatus,
    FinanceExpenseType,
    FinanceFinancialAdjustment,
    FinanceJournalAttachment,
    FinancePaymentVoucher,
    FinancePettyCashCustodianAssignment,
    FinancePettyCashFund,
    FinancePettyCashMovement,
    FinancePettyCashMovementStatus,
    FinancePettyCashMovementType,
    FinancePettyCashReconciliation,
    FinancePettyCashTransaction,
    FinancePettyCashTransactionType,
    FinancePostingMapping,
    FinanceReceiptVoucher,
    FinanceVoucher,
    FinancialPeriod,
    FiscalYear,
    JournalEntry,
    JournalLine,
)


class FinanceJournalAttachmentUploadSerializer(serializers.Serializer):
    file = serializers.FileField()


class FinanceExpenseEvidenceUploadSerializer(serializers.Serializer):
    file = serializers.FileField()
    document_reference = serializers.CharField(max_length=120, trim_whitespace=True)
    evidence_type = serializers.ChoiceField(choices=FinanceExpenseEvidenceType.choices)

    def validate_document_reference(self, value):
        if not value:
            raise serializers.ValidationError("Document reference is required.")
        return value


class FinanceExpenseEvidenceSerializer(serializers.ModelSerializer):
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = FinanceExpenseEvidence
        fields = [
            "id",
            "expense_id",
            "original_filename",
            "document_reference",
            "evidence_type",
            "mime_type",
            "file_size_bytes",
            "sha256_checksum",
            "status",
            "uploaded_by_id",
            "created_at",
            "scanned_at",
            "download_url",
        ]
        read_only_fields = fields


    @extend_schema_field(OpenApiTypes.URI)
    def get_download_url(self, obj):
        return f"/api/v1/finance/expense-evidence/{obj.id}/download/"


class FinanceJournalAttachmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinanceJournalAttachment
        fields = [
            "id",
            "entry",
            "original_filename",
            "mime_type",
            "file_size_bytes",
            "sha256_checksum",
            "status",
            "uploaded_by_id",
            "scanned_at",
            "created_at",
        ]
        read_only_fields = fields



class FinanceReceiptVoucherSerializer(serializers.ModelSerializer):
    workflow_status = serializers.SerializerMethodField()
    workflow_journal_id = serializers.SerializerMethodField()

    class Meta:
        model = FinanceReceiptVoucher
        fields = [
            "id",
            "received_from",
            "received_on",
            "amount",
            "payment_mode",
            "reference_number",
            "narration",
            "status",
            "journal_entry",
            "workflow_voucher_id",
            "workflow_status",
            "created_by_id",
            "created_at",
            "updated_at",
            "workflow_status",
            "workflow_journal_id",
        ]
        read_only_fields = ["id", "status", "journal_entry", "created_by_id", "created_at", "updated_at"]

    def _workflow(self, obj):
        if obj.workflow_voucher_id:
            linked = FinanceVoucher.objects.get(pk=obj.workflow_voucher_id, hospital_id=obj.hospital_id)
            return {"id": linked.journal_entry_id, "status": linked.status}
        return JournalEntry.objects.filter(
            hospital_id=obj.hospital_id,
            source_system="FR-FIN-VOUCHER",
            source_reference=f"receipt:{obj.id}",
        ).values("id", "status").first()

    def get_workflow_status(self, obj) -> str:
        workflow = self._workflow(obj)
        return workflow["status"] if workflow else "draft"

    def get_workflow_journal_id(self, obj) -> str | None:
        workflow = self._workflow(obj)
        return str(workflow["id"]) if workflow and workflow["id"] else None

    def validate_received_from(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Payer or source is required.")
        return value

    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError("Amount must be greater than zero.")
        return value

    def validate_payment_mode(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Payment mode is required.")
        return value

    def validate(self, attrs):
        blocked_fields = {
            "hospital",
            "hospital_id",
            "status",
            "journal_entry",
            "account",
            "account_id",
            "period",
            "period_id",
        }
        supplied = blocked_fields.intersection(self.initial_data)
        if supplied:
            raise serializers.ValidationError(
                {
                    field: "This field is unavailable for an unposted receipt draft."
                    for field in sorted(supplied)
                }
            )
        return attrs


class FinancePaymentVoucherSerializer(serializers.ModelSerializer):
    supplier_id = serializers.UUIDField(required=False, allow_null=True)
    cost_centre_id = serializers.UUIDField(required=False, allow_null=True)
    payment_mode = serializers.ChoiceField(
        choices=PayrollPaymentMode.choices, required=False, allow_blank=True
    )
    currency_code = serializers.CharField(read_only=True)
    workflow_status = serializers.SerializerMethodField()
    workflow_journal_id = serializers.SerializerMethodField()

    class Meta:
        model = FinancePaymentVoucher
        fields = [
            "id",
            "payee_name",
            "payee_type",
            "supplier_id",
            "payment_date",
            "amount",
            "currency_code",
            "payment_mode",
            "reference_number",
            "narration",
            "cost_centre_id",
            "status",
            "workflow_voucher_id",
            "workflow_status",
            "created_by_id",
            "created_at",
            "updated_by_id",
            "updated_at",
            "workflow_status",
            "workflow_journal_id",
        ]
        read_only_fields = ["id", "currency_code", "status", "created_by_id", "created_at", "updated_by_id", "updated_at"]

    def _workflow(self, obj):
        if obj.workflow_voucher_id:
            linked = FinanceVoucher.objects.get(pk=obj.workflow_voucher_id, hospital_id=obj.hospital_id)
            return {"id": linked.journal_entry_id, "status": linked.status}
        return JournalEntry.objects.filter(
            hospital_id=obj.hospital_id,
            source_system="FR-FIN-VOUCHER",
            source_reference=f"payment:{obj.id}",
        ).values("id", "status").first()

    def get_workflow_status(self, obj) -> str:
        workflow = self._workflow(obj)
        return workflow["status"] if workflow else "draft"

    def get_workflow_journal_id(self, obj) -> str | None:
        workflow = self._workflow(obj)
        return str(workflow["id"]) if workflow and workflow["id"] else None

    def validate_payee_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Payee name is required.")
        return value

    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError("Amount must be greater than zero.")
        return value

    def validate(self, attrs):
        blocked_fields = {
            "hospital",
            "hospital_id",
            "status",
            "is_active",
            "currency",
            "currency_code",
            "journal",
            "journal_entry",
            "journal_entry_id",
            "period",
            "period_id",
            "account",
            "account_id",
            "paid_at",
            "executed_at",
            "payment_id",
        }
        supplied = blocked_fields.intersection(self.initial_data)
        if supplied:
            raise serializers.ValidationError(
                {
                    field: "This field is server-controlled or unsupported for draft capture."
                    for field in sorted(supplied)
                }
            )
        hospital_id = self.context["hospital_id"]
        supplier_id = attrs.get(
            "supplier_id", getattr(self.instance, "supplier_id", None)
        )
        if (
            supplier_id
            and not Supplier.objects.filter(
                id=supplier_id, hospital_id=hospital_id, is_active=True
            ).exists()
        ):
            raise serializers.ValidationError(
                {"supplier_id": "Supplier must be active and belong to this hospital."}
            )
        cost_centre_id = attrs.get(
            "cost_centre_id", getattr(self.instance, "cost_centre_id", None)
        )
        if (
            cost_centre_id
            and not FinanceCostCentre.objects.filter(
                id=cost_centre_id, hospital_id=hospital_id, is_active=True
            ).exists()
        ):
            raise serializers.ValidationError(
                {
                    "cost_centre_id": "Cost centre must be active and belong to this hospital."
                }
            )
        return attrs


class FinanceContraVoucherSerializer(serializers.ModelSerializer):
    source_bank_account_id = serializers.UUIDField(required=False, allow_null=True)
    destination_bank_account_id = serializers.UUIDField(required=False, allow_null=True)
    currency_code = serializers.CharField(read_only=True)
    source_bank_account_code = serializers.CharField(
        source="source_bank_account.code", read_only=True, allow_null=True
    )
    destination_bank_account_code = serializers.CharField(
        source="destination_bank_account.code", read_only=True, allow_null=True
    )
    workflow_status = serializers.SerializerMethodField()
    workflow_journal_id = serializers.SerializerMethodField()

    class Meta:
        model = FinanceContraVoucher
        fields = [
            "id",
            "transfer_date",
            "source_bank_account_id",
            "source_bank_account_code",
            "destination_bank_account_id",
            "destination_bank_account_code",
            "amount",
            "currency_code",
            "reference_number",
            "narration",
            "status",
            "workflow_voucher_id",
            "workflow_status",
            "created_by_id",
            "created_at",
            "updated_by_id",
            "updated_at",
            "workflow_status",
            "workflow_journal_id",
        ]
        read_only_fields = ["id", "source_bank_account_code", "destination_bank_account_code", "currency_code", "status", "created_by_id", "created_at", "updated_by_id", "updated_at"]

    def _workflow(self, obj):
        if obj.workflow_voucher_id:
            linked = FinanceVoucher.objects.get(pk=obj.workflow_voucher_id, hospital_id=obj.hospital_id)
            return {"id": linked.journal_entry_id, "status": linked.status}
        return JournalEntry.objects.filter(
            hospital_id=obj.hospital_id,
            source_system="FR-FIN-VOUCHER",
            source_reference=f"contra:{obj.id}",
        ).values("id", "status").first()

    def get_workflow_status(self, obj) -> str:
        workflow = self._workflow(obj)
        return workflow["status"] if workflow else "draft"

    def get_workflow_journal_id(self, obj) -> str | None:
        workflow = self._workflow(obj)
        return str(workflow["id"]) if workflow and workflow["id"] else None

    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError("Amount must be greater than zero.")
        return value

    def validate(self, attrs):
        blocked_fields = {
            "hospital",
            "hospital_id",
            "status",
            "is_active",
            "currency",
            "currency_code",
            "journal",
            "journal_entry",
            "journal_entry_id",
            "period",
            "period_id",
            "account",
            "account_id",
            "transfer_id",
            "transferred_at",
            "executed_at",
        }
        supplied = blocked_fields.intersection(self.initial_data)
        if supplied:
            raise serializers.ValidationError(
                {
                    field: "This field is server-controlled or unsupported for draft capture."
                    for field in sorted(supplied)
                }
            )
        hospital_id = self.context["hospital_id"]
        source_id = attrs.get(
            "source_bank_account_id",
            getattr(self.instance, "source_bank_account_id", None),
        )
        destination_id = attrs.get(
            "destination_bank_account_id",
            getattr(self.instance, "destination_bank_account_id", None),
        )
        if bool(source_id) != bool(destination_id):
            raise serializers.ValidationError(
                "Assign both bank accounts together, or leave both unassigned."
            )
        if source_id and source_id == destination_id:
            raise serializers.ValidationError(
                {"destination_bank_account_id": "Source and destination must differ."}
            )
        if source_id:
            accounts = FinanceBankAccount.objects.filter(
                id__in={source_id, destination_id},
                hospital_id=hospital_id,
                is_active=True,
                finance_account__hospital_id=hospital_id,
                finance_account__is_active=True,
            )
            if accounts.count() != 2:
                raise serializers.ValidationError(
                    {
                        "source_bank_account_id": "Both bank accounts must be active and belong to this hospital."
                    }
                )
        return attrs


class FinancialPeriodReopenSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=1000, allow_blank=False)


class FinanceExpenseDraftSerializer(serializers.ModelSerializer):
    expense_type = serializers.ChoiceField(
        choices=FinanceExpenseType.choices, required=False, allow_null=True
    )
    cost_centre_id = serializers.UUIDField(required=False, allow_null=True)
    category_id = serializers.UUIDField(required=False)
    subcategory_id = serializers.UUIDField(required=False)
    currency_code = serializers.CharField(read_only=True)
    accounting_journal_id = serializers.SerializerMethodField()
    payment_status = serializers.SerializerMethodField()

    class Meta:
        model = FinanceExpenseDraft
        fields = [
            "id",
            "expense_date",
            "payee_name",
            "description",
            "expense_type",
            "employee_claim_details",
            "emergency_justification",
            "amount",
            "currency_code",
            "settlement_method",
            "reference_number",
            "cost_centre_id",
            "category_id",
            "subcategory_id",
            "status",
            "created_by_id",
            "created_at",
            "updated_by_id",
            "updated_at",
            "accounting_journal_id",
            "payment_status",
        ]
        read_only_fields = [
            "id", "currency_code", "status", "created_by_id", "created_at",
            "updated_by_id", "updated_at", "accounting_journal_id", "payment_status",
        ]

    def get_accounting_journal_id(self, obj) -> str | None:
        return JournalEntry.objects.filter(
            hospital_id=obj.hospital_id, source_system="FR-FIN-EXPENSE",
            source_reference=f"expense:{obj.id}",
        ).values_list("id", flat=True).first()

    def get_payment_status(self, obj) -> str:
        payment = JournalEntry.objects.filter(
            hospital_id=obj.hospital_id, source_system="FR-FIN-EXPENSE",
            source_reference=f"expense:{obj.id}",
        ).values("status", "reversal_entry__status", "reversal_entry__hospital_id").first()
        if not payment:
            return "not_submitted"
        if payment["reversal_entry__hospital_id"] == obj.hospital_id and payment["reversal_entry__status"] == "posted":
            return "reversed"
        status = payment["status"]
        return {"posted": "paid", "rejected": "rejected", "submitted": "approval_pending", "approved": "posting_pending", "draft": "draft"}.get(status, "not_submitted")

    def validate_payee_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Payee name is required.")
        return value

    def validate_description(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Expense description is required.")
        return value

    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError("Amount must be greater than zero.")
        return value

    def validate_reference_number(self, value):
        return value.strip()

    def validate(self, attrs):
        writable_fields = {
            "expense_date",
            "payee_name",
            "description",
            "expense_type",
            "employee_claim_details",
            "emergency_justification",
            "amount",
            "settlement_method",
            "reference_number",
            "cost_centre_id",
            "category_id",
            "subcategory_id",
        }
        supplied = set(self.initial_data) - writable_fields
        if supplied:
            raise serializers.ValidationError(
                {
                    field: "This field is unsupported for expense draft capture."
                    for field in sorted(supplied)
                }
            )

        expense_type = attrs.get("expense_type", getattr(self.instance, "expense_type", None))
        if self.instance is None and not expense_type:
            raise serializers.ValidationError({"expense_type": "Select an expense type."})
        claim_details = attrs.get("employee_claim_details", getattr(self.instance, "employee_claim_details", ""))
        emergency_justification = attrs.get("emergency_justification", getattr(self.instance, "emergency_justification", ""))
        if expense_type == FinanceExpenseType.EMPLOYEE_REIMBURSEMENT and not str(claim_details).strip():
            raise serializers.ValidationError({"employee_claim_details": "Claim details are required for employee reimbursements."})
        if expense_type == FinanceExpenseType.EMERGENCY and not str(emergency_justification).strip():
            raise serializers.ValidationError({"emergency_justification": "A justification is required for emergency expenses."})
        if "employee_claim_details" in attrs:
            attrs["employee_claim_details"] = str(attrs["employee_claim_details"]).strip()
        if "emergency_justification" in attrs:
            attrs["emergency_justification"] = str(attrs["emergency_justification"]).strip()

        hospital_id = self.context["hospital_id"]
        cost_centre_id = attrs.get(
            "cost_centre_id", getattr(self.instance, "cost_centre_id", None)
        )
        if (
            cost_centre_id
            and not FinanceCostCentre.objects.filter(
                id=cost_centre_id, hospital_id=hospital_id, is_active=True
            ).exists()
        ):
            raise serializers.ValidationError(
                {
                    "cost_centre_id": (
                        "Cost centre must be active and belong to this hospital."
                    )
                }
            )
        category_id = attrs.get(
            "category_id", getattr(self.instance, "category_id", None)
        )
        subcategory_id = attrs.get(
            "subcategory_id", getattr(self.instance, "subcategory_id", None)
        )
        category_changed = bool(
            {"category_id", "subcategory_id"} & set(self.initial_data)
        )
        if self.instance is None and (not category_id or not subcategory_id):
            raise serializers.ValidationError(
                {"category_id": "An active category and subcategory are required."}
            )
        if bool(category_id) != bool(subcategory_id):
            raise serializers.ValidationError(
                {
                    "subcategory_id": "Category and subcategory must be selected together."
                }
            )
        if (
            category_id
            and subcategory_id
            and (self.instance is None or category_changed)
        ):
            category = FinanceExpenseCategory.objects.filter(
                id=category_id,
                hospital_id=hospital_id,
                parent__isnull=True,
                is_active=True,
            ).first()
            subcategory = FinanceExpenseCategory.objects.filter(
                id=subcategory_id,
                hospital_id=hospital_id,
                parent_id=category_id,
                is_active=True,
            ).first()
            if category is None or subcategory is None:
                raise serializers.ValidationError(
                    {
                        "subcategory_id": "Select an active subcategory under an active category in this hospital."
                    }
                )
        return attrs


class FinanceExpenseEvidencePolicySerializer(serializers.ModelSerializer):
    category_id = serializers.UUIDField()

    class Meta:
        model = FinanceExpenseEvidencePolicy
        fields = ["id", "category_id", "evidence_type", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class FinanceExpenseApprovalAuthoritySerializer(serializers.ModelSerializer):
    approver_id = serializers.UUIDField()
    department_id = serializers.UUIDField(required=False, allow_null=True)

    class Meta:
        model = FinanceExpenseApprovalAuthority
        fields = [
            "id", "approver_id", "stage", "department_id", "maximum_amount",
            "is_active", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        stage = attrs.get("stage")
        department_id = attrs.get("department_id")
        if stage == "department" and department_id is None:
            raise serializers.ValidationError({"department_id": "Department-stage authority requires a department."})
        if stage == "finance" and department_id is not None:
            raise serializers.ValidationError({"department_id": "Finance-stage authority is hospital-wide and cannot be department scoped."})
        return attrs


class FinanceAuthorityRequestSerializer(serializers.ModelSerializer):
    applied = serializers.SerializerMethodField()

    def get_applied(self, obj) -> bool:
        return hasattr(obj, "financeauthorityapplication")

    class Meta:
        model = FinanceExpenseAuthorityRequest
        fields = ["id", "authority", "action", "stage", "department", "approver",
                  "maximum_amount", "requested_by_id", "created_at", "status",
                  "reviewed_by_id", "reviewed_at", "review_reason", "applied"]
        read_only_fields = fields


class FinanceAuthorityDecisionSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=1000, required=False, allow_blank=True)

    def validate(self, attrs):
        if set(self.initial_data) - {"reason"}:
            raise serializers.ValidationError("Only the review reason may be supplied.")
        return attrs


class FinanceExpenseDecisionRequestSerializer(serializers.Serializer):
    stage = serializers.ChoiceField(choices=FinanceExpenseApprovalStage.choices)
    reason = serializers.CharField(max_length=1000, trim_whitespace=True, required=False, allow_blank=True)

    def validate(self, attrs):
        if self.context.get("decision") == "rejected" and not attrs.get("reason", "").strip():
            raise serializers.ValidationError({"reason": "A rejection reason is required."})
        return attrs


class FinanceEvidenceExceptionRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=1000, trim_whitespace=True)

    def validate_reason(self, value):
        if not value:
            raise serializers.ValidationError("An evidence exception reason is required.")
        return value


class FinanceActiveStateSerializer(serializers.Serializer):
    is_active = serializers.BooleanField()


class FinanceExpenseApprovalAuthorityPatchSerializer(serializers.Serializer):
    maximum_amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0.01"), required=False)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide a new maximum amount or activation state.")
        return attrs


class FinanceExpenseApprovalDecisionSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinanceExpenseApprovalDecision
        fields = ["id", "attempt_id", "stage", "decision", "decided_by_id", "decided_at", "reason"]
        read_only_fields = fields



class FinanceExpenseApprovalAttemptSerializer(serializers.ModelSerializer):
    decisions = FinanceExpenseApprovalDecisionSerializer(many=True, read_only=True)

    class Meta:
        model = FinanceExpenseApprovalAttempt
        fields = [
            "id", "attempt_number", "submitted_by_id", "submitted_at",
            "evidence_exception_reason", "decisions",
        ]
        read_only_fields = fields



class FinanceExpenseCategorySerializer(serializers.ModelSerializer):
    parent_id = serializers.UUIDField(required=False, allow_null=True)

    class Meta:
        model = FinanceExpenseCategory
        fields = ["id", "parent_id", "name", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Category name is required.")
        return value

    def validate(self, attrs):
        if set(self.initial_data) - {"parent_id", "name", "is_active"}:
            raise serializers.ValidationError("Unsupported expense category field.")
        parent_id = attrs.get("parent_id", getattr(self.instance, "parent_id", None))
        if parent_id:
            parent = FinanceExpenseCategory.objects.filter(
                id=parent_id, hospital_id=self.context["hospital_id"]
            ).first()
            if parent is None:
                raise serializers.ValidationError(
                    {"parent_id": "Parent must belong to this hospital."}
                )
            if parent.parent_id:
                raise serializers.ValidationError(
                    {"parent_id": "Expense categories support two levels only."}
                )
            if not parent.is_active and attrs.get(
                "is_active", getattr(self.instance, "is_active", True)
            ):
                raise serializers.ValidationError(
                    {"parent_id": "An active subcategory requires an active parent."}
                )
        if (
            self.instance
            and self.instance.parent_id
            and attrs.get("parent_id", self.instance.parent_id)
            != self.instance.parent_id
        ):
            raise serializers.ValidationError(
                {"parent_id": "Subcategory parent cannot be changed after creation."}
            )
        if (
            self.instance
            and self.instance.parent_id is None
            and attrs.get("is_active") is False
        ) and self.instance.subcategories.filter(is_active=True).exists():
            raise serializers.ValidationError(
                {"is_active": "Deactivate active subcategories first."}
            )
        return attrs


class FinancePettyCashFundSerializer(serializers.ModelSerializer):
    cash_account_code = serializers.CharField(source="ledger_account.code", read_only=True, allow_null=True)
    cost_centre_code = serializers.CharField(source="cost_centre.code", read_only=True, allow_null=True)

    class Meta:
        model = FinancePettyCashFund
        fields = [
            "id", "code", "name", "cash_account", "cash_account_code",
            "cost_centre", "cost_centre_code", "is_active", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        validators = []

    cash_account = serializers.PrimaryKeyRelatedField(
        source="ledger_account",
        queryset=FinanceAccount.objects.none(), required=False, allow_null=True
    )
    cost_centre = serializers.PrimaryKeyRelatedField(
        queryset=FinanceCostCentre.objects.none(), required=False, allow_null=True
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        hospital_id = self.context.get("hospital_id")
        if hospital_id:
            self.fields["cash_account"].queryset = FinanceAccount.objects.filter(
                hospital_id=hospital_id, is_active=True, is_postable=True,
                account_type="asset",
            )
            self.fields["cost_centre"].queryset = FinanceCostCentre.objects.filter(
                hospital_id=hospital_id, is_active=True
            )

    def validate_code(self, value):
        value = value.strip().upper()
        if not value:
            raise serializers.ValidationError("Fund code is required.")
        qs = FinancePettyCashFund.objects.filter(
            hospital_id=self.context["hospital_id"], code=value
        )
        if self.instance:
            qs = qs.exclude(id=self.instance.id)
        if qs.exists():
            raise serializers.ValidationError("Fund code already exists.")
        return value

    @extend_schema_field(OpenApiTypes.DECIMAL)
    def get_posted_cash_balance(self, obj):
        from django.db.models import Sum

        from .models import FinancePettyCashMovementStatus, FinancePettyCashMovementType

        rows = obj.movements.filter(status=FinancePettyCashMovementStatus.POSTED).exclude(
            journal_entry__reversal_entry__status="posted")
        plus = rows.filter(movement_type__in=[FinancePettyCashMovementType.OPENING, FinancePettyCashMovementType.RETURN, FinancePettyCashMovementType.REPLENISHMENT]).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        plus += rows.filter(movement_type=FinancePettyCashMovementType.COUNT, variance_is_excess=True).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        minus = rows.filter(advance__isnull=True, movement_type__in=[FinancePettyCashMovementType.ISSUE, FinancePettyCashMovementType.SETTLEMENT]).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        minus += rows.filter(movement_type=FinancePettyCashMovementType.COUNT, variance_is_excess=False).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        return str(plus - minus)

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Fund name is required.")
        return value

    def validate_cash_account(self, value):
        if value is not None and (
            not value.is_active
            or not value.is_postable
            or value.account_type != "asset"
        ):
            raise serializers.ValidationError(
                "Petty cash must link to an active, postable asset account."
            )
        return value

    def validate_cost_centre(self, value):
        if value is not None and not value.is_active:
            raise serializers.ValidationError(
                "Petty cash must link to an active cost centre."
            )
        return value

    def validate(self, attrs):
        if set(self.initial_data) - {"code", "name", "cash_account", "cost_centre", "is_active"}:
            raise serializers.ValidationError("Unsupported petty cash fund field.")
        account = attrs.get("ledger_account", getattr(self.instance, "ledger_account", None))
        centre = attrs.get("cost_centre", getattr(self.instance, "cost_centre", None))
        if account is not None and account.hospital_id != self.context["hospital_id"]:
            raise serializers.ValidationError({"cash_account": "Account must belong to this hospital."})
        if centre is not None and centre.hospital_id != self.context["hospital_id"]:
            raise serializers.ValidationError({"cost_centre": "Cost centre must belong to this hospital."})
        if (
            centre is not None
            and centre.department_id
            and centre.department.hospital_id != self.context["hospital_id"]
        ):
            raise serializers.ValidationError({"cost_centre": "Cost centre department is outside this hospital."})
        return attrs


class FinancePettyCashCustodianAssignmentSerializer(serializers.ModelSerializer):
    custodian_name = serializers.CharField(source="custodian.full_name", read_only=True)
    custodian_username = serializers.CharField(source="custodian.username", read_only=True)

    class Meta:
        model = FinancePettyCashCustodianAssignment
        fields = [
            "id", "fund", "custodian", "custodian_name", "custodian_username",
            "assigned_at", "assigned_by_id", "revoked_at", "revoked_by_id", "revoke_reason",
        ]
        read_only_fields = fields



class FinancePettyCashCustodianAssignRequestSerializer(serializers.Serializer):
    custodian_id = serializers.UUIDField()


class FinancePettyCashCustodianRevokeRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300, trim_whitespace=True)

    def validate_reason(self, value):
        if not value:
            raise serializers.ValidationError("A revocation reason is required.")
        return value


class FinancePettyCashTransactionSerializer(serializers.ModelSerializer):
    fund_id = serializers.UUIDField()
    debit_account_id = serializers.UUIDField()
    credit_account_id = serializers.UUIDField()
    journal_entry_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = FinancePettyCashTransaction
        fields = (
            "id", "fund_id", "transaction_number", "transaction_type",
            "transaction_date", "amount", "payee_or_source", "purpose",
            "reference_number", "debit_account_id", "credit_account_id",
            "status", "submitted_by_id", "submitted_at", "approved_by_id",
            "approved_at", "rejected_by_id", "rejected_at", "rejection_reason",
            "journal_entry_id", "posted_by_id", "posted_at", "created_at",
        )
        read_only_fields = (
            "id", "status", "submitted_by_id", "submitted_at", "approved_by_id",
            "approved_at", "rejected_by_id", "rejected_at", "rejection_reason",
            "journal_entry_id", "posted_by_id", "posted_at", "created_at",
        )

    def validate_transaction_number(self, value):
        value = value.strip()
        hospital_id = self.context["hospital_id"]
        duplicate = FinancePettyCashTransaction.objects.filter(
            hospital_id=hospital_id, transaction_number=value
        )
        if self.instance:
            duplicate = duplicate.exclude(id=self.instance.id)
        if not value or duplicate.exists():
            raise serializers.ValidationError("Transaction number must be non-empty and unique within this hospital.")
        return value

    def validate(self, attrs):
        hospital_id = self.context["hospital_id"]
        fund_id = attrs.get("fund_id", getattr(self.instance, "fund_id", None))
        fund = FinancePettyCashFund.objects.filter(
            id=fund_id, hospital_id=hospital_id, is_active=True
        ).first()
        if fund is None:
            raise serializers.ValidationError({"fund_id": "Choose an active fund in this hospital."})
        debit_id = attrs.get("debit_account_id", getattr(self.instance, "debit_account_id", None))
        credit_id = attrs.get("credit_account_id", getattr(self.instance, "credit_account_id", None))
        accounts = {
            str(account.id): account
            for account in FinanceAccount.objects.filter(
                id__in=[debit_id, credit_id], hospital_id=hospital_id,
                is_active=True, is_postable=True,
            )
        }
        debit = accounts.get(str(debit_id))
        credit = accounts.get(str(credit_id))
        if debit is None or credit is None or debit.id == credit.id:
            raise serializers.ValidationError({"accounts": "Choose two distinct active postable accounts in this hospital."})
        transaction_type = attrs.get("transaction_type", getattr(self.instance, "transaction_type", None))
        if fund.ledger_account_id is None:
            raise serializers.ValidationError({"fund_id": "Map the fund to an approved cash account before recording a movement."})
        cash_on_debit = transaction_type != FinancePettyCashTransactionType.EXPENSE
        if (debit.id == fund.ledger_account_id) != cash_on_debit or (credit.id == fund.ledger_account_id) == cash_on_debit:
            raise serializers.ValidationError({"accounts": "The fund cash account must be debited for cash received and credited for cash spent."})
        if transaction_type == FinancePettyCashTransactionType.EXPENSE and debit.account_type != "expense":
            raise serializers.ValidationError({"debit_account_id": "Petty cash expenses must debit an expense account."})
        if transaction_type in (FinancePettyCashTransactionType.FUNDING, FinancePettyCashTransactionType.REPLENISHMENT, FinancePettyCashTransactionType.RETURN) and credit.account_type != "asset":
            raise serializers.ValidationError({"credit_account_id": "Funding and returns must credit an asset account."})
        if self.instance and self.instance.status != "draft":
            raise serializers.ValidationError({"status": "Only draft petty-cash transactions can be edited."})
        return attrs


class FinancePettyCashReconciliationCreateSerializer(serializers.Serializer):
    fund_id = serializers.UUIDField()
    count_date = serializers.DateField()
    counted_amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=0)
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class FinancePettyCashReconciliationDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=("approve", "reject"))
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)

    def validate(self, attrs):
        if attrs["decision"] == "reject" and not attrs.get("reason", "").strip():
            raise serializers.ValidationError({"reason": "A rejection reason is required."})
        return attrs


class FinanceVoucherSubmitSerializer(serializers.Serializer):
    debit_account_id = serializers.UUIDField(required=False)
    credit_account_id = serializers.UUIDField(required=False)

    def validate(self, attrs):
        if attrs.get("debit_account_id") and attrs.get("debit_account_id") == attrs.get("credit_account_id"):
            raise serializers.ValidationError({"accounts": "Debit and credit accounts must be different."})
        return attrs


class FinancePettyCashReconciliationSerializer(serializers.ModelSerializer):
    fund_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = FinancePettyCashReconciliation
        fields = (
            "id", "fund_id", "count_date", "expected_amount", "counted_amount",
            "variance_amount", "notes", "status", "submitted_by_id",
            "submitted_at", "reviewed_by_id", "reviewed_at", "rejection_reason",
            "created_at",
        )
        read_only_fields = fields

class JournalLineInputSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    cost_centre_id = serializers.UUIDField(required=False, allow_null=True)
    description = serializers.CharField(required=False, allow_blank=True, max_length=300)
    debit = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, default=Decimal("0.00"), min_value=0
    )
    credit = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, default=Decimal("0.00"), min_value=0
    )


class FinancePettyCashMovementSerializer(serializers.ModelSerializer):
    advance_id = serializers.UUIDField(required=False, allow_null=True)
    posted_offset = serializers.UUIDField(read_only=True, allow_null=True)
    outstanding = serializers.SerializerMethodField()

    def get_outstanding(self, obj):
        if obj.movement_type == "issue" and obj.status == "posted" and not obj.posted_offset:
            return str(obj.outstanding_advance())
        return None

    fund_id = serializers.UUIDField()
    period_id = serializers.UUIDField()
    amount = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, default=Decimal("0.00"), min_value=0
    )
    counterpart_account_id = serializers.UUIDField(required=False, allow_null=True)
    custodian_assignment_id = serializers.UUIDField(required=False, allow_null=True)
    journal_entry_id = serializers.UUIDField(read_only=True, allow_null=True)
    created_by_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = FinancePettyCashMovement
        fields = [
            "id", "fund_id", "advance_id", "outstanding", "posted_offset", "movement_type", "transaction_date", "period_id",
            "amount", "physical_cash", "counterpart_account_id", "variance_is_excess",
            "custodian_assignment_id", "description", "source_reference", "status",
            "department_approved_by_id", "finance_approved_by_id", "rejection_reason",
            "journal_entry_id", "posted_by_id", "posted_at", "created_by_id", "created_at",
        ]
        read_only_fields = [
            "id", "status", "department_approved_by_id", "finance_approved_by_id",
            "rejection_reason", "journal_entry_id", "posted_by_id", "posted_at",
            "variance_is_excess", "created_by_id", "created_at",
        ]

    def validate(self, attrs):
        hospital_id = self.context["hospital_id"]
        fund = FinancePettyCashFund.objects.filter(
            id=attrs["fund_id"], hospital_id=hospital_id, is_active=True
        ).first()
        if fund is None:
            raise serializers.ValidationError({"fund_id": "Select an active fund in this hospital."})
        period = FinancialPeriod.objects.filter(
            id=attrs["period_id"], hospital_id=hospital_id, status="open"
        ).first()
        if period is None or not period.starts_on <= attrs["transaction_date"] <= period.ends_on:
            raise serializers.ValidationError({"period_id": "Select an open period containing the transaction date."})
        account_id = attrs.get("counterpart_account_id")
        if account_id and not FinanceAccount.objects.filter(
            id=account_id, hospital_id=hospital_id, is_active=True, is_postable=True
        ).exists():
            raise serializers.ValidationError({"counterpart_account_id": "Account must be active, postable, and in this hospital."})
        assignment_id = attrs.get("custodian_assignment_id")
        if assignment_id and not FinancePettyCashCustodianAssignment.objects.filter(
            id=assignment_id, fund_id=fund.id, hospital_id=hospital_id, is_active=True
        ).exists():
            raise serializers.ValidationError({"custodian_assignment_id": "Select an active custodian assignment for this fund."})
        kind = attrs["movement_type"]
        if kind in {
            FinancePettyCashMovementType.OPENING,
            FinancePettyCashMovementType.ISSUE,
            FinancePettyCashMovementType.SETTLEMENT,
            FinancePettyCashMovementType.RETURN,
            FinancePettyCashMovementType.REPLENISHMENT,
            FinancePettyCashMovementType.VARIANCE,
        } and not account_id:
            raise serializers.ValidationError({"counterpart_account_id": "An explicit counterpart account is required for ledger-affecting movements."})
        if kind == FinancePettyCashMovementType.COUNT and attrs.get("physical_cash") is None:
            raise serializers.ValidationError({"physical_cash": "Enter the physical cash count."})
        if kind != FinancePettyCashMovementType.COUNT and attrs.get("amount", Decimal("0")) <= 0:
            raise serializers.ValidationError({"amount": "Movement amount must be positive."})
        return attrs


class FinancePettyCashDecisionSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class FinanceFinancialAdjustmentInputSerializer(serializers.Serializer):
    original_journal_id = serializers.UUIDField()
    entry_number = serializers.CharField(max_length=80)
    period_id = serializers.UUIDField()
    entry_date = serializers.DateField()
    reason = serializers.CharField(max_length=500, trim_whitespace=True)
    lines = JournalLineInputSerializer(many=True, min_length=2)

    def validate(self, attrs):
        if not attrs["reason"]:
            raise serializers.ValidationError({"reason": "A correction reason is required."})
        debit = sum((line.get("debit", Decimal("0.00")) for line in attrs["lines"]), Decimal("0.00"))
        credit = sum((line.get("credit", Decimal("0.00")) for line in attrs["lines"]), Decimal("0.00"))
        if debit <= 0 or debit != credit:
            raise serializers.ValidationError({"lines": "Adjustment lines must have equal positive debit and credit totals."})
        return attrs


class FinanceFinancialAdjustmentSerializer(serializers.ModelSerializer):
    adjustment_status = serializers.CharField(source="adjustment_journal.status", read_only=True)
    original_journal_id = serializers.UUIDField(source="original_journal.id", read_only=True)
    adjustment_journal_id = serializers.UUIDField(source="adjustment_journal.id", read_only=True)
    created_by_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = FinanceFinancialAdjustment
        fields = [
            "id", "original_journal", "adjustment_journal", "original_journal_id",
            "adjustment_journal_id", "adjustment_status", "reason", "posted_by_id",
            "posted_at", "created_by_id", "created_at",
        ]
        read_only_fields = fields

class FinanceAccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinanceAccount
        fields = [
            "id",
            "code",
            "name",
            "account_type",
            "classification",
            "description",
            "normal_balance",
            "parent",
            "is_postable",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        validators = []

    def validate_code(self, value):
        hospital_id = self.context.get("hospital_id")
        if (
            hospital_id
            and FinanceAccount.objects.filter(
                hospital_id=hospital_id, code=value
            ).exists()
        ):
            raise serializers.ValidationError(
                "An account with this code already exists in this hospital."
            )
        return value

    def validate(self, attrs):
        parent = attrs.get("parent")
        hospital_id = self.context.get("hospital_id")
        if parent is None:
            return attrs
        if hospital_id and parent.hospital_id != hospital_id:
            raise serializers.ValidationError(
                {"parent": "Parent account must belong to this hospital."}
            )
        if self.instance and parent.pk == self.instance.pk:
            raise serializers.ValidationError(
                {"parent": "An account cannot be its own parent."}
            )
        seen = set()
        ancestor = parent
        while ancestor is not None:
            if ancestor.pk in seen or (
                self.instance and ancestor.pk == self.instance.pk
            ):
                raise serializers.ValidationError(
                    {"parent": "Circular account hierarchies are not permitted."}
                )
            seen.add(ancestor.pk)
            ancestor = ancestor.parent
        return attrs


class FinanceAccountPatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinanceAccount
        fields = [
            "name",
            "classification",
            "description",
            "normal_balance",
            "is_postable",
            "is_active",
        ]

    def validate_name(self, value):
        if (
            self.instance
            and self.instance.journal_lines.exists()
            and value != self.instance.name
        ):
            raise serializers.ValidationError(
                "An account referenced by journal lines cannot be renamed."
            )
        return value

    def validate_normal_balance(self, value):
        if value not in {"", "debit", "credit"}:
            raise serializers.ValidationError("Normal balance must be debit or credit.")
        if (
            self.instance
            and self.instance.journal_lines.exists()
            and value != self.instance.normal_balance
        ):
            raise serializers.ValidationError(
                "Normal balance cannot change after journal activity exists."
            )
        return value


class FinancePostingMappingSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinancePostingMapping
        fields = [
            "id",
            "source_system",
            "component",
            "debit_account",
            "credit_account",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        validators = []

    def validate(self, attrs):
        hospital_id = self.context["hospital_id"]
        if attrs.get("source_system", "").upper() == "FR-INV":
            attrs["source_system"] = "FR-INV"
            if attrs.get("component") not in {"stock_consumed", "stock_disposed"}:
                raise serializers.ValidationError({"component": "Unknown Inventory financial component."})
            if attrs.get("is_active", True):
                raise serializers.ValidationError({
                    "is_active": "FR-INV activation requires an approved posting contract. Save as inactive."
                })
        debit = attrs.get(
            "debit_account", getattr(self.instance, "debit_account", None)
        )
        credit = attrs.get(
            "credit_account", getattr(self.instance, "credit_account", None)
        )
        if debit and credit:
            if debit.id == credit.id:
                raise serializers.ValidationError(
                    "Debit and credit accounts must differ."
                )
            for account in (debit, credit):
                if (
                    account.hospital_id != hospital_id
                    or not account.is_active
                    or not account.is_postable
                ):
                    raise serializers.ValidationError(
                        "Mapped accounts must be active, postable accounts in this hospital."
                    )
        return attrs


class FinanceCostCentreSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True)

    class Meta:
        model = FinanceCostCentre
        fields = [
            "id",
            "code",
            "name",
            "description",
            "department",
            "department_name",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "department_name", "created_at", "updated_at"]
        validators = []

    def validate_code(self, value):
        hospital_id = self.context["hospital_id"]
        qs = FinanceCostCentre.objects.filter(hospital_id=hospital_id, code=value)
        if self.instance:
            qs = qs.exclude(id=self.instance.id)
        if qs.exists():
            raise serializers.ValidationError(
                "Cost centre code already exists in this hospital."
            )
        return value

    def validate(self, attrs):
        department = attrs.get("department", getattr(self.instance, "department", None))
        if department and department.hospital_id != self.context["hospital_id"]:
            raise serializers.ValidationError(
                {"department": "Department must belong to this hospital."}
            )
        if self.instance and self.instance.journal_lines.exists():
            if getattr(department, "pk", None) != self.instance.department_id:
                raise serializers.ValidationError({"department": "Cannot reassign historical journal activity."})
            for field in ("code", "name"):
                if field in attrs and attrs[field] != getattr(self.instance, field):
                    raise serializers.ValidationError(
                        {
                            field: "A cost centre referenced by journal lines cannot be renamed."
                        }
                    )
        return attrs


class FinanceBankAccountSerializer(serializers.ModelSerializer):
    finance_account_code = serializers.CharField(
        source="finance_account.code", read_only=True
    )
    finance_account_name = serializers.CharField(
        source="finance_account.name", read_only=True
    )

    class Meta:
        model = FinanceBankAccount
        fields = [
            "id",
            "code",
            "name",
            "bank_name",
            "masked_reference",
            "statement_debit_journal_side",
            "finance_account",
            "finance_account_code",
            "finance_account_name",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "finance_account_code",
            "finance_account_name",
            "created_at",
            "updated_at",
        ]
        validators = []

    def validate_code(self, value):
        qs = FinanceBankAccount.objects.filter(
            hospital_id=self.context["hospital_id"], code=value
        )
        if self.instance:
            qs = qs.exclude(id=self.instance.id)
        if qs.exists():
            raise serializers.ValidationError(
                "Bank account code already exists in this hospital."
            )
        return value

    def validate(self, attrs):
        linked_account = attrs.get(
            "finance_account", getattr(self.instance, "finance_account", None)
        )
        if (
            linked_account is None
            or linked_account.hospital_id != self.context["hospital_id"]
            or not linked_account.is_active
            or not linked_account.is_postable
        ):
            raise serializers.ValidationError(
                {
                    "finance_account": "Select an active postable Finance account in this hospital."
                }
            )
        if (
            self.instance
            and self.instance.statement_lines.exists()
            and linked_account.id != self.instance.finance_account_id
        ):
            raise serializers.ValidationError(
                {
                    "finance_account": "A bank account with statement history cannot change its ledger account."
                }
            )
        direction = attrs.get(
            "statement_debit_journal_side",
            getattr(self.instance, "statement_debit_journal_side", ""),
        )
        if (
            self.instance
            and direction != self.instance.statement_debit_journal_side
            and self.instance.statement_lines.filter(
                status__in=["matched", "reconciled"]
            ).exists()
        ):
            raise serializers.ValidationError(
                {
                    "statement_debit_journal_side": "Direction mapping cannot change after a statement line is matched; preserve the validated matching history."
                }
            )
        return attrs


class FinanceBankStatementLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinanceBankStatementLine
        fields = [
            "id",
            "bank_account",
            "import_batch",
            "transaction_date",
            "reference",
            "description",
            "debit",
            "credit",
            "status",
            "matched_journal_line",
            "matched_at",
            "matched_by_id",
            "reconciled_at",
            "reconciled_by_id",
            "reconciliation_reason",
            "created_at",
        ]
        read_only_fields = fields



class FinanceBankStatementMatchSerializer(serializers.Serializer):
    journal_line_id = serializers.UUIDField()
    previous_line_id = serializers.UUIDField(required=False)
    reason = serializers.CharField(max_length=500, required=False)


class FinanceBankStatementReconcileSerializer(serializers.Serializer):
    expected_line_id = serializers.UUIDField(required=False)
    reason = serializers.CharField(max_length=500, trim_whitespace=True)

    def validate_reason(self, value):
        if not value:
            raise serializers.ValidationError("A reconciliation reason is required.")
        return value


class FiscalYearSerializer(serializers.ModelSerializer):
    class Meta:
        model = FiscalYear
        fields = [
            "id",
            "name",
            "starts_on",
            "ends_on",
            "status",
            "closed_at",
            "closed_by_id",
            "created_at",
        ]
        read_only_fields = ["id", "status", "closed_at", "closed_by_id", "created_at"]
        validators = []

    def validate(self, attrs):
        start = attrs.get("starts_on")
        end = attrs.get("ends_on")
        if start and end and end <= start:
            raise serializers.ValidationError(
                {"ends_on": "Fiscal year end date must be after its start date."}
            )
        return attrs


class FinancialPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinancialPeriod
        fields = [
            "id",
            "fiscal_year",
            "name",
            "starts_on",
            "ends_on",
            "status",
            "closed_at",
            "closed_by_id",
            "is_active",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "status",
            "closed_at",
            "closed_by_id",
            "is_active",
            "created_at",
        ]
        validators = []

    def validate(self, attrs):
        end = attrs.get("ends_on", self.instance.ends_on if self.instance else None)
        start = attrs.get(
            "starts_on", self.instance.starts_on if self.instance else None
        )
        if end is not None and start is not None and end < start:
            raise serializers.ValidationError(
                "Period end date must be on or after its start date."
            )
        fiscal_year = attrs.get(
            "fiscal_year", self.instance.fiscal_year if self.instance else None
        )
        hospital_id = self.context.get("hospital_id")
        if fiscal_year:
            if hospital_id and fiscal_year.hospital_id != hospital_id:
                raise serializers.ValidationError(
                    {"fiscal_year": "Fiscal year must belong to this hospital."}
                )
            if fiscal_year.status != "open":
                raise serializers.ValidationError(
                    {"fiscal_year": "A closed fiscal year cannot accept periods."}
                )
            if (
                start
                and end
                and (start < fiscal_year.starts_on or end > fiscal_year.ends_on)
            ):
                raise serializers.ValidationError(
                    {
                        "fiscal_year": "Period dates must fall within the selected fiscal year."
                    }
                )
        elif self.instance is None:
            raise serializers.ValidationError(
                {
                    "fiscal_year": "New accounting periods must be linked to a fiscal year."
                }
            )
        return attrs


class FinancialPeriodPatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinancialPeriod
        fields = ["fiscal_year", "name", "starts_on", "ends_on"]
        validators = []

    def validate(self, attrs):
        start = attrs.get("starts_on", self.instance.starts_on)
        end = attrs.get("ends_on", self.instance.ends_on)
        fiscal_year = attrs.get("fiscal_year", self.instance.fiscal_year)
        hospital_id = self.context["hospital_id"]
        if end < start:
            raise serializers.ValidationError(
                {"ends_on": "Period end date must be on or after its start date."}
            )
        if (
            fiscal_year is None
            or fiscal_year.hospital_id != hospital_id
            or fiscal_year.status != "open"
        ):
            raise serializers.ValidationError(
                {"fiscal_year": "Select an open fiscal year in this hospital."}
            )
        if start < fiscal_year.starts_on or end > fiscal_year.ends_on:
            raise serializers.ValidationError(
                {
                    "fiscal_year": "Period dates must fall within the selected fiscal year."
                }
            )
        return attrs


class FinanceOpeningBalanceSerializer(serializers.Serializer):
    period_id = serializers.UUIDField()
    entry_number = serializers.CharField(max_length=80)
    description = serializers.CharField(max_length=500)
    lines = JournalLineInputSerializer(many=True, min_length=2, max_length=500)

    def validate(self, attrs):
        debits = sum((line["debit"] for line in attrs["lines"]), Decimal("0.00"))
        credits = sum((line["credit"] for line in attrs["lines"]), Decimal("0.00"))
        if debits <= 0 or debits != credits:
            raise serializers.ValidationError({"lines": "Opening balances must include positive, exactly balanced debits and credits. Select the retained earnings/opening equity account explicitly."})
        return attrs


class FinanceProcurementApImportSerializer(serializers.Serializer):
    handoff_id = serializers.UUIDField()
    due_date = serializers.DateField(required=False)

    def validate(self, attrs):
        if set(self.initial_data) - {"handoff_id", "due_date"}:
            raise serializers.ValidationError("Only the handoff and optional due date may be supplied.")
        return attrs


class JournalEntryCreateSerializer(serializers.Serializer):
    def validate_source_system(self, value):
        if value.upper() == "FR-FIN-EXPENSE":
            raise serializers.ValidationError("Use the approved expense payment workflow.")
        if value.upper().startswith("FR-"):
            raise serializers.ValidationError("Module source identities require a verified handoff.")
        return value

    entry_number = serializers.CharField(max_length=80)
    period_id = serializers.UUIDField()
    entry_date = serializers.DateField()
    description = serializers.CharField(max_length=500)
    source_system = serializers.CharField(
        max_length=60, required=False, default="manual"
    )
    source_reference = serializers.CharField(
        max_length=160, required=False, allow_blank=True, default=""
    )
    lines = JournalLineInputSerializer(many=True, min_length=2)


class FinanceAdjustmentCreateSerializer(JournalEntryCreateSerializer):
    """Financial adjustment journals require an explicit reason and reference."""

    description = serializers.CharField(max_length=150)
    source_reference = serializers.CharField(max_length=80, trim_whitespace=True)
    adjustment_reason = serializers.CharField(max_length=200, trim_whitespace=True)
    original_entry_id = serializers.UUIDField(required=False, allow_null=True)

    def validate_adjustment_reason(self, value):
        if not value.strip():
            raise serializers.ValidationError("An adjustment reason is required.")
        return value.strip()

    def validate_source_reference(self, value):
        if not value.strip():
            raise serializers.ValidationError("An adjustment reference is required.")
        return value.strip()


class JournalEntryUpdateSerializer(serializers.Serializer):
    validate_source_system = JournalEntryCreateSerializer.validate_source_system

    entry_number = serializers.CharField(max_length=80, required=False)
    period_id = serializers.UUIDField(required=False)
    entry_date = serializers.DateField(required=False)
    description = serializers.CharField(max_length=500, required=False)
    source_system = serializers.CharField(max_length=60, required=False)
    source_reference = serializers.CharField(
        max_length=160, required=False, allow_blank=True
    )
    lines = JournalLineInputSerializer(many=True, min_length=2, required=False)


class JournalLineSerializer(serializers.ModelSerializer):
    account_code = serializers.CharField(source="account.code", read_only=True)
    account_name = serializers.CharField(source="account.name", read_only=True)
    cost_centre_code = serializers.CharField(
        source="cost_centre.code", read_only=True, allow_null=True
    )

    class Meta:
        model = JournalLine
        fields = [
            "id",
            "account",
            "account_code",
            "account_name",
            "cost_centre",
            "cost_centre_code",
            "description",
            "debit",
            "credit",
        ]


class JournalEntrySerializer(serializers.ModelSerializer):
    lines = JournalLineSerializer(many=True, read_only=True)
    reversal_entry_id = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.UUID)
    def get_reversal_entry_id(self, obj):
        if obj.reversal_of_id:
            return None
        reversal = getattr(obj, "reversal_entry", None)
        return (
            reversal.id
            if reversal and reversal.hospital_id == obj.hospital_id
            else None
        )

    class Meta:
        model = JournalEntry
        fields = [
            "id",
            "entry_number",
            "period",
            "entry_date",
            "description",
            "source_system",
            "source_reference",
            "status",
            "total_debit",
            "total_credit",
            "submitted_at",
            "submitted_by_id",
            "approved_at",
            "approved_by_id",
            "rejected_at",
            "rejected_by_id",
            "rejection_reason",
            "reversal_of",
            "reversal_entry_id",
            "reversal_reason",
            "posted_at",
            "posted_by_id",
            "lines",
            "created_by_id",
            "created_at",
            "updated_at",
        ]


class JournalRejectionSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, trim_whitespace=True)

    def validate_reason(self, value):
        if not value:
            raise serializers.ValidationError("A rejection reason is required.")
        return value


class JournalReversalSerializer(serializers.Serializer):
    period_id = serializers.UUIDField()
    reversal_date = serializers.DateField()
    reason = serializers.CharField(max_length=500, trim_whitespace=True)

    def validate_reason(self, value):
        if not value:
            raise serializers.ValidationError("A reversal reason is required.")
        return value

class FinanceVoucherInputSerializer(serializers.Serializer):
    voucher_number = serializers.CharField(max_length=80)
    voucher_type = serializers.ChoiceField(choices=("receipt", "payment", "contra"))
    voucher_date = serializers.DateField()
    period_id = serializers.UUIDField()
    counterparty = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default=""
    )
    payment_mode = serializers.CharField(
        max_length=80, required=False, allow_blank=True, default=""
    )
    reference_number = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    purpose = serializers.CharField(max_length=500)
    amount = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0.01")
    )
    debit_account_id = serializers.UUIDField()
    credit_account_id = serializers.UUIDField()
    cost_centre_id = serializers.UUIDField(required=False, allow_null=True)


class FinanceVoucherRejectSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, trim_whitespace=True)

    def validate_reason(self, value):
        if not value:
            raise serializers.ValidationError("A rejection reason is required.")
        return value


class SpecializedVoucherSubmitSerializer(serializers.Serializer):
    period_id = serializers.UUIDField()
    debit_account_id = serializers.UUIDField(required=False)
    credit_account_id = serializers.UUIDField(required=False)


class FinanceVoucherSerializer(serializers.ModelSerializer):
    reversal_status = serializers.SerializerMethodField()

    def get_reversal_status(self, obj):
        reversal = getattr(obj.journal_entry, "reversal_entry", None)
        return reversal.status if reversal and reversal.hospital_id == obj.hospital_id else None

    class Meta:
        model = FinanceVoucher
        fields = [
            "id",
            "voucher_number",
            "reversal_status",
            "voucher_type",
            "voucher_date",
            "period",
            "counterparty",
            "payment_mode",
            "reference_number",
            "purpose",
            "amount",
            "debit_account",
            "credit_account",
            "cost_centre",
            "status",
            "journal_entry",
            "posted_at",
            "posted_by_id",
            "submitted_at",
            "submitted_by_id",
            "approved_at",
            "approved_by_id",
            "rejected_at",
            "rejected_by_id",
            "rejection_reason",
            "created_at",
        ]
        read_only_fields = fields



class SubledgerInvoiceLineInputSerializer(serializers.Serializer):
    description = serializers.CharField(max_length=300)
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.001")
    )
    unit_price = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0.01")
    )


class SubledgerInvoiceInputSerializer(serializers.Serializer):
    def validate_source_system(self, value):
        if value.strip().upper() in {"FR-BIL", "FR-PRO"}:
            raise serializers.ValidationError("Use the verified source import for Billing or Procurement.")
        return value

    party_id = serializers.UUIDField()
    invoice_number = serializers.CharField(max_length=80)
    invoice_date = serializers.DateField()
    due_date = serializers.DateField()
    description = serializers.CharField(max_length=500)
    amount = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0.01")
    )
    lines = SubledgerInvoiceLineInputSerializer(many=True, min_length=1, max_length=100)
    source_system = serializers.CharField(
        max_length=60, required=False, default="manual_demo"
    )
    source_reference = serializers.CharField(
        max_length=160, required=False, allow_blank=True, default=""
    )

    def validate(self, attrs):
        if attrs["due_date"] < attrs["invoice_date"]:
            raise serializers.ValidationError(
                {"due_date": "Due date cannot be before invoice date."}
            )
        line_total = sum(
            ((line["quantity"] * line["unit_price"]).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            ) for line in attrs["lines"]),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if any(
            (line["quantity"] * line["unit_price"]).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            <= 0
            for line in attrs["lines"]
        ):
            raise serializers.ValidationError(
                {"lines": "Each rounded invoice line total must be positive."}
            )
        if line_total != attrs["amount"]:
            raise serializers.ValidationError(
                {
                    "amount": "Invoice amount must equal the sum of rounded invoice line totals."
                }
            )
        return attrs


class FinanceExpensePayoutSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinanceExpensePayout
        fields = [
            "id",
            "expense_id",
            "attempt_number",
            "payout_reference",
            "amount",
            "settlement_method",
            "status",
            "provider_reference",
            "failure_reason",
            "payment_journal_id",
            "bank_statement_line_id",
            "requested_by_id",
            "submitted_at",
            "paid_at",
            "reconciled_at",
            "reconciled_by_id",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields



class FinanceExpensePayoutUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=[FinanceExpensePayoutStatus.SUBMITTED, FinanceExpensePayoutStatus.PAID, FinanceExpensePayoutStatus.FAILED]
    )
    provider_reference = serializers.CharField(required=False, allow_blank=False, max_length=160)
    failure_reason = serializers.CharField(required=False, allow_blank=False, max_length=1000)

    def validate(self, attrs):
        if attrs["status"] in {FinanceExpensePayoutStatus.SUBMITTED, FinanceExpensePayoutStatus.PAID} and not attrs.get("provider_reference", "").strip():
            raise serializers.ValidationError({"provider_reference": "A provider reference is required for submitted or paid payouts."})
        if attrs["status"] == FinanceExpensePayoutStatus.FAILED and not attrs.get("failure_reason", "").strip():
            raise serializers.ValidationError({"failure_reason": "A failure reason is required."})
        return attrs


class FinanceExpensePayoutReconcileSerializer(serializers.Serializer):
    bank_statement_line_id = serializers.UUIDField()


class FinancePettyCashMovementSerializer(serializers.ModelSerializer):
    fund_id = serializers.UUIDField()
    period_id = serializers.UUIDField()
    amount = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, default=Decimal("0.00"), min_value=0
    )
    counterpart_account_id = serializers.UUIDField(required=False, allow_null=True)
    custodian_assignment_id = serializers.UUIDField(required=False, allow_null=True)
    journal_entry_id = serializers.UUIDField(read_only=True, allow_null=True)
    created_by_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = FinancePettyCashMovement
        fields = [
            "id", "fund_id", "movement_type", "transaction_date", "period_id",
            "amount", "physical_cash", "counterpart_account_id", "variance_is_excess",
            "custodian_assignment_id", "description", "source_reference", "status",
            "department_approved_by_id", "finance_approved_by_id", "rejection_reason",
            "journal_entry_id", "posted_by_id", "posted_at", "created_by_id", "created_at",
        ]
        read_only_fields = [
            "id", "status", "department_approved_by_id", "finance_approved_by_id",
            "rejection_reason", "journal_entry_id", "posted_by_id", "posted_at",
            "variance_is_excess", "created_by_id", "created_at",
        ]

    def validate(self, attrs):
        hospital_id = self.context["hospital_id"]
        fund = FinancePettyCashFund.objects.filter(
            id=attrs["fund_id"], hospital_id=hospital_id, is_active=True
        ).first()
        if fund is None:
            raise serializers.ValidationError({"fund_id": "Select an active fund in this hospital."})
        period = FinancialPeriod.objects.filter(
            id=attrs["period_id"], hospital_id=hospital_id, status="open"
        ).first()
        if period is None or not period.starts_on <= attrs["transaction_date"] <= period.ends_on:
            raise serializers.ValidationError({"period_id": "Select an open period containing the transaction date."})
        account_id = attrs.get("counterpart_account_id")
        if account_id and not FinanceAccount.objects.filter(
            id=account_id, hospital_id=hospital_id, is_active=True, is_postable=True
        ).exists():
            raise serializers.ValidationError({"counterpart_account_id": "Account must be active, postable, and in this hospital."})
        assignment_id = attrs.get("custodian_assignment_id")
        if assignment_id and not FinancePettyCashCustodianAssignment.objects.filter(
            id=assignment_id, fund_id=fund.id, hospital_id=hospital_id, is_active=True
        ).exists():
            raise serializers.ValidationError({"custodian_assignment_id": "Select an active custodian assignment for this fund."})
        kind = attrs["movement_type"]
        if kind in {
            FinancePettyCashMovementType.OPENING,
            FinancePettyCashMovementType.ISSUE,
            FinancePettyCashMovementType.SETTLEMENT,
            FinancePettyCashMovementType.RETURN,
            FinancePettyCashMovementType.REPLENISHMENT,
            FinancePettyCashMovementType.VARIANCE,
        } and not account_id:
            raise serializers.ValidationError({"counterpart_account_id": "An explicit counterpart account is required for ledger-affecting movements."})
        if kind == FinancePettyCashMovementType.COUNT and attrs.get("physical_cash") is None:
            raise serializers.ValidationError({"physical_cash": "Enter the physical cash count."})
        if kind != FinancePettyCashMovementType.COUNT and attrs.get("amount", Decimal("0")) <= 0:
            raise serializers.ValidationError({"amount": "Movement amount must be positive."})
        return attrs


class FinancePettyCashDecisionSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class FinanceFinancialAdjustmentInputSerializer(serializers.Serializer):
    original_journal_id = serializers.UUIDField()
    entry_number = serializers.CharField(max_length=80)
    period_id = serializers.UUIDField()
    entry_date = serializers.DateField()
    reason = serializers.CharField(max_length=500, trim_whitespace=True)
    lines = JournalLineInputSerializer(many=True, min_length=2)

    def validate(self, attrs):
        if not attrs["reason"]:
            raise serializers.ValidationError({"reason": "A correction reason is required."})
        debit = sum((line.get("debit", Decimal("0.00")) for line in attrs["lines"]), Decimal("0.00"))
        credit = sum((line.get("credit", Decimal("0.00")) for line in attrs["lines"]), Decimal("0.00"))
        if debit <= 0 or debit != credit:
            raise serializers.ValidationError({"lines": "Adjustment lines must have equal positive debit and credit totals."})
        return attrs


class FinanceFinancialAdjustmentSerializer(serializers.ModelSerializer):
    adjustment_status = serializers.CharField(source="adjustment_journal.status", read_only=True)
    original_journal_id = serializers.UUIDField(source="original_journal.id", read_only=True)
    adjustment_journal_id = serializers.UUIDField(source="adjustment_journal.id", read_only=True)
    created_by_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = FinanceFinancialAdjustment
        fields = [
            "id", "original_journal", "adjustment_journal", "original_journal_id",
            "adjustment_journal_id", "adjustment_status", "reason", "posted_by_id",
            "posted_at", "created_by_id", "created_at",
        ]
        read_only_fields = fields


class FinanceExpenseAuthorityRequestSerializer(serializers.ModelSerializer):
    authority_id = serializers.UUIDField(read_only=True, allow_null=True)
    department_id = serializers.UUIDField(read_only=True, allow_null=True)
    approver_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = FinanceExpenseApprovalAuthority._meta.apps.get_model("finance", "FinanceExpenseAuthorityRequest")
        fields = [
            "id",
            "authority_id",
            "action",
            "stage",
            "department_id",
            "approver_id",
            "maximum_amount",
            "status",
            "requested_by_id",
            "reviewed_by_id",
            "reviewed_at",
            "rejection_reason",
            "created_at",
        ]
        read_only_fields = fields


class FinanceExpenseAuthorityRequestCreateSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["nominate", "change_limit", "revoke", "reactivate"])
    authority_id = serializers.UUIDField(required=False, allow_null=True)
    stage = serializers.ChoiceField(choices=FinanceExpenseApprovalStage.choices, required=False, allow_null=True)
    department_id = serializers.UUIDField(required=False, allow_null=True)
    approver_id = serializers.UUIDField(required=False, allow_null=True)
    maximum_amount = serializers.DecimalField(max_digits=18, decimal_places=2, required=False, allow_null=True)


class FinanceExpenseAuthorityDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=["approved", "rejected"])
    reason = serializers.CharField(required=False, allow_blank=True, default="", max_length=1000)


class FinanceTaxConfigurationSerializer(serializers.ModelSerializer):
    output_tax_account_id = serializers.UUIDField(required=False, allow_null=True)
    input_tax_account_id = serializers.UUIDField(required=False, allow_null=True)

    class Meta:
        model = FinanceAccount._meta.apps.get_model("finance", "FinanceTaxConfiguration")
        fields = [
            "id",
            "tax_code",
            "tax_name",
            "tax_category",
            "rate_percent",
            "effective_from",
            "effective_to",
            "is_active",
            "is_hospital_approved",
            "approved_by_id",
            "approved_at",
            "output_tax_account_id",
            "input_tax_account_id",
            "created_at",
        ]
        read_only_fields = ["id", "is_hospital_approved", "approved_by_id", "approved_at", "created_at"]


class FinanceTaxCalculateSerializer(serializers.Serializer):
    tax_code = serializers.CharField(max_length=40)
    taxable_amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0.00"))
    on_date = serializers.DateField(required=False, allow_null=True)
