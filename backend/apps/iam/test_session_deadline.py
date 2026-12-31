from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from .test_security_integration import iam_fixture


@pytest.mark.db
def test_session_deadline_is_server_bounded_and_expiry_enforced(iam_fixture):
    user = iam_fixture["rec_user"]
    client = APIClient()
    response = client.post("/api/v1/auth/login/", {"username": user.username,
        "password": "TestStaff!Password1", "workspace_slug": "reception"}, format="json")
    assert response.status_code == 200
    response = client.get("/api/v1/auth/me/")
    assert response.status_code == 200
    deadline = response.json()["data"]["session_deadline"]
    assert timezone.datetime.fromisoformat(response["X-NextCare-Session-Deadline"]) == timezone.datetime.fromisoformat(deadline)
    assert timezone.now() < timezone.datetime.fromisoformat(deadline)
    user.sessions.filter(revoked_at__isnull=True).update(last_seen_at=timezone.now() - timedelta(hours=2))
    assert client.get("/api/v1/auth/me/").status_code == 401
