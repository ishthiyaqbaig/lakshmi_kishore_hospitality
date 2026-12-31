from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("finance", "0042_configuration_release")]
    operations = [
        migrations.AddField(
            model_name="financepettycashmovement", name="advance",
            field=models.ForeignKey("finance.financepettycashmovement", null=True, blank=True,
                                    on_delete=models.PROTECT, related_name="clearances"),
        ),
    ]
