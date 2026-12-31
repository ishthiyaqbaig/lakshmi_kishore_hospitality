from rest_framework import serializers

from .models import (
    CssdInstrument,
    CssdInstrumentCategory,
    CssdInstrumentSet,
    CssdInstrumentSetItem,
    CssdRecall,
    CssdReceipt,
    CssdReturn,
    CycleStatus,
    DecontaminationStatus,
    DecontaminationWorkOrder,
    IndicatorResult,
    RecallStatus,
    SetAssemblyPackage,
    SterileDistribution,
    SterilizationBatch,
    SterilizationEquipment,
    SterilizationMethod,
)


class CssdInstrumentCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = CssdInstrumentCategory
        fields = ["id", "code", "name", "description", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]


class CssdInstrumentSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)

    class Meta:
        model = CssdInstrument
        fields = [
            "id",
            "instrument_code",
            "name",
            "category",
            "category_name",
            "manufacturer",
            "model_number",
            "serial_number",
            "processing_status",
            "current_location",
            "description",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]


class CssdInstrumentUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = CssdInstrument
        fields = [
            "name",
            "category",
            "manufacturer",
            "model_number",
            "serial_number",
            "processing_status",
            "current_location",
            "description",
            "is_active",
        ]
        extra_kwargs = {f: {"required": False} for f in fields}


class CssdInstrumentSetItemSerializer(serializers.ModelSerializer):
    instrument_code = serializers.CharField(source="instrument.instrument_code", read_only=True)
    instrument_name = serializers.CharField(source="instrument.name", read_only=True)

    class Meta:
        model = CssdInstrumentSetItem
        fields = [
            "id",
            "instrument",
            "instrument_code",
            "instrument_name",
            "required_quantity",
            "is_mandatory",
        ]
        read_only_fields = ["id"]


class CssdInstrumentSetSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    items = CssdInstrumentSetItemSerializer(many=True, required=False)

    class Meta:
        model = CssdInstrumentSet
        fields = [
            "id",
            "set_code",
            "name",
            "category",
            "category_name",
            "default_sterilization_method",
            "description",
            "items",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]


class CssdInstrumentSetUpdateSerializer(serializers.ModelSerializer):
    items = CssdInstrumentSetItemSerializer(many=True, required=False)

    class Meta:
        model = CssdInstrumentSet
        fields = [
            "name",
            "category",
            "default_sterilization_method",
            "description",
            "items",
            "is_active",
        ]
        extra_kwargs = {f: {"required": False} for f in fields}


class SterilizationEquipmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = SterilizationEquipment
        fields = [
            "id",
            "equipment_code",
            "name",
            "sterilization_method",
            "manufacturer",
            "model_number",
            "serial_number",
            "operational_status",
            "last_validated_at",
            "next_validation_date",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]


class SterilizationEquipmentUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = SterilizationEquipment
        fields = [
            "name",
            "sterilization_method",
            "manufacturer",
            "model_number",
            "serial_number",
            "operational_status",
            "last_validated_at",
            "next_validation_date",
            "is_active",
        ]
        extra_kwargs = {f: {"required": False} for f in fields}


class CssdReceiptSerializer(serializers.ModelSerializer):
    source_department_name = serializers.CharField(
        source="source_department.name", read_only=True
    )
    instrument_set_name = serializers.CharField(
        source="instrument_set.name", read_only=True, default=None
    )
    instrument_name = serializers.CharField(
        source="instrument.name", read_only=True, default=None
    )

    class Meta:
        model = CssdReceipt
        fields = [
            "id",
            "receipt_code",
            "source_department",
            "source_department_name",
            "source_location",
            "source_event_id",
            "sending_employee",
            "receiving_employee",
            "received_at",
            "instrument_set",
            "instrument_set_name",
            "instrument",
            "instrument_name",
            "expected_quantity",
            "received_quantity",
            "condition_on_receipt",
            "container_reference",
            "remarks",
            "status",
            "created_at",
        ]
        read_only_fields = ["id", "receipt_code", "status", "created_at"]
        validators = []
        extra_kwargs = {
            "source_event_id": {"validators": []},
        }


class DecontaminationWorkOrderSerializer(serializers.ModelSerializer):
    receipt_code = serializers.CharField(source="receipt.receipt_code", read_only=True)
    instrument_set = serializers.UUIDField(source="receipt.instrument_set_id", read_only=True)
    instrument_set_name = serializers.CharField(
        source="receipt.instrument_set.name", read_only=True, default=None
    )
    assigned_employee_name = serializers.CharField(
        source="assigned_employee.full_name", read_only=True, default=None
    )

    class Meta:
        model = DecontaminationWorkOrder
        fields = [
            "id",
            "order_code",
            "receipt",
            "receipt_code",
            "instrument_set",
            "instrument_set_name",
            "workstation",
            "cleaning_method",
            "assigned_employee",
            "assigned_employee_name",
            "started_at",
            "completed_at",
            "status",
            "inspection_notes",
            "rejection_reason",
            "created_at",
        ]


class DecontaminationAdvanceSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=DecontaminationStatus.choices)
    assigned_employee = serializers.UUIDField(required=False, allow_null=True)
    workstation = serializers.CharField(required=False, allow_blank=True, max_length=80)
    cleaning_method = serializers.CharField(required=False, allow_blank=True, max_length=120)
    inspection_notes = serializers.CharField(required=False, allow_blank=True, default="")
    rejection_reason = serializers.CharField(required=False, allow_blank=True, default="")


class SetAssemblyPackageSerializer(serializers.ModelSerializer):
    instrument_set_name = serializers.CharField(source="instrument_set.name", read_only=True)
    latest_batch_id = serializers.SerializerMethodField()
    latest_batch_code = serializers.SerializerMethodField()
    verified_item_ids = serializers.ListField(
        child=serializers.UUIDField(), write_only=True, required=False
    )
    allow_incomplete_exception = serializers.BooleanField(
        write_only=True, required=False, default=False
    )

    class Meta:
        model = SetAssemblyPackage
        fields = [
            "id",
            "package_code",
            "decontamination_order",
            "instrument_set",
            "instrument_set_name",
            "set_composition_snapshot",
            "assembled_by",
            "inspected_by",
            "packaged_by",
            "packaging_type",
            "indicator_strip_code",
            "assembly_status",
            "missing_items_notes",
            "packaged_at",
            "expiry_date",
            "latest_batch_id",
            "latest_batch_code",
            "verified_item_ids",
            "allow_incomplete_exception",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "package_code",
            "set_composition_snapshot",
            "assembly_status",
            "latest_batch_id",
            "latest_batch_code",
            "created_at",
        ]

    def _get_latest_batch(self, obj):
        return obj.sterilization_batches.order_by("-created_at").first()

    def get_latest_batch_id(self, obj) -> str | None:
        batch = self._get_latest_batch(obj)
        return str(batch.id) if batch else None

    def get_latest_batch_code(self, obj) -> str | None:
        batch = self._get_latest_batch(obj)
        return batch.batch_code if batch else None


class SterilizationBatchSerializer(serializers.ModelSerializer):
    equipment_name = serializers.CharField(source="equipment.name", read_only=True)
    operator_name = serializers.CharField(
        source="operator.full_name", read_only=True, default=None
    )
    package_codes = serializers.SerializerMethodField()

    class Meta:
        model = SterilizationBatch
        fields = [
            "id",
            "batch_code",
            "equipment",
            "equipment_name",
            "sterilization_method",
            "operator",
            "operator_name",
            "package_codes",
            "started_at",
            "completed_at",
            "cycle_status",
            "physical_params_ok",
            "chemical_indicator_result",
            "biological_indicator_result",
            "monitoring_notes",
            "released_by_id",
            "released_at",
            "release_remarks",
            "rejection_reason",
            "created_at",
        ]

    def get_package_codes(self, obj) -> list[str]:
        return list(obj.packages.values_list("package_code", flat=True))


class SterilizationBatchCreateSerializer(serializers.Serializer):
    equipment = serializers.UUIDField()
    sterilization_method = serializers.ChoiceField(choices=SterilizationMethod.choices)
    package_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False)
    operator = serializers.UUIDField(required=False, allow_null=True)


class SterilizationCycleAdvanceSerializer(serializers.Serializer):
    cycle_status = serializers.ChoiceField(choices=CycleStatus.choices)
    physical_params_ok = serializers.BooleanField(required=False)
    chemical_indicator_result = serializers.ChoiceField(
        choices=IndicatorResult.choices, required=False
    )
    biological_indicator_result = serializers.ChoiceField(
        choices=IndicatorResult.choices, required=False
    )
    monitoring_notes = serializers.CharField(required=False, allow_blank=True, default="")


class BatchReleaseSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=CycleStatus.choices)
    remarks = serializers.CharField(required=False, allow_blank=True, default="")
    rejection_reason = serializers.CharField(required=False, allow_blank=True, default="")


class SterileDistributionSerializer(serializers.ModelSerializer):
    package_code = serializers.CharField(source="package.package_code", read_only=True)
    batch_code = serializers.CharField(source="batch.batch_code", read_only=True)
    destination_department_name = serializers.CharField(
        source="destination_department.name", read_only=True
    )
    issued_by_name = serializers.CharField(source="issued_by.full_name", read_only=True, default=None)
    received_by_name = serializers.CharField(
        source="received_by.full_name", read_only=True, default=None
    )

    class Meta:
        model = SterileDistribution
        fields = [
            "id",
            "distribution_code",
            "package",
            "package_code",
            "batch",
            "batch_code",
            "destination_department",
            "destination_department_name",
            "destination_location",
            "issued_by",
            "issued_by_name",
            "received_by",
            "received_by_name",
            "issued_at",
            "acknowledged_at",
            "remarks",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "distribution_code",
            "received_by",
            "acknowledged_at",
            "created_at",
        ]


class SterileDistributionAcknowledgeSerializer(serializers.Serializer):
    received_by = serializers.UUIDField(required=False, allow_null=True)
    remarks = serializers.CharField(required=False, allow_blank=True, default="")


class CssdReturnSerializer(serializers.ModelSerializer):
    package_code = serializers.CharField(source="package.package_code", read_only=True)
    returning_department_name = serializers.CharField(
        source="returning_department.name", read_only=True
    )

    class Meta:
        model = CssdReturn
        fields = [
            "id",
            "return_code",
            "package",
            "package_code",
            "returning_department",
            "returning_department_name",
            "return_condition",
            "reason",
            "returned_at",
            "reprocessing_triggered",
            "created_at",
        ]
        read_only_fields = ["id", "return_code", "created_at"]


class CssdRecallSerializer(serializers.ModelSerializer):
    batch_code = serializers.CharField(source="batch.batch_code", read_only=True)

    class Meta:
        model = CssdRecall
        fields = [
            "id",
            "recall_code",
            "batch",
            "batch_code",
            "reason",
            "initiated_by_id",
            "initiated_at",
            "status",
            "affected_departments",
            "disposition_notes",
            "created_at",
        ]


class CssdRecallCreateSerializer(serializers.Serializer):
    batch = serializers.UUIDField()
    reason = serializers.CharField()


class CssdRecallAdvanceSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=RecallStatus.choices)
    disposition_notes = serializers.CharField(required=False, allow_blank=True, default="")
