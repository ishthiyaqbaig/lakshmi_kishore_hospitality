from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.administration.models import Tariff

from .models import (
    ImagingAttachment,
    ImagingModality,
    ImagingOrder,
    ImagingOrderEvent,
    ImagingPriority,
    ImagingProcedure,
    ImagingReport,
    ImagingReportStatus,
    ImagingReportVersion,
)


class ImagingTariffOptionSerializer(serializers.Serializer):
    payer_category = serializers.CharField()
    unit_price = serializers.CharField()


class ImagingModalitySerializer(serializers.ModelSerializer):
    class Meta:
        model = ImagingModality
        fields = ["id", "code", "name", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]
        validators = []

    def validate(self, attrs):
        hospital_id = self.context.get("hospital_id")
        code = (attrs.get("code", getattr(self.instance, "code", "")) or "").strip()
        name = (attrs.get("name", getattr(self.instance, "name", "")) or "").strip()
        if not code:
            raise serializers.ValidationError({"code": "Modality code is required."})
        if not name:
            raise serializers.ValidationError({"name": "Modality name is required."})
        if "code" in attrs:
            attrs["code"] = code
        if "name" in attrs:
            attrs["name"] = name
        if hospital_id:
            dup = ImagingModality.objects.filter(hospital_id=hospital_id, code__iexact=code)
            if self.instance:
                dup = dup.exclude(pk=self.instance.pk)
            if dup.exists():
                raise serializers.ValidationError({"code": "This modality code already exists in the hospital."})
        return attrs


class ImagingProcedureSerializer(serializers.ModelSerializer):
    modality_name = serializers.CharField(source="modality.name", read_only=True)
    modality_code = serializers.CharField(source="modality.code", read_only=True)
    service_code = serializers.CharField(source="service.service_code", read_only=True)
    service_name = serializers.CharField(source="service.name", read_only=True)
    tariff_options = serializers.SerializerMethodField()

    class Meta:
        model = ImagingProcedure
        fields = [
            "id",
            "modality",
            "modality_code",
            "modality_name",
            "service",
            "service_code",
            "service_name",
            "tariff_options",
            "code",
            "name",
            "description",
            "preparation_instructions",
            "duration_minutes",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["id", "modality_code", "modality_name", "service_code", "service_name", "tariff_options", "created_at"]
        validators = []

    @extend_schema_field(ImagingTariffOptionSerializer(many=True))
    def get_tariff_options(self, obj):
        now = timezone.now()
        tariffs = (
            Tariff.objects.filter(service=obj.service, effective_from__lte=now)
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=now))
            .order_by("payer_category")
        )
        return [{"payer_category": t.payer_category, "unit_price": str(t.unit_price)} for t in tariffs]

    def validate(self, attrs):
        hospital_id = self.context.get("hospital_id")
        modality = attrs.get("modality", getattr(self.instance, "modality", None))
        service = attrs.get("service", getattr(self.instance, "service", None))
        code = (attrs.get("code", getattr(self.instance, "code", "")) or "").strip()
        name = (attrs.get("name", getattr(self.instance, "name", "")) or "").strip()
        if not code:
            raise serializers.ValidationError({"code": "Procedure code is required."})
        if not name:
            raise serializers.ValidationError({"name": "Procedure name is required."})
        if "code" in attrs:
            attrs["code"] = code
        if "name" in attrs:
            attrs["name"] = name
        if modality and hospital_id and modality.hospital_id != hospital_id:
            raise serializers.ValidationError({"modality": "Modality belongs to another hospital."})
        if modality and not modality.is_active:
            raise serializers.ValidationError({"modality": "Inactive modality cannot be used for a procedure."})
        if service and service.department_id and hospital_id and service.department.hospital_id != hospital_id:
            raise serializers.ValidationError({"service": "Billing service belongs to another hospital."})
        if service and not service.is_active:
            raise serializers.ValidationError({"service": "Inactive billing service cannot be assigned."})
        duration = attrs.get("duration_minutes", getattr(self.instance, "duration_minutes", None))
        if duration is not None and duration < 1:
            raise serializers.ValidationError({"duration_minutes": "Duration must be a positive integer."})
        if hospital_id:
            dup = ImagingProcedure.objects.filter(hospital_id=hospital_id, code__iexact=code)
            if self.instance:
                dup = dup.exclude(pk=self.instance.pk)
            if dup.exists():
                raise serializers.ValidationError({"code": "This procedure code already exists in the hospital."})
        return attrs


class ImagingOrderCreateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    encounter_id = serializers.UUIDField()
    procedure_id = serializers.UUIDField()
    radiology_department_id = serializers.UUIDField(required=False)
    priority = serializers.ChoiceField(
        choices=ImagingPriority.choices, required=False, default=ImagingPriority.ROUTINE
    )
    clinical_indication = serializers.CharField()
    instructions = serializers.CharField(required=False, allow_blank=True, default="")
    idempotency_key = serializers.CharField(max_length=120)

    def validate_clinical_indication(self, value):
        if not value.strip():
            raise serializers.ValidationError("Clinical indication is required.")
        return value.strip()


class ImagingOrderSerializer(serializers.ModelSerializer):
    patient_name = serializers.SerializerMethodField()
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    procedure_code = serializers.CharField(source="procedure.code", read_only=True)
    procedure_name = serializers.CharField(source="procedure.name", read_only=True)
    modality_id = serializers.UUIDField(source="procedure.modality_id", read_only=True)
    modality_name = serializers.CharField(source="procedure.modality.name", read_only=True)
    duration_minutes = serializers.IntegerField(source="procedure.duration_minutes", read_only=True, allow_null=True)
    service_code = serializers.CharField(source="procedure.service.service_code", read_only=True)
    ordering_clinician = serializers.CharField(source="ordered_by.full_name", read_only=True)
    preparation_instructions = serializers.CharField(
        source="procedure.preparation_instructions", read_only=True
    )

    class Meta:
        model = ImagingOrder
        fields = [
            "id",
            "order_number",
            "patient",
            "patient_uhid",
            "patient_name",
            "encounter",
            "procedure",
            "procedure_code",
            "procedure_name",
            "modality_id",
            "modality_name",
            "duration_minutes",
            "service_code",
            "ordering_clinician",
            "radiology_department",
            "priority",
            "status",
            "clinical_indication",
            "instructions",
            "scheduled_for",
            "preparation_status",
            "preparation_notes",
            "completed_at",
            "cancelled_at",
            "cancellation_reason",
            "created_at",
            "preparation_instructions",
        ]

    def get_patient_name(self, obj) -> str:
        return f"{obj.patient.first_name} {obj.patient.last_name}".strip()


class ImagingOrderEventSerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.full_name", read_only=True)

    class Meta:
        model = ImagingOrderEvent
        fields = [
            "id",
            "from_status",
            "to_status",
            "reason",
            "actor_name",
            "occurred_at",
        ]


class ScheduleSerializer(serializers.Serializer):
    scheduled_for = serializers.DateTimeField()
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class PreparationSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["pending", "complete", "not_required"])
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class ReportDraftSerializer(serializers.Serializer):
    technique = serializers.CharField(required=False, allow_blank=True, default="")
    findings = serializers.CharField()
    impression = serializers.CharField()
    recommendations = serializers.CharField(
        required=False, allow_blank=True, default=""
    )

    def validate_findings(self, value):
        if not value.strip():
            raise serializers.ValidationError("Imaging findings are required.")
        return value.strip()

    def validate_impression(self, value):
        if not value.strip():
            raise serializers.ValidationError("Radiology impression is required.")
        return value.strip()


class ReportDraftPatchSerializer(serializers.Serializer):
    technique = serializers.CharField(required=False, allow_blank=True)
    findings = serializers.CharField(required=False)
    impression = serializers.CharField(required=False)
    recommendations = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide at least one report field to update.")
        for key in ("findings", "impression"):
            if key in attrs and not attrs[key].strip():
                raise serializers.ValidationError({key: f"{key.capitalize()} cannot be blank."})
        return attrs


class ReportAmendSerializer(ReportDraftSerializer):
    amendment_reason = serializers.CharField()

    def validate_amendment_reason(self, value):
        if not value.strip():
            raise serializers.ValidationError("Amendment reason is required.")
        return value.strip()


class ImagingReportVersionSerializer(serializers.ModelSerializer):
    authored_by_name = serializers.CharField(source="authored_by.full_name", read_only=True)
    approved_by_name = serializers.CharField(source="approved_by.full_name", read_only=True, allow_null=True)

    class Meta:
        model = ImagingReportVersion
        fields = [
            "id",
            "version",
            "status",
            "technique",
            "findings",
            "impression",
            "recommendations",
            "amendment_reason",
            "authored_by",
            "authored_by_name",
            "approved_by",
            "approved_by_name",
            "approved_at",
            "released_at",
            "created_at",
        ]


class ImagingReportSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.order_number", read_only=True)
    encounter_id = serializers.UUIDField(source="order.encounter_id", read_only=True)
    patient_uhid = serializers.CharField(source="order.patient.uhid", read_only=True)
    procedure_name = serializers.CharField(source="order.procedure.name", read_only=True)
    order_status = serializers.CharField(source="order.status", read_only=True)
    approved_by_name = serializers.CharField(source="approved_by.full_name", read_only=True, allow_null=True)
    released_by_name = serializers.CharField(source="released_by.full_name", read_only=True, allow_null=True)
    versions = serializers.SerializerMethodField()
    current_version_detail = serializers.SerializerMethodField()

    class Meta:
        model = ImagingReport
        fields = [
            "id",
            "report_number",
            "order",
            "order_number",
            "encounter_id",
            "patient_uhid",
            "procedure_name",
            "order_status",
            "status",
            "current_version",
            "current_version_detail",
            "approved_by",
            "approved_by_name",
            "approved_at",
            "released_by",
            "released_by_name",
            "released_at",
            "versions",
            "created_at",
        ]

    @extend_schema_field(ImagingReportVersionSerializer(many=True))
    def get_versions(self, obj):
        qs = obj.versions.select_related("authored_by", "approved_by").all()
        if self.context.get("released_only"):
            qs = qs.filter(status__in=[ImagingReportStatus.RELEASED, ImagingReportStatus.SUPERSEDED])
        return ImagingReportVersionSerializer(qs, many=True).data

    @extend_schema_field(ImagingReportVersionSerializer(allow_null=True))
    def get_current_version_detail(self, obj):
        versions = list(obj.versions.select_related("authored_by", "approved_by").all())
        if self.context.get("released_only"):
            versions = [v for v in versions if v.status in (ImagingReportStatus.RELEASED, ImagingReportStatus.SUPERSEDED)]
            target = versions[0] if versions else None
        else:
            target = next((v for v in versions if v.version == obj.current_version), None)
        return ImagingReportVersionSerializer(target).data if target else None


class AttachmentSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.order_number", read_only=True)
    patient_uhid = serializers.CharField(source="order.patient.uhid", read_only=True)
    uploaded_by_name = serializers.CharField(source="uploaded_by.full_name", read_only=True)

    class Meta:
        model = ImagingAttachment
        fields = [
            "id",
            "order",
            "order_number",
            "patient_uhid",
            "report",
            "original_filename",
            "content_type",
            "byte_size",
            "sha256",
            "status",
            "uploaded_by",
            "uploaded_by_name",
            "scanned_at",
            "created_at",
        ]


class AttachmentUploadSerializer(serializers.Serializer):
    file = serializers.FileField()
    report_id = serializers.UUIDField(required=False, allow_null=True)
