import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("administration", "0001_initial"),
        ("government_schemes", "0002_local_authorization_decisions"),
        ("patients", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="GovExternalRequestLog",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "request_type",
                    models.CharField(
                        choices=[
                            ("eligibility_verify", "External Eligibility Verification"),
                            ("authorization_submit", "External Authorization Submission"),
                            ("claim_submit", "External Claim Submission"),
                        ],
                        default="eligibility_verify",
                        max_length=30,
                    ),
                ),
                ("external_reference_id", models.CharField(blank=True, default="", max_length=120)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending_interface", "Pending Approved External Interface"),
                            ("failed_unavailable", "Failed — External Portal Unavailable"),
                            ("reconciled", "Locally Reconciled (Not Externally Verified)"),
                        ],
                        default="pending_interface",
                        max_length=30,
                    ),
                ),
                ("attempt_count", models.PositiveIntegerField(default=1)),
                ("last_error_code", models.CharField(blank=True, default="", max_length=80)),
                ("last_error_message", models.TextField(blank=True, default="")),
                ("requested_at", models.DateTimeField(auto_now_add=True)),
                ("last_attempted_at", models.DateTimeField(auto_now=True)),
                ("reconciled_at", models.DateTimeField(blank=True, null=True)),
                ("reconciliation_notes", models.TextField(blank=True, default="")),
                (
                    "authorization",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="external_request_logs",
                        to="government_schemes.govschemeauthorization",
                    ),
                ),
                (
                    "beneficiary",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="external_request_logs",
                        to="government_schemes.govbeneficiaryenrollment",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "hospital",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="gov_external_request_logs",
                        to="administration.hospitalprofile",
                    ),
                ),
                (
                    "patient",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="gov_external_request_logs",
                        to="patients.patient",
                    ),
                ),
                (
                    "requested_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="gov_external_requests_initiated",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "gov_external_request_logs",
                "ordering": ["-requested_at", "id"],
                "indexes": [
                    models.Index(fields=["hospital", "status"], name="idx_gov_ext_hosp_status"),
                    models.Index(fields=["hospital", "patient"], name="idx_gov_ext_hosp_pat"),
                ],
            },
        ),
    ]
