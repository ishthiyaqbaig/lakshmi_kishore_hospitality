import hashlib
import io
import os
import tempfile
import threading
import time
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import (
    AuditEvent,
    SystemBackupRun,
    SystemBackupStatus,
    SystemRestoreRequest,
    SystemRestoreStatus,
)
from apps.common.exceptions import NextCareApiError
from apps.iam.models import (
    AccountState,
    IdentityType,
    Permission,
    PermissionAction,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)


class BackupConfigurationTests(SimpleTestCase):
    def test_missing_backup_configuration_fails_closed(self):
        from .backup_services import _backup_prerequisites

        with override_settings(
            FR_SYS_BACKUP_STORAGE_ALIAS="",
            FR_SYS_BACKUP_ENCRYPTION_KEY="",
            FR_SYS_DOCUMENT_BACKUP_SOURCES="",
        ), self.assertRaises(NextCareApiError) as raised:
            _backup_prerequisites()
        self.assertEqual(raised.exception.status_code, 424)

    def test_changed_encrypted_artifact_fails_checksum_and_hmac_before_restore(self):
        from .backup_services import _download_artifact

        secret = "synthetic-backup-key-" * 2
        original = b"synthetic encrypted artifact"
        from .backup_services import _authenticate_file

        with tempfile.TemporaryDirectory() as temp_dir:
            original_path = os.path.join(temp_dir, "original.enc")
            with open(original_path, "wb") as stream:
                stream.write(original)
            run = SimpleNamespace(
                storage_alias="backup",
                object_name="fr-sys/synthetic.ncbackup",
                sha256=hashlib.sha256(original).hexdigest(),
                authentication_tag=_authenticate_file(original_path, secret),
            )

            class TamperedStorage:
                def open(self, _name, _mode):
                    return io.BytesIO(original[:-1] + b"!")

            with (
                override_settings(
                    FR_SYS_BACKUP_STORAGE_ALIAS="backup",
                    FR_SYS_BACKUP_ENCRYPTION_KEY=secret,
                    FR_SYS_DOCUMENT_BACKUP_SOURCES='[{"name":"docs","storage_alias":"source"}]',
                    STORAGES={"default": {}, "backup": {}, "source": {}},
                ),
                patch.object(settings, "DATABASES", {"default": {"ENGINE": "django.db.backends.postgresql", "NAME": "app"}}),
                patch("apps.audit.backup_services.storages", {"backup": TamperedStorage()}),
                self.assertRaises(NextCareApiError) as raised,
            ):
                _download_artifact(run, temp_dir)
        self.assertEqual(raised.exception.code, "FR_SYS_BACKUP_INTEGRITY_FAILED")

    def test_production_regular_and_application_database_targets_are_rejected(self):
        from .backup_services import resolve_restore_target

        raw_targets = {
            "production": {
                "isolated": True,
                "environment": "production",
                "database": "prod",
                "host": "prod-db",
                "port": "5432",
                "user": "restore",
                "password_env": "SYS_TEST_RESTORE_PASSWORD",
                "document_storage_alias": "isolated-docs",
                "document_prefix": "restore-run",
            },
            "regular": {
                "isolated": False,
                "environment": "sandbox",
                "database": "sandbox",
            },
            "same-db": {
                "isolated": True,
                "environment": "sandbox",
                "database": "nextcare_test",
                "host": "127.0.0.1",
                "port": "5432",
                "user": "restore",
                "password_env": "SYS_TEST_RESTORE_PASSWORD",
                "document_storage_alias": "isolated-docs",
                "document_prefix": "restore-run",
            },
        }
        with (
            patch.dict(os.environ, {"SYS_TEST_RESTORE_PASSWORD": "injected-test-secret"}),
            override_settings(
                FR_SYS_RESTORE_TARGETS=__import__("json").dumps(raw_targets),
                STORAGES={"default": {}, "isolated-docs": {}},
            ),
            patch.object(settings, "DATABASES", {"default": {"NAME": "nextcare_test", "HOST": "127.0.0.1", "PORT": "5432"}}),
        ):
            for key in ("production", "regular", "same-db"):
                with self.subTest(target=key), self.assertRaises(NextCareApiError):
                    resolve_restore_target(key)

    def test_injected_isolated_target_is_allowlisted(self):
        from .backup_services import resolve_restore_target

        targets = {
            "ci-isolated": {
                "isolated": True,
                "environment": "ci",
                "database": "nextcare_restore_ci",
                "host": "restore-db",
                "port": "5432",
                "user": "restore_worker",
                "password_env": "SYS_TEST_RESTORE_PASSWORD",
                "document_storage_alias": "isolated-docs",
                "document_prefix": "drills/synthetic",
            }
        }
        with (
            patch.dict(os.environ, {"SYS_TEST_RESTORE_PASSWORD": "injected-test-secret"}),
            override_settings(
                FR_SYS_RESTORE_TARGETS=__import__("json").dumps(targets),
                STORAGES={"default": {}, "isolated-docs": {}},
            ),
            patch.object(settings, "DATABASES", {"default": {"NAME": "application", "HOST": "app-db", "PORT": "5432"}}),
        ):
            resolved = resolve_restore_target("ci-isolated")
        self.assertEqual(resolved["environment"], "ci")
        self.assertNotIn("password", resolved)


class SystemBackupWorkflowTests(TestCase):
    def _actor(self, username, permissions=()):
        user = User.objects.create_user(
            username=username,
            password="TestOnly!9876",
            first_name="System",
            identity_type=IdentityType.STAFF,
            account_state=AccountState.ACTIVE,
            is_active=True,
        )
        role = Role.objects.create(
            code=f"SYS-{uuid.uuid4().hex[:12]}",
            name=f"System {username}",
            is_system_role=True,
            is_active=True,
        )
        for resource, action in permissions:
            permission, _ = Permission.objects.get_or_create(
                module_code="FR-SYS", resource_code=resource, action=action
            )
            RolePermission.objects.get_or_create(
                role=role, permission=permission, scope_type=ScopeType.HOSPITAL
            )
        workspace, _ = Workspace.objects.get_or_create(
            slug="administration",
            defaults={
                "portal_index": 0,
                "name": "Administration",
                "audience": "staff",
                "accent_hex": "#102D43",
                "requires_grant": True,
                "is_enabled": True,
            },
        )
        from apps.administration.models import Department, HospitalProfile

        hospital, _ = HospitalProfile.objects.get_or_create(
            hospital_code="SYS-TEST", defaults={"hospital_name": "Synthetic audit hospital"}
        )
        department, _ = Department.objects.get_or_create(
            hospital=hospital, code="SYS-TEST", defaults={"name": "Synthetic administration"}
        )
        role_link = UserRole.objects.create(
            department=department,
            user=user, role=role, valid_from=timezone.now(), assigned_by=user, is_active=True
        )
        grant = WorkspaceGrant.objects.create(
            user_role=role_link,
            workspace=workspace,
            valid_from=timezone.now(),
            approved_by=user,
        )
        client = APIClient()
        client.force_authenticate(user=user, token=SimpleNamespace(active_grant_id=grant.id))
        return user, client

    def test_backup_api_denies_ungranted_user(self):
        _, client = self._actor("sys-no-backup-perm")
        self.assertEqual(client.get("/api/v1/audit/backups/").status_code, 403)
        self.assertEqual(client.get("/api/v1/audit/restores/").status_code, 403)

    @override_settings(FR_SYS_BACKUP_STORAGE_ALIAS="backup", FR_SYS_BACKUP_ENCRYPTION_KEY="x" * 40, FR_SYS_DOCUMENT_BACKUP_SOURCES='[{"name":"docs","storage_alias":"source"}]')
    def test_backup_request_is_idempotent_and_audited(self):
        from . import backup_services
        from .tasks import run_system_backup

        actor, client = self._actor(
            "sys-backup-operator",
            [("backup", PermissionAction.CREATE)],
        )
        with (
            patch.object(backup_services, "_backup_prerequisites", return_value=("backup", "x" * 40, [{"name": "docs", "storage_alias": "source"}], {"ENGINE": "postgresql", "NAME": "db"})),
            patch.object(run_system_backup, "delay") as enqueue,
            self.captureOnCommitCallbacks(execute=True),
        ):
            first = client.post(
                "/api/v1/audit/backups/",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY="sys-backup-idem-001",
            )
            replay = client.post(
                "/api/v1/audit/backups/",
                {},
                format="json",
                HTTP_IDEMPOTENCY_KEY="sys-backup-idem-001",
            )
        self.assertEqual(first.status_code, 202)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(first.json()["data"]["id"], replay.json()["data"]["id"])
        self.assertEqual(enqueue.call_count, 1)
        self.assertTrue(AuditEvent.objects.filter(action="sys.backup.requested", actor_user=actor).exists())

    def test_configurable_schedule_records_retention_without_deletion_policy(self):
        from . import backup_services

        actor, client = self._actor(
            "sys-backup-scheduler",
            [("backup", PermissionAction.CONFIGURE)],
        )
        with (
            patch.object(backup_services, "_backup_prerequisites", return_value=("backup", "x" * 40, [{"name": "docs", "storage_alias": "source"}], {"ENGINE": "postgresql", "NAME": "db"})),
            patch.object(backup_services, "_binary", return_value="configured-tool"),
        ):
            response = client.put(
                "/api/v1/audit/backups/schedule/",
                {"enabled": True, "interval_seconds": 3600, "retention_days": 30},
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["retention_days"], 30)
        self.assertTrue(AuditEvent.objects.filter(action="sys.backup.schedule_configured", actor_user=actor).exists())

    def test_restore_requires_separate_approval_and_records_evidence(self):
        from . import backup_services

        requester, requester_client = self._actor("sys-restore-requester", [("restore", PermissionAction.CREATE)])
        approver, approver_client = self._actor("sys-restore-approver", [("restore", PermissionAction.APPROVE)])
        backup = SystemBackupRun.objects.create(
            idempotency_key="fixture:verified-backup",
            trigger="manual",
            requested_by=requester,
            status=SystemBackupStatus.SUCCEEDED,
            storage_alias="backup",
            object_name="fr-sys/synthetic.ncbackup",
            sha256=hashlib.sha256(b"synthetic encrypted backup").hexdigest(),
            authentication_tag="a" * 64,
            verification_status="verified",
        )
        target = {
            "isolated": True,
            "environment": "ci",
            "database": "isolated_restore",
            "host": "127.0.0.2",
            "port": "5432",
            "user": "restore_user",
            "password_env": "SYS_TEST_RESTORE_PASSWORD",
            "document_storage_alias": "restore-docs",
            "document_prefix": "isolated/run-1",
        }
        with (
            patch.object(backup_services, "_backup_prerequisites", return_value=("backup", "x" * 40, [{"name": "docs", "storage_alias": "source"}], {"ENGINE": "postgresql", "NAME": "application"})),
            patch.object(backup_services, "resolve_restore_target", return_value=target),
            patch.object(backup_services, "enqueue_restore"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            requested = requester_client.post(
                "/api/v1/audit/restores/",
                {"backup_id": str(backup.id), "target_key": "isolated-ci"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="restore-idem-001",
            )
            self.assertEqual(requested.status_code, 202, requested.content)
            restore_id = requested.json()["data"]["id"]
            self_denied = requester_client.post(
                f"/api/v1/audit/restores/{restore_id}/approve/",
                {"reason": "Self approval test"},
                format="json",
            )
            self.assertEqual(self_denied.status_code, 403)
            pending = SystemRestoreRequest.objects.get(id=restore_id)
            self.assertEqual(pending.status, SystemRestoreStatus.PENDING_APPROVAL)
            approved_response = approver_client.post(
                f"/api/v1/audit/restores/{restore_id}/approve/",
                {"reason": "Synthetic isolated restore drill"},
                format="json",
            )
            self.assertEqual(approved_response.status_code, 202, approved_response.content)
            approved = SystemRestoreRequest.objects.get(id=restore_id)
        self.assertEqual(approved.approved_by_id, approver.id)
        self.assertNotEqual(approved.requested_by_id, approved.approved_by_id)

        def isolated_postgres_utility(command, **_kwargs):
            if command[0] == "psql":
                return SimpleNamespace(returncode=0, stdout=b"1\n", stderr=b"")
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

        with (
            patch.dict(os.environ, {target["password_env"]: "synthetic-restore-secret"}),
            override_settings(
                FR_SYS_PG_RESTORE_BINARY="pg_restore",
                FR_SYS_PSQL_BINARY="psql",
            ),
            patch.object(backup_services, "_backup_prerequisites", return_value=("backup", "x" * 40, [{"name": "docs", "storage_alias": "source"}], {"ENGINE": "postgresql", "NAME": "application"})),
            patch.object(backup_services, "resolve_restore_target", return_value=target),
            patch.object(backup_services, "_decrypt_and_check", return_value=("synthetic.tar", "synthetic.dump", [{"archive_name": "documents/docs/a.txt"}])),
            patch.object(backup_services, "_binary", side_effect=lambda name: getattr(backup_services.settings, name)),
            patch.object(backup_services, "subprocess") as subprocess,
            patch.object(backup_services, "_restore_documents", return_value=1),
        ):
            subprocess.run.side_effect = isolated_postgres_utility
            evidence = backup_services.perform_restore(approved)
        self.assertEqual(evidence.status, SystemRestoreStatus.SUCCEEDED)
        self.assertEqual(evidence.verification_evidence["restored_table_count"], 1)
        self.assertEqual(evidence.verification_evidence["restored_document_count"], 1)
        self.assertEqual(subprocess.run.call_count, 2)
        restore_command = subprocess.run.call_args_list[0].args[0]
        verify_command = subprocess.run.call_args_list[1].args[0]
        self.assertEqual(restore_command[0], "pg_restore")
        self.assertIn("--single-transaction", restore_command)
        self.assertIn(target["database"], restore_command)
        self.assertEqual(verify_command[0], "psql")
        self.assertEqual(
            subprocess.run.call_args_list[0].kwargs["env"]["PGPASSWORD"],
            "synthetic-restore-secret",
        )
        self.assertNotIn("synthetic-restore-secret", restore_command)
        self.assertTrue(AuditEvent.objects.filter(action="sys.restore.completed", resource_id=approved.id).exists())


@pytest.mark.django_db(transaction=True)
def test_backup_execution_claim_is_concurrency_safe():
    from concurrent.futures import ThreadPoolExecutor

    from django.db import connections

    from . import backup_services

    actor = User.objects.create_user(
        username="sys-backup-concurrency",
        password="TestOnly!9876",
        first_name="System",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    run = SystemBackupRun.objects.create(
        idempotency_key="fixture:concurrent-backup",
        trigger="manual",
        requested_by=actor,
    )
    started = threading.Event()
    release = threading.Event()
    calls = []

    def perform_once(record):
        calls.append(record.id)
        started.set()
        release.wait(timeout=5)
        record.status = SystemBackupStatus.SUCCEEDED
        record.save(update_fields=["status"])
        return record

    def execute():
        try:
            return backup_services.run_backup(run.id).status
        finally:
            connections.close_all()

    with (
        patch.object(backup_services, "perform_backup", side_effect=perform_once),
        ThreadPoolExecutor(max_workers=2) as workers,
    ):
        first = workers.submit(execute)
        assert started.wait(timeout=5)
        second = workers.submit(execute)
        time.sleep(0.1)
        release.set()
        statuses = (first.result(timeout=10), second.result(timeout=10))
    assert calls == [run.id]
    assert SystemBackupRun.objects.get(id=run.id).status == SystemBackupStatus.SUCCEEDED
    assert all(status in {SystemBackupStatus.RUNNING, SystemBackupStatus.SUCCEEDED} for status in statuses)


@pytest.mark.django_db
def test_synthetic_postgres_and_document_backup_encrypts_and_verifies(tmp_path):
    import subprocess

    from django.core.files.storage import FileSystemStorage

    from . import backup_services
    from .backup_serializers import SystemBackupRunSerializer

    user = User.objects.create_user(
        username="sys-backup-synthetic",
        password="TestOnly!9876",
        first_name="Synthetic",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    source_root = tmp_path / "source-documents"
    backup_root = tmp_path / "encrypted-backups"
    source_root.mkdir()
    (source_root / "synthetic.txt").write_text("synthetic document payload", encoding="utf-8")
    storage_map = {
        "source": FileSystemStorage(location=str(source_root)),
        "backup": FileSystemStorage(location=str(backup_root)),
    }
    run = SystemBackupRun.objects.create(
        idempotency_key="fixture:synthetic-backup",
        trigger="manual",
        requested_by=user,
    )
    secret = "synthetic-ci-encryption-key-000000000000"
    document_sources = [{"name": "test-documents", "storage_alias": "source"}]
    database = {"ENGINE": "django.db.backends.postgresql", "NAME": "synthetic_source"}
    real_run = subprocess.run

    def fake_postgres_utility(command, **kwargs):
        if command[0] == "pg_dump":
            dump_path = command[command.index("--file") + 1]
            with open(dump_path, "wb") as stream:
                stream.write(b"synthetic postgres custom archive")
            return subprocess.CompletedProcess(command, 0, b"", b"")
        if command[0] == "pg_restore":
            return subprocess.CompletedProcess(command, 0, b"synthetic archive listing", b"")
        return real_run(command, **kwargs)

    with (
        override_settings(
            FR_SYS_BACKUP_STORAGE_ALIAS="backup",
            FR_SYS_BACKUP_ENCRYPTION_KEY=secret,
            FR_SYS_OPENSSL_BINARY="openssl",
            FR_SYS_PG_DUMP_BINARY="pg_dump",
            FR_SYS_PG_RESTORE_BINARY="pg_restore",
        ),
        patch.object(backup_services, "_backup_prerequisites", return_value=("backup", secret, document_sources, database)),
        patch.object(backup_services, "_binary", side_effect=lambda name: getattr(backup_services.settings, name)),
        patch.object(backup_services, "storages", storage_map),
        patch.object(backup_services.subprocess, "run", side_effect=fake_postgres_utility),
    ):
        completed = backup_services.perform_backup(run)
        verified = backup_services.verify_backup(completed, actor_user=user)

    artifact = backup_root / completed.object_name
    encrypted_bytes = artifact.read_bytes()
    assert completed.status == SystemBackupStatus.SUCCEEDED
    assert completed.verification_status == "verified"
    assert encrypted_bytes.startswith(b"Salted__")
    assert b"synthetic document payload" not in encrypted_bytes
    assert verified["verification_status"] == "verified"
    assert completed.document_manifest[0]["sha256"] == hashlib.sha256(
        b"synthetic document payload"
    ).hexdigest()
    public_history = SystemBackupRunSerializer(completed).data
    assert public_history["document_count"] == 1
    assert "document_manifest" not in public_history and "object_name" not in public_history
    assert AuditEvent.objects.filter(action="sys.backup.completed", resource_id=run.id).exists()
    assert AuditEvent.objects.filter(action="sys.backup.verified", resource_id=run.id).exists()
