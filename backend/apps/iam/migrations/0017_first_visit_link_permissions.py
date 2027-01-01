from django.db import migrations, models


def add_first_visit_permissions(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    permissions = (
        (
            "identity-verification",
            "view",
            "View first-visit verification requests in the assigned hospital scope.",
        ),
        (
            "identity-verification",
            "decide",
            "Record a separate first-visit identity verification decision.",
        ),
        (
            "identity-linkage",
            "finalize",
            "Finalize an approved first-visit Patient identity linkage.",
        ),
    )
    for resource_code, action, description in permissions:
        Permission.objects.get_or_create(
            module_code="FR-PAT",
            resource_code=resource_code,
            action=action,
            defaults={"description": description},
        )


def remove_unbound_first_visit_permissions(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    RolePermission = apps.get_model("iam", "RolePermission")
    for resource_code, action in (
        ("identity-verification", "view"),
        ("identity-verification", "decide"),
        ("identity-linkage", "finalize"),
    ):
        permission = Permission.objects.filter(
            module_code="FR-PAT", resource_code=resource_code, action=action
        ).first()
        if permission and not RolePermission.objects.filter(permission_id=permission.pk).exists():
            permission.delete()


class Migration(migrations.Migration):
    dependencies = [("iam", "0016_merge_integration_heads")]

    operations = [
        migrations.AlterField(
            model_name="permission",
            name="action",
            field=models.CharField(
                choices=[
                    ("view", "View"),
                    ("create", "Create"),
                    ("update", "Update"),
                    ("submit", "Submit"),
                    ("approve", "Approve"),
                    ("reject", "Reject"),
                    ("decide", "Decide"),
                    ("finalize", "Finalize"),
                    ("release", "Release"),
                    ("dispense", "Dispense"),
                    ("administer", "Administer"),
                    ("allocate", "Allocate"),
                    ("transfer", "Transfer"),
                    ("cancel", "Cancel"),
                    ("reverse", "Reverse"),
                    ("print", "Print"),
                    ("export", "Export"),
                    ("configure", "Configure"),
                    ("administer_access", "Administer Access"),
                ],
                max_length=30,
            ),
        ),
        migrations.RunPython(add_first_visit_permissions, remove_unbound_first_visit_permissions),
    ]
