import pytest
from django.utils import timezone
from apps.iam.models import Permission, PermissionAction, RolePermission, ScopeType, UserSession
from apps.iam.services import has_scoped_permission
from apps.iam.test_security_integration import iam_fixture, iam_admin_client


@pytest.mark.db
def test_hospital_role_policy_requires_mfa_and_changes_effective_binding(iam_fixture, iam_admin_client):
    f = iam_fixture
    for resource in ("roles", "test_resource"):
        permission, _ = Permission.objects.get_or_create(module_code="FR-IAM", resource_code=resource, action=PermissionAction.CONFIGURE)
        RolePermission.objects.get_or_create(role=f["role_iam_admin"], permission=permission, scope_type=ScopeType.HOSPITAL)
    path = "/api/v1/auth/role-policy/"
    body = {"role": str(f["role_rec"].id), "permission": str(permission.id), "scope": ScopeType.HOSPITAL,
            "enabled": True, "reason": "Synthetic test"}
    assert iam_admin_client.put(path, body, format="json").status_code == 403
    UserSession.objects.filter(user=f["admin_user"]).update(auth_strength="mfa")
    assert iam_admin_client.put(path, body, format="json").status_code == 200
    grant = f["grant_rec"]
    assert has_scoped_permission(f["rec_user"], grant, module_code="FR-IAM", resource_code="test_resource", action=PermissionAction.CONFIGURE)
    assert iam_admin_client.put(path, {**body, "enabled": False}, format="json").status_code == 200
    assert not has_scoped_permission(f["rec_user"], grant, module_code="FR-IAM", resource_code="test_resource", action=PermissionAction.CONFIGURE)
    assert iam_admin_client.put(path, {**body, "role": str(f["role_iam_admin"].id)}, format="json").status_code == 403

@pytest.mark.db
def test_role_viewer_can_inspect_but_cannot_configure(iam_fixture, iam_admin_client):
    f = iam_fixture
    role = f["role_iam_admin"]
    view, _ = Permission.objects.get_or_create(module_code="FR-IAM", resource_code="roles", action=PermissionAction.VIEW)
    configure, _ = Permission.objects.get_or_create(module_code="FR-IAM", resource_code="roles", action=PermissionAction.CONFIGURE)
    RolePermission.objects.filter(role=role, permission=configure).delete()
    RolePermission.objects.get_or_create(role=role, permission=view, scope_type=ScopeType.HOSPITAL)
    path = "/api/v1/auth/role-policy/"
    assert iam_admin_client.get(path, {"role": str(f["role_rec"].id)}).status_code == 200
    UserSession.objects.filter(user=f["admin_user"]).update(auth_strength="mfa")
    assert iam_admin_client.put(path, {"role": str(f["role_rec"].id)}, format="json").status_code == 403

@pytest.mark.db
def test_role_dashboard_catalog_shows_active_hospital_grants_only(iam_fixture, iam_admin_client):
    f = iam_fixture
    response = iam_admin_client.get("/api/v1/auth/role-dashboards/")
    assert response.status_code == 200
    rows = {r["role_id"]: r["dashboards"] for r in response.json()["data"]}
    assert any(d["slug"] == "reception" for d in rows[str(f["role_rec"].id)])
    assert not any(d["slug"] == "doctor" for d in rows.get(str(f["grant_doc_expired"].user_role.role_id), []))
    assert "username" not in str(response.json()["data"])
