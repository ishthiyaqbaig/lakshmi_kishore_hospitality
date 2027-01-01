"""Allow append-only assignment while a policy awaits review."""

from importlib import import_module

from django.db import migrations

PRIOR = import_module("apps.finance.migrations.0039_policy_clarification_revocation").UPDATED
SQL = PRIOR.replace("('submit','withdraw')", "('submit','withdraw','assign_review')").replace(
    "OR (NEW.action='review'",
    "OR (NEW.action='assign_review' AND previous_state='SUBMITTED' AND NEW.state='SUBMITTED')\n"
    "              OR (NEW.action='review'",
    1,
)


class Migration(migrations.Migration):
    dependencies = [("finance", "0039_policy_clarification_revocation")]
    operations = [migrations.RunSQL(SQL, PRIOR)]
