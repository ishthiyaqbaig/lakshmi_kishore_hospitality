from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("iam", "0012_enrollment_account_evidence")]
    operations = [migrations.AddField(model_name="patientenrollmentchallenge", name="revoked_at", field=models.DateTimeField(blank=True, null=True))]
