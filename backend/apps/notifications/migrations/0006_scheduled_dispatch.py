from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("notifications", "0005_consent_template_reference")]
    operations = [
        migrations.AddField(model_name="communicationdispatch", name="scheduled_at", field=models.DateTimeField(null=True, blank=True)),
        migrations.AlterField(model_name="communicationdispatch", name="status", field=models.CharField(
            choices=[("scheduled","Scheduled"),("pending","Pending Dispatch"),("processing","Processing"),
            ("sent","Accepted by provider"),("cancelled","Cancelled"),("delivered","Delivered"),
            ("failed","Delivery Failed"),("blocked_provider_unavailable","Blocked (External Provider Unavailable)"),
            ("blocked_phi_guard","Blocked (Confidential Clinical / PHI Guard)"),
            ("suppressed_by_preference","Suppressed by User Preference")], default="pending", max_length=32, db_index=True)),
    ]
