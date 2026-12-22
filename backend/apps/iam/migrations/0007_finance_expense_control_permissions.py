from django.db import migrations

PERMISSIONS = (
    ("expense_draft", "view", "View hospital-scoped Finance expense register"),
    ("expense_draft", "create", "Create Finance expense drafts"),
    ("expense_draft", "update", "Edit draft and rejected Finance expenses"),
    ("expense_approval", "view", "View submitted Finance expenses and approval history"),
    ("expense_approval", "submit", "Submit or resubmit a Finance expense"),
    ("expense_department_approval", "approve", "Approve expenses at the department stage"),
    ("expense_department_approval", "reject", "Reject expenses at the department stage"),
    ("expense_finance_approval", "approve", "Approve expenses at the Finance stage"),
    ("expense_finance_approval", "reject", "Reject expenses at the Finance stage"),
    ("expense_approval_authority", "view", "View configured expense approval authorities"),
    ("expense_approval_authority", "configure", "Nominate or request changes to expense approval authorities"),
    ("expense_authority_review", "approve", "Independently approve expense authority requests"),
    ("expense_authority_review", "reject", "Reject expense authority requests"),
    ("expense_accounting", "view", "View accounting journals generated from approved expenses"),
    ("expense_accounting", "create", "Generate an accrual journal for a Finance-approved expense"),
    ("expense_payment", "view", "View expense payout status and payment attempts"),
    ("expense_payment", "create", "Queue an approved expense for external payout"),
    ("expense_payment", "update", "Record payment provider status for an expense payout"),
    ("expense_payment_reconcile", "approve", "Reconcile a paid expense payout to the bank statement"),
    ("expense_evidence_policy", "view", "View expense evidence policies"),
    ("expense_evidence_policy", "configure", "Configure Finance expense evidence requirements"),
    ("expense_evidence_exception", "approve", "Authorize reasoned exceptions to missing expense evidence"),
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
    dependencies = [
        ("iam", "0006_break_glass_grant_snapshot"),
        ("iam", "0005_finance_petty_cash_fund_permissions"),
    ]

    operations = [migrations.RunPython(add_permissions, migrations.RunPython.noop)]
