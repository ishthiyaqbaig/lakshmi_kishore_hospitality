from __future__ import annotations

import hashlib
import json
from django.core.serializers.json import DjangoJSONEncoder
import logging
import uuid
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.db import IntegrityError, connection, transaction
from django.db import models
from django.db.models import Avg, Count, Q, F, Case, When, Value
from django.db.models.functions import TruncDay
from django.utils import timezone
from redis.exceptions import RedisError
from rest_framework.exceptions import PermissionDenied

from apps.administration.models import Department, HospitalProfile
from apps.administration.services import allocate_sequence_number
from apps.assets.models import Asset
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    execute_idempotent_operation,
    validate_idempotency_key,
)
from apps.common.realtime import emit_workspace_event, validate_realtime_envelope
from apps.emergency.models import EmergencyVisit
from apps.iam.models import (
    AccountState,
    IdentityType,
    PermissionAction,
    RolePermission,
    ScopeType,
    User,
    WorkspaceGrant,
)
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.icu.models import IcuStay
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.ipd.models import Admission
from apps.maternity.models import MaternityEpisode
from apps.medical_records.models import MedicalRecordIndex
from apps.notifications.com_services import try_notify_with_com_isolation
from apps.notifications.models import NotificationPriority
from apps.notifications.services import create_notifications_for_users
from apps.nursing.models import MedicationAdministrationRecord, NursingAssessment
from apps.opd.models import Encounter
from apps.operation_theatre.models import OtSurgery
from apps.patients.models import IdentityStatus, Patient, PatientPortalFeedback
from apps.prescriptions.models import Prescription

from .contracts import (
    BASELINE_QUALITY_AUDIT_CHECKLIST_TEMPLATES,
    BASELINE_QUALITY_CATEGORY_TEMPLATES,
)
from .models import (
    AuditChecklistStatus,
    CapaStatus,
    GrievanceSourceChannel,
    GrievanceStatus,
    IncidentStatus,
    InfectionControlRecord,
    InfectionControlStatus,
    QualityAuditRun,
    QualityAuditTemplate,
    QualityCapaAction,
    QualityCategoryConfig,
    QualityDomainType,
    QualityGrievance,
    QualityIncident,
    QualitySeverity,
    QualityStatusHistory,
)

logger = logging.getLogger("nextcare.quality")
IST_ZONE = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class QualityActorContext:
    user: User
    grant: Any
    role_code: str
    workspace_slug: str
    hospital: HospitalProfile
    department_id: uuid.UUID | None
    is_hospital_scoped: bool


def parse_uuid_or_404(raw_id: Any, label: str = "Resource") -> uuid.UUID:
    if isinstance(raw_id, uuid.UUID):
        return raw_id
    try:
        return uuid.UUID(str(raw_id))
    except (TypeError, ValueError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message=f"{label} was not found.", status_code=404
        ) from exc


def resolve_hospital(request=None, *, required_status: int = 409) -> HospitalProfile:
    grant = getattr(request, "active_grant", None) if request is not None else None
    dept = getattr(getattr(grant, "user_role", None), "department", None)
    if dept is not None and dept.hospital_id is not None and dept.hospital.is_active:
        return dept.hospital
    from django.conf import settings
    hospitals = HospitalProfile.objects.filter(is_active=True)
    configured_code = getattr(settings, "NEXTCARE_HOSPITAL_CODE", "")
    if configured_code:
        hospitals = hospitals.filter(hospital_code=configured_code)
    if hospitals.count() > 1:
        raise NextCareApiError(code="HOSPITAL_CONTEXT_AMBIGUOUS", message="Select a hospital-scoped department or configure the deployment hospital.", status_code=409)
    hospital = hospitals.first()
    if hospital is None:
        raise NextCareApiError(
            code="HOSPITAL_NOT_CONFIGURED",
            message="No active HospitalProfile is configured.",
            status_code=required_status,
        )
    return hospital


def resolve_quality_actor_context(
    request,
    *,
    required_permissions: list[tuple[str, str, str]],
    audit_resource_type: str = "QualityIncident",
    audit_resource_id: uuid.UUID | None = None,
    require_all: bool = False,
) -> QualityActorContext:
    user = request.user
    session = getattr(request, "auth", None)
    grant = getattr(request, "active_grant", None)
    if grant is None and session is not None:
        grant = active_grants_for_user(user).filter(id=session.active_grant_id).first()
    if grant is None:
        raise PermissionDenied("Active workspace grant is missing or revoked.")

    hospital = resolve_hospital(request)
    role = grant.user_role.role
    role_code = role.code
    from .permissions import quality_permission_department
    permission_scope = Q()
    for mod, res, act in required_permissions:
        permission_scope |= Q(permission__module_code=mod, permission__resource_code=res, permission__action=act)
    is_hospital_scoped = RolePermission.objects.filter(
        permission_scope,
        role_id=role.id,
        permission__module_code="FR-QLT",
        scope_type=ScopeType.HOSPITAL,
    ).exists()

    checks = [
        has_scoped_permission(
            user,
            grant,
            module_code=mod,
            resource_code=res,
            action=act,
            department_id=quality_permission_department(request),
        )
        for mod, res, act in required_permissions
    ]
    authorized = all(checks) if require_all else any(checks)
    if not authorized:
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-QLT",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason="missing_quality_permission",
        )
        raise PermissionDenied("Required FR-QLT permission is not granted.")

    return QualityActorContext(
        user=user,
        grant=grant,
        role_code=role_code,
        workspace_slug=grant.workspace.slug,
        hospital=hospital,
        department_id=grant.user_role.department_id,
        is_hospital_scoped=is_hospital_scoped,
    )


def _idempotency_lock_key(scope: str, actor_user_id: uuid.UUID, key: str) -> int:
    digest = hashlib.sha256(f"{scope}:{actor_user_id}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _execute_serialized_idempotent(
    *,
    scope: str,
    actor: QualityActorContext,
    raw_idempotency_key: str | None,
    payload: Any,
    work_fn,
) -> tuple[int, Any, bool]:
    clean_key = validate_idempotency_key(raw_idempotency_key)
    lock_key = _idempotency_lock_key(scope, actor.user.id, clean_key)

    def _verify_grant_active() -> None:
        if not active_grants_for_user(actor.user).filter(id=actor.grant.id).exists():
            raise PermissionDenied("Active workspace grant is missing or revoked.")

    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])
        return execute_idempotent_operation(
            scope=scope,
            actor_user=actor.user,
            raw_idempotency_key=clean_key,
            payload=payload,
            work_fn=work_fn,
            pre_replay_check=_verify_grant_active,
        )


def _emit_qlt_outbox(
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    payload: dict[str, Any],
    correlation_id: uuid.UUID,
    occurred_at=None,
) -> IntegrationOutbox:
    now = occurred_at or timezone.now()
    outbox = IntegrationOutbox.objects.create(
        event_id=uuid.UUID(str(payload["event_id"])) if payload.get("event_id") else uuid.uuid4(),
        event_type=event_type,
        schema_version=1,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
        occurred_at=now,
        available_at=now,
        correlation_id=correlation_id,
    )
    transaction.on_commit(lambda oid=outbox.id: schedule_outbox_dispatch(oid))
    return outbox


def _safe_emit_qlt_realtime(
    *,
    event_type: str,
    resource_type: str,
    resource_id: uuid.UUID,
    version: int,
    status_value: str,
    correlation_id: uuid.UUID,
    occurred_at=None,
) -> None:
    try:
        envelope = validate_realtime_envelope(
            {
                "event_id": str(uuid.uuid4()),
                "event_type": event_type,
                "schema_version": 1,
                "resource_type": resource_type,
                "resource_id": str(resource_id),
                "version": max(1, int(version)),
                "status": status_value,
                "occurred_at": (occurred_at or timezone.now()).isoformat(),
                "correlation_id": str(correlation_id),
            }
        )
        emit_workspace_event("workspace_quality", envelope)
    except (RedisError, Exception):
        logger.warning(
            "FR-QLT realtime dispatch skipped after non-fatal error",
            extra={"resource_id": str(resource_id), "event_type": event_type},
            exc_info=True,
        )


def _record_status_history(
    *,
    hospital: HospitalProfile,
    entity_type: str,
    entity_id: uuid.UUID,
    from_status: str,
    to_status: str,
    action_code: str,
    actor: QualityActorContext,
    assigned_to_user_id: uuid.UUID | None = None,
    reason_or_notes: str = "",
    metadata: dict[str, Any] | None = None,
) -> QualityStatusHistory:
    return QualityStatusHistory.objects.create(
        hospital=hospital,
        entity_type=entity_type,
        entity_id=entity_id,
        from_status=from_status,
        to_status=to_status,
        action_code=action_code,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        assigned_to_user_id=assigned_to_user_id,
        reason_or_notes=(reason_or_notes or "").strip(),
        metadata=metadata or {},
    )


def _history_count(entity_type: str, entity_id: uuid.UUID) -> int:
    return max(
        1,
        QualityStatusHistory.objects.filter(
            entity_type=entity_type, entity_id=entity_id
        ).count(),
    )


def _notify_user_isolated(
    *,
    recipient_user: User,
    event_type: str,
    event_key: str,
    title: str,
    message: str,
    resource_type: str,
    resource_id: uuid.UUID,
    correlation_id: uuid.UUID,
    created_by: User,
) -> None:
    try:
        with transaction.atomic():
            create_notifications_for_users(
                recipient_users=[recipient_user],
                event_type=event_type,
                event_key=event_key,
                title=title,
                message=message,
                resource_type=resource_type,
                resource_id=resource_id,
                module_code="FR-QLT",
                priority=NotificationPriority.HIGH,
                action_path="/portal/quality/?q_resource=" + {"QualityIncident":"incidents","QualityGrievance":"grievances","QualityCapaAction":"capas","InfectionControlRecord":"infections"}.get(resource_type,"incidents") + "&q_record=" + str(resource_id),
                correlation_id=correlation_id,
                created_by=created_by,
            )
    except Exception:
        logger.warning(
            "FR-QLT direct assignee notification skipped after isolated error",
            extra={"event_type": event_type, "resource_id": str(resource_id)},
            exc_info=True,
        )


def seed_default_quality_policies(*, hospital: HospitalProfile, actor_user: User) -> int:
    """Idempotently seed baseline configurable FR-QLT templates (pending hospital approval)."""
    created_total = 0
    for item in BASELINE_QUALITY_CATEGORY_TEMPLATES:
        _, created = QualityCategoryConfig.objects.get_or_create(
            hospital=hospital,
            domain_type=item["domain_type"],
            category_code=item["category_code"],
            defaults={
                "name": item["name"],
                "default_severity": item["default_severity"],
                "requires_director_closure": bool(item["requires_director_closure"]),
                "require_capa_before_closure": True,
                "sla_target_hours": int(item["sla_target_hours"]),
                "is_hospital_approved": False,
                "is_active": True,
                "created_by": actor_user,
                "updated_by": actor_user,
            },
        )
        if created:
            created_total += 1
    for tpl in BASELINE_QUALITY_AUDIT_CHECKLIST_TEMPLATES:
        _, created = QualityAuditTemplate.objects.get_or_create(
            hospital=hospital,
            checklist_code=tpl["checklist_code"],
            defaults={
                "title": tpl["title"],
                "audit_domain": tpl["audit_domain"],
                "items": tpl["items"],
                "is_hospital_approved": False,
                "is_active": True,
                "created_by": actor_user,
                "updated_by": actor_user,
            },
        )
        if created:
            created_total += 1
    return created_total


def _resolve_active_department(
    hospital: HospitalProfile, dept_id: uuid.UUID | None
) -> Department | None:
    if dept_id is None:
        return None
    dept = Department.objects.filter(id=dept_id, hospital=hospital, is_active=True).first()
    if dept is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Department was not found.", status_code=404
        )
    return dept


def _resolve_hospital_staff_user(
    hospital: HospitalProfile, user_id: uuid.UUID, label: str = "Assignee user"
) -> User:
    now_ts = timezone.now()
    user = User.objects.filter(
        id=user_id,
        is_active=True,
        account_state=AccountState.ACTIVE,
        identity_type=IdentityType.STAFF,
    ).first()
    if user is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message=f"{label} was not found.", status_code=404
        )
    grants = list(
        WorkspaceGrant.objects.select_related("user_role__department")
        .filter(
            user_role__user=user,
            revoked_at__isnull=True,
            valid_from__lte=now_ts,
            user_role__is_active=True,
            user_role__valid_from__lte=now_ts,
            workspace__is_enabled=True,
        )
        .filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now_ts))
        .filter(Q(user_role__valid_until__isnull=True) | Q(user_role__valid_until__gt=now_ts))
    )
    in_hospital = False
    other_hospital_pinned = False
    for g in grants:
        dept = g.user_role.department
        if dept is not None:
            if dept.hospital_id == hospital.id:
                in_hospital = True
            else:
                other_hospital_pinned = True
        else:
            in_hospital = True
    if not in_hospital or (
        other_hospital_pinned
        and not any(
            g.user_role.department_id is not None and g.user_role.department.hospital_id == hospital.id
            for g in grants
        )
    ):
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message=f"{label} was not found in hospital.", status_code=404
        )
    return user


def _resolve_optional_patient(
    hospital: HospitalProfile, patient_id: uuid.UUID | None
) -> Patient | None:
    if patient_id is None:
        return None
    patient = Patient.objects.filter(id=patient_id, hospital=hospital).first()
    if patient is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Patient was not found.", status_code=404
        )
    if patient.identity_status == IdentityStatus.MERGED:
        raise NextCareApiError(
            code="PATIENT_MERGED_CANONICAL_REQUIRED",
            message="Merged patient records cannot be linked directly; use the canonical patient.",
            status_code=409,
        )
    return patient


def _assert_same_patient(
    *, patient: Patient | None, obj_patient: Patient, label: str
) -> Patient:
    if obj_patient.identity_status == IdentityStatus.MERGED:
        raise NextCareApiError(
            code="PATIENT_MERGED_CANONICAL_REQUIRED",
            message=f"{label} references a merged patient record.",
            status_code=409,
        )
    if patient is not None and obj_patient.id != patient.id:
        raise NextCareApiError(
            code="PATIENT_MISMATCH",
            message=f"{label} does not belong to the specified patient.",
            status_code=409,
        )
    return patient or obj_patient


def _resolve_clinical_context_links(
    *, hospital: HospitalProfile, data: dict[str, Any]
) -> dict[str, Any]:
    dept = _resolve_active_department(hospital, data.get("department_id"))
    patient = _resolve_optional_patient(hospital, data.get("patient_id"))

    encounter = None
    if data.get("encounter_id") is not None:
        encounter = (
            Encounter.objects.select_related("patient", "department")
            .filter(id=data["encounter_id"], department__hospital=hospital)
            .first()
        )
        if encounter is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="OPD encounter was not found.", status_code=404
            )
        patient = _assert_same_patient(
            patient=patient, obj_patient=encounter.patient, label="Encounter"
        )
        dept = dept or encounter.department

    admission = None
    if data.get("admission_id") is not None:
        admission = (
            Admission.objects.select_related("patient", "department")
            .filter(id=data["admission_id"], hospital=hospital)
            .first()
        )
        if admission is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="IPD admission was not found.", status_code=404
            )
        patient = _assert_same_patient(
            patient=patient, obj_patient=admission.patient, label="Admission"
        )
        dept = dept or admission.department

    er_visit = None
    if data.get("emergency_visit_id") is not None:
        er_visit = (
            EmergencyVisit.objects.select_related("patient", "department")
            .filter(id=data["emergency_visit_id"], hospital=hospital)
            .first()
        )
        if er_visit is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Emergency visit was not found.", status_code=404
            )
        patient = _assert_same_patient(
            patient=patient, obj_patient=er_visit.patient, label="EmergencyVisit"
        )
        dept = dept or er_visit.department

    icu_stay = None
    if data.get("icu_stay_id") is not None:
        icu_stay = (
            IcuStay.objects.select_related("patient", "department")
            .filter(id=data["icu_stay_id"], hospital=hospital)
            .first()
        )
        if icu_stay is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="ICU stay was not found.", status_code=404
            )
        patient = _assert_same_patient(
            patient=patient, obj_patient=icu_stay.patient, label="IcuStay"
        )
        dept = dept or icu_stay.department

    ot_surgery = None
    if data.get("ot_surgery_id") is not None:
        ot_surgery = (
            OtSurgery.objects.select_related("patient", "department")
            .filter(id=data["ot_surgery_id"], hospital=hospital)
            .first()
        )
        if ot_surgery is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="OT surgery was not found.", status_code=404
            )
        patient = _assert_same_patient(
            patient=patient, obj_patient=ot_surgery.patient, label="OtSurgery"
        )
        dept = dept or ot_surgery.department

    mat_ep = None
    if data.get("maternity_episode_id") is not None:
        mat_ep = (
            MaternityEpisode.objects.select_related("mother_patient", "department")
            .filter(id=data["maternity_episode_id"], hospital=hospital)
            .first()
        )
        if mat_ep is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Maternity episode was not found.", status_code=404
            )
        patient = _assert_same_patient(
            patient=patient, obj_patient=mat_ep.mother_patient, label="MaternityEpisode"
        )
        dept = dept or mat_ep.department

    nur_assess = None
    if data.get("nursing_assessment_id") is not None:
        nur_assess = (
            NursingAssessment.objects.select_related("patient", "department")
            .filter(id=data["nursing_assessment_id"], department__hospital=hospital)
            .first()
        )
        if nur_assess is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Nursing assessment was not found.",
                status_code=404,
            )
        patient = _assert_same_patient(
            patient=patient, obj_patient=nur_assess.patient, label="NursingAssessment"
        )
        dept = dept or nur_assess.department

    mar_rec = None
    if data.get("mar_record_id") is not None:
        mar_rec = (
            MedicationAdministrationRecord.objects.select_related("patient", "department")
            .filter(id=data["mar_record_id"], department__hospital=hospital)
            .first()
        )
        if mar_rec is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="MAR record was not found.", status_code=404
            )
        patient = _assert_same_patient(
            patient=patient, obj_patient=mar_rec.patient, label="MedicationAdministrationRecord"
        )
        dept = dept or mar_rec.department

    rx = None
    if data.get("prescription_id") is not None:
        rx = (
            Prescription.objects.select_related("patient", "department")
            .filter(id=data["prescription_id"], department__hospital=hospital)
            .first()
        )
        if rx is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Prescription was not found.", status_code=404
            )
        patient = _assert_same_patient(
            patient=patient, obj_patient=rx.patient, label="Prescription"
        )
        dept = dept or rx.department

    mrd_rec = None
    if data.get("medical_record_id") is not None:
        mrd_rec = (
            MedicalRecordIndex.objects.select_related("patient", "department")
            .filter(id=data["medical_record_id"], hospital=hospital)
            .first()
        )
        if mrd_rec is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Medical record was not found.", status_code=404
            )
        patient = _assert_same_patient(
            patient=patient, obj_patient=mrd_rec.patient, label="MedicalRecordIndex"
        )
        dept = dept or mrd_rec.department

    return {
        "department": dept,
        "patient": patient,
        "encounter": encounter,
        "admission": admission,
        "emergency_visit": er_visit,
        "icu_stay": icu_stay,
        "ot_surgery": ot_surgery,
        "maternity_episode": mat_ep,
        "nursing_assessment": nur_assess,
        "mar_record": mar_rec,
        "prescription": rx,
        "medical_record": mrd_rec,
    }


def _resolve_category(
    *, hospital: HospitalProfile, category_id: uuid.UUID, expected_domains: tuple[str, ...]
) -> QualityCategoryConfig:
    cat = QualityCategoryConfig.objects.filter(
        id=category_id, hospital=hospital, is_active=True
    ).first()
    if cat is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Approved active QualityCategoryConfig was not found.",
            status_code=404,
        )
    if cat.domain_type not in expected_domains:
        raise NextCareApiError(
            code="CATEGORY_DOMAIN_MISMATCH",
            message=f"Category '{cat.category_code}' is configured for '{cat.domain_type}', not {expected_domains}.",
            status_code=400,
        )
    return cat


# ---------------------------------------------------------------------------
# Configurable Category & Policy Masters
# ---------------------------------------------------------------------------


def list_categories_queryset(request):
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "category", PermissionAction.VIEW)],
        audit_resource_type="QualityCategoryConfig",
    )
    qs = QualityCategoryConfig.objects.filter(hospital=actor.hospital)
    if dom := (request.query_params.get("domain_type") or "").strip():
        qs = qs.filter(domain_type=dom)
    return qs.order_by("domain_type", "category_code", "id")


def upsert_quality_category(
    request, data: dict[str, Any]
) -> tuple[QualityCategoryConfig, bool]:
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "category", PermissionAction.CONFIGURE)],
        audit_resource_type="QualityCategoryConfig",
    )
    code = data["category_code"].strip().upper()
    payload_for_hash = {
        "domain_type": data["domain_type"],
        "category_code": code,
        "name": data["name"].strip(),
        "default_severity": data["default_severity"],
        "requires_director_closure": bool(data.get("requires_director_closure", False)),
        "require_capa_before_closure": bool(data.get("require_capa_before_closure", True)),
        "sla_target_hours": int(data.get("sla_target_hours", 48)),
        "is_hospital_approved": bool(data.get("is_hospital_approved", True)),
        "is_active": bool(data.get("is_active", True)),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        obj = (
            QualityCategoryConfig.objects.select_for_update()
            .filter(
                hospital=actor.hospital,
                domain_type=data["domain_type"],
                category_code=code,
            )
            .first()
        )
        created = False
        if obj is None:
            obj = QualityCategoryConfig.objects.create(
                hospital=actor.hospital,
                domain_type=data["domain_type"],
                category_code=code,
                name=payload_for_hash["name"],
                default_severity=payload_for_hash["default_severity"],
                requires_director_closure=payload_for_hash["requires_director_closure"],
                require_capa_before_closure=payload_for_hash["require_capa_before_closure"],
                sla_target_hours=payload_for_hash["sla_target_hours"],
                is_hospital_approved=payload_for_hash["is_hospital_approved"],
                is_active=payload_for_hash["is_active"],
                created_by=actor.user,
                updated_by=actor.user,
            )
            created = True
        else:
            obj.name = payload_for_hash["name"]
            obj.default_severity = payload_for_hash["default_severity"]
            obj.requires_director_closure = payload_for_hash["requires_director_closure"]
            obj.require_capa_before_closure = payload_for_hash["require_capa_before_closure"]
            obj.sla_target_hours = payload_for_hash["sla_target_hours"]
            obj.is_hospital_approved = payload_for_hash["is_hospital_approved"]
            obj.is_active = payload_for_hash["is_active"]
            obj.version += 1
            obj.updated_by = actor.user
            obj.save()

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.category.configured",
            module_code="FR-QLT",
            resource_type="QualityCategoryConfig",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "domain_type": obj.domain_type,
                "category_code": obj.category_code,
                "version": obj.version,
            },
        )
        return (201 if created else 200), {"category_id": str(obj.id), "created": created}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-QLT:category:configure",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return QualityCategoryConfig.objects.get(id=body["category_id"]), (
        replayed or not body.get("created", False)
    )


# ---------------------------------------------------------------------------
# Reqs 1, 2, 8: Patient Feedback Escalation, Complaints & Grievance Lifecycle
# ---------------------------------------------------------------------------


def _scoped_grievances_queryset(actor):
    qs = QualityGrievance.objects.select_related(
        "category_config",
        "department",
        "assigned_to_user",
        "assigned_department",
        "source_portal_feedback",
    ).filter(hospital=actor.hospital)

    if actor.role_code == "R-14":
        qs = qs.filter(Q(submitted_by=actor.user) | Q(patient__portal_user=actor.user))
    elif not actor.is_hospital_scoped:
        dept_filter = Q(submitted_by=actor.user) | Q(assigned_to_user=actor.user)
        if actor.department_id is not None:
            dept_filter |= Q(assigned_department_id=actor.department_id, is_confidential=False) | Q(
                department_id=actor.department_id, is_confidential=False
            )
        qs = qs.filter(dept_filter)
    return qs


def list_grievances_queryset(request):
    from .list_filters import apply_list_filters, order_quality_queryset
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "grievance", PermissionAction.VIEW)],
        audit_resource_type="QualityGrievance",
    )
    qs = _scoped_grievances_queryset(actor)
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    if sev := (request.query_params.get("severity") or "").strip():
        qs = qs.filter(severity=sev)
    qs = apply_list_filters(qs, request, actor, department_fields=["department_id", "assigned_department_id"], dates={"date": "created_at", "resolved": "resolved_at"}, priorities={"unresolved": ~Q(status=GrievanceStatus.CLOSED)})
    return order_quality_queryset(qs, request, "-created_at", "id")


def register_grievance(
    request, data: dict[str, Any]
) -> tuple[QualityGrievance, bool]:
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "grievance", PermissionAction.CREATE)],
        audit_resource_type="QualityGrievance",
    )
    cat = _resolve_category(
        hospital=actor.hospital,
        category_id=data["category_config_id"],
        expected_domains=(QualityDomainType.COMPLAINT,),
    )

    portal_feedback = None
    if data.get("source_portal_feedback_id") is not None:
        portal_feedback = (
            PatientPortalFeedback.objects.select_related("patient", "encounter", "encounter__department")
            .filter(id=data["source_portal_feedback_id"], hospital=actor.hospital)
            .first()
        )
        if portal_feedback is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Source PatientPortalFeedback was not found.",
                status_code=404,
            )
        if actor.role_code == "R-14" and (
            portal_feedback.submitted_by_id != actor.user.id
            and portal_feedback.patient.portal_user_id != actor.user.id
        ):
            raise PermissionDenied("Patients may escalate only their own portal feedback.")

    links = _resolve_clinical_context_links(hospital=actor.hospital, data=data)
    patient = links["patient"]
    encounter = links["encounter"]
    admission = links["admission"]
    dept = links["department"]

    if portal_feedback is not None:
        patient = _assert_same_patient(
            patient=patient, obj_patient=portal_feedback.patient, label="PatientPortalFeedback"
        )
        if encounter is None and portal_feedback.encounter_id is not None:
            encounter = portal_feedback.encounter
        if dept is None and encounter is not None:
            dept = encounter.department

    if actor.role_code == "R-14":
        own_patient = Patient.objects.filter(
            portal_user=actor.user, hospital=actor.hospital
        ).first()
        if own_patient is None:
            raise PermissionDenied("Verified patient profile is required.")
        if patient is not None and patient.id != own_patient.id:
            raise PermissionDenied("Patients may register complaints only for themselves.")
        patient = own_patient
    elif not actor.is_hospital_scoped:
        if dept is not None and dept.id != actor.department_id:
            raise PermissionDenied("Cannot register grievance for another department.")
        if dept is None and actor.department_id is not None:
            dept = Department.objects.filter(
                id=actor.department_id, hospital=actor.hospital, is_active=True
            ).first()

    if actor.role_code == "R-14":
        source_ch = (
            GrievanceSourceChannel.PORTAL_FEEDBACK
            if portal_feedback is not None
            else GrievanceSourceChannel.PORTAL_DIRECT
        )
    else:
        source_ch = data.get("source_channel") or (
            GrievanceSourceChannel.PORTAL_FEEDBACK
            if portal_feedback is not None
            else GrievanceSourceChannel.FRONT_DESK
        )
    severity = data.get("severity") or cat.default_severity

    payload_for_hash = {
        "category_config_id": str(cat.id),
        "source_portal_feedback_id": str(portal_feedback.id) if portal_feedback else None,
        "patient_id": str(patient.id) if patient else None,
        "subject": data["subject"].strip(),
        "description": data["description"].strip(),
        "severity": severity,
    }

    payload_for_hash["validated_input"] = json.loads(json.dumps(data, cls=DjangoJSONEncoder))

    def _work() -> tuple[int, dict[str, Any]]:
        if (
            portal_feedback is not None
            and QualityGrievance.objects.filter(source_portal_feedback=portal_feedback).exists()
        ):
            raise NextCareApiError(
                code="DUPLICATE_FEEDBACK_GRIEVANCE",
                message="A quality grievance is already registered for this portal feedback.",
                status_code=409,
            )
        grv_num, _, _ = allocate_sequence_number(
            "QLT_GRIEVANCE", default_prefix="GRV", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        try:
            with transaction.atomic():
                grv = QualityGrievance.objects.create(
                    grievance_number=grv_num,
                    hospital=actor.hospital,
                    category_config=cat,
                    source_channel=source_ch,
                    source_portal_feedback=portal_feedback,
                    patient=patient,
                    encounter=encounter,
                    admission=admission,
                    department=dept,
                    subject=payload_for_hash["subject"],
                    description=payload_for_hash["description"],
                    severity=severity,
                    status=GrievanceStatus.REGISTERED,
                    is_confidential=bool(data.get("is_confidential", True)),
                    sla_due_at=now + timedelta(hours=cat.sla_target_hours),
                    submitted_by=actor.user,
                )
        except IntegrityError as exc:
            if "uq_qlt_grv_portal_feedback" in str(exc):
                raise NextCareApiError(
                    code="DUPLICATE_FEEDBACK_GRIEVANCE",
                    message="A quality grievance is already registered for this portal feedback.",
                    status_code=409,
                ) from exc
            raise

        _record_status_history(
            hospital=actor.hospital,
            entity_type="QualityGrievance",
            entity_id=grv.id,
            from_status="",
            to_status=grv.status,
            action_code="grievance.registered",
            actor=actor,
            reason_or_notes=grv.subject,
        )
        _emit_qlt_outbox(
            event_type="qlt.grievance.created.v1",
            aggregate_type="QualityGrievance",
            aggregate_id=grv.id,
            payload={
                "grievance_id": str(grv.id),
                "grievance_number": grv.grievance_number,
                "severity": grv.severity,
                "category_code": cat.category_code,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.grievance.registered",
            module_code="FR-QLT",
            resource_type="QualityGrievance",
            resource_id=grv.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"grievance_number": grv.grievance_number, "severity": grv.severity},
        )
        transaction.on_commit(
            lambda gid=grv.id, st=grv.status, crid=corr_id, ts=now: _safe_emit_qlt_realtime(
                event_type="qlt.grievance.updated",
                resource_type="qlt_grievance",
                resource_id=gid,
                version=1,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
        return 201, {"grievance_id": str(grv.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-QLT:grievance:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return QualityGrievance.objects.select_related(
        "category_config", "department", "assigned_to_user", "assigned_department", "source_portal_feedback"
    ).get(id=body["grievance_id"]), replayed


def assign_grievance(
    request, grievance_id_raw: str, data: dict[str, Any]
) -> QualityGrievance:
    gid = parse_uuid_or_404(grievance_id_raw, "QualityGrievance")
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "grievance", PermissionAction.UPDATE)],
        audit_resource_type="QualityGrievance",
        audit_resource_id=gid,
    )
    assignee = _resolve_hospital_staff_user(
        actor.hospital, data["assigned_to_user_id"], label="Assigned grievance owner"
    )
    assigned_dept = _resolve_active_department(actor.hospital, data.get("assigned_department_id"))

    with transaction.atomic():
        locked = (
            _scoped_grievances_queryset(actor).select_for_update(of=("self",))
            .filter(id=gid, hospital=actor.hospital)
            .first()
        )
        if locked is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Quality grievance was not found.", status_code=404
            )
        if locked.status in (GrievanceStatus.RESOLVED, GrievanceStatus.CLOSED):
            raise NextCareApiError(
                code="INVALID_GRIEVANCE_STATE",
                message=f"Grievances in status '{locked.status}' cannot be reassigned.",
                status_code=409,
            )
        prev_status = locked.status
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        locked.assigned_to_user = assignee
        locked.assigned_department = assigned_dept or locked.assigned_department or locked.department
        locked.assigned_at = now
        locked.status = GrievanceStatus.ASSIGNED
        locked.save()

        _record_status_history(
            hospital=actor.hospital,
            entity_type="QualityGrievance",
            entity_id=locked.id,
            from_status=prev_status,
            to_status=locked.status,
            action_code="grievance.assigned",
            actor=actor,
            assigned_to_user_id=assignee.id,
            reason_or_notes=data.get("notes") or "",
        )
        _emit_qlt_outbox(
            event_type="qlt.grievance.assigned.v1",
            aggregate_type="QualityGrievance",
            aggregate_id=locked.id,
            payload={
                "grievance_id": str(locked.id),
                "grievance_number": locked.grievance_number,
                "assigned_to_user_id": str(assignee.id),
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.grievance.assigned",
            module_code="FR-QLT",
            resource_type="QualityGrievance",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"assigned_to_user_id": str(assignee.id), "status": locked.status},
        )
        try_notify_with_com_isolation(
            workspace_slug="quality",
            role_codes=["R-01", "R-02"],
            event_type="qlt.grievance_assigned",
            event_key=f"qlt-grv-asg-{locked.id}-{_history_count('QualityGrievance', locked.id)}",
            title=f"Grievance Assigned ({locked.grievance_number})",
            message=f"Grievance {locked.grievance_number} has been assigned for review.",
            resource_type="QualityGrievance",
            resource_id=locked.id,
            module_code="FR-QLT",
            priority=NotificationPriority.HIGH,
            action_path=f"/portal/quality/?q_resource=grievances&q_record={locked.id}",
            correlation_id=corr_id,
            created_by=actor.user,
        )
        _notify_user_isolated(
            recipient_user=assignee,
            event_type="qlt.grievance_assigned",
            event_key=f"qlt-grv-own-{locked.id}-{_history_count('QualityGrievance', locked.id)}",
            title=f"Grievance Assigned ({locked.grievance_number})",
            message=f"Grievance {locked.grievance_number} has been assigned to you for review.",
            resource_type="QualityGrievance",
            resource_id=locked.id,
            correlation_id=corr_id,
            created_by=actor.user,
        )
        ver = _history_count("QualityGrievance", locked.id)
        transaction.on_commit(
            lambda obj_id=locked.id, v=ver, st=locked.status, crid=corr_id, ts=now: _safe_emit_qlt_realtime(
                event_type="qlt.grievance.updated",
                resource_type="qlt_grievance",
                resource_id=obj_id,
                version=v,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return QualityGrievance.objects.select_related(
        "category_config", "department", "assigned_to_user", "assigned_department", "source_portal_feedback"
    ).get(id=gid)


def resolve_grievance(
    request, grievance_id_raw: str, data: dict[str, Any]
) -> QualityGrievance:
    gid = parse_uuid_or_404(grievance_id_raw, "QualityGrievance")
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[
            ("FR-QLT", "grievance", PermissionAction.UPDATE),
            ("FR-QLT", "grievance", PermissionAction.APPROVE),
        ],
        audit_resource_type="QualityGrievance",
        audit_resource_id=gid,
    )
    with transaction.atomic():
        locked = (
            _scoped_grievances_queryset(actor).select_for_update(of=("self",))
            .filter(id=gid, hospital=actor.hospital)
            .first()
        )
        if locked is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Quality grievance was not found.", status_code=404
            )
        if locked.status != GrievanceStatus.UNDER_REVIEW:
            raise NextCareApiError(
                code="INVALID_GRIEVANCE_STATE",
                message="Record the grievance investigation before resolution.",
                status_code=409,
            )
        is_approver = has_scoped_permission(
            actor.user, actor.grant, module_code="FR-QLT", resource_code="grievance", action=PermissionAction.APPROVE
        )
        if locked.assigned_to_user_id != actor.user.id and not is_approver:
            raise PermissionDenied(
                "Only the assigned grievance owner or authorized quality approver may resolve this grievance."
            )
        prev_status = locked.status
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        locked.resolution_summary = data["resolution_summary"].strip()
        locked.root_cause_summary = (data.get("root_cause_summary") or "").strip()
        locked.resolved_by = actor.user
        locked.resolved_at = now
        locked.status = GrievanceStatus.RESOLVED
        locked.save()

        _record_status_history(
            hospital=actor.hospital,
            entity_type="QualityGrievance",
            entity_id=locked.id,
            from_status=prev_status,
            to_status=locked.status,
            action_code="grievance.resolved",
            actor=actor,
            assigned_to_user_id=locked.assigned_to_user_id,
            reason_or_notes=locked.resolution_summary,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.grievance.resolved",
            module_code="FR-QLT",
            resource_type="QualityGrievance",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": locked.status},
        )
        ver = _history_count("QualityGrievance", locked.id)
        transaction.on_commit(
            lambda obj_id=locked.id, v=ver, st=locked.status, crid=corr_id, ts=now: _safe_emit_qlt_realtime(
                event_type="qlt.grievance.updated",
                resource_type="qlt_grievance",
                resource_id=obj_id,
                version=v,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return QualityGrievance.objects.select_related(
        "category_config", "department", "assigned_to_user", "assigned_department", "source_portal_feedback"
    ).get(id=gid)


def close_grievance(
    request, grievance_id_raw: str, data: dict[str, Any]
) -> QualityGrievance:
    gid = parse_uuid_or_404(grievance_id_raw, "QualityGrievance")
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "grievance", PermissionAction.APPROVE)],
        audit_resource_type="QualityGrievance",
        audit_resource_id=gid,
    )
    with transaction.atomic():
        locked = (
            _scoped_grievances_queryset(actor).select_for_update(of=("self",))
            .select_related("category_config")
            .filter(id=gid, hospital=actor.hospital)
            .first()
        )
        if locked is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Quality grievance was not found.", status_code=404
            )
        if locked.status != GrievanceStatus.RESOLVED:
            raise NextCareApiError(
                code="INVALID_GRIEVANCE_STATE",
                message="Only resolved grievances may be closed.",
                status_code=409,
            )
        if (
            locked.category_config.requires_director_closure
            or locked.severity in (QualitySeverity.MAJOR, QualitySeverity.CRITICAL_SENTINEL)
        ) and actor.role_code not in ("R-01", "R-02"):
            raise PermissionDenied(
                "Major/critical or director-gated grievances require Hospital Admin/Director closure."
            )
        if locked.submitted_by_id == actor.user.id and actor.role_code == "R-14":
            raise PermissionDenied("Submitters cannot self-close grievances.")
        if locked.category_config.require_capa_before_closure and not locked.capa_actions.exists():
            raise NextCareApiError(code="REQUIRED_CAPA_MISSING", message="This grievance requires a linked CAPA before closure.", status_code=409)
        open_capas = (
            locked.category_config.require_capa_before_closure
            and locked.capa_actions.filter(
                status__in=[CapaStatus.OPEN, CapaStatus.IN_PROGRESS, CapaStatus.IMPLEMENTED]
            ).exists()
        )
        if open_capas:
            raise NextCareApiError(
                code="OPEN_CAPA_PENDING",
                message="All linked CAPA actions must be verified or cancelled before grievance closure.",
                status_code=409,
            )

        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        locked.closed_by = actor.user
        locked.closed_at = now
        locked.closure_notes = (data.get("closure_notes") or "").strip()
        locked.status = GrievanceStatus.CLOSED
        locked.save()

        _record_status_history(
            hospital=actor.hospital,
            entity_type="QualityGrievance",
            entity_id=locked.id,
            from_status=GrievanceStatus.RESOLVED,
            to_status=locked.status,
            action_code="grievance.closed",
            actor=actor,
            assigned_to_user_id=locked.assigned_to_user_id,
            reason_or_notes=locked.closure_notes,
        )
        _emit_qlt_outbox(
            event_type="qlt.grievance.closed.v1",
            aggregate_type="QualityGrievance",
            aggregate_id=locked.id,
            payload={
                "grievance_id": str(locked.id),
                "grievance_number": locked.grievance_number,
                "closed_by": str(actor.user.id),
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.grievance.closed",
            module_code="FR-QLT",
            resource_type="QualityGrievance",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": locked.status, "closed_by": str(actor.user.id)},
        )
        ver = _history_count("QualityGrievance", locked.id)
        transaction.on_commit(
            lambda obj_id=locked.id, v=ver, st=locked.status, crid=corr_id, ts=now: _safe_emit_qlt_realtime(
                event_type="qlt.grievance.updated",
                resource_type="qlt_grievance",
                resource_id=obj_id,
                version=v,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return QualityGrievance.objects.select_related(
        "category_config", "department", "assigned_to_user", "assigned_department", "source_portal_feedback"
    ).get(id=gid)


# ---------------------------------------------------------------------------
# Reqs 3, 5, 6, 8: Confidential Incident & Medication-Safety Lifecycle
# ---------------------------------------------------------------------------


def _scoped_incidents_queryset(actor: QualityActorContext):
    qs = QualityIncident.objects.select_related(
        "category_config", "department", "reported_by", "investigator", "closed_by"
    ).filter(hospital=actor.hospital)
    if actor.role_code in ("R-01", "R-02", "R-15") and actor.is_hospital_scoped:
        return qs
    return qs.filter(Q(reported_by=actor.user) | Q(investigator=actor.user))


def list_incidents_queryset(request):
    from .list_filters import apply_list_filters, order_quality_queryset
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "incident", PermissionAction.VIEW)],
        audit_resource_type="QualityIncident",
    )
    qs = _scoped_incidents_queryset(actor)
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    if sev := (request.query_params.get("severity") or "").strip():
        qs = qs.filter(severity=sev)
    if dom := (request.query_params.get("incident_domain") or "").strip():
        qs = qs.filter(incident_domain=dom)
    qs = apply_list_filters(qs, request, actor, department_fields=["department_id"], dates={"date": "occurred_at", "closed": "closed_at"}, priorities={"critical_unresolved": Q(severity=QualitySeverity.CRITICAL_SENTINEL) & ~Q(status=IncidentStatus.CLOSED)})
    return order_quality_queryset(qs, request, "-occurred_at", "-created_at", "id")


def report_incident(
    request, data: dict[str, Any]
) -> tuple[QualityIncident, bool]:
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "incident", PermissionAction.CREATE)],
        audit_resource_type="QualityIncident",
    )
    if data.get("pending_external_module") == "FR-AST":
        asset_ref = (data.get("external_reference_code") or "").strip()
        asset_match = Q(asset_code__iexact=asset_ref) | Q(asset_tag_number__iexact=asset_ref)
        with suppress(TypeError, ValueError):
            asset_match |= Q(id=uuid.UUID(asset_ref))
        asset = Asset.objects.filter(hospital=actor.hospital).filter(asset_match).first()
        if asset is None or not asset.is_active:
            raise NextCareApiError(
                code="ASSET_REFERENCE_NOT_FOUND",
                message="FR-AST incident references must identify an active asset in this hospital.",
                status_code=404,
            )
        if not actor.is_hospital_scoped and asset.current_department_id != actor.department_id:
            raise PermissionDenied("Cannot reference an asset outside the authorized department.")
        data = {**data, "external_reference_code": asset.asset_code}
    cat = _resolve_category(
        hospital=actor.hospital,
        category_id=data["category_config_id"],
        expected_domains=(QualityDomainType.INCIDENT, QualityDomainType.MEDICATION_SAFETY),
    )
    links = _resolve_clinical_context_links(hospital=actor.hospital, data=data)
    dept = links["department"]
    if not actor.is_hospital_scoped:
        if dept is not None and dept.id != actor.department_id:
            raise PermissionDenied("Cannot report incident for another department.")
        if dept is None and actor.department_id is not None:
            dept = Department.objects.filter(
                id=actor.department_id, hospital=actor.hospital, is_active=True
            ).first()
    severity = data.get("severity") or cat.default_severity
    is_med = bool(
        data.get("is_medication_related")
        or cat.domain_type == QualityDomainType.MEDICATION_SAFETY
        or data.get("mar_record_id") is not None
        or data.get("prescription_id") is not None
    )

    payload_for_hash = {
        "category_config_id": str(cat.id),
        "incident_domain": data["incident_domain"],
        "severity": severity,
        "occurred_at": data["occurred_at"].isoformat(),
        "title": data["title"].strip(),
        "description": data["description"].strip(),
        "patient_id": str(links["patient"].id) if links["patient"] else None,
        "pending_external_module": data.get("pending_external_module") or "",
        "external_reference_code": (data.get("external_reference_code") or "").strip(),
    }

    payload_for_hash["validated_input"] = json.loads(json.dumps(data, cls=DjangoJSONEncoder))

    def _work() -> tuple[int, dict[str, Any]]:
        inc_num, _, _ = allocate_sequence_number(
            "QLT_INCIDENT", default_prefix="INC", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        inc = QualityIncident.objects.create(
            incident_number=inc_num,
            hospital=actor.hospital,
            category_config=cat,
            incident_domain=data["incident_domain"],
            severity=severity,
            status=IncidentStatus.REPORTED,
            is_confidential=bool(data.get("is_confidential", True)),
            occurred_at=data["occurred_at"],
            department=dept,
            patient=links["patient"],
            encounter=links["encounter"],
            admission=links["admission"],
            emergency_visit=links["emergency_visit"],
            icu_stay=links["icu_stay"],
            ot_surgery=links["ot_surgery"],
            maternity_episode=links["maternity_episode"],
            nursing_assessment=links["nursing_assessment"],
            mar_record=links["mar_record"],
            prescription=links["prescription"],
            medical_record=links["medical_record"],
            pending_external_module=data.get("pending_external_module") or "",
            external_reference_code=(data.get("external_reference_code") or "").strip(),
            title=payload_for_hash["title"],
            description=payload_for_hash["description"],
            immediate_containment_taken=(data.get("immediate_containment_taken") or "").strip(),
            harm_reached_patient=bool(data.get("harm_reached_patient", False)),
            is_medication_related=is_med,
            reported_by=actor.user,
        )
        _record_status_history(
            hospital=actor.hospital,
            entity_type="QualityIncident",
            entity_id=inc.id,
            from_status="",
            to_status=inc.status,
            action_code="incident.reported",
            actor=actor,
            reason_or_notes=inc.title,
            metadata={"severity": inc.severity, "incident_domain": inc.incident_domain},
        )
        _emit_qlt_outbox(
            event_type="qlt.incident.reported.v1",
            aggregate_type="QualityIncident",
            aggregate_id=inc.id,
            payload={
                "incident_id": str(inc.id),
                "incident_number": inc.incident_number,
                "severity": inc.severity,
                "incident_domain": inc.incident_domain,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.incident.reported",
            module_code="FR-QLT",
            resource_type="QualityIncident",
            resource_id=inc.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "incident_number": inc.incident_number,
                "severity": inc.severity,
                "is_confidential": inc.is_confidential,
            },
        )
        if inc.severity in (QualitySeverity.MAJOR, QualitySeverity.CRITICAL_SENTINEL):
            try_notify_with_com_isolation(
                workspace_slug="quality",
                role_codes=["R-01", "R-02"],
                event_type="qlt.incident_reported",
                event_key=f"qlt-inc-rep-{inc.id}",
                title=f"Critical Safety Incident Reported ({inc.incident_number})",
                message=f"Severity '{inc.severity}' incident reported for immediate review.",
                resource_type="QualityIncident",
                resource_id=inc.id,
                module_code="FR-QLT",
                priority=NotificationPriority.URGENT,
                action_path=f"/portal/quality/?q_resource=incidents&q_record={inc.id}",
                correlation_id=corr_id,
                created_by=actor.user,
            )
        transaction.on_commit(
            lambda iid=inc.id, st=inc.status, crid=corr_id, ts=now: _safe_emit_qlt_realtime(
                event_type="qlt.incident.updated",
                resource_type="qlt_incident",
                resource_id=iid,
                version=1,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
        return 201, {"incident_id": str(inc.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-QLT:incident:report",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return QualityIncident.objects.select_related(
        "category_config", "department", "reported_by", "investigator", "closed_by"
    ).get(id=body["incident_id"]), replayed


def assign_incident_investigator(
    request, incident_id_raw: str, data: dict[str, Any]
) -> QualityIncident:
    iid = parse_uuid_or_404(incident_id_raw, "QualityIncident")
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "incident", PermissionAction.UPDATE)],
        audit_resource_type="QualityIncident",
        audit_resource_id=iid,
    )
    investigator = _resolve_hospital_staff_user(
        actor.hospital, data["investigator_id"], label="Incident investigator"
    )
    with transaction.atomic():
        locked = (
            _scoped_incidents_queryset(actor).select_for_update(of=("self",))
            .filter(id=iid, hospital=actor.hospital)
            .first()
        )
        if locked is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Quality incident was not found.", status_code=404
            )
        if actor.role_code not in ("R-01", "R-02") or not actor.is_hospital_scoped:
            raise PermissionDenied(
                "Only authorized hospital quality/admin leads may assign incident investigators."
            )
        if locked.status == IncidentStatus.CLOSED:
            raise NextCareApiError(
                code="INVALID_INCIDENT_STATE",
                message="Closed incidents cannot be reassigned.",
                status_code=409,
            )
        prev_status = locked.status
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        locked.investigator = investigator
        locked.assigned_at = now
        if locked.status == IncidentStatus.REPORTED:
            locked.status = IncidentStatus.ASSIGNED
        locked.save()

        _record_status_history(
            hospital=actor.hospital,
            entity_type="QualityIncident",
            entity_id=locked.id,
            from_status=prev_status,
            to_status=locked.status,
            action_code="incident.assigned",
            actor=actor,
            assigned_to_user_id=investigator.id,
            reason_or_notes=data.get("notes") or "",
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.incident.assigned",
            module_code="FR-QLT",
            resource_type="QualityIncident",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"investigator_id": str(investigator.id), "status": locked.status},
        )
        try_notify_with_com_isolation(
            workspace_slug="quality",
            role_codes=["R-01", "R-02"],
            event_type="qlt.incident_assigned",
            event_key=f"qlt-inc-asg-{locked.id}-{_history_count('QualityIncident', locked.id)}",
            title=f"Incident Investigation Assigned ({locked.incident_number})",
            message=f"Incident {locked.incident_number} assigned for root-cause investigation.",
            resource_type="QualityIncident",
            resource_id=locked.id,
            module_code="FR-QLT",
            priority=NotificationPriority.HIGH,
            action_path=f"/portal/quality/?q_resource=incidents&q_record={locked.id}",
            correlation_id=corr_id,
            created_by=actor.user,
        )
        _notify_user_isolated(
            recipient_user=investigator,
            event_type="qlt.incident_assigned",
            event_key=f"qlt-inc-inv-{locked.id}-{_history_count('QualityIncident', locked.id)}",
            title=f"Incident Investigation Assigned ({locked.incident_number})",
            message=f"Incident {locked.incident_number} has been assigned to you for confidential investigation.",
            resource_type="QualityIncident",
            resource_id=locked.id,
            correlation_id=corr_id,
            created_by=actor.user,
        )
        ver = _history_count("QualityIncident", locked.id)
        transaction.on_commit(
            lambda obj_id=locked.id, v=ver, st=locked.status, crid=corr_id, ts=now: _safe_emit_qlt_realtime(
                event_type="qlt.incident.updated",
                resource_type="qlt_incident",
                resource_id=obj_id,
                version=v,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return QualityIncident.objects.select_related(
        "category_config", "department", "reported_by", "investigator", "closed_by"
    ).get(id=iid)


def investigate_incident(
    request, incident_id_raw: str, data: dict[str, Any]
) -> QualityIncident:
    iid = parse_uuid_or_404(incident_id_raw, "QualityIncident")
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[
            ("FR-QLT", "incident", PermissionAction.UPDATE),
            ("FR-QLT", "incident", PermissionAction.APPROVE),
        ],
        audit_resource_type="QualityIncident",
        audit_resource_id=iid,
    )
    with transaction.atomic():
        locked = (
            _scoped_incidents_queryset(actor).select_for_update(of=("self",))
            .filter(id=iid, hospital=actor.hospital)
            .first()
        )
        if locked is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Quality incident was not found.", status_code=404
            )
        if locked.status == IncidentStatus.CLOSED:
            raise NextCareApiError(
                code="INVALID_INCIDENT_STATE",
                message="Closed incidents cannot be modified.",
                status_code=409,
            )
        if locked.status == IncidentStatus.REPORTED:
            raise NextCareApiError(
                code="INVESTIGATOR_REQUIRED",
                message="Assign an investigator before recording investigation findings.",
                status_code=409,
            )
        is_approver = actor.role_code in ("R-01", "R-02") and actor.is_hospital_scoped
        if locked.investigator_id != actor.user.id and not is_approver:
            raise PermissionDenied(
                "Confidential incident investigation is restricted to the assigned investigator or quality lead."
            )

        prev_status = locked.status
        prev_sev = locked.severity
        previous_findings = {"root_cause_analysis": locked.root_cause_analysis, "investigation_findings": locked.investigation_findings}
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        locked.root_cause_analysis = data["root_cause_analysis"].strip()
        locked.investigation_findings = data["investigation_findings"].strip()
        if data.get("severity"):
            locked.severity = data["severity"]
        locked.reviewed_by = None
        locked.reviewed_at = None
        locked.status = IncidentStatus.UNDER_INVESTIGATION
        locked.save()

        _record_status_history(
            hospital=actor.hospital,
            entity_type="QualityIncident",
            entity_id=locked.id,
            from_status=prev_status,
            to_status=locked.status,
            action_code="incident.investigated",
            actor=actor,
            assigned_to_user_id=locked.investigator_id,
            reason_or_notes=data.get("severity_change_reason") or locked.root_cause_analysis,
            metadata={"previous_severity": prev_sev, "new_severity": locked.severity, "previous_findings": previous_findings, "findings": {"root_cause_analysis": locked.root_cause_analysis, "investigation_findings": locked.investigation_findings}},
        )
        _emit_qlt_outbox(
            event_type="qlt.incident.investigated.v1",
            aggregate_type="QualityIncident",
            aggregate_id=locked.id,
            payload={
                "incident_id": str(locked.id),
                "incident_number": locked.incident_number,
                "severity": locked.severity,
                "status": locked.status,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.incident.investigated",
            module_code="FR-QLT",
            resource_type="QualityIncident",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"severity": locked.severity, "status": locked.status},
        )
        ver = _history_count("QualityIncident", locked.id)
        transaction.on_commit(
            lambda obj_id=locked.id, v=ver, st=locked.status, crid=corr_id, ts=now: _safe_emit_qlt_realtime(
                event_type="qlt.incident.updated",
                resource_type="qlt_incident",
                resource_id=obj_id,
                version=v,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return QualityIncident.objects.select_related(
        "category_config", "department", "reported_by", "investigator", "closed_by"
    ).get(id=iid)


def close_incident(
    request, incident_id_raw: str, data: dict[str, Any]
) -> QualityIncident:
    iid = parse_uuid_or_404(incident_id_raw, "QualityIncident")
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "incident", PermissionAction.APPROVE)],
        audit_resource_type="QualityIncident",
        audit_resource_id=iid,
    )
    with transaction.atomic():
        locked = (
            _scoped_incidents_queryset(actor).select_for_update(of=("self",))
            .select_related("category_config")
            .filter(id=iid, hospital=actor.hospital)
            .first()
        )
        if locked is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Quality incident was not found.", status_code=404
            )
        if locked.status not in (
            IncidentStatus.INVESTIGATION_REVIEWED,
            IncidentStatus.CAPA_PENDING,
        ):
            raise NextCareApiError(
                code="INVALID_INCIDENT_STATE",
                message="Incident must complete investigation review before closure.",
                status_code=409,
            )
        if not locked.reviewed_by_id or not locked.reviewed_at:
            raise NextCareApiError(code="REVIEW_REQUIRED", message="An authorized investigation review is required before closure.", status_code=409)
        if (
            locked.category_config.requires_director_closure
            or locked.severity in (QualitySeverity.MAJOR, QualitySeverity.CRITICAL_SENTINEL)
        ) and actor.role_code not in ("R-01", "R-02"):
            raise PermissionDenied(
                "Major/critical or director-gated incidents require Hospital Admin/Director closure."
            )
        if locked.reported_by_id == actor.user.id and (
            locked.category_config.requires_director_closure
            or locked.severity in (QualitySeverity.MAJOR, QualitySeverity.CRITICAL_SENTINEL)
        ):
            raise NextCareApiError(
                code="SELF_CLOSURE_PROHIBITED",
                message="Incident reporter cannot self-close major/critical or director-gated incidents.",
                status_code=409,
            )
        if locked.category_config.require_capa_before_closure:
            linked_capas = locked.capa_actions.all()
            if not linked_capas.exists():
                raise NextCareApiError(
                    code="REQUIRED_CAPA_MISSING",
                    message="This incident requires at least one linked CAPA action before closure.",
                    status_code=409,
                )
            if linked_capas.filter(
                status__in=[CapaStatus.OPEN, CapaStatus.IN_PROGRESS, CapaStatus.IMPLEMENTED]
            ).exists():
                raise NextCareApiError(
                    code="OPEN_CAPA_PENDING",
                    message="All linked CAPA actions must be completed and independently verified before closing the incident.",
                    status_code=409,
                )
            if linked_capas.exclude(status__in=[CapaStatus.VERIFIED, CapaStatus.CANCELLED]).exists():
                raise NextCareApiError(
                    code="CAPA_VERIFICATION_PENDING",
                    message="Every required CAPA must be verified or cancelled before incident closure.",
                    status_code=409,
                )

        prev_status = locked.status
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        locked.closed_by = actor.user
        locked.closed_at = now
        locked.closure_summary = data["closure_summary"].strip()
        locked.status = IncidentStatus.CLOSED
        locked.save()

        _record_status_history(
            hospital=actor.hospital,
            entity_type="QualityIncident",
            entity_id=locked.id,
            from_status=prev_status,
            to_status=locked.status,
            action_code="incident.closed",
            actor=actor,
            assigned_to_user_id=locked.investigator_id,
            reason_or_notes=locked.closure_summary,
        )
        _emit_qlt_outbox(
            event_type="qlt.incident.closed.v1",
            aggregate_type="QualityIncident",
            aggregate_id=locked.id,
            payload={
                "incident_id": str(locked.id),
                "incident_number": locked.incident_number,
                "closed_by": str(actor.user.id),
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.incident.closed",
            module_code="FR-QLT",
            resource_type="QualityIncident",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": locked.status, "closed_by": str(actor.user.id)},
        )
        try_notify_with_com_isolation(
            workspace_slug="quality",
            role_codes=["R-01", "R-02"],
            event_type="qlt.incident_closed",
            event_key=f"qlt-inc-cls-{locked.id}",
            title=f"Incident Closed ({locked.incident_number})",
            message=f"Incident {locked.incident_number} closed after authorized quality review.",
            resource_type="QualityIncident",
            resource_id=locked.id,
            module_code="FR-QLT",
            priority=NotificationPriority.NORMAL,
            action_path=f"/portal/quality/?q_resource=incidents&q_record={locked.id}",
            correlation_id=corr_id,
            created_by=actor.user,
        )
        ver = _history_count("QualityIncident", locked.id)
        transaction.on_commit(
            lambda obj_id=locked.id, v=ver, st=locked.status, crid=corr_id, ts=now: _safe_emit_qlt_realtime(
                event_type="qlt.incident.updated",
                resource_type="qlt_incident",
                resource_id=obj_id,
                version=v,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return QualityIncident.objects.select_related(
        "category_config", "department", "reported_by", "investigator", "closed_by"
    ).get(id=iid)


def get_incident_history(request, incident_id_raw: str):
    iid = parse_uuid_or_404(incident_id_raw, "QualityIncident")
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "incident", PermissionAction.VIEW)],
        audit_resource_type="QualityIncident",
        audit_resource_id=iid,
    )
    inc = _scoped_incidents_queryset(actor).filter(id=iid).first()
    if inc is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Quality incident was not found.", status_code=404
        )
    return QualityStatusHistory.objects.filter(
        hospital=actor.hospital,
        entity_type="QualityIncident",
        entity_id=inc.id,
    ).order_by("occurred_at", "id")


def get_grievance_history(request, grievance_id_raw: str):
    gid = parse_uuid_or_404(grievance_id_raw, "QualityGrievance")
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "grievance", PermissionAction.VIEW)],
        audit_resource_type="QualityGrievance",
        audit_resource_id=gid,
    )
    qs = QualityGrievance.objects.filter(id=gid, hospital=actor.hospital)
    if actor.role_code == "R-14":
        qs = qs.filter(Q(submitted_by=actor.user) | Q(patient__portal_user=actor.user))
    elif not actor.is_hospital_scoped:
        dept_filter = Q(submitted_by=actor.user) | Q(assigned_to_user=actor.user)
        if actor.department_id is not None:
            dept_filter |= Q(assigned_department_id=actor.department_id, is_confidential=False) | Q(
                department_id=actor.department_id, is_confidential=False
            )
        qs = qs.filter(dept_filter)
    if not qs.exists():
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Quality grievance was not found.", status_code=404
        )
    return QualityStatusHistory.objects.filter(
        hospital=actor.hospital,
        entity_type="QualityGrievance",
        entity_id=gid,
    ).order_by("occurred_at", "id")


# ---------------------------------------------------------------------------
# Req 4: Infection-Control Surveillance Records
# ---------------------------------------------------------------------------


def _scoped_infections_queryset(actor):
    qs = InfectionControlRecord.objects.select_related(
        "category_config", "department", "reported_by", "investigator", "closed_by"
    ).filter(hospital=actor.hospital)
    if not actor.is_hospital_scoped:
        scope_filter = Q(reported_by=actor.user) | Q(investigator=actor.user)
        if actor.department_id is not None:
            scope_filter |= Q(department_id=actor.department_id)
        qs = qs.filter(scope_filter)
    return qs


def list_infections_queryset(request):
    from .list_filters import apply_list_filters, order_quality_queryset
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "infection_control", PermissionAction.VIEW)],
        audit_resource_type="InfectionControlRecord",
    )
    qs = _scoped_infections_queryset(actor)
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    if itype := (request.query_params.get("infection_type") or "").strip():
        qs = qs.filter(infection_type=itype)
    qs = apply_list_filters(qs, request, actor, department_fields=["department_id"], dates={"date": "detected_at"}, priorities={"review": ~Q(status=InfectionControlStatus.CLOSED)})
    return order_quality_queryset(qs, request, "-detected_at", "-created_at", "id")


def record_infection_control(
    request, data: dict[str, Any]
) -> tuple[InfectionControlRecord, bool]:
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "infection_control", PermissionAction.CREATE)],
        audit_resource_type="InfectionControlRecord",
    )
    cat = _resolve_category(
        hospital=actor.hospital,
        category_id=data["category_config_id"],
        expected_domains=(QualityDomainType.INFECTION_CONTROL,),
    )
    links = _resolve_clinical_context_links(hospital=actor.hospital, data=data)
    dept = links["department"]
    if not actor.is_hospital_scoped:
        if dept is not None and dept.id != actor.department_id:
            raise PermissionDenied("Cannot report incident for another department.")
        if dept is None and actor.department_id is not None:
            dept = Department.objects.filter(
                id=actor.department_id, hospital=actor.hospital, is_active=True
            ).first()
    dept = links["department"]
    if dept is None:
        raise NextCareApiError(
            code="VALIDATION_ERROR", message="Department is required for infection records.", status_code=400
        )
    if not actor.is_hospital_scoped and actor.department_id != dept.id:
        raise PermissionDenied("Cannot record infection surveillance for another department.")
    severity = data.get("severity") or cat.default_severity
    investigator = None
    if data.get("investigator_id") is not None:
        investigator = _resolve_hospital_staff_user(
            actor.hospital, data["investigator_id"], label="Infection control investigator"
        )

    payload_for_hash = {
        "category_config_id": str(cat.id),
        "infection_type": data["infection_type"],
        "department_id": str(dept.id),
        "organism_or_exposure": data["organism_or_exposure"].strip(),
        "detected_at": data["detected_at"].isoformat(),
        "patient_id": str(links["patient"].id) if links["patient"] else None,
    }

    payload_for_hash["validated_input"] = json.loads(json.dumps(data, cls=DjangoJSONEncoder))

    def _work() -> tuple[int, dict[str, Any]]:
        inf_num, _, _ = allocate_sequence_number(
            "QLT_INFECTION", default_prefix="INF", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        rec = InfectionControlRecord.objects.create(
            surveillance_number=inf_num,
            hospital=actor.hospital,
            category_config=cat,
            infection_type=data["infection_type"],
            severity=severity,
            status=InfectionControlStatus.DETECTED,
            department=dept,
            patient=links["patient"],
            admission=links["admission"],
            icu_stay=links["icu_stay"],
            ot_surgery=links["ot_surgery"],
            maternity_episode=links["maternity_episode"],
            pending_external_module=data.get("pending_external_module") or "",
            external_reference_code=(data.get("external_reference_code") or "").strip(),
            organism_or_exposure=payload_for_hash["organism_or_exposure"],
            clinical_or_unit_notes=data["clinical_or_unit_notes"].strip(),
            isolation_required=bool(data.get("isolation_required", False)),
            outbreak_flag=bool(data.get("outbreak_flag", False)),
            detected_at=data["detected_at"],
            reported_by=actor.user,
            investigator=investigator,
        )
        _record_status_history(
            hospital=actor.hospital,
            entity_type="InfectionControlRecord",
            entity_id=rec.id,
            from_status="",
            to_status=rec.status,
            action_code="infection.recorded",
            actor=actor,
            assigned_to_user_id=investigator.id if investigator else None,
            reason_or_notes=rec.organism_or_exposure,
        )
        _emit_qlt_outbox(
            event_type="qlt.infection.recorded.v1",
            aggregate_type="InfectionControlRecord",
            aggregate_id=rec.id,
            payload={
                "infection_id": str(rec.id),
                "surveillance_number": rec.surveillance_number,
                "infection_type": rec.infection_type,
                "outbreak_flag": rec.outbreak_flag,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.infection.recorded",
            module_code="FR-QLT",
            resource_type="InfectionControlRecord",
            resource_id=rec.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "surveillance_number": rec.surveillance_number,
                "infection_type": rec.infection_type,
                "outbreak_flag": rec.outbreak_flag,
            },
        )
        if rec.outbreak_flag or rec.severity in (QualitySeverity.MAJOR, QualitySeverity.CRITICAL_SENTINEL):
            try_notify_with_com_isolation(
                workspace_slug="quality",
                role_codes=["R-01", "R-02"],
                event_type="qlt.infection_alert",
                event_key=f"qlt-inf-{rec.id}",
                title=f"Infection Surveillance Alert ({rec.surveillance_number})",
                message=f"Infection surveillance alert logged for {dept.code}.",
                resource_type="InfectionControlRecord",
                resource_id=rec.id,
                module_code="FR-QLT",
                priority=NotificationPriority.URGENT,
                action_path=f"/portal/quality/?q_resource=infections&q_record={rec.id}",
                correlation_id=corr_id,
                created_by=actor.user,
            )
        transaction.on_commit(
            lambda rid=rec.id, st=rec.status, crid=corr_id, ts=now: _safe_emit_qlt_realtime(
                event_type="qlt.infection.updated",
                resource_type="qlt_infection_record",
                resource_id=rid,
                version=1,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
        return 201, {"infection_id": str(rec.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-QLT:infection:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return InfectionControlRecord.objects.select_related(
        "category_config", "department", "reported_by", "investigator", "closed_by"
    ).get(id=body["infection_id"]), replayed


def update_infection_status(
    request, infection_id_raw: str, data: dict[str, Any]
) -> InfectionControlRecord:
    iid = parse_uuid_or_404(infection_id_raw, "InfectionControlRecord")
    target_status = data["status"]
    req_action = (
        PermissionAction.APPROVE
        if target_status == InfectionControlStatus.CLOSED
        else PermissionAction.UPDATE
    )
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "infection_control", req_action)],
        audit_resource_type="InfectionControlRecord",
        audit_resource_id=iid,
    )
    with transaction.atomic():
        locked = (
            _scoped_infections_queryset(actor).select_for_update(of=("self",))
            .select_related("category_config")
            .filter(id=iid, hospital=actor.hospital)
            .first()
        )
        if locked is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Infection control record was not found.",
                status_code=404,
            )
        allowed_transitions = {
            InfectionControlStatus.DETECTED: {
                InfectionControlStatus.UNDER_SURVEILLANCE,
                InfectionControlStatus.CONTAINED,
            },
            InfectionControlStatus.UNDER_SURVEILLANCE: {InfectionControlStatus.CONTAINED},
            InfectionControlStatus.CONTAINED: {InfectionControlStatus.CLOSED},
            InfectionControlStatus.CLOSED: set(),
        }
        if target_status not in allowed_transitions.get(locked.status, set()):
            raise NextCareApiError(
                code="INVALID_INFECTION_TRANSITION",
                message=f"Cannot transition infection record from '{locked.status}' to '{target_status}'.",
                status_code=409,
            )
        if target_status == InfectionControlStatus.CLOSED:
            if locked.category_config.require_capa_before_closure and not locked.capa_actions.exists():
                raise NextCareApiError(code="REQUIRED_CAPA_MISSING", message="This infection record requires a linked CAPA before closure.", status_code=409)
            if locked.capa_actions.filter(
                status__in=[CapaStatus.OPEN, CapaStatus.IN_PROGRESS, CapaStatus.IMPLEMENTED]
            ).exists():
                raise NextCareApiError(
                    code="OPEN_CAPA_PENDING",
                    message="All linked CAPA actions must be verified before closing infection surveillance record.",
                    status_code=409,
                )
            if (
                locked.outbreak_flag
                or locked.category_config.requires_director_closure
                or locked.severity in (QualitySeverity.MAJOR, QualitySeverity.CRITICAL_SENTINEL)
            ) and actor.role_code not in ("R-01", "R-02"):
                raise PermissionDenied(
                    "Major/critical or outbreak infection closure requires Hospital Admin/Director."
                )

        prev_status = locked.status
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        locked.status = target_status
        if notes := (data.get("containment_notes") or "").strip():
            locked.containment_notes = notes
        if target_status == InfectionControlStatus.CLOSED:
            locked.closed_by = actor.user
            locked.closed_at = now
        locked.save()

        _record_status_history(
            hospital=actor.hospital,
            entity_type="InfectionControlRecord",
            entity_id=locked.id,
            from_status=prev_status,
            to_status=locked.status,
            action_code=f"infection.{target_status}",
            actor=actor,
            assigned_to_user_id=locked.investigator_id,
            reason_or_notes=locked.containment_notes,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.infection.status_updated",
            module_code="FR-QLT",
            resource_type="InfectionControlRecord",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": locked.status},
        )
        ver = _history_count("InfectionControlRecord", locked.id)
        transaction.on_commit(
            lambda rid=locked.id, v=ver, st=locked.status, crid=corr_id, ts=now: _safe_emit_qlt_realtime(
                event_type="qlt.infection.updated",
                resource_type="qlt_infection_record",
                resource_id=rid,
                version=v,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return InfectionControlRecord.objects.select_related(
        "category_config", "department", "reported_by", "investigator", "closed_by"
    ).get(id=iid)


# ---------------------------------------------------------------------------
# Req 6: Corrective & Preventive Action (CAPA) Lifecycle
# ---------------------------------------------------------------------------


def _scoped_capas_queryset(actor):
    qs = QualityCapaAction.objects.select_related(
        "owner_user", "target_department", "verified_by", "grievance", "incident", "infection_record", "audit_run"
    ).filter(hospital=actor.hospital)
    if not actor.is_hospital_scoped:
        capa_filter = Q(owner_user=actor.user) | Q(created_by=actor.user)
        if actor.department_id is not None:
            capa_filter |= Q(target_department_id=actor.department_id)
        qs = qs.filter(capa_filter)
    return qs


def list_capas_queryset(request):
    from .list_filters import apply_list_filters, order_quality_queryset
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "capa", PermissionAction.VIEW)],
        audit_resource_type="QualityCapaAction",
    )
    qs = _scoped_capas_queryset(actor)
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    if inc_id := (request.query_params.get("incident_id") or "").strip():
        qs = qs.filter(incident_id=parse_uuid_or_404(inc_id, "QualityIncident"))
    today = timezone.now().astimezone(IST_ZONE).date()
    qs = apply_list_filters(qs, request, actor, department_fields=["target_department_id"], dates={"date": "created_at"}, priorities={"overdue": Q(status__in=[CapaStatus.OPEN, CapaStatus.IN_PROGRESS], due_date__lt=today), "awaiting_verification": Q(status=CapaStatus.IMPLEMENTED)})
    return order_quality_queryset(qs, request, "due_date", "-created_at", "id")


def create_capa_action(
    request, data: dict[str, Any]
) -> tuple[QualityCapaAction, bool]:
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "capa", PermissionAction.CREATE)],
        audit_resource_type="QualityCapaAction",
    )
    owner = _resolve_hospital_staff_user(actor.hospital, data["owner_user_id"], label="CAPA owner")
    target_dept = _resolve_active_department(actor.hospital, data.get("target_department_id"))

    if not actor.is_hospital_scoped and (target_dept is None or target_dept.id != actor.department_id):
        raise PermissionDenied("CAPA target department must match your authorized department.")
    for key, resource, factory in [("incident_id", "incident", _scoped_incidents_queryset), ("grievance_id", "grievance", _scoped_grievances_queryset), ("infection_record_id", "infection_control", _scoped_infections_queryset)]:
        if data.get(key) and not _analytics_resource_queryset(actor, resource, factory).filter(id=data[key]).exists():
            raise PermissionDenied("CAPA source record is outside your authorized scope.")
    if data.get("audit_run_id") and not list_audit_runs_queryset(request).filter(id=data["audit_run_id"]).exists():
        raise PermissionDenied("CAPA source audit is outside your authorized scope.")

    payload_for_hash = {
        "grievance_id": str(data["grievance_id"]) if data.get("grievance_id") else None,
        "incident_id": str(data["incident_id"]) if data.get("incident_id") else None,
        "infection_record_id": (
            str(data["infection_record_id"]) if data.get("infection_record_id") else None
        ),
        "audit_run_id": str(data["audit_run_id"]) if data.get("audit_run_id") else None,
        "action_type": data["action_type"],
        "title": data["title"].strip(),
        "owner_user_id": str(owner.id),
        "due_date": data["due_date"].isoformat(),
    }

    payload_for_hash["validated_input"] = json.loads(json.dumps(data, cls=DjangoJSONEncoder))

    def _work() -> tuple[int, dict[str, Any]]:
        grievance = None
        incident = None
        infection_rec = None
        audit_run = None

        if data.get("grievance_id") is not None:
            grievance = (
                QualityGrievance.objects.select_for_update()
                .filter(id=data["grievance_id"], hospital=actor.hospital)
                .first()
            )
            if grievance is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Grievance was not found.", status_code=404
                )
            if grievance.status == GrievanceStatus.CLOSED:
                raise NextCareApiError(
                    code="PARENT_ALREADY_CLOSED",
                    message="Cannot add CAPA actions to a closed grievance.",
                    status_code=409,
                )

        if data.get("incident_id") is not None:
            incident = (
                QualityIncident.objects.select_for_update()
                .filter(id=data["incident_id"], hospital=actor.hospital)
                .first()
            )
            if incident is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Incident was not found.", status_code=404
                )
            if incident.status == IncidentStatus.CLOSED:
                raise NextCareApiError(
                    code="PARENT_ALREADY_CLOSED",
                    message="Cannot add CAPA actions to a closed incident.",
                    status_code=409,
                )

        if data.get("infection_record_id") is not None:
            infection_rec = (
                InfectionControlRecord.objects.select_for_update()
                .filter(id=data["infection_record_id"], hospital=actor.hospital)
                .first()
            )
            if infection_rec is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Infection control record was not found.",
                    status_code=404,
                )
            if infection_rec.status == InfectionControlStatus.CLOSED:
                raise NextCareApiError(
                    code="PARENT_ALREADY_CLOSED",
                    message="Cannot add CAPA actions to a closed infection record.",
                    status_code=409,
                )

        if data.get("audit_run_id") is not None:
            audit_run = (
                QualityAuditRun.objects.select_for_update()
                .filter(id=data["audit_run_id"], hospital=actor.hospital)
                .first()
            )
            if audit_run is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Audit run was not found.", status_code=404
                )

        capa_num, _, _ = allocate_sequence_number("QLT_CAPA", default_prefix="CAPA", default_padding=6)
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        capa = QualityCapaAction.objects.create(
            capa_number=capa_num,
            hospital=actor.hospital,
            grievance=grievance,
            incident=incident,
            infection_record=infection_rec,
            audit_run=audit_run,
            action_type=data["action_type"],
            title=payload_for_hash["title"],
            action_plan=data["action_plan"].strip(),
            owner_user=owner,
            target_department=target_dept,
            due_date=data["due_date"],
            status=CapaStatus.OPEN,
            created_by=actor.user,
        )

        if incident is not None and incident.status == IncidentStatus.INVESTIGATION_REVIEWED:
            incident.status = IncidentStatus.CAPA_PENDING
            incident.save(update_fields=["status", "updated_at"])

        _record_status_history(
            hospital=actor.hospital,
            entity_type="QualityCapaAction",
            entity_id=capa.id,
            from_status="",
            to_status=capa.status,
            action_code="capa.created",
            actor=actor,
            assigned_to_user_id=owner.id,
            reason_or_notes=capa.title,
        )
        _emit_qlt_outbox(
            event_type="qlt.capa.updated.v1",
            aggregate_type="QualityCapaAction",
            aggregate_id=capa.id,
            payload={
                "capa_id": str(capa.id),
                "capa_number": capa.capa_number,
                "status": capa.status,
                "owner_user_id": str(owner.id),
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.capa.created",
            module_code="FR-QLT",
            resource_type="QualityCapaAction",
            resource_id=capa.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"capa_number": capa.capa_number, "owner_user_id": str(owner.id)},
        )
        try_notify_with_com_isolation(
            workspace_slug="quality",
            role_codes=["R-01", "R-02"],
            event_type="qlt.capa_assigned",
            event_key=f"qlt-capa-{capa.id}",
            title=f"CAPA Action Assigned ({capa.capa_number})",
            message=f"CAPA {capa.capa_number} due {capa.due_date.isoformat()} requires action.",
            resource_type="QualityCapaAction",
            resource_id=capa.id,
            module_code="FR-QLT",
            priority=NotificationPriority.HIGH,
            action_path=f"/portal/quality/?q_resource=capas&q_record={capa.id}",
            correlation_id=corr_id,
            created_by=actor.user,
        )
        _notify_user_isolated(
            recipient_user=owner,
            event_type="qlt.capa_assigned",
            event_key=f"qlt-capa-own-{capa.id}",
            title=f"CAPA Action Assigned ({capa.capa_number})",
            message=f"CAPA {capa.capa_number} due {capa.due_date.isoformat()} has been assigned to you.",
            resource_type="QualityCapaAction",
            resource_id=capa.id,
            correlation_id=corr_id,
            created_by=actor.user,
        )
        transaction.on_commit(
            lambda cid=capa.id, st=capa.status, crid=corr_id, ts=now: _safe_emit_qlt_realtime(
                event_type="qlt.capa.updated",
                resource_type="qlt_capa",
                resource_id=cid,
                version=1,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
        return 201, {"capa_id": str(capa.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-QLT:capa:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return QualityCapaAction.objects.select_related(
        "owner_user", "target_department", "verified_by"
    ).get(id=body["capa_id"]), replayed


def update_capa_status(
    request, capa_id_raw: str, data: dict[str, Any]
) -> QualityCapaAction:
    cid = parse_uuid_or_404(capa_id_raw, "QualityCapaAction")
    target_status = data["status"]
    req_action = (
        PermissionAction.APPROVE
        if target_status in (CapaStatus.VERIFIED, CapaStatus.CANCELLED)
        else PermissionAction.UPDATE
    )
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "capa", req_action)],
        audit_resource_type="QualityCapaAction",
        audit_resource_id=cid,
    )
    with transaction.atomic():
        locked = (
            _scoped_capas_queryset(actor).select_for_update(of=("self",))
            .filter(id=cid, hospital=actor.hospital)
            .first()
        )
        if locked is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="CAPA action was not found.", status_code=404
            )
        valid_next = {
            CapaStatus.OPEN: {CapaStatus.IN_PROGRESS, CapaStatus.IMPLEMENTED, CapaStatus.CANCELLED},
            CapaStatus.IN_PROGRESS: {CapaStatus.IMPLEMENTED, CapaStatus.CANCELLED},
            CapaStatus.IMPLEMENTED: {CapaStatus.VERIFIED, CapaStatus.IN_PROGRESS},
            CapaStatus.VERIFIED: set(),
            CapaStatus.CANCELLED: set(),
        }
        if target_status not in valid_next.get(locked.status, set()):
            raise NextCareApiError(
                code="INVALID_CAPA_TRANSITION",
                message=f"Cannot transition CAPA from '{locked.status}' to '{target_status}'.",
                status_code=409,
            )
        if target_status in (CapaStatus.IN_PROGRESS, CapaStatus.IMPLEMENTED):
            is_approver = has_scoped_permission(
                actor.user, actor.grant, module_code="FR-QLT", resource_code="capa", action=PermissionAction.APPROVE
            )
            if locked.owner_user_id != actor.user.id and not is_approver:
                raise PermissionDenied("Only the assigned CAPA owner or quality lead may update progress.")
        if target_status == CapaStatus.IMPLEMENTED and not (data.get("implementation_notes") or "").strip():
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message="implementation_notes are required when marking a CAPA implemented.",
                status_code=400,
            )
        if target_status == CapaStatus.VERIFIED:
            if locked.owner_user_id == actor.user.id:
                raise NextCareApiError(
                    code="SELF_VERIFICATION_PROHIBITED",
                    message="CAPA owner cannot verify their own corrective/preventive action (SoD).",
                    status_code=409,
                )
            if not (data.get("verification_notes") or "").strip():
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="verification_notes are required when verifying a CAPA.",
                    status_code=400,
                )

        prev_status = locked.status
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        locked.status = target_status
        if impl := (data.get("implementation_notes") or "").strip():
            locked.implementation_notes = impl
        if target_status == CapaStatus.IMPLEMENTED:
            locked.implemented_at = now
        if target_status == CapaStatus.VERIFIED:
            locked.verification_notes = (data.get("verification_notes") or "").strip()
            locked.verified_by = actor.user
            locked.verified_at = now
        locked.save()

        _record_status_history(
            hospital=actor.hospital,
            entity_type="QualityCapaAction",
            entity_id=locked.id,
            from_status=prev_status,
            to_status=locked.status,
            action_code=f"capa.{target_status}",
            actor=actor,
            assigned_to_user_id=locked.owner_user_id,
            reason_or_notes=data.get("verification_notes") or data.get("implementation_notes") or "",
        )
        _emit_qlt_outbox(
            event_type="qlt.capa.updated.v1",
            aggregate_type="QualityCapaAction",
            aggregate_id=locked.id,
            payload={
                "capa_id": str(locked.id),
                "capa_number": locked.capa_number,
                "status": locked.status,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.capa.status_updated",
            module_code="FR-QLT",
            resource_type="QualityCapaAction",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": locked.status},
        )
        ver = _history_count("QualityCapaAction", locked.id)
        transaction.on_commit(
            lambda cap_id=locked.id, v=ver, st=locked.status, crid=corr_id, ts=now: _safe_emit_qlt_realtime(
                event_type="qlt.capa.updated",
                resource_type="qlt_capa",
                resource_id=cap_id,
                version=v,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return QualityCapaAction.objects.select_related(
        "owner_user", "target_department", "verified_by"
    ).get(id=cid)


# ---------------------------------------------------------------------------
# Req 7: Quality Audit Checklists (Templates & Scored Audit Runs)
# ---------------------------------------------------------------------------


def list_audit_templates_queryset(request):
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "audit_checklist", PermissionAction.VIEW)],
        audit_resource_type="QualityAuditTemplate",
    )
    qs = QualityAuditTemplate.objects.filter(hospital=actor.hospital)
    if dom := (request.query_params.get("audit_domain") or "").strip():
        qs = qs.filter(audit_domain=dom)
    return qs.order_by("checklist_code", "id")


def upsert_audit_template(
    request, data: dict[str, Any]
) -> tuple[QualityAuditTemplate, bool]:
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "audit_checklist", PermissionAction.CONFIGURE)],
        audit_resource_type="QualityAuditTemplate",
    )
    items = list(data["items"])
    seen_codes: set[str] = set()
    total_weight = 0
    for idx, item in enumerate(items):
        code = str(item.get("item_code") or "").strip().upper()
        question = str(item.get("question") or "").strip()
        weight = int(item.get("weight", 0))
        if not code or not question or weight <= 0:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message=f"Checklist item #{idx + 1} requires non-blank item_code, question, and positive weight.",
                status_code=400,
            )
        if code in seen_codes:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message=f"Duplicate checklist item_code '{code}'.",
                status_code=400,
            )
        seen_codes.add(code)
        total_weight += weight
    if total_weight <= 0:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Checklist items must sum to positive weight.",
            status_code=400,
        )

    code = data["checklist_code"].strip().upper()
    payload_for_hash = {
        "checklist_code": code,
        "title": data["title"].strip(),
        "audit_domain": data["audit_domain"].strip(),
        "items": items,
        "is_hospital_approved": bool(data.get("is_hospital_approved", True)),
        "is_active": bool(data.get("is_active", True)),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        obj = (
            QualityAuditTemplate.objects.select_for_update()
            .filter(hospital=actor.hospital, checklist_code=code)
            .first()
        )
        created = False
        if obj is None:
            obj = QualityAuditTemplate.objects.create(
                hospital=actor.hospital,
                checklist_code=code,
                title=payload_for_hash["title"],
                audit_domain=payload_for_hash["audit_domain"],
                items=items,
                is_hospital_approved=payload_for_hash["is_hospital_approved"],
                is_active=payload_for_hash["is_active"],
                created_by=actor.user,
                updated_by=actor.user,
            )
            created = True
        else:
            obj.title = payload_for_hash["title"]
            obj.audit_domain = payload_for_hash["audit_domain"]
            obj.items = items
            obj.is_hospital_approved = payload_for_hash["is_hospital_approved"]
            obj.is_active = payload_for_hash["is_active"]
            obj.version += 1
            obj.updated_by = actor.user
            obj.save()

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.audit_template.configured",
            module_code="FR-QLT",
            resource_type="QualityAuditTemplate",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"checklist_code": obj.checklist_code, "version": obj.version},
        )
        return (201 if created else 200), {"template_id": str(obj.id), "created": created}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-QLT:audit_template:configure",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return QualityAuditTemplate.objects.get(id=body["template_id"]), (
        replayed or not body.get("created", False)
    )


def list_audit_runs_queryset(request):
    from .list_filters import apply_list_filters, order_quality_queryset
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "audit_checklist", PermissionAction.VIEW)],
        audit_resource_type="QualityAuditRun",
    )
    qs = QualityAuditRun.objects.select_related(
        "template", "department", "audited_by"
    ).filter(hospital=actor.hospital)
    if not actor.is_hospital_scoped:
        run_filter = Q(audited_by=actor.user)
        if actor.department_id is not None:
            run_filter |= Q(department_id=actor.department_id)
        qs = qs.filter(run_filter)
    qs = apply_list_filters(qs, request, actor, department_fields=["department_id"], dates={"date": "audited_at"}, priorities={})
    return order_quality_queryset(qs, request, "-audited_at", "id")


def submit_audit_run(
    request, data: dict[str, Any]
) -> tuple[QualityAuditRun, bool]:
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "audit_checklist", PermissionAction.CREATE)],
        audit_resource_type="QualityAuditRun",
    )
    tpl = QualityAuditTemplate.objects.filter(
        id=data["template_id"], hospital=actor.hospital, is_active=True, is_hospital_approved=True
    ).first()
    if tpl is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Active quality audit template was not found.", status_code=404
        )
    links = _resolve_clinical_context_links(hospital=actor.hospital, data=data)
    dept = links["department"]
    if not actor.is_hospital_scoped:
        if dept is not None and dept.id != actor.department_id:
            raise PermissionDenied("Cannot report incident for another department.")
        if dept is None and actor.department_id is not None:
            dept = Department.objects.filter(
                id=actor.department_id, hospital=actor.hospital, is_active=True
            ).first()
    dept = links["department"]
    if dept is None:
        raise NextCareApiError(
            code="VALIDATION_ERROR", message="Department is required for audit run.", status_code=400
        )
    if not actor.is_hospital_scoped and actor.department_id != dept.id:
        raise PermissionDenied("Cannot submit quality audit runs for another department.")

    resp_by_code: dict[str, dict[str, Any]] = {}
    for entry in data["responses"]:
        code = str(entry.get("item_code") or "").strip().upper()
        if code in resp_by_code:
            raise NextCareApiError(
                code="VALIDATION_ERROR", message=f"Duplicate response for '{code}'.", status_code=400
            )
        resp_by_code[code] = {
            "item_code": code,
            "compliant": bool(entry.get("compliant")),
            "notes": str(entry.get("notes") or "").strip(),
        }

    total_weight = 0
    earned_weight = 0
    non_compliant = 0
    critical_fail = 0
    normalized_responses: list[dict[str, Any]] = []
    for item in tpl.items:
        icode = str(item["item_code"]).strip().upper()
        if icode not in resp_by_code:
            raise NextCareApiError(
                code="CHECKLIST_RESPONSE_INCOMPLETE",
                message=f"Checklist item '{icode}' response is required.",
                status_code=400,
            )
        w = int(item["weight"])
        total_weight += w
        r = resp_by_code[icode]
        if r["compliant"]:
            earned_weight += w
        else:
            non_compliant += 1
            if bool(item.get("is_critical")):
                critical_fail += 1
        normalized_responses.append(r)

    if set(resp_by_code) != {str(item["item_code"]).strip().upper() for item in tpl.items}:
        raise NextCareApiError(code="VALIDATION_ERROR", message="Responses contain unknown checklist items.", status_code=400)

    score_pct = (Decimal(earned_weight * 100) / Decimal(total_weight)).quantize(Decimal("0.01"))
    run_status = (
        AuditChecklistStatus.CAPA_REQUIRED
        if (non_compliant > 0 or critical_fail > 0)
        else AuditChecklistStatus.COMPLETED
    )

    payload_for_hash = {
        "template_id": str(tpl.id),
        "department_id": str(dept.id),
        "responses": normalized_responses,
        "findings_summary": (data.get("findings_summary") or "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        run_num, _, _ = allocate_sequence_number(
            "QLT_AUDIT_RUN", default_prefix="QAUD", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        run = QualityAuditRun.objects.create(
            audit_run_number=run_num,
            hospital=actor.hospital,
            template=tpl,
            department=dept,
            icu_stay=links["icu_stay"],
            ot_surgery=links["ot_surgery"],
            maternity_episode=links["maternity_episode"],
            medical_record=links["medical_record"],
            responses=normalized_responses,
            template_snapshot={"version": tpl.version, "title": tpl.title, "items": tpl.items},
            score_percent=score_pct,
            non_compliant_count=non_compliant,
            critical_failure_count=critical_fail,
            status=run_status,
            findings_summary=payload_for_hash["findings_summary"],
            audited_by=actor.user,
            audited_at=now,
        )
        _record_status_history(
            hospital=actor.hospital,
            entity_type="QualityAuditRun",
            entity_id=run.id,
            from_status="",
            to_status=run.status,
            action_code="audit_run.completed",
            actor=actor,
            reason_or_notes=f"Score {run.score_percent}% ({non_compliant} non-compliant)",
        )
        _emit_qlt_outbox(
            event_type="qlt.audit_run.completed.v1",
            aggregate_type="QualityAuditRun",
            aggregate_id=run.id,
            payload={
                "audit_run_id": str(run.id),
                "audit_run_number": run.audit_run_number,
                "score_percent": str(run.score_percent),
                "status": run.status,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="qlt.audit_run.completed",
            module_code="FR-QLT",
            resource_type="QualityAuditRun",
            resource_id=run.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"score_percent": str(run.score_percent), "status": run.status},
        )
        transaction.on_commit(
            lambda rid=run.id, st=run.status, crid=corr_id, ts=now: _safe_emit_qlt_realtime(
                event_type="qlt.audit_run.updated",
                resource_type="qlt_audit_run",
                resource_id=rid,
                version=1,
                status_value=st,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
        return 201, {"audit_run_id": str(run.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-QLT:audit_run:submit",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return QualityAuditRun.objects.select_related("template", "department", "audited_by").get(
        id=body["audit_run_id"]
    ), replayed


# ---------------------------------------------------------------------------
# Req 9: Aggregate Quality Indicator Reports (Zero Patient PII on Dashboard)
# ---------------------------------------------------------------------------


def _analytics_resource_queryset(actor, resource, factory):
    """Use operational record visibility before aggregation, never after."""
    scoped = replace(actor, is_hospital_scoped=RolePermission.objects.filter(
        role=actor.grant.user_role.role, permission__module_code="FR-QLT",
        permission__resource_code=resource, permission__action=PermissionAction.VIEW,
        scope_type=ScopeType.HOSPITAL,
    ).exists())
    queryset = factory(scoped)
    if not has_scoped_permission(actor.user, actor.grant, module_code="FR-QLT",
                                 resource_code=resource, action=PermissionAction.VIEW,
                                 department_id=actor.department_id):
        return queryset.none()
    return queryset


def get_quality_indicators(request) -> dict[str, Any]:
    from .measurements import measurement_summary
    actor = resolve_quality_actor_context(
        request,
        required_permissions=[("FR-QLT", "indicator_report", PermissionAction.VIEW)],
        audit_resource_type="QualityIndicatorReport",
    )
    dept_filter_id = None
    if raw_dept := (request.query_params.get("department_id") or "").strip():
        dept = _resolve_active_department(actor.hospital, parse_uuid_or_404(raw_dept, "Department"))
        dept_filter_id = dept.id
    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            raise PermissionDenied("Department assignment is required for department-scoped indicators.")
        if dept_filter_id is not None and dept_filter_id != actor.department_id:
            raise PermissionDenied("Cannot view quality indicators for another department.")
        dept_filter_id = actor.department_id

    date_from = request.query_params.get("date_from")
    date_to = request.query_params.get("date_to")
    start_utc = None
    end_utc = None
    if date_from:
        try:
            d_from = datetime.strptime(date_from, "%Y-%m-%d").date()
        except ValueError as exc:
            raise NextCareApiError(
                code="VALIDATION_ERROR", message="date_from must be YYYY-MM-DD.", status_code=400
            ) from exc
        start_utc = datetime.combine(d_from, time.min, tzinfo=IST_ZONE)
    if date_to:
        try:
            d_to = datetime.strptime(date_to, "%Y-%m-%d").date()
        except ValueError as exc:
            raise NextCareApiError(
                code="VALIDATION_ERROR", message="date_to must be YYYY-MM-DD.", status_code=400
            ) from exc
        end_utc = datetime.combine(d_to, time.max, tzinfo=IST_ZONE)
    if start_utc is not None and end_utc is not None and start_utc > end_utc:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="date_from must be earlier than or equal to date_to.",
            status_code=400,
        )

    grv_qs = _analytics_resource_queryset(actor, "grievance", _scoped_grievances_queryset)
    grv_resolution_qs = grv_qs
    inc_qs = _analytics_resource_queryset(actor, "incident", _scoped_incidents_queryset)
    inc_closed_qs = inc_qs
    inf_qs = _analytics_resource_queryset(actor, "infection_control", _scoped_infections_queryset)
    capa_qs = _analytics_resource_queryset(actor, "capa", _scoped_capas_queryset)
    capa_ageing_qs = capa_qs
    run_qs = QualityAuditRun.objects.filter(hospital=actor.hospital)
    fb_qs = PatientPortalFeedback.objects.filter(hospital=actor.hospital)
    if not has_scoped_permission(actor.user, actor.grant, module_code="FR-QLT", resource_code="audit_checklist", action=PermissionAction.VIEW, department_id=actor.department_id):
        run_qs = run_qs.none()
    if not has_scoped_permission(actor.user, actor.grant, module_code="FR-QLT", resource_code="grievance", action=PermissionAction.VIEW, department_id=actor.department_id):
        fb_qs = fb_qs.none()

    if dept_filter_id is not None:
        grv_qs = grv_qs.filter(Q(department_id=dept_filter_id) | Q(assigned_department_id=dept_filter_id))
        grv_resolution_qs = grv_resolution_qs.filter(Q(department_id=dept_filter_id) | Q(assigned_department_id=dept_filter_id))
        inc_qs = inc_qs.filter(department_id=dept_filter_id)
        inc_closed_qs = inc_closed_qs.filter(department_id=dept_filter_id)
        inf_qs = inf_qs.filter(department_id=dept_filter_id)
        capa_qs = capa_qs.filter(target_department_id=dept_filter_id)
        capa_ageing_qs = capa_ageing_qs.filter(target_department_id=dept_filter_id)
        run_qs = run_qs.filter(department_id=dept_filter_id)
        fb_qs = fb_qs.filter(encounter__department_id=dept_filter_id)

    outstanding_incidents = inc_qs
    outstanding_grievances = grv_qs
    outstanding_infections = inf_qs
    activity_qs = QualityStatusHistory.objects.filter(hospital=actor.hospital).filter(
        Q(entity_type="QualityIncident", entity_id__in=inc_qs.values("id"))
        | Q(entity_type="QualityGrievance", entity_id__in=grv_qs.values("id"))
        | Q(entity_type="InfectionControlRecord", entity_id__in=inf_qs.values("id"))
        | Q(entity_type="QualityCapaAction", entity_id__in=capa_qs.values("id"))
    )
    if start_utc is not None:
        activity_qs = activity_qs.filter(occurred_at__gte=start_utc)
    if end_utc is not None:
        activity_qs = activity_qs.filter(occurred_at__lte=end_utc)

    if start_utc is not None:
        grv_qs = grv_qs.filter(created_at__gte=start_utc)
        grv_resolution_qs = grv_resolution_qs.filter(resolved_at__gte=start_utc)
        inc_qs = inc_qs.filter(occurred_at__gte=start_utc)
        inc_closed_qs = inc_closed_qs.filter(closed_at__gte=start_utc)
        inf_qs = inf_qs.filter(detected_at__gte=start_utc)
        capa_qs = capa_qs.filter(created_at__gte=start_utc)
        run_qs = run_qs.filter(audited_at__gte=start_utc)
        fb_qs = fb_qs.filter(submitted_at__gte=start_utc)
    if end_utc is not None:
        grv_qs = grv_qs.filter(created_at__lte=end_utc)
        grv_resolution_qs = grv_resolution_qs.filter(resolved_at__lte=end_utc)
        inc_qs = inc_qs.filter(occurred_at__lte=end_utc)
        inc_closed_qs = inc_closed_qs.filter(closed_at__lte=end_utc)
        inf_qs = inf_qs.filter(detected_at__lte=end_utc)
        capa_qs = capa_qs.filter(created_at__lte=end_utc)
        run_qs = run_qs.filter(audited_at__lte=end_utc)
        fb_qs = fb_qs.filter(submitted_at__lte=end_utc)

    now = timezone.now()
    today_ist = now.astimezone(IST_ZONE).date()
    return {
        "hospital_id": str(actor.hospital.id),
        "department_id": str(dept_filter_id) if dept_filter_id else None,
        "timezone": "Asia/Kolkata",
        "available_departments": list(Department.objects.filter(
            hospital=actor.hospital, is_active=True,
            **({} if actor.is_hospital_scoped else {"id": actor.department_id}),
        ).order_by("name", "id").values("id", "name")),
        "date_from": date_from,
        "date_to": date_to,
        "grievances": {
            "total": grv_qs.count(),
            "open_count": grv_qs.exclude(status=GrievanceStatus.CLOSED).count(),
            "closed_count": grv_qs.filter(status=GrievanceStatus.CLOSED).count(),
            "sla_breached_open_count": grv_qs.exclude(status=GrievanceStatus.CLOSED)
            .filter(sla_due_at__lt=now)
            .count(),
            "by_status": list(
                grv_qs.values("status").annotate(count=Count("id")).order_by("status")
            ),
            "trend": list(grv_qs.annotate(day=TruncDay("created_at", tzinfo=IST_ZONE)).values("day").annotate(received=Count("id")).order_by("day")),
            "resolution_trend": list(grv_resolution_qs.filter(resolved_at__isnull=False).annotate(day=TruncDay("resolved_at", tzinfo=IST_ZONE)).values("day").annotate(resolved=Count("id")).order_by("day")),
        },
        "portal_feedback": {
            "total": fb_qs.count(),
            "average_rating": round(float(fb_qs.aggregate(avg=Avg("rating"))["avg"] or 0.0), 2),
        },
        "incidents": {
            "total": inc_qs.count(),
            "open_count": inc_qs.exclude(status=IncidentStatus.CLOSED).count(),
            "closed_count": inc_qs.filter(status=IncidentStatus.CLOSED).count(),
            "medication_safety_count": inc_qs.filter(is_medication_related=True).count(),
            "critical_sentinel_count": inc_qs.filter(
                severity=QualitySeverity.CRITICAL_SENTINEL
            ).count(),
            "by_severity": list(
                inc_qs.values("severity").annotate(count=Count("id")).order_by("severity")
            ),
            "by_domain": list(
                inc_qs.values("incident_domain")
                .annotate(count=Count("id"))
                .order_by("incident_domain")
            ),
            "trend": list(inc_qs.annotate(day=TruncDay("occurred_at", tzinfo=IST_ZONE)).values("day").annotate(reported=Count("id")).order_by("day")),
            "closed_trend": list(inc_closed_qs.filter(closed_at__isnull=False).annotate(day=TruncDay("closed_at", tzinfo=IST_ZONE)).values("day").annotate(closed=Count("id")).order_by("day")),
            "by_department": list(inc_qs.values("department_id", department_name=F("department__name")).annotate(count=Count("id")).order_by("department_name")),
            "by_category": list(inc_qs.values("category_config_id", category_name=F("category_config__name")).annotate(count=Count("id")).order_by("category_name")),
        },
        "infection_control": {
            "total": inf_qs.count(),
            "open_count": inf_qs.exclude(status=InfectionControlStatus.CLOSED).count(),
            "closed_count": inf_qs.filter(status=InfectionControlStatus.CLOSED).count(),
            "active_outbreak_count": inf_qs.filter(outbreak_flag=True)
            .exclude(status=InfectionControlStatus.CLOSED)
            .count(),
            "by_type": list(
                inf_qs.values("infection_type")
                .annotate(count=Count("id"))
                .order_by("infection_type")
            ),
            "trend": list(inf_qs.annotate(day=TruncDay("detected_at", tzinfo=IST_ZONE)).values("day").annotate(reported=Count("id")).order_by("day")),
        },
        "capas": {
            "total": capa_qs.count(),
            "open_count": capa_qs.filter(
                status__in=[CapaStatus.OPEN, CapaStatus.IN_PROGRESS, CapaStatus.IMPLEMENTED]
            ).count(),
            "verified_count": capa_qs.filter(status=CapaStatus.VERIFIED).count(),
            "overdue_open_count": capa_ageing_qs.filter(
                status__in=[CapaStatus.OPEN, CapaStatus.IN_PROGRESS], due_date__lt=today_ist
            ).count(),
            "by_status": list(capa_qs.values("status").annotate(count=Count("id")).order_by("status")),
            "ageing": list(capa_ageing_qs.filter(status__in=[CapaStatus.OPEN, CapaStatus.IN_PROGRESS, CapaStatus.IMPLEMENTED]).annotate(age_bucket=Case(
                When(due_date__isnull=True, then=Value("no_deadline")),
                When(due_date__gte=today_ist, then=Value("not_overdue")),
                When(due_date__gte=today_ist - timedelta(days=7), then=Value("1_7_days")),
                When(due_date__gte=today_ist - timedelta(days=14), then=Value("8_14_days")),
                When(due_date__gte=today_ist - timedelta(days=30), then=Value("15_30_days")),
                default=Value("over_30_days"), output_field=models.CharField(),
            )).values("age_bucket").annotate(count=Count("id")).order_by("age_bucket")),
        },
        "audit_checklists": {
            "total_runs": run_qs.count(),
            "capa_required_runs": run_qs.filter(status=AuditChecklistStatus.CAPA_REQUIRED).count(),
            "average_score_percent": round(
                float(run_qs.aggregate(avg=Avg("score_percent"))["avg"] or 0.0), 2
            ),
        },
        "priority_attention": {
            "critical_unresolved_incidents": outstanding_incidents.filter(severity=QualitySeverity.CRITICAL_SENTINEL).exclude(status=IncidentStatus.CLOSED).count(),
            "overdue_capa": capa_ageing_qs.filter(status__in=[CapaStatus.OPEN, CapaStatus.IN_PROGRESS], due_date__lt=today_ist).count(),
            "awaiting_capa_verification": capa_ageing_qs.filter(status=CapaStatus.IMPLEMENTED).count(),
            "unresolved_grievances": outstanding_grievances.exclude(status=GrievanceStatus.CLOSED).count(),
            "infection_reports_requiring_review": outstanding_infections.exclude(status=InfectionControlStatus.CLOSED).count(),
        },
        "recent_activity": list(activity_qs.order_by("-occurred_at", "-id").values("id", "entity_type", "entity_id", "action_code", "to_status", "occurred_at")[:25]),
        "quality_measurements": measurement_summary(request),
    }
