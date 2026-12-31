import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("administration", "0001_initial"),
        ("audit", "0005_audit_scope"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ComplianceEvidenceRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("evidence_number", models.CharField(max_length=40, unique=True)),
                ("title", models.CharField(max_length=200)),
                ("category", models.CharField(default="security", max_length=40)),
                ("source_module", models.CharField(default="FR-SYS", max_length=30)),
                ("source_reference", models.CharField(blank=True, default="", max_length=160)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("registered", "Registered"),
                            ("verified", "Verified"),
                            ("disposal_requested", "Disposal Requested"),
                            ("disposed", "Disposed"),
                        ],
                        default="registered",
                        max_length=30,
                    ),
                ),
                ("retention_policy_code", models.CharField(blank=True, default="", max_length=60)),
                ("retention_days", models.PositiveIntegerField(blank=True, null=True)),
                ("retention_expires_at", models.DateTimeField(blank=True, null=True)),
                ("disposal_reason", models.TextField(blank=True, default="")),
                ("disposed_at", models.DateTimeField(blank=True, null=True)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="compliance_evidence_created",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "disposal_approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="compliance_disposals_approved",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "disposal_requested_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="compliance_disposals_requested",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "hospital",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="compliance_evidence_records",
                        to="administration.hospitalprofile",
                    ),
                ),
                (
                    "owner_user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="owned_compliance_evidence",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "audit_compliance_evidence",
                "ordering": ["-created_at", "id"],
                "indexes": [
                    models.Index(fields=["hospital", "status"], name="idx_cmp_ev_hosp_status"),
                    models.Index(fields=["hospital", "category"], name="idx_cmp_ev_hosp_cat"),
                ],
            },
        ),
    ]
