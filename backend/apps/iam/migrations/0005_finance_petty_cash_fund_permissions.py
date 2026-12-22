from django.db import migrations


def add_petty_cash_fund_permissions(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    for action, description in (
        ("view", "View hospital petty cash fund registers"),
        ("configure", "Create, edit, activate and deactivate petty cash fund registers"),
    ):
        Permission.objects.get_or_create(
            module_code="FR-FIN",
            resource_code="petty_cash_fund",
            action=action,
            defaults={"description": description},
        )


class Migration(migrations.Migration):
    dependencies = [("iam", "0004_finance_expense_evidence_permissions")]
    operations = [migrations.RunPython(add_petty_cash_fund_permissions, migrations.RunPython.noop)]
