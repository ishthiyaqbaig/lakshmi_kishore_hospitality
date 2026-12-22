from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("finance", "0003_financepostingmapping")]

    # integration/full-stack-44-modules already adds these fields in
    # 0004_finance_lifecycle. Keep this dependency as a no-op so the PR's
    # downstream subledger migrations remain connected without adding the
    # same columns twice when the two branches are merged.
    operations = []
