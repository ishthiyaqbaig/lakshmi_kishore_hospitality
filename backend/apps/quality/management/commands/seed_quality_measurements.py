"""Repeatable isolated-only measurement examples; never approved clinical targets."""

import json
from datetime import timedelta
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.utils import timezone

from apps.administration.models import Department, HospitalProfile
from apps.iam.models import Permission, RolePermission, ScopeType, User, UserRole
from apps.quality.models import QualityMeasurementApproval as Approval
from apps.quality.models import QualityMeasurementDefinition as Definition
from apps.quality.models import QualityMeasurementEntry as Entry
from apps.quality.models import QualityStatusHistory

from .seed_quality_preview import stable, verify_preview_database


class Command(BaseCommand):
    help = "Seed synthetic measurement definitions/values only in the dedicated Quality preview"

    def handle(self, *args, **options):
        identity = verify_preview_database()
        self.stdout.write(json.dumps(identity))
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(73100928)")
            hospital = HospitalProfile.objects.get(hospital_code="QLT-PREVIEW")
            admin = User.objects.get(username="quality.preview")
            for username, scope, actions in [
                (
                    "quality.preview",
                    ScopeType.HOSPITAL,
                    ["view", "create", "configure", "approve"],
                ),
                (
                    "quality.verifier",
                    ScopeType.HOSPITAL,
                    ["view", "create", "configure", "approve"],
                ),
                ("quality.department", ScopeType.DEPARTMENT, ["view"]),
            ]:
                role = UserRole.objects.get(
                    user__username=username, is_active=True
                ).role
                for action in actions:
                    perm, _ = Permission.objects.get_or_create(
                        module_code="FR-QLT", resource_code="measurement", action=action
                    )
                    RolePermission.objects.get_or_create(
                        role=role, permission=perm, scope_type=scope
                    )
            today = timezone.localdate()
            kinds = [
                ("minimum", 50, None),
                ("maximum", None, 50),
                ("range", 40, 60),
                ("none", None, None),
                ("range", 40, 60),
            ]
            for i, department in enumerate(
                Department.objects.filter(hospital=hospital).order_by("code")
            ):
                kind, lower, upper = kinds[i % len(kinds)]
                definition, created = Definition.objects.get_or_create(
                    id=stable(f"measurement-definition-{i}"),
                    defaults=dict(
                        hospital=hospital,
                        department=department,
                        code=f"synthetic-demo-{i + 1}",
                        name=f"Synthetic demonstration series {i + 1}",
                        description="Arbitrary demonstration units for testing data entry, trends and comparison. No patient data, clinical meaning or approved clinical target.",
                        unit="demo units",
                        target_kind=kind,
                        lower_target=lower,
                        upper_target=upper,
                        is_synthetic=True,
                        created_by=admin,
                    ),
                )
                if created:
                    QualityStatusHistory.objects.create(
                        hospital=hospital,
                        entity_type="QualityMeasurementDefinition",
                        entity_id=definition.id,
                        from_status="",
                        to_status="synthetic",
                        action_code="measurement.preview_import",
                        actor_user=admin,
                        actor_role_code="R-01",
                        reason_or_notes="Synthetic demonstration only; no clinical approval.",
                    )
                for j, days in enumerate([0, 3, 6, 14, 29, 45, 60, 89]):
                    Entry.objects.get_or_create(
                        id=stable(f"measurement-entry-{i}-{j}"),
                        defaults=dict(
                            definition=definition,
                            measured_on=today - timedelta(days=days),
                            value=[35, 45, 55, 65, 50, 60, 40, 70][j] + i,
                            notes="SYNTHETIC preview observation. Not patient or clinical data.",
                            recorded_by=admin,
                        ),
                    )
        definitions = Definition.objects.filter(hospital=hospital).select_related(
            "department"
        )
        manifest = {
            "database": identity,
            "generated_at": timezone.now().isoformat(),
            "today_ist": today.isoformat(),
            "synthetic_notice": "Illustrative data only; no approved clinical targets",
            "definitions": [],
        }
        for d in definitions:
            entries = d.entries.filter(correction__isnull=True)
            manifest["definitions"].append(
                {
                    "id": str(d.id),
                    "name": d.name,
                    "department": d.department.name,
                    "version": d.version,
                    "synthetic": d.is_synthetic,
                    "target_kind": d.target_kind,
                    "lower_target": str(d.lower_target)
                    if d.lower_target is not None
                    else None,
                    "upper_target": str(d.upper_target)
                    if d.upper_target is not None
                    else None,
                    "approved": Approval.objects.filter(definition=d).exists(),
                    "counts": {
                        str(n): entries.filter(
                            measured_on__range=(today - timedelta(days=n - 1), today)
                        ).count()
                        for n in [7, 30, 90]
                    },
                    "entries": list(entries.values("measured_on", "value")),
                }
            )
        manifest["definition_count"] = definitions.count()
        manifest["entry_count"] = Entry.objects.filter(
            definition__hospital=hospital
        ).count()
        manifest["approval_count"] = Approval.objects.filter(
            definition__hospital=hospital
        ).count()
        Path("/preview-output/measurements-manifest.json").write_text(
            json.dumps(manifest, indent=2, default=str)
        )
        lines = [
            "# Synthetic measurements preview manifest",
            "",
            manifest["synthetic_notice"],
            "",
            f"Definitions: {manifest['definition_count']}; observations: {manifest['entry_count']}; approvals: {manifest['approval_count']}",
            "",
            "| Definition | Department | 7 days | 30 days | 90 days |",
            "|---|---|---:|---:|---:|",
        ]
        for d in manifest["definitions"]:
            lines.append(
                f"| {d['name']} v{d['version']} | {d['department']} | {d['counts']['7']} | {d['counts']['30']} | {d['counts']['90']} |"
            )
        Path("/preview-output/MEASUREMENTS.md").write_text("\n".join(lines) + "\n")
        self.stdout.write(
            f"Persisted {manifest['definition_count']} definitions and {manifest['entry_count']} observations; {manifest['approval_count']} approvals. Manifest written."
        )
