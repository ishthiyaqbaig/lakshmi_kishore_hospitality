import pytest
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.iam.models import Permission, PermissionAction, RolePermission, ScopeType
from apps.iam.test_security_integration import iam_fixture, iam_admin_client


@pytest.mark.db
def test_configuration_history_rollback_is_a_new_audited_version(iam_fixture, iam_admin_client):
    for action in (PermissionAction.VIEW, PermissionAction.CONFIGURE):
        permission, _ = Permission.objects.get_or_create(module_code="FR-SYS", resource_code="audit", action=action)
        RolePermission.objects.get_or_create(role=iam_fixture["role_iam_admin"], permission=permission,
            scope_type=ScopeType.HOSPITAL)
    endpoint = "/api/v1/audit/configuration/"
    assert iam_admin_client.put(endpoint, {"key": "system.operational_notice", "value": "First", "reason": "Test"}, format="json").status_code == 200
    assert iam_admin_client.put(endpoint, {"key": "system.operational_notice", "value": "Second", "reason": "Test"}, format="json").status_code == 200
    event = AuditEvent.objects.filter(action="sys.configuration.changed").latest("event_time")
    response = iam_admin_client.post(endpoint + "rollback/", {"event_id": str(event.id), "reason": "Restore test"}, format="json")
    assert response.status_code == 200
    assert response.json()["data"]["value"] == "First"
    assert response.json()["data"]["version"] == 3
    assert iam_admin_client.get(endpoint + "history/").status_code == 200
    assert iam_admin_client.get("/api/v1/audit/notice/").json()["data"]["notice"] == "First"
    assert iam_admin_client.put(endpoint, {"key": "secret.password", "value": "bad", "reason": "Test"}, format="json").status_code == 400
