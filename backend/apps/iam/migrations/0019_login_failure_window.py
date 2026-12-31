from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("iam", "0018_mfa_enrollment_attempts")]
    operations = [
        migrations.AddField(model_name="user", name="last_failed_login_at",
            field=models.DateTimeField(null=True, blank=True)),
    ]
