from unittest.mock import patch

import pytest

from apps.audit.backup_services import run_restore
from apps.audit.models import SystemBackupRun, SystemRestoreRequest, SystemRestoreStatus
from apps.iam.models import User


@pytest.mark.django_db
def test_restore_worker_locks_only_request_with_nullable_approver_join():
    requester = User.objects.create_user("synthetic-restore-requester", first_name="Synthetic")
    approver = User.objects.create_user("synthetic-restore-approver", first_name="Synthetic")
    backup = SystemBackupRun.objects.create(requested_by=requester, idempotency_key="lock-test", trigger="manual")
    request = SystemRestoreRequest.objects.create(
        backup=backup, requested_by=requester, approved_by=approver,
        target_key="isolated-test", idempotency_key="lock-test", status=SystemRestoreStatus.APPROVED,
    )
    with patch("apps.audit.backup_services.perform_restore", side_effect=lambda locked: locked) as execute:
        result = run_restore(request.id)
    assert result.status == SystemRestoreStatus.RUNNING
    execute.assert_called_once()
    request.refresh_from_db()
    assert request.started_at is not None
