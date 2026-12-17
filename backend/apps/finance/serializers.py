from decimal import ROUND_HALF_UP, Decimal

from rest_framework import serializers

from .models import (
    FinanceAccount,
    FinancePostingMapping,
    FinanceVoucher,
    FinancialPeriod,
    JournalEntry,
    JournalLine,
)


class FinanceAccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinanceAccount
        fields = [
            "id",
            "code",
            "name",
            "account_type",
            "parent",
            "is_postable",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class FinanceAccountPatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinanceAccount
        fields = ["name", "is_postable", "is_active"]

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


class FinanceVoucherSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinanceVoucher
        fields = [
            "id",
            "voucher_number",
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
            "status",
            "journal_entry",
            "posted_at",
            "posted_by_id",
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
            (line["quantity"] * line["unit_price"] for line in attrs["lines"]),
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


class FinancialPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinancialPeriod
        fields = [
            "id",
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

    def validate(self, attrs):
        end = attrs.get("ends_on", self.instance.ends_on if self.instance else None)
        start = attrs.get(
            "starts_on", self.instance.starts_on if self.instance else None
        )
        if end is not None and start is not None and end < start:
            raise serializers.ValidationError(
                "Period end date must be on or after its start date."
            )
        return attrs


class JournalLineInputSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    description = serializers.CharField(
        required=False, allow_blank=True, max_length=300
    )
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


class JournalReversalSerializer(serializers.Serializer):
    period_id = serializers.UUIDField()
    entry_date = serializers.DateField()
    reason = serializers.CharField(max_length=500, trim_whitespace=True)

    def validate_reason(self, value):
        if not value:
            raise serializers.ValidationError("A reversal reason is required.")
        return value


class JournalLineSerializer(serializers.ModelSerializer):
    account_code = serializers.CharField(source="account.code", read_only=True)
    account_name = serializers.CharField(source="account.name", read_only=True)

    class Meta:
        model = JournalLine
        fields = [
            "id",
            "account",
            "account_code",
            "account_name",
            "description",
            "debit",
            "credit",
        ]


class JournalEntrySerializer(serializers.ModelSerializer):
    lines = JournalLineSerializer(many=True, read_only=True)
    reversal_entry_id = serializers.SerializerMethodField()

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
            "reversal_of",
            "reversal_entry_id",
            "reversal_reason",
            "status",
            "total_debit",
            "total_credit",
            "posted_at",
            "lines",
            "created_at",
        ]
