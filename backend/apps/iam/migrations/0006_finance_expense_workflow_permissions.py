from django.db import migrations


PERMISSIONS = (
    ("expense_approval", "view", "View submitted Finance expenses and approval history"),
    ("expense_approval", "submit", "Submit or resubmit a Finance expense"),
    ("expense_approval", "approve", "Approve a Finance expense at an assigned stage"),
    ("expense_approval", "reject", "Reject a Finance expense with a reason"),
    ("expense_approval_authority", "view", "View configured Finance expense approvers and limits"),
    ("expense_approval_authority", "configure", "Configure named Finance expense approvers and limits"),
    ("expense_evidence_policy", "view", "View required evidence rules for Finance expense categories"),
    ("expense_evidence_policy", "configure", "Configure required evidence rules for Finance expense categories"),
    ("expense_evidence_exception", "approve", "Authorize a reasoned exception to missing required Finance expense evidence"),
)


def add_expense_workflow_permissions(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    for resource_code, action, description in PERMISSIONS:
        Permission.objects.get_or_create(
            module_code="FR-FIN",
            resource_code=resource_code,
            action=action,
            defaults={"description": description},
        )


class Migration(migrations.Migration):
    dependencies = [("iam", "0005_finance_petty_cash_fund_permissions")]
    operations = [migrations.RunPython(add_expense_workflow_permissions, migrations.RunPython.noop)]
