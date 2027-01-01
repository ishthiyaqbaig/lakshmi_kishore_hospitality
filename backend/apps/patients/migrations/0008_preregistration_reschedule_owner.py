import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [
        ("appointments", "0008_booking_identity_provenance"),
        ("patients", "0007_first_visit_verification_request"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="patientappointmentreschedulerequest",
            name="patient",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="appointment_reschedule_requests",
                to="patients.patient",
            ),
        ),
        migrations.AddField(
            model_name="patientappointmentreschedulerequest",
            name="portal_user",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="pre_registration_appointment_reschedule_requests",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddConstraint(
            model_name="patientappointmentreschedulerequest",
            constraint=models.CheckConstraint(
                condition=Q(patient__isnull=False, portal_user__isnull=True)
                | Q(patient__isnull=True, portal_user__isnull=False),
                name="ck_pat_apt_resched_exactly_one_owner",
            ),
        ),
    ]
