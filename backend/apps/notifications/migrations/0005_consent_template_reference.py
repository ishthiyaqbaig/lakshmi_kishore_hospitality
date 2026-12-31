from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("notifications", "0004_announcement_lifecycle")]
    operations = [
        migrations.AddField(model_name="notificationpreference", name="email_opt_in", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="notificationpreference", name="sms_opt_in", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="notificationpreference", name="whatsapp_opt_in", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="communicationdispatch", name="template_version", field=models.PositiveIntegerField(null=True, blank=True)),
    ]
