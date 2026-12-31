from django.db import migrations


class Migration(migrations.Migration):
    """Join the first-visit and Break-Glass migration branches.

    Their model-state operations are already present on the dependency paths;
    this migration records the graph join without repeating them.
    """

    dependencies = [
        ("iam", "0024_breakglassgovernanceapproval"),
        ("iam", "0018_merge_workspace_grant_compat"),
    ]

    operations = []
