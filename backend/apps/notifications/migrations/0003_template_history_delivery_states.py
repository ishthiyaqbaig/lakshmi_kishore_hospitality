import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("notifications", "0002_notificationpreference_notificationtemplate_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="NotificationTemplateVersion",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("version", models.PositiveIntegerField()),
                ("snapshot", models.JSONField()),
                ("recorded_at", models.DateTimeField(auto_now_add=True)),
                ("recorded_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ("template", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="history", to="notifications.notificationtemplate")),
            ],
            options={"ordering": ["-version"]},
        ),
        migrations.CreateModel(
            name="CommunicationAttempt",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("number", models.PositiveIntegerField()),
                ("started_at", models.DateTimeField()),
                ("finished_at", models.DateTimeField(null=True)),
                ("outcome", models.CharField(default="processing", max_length=32)),
                ("error_code", models.CharField(blank=True, default="", max_length=80)),
                ("dispatch", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="attempts", to="notifications.communicationdispatch")),
            ],
            options={"ordering": ["number"]},
        ),
        migrations.AddConstraint(model_name="communicationattempt", constraint=models.UniqueConstraint(fields=("dispatch", "number"), name="uq_com_attempt_number")),
        migrations.AddConstraint(model_name="notificationtemplateversion", constraint=models.UniqueConstraint(fields=("template", "version"), name="uq_com_template_version")),
    ] + [
        migrations.AlterField(model_name=model, name=field, field=models.CharField(
            choices=[("en", "English"), ("hi", "Hindi"), ("te", "Telugu"), ("ur", "Urdu")],
            default="en", max_length=8))
        for model, field in [("notificationtemplate", "language"), ("notificationpreference", "preferred_language"), ("communicationdispatch", "language"), ("hospitalannouncement", "language")]
    ] + [
        migrations.AlterField(model_name="communicationdispatch", name="status", field=models.CharField(
            choices=[("pending", "Pending Dispatch"), ("processing", "Processing"), ("sent", "Accepted by provider"), ("cancelled", "Cancelled"),
            ("delivered", "Delivered"), ("failed", "Delivery Failed"),
            ("blocked_provider_unavailable", "Blocked (External Provider Unavailable)"),
            ("blocked_phi_guard", "Blocked (Confidential Clinical / PHI Guard)"),
            ("suppressed_by_preference", "Suppressed by User Preference")],
            default="pending", max_length=32, db_index=True)),
    ]
