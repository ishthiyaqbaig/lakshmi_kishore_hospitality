"""Fail-closed encrypted FR-SYS backup and isolated restore contracts."""

import hashlib
import hmac
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import uuid
from datetime import timedelta
from functools import partial
from pathlib import PurePosixPath

from django.conf import settings
from django.core.files import File
from django.core.files.storage import storages
from django.db import transaction
from django.utils import timezone

from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError

from .models import (
    SystemBackupRun,
    SystemBackupSchedule,
    SystemBackupStatus,
    SystemRestoreRequest,
    SystemRestoreStatus,
)

_BUFFER_SIZE = 1024 * 1024
_ALLOWED_RESTORE_ENVIRONMENTS = frozenset({"isolated", "sandbox", "test", "ci"})


def _unavailable(code, message):
    raise NextCareApiError(code=code, message=message, status_code=424)


def _json_setting(name, expected_type):
    raw = getattr(settings, name, "")
    if not isinstance(raw, str) or not raw.strip():
        _unavailable("FR_SYS_BACKUP_CONFIGURATION_REQUIRED", f"{name} must be configured.")
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        _unavailable("FR_SYS_BACKUP_CONFIGURATION_INVALID", f"{name} must contain valid JSON.")
    if not isinstance(value, expected_type):
        _unavailable("FR_SYS_BACKUP_CONFIGURATION_INVALID", f"{name} has an invalid structure.")
    return value


def _safe_process_environment():
    allowed = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG", "LC_ALL")
    return {key: os.environ[key] for key in allowed if os.environ.get(key)}


def _backup_prerequisites():
    alias = getattr(settings, "FR_SYS_BACKUP_STORAGE_ALIAS", "").strip()
    secret = getattr(settings, "FR_SYS_BACKUP_ENCRYPTION_KEY", "")
    sources = _json_setting("FR_SYS_DOCUMENT_BACKUP_SOURCES", list)
    if not alias or alias not in settings.STORAGES:
        _unavailable("FR_SYS_BACKUP_STORAGE_UNAVAILABLE", "An explicit backup storage alias is required.")
    if not isinstance(secret, str) or len(secret.encode("utf-8")) < 32:
        _unavailable("FR_SYS_BACKUP_ENCRYPTION_UNAVAILABLE", "A protected backup encryption key of at least 32 bytes is required.")
    if not sources:
        _unavailable("FR_SYS_DOCUMENT_BACKUP_SOURCES_REQUIRED", "At least one document backup source must be configured.")
    database = settings.DATABASES.get("default", {})
    if "postgresql" not in database.get("ENGINE", ""):
        _unavailable("FR_SYS_POSTGRES_BACKUP_UNAVAILABLE", "FR-SYS backups require PostgreSQL.")
    for source in sources:
        if not isinstance(source, dict) or not all(source.get(key) for key in ("name", "storage_alias")):
            _unavailable("FR_SYS_DOCUMENT_BACKUP_CONFIGURATION_INVALID", "Each document source needs a name and storage alias.")
        source_name = PurePosixPath(str(source["name"]))
        if source_name.is_absolute() or len(source_name.parts) != 1 or ".." in source_name.parts:
            _unavailable("FR_SYS_DOCUMENT_BACKUP_CONFIGURATION_INVALID", "Document source names must be simple path components.")
        if source["storage_alias"] not in settings.STORAGES:
            _unavailable("FR_SYS_DOCUMENT_BACKUP_STORAGE_UNAVAILABLE", "A configured document storage alias is unavailable.")
    return alias, secret, sources, database


def _hmac_key(secret):
    return hmac.new(secret.encode("utf-8"), b"nextcare-fr-sys-backup-auth-v1", hashlib.sha256).digest()


def _hash_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(_BUFFER_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _authenticate_file(path, secret):
    digest = hmac.new(_hmac_key(secret), digestmod=hashlib.sha256)
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(_BUFFER_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run_crypto(*args, secret):
    env = _safe_process_environment()
    env["FR_SYS_BACKUP_ENCRYPTION_KEY"] = secret
    executable = getattr(settings, "FR_SYS_OPENSSL_BINARY", "").strip()
    if not executable:
        _unavailable("FR_SYS_OPENSSL_UNAVAILABLE", "An OpenSSL executable must be configured.")
    try:
        result = subprocess.run(
            [executable, "enc", *args, "-pbkdf2", "-iter", "600000", "-pass", "env:FR_SYS_BACKUP_ENCRYPTION_KEY"],
            env=env,
            capture_output=True,
            check=False,
            timeout=3600,
        )
    except (OSError, subprocess.TimeoutExpired):
        _unavailable("FR_SYS_OPENSSL_UNAVAILABLE", "The configured encryption utility could not complete the operation.")
    if result.returncode:
        _unavailable("FR_SYS_BACKUP_CRYPTO_FAILED", "Backup encryption or decryption failed.")


def _walk_storage(storage, prefix):
    clean_prefix = str(PurePosixPath(prefix or ""))
    if clean_prefix == ".":
        clean_prefix = ""
    if ".." in PurePosixPath(clean_prefix).parts:
        _unavailable("FR_SYS_DOCUMENT_BACKUP_PATH_INVALID", "Document backup prefixes cannot traverse parent paths.")
    try:
        directories, files = storage.listdir(clean_prefix)
    except (NotImplementedError, OSError, ValueError):
        _unavailable("FR_SYS_DOCUMENT_BACKUP_LIST_UNAVAILABLE", "Configured document storage must support listing.")
    for filename in files:
        yield f"{clean_prefix}/{filename}".lstrip("/")
    for dirname in directories:
        child = f"{clean_prefix}/{dirname}".strip("/")
        yield from _walk_storage(storage, child)


def _add_documents(archive, sources):
    manifest = []
    for source in sources:
        storage = storages[source["storage_alias"]]
        prefix = source.get("prefix", "")
        for name in sorted(_walk_storage(storage, prefix)):
            relative = PurePosixPath(name)
            if relative.is_absolute() or ".." in relative.parts:
                _unavailable("FR_SYS_DOCUMENT_BACKUP_PATH_INVALID", "Document object names must be relative and traversal-free.")
            with storage.open(name, "rb") as source_stream, tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as payload:
                digest = hashlib.sha256()
                size = 0
                for chunk in iter(lambda: source_stream.read(_BUFFER_SIZE), b""):
                    digest.update(chunk)
                    size += len(chunk)
                    payload.write(chunk)
                payload.seek(0)
                archive_name = f"documents/{source['name']}/{relative.as_posix()}"
                info = tarfile.TarInfo(archive_name)
                info.size = size
                info.mode = 0o600
                archive.addfile(info, payload)
            manifest.append({"source": source["name"], "name": relative.as_posix(), "archive_name": archive_name, "size": size, "sha256": digest.hexdigest()})
    return manifest


def _database_env(database):
    env = _safe_process_environment()
    values = {
        "PGHOST": database.get("HOST", ""),
        "PGPORT": str(database.get("PORT", "")),
        "PGUSER": database.get("USER", ""),
        "PGDATABASE": database.get("NAME", ""),
        "PGPASSWORD": database.get("PASSWORD", ""),
        "PGCONNECT_TIMEOUT": "10",
    }
    env.update({key: value for key, value in values.items() if value})
    return env


def _binary(name):
    configured = getattr(settings, name, "").strip()
    if not configured or (shutil.which(configured) is None and not os.path.isfile(configured)):
        _unavailable("FR_SYS_BACKUP_POSTGRES_TOOLS_UNAVAILABLE", f"{name} must name an available PostgreSQL utility.")
    return configured


def perform_backup(run):
    alias, secret, sources, database = _backup_prerequisites()
    backup_storage = storages[alias]
    dump_binary = _binary("FR_SYS_PG_DUMP_BINARY")
    with tempfile.TemporaryDirectory(prefix="nextcare-fr-sys-") as temp_dir:
        if os.name != "nt":
            os.chmod(temp_dir, 0o700)
        dump_path = os.path.join(temp_dir, "postgres.dump")
        bundle_path = os.path.join(temp_dir, "backup.tar.gz")
        encrypted_path = os.path.join(temp_dir, "backup.enc")
        command = [dump_binary, "--no-password", "--format=custom", "--no-owner", "--no-privileges", "--file", dump_path]
        if database.get("HOST"):
            command.extend(["--host", str(database["HOST"])])
        if database.get("PORT"):
            command.extend(["--port", str(database["PORT"])])
        if database.get("USER"):
            command.extend(["--username", str(database["USER"])])
        command.append(str(database["NAME"]))
        try:
            completed = subprocess.run(command, env=_database_env(database), capture_output=True, check=False, timeout=7200)
        except (OSError, subprocess.TimeoutExpired):
            _unavailable("FR_SYS_PG_DUMP_FAILED", "PostgreSQL backup could not complete.")
        if completed.returncode or not os.path.isfile(dump_path):
            _unavailable("FR_SYS_PG_DUMP_FAILED", "PostgreSQL backup could not complete.")
        with tarfile.open(bundle_path, "w:gz") as archive:
            archive.add(dump_path, arcname="postgres.dump", recursive=False)
            manifest = _add_documents(archive, sources)
            manifest_info = tarfile.TarInfo("manifest.json")
            manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
            manifest_info.size = len(manifest_bytes)
            manifest_info.mode = 0o600
            import io

            archive.addfile(manifest_info, io.BytesIO(manifest_bytes))
        _run_crypto("-aes-256-cbc", "-salt", "-in", bundle_path, "-out", encrypted_path, secret=secret)
        object_name = f"fr-sys/{run.id}.ncbackup"
        try:
            with open(encrypted_path, "rb") as encrypted:
                saved_name = backup_storage.save(object_name, File(encrypted))
        except (OSError, ValueError):
            _unavailable("FR_SYS_BACKUP_STORAGE_WRITE_FAILED", "Encrypted backup storage could not accept the artifact.")
        run.storage_alias = alias
        run.object_name = saved_name
        run.source_database = str(database["NAME"])
        run.byte_size = os.path.getsize(encrypted_path)
        run.sha256 = _hash_file(encrypted_path)
        run.authentication_tag = _authenticate_file(encrypted_path, secret)
        run.document_manifest = manifest
        schedule = SystemBackupSchedule.objects.filter(schedule_key="default").first()
        if schedule and schedule.retention_days:
            run.retention_expires_at = timezone.now() + timedelta(days=schedule.retention_days)
        run.status = SystemBackupStatus.SUCCEEDED
        run.verification_status = "pending"
        run.completed_at = timezone.now()
        run.save(update_fields=[
            "storage_alias", "object_name", "source_database", "byte_size", "sha256",
            "authentication_tag", "document_manifest", "retention_expires_at", "status",
            "verification_status", "completed_at",
        ])
        record_audit_event(
            actor_user=run.requested_by,
            action="sys.backup.completed",
            module_code="FR-SYS",
            resource_type="SystemBackupRun",
            resource_id=run.id,
            after_snapshot={"trigger": run.trigger, "status": run.status, "sha256": run.sha256, "byte_size": run.byte_size},
        )
    return run


def _download_artifact(run, temp_dir):
    alias, secret, _, _ = _backup_prerequisites()
    if run.storage_alias != alias or not run.object_name or not run.sha256 or not run.authentication_tag:
        _unavailable("FR_SYS_BACKUP_METADATA_INVALID", "Backup metadata is incomplete or storage identity changed.")
    encrypted_path = os.path.join(temp_dir, "backup.enc")
    digest = hashlib.sha256()
    mac = hmac.new(_hmac_key(secret), digestmod=hashlib.sha256)
    try:
        with storages[alias].open(run.object_name, "rb") as source, open(encrypted_path, "wb") as target:
            for chunk in iter(lambda: source.read(_BUFFER_SIZE), b""):
                digest.update(chunk)
                mac.update(chunk)
                target.write(chunk)
    except (OSError, ValueError):
        _unavailable("FR_SYS_BACKUP_ARTIFACT_UNAVAILABLE", "Encrypted backup artifact could not be read.")
    if not hmac.compare_digest(digest.hexdigest(), run.sha256) or not hmac.compare_digest(mac.hexdigest(), run.authentication_tag):
        _unavailable("FR_SYS_BACKUP_INTEGRITY_FAILED", "Backup checksum or authentication verification failed.")
    return encrypted_path, secret


def _decrypt_and_check(run, temp_dir):
    encrypted_path, secret = _download_artifact(run, temp_dir)
    bundle_path = os.path.join(temp_dir, "verified.tar.gz")
    _run_crypto("-d", "-aes-256-cbc", "-in", encrypted_path, "-out", bundle_path, secret=secret)
    try:
        with tarfile.open(bundle_path, "r:gz") as archive:
            members = archive.getmembers()
            names = {member.name for member in members}
            if "postgres.dump" not in names or "manifest.json" not in names:
                _unavailable("FR_SYS_BACKUP_ARCHIVE_INVALID", "Backup package is missing required PostgreSQL or manifest content.")
            manifest = json.load(archive.extractfile("manifest.json"))
            if not isinstance(manifest, list):
                _unavailable("FR_SYS_BACKUP_ARCHIVE_INVALID", "Backup document manifest is invalid.")
            for item in manifest:
                if not isinstance(item, dict) or item.get("archive_name") not in names:
                    _unavailable("FR_SYS_BACKUP_ARCHIVE_INVALID", "Backup document manifest does not match package content.")
                payload = archive.extractfile(item["archive_name"])
                digest = hashlib.sha256()
                size = 0
                for chunk in iter(partial(payload.read, _BUFFER_SIZE), b""):
                    digest.update(chunk)
                    size += len(chunk)
                if size != item.get("size") or not hmac.compare_digest(digest.hexdigest(), item.get("sha256", "")):
                    _unavailable("FR_SYS_BACKUP_INTEGRITY_FAILED", "A configured document backup failed integrity verification.")
            dump_path = os.path.join(temp_dir, "postgres.dump")
            with archive.extractfile("postgres.dump") as source, open(dump_path, "wb") as target:
                shutil.copyfileobj(source, target, _BUFFER_SIZE)
    except (OSError, tarfile.TarError, json.JSONDecodeError, AttributeError, TypeError):
        _unavailable("FR_SYS_BACKUP_ARCHIVE_INVALID", "Backup package could not be validated.")
    list_binary = _binary("FR_SYS_PG_RESTORE_BINARY")
    try:
        listing = subprocess.run([list_binary, "--list", dump_path], capture_output=True, check=False, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        _unavailable("FR_SYS_BACKUP_ARCHIVE_INVALID", "PostgreSQL archive verification could not complete.")
    if listing.returncode or not listing.stdout.strip():
        _unavailable("FR_SYS_BACKUP_ARCHIVE_INVALID", "PostgreSQL archive verification failed.")
    return bundle_path, dump_path, manifest


def verify_backup(run, *, actor_user):
    if run.status != SystemBackupStatus.SUCCEEDED:
        _unavailable("FR_SYS_BACKUP_NOT_READY", "Only a completed backup can be verified.")
    with tempfile.TemporaryDirectory(prefix="nextcare-fr-sys-verify-") as temp_dir:
        if os.name != "nt":
            os.chmod(temp_dir, 0o700)
        _decrypt_and_check(run, temp_dir)
    run.last_verified_at = timezone.now()
    run.verification_status = "verified"
    run.save(update_fields=["last_verified_at", "verification_status"])
    record_audit_event(
        actor_user=actor_user,
        action="sys.backup.verified",
        module_code="FR-SYS",
        resource_type="SystemBackupRun",
        resource_id=run.id,
        after_snapshot={"verification_status": run.verification_status, "sha256": run.sha256},
    )
    return {"backup_id": str(run.id), "verification_status": run.verification_status, "sha256": run.sha256}


def resolve_restore_target(target_key):
    targets = _json_setting("FR_SYS_RESTORE_TARGETS", dict)
    target = targets.get(target_key)
    if not isinstance(target, dict) or target.get("isolated") is not True:
        _unavailable("FR_SYS_RESTORE_TARGET_NOT_ALLOWED", "Restore target is not explicitly allowlisted as isolated.")
    environment = str(target.get("environment", "")).lower()
    if environment not in _ALLOWED_RESTORE_ENVIRONMENTS:
        _unavailable("FR_SYS_RESTORE_TARGET_NOT_ISOLATED", "Production and unclassified restore targets are prohibited.")
    required = ("database", "user", "host", "port", "password_env", "document_storage_alias", "document_prefix")
    if not all(target.get(key) for key in required):
        _unavailable("FR_SYS_RESTORE_TARGET_CONFIGURATION_INVALID", "Isolated restore target configuration is incomplete.")
    if "password" in target or not os.environ.get(target["password_env"]):
        _unavailable("FR_SYS_RESTORE_CREDENTIALS_UNAVAILABLE", "Restore credentials must be injected through the configured environment variable.")
    for source in settings.DATABASES.values():
        if (
            str(target["database"]) == str(source.get("NAME"))
            and str(target["host"]) == str(source.get("HOST", ""))
            and str(target["port"]) == str(source.get("PORT", ""))
        ):
            _unavailable("FR_SYS_RESTORE_TARGET_NOT_ISOLATED", "A configured application database cannot be a restore target.")
    if target["document_storage_alias"] not in settings.STORAGES:
        _unavailable("FR_SYS_RESTORE_TARGET_CONFIGURATION_INVALID", "Isolated document restore storage is unavailable.")
    prefix = PurePosixPath(str(target["document_prefix"]))
    if prefix.is_absolute() or ".." in prefix.parts or not prefix.parts:
        _unavailable("FR_SYS_RESTORE_TARGET_CONFIGURATION_INVALID", "Isolated document restore prefix must be an explicit relative path.")
    return target


def _validate_restore_storage_separation(target, backup_storage_alias, document_sources):
    source_aliases = {source["storage_alias"] for source in document_sources}
    if target["document_storage_alias"] in source_aliases or target["document_storage_alias"] == backup_storage_alias:
        _unavailable("FR_SYS_RESTORE_TARGET_NOT_ISOLATED", "Restore documents require a storage alias isolated from backup and source documents.")


def create_backup_request(*, actor_user, idempotency_key, trigger="manual"):
    if trigger not in {"manual", "scheduled"}:
        raise NextCareApiError(code="FR_SYS_BACKUP_TRIGGER_INVALID", message="Unsupported backup trigger.", status_code=400)
    key = f"{actor_user.pk}:{idempotency_key}"[:180]
    existing = SystemBackupRun.objects.filter(idempotency_key=key).first()
    if existing:
        if existing.requested_by_id != actor_user.pk or existing.trigger != trigger:
            raise NextCareApiError(code="IDEMPOTENCY_KEY_CONFLICT", message="Backup key is already used for a different operation.", status_code=409)
        return existing, False
    _backup_prerequisites()
    with transaction.atomic():
        run, created = SystemBackupRun.objects.get_or_create(
            idempotency_key=key,
            defaults={"requested_by": actor_user, "trigger": trigger},
        )
        if not created and (run.requested_by_id != actor_user.pk or run.trigger != trigger):
            raise NextCareApiError(code="IDEMPOTENCY_KEY_CONFLICT", message="Backup key is already used for a different operation.", status_code=409)
        if created:
            transaction.on_commit(lambda run_id=str(run.id): enqueue_backup(run_id))
            record_audit_event(
                actor_user=actor_user,
                action="sys.backup.requested",
                module_code="FR-SYS",
                resource_type="SystemBackupRun",
                resource_id=run.id,
                after_snapshot={"trigger": trigger, "status": run.status},
            )
    return run, created


def enqueue_backup(run_id):
    from .tasks import run_system_backup

    try:
        run_system_backup.delay(run_id)
    except Exception:
        # The durable queued row is retried by the configured beat poller.
        return False
    return True


def configure_backup_schedule(*, actor_user, enabled, interval_seconds, retention_days):
    if enabled and (interval_seconds is None or interval_seconds < 60):
        raise NextCareApiError(code="FR_SYS_BACKUP_INTERVAL_INVALID", message="Enabled schedules require an interval of at least 60 seconds.", status_code=400)
    if enabled:
        _backup_prerequisites()
        for binary_name in ("FR_SYS_OPENSSL_BINARY", "FR_SYS_PG_DUMP_BINARY", "FR_SYS_PG_RESTORE_BINARY"):
            _binary(binary_name)
    if retention_days is not None and retention_days < 1:
        raise NextCareApiError(code="FR_SYS_BACKUP_RETENTION_INVALID", message="Configured retention must be a positive number of days.", status_code=400)
    with transaction.atomic():
        next_run = timezone.now() + timedelta(seconds=interval_seconds) if enabled else None
        schedule, _ = SystemBackupSchedule.objects.get_or_create(
            schedule_key="default",
            defaults={"enabled": False, "configured_by": actor_user},
        )
        schedule = SystemBackupSchedule.objects.select_for_update().get(id=schedule.id)
        schedule.enabled = enabled
        schedule.interval_seconds = interval_seconds
        schedule.retention_days = retention_days
        schedule.next_run_at = next_run
        schedule.configured_by = actor_user
        schedule.save(update_fields=["enabled", "interval_seconds", "retention_days", "next_run_at", "configured_by", "updated_at"])
        record_audit_event(
            actor_user=actor_user,
            action="sys.backup.schedule_configured",
            module_code="FR-SYS",
            resource_type="SystemBackupSchedule",
            resource_id=uuid.uuid5(uuid.NAMESPACE_URL, schedule.schedule_key),
            after_snapshot={"enabled": enabled, "interval_seconds": interval_seconds, "retention_days": retention_days, "automatic_deletion": False},
        )
    return schedule


def enqueue_due_backup():
    now = timezone.now()
    with transaction.atomic():
        schedule = (
            SystemBackupSchedule.objects.select_for_update(skip_locked=True)
            .filter(schedule_key="default", enabled=True, next_run_at__lte=now)
            .first()
        )
        scheduled_run_id = None
        if schedule is not None:
            due_at = schedule.next_run_at
            schedule.next_run_at = now + timedelta(seconds=schedule.interval_seconds)
            schedule.save(update_fields=["next_run_at", "updated_at"])
            key = f"scheduled:{schedule.pk}:{due_at.isoformat()}"
            run, created = SystemBackupRun.objects.get_or_create(
                idempotency_key=key,
                defaults={"requested_by": schedule.configured_by, "trigger": "scheduled"},
            )
            scheduled_run_id = str(run.id)
            if created:
                record_audit_event(
                    actor_user=schedule.configured_by,
                    action="sys.backup.requested",
                    module_code="FR-SYS",
                    resource_type="SystemBackupRun",
                    resource_id=run.id,
                    after_snapshot={"trigger": "scheduled", "status": run.status},
                )
    queued_run_ids = list(
        SystemBackupRun.objects.filter(status=SystemBackupStatus.QUEUED)
        .order_by("created_at")
        .values_list("id", flat=True)[:50]
    )
    for run_id in queued_run_ids:
        enqueue_backup(str(run_id))
    queued_restore_ids = list(
        SystemRestoreRequest.objects.filter(status=SystemRestoreStatus.APPROVED)
        .order_by("approved_at")
        .values_list("id", flat=True)[:50]
    )
    for restore_id in queued_restore_ids:
        enqueue_restore(str(restore_id))
    return SystemBackupRun.objects.filter(id=scheduled_run_id).first() if scheduled_run_id else None


def request_restore(*, backup, actor_user, target_key, idempotency_key):
    key = f"{actor_user.pk}:{idempotency_key}"[:180]
    existing = SystemRestoreRequest.objects.filter(idempotency_key=key).first()
    if existing:
        if existing.backup_id != backup.id or existing.requested_by_id != actor_user.pk or existing.target_key != target_key:
            raise NextCareApiError(code="IDEMPOTENCY_KEY_CONFLICT", message="Restore key is already used for a different operation.", status_code=409)
        return existing, False
    target = resolve_restore_target(target_key)
    if backup.status != SystemBackupStatus.SUCCEEDED:
        raise NextCareApiError(code="FR_SYS_BACKUP_NOT_READY", message="Only a completed backup can be restored.", status_code=409)
    if backup.verification_status != "verified":
        raise NextCareApiError(code="FR_SYS_BACKUP_VERIFICATION_REQUIRED", message="Backup integrity must be verified before requesting restore.", status_code=409)
    _, _, document_sources, _ = _backup_prerequisites()
    _validate_restore_storage_separation(target, backup.storage_alias, document_sources)
    with transaction.atomic():
        backup = SystemBackupRun.objects.select_for_update().get(id=backup.id)
        if backup.status != SystemBackupStatus.SUCCEEDED or backup.verification_status != "verified":
            raise NextCareApiError(code="FR_SYS_BACKUP_VERIFICATION_REQUIRED", message="Backup is no longer available.", status_code=409)
        request, created = SystemRestoreRequest.objects.get_or_create(
            idempotency_key=key,
            defaults={"backup": backup, "target_key": target_key, "requested_by": actor_user},
        )
        if not created and (
            request.backup_id != backup.id or request.requested_by_id != actor_user.pk or request.target_key != target_key
        ):
            raise NextCareApiError(code="IDEMPOTENCY_KEY_CONFLICT", message="Restore key is already used for a different operation.", status_code=409)
        if created:
            record_audit_event(
                actor_user=actor_user,
                action="sys.restore.requested",
                module_code="FR-SYS",
                resource_type="SystemRestoreRequest",
                resource_id=request.id,
                after_snapshot={"backup_id": str(backup.id), "target_key": target_key, "target_environment": target["environment"]},
            )
    return request, created


def approve_restore(*, restore_request_id, approver, reason):
    with transaction.atomic():
        request = SystemRestoreRequest.objects.select_for_update().select_related("backup").get(id=restore_request_id)
        if request.status != SystemRestoreStatus.PENDING_APPROVAL:
            raise NextCareApiError(code="FR_SYS_RESTORE_INVALID_STATE", message="Only a pending restore can be approved.", status_code=409)
        if request.requested_by_id == approver.pk:
            raise NextCareApiError(code="FR_SYS_RESTORE_SELF_APPROVAL", message="Restore requester cannot approve their own restore.", status_code=403)
        target = resolve_restore_target(request.target_key)
        _, _, document_sources, _ = _backup_prerequisites()
        _validate_restore_storage_separation(target, request.backup.storage_alias, document_sources)
        request.approved_by = approver
        request.approved_at = timezone.now()
        request.approval_reason = reason.strip()
        request.status = SystemRestoreStatus.APPROVED
        request.save(update_fields=["approved_by", "approved_at", "approval_reason", "status"])
        record_audit_event(
            actor_user=approver,
            action="sys.restore.approved",
            module_code="FR-SYS",
            resource_type="SystemRestoreRequest",
            resource_id=request.id,
            after_snapshot={"backup_id": str(request.backup_id), "target_key": request.target_key, "environment": target["environment"]},
        )
        transaction.on_commit(lambda request_id=str(request.id): enqueue_restore(request_id))
    return request


def reject_restore(*, restore_request_id, reviewer, reason):
    with transaction.atomic():
        request = SystemRestoreRequest.objects.select_for_update().get(id=restore_request_id)
        if request.status != SystemRestoreStatus.PENDING_APPROVAL:
            raise NextCareApiError(code="FR_SYS_RESTORE_INVALID_STATE", message="Only a pending restore can be rejected.", status_code=409)
        if request.requested_by_id == reviewer.pk:
            raise NextCareApiError(code="FR_SYS_RESTORE_SELF_APPROVAL", message="Restore requester cannot review their own restore.", status_code=403)
        request.approved_by = reviewer
        request.approved_at = timezone.now()
        request.approval_reason = reason.strip()
        request.status = SystemRestoreStatus.REJECTED
        request.save(update_fields=["approved_by", "approved_at", "approval_reason", "status"])
        record_audit_event(
            actor_user=reviewer,
            action="sys.restore.rejected",
            module_code="FR-SYS",
            resource_type="SystemRestoreRequest",
            resource_id=request.id,
            outcome="denied",
            reason=request.approval_reason,
            after_snapshot={"backup_id": str(request.backup_id), "target_key": request.target_key},
        )
    return request


def enqueue_restore(request_id):
    from .tasks import run_system_restore

    try:
        run_system_restore.delay(request_id)
    except Exception:
        # The approved request is durable and the beat poller will retry dispatch.
        return False
    return True


def _restore_database(dump_path, target):
    binary = _binary("FR_SYS_PG_RESTORE_BINARY")
    password = os.environ[target["password_env"]]
    env = _safe_process_environment()
    env.update({"PGHOST": str(target["host"]), "PGPORT": str(target["port"]), "PGUSER": str(target["user"]), "PGDATABASE": str(target["database"]), "PGPASSWORD": password, "PGCONNECT_TIMEOUT": "10"})
    command = [binary, "--no-password", "--clean", "--if-exists", "--single-transaction", "--no-owner", "--no-privileges", "--exit-on-error", "--host", str(target["host"]), "--port", str(target["port"]), "--username", str(target["user"]), "--dbname", str(target["database"]), dump_path]
    try:
        restored = subprocess.run(command, env=env, capture_output=True, check=False, timeout=7200)
    except (OSError, subprocess.TimeoutExpired):
        _unavailable("FR_SYS_RESTORE_FAILED", "Isolated PostgreSQL restore did not complete.")
    if restored.returncode:
        _unavailable("FR_SYS_RESTORE_FAILED", "Isolated PostgreSQL restore did not complete.")
    psql = _binary("FR_SYS_PSQL_BINARY")
    verify = subprocess.run(
        [psql, "--no-password", "--no-psqlrc", "--set", "ON_ERROR_STOP=1", "--host", str(target["host"]), "--port", str(target["port"]), "--username", str(target["user"]), "--dbname", str(target["database"]), "--tuples-only", "--no-align", "--command", "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog', 'information_schema')"],
        env=env,
        capture_output=True,
        check=False,
        timeout=300,
    )
    if verify.returncode or not verify.stdout.strip().isdigit() or int(verify.stdout.strip()) < 1:
        _unavailable("FR_SYS_RESTORE_VERIFICATION_FAILED", "Restored target did not pass the post-restore schema verification.")
    return {"database_verified": True, "restored_table_count": int(verify.stdout.strip())}


def _restore_documents(bundle_path, target, manifest, restore_id):
    storage = storages[target["document_storage_alias"]]
    prefix = PurePosixPath(target["document_prefix"]) / str(restore_id)
    restored = 0
    try:
        with tarfile.open(bundle_path, "r:gz") as archive:
            for item in manifest:
                relative = PurePosixPath(item["archive_name"])
                if relative.is_absolute() or ".." in relative.parts:
                    _unavailable("FR_SYS_BACKUP_ARCHIVE_INVALID", "Document archive path is unsafe.")
                target_name = (prefix / relative).as_posix()
                if storage.exists(target_name):
                    _unavailable("FR_SYS_RESTORE_DOCUMENT_COLLISION", "Isolated document target contains an existing object.")
                content = archive.extractfile(item["archive_name"])
                saved = storage.save(target_name, File(content, name=relative.name))
                if saved != target_name:
                    _unavailable("FR_SYS_RESTORE_DOCUMENT_COLLISION", "Document storage changed the isolated restore path.")
                restored += 1
    except (OSError, tarfile.TarError):
        _unavailable("FR_SYS_RESTORE_DOCUMENT_FAILED", "Configured documents could not be restored to the isolated target.")
    return restored


def perform_restore(request):
    target = resolve_restore_target(request.target_key)
    _, _, document_sources, _ = _backup_prerequisites()
    _validate_restore_storage_separation(target, request.backup.storage_alias, document_sources)
    if request.status not in (SystemRestoreStatus.APPROVED, SystemRestoreStatus.RUNNING) or request.approved_by_id == request.requested_by_id:
        raise NextCareApiError(code="FR_SYS_RESTORE_APPROVAL_REQUIRED", message="A separately approved restore is required.", status_code=409)
    if request.backup.status != SystemBackupStatus.SUCCEEDED or request.backup.verification_status != "verified":
        raise NextCareApiError(code="FR_SYS_BACKUP_VERIFICATION_REQUIRED", message="Only a completed, verified backup can be restored.", status_code=409)
    with tempfile.TemporaryDirectory(prefix="nextcare-fr-sys-restore-") as temp_dir:
        if os.name != "nt":
            os.chmod(temp_dir, 0o700)
        bundle_path, dump_path, manifest = _decrypt_and_check(request.backup, temp_dir)
        database_evidence = _restore_database(dump_path, target)
        document_count = _restore_documents(bundle_path, target, manifest, request.id)
    request.status = SystemRestoreStatus.SUCCEEDED
    request.completed_at = timezone.now()
    request.verification_evidence = {**database_evidence, "restored_document_count": document_count, "backup_sha256": request.backup.sha256, "target_key": request.target_key}
    request.save(update_fields=["status", "completed_at", "verification_evidence"])
    record_audit_event(
        actor_user=request.approved_by,
        action="sys.restore.completed",
        module_code="FR-SYS",
        resource_type="SystemRestoreRequest",
        resource_id=request.id,
        after_snapshot=request.verification_evidence,
    )
    return request


def run_backup(run_id):
    with transaction.atomic():
        run = SystemBackupRun.objects.select_for_update().get(id=run_id)
        if run.status != SystemBackupStatus.QUEUED:
            return run
        run.status = SystemBackupStatus.RUNNING
        run.started_at = timezone.now()
        run.save(update_fields=["status", "started_at"])
    try:
        return perform_backup(run)
    except Exception as exc:
        run.refresh_from_db()
        run.status = SystemBackupStatus.FAILED
        run.completed_at = timezone.now()
        run.failure_code = str(getattr(exc, "code", "FR_SYS_BACKUP_FAILED"))[:80]
        run.save(update_fields=["status", "completed_at", "failure_code"])
        record_audit_event(actor_user=run.requested_by, action="sys.backup.failed", module_code="FR-SYS", resource_type="SystemBackupRun", resource_id=run.id, outcome="failure", after_snapshot={"failure_code": run.failure_code})
        raise


def run_restore(restore_request_id):
    with transaction.atomic():
        request = SystemRestoreRequest.objects.select_for_update(of=("self",)).select_related("backup", "approved_by").get(id=restore_request_id)
        if request.status != SystemRestoreStatus.APPROVED:
            return request
        request.status = SystemRestoreStatus.RUNNING
        request.started_at = timezone.now()
        request.save(update_fields=["status", "started_at"])
    try:
        return perform_restore(request)
    except Exception as exc:
        request.refresh_from_db()
        request.status = SystemRestoreStatus.FAILED
        request.completed_at = timezone.now()
        request.failure_code = str(getattr(exc, "code", "FR_SYS_RESTORE_FAILED"))[:80]
        request.save(update_fields=["status", "completed_at", "failure_code"])
        record_audit_event(actor_user=request.approved_by, action="sys.restore.failed", module_code="FR-SYS", resource_type="SystemRestoreRequest", resource_id=request.id, outcome="failure", after_snapshot={"failure_code": request.failure_code})
        raise
