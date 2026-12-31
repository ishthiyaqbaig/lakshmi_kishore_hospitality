import pytest
from django.utils import timezone

from apps.audit.health import probe_health
from apps.audit.models import SystemBackupRun
from apps.iam.test_security_integration import iam_fixture


@pytest.mark.db
def test_health_distinguishes_success_from_verified_backup(iam_fixture):
    run = SystemBackupRun.objects.create(idempotency_key="synthetic-health", trigger="manual",
        requested_by=iam_fixture["admin_user"], status="succeeded")
    assert probe_health()["checks"]["backup_verification"] == "pending"
    run.verification_status = "verified"
    run.last_verified_at = timezone.now()
    run.save(update_fields=["verification_status", "last_verified_at"])
    assert probe_health()["checks"]["backup_verification"] == "healthy"
