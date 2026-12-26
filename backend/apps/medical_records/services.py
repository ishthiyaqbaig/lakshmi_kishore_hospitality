import hashlib
import logging
import os
import re
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

from django.apps import apps as django_apps
from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone
from redis.exceptions import RedisError
from rest_framework.exceptions import PermissionDenied

from apps.administration.models import Department, HospitalProfile
from apps.administration.services import allocate_sequence_number
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    execute_idempotent_operation,
    validate_idempotency_key,
)
from apps.common.realtime import emit_workspace_event, validate_realtime_envelope
from apps.emr.models import (
    ClinicalDiagnosis,
    ClinicalNote,
    ClinicalNoteVersion,
    NoteStatus,
)
from apps.iam.models import PermissionAction, RolePermission, ScopeType, User
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.ipd.models import Admission, AdmissionStatus, DischargeSummary, DischargeType
from apps.opd.models import Encounter, EncounterStatus
from apps.patients.models import (
    ConsentStatus,
    IdentityStatus,
    Patient,
    PatientConsent,
    PatientIdentityMerge,
)

from .contracts import FR_MRD_PENDING_DEPENDENCY_GAPS
from .models import (
    DischargeTrackingStatus,
    MedicalRecordIndex,
    MrdAccessAuditLog,
    MrdAccessType,
    MrdCompletenessCheck,
    MrdCompletenessDecision,
    MrdCompletenessStatus,
    MrdDocumentRecord,
    MrdDocumentStorageStatus,
    MrdMortuaryClearance,
    MrdMortuaryClearanceStatus,
    MrdRecordAmendment,
    MrdRecordRequest,
    MrdRecordSourceType,
    MrdRecordStatus,
    MrdRequestStatus,
    MrdRetentionPolicy,
)

logger = logging.getLogger("nextcare.medical_records")

ALLOWED_UPLOAD_EXTENSIONS = frozenset({".pdf", ".png", ".jpg", ".jpeg"})
ALLOWED_UPLOAD_MIMES = frozenset({"application/pdf", "image/png", "image/jpeg"})
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _idempotency_lock_key(scope: str, actor_user_id: uuid.UUID, key: str) -> int:
    digest = hashlib.sha256(f"{scope}:{actor_user_id}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _execute_serialized_idempotent(
    *,
    scope: str,
    actor_user,
    raw_idempotency_key: str | None,
    payload: Any,
    work_fn,
    pre_replay_check=None,
) -> tuple[int, Any, bool]:
    """Serialize competing same-key writes across workers so committed replays return 200."""
    clean_key = validate_idempotency_key(raw_idempotency_key)
    lock_key = _idempotency_lock_key(scope, actor_user.id, clean_key)
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])
        return execute_idempotent_operation(
            scope=scope,
            actor_user=actor_user,
            raw_idempotency_key=clean_key,
            payload=payload,
            work_fn=work_fn,
            pre_replay_check=pre_replay_check,
        )


def validate_uploaded_filename(raw_name: str) -> str:
    """Validate uploaded filename strictly against traversal, control chars, and extension rules."""
    if (
        not raw_name
        or ".." in raw_name
        or "/" in raw_name
        or "\\" in raw_name
        or "\x00" in raw_name
        or raw_name.startswith(".")
        or any(ord(ch) < 32 for ch in raw_name)
    ):
        raise NextCareApiError(
            code="INVALID_DOCUMENT_FILENAME",
            message="Filename contains disallowed path characters.",
            status_code=400,
        )
    ext = os.path.splitext(raw_name)[1].lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise NextCareApiError(
            code="UNSUPPORTED_DOCUMENT_TYPE",
            message="Only PDF, PNG, and JPEG files are permitted.",
            status_code=400,
        )
    return raw_name


@dataclass(frozen=True)
class MrdActorContext:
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
    hospital_code = getattr(settings, "NEXTCARE_HOSPITAL_CODE", "LKSH")
    hospital = HospitalProfile.objects.filter(
        hospital_code=hospital_code, is_active=True
    ).first()
    if hospital is None:
        raise NextCareApiError(
            code="HOSPITAL_NOT_CONFIGURED",
            message="The configured active HospitalProfile is unavailable.",
            status_code=required_status,
        )
    return hospital


def resolve_mrd_record_department(request, record_id_raw: str):
    record_id = parse_uuid_or_404(record_id_raw, "MedicalRecordIndex")
    hospital = resolve_hospital(request)
    return (
        MedicalRecordIndex.objects.filter(id=record_id, hospital=hospital)
        .values_list("department_id", flat=True)
        .first()
    )


def resolve_mrd_actor_context(
    request,
    *,
    required_permissions: list[tuple[str, str, str]],
    target_department_id: uuid.UUID | None = None,
    audit_resource_type: str = "MedicalRecordIndex",
    audit_resource_id: uuid.UUID | None = None,
) -> MrdActorContext:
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
    is_hospital_scoped = RolePermission.objects.filter(
        role_id=role.id,
        permission__module_code="FR-MRD",
        scope_type=ScopeType.HOSPITAL,
    ).exists()

    authorized = any(
        has_scoped_permission(
            user,
            grant,
            module_code=mod,
            resource_code=res,
            action=act,
            department_id=target_department_id,
        )
        for mod, res, act in required_permissions
    )
    if not authorized:
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-MRD",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason="missing_mrd_permission_or_scope",
        )
        raise PermissionDenied("Required FR-MRD permission or department scope is not granted.")

    if (
        not is_hospital_scoped
        and target_department_id is not None
        and grant.user_role.department_id != target_department_id
    ):
            record_audit_event(
                request=request,
                actor_user=user,
                actor_role_code=role_code,
                action="auth.permission_denied",
                module_code="FR-MRD",
                resource_type=audit_resource_type,
                resource_id=audit_resource_id,
                outcome=AuditOutcome.DENIED,
                reason=f"cross_department_mrd_access:{target_department_id}",
            )
            raise PermissionDenied("Cross-department medical record access is not permitted.")

    return MrdActorContext(
        user=user,
        grant=grant,
        role_code=role_code,
        workspace_slug=grant.workspace.slug,
        hospital=hospital,
        department_id=grant.user_role.department_id,
        is_hospital_scoped=is_hospital_scoped,
    )


def _assert_actor_record_scope(
    request,
    actor: MrdActorContext,
    record: MedicalRecordIndex,
    *,
    required_permissions: list[tuple[str, str, str]],
) -> None:
    if record.hospital_id != actor.hospital.id:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Medical record was not found.", status_code=404
        )
    if actor.is_hospital_scoped:
        return
    if actor.department_id is None or record.department_id != actor.department_id:
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="auth.permission_denied",
            module_code="FR-MRD",
            resource_type="MedicalRecordIndex",
            resource_id=record.id,
            outcome=AuditOutcome.DENIED,
            reason="cross_department_mrd_record_denied",
            after_snapshot={"patient_id": str(record.patient_id)},
        )
        raise PermissionDenied("Medical record belongs to another department scope.")
    if not any(
        has_scoped_permission(
            actor.user,
            actor.grant,
            module_code=mod,
            resource_code=res,
            action=act,
            department_id=record.department_id,
        )
        for mod, res, act in required_permissions
    ):
        raise PermissionDenied("Required FR-MRD department permission is not granted.")


def _emit_mrd_outbox(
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


def _safe_emit_mrd_realtime(
    *,
    event_type: str,
    resource_type: str,
    resource_id: uuid.UUID,
    version: int,
    status_value: str,
    department_id: uuid.UUID | None,
    correlation_id: uuid.UUID,
    occurred_at=None,
) -> None:
    try:
        payload: dict[str, Any] = {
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
        if department_id is not None:
            payload["department_id"] = str(department_id)
        envelope = validate_realtime_envelope(payload)
        emit_workspace_event("workspace_medical-records", envelope)
    except (RedisError, Exception):
        logger.warning(
            "MRD realtime dispatch skipped after non-fatal error",
            extra={"resource_id": str(resource_id), "event_type": event_type},
            exc_info=True,
        )


def _try_notify_mrd_event(
    *,
    workspace_slug: str,
    event_type: str,
    event_key: str,
    title: str,
    message: str,
    resource_type: str,
    resource_id: uuid.UUID,
    department_id: uuid.UUID | None,
    correlation_id: uuid.UUID,
    created_by,
    role_codes: tuple[str, ...] | None = None,
    required_permission: tuple[str, str, str] | None = None,
) -> None:
    if not django_apps.is_installed("apps.notifications"):
        return
    from apps.notifications.services import try_notify_scoped_recipients

    try_notify_scoped_recipients(
        workspace_slug=workspace_slug,
        role_codes=role_codes,
        required_permission=required_permission,
        event_type=event_type,
        event_key=event_key,
        title=title,
        message=message,
        resource_type=resource_type,
        resource_id=resource_id,
        module_code="FR-MRD",
        department_id=department_id,
        action_path=f"/portal/{workspace_slug}",
        correlation_id=correlation_id,
        created_by=created_by,
    )


def _record_access_log(
    *,
    request,
    actor: MrdActorContext,
    access_type: str,
    record: MedicalRecordIndex | None = None,
    patient: Patient | None = None,
    outcome: str = AuditOutcome.SUCCESS,
    details: dict[str, Any] | None = None,
    audit_action: str,
) -> MrdAccessAuditLog:
    target_patient = patient or (record.patient if record is not None else None)
    log_row = MrdAccessAuditLog.objects.create(
        hospital=actor.hospital,
        record=record,
        patient=target_patient,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        workspace_slug=actor.workspace_slug,
        access_type=access_type,
        outcome=outcome,
        details=details or {},
    )
    snapshot = {"access_type": access_type, **(details or {})}
    if target_patient is not None and "patient_id" not in snapshot:
        snapshot["patient_id"] = str(target_patient.id)
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action=audit_action,
        module_code="FR-MRD",
        resource_type="MedicalRecordIndex" if record else "MrdAccessAuditLog",
        resource_id=record.id if record else log_row.id,
        outcome=outcome,
        after_snapshot=snapshot,
    )
    return log_row


def _patient_summary_dict(patient: Patient) -> dict[str, Any]:
    full_name = " ".join(
        p for p in [patient.first_name or "", patient.middle_name or "", patient.last_name or ""] if p
    ).strip()
    return {
        "patient_id": str(patient.id),
        "uhid": patient.uhid,
        "full_name": full_name or patient.uhid,
        "patient_type": patient.patient_type,
        "identity_status": patient.identity_status,
        "merged_into_patient_id": (
            str(patient.merged_into_patient_id) if patient.merged_into_patient_id else None
        ),
        "sex_at_registration": patient.sex_at_registration,
        "date_of_birth": patient.date_of_birth.isoformat() if patient.date_of_birth else None,
        "preferred_language": patient.preferred_language,
    }


def _evaluate_clinical_completeness(record: MedicalRecordIndex) -> dict[str, Any]:
    patient = record.patient
    encounter = record.encounter
    admission = record.admission

    checks: dict[str, bool] = {}
    missing_items: list[str] = []

    identity_ok = (
        patient.identity_status == IdentityStatus.VERIFIED
        and patient.merged_into_patient_id is None
    )
    checks["patient_identity_verified"] = identity_ok
    if not identity_ok:
        missing_items.append("patient_identity_unverified_or_merged")

    diag_ok = True
    note_ok = True
    enc_completed = True
    if encounter is not None:
        enc_completed = encounter.status == EncounterStatus.COMPLETED
        diag_ok = ClinicalDiagnosis.objects.filter(encounter_id=encounter.id).exists()
        note_ok = ClinicalNote.objects.filter(
            encounter_id=encounter.id,
            note_status__in=[NoteStatus.FINAL, NoteStatus.AMENDED],
        ).exists()
        checks["encounter_completed"] = enc_completed
        checks["clinical_diagnosis_present"] = diag_ok
        checks["final_clinical_note_present"] = note_ok
        if not enc_completed:
            missing_items.append("encounter_not_completed")
        if not diag_ok:
            missing_items.append("clinical_diagnosis_missing")
        if not note_ok:
            missing_items.append("final_clinical_note_missing")

    dsum_present = False
    dsum_finalized = False
    if admission is not None:
        adm_discharged = admission.status == AdmissionStatus.DISCHARGED
        checks["ipd_admission_discharged"] = adm_discharged
        if not adm_discharged:
            missing_items.append("admission_not_discharged")
        dsum = DischargeSummary.objects.filter(admission_id=admission.id).first()
        dsum_present = dsum is not None
        dsum_finalized = bool(dsum is not None and dsum.is_finalized)
        checks["ipd_discharge_summary_present"] = dsum_present
        checks["ipd_discharge_summary_finalized"] = dsum_finalized
        if not dsum_present:
            missing_items.append("ipd_discharge_summary_missing")
        elif not dsum_finalized:
            missing_items.append("ipd_discharge_summary_not_finalized")

    if len(missing_items) == 0:
        completeness = MrdCompletenessStatus.COMPLETE
        decision = MrdCompletenessDecision.COMPLETE
    else:
        any_true = any(checks.values())
        completeness = (
            MrdCompletenessStatus.PARTIALLY_COMPLETE
            if any_true
            else MrdCompletenessStatus.INCOMPLETE
        )
        decision = MrdCompletenessDecision.INCOMPLETE

    if admission is None:
        discharge_tracking = (
            DischargeTrackingStatus.COMPLETE_VERIFIED
            if not missing_items
            else DischargeTrackingStatus.NOT_APPLICABLE
        )
    elif admission.status != AdmissionStatus.DISCHARGED:
        discharge_tracking = DischargeTrackingStatus.PENDING_DISCHARGE
    elif dsum_finalized and not missing_items:
        discharge_tracking = DischargeTrackingStatus.COMPLETE_VERIFIED
    elif missing_items:
        discharge_tracking = DischargeTrackingStatus.DEFICIENCY_FLAGGED
    else:
        discharge_tracking = DischargeTrackingStatus.AWAITING_CHART_ASSEMBLY

    return {
        "checks": checks,
        "missing_items": missing_items,
        "completeness_status": completeness,
        "decision": decision,
        "discharge_tracking_status": discharge_tracking,
        "discharge_summary_present": dsum_present,
        "discharge_summary_finalized": dsum_finalized,
    }


def list_medical_records_queryset(request):
    actor = resolve_mrd_actor_context(
        request,
        required_permissions=[("FR-MRD", "record_index", PermissionAction.VIEW)],
        audit_resource_type="MedicalRecordIndex",
    )
    qs = MedicalRecordIndex.objects.select_related(
        "hospital", "patient", "encounter", "admission", "department", "retention_policy"
    ).filter(hospital=actor.hospital)

    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            return qs.none()
        qs = qs.filter(department_id=actor.department_id)

    params = request.query_params
    if patient_id := (params.get("patient_id") or "").strip():
        qs = qs.filter(patient_id=parse_uuid_or_404(patient_id, "Patient"))
    if uhid := (params.get("uhid") or "").strip():
        qs = qs.filter(patient__uhid__iexact=uhid)
    if enc_num := (params.get("encounter_number") or "").strip():
        qs = qs.filter(encounter__encounter_number__iexact=enc_num)
    if adm_num := (params.get("admission_number") or "").strip():
        qs = qs.filter(admission__admission_number__iexact=adm_num)
    if dept_id := (params.get("department_id") or "").strip():
        qs = qs.filter(department_id=parse_uuid_or_404(dept_id, "Department"))
    if rec_status := (params.get("record_status") or "").strip():
        qs = qs.filter(record_status=rec_status)
    if comp_status := (params.get("completeness_status") or "").strip():
        qs = qs.filter(completeness_status=comp_status)
    if disch_status := (params.get("discharge_tracking_status") or "").strip():
        qs = qs.filter(discharge_tracking_status=disch_status)
    if (legal_hold := (params.get("is_legal_hold") or "").strip().lower()) in ("true", "false"):
        qs = qs.filter(is_legal_hold=(legal_hold == "true"))
    if (is_mlc := (params.get("is_mlc") or "").strip().lower()) in ("true", "false"):
        qs = qs.filter(is_mlc=(is_mlc == "true"))
    if search := (params.get("search") or "").strip():
        qs = qs.filter(
            Q(record_number__icontains=search)
            | Q(patient__uhid__icontains=search)
            | Q(patient__first_name__icontains=search)
            | Q(patient__last_name__icontains=search)
            | Q(encounter__encounter_number__icontains=search)
            | Q(admission__admission_number__icontains=search)
            | Q(mlc_number__icontains=search)
        )

    _record_access_log(
        request=request,
        actor=actor,
        access_type=MrdAccessType.INDEX_SEARCH,
        details={"result_limit_applied": True, "has_search": bool(params.get("search"))},
        audit_action="mrd.index.searched",
    )
    return qs.order_by("-created_at", "id")


def create_medical_record_index(
    request, data: dict[str, Any]
) -> tuple[MedicalRecordIndex, bool]:
    hospital = resolve_hospital(request)
    patient_id = data["patient_id"]
    encounter_id = data.get("encounter_id")
    admission_id = data.get("admission_id")
    dept_id = data.get("department_id")

    patient = Patient.objects.filter(id=patient_id, hospital=hospital).first()
    if patient is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Patient was not found.", status_code=404
        )

    encounter = None
    if encounter_id is not None:
        encounter = Encounter.objects.select_related("department").filter(
            id=encounter_id, department__hospital=hospital
        ).first()
        if encounter is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Encounter was not found.", status_code=404
            )
        if encounter.patient_id != patient.id:
            raise NextCareApiError(
                code="PATIENT_ENCOUNTER_MISMATCH",
                message="Encounter does not belong to the specified patient.",
                status_code=409,
            )

    admission = None
    if admission_id is not None:
        admission = Admission.objects.select_related("department", "encounter").filter(
            id=admission_id, hospital=hospital
        ).first()
        if admission is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Admission was not found.", status_code=404
            )
        if admission.patient_id != patient.id:
            raise NextCareApiError(
                code="PATIENT_ADMISSION_MISMATCH",
                message="Admission does not belong to the specified patient.",
                status_code=409,
            )
        if encounter is not None and admission.encounter_id != encounter.id:
            raise NextCareApiError(
                code="ENCOUNTER_ADMISSION_MISMATCH",
                message="Admission belongs to a different encounter.",
                status_code=409,
            )
        if encounter is None:
            encounter = admission.encounter

    resolved_dept = None
    if dept_id is not None:
        resolved_dept = Department.objects.filter(
            id=dept_id, hospital=hospital, is_active=True
        ).first()
        if resolved_dept is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Department was not found.", status_code=404
            )
    elif admission is not None:
        resolved_dept = admission.department
    elif encounter is not None:
        resolved_dept = encounter.department

    actor = resolve_mrd_actor_context(
        request,
        required_permissions=[("FR-MRD", "record_index", PermissionAction.CREATE)],
        target_department_id=resolved_dept.id if resolved_dept else None,
        audit_resource_type="MedicalRecordIndex",
    )

    source_type = data.get("record_source_type")
    if not source_type:
        if admission is not None:
            source_type = MrdRecordSourceType.IPD_ADMISSION
        elif encounter is not None:
            source_type = MrdRecordSourceType.OPD_ENCOUNTER
        else:
            source_type = MrdRecordSourceType.PATIENT_DOSSIER

    payload_for_hash = {
        "patient_id": str(patient.id),
        "encounter_id": str(encounter.id) if encounter else None,
        "admission_id": str(admission.id) if admission else None,
        "department_id": str(resolved_dept.id) if resolved_dept else None,
        "record_source_type": source_type,
        "is_mlc": bool(data.get("is_mlc", False)),
        "mlc_number": (data.get("mlc_number") or "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        if encounter is not None and MedicalRecordIndex.objects.filter(
            encounter_id=encounter.id
        ).exists():
            raise NextCareApiError(
                code="DUPLICATE_MEDICAL_RECORD_INDEX",
                message="A central MRD index already exists for this encounter.",
                status_code=409,
            )
        if admission is not None and MedicalRecordIndex.objects.filter(
            admission_id=admission.id
        ).exists():
            raise NextCareApiError(
                code="DUPLICATE_MEDICAL_RECORD_INDEX",
                message="A central MRD index already exists for this inpatient admission.",
                status_code=409,
            )

        rec_num, _, _ = allocate_sequence_number(
            "MRD_RECORD", default_prefix="MRD", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        try:
            with transaction.atomic():
                rec = MedicalRecordIndex.objects.create(
                    record_number=rec_num,
                    hospital=hospital,
                    patient=patient,
                    encounter=encounter,
                    admission=admission,
                    department=resolved_dept,
                    record_source_type=source_type,
                    record_status=MrdRecordStatus.ACTIVE_INCOMPLETE,
                    completeness_status=MrdCompletenessStatus.INCOMPLETE,
                    discharge_tracking_status=(
                        DischargeTrackingStatus.PENDING_DISCHARGE
                        if admission is not None and admission.status != AdmissionStatus.DISCHARGED
                        else (
                            DischargeTrackingStatus.AWAITING_CHART_ASSEMBLY
                            if admission is not None
                            else DischargeTrackingStatus.NOT_APPLICABLE
                        )
                    ),
                    completeness_notes=data.get("completeness_notes", ""),
                    is_mlc=bool(data.get("is_mlc", False)),
                    mlc_number=(data.get("mlc_number") or "").strip(),
                    storage_location_label=(data.get("storage_location_label") or "").strip(),
                    created_by=actor.user,
                    updated_by=actor.user,
                )
        except IntegrityError as exc:
            constraint_name = (
                getattr(getattr(exc.__cause__, "diag", None), "constraint_name", "") or ""
            )
            dup_constraints = ("uq_mrd_index_encounter", "uq_mrd_index_admission")
            if constraint_name in dup_constraints or any(
                cname in str(exc) for cname in dup_constraints
            ):
                raise NextCareApiError(
                    code="DUPLICATE_MEDICAL_RECORD_INDEX",
                    message="A central MRD index already exists for this encounter or admission.",
                    status_code=409,
                ) from exc
            raise
        _emit_mrd_outbox(
            event_type="mrd.record.indexed.v1",
            aggregate_type="MedicalRecordIndex",
            aggregate_id=rec.id,
            payload={
                "record_id": str(rec.id),
                "record_number": rec.record_number,
                "patient_id": str(rec.patient_id),
                "encounter_id": str(rec.encounter_id) if rec.encounter_id else None,
                "admission_id": str(rec.admission_id) if rec.admission_id else None,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        _record_access_log(
            request=request,
            actor=actor,
            access_type=MrdAccessType.RECORD_VIEW,
            record=rec,
            details={"created": True, "record_number": rec.record_number},
            audit_action="mrd.record.indexed",
        )
        transaction.on_commit(
            lambda rid=rec.id, ver=rec.version, st=rec.record_status, did=rec.department_id, cid=corr_id, ts=now: _safe_emit_mrd_realtime(
                event_type="mrd.record.updated",
                resource_type="mrd_record",
                resource_id=rid,
                version=ver,
                status_value=st,
                department_id=did,
                correlation_id=cid,
                occurred_at=ts,
            )
        )
        return 201, {"record_id": str(rec.id)}

    def _verify_grant_active() -> None:
        if not active_grants_for_user(actor.user).filter(id=actor.grant.id).exists():
            raise PermissionDenied("Active workspace grant is missing or revoked.")

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-MRD:record_index:create",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
        pre_replay_check=_verify_grant_active,
    )
    loaded = MedicalRecordIndex.objects.select_related(
        "hospital", "patient", "encounter", "admission", "department", "retention_policy"
    ).get(id=body["record_id"])
    return loaded, replayed


def _get_authorized_record(
    request,
    record_id_raw: str,
    *,
    required_permissions: list[tuple[str, str, str]],
) -> tuple[MedicalRecordIndex, MrdActorContext]:
    rec_uuid = parse_uuid_or_404(record_id_raw, "MedicalRecordIndex")
    hospital = resolve_hospital(request)
    record = (
        MedicalRecordIndex.objects.select_related(
            "hospital",
            "patient",
            "encounter",
            "admission",
            "department",
            "retention_policy",
        )
        .filter(id=rec_uuid, hospital=hospital)
        .first()
    )
    if record is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Medical record was not found.", status_code=404
        )
    actor = resolve_mrd_actor_context(
        request,
        required_permissions=required_permissions,
        target_department_id=record.department_id,
        audit_resource_type="MedicalRecordIndex",
        audit_resource_id=rec_uuid,
    )
    _assert_actor_record_scope(
        request, actor, record, required_permissions=required_permissions
    )
    return record, actor


def _build_clinical_summary_for_record(record: MedicalRecordIndex) -> dict[str, Any]:
    diagnoses_list: list[dict[str, Any]] = []
    notes_list: list[dict[str, Any]] = []
    discharge_summary_dict: dict[str, Any] | None = None

    if record.encounter_id is not None:
        for d in ClinicalDiagnosis.objects.filter(encounter_id=record.encounter_id).order_by(
            "-is_primary", "-recorded_at"
        )[:50]:
            diagnoses_list.append(
                {
                    "id": str(d.id),
                    "diagnosis_code": d.diagnosis_code,
                    "diagnosis_text": d.diagnosis_text,
                    "diagnosis_type": d.diagnosis_type,
                    "is_primary": d.is_primary,
                }
            )
        for n in ClinicalNote.objects.filter(encounter_id=record.encounter_id).order_by(
            "-created_at"
        )[:50]:
            notes_list.append(
                {
                    "id": str(n.id),
                    "note_type": n.note_type,
                    "note_status": n.note_status,
                    "current_version": n.current_version,
                    "finalized_at": n.finalized_at.isoformat() if n.finalized_at else None,
                }
            )

    if record.admission_id is not None:
        dsum = DischargeSummary.objects.filter(admission_id=record.admission_id).first()
        if dsum is not None:
            discharge_summary_dict = {
                "id": str(dsum.id),
                "summary_number": dsum.summary_number,
                "discharge_type": dsum.discharge_type,
                "final_diagnosis": dsum.final_diagnosis,
                "is_finalized": dsum.is_finalized,
                "approved_at": dsum.approved_at.isoformat() if dsum.approved_at else None,
            }

    return {
        "encounter_number": record.encounter.encounter_number if record.encounter else None,
        "encounter_status": record.encounter.status if record.encounter else None,
        "admission_number": record.admission.admission_number if record.admission else None,
        "admission_status": record.admission.status if record.admission else None,
        "diagnoses": diagnoses_list,
        "notes": notes_list,
        "discharge_summary": discharge_summary_dict,
    }


def get_medical_record_detail(request, record_id_raw: str) -> dict[str, Any]:
    record, actor = _get_authorized_record(
        request,
        record_id_raw,
        required_permissions=[("FR-MRD", "record_index", PermissionAction.VIEW)],
    )
    merges = list(
        PatientIdentityMerge.objects.filter(
            Q(source_patient_id=record.patient_id) | Q(target_patient_id=record.patient_id)
        )
        .order_by("-created_at")[:20]
        .values("id", "source_patient_id", "target_patient_id", "merge_status", "match_reason")
    )
    merge_lineage = [
        {
            "id": str(m["id"]),
            "source_patient_id": str(m["source_patient_id"]),
            "target_patient_id": str(m["target_patient_id"]),
            "merge_status": m["merge_status"],
            "match_reason": m["match_reason"],
        }
        for m in merges
    ]
    _record_access_log(
        request=request,
        actor=actor,
        access_type=MrdAccessType.RECORD_VIEW,
        record=record,
        details={"record_number": record.record_number},
        audit_action="mrd.record.viewed",
    )
    return {
        "record": record,
        "patient_summary": _patient_summary_dict(record.patient),
        "merge_lineage": merge_lineage,
        "clinical_summary": _build_clinical_summary_for_record(record),
        "documents": list(record.documents.select_related("classified_by").all()),
        "latest_completeness_check": record.completeness_checks.select_related(
            "checked_by"
        ).first(),
        "amendments": list(record.amendments.select_related("amended_by").all()),
        "mortuary_clearance": record.mortuary_clearances.exclude(
            clearance_status=MrdMortuaryClearanceStatus.REVOKED
        ).first(),
        "pending_dependencies": list(FR_MRD_PENDING_DEPENDENCY_GAPS),
    }


def list_record_documents(request, record_id_raw: str):
    record, actor = _get_authorized_record(
        request,
        record_id_raw,
        required_permissions=[("FR-MRD", "document", PermissionAction.VIEW)],
    )
    _record_access_log(
        request=request,
        actor=actor,
        access_type=MrdAccessType.DOCUMENT_VIEW,
        record=record,
        details={"record_number": record.record_number},
        audit_action="mrd.documents.listed",
    )
    return record.documents.select_related("classified_by").order_by("-classified_at", "id")


def _validate_source_reference_for_patient(
    *, patient_id: uuid.UUID, ref_type: str, ref_id: uuid.UUID | None
) -> None:
    clean_type = (ref_type or "").strip()
    if not clean_type and ref_id is None:
        return
    if not clean_type or ref_id is None:
        raise NextCareApiError(
            code="INVALID_SOURCE_REFERENCE",
            message="source_reference_type and source_reference_id must both be provided together.",
            status_code=400,
        )
    if clean_type == "emr.ClinicalNote":
        obj = ClinicalNote.objects.filter(id=ref_id, patient_id=patient_id).first()
    elif clean_type == "ipd.DischargeSummary":
        obj = DischargeSummary.objects.filter(id=ref_id, patient_id=patient_id).first()
    elif clean_type == "patients.PatientConsent":
        obj = PatientConsent.objects.filter(id=ref_id, patient_id=patient_id).first()
    else:
        raise NextCareApiError(
            code="UNSUPPORTED_SOURCE_REFERENCE",
            message=f"Unsupported source_reference_type '{clean_type}'.",
            status_code=400,
        )
    if obj is None:
        raise NextCareApiError(
            code="SOURCE_REFERENCE_MISMATCH",
            message="Referenced clinical artifact was not found for this patient.",
            status_code=404,
        )


def classify_record_document(
    request, record_id_raw: str, data: dict[str, Any]
) -> tuple[MrdDocumentRecord, bool]:
    record, actor = _get_authorized_record(
        request,
        record_id_raw,
        required_permissions=[("FR-MRD", "document", PermissionAction.CREATE)],
    )
    if data.get("document_file_id") is not None and not django_apps.is_installed("apps.documents"):
        raise NextCareApiError(
            code="DOCUMENT_SERVICE_UNAVAILABLE",
            message=(
                "DocumentFile attachments are disabled until Developer A's authorized "
                "DocumentFile service is available."
            ),
            status_code=424,
        )

    _validate_source_reference_for_patient(
        patient_id=record.patient_id,
        ref_type=data.get("source_reference_type", ""),
        ref_id=data.get("source_reference_id"),
    )

    payload_for_hash = {
        "record_id": str(record.id),
        "document_category": data["document_category"],
        "title": data["title"],
        "source_reference_type": data.get("source_reference_type", ""),
        "source_reference_id": (
            str(data["source_reference_id"]) if data.get("source_reference_id") else None
        ),
        "is_confidential": bool(data.get("is_confidential", False)),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        doc_num, _, _ = allocate_sequence_number(
            "MRD_DOCUMENT", default_prefix="MRDOC", default_padding=6
        )
        doc = MrdDocumentRecord.objects.create(
            document_number=doc_num,
            record=record,
            patient=record.patient,
            department=record.department,
            document_category=data["document_category"],
            title=data["title"],
            classification_tags=list(data.get("classification_tags") or []),
            source_reference_type=(data.get("source_reference_type") or "").strip(),
            source_reference_id=data.get("source_reference_id"),
            storage_status=MrdDocumentStorageStatus.CANONICAL_LINK_ONLY,
            is_confidential=bool(data.get("is_confidential", False)),
            classified_by=actor.user,
        )
        _record_access_log(
            request=request,
            actor=actor,
            access_type=MrdAccessType.DOCUMENT_VIEW,
            record=record,
            details={"classified_document": doc.document_number, "category": doc.document_category},
            audit_action="mrd.document.classified",
        )
        return 201, {"document_id": str(doc.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-MRD:document:create:{record.id}",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return MrdDocumentRecord.objects.select_related("classified_by").get(id=body["document_id"]), replayed


def upload_scanned_document_fail_closed(
    request, record_id_raw: str, data: dict[str, Any]
) -> None:
    """Validate scanned file upload strictly, then gate on Developer A's DocumentFile service."""
    record, actor = _get_authorized_record(
        request,
        record_id_raw,
        required_permissions=[("FR-MRD", "document", PermissionAction.CREATE)],
    )
    uploaded = data["file"]
    raw_name = validate_uploaded_filename(getattr(uploaded, "name", "") or "")
    content_type = (getattr(uploaded, "content_type", "") or "").lower().split(";")[0].strip()
    if content_type not in ALLOWED_UPLOAD_MIMES:
        raise NextCareApiError(
            code="UNSUPPORTED_MEDIA_TYPE",
            message="Unsupported MIME content type for scanned medical record upload.",
            status_code=415,
        )
    size = int(getattr(uploaded, "size", 0) or 0)
    if size <= 0 or size > MAX_UPLOAD_BYTES:
        raise NextCareApiError(
            code="INVALID_DOCUMENT_SIZE",
            message="Uploaded file must be non-empty and at most 10 MB.",
            status_code=400,
        )

    raw_bytes = uploaded.read()
    computed_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    supplied_sha256 = (data.get("sha256_checksum") or "").strip().lower()
    if supplied_sha256 and (
        not SHA256_RE.match(supplied_sha256) or supplied_sha256 != computed_sha256
    ):
            raise NextCareApiError(
                code="CHECKSUM_MISMATCH",
                message="Supplied SHA-256 checksum does not match uploaded file contents.",
                status_code=400,
            )

    if not django_apps.is_installed("apps.documents"):
        _record_access_log(
            request=request,
            actor=actor,
            access_type=MrdAccessType.UPLOAD_ATTEMPT,
            record=record,
            outcome=AuditOutcome.FAILURE,
            details={
                "filename": raw_name,
                "size_bytes": size,
                "reason": "document_service_unavailable",
            },
            audit_action="mrd.document.upload_blocked",
        )
        raise NextCareApiError(
            code="DOCUMENT_SERVICE_UNAVAILABLE",
            message=(
                "Scanned document upload cannot be stored because Developer A's authorized "
                "DocumentFile service is not yet available."
            ),
            status_code=424,
        )


def download_private_document_fail_closed(request, document_id_raw: str) -> None:
    doc_uuid = parse_uuid_or_404(document_id_raw, "MrdDocumentRecord")
    actor = resolve_mrd_actor_context(
        request,
        required_permissions=[("FR-MRD", "document", PermissionAction.VIEW)],
        audit_resource_type="MrdDocumentRecord",
        audit_resource_id=doc_uuid,
    )
    doc = (
        MrdDocumentRecord.objects.select_related("record", "patient", "department")
        .filter(id=doc_uuid, record__hospital=actor.hospital)
        .first()
    )
    if doc is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Document was not found.", status_code=404
        )
    _assert_actor_record_scope(
        request,
        actor,
        doc.record,
        required_permissions=[("FR-MRD", "document", PermissionAction.VIEW)],
    )
    _record_access_log(
        request=request,
        actor=actor,
        access_type=MrdAccessType.DOCUMENT_DOWNLOAD,
        record=doc.record,
        outcome=AuditOutcome.FAILURE if doc.document_file_id is None else AuditOutcome.SUCCESS,
        details={"document_id": str(doc.id), "document_number": doc.document_number},
        audit_action="mrd.document.download_requested",
    )
    if doc.document_file_id is None or not django_apps.is_installed("apps.documents"):
        raise NextCareApiError(
            code="DOCUMENT_SERVICE_UNAVAILABLE",
            message=(
                "Private binary download is unavailable until Developer A's authorized "
                "DocumentFile service stores this artifact."
            ),
            status_code=424,
        )


def run_record_completeness_check(
    request, record_id_raw: str, data: dict[str, Any]
) -> tuple[MrdCompletenessCheck, bool]:
    record, actor = _get_authorized_record(
        request,
        record_id_raw,
        required_permissions=[("FR-MRD", "completeness", PermissionAction.CREATE)],
    )
    payload_for_hash = {
        "record_id": str(record.id),
        "deficiency_notes": (data.get("deficiency_notes") or "").strip(),
        "override_decision": data.get("override_decision"),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        locked = MedicalRecordIndex.objects.select_for_update().get(id=record.id)
        loaded = MedicalRecordIndex.objects.select_related(
            "patient", "encounter", "admission"
        ).get(id=locked.id)
        eval_result = _evaluate_clinical_completeness(loaded)
        override_decision = data.get("override_decision")
        if (
            override_decision == MrdCompletenessDecision.COMPLETE
            and eval_result["missing_items"]
        ):
            raise NextCareApiError(
                code="CANNOT_MARK_COMPLETE_WITH_DEFICIENCIES",
                message="Record has unresolved clinical/discharge deficiencies.",
                status_code=409,
            )

        decision = override_decision or eval_result["decision"]
        chk_num, _, _ = allocate_sequence_number(
            "MRD_COMPLETENESS", default_prefix="MRDCK", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        chk = MrdCompletenessCheck.objects.create(
            check_number=chk_num,
            record=locked,
            patient=locked.patient,
            decision=decision,
            checklist_snapshot=eval_result["checks"],
            missing_items=eval_result["missing_items"],
            deficiency_notes=(data.get("deficiency_notes") or "").strip(),
            discharge_summary_present=eval_result["discharge_summary_present"],
            discharge_summary_finalized=eval_result["discharge_summary_finalized"],
            checked_by=actor.user,
            checked_at=now,
        )

        locked.completeness_status = eval_result["completeness_status"]
        locked.discharge_tracking_status = eval_result["discharge_tracking_status"]
        if eval_result["completeness_status"] == MrdCompletenessStatus.COMPLETE and locked.record_status in (
            MrdRecordStatus.ACTIVE_INCOMPLETE,
            MrdRecordStatus.PENDING_VERIFICATION,
        ):
            locked.record_status = MrdRecordStatus.VERIFIED_COMPLETE
        elif eval_result["missing_items"] and locked.record_status == MrdRecordStatus.VERIFIED_COMPLETE:
            locked.record_status = MrdRecordStatus.PENDING_VERIFICATION
        if data.get("deficiency_notes"):
            locked.completeness_notes = data["deficiency_notes"].strip()
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        _emit_mrd_outbox(
            event_type="mrd.completeness.evaluated.v1",
            aggregate_type="MedicalRecordIndex",
            aggregate_id=locked.id,
            payload={
                "check_id": str(chk.id),
                "record_id": str(locked.id),
                "decision": decision,
                "completeness_status": locked.completeness_status,
                "missing_items": eval_result["missing_items"],
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        _record_access_log(
            request=request,
            actor=actor,
            access_type=MrdAccessType.COMPLETENESS_CHECK,
            record=locked,
            details={"check_number": chk.check_number, "decision": decision},
            audit_action="mrd.completeness.checked",
        )
        if eval_result["missing_items"] and locked.department_id is not None:
            _try_notify_mrd_event(
                workspace_slug="doctor",
                event_type="mrd.completeness_deficiency",
                event_key=f"mrd-def-{chk.id}",
                title=f"MRD Deficiency on {locked.record_number}",
                message=f"Completeness check flagged {len(eval_result['missing_items'])} item(s) requiring completion.",
                resource_type="mrd_record",
                resource_id=locked.id,
                department_id=locked.department_id,
                correlation_id=corr_id,
                created_by=actor.user,
                role_codes=("R-03",),
            )
        transaction.on_commit(
            lambda rid=locked.id, ver=locked.version, st=locked.record_status, did=locked.department_id, cid=corr_id, ts=now: _safe_emit_mrd_realtime(
                event_type="mrd.record.updated",
                resource_type="mrd_record",
                resource_id=rid,
                version=ver,
                status_value=st,
                department_id=did,
                correlation_id=cid,
                occurred_at=ts,
            )
        )
        return 201, {"check_id": str(chk.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-MRD:completeness:{record.id}",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return MrdCompletenessCheck.objects.select_related("checked_by").get(id=body["check_id"]), replayed


def list_record_amendments(request, record_id_raw: str):
    record, _ = _get_authorized_record(
        request,
        record_id_raw,
        required_permissions=[("FR-MRD", "amendment", PermissionAction.VIEW)],
    )
    return record.amendments.select_related("amended_by").order_by("version_number", "amended_at")


def create_record_amendment(
    request, record_id_raw: str, data: dict[str, Any]
) -> tuple[MrdRecordAmendment, bool]:
    record, actor = _get_authorized_record(
        request,
        record_id_raw,
        required_permissions=[("FR-MRD", "amendment", PermissionAction.CREATE)],
    )
    emr_note_ver = None
    if data.get("emr_note_version_id") is not None:
        emr_note_ver = ClinicalNoteVersion.objects.select_related("clinical_note").filter(
            id=data["emr_note_version_id"],
            clinical_note__patient_id=record.patient_id,
        ).first()
        if emr_note_ver is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="EMR note version was not found for this patient.",
                status_code=404,
            )

    payload_for_hash = {
        "record_id": str(record.id),
        "amendment_reason": data["amendment_reason"],
        "storage_location_label": data.get("storage_location_label"),
        "completeness_notes": data.get("completeness_notes"),
        "is_mlc": data.get("is_mlc"),
        "mlc_number": data.get("mlc_number"),
        "emr_note_version_id": (
            str(data["emr_note_version_id"]) if data.get("emr_note_version_id") else None
        ),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        locked = MedicalRecordIndex.objects.select_for_update().get(id=record.id)
        prev_snapshot = {
            "storage_location_label": locked.storage_location_label,
            "completeness_notes": locked.completeness_notes,
            "is_mlc": locked.is_mlc,
            "mlc_number": locked.mlc_number,
            "version": locked.version,
        }
        if "storage_location_label" in data:
            locked.storage_location_label = (data["storage_location_label"] or "").strip()
        if "completeness_notes" in data:
            locked.completeness_notes = (data["completeness_notes"] or "").strip()
        if "is_mlc" in data:
            locked.is_mlc = bool(data["is_mlc"])
        if "mlc_number" in data:
            locked.mlc_number = (data["mlc_number"] or "").strip()

        next_amend_ver = (
            (MrdRecordAmendment.objects.filter(record_id=locked.id).order_by("-version_number").values_list("version_number", flat=True).first() or 0)
            + 1
        )
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        new_snapshot = {
            "storage_location_label": locked.storage_location_label,
            "completeness_notes": locked.completeness_notes,
            "is_mlc": locked.is_mlc,
            "mlc_number": locked.mlc_number,
            "version": locked.version,
        }
        amend_num, _, _ = allocate_sequence_number(
            "MRD_AMENDMENT", default_prefix="MRDA", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        amend = MrdRecordAmendment.objects.create(
            amendment_number=amend_num,
            record=locked,
            patient=locked.patient,
            version_number=next_amend_ver,
            amendment_reason=data["amendment_reason"],
            previous_snapshot=prev_snapshot,
            new_snapshot=new_snapshot,
            emr_note_version=emr_note_ver,
            amended_by=actor.user,
            amended_at=now,
        )
        _emit_mrd_outbox(
            event_type="mrd.record.amended.v1",
            aggregate_type="MedicalRecordIndex",
            aggregate_id=locked.id,
            payload={
                "amendment_id": str(amend.id),
                "amendment_number": amend.amendment_number,
                "record_id": str(locked.id),
                "version_number": amend.version_number,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        _record_access_log(
            request=request,
            actor=actor,
            access_type=MrdAccessType.AMENDMENT_CREATE,
            record=locked,
            details={"amendment_number": amend.amendment_number, "version_number": amend.version_number},
            audit_action="mrd.record.amended",
        )
        return 201, {"amendment_id": str(amend.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-MRD:amendment:{record.id}",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return MrdRecordAmendment.objects.select_related("amended_by").get(id=body["amendment_id"]), replayed


def list_retention_policies(request):
    actor = resolve_mrd_actor_context(
        request,
        required_permissions=[("FR-MRD", "retention_policy", PermissionAction.VIEW)],
        audit_resource_type="MrdRetentionPolicy",
    )
    return MrdRetentionPolicy.objects.filter(hospital=actor.hospital).order_by("policy_code", "id")


def upsert_retention_policy(
    request, data: dict[str, Any]
) -> tuple[MrdRetentionPolicy, bool]:
    actor = resolve_mrd_actor_context(
        request,
        required_permissions=[("FR-MRD", "retention_policy", PermissionAction.CONFIGURE)],
        audit_resource_type="MrdRetentionPolicy",
    )
    payload_for_hash = {
        "policy_code": data["policy_code"],
        "name": data["name"],
        "record_category": data["record_category"],
        "retention_years": int(data["retention_years"]),
        "policy_basis": data["policy_basis"],
        "requires_legal_hold_review": bool(data.get("requires_legal_hold_review", True)),
        "is_active": bool(data.get("is_active", True)),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        now = timezone.now()
        policy = (
            MrdRetentionPolicy.objects.select_for_update()
            .filter(hospital=actor.hospital, policy_code=data["policy_code"])
            .first()
        )
        created = False
        if policy is None:
            policy = MrdRetentionPolicy.objects.create(
                hospital=actor.hospital,
                policy_code=data["policy_code"],
                name=data["name"],
                record_category=data["record_category"],
                retention_years=data["retention_years"],
                policy_basis=data["policy_basis"],
                requires_legal_hold_review=bool(data.get("requires_legal_hold_review", True)),
                is_active=bool(data.get("is_active", True)),
                approved_by=actor.user,
                approved_at=now,
                created_by=actor.user,
                updated_by=actor.user,
            )
            created = True
        else:
            policy.name = data["name"]
            policy.record_category = data["record_category"]
            policy.retention_years = data["retention_years"]
            policy.policy_basis = data["policy_basis"]
            policy.requires_legal_hold_review = bool(data.get("requires_legal_hold_review", True))
            policy.is_active = bool(data.get("is_active", True))
            policy.version += 1
            policy.approved_by = actor.user
            policy.approved_at = now
            policy.updated_by = actor.user
            policy.save()
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="mrd.retention_policy.configured",
            module_code="FR-MRD",
            resource_type="MrdRetentionPolicy",
            resource_id=policy.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"policy_code": policy.policy_code, "retention_years": policy.retention_years},
        )
        return (201 if created else 200), {"policy_id": str(policy.id)}

    status_code, body, replayed = _execute_serialized_idempotent(
        scope="FR-MRD:retention_policy:configure",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return MrdRetentionPolicy.objects.get(id=body["policy_id"]), replayed or status_code == 200


def _add_years_safe(anchor_date: date, years: int) -> date:
    try:
        return anchor_date.replace(year=anchor_date.year + years)
    except ValueError:
        return anchor_date.replace(year=anchor_date.year + years, day=28)


def manage_record_retention(
    request, record_id_raw: str, data: dict[str, Any]
) -> tuple[MedicalRecordIndex, bool]:
    record, actor = _get_authorized_record(
        request,
        record_id_raw,
        required_permissions=[("FR-MRD", "record_index", PermissionAction.UPDATE)],
    )
    action = data["action"]
    reason = (data.get("reason") or "").strip()
    policy_id = data.get("retention_policy_id")

    payload_for_hash = {
        "record_id": str(record.id),
        "action": action,
        "retention_policy_id": str(policy_id) if policy_id else None,
        "reason": reason,
    }

    def _work() -> tuple[int, dict[str, Any]]:
        locked = MedicalRecordIndex.objects.select_for_update().get(id=record.id)
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()

        if action == "assign_policy":
            policy_qs = MrdRetentionPolicy.objects.filter(
                hospital=actor.hospital, is_active=True
            )
            policy = (
                policy_qs.filter(id=policy_id).first()
                if policy_id is not None
                else policy_qs.filter(record_category=locked.record_source_type).first()
            )
            if policy is None:
                raise NextCareApiError(
                    code="RETENTION_POLICY_NOT_CONFIGURED",
                    message=(
                        "No active hospital-configured MrdRetentionPolicy exists for this record; "
                        "configure a retention policy before assigning retention schedules."
                    ),
                    status_code=422,
                )
            if policy.record_category != locked.record_source_type:
                raise NextCareApiError(
                    code="RETENTION_POLICY_CATEGORY_MISMATCH",
                    message="Retention policy category does not match the medical record source type.",
                    status_code=409,
                )
            locked.retention_policy = policy
            locked.retention_until = _add_years_safe(
                timezone.localdate(), policy.retention_years
            )
            _emit_mrd_outbox(
                event_type="mrd.retention.assigned.v1",
                aggregate_type="MedicalRecordIndex",
                aggregate_id=locked.id,
                payload={
                    "record_id": str(locked.id),
                    "policy_code": policy.policy_code,
                    "retention_years": policy.retention_years,
                    "retention_until": locked.retention_until.isoformat(),
                },
                correlation_id=corr_id,
                occurred_at=now,
            )
        elif action == "set_legal_hold":
            if not reason:
                raise NextCareApiError(
                    code="LEGAL_HOLD_REASON_REQUIRED",
                    message="A non-blank reason is required to place a medical record on legal hold.",
                    status_code=400,
                )
            locked.is_legal_hold = True
            locked.legal_hold_reason = reason
            locked.legal_hold_set_by = actor.user
            locked.legal_hold_set_at = now
            locked.record_status = MrdRecordStatus.RETENTION_HOLD
        elif action == "release_legal_hold":
            if not reason:
                raise NextCareApiError(
                    code="LEGAL_HOLD_REASON_REQUIRED",
                    message="A non-blank reason is required to release a legal hold.",
                    status_code=400,
                )
            locked.is_legal_hold = False
            locked.record_status = (
                MrdRecordStatus.VERIFIED_COMPLETE
                if locked.completeness_status == MrdCompletenessStatus.COMPLETE
                else MrdRecordStatus.PENDING_VERIFICATION
            )
        elif action == "archive":
            if locked.is_legal_hold:
                raise NextCareApiError(
                    code="LEGAL_HOLD_ACTIVE",
                    message="Record under active legal hold cannot be archived or disposed.",
                    status_code=409,
                )
            if locked.retention_policy_id is None:
                raise NextCareApiError(
                    code="RETENTION_POLICY_NOT_CONFIGURED",
                    message="Assign a configured retention policy before archiving this record.",
                    status_code=422,
                )
            if locked.completeness_status != MrdCompletenessStatus.COMPLETE:
                raise NextCareApiError(
                    code="INCOMPLETE_RECORD_CANNOT_ARCHIVE",
                    message="Only complete medical records can be archived.",
                    status_code=409,
                )
            locked.record_status = MrdRecordStatus.ARCHIVED
            locked.archived_at = now
            locked.archived_by = actor.user

        locked.version += 1
        locked.updated_by = actor.user
        locked.save()
        _record_access_log(
            request=request,
            actor=actor,
            access_type=MrdAccessType.RETENTION_ASSIGN,
            record=locked,
            details={"action": action, "is_legal_hold": locked.is_legal_hold},
            audit_action=f"mrd.retention.{action}",
        )
        return 200, {"record_id": str(locked.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-MRD:retention:{record.id}",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    loaded = MedicalRecordIndex.objects.select_related(
        "hospital", "patient", "encounter", "admission", "department", "retention_policy"
    ).get(id=body["record_id"])
    return loaded, replayed


def list_mrd_requests_queryset(request):
    actor = resolve_mrd_actor_context(
        request,
        required_permissions=[("FR-MRD", "record_request", PermissionAction.VIEW)],
        audit_resource_type="MrdRecordRequest",
    )
    qs = MrdRecordRequest.objects.select_related(
        "hospital", "record", "patient", "department", "consent_record"
    ).filter(hospital=actor.hospital)
    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            return qs.none()
        qs = qs.filter(department_id=actor.department_id)
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    if patient_id := (request.query_params.get("patient_id") or "").strip():
        qs = qs.filter(patient_id=parse_uuid_or_404(patient_id, "Patient"))
    if record_id := (request.query_params.get("record_id") or "").strip():
        qs = qs.filter(record_id=parse_uuid_or_404(record_id, "MedicalRecordIndex"))
    return qs.order_by("-created_at", "id")


def submit_mrd_request(
    request, data: dict[str, Any]
) -> tuple[MrdRecordRequest, bool]:
    record, actor = _get_authorized_record(
        request,
        str(data["record_id"]),
        required_permissions=[("FR-MRD", "record_request", PermissionAction.CREATE)],
    )
    consent = None
    if data.get("consent_record_id") is not None:
        consent = PatientConsent.objects.filter(
            id=data["consent_record_id"], patient_id=record.patient_id
        ).first()
        if consent is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Consent record was not found for this patient.",
                status_code=404,
            )
        if consent.consent_status != ConsentStatus.GRANTED or (
            consent.valid_until is not None and consent.valid_until <= timezone.now()
        ):
            raise NextCareApiError(
                code="CONSENT_NOT_GRANTED",
                message="Cannot rely on a denied, withdrawn, or expired consent record.",
                status_code=409,
            )

    payload_for_hash = {
        "record_id": str(record.id),
        "requester_name": data["requester_name"],
        "requester_type": data["requester_type"],
        "requested_scope": data["requested_scope"],
        "justification": data["justification"],
        "consent_record_id": str(consent.id) if consent else None,
        "identity_verified": bool(data.get("identity_verified", False)),
        "authority_verified": bool(data.get("authority_verified", False)),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        req_num, _, _ = allocate_sequence_number(
            "MRD_REQUEST", default_prefix="MRR", default_padding=6
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        req_obj = MrdRecordRequest.objects.create(
            request_number=req_num,
            hospital=actor.hospital,
            record=record,
            patient=record.patient,
            department=record.department,
            requester_user=actor.user,
            requester_name=data["requester_name"],
            requester_type=data["requester_type"],
            requested_scope=data["requested_scope"],
            justification=data["justification"],
            consent_record=consent,
            identity_verified=bool(data.get("identity_verified", False)),
            authority_verified=bool(data.get("authority_verified", False)),
            status=MrdRequestStatus.SUBMITTED,
            created_by=actor.user,
        )
        _emit_mrd_outbox(
            event_type="mrd.request.submitted.v1",
            aggregate_type="MrdRecordRequest",
            aggregate_id=req_obj.id,
            payload={
                "request_id": str(req_obj.id),
                "request_number": req_obj.request_number,
                "record_id": str(record.id),
                "requester_type": req_obj.requester_type,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        _record_access_log(
            request=request,
            actor=actor,
            access_type=MrdAccessType.REQUEST_CREATE,
            record=record,
            details={"request_number": req_obj.request_number, "requester_type": req_obj.requester_type},
            audit_action="mrd.request.submitted",
        )
        _try_notify_mrd_event(
            workspace_slug="medical-records",
            event_type="mrd.request_submitted",
            event_key=f"mrd-req-sub-{req_obj.id}",
            title=f"MRD Request {req_obj.request_number}",
            message=f"New medical record release request {req_obj.request_number} awaits MRD approval.",
            resource_type="mrd_record_request",
            resource_id=req_obj.id,
            department_id=record.department_id,
            correlation_id=corr_id,
            created_by=actor.user,
            role_codes=("R-01", "R-02"),
            required_permission=("FR-MRD", "record_request", PermissionAction.APPROVE),
        )
        transaction.on_commit(
            lambda rqid=req_obj.id, st=req_obj.status, did=req_obj.department_id, cid=corr_id, ts=now: _safe_emit_mrd_realtime(
                event_type="mrd.request.updated",
                resource_type="mrd_record_request",
                resource_id=rqid,
                version=1,
                status_value=st,
                department_id=did,
                correlation_id=cid,
                occurred_at=ts,
            )
        )
        return 201, {"request_id": str(req_obj.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-MRD:request:submit",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    loaded = MrdRecordRequest.objects.select_related(
        "hospital", "record", "patient", "department", "consent_record"
    ).get(id=body["request_id"])
    return loaded, replayed


def _get_authorized_request(
    request,
    request_id_raw: str,
    *,
    required_permissions: list[tuple[str, str, str]],
) -> tuple[MrdRecordRequest, MrdActorContext]:
    req_uuid = parse_uuid_or_404(request_id_raw, "MrdRecordRequest")
    actor = resolve_mrd_actor_context(
        request,
        required_permissions=required_permissions,
        audit_resource_type="MrdRecordRequest",
        audit_resource_id=req_uuid,
    )
    req_obj = (
        MrdRecordRequest.objects.select_related(
            "hospital", "record", "patient", "department", "consent_record", "released_by"
        )
        .filter(id=req_uuid, hospital=actor.hospital)
        .first()
    )
    if req_obj is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Medical record request was not found.", status_code=404
        )
    _assert_actor_record_scope(
        request, actor, req_obj.record, required_permissions=required_permissions
    )
    return req_obj, actor


def decide_mrd_request(
    request, request_id_raw: str, data: dict[str, Any]
) -> tuple[MrdRecordRequest, bool]:
    decision = data["decision"]
    required_perm = (
        [("FR-MRD", "record_request", PermissionAction.APPROVE)]
        if decision == "approve"
        else [("FR-MRD", "record_request", PermissionAction.REJECT)]
    )
    req_obj, actor = _get_authorized_request(
        request, request_id_raw, required_permissions=required_perm
    )
    payload_for_hash = {
        "request_id": str(req_obj.id),
        "decision": decision,
        "identity_verified": data.get("identity_verified"),
        "authority_verified": data.get("authority_verified"),
        "decision_notes": (data.get("decision_notes") or "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        locked = MrdRecordRequest.objects.select_for_update().get(id=req_obj.id)
        if locked.status != MrdRequestStatus.SUBMITTED:
            raise NextCareApiError(
                code="INVALID_REQUEST_STATE",
                message="Only submitted requests can be approved or rejected.",
                status_code=409,
            )
        if decision == "approve" and locked.consent_record_id is not None:
            consent_rec = PatientConsent.objects.filter(
                id=locked.consent_record_id
            ).first()
            if consent_rec is not None and (
                consent_rec.consent_status != ConsentStatus.GRANTED
                or (
                    consent_rec.valid_until is not None
                    and consent_rec.valid_until <= timezone.now()
                )
            ):
                raise NextCareApiError(
                    code="CONSENT_WITHDRAWN",
                    message="Linked patient consent is no longer granted or has expired.",
                    status_code=409,
                )
        if "identity_verified" in data:
            locked.identity_verified = bool(data["identity_verified"])
        if "authority_verified" in data:
            locked.authority_verified = bool(data["authority_verified"])
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        locked.status = (
            MrdRequestStatus.APPROVED if decision == "approve" else MrdRequestStatus.REJECTED
        )
        locked.reviewed_by = actor.user
        locked.reviewed_at = now
        if "decision_notes" in data:
            locked.decision_notes = (data["decision_notes"] or "").strip()
        locked.save()

        _emit_mrd_outbox(
            event_type="mrd.request.decided.v1",
            aggregate_type="MrdRecordRequest",
            aggregate_id=locked.id,
            payload={
                "request_id": str(locked.id),
                "request_number": locked.request_number,
                "status": locked.status,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        _record_access_log(
            request=request,
            actor=actor,
            access_type=MrdAccessType.REQUEST_APPROVE,
            record=locked.record,
            details={"request_number": locked.request_number, "decision": decision},
            audit_action=f"mrd.request.{decision}",
        )
        transaction.on_commit(
            lambda rqid=locked.id, st=locked.status, did=locked.department_id, cid=corr_id, ts=now: _safe_emit_mrd_realtime(
                event_type="mrd.request.updated",
                resource_type="mrd_record_request",
                resource_id=rqid,
                version=2,
                status_value=st,
                department_id=did,
                correlation_id=cid,
                occurred_at=ts,
            )
        )
        return 200, {"request_id": str(locked.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-MRD:request:decide:{req_obj.id}",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    loaded = MrdRecordRequest.objects.select_related(
        "hospital", "record", "patient", "department", "consent_record", "released_by"
    ).get(id=body["request_id"])
    return loaded, replayed


def release_mrd_request(
    request, request_id_raw: str, data: dict[str, Any]
) -> tuple[MrdRecordRequest, bool]:
    req_obj, actor = _get_authorized_request(
        request,
        request_id_raw,
        required_permissions=[("FR-MRD", "record_request", PermissionAction.RELEASE)],
    )
    payload_for_hash = {
        "request_id": str(req_obj.id),
        "identity_verified": data.get("identity_verified"),
        "authority_verified": data.get("authority_verified"),
        "release_notes": (data.get("release_notes") or "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        locked = MrdRecordRequest.objects.select_for_update().get(id=req_obj.id)
        if locked.status != MrdRequestStatus.APPROVED:
            raise NextCareApiError(
                code="INVALID_REQUEST_STATE",
                message="Medical record request must be approved before authorized release.",
                status_code=409,
            )
        if locked.consent_record_id is not None:
            consent_rec = PatientConsent.objects.filter(
                id=locked.consent_record_id
            ).first()
            if consent_rec is not None and (
                consent_rec.consent_status != ConsentStatus.GRANTED
                or (
                    consent_rec.valid_until is not None
                    and consent_rec.valid_until <= timezone.now()
                )
            ):
                raise NextCareApiError(
                    code="CONSENT_WITHDRAWN",
                    message="Cannot release record when linked patient consent is withdrawn, denied, or expired.",
                    status_code=409,
                )
        if "identity_verified" in data:
            locked.identity_verified = bool(data["identity_verified"])
        if "authority_verified" in data:
            locked.authority_verified = bool(data["authority_verified"])
        if not (locked.identity_verified and locked.authority_verified):
            raise NextCareApiError(
                code="RELEASE_VERIFICATION_REQUIRED",
                message="Both identity_verified and authority_verified must be confirmed before release.",
                status_code=422,
            )

        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        locked.status = MrdRequestStatus.RELEASED
        locked.released_by = actor.user
        locked.released_at = now
        if "release_notes" in data:
            locked.release_notes = (data["release_notes"] or "").strip()
        locked.save()

        rec = MedicalRecordIndex.objects.select_for_update().get(id=locked.record_id)
        if rec.record_status not in (MrdRecordStatus.ARCHIVED, MrdRecordStatus.RETENTION_HOLD):
            rec.record_status = MrdRecordStatus.RELEASED
        rec.version += 1
        rec.updated_by = actor.user
        rec.save()

        _emit_mrd_outbox(
            event_type="mrd.record.released.v1",
            aggregate_type="MrdRecordRequest",
            aggregate_id=locked.id,
            payload={
                "request_id": str(locked.id),
                "request_number": locked.request_number,
                "record_id": str(rec.id),
                "patient_id": str(locked.patient_id),
                "requested_scope": locked.requested_scope,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        _record_access_log(
            request=request,
            actor=actor,
            access_type=MrdAccessType.REQUEST_RELEASE,
            record=rec,
            details={"request_number": locked.request_number, "scope": locked.requested_scope},
            audit_action="mrd.request.released",
        )
        transaction.on_commit(
            lambda rqid=locked.id, did=locked.department_id, cid=corr_id, ts=now: _safe_emit_mrd_realtime(
                event_type="mrd.request.updated",
                resource_type="mrd_record_request",
                resource_id=rqid,
                version=3,
                status_value=MrdRequestStatus.RELEASED,
                department_id=did,
                correlation_id=cid,
                occurred_at=ts,
            )
        )
        return 200, {"request_id": str(locked.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-MRD:request:release:{req_obj.id}",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    loaded = MrdRecordRequest.objects.select_related(
        "hospital", "record", "patient", "department", "consent_record", "released_by"
    ).get(id=body["request_id"])
    return loaded, replayed


def export_released_record(request, request_id_raw: str) -> dict[str, Any]:
    req_obj, actor = _get_authorized_request(
        request,
        request_id_raw,
        required_permissions=[("FR-MRD", "record_index", PermissionAction.EXPORT)],
    )
    with transaction.atomic():
        locked = MrdRecordRequest.objects.select_for_update().get(id=req_obj.id)
        if locked.status != MrdRequestStatus.RELEASED:
            raise NextCareApiError(
                code="REQUEST_NOT_RELEASED",
                message="Official record export is permitted only after authorized release.",
                status_code=409,
            )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        locked.export_count += 1
        locked.last_exported_at = now
        locked.save(update_fields=["export_count", "last_exported_at", "updated_at"])

        loaded_req = MrdRecordRequest.objects.select_related(
            "hospital",
            "record",
            "record__patient",
            "record__encounter",
            "record__admission",
            "released_by",
        ).get(id=locked.id)
        rec = loaded_req.record
        _emit_mrd_outbox(
            event_type="mrd.record.exported.v1",
            aggregate_type="MrdRecordRequest",
            aggregate_id=loaded_req.id,
            payload={
                "request_id": str(loaded_req.id),
                "request_number": loaded_req.request_number,
                "record_id": str(rec.id),
                "export_count": loaded_req.export_count,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        _record_access_log(
            request=request,
            actor=actor,
            access_type=MrdAccessType.RECORD_EXPORT,
            record=rec,
            details={
                "request_number": loaded_req.request_number,
                "export_count": loaded_req.export_count,
            },
            audit_action="mrd.record.exported",
        )

    return {
        "hospital": loaded_req.hospital,
        "request": loaded_req,
        "record": rec,
        "patient_summary": _patient_summary_dict(rec.patient),
        "clinical_summary": _build_clinical_summary_for_record(rec),
        "documents": list(rec.documents.select_related("classified_by").all()),
        "amendments": list(rec.amendments.select_related("amended_by").all()),
        "exported_at": now,
        "completeness_status": rec.completeness_status,
        "discharge_tracking_status": rec.discharge_tracking_status,
        "record_status": rec.record_status,
    }


def list_access_audit_logs_queryset(request):
    actor = resolve_mrd_actor_context(
        request,
        required_permissions=[("FR-MRD", "access_audit", PermissionAction.VIEW)],
        audit_resource_type="MrdAccessAuditLog",
    )
    qs = MrdAccessAuditLog.objects.select_related("record", "patient", "actor_user")
    if patient_id := (request.query_params.get("patient_id") or "").strip():
        qs = qs.filter(patient_id=parse_uuid_or_404(patient_id, "Patient"))
    if record_id := (request.query_params.get("record_id") or "").strip():
        qs = qs.filter(record_id=parse_uuid_or_404(record_id, "MedicalRecordIndex"))
    if access_type := (request.query_params.get("access_type") or "").strip():
        qs = qs.filter(access_type=access_type)
    if actor.hospital is not None:
        qs = qs.filter(
            Q(hospital=actor.hospital)
            | Q(hospital__isnull=True, record__hospital=actor.hospital)
        )
    return qs.order_by("-accessed_at", "id")


def list_mortuary_clearances_queryset(request):
    actor = resolve_mrd_actor_context(
        request,
        required_permissions=[("FR-MRD", "mortuary_clearance", PermissionAction.VIEW)],
        audit_resource_type="MrdMortuaryClearance",
    )
    qs = MrdMortuaryClearance.objects.select_related("record", "patient", "hospital").filter(
        hospital=actor.hospital
    )
    if status_val := (request.query_params.get("clearance_status") or "").strip():
        qs = qs.filter(clearance_status=status_val)
    if patient_id := (request.query_params.get("patient_id") or "").strip():
        qs = qs.filter(patient_id=parse_uuid_or_404(patient_id, "Patient"))
    return qs.order_by("-created_at", "id")


def _evaluate_mortuary_blockers(
    *,
    record: MedicalRecordIndex,
    emergency_visit,
    mlc_clearance_verified: bool,
) -> tuple[bool, bool, list[str]]:
    blockers: list[str] = []
    identity_ok = (
        record.patient.identity_status == IdentityStatus.VERIFIED
        and record.patient.merged_into_patient_id is None
    )
    if not identity_ok:
        blockers.append("PATIENT_IDENTITY_UNVERIFIED")

    death_doc_ok = False
    if record.admission_id is not None:
        dsum = DischargeSummary.objects.filter(admission_id=record.admission_id).first()
        if dsum is not None and dsum.is_finalized and dsum.discharge_type == DischargeType.EXPIRED:
            death_doc_ok = True
    if (
        not death_doc_ok
        and emergency_visit is not None
        and getattr(emergency_visit, "disposition_type", "") == "expired"
    ):
            death_doc_ok = True
    if not death_doc_ok:
        blockers.append("DEATH_DOCUMENTATION_UNVERIFIED")

    if record.is_mlc and not mlc_clearance_verified:
        blockers.append("MLC_CLEARANCE_REQUIRED")

    return death_doc_ok, identity_ok, blockers


def create_mortuary_clearance(
    request, data: dict[str, Any]
) -> tuple[MrdMortuaryClearance, bool]:
    record, actor = _get_authorized_record(
        request,
        str(data["record_id"]),
        required_permissions=[("FR-MRD", "mortuary_clearance", PermissionAction.APPROVE)],
    )
    emergency_visit = None
    if data.get("emergency_visit_id") is not None:
        from apps.emergency.models import EmergencyVisit

        emergency_visit = EmergencyVisit.objects.filter(
            id=data["emergency_visit_id"],
            hospital=actor.hospital,
            patient_id=record.patient_id,
        ).first()
        if emergency_visit is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="EmergencyVisit was not found for this patient.",
                status_code=404,
            )

    payload_for_hash = {
        "record_id": str(record.id),
        "emergency_visit_id": str(emergency_visit.id) if emergency_visit else None,
        "mlc_clearance_verified": bool(data.get("mlc_clearance_verified", False)),
        "clearance_notes": (data.get("clearance_notes") or "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        if MrdMortuaryClearance.objects.filter(record_id=record.id).exclude(
            clearance_status=MrdMortuaryClearanceStatus.REVOKED
        ).exists():
            raise NextCareApiError(
                code="MORTUARY_CLEARANCE_EXISTS",
                message="An active mortuary clearance evaluation already exists for this record.",
                status_code=409,
            )

        mlc_ok = bool(data.get("mlc_clearance_verified", False)) or not record.is_mlc
        death_ok, identity_ok, blockers = _evaluate_mortuary_blockers(
            record=record,
            emergency_visit=emergency_visit,
            mlc_clearance_verified=bool(data.get("mlc_clearance_verified", False)),
        )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        clr_num, _, _ = allocate_sequence_number(
            "MRD_MORTUARY_CLEARANCE", default_prefix="MRDMC", default_padding=6
        )
        is_cleared = len(blockers) == 0
        clearance = MrdMortuaryClearance.objects.create(
            clearance_number=clr_num,
            hospital=actor.hospital,
            record=record,
            patient=record.patient,
            encounter=record.encounter,
            admission=record.admission,
            emergency_visit=emergency_visit,
            clearance_status=(
                MrdMortuaryClearanceStatus.CLEARED
                if is_cleared
                else MrdMortuaryClearanceStatus.BLOCKED
            ),
            blocking_reasons=blockers,
            death_documentation_verified=death_ok,
            identity_verified=identity_ok,
            mlc_clearance_verified=mlc_ok,
            clearance_notes=(data.get("clearance_notes") or "").strip(),
            cleared_by=actor.user if is_cleared else None,
            cleared_at=now if is_cleared else None,
            created_by=actor.user,
        )
        _emit_mrd_outbox(
            event_type="mrd.mortuary_clearance.updated.v1",
            aggregate_type="MrdMortuaryClearance",
            aggregate_id=clearance.id,
            payload={
                "clearance_id": str(clearance.id),
                "clearance_number": clearance.clearance_number,
                "record_id": str(record.id),
                "patient_id": str(record.patient_id),
                "clearance_status": clearance.clearance_status,
                "blocking_reasons": blockers,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        _record_access_log(
            request=request,
            actor=actor,
            access_type=MrdAccessType.MORTUARY_CLEARANCE,
            record=record,
            details={"clearance_number": clearance.clearance_number, "status": clearance.clearance_status},
            audit_action="mrd.mortuary_clearance.evaluated",
        )
        transaction.on_commit(
            lambda cid=clearance.id, st=clearance.clearance_status, did=record.department_id, crid=corr_id, ts=now: _safe_emit_mrd_realtime(
                event_type="mrd.mortuary_clearance.updated",
                resource_type="mrd_mortuary_clearance",
                resource_id=cid,
                version=1,
                status_value=st,
                department_id=did,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
        return 201, {"clearance_id": str(clearance.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-MRD:mortuary_clearance:create:{record.id}",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    loaded = MrdMortuaryClearance.objects.select_related("record", "patient", "hospital").get(
        id=body["clearance_id"]
    )
    return loaded, replayed


def decide_mortuary_clearance(
    request, clearance_id_raw: str, data: dict[str, Any]
) -> tuple[MrdMortuaryClearance, bool]:
    clr_uuid = parse_uuid_or_404(clearance_id_raw, "MrdMortuaryClearance")
    actor = resolve_mrd_actor_context(
        request,
        required_permissions=[("FR-MRD", "mortuary_clearance", PermissionAction.APPROVE)],
        audit_resource_type="MrdMortuaryClearance",
        audit_resource_id=clr_uuid,
    )
    clr = (
        MrdMortuaryClearance.objects.select_related("record", "patient", "hospital")
        .filter(id=clr_uuid, hospital=actor.hospital)
        .first()
    )
    if clr is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Mortuary clearance was not found.", status_code=404
        )
    _assert_actor_record_scope(
        request,
        actor,
        clr.record,
        required_permissions=[("FR-MRD", "mortuary_clearance", PermissionAction.APPROVE)],
    )

    decision = data["decision"]
    payload_for_hash = {
        "clearance_id": str(clr.id),
        "decision": decision,
        "mlc_clearance_verified": data.get("mlc_clearance_verified"),
        "clearance_notes": (data.get("clearance_notes") or "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        locked = MrdMortuaryClearance.objects.select_for_update().get(id=clr.id)
        loaded_clr = MrdMortuaryClearance.objects.select_related(
            "record", "record__patient", "emergency_visit"
        ).get(id=locked.id)
        if locked.clearance_status == MrdMortuaryClearanceStatus.REVOKED:
            raise NextCareApiError(
                code="INVALID_CLEARANCE_STATE",
                message="Revoked mortuary clearance cannot be modified.",
                status_code=409,
            )
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()

        if decision == "revoke":
            locked.clearance_status = MrdMortuaryClearanceStatus.REVOKED
        elif decision == "block":
            locked.clearance_status = MrdMortuaryClearanceStatus.BLOCKED
            if not locked.blocking_reasons:
                locked.blocking_reasons = ["MANUALLY_BLOCKED_BY_MRD"]
            locked.cleared_by = None
            locked.cleared_at = None
        else:
            mlc_flag = (
                bool(data["mlc_clearance_verified"])
                if "mlc_clearance_verified" in data
                else locked.mlc_clearance_verified
            )
            death_ok, identity_ok, blockers = _evaluate_mortuary_blockers(
                record=loaded_clr.record,
                emergency_visit=loaded_clr.emergency_visit,
                mlc_clearance_verified=mlc_flag,
            )
            if blockers:
                raise NextCareApiError(
                    code="MORTUARY_CLEARANCE_BLOCKED",
                    message=f"Cannot clear mortuary handoff due to blockers: {', '.join(blockers)}",
                    status_code=409,
                )
            locked.death_documentation_verified = death_ok
            locked.identity_verified = identity_ok
            locked.mlc_clearance_verified = mlc_flag or (not loaded_clr.record.is_mlc)
            locked.blocking_reasons = []
            locked.clearance_status = MrdMortuaryClearanceStatus.CLEARED
            locked.cleared_by = actor.user
            locked.cleared_at = now

        if "clearance_notes" in data:
            locked.clearance_notes = (data["clearance_notes"] or "").strip()
        locked.save()
        _emit_mrd_outbox(
            event_type="mrd.mortuary_clearance.updated.v1",
            aggregate_type="MrdMortuaryClearance",
            aggregate_id=locked.id,
            payload={
                "clearance_id": str(locked.id),
                "clearance_number": locked.clearance_number,
                "record_id": str(locked.record_id),
                "clearance_status": locked.clearance_status,
                "blocking_reasons": locked.blocking_reasons,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        _record_access_log(
            request=request,
            actor=actor,
            access_type=MrdAccessType.MORTUARY_CLEARANCE,
            record=locked.record,
            details={"clearance_number": locked.clearance_number, "decision": decision},
            audit_action=f"mrd.mortuary_clearance.{decision}",
        )
        return 200, {"clearance_id": str(locked.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope=f"FR-MRD:mortuary_clearance:decide:{clr.id}",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    loaded = MrdMortuaryClearance.objects.select_related("record", "patient", "hospital").get(
        id=body["clearance_id"]
    )
    return loaded, replayed
