from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("appointments", "0007_preregistration_portal_user")]
    operations = [
        migrations.RemoveConstraint(model_name="appointment", name="ck_appointment_patient_or_portal_user"),
        migrations.AddConstraint(model_name="appointment", constraint=models.CheckConstraint(condition=models.Q(patient__isnull=False) | models.Q(portal_user__isnull=False), name="ck_appointment_booking_identity_present")),
    ]
