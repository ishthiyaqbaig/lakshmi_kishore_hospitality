from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    dependencies = [
        ("iam", "0008_merge_20261224_1155"),
        ("administration", "0002_service_catalog_departments"),
    ]

    operations = [
        migrations.CreateModel(
            name="PatientEnrollmentChallenge",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("enrollment_identifier", models.CharField(db_index=True, max_length=32)),
                ("purpose", models.CharField(choices=[("account_enrollment", "Patient account enrollment")], max_length=32)),
                ("otp_hash", models.CharField(max_length=255)),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("attempt_count", models.PositiveSmallIntegerField(default=0)),
                ("max_attempts", models.PositiveSmallIntegerField(default=5)),
                ("resend_count", models.PositiveSmallIntegerField(default=0)),
                ("last_sent_at", models.DateTimeField(blank=True, null=True)),
                ("verified_at", models.DateTimeField(blank=True, null=True)),
                ("consumed_at", models.DateTimeField(blank=True, null=True)),
                ("invalidated_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("hospital", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="patient_enrollment_challenges", to="administration.hospitalprofile")),
            ],
            options={"db_table": "iam_patient_enrollment_challenges"},
        ),
        migrations.AddConstraint(model_name="patientenrollmentchallenge", constraint=models.CheckConstraint(condition=models.Q(max_attempts__gt=0), name="ck_iam_enroll_max_attempts_pos")),
        migrations.AddConstraint(model_name="patientenrollmentchallenge", constraint=models.CheckConstraint(condition=models.Q(attempt_count__lte=models.F("max_attempts")), name="ck_iam_enroll_attempts_lte_max")),
        migrations.AddConstraint(model_name="patientenrollmentchallenge", constraint=models.UniqueConstraint(condition=models.Q(consumed_at__isnull=True, invalidated_at__isnull=True), fields=("enrollment_identifier", "purpose"), name="uq_iam_enroll_active_identifier_purpose")),
        migrations.AddIndex(model_name="patientenrollmentchallenge", index=models.Index(fields=["enrollment_identifier", "purpose", "created_at"], name="idx_iam_enroll_ident_created")),
        migrations.AddIndex(model_name="patientenrollmentchallenge", index=models.Index(fields=["expires_at", "consumed_at", "invalidated_at"], name="idx_iam_enroll_lifecycle")),
    ]
