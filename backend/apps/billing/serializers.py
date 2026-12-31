from decimal import Decimal

from django.apps import apps
from rest_framework import serializers

from apps.integration.models import IntegrationInbox

from .models import (
    BillingAdjustmentNote,
    BillingAdjustmentNoteType,
    BillingChargeRequest,
    BillingPackage,
    Invoice,
    InvoiceItem,
    InvoiceType,
)
from .services import ConsumerRejectionError, validate_canonical_charge_key


def _lookup_uhid_label(patient_id, hospital_id=None) -> str | None:
    """Safely query Patient.uhid only when Developer B's patients app is installed."""
    if not apps.is_installed("apps.patients"):
        return None
    PatientModel = apps.get_model("patients", "Patient")
    return (
        PatientModel.objects.filter(id=patient_id, hospital_id=hospital_id)
        .values_list("uhid", flat=True)
        .first()
    )


class BillingChargeSerializer(serializers.ModelSerializer):
    uhid_label = serializers.SerializerMethodField()

    class Meta:
        model = BillingChargeRequest
        fields = (
            "id",
            "patient_id",
            "uhid_label",
            "encounter_id",
            "admission_id",
            "source_module",
            "source_record_id",
            "charge_key",
            "service_code",
            "payer_category",
            "description",
            "quantity",
            "unit_price",
            "discount_amount",
            "tax_amount",
            "net_amount",
            "currency",
            "status",
            "performed_at",
            "inbox_record_id",
            "created_at",
        )

    def get_uhid_label(self, obj: BillingChargeRequest) -> str | None:
        return _lookup_uhid_label(obj.patient_id, obj.hospital_id)


class BillingChargeCreateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    source_module = serializers.CharField(max_length=40)
    source_record_id = serializers.UUIDField()
    charge_key = serializers.CharField(
        max_length=80,
        trim_whitespace=False,
        allow_blank=False,
        allow_null=False,
    )
    service_code = serializers.CharField(max_length=60)
    quantity = serializers.DecimalField(
        max_digits=12,
        decimal_places=3,
        min_value=Decimal("0.001"),
    )
    performed_at = serializers.DateTimeField()
    encounter_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    admission_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    description = serializers.CharField(
        max_length=240, required=False, allow_blank=True, default=""
    )
    discount_amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        default=Decimal("0.00"),
    )
    payer_category = serializers.CharField(
        max_length=40, required=False, default="SELF_PAY"
    )

    def validate_charge_key(self, value: str) -> str:
        try:
            return validate_canonical_charge_key(value)
        except ConsumerRejectionError as exc:
            raise serializers.ValidationError(exc.message) from exc


class RejectedInboxSerializer(serializers.ModelSerializer):
    inbox_id = serializers.UUIDField(source="id", read_only=True)

    class Meta:
        model = IntegrationInbox
        fields = (
            "inbox_id",
            "event_id",
            "event_type",
            "consumer_name",
            "status",
            "attempt_count",
            "reason_code",
            "failure_reason",
            "payload",
            "received_at",
            "last_attempt_at",
            "replayed_from_inbox_id",
        )


class InboxReplayRequestSerializer(serializers.Serializer):
    override_service_code = serializers.CharField(
        max_length=60, required=False, allow_null=True, allow_blank=False, default=None
    )


class InboxReplayResponseSerializer(serializers.Serializer):
    replayed_inbox_id = serializers.UUIDField()
    new_event_id = serializers.UUIDField()
    replayed_from_inbox_id = serializers.UUIDField()
    charge_request = BillingChargeSerializer(allow_null=True)


class InvoiceItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvoiceItem
        fields = (
            "id",
            "line_number",
            "charge_request_id",
            "service_code",
            "description",
            "quantity",
            "unit_price",
            "discount_amount",
            "tax_amount",
            "net_amount",
            "source_event_id",
            "is_active",
        )


class InvoiceItemAddSerializer(serializers.Serializer):
    consolidation_reason = serializers.CharField(required=False, allow_blank=True, max_length=300)
    """Attach one already-priced pending charge to an existing draft invoice."""

    charge_request_id = serializers.UUIDField()

    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown_fields = set(data) - {"charge_request_id", "consolidation_reason"}
            if unknown_fields:
                raise serializers.ValidationError(
                    {
                        field: ["Unknown field."]
                        for field in sorted(unknown_fields)
                    }
                )
        return super().to_internal_value(data)


class InvoiceListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Invoice
        fields = (
            "id",
            "invoice_number",
            "patient_id",
            "encounter_id",
            "admission_id",
            "billing_date",
            "invoice_type",
            "gross_amount",
            "discount_amount",
            "tax_amount",
            "net_amount",
            "balance_due",
            "currency",
            "status",
            "finalized_at",
            "finalized_by_id",
            "cancelled_at",
            "cancelled_by_id",
            "cancel_reason",
            "created_at",
        )


class InvoiceDetailSerializer(InvoiceListSerializer):
    corrections = serializers.SerializerMethodField()

    def get_corrections(self, invoice) -> list[dict]:
        if not invoice.hospital_id:
            return []
        links = InvoiceItem.objects.filter(
            invoice__hospital_id=invoice.hospital_id, invoice__patient_id=invoice.patient_id,
            charge_request_id__in=invoice.items.filter(
                charge_request_id__isnull=False
            ).values("charge_request_id"),
        ).exclude(invoice=invoice)
        if invoice.status == "cancelled" and invoice.cancelled_at:
            links = links.filter(invoice__created_at__gte=invoice.cancelled_at)
        else:
            links = links.filter(invoice__status="cancelled", invoice__cancelled_at__lte=invoice.created_at)
        return [{"invoice_id": str(key), "number": number, "status": status}
                for key, number, status in links.order_by("invoice_id").values_list(
                    "invoice_id", "invoice__invoice_number", "invoice__status"
                ).distinct()]

    pricing = serializers.SerializerMethodField()
    settlement = serializers.SerializerMethodField()

    def get_pricing(self, invoice) -> dict | None:
        from .pricing import review

        if invoice.status != "draft":
            return invoice.pricing_snapshot or None
        return review(invoice, list(invoice.items.filter(is_active=True).select_related(
            "charge_request__tariff"
        )))

    def get_settlement(self, invoice) -> dict:
        from .settlement import invoice_settlement

        return invoice_settlement(invoice)

    items = InvoiceItemSerializer(many=True, read_only=True)

    class Meta(InvoiceListSerializer.Meta):
        fields = InvoiceListSerializer.Meta.fields + ("items", "settlement", "pricing", "corrections")


class InvoiceCreateSerializer(serializers.Serializer):
    consolidation_reason = serializers.CharField(required=False, allow_blank=True, max_length=300)
    patient_id = serializers.UUIDField()
    invoice_type = serializers.ChoiceField(choices=InvoiceType.choices)
    charge_request_ids = serializers.ListField(
        child=serializers.UUIDField(),
        min_length=1,
        allow_empty=False,
    )
    encounter_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    admission_id = serializers.UUIDField(required=False, allow_null=True, default=None)


class InvoiceFinalizeSerializer(serializers.Serializer):
    pricing_revision = serializers.CharField(max_length=64, required=False)


class InvoiceCancelSerializer(serializers.Serializer):
    cancel_reason = serializers.CharField(
        max_length=300,
        allow_blank=False,
        trim_whitespace=True,
    )


class BillingPackageSerializer(serializers.ModelSerializer):
    class Meta:
        model = BillingPackage
        fields = [
            "id",
            "code",
            "name",
            "department_id",
            "package_price",
            "tax_code",
            "effective_from",
            "effective_to",
            "is_active",
            "is_hospital_approved",
            "approved_by_id",
            "approved_at",
            "created_at",
        ]
        read_only_fields = ["id", "is_hospital_approved", "approved_by_id", "approved_at", "created_at"]


class BillingAdjustmentNoteSerializer(serializers.ModelSerializer):
    invoice_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = BillingAdjustmentNote
        fields = [
            "id",
            "invoice_id",
            "note_number",
            "note_type",
            "amount",
            "reason",
            "status",
            "created_by_id",
            "approved_by_id",
            "approved_at",
            "rejection_reason",
            "created_at",
        ]
        read_only_fields = fields


class BillingAdjustmentNoteCreateSerializer(serializers.Serializer):
    note_type = serializers.ChoiceField(choices=BillingAdjustmentNoteType.choices)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    reason = serializers.CharField(max_length=500, allow_blank=False, trim_whitespace=True)
