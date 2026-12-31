"""Align UUID serialization and self-reference metadata without rewriting payment tables."""
import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payments", "0007_advance_tender"), ("payments", "0004_patient_advance_deposit")]
    operations = [
        migrations.SeparateDatabaseAndState(state_operations=[
            migrations.AlterField(model_name="advancecashmovement", name="id",
                field=models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            migrations.AlterField(model_name="countersession", name="id",
                field=models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            migrations.AlterField(model_name="invoicebalanceentry", name="original",
                field=models.ForeignKey(null=True, on_delete=models.PROTECT, to="payments.invoicebalanceentry")),
        ])
    ]
