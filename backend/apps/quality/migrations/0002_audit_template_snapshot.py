from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("quality", "0001_initial")]
    operations = [migrations.AddField(model_name="qualityauditrun", name="template_snapshot", field=models.JSONField(default=dict, blank=True))]
