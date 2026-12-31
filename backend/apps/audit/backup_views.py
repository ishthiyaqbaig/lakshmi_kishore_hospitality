from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.views import APIView

from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import validate_idempotency_key
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .backup_serializers import (
    SystemBackupRunSerializer,
    SystemBackupScheduleSerializer,
    SystemRestoreDecisionSerializer,
    SystemRestoreRequestCreateSerializer,
    SystemRestoreRequestSerializer,
)
from .backup_services import (
    approve_restore,
    configure_backup_schedule,
    create_backup_request,
    reject_restore,
    request_restore,
)
from .models import SystemBackupRun, SystemBackupSchedule, SystemRestoreRequest


class _SystemPermissionView(APIView):
    permission_classes = [PortalPermission]
    allowed_workspaces = ("administration", "management")
    audit_module_code = "FR-SYS"


class SystemBackupListCreateView(_SystemPermissionView):
    serializer_class = SystemBackupRunSerializer
    permission_map = {
        "GET": [("FR-SYS", "backup", PermissionAction.VIEW)],
        "POST": [("FR-SYS", "backup", PermissionAction.CREATE)],
    }

    @extend_schema(tags=["FR-SYS Backup"], summary="List encrypted system backup history", responses={200: SystemBackupRunSerializer(many=True)})
    def get(self, request):
        rows = SystemBackupRun.objects.select_related("requested_by").all()
        return api_success(SystemBackupRunSerializer(rows, many=True).data, request=request)

    @extend_schema(tags=["FR-SYS Backup"], summary="Queue an encrypted system backup", responses={202: SystemBackupRunSerializer, 400: dict, 403: dict, 424: dict})
    def post(self, request):
        key = validate_idempotency_key(request.headers.get("Idempotency-Key"))
        run, created = create_backup_request(actor_user=request.user, idempotency_key=key)
        return api_success(
            SystemBackupRunSerializer(run).data,
            request=request,
            status=status.HTTP_202_ACCEPTED if created else status.HTTP_200_OK,
        )


class SystemBackupVerifyView(_SystemPermissionView):
    required_permissions = [("FR-SYS", "backup", PermissionAction.UPDATE)]
    serializer_class = SystemBackupRunSerializer

    @extend_schema(tags=["FR-SYS Backup"], summary="Queue checksum, authentication and archive verification", responses={202: dict, 403: dict, 404: dict})
    def post(self, request, backup_id):
        run = get_object_or_404(SystemBackupRun, id=backup_id)
        if run.status != "succeeded" or run.verification_status in ("retiring", "retired", "retirement_failed"):
            raise NextCareApiError(code="FR_SYS_BACKUP_NOT_READY", message="Only a completed backup can be verified.", status_code=409)
        from .tasks import verify_system_backup

        run.verification_status = "running"
        run.save(update_fields=["verification_status"])
        transaction.on_commit(lambda: verify_system_backup.delay(str(run.id), str(request.user.id)))
        return api_success({"backup_id": str(run.id), "verification_status": run.verification_status}, request=request, status=status.HTTP_202_ACCEPTED)


class SystemBackupScheduleView(_SystemPermissionView):
    permission_map = {
        "GET": [("FR-SYS", "backup", PermissionAction.VIEW)],
        "PUT": [("FR-SYS", "backup", PermissionAction.CONFIGURE)],
    }

    @extend_schema(tags=["FR-SYS Backup"], summary="Read the configured system backup schedule", responses={200: SystemBackupScheduleSerializer})
    def get(self, request):
        schedule = SystemBackupSchedule.objects.filter(schedule_key="default").first()
        if schedule is None:
            return api_success({"enabled": False, "interval_seconds": None, "retention_days": None, "next_run_at": None}, request=request)
        return api_success(SystemBackupScheduleSerializer(schedule).data, request=request)

    @extend_schema(tags=["FR-SYS Backup"], summary="Configure or disable scheduled backups", request=SystemBackupScheduleSerializer, responses={200: SystemBackupScheduleSerializer, 400: dict, 403: dict})
    def put(self, request):
        serializer = SystemBackupScheduleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        schedule = configure_backup_schedule(
            actor_user=request.user,
            enabled=serializer.validated_data["enabled"],
            interval_seconds=serializer.validated_data.get("interval_seconds"),
            retention_days=serializer.validated_data.get("retention_days"),
        )
        return api_success(SystemBackupScheduleSerializer(schedule).data, request=request)


class SystemRestoreRequestListCreateView(_SystemPermissionView):
    permission_map = {
        "GET": [("FR-SYS", "restore", PermissionAction.VIEW)],
        "POST": [("FR-SYS", "restore", PermissionAction.CREATE)],
    }

    @extend_schema(tags=["FR-SYS Backup"], summary="List controlled restore requests", responses={200: SystemRestoreRequestSerializer(many=True)})
    def get(self, request):
        rows = SystemRestoreRequest.objects.select_related("backup", "requested_by", "approved_by").all()
        return api_success(SystemRestoreRequestSerializer(rows, many=True).data, request=request)

    @extend_schema(tags=["FR-SYS Backup"], summary="Request restore to an allowlisted isolated target", request=SystemRestoreRequestCreateSerializer, responses={202: SystemRestoreRequestSerializer, 400: dict, 403: dict, 404: dict, 409: dict, 424: dict})
    def post(self, request):
        serializer = SystemRestoreRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key = validate_idempotency_key(request.headers.get("Idempotency-Key"))
        backup = get_object_or_404(SystemBackupRun, id=serializer.validated_data["backup_id"])
        restore_request, created = request_restore(
            backup=backup,
            actor_user=request.user,
            target_key=serializer.validated_data["target_key"],
            idempotency_key=key,
        )
        return api_success(
            SystemRestoreRequestSerializer(restore_request).data,
            request=request,
            status=status.HTTP_202_ACCEPTED if created else status.HTTP_200_OK,
        )


class SystemRestoreDecisionView(_SystemPermissionView):
    required_permissions = [("FR-SYS", "restore", PermissionAction.APPROVE)]

    def _decide(self, request, restore_id, approve):
        serializer = SystemRestoreDecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        restore_request = (
            SystemRestoreRequest.objects.select_related("backup", "requested_by", "approved_by")
            .filter(id=restore_id)
            .first()
        )
        if restore_request is None:
            raise NextCareApiError(code="FR_SYS_RESTORE_NOT_FOUND", message="Restore request was not found.", status_code=404)
        if approve:
            result = approve_restore(restore_request_id=restore_id, approver=request.user, reason=serializer.validated_data["reason"])
        else:
            result = reject_restore(restore_request_id=restore_id, reviewer=request.user, reason=serializer.validated_data["reason"])
        return api_success(SystemRestoreRequestSerializer(result).data, request=request, status=status.HTTP_202_ACCEPTED if approve else status.HTTP_200_OK)

    @extend_schema(tags=["FR-SYS Backup"], summary="Approve a restore with independent reviewer authorization", request=SystemRestoreDecisionSerializer, responses={202: SystemRestoreRequestSerializer, 403: dict, 404: dict, 409: dict})
    def post(self, request, restore_id):
        return self._decide(request, restore_id, True)

class SystemRestoreRejectView(SystemRestoreDecisionView):
    @extend_schema(tags=["FR-SYS Backup"], summary="Reject a pending restore request", request=SystemRestoreDecisionSerializer, responses={200: SystemRestoreRequestSerializer, 403: dict, 404: dict, 409: dict})
    def post(self, request, restore_id):
        return self._decide(request, restore_id, False)



class SystemBackupRetryView(_SystemPermissionView):
    required_permissions = [("FR-SYS", "backup", PermissionAction.CREATE)]
    serializer_class = SystemBackupRunSerializer

    @extend_schema(tags=["FR-SYS Backup"], summary="Retry a failed database and file-storage backup", responses={202: SystemBackupRunSerializer, 403: dict, 404: dict, 409: dict, 424: dict})
    def post(self, request, backup_id):
        import uuid as _uuid

        failed_run = get_object_or_404(SystemBackupRun, id=backup_id)
        if failed_run.status != "failed":
            raise NextCareApiError(
                code="FR_SYS_BACKUP_NOT_FAILED",
                message="Only a failed backup run can be retried.",
                status_code=409,
            )
        new_run, _ = create_backup_request(
            actor_user=request.user,
            idempotency_key=f"retry-{failed_run.id}-{_uuid.uuid4()}",
        )
        return api_success(
            SystemBackupRunSerializer(new_run).data,
            request=request,
            status=status.HTTP_202_ACCEPTED,
        )
