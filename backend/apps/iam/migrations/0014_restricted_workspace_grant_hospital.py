import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("administration", "0001_initial"),
        ("iam", "0013_enrollment_revocation"),
    ]

    operations = [
        migrations.AddField(
            model_name="workspacegrant",
            name="hospital",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="workspace_grants",
                to="administration.hospitalprofile",
            ),
        ),
        migrations.AddConstraint(
            model_name="workspacegrant",
            constraint=models.CheckConstraint(
                condition=~models.Q(access_class="restricted")
                | models.Q(hospital__isnull=False),
                name="ck_iam_restricted_grant_hospital",
            ),
        ),
    ]
