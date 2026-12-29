from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("patients", "0009_first_visit_linkage_audit")]

    operations = [
        migrations.AddField(
            model_name="firstvisitverificationrequest",
            name="portal_account_owner_confirmed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
