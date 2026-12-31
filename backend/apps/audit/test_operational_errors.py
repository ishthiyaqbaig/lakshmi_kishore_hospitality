from types import SimpleNamespace
from uuid import uuid4

import pytest

from apps.audit.models import AuditEvent, AuditOutcome
from apps.audit.operational_errors import record_operational_error
from apps.iam.test_security_integration import iam_fixture


@pytest.mark.db
def test_operational_failure_is_scoped_and_does_not_store_exception_message(iam_fixture):
    request = SimpleNamespace(user=iam_fixture["admin_user"], active_grant=iam_fixture["grant_admin"],
        request_id=uuid4())
    grant = request.active_grant
    grant.user_role.department = iam_fixture["dept_rec"]
    grant.user_role.save(update_fields=["department"])
    record_operational_error(exception=RuntimeError("synthetic sensitive payload"), request=request)
    event = AuditEvent.objects.get(action="sys.operational_failure", request_id=request.request_id)
    assert event.hospital_id == iam_fixture["dept_rec"].hospital_id
    assert event.department_id == iam_fixture["dept_rec"].id
    assert event.outcome == AuditOutcome.FAILURE
    assert event.after_snapshot == {"category": "RuntimeError", "severity": "error"}
    assert "sensitive" not in str(event.after_snapshot)
