import pytest

from apps.audit.models import AuditEvent, AuditOutcome
from apps.iam.test_security_integration import iam_fixture, iam_admin_client


@pytest.mark.db
def test_activity_is_scoped_and_redacted(iam_fixture, iam_admin_client):
    target = iam_fixture["rec_user"]
    hospital = iam_fixture["dept_rec"].hospital
    AuditEvent.objects.create(actor_user=target, hospital_id=hospital.id, module_code="FR-IAM",
        action="iam.test_activity", resource_type="User", outcome=AuditOutcome.SUCCESS,
        after_snapshot={"secret": "must not appear"})
    AuditEvent.objects.create(actor_user=target, hospital_id=hospital.id, module_code="FR-EMR",
        action="clinical.test_activity", resource_type="Patient", outcome=AuditOutcome.SUCCESS)
    response = iam_admin_client.get(f"/api/v1/iam/users/{target.id}/activity/")
    assert response.status_code == 200
    rows = response.json()["data"]
    assert any(row["action"] == "iam.test_activity" for row in rows)
    assert not any(row["action"] == "clinical.test_activity" for row in rows)
    assert all("after_snapshot" not in row for row in rows)


@pytest.mark.db
def test_activity_rejects_unauthorized_user(iam_fixture):
    from rest_framework.test import APIClient
    client = APIClient()
    client.post("/api/v1/auth/login/", {"username": iam_fixture["rec_user"].username,
        "password": "TestStaff!Password1", "workspace_slug": "reception"}, format="json")
    assert client.get(f"/api/v1/iam/users/{iam_fixture['admin_user'].id}/activity/").status_code == 403
