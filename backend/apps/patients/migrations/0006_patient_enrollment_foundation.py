import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [
        ("administration", "0001_initial"),
        ("patients", "0005_patientappointmentreschedulerequest_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="PatientIdentityVerificationRequest",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("state", models.CharField(choices=[("requested", "Requested"), ("verified", "Verified"), ("rejected", "Rejected"), ("revoked", "Revoked")], db_index=True, default="requested", max_length=16)),
                ("evidence_references", models.JSONField(blank=True, default=list)),
                ("idempotency_key_hash", models.CharField(max_length=64)),
                ("request_fingerprint", models.CharField(max_length=64)),
                ("decision_idempotency_key_hash", models.CharField(blank=True, default="", max_length=64)),
                ("decision_fingerprint", models.CharField(blank=True, default="", max_length=64)),
                ("decision_code", models.CharField(blank=True, default="", max_length=64)),
                ("policy_version", models.CharField(blank=True, default="", max_length=80)),
                ("requested_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("decided_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="patient_identity_verification_decisions", to=settings.AUTH_USER_MODEL)),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="patient_verification_requests", to="administration.hospitalprofile")),
                ("patient", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="identity_verification_requests", to="patients.patient")),
                ("requested_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="patient_identity_verification_requests", to=settings.AUTH_USER_MODEL)),
            ],
            options={"db_table": "pat_identity_verification_requests", "ordering": ["-requested_at", "-id"]},
        ),
        migrations.AddConstraint(
            model_name="patientidentityverificationrequest",
            constraint=models.UniqueConstraint(fields=("hospital", "idempotency_key_hash"), name="uq_pat_verify_request_key"),
        ),
        migrations.AddConstraint(
            model_name="patientidentityverificationrequest",
            constraint=models.UniqueConstraint(condition=Q(state="requested"), fields=("patient",), name="uq_pat_verify_pending_patient"),
        ),
        migrations.AddConstraint(
            model_name="patientidentityverificationrequest",
            constraint=models.CheckConstraint(condition=(Q(state="requested", decided_at__isnull=True, decided_by__isnull=True, decision_code="", policy_version="", decision_idempotency_key_hash="", decision_fingerprint="") | Q(state__in=["verified", "rejected", "revoked"], decided_at__isnull=False, decided_by__isnull=False, decision_code__gt="", policy_version__gt="", decision_idempotency_key_hash__gt="", decision_fingerprint__gt="")), name="ck_pat_verify_decision_state"),
        ),
        migrations.CreateModel(
            name="PatientPortalEnrollmentRequest",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("state", models.CharField(choices=[("requested", "Requested"), ("activation_pending", "Activation Pending"), ("active", "Active"), ("denied", "Denied"), ("revoked", "Revoked")], db_index=True, default="requested", max_length=24)),
                ("idempotency_key_hash", models.CharField(max_length=64)),
                ("request_fingerprint", models.CharField(max_length=64)),
                ("requested_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="patient_portal_enrollment_requests", to="administration.hospitalprofile")),
                ("patient", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="portal_enrollment_requests", to="patients.patient")),
                ("requested_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="patient_portal_enrollment_requests", to=settings.AUTH_USER_MODEL)),
            ],
            options={"db_table": "pat_portal_enrollment_requests", "ordering": ["-requested_at", "-id"]},
        ),
        migrations.AddConstraint(
            model_name="patientportalenrollmentrequest",
            constraint=models.UniqueConstraint(fields=("hospital", "idempotency_key_hash"), name="uq_pat_enrollment_request_key"),
        ),
        migrations.AddConstraint(
            model_name="patientportalenrollmentrequest",
            constraint=models.UniqueConstraint(condition=Q(state__in=["requested", "activation_pending", "active"]), fields=("patient",), name="uq_pat_enrollment_open_patient"),
        ),
    ]
