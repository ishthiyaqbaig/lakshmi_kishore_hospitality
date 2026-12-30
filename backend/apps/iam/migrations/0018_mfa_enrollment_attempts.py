from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("iam", "0017_recovery_contact_verification")]
    operations = [
        migrations.AddField(model_name="mfadevice", name="enrollment_attempts",
            field=models.PositiveSmallIntegerField(default=0)),
    ]
