from django.db import migrations


PERMISSIONS = (
    ("petty_cash_transaction", "view", "View petty cash transactions and journal links"),
    ("petty_cash_transaction", "create", "Create petty cash transaction drafts"),
    ("petty_cash_transaction", "update", "Update petty cash transaction drafts"),
    ("petty_cash_transaction", "submit", "Submit petty cash transactions for approval"),
    ("petty_cash_transaction", "approve", "Approve petty cash transactions"),
    ("petty_cash_transaction", "reject", "Reject petty cash transactions"),
    ("petty_cash_transaction", "release", "Post approved petty cash transactions"),
    ("petty_cash_reconciliation", "view", "View petty cash reconciliations"),
    ("petty_cash_reconciliation", "create", "Submit physical petty cash counts"),
    ("petty_cash_reconciliation", "approve", "Approve petty cash reconciliations"),
    ("petty_cash_reconciliation", "reject", "Reject petty cash reconciliations"),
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
    dependencies = [("iam", "0008_merge_20261224_1155")]
    operations = [migrations.RunPython(add_permissions, migrations.RunPython.noop)]
