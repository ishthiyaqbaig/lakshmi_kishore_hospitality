from decimal import Decimal, InvalidOperation

from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.administration.models import Tariff

from .models import (
    LabOrder,
    LabOrderItem,
    LabReport,
    LabReportApproval,
    LabReportVersion,
    LabResult,
    LabResultApproval,
    LabResultRevision,
    LabSample,
    LabSampleEvent,
    LabTest,
    LabTestCategory,
    LabTestPackage,
)


class LabTariffOptionSerializer(serializers.Serializer):
    payer_category = serializers.CharField()
    unit_price = serializers.CharField()


class LabTestPackageItemSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    test_code = serializers.CharField()
    test_name = serializers.CharField()


class LabTestCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = LabTestCategory
        fields = ["id", "code", "name", "description", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        validators = []

    def validate(self, attrs):
        hospital_id = self.context.get("hospital_id")
        code = attrs.get("code", getattr(self.instance, "code", None))
        queryset = LabTestCategory.objects.filter(hospital_id=hospital_id, code=code)
        if self.instance:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError({"code": "This category code is already used in the hospital."})
        return attrs


class LabTestSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    service_code = serializers.CharField(source="service.service_code", read_only=True)
    service_name = serializers.CharField(source="service.name", read_only=True)
    tariff_options = serializers.SerializerMethodField()

    class Meta:
        model = LabTest
        fields = [
            "id", "category", "category_name", "service", "service_code", "service_name", "tariff_options", "test_code", "test_name",
            "description", "sample_type", "container_requirement", "preparation_instructions",
            "processing_instructions", "unit", "result_type", "result_options", "reference_range", "is_critical_capable",
            "turnaround_minutes", "samples_required", "is_active", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "category_name", "service_code", "created_at", "updated_at"]
        validators = []

    @extend_schema_field(LabTariffOptionSerializer(many=True))
    def get_tariff_options(self, obj):
        now = timezone.now()
        tariffs = Tariff.objects.filter(service=obj.service, effective_from__lte=now).filter(Q(effective_to__isnull=True) | Q(effective_to__gt=now)).order_by("payer_category")
        return [{"payer_category": tariff.payer_category, "unit_price": str(tariff.unit_price)} for tariff in tariffs]

    def validate(self, attrs):
        hospital_id = self.context.get("hospital_id")
        category = attrs.get("category", getattr(self.instance, "category", None))
        service = attrs.get("service", getattr(self.instance, "service", None))
        if category and hospital_id and category.hospital_id != hospital_id:
            raise serializers.ValidationError({"category": "Category belongs to another hospital."})
        if category and not category.is_active:
            raise serializers.ValidationError({"category": "An inactive category cannot be assigned to a new or active test."})
        if service and service.department_id and hospital_id and service.department.hospital_id != hospital_id:
            raise serializers.ValidationError({"service": "Billing service belongs to another hospital."})
        if service and not service.is_active:
            raise serializers.ValidationError({"service": "An inactive billing service cannot be assigned to a test."})
        test_code = attrs.get("test_code", getattr(self.instance, "test_code", None))
        if hospital_id and test_code:
            duplicate = LabTest.objects.filter(hospital_id=hospital_id, test_code=test_code)
            if self.instance:
                duplicate = duplicate.exclude(pk=self.instance.pk)
            if duplicate.exists():
                raise serializers.ValidationError({"test_code": "This test code is already used in the hospital."})
        result_type = attrs.get("result_type", getattr(self.instance, "result_type", "numeric"))
        result_options = attrs.get("result_options", getattr(self.instance, "result_options", []))
        if result_type == "qualitative" and (not isinstance(result_options, list) or not result_options or any(not isinstance(value, str) or not value.strip() for value in result_options)):
            raise serializers.ValidationError({"result_options": "Qualitative tests require a non-empty list of result options."})
        if result_type != "qualitative" and result_options:
            raise serializers.ValidationError({"result_options": "Result options are only supported for qualitative tests."})
        reference_range = attrs.get("reference_range", getattr(self.instance, "reference_range", {}))
        if not isinstance(reference_range, dict):
            raise serializers.ValidationError({"reference_range": "Reference range must be a JSON object."})
        numeric_bounds = {}
        for key in ("low", "high", "critical_low", "critical_high"):
            if key in reference_range and reference_range[key] is not None:
                try:
                    numeric_bounds[key] = Decimal(str(reference_range[key]))
                except (InvalidOperation, TypeError, ValueError):
                    raise serializers.ValidationError(
                        {"reference_range": f"{key} must be numeric when supplied."}
                    ) from None
        if "low" in numeric_bounds and "high" in numeric_bounds and numeric_bounds["low"] > numeric_bounds["high"]:
            raise serializers.ValidationError({"reference_range": "The low reference bound cannot exceed the high bound."})
        if "critical_low" in numeric_bounds and "critical_high" in numeric_bounds and numeric_bounds["critical_low"] > numeric_bounds["critical_high"]:
            raise serializers.ValidationError({"reference_range": "The critical low bound cannot exceed the critical high bound."})
        if any(key in numeric_bounds for key in ("critical_low", "critical_high")) and not attrs.get("is_critical_capable", getattr(self.instance, "is_critical_capable", False)):
            raise serializers.ValidationError({"is_critical_capable": "Enable critical-result handling when configuring critical thresholds."})
        return attrs


class LabTestPackageSerializer(serializers.ModelSerializer):
    test_ids = serializers.PrimaryKeyRelatedField(
        many=True, queryset=LabTest.objects.none(), write_only=True, required=False
    )
    tests = serializers.SerializerMethodField()

    class Meta:
        model = LabTestPackage
        fields = ["id", "package_code", "package_name", "description", "is_active", "test_ids", "tests", "created_at"]
        read_only_fields = ["id", "tests", "created_at"]
        validators = []

    def get_fields(self):
        fields = super().get_fields()
        hospital_id = self.context.get("hospital_id")
        fields["test_ids"].child_relation.queryset = LabTest.objects.filter(hospital_id=hospital_id, is_active=True, category__is_active=True)
        return fields

    def validate(self, attrs):
        tests = attrs.get("test_ids", [])
        hospital_id = self.context.get("hospital_id")
        package_code = attrs.get("package_code", getattr(self.instance, "package_code", None))
        if hospital_id and package_code:
            duplicate = LabTestPackage.objects.filter(hospital_id=hospital_id, package_code=package_code)
            if self.instance:
                duplicate = duplicate.exclude(pk=self.instance.pk)
            if duplicate.exists():
                raise serializers.ValidationError({"package_code": "This package code is already used in the hospital."})
        if (self.instance is None or "test_ids" in attrs) and not tests:
            raise serializers.ValidationError({"test_ids": "A test package must contain at least one active test."})
        if any(test.hospital_id != hospital_id for test in tests):
            raise serializers.ValidationError({"test_ids": "Every package test must belong to this hospital."})
        if any(not test.is_active for test in tests):
            raise serializers.ValidationError({"test_ids": "Inactive tests cannot be added to a package."})
        return attrs

    @extend_schema_field(LabTestPackageItemSerializer(many=True))
    def get_tests(self, obj):
        return [{"id": str(row.test_id), "test_code": row.test.test_code, "test_name": row.test.test_name} for row in obj.items.select_related("test").all()]

    def create(self, validated_data):
        tests = validated_data.pop("test_ids", [])
        package = LabTestPackage.objects.create(**validated_data)
        for sequence, test in enumerate(tests, start=1):
            package.items.create(test=test, sequence=sequence)
        return package

    def update(self, instance, validated_data):
        tests = validated_data.pop("test_ids", None)
        for key, value in validated_data.items():
            setattr(instance, key, value)
        instance.save()
        if tests is not None:
            instance.items.all().delete()
            for sequence, test in enumerate(tests, start=1):
                instance.items.create(test=test, sequence=sequence)
        return instance


class LabOrderItemSerializer(serializers.ModelSerializer):
    test_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = LabOrderItem
        fields = ["id", "test_id", "sequence", "test_code_snapshot", "test_name_snapshot", "sample_type_snapshot", "status", "assigned_technician", "processing_started_at", "created_at"]


class LabOrderSerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    encounter_id = serializers.UUIDField(read_only=True, allow_null=True)
    patient_name = serializers.SerializerMethodField()
    ordering_clinician = serializers.CharField(source="ordered_by.full_name", read_only=True)
    items = LabOrderItemSerializer(many=True, read_only=True)
    lab_department_name = serializers.CharField(source="lab_department.name", read_only=True)

    class Meta:
        model = LabOrder
        fields = [
            "id", "order_number", "patient", "patient_uhid", "patient_name", "encounter", "encounter_id", "ordered_by",
            "ordering_clinician", "ordering_department", "lab_department", "lab_department_name", "priority",
            "status", "ordered_at", "clinical_notes", "items", "created_at",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.CharField())
    def get_patient_name(self, obj):
        return " ".join(p for p in [obj.patient.first_name, obj.patient.middle_name, obj.patient.last_name] if p)


class LabOrderCreateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    encounter_id = serializers.UUIDField(required=False, allow_null=True)
    ordering_department_id = serializers.UUIDField(required=False)
    lab_department_id = serializers.UUIDField(required=False)
    test_ids = serializers.ListField(child=serializers.UUIDField(), required=False, allow_empty=True)
    package_ids = serializers.ListField(child=serializers.UUIDField(), required=False, allow_empty=True)
    priority = serializers.ChoiceField(choices=("routine", "urgent", "stat"), default="routine")
    clinical_notes = serializers.CharField(required=False, allow_blank=True, max_length=4000)


class LabSampleEventSerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.full_name", read_only=True)

    class Meta:
        model = LabSampleEvent
        fields = ["id", "from_status", "to_status", "event_type", "reason", "actor", "actor_name", "occurred_at", "metadata"]
        read_only_fields = fields


class LabSampleSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order_item.order.order_number", read_only=True)
    assigned_technician_id = serializers.UUIDField(source="order_item.assigned_technician_id", read_only=True, allow_null=True)
    assigned_technician_name = serializers.CharField(source="order_item.assigned_technician.full_name", read_only=True, allow_null=True)
    processing_started_at = serializers.DateTimeField(source="order_item.processing_started_at", read_only=True, allow_null=True)
    result_type = serializers.CharField(source="order_item.test.result_type", read_only=True)
    result_options = serializers.ListField(source="order_item.test.result_options", child=serializers.CharField(), read_only=True)
    unit = serializers.CharField(source="order_item.test.unit", read_only=True)
    patient_uhid = serializers.CharField(source="order_item.order.patient.uhid", read_only=True)
    test_name = serializers.CharField(source="order_item.test_name_snapshot", read_only=True)
    collected_by_name = serializers.CharField(source="collected_by.full_name", read_only=True, allow_null=True)
    active_result_id = serializers.SerializerMethodField()
    active_result_status = serializers.SerializerMethodField()

    class Meta:
        model = LabSample
        fields = [
            "id", "order_item", "order_number", "patient_uhid", "test_name", "assigned_technician_id", "assigned_technician_name", "processing_started_at", "result_type", "result_options", "unit", "sample_number", "barcode",
            "specimen_type", "container_requirement", "status", "collected_at", "collected_by",
            "collected_by_name", "received_at", "received_by", "accepted_at", "accepted_by",
            "rejected_at", "rejected_by", "rejection_reason", "collection_notes", "recollects_sample",
            "active_result_id", "active_result_status", "created_at",
        ]
        read_only_fields = fields

    def _active_result(self, obj):
        results = list(obj.results.all())
        return results[0] if results else None

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_active_result_id(self, obj):
        res = self._active_result(obj)
        return str(res.id) if res else None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_active_result_status(self, obj):
        res = self._active_result(obj)
        return res.status if res else None


class LabResultSerializer(serializers.ModelSerializer):
    encounter_id = serializers.UUIDField(source="order_item.order.encounter_id", read_only=True, allow_null=True)
    order_number = serializers.CharField(source="order_item.order.order_number", read_only=True)
    test_name = serializers.CharField(source="order_item.test_name_snapshot", read_only=True)
    patient_uhid = serializers.CharField(source="order_item.order.patient.uhid", read_only=True)
    result_type = serializers.CharField(source="order_item.test.result_type", read_only=True)
    result_options = serializers.ListField(source="order_item.test.result_options", child=serializers.CharField(), read_only=True)
    is_acknowledged = serializers.SerializerMethodField()
    acknowledged_at = serializers.SerializerMethodField()
    acknowledged_by_name = serializers.SerializerMethodField()

    class Meta:
        model = LabResult
        fields = [
            "id", "order_item", "sample", "encounter_id", "order_number", "test_name", "patient_uhid", "result_type", "result_options", "result_value",
            "numeric_value", "unit", "reference_range_snapshot", "abnormal_flag", "is_critical", "status",
            "entered_by", "updated_by", "verified_by", "verified_at", "entered_at", "processing_notes", "result_version",
            "is_acknowledged", "acknowledged_at", "acknowledged_by_name",
        ]
        read_only_fields = [
            "id", "order_number", "test_name", "patient_uhid", "result_type", "result_options", "reference_range_snapshot",
            "abnormal_flag", "is_critical", "status", "entered_by", "updated_by", "verified_by", "verified_at",
            "entered_at", "result_version", "is_acknowledged", "acknowledged_at", "acknowledged_by_name",
        ]

    def _latest_ack(self, obj):
        acks = list(obj.critical_acknowledgements.all())
        return max(acks, key=lambda row: row.acknowledged_at) if acks else None

    @extend_schema_field(serializers.BooleanField())
    def get_is_acknowledged(self, obj):
        return self._latest_ack(obj) is not None

    @extend_schema_field(serializers.DateTimeField(allow_null=True))
    def get_acknowledged_at(self, obj):
        ack = self._latest_ack(obj)
        return ack.acknowledged_at if ack else None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_acknowledged_by_name(self, obj):
        ack = self._latest_ack(obj)
        return ack.acknowledged_by.full_name if ack else None


class LabResultCreateSerializer(serializers.Serializer):
    order_item_id = serializers.UUIDField()
    sample_id = serializers.UUIDField()
    result_value = serializers.CharField(max_length=240, allow_blank=False)
    numeric_value = serializers.DecimalField(max_digits=16, decimal_places=5, required=False, allow_null=True)
    unit = serializers.CharField(max_length=40, required=False, allow_blank=True)
    processing_notes = serializers.CharField(required=False, allow_blank=True, max_length=4000)


class LabResultUpdateSerializer(serializers.Serializer):
    result_value = serializers.CharField(max_length=240, required=False)
    numeric_value = serializers.DecimalField(max_digits=16, decimal_places=5, required=False, allow_null=True)
    unit = serializers.CharField(max_length=40, required=False, allow_blank=True)
    processing_notes = serializers.CharField(required=False, allow_blank=True, max_length=4000)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("At least one result field must be updated.")
        if "result_value" in attrs and not attrs["result_value"].strip():
            raise serializers.ValidationError({"result_value": "Result value cannot be blank."})
        return attrs




class LabResultRevisionSerializer(serializers.ModelSerializer):
    changed_by_name = serializers.CharField(source="changed_by.full_name", read_only=True)

    class Meta:
        model = LabResultRevision
        fields = ["id", "revision_number", "snapshot", "reason", "changed_by", "changed_by_name", "created_at"]
        read_only_fields = fields


class LabResultApprovalSerializer(serializers.ModelSerializer):
    approver_name = serializers.CharField(source="approver.full_name", read_only=True)

    class Meta:
        model = LabResultApproval
        fields = ["id", "decision", "decision_reason", "decided_at", "approver", "approver_name"]
        read_only_fields = fields


class LabReportApprovalSerializer(serializers.ModelSerializer):
    approver_name = serializers.CharField(source="approver.full_name", read_only=True)

    class Meta:
        model = LabReportApproval
        fields = ["id", "decision", "reason", "decided_at", "approver", "approver_name"]
        read_only_fields = fields


class LabReportVersionSerializer(serializers.ModelSerializer):
    approvals = serializers.SerializerMethodField()

    class Meta:
        model = LabReportVersion
        fields = ["id", "version", "status", "snapshot", "correction_reason", "created_at", "approved_at", "released_at", "approvals"]
        read_only_fields = fields

    @extend_schema_field(LabReportApprovalSerializer(many=True))
    def get_approvals(self, obj):
        return LabReportApprovalSerializer(obj.approvals.select_related("approver").all(), many=True).data


class LabReportSerializer(serializers.ModelSerializer):
    encounter_id = serializers.UUIDField(source="order.encounter_id", read_only=True, allow_null=True)
    versions = serializers.SerializerMethodField()
    order_number = serializers.CharField(source="order.order_number", read_only=True)
    patient_uhid = serializers.CharField(source="order.patient.uhid", read_only=True)
    current_version_detail = serializers.SerializerMethodField()

    class Meta:
        model = LabReport
        fields = ["id", "report_number", "order", "encounter_id", "order_number", "patient_uhid", "status", "current_version", "current_version_detail", "versions", "approved_at", "released_at", "created_at"]
        read_only_fields = fields

    @extend_schema_field(LabReportVersionSerializer(allow_null=True))
    def get_current_version_detail(self, obj):
        if self.context.get("released_only"):
            version = obj.versions.filter(status="released").order_by("-version").first()
        else:
            version = obj.versions.filter(version=obj.current_version).first()
        return LabReportVersionSerializer(version).data if version else None

    @extend_schema_field(LabReportVersionSerializer(many=True))
    def get_versions(self, obj):
        versions = obj.versions.all()
        if self.context.get("released_only"):
            versions = versions.filter(status="released")
        return LabReportVersionSerializer(versions, many=True).data


class LabReportCorrectionSerializer(serializers.Serializer):
    correction_reason = serializers.CharField(max_length=2000, allow_blank=False)


class LabTransitionReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=2000, required=False, allow_blank=True)


class LabResultVerifySerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=(("verified", "Verified"), ("rejected", "Rejected")),
        default="verified",
    )
    reason = serializers.CharField(max_length=2000, required=False, allow_blank=True)


class LabCriticalAcknowledgementSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True)


class LabResultAmendSerializer(serializers.Serializer):
    result_value = serializers.CharField(max_length=240, required=False)
    numeric_value = serializers.DecimalField(max_digits=16, decimal_places=5, required=False, allow_null=True)
    unit = serializers.CharField(max_length=40, required=False, allow_blank=True)
    processing_notes = serializers.CharField(required=False, allow_blank=True, max_length=4000)
    correction_reason = serializers.CharField(max_length=2000, allow_blank=False)


class LabSampleCollectSerializer(serializers.Serializer):
    verified_patient_uhid = serializers.CharField(max_length=60, allow_blank=False)
    verified_order_number = serializers.CharField(max_length=60, allow_blank=False)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class LabDashboardSummarySerializer(serializers.Serializer):
    total_orders = serializers.IntegerField()
    pending_orders = serializers.IntegerField()
    samples_awaiting_collection = serializers.IntegerField()
    samples_awaiting_processing = serializers.IntegerField()
    samples_rejected = serializers.IntegerField()
    results_awaiting_verification = serializers.IntegerField()
    results_awaiting_approval = serializers.IntegerField()
    reports_awaiting_approval = serializers.IntegerField()
    released_reports = serializers.IntegerField()
    critical_results = serializers.IntegerField()
    average_turnaround_minutes = serializers.FloatField(allow_null=True)


class LabBillingServiceSerializer(serializers.Serializer):
    id = serializers.CharField()
    service_code = serializers.CharField()
    name = serializers.CharField()
    tax_code = serializers.CharField()
    tariff_options = LabTariffOptionSerializer(many=True)


class LabResultHistorySerializer(serializers.Serializer):
    revisions = LabResultRevisionSerializer(many=True)
    verification_decisions = LabResultApprovalSerializer(many=True)


class LabReportCorrectionResultSerializer(serializers.Serializer):
    report_id = serializers.UUIDField()
    version = serializers.IntegerField()
    status = serializers.CharField()


class LabCriticalAcknowledgementResultSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    result_id = serializers.UUIDField()
    acknowledged_at = serializers.DateTimeField()


class LabWorkloadRowSerializer(serializers.Serializer):
    assigned_technician_id = serializers.CharField(allow_null=True)
    assigned_technician__first_name = serializers.CharField(allow_null=True)
    assigned_technician__last_name = serializers.CharField(allow_null=True)
    total_items = serializers.IntegerField()
    pending_items = serializers.IntegerField()
    completed_items = serializers.IntegerField()


class LabTurnaroundRowSerializer(serializers.Serializer):
    report_number = serializers.CharField()
    order_number = serializers.CharField()
    released_at = serializers.DateTimeField()
    turnaround_minutes = serializers.FloatField()
