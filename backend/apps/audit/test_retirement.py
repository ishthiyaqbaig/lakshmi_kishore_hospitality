from datetime import timedelta
import pytest
from django.test import override_settings
from django.utils import timezone
from apps.audit.models import SystemBackupRun
from apps.iam.models import Permission, PermissionAction, RolePermission, ScopeType, UserSession
from apps.iam.test_security_integration import iam_fixture, iam_admin_client


@pytest.mark.db
def test_retirement_requires_opt_in_mfa_and_preserves_verified_copy(iam_fixture, iam_admin_client, tmp_path):
    f = iam_fixture
    p, _ = Permission.objects.get_or_create(module_code="FR-SYS", resource_code="backup", action=PermissionAction.CONFIGURE)
    RolePermission.objects.get_or_create(role=f["role_iam_admin"], permission=p, scope_type=ScopeType.HOSPITAL)
    now = timezone.now()
    old = SystemBackupRun.objects.create(idempotency_key="old", requested_by=f["admin_user"], trigger="manual",
        status="succeeded", verification_status="verified", retention_expires_at=now - timedelta(days=1), storage_alias="backup")
    old.object_name = f"fr-sys/{old.id}.ncbackup"
    old.save(update_fields=["object_name"])
    path = f"/api/v1/audit/backups/{old.id}/retire/"
    storages = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "backup": {"BACKEND": "django.core.files.storage.FileSystemStorage", "OPTIONS": {"location": str(tmp_path)}}}
    with override_settings(STORAGES=storages, FR_SYS_BACKUP_STORAGE_ALIAS="backup", FR_SYS_BACKUP_PURGE_ENABLED=False):
        assert iam_admin_client.post(path, {"reason": "Synthetic"}, format="json").status_code == 403
        with override_settings(FR_SYS_BACKUP_PURGE_ENABLED=True):
            assert iam_admin_client.post(path, {"reason": "Synthetic"}, format="json").status_code == 403
            UserSession.objects.filter(user=f["admin_user"]).update(auth_strength="mfa")
            assert iam_admin_client.post(path, {"reason": "Synthetic"}, format="json").status_code == 400
            SystemBackupRun.objects.create(idempotency_key="new", requested_by=f["admin_user"], trigger="manual",
                status="succeeded", verification_status="verified", retention_expires_at=now + timedelta(days=1))
            artifact = tmp_path / old.object_name
            artifact.parent.mkdir(parents=True)
            artifact.write_bytes(b"synthetic artifact")
            assert iam_admin_client.post(path, {"reason": "Synthetic"}, format="json").status_code == 200
            assert not artifact.exists()
            old.refresh_from_db()
            assert old.verification_status == "retired"
