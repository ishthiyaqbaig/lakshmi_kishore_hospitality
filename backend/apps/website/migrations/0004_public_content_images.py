from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("website", "0003_websitepresentation_websitepresentationrevision_and_more")]
    operations = [
        migrations.AddField(
            model_name="websitepage", name="hero_image",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="website.websitepublicmedia"),
        ),
        migrations.AddField(
            model_name="websiteservicehighlight", name="image",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="website.websitepublicmedia"),
        ),
    ]
