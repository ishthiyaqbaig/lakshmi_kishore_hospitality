from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("inventory", "0005_transfer_discrepancy_lifecycle")]

    operations = [
        migrations.AlterField(
            model_name="physicalverificationcount",
            name="status",
            field=models.CharField(
                choices=[
                    ("in_progress", "In Progress"),
                    ("submitted", "Submitted"),
                    ("adjustments_pending", "Adjustments Pending"),
                    ("recount_required", "Recount Required"),
                    ("completed", "Completed"),
                ],
                default="in_progress",
                max_length=20,
            ),
        ),
    ]
