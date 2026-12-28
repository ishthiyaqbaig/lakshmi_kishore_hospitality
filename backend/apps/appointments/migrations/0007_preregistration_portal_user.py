from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("appointments", "0006_merge_phone_booking")]
    operations = [
        migrations.AlterField(model_name="appointment", name="patient", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="appointments", to="patients.patient")),
        migrations.AddField(model_name="appointment", name="portal_user", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="pre_registration_appointments", to="iam.user")),
        migrations.AddConstraint(model_name="appointment", constraint=models.CheckConstraint(condition=models.Q(patient__isnull=False, portal_user__isnull=True) | models.Q(patient__isnull=True, portal_user__isnull=False), name="ck_appointment_patient_or_portal_user")),
    ]
