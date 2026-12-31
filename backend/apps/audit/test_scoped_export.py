import pytest
from apps.administration.models import HospitalProfile
from apps.audit.models import AuditEvent
from apps.iam.models import Permission, RolePermission, PermissionAction, ScopeType
from apps.iam.test_security_integration import iam_fixture, iam_admin_client


@pytest.mark.db
def test_scoped_audit_export_requires_both_permissions(iam_fixture, iam_admin_client):
    grant = iam_fixture["grant_admin"]
    grant.user_role.department = iam_fixture["dept_rec"]
    grant.user_role.save(update_fields=["department"])
    hospital = iam_fixture["dept_rec"].hospital
    other = HospitalProfile.objects.create(hospital_code="SYNTH-FOREIGN", hospital_name="Synthetic foreign")
    AuditEvent.objects.create(hospital_id=hospital.id, module_code="FR-ADM", action="local.event", resource_type="Test")
    AuditEvent.objects.create(hospital_id=other.id, module_code="FR-ADM", action="foreign.event", resource_type="Test")
    def allow(action):
        perm, _ = Permission.objects.get_or_create(module_code="FR-SYS", resource_code="audit", action=action)
        RolePermission.objects.get_or_create(role=iam_fixture["role_iam_admin"], permission=perm, scope_type=ScopeType.HOSPITAL)
    allow(PermissionAction.VIEW)
    path = "/api/v1/audit/events/export/"
    assert iam_admin_client.get(path).status_code == 403
    allow(PermissionAction.EXPORT)
    response = iam_admin_client.get(path, {"module_code": "FR-ADM"})
    assert response.status_code == 200
    assert b"local.event" in response.content and b"foreign.event" not in response.content
    assert AuditEvent.objects.filter(hospital_id=hospital.id, action="sys.audit.exported").exists()
