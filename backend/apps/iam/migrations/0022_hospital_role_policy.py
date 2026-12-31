import uuid
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def permission(apps, schema_editor):
    P = apps.get_model("iam", "Permission")
    R = apps.get_model("iam", "Role")
    RP = apps.get_model("iam", "RolePermission")
    p, _ = P.objects.get_or_create(module_code="FR-IAM", resource_code="roles", action="configure",
        defaults={"description": "Configure hospital role permissions"})
    admin = R.objects.filter(code="R-01").first()
    if admin and RP.objects.filter(role=admin, scope_type="hospital", permission__module_code="FR-IAM",
            permission__resource_code="users", permission__action="administer_access").exists():
        RP.objects.get_or_create(role=admin, permission=p, scope_type="hospital")


class Migration(migrations.Migration):
    dependencies = [("iam", "0021_audit_export_permission"), ("administration", "0004_operational_closure")]
    operations = [migrations.CreateModel(name="HospitalRolePermission", fields=[
        ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
        ("scope_type", models.CharField(max_length=30)), ("enabled", models.BooleanField()),
        ("updated_at", models.DateTimeField(auto_now=True)),
        ("hospital", models.ForeignKey(to="administration.hospitalprofile", on_delete=django.db.models.deletion.PROTECT)),
        ("role", models.ForeignKey(to="iam.role", on_delete=django.db.models.deletion.PROTECT)),
        ("permission", models.ForeignKey(to="iam.permission", on_delete=django.db.models.deletion.PROTECT)),
        ("updated_by", models.ForeignKey(to=settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT)),
    ], options={"constraints": [models.UniqueConstraint(fields=("hospital", "role", "permission", "scope_type"),
        name="uq_iam_hospital_role_permission")]}), migrations.RunPython(permission, migrations.RunPython.noop)]
