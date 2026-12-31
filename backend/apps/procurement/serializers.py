from decimal import Decimal

from rest_framework import serializers

from .models import (
    AccountsPayableHandoff,
    ApHandoffStatus,
    GoodsReceipt,
    GoodsReceiptLine,
    ProcurementApprovalPolicy,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseRequisition,
    PurchaseRequisitionLine,
    PurchaseReturn,
    PurchaseReturnLine,
    ReceiptInspectionStatus,
    RequestForQuotation,
    ReturnConditionSource,
    Supplier,
    SupplierInvoice,
    SupplierInvoiceLine,
    SupplierInvoiceMatchStatus,
    SupplierQuotation,
    SupplierQuotationLine,
)


class SupplierSerializer(serializers.ModelSerializer):
    hospital_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = Supplier
        fields = (
            "id",
            "hospital_id",
            "supplier_code",
            "name",
            "contact_name",
            "email",
            "phone",
            "gstin",
            "pan_number",
            "address",
            "payment_terms_days",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "hospital_id", "created_at", "updated_at")


class SupplierCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = (
            "supplier_code",
            "name",
            "contact_name",
            "email",
            "phone",
            "gstin",
            "pan_number",
            "address",
            "payment_terms_days",
        )

    def validate_supplier_code(self, value):
        value = value.strip().upper()
        if not value:
            raise serializers.ValidationError("Supplier code must not be empty.")
        return value

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Supplier name must not be empty.")
        return value


class SupplierPatchSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=180, required=False)
    contact_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True)
    gstin = serializers.CharField(max_length=20, required=False, allow_blank=True)
    pan_number = serializers.CharField(max_length=16, required=False, allow_blank=True)
    address = serializers.CharField(max_length=255, required=False, allow_blank=True)
    payment_terms_days = serializers.IntegerField(min_value=0, max_value=365, required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False)

    def validate_name(self, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise serializers.ValidationError("Supplier name must not be empty.")
        return clean

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("At least one supplier field must be provided.")
        return attrs


class ProcurementApprovalPolicySerializer(serializers.ModelSerializer):
    managed_by_administration = serializers.SerializerMethodField()
    hospital_id = serializers.UUIDField(read_only=True, allow_null=True)
    configured_by_id = serializers.UUIDField(read_only=True)
    approved_by_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = ProcurementApprovalPolicy
        fields = (
            "id",
            "hospital_id",
            "policy_code",
            "name",
            "max_requisition_amount",
            "max_po_amount",
            "require_maker_checker",
            "is_approved",
            "is_active",
            "managed_by_administration",
            "configured_by_id",
            "approved_by_id",
            "approved_at",
            "notes",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_managed_by_administration(self, obj) -> bool:
        return hasattr(obj, "departmentalapprovalversion")


class ProcurementApprovalPolicyCreateSerializer(serializers.Serializer):
    policy_code = serializers.CharField(max_length=40)
    name = serializers.CharField(max_length=160)
    max_requisition_amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True
    )
    max_po_amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True
    )
    require_maker_checker = serializers.BooleanField(required=False, default=True)
    is_active = serializers.BooleanField(required=False, default=True)
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

    def validate_policy_code(self, value: str) -> str:
        clean = value.strip().upper()
        if not clean:
            raise serializers.ValidationError("policy_code must not be empty.")
        return clean


class ProcurementApprovalPolicyUpdateSerializer(ProcurementApprovalPolicyCreateSerializer):
    policy_code = serializers.CharField(max_length=40, required=False)
    name = serializers.CharField(max_length=160, required=False)


class ApprovalDecisionSerializer(serializers.Serializer):
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class RejectDecisionSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255)


class PurchaseRequisitionLineInputSerializer(serializers.Serializer):
    inventory_item_id = serializers.UUIDField(required=False, allow_null=True)
    description = serializers.CharField(max_length=240, trim_whitespace=True)
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.001")
    )
    unit_of_measure = serializers.CharField(max_length=30, trim_whitespace=True)
    estimated_unit_price = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True
    )


class PurchaseRequisitionLineSerializer(serializers.ModelSerializer):
    inventory_item_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = PurchaseRequisitionLine
        fields = (
            "id",
            "inventory_item_id",
            "description",
            "quantity",
            "unit_of_measure",
            "estimated_unit_price",
        )
        read_only_fields = fields


class PurchaseRequisitionSerializer(serializers.ModelSerializer):
    department_id = serializers.UUIDField(read_only=True)
    requested_by_id = serializers.UUIDField(read_only=True)
    approved_by_id = serializers.UUIDField(read_only=True, allow_null=True)
    rejected_by_id = serializers.UUIDField(read_only=True, allow_null=True)
    lines = PurchaseRequisitionLineSerializer(many=True, read_only=True)

    class Meta:
        model = PurchaseRequisition
        fields = (
            "id",
            "requisition_number",
            "department_id",
            "requested_by_id",
            "needed_by",
            "justification",
            "status",
            "submitted_at",
            "approved_by_id",
            "approved_at",
            "rejected_by_id",
            "rejected_at",
            "cancelled_at",
            "decision_notes",
            "lines",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class PurchaseRequisitionCreateSerializer(serializers.Serializer):
    department_id = serializers.UUIDField()
    needed_by = serializers.DateField(required=False, allow_null=True)
    justification = serializers.CharField(required=False, allow_blank=True, default="")
    lines = PurchaseRequisitionLineInputSerializer(many=True, allow_empty=False)


class RequestForQuotationSerializer(serializers.ModelSerializer):
    requisition_number = serializers.CharField(source="requisition.requisition_number", read_only=True)
    invited_suppliers = serializers.SerializerMethodField()
    requisition_id = serializers.UUIDField(read_only=True)
    issued_by_id = serializers.UUIDField(read_only=True)
    invited_supplier_ids = serializers.SerializerMethodField()

    class Meta:
        model = RequestForQuotation
        fields = (
            "id",
            "rfq_number",
            "requisition_id",
            "requisition_number",
            "title",
            "invited_supplier_ids",
            "invited_suppliers",
            "status",
            "issued_by_id",
            "issued_at",
            "response_deadline",
            "closed_at",
            "notes",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_invited_suppliers(self, obj) -> list[dict]:
        return [{"id": str(s.id), "supplier_code": s.supplier_code, "name": s.name} for s in obj.invited_suppliers.all()]

    def get_invited_supplier_ids(self, obj: RequestForQuotation) -> list[str]:
        return [str(s.id) for s in obj.invited_suppliers.all()]


class RequestForQuotationCreateSerializer(serializers.Serializer):
    requisition_id = serializers.UUIDField()
    title = serializers.CharField(max_length=180)
    invited_supplier_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, default=list
    )
    response_deadline = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class QuotationLineInputSerializer(serializers.Serializer):
    requisition_line_id = serializers.UUIDField()
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.001")
    )
    unit_price = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00")
    )


class SupplierQuotationLineSerializer(serializers.ModelSerializer):
    requisition_line_id = serializers.UUIDField(read_only=True)
    description = serializers.CharField(source="requisition_line.description", read_only=True)

    class Meta:
        model = SupplierQuotationLine
        fields = ("id", "requisition_line_id", "description", "quantity", "unit_price")
        read_only_fields = fields


class SupplierQuotationSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    supplier_code = serializers.CharField(source="supplier.supplier_code", read_only=True)
    requisition_number = serializers.CharField(source="requisition.requisition_number", read_only=True)
    rfq_number = serializers.CharField(source="rfq.rfq_number", read_only=True, allow_null=True)
    rfq_id = serializers.UUIDField(read_only=True, allow_null=True)
    requisition_id = serializers.UUIDField(read_only=True)
    supplier_id = serializers.UUIDField(read_only=True)
    lines = SupplierQuotationLineSerializer(many=True, read_only=True)

    class Meta:
        model = SupplierQuotation
        fields = (
            "id",
            "rfq_id",
            "requisition_id",
            "supplier_id",
            "supplier_name",
            "supplier_code",
            "requisition_number",
            "rfq_number",
            "quotation_reference",
            "quoted_at",
            "valid_until",
            "is_selected",
            "notes",
            "lines",
            "created_at",
        )
        read_only_fields = fields


class SupplierQuotationCreateSerializer(serializers.Serializer):
    rfq_id = serializers.UUIDField(required=False, allow_null=True)
    requisition_id = serializers.UUIDField()
    supplier_id = serializers.UUIDField()
    quotation_reference = serializers.CharField(max_length=100, trim_whitespace=True)
    quoted_at = serializers.DateTimeField()
    valid_until = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    lines = QuotationLineInputSerializer(many=True, allow_empty=False)


class QuotationComparisonLineSerializer(serializers.Serializer):
    requisition_line_id = serializers.UUIDField()
    description = serializers.CharField()
    requested_quantity = serializers.CharField()
    unit_of_measure = serializers.CharField()
    quoted_quantity = serializers.CharField(allow_null=True)
    unit_price = serializers.CharField(allow_null=True)
    extended_amount = serializers.CharField(allow_null=True)


class QuotationComparisonEntrySerializer(serializers.Serializer):
    quotation_id = serializers.UUIDField()
    supplier_id = serializers.UUIDField()
    supplier_name = serializers.CharField()
    quotation_reference = serializers.CharField()
    quoted_at = serializers.DateTimeField()
    valid_until = serializers.DateField(allow_null=True)
    is_selected = serializers.BooleanField()
    quoted_total = serializers.CharField()
    lines = QuotationComparisonLineSerializer(many=True)


class QuotationComparisonSerializer(serializers.Serializer):
    requisition_id = serializers.UUIDField()
    comparison_basis = serializers.CharField()
    quotations = QuotationComparisonEntrySerializer(many=True)


class PurchaseOrderLineInputSerializer(serializers.Serializer):
    requisition_line_id = serializers.UUIDField(required=False, allow_null=True)
    inventory_item_id = serializers.UUIDField(required=False, allow_null=True)
    description = serializers.CharField(max_length=240, trim_whitespace=True)
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.001")
    )
    unit_of_measure = serializers.CharField(max_length=30, trim_whitespace=True)
    unit_price = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00")
    )


class PurchaseOrderLineSerializer(serializers.ModelSerializer):
    requisition_line_id = serializers.UUIDField(read_only=True, allow_null=True)
    inventory_item_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = PurchaseOrderLine
        fields = (
            "id",
            "requisition_line_id",
            "inventory_item_id",
            "description",
            "quantity",
            "unit_of_measure",
            "unit_price",
        )
        read_only_fields = fields


class PurchaseOrderSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    requisition_number = serializers.CharField(source="requisition.requisition_number", read_only=True, allow_null=True)
    quotation_reference = serializers.CharField(source="quotation.quotation_reference", read_only=True, allow_null=True)
    supplier_id = serializers.UUIDField(read_only=True)
    requisition_id = serializers.UUIDField(read_only=True, allow_null=True)
    quotation_id = serializers.UUIDField(read_only=True, allow_null=True)
    target_store_id = serializers.UUIDField(read_only=True, allow_null=True)
    created_by_id = serializers.UUIDField(read_only=True)
    approved_by_id = serializers.UUIDField(read_only=True, allow_null=True)
    rejected_by_id = serializers.UUIDField(read_only=True, allow_null=True)
    lines = PurchaseOrderLineSerializer(many=True, read_only=True)

    class Meta:
        model = PurchaseOrder
        fields = (
            "id",
            "po_number",
            "supplier_id",
            "supplier_name",
            "requisition_id",
            "requisition_number",
            "quotation_id",
            "quotation_reference",
            "target_store_id",
            "status",
            "receipt_status",
            "version",
            "created_by_id",
            "approved_by_id",
            "approved_at",
            "rejected_by_id",
            "rejected_at",
            "cancelled_at",
            "decision_notes",
            "lines",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class PurchaseOrderCreateSerializer(serializers.Serializer):
    supplier_id = serializers.UUIDField()
    requisition_id = serializers.UUIDField(required=False, allow_null=True)
    quotation_id = serializers.UUIDField(required=False, allow_null=True)
    target_store_id = serializers.UUIDField(required=False, allow_null=True)
    lines = PurchaseOrderLineInputSerializer(many=True, allow_empty=False)


class GoodsReceiptLineInputSerializer(serializers.Serializer):
    purchase_order_line_id = serializers.UUIDField()
    quantity_received = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.001")
    )
    batch_number = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    expiry_date = serializers.DateField(required=False, allow_null=True)


class GoodsReceiptLineSerializer(serializers.ModelSerializer):
    inventory_item_id = serializers.UUIDField(source="purchase_order_line.inventory_item_id", read_only=True, allow_null=True)
    purchase_order_line_id = serializers.UUIDField(read_only=True)
    inspected_by_id = serializers.UUIDField(read_only=True, allow_null=True)
    description = serializers.CharField(
        source="purchase_order_line.description", read_only=True
    )

    class Meta:
        model = GoodsReceiptLine
        fields = (
            "id",
            "purchase_order_line_id",
            "inventory_item_id",
            "description",
            "quantity_received",
            "accepted_quantity",
            "rejected_quantity",
            "quarantined_quantity",
            "batch_number",
            "expiry_date",
            "inspection_status",
            "inspection_note",
            "inspected_by_id",
            "inspected_at",
            "inventory_posted",
            "inventory_movement_number",
            "inventory_batch_id",
            "inventory_posted_at",
        )
        read_only_fields = fields


class GoodsReceiptSerializer(serializers.ModelSerializer):
    po_number = serializers.CharField(source="purchase_order.po_number", read_only=True)
    supplier_name = serializers.CharField(source="purchase_order.supplier.name", read_only=True)
    target_store_name = serializers.CharField(source="target_store.name", read_only=True, allow_null=True)
    purchase_order_id = serializers.UUIDField(read_only=True)
    target_store_id = serializers.UUIDField(read_only=True, allow_null=True)
    received_by_id = serializers.UUIDField(read_only=True)
    lines = GoodsReceiptLineSerializer(many=True, read_only=True)

    class Meta:
        model = GoodsReceipt
        fields = (
            "id",
            "grn_number",
            "purchase_order_id",
            "po_number",
            "supplier_name",
            "target_store_name",
            "target_store_id",
            "delivery_reference",
            "received_at",
            "received_by_id",
            "lines",
            "created_at",
        )
        read_only_fields = fields


class GoodsReceiptCreateSerializer(serializers.Serializer):
    purchase_order_id = serializers.UUIDField()
    target_store_id = serializers.UUIDField(required=False, allow_null=True)
    delivery_reference = serializers.CharField(max_length=100, required=False, allow_blank=True)
    received_at = serializers.DateTimeField()
    lines = GoodsReceiptLineInputSerializer(many=True, allow_empty=False)


class InspectionLineInputSerializer(serializers.Serializer):
    receipt_line_id = serializers.UUIDField()
    result = serializers.ChoiceField(
        choices=[
            ReceiptInspectionStatus.PASSED,
            ReceiptInspectionStatus.PARTIALLY_ACCEPTED,
            ReceiptInspectionStatus.QUARANTINED,
            ReceiptInspectionStatus.REJECTED,
        ]
    )
    accepted_quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.000"), required=False, allow_null=True
    )
    rejected_quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.000"), required=False, allow_null=True
    )
    quarantined_quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.000"), required=False, allow_null=True
    )
    batch_number = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    expiry_date = serializers.DateField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, default="")


class GoodsReceiptInspectionSerializer(serializers.Serializer):
    post_to_inventory = serializers.BooleanField(required=False, default=True)
    lines = InspectionLineInputSerializer(many=True, allow_empty=False)


class PurchaseReturnLineSerializer(serializers.ModelSerializer):
    description = serializers.CharField(source="goods_receipt_line.purchase_order_line.description", read_only=True)
    goods_receipt_line_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = PurchaseReturnLine
        fields = (
            "id",
            "goods_receipt_line_id",
            "description",
            "return_source",
            "quantity_returned",
            "unit_price",
            "reason",
            "inventory_reversed",
            "inventory_movement_number",
            "inventory_batch_id",
            "inventory_reversed_at",
        )
        read_only_fields = fields


class PurchaseReturnSerializer(serializers.ModelSerializer):
    grn_number = serializers.CharField(source="goods_receipt.grn_number", read_only=True)
    po_number = serializers.CharField(source="purchase_order.po_number", read_only=True)
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    goods_receipt_id = serializers.UUIDField(read_only=True)
    purchase_order_id = serializers.UUIDField(read_only=True)
    supplier_id = serializers.UUIDField(read_only=True)
    created_by_id = serializers.UUIDField(read_only=True)
    dispatched_by_id = serializers.UUIDField(read_only=True, allow_null=True)
    lines = PurchaseReturnLineSerializer(many=True, read_only=True)

    class Meta:
        model = PurchaseReturn
        fields = (
            "id",
            "return_number",
            "grn_number",
            "po_number",
            "supplier_name",
            "goods_receipt_id",
            "purchase_order_id",
            "supplier_id",
            "status",
            "reason",
            "dispatch_reference",
            "dispatched_at",
            "created_by_id",
            "dispatched_by_id",
            "lines",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class PurchaseReturnLineInputSerializer(serializers.Serializer):
    goods_receipt_line_id = serializers.UUIDField()
    return_source = serializers.ChoiceField(
        choices=ReturnConditionSource.choices,
        required=False,
        default=ReturnConditionSource.REJECTED,
    )
    quantity_returned = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.001")
    )
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class PurchaseReturnCreateSerializer(serializers.Serializer):
    goods_receipt_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=255)
    lines = PurchaseReturnLineInputSerializer(many=True, allow_empty=False)


class PurchaseReturnDispatchSerializer(serializers.Serializer):
    dispatch_reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")


class SupplierInvoiceLineInputSerializer(serializers.Serializer):
    purchase_order_line_id = serializers.UUIDField()
    invoiced_quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.001")
    )
    unit_price = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00")
    )


class SupplierInvoiceLineSerializer(serializers.ModelSerializer):
    purchase_order_line_id = serializers.UUIDField(read_only=True)
    description = serializers.CharField(source="purchase_order_line.description", read_only=True)

    class Meta:
        model = SupplierInvoiceLine
        fields = (
            "id",
            "purchase_order_line_id",
            "description",
            "invoiced_quantity",
            "unit_price",
        )
        read_only_fields = fields


class SupplierInvoiceSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    po_number = serializers.CharField(source="purchase_order.po_number", read_only=True)
    hospital_id = serializers.UUIDField(read_only=True, allow_null=True)
    supplier_id = serializers.UUIDField(read_only=True)
    purchase_order_id = serializers.UUIDField(read_only=True)
    recorded_by_id = serializers.UUIDField(read_only=True)
    lines = SupplierInvoiceLineSerializer(many=True, read_only=True)

    class Meta:
        model = SupplierInvoice
        fields = (
            "id",
            "hospital_id",
            "supplier_id",
            "supplier_name",
            "purchase_order_id",
            "po_number",
            "invoice_number",
            "invoice_date",
            "submitted_amount",
            "match_status",
            "matched_at",
            "ap_handoff_status",
            "recorded_by_id",
            "lines",
            "created_at",
        )
        read_only_fields = fields


class SupplierInvoiceCreateSerializer(serializers.Serializer):
    purchase_order_id = serializers.UUIDField()
    invoice_number = serializers.CharField(max_length=100, trim_whitespace=True)
    invoice_date = serializers.DateField()
    submitted_amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00")
    )
    lines = SupplierInvoiceLineInputSerializer(many=True, allow_empty=False)


class SupplierInvoiceMatchLineSerializer(serializers.Serializer):
    purchase_order_line_id = serializers.UUIDField()
    description = serializers.CharField()
    ordered_quantity = serializers.CharField()
    received_quantity = serializers.CharField()
    accepted_quantity = serializers.CharField()
    returned_accepted_quantity = serializers.CharField()
    net_accepted_quantity = serializers.CharField()
    invoiced_quantity = serializers.CharField()
    ordered_unit_price = serializers.CharField()
    invoiced_unit_price = serializers.CharField()
    line_variances = serializers.ListField(child=serializers.CharField())


class SupplierInvoiceMatchSerializer(serializers.Serializer):
    invoice_id = serializers.UUIDField()
    purchase_order_id = serializers.UUIDField()
    comparison_result = serializers.ChoiceField(choices=SupplierInvoiceMatchStatus.choices)
    variance_tolerance_applied = serializers.BooleanField()
    invoice_total = serializers.CharField()
    line_total = serializers.CharField()
    variances = serializers.ListField(child=serializers.CharField())
    lines = SupplierInvoiceMatchLineSerializer(many=True)
    posting_status = serializers.ChoiceField(choices=ApHandoffStatus.choices)


class AccountsPayableHandoffSerializer(serializers.ModelSerializer):
    hospital_id = serializers.UUIDField(read_only=True, allow_null=True)
    supplier_invoice_id = serializers.UUIDField(read_only=True)
    supplier_id = serializers.UUIDField(read_only=True)
    purchase_order_id = serializers.UUIDField(read_only=True)
    initiated_by_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = AccountsPayableHandoff
        fields = (
            "id",
            "handoff_number",
            "hospital_id",
            "supplier_invoice_id",
            "supplier_id",
            "purchase_order_id",
            "gross_invoice_amount",
            "return_credit_amount",
            "net_payable_amount",
            "status",
            "outbox_event_id",
            "initiated_by_id",
            "notes",
            "created_at",
        )
        read_only_fields = fields
