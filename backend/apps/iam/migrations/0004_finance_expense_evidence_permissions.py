from django.db import migrations


def add_expense_evidence_permissions(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    for action, description in (
        ("view", "View and download safely scanned hospital expense evidence"),
        ("create", "Upload append-only hospital expense evidence"),
    ):
        Permission.objects.get_or_create(
            module_code="FR-FIN",
            resource_code="expense_evidence",
            action=action,
            defaults={"description": description},
        )


class Migration(migrations.Migration):
    dependencies = [("iam", "0003_finance_expense_category_permissions")]

    operations = [
        migrations.RunPython(
            add_expense_evidence_permissions, migrations.RunPython.noop
        )
    ]
