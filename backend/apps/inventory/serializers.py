from decimal import Decimal

from rest_framework import serializers

from .models import (
    AdjustmentType,
    DepartmentIssueRequest,
    InventoryCategory,
    InventoryItem,
    IssueRequestPriority,
    PhysicalVerificationCount,
    PhysicalVerificationLine,
    ReturnDisposition,
    ReturnSource,
    StockAdjustmentRequest,
    StockBatch,
    StockMovement,
    StockReservation,
    StockReturn,
    StockTransfer,
    StockTransferDiscrepancy,
    StockTransferReceipt,
    Store,
    StoreUserAssignment,
    TransferDiscrepancyResolution,
)

MIN_POSITIVE_QTY = Decimal("0.001")


class InventoryCategorySerializer(serializers.ModelSerializer):
    hospital_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = InventoryCategory
        fields = [
            "id",
            "hospital_id",
            "code",
            "name",
            "description",
            "default_is_batch_tracked",
            "default_is_expiry_tracked",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class InventoryCategoryCreateSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=40)
    name = serializers.CharField(max_length=120)
    description = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    default_is_batch_tracked = serializers.BooleanField(required=False, default=True)
    default_is_expiry_tracked = serializers.BooleanField(required=False, default=True)
    is_active = serializers.BooleanField(required=False, default=True)

    def validate_code(self, value: str) -> str:
        clean = value.strip().upper()
        if not clean:
            raise serializers.ValidationError("code must be non-empty.")
        return clean

    def validate_name(self, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise serializers.ValidationError("name must be non-empty.")
        return clean


class InventoryCategoryPatchSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120, required=False)
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    default_is_batch_tracked = serializers.BooleanField(required=False)
    default_is_expiry_tracked = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)

    def validate_name(self, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise serializers.ValidationError("name must be non-empty.")
        return clean

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("At least one category field must be provided.")
        return attrs


class StoreSerializer(serializers.ModelSerializer):
    hospital_id = serializers.UUIDField(read_only=True)
    department_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = Store
        fields = [
            "id",
            "hospital_id",
            "department_id",
            "store_code",
            "name",
            "location_description",
            "store_type",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "hospital_id", "department_id", "created_at", "updated_at"]


class StoreCreateSerializer(serializers.ModelSerializer):
    department_id = serializers.UUIDField(required=False, allow_null=True)

    class Meta:
        model = Store
        fields = [
            "store_code",
            "name",
            "location_description",
            "store_type",
            "department_id",
            "is_active",
        ]
        extra_kwargs = {"is_active": {"required": False}}

    def validate_store_code(self, value: str) -> str:
        value = value.strip().upper()
        if not value:
            raise serializers.ValidationError("store_code must be non-empty.")
        return value

    def validate_name(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("name must be non-empty.")
        return value

    def validate_location_description(self, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class StorePatchSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120, required=False)
    location_description = serializers.CharField(
        max_length=200, allow_blank=True, allow_null=True, required=False
    )
    store_type = serializers.ChoiceField(
        choices=Store._meta.get_field("store_type").choices, required=False
    )
    department_id = serializers.UUIDField(required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False)

    def validate_name(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("name must be non-empty.")
        return value

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("At least one store field must be provided.")
        return attrs

    def validate_location_description(self, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class StoreUserAssignmentSerializer(serializers.ModelSerializer):
    store_id = serializers.UUIDField(read_only=True)
    store_code = serializers.CharField(source="store.store_code", read_only=True)
    user_id = serializers.UUIDField(read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)
    assigned_by_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = StoreUserAssignment
        fields = [
            "id",
            "store_id",
            "store_code",
            "user_id",
            "username",
            "can_view",
            "can_transact",
            "can_approve_adjustment",
            "assigned_by_id",
            "assigned_at",
            "revoked_at",
            "is_active",
            "notes",
        ]
        read_only_fields = fields


class StoreUserAssignmentCreateSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    can_view = serializers.BooleanField(required=False, default=True)
    can_transact = serializers.BooleanField(required=False, default=True)
    can_approve_adjustment = serializers.BooleanField(required=False, default=False)
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class InventoryItemSerializer(serializers.ModelSerializer):
    category_ref_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = InventoryItem
        fields = [
            "id",
            "item_code",
            "item_name",
            "category",
            "category_ref_id",
            "unit_of_measure",
            "reorder_level",
            "maximum_level",
            "fefo_enabled",
            "is_batch_tracked",
            "is_expiry_tracked",
            "is_active",
        ]
        read_only_fields = ["id"]


class InventoryItemCreateSerializer(serializers.ModelSerializer):
    reorder_level = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0")
    )
    maximum_level = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0"), required=False, allow_null=True
    )
    category_ref_id = serializers.UUIDField(required=False, allow_null=True)

    class Meta:
        model = InventoryItem
        fields = [
            "item_code",
            "item_name",
            "category",
            "category_ref_id",
            "unit_of_measure",
            "reorder_level",
            "maximum_level",
            "fefo_enabled",
            "is_batch_tracked",
            "is_expiry_tracked",
            "is_active",
        ]
        extra_kwargs = {
            "is_batch_tracked": {"required": False},
            "is_expiry_tracked": {"required": False},
            "fefo_enabled": {"required": False},
            "is_active": {"required": False},
        }

    def validate_item_code(self, value: str) -> str:
        value = value.strip().upper()
        if not value:
            raise serializers.ValidationError("item_code must be non-empty.")
        return value

    def validate_item_name(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("item_name must be non-empty.")
        return value

    def validate_category(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("category must be non-empty.")
        return value

    def validate_unit_of_measure(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("unit_of_measure must be non-empty.")
        return value

    def validate(self, attrs):
        max_lvl = attrs.get("maximum_level")
        reorder_lvl = attrs.get("reorder_level")
        if max_lvl is not None and reorder_lvl is not None and max_lvl < reorder_lvl:
            raise serializers.ValidationError({"maximum_level": "maximum_level must be >= reorder_level."})
        return attrs


class InventoryItemPatchSerializer(serializers.Serializer):
    item_name = serializers.CharField(max_length=180, required=False)
    category = serializers.CharField(max_length=60, required=False)
    category_ref_id = serializers.UUIDField(required=False, allow_null=True)
    unit_of_measure = serializers.CharField(max_length=30, required=False)
    reorder_level = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0"), required=False
    )
    maximum_level = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0"), required=False, allow_null=True
    )
    fefo_enabled = serializers.BooleanField(required=False)
    is_batch_tracked = serializers.BooleanField(required=False)
    is_expiry_tracked = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)

    def validate_item_name(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("item_name must be non-empty.")
        return value

    def validate_category(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("category must be non-empty.")
        return value

    def validate_unit_of_measure(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("unit_of_measure must be non-empty.")
        return value

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("At least one item field must be provided.")
        return attrs


class StockBatchSerializer(serializers.ModelSerializer):
    inventory_item_id = serializers.UUIDField(read_only=True)
    store_id = serializers.UUIDField(read_only=True)
    item_code = serializers.CharField(source="inventory_item.item_code", read_only=True)
    item_name = serializers.CharField(source="inventory_item.item_name", read_only=True)
    store_code = serializers.CharField(source="store.store_code", read_only=True)
    store_name = serializers.CharField(source="store.name", read_only=True)
    available_quantity = serializers.SerializerMethodField()

    class Meta:
        model = StockBatch
        fields = [
            "id",
            "inventory_item_id",
            "item_code",
            "item_name",
            "store_id",
            "store_code",
            "store_name",
            "batch_number",
            "received_at",
            "expiry_date",
            "unit_cost",
            "quantity_on_hand",
            "reserved_quantity",
            "available_quantity",
            "status",
            "vendor_reference",
            "grn_reference",
            "quarantine_reason",
            "disposed_reason",
        ]
        read_only_fields = fields

    def get_available_quantity(self, obj: StockBatch) -> str:
        return format(obj.available_quantity, "f")


class StockMovementSerializer(serializers.ModelSerializer):
    hospital_id = serializers.UUIDField(read_only=True)
    store_id = serializers.UUIDField(read_only=True)
    counterparty_store_id = serializers.UUIDField(read_only=True)
    inventory_item_id = serializers.UUIDField(read_only=True)
    stock_batch_id = serializers.UUIDField(read_only=True)
    performed_by_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = StockMovement
        fields = [
            "id",
            "movement_number",
            "hospital_id",
            "store_id",
            "counterparty_store_id",
            "inventory_item_id",
            "stock_batch_id",
            "movement_type",
            "quantity_delta",
            "reserved_delta",
            "quantity_on_hand_after",
            "reserved_quantity_after",
            "unit_cost",
            "total_value",
            "source_module",
            "reference_type",
            "reference_id",
            "reference_number",
            "reason",
            "performed_by_id",
            "correlation_id",
            "occurred_at",
            "created_at",
        ]
        read_only_fields = fields


class StockReceiptCreateSerializer(serializers.Serializer):
    store_id = serializers.UUIDField()
    inventory_item_id = serializers.UUIDField()
    batch_number = serializers.CharField(max_length=80, required=False, allow_blank=True, allow_null=True)
    received_at = serializers.DateTimeField(required=False)
    expiry_date = serializers.DateField(required=False, allow_null=True)
    unit_cost = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.00"))
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=MIN_POSITIVE_QTY)
    vendor_reference = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    grn_reference = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    reference_number = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class StockReservationSerializer(serializers.ModelSerializer):
    store_id = serializers.UUIDField(read_only=True)
    inventory_item_id = serializers.UUIDField(read_only=True)
    stock_batch_id = serializers.UUIDField(read_only=True)
    department_id = serializers.UUIDField(read_only=True)
    reserved_by_id = serializers.UUIDField(read_only=True)
    remaining_quantity = serializers.SerializerMethodField()

    class Meta:
        model = StockReservation
        fields = [
            "id",
            "reservation_number",
            "store_id",
            "inventory_item_id",
            "stock_batch_id",
            "department_id",
            "source_module",
            "reference_type",
            "reference_id",
            "reference_number",
            "reserved_quantity",
            "fulfilled_quantity",
            "released_quantity",
            "remaining_quantity",
            "status",
            "expires_at",
            "reserved_by_id",
            "released_at",
            "notes",
            "created_at",
        ]
        read_only_fields = fields

    def get_remaining_quantity(self, obj: StockReservation) -> str:
        return format(obj.remaining_quantity, "f")


class StockReservationCreateSerializer(serializers.Serializer):
    store_id = serializers.UUIDField()
    inventory_item_id = serializers.UUIDField()
    stock_batch_id = serializers.UUIDField(required=False, allow_null=True)
    department_id = serializers.UUIDField(required=False, allow_null=True)
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=MIN_POSITIVE_QTY)
    source_module = serializers.CharField(max_length=24, required=False, default="FR-INV")
    reference_type = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    reference_id = serializers.UUIDField(required=False, allow_null=True)
    reference_number = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    expires_at = serializers.DateTimeField(required=False, allow_null=True)
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class StockReservationReleaseSerializer(serializers.Serializer):
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=MIN_POSITIVE_QTY, required=False, allow_null=True
    )
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class DepartmentIssueRequestSerializer(serializers.ModelSerializer):
    store_id = serializers.UUIDField(read_only=True)
    requesting_department_id = serializers.UUIDField(read_only=True)
    inventory_item_id = serializers.UUIDField(read_only=True)
    requested_by_id = serializers.UUIDField(read_only=True)
    reviewed_by_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = DepartmentIssueRequest
        fields = [
            "id",
            "request_number",
            "store_id",
            "requesting_department_id",
            "inventory_item_id",
            "requested_quantity",
            "issued_quantity",
            "priority",
            "status",
            "justification",
            "requested_by_id",
            "reviewed_by_id",
            "reviewed_at",
            "rejection_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class DepartmentIssueRequestCreateSerializer(serializers.Serializer):
    store_id = serializers.UUIDField()
    requesting_department_id = serializers.UUIDField()
    inventory_item_id = serializers.UUIDField()
    requested_quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=MIN_POSITIVE_QTY)
    priority = serializers.ChoiceField(choices=IssueRequestPriority.choices, required=False, default=IssueRequestPriority.NORMAL)
    justification = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class DepartmentIssueRequestRejectSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255)


class DepartmentIssueRequestApproveSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class DepartmentIssueRequestCancelSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class StockIssueConsumeSerializer(serializers.Serializer):
    store_id = serializers.UUIDField()
    inventory_item_id = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=MIN_POSITIVE_QTY)
    stock_batch_id = serializers.UUIDField(required=False, allow_null=True)
    reservation_id = serializers.UUIDField(required=False, allow_null=True)
    issue_request_id = serializers.UUIDField(required=False, allow_null=True)
    source_module = serializers.CharField(max_length=24, required=False, default="FR-INV")
    reference_type = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    reference_id = serializers.UUIDField(required=False, allow_null=True)
    reference_number = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class StockTransferSerializer(serializers.ModelSerializer):
    source_store_id = serializers.UUIDField(read_only=True)
    destination_store_id = serializers.UUIDField(read_only=True)
    inventory_item_id = serializers.UUIDField(read_only=True)
    source_batch_id = serializers.UUIDField(read_only=True)
    destination_batch_id = serializers.UUIDField(read_only=True)
    performed_by_id = serializers.UUIDField(read_only=True)
    received_by_id = serializers.UUIDField(read_only=True)
    outstanding_quantity = serializers.DecimalField(max_digits=12, decimal_places=3, read_only=True)

    class Meta:
        model = StockTransfer
        fields = [
            "id",
            "transfer_number",
            "source_store_id",
            "destination_store_id",
            "inventory_item_id",
            "source_batch_id",
            "destination_batch_id",
            "quantity",
            "unit_cost",
            "performed_by_id",
            "notes",
            "status", "received_quantity", "outstanding_quantity", "received_by_id", "received_at",
            "created_at",
        ]
        read_only_fields = fields


class StockTransferCreateSerializer(serializers.Serializer):
    source_store_id = serializers.UUIDField()
    destination_store_id = serializers.UUIDField()
    inventory_item_id = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=MIN_POSITIVE_QTY)
    stock_batch_id = serializers.UUIDField(required=False, allow_null=True)
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class StockTransferReceiptSerializer(serializers.ModelSerializer):
    transfer_id = serializers.UUIDField(read_only=True)
    received_by_id = serializers.UUIDField(read_only=True)
    class Meta:
        model = StockTransferReceipt
        fields = ["id", "transfer_id", "accepted_quantity", "damaged_quantity", "missing_quantity", "received_by_id", "notes", "created_at"]
        read_only_fields = fields


class StockTransferReceiveSerializer(serializers.Serializer):
    accepted_quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal("0.000"), required=False, default=Decimal("0.000"))
    damaged_quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal("0.000"), required=False, default=Decimal("0.000"))
    missing_quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal("0.000"), required=False, default=Decimal("0.000"))
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if attrs["accepted_quantity"] + attrs["damaged_quantity"] + attrs["missing_quantity"] <= Decimal("0.000"):
            raise serializers.ValidationError("At least one receipt quantity is required.")
        return attrs


class StockTransferDiscrepancySerializer(serializers.ModelSerializer):
    transfer_id = serializers.UUIDField(read_only=True)
    receipt_id = serializers.UUIDField(read_only=True)
    resolved_by_id = serializers.UUIDField(read_only=True)
    class Meta:
        model = StockTransferDiscrepancy
        fields = ["id", "transfer_id", "receipt_id", "kind", "quantity", "status", "resolution", "investigation_reference", "resolved_by_id", "resolved_at", "created_at"]
        read_only_fields = fields


class StockTransferDiscrepancyResolveSerializer(serializers.Serializer):
    resolution = serializers.ChoiceField(choices=TransferDiscrepancyResolution.choices)
    investigation_reference = serializers.CharField(max_length=120)
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class StockReturnSerializer(serializers.ModelSerializer):
    store_id = serializers.UUIDField(read_only=True)
    inventory_item_id = serializers.UUIDField(read_only=True)
    stock_batch_id = serializers.UUIDField(read_only=True)
    department_id = serializers.UUIDField(read_only=True)
    original_movement_id = serializers.UUIDField(read_only=True)
    returned_by_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = StockReturn
        fields = [
            "id",
            "return_number",
            "store_id",
            "inventory_item_id",
            "stock_batch_id",
            "return_source",
            "department_id",
            "disposition",
            "quantity",
            "unit_cost",
            "reference_number",
            "reason",
            "original_movement_id",
            "returned_by_id",
            "created_at",
        ]
        read_only_fields = fields


class StockReturnCreateSerializer(serializers.Serializer):
    store_id = serializers.UUIDField()
    stock_batch_id = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=MIN_POSITIVE_QTY)
    return_source = serializers.ChoiceField(
        choices=ReturnSource.choices, required=False, default=ReturnSource.DEPARTMENT
    )
    department_id = serializers.UUIDField(required=False, allow_null=True)
    disposition = serializers.ChoiceField(
        choices=ReturnDisposition.choices, required=False, default=ReturnDisposition.RESTOCK
    )
    original_movement_id = serializers.UUIDField(required=False, allow_null=True)
    reference_number = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class BatchLifecycleActionSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class PhysicalVerificationLineSerializer(serializers.ModelSerializer):
    inventory_item_id = serializers.UUIDField(read_only=True)
    stock_batch_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = PhysicalVerificationLine
        fields = [
            "id",
            "inventory_item_id",
            "stock_batch_id",
            "system_quantity",
            "counted_quantity",
            "variance_quantity",
            "remarks",
            "recount_quantity", "recount_remarks",
            "intervening_movement_quantity", "expected_quantity",
        ]
        read_only_fields = fields


class PhysicalVerificationCountSerializer(serializers.ModelSerializer):
    store_id = serializers.UUIDField(read_only=True)
    counted_by_id = serializers.UUIDField(read_only=True)
    assigned_to_id = serializers.UUIDField(read_only=True)
    reviewed_by_id = serializers.UUIDField(read_only=True)
    lines = PhysicalVerificationLineSerializer(many=True, read_only=True)

    class Meta:
        model = PhysicalVerificationCount
        fields = [
            "id",
            "verification_number",
            "store_id",
            "status",
            "counted_by_id",
            "verification_type", "scheduled_for", "baseline_at", "assigned_to_id", "reviewed_by_id", "reviewed_at", "recount_requested_at", "recount_reason",
            "submitted_at",
            "completed_at",
            "notes",
            "lines",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class PhysicalVerificationLineInputSerializer(serializers.Serializer):
    stock_batch_id = serializers.UUIDField()
    counted_quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal("0.000"))
    remarks = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class PhysicalVerificationCreateSerializer(serializers.Serializer):
    store_id = serializers.UUIDField()
    verification_type = serializers.ChoiceField(choices=[("scheduled", "Scheduled"), ("ad_hoc", "Ad hoc")], required=False, default="ad_hoc")
    scheduled_for = serializers.DateTimeField(required=False, allow_null=True)
    counted_by_id = serializers.UUIDField(required=False, allow_null=True)
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    submit_immediately = serializers.BooleanField(required=False, default=True)
    lines = PhysicalVerificationLineInputSerializer(many=True, min_length=1)


class PhysicalVerificationRecountSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    lines = PhysicalVerificationLineInputSerializer(many=True, required=False)


class PhysicalVerificationReviewSerializer(serializers.Serializer):
    approve = serializers.BooleanField()
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class StockAdjustmentRequestSerializer(serializers.ModelSerializer):
    store_id = serializers.UUIDField(read_only=True)
    inventory_item_id = serializers.UUIDField(read_only=True)
    stock_batch_id = serializers.UUIDField(read_only=True)
    verification_id = serializers.UUIDField(read_only=True)
    requested_by_id = serializers.UUIDField(read_only=True)
    approved_by_id = serializers.UUIDField(read_only=True)
    applied_movement_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = StockAdjustmentRequest
        fields = [
            "id",
            "adjustment_number",
            "store_id",
            "inventory_item_id",
            "stock_batch_id",
            "verification_id",
            "adjustment_type",
            "quantity_delta",
            "reason",
            "status",
            "requested_by_id",
            "approved_by_id",
            "decided_at",
            "decision_notes",
            "applied_movement_id",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class StockAdjustmentCreateSerializer(serializers.Serializer):
    store_id = serializers.UUIDField()
    stock_batch_id = serializers.UUIDField()
    verification_id = serializers.UUIDField(required=False, allow_null=True)
    adjustment_type = serializers.ChoiceField(choices=AdjustmentType.choices)
    quantity_delta = serializers.DecimalField(max_digits=12, decimal_places=3)
    reason = serializers.CharField(max_length=255)


class StockAdjustmentDecisionSerializer(serializers.Serializer):
    decision_notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
