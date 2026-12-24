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
    ]
