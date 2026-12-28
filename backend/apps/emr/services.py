"""B5 EMR service layer anchored strictly on canonical `opd.Encounter` & `patients.Patient`."""

import importlib
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.apps import apps as django_apps
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Prefetch
from django.utils import timezone
from redis.exceptions import RedisError
from rest_framework.exceptions import PermissionDenied

from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    acquire_idempotency_lease,
    complete_idempotency_lease,
    compute_request_sha256,
    release_failed_idempotency_lease,
    validate_idempotency_key,
)
from apps.common.realtime import (
    APPROVED_WS_EVENT_TYPES,
    CANONICAL_RESOURCE_TYPES,
    RealtimePayloadError,
    emit_workspace_event,
)
from apps.iam.models import AccountState, PermissionAction, WorkspaceGrant
from apps.iam.services import (
    active_break_glass_for_request,
    active_grants_for_user,
    has_scoped_permission,
)
from apps.opd.models import Encounter, EncounterStatus
from apps.opd.services import (
    DEFAULT_OPD_READ_PERMISSIONS,
    AuthorizedDoctorContext,
    authorize_doctor_encounter_access,
    filter_encounters_for_doctor,
    get_authorized_encounter_for_doctor,
    resolve_active_r03_doctor_context,
)
from apps.patients.models import IdentityStatus, Patient

from .contracts import CanonicalEmrEncounterContext

logger = logging.getLogger("nextcare.emr")

TRANSIENT_PG_SQLSTATES = frozenset({"40001", "40P01"})
MAX_SERIALIZATION_RETRIES = 3

EMR_TIMELINE_VIEW_PERMS = (("FR-EMR", "patient_timeline", PermissionAction.VIEW),)
EMR_ALLERGY_VIEW_PERMS = (("FR-EMR", "allergy", PermissionAction.VIEW),)
EMR_ALLERGY_CREATE_PERMS = (("FR-EMR", "allergy", PermissionAction.CREATE),)
EMR_DIAGNOSIS_VIEW_PERMS = (("FR-EMR", "diagnosis", PermissionAction.VIEW),)
EMR_DIAGNOSIS_CREATE_PERMS = (("FR-EMR", "diagnosis", PermissionAction.CREATE),)
EMR_NOTE_VIEW_PERMS = (("FR-EMR", "clinical_note", PermissionAction.VIEW),)
EMR_NOTE_CREATE_PERMS = (("FR-EMR", "clinical_note", PermissionAction.CREATE),)
EMR_NOTE_AMEND_PERMS = (("FR-EMR", "clinical_note", PermissionAction.UPDATE),)


def _pgcode_from_exc(exc: BaseException) -> str | None:
    cause = getattr(exc, "__cause__", None) or exc
    return getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)


def _is_transient_pg_error(exc: BaseException) -> bool:
    return _pgcode_from_exc(exc) in TRANSIENT_PG_SQLSTATES


def _parse_uuid_or_404(raw_id: uuid.UUID | str, label: str = "Resource") -> uuid.UUID:
    if isinstance(raw_id, uuid.UUID):
        return raw_id
    try:
        return uuid.UUID(str(raw_id))
    except (ValueError, TypeError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message=f"{label} was not found.",
            status_code=404,
        ) from exc


def _record_emr_denial_and_raise(
    *,
    request=None,
    actor_user=None,
    actor_role_code: str = "R-03",
    resource_type: str = "Patient",
    resource_id=None,
    reason: str,
    message: str,
    record_denial_audit: bool = True,
    denial_sink: dict[str, Any] | None = None,
) -> None:
    payload = {
        "request": request,
        "actor_user": (
            actor_user
            if actor_user is not None and getattr(actor_user, "is_authenticated", False)
            else None
        ),
        "actor_role_code": actor_role_code,
        "action": "auth.permission_denied",
        "module_code": "FR-EMR",
        "resource_type": resource_type,
        "resource_id": resource_id,
        "outcome": AuditOutcome.DENIED,
        "reason": reason,
    }
    if denial_sink is not None:
        denial_sink.clear()
        denial_sink.update(payload)
    elif record_denial_audit:
        record_audit_event(**payload)
    raise PermissionDenied(message)


def get_authorized_encounter_context_for_emr(
    encounter_id: uuid.UUID | str,
    *,
    request=None,
    actor_user=None,
    actor_grant: WorkspaceGrant | None = None,
) -> CanonicalEmrEncounterContext:
    """Resolve authorized canonical Encounter anchor for downstream B5 EMR views/services."""
    encounter, _ = get_authorized_encounter_for_doctor(
        encounter_id,
        request=request,
        actor_user=actor_user,
        actor_grant=actor_grant,
        required_permissions=DEFAULT_OPD_READ_PERMISSIONS,
    )
    return CanonicalEmrEncounterContext(
        encounter_id=encounter.id,
        encounter_number=encounter.encounter_number,
        patient_id=encounter.patient_id,
        doctor_id=encounter.doctor_id,
        department_id=encounter.department_id,
        status=encounter.status,
        visit_type=encounter.visit_type,
        consultation_service_code=encounter.consultation_service_code,
        consultation_service_snapshot_status=encounter.consultation_service_snapshot_status,
    )


def list_patient_encounter_history_for_emr(
    *,
    patient_id: uuid.UUID | str,
    request=None,
    actor_user=None,
    actor_grant: WorkspaceGrant | None = None,
) -> list[Encounter]:
    """List strictly authorized assigned-doctor Encounter timeline rows for a patient."""
    pat_uuid = (
        patient_id if isinstance(patient_id, uuid.UUID) else uuid.UUID(str(patient_id))
    )
    qs = filter_encounters_for_doctor(
        request=request,
        actor_user=actor_user,
        actor_grant=actor_grant,
        required_permissions=DEFAULT_OPD_READ_PERMISSIONS,
    )
    return list(qs.filter(patient_id=pat_uuid).order_by("-created_at", "id"))


def assert_encounter_write_boundary(
    encounter: Encounter,
    *,
    actor_user=None,
    actor_grant: WorkspaceGrant | None = None,
    request=None,
) -> None:
    """Verify assigned-doctor clinical write boundary on canonical Encounter for EMR children."""
    authorize_doctor_encounter_access(
        encounter,
        request=request,
        actor_user=actor_user,
        actor_grant=actor_grant,
    )


@dataclass(frozen=True)
class AuthorizedNursingContext:
    user: Any
    grant: WorkspaceGrant
    department_id: uuid.UUID
    role_code: str = "R-04"


def _caller_role_and_grant(
    request, actor_grant: WorkspaceGrant | None = None
) -> tuple[str, WorkspaceGrant | None]:
    grant = actor_grant or getattr(request, "active_grant", None)
    if grant is None and request is not None:
        user = getattr(request, "user", None)
        session = getattr(request, "auth", None)
        grant_id = getattr(session, "active_grant_id", None) if session else None
        if user is not None and getattr(user, "is_authenticated", False) and grant_id:
            grant = active_grants_for_user(user).filter(id=grant_id).first()
    if grant is None or getattr(grant, "user_role", None) is None:
        return "", None
    return grant.user_role.role.code, grant


def _resolve_active_r04_nursing_context(
    *,
    request,
    required_permissions: tuple[tuple[str, str, str], ...],
    actor_grant: WorkspaceGrant | None = None,
    target_resource_id=None,
    target_department_id: uuid.UUID | None = None,
    audit_resource_type: str = "Patient",
    record_denial_audit: bool = True,
    denial_sink: dict[str, Any] | None = None,
) -> AuthorizedNursingContext:
    user = getattr(request, "user", None)
    role_code, grant = _caller_role_and_grant(request, actor_grant=actor_grant)
    if (
        not user
        or not getattr(user, "is_authenticated", False)
        or not getattr(user, "is_active", False)
        or getattr(user, "account_state", None) != AccountState.ACTIVE
        or grant is None
    ):
        _record_emr_denial_and_raise(
            request=request,
            actor_user=user,
            actor_role_code=role_code or "R-04",
            resource_type=audit_resource_type,
            resource_id=target_resource_id,
            reason="inactive_or_unauthenticated_actor",
            message="Authenticated active nursing session and grant are required.",
            record_denial_audit=record_denial_audit,
            denial_sink=denial_sink,
        )

    active_grant = (
        active_grants_for_user(user)
        .select_related("workspace", "user_role__role", "user_role__department")
        .filter(
            id=grant.id,
            workspace__slug="nursing",
            user_role__role__code="R-04",
        )
        .first()
    )
    if active_grant is None:
        _record_emr_denial_and_raise(
            request=request,
            actor_user=user,
            actor_role_code=role_code or "R-04",
            resource_type=audit_resource_type,
            resource_id=target_resource_id,
            reason="inactive_revoked_or_mismatched_nursing_grant",
            message="Active departmental Nursing workspace grant is required.",
            record_denial_audit=record_denial_audit,
            denial_sink=denial_sink,
        )

    dept = active_grant.user_role.department
    if dept is None or not dept.is_active or not dept.is_clinical:
        _record_emr_denial_and_raise(
            request=request,
            actor_user=user,
            actor_role_code="R-04",
            resource_type=audit_resource_type,
            resource_id=target_resource_id,
            reason="missing_or_inactive_nursing_department",
            message="Active clinical department assignment is required for Nursing EMR read access.",
            record_denial_audit=record_denial_audit,
            denial_sink=denial_sink,
        )

    if target_department_id is not None and dept.id != target_department_id:
        _record_emr_denial_and_raise(
            request=request,
            actor_user=user,
            actor_role_code="R-04",
            resource_type=audit_resource_type,
            resource_id=target_resource_id,
            reason=f"cross_department_nursing_access:{target_department_id}",
            message="Cross-department Nursing EMR access is not permitted.",
            record_denial_audit=record_denial_audit,
            denial_sink=denial_sink,
        )

    if required_permissions:
        check_dept_id = target_department_id or dept.id
        authorized = any(
            has_scoped_permission(
                user,
                active_grant,
                module_code=mod,
                resource_code=res,
                action=act,
                department_id=check_dept_id,
            )
            for mod, res, act in required_permissions
        )
        if not authorized:
            perms_label = ",".join(f"{m}:{r}:{a}" for m, r, a in required_permissions)
            _record_emr_denial_and_raise(
                request=request,
                actor_user=user,
                actor_role_code="R-04",
                resource_type=audit_resource_type,
                resource_id=target_resource_id,
                reason=f"missing_permission:{perms_label}",
                message="Required FR-EMR read permission is not granted for Nursing.",
                record_denial_audit=record_denial_audit,
                denial_sink=denial_sink,
            )

    return AuthorizedNursingContext(
        user=user,
        grant=active_grant,
        department_id=dept.id,
        role_code="R-04",
    )


def _authorize_emr_viewer_for_patient(
    *,
    patient_id_raw: uuid.UUID | str,
    required_permissions: tuple[tuple[str, str, str], ...],
    request=None,
    actor_user=None,
    actor_grant: WorkspaceGrant | None = None,
    break_glass_categories: tuple[str, ...] | None = None,
) -> tuple[Patient, AuthorizedDoctorContext | AuthorizedNursingContext]:
    role_code, grant = _caller_role_and_grant(request, actor_grant=actor_grant)
    if role_code == "R-04" and grant is not None and grant.workspace.slug == "nursing":
        pat_uuid = _parse_uuid_or_404(patient_id_raw, "Patient")
        nurse_ctx = _resolve_active_r04_nursing_context(
            request=request,
            required_permissions=required_permissions,
            actor_grant=grant,
            target_resource_id=pat_uuid,
            audit_resource_type="Patient",
        )
        patient = Patient.objects.filter(id=pat_uuid).first()
        if patient is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Patient was not found.",
                status_code=404,
            )
        has_dept_encounter = Encounter.objects.filter(
            patient_id=patient.id,
            department_id=nurse_ctx.department_id,
        ).exists()
        if not has_dept_encounter:
            _record_emr_denial_and_raise(
                request=request,
                actor_user=nurse_ctx.user,
                actor_role_code="R-04",
                resource_type="Patient",
                resource_id=patient.id,
                reason=f"no_department_encounter_for_patient:{patient.id}",
                message="Nursing EMR read access is restricted to patients with encounters in your department.",
            )
        return patient, nurse_ctx

    return _authorize_doctor_for_patient(
        patient_id_raw=patient_id_raw,
        required_permissions=required_permissions,
        request=request,
        actor_user=actor_user,
        actor_grant=actor_grant,
        break_glass_categories=break_glass_categories,
    )


def _get_authorized_emr_encounter_for_read(
    request,
    encounter_id_raw: str,
    *,
    required_permissions: tuple[tuple[str, str, str], ...],
    break_glass_categories: tuple[str, ...] | None = None,
) -> tuple[Encounter, AuthorizedDoctorContext | AuthorizedNursingContext]:
    role_code, grant = _caller_role_and_grant(request)
    if role_code == "R-04" and grant is not None and grant.workspace.slug == "nursing":
        enc_uuid = _parse_uuid_or_404(encounter_id_raw, "Encounter")
        nurse_ctx = _resolve_active_r04_nursing_context(
            request=request,
            required_permissions=required_permissions,
            actor_grant=grant,
            target_resource_id=enc_uuid,
            audit_resource_type="Encounter",
        )
        encounter = (
            Encounter.objects.select_related(
                "patient", "department", "doctor", "doctor__user"
            )
            .filter(id=enc_uuid)
            .first()
        )
        if encounter is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Encounter was not found.",
                status_code=404,
            )
        if encounter.department_id != nurse_ctx.department_id:
            _record_emr_denial_and_raise(
                request=request,
                actor_user=nurse_ctx.user,
                actor_role_code="R-04",
                resource_type="Encounter",
                resource_id=encounter.id,
                reason=f"cross_department_nursing_access:{encounter.department_id}",
                message="Cross-department Nursing EMR read access is not permitted.",
            )
        return encounter, nurse_ctx

    enc_uuid = _parse_uuid_or_404(encounter_id_raw, "Encounter")
    encounter = (
        Encounter.objects.select_related(
            "patient", "department", "doctor", "doctor__user"
        ).filter(id=enc_uuid).first()
    )
    if encounter is None:
        raise NextCareApiError(code="RESOURCE_NOT_FOUND", message="Encounter was not found.", status_code=404)
    doctor_ctx = resolve_active_r03_doctor_context(
        request=request, required_permissions=required_permissions,
        target_resource_id=encounter.id, audit_module_code="FR-EMR",
        audit_resource_type="Encounter",
    )
    try:
        authorize_doctor_encounter_access(
            encounter, request=request, doctor_ctx=doctor_ctx,
            required_permissions=required_permissions, audit_module_code="FR-EMR",
            record_denial_audit=False,
        )
        return encounter, doctor_ctx
    except PermissionDenied:
        pass
    if break_glass_categories:
        emergency_grant = active_break_glass_for_request(
            request, patient_id=encounter.patient_id,
            hospital_id=encounter.patient.hospital_id,
            record_categories=break_glass_categories, action="read",
        )
        if emergency_grant is not None:
            return encounter, doctor_ctx
    _record_emr_denial_and_raise(
        request=request, actor_user=doctor_ctx.user, actor_role_code=doctor_ctx.role_code,
        resource_type="Encounter", resource_id=encounter.id,
        reason="unassigned_encounter_without_authorized_break_glass",
        message="Encounter access is restricted to assigned care or an authorized, scoped emergency grant.",
    )


def _authorize_doctor_for_patient(
    *,
    patient_id_raw: uuid.UUID | str,
    required_permissions: tuple[tuple[str, str, str], ...],
    request=None,
    actor_user=None,
    actor_grant: WorkspaceGrant | None = None,
    for_update: bool = False,
    record_denial_audit: bool = True,
    denial_sink: dict[str, Any] | None = None,
    break_glass_categories: tuple[str, ...] | None = None,
) -> tuple[Patient, AuthorizedDoctorContext]:
    pat_uuid = _parse_uuid_or_404(patient_id_raw, "Patient")
    doctor_ctx = resolve_active_r03_doctor_context(
        request=request,
        actor_user=actor_user,
        actor_grant=actor_grant,
        required_permissions=required_permissions,
        target_resource_id=pat_uuid,
        audit_module_code="FR-EMR",
        audit_resource_type="Patient",
        record_denial_audit=record_denial_audit,
        denial_sink=denial_sink,
    )
    qs = Patient.objects.all()
    if for_update:
        qs = qs.select_for_update(of=("self",))
    patient = qs.filter(id=pat_uuid).first()
    if patient is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Patient was not found.",
            status_code=404,
        )

    has_assigned_care = Encounter.objects.filter(
        patient_id=patient.id,
        doctor_id=doctor_ctx.doctor_profile.id,
        department_id=doctor_ctx.department_id,
    ).exists()
    emergency_grant = None
    if not has_assigned_care and break_glass_categories:
        emergency_grant = active_break_glass_for_request(
            request, patient_id=patient.id, hospital_id=patient.hospital_id,
            record_categories=break_glass_categories, action="read",
        )
    if not has_assigned_care and emergency_grant is None:
        _record_emr_denial_and_raise(
            request=request,
            actor_user=doctor_ctx.user,
            actor_role_code=doctor_ctx.role_code,
            resource_type="Patient",
            resource_id=patient.id,
            reason=f"no_assigned_encounter_for_patient:{patient.id}",
            message="Clinical EMR access is restricted to patients with encounters assigned to you.",
            record_denial_audit=record_denial_audit,
            denial_sink=denial_sink,
        )
    return patient, doctor_ctx


def _validate_emr_write_context(
    *,
    patient: Patient,
    encounter: Encounter | None = None,
    supplied_patient_id: uuid.UUID | None = None,
    allow_completed_encounter: bool = False,
) -> None:
    if patient.identity_status == IdentityStatus.MERGED:
        raise NextCareApiError(
            code="PATIENT_IDENTITY_MERGED",
            message="Clinical EMR records cannot be created or amended for a merged patient identity.",
            status_code=409,
        )
    if encounter is not None:
        if encounter.patient_id != patient.id or (
            supplied_patient_id is not None
            and supplied_patient_id != encounter.patient_id
        ):
            raise NextCareApiError(
                code="PATIENT_ENCOUNTER_MISMATCH",
                message="Supplied patient_id does not match canonical Encounter patient.",
                status_code=409,
            )
        if not encounter.department.is_active or not encounter.department.is_clinical:
            raise NextCareApiError(
                code="ENCOUNTER_INVALID_CONTEXT",
                message="Encounter department must be active and clinical.",
                status_code=409,
            )
        if (
            not allow_completed_encounter
            and encounter.status == EncounterStatus.COMPLETED
        ):
            raise NextCareApiError(
                code="ENCOUNTER_ALREADY_COMPLETED",
                message="New diagnoses or notes cannot be added after consultation completion.",
                status_code=409,
            )


def _build_emr_realtime_envelope(
    *,
    event_type: str,
    resource_type: str,
    resource_id: uuid.UUID,
    version: int,
    department_id: uuid.UUID,
    status_value: str,
    occurred_at: datetime,
    correlation_id: uuid.UUID,
) -> dict[str, Any]:
    return {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "schema_version": 1,
        "resource_type": resource_type,
        "resource_id": str(resource_id),
        "version": int(version),
        "occurred_at": occurred_at.isoformat(),
        "correlation_id": str(correlation_id),
        "department_id": str(department_id),
        "status": status_value,
    }


def _safe_emit_emr_realtime(envelope: dict[str, Any]) -> None:
    event_type = envelope.get("event_type")
    resource_type = envelope.get("resource_type")
    if (
        event_type not in APPROVED_WS_EVENT_TYPES
        or resource_type not in CANONICAL_RESOURCE_TYPES
    ):
        logger.info(
            "emr_realtime_skipped_unregistered event_type=%s resource_type=%s",
            event_type,
            resource_type,
        )
        return
    try:
        emit_workspace_event("workspace_doctor", envelope)
    except RealtimePayloadError:
        raise
    except (OSError, ConnectionError, TimeoutError, RedisError) as exc:
        logger.warning(
            "emr_realtime_emit_failed event_type=%s err=%s",
            event_type,
            exc.__class__.__name__,
        )


def list_patient_allergies(request, patient_id_raw: str):
    from .models import AllergyStatus, PatientAllergy

    patient, actor_ctx = _authorize_emr_viewer_for_patient(
        patient_id_raw=patient_id_raw,
        required_permissions=EMR_ALLERGY_VIEW_PERMS,
        request=request,
        break_glass_categories=("allergies",),
    )
    qs = PatientAllergy.objects.select_related("recorded_by", "verified_by").filter(
        patient_id=patient.id
    )

    status_raw = (request.query_params.get("status") or "").strip()
    if status_raw:
        if status_raw not in AllergyStatus.values:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message=f"Unsupported allergy status '{status_raw}'.",
                status_code=400,
                field_errors={
                    "status": [f"Unsupported allergy status '{status_raw}'."]
                },
            )
        qs = qs.filter(status=status_raw)

    record_audit_event(
        request=request,
        actor_user=actor_ctx.user,
        actor_role_code=actor_ctx.role_code,
        action="emr.allergy.viewed",
        module_code="FR-EMR",
        resource_type="Patient",
        resource_id=patient.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={"patient_id": str(patient.id)},
    )
    return qs.order_by("-created_at", "id")


def _resolve_assigned_emr_allergy_doctor_recipients(
    *,
    patient: Patient,
    department_id: uuid.UUID,
    encounter: Encounter | None,
) -> list[Any]:
    """Select active, authorized R-03 Doctor users assigned to current patient care in the department."""
    from apps.notifications.services import resolve_scoped_recipients

    if encounter is not None:
        if (
            encounter.patient_id != patient.id
            or encounter.department_id != department_id
            or not encounter.doctor_id
            or not getattr(encounter.doctor, "user_id", None)
        ):
            return []
        assigned_user_ids = {encounter.doctor.user_id}
    else:
        assigned_user_ids = set(
            Encounter.objects.filter(
                patient_id=patient.id,
                department_id=department_id,
                status__in=(EncounterStatus.DRAFT, EncounterStatus.IN_PROGRESS),
                doctor__isnull=False,
                doctor__user__isnull=False,
            ).values_list("doctor__user_id", flat=True)
        )

    if not assigned_user_ids:
        return []

    scoped_doctors = resolve_scoped_recipients(
        workspace_slug="doctor",
        department_id=department_id,
        role_codes=("R-03",),
        required_permission=EMR_ALLERGY_VIEW_PERMS[0],
    )
    return [doc_user for doc_user in scoped_doctors if doc_user.id in assigned_user_ids]


def create_patient_allergy(
    request,
    patient_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    from .models import AllergyStatus, PatientAllergy
    from .serializers import PatientAllergySerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    pat_uuid = _parse_uuid_or_404(patient_id_raw, "Patient")
    enc_id_opt = validated_data.get("encounter_id")

    def _pre_check():
        patient_preview, doctor_ctx = _authorize_doctor_for_patient(
            patient_id_raw=pat_uuid,
            required_permissions=EMR_ALLERGY_CREATE_PERMS,
            request=request,
        )
        if enc_id_opt is not None:
            enc_preview = (
                Encounter.objects.select_related(
                    "patient", "department", "doctor", "doctor__user"
                )
                .filter(id=enc_id_opt)
                .first()
            )
            if enc_preview is not None:
                authorize_doctor_encounter_access(
                    enc_preview,
                    request=request,
                    doctor_ctx=doctor_ctx,
                    required_permissions=EMR_ALLERGY_CREATE_PERMS,
                    audit_module_code="FR-EMR",
                )
                _validate_emr_write_context(
                    patient=patient_preview,
                    encounter=enc_preview,
                    allow_completed_encounter=True,
                )

    _pre_check()

    hash_payload = {
        "patient_id": str(pat_uuid),
        "encounter_id": str(enc_id_opt) if enc_id_opt else None,
        "substance": validated_data["substance"],
        "reaction": validated_data.get("reaction"),
        "severity": validated_data.get("severity"),
        "status": validated_data.get("status", AllergyStatus.ACTIVE),
        "onset_date": (
            validated_data["onset_date"].isoformat()
            if validated_data.get("onset_date")
            else None
        ),
    }
    lease = acquire_idempotency_lease(
        scope=f"FR-EMR:create_allergy:{pat_uuid}",
        actor_user=request.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(hash_payload),
        pre_replay_check=_pre_check,
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    denial_sink: dict[str, Any] = {}

    def _attempt() -> dict[str, Any]:
        for attempt in range(MAX_SERIALIZATION_RETRIES):
            try:
                with transaction.atomic():
                    patient, doctor_ctx = _authorize_doctor_for_patient(
                        patient_id_raw=pat_uuid,
                        required_permissions=EMR_ALLERGY_CREATE_PERMS,
                        request=request,
                        for_update=True,
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                    locked_enc: Encounter | None = None
                    if enc_id_opt is not None:
                        locked_enc = (
                            Encounter.objects.select_for_update(of=("self",))
                            .select_related(
                                "patient", "department", "doctor", "doctor__user"
                            )
                            .filter(id=enc_id_opt)
                            .first()
                        )
                        if locked_enc is None:
                            raise NextCareApiError(
                                code="RESOURCE_NOT_FOUND",
                                message="Encounter was not found.",
                                status_code=404,
                            )
                        authorize_doctor_encounter_access(
                            locked_enc,
                            request=request,
                            doctor_ctx=doctor_ctx,
                            required_permissions=EMR_ALLERGY_CREATE_PERMS,
                            audit_module_code="FR-EMR",
                            record_denial_audit=False,
                            denial_sink=denial_sink,
                        )

                    _validate_emr_write_context(
                        patient=patient,
                        encounter=locked_enc,
                        allow_completed_encounter=True,
                    )

                    status_val = validated_data.get("status", AllergyStatus.ACTIVE)
                    allergy = PatientAllergy.objects.create(
                        patient=patient,
                        encounter=locked_enc,
                        substance=validated_data["substance"],
                        reaction=validated_data.get("reaction"),
                        severity=validated_data.get("severity"),
                        status=status_val,
                        onset_date=validated_data.get("onset_date"),
                        recorded_by=doctor_ctx.user,
                        verified_by=(
                            doctor_ctx.user
                            if status_val == AllergyStatus.ACTIVE
                            else None
                        ),
                    )
                    allergy = PatientAllergy.objects.select_related(
                        "recorded_by", "verified_by"
                    ).get(id=allergy.id)
                    body = PatientAllergySerializer(allergy).data

                    record_audit_event(
                        request=request,
                        actor_user=doctor_ctx.user,
                        actor_role_code=doctor_ctx.role_code,
                        action="emr.allergy.created",
                        module_code="FR-EMR",
                        resource_type="PatientAllergy",
                        resource_id=allergy.id,
                        outcome=AuditOutcome.SUCCESS,
                        after_snapshot={
                            "patient_id": str(allergy.patient_id),
                            "encounter_id": (
                                str(allergy.encounter_id)
                                if allergy.encounter_id
                                else None
                            ),
                            "status": allergy.status,
                        },
                    )
                    envelope = _build_emr_realtime_envelope(
                        event_type="emr.allergy.recorded",
                        resource_type="patient_allergy",
                        resource_id=allergy.id,
                        version=1,
                        department_id=doctor_ctx.department_id,
                        status_value=allergy.status,
                        occurred_at=timezone.now(),
                        correlation_id=corr_id,
                    )
                    transaction.on_commit(
                        lambda ev=envelope: _safe_emit_emr_realtime(ev)
                    )
                    if django_apps.is_installed("apps.notifications"):
                        from apps.notifications.services import (
                            try_notify_scoped_recipients,
                            try_notify_users,
                        )

                        allergy_priority = (
                            "high" if status_val == AllergyStatus.ACTIVE else "normal"
                        )
                        allergy_msg = (
                            f"Clinical allergy record ({status_val}) updated in EMR."
                        )
                        try_notify_scoped_recipients(
                            workspace_slug="nursing",
                            department_id=doctor_ctx.department_id,
                            role_codes=("R-04",),
                            required_permission=(
                                "FR-EMR",
                                "allergy",
                                PermissionAction.VIEW,
                            ),
                            event_type="emr.allergy_changed",
                            event_key=f"emr-allergy-nur-{allergy.id}",
                            title="Patient allergy alert updated",
                            message=allergy_msg,
                            resource_type="patient_allergy",
                            resource_id=allergy.id,
                            module_code="FR-EMR",
                            priority=allergy_priority,
                            action_path="/portal/nursing",
                            correlation_id=corr_id,
                            created_by=doctor_ctx.user,
                        )
                        try:
                            with transaction.atomic():
                                assigned_doctor_users = (
                                    _resolve_assigned_emr_allergy_doctor_recipients(
                                        patient=patient,
                                        department_id=doctor_ctx.department_id,
                                        encounter=locked_enc,
                                    )
                                )
                        except Exception:
                            logger.warning(
                                "emr_allergy_assigned_doctor_resolution_failed",
                                extra={"allergy_id": str(allergy.id)},
                                exc_info=True,
                            )
                            assigned_doctor_users = []
                        if assigned_doctor_users:
                            try_notify_users(
                                recipient_users=assigned_doctor_users,
                                event_type="emr.allergy_changed",
                                event_key=f"emr-allergy-doc-{allergy.id}",
                                title="Patient allergy alert updated",
                                message=allergy_msg,
                                resource_type="patient_allergy",
                                resource_id=allergy.id,
                                module_code="FR-EMR",
                                workspace_slug="doctor",
                                department_id=doctor_ctx.department_id,
                                priority=allergy_priority,
                                action_path="/portal/doctor",
                                correlation_id=corr_id,
                                created_by=doctor_ctx.user,
                            )
                    complete_idempotency_lease(
                        lease_id=lease.lease_id,
                        lease_token=lease.lease_token,
                        response_status=201,
                        response_body=body,
                    )
                    return body
            except OperationalError as exc:
                if (
                    _is_transient_pg_error(exc)
                    and attempt < MAX_SERIALIZATION_RETRIES - 1
                ):
                    time.sleep(0.02 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("Exceeded retry limit creating patient allergy.")

    try:
        payload = _attempt()
    except PermissionDenied:
        if denial_sink:
            record_audit_event(**denial_sink)
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="PERMISSION_DENIED",
        )
        raise
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return 201, payload


def list_encounter_diagnoses(request, encounter_id_raw: str):
    from .models import ClinicalDiagnosis

    encounter, actor_ctx = _get_authorized_emr_encounter_for_read(
        request,
        encounter_id_raw,
        required_permissions=EMR_DIAGNOSIS_VIEW_PERMS,
        break_glass_categories=("encounters", "diagnoses"),
    )
    record_audit_event(
        request=request,
        actor_user=actor_ctx.user,
        actor_role_code=actor_ctx.role_code,
        action="emr.diagnosis.viewed",
        module_code="FR-EMR",
        resource_type="Encounter",
        resource_id=encounter.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={"encounter_id": str(encounter.id)},
    )
    return (
        ClinicalDiagnosis.objects.select_related("recorded_by")
        .filter(encounter_id=encounter.id)
        .order_by("-is_primary", "-recorded_at", "id")
    )


def create_encounter_diagnosis(
    request,
    encounter_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    from .models import ClinicalDiagnosis
    from .serializers import ClinicalDiagnosisSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    enc_uuid = _parse_uuid_or_404(encounter_id_raw, "Encounter")
    supplied_pat_id = validated_data.get("patient_id")

    def _pre_check():
        doctor_ctx = resolve_active_r03_doctor_context(
            request=request,
            required_permissions=EMR_DIAGNOSIS_CREATE_PERMS,
            target_resource_id=enc_uuid,
            audit_module_code="FR-EMR",
            audit_resource_type="Encounter",
        )
        enc_preview = (
            Encounter.objects.select_related(
                "patient", "department", "doctor", "doctor__user"
            )
            .filter(id=enc_uuid)
            .first()
        )
        if enc_preview is not None:
            authorize_doctor_encounter_access(
                enc_preview,
                request=request,
                doctor_ctx=doctor_ctx,
                required_permissions=EMR_DIAGNOSIS_CREATE_PERMS,
                audit_module_code="FR-EMR",
            )

    _pre_check()

    hash_payload = {
        "encounter_id": str(enc_uuid),
        "patient_id": str(supplied_pat_id) if supplied_pat_id else None,
        "code_system": validated_data.get("code_system"),
        "diagnosis_code": validated_data.get("diagnosis_code"),
        "diagnosis_text": validated_data["diagnosis_text"],
        "diagnosis_type": validated_data["diagnosis_type"],
        "is_primary": bool(validated_data.get("is_primary", False)),
        "status": validated_data["status"],
    }
    lease = acquire_idempotency_lease(
        scope=f"FR-EMR:create_diagnosis:{enc_uuid}",
        actor_user=request.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(hash_payload),
        pre_replay_check=_pre_check,
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    denial_sink: dict[str, Any] = {}

    def _attempt() -> dict[str, Any]:
        for attempt in range(MAX_SERIALIZATION_RETRIES):
            try:
                with transaction.atomic():
                    encounter = (
                        Encounter.objects.select_for_update(of=("self",))
                        .select_related(
                            "patient", "department", "doctor", "doctor__user"
                        )
                        .filter(id=enc_uuid)
                        .first()
                    )
                    if encounter is None:
                        raise NextCareApiError(
                            code="RESOURCE_NOT_FOUND",
                            message="Encounter was not found.",
                            status_code=404,
                        )
                    doctor_ctx = authorize_doctor_encounter_access(
                        encounter,
                        request=request,
                        required_permissions=EMR_DIAGNOSIS_CREATE_PERMS,
                        audit_module_code="FR-EMR",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                    _validate_emr_write_context(
                        patient=encounter.patient,
                        encounter=encounter,
                        supplied_patient_id=supplied_pat_id,
                        allow_completed_encounter=False,
                    )

                    diag = ClinicalDiagnosis.objects.create(
                        encounter=encounter,
                        patient=encounter.patient,
                        code_system=validated_data.get("code_system"),
                        diagnosis_code=validated_data.get("diagnosis_code"),
                        diagnosis_text=validated_data["diagnosis_text"],
                        diagnosis_type=validated_data["diagnosis_type"],
                        is_primary=bool(validated_data.get("is_primary", False)),
                        recorded_by=doctor_ctx.user,
                        recorded_at=timezone.now(),
                        status=validated_data["status"],
                    )
                    diag = ClinicalDiagnosis.objects.select_related("recorded_by").get(
                        id=diag.id
                    )
                    body = ClinicalDiagnosisSerializer(diag).data

                    record_audit_event(
                        request=request,
                        actor_user=doctor_ctx.user,
                        actor_role_code=doctor_ctx.role_code,
                        action="emr.diagnosis.created",
                        module_code="FR-EMR",
                        resource_type="ClinicalDiagnosis",
                        resource_id=diag.id,
                        outcome=AuditOutcome.SUCCESS,
                        after_snapshot={
                            "encounter_id": str(diag.encounter_id),
                            "patient_id": str(diag.patient_id),
                            "diagnosis_type": diag.diagnosis_type,
                            "is_primary": diag.is_primary,
                            "status": diag.status,
                        },
                    )
                    envelope = _build_emr_realtime_envelope(
                        event_type="emr.diagnosis.recorded",
                        resource_type="clinical_diagnosis",
                        resource_id=diag.id,
                        version=1,
                        department_id=encounter.department_id,
                        status_value=diag.status,
                        occurred_at=timezone.now(),
                        correlation_id=corr_id,
                    )
                    transaction.on_commit(
                        lambda ev=envelope: _safe_emit_emr_realtime(ev)
                    )
                    complete_idempotency_lease(
                        lease_id=lease.lease_id,
                        lease_token=lease.lease_token,
                        response_status=201,
                        response_body=body,
                    )
                    return body
            except OperationalError as exc:
                if (
                    _is_transient_pg_error(exc)
                    and attempt < MAX_SERIALIZATION_RETRIES - 1
                ):
                    time.sleep(0.02 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("Exceeded retry limit creating diagnosis.")

    try:
        payload = _attempt()
    except PermissionDenied:
        if denial_sink:
            record_audit_event(**denial_sink)
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="PERMISSION_DENIED",
        )
        raise
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return 201, payload


def _note_queryset():
    from .models import ClinicalNote, ClinicalNoteVersion

    return ClinicalNote.objects.select_related(
        "created_by", "finalized_by"
    ).prefetch_related(
        Prefetch(
            "versions",
            queryset=ClinicalNoteVersion.objects.select_related(
                "author", "supersedes_version"
            ).order_by("version_number", "recorded_at", "id"),
        )
    )


def list_encounter_clinical_notes(request, encounter_id_raw: str):
    encounter, actor_ctx = _get_authorized_emr_encounter_for_read(
        request,
        encounter_id_raw,
        required_permissions=EMR_NOTE_VIEW_PERMS,
        break_glass_categories=("encounters",),
    )
    record_audit_event(
        request=request,
        actor_user=actor_ctx.user,
        actor_role_code=actor_ctx.role_code,
        action="emr.clinical_note.viewed",
        module_code="FR-EMR",
        resource_type="Encounter",
        resource_id=encounter.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={"encounter_id": str(encounter.id)},
    )
    return (
        _note_queryset().filter(encounter_id=encounter.id).order_by("-created_at", "id")
    )


def create_encounter_clinical_note(
    request,
    encounter_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    from .models import (
        ClinicalNote,
        ClinicalNoteVersion,
        NoteStatus,
        NoteVersionApprovalStatus,
    )
    from .serializers import ClinicalNoteSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    enc_uuid = _parse_uuid_or_404(encounter_id_raw, "Encounter")
    supplied_pat_id = validated_data.get("patient_id")

    def _pre_check():
        doctor_ctx = resolve_active_r03_doctor_context(
            request=request,
            required_permissions=EMR_NOTE_CREATE_PERMS,
            target_resource_id=enc_uuid,
            audit_module_code="FR-EMR",
            audit_resource_type="Encounter",
        )
        enc_preview = (
            Encounter.objects.select_related(
                "patient", "department", "doctor", "doctor__user"
            )
            .filter(id=enc_uuid)
            .first()
        )
        if enc_preview is not None:
            authorize_doctor_encounter_access(
                enc_preview,
                request=request,
                doctor_ctx=doctor_ctx,
                required_permissions=EMR_NOTE_CREATE_PERMS,
                audit_module_code="FR-EMR",
            )

    _pre_check()

    hash_payload = {
        "encounter_id": str(enc_uuid),
        "patient_id": str(supplied_pat_id) if supplied_pat_id else None,
        "note_type": validated_data["note_type"],
        "note_status": validated_data["note_status"],
        "content": validated_data["content"],
    }
    lease = acquire_idempotency_lease(
        scope=f"FR-EMR:create_note:{enc_uuid}",
        actor_user=request.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(hash_payload),
        pre_replay_check=_pre_check,
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    denial_sink: dict[str, Any] = {}

    def _attempt() -> dict[str, Any]:
        for attempt in range(MAX_SERIALIZATION_RETRIES):
            try:
                with transaction.atomic():
                    encounter = (
                        Encounter.objects.select_for_update(of=("self",))
                        .select_related(
                            "patient", "department", "doctor", "doctor__user"
                        )
                        .filter(id=enc_uuid)
                        .first()
                    )
                    if encounter is None:
                        raise NextCareApiError(
                            code="RESOURCE_NOT_FOUND",
                            message="Encounter was not found.",
                            status_code=404,
                        )
                    doctor_ctx = authorize_doctor_encounter_access(
                        encounter,
                        request=request,
                        required_permissions=EMR_NOTE_CREATE_PERMS,
                        audit_module_code="FR-EMR",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                    _validate_emr_write_context(
                        patient=encounter.patient,
                        encounter=encounter,
                        supplied_patient_id=supplied_pat_id,
                        allow_completed_encounter=False,
                    )

                    now = timezone.now()
                    target_status = validated_data["note_status"]
                    is_final = target_status == NoteStatus.FINAL

                    note = ClinicalNote.objects.create(
                        encounter=encounter,
                        patient=encounter.patient,
                        note_type=validated_data["note_type"],
                        note_status=target_status,
                        current_version=1,
                        created_by=doctor_ctx.user,
                        finalized_by=doctor_ctx.user if is_final else None,
                        finalized_at=now if is_final else None,
                        version=1,
                    )
                    ClinicalNoteVersion.objects.create(
                        clinical_note=note,
                        version_number=1,
                        content=validated_data["content"],
                        amendment_reason=None,
                        author=doctor_ctx.user,
                        recorded_at=now,
                        supersedes_version=None,
                        approval_status=(
                            NoteVersionApprovalStatus.FINAL
                            if is_final
                            else NoteVersionApprovalStatus.DRAFT
                        ),
                    )
                    note = _note_queryset().get(id=note.id)
                    body = ClinicalNoteSerializer(note).data

                    record_audit_event(
                        request=request,
                        actor_user=doctor_ctx.user,
                        actor_role_code=doctor_ctx.role_code,
                        action=(
                            "emr.clinical_note.finalized"
                            if is_final
                            else "emr.clinical_note.created"
                        ),
                        module_code="FR-EMR",
                        resource_type="ClinicalNote",
                        resource_id=note.id,
                        outcome=AuditOutcome.SUCCESS,
                        after_snapshot={
                            "encounter_id": str(note.encounter_id),
                            "patient_id": str(note.patient_id),
                            "note_type": note.note_type,
                            "note_status": note.note_status,
                            "current_version": note.current_version,
                        },
                    )
                    envelope = _build_emr_realtime_envelope(
                        event_type="emr.clinical_note.recorded",
                        resource_type="clinical_note",
                        resource_id=note.id,
                        version=note.version,
                        department_id=encounter.department_id,
                        status_value=note.note_status,
                        occurred_at=now,
                        correlation_id=corr_id,
                    )
                    transaction.on_commit(
                        lambda ev=envelope: _safe_emit_emr_realtime(ev)
                    )
                    complete_idempotency_lease(
                        lease_id=lease.lease_id,
                        lease_token=lease.lease_token,
                        response_status=201,
                        response_body=body,
                    )
                    return body
            except OperationalError as exc:
                if (
                    _is_transient_pg_error(exc)
                    and attempt < MAX_SERIALIZATION_RETRIES - 1
                ):
                    time.sleep(0.02 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("Exceeded retry limit creating clinical note.")

    try:
        payload = _attempt()
    except PermissionDenied:
        if denial_sink:
            record_audit_event(**denial_sink)
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="PERMISSION_DENIED",
        )
        raise
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return 201, payload


def amend_clinical_note(
    request,
    note_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    """Append an immutable ClinicalNoteVersion preserving all prior finalized versions."""
    from .models import (
        ClinicalNote,
        ClinicalNoteVersion,
        NoteStatus,
        NoteVersionApprovalStatus,
    )
    from .serializers import ClinicalNoteSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    note_uuid = _parse_uuid_or_404(note_id_raw, "ClinicalNote")

    def _pre_check():
        doctor_ctx = resolve_active_r03_doctor_context(
            request=request,
            required_permissions=EMR_NOTE_AMEND_PERMS,
            target_resource_id=note_uuid,
            audit_module_code="FR-EMR",
            audit_resource_type="ClinicalNote",
        )
        preview = (
            ClinicalNote.objects.select_related(
                "encounter",
                "encounter__doctor",
                "encounter__doctor__user",
                "encounter__department",
            )
            .filter(id=note_uuid)
            .first()
        )
        if preview is not None:
            authorize_doctor_encounter_access(
                preview.encounter,
                request=request,
                doctor_ctx=doctor_ctx,
                required_permissions=EMR_NOTE_AMEND_PERMS,
                audit_module_code="FR-EMR",
            )

    _pre_check()

    hash_payload = {
        "note_id": str(note_uuid),
        "content": validated_data["content"],
        "amendment_reason": validated_data["amendment_reason"],
        "expected_version": validated_data.get("expected_version"),
    }
    lease = acquire_idempotency_lease(
        scope=f"FR-EMR:amend_note:{note_uuid}",
        actor_user=request.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(hash_payload),
        pre_replay_check=_pre_check,
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    denial_sink: dict[str, Any] = {}

    def _attempt() -> dict[str, Any]:
        for attempt in range(MAX_SERIALIZATION_RETRIES):
            try:
                with transaction.atomic():
                    note_head = (
                        ClinicalNote.objects.filter(id=note_uuid)
                        .values("id", "encounter_id")
                        .first()
                    )
                    if note_head is None:
                        raise NextCareApiError(
                            code="RESOURCE_NOT_FOUND",
                            message="Clinical note was not found.",
                            status_code=404,
                        )
                    # Canonical lock order: Encounter -> ClinicalNote -> ClinicalNoteVersion
                    encounter = (
                        Encounter.objects.select_for_update(of=("self",))
                        .select_related(
                            "patient", "department", "doctor", "doctor__user"
                        )
                        .get(id=note_head["encounter_id"])
                    )
                    note = (
                        ClinicalNote.objects.select_for_update(of=("self",))
                        .filter(id=note_uuid)
                        .first()
                    )
                    if note is None:
                        raise NextCareApiError(
                            code="RESOURCE_NOT_FOUND",
                            message="Clinical note was not found.",
                            status_code=404,
                        )

                    doctor_ctx = authorize_doctor_encounter_access(
                        encounter,
                        request=request,
                        required_permissions=EMR_NOTE_AMEND_PERMS,
                        audit_module_code="FR-EMR",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                    _validate_emr_write_context(
                        patient=encounter.patient,
                        encounter=encounter,
                        allow_completed_encounter=True,
                    )

                    if note.note_status not in (NoteStatus.FINAL, NoteStatus.AMENDED):
                        raise NextCareApiError(
                            code="INVALID_NOTE_TRANSITION",
                            message=f"Only finalized clinical notes may be amended (current status '{note.note_status}').",
                            status_code=409,
                            details={"note_status": note.note_status},
                        )

                    expected_version = validated_data.get("expected_version")
                    if (
                        expected_version is not None
                        and note.version != expected_version
                    ):
                        raise NextCareApiError(
                            code="VERSION_CONFLICT",
                            message="Clinical note was modified concurrently.",
                            status_code=409,
                        )

                    prior_version = (
                        ClinicalNoteVersion.objects.select_for_update(of=("self",))
                        .filter(clinical_note=note, version_number=note.current_version)
                        .first()
                    )
                    if prior_version is None:
                        raise NextCareApiError(
                            code="INVALID_NOTE_STATE",
                            message="Current clinical note version snapshot could not be resolved.",
                            status_code=409,
                        )

                    now = timezone.now()
                    next_ver_num = note.current_version + 1
                    try:
                        with transaction.atomic():
                            new_ver = ClinicalNoteVersion.objects.create(
                                clinical_note=note,
                                version_number=next_ver_num,
                                content=validated_data["content"],
                                amendment_reason=validated_data["amendment_reason"],
                                author=doctor_ctx.user,
                                recorded_at=now,
                                supersedes_version=prior_version,
                                approval_status=NoteVersionApprovalStatus.FINAL,
                            )
                    except IntegrityError as exc:
                        raise NextCareApiError(
                            code="VERSION_CONFLICT",
                            message="Clinical note version was amended concurrently.",
                            status_code=409,
                        ) from exc

                    before_status = note.note_status
                    before_ver_num = note.current_version
                    note.current_version = next_ver_num
                    note.note_status = NoteStatus.AMENDED
                    note.version += 1
                    note.save(
                        update_fields=[
                            "current_version",
                            "note_status",
                            "version",
                            "updated_at",
                        ]
                    )

                    note = _note_queryset().get(id=note.id)
                    body = ClinicalNoteSerializer(note).data

                    record_audit_event(
                        request=request,
                        actor_user=doctor_ctx.user,
                        actor_role_code=doctor_ctx.role_code,
                        action="emr.clinical_note.amended",
                        module_code="FR-EMR",
                        resource_type="ClinicalNote",
                        resource_id=note.id,
                        outcome=AuditOutcome.SUCCESS,
                        reason=validated_data["amendment_reason"],
                        before_snapshot={
                            "note_status": before_status,
                            "current_version": before_ver_num,
                        },
                        after_snapshot={
                            "note_status": note.note_status,
                            "current_version": note.current_version,
                            "new_version_id": str(new_ver.id),
                            "supersedes_version_id": str(prior_version.id),
                        },
                    )
                    envelope = _build_emr_realtime_envelope(
                        event_type="emr.clinical_note.amended",
                        resource_type="clinical_note",
                        resource_id=note.id,
                        version=note.version,
                        department_id=encounter.department_id,
                        status_value=note.note_status,
                        occurred_at=now,
                        correlation_id=corr_id,
                    )
                    transaction.on_commit(
                        lambda ev=envelope: _safe_emit_emr_realtime(ev)
                    )
                    complete_idempotency_lease(
                        lease_id=lease.lease_id,
                        lease_token=lease.lease_token,
                        response_status=200,
                        response_body=body,
                    )
                    return body
            except OperationalError as exc:
                if (
                    _is_transient_pg_error(exc)
                    and attempt < MAX_SERIALIZATION_RETRIES - 1
                ):
                    time.sleep(0.02 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("Exceeded retry limit amending clinical note.")

    try:
        payload = _attempt()
    except PermissionDenied:
        if denial_sink:
            record_audit_event(**denial_sink)
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="PERMISSION_DENIED",
        )
        raise
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return 200, payload


def finalize_encounter_draft_notes(
    *,
    encounter: Encounter,
    actor_user,
    actor_role_code: str = "R-03",
    now: datetime | None = None,
    request=None,
    correlation_id: uuid.UUID | None = None,
) -> list[Any]:
    """Promote all draft ClinicalNotes on an Encounter to finalized status on consultation completion."""
    from .models import (
        ClinicalNote,
        ClinicalNoteVersion,
        NoteStatus,
        NoteVersionApprovalStatus,
    )

    ts = now or timezone.now()
    corr_id = correlation_id or getattr(request, "request_id", None) or uuid.uuid4()
    draft_notes = list(
        ClinicalNote.objects.select_for_update(of=("self",))
        .filter(encounter_id=encounter.id, note_status=NoteStatus.DRAFT)
        .order_by("created_at", "id")
    )
    if not draft_notes:
        return []

    finalized: list[ClinicalNote] = []
    for note in draft_notes:
        draft_versions = list(
            ClinicalNoteVersion.objects.select_for_update(of=("self",))
            .filter(
                clinical_note_id=note.id,
                approval_status=NoteVersionApprovalStatus.DRAFT,
            )
            .order_by("version_number", "id")
        )
        for ver in draft_versions:
            ver.approval_status = NoteVersionApprovalStatus.FINAL
            ver.save(update_fields=["approval_status"])

        before_status = note.note_status
        before_version = note.version
        note.note_status = NoteStatus.FINAL
        note.finalized_by = actor_user
        note.finalized_at = note.finalized_at or ts
        note.version += 1
        note.save(
            update_fields=[
                "note_status",
                "finalized_by",
                "finalized_at",
                "version",
                "updated_at",
            ]
        )
        finalized.append(note)

        record_audit_event(
            request=request,
            actor_user=actor_user,
            actor_role_code=actor_role_code,
            action="emr.clinical_note.finalized",
            module_code="FR-EMR",
            resource_type="ClinicalNote",
            resource_id=note.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot={
                "note_status": before_status,
                "version": before_version,
            },
            after_snapshot={
                "encounter_id": str(encounter.id),
                "patient_id": str(note.patient_id),
                "note_type": note.note_type,
                "note_status": note.note_status,
                "current_version": note.current_version,
                "version": note.version,
                "finalized_on_consultation_completion": True,
            },
        )
        envelope = _build_emr_realtime_envelope(
            event_type="emr.clinical_note.recorded",
            resource_type="clinical_note",
            resource_id=note.id,
            version=note.version,
            department_id=encounter.department_id,
            status_value=note.note_status,
            occurred_at=ts,
            correlation_id=corr_id,
        )
        transaction.on_commit(lambda ev=envelope: _safe_emit_emr_realtime(ev))

    return finalized


def finalize_clinical_note(
    request,
    note_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    """Finalize a draft ClinicalNote cleanly with audit and idempotency without closing Encounter."""
    from .models import (
        ClinicalNote,
        ClinicalNoteVersion,
        NoteStatus,
        NoteVersionApprovalStatus,
    )
    from .serializers import ClinicalNoteSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    note_uuid = _parse_uuid_or_404(note_id_raw, "ClinicalNote")

    def _pre_check():
        doctor_ctx = resolve_active_r03_doctor_context(
            request=request,
            required_permissions=EMR_NOTE_AMEND_PERMS,
            target_resource_id=note_uuid,
            audit_module_code="FR-EMR",
            audit_resource_type="ClinicalNote",
        )
        preview = (
            ClinicalNote.objects.select_related(
                "encounter",
                "encounter__doctor",
                "encounter__doctor__user",
                "encounter__department",
            )
            .filter(id=note_uuid)
            .first()
        )
        if preview is not None:
            authorize_doctor_encounter_access(
                preview.encounter,
                request=request,
                doctor_ctx=doctor_ctx,
                required_permissions=EMR_NOTE_AMEND_PERMS,
                audit_module_code="FR-EMR",
            )

    _pre_check()

    lease = acquire_idempotency_lease(
        scope=f"FR-EMR:finalize_note:{note_uuid}",
        actor_user=request.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "note_id": str(note_uuid),
                "expected_version": validated_data.get("expected_version"),
            }
        ),
        pre_replay_check=_pre_check,
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    denial_sink: dict[str, Any] = {}

    def _attempt() -> dict[str, Any]:
        for attempt in range(MAX_SERIALIZATION_RETRIES):
            try:
                with transaction.atomic():
                    note_head = (
                        ClinicalNote.objects.filter(id=note_uuid)
                        .values("id", "encounter_id")
                        .first()
                    )
                    if note_head is None:
                        raise NextCareApiError(
                            code="RESOURCE_NOT_FOUND",
                            message="Clinical note was not found.",
                            status_code=404,
                        )
                    encounter = (
                        Encounter.objects.select_for_update(of=("self",))
                        .select_related("patient", "department", "doctor", "doctor__user")
                        .get(id=note_head["encounter_id"])
                    )
                    note = (
                        ClinicalNote.objects.select_for_update(of=("self",))
                        .filter(id=note_uuid)
                        .first()
                    )
                    if note is None:
                        raise NextCareApiError(
                            code="RESOURCE_NOT_FOUND",
                            message="Clinical note was not found.",
                            status_code=404,
                        )
                    doctor_ctx = authorize_doctor_encounter_access(
                        encounter,
                        request=request,
                        required_permissions=EMR_NOTE_AMEND_PERMS,
                        audit_module_code="FR-EMR",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                    _validate_emr_write_context(
                        patient=encounter.patient,
                        encounter=encounter,
                        allow_completed_encounter=False,
                    )
                    if note.note_status != NoteStatus.DRAFT:
                        raise NextCareApiError(
                            code="INVALID_NOTE_TRANSITION",
                            message=f"Only draft clinical notes may be finalized (current status '{note.note_status}').",
                            status_code=409,
                            details={"note_status": note.note_status},
                        )
                    expected_version = validated_data.get("expected_version")
                    if expected_version is not None and note.version != expected_version:
                        raise NextCareApiError(
                            code="VERSION_CONFLICT",
                            message="Clinical note was modified concurrently.",
                            status_code=409,
                        )

                    now = timezone.now()
                    draft_versions = list(
                        ClinicalNoteVersion.objects.select_for_update(of=("self",))
                        .filter(
                            clinical_note_id=note.id,
                            approval_status=NoteVersionApprovalStatus.DRAFT,
                        )
                        .order_by("version_number", "id")
                    )
                    for ver in draft_versions:
                        ver.approval_status = NoteVersionApprovalStatus.FINAL
                        ver.save(update_fields=["approval_status"])

                    before_status = note.note_status
                    before_version = note.version
                    note.note_status = NoteStatus.FINAL
                    note.finalized_by = doctor_ctx.user
                    note.finalized_at = note.finalized_at or now
                    note.version += 1
                    note.save(
                        update_fields=[
                            "note_status",
                            "finalized_by",
                            "finalized_at",
                            "version",
                            "updated_at",
                        ]
                    )
                    note = _note_queryset().get(id=note.id)
                    body = ClinicalNoteSerializer(note).data

                    record_audit_event(
                        request=request,
                        actor_user=doctor_ctx.user,
                        actor_role_code=doctor_ctx.role_code,
                        action="emr.clinical_note.finalized",
                        module_code="FR-EMR",
                        resource_type="ClinicalNote",
                        resource_id=note.id,
                        outcome=AuditOutcome.SUCCESS,
                        before_snapshot={"note_status": before_status, "version": before_version},
                        after_snapshot={
                            "note_status": note.note_status,
                            "version": note.version,
                            "current_version": note.current_version,
                        },
                    )
                    envelope = _build_emr_realtime_envelope(
                        event_type="emr.clinical_note.recorded",
                        resource_type="clinical_note",
                        resource_id=note.id,
                        version=note.version,
                        department_id=encounter.department_id,
                        status_value=note.note_status,
                        occurred_at=now,
                        correlation_id=corr_id,
                    )
                    transaction.on_commit(
                        lambda ev=envelope: _safe_emit_emr_realtime(ev)
                    )
                    complete_idempotency_lease(
                        lease_id=lease.lease_id,
                        lease_token=lease.lease_token,
                        response_status=200,
                        response_body=body,
                    )
                    return body
            except OperationalError as exc:
                if _is_transient_pg_error(exc) and attempt < MAX_SERIALIZATION_RETRIES - 1:
                    time.sleep(0.02 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("Exceeded retry limit finalizing clinical note.")

    try:
        payload = _attempt()
    except PermissionDenied:
        if denial_sink:
            record_audit_event(**denial_sink)
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="PERMISSION_DENIED",
        )
        raise
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return 200, payload


def _read_canonical_nursing_integration(
    request, *, patient: Patient, encounter_ids: list[uuid.UUID]
) -> dict[str, Any]:
    """Read completed nursing assessments via canonical apps.nursing service if installed."""
    if not django_apps.is_installed("apps.nursing"):
        return {
            "integration_status": "pending_integration",
            "dependency": "PR #19 (apps.nursing) pending merge and shared registration.",
            "items": [],
        }
    try:
        nursing_services = importlib.import_module("apps.nursing.services")
        nursing_serializers = importlib.import_module("apps.nursing.serializers")
        list_fn = getattr(nursing_services, "list_nursing_assessments_queryset", None)
        ser_cls = getattr(nursing_serializers, "NursingAssessmentSerializer", None)
        if not callable(list_fn) or ser_cls is None:
            return {
                "integration_status": "pending_integration",
                "dependency": "Canonical apps.nursing read contract unavailable.",
                "items": [],
            }
        qs = list_fn(request).filter(patient_id=patient.id)
        qs = qs.filter(encounter_id__in=encounter_ids) if encounter_ids else qs.none()
        return {
            "integration_status": "integrated",
            "dependency": None,
            "items": ser_cls(list(qs[:50]), many=True).data,
        }
    except PermissionDenied:
        return {
            "integration_status": "permission_restricted",
            "dependency": "FR-NUR:assessment:view permission not granted for caller.",
            "items": [],
        }


def _read_canonical_prescription_integration(
    request, *, patient: Patient, encounter_ids: list[uuid.UUID]
) -> dict[str, Any]:
    """Read prescriptions via canonical apps.prescriptions service if installed."""
    if not django_apps.is_installed("apps.prescriptions"):
        return {
            "integration_status": "pending_integration",
            "dependency": (
                "PR #20 (apps.prescriptions) merged on integration/sprint-01 @333e347; "
                "pending branch integration and shared registration."
            ),
            "items": [],
        }
    try:
        rx_services = importlib.import_module("apps.prescriptions.services")
        rx_serializers = importlib.import_module("apps.prescriptions.serializers")
        list_fn = getattr(rx_services, "list_prescriptions_queryset", None)
        ser_cls = getattr(rx_serializers, "PrescriptionSerializer", None)
        if not callable(list_fn) or ser_cls is None:
            return {
                "integration_status": "pending_integration",
                "dependency": "Canonical apps.prescriptions read contract unavailable.",
                "items": [],
            }
        qs = list_fn(request).filter(patient_id=patient.id)
        qs = qs.filter(encounter_id__in=encounter_ids) if encounter_ids else qs.none()
        return {
            "integration_status": "integrated",
            "dependency": None,
            "items": ser_cls(list(qs[:50]), many=True).data,
        }
    except PermissionDenied:
        return {
            "integration_status": "permission_restricted",
            "dependency": "FR-RX:prescription:view permission not granted for caller.",
            "items": [],
        }


def released_radiology_versions(*, patient, encounter_ids):
    from apps.radiology.models import ImagingReportStatus, ImagingReportVersion

    return ImagingReportVersion.objects.filter(
        report__hospital_id=patient.hospital_id,
        report__order__hospital_id=patient.hospital_id,
        report__order__patient_id=patient.id,
        report__order__encounter_id__in=encounter_ids,
        status__in=[ImagingReportStatus.RELEASED, ImagingReportStatus.SUPERSEDED],
        released_at__isnull=False,
        approved_at__isnull=False,
        approved_by__isnull=False,
    )


def _read_released_radiology_integration(
    *, patient: Patient, encounter_ids: list[uuid.UUID]
) -> dict[str, Any]:
    """Read the released FR-RAD source-of-truth without creating an EMR projection."""
    if not encounter_ids:
        return {"integration_status": "integrated", "dependency": None, "items": []}
    versions = (
        released_radiology_versions(patient=patient, encounter_ids=encounter_ids)
        .order_by("report_id", "-version")
        .distinct("report_id")
        .select_related("report__order__procedure__modality", "approved_by")
    )
    items = []
    for version in sorted(versions, key=lambda row: row.released_at, reverse=True):
        report = version.report
        items.append(
            {
                "report_id": str(report.id),
                "report_number": report.report_number,
                "encounter_id": str(report.order.encounter_id),
                "order_number": report.order.order_number,
                "procedure": report.order.procedure.name,
                "modality": report.order.procedure.modality.name,
                "findings": version.findings,
                "impression": version.impression,
                "recommendations": version.recommendations,
                "version": version.version,
                "radiologist": version.approved_by.full_name,
                "released_at": version.released_at,
                "completed_at": report.order.completed_at,
            }
        )
    return {"integration_status": "integrated", "dependency": None, "items": items}


def _read_released_laboratory_integration(*, patient: Patient, encounter_ids) -> dict[str, Any]:
    """Read released laboratory data directly from FR-LAB without copying it into EMR."""
    try:
        from apps.laboratory.models import LabReport, LabReportStatus
    except ImportError:
        return {
            "integration_status": "pending_integration",
            "dependency": "Canonical apps.laboratory read contract unavailable.",
            "items": [],
        }

    reports = (
        LabReport.objects.select_related("order")
        .prefetch_related("versions")
        .filter(
            order__patient_id=patient.id,
            hospital_id=patient.hospital_id,
            order__hospital_id=patient.hospital_id,
            order__encounter_id__in=encounter_ids,
            released_at__isnull=False,
            status__in=(LabReportStatus.RELEASED, LabReportStatus.CORRECTED),
            versions__status=LabReportStatus.RELEASED,
            versions__released_at__isnull=False,
        )
        .distinct()
        .order_by("-released_at", "-created_at")[:50]
    )
    items = []
    for report in reports:
        versions = [
            version
            for version in report.versions.all()
            if version.status == LabReportStatus.RELEASED and version.released_at is not None
        ]
        version = max(versions, key=lambda candidate: candidate.version, default=None)
        if version is None:
            continue
        items.append(
            {
                "id": report.id,
                "report_number": report.report_number,
                "order_number": report.order.order_number,
                "encounter_id": report.order.encounter_id,
                "status": report.status,
                "released_at": report.released_at,
                "results": (version.snapshot or {}).get("results", []),
            }
        )
    return {"integration_status": "integrated", "dependency": None, "items": items}


def build_patient_timeline_response_data(
    request,
    *,
    patient: Patient,
    doctor_ctx: AuthorizedDoctorContext | AuthorizedNursingContext,
    page_encounters: list[Encounter],
) -> dict[str, Any]:
    """Assemble strictly authorized longitudinal timeline payload for paginated Encounters."""
    from .models import AllergyStatus, ClinicalDiagnosis, PatientAllergy

    enc_ids = [e.id for e in page_encounters]

    allergies = list(
        PatientAllergy.objects.select_related("recorded_by", "verified_by")
        .filter(patient_id=patient.id)
        .order_by("-created_at", "id")
    )
    has_active_allergies = any(a.status == AllergyStatus.ACTIVE for a in allergies)

    diagnoses_by_enc: dict[uuid.UUID, list[Any]] = {}
    notes_by_enc: dict[uuid.UUID, list[Any]] = {}
    if enc_ids:
        for diag in (
            ClinicalDiagnosis.objects.select_related("recorded_by")
            .filter(encounter_id__in=enc_ids)
            .order_by("-is_primary", "-recorded_at", "id")
        ):
            diagnoses_by_enc.setdefault(diag.encounter_id, []).append(diag)

        for note in (
            _note_queryset()
            .filter(encounter_id__in=enc_ids)
            .order_by("-created_at", "id")
        ):
            notes_by_enc.setdefault(note.encounter_id, []).append(note)

    serialized_encounters = []
    for enc in page_encounters:
        serialized_encounters.append(
            {
                "id": enc.id,
                "encounter_number": enc.encounter_number,
                "patient_id": enc.patient_id,
                "uhid": enc.patient.uhid,
                "patient_name": enc.patient.full_name,
                "doctor_id": enc.doctor_id,
                "doctor_name": enc.doctor.display_name if enc.doctor_id else None,
                "department_id": enc.department_id,
                "department_code": enc.department.code,
                "department_name": enc.department.name,
                "consultation_service_code": enc.consultation_service_code,
                "consultation_service_name": enc.consultation_service_name,
                "consultation_service_snapshot_status": (
                    enc.consultation_service_snapshot_status
                ),
                "visit_type": enc.visit_type,
                "status": enc.status,
                "reason": enc.reason,
                "follow_up": enc.follow_up,
                "started_at": enc.started_at,
                "completed_at": enc.completed_at,
                "created_at": enc.created_at,
                "diagnoses": diagnoses_by_enc.get(enc.id, []),
                "clinical_notes": notes_by_enc.get(enc.id, []),
            }
        )

    record_audit_event(
        request=request,
        actor_user=doctor_ctx.user,
        actor_role_code=doctor_ctx.role_code,
        action="emr.patient_timeline.viewed",
        module_code="FR-EMR",
        resource_type="Patient",
        resource_id=patient.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={
            "patient_id": str(patient.id),
            "encounter_count": len(serialized_encounters),
        },
    )

    return {
        "patient_id": patient.id,
        "uhid": patient.uhid,
        "patient_name": patient.full_name,
        "identity_status": patient.identity_status,
        "has_active_allergies": has_active_allergies,
        "allergies": allergies,
        "encounters": serialized_encounters,
        "nursing_integration": _read_canonical_nursing_integration(
            request, patient=patient, encounter_ids=enc_ids
        ),
        "prescription_integration": _read_canonical_prescription_integration(
            request, patient=patient, encounter_ids=enc_ids
        ),
        "radiology_integration": _read_released_radiology_integration(
            patient=patient, encounter_ids=enc_ids
        ),
        "laboratory_integration": _read_released_laboratory_integration(
            patient=patient, encounter_ids=enc_ids
        ),
        **_read_opd_clinical_documents_integration(
            patient=patient, encounter_ids=enc_ids
        ),
    }


def _read_opd_clinical_documents_integration(
    *, patient: Patient, encounter_ids: list[uuid.UUID]
) -> dict[str, Any]:
    """Read follow-up plans, referrals, admission advice, and certificates from canonical apps.opd."""
    try:
        from apps.opd.models import (
            OpdAdmissionRecommendation,
            OpdFollowUpPlan,
            OpdMedicalCertificate,
            OpdReferral,
        )
    except ImportError:
        return {
            "opd_documents_integration": {
                "integration_status": "pending_integration",
                "dependency": "Canonical apps.opd clinical document contract unavailable.",
                "items": [],
            },
            "follow_up_history": [],
            "referrals": [],
            "admission_recommendations": [],
            "medical_certificates": [],
        }

    if not encounter_ids:
        return {
            "opd_documents_integration": {
                "integration_status": "integrated",
                "dependency": None,
                "items": [],
            },
            "follow_up_history": [],
            "referrals": [],
            "admission_recommendations": [],
            "medical_certificates": [],
        }

    follow_ups = [
        {
            "id": str(f.id),
            "encounter_id": str(f.encounter_id),
            "encounter_number": f.encounter.encounter_number,
            "follow_up_date": f.follow_up_date.isoformat(),
            "follow_up_department_name": (
                f.follow_up_department.name if f.follow_up_department_id else None
            ),
            "instructions": f.instructions,
            "warning_signs": f.warning_signs,
            "status": f.status,
            "updated_at": f.updated_at.isoformat(),
        }
        for f in OpdFollowUpPlan.objects.select_related(
            "encounter", "follow_up_department"
        )
        .filter(patient_id=patient.id, encounter_id__in=encounter_ids)
        .order_by("-follow_up_date", "-updated_at")[:50]
    ]

    referrals = [
        {
            "id": str(r.id),
            "referral_number": r.referral_number,
            "encounter_id": str(r.encounter_id),
            "encounter_number": r.encounter.encounter_number,
            "referral_type": r.referral_type,
            "target_department_name": (
                r.target_department.name if r.target_department_id else None
            ),
            "target_doctor_name": (
                r.target_doctor.display_name if r.target_doctor_id else None
            ),
            "external_specialist_name": r.external_specialist_name,
            "external_facility_name": r.external_facility_name,
            "urgency": r.urgency,
            "reason": r.reason,
            "status": r.status,
            "created_at": r.created_at.isoformat(),
        }
        for r in OpdReferral.objects.select_related(
            "encounter", "target_department", "target_doctor", "target_doctor__user"
        )
        .filter(patient_id=patient.id, encounter_id__in=encounter_ids)
        .order_by("-created_at")[:50]
    ]

    admissions = [
        {
            "id": str(a.id),
            "recommendation_number": a.recommendation_number,
            "encounter_id": str(a.encounter_id),
            "encounter_number": a.encounter.encounter_number,
            "recommended_department_name": a.recommended_department.name,
            "admission_type": a.admission_type,
            "preferred_ward_type": a.preferred_ward_type,
            "provisional_diagnosis": a.provisional_diagnosis,
            "status": a.status,
            "created_at": a.created_at.isoformat(),
        }
        for a in OpdAdmissionRecommendation.objects.select_related(
            "encounter", "recommended_department"
        )
        .filter(patient_id=patient.id, encounter_id__in=encounter_ids)
        .order_by("-created_at")[:25]
    ]

    certificates = [
        {
            "id": str(c.id),
            "certificate_number": c.certificate_number,
            "encounter_id": str(c.encounter_id),
            "encounter_number": c.encounter.encounter_number,
            "certificate_type": c.certificate_type,
            "valid_from": c.valid_from.isoformat(),
            "valid_to": c.valid_to.isoformat() if c.valid_to else None,
            "status": c.status,
            "issued_at": c.issued_at.isoformat(),
        }
        for c in OpdMedicalCertificate.objects.select_related("encounter")
        .filter(patient_id=patient.id, encounter_id__in=encounter_ids)
        .order_by("-issued_at")[:50]
    ]

    return {
        "opd_documents_integration": {
            "integration_status": "integrated",
            "dependency": "Inpatient IPD/BED admission consumption deferred until FR-IPD/FR-BED implementation.",
            "items": [
                {"category": "follow_up", **item} for item in follow_ups
            ],
        },
        "follow_up_history": follow_ups,
        "referrals": referrals,
        "admission_recommendations": admissions,
        "medical_certificates": certificates,
    }


def get_authorized_encounter_for_discharge_pdf(
    request, encounter_id_raw: str
) -> Encounter:
    """Authorize R-03 or department-scoped R-04 read access for Discharge / Clinical Summary PDF."""
    encounter, actor_ctx = _get_authorized_emr_encounter_for_read(
        request,
        encounter_id_raw,
        required_permissions=EMR_NOTE_VIEW_PERMS,
        break_glass_categories=("encounters", "documents"),
    )
    loaded = (
        Encounter.objects.select_related(
            "patient",
            "patient__hospital",
            "department",
            "doctor",
            "doctor__user",
            "follow_up_plan",
            "follow_up_plan__follow_up_department",
        )
        .get(id=encounter.id)
    )
    record_audit_event(
        request=request,
        actor_user=actor_ctx.user,
        actor_role_code=actor_ctx.role_code,
        action="emr.discharge_summary_pdf.downloaded",
        module_code="FR-EMR",
        resource_type="Encounter",
        resource_id=loaded.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={
            "encounter_number": loaded.encounter_number,
            "patient_id": str(loaded.patient_id),
        },
    )
    return loaded


def get_authorized_patient_clinical_record_pdf_data(
    request, patient_id_raw: str
) -> tuple[Patient, dict[str, Any]]:
    """Authorize R-03 or scoped R-04 read access and build longitudinal Clinical Record PDF payload."""
    patient, actor_ctx, enc_qs = prepare_patient_timeline_queryset(
        request, patient_id_raw
    )
    loaded_patient = Patient.objects.select_related("hospital").get(id=patient.id)
    encounters = list(enc_qs[:50])
    timeline = build_patient_timeline_response_data(
        request,
        patient=loaded_patient,
        doctor_ctx=actor_ctx,
        page_encounters=encounters,
    )
    record_audit_event(
        request=request,
        actor_user=actor_ctx.user,
        actor_role_code=actor_ctx.role_code,
        action="emr.clinical_record_pdf.downloaded",
        module_code="FR-EMR",
        resource_type="Patient",
        resource_id=loaded_patient.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={"uhid": loaded_patient.uhid, "encounter_count": len(encounters)},
    )
    return loaded_patient, timeline


def prepare_patient_timeline_queryset(
    request, patient_id_raw: str, *, break_glass_categories: tuple[str, ...] | None = None
):
    """Authorize doctor or scoped nurse and return ordered Encounter queryset for timeline."""
    patient, actor_ctx = _authorize_emr_viewer_for_patient(
        patient_id_raw=patient_id_raw,
        required_permissions=EMR_TIMELINE_VIEW_PERMS,
        request=request,
        break_glass_categories=break_glass_categories or (
            "demographics", "encounters", "allergies", "medications",
            "diagnoses", "observations", "results", "documents",
        ),
    )
    if isinstance(actor_ctx, AuthorizedNursingContext):
        qs = (
            Encounter.objects.select_related(
                "patient", "department", "doctor", "doctor__user"
            )
            .filter(patient_id=patient.id, department_id=actor_ctx.department_id)
            .order_by("-created_at", "-encounter_number", "id")
        )
    else:
        qs = (
            filter_encounters_for_doctor(
                request=request,
                required_permissions=EMR_TIMELINE_VIEW_PERMS,
            )
            .filter(patient_id=patient.id)
            .order_by("-created_at", "-encounter_number", "id")
        )
    return patient, actor_ctx, qs
