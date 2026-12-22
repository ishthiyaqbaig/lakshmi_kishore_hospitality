from django.db import migrations


def add_petty_cash_custodian_permissions(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    for action, description in (
        ("view", "View petty cash custodian assignment history"),
        ("create", "Assign a custodian to a petty cash fund"),
        ("update", "Revoke a petty cash custodian assignment"),
    ):
        Permission.objects.get_or_create(
            module_code="FR-FIN",
            resource_code="petty_cash_custodian",
            action=action,
            defaults={"description": description},
        )


class Migration(migrations.Migration):
    dependencies = [("iam", "0007_finance_expense_control_permissions")]

    operations = [
        migrations.RunPython(
            add_petty_cash_custodian_permissions,
            migrations.RunPython.noop,
        )
    ]
