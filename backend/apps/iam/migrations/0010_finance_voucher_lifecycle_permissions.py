from django.db import migrations


PERMISSIONS = (
    ("voucher", "submit", "Submit a Finance receipt, payment, or contra voucher"),
    ("voucher_approval", "approve", "Independently approve a submitted Finance voucher"),
    ("voucher_approval", "reject", "Reject a submitted Finance voucher with a reason"),
    ("voucher_post", "approve", "Post an approved Finance voucher to the ledger"),
)


def add_permissions(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    for resource_code, action, description in PERMISSIONS:
        Permission.objects.get_or_create(
            module_code="FR-FIN",
            resource_code=resource_code,
            action=action,
            defaults={"description": description},
        )


class Migration(migrations.Migration):
    dependencies = [("iam", "0009_finance_period_close_permission")]
    operations = [migrations.RunPython(add_permissions, migrations.RunPython.noop)]
