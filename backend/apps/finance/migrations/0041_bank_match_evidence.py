from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("finance", "0040_policy_review_assignment")]
    operations = [
        migrations.AddField(
            model_name="financecorrectionevent",
            name="match_evidence",
            field=models.JSONField(default=dict, blank=True),
        ),
    ]
