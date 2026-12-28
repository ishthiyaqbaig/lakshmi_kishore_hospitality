from django.db import migrations


PERMISSIONS = (
    ("view", "View petty cash custodian assignment history"),
    ("configure", "Assign and revoke petty cash custodians"),
)


def add_permissions(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    for action, description in PERMISSIONS:
        Permission.objects.get_or_create(
            module_code="FR-FIN",
            resource_code="petty_cash_custodian",
            action=action,
            defaults={"description": description},
        )


class Migration(migrations.Migration):
    dependencies = [("iam", "0006_finance_expense_workflow_permissions")]
    operations = [migrations.RunPython(add_permissions, migrations.RunPython.noop)]
