"""Authorized operational health and versioned non-secret configuration."""
from django.conf import settings
from django.core.cache import cache
from django.core.files.storage import storages
from django.db import connection, transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.views import APIView

from apps.administration.models import SystemConfiguration
from apps.audit.models import AuditEvent, SystemBackupRun
from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

# Only explicitly supported, non-secret values may be stored through this API.
CONFIG_KEYS = {"system.operational_notice": serializers.CharField(max_length=500, allow_blank=True)}


def probe_health(hospital_id=None):
    checks = {}
    def run(name, probe):
        try:
            probe()
            checks[name] = "healthy"
        except Exception:
            checks[name] = "unavailable"
    def database():
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    run("database", database)
    run("cache", lambda: cache.get("nextcare:health:probe"))
    run("file_storage", lambda: storages["default"].exists("__nextcare_health_probe__"))
    if not getattr(settings, "FR_SYS_WORKER_HEALTH_ENABLED", False):
        checks["worker"] = "not_configured"
    else:
        def worker():
            from config.celery import app
            if not app.control.inspect(timeout=1).ping():
                raise RuntimeError("No responding worker")
        run("worker", worker)
    if hospital_id:
        try:
            from apps.notifications.adapters import (
                FailClosedExternalChannelAdapter,
                get_external_channel_adapter,
                hospital_channel_enabled,
            )
            for channel in ("email", "sms", "whatsapp"):
                adapter = get_external_channel_adapter(channel)
                checks["provider_" + channel] = ("disabled" if not hospital_channel_enabled(hospital_id, channel)
                    else "not_configured" if isinstance(adapter, FailClosedExternalChannelAdapter) else "configured")
        except Exception:
            checks["providers"] = "unavailable"
    try:
        last = SystemBackupRun.objects.order_by("-created_at").first()
        checks["backup"] = ("unknown" if not last else "healthy" if last.status == "succeeded" else "degraded")
        checks["backup_verification"] = (
            "unknown" if not last else "healthy" if last.status == "succeeded"
            and last.verification_status == "verified" and last.last_verified_at else "pending"
        )
    except Exception:
        checks["backup"] = "unavailable"
    return {"checked_at": timezone.now(), "checks": checks}


class SystemAccess(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("administration", "management")
    audit_module_code = "FR-SYS"


class SystemHealthView(SystemAccess):
    required_permissions = [("FR-SYS", "audit", PermissionAction.VIEW)]

    def get(self, request):
        from apps.administration.services import active_hospital_for_grant
        hospital = active_hospital_for_grant(request.active_grant)
        return api_success(probe_health(hospital.id), request=request)


class SystemConfigurationView(SystemAccess):
    permission_map = {"GET": [("FR-SYS", "audit", PermissionAction.VIEW)],
                      "PUT": [("FR-SYS", "audit", PermissionAction.CONFIGURE)]}

    def get(self, request):
        rows = SystemConfiguration.objects.filter(config_key__in=CONFIG_KEYS)
        return api_success([{"key": r.config_key, "value": r.config_value, "version": r.version,
            "effective_from": r.effective_from} for r in rows], request=request)

    def put(self, request):
        key = request.data.get("key")
        if key not in CONFIG_KEYS:
            raise serializers.ValidationError({"key": "Unsupported configuration key."})
        reason = serializers.CharField(max_length=500).run_validation(request.data.get("reason"))
        value = CONFIG_KEYS[key].run_validation(request.data.get("value"))
        with transaction.atomic():
            row, created = SystemConfiguration.objects.select_for_update().get_or_create(
                config_key=key, defaults={"config_value": value, "effective_from": timezone.now(),
                "created_by_id": request.user.id, "updated_by_id": request.user.id})
            previous = None if created else row.config_value
            if not created:
                row.config_value = value
                row.version += 1
                row.effective_from = timezone.now()
                row.updated_by_id = request.user.id
                row.save()
            record_audit_event(request=request, action="sys.configuration.changed", module_code="FR-SYS",
                resource_type="SystemConfiguration", resource_id=row.id, reason=reason,
                before_snapshot={"key": key, "value": previous},
                after_snapshot={"key": key, "value": value, "version": row.version})
        return api_success({"key": key, "value": value, "version": row.version}, request=request)

class SystemConfigurationHistoryView(SystemAccess):
    required_permissions = [("FR-SYS", "audit", PermissionAction.VIEW)]

    def get(self, request):
        from django.utils.dateparse import parse_date

        rows = (
            AuditEvent.objects.select_related("actor_user")
            .filter(
                module_code="FR-SYS",
                action="sys.configuration.changed",
                resource_type="SystemConfiguration",
            )
            .order_by("-event_time")
        )
        key_filter = (request.query_params.get("key") or "").strip()
        date_from = parse_date((request.query_params.get("date_from") or "").strip())
        date_to = parse_date((request.query_params.get("date_to") or "").strip())
        if date_from:
            rows = rows.filter(event_time__date__gte=date_from)
        if date_to:
            rows = rows.filter(event_time__date__lte=date_to)
        return api_success(
            [
                {
                    "id": str(r.id),
                    "time": r.event_time,
                    "actor_id": r.actor_user_id,
                    "actor_username": r.actor_user.username if r.actor_user_id else None,
                    "reason": r.reason,
                    "before": r.before_snapshot,
                    "after": r.after_snapshot,
                }
                for r in rows[:100]
                if (r.after_snapshot or {}).get("key") in CONFIG_KEYS
                and (not key_filter or (r.after_snapshot or {}).get("key") == key_filter)
            ],
            request=request,
        )


class SystemConfigurationRollbackView(SystemAccess):
    required_permissions = [("FR-SYS", "audit", PermissionAction.CONFIGURE)]

    def post(self, request):
        from uuid import UUID

        from django.shortcuts import get_object_or_404
        try:
            event_id = UUID(str(request.data.get("event_id", "")))
        except (ValueError, TypeError):
            raise serializers.ValidationError({"event_id": "Use a valid event identifier."}) from None
        event = get_object_or_404(AuditEvent, id=event_id, module_code="FR-SYS",
            action="sys.configuration.changed", resource_type="SystemConfiguration")
        previous = event.before_snapshot or {}
        key = previous.get("key")
        if key not in CONFIG_KEYS or previous.get("value") is None:
            raise serializers.ValidationError({"event_id": "No previous value is available."})
        reason = serializers.CharField(max_length=500).run_validation(request.data.get("reason"))
        value = CONFIG_KEYS[key].run_validation(previous["value"])
        with transaction.atomic():
            row = SystemConfiguration.objects.select_for_update().get(config_key=key)
            before = row.config_value
            row.config_value = value
            row.version += 1
            row.effective_from = timezone.now()
            row.updated_by_id = request.user.id
            row.save()
            record_audit_event(request=request, action="sys.configuration.changed", module_code="FR-SYS",
                resource_type="SystemConfiguration", resource_id=row.id, reason=reason,
                before_snapshot={"key": key, "value": before},
                after_snapshot={"key": key, "value": value, "version": row.version, "rollback_event": str(event.id)})
        return api_success({"key": key, "value": value, "version": row.version}, request=request)
