"""Explicit, opt-in retirement of expired backup artifacts."""
from datetime import timedelta

from django.conf import settings
from django.core.files.storage import storages
from django.db import connection, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.views import APIView

from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .models import SystemBackupRun, SystemBackupStatus


class RetireBackupView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-SYS", "backup", PermissionAction.CONFIGURE)]
    allowed_workspaces = ("administration", "management")
    audit_module_code = "FR-SYS"

    def get(self, request, backup_id=None):
        return api_success({"enabled": bool(getattr(settings, "FR_SYS_BACKUP_PURGE_ENABLED", False))}, request=request)

    def post(self, request, backup_id):
        if not getattr(settings, "FR_SYS_BACKUP_PURGE_ENABLED", False):
            raise PermissionDenied("Backup retirement has not been enabled by governance.")
        if not request.auth or request.auth.auth_strength != "mfa" or request.auth.created_at < timezone.now() - timedelta(minutes=15):
            raise PermissionDenied("Recent multi-factor authentication is required.")
        reason = serializers.CharField(max_length=500).run_validation(request.data.get("reason"))
        alias = getattr(settings, "FR_SYS_BACKUP_STORAGE_ALIAS", "")
        with transaction.atomic():
            # Serialize retirement decisions so two workers cannot remove the last verified copies.
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [731094265])
            run = get_object_or_404(SystemBackupRun.objects.select_for_update(), id=backup_id)
            if (not alias or alias not in settings.STORAGES or run.storage_alias != alias or
                run.object_name != f"fr-sys/{run.id}.ncbackup" or run.status != SystemBackupStatus.SUCCEEDED or
                not run.retention_expires_at or run.retention_expires_at > timezone.now() or
                run.verification_status not in ("verified", "retiring", "retirement_failed") or run.restore_requests.exists()):
                raise ValidationError("Only expired, unreferenced, verified artifacts in the configured storage can be retired.")
            if not SystemBackupRun.objects.filter(status=SystemBackupStatus.SUCCEEDED, verification_status="verified",
                    retention_expires_at__gt=timezone.now()).exclude(id=run.id).exists():
                raise ValidationError("A verified unexpired backup must remain available.")
            # Block restore requests before touching storage. A failed deletion can be retried.
            run.verification_status = "retiring"
            run.save(update_fields=["verification_status"])
            record_audit_event(request=request, action="sys.backup.retirement_started", module_code="FR-SYS",
                resource_type="SystemBackupRun", resource_id=run.id, reason=reason)
        try:
            storages[alias].delete(run.object_name)
        except Exception:
            SystemBackupRun.objects.filter(id=run.id).update(verification_status="retirement_failed")
            record_audit_event(request=request, action="sys.backup.retirement_failed", module_code="FR-SYS",
                resource_type="SystemBackupRun", resource_id=run.id, outcome="failure")
            raise ValidationError("Artifact retirement failed. Review storage availability before retrying.") from None
        SystemBackupRun.objects.filter(id=run.id).update(verification_status="retired")
        record_audit_event(request=request, action="sys.backup.retired", module_code="FR-SYS",
            resource_type="SystemBackupRun", resource_id=run.id, reason=reason)
        return api_success({"verification_status": "retired"}, request=request)
