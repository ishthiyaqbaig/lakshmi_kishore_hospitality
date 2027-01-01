from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("billing", "0009_billing_release")]
    operations = [
        migrations.AddField("billingchargerequest", "tariff_snapshot",
                            models.JSONField(default=dict, editable=False, blank=True)),
    ]
