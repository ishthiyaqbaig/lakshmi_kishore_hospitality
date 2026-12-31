from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("notifications", "0003_template_history_delivery_states"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.AddField(model_name="hospitalannouncement", name="status", field=models.CharField(max_length=20, default="published", choices=[("draft","Draft"),("scheduled","Scheduled"),("published","Published"),("expired","Expired"),("withdrawn","Withdrawn"),("archived","Archived")])),
        migrations.AddField(model_name="hospitalannouncement", name="scheduled_for", field=models.DateTimeField(null=True, blank=True)),
        migrations.AddField(model_name="hospitalannouncement", name="expires_at", field=models.DateTimeField(null=True, blank=True)),
        migrations.AddField(model_name="hospitalannouncement", name="scheduled_grant_id", field=models.UUIDField(null=True, blank=True)),
        migrations.AddField(model_name="hospitalannouncement", name="created_by", field=models.ForeignKey(to=settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT, null=True, related_name="created_communication_announcements")),
        migrations.AlterField(model_name="hospitalannouncement", name="outbox_event_id", field=models.UUIDField(null=True)),
        migrations.AlterField(model_name="hospitalannouncement", name="published_at", field=models.DateTimeField(null=True)),
        migrations.AlterField(model_name="hospitalannouncement", name="published_by", field=models.ForeignKey(to=settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT, null=True, related_name="published_announcements")),
    ]
