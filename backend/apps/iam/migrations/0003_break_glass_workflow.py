from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    dependencies = [
        ("administration", "0001_initial"),
        ("iam", "0002_password_recovery_challenge"),
    ]

    operations = [
        migrations.CreateModel(
            name="BreakGlassEligibility",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("granted_at", models.DateTimeField(auto_now_add=True)),
                ("revoked_at", models.DateTimeField(null=True, blank=True)),
                ("granted_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="granted_break_glass_eligibilities", to=settings.AUTH_USER_MODEL)),
                ("revoked_by", models.ForeignKey(null=True, blank=True, on_delete=django.db.models.deletion.SET_NULL, related_name="revoked_break_glass_eligibilities", to=settings.AUTH_USER_MODEL)),
                ("user_role", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="break_glass_eligibility", to="iam.userrole")),
            ],
            options={"db_table": "iam_break_glass_eligibilities"},
        ),
        migrations.AddField(
            model_name="breakglassevent", name="encounter_id", field=models.UUIDField(null=True, blank=True),
        ),
        migrations.AddField(
            model_name="breakglassevent", name="ended_reason", field=models.CharField(max_length=40, blank=True, default=""),
        ),
        migrations.AddField(
            model_name="breakglassevent", name="step_up_verified_at", field=models.DateTimeField(null=True, blank=True),
        ),
        migrations.AddField(
            model_name="breakglassevent", name="hospital", field=models.ForeignKey(null=True, blank=True, on_delete=django.db.models.deletion.PROTECT, related_name="break_glass_events", to="administration.hospitalprofile"),
        ),
        migrations.AddField(
            model_name="breakglassevent", name="user_role", field=models.ForeignKey(null=True, blank=True, on_delete=django.db.models.deletion.PROTECT, related_name="break_glass_events", to="iam.userrole"),
        ),
        migrations.AddField(
            model_name="breakglassevent", name="user_session", field=models.ForeignKey(null=True, blank=True, on_delete=django.db.models.deletion.SET_NULL, related_name="break_glass_events", to="iam.usersession"),
        ),
    ]
