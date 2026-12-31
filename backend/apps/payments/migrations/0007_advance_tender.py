from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payments", "0006_cash_advance")]
    operations = [
        migrations.AddField("advancecashmovement", "method", models.CharField(max_length=20, default="cash")),
        migrations.AddField("advancecashmovement", "confirmation",
                            models.CharField(max_length=180, blank=True, default="")),
    ]
