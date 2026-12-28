from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("iam", "0011_workspace_grant_access_class")]
    operations = [migrations.AddField(model_name="patientenrollmentchallenge", name="enrolled_user", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="created_enrollment_challenges", to="iam.user"))]
