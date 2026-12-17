from django.db import migrations, models


def copy_primary_department(apps, schema_editor):
    ServiceCatalog = apps.get_model("administration", "ServiceCatalog")
    for service in ServiceCatalog.objects.exclude(department_id__isnull=True).iterator():
        service.departments.add(service.department_id)


class Migration(migrations.Migration):
    dependencies = [("administration", "0001_initial")]
    operations = [
        migrations.AddField(model_name="servicecatalog", name="departments", field=models.ManyToManyField(blank=True, related_name="catalog_services", to="administration.department")),
        migrations.RunPython(copy_primary_department, migrations.RunPython.noop),
    ]
