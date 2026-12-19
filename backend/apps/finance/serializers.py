from rest_framework import serializers

from .models import (
    FinanceAccount,
    FinanceBankAccount,
    FinanceBankStatementLine,
    FinanceCostCentre,
    FinanceJournalAttachment,
    FinancePostingMapping,
    FinancialPeriod,
    FiscalYear,
    JournalEntry,
    JournalLine,
)


class FinanceJournalAttachmentUploadSerializer(serializers.Serializer):
    file = serializers.FileField()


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


class FinanceBankStatementReconcileSerializer(serializers.Serializer):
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


class JournalLineInputSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    description = serializers.CharField(
        required=False, allow_blank=True, max_length=300
    )
    cost_centre_id = serializers.UUIDField(required=False, allow_null=True)
    debit = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, default="0.00", min_value=0
    )
    credit = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, default="0.00", min_value=0
    )


class JournalEntryCreateSerializer(serializers.Serializer):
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


class JournalEntryUpdateSerializer(serializers.Serializer):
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
