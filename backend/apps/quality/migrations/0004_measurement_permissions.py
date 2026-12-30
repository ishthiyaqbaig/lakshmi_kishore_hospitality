"""Register capabilities without granting new access to existing hospital roles."""
from django.db import migrations


def register_permissions(apps, schema_editor):
    Permission = apps.get_model('iam', 'Permission')
    for action in ('view', 'create', 'configure', 'approve'):
        Permission.objects.using(schema_editor.connection.alias).get_or_create(
            module_code='FR-QLT', resource_code='measurement', action=action)


class Migration(migrations.Migration):
    dependencies = [('quality','0003_qualitymeasurementdefinition_and_more'), ('iam','0014_merge_enrollment_finance')]
    operations = [migrations.RunPython(register_permissions, migrations.RunPython.noop)]
