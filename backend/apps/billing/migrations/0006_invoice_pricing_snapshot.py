from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("billing", "0005_invoice_billing_date")]
    operations = [
        migrations.AddField(
            model_name="invoice",
            name="pricing_snapshot",
            field=models.JSONField(default=dict, editable=False, blank=True),
        ),
    ]
