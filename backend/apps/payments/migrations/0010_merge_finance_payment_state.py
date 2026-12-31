"""Join published payment state histories without repeating schema operations."""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0008_finance_payment_state"),
        ("payments", "0009_alter_advancecashmovement_id_alter_countersession_id_and_more"),
    ]
    operations = []
