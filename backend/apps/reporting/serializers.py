from __future__ import annotations

from rest_framework import serializers

from .models import ReportExportRecord, ReportFormat, ReportKey


class ReportExportCreateSerializer(serializers.Serializer):
    language = serializers.ChoiceField(choices=("en", "te", "hi", "ur"), default="en")
    report_key = serializers.ChoiceField(choices=ReportKey.choices)
    export_format = serializers.ChoiceField(choices=ReportFormat.choices)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    department_id = serializers.UUIDField(required=False, allow_null=True)
    doctor_id = serializers.UUIDField(required=False, allow_null=True)
    status = serializers.CharField(required=False, allow_blank=True, max_length=60)
    ordering = serializers.CharField(required=False, allow_blank=True, max_length=60)
    search = serializers.CharField(required=False, allow_blank=True, max_length=120)


class ReportExportRecordSerializer(serializers.ModelSerializer):
    department_code = serializers.CharField(source="department.code", read_only=True, default=None)
    department_name = serializers.CharField(source="department.name", read_only=True, default=None)
    requested_by_username = serializers.CharField(source="requested_by.username", read_only=True)
    download_path = serializers.SerializerMethodField()

    class Meta:
        model = ReportExportRecord
        fields = [
            "id",
            "export_number",
            "hospital_id",
            "department_id",
            "department_code",
            "department_name",
            "report_key",
            "export_format",
            "date_from",
            "date_to",
            "actor_role_code",
            "requested_by_id",
            "requested_by_username",
            "includes_patient_data",
            "source_status",
            "filter_snapshot",
            "row_count",
            "byte_size",
            "file_sha256",
            "exported_at",
            "download_path",
        ]
        read_only_fields = fields

    def get_download_path(self, obj: ReportExportRecord) -> str:
        return f"/api/v1/reports/exports/{obj.id}/download/"


class PatientDrilldownRowSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField(source="id")
    uhid = serializers.CharField()
    full_name = serializers.SerializerMethodField()
    patient_type = serializers.CharField()
    identity_status = serializers.CharField()
    registration_source = serializers.CharField()
    is_assisted_registration = serializers.BooleanField()
    registered_at = serializers.DateTimeField()
    encounter_count_in_scope = serializers.IntegerField(read_only=True, default=0)
    admission_count_in_scope = serializers.IntegerField(read_only=True, default=0)
    emergency_visit_count_in_scope = serializers.IntegerField(read_only=True, default=0)

    def get_full_name(self, obj) -> str:
        parts = [obj.first_name or "", obj.middle_name or "", obj.last_name or ""]
        return " ".join(p.strip() for p in parts if p and p.strip())


class ReportingPayloadSerializer(serializers.Serializer):
    """Flexible typed dictionary envelope serializer for aggregate reporting payloads."""

    report_key = serializers.CharField()
    hospital_id = serializers.UUIDField()
    hospital_code = serializers.CharField()
    department_id = serializers.UUIDField(allow_null=True, required=False)
    department_code = serializers.CharField(allow_null=True, required=False)
    timezone = serializers.CharField()
    currency = serializers.CharField(required=False)
    date_from = serializers.CharField()
    date_to = serializers.CharField()
    source_status = serializers.CharField()
    includes_patient_data = serializers.BooleanField()
