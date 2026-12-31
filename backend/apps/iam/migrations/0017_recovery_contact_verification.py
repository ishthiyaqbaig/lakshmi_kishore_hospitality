import uuid
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("iam", "0016_mfa_challenges")]
    operations = [
        migrations.AddField(model_name="user", name="email_recovery_digest", field=models.CharField(max_length=64, blank=True, default="")),
        migrations.AddField(model_name="user", name="phone_recovery_digest", field=models.CharField(max_length=64, blank=True, default="")),
        migrations.CreateModel(name="RecoveryContactChallenge", fields=[
            ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
            ("channel", models.CharField(max_length=10, choices=[("email", "Email"), ("mobile", "Mobile")])),
            ("contact_digest", models.CharField(max_length=64)),
            ("code_hash", models.CharField(max_length=255)),
            ("expires_at", models.DateTimeField()),
            ("attempts", models.PositiveSmallIntegerField(default=0)),
            ("consumed_at", models.DateTimeField(null=True, blank=True)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("user", models.ForeignKey(to="iam.user", on_delete=django.db.models.deletion.CASCADE, related_name="recovery_contact_challenges")),
        ], options={"db_table": "iam_recovery_contact_challenges"}),
    ]
