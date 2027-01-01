from decimal import Decimal

from rest_framework import serializers

from apps.billing.serializers import _lookup_uhid_label

from .models import (
    PatientAdvanceDeposit,
    Payment,
    PaymentMethod,
    Refund,
    RefundStatus,
)


def _format_user_label(user_obj) -> str:
    if user_obj is None:
        return ""
    full_name = (
        f"{(user_obj.first_name or '').strip()} "
        f"{(user_obj.last_name or '').strip()}"
    ).strip()
    return full_name or user_obj.username


class PaymentSerializer(serializers.ModelSerializer):
    invoice_number = serializers.CharField(source="invoice.invoice_number", read_only=True)
    invoice_status = serializers.CharField(source="invoice.status", read_only=True)
    invoice_balance_due = serializers.DecimalField(
        source="invoice.balance_due", max_digits=14, decimal_places=2, read_only=True
    )
    uhid_label = serializers.SerializerMethodField()
    recorded_by_name = serializers.SerializerMethodField()
    refunded_amount = serializers.SerializerMethodField()
    pending_refund_amount = serializers.SerializerMethodField()
    refundable_remaining = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields = (
            "id",
            "payment_number",
            "receipt_number",
            "invoice_id",
            "invoice_number",
            "invoice_status",
            "invoice_balance_due",
            "patient_id",
            "uhid_label",
            "payment_method",
            "amount",
            "currency",
            "transaction_reference",
            "status",
            "invoice_net_amount_snapshot",
            "invoice_balance_before",
            "invoice_balance_after",
            "refunded_amount",
            "pending_refund_amount",
            "refundable_remaining",
            "notes",
            "recorded_by_id",
            "recorded_by_name",
            "paid_at",
            "created_at",
        )

    def get_uhid_label(self, obj: Payment) -> str | None:
        return _lookup_uhid_label(obj.patient_id)

    def get_recorded_by_name(self, obj: Payment) -> str:
        return _format_user_label(obj.recorded_by if obj.recorded_by_id else None)

    def _refund_totals(self, obj: Payment) -> tuple[Decimal, Decimal, Decimal]:
        zero = Decimal("0.00")
        refunds = list(obj.refunds.all())
        completed = sum(
            (r.amount for r in refunds if r.status == RefundStatus.COMPLETED), zero
        ).quantize(Decimal("0.01"))
        pending = sum(
            (
                r.amount
                for r in refunds
                if r.status in (RefundStatus.REQUESTED, RefundStatus.APPROVED)
            ),
            zero,
        ).quantize(Decimal("0.01"))
        remaining = max(
            (obj.amount - completed - pending).quantize(Decimal("0.01")), zero
        )
        return completed, pending, remaining

    def get_refunded_amount(self, obj: Payment) -> str:
        completed, _, _ = self._refund_totals(obj)
        return str(completed)

    def get_pending_refund_amount(self, obj: Payment) -> str:
        _, pending, _ = self._refund_totals(obj)
        return str(pending)

    def get_refundable_remaining(self, obj: Payment) -> str:
        if obj.status != "completed":
            return "0.00"
        _, _, remaining = self._refund_totals(obj)
        return str(remaining)


class PaymentCreateSerializer(serializers.Serializer):
    invoice_id = serializers.UUIDField()
    amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.01"),
    )
    payment_method = serializers.ChoiceField(choices=PaymentMethod.choices)
    transaction_reference = serializers.CharField(
        max_length=120,
        required=False,
        allow_blank=True,
        default="",
    )
    notes = serializers.CharField(
        max_length=250,
        required=False,
        allow_blank=True,
        default="",
    )
    patient_id = serializers.UUIDField(required=False, allow_null=True, default=None)


class RefundSerializer(serializers.ModelSerializer):
    payment_number = serializers.CharField(source="payment.payment_number", read_only=True)
    receipt_number = serializers.CharField(source="payment.receipt_number", read_only=True)
    payment_amount = serializers.DecimalField(
        source="payment.amount", max_digits=14, decimal_places=2, read_only=True
    )
    payment_method = serializers.CharField(source="payment.payment_method", read_only=True)
    payment_status = serializers.CharField(source="payment.status", read_only=True)
    invoice_number = serializers.CharField(source="invoice.invoice_number", read_only=True)
    invoice_status = serializers.CharField(source="invoice.status", read_only=True)
    invoice_balance_due = serializers.DecimalField(
        source="invoice.balance_due", max_digits=14, decimal_places=2, read_only=True
    )
    uhid_label = serializers.SerializerMethodField()
    requested_by_name = serializers.SerializerMethodField()
    approved_by_name = serializers.SerializerMethodField()
    rejected_by_name = serializers.SerializerMethodField()
    completed_by_name = serializers.SerializerMethodField()

    class Meta:
        model = Refund
        fields = (
            "id",
            "refund_number",
            "payment_id",
            "payment_number",
            "receipt_number",
            "payment_amount",
            "payment_method",
            "payment_status",
            "invoice_id",
            "invoice_number",
            "invoice_status",
            "invoice_balance_due",
            "patient_id",
            "uhid_label",
            "amount",
            "currency",
            "reason",
            "status",
            "requested_by_id",
            "requested_by_name",
            "requested_at",
            "approved_by_id",
            "approved_by_name",
            "approved_at",
            "rejected_by_id",
            "rejected_by_name",
            "rejected_at",
            "rejection_reason",
            "completed_by_id",
            "completed_by_name",
            "completed_at",
            "refund_method",
            "transaction_reference",
            "completion_confirmed",
            "notes",
            "created_at",
        )

    def get_uhid_label(self, obj: Refund) -> str | None:
        return _lookup_uhid_label(obj.patient_id)

    def get_requested_by_name(self, obj: Refund) -> str:
        return _format_user_label(obj.requested_by if obj.requested_by_id else None)

    def get_approved_by_name(self, obj: Refund) -> str:
        return _format_user_label(obj.approved_by if obj.approved_by_id else None)

    def get_rejected_by_name(self, obj: Refund) -> str:
        return _format_user_label(obj.rejected_by if obj.rejected_by_id else None)

    def get_completed_by_name(self, obj: Refund) -> str:
        return _format_user_label(obj.completed_by if obj.completed_by_id else None)


class RefundCreateSerializer(serializers.Serializer):
    payment_id = serializers.UUIDField()
    amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.01"),
    )
    reason = serializers.CharField(max_length=300, allow_blank=False)
    notes = serializers.CharField(
        max_length=250, required=False, allow_blank=True, default=""
    )


class RefundApproveSerializer(serializers.Serializer):
    notes = serializers.CharField(
        max_length=250, required=False, allow_blank=True, default=""
    )


class RefundRejectSerializer(serializers.Serializer):
    rejection_reason = serializers.CharField(max_length=300, allow_blank=False)


class RefundCompleteSerializer(serializers.Serializer):
    completion_confirmed = serializers.BooleanField()
    refund_method = serializers.ChoiceField(choices=PaymentMethod.choices)
    transaction_reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    notes = serializers.CharField(
        max_length=250, required=False, allow_blank=True, default=""
    )


class PaymentMethodSummarySerializer(serializers.Serializer):
    amount = serializers.CharField()
    count = serializers.IntegerField()


class CollectionsSummaryMethodsSerializer(serializers.Serializer):
    cash = PaymentMethodSummarySerializer()
    card = PaymentMethodSummarySerializer()
    upi = PaymentMethodSummarySerializer()
    bank_transfer = PaymentMethodSummarySerializer()
    cheque = PaymentMethodSummarySerializer()


class CollectionsSummarySerializer(serializers.Serializer):
    timezone = serializers.CharField()
    from_date = serializers.DateField()
    to_date = serializers.DateField()
    currency = serializers.CharField()
    gross_collected = serializers.CharField()
    refunded_total = serializers.CharField()
    net_collected = serializers.CharField()
    total_collected = serializers.CharField()
    payment_count = serializers.IntegerField()
    refund_count = serializers.IntegerField()
    methods = CollectionsSummaryMethodsSerializer()
    refund_methods = CollectionsSummaryMethodsSerializer()
    net_methods = CollectionsSummaryMethodsSerializer()
    refund_adjusted = serializers.BooleanField()
    note = serializers.CharField()


class SplitPaymentTenderSerializer(serializers.Serializer):
    payment_method = serializers.ChoiceField(choices=PaymentMethod.choices)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    transaction_reference = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    notes = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")


class SplitPaymentCreateSerializer(serializers.Serializer):
    invoice_id = serializers.UUIDField()
    tenders = SplitPaymentTenderSerializer(many=True, min_length=2)


class PaymentReverseSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300, allow_blank=False, trim_whitespace=True)


class AdvanceDepositSerializer(serializers.ModelSerializer):
    class Meta:
        model = PatientAdvanceDeposit
        fields = [
            "id",
            "hospital_id",
            "patient_id",
            "receipt_number",
            "payment_method",
            "amount",
            "balance_remaining",
            "transaction_reference",
            "notes",
            "status",
            "received_by_id",
            "received_at",
        ]
        read_only_fields = fields


class AdvanceDepositCreateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    payment_method = serializers.ChoiceField(choices=PaymentMethod.choices)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    transaction_reference = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    notes = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")


class AdvanceApplySerializer(serializers.Serializer):
    invoice_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
