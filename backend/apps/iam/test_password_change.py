import pytest
from apps.iam.models import UserSession
from apps.iam.test_security_integration import iam_fixture, iam_admin_client


@pytest.mark.db
def test_password_change_revokes_sessions(iam_fixture, iam_admin_client):
    user = iam_fixture["admin_user"]
    path = "/api/v1/auth/password/change/"
    assert iam_admin_client.post(path, {"current_password": "incorrect", "new_password": "Unique-Changed-Password-739!"}, format="json").status_code == 403
    assert iam_admin_client.post(path, {"current_password": "TestAdmin!Password1", "new_password": "Unique-Changed-Password-739!"}, format="json").status_code == 200
    user.refresh_from_db()
    assert user.check_password("Unique-Changed-Password-739!")
    assert not UserSession.objects.filter(user=user, revoked_at__isnull=True).exists()
    assert iam_admin_client.get("/api/v1/auth/me/").status_code in (401, 403)
