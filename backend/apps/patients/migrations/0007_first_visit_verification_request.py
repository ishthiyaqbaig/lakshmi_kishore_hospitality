import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [
        ("appointments", "0008_booking_identity_provenance"),
        ("administration", "0001_initial"),
        ("patients", "0006_patient_enrollment_foundation"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="FirstVisitVerificationRequest",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("state", models.CharField(choices=[("requested", "Requested"), ("verified", "Verified"), ("rejected", "Rejected")], db_index=True, default="requested", max_length=16)),
                ("idempotency_key_hash", models.CharField(max_length=64)),
                ("request_fingerprint", models.CharField(max_length=64)),
                ("decision_idempotency_key_hash", models.CharField(blank=True, default="", max_length=64)),
                ("decision_fingerprint", models.CharField(blank=True, default="", max_length=64)),
                ("decision_code", models.CharField(blank=True, default="", max_length=64)),
                ("evidence_references", models.JSONField(blank=True, default=list)),
                ("policy_version", models.CharField(blank=True, default="", max_length=80)),
                ("requested_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("appointment", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="first_visit_verification_requests", to="appointments.appointment")),
                ("candidate_patient", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="first_visit_verification_requests", to="patients.patient")),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="first_visit_verification_requests", to="administration.hospitalprofile")),
                ("portal_user", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="first_visit_verification_requests", to=settings.AUTH_USER_MODEL)),
                ("requested_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="first_visit_verification_requests_initiated", to=settings.AUTH_USER_MODEL)),
                ("reviewed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="first_visit_verification_requests_reviewed", to=settings.AUTH_USER_MODEL)),
            ],
            options={"db_table": "pat_first_visit_verification_requests", "ordering": ["-requested_at", "-id"]},
        ),
        migrations.AddConstraint(
            model_name="firstvisitverificationrequest",
            constraint=models.UniqueConstraint(fields=("hospital", "idempotency_key_hash"), name="uq_pat_first_visit_request_key"),
        ),
        migrations.AddConstraint(
            model_name="firstvisitverificationrequest",
            constraint=models.UniqueConstraint(condition=Q(state="requested"), fields=("appointment",), name="uq_pat_first_visit_open_appt"),
        ),
        migrations.AddConstraint(
            model_name="firstvisitverificationrequest",
            constraint=models.CheckConstraint(condition=(Q(state="requested", reviewed_at__isnull=True, reviewed_by__isnull=True, decision_code="", policy_version="", decision_idempotency_key_hash="", decision_fingerprint="") | Q(state__in=["verified", "rejected"], reviewed_at__isnull=False, reviewed_by__isnull=False, decision_code__gt="", policy_version__gt="", decision_idempotency_key_hash__gt="", decision_fingerprint__gt="")), name="ck_pat_first_visit_review_state"),
        ),
    ]
