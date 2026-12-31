from rest_framework import serializers

from .models import SystemBackupRun, SystemBackupSchedule, SystemRestoreRequest


class SystemBackupRunSerializer(serializers.ModelSerializer):
    document_count = serializers.SerializerMethodField()
    file_storage_status = serializers.SerializerMethodField()

    def get_document_count(self, obj) -> int:
        return len(obj.document_manifest)

    def get_file_storage_status(self, obj) -> str:
        if obj.status == "failed":
            return "failed"
        if obj.status != "succeeded":
            return obj.status
        return "archived" if len(obj.document_manifest) > 0 else "empty_or_unconfigured"

    class Meta:
        model = SystemBackupRun
        fields = (
            "id", "trigger", "status", "source_database", "storage_alias", "object_name",
            "byte_size", "sha256", "document_count", "file_storage_status", "retention_expires_at",
            "last_verified_at", "verification_status", "started_at", "completed_at",
            "failure_code", "created_at",
        )
        read_only_fields = fields


class SystemBackupScheduleSerializer(serializers.ModelSerializer):
    class Meta:
        model = SystemBackupSchedule
        fields = ("enabled", "interval_seconds", "retention_days", "next_run_at", "updated_at")
        read_only_fields = ("next_run_at", "updated_at")

    def validate(self, attrs):
        enabled = attrs.get("enabled", getattr(self.instance, "enabled", False))
        interval = attrs.get("interval_seconds", getattr(self.instance, "interval_seconds", None))
        retention = attrs.get("retention_days", getattr(self.instance, "retention_days", None))
        if enabled and (interval is None or interval < 60):
            raise serializers.ValidationError({"interval_seconds": "Enabled schedules require at least 60 seconds."})
        if retention is not None and retention < 1:
            raise serializers.ValidationError({"retention_days": "Retention must be a positive number of days."})
        return attrs


class SystemRestoreRequestCreateSerializer(serializers.Serializer):
    backup_id = serializers.UUIDField()
    target_key = serializers.CharField(max_length=100, trim_whitespace=True)


class SystemRestoreDecisionSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=1, max_length=500, trim_whitespace=True)


class SystemRestoreRequestSerializer(serializers.ModelSerializer):
    backup_id = serializers.UUIDField(read_only=True)
    requested_by_id = serializers.UUIDField(read_only=True)
    approved_by_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = SystemRestoreRequest
        fields = (
            "id", "backup_id", "target_key", "requested_by_id", "approved_by_id", "status",
            "approval_reason", "requested_at", "approved_at", "started_at", "completed_at",
            "verification_evidence", "failure_code",
        )
        read_only_fields = fields
