import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("finance", "0022_petty_cash_configuration_and_custodians")]

    operations = [
        migrations.AlterField(
            model_name="financevoucher",
            name="status",
            field=models.CharField(
                choices=[
                    ("draft", "Draft"),
                    ("submitted", "Submitted"),
                    ("approved", "Approved"),
                    ("rejected", "Rejected"),
                    ("posted", "Posted"),
                    ("cancelled", "Cancelled"),
                ],
                default="draft",
                max_length=12,
            ),
        ),
        migrations.AddField("financevoucher", "submitted_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("financevoucher", "submitted_by_id", models.UUIDField(blank=True, null=True)),
        migrations.AddField("financevoucher", "approved_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("financevoucher", "approved_by_id", models.UUIDField(blank=True, null=True)),
        migrations.AddField("financevoucher", "rejected_at", models.DateTimeField(blank=True, null=True)),
        migrations.AddField("financevoucher", "rejected_by_id", models.UUIDField(blank=True, null=True)),
        migrations.AddField("financevoucher", "rejection_reason", models.CharField(blank=True, default="", max_length=500)),
    ]
