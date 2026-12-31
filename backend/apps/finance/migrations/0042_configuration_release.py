from importlib import import_module

from django.db import migrations, models

PRIOR = import_module("apps.finance.migrations.0040_policy_review_assignment").SQL
LEGAL = "(p.kind='tax' OR (p.kind='binding' AND p.terms->>'category'='tax_inputs'))"
UPDATED = PRIOR.replace("p.kind='tax'", LEGAL, 1).replace("p.kind<>'tax'", "NOT " + LEGAL, 1)


class Migration(migrations.Migration):
    dependencies = [("finance", "0041_bank_match_evidence")]
    operations = [
        migrations.AlterField(
            model_name="financepolicyproposal", name="kind",
            field=models.CharField(max_length=20, choices=[
                ("tax", "Tax"), ("approval", "Approval"), ("cash_flow", "Cash flow"),
                ("mapping", "Account mapping"), ("numbering", "Voucher numbering"),
                ("binding", "Configuration release"),
            ]),
        ),
        migrations.RunSQL(UPDATED, PRIOR),
    ]
