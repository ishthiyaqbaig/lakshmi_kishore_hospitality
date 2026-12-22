from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):
    """Forward-only reconciliation of the published transfer/verification baseline."""

    dependencies = [("inventory", "0004_two_stage_transfer")]

    operations = [
        migrations.AlterField(
            model_name="physicalverificationcount",
            name="status",
            field=models.CharField(
                choices=[
                    ("scheduled", "Scheduled"), ("in_progress", "In Progress"),
                    ("submitted", "Submitted"), ("recount_required", "Recount Required"),
                    ("under_review", "Under Review"), ("adjustments_pending", "Adjustments Pending"),
                    ("completed", "Completed"),
                ], default="in_progress", max_length=20,
            ),
        ),
        migrations.AddField(model_name="physicalverificationcount", name="recount_requested_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="physicalverificationcount", name="recount_reason", field=models.CharField(blank=True, default="", max_length=255)),
        migrations.AddField(model_name="physicalverificationline", name="recount_quantity", field=models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
        migrations.AddField(model_name="physicalverificationline", name="recount_remarks", field=models.CharField(blank=True, default="", max_length=255)),
        migrations.AddField(model_name="physicalverificationline", name="intervening_movement_quantity", field=models.DecimalField(decimal_places=3, default=Decimal("0.000"), max_digits=12)),
        migrations.AddField(model_name="physicalverificationline", name="expected_quantity", field=models.DecimalField(decimal_places=3, default=Decimal("0.000"), max_digits=12)),
    ]
