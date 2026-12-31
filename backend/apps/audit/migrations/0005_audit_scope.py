from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("audit", "0004_system_backup_restore")]
    operations = [
        migrations.AddField(model_name="auditevent", name="hospital_id", field=models.UUIDField(null=True, blank=True, db_index=True)),
        migrations.AddField(model_name="auditevent", name="department_id", field=models.UUIDField(null=True, blank=True, db_index=True)),
    ]
