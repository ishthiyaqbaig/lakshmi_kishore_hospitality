import uuid
from django.db import migrations, models
import django.db.models.deletion
from django.conf import settings


class Migration(migrations.Migration):
    dependencies = [("iam", "0015_merge_workspace_and_finance")]
    operations = [
        migrations.AddField("mfadevice", "last_counter", models.BigIntegerField(default=-1)),
        migrations.AddField("mfadevice", "recovery_hashes", models.JSONField(default=list)),
        migrations.CreateModel(name="MfaLoginChallenge", fields=[
            ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
            ("expires_at", models.DateTimeField()),
            ("attempts", models.PositiveSmallIntegerField(default=0)),
            ("consumed_at", models.DateTimeField(null=True, blank=True)),
            ("user", models.ForeignKey(to=settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.CASCADE)),
            ("grant", models.ForeignKey(to="iam.workspacegrant", on_delete=django.db.models.deletion.CASCADE)),
        ]),
    ]
