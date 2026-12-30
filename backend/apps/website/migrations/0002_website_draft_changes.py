from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("website", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name=name,
            name="draft_changes",
            field=models.JSONField(blank=True, default=dict),
        )
        for name in ("websitepage", "websiteservicehighlight", "websitesettings")
    ]
