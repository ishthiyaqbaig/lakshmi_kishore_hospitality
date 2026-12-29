from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0022_finance_petty_cash_ledger"),
        ("finance", "0024_finance_pet_custody_adjustments"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.RemoveField(
                    model_name="financepettycashfund",
                    name="cash_account",
                ),
            ],
        ),
    ]
