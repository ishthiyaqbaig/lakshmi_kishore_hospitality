from django.db import migrations


def add_expense_category_permissions(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    for action, description in (
        ("view", "View hospital expense categories and subcategories"),
        (
            "configure",
            "Create, edit, activate and deactivate hospital expense categories and subcategories",
        ),
    ):
        Permission.objects.get_or_create(
            module_code="FR-FIN",
            resource_code="expense_category",
            action=action,
            defaults={"description": description},
        )


class Migration(migrations.Migration):
    dependencies = [("iam", "0002_password_recovery_challenge")]

    operations = [
        migrations.RunPython(
            add_expense_category_permissions, migrations.RunPython.noop
        )
    ]
