from django.db import migrations


def add_permission(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    Permission.objects.get_or_create(module_code="FR-SYS", resource_code="audit", action="configure",
        defaults={"description": "Configure non-secret system settings"})


class Migration(migrations.Migration):
    dependencies = [("iam", "0019_login_failure_window")]
    operations = [migrations.RunPython(add_permission, migrations.RunPython.noop)]
