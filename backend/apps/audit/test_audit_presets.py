import pytest
from apps.administration.models import HospitalProfile
from apps.audit.models import AuditEvent
from apps.audit.test_scoped_export import iam_fixture, iam_admin_client


@pytest.mark.db
def test_audit_presets_are_scoped_and_export_matches(iam_fixture, iam_admin_client):
    from apps.iam.models import Permission, RolePermission, PermissionAction, ScopeType
    grant = iam_fixture["grant_admin"]
    grant.user_role.department = iam_fixture["dept_rec"]
    grant.user_role.save(update_fields=["department"])
    hospital = iam_fixture["dept_rec"].hospital
    other = HospitalProfile.objects.create(hospital_code="PRESET-FOREIGN", hospital_name="Synthetic foreign")
    for h, module, action in [(hospital, "FR-IAM", "auth.login"),
                              (hospital, "FR-IAM", "auth.logout"),
                              (hospital, "FR-IAM", "iam.role_permission.changed"),
                              (other, "FR-IAM", "auth.login")]:
        AuditEvent.objects.create(hospital_id=h.id, module_code=module, action=action, resource_type="Test")
    for action in (PermissionAction.VIEW, PermissionAction.EXPORT):
        permission, _ = Permission.objects.get_or_create(module_code="FR-SYS", resource_code="audit", action=action)
        RolePermission.objects.get_or_create(role=iam_fixture["role_iam_admin"], permission=permission, scope_type=ScopeType.HOSPITAL)
    path = "/api/v1/audit/events/"
    response = iam_admin_client.get(path, {"preset": "login"})
    assert response.status_code == 200
    rows = response.json()["data"]
    assert {r["action"] for r in rows} == {"auth.login", "auth.logout"}
    assert len(rows) == 2
    assert iam_admin_client.get(path, {"preset": "unknown"}).status_code == 400
    export = iam_admin_client.get(path + "export/", {"preset": "login"})
    assert export.status_code == 200 and b"role_permission" not in export.content


@pytest.mark.db
def test_operational_presets_include_domain_producers(iam_fixture, iam_admin_client):
    from apps.iam.models import Permission, RolePermission, PermissionAction, ScopeType
    grant = iam_fixture["grant_admin"]
    grant.user_role.department = iam_fixture["dept_rec"]
    grant.user_role.save(update_fields=["department"])
    permission, _ = Permission.objects.get_or_create(module_code="FR-SYS", resource_code="audit", action=PermissionAction.VIEW)
    RolePermission.objects.get_or_create(role=iam_fixture["role_iam_admin"], permission=permission, scope_type=ScopeType.HOSPITAL)
    hospital = iam_fixture["dept_rec"].hospital
    events = [
        ("FR-MRD", "mrd.record.viewed", "clinical"),
        ("FR-EMR", "emr.clinical_record_pdf.downloaded", "clinical"),
        ("FR-OPD", "opd.certificate_pdf.downloaded", "clinical"),
        ("FR-MRD", "mrd.document.download_requested", "clinical"),
        ("FR-POR", "fr_por.clinical_records.viewed", "clinical"),
        ("FR-BIL", "billing.invoice.finalized", "financial"),
        ("FR-PAY", "payment.recorded", "financial"),
        ("FR-IAM", "iam.user_role_revoked", "permissions"),
        ("FR-IAM", "iam.grant_updated", "permissions"),
        ("FR-RPT", "rpt.report.exported", "exports"),
        ("FR-MRD", "mrd.record.exported", "exports"),
        ("FR-INV", "inventory.report.exported", "exports"),
        ("FR-QLT", "qlt.report.exported", "exports"),
    ]
    for module, action, _ in events:
        AuditEvent.objects.create(hospital_id=hospital.id, module_code=module, action=action, resource_type="Test")
    for preset in ("clinical", "financial", "permissions", "exports"):
        response = iam_admin_client.get("/api/v1/audit/events/", {"preset": preset})
        assert response.status_code == 200
        expected = {a for _, a, k in events if k == preset}
        if preset == "clinical":
            expected.add("mrd.record.exported")
        assert {r["action"] for r in response.json()["data"]} == expected

    response = iam_admin_client.get("/api/v1/audit/events/", {"preset": "documents"})
    assert response.status_code == 200
    assert {"emr.clinical_record_pdf.downloaded", "opd.certificate_pdf.downloaded",
        "mrd.document.download_requested"}.issubset({r["action"] for r in response.json()["data"]})
