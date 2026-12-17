import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("finance", "0003_financepostingmapping")]

    operations = [
        migrations.AddField(
            model_name="journalentry",
            name="reversal_of",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="reversal_entry",
                to="finance.journalentry",
            ),
        ),
        migrations.AddField(
            model_name="journalentry",
            name="reversal_reason",
            field=models.CharField(blank=True, default="", max_length=500),
        ),
    ]
