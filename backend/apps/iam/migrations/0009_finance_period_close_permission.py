from django.db import migrations


def add_period_close_permission(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    Permission.objects.get_or_create(
        module_code="FR-FIN",
        resource_code="period_close",
        action="approve",
        defaults={
            "description": "Approve closure of a Finance accounting period or fiscal year"
        },
    )


class Migration(migrations.Migration):
    dependencies = [("iam", "0008_finance_petty_cash_custodian_permissions")]

    operations = [
        migrations.RunPython(add_period_close_permission, migrations.RunPython.noop)
    ]
