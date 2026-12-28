from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("iam", "0009_patient_enrollment_challenge")]
    operations = [
        migrations.AddField(model_name="patientenrollmentchallenge", name="delivery_status", field=models.CharField(default="pending", max_length=16)),
        migrations.AddField(model_name="patientenrollmentchallenge", name="provider_reference", field=models.CharField(blank=True, default="", max_length=255)),
    ]
