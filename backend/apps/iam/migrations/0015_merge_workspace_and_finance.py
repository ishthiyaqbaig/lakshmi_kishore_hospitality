from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0014_merge_enrollment_finance"),
        ("iam", "0012_workspace_grant_access_class_compat"),
    ]

    # Both branches record the same physical constraint in ProjectState.
    operations = [
        migrations.SeparateDatabaseAndState(state_operations=[
            migrations.RemoveConstraint("workspacegrant", "ck_iam_grant_access_class"),
            migrations.AddConstraint(
                "workspacegrant",
                models.CheckConstraint(
                    condition=models.Q(access_class__in=["clinical", "restricted"]),
                    name="ck_iam_grant_access_class",
                ),
            ),
        ]),
    ]
