"""Register decisions are never operational tax or mapping releases."""
from importlib import import_module

from django.db import migrations, models

previous = import_module("apps.finance.migrations.0042_configuration_release")
legal = "(" + previous.LEGAL + " OR (p.kind='register' AND p.name='POL-009'))"
sql = previous.UPDATED.replace(previous.LEGAL, legal).replace(
    "OR (NEW.action='supersede'",
    """OR (NEW.action='suspend' AND previous_state='ACTIVE' AND NEW.state='SUSPENDED')
              OR (NEW.action='retire' AND previous_state IN ('ACTIVE','SUSPENDED') AND NEW.state='RETIRED')
              OR (NEW.action='supersede'""", 1)


class Migration(migrations.Migration):
    dependencies = [("finance", "0044_source_reversal_evidence")]
    operations = [
        migrations.AlterField(model_name="financepolicyproposal", name="kind",
            field=models.CharField(max_length=20, choices=[
                ("tax", "Tax"), ("approval", "Approval"), ("cash_flow", "Cash flow"),
                ("mapping", "Account mapping"), ("numbering", "Voucher numbering"),
                ("binding", "Configuration release"), ("register", "Policy register")])),
        migrations.RunSQL(sql, previous.UPDATED),
    ]
