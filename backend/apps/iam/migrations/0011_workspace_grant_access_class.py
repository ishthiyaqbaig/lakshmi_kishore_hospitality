from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("iam", "0010_enrollment_delivery_state")]
    operations = [
        migrations.AddField(model_name="workspacegrant", name="access_class", field=models.CharField(default="clinical", max_length=16)),
        migrations.AddConstraint(model_name="workspacegrant", constraint=models.CheckConstraint(condition=models.Q(access_class__in=["clinical", "restricted"]), name="ck_iam_grant_access_class")),
    ]
