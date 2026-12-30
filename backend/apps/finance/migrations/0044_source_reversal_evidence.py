from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("finance", "0043_petty_advance")]
    operations = [
        migrations.CreateModel(
            name="FinanceReversalEvidence",
            fields=[
                ("reversal", models.OneToOneField(primary_key=True, serialize=False,
                    on_delete=models.PROTECT, to="finance.journalentry")),
                ("hospital", models.ForeignKey(on_delete=models.PROTECT, to="administration.hospitalprofile")),
                ("digest", models.CharField(max_length=64)),
                ("reference", models.CharField(max_length=200)),
                ("provider_return", models.CharField(max_length=200, null=True)),
                ("recorded_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"constraints": [models.UniqueConstraint(
                fields=("hospital", "provider_return"), name="fin_unique_provider_return")]},
        ),
        migrations.RunSQL(
            "CREATE TRIGGER fin_immutable BEFORE UPDATE OR DELETE ON finance_financereversalevidence "
            "FOR EACH ROW EXECUTE FUNCTION fin_protect_policy_history();",
            "DROP TRIGGER fin_immutable ON finance_financereversalevidence;",
        ),
    ]
