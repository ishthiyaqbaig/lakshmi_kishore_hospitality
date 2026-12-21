from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [("iam", "0004_break_glass_policy"), ("iam", "0005_finance_petty_cash_fund_permissions")]
    operations = [
        migrations.AddField(model_name="breakglasspolicy", name="submitted_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="breakglasspolicy", name="submitted_by", field=models.ForeignKey(blank=True, null=True, on_delete=models.deletion.PROTECT, related_name="submitted_break_glass_policies", to="iam.user")),
        migrations.AddField(model_name="breakglasspolicy", name="approved_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="breakglasspolicy", name="approved_by", field=models.ForeignKey(blank=True, null=True, on_delete=models.deletion.PROTECT, related_name="approved_break_glass_policies", to="iam.user")),
        migrations.AddField(model_name="breakglasspolicy", name="published_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="breakglasspolicy", name="published_by", field=models.ForeignKey(blank=True, null=True, on_delete=models.deletion.PROTECT, related_name="published_break_glass_policies", to="iam.user")),
    ]
