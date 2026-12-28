# Generated manually for the FR-IAM recovery policy implementation.

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("iam", "0001_initial")]

    operations = [
        migrations.CreateModel(
            name="PasswordRecoveryChallenge",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("channel", models.CharField(choices=[("email", "Email"), ("mobile", "Mobile")], max_length=12)),
                ("secret_hash", models.CharField(max_length=255)),
                ("reset_proof_hash", models.CharField(blank=True, default="", max_length=255)),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("verified_at", models.DateTimeField(blank=True, null=True)),
                ("consumed_at", models.DateTimeField(blank=True, null=True)),
                ("invalidated_at", models.DateTimeField(blank=True, null=True)),
                ("attempt_count", models.PositiveSmallIntegerField(default=0)),
                ("requested_ip", models.GenericIPAddressField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="password_recovery_challenges", to=settings.AUTH_USER_MODEL)),
            ],
            options={"db_table": "iam_password_recovery_challenges"},
        ),
        migrations.AddIndex(
            model_name="passwordrecoverychallenge",
            index=models.Index(fields=["user", "created_at"], name="idx_iam_recovery_user_created"),
        ),
        migrations.AddIndex(
            model_name="passwordrecoverychallenge",
            index=models.Index(fields=["expires_at", "consumed_at"], name="idx_iam_recovery_expiry_used"),
        ),
    ]
