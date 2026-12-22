import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0005_break_glass_policy_governance"),
    ]

    operations = [
        migrations.AddField(
            model_name="breakglassevent",
            name="workspace_grant",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="break_glass_events",
                to="iam.workspacegrant",
            ),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="policy",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="grant_events",
                to="iam.breakglasspolicy",
            ),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="policy_version",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="allowed_record_categories",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="allowed_actions",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="policy_duration_minutes",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="reauthentication_mode",
            field=models.CharField(blank=True, default="", max_length=40),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="review_deadline_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="justification",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="revoked_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="revoked_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="revoked_break_glass_events",
                to="iam.user",
            ),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="revocation_reason",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="activation_audit_id",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="end_audit_id",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="revocation_audit_id",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="expiry_audit_id",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="breakglassevent",
            name="request_audit_id",
            field=models.UUIDField(blank=True, null=True),
        ),
    ]
