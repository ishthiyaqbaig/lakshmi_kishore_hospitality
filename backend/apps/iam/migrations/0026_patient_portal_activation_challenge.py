import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("administration", "0001_initial"),
        ("iam", "0025_reconcile_first_visit_and_breakglass_state"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="PatientPortalActivationChallenge",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("patient_id", models.UUIDField(db_index=True)),
                ("enrollment_request_id", models.UUIDField(db_index=True)),
                ("idempotency_key_hash", models.CharField(max_length=64)),
                ("credential_hash", models.CharField(max_length=64, unique=True)),
                ("policy_version", models.CharField(max_length=80)),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("attempt_count", models.PositiveSmallIntegerField(default=0)),
                ("max_attempts", models.PositiveSmallIntegerField(default=5)),
                ("consumed_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("hospital", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="patient_portal_activations", to="administration.hospitalprofile")),
                ("issued_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="issued_patient_portal_activations", to=settings.AUTH_USER_MODEL)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="patient_portal_activations", to=settings.AUTH_USER_MODEL)),
            ],
            options={"db_table": "iam_patient_portal_activation_challenges"},
        ),
        migrations.AddConstraint(
            model_name="patientportalactivationchallenge",
            constraint=models.CheckConstraint(condition=models.Q(("max_attempts__gt", 0)), name="ck_iam_portal_activation_attempts_pos"),
        ),
        migrations.AddConstraint(
            model_name="patientportalactivationchallenge",
            constraint=models.CheckConstraint(condition=models.Q(("attempt_count__lte", models.F("max_attempts"))), name="ck_iam_portal_activation_attempts_lte_max"),
        ),
        migrations.AddConstraint(
            model_name="patientportalactivationchallenge",
            constraint=models.UniqueConstraint(condition=models.Q(("consumed_at__isnull", True), ("revoked_at__isnull", True)), fields=("patient_id",), name="uq_iam_patient_portal_activation_open"),
        ),
        migrations.AddConstraint(
            model_name="patientportalactivationchallenge",
            constraint=models.UniqueConstraint(fields=("hospital", "idempotency_key_hash"), name="uq_iam_patient_portal_activation_key"),
        ),
        migrations.AddIndex(
            model_name="patientportalactivationchallenge",
            index=models.Index(fields=["user", "expires_at", "consumed_at"], name="idx_iam_portal_activation_user"),
        ),
    ]
