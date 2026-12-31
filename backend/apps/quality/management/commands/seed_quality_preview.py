"""Repeatable historical fixtures for the dedicated local Quality preview only.

Uses canonical models, baseline categories and sequence allocation. This is a
historical data import, not a substitute for lifecycle workflow regression.
No patient data, delivery adapters, mocks or measurement records are created.
"""

import json
import os
import uuid
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from apps.administration.models import Department, HospitalProfile
from apps.administration.services import allocate_sequence_number
from apps.iam.constants import BASELINE_ROLES, V4_PORTALS
from apps.iam.models import (
    AccountState,
    IdentityType,
    Permission,
    PermissionAction,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)
from apps.quality.models import (
    CapaActionType,
    CapaStatus,
    GrievanceSourceChannel,
    GrievanceStatus,
    IncidentDomain,
    IncidentStatus,
    InfectionControlRecord,
    InfectionControlStatus,
    InfectionType,
    QualityCapaAction,
    QualityCategoryConfig,
    QualityDomainType,
    QualityGrievance,
    QualityIncident,
    QualitySeverity,
    QualityStatusHistory,
)
from apps.quality.services import seed_default_quality_policies

ZONE = ZoneInfo("Asia/Kolkata")
NAMESPACE = uuid.UUID("eddd752e-2615-4303-a58d-0c84321273dc")
NOTE = "SYNTHETIC QUALITY PREVIEW ONLY - not a clinical record."


def stable(key):
    return uuid.uuid5(NAMESPACE, key)


def verify_preview_database():
    cfg = connection.settings_dict
    expected = ("preview-db", "nextcare_quality_preview", "quality_preview")
    if (
        os.environ.get("DJANGO_SETTINGS_MODULE") != "config.settings.quality_preview"
        or os.environ.get("NEXTCARE_QUALITY_PREVIEW") != "isolated"
        or (cfg.get("HOST"), cfg.get("NAME"), cfg.get("USER")) != expected
    ):
        raise CommandError(
            "Refusing seed outside the dedicated Quality preview database"
        )
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_database(), current_user, inet_server_addr()::text"
        )
        database, user, address = cursor.fetchone()
    if (database, user) != expected[1:]:
        raise CommandError("Effective PostgreSQL identity does not match preview")
    return {
        "host": cfg["HOST"],
        "database": database,
        "user": user,
        "server_address": address,
    }


class Command(BaseCommand):
    help = (
        "Seed 90 synthetic records only in the dedicated persistent Quality preview DB"
    )

    def add_arguments(self, parser):
        parser.add_argument("--verify-only", action="store_true")

    def handle(self, *args, **options):
        identity = verify_preview_database()
        self.stdout.write(
            "Verified effective preview database: " + json.dumps(identity)
        )
        if options["verify_only"]:
            return
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(73100928)")
            existing = HospitalProfile.objects.filter(
                hospital_code="QLT-PREVIEW"
            ).first()
            if existing:
                self.stdout.write(
                    "Existing preview dataset retained; no duplicate records or history created."
                )
            else:
                if HospitalProfile.objects.exists() or QualityIncident.objects.exists():
                    raise CommandError(
                        "Refusing to seed a database containing an unrelated hospital/dataset"
                    )
                self.seed()
        counts = {
            name: model.objects.count()
            for name, model in [
                ("incidents", QualityIncident),
                ("grievances", QualityGrievance),
                ("infections", InfectionControlRecord),
                ("capas", QualityCapaAction),
                ("departments", Department),
            ]
        }
        if counts != {
            "incidents": 30,
            "grievances": 20,
            "infections": 15,
            "capas": 25,
            "departments": 5,
        }:
            raise CommandError("Preview dataset count mismatch: " + json.dumps(counts))
        self.stdout.write("Persisted synthetic counts: " + json.dumps(counts))

    def seed(self):
        today = timezone.now().astimezone(ZONE).date()

        def ago(days):
            return datetime.combine(today - timedelta(days=days), time(8), ZONE)

        def actor(username, role_code, department=None, password_file=None):
            role_def = next(row for row in BASELINE_ROLES if row[0] == role_code)
            role, _ = Role.objects.get_or_create(
                code=role_code,
                defaults={"name": role_def[1], "description": role_def[2]},
            )
            user = User.objects.create_user(
                username=username,
                password=Path(password_file).read_text().strip()
                if password_file
                else None,
                email=username + "@quality-preview.invalid",
                first_name="SYNTHETIC",
                last_name=username,
                identity_type=IdentityType.STAFF,
                account_state=AccountState.ACTIVE,
                is_active=True,
            )
            assignment = UserRole.objects.create(
                user=user,
                role=role,
                department=department,
                valid_from=ago(180),
                assigned_by=user,
            )
            grant = WorkspaceGrant.objects.create(
                user_role=assignment,
                workspace=workspace,
                valid_from=ago(180),
                approved_by=user,
            )
            scope = ScopeType.DEPARTMENT if department else ScopeType.HOSPITAL
            for resource in (
                "category",
                "incident",
                "grievance",
                "infection_control",
                "capa",
                "audit_checklist",
                "indicator_report",
            ):
                permission, _ = Permission.objects.get_or_create(
                    module_code="FR-QLT",
                    resource_code=resource,
                    action=PermissionAction.VIEW,
                )
                RolePermission.objects.get_or_create(
                    role=role, permission=permission, scope_type=scope
                )
            return user, grant

        meta = next(row for row in V4_PORTALS if row["slug"] == "quality")
        workspace = Workspace.objects.create(
            portal_index=meta["index"],
            slug="quality",
            name=meta["name"],
            audience=meta["audience"],
            accent_hex=meta["accent"],
            requires_grant=True,
        )
        hospital = HospitalProfile.objects.create(
            id=stable("hospital"),
            hospital_code="QLT-PREVIEW",
            hospital_name="SYNTHETIC Quality Preview Hospital",
            address_line=NOTE,
        )
        departments = [
            Department.objects.create(
                id=stable(f"dept-{i}"),
                hospital=hospital,
                code=f"QLT-PREVIEW-{i + 1}",
                name=f"SYNTHETIC Department {letter}",
                allows_appointments=False,
            )
            for i, letter in enumerate("ABCDE")
        ]
        admin, _ = actor(
            "quality.preview", "R-01", password_file="/run/secrets/admin_password"
        )
        department_user, _ = actor(
            "quality.department",
            "R-15",
            departments[0],
            "/run/secrets/department_password",
        )
        reviewer, _ = actor("quality.verifier", "R-02")
        seed_default_quality_policies(hospital=hospital, actor_user=admin)
        # Approve existing baseline templates only in this synthetic hospital.
        QualityCategoryConfig.objects.filter(hospital=hospital).update(
            is_hospital_approved=True
        )
        categories = {
            domain: list(
                QualityCategoryConfig.objects.filter(
                    hospital=hospital, domain_type=domain
                ).order_by("category_code")
            )
            for domain in (
                QualityDomainType.INCIDENT,
                QualityDomainType.COMPLAINT,
                QualityDomainType.INFECTION_CONTROL,
            )
        }

        def number(kind):
            return allocate_sequence_number(
                "QLT_" + kind, default_prefix="SYN-" + kind[:3]
            )[0]

        def save_record(model, key, created, **values):
            obj = model(id=stable(key), hospital=hospital, **values)
            obj.full_clean()
            obj.save()
            model.objects.filter(pk=obj.pk).update(created_at=created)
            obj.refresh_from_db()
            return obj

        def history(obj, statuses, start, end, prefix):
            for j, status in enumerate(statuses):
                timestamp = start + (end - start) * (j / max(1, len(statuses) - 1))
                QualityStatusHistory.objects.create(
                    id=stable(f"history-{obj.id}-{j}"),
                    hospital=hospital,
                    entity_type=type(obj).__name__,
                    entity_id=obj.id,
                    from_status=statuses[j - 1] if j else "",
                    to_status=status,
                    action_code=prefix + "." + status,
                    actor_user=reviewer if status in ("closed", "verified") else admin,
                    actor_role_code="R-02"
                    if status in ("closed", "verified")
                    else "R-01",
                    reason_or_notes=NOTE + " Historical preview fixture import.",
                    occurred_at=timestamp,
                )

        ages = [1, 3, 5, 12, 20, 40, 65, 85, 120, 150]
        incidents, grievances, infections = [], [], []
        closed_parents = []
        for i in range(30):
            state = IncidentStatus.values[i % 6]
            start = ago(ages[i % 10])
            end = max(start + timedelta(hours=3), ago([0, 1, 4, 12, 20][i % 5]))
            category = categories[QualityDomainType.INCIDENT][
                i % len(categories[QualityDomainType.INCIDENT])
            ]
            owner = department_user if i % 5 == 0 else admin
            obj = save_record(
                QualityIncident,
                f"incident-{i}",
                start,
                incident_number=number("INCIDENT"),
                category_config=category,
                department=departments[i % 5],
                incident_domain=IncidentDomain.CLINICAL_SAFETY,
                severity=QualitySeverity.values[(i // 6 + i) % 5],
                status=state,
                occurred_at=start,
                title=f"SYNTHETIC incident {i + 1:02}",
                description=NOTE,
                reported_by=owner,
                investigator=owner if state != "reported" else None,
                assigned_at=start + timedelta(hours=1) if state != "reported" else None,
                root_cause_analysis=NOTE if i % 6 >= 3 else "",
                investigation_findings=NOTE if i % 6 >= 3 else "",
                reviewed_by=reviewer if i % 6 >= 3 else None,
                reviewed_at=end if i % 6 >= 3 else None,
                closed_by=reviewer if state == "closed" else None,
                closed_at=end if state == "closed" else None,
                closure_summary=NOTE if state == "closed" else "",
            )
            incidents.append(obj)
            history(obj, IncidentStatus.values[: i % 6 + 1], start, end, "incident")
            if state == "closed":
                closed_parents.append(("incident", obj, end))
        for i in range(20):
            state = GrievanceStatus.values[i % 5]
            start = ago(ages[i % 10])
            end = max(start, ago([0, 1, 4, 12][i % 4]))
            obj = save_record(
                QualityGrievance,
                f"grievance-{i}",
                start,
                grievance_number=number("GRIEVANCE"),
                category_config=categories[QualityDomainType.COMPLAINT][
                    i % len(categories[QualityDomainType.COMPLAINT])
                ],
                department=departments[i % 5],
                source_channel=GrievanceSourceChannel.CLINICAL_UNIT,
                subject=f"SYNTHETIC grievance {i + 1:02}",
                description=NOTE,
                severity=QualitySeverity.values[i % 5],
                status=state,
                is_confidential=i % 2 == 0,
                sla_due_at=start + timedelta(days=2),
                submitted_by=department_user if i % 5 == 0 else admin,
                assigned_to_user=admin if i % 5 else None,
                assigned_department=departments[i % 5] if i % 5 else None,
                assigned_at=start if i % 5 else None,
                resolved_by=reviewer if i % 5 >= 3 else None,
                resolved_at=end if i % 5 >= 3 else None,
                resolution_summary=NOTE if i % 5 >= 3 else "",
                root_cause_summary=NOTE if i % 5 >= 3 else "",
                closed_by=reviewer if state == "closed" else None,
                closed_at=end if state == "closed" else None,
                closure_notes=NOTE if state == "closed" else "",
            )
            grievances.append(obj)
            history(obj, GrievanceStatus.values[: i % 5 + 1], start, end, "grievance")
            if state == "closed":
                closed_parents.append(("grievance", obj, end))
        for i in range(15):
            state = InfectionControlStatus.values[i % 4]
            start = ago(ages[i % 10])
            end = max(start, ago(i % 6))
            obj = save_record(
                InfectionControlRecord,
                f"infection-{i}",
                start,
                surveillance_number=number("INFECTION"),
                category_config=categories[QualityDomainType.INFECTION_CONTROL][
                    i % len(categories[QualityDomainType.INFECTION_CONTROL])
                ],
                department=departments[i % 5],
                infection_type=InfectionType.values[i % len(InfectionType.values)],
                severity=QualitySeverity.values[i % 5],
                status=state,
                detected_at=start,
                organism_or_exposure="SYNTHETIC exposure " + str(i + 1),
                clinical_or_unit_notes=NOTE,
                reported_by=department_user if i % 5 == 0 else admin,
                investigator=admin if i % 4 else None,
                containment_notes=NOTE if i % 4 >= 2 else "",
                closed_by=reviewer if state == "closed" else None,
                closed_at=end if state == "closed" else None,
            )
            infections.append(obj)
            history(
                obj, InfectionControlStatus.values[: i % 4 + 1], start, end, "infection"
            )
            if state == "closed":
                closed_parents.append(("infection_record", obj, end))
        # Every closed parent has a verified CAPA; all verification is independent of the owner.
        for i in range(25):
            if i < len(closed_parents):
                field, parent, end = closed_parents[i]
                state = CapaStatus.VERIFIED
                start = parent.created_at + (end - parent.created_at) / 3
                due = end.date()
            else:
                j = i - len(closed_parents)
                parent = next(
                    obj
                    for obj in incidents
                    if obj.status != "closed"
                    and obj.department_id == departments[j % 5].id
                )
                field = "incident"
                state = (
                    [CapaStatus.OPEN, CapaStatus.IN_PROGRESS, CapaStatus.IMPLEMENTED][
                        j % 3
                    ]
                    if j < 12
                    else CapaStatus.CANCELLED
                )
                due_age = [0, 3, 10, 20, 45][j % 5]
                due = today - timedelta(days=due_age)
                start = ago(max(due_age + 5, [6, 25, 65, 120][j % 4]))
                if parent.created_at > start:
                    # Select an older open parent; ownership remains the target department.
                    parent = next(
                        obj
                        for obj in incidents
                        if obj.status != "closed" and obj.created_at <= start
                    )
                end = ago(j % 3)
            obj = save_record(
                QualityCapaAction,
                f"capa-{i}",
                start,
                capa_number=number("CAPA"),
                **{field: parent},
                action_type=CapaActionType.values[i % 2],
                title=f"SYNTHETIC CAPA {i + 1:02}",
                action_plan=NOTE + " Review synthetic workflow.",
                owner_user=admin,
                target_department=departments[i % 5],
                due_date=due,
                status=state,
                created_by=admin,
                implementation_notes=NOTE
                if state in ("implemented", "verified")
                else "",
                implemented_at=end if state in ("implemented", "verified") else None,
                verification_notes=NOTE if state == "verified" else "",
                verified_by=reviewer if state == "verified" else None,
                verified_at=end if state == "verified" else None,
            )
            states = (
                ["open", "cancelled"]
                if state == "cancelled"
                else CapaStatus.values[: CapaStatus.values.index(state) + 1]
            )
            history(obj, states, start, end, "capa")
        for field, parent, _closed_at in closed_parents:
            if not QualityCapaAction.objects.filter(
                **{field: parent}, status=CapaStatus.VERIFIED
            ).exists():
                raise CommandError("Closed synthetic parent is missing verified CAPA")
        for capa in QualityCapaAction.objects.all():
            parent = capa.incident or capa.grievance or capa.infection_record
            if (
                parent.hospital_id != hospital.id
                or capa.target_department.hospital_id != hospital.id
            ):
                raise CommandError("Synthetic relationship crosses hospital scope")
            if capa.created_at < parent.created_at:
                raise CommandError("Synthetic CAPA predates its parent")
            if (
                capa.status == CapaStatus.VERIFIED
                and capa.verified_by_id == capa.owner_user_id
            ):
                raise CommandError("Synthetic CAPA verification must be independent")
        self.stdout.write(
            "Created dataset anchored to " + today.isoformat() + " (Asia/Kolkata)."
        )
