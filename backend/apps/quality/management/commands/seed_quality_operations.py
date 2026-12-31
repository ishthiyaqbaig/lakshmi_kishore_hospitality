"""Extend the isolated Quality dataset with safe operational demonstration fixtures."""

import json
from datetime import timedelta
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.utils import timezone

from apps.administration.models import Department, HospitalProfile
from apps.administration.services import allocate_sequence_number
from apps.iam.models import (
    Permission,
    PermissionAction,
    RolePermission,
    ScopeType,
    User,
)
from apps.patients.models import (
    Patient,
    PatientPortalFeedback,
    PatientType,
    PortalFeedbackCategory,
    RegistrationSource,
    SexAtRegistration,
)
from apps.quality.models import (
    AuditChecklistStatus,
    QualityAuditRun,
    QualityAuditTemplate,
    QualityStatusHistory,
)

from .seed_quality_preview import NOTE, stable, verify_preview_database


class Command(BaseCommand):
    help = "Add preview-only Quality operational permissions, feedback and nonclinical audit fixtures"

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(verify_preview_database()))
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(73100928)")
            hospital = HospitalProfile.objects.get(hospital_code="QLT-PREVIEW")
            admin = User.objects.get(username="quality.preview")
            reviewer = User.objects.get(username="quality.verifier")
            # Separate real IAM login for independent verification. Existing view-only
            # department account remains view-only for isolation demonstrations.
            password = Path("/run/secrets/verifier_password").read_text().strip()
            if not reviewer.check_password(password):
                reviewer.set_password(password)
                reviewer.save(update_fields=["password"])
            for user in (admin, reviewer):
                from apps.iam.models import UserRole

                role = UserRole.objects.get(user=user, is_active=True).role
                for resource in (
                    "incident",
                    "grievance",
                    "infection_control",
                    "capa",
                    "audit_checklist",
                ):
                    for action in (
                        PermissionAction.VIEW,
                        PermissionAction.CREATE,
                        PermissionAction.UPDATE,
                        PermissionAction.APPROVE,
                        PermissionAction.EXPORT,
                    ):
                        perm, _ = Permission.objects.get_or_create(
                            module_code="FR-QLT", resource_code=resource, action=action
                        )
                        RolePermission.objects.get_or_create(
                            role=role, permission=perm, scope_type=ScopeType.HOSPITAL
                        )
                for resource in ("category", "audit_checklist"):
                    perm, _ = Permission.objects.get_or_create(
                        module_code="FR-QLT",
                        resource_code=resource,
                        action=PermissionAction.CONFIGURE,
                    )
                    RolePermission.objects.get_or_create(
                        role=role, permission=perm, scope_type=ScopeType.HOSPITAL
                    )
            departments = list(
                Department.objects.filter(hospital=hospital).order_by("code")
            )
            patient, _ = Patient.objects.get_or_create(
                id=stable("operations-patient"),
                defaults=dict(
                    hospital=hospital,
                    uhid="SYN-QLT-PREVIEW-001",
                    patient_type=PatientType.REGULAR,
                    first_name="SYNTHETIC",
                    last_name="Quality Preview",
                    age_years_estimate=35,
                    sex_at_registration=SexAtRegistration.UNSPECIFIED,
                    registration_source=RegistrationSource.IMPORT,
                ),
            )
            for i in range(6):
                if PatientPortalFeedback.objects.filter(
                    id=stable(f"operations-feedback-{i}")
                ).exists():
                    continue
                number, _, _ = allocate_sequence_number(
                    "PORTAL_FEEDBACK", default_prefix="SYN-PFB", default_padding=6
                )
                feedback = PatientPortalFeedback(
                    id=stable(f"operations-feedback-{i}"),
                    hospital=hospital,
                    patient=patient,
                    feedback_number=number,
                    rating=i % 5 + 1,
                    category=PortalFeedbackCategory.GENERAL,
                    comments=f"{NOTE} Demonstration feedback {i + 1}.",
                    submitted_by=admin,
                    submitted_at=timezone.now() - timedelta(days=i * 9),
                )
                feedback.full_clean()
                feedback.save()
            template, _ = QualityAuditTemplate.objects.get_or_create(
                id=stable("operations-audit-template"),
                defaults=dict(
                    hospital=hospital,
                    checklist_code="SYNTHETIC_RECORD_TRACE",
                    title="SYNTHETIC record traceability demonstration",
                    audit_domain="synthetic_preview",
                    items=[
                        {
                            "item_code": "SYN-01",
                            "question": "Synthetic reference recorded for demonstration",
                            "weight": 1,
                            "is_critical": False,
                        },
                        {
                            "item_code": "SYN-02",
                            "question": "Synthetic follow-up documented for demonstration",
                            "weight": 1,
                            "is_critical": False,
                        },
                    ],
                    is_hospital_approved=True,
                    created_by=admin,
                    updated_by=admin,
                ),
            )
            for i, dept in enumerate(departments):
                if QualityAuditRun.objects.filter(
                    id=stable(f"operations-audit-{i}")
                ).exists():
                    continue
                number, _, _ = allocate_sequence_number(
                    "QLT_AUDIT_RUN", default_prefix="SYN-QAUD", default_padding=6
                )
                failed = i % 2 == 0
                run = QualityAuditRun(
                    id=stable(f"operations-audit-{i}"),
                    hospital=hospital,
                    audit_run_number=number,
                    template=template,
                    department=dept,
                    template_snapshot={
                        "version": template.version,
                        "title": template.title,
                        "items": template.items,
                    },
                    responses=[
                        {"item_code": "SYN-01", "compliant": True, "notes": NOTE},
                        {"item_code": "SYN-02", "compliant": not failed, "notes": NOTE},
                    ],
                    score_percent=50 if failed else 100,
                    non_compliant_count=1 if failed else 0,
                    critical_failure_count=0,
                    status=AuditChecklistStatus.CAPA_REQUIRED
                    if failed
                    else AuditChecklistStatus.COMPLETED,
                    findings_summary=NOTE,
                    audited_by=admin,
                    audited_at=timezone.now() - timedelta(days=i * 12),
                )
                run.full_clean()
                run.save()
                QualityStatusHistory.objects.create(
                    hospital=hospital,
                    entity_type="QualityAuditRun",
                    entity_id=run.id,
                    from_status="",
                    to_status=run.status,
                    action_code="audit_run.preview_import",
                    actor_user=admin,
                    actor_role_code="R-01",
                    reason_or_notes=NOTE,
                )
        self.stdout.write(
            "Operational preview ready: six synthetic feedback records, five audit executions, separate authorized verifier. Existing records retained."
        )
