import uuid
from decimal import Decimal

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("administration", "0001_initial"),
        ("government_schemes", "0003_external_request_log"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="govtreatmentpackage",
            name="effective_from",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="govtreatmentpackage",
            name="effective_to",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="govclaimdocument",
            name="verification_notes",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="govclaimdocument",
            name="verification_status",
            field=models.CharField(
                choices=[
                    ("pending_review", "Pending Review"),
                    ("verified", "Verified"),
                    ("rejected", "Rejected"),
                ],
                default="pending_review",
                max_length=24,
            ),
        ),
        migrations.AddField(
            model_name="govclaimdocument",
            name="verified_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="govclaimdocument",
            name="verified_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="verified_gov_claim_documents",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="govschemesettlement",
            name="is_reversed",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="govschemesettlement",
            name="reversal_reason",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="govschemesettlement",
            name="reversed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="govschemesettlement",
            name="reversed_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="reversed_gov_settlements",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.CreateModel(
            name="GovTreatmentPackageVersion",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("version_number", models.PositiveIntegerField()),
                ("approved_package_rate", models.DecimalField(decimal_places=2, max_digits=14)),
                ("default_copay_amount", models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=14)),
                ("effective_from", models.DateField(blank=True, null=True)),
                ("effective_to", models.DateField(blank=True, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("change_reason", models.TextField(blank=True, default="")),
                ("snapshot_json", models.JSONField(blank=True, default=dict)),
                (
                    "changed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="gov_package_versions_changed",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "hospital",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="gov_package_versions",
                        to="administration.hospitalprofile",
                    ),
                ),
                (
                    "package",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="government_schemes.govtreatmentpackage",
                    ),
                ),
            ],
            options={
                "db_table": "gov_treatment_package_versions",
                "ordering": ["-version_number", "-created_at"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("package", "version_number"),
                        name="uq_gov_pkg_version_num",
                    ),
                ],
            },
        ),
    ]
