from django.db import migrations

# Register capabilities only. Hospital administrators grant them through IAM.
DEFINITIONS = (
    ("preview", "view"), ("publication", "cancel"), ("publication", "reverse"),
    ("media", "configure"), ("history", "view"), ("audit", "view"),
)


def register(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    for resource, action in DEFINITIONS:
        Permission.objects.using(schema_editor.connection.alias).get_or_create(
            module_code="FR-WEB", resource_code=resource, action=action,
            defaults={"description": "Website " + resource + " " + action},
        )


class Migration(migrations.Migration):
    dependencies = [
        ("website", "0004_public_content_images"),
        ("iam", "0024_breakglassgovernanceapproval"),
    ]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
