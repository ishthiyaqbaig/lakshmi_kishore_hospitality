from django.db import migrations


def declare_permissions(apps, schema_editor):
    permissions = apps.get_model("iam", "Permission").objects.using(schema_editor.connection.alias)
    for action in ("approve", "reject"):
        permissions.get_or_create(module_code="FR-HR", resource_code="leave_record", action=action)


class Migration(migrations.Migration):
    dependencies = [("hr", "0001_initial"), ("iam", "0001_initial")]
    # Never remove an existing permission or a subsequent role assignment on rollback.
    operations = [migrations.RunPython(declare_permissions, migrations.RunPython.noop)]
