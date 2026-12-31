from django.db import migrations


def add_permission(apps, schema_editor):
    permission, _ = apps.get_model("iam", "Permission").objects.get_or_create(module_code="FR-SYS", resource_code="audit",
        action="export", defaults={"description": "Export redacted audit events"})
    Role = apps.get_model("iam", "Role")
    Binding = apps.get_model("iam", "RolePermission")
    admin = Role.objects.filter(code="R-01").first()
    if admin and Binding.objects.filter(role=admin, scope_type="hospital", permission__module_code="FR-SYS",
            permission__resource_code="audit", permission__action="view").exists():
        Binding.objects.get_or_create(role=admin, permission=permission, scope_type="hospital")


class Migration(migrations.Migration):
    dependencies = [("iam", "0020_system_configuration_permission")]
    operations = [migrations.RunPython(add_permission, migrations.RunPython.noop)]
