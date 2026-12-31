from django.db import migrations


def register_permissions(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    for resource, action, description in (
        ("break_glass_grant", "view", "View hospital emergency grants when oversight is enabled"),
        ("break_glass_grant", "cancel", "Revoke hospital emergency grants when oversight is enabled"),
        ("break_glass_event_history", "view", "View hospital emergency grant event history when oversight is enabled"),
    ):
        Permission.objects.get_or_create(module_code="FR-IAM", resource_code=resource,
            action=action, defaults={"description": description})


class Migration(migrations.Migration):
    dependencies = [("iam", "0022_hospital_role_policy")]
    # No role bindings or activation are created.
    operations = [migrations.RunPython(register_permissions, migrations.RunPython.noop)]
