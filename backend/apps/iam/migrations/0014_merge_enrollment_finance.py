from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0009_finance_petty_cash_workflow_permissions"),
        ("iam", "0013_enrollment_revocation"),
        ("iam", "0012_workspace_grant_access_class_compat"),
    ]

    operations = []
