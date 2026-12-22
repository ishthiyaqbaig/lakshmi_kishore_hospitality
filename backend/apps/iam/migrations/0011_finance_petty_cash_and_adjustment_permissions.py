from django.db import migrations


PERMISSIONS = (
    ("petty_cash_movement", "view", "View scoped petty cash transaction history and balances"),
    ("petty_cash_movement", "create", "Prepare petty cash opening, issue, settlement, return, replenishment, and count records"),
    ("petty_cash_movement", "submit", "Submit a petty cash record for two-stage approval"),
    ("petty_cash_department_approval", "approve", "Department-review a petty cash movement"),
    ("petty_cash_finance_approval", "approve", "Independently Finance-approve a petty cash movement"),
    ("petty_cash_finance_approval", "reject", "Reject a petty cash movement with reason"),
    ("petty_cash_post", "approve", "Post a Finance-approved petty cash journal"),
    ("financial_adjustment", "view", "View linked financial adjustments"),
    ("financial_adjustment", "create", "Prepare a balanced adjustment to an immutable posted journal"),
    ("financial_adjustment", "submit", "Submit a financial adjustment for independent review"),
    ("financial_adjustment_approval", "approve", "Independently approve a financial adjustment"),
    ("financial_adjustment_approval", "reject", "Reject a financial adjustment with reason"),
    ("financial_adjustment_post", "approve", "Post an approved financial adjustment in an open period"),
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
    dependencies = [("iam", "0010_finance_voucher_lifecycle_permissions")]
    operations = [migrations.RunPython(add_permissions, migrations.RunPython.noop)]
