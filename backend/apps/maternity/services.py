import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from django.apps import apps as django_apps
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.administration.models import Department, HospitalProfile, ServiceCatalog
from apps.administration.services import (
    IST_ZONE,
    allocate_sequence_number,
    allocate_uhid,
    resolve_active_tariff,
)
from apps.appointments.models import DoctorProfile, VisitType
from apps.audit.models import AuditOutcome
from apps.beds.contracts import allocate_bed_for_admission, release_bed_for_discharge
from apps.beds.models import Bed, WardType
from apps.blood_bank.models import BloodRequest
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import execute_idempotent_operation
from apps.common.realtime import emit_workspace_event, validate_realtime_envelope
from apps.emr.models import (
    ClinicalNote,
    ClinicalNoteVersion,
    NoteStatus,
    NoteType,
    NoteVersionApprovalStatus,
)
from apps.iam.models import PermissionAction, RolePermission, ScopeType, WorkspaceGrant
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.ipd.contracts import (
    admit_patient_to_maternity_contract,
    complete_ipd_discharge_from_maternity_contract,
    post_external_inpatient_charge,
    require_specialty_bed_match,
    validate_admission_for_specialty_handoff,
)
from apps.ipd.models import (
    Admission,
    AdmissionProgressNote,
    AdmissionSource,
    DischargeType,
    IpdChargeType,
    IpdProgressNoteType,
)
from apps.notifications.models import Notification, NotificationPriority
from apps.nursing.models import (
    AssessmentType,
    CareSetting,
    NursingAssessment,
    NursingAssessmentStatus,
)
from apps.opd.models import (
    ConsultationServiceSnapshotStatus,
    Encounter,
    EncounterStatus,
)
from apps.patients.models import (
    IdentityStatus,
    Patient,
    PatientGuardian,
    PatientType,
    RegistrationSource,
    SexAtRegistration,
)

from .contracts import validate_bbk_fulfillment_contract_available
from .models import (
    ACTIVE_MATERNITY_EPISODE_STATUSES,
    TERMINAL_MATERNITY_EPISODE_STATUSES,
    LabourDeliveryRecord,
    MaternityBillingTrace,
    MaternityBloodBankLink,
    MaternityEpisode,
    MaternityEpisodeStatus,
    MaternityPostnatalCheck,
    MaternityRiskCategory,
    NewbornCareStatus,
    NewbornDeliveryOutcome,
    NewbornRecord,
    PostnatalSubjectType,
)

logger = logging.getLogger("nextcare.maternity")

HOSPITAL_SCOPED_MATERNITY_ROLES = frozenset({"R-01", "R-02", "R-10", "R-15"})
CLINICAL_MATERNITY_ROLES = frozenset({"R-01", "R-03", "R-04"})
DISALLOWED_MATERNITY_WARD_TYPES = frozenset({WardType.ICU, WardType.NICU_PICU})


@dataclass(frozen=True)
class MaternityActorContext:
    user: Any
    grant: WorkspaceGrant
    role_code: str
    hospital: HospitalProfile
    department_id: uuid.UUID | None
    is_hospital_scoped: bool


def _parse_uuid_or_404(raw_id: Any, label: str = "Resource") -> uuid.UUID:
    if isinstance(raw_id, uuid.UUID):
        return raw_id
    try:
        return uuid.UUID(str(raw_id))
    except (TypeError, ValueError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message=f"{label} was not found.", status_code=404
        ) from exc


def resolve_maternity_actor_context(
    request,
    *,
    required_permissions: list[tuple[str, str, str]] | None = None,
    target_department_id: uuid.UUID | None = None,
    audit_resource_type: str = "MaternityEpisode",
    audit_resource_id: uuid.UUID | None = None,
) -> MaternityActorContext:
    user = getattr(request, "user", None)
    grant = getattr(request, "active_grant", None)
    if grant is None and user is not None and getattr(user, "is_authenticated", False):
        session = getattr(request, "auth", None)
        if session is not None:
            grant = (
                active_grants_for_user(user)
                .select_related(
                    "workspace",
                    "user_role__role",
                    "user_role__department",
                    "user_role__department__hospital",
                )
                .filter(id=session.active_grant_id)
                .first()
            )
    if grant is None or not user or not user.is_active:
        raise PermissionDenied("Active workspace grant is required.")

    role_code = grant.user_role.role.code
    dept = grant.user_role.department
    if dept is not None:
        hospital = dept.hospital
        if not hospital or not hospital.is_active:
            raise NextCareApiError(
                code="HOSPITAL_NOT_CONFIGURED",
                message="Department hospital is inactive or not configured.",
                status_code=409,
            )
    else:
        active_hospitals = list(
            HospitalProfile.objects.filter(is_active=True).order_by("created_at")[:2]
        )
        if not active_hospitals:
            raise NextCareApiError(
                code="HOSPITAL_NOT_CONFIGURED",
                message="No active HospitalProfile is configured.",
                status_code=409,
            )
        if len(active_hospitals) > 1:
            record_audit_event(
                request=request,
                actor_user=user,
                actor_role_code=role_code,
                action="auth.permission_denied",
                module_code="FR-MAT",
                resource_type=audit_resource_type,
                resource_id=audit_resource_id,
                outcome=AuditOutcome.DENIED,
                reason="ambiguous_hospital_scope_without_department",
            )
            raise PermissionDenied(
                "Hospital scope is ambiguous when multiple hospitals are active without a department assignment."
            )
        hospital = active_hospitals[0]

    is_hospital_scoped = role_code in HOSPITAL_SCOPED_MATERNITY_ROLES or RolePermission.objects.filter(
        role_id=grant.user_role.role_id,
        scope_type=ScopeType.HOSPITAL,
        permission__module_code="FR-MAT",
    ).exists()

    effective_department_id = (
        target_department_id
        if target_department_id is not None
        else (dept.id if dept is not None else None)
    )
    if required_permissions:
        authorized = any(
            has_scoped_permission(
                user,
                grant,
                module_code=mod,
                resource_code=res,
                action=act,
                department_id=effective_department_id,
            )
            for mod, res, act in required_permissions
        )
        if not authorized:
            record_audit_event(
                request=request,
                actor_user=user,
                actor_role_code=role_code,
                action="auth.permission_denied",
                module_code="FR-MAT",
                resource_type=audit_resource_type,
                resource_id=audit_resource_id,
                outcome=AuditOutcome.DENIED,
                reason="missing_maternity_permission_or_scope",
            )
            raise PermissionDenied(
                "Required FR-MAT permission or department scope is not granted."
            )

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
            module_code="FR-MAT",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason="department_scope_mismatch",
        )
        raise PermissionDenied("Target maternity record belongs to another department.")

    return MaternityActorContext(
        user=user,
        grant=grant,
        role_code=role_code,
        hospital=hospital,
        department_id=dept.id if dept else None,
        is_hospital_scoped=is_hospital_scoped,
    )


def actor_can_access_newborns(
    actor: MaternityActorContext,
    *,
    department_id: uuid.UUID | None = None,
    action: str = PermissionAction.VIEW,
) -> bool:
    return has_scoped_permission(
        actor.user,
        actor.grant,
        module_code="FR-MAT",
        resource_code="newborn",
        action=action,
        department_id=(
            department_id if department_id is not None else actor.department_id
        ),
    )


def _safe_emit_mat_realtime(
    *,
    workspace_slug: str,
    event_type: str,
    resource_type: str,
    resource_id: uuid.UUID,
    version: int,
    status_value: str,
    department_id: uuid.UUID | None,
    correlation_id: uuid.UUID,
    occurred_at: datetime,
) -> None:
    """Emit zero-PHI Maternity realtime event without failing committed transactions."""
    if department_id is None:
        return
    try:
        envelope = validate_realtime_envelope(
            {
                "event_id": str(uuid.uuid4()),
                "event_type": event_type,
                "schema_version": 1,
                "resource_type": resource_type,
                "resource_id": str(resource_id),
                "version": version,
                "occurred_at": occurred_at.isoformat(),
                "correlation_id": str(correlation_id),
                "department_id": str(department_id),
                "status": status_value,
            }
        )
        emit_workspace_event(f"workspace_{workspace_slug}", envelope)
    except Exception as exc:
        logger.warning("Maternity realtime dispatch skipped after non-fatal error: %s", exc)


def _try_notify_mat_event(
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
    priority: str = NotificationPriority.NORMAL,
    action_path: str = "/maternity",
) -> None:
    try:
        grants = WorkspaceGrant.objects.select_related(
            "user_role", "user_role__role", "user_role__user"
        ).filter(
            workspace__slug=workspace_slug,
            revoked_at__isnull=True,
            user_role__is_active=True,
            user_role__user__is_active=True,
        )
        if department_id is not None:
            grants = grants.filter(
                Q(user_role__department_id=department_id)
                | Q(user_role__role__code__in=["R-01", "R-02"])
            )
        recipient_ids = list(grants.values_list("user_role__user_id", flat=True).distinct())
        if not recipient_ids:
            return
        with transaction.atomic():
            Notification.objects.bulk_create(
                [
                    Notification(
                        recipient_user_id=uid,
                        event_key=event_key[:180],
                        event_type=event_type[:100],
                        module_code="FR-MAT",
                        resource_type=resource_type[:80],
                        resource_id=resource_id,
                        workspace_slug=workspace_slug[:60],
                        department_id=department_id,
                        title=title[:160],
                        message=message[:400],
                        priority=priority,
                        action_path=action_path[:200],
                        correlation_id=correlation_id,
                        created_by=created_by,
                    )
                    for uid in recipient_ids
                ],
                ignore_conflicts=True,
            )
    except Exception as exc:
        logger.warning("Maternity notification creation skipped: %s", exc)


def _emit_mat_outbox(
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    payload: dict[str, Any],
    correlation_id: uuid.UUID,
    occurred_at: datetime | None = None,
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


def _episode_base_queryset():
    return MaternityEpisode.objects.select_related(
        "hospital",
        "mother_patient",
        "admission",
        "encounter",
        "department",
        "attending_obstetrician",
        "attending_obstetrician__user",
        "current_bed",
        "current_bed__ward",
        "active_bed_allocation",
        "labour_record",
        "labour_record__delivered_by",
        "labour_record__delivered_by__user",
        "labour_record__recorded_by",
    ).prefetch_related(
        "newborns__newborn_patient",
        "newborns__mother_patient",
        "newborns__crib_bed",
        "newborns__recorded_by",
        "postnatal_checks__recorded_by",
        "billing_traces__service",
        "blood_requests__blood_request",
    )


def list_maternity_episodes_queryset(
    actor: MaternityActorContext,
    *,
    status_filter: str | None = None,
    department_id: uuid.UUID | None = None,
    risk_category: str | None = None,
    search: str | None = None,
):
    qs = _episode_base_queryset().filter(hospital=actor.hospital)
    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            return qs.none()
        qs = qs.filter(department_id=actor.department_id)
    elif department_id is not None:
        qs = qs.filter(department_id=department_id)

    if status_filter:
        qs = qs.filter(status=status_filter)
    if risk_category:
        qs = qs.filter(risk_category=risk_category)
    if search:
        term = search.strip()
        if term:
            qs = qs.filter(
                Q(episode_number__icontains=term)
                | Q(mother_patient__uhid__icontains=term)
                | Q(mother_patient__first_name__icontains=term)
                | Q(mother_patient__last_name__icontains=term)
                | Q(admission__admission_number__icontains=term)
            )
    return qs


def get_authorized_maternity_episode(
    request,
    episode_id: Any,
    *,
    required_permissions: list[tuple[str, str, str]] | None = None,
) -> tuple[MaternityActorContext, MaternityEpisode]:
    parsed_id = _parse_uuid_or_404(episode_id, "Maternity episode")
    actor = resolve_maternity_actor_context(
        request,
        required_permissions=required_permissions,
        audit_resource_type="MaternityEpisode",
    )
    preview = (
        _episode_base_queryset()
        .filter(id=parsed_id, hospital=actor.hospital)
        .first()
    )
    if preview is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Maternity episode was not found.",
            status_code=404,
        )
    actor = resolve_maternity_actor_context(
        request,
        required_permissions=required_permissions,
        target_department_id=preview.department_id,
        audit_resource_type="MaternityEpisode",
        audit_resource_id=preview.id,
    )
    return actor, preview


def get_authorized_newborn(
    request,
    newborn_id: Any,
    *,
    required_permissions: list[tuple[str, str, str]] | None = None,
) -> tuple[MaternityActorContext, NewbornRecord]:
    parsed_id = _parse_uuid_or_404(newborn_id, "Newborn record")
    actor = resolve_maternity_actor_context(
        request,
        required_permissions=required_permissions,
        audit_resource_type="NewbornRecord",
    )
    preview = (
        NewbornRecord.objects.select_related(
            "hospital",
            "episode",
            "episode__department",
            "labour_record",
            "mother_patient",
            "newborn_patient",
            "newborn_encounter",
            "mother_guardian_record",
            "crib_bed",
            "crib_allocation",
            "recorded_by",
        )
        .filter(id=parsed_id, hospital=actor.hospital)
        .first()
    )
    if preview is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Newborn record was not found.",
            status_code=404,
        )
    actor = resolve_maternity_actor_context(
        request,
        required_permissions=required_permissions,
        target_department_id=preview.episode.department_id,
        audit_resource_type="NewbornRecord",
        audit_resource_id=preview.id,
    )
    return actor, preview


def _resolve_maternity_department(
    actor: MaternityActorContext, raw_department_id: uuid.UUID | None
) -> Department:
    if raw_department_id is not None:
        dept = Department.objects.filter(id=raw_department_id, hospital=actor.hospital).first()
    elif actor.department_id is not None:
        dept = Department.objects.filter(id=actor.department_id, hospital=actor.hospital).first()
    else:
        dept = Department.objects.filter(
            hospital=actor.hospital, code="MAT", is_active=True
        ).first() or Department.objects.filter(
            hospital=actor.hospital, is_active=True, is_clinical=True
        ).order_by("code").first()
    if dept is None or not dept.is_active or not dept.is_clinical:
        raise NextCareApiError(
            code="INVALID_DEPARTMENT",
            message="A valid active clinical department is required for maternity admission.",
            status_code=400,
        )
    return dept


def _resolve_maternity_doctor(
    actor: MaternityActorContext, raw_doctor_id: uuid.UUID | None
) -> DoctorProfile:
    if raw_doctor_id is not None:
        doc = DoctorProfile.objects.select_related("user", "department").filter(
            id=raw_doctor_id, user__is_active=True
        ).first()
    else:
        doc = DoctorProfile.objects.select_related("user", "department").filter(
            user=actor.user, user__is_active=True
        ).first()
    if doc is None:
        raise NextCareApiError(
            code="DOCTOR_NOT_FOUND",
            message="Active attending obstetrician DoctorProfile is required.",
            status_code=400,
        )
    if doc.department is None or doc.department.hospital_id != actor.hospital.id:
        raise NextCareApiError(
            code="INVALID_DOCTOR_HOSPITAL",
            message="Selected obstetrician must belong to an active department in the current hospital.",
            status_code=409,
        )
    return doc


def _validate_maternal_patient_eligible(patient: Patient) -> None:
    if patient.identity_status == IdentityStatus.MERGED:
        raise NextCareApiError(
            code="PATIENT_MERGED",
            message="Merged patient identities cannot be admitted for maternity care.",
            status_code=409,
        )
    if patient.sex_at_registration == SexAtRegistration.MALE:
        raise NextCareApiError(
            code="INVALID_MATERNAL_PATIENT",
            message="Patient sex at registration is incompatible with maternal admission.",
            status_code=409,
        )


def _create_emr_final_note(
    *,
    encounter: Encounter,
    patient: Patient,
    actor_user,
    now: datetime,
    content: dict[str, Any],
    note_type: str = NoteType.PROGRESS,
) -> ClinicalNote:
    note = ClinicalNote.objects.create(
        encounter=encounter,
        patient=patient,
        note_type=note_type,
        note_status=NoteStatus.FINAL,
        current_version=1,
        created_by=actor_user,
        finalized_by=actor_user,
        finalized_at=now,
    )
    ClinicalNoteVersion.objects.create(
        clinical_note=note,
        version_number=1,
        content=content,
        author=actor_user,
        recorded_at=now,
        approval_status=NoteVersionApprovalStatus.FINAL,
    )
    return note


def admit_maternity_episode(request, data: dict[str, Any]) -> tuple[MaternityEpisode, bool]:
    actor = resolve_maternity_actor_context(
        request,
        required_permissions=[("FR-MAT", "admission", PermissionAction.CREATE)],
        audit_resource_type="MaternityEpisode",
    )
    correlation_id = getattr(request, "correlation_id", uuid.uuid4())
    now = timezone.now()

    def _work() -> tuple[int, dict[str, Any]]:
        adm_id = data.get("admission_id")
        if adm_id is not None:
            existing_adm = validate_admission_for_specialty_handoff(
                admission_id=adm_id, hospital_id=actor.hospital.id, take_ownership=True
            )
            resolve_maternity_actor_context(
                request,
                required_permissions=[("FR-MAT", "admission", PermissionAction.CREATE)],
                target_department_id=existing_adm.department_id,
                audit_resource_type="Admission",
                audit_resource_id=existing_adm.id,
            )
            Patient.objects.select_for_update().order_by().only("id").get(
                id=existing_adm.patient_id
            )
            mother = Patient.objects.get(id=existing_adm.patient_id)
            _validate_maternal_patient_eligible(mother)
            if (
                MaternityEpisode.objects.filter(admission=existing_adm).exists()
                or MaternityEpisode.objects.filter(
                    mother_patient=mother,
                    status__in=list(ACTIVE_MATERNITY_EPISODE_STATUSES),
                ).exists()
            ):
                raise NextCareApiError(
                    code="DUPLICATE_ACTIVE_MATERNITY_EPISODE",
                    message=f"Patient {mother.uhid} already has an active maternity episode.",
                    status_code=409,
                )
            dept = existing_adm.department
            attending_doc = (
                _resolve_maternity_doctor(actor, data.get("attending_obstetrician_id"))
                if data.get("attending_obstetrician_id")
                else existing_adm.attending_doctor
            )
            adm = existing_adm
            encounter = existing_adm.encounter
        else:
            pat_id = data.get("patient_id")
            if pat_id is None:
                raise ValidationError(
                    {"patient_id": ["Provide admission_id or patient_id."]}
                )
            mother_preview = Patient.objects.filter(
                id=pat_id, hospital=actor.hospital
            ).first()
            if mother_preview is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Mother patient record was not found.",
                    status_code=404,
                )
            Patient.objects.select_for_update().order_by().only("id").get(
                id=mother_preview.id
            )
            mother = Patient.objects.get(id=mother_preview.id)
            _validate_maternal_patient_eligible(mother)
            if MaternityEpisode.objects.filter(
                mother_patient=mother,
                status__in=list(ACTIVE_MATERNITY_EPISODE_STATUSES),
            ).exists():
                raise NextCareApiError(
                    code="DUPLICATE_ACTIVE_MATERNITY_EPISODE",
                    message=f"Patient {mother.uhid} already has an active maternity episode.",
                    status_code=409,
                )
            dept = _resolve_maternity_department(actor, data.get("department_id"))
            resolve_maternity_actor_context(
                request,
                required_permissions=[("FR-MAT", "admission", PermissionAction.CREATE)],
                target_department_id=dept.id,
                audit_resource_type="MaternityEpisode",
            )
            attending_doc = _resolve_maternity_doctor(
                actor, data.get("attending_obstetrician_id")
            )

            bed_id = data.get("bed_id")
            if bed_id is not None:
                bed_preview = (
                    Bed.objects.select_related("ward")
                    .filter(id=bed_id, hospital=actor.hospital)
                    .first()
                )
                if bed_preview is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Selected maternity bed was not found.",
                        status_code=404,
                    )
                if bed_preview.ward.ward_type in DISALLOWED_MATERNITY_WARD_TYPES:
                    raise NextCareApiError(
                        code="INVALID_MATERNITY_BED",
                        message="ICU/NICU beds cannot be assigned for routine maternal admission.",
                        status_code=409,
                    )

            enc_id = data.get("encounter_id")
            if enc_id is not None:
                encounter = Encounter.objects.filter(
                    id=enc_id, patient=mother
                ).first()
                if encounter is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Encounter was not found for maternal patient.",
                        status_code=404,
                    )
            else:
                enc_num, _, _ = allocate_sequence_number(
                    "ENCOUNTER", default_prefix="ENC", default_padding=6
                )
                encounter = Encounter.objects.create(
                    encounter_number=enc_num,
                    patient=mother,
                    doctor=attending_doc,
                    department=dept,
                    consultation_service_snapshot_status=ConsultationServiceSnapshotStatus.UNCONFIGURED,
                    consultation_service_snapshot_at=now,
                    visit_type=VisitType.NEW,
                    status=EncounterStatus.IN_PROGRESS,
                    reason=data["admission_indication"][:300],
                    started_at=now,
                    created_by=actor.user,
                )

            adm = admit_patient_to_maternity_contract(
                request=request,
                hospital=actor.hospital,
                patient=mother,
                target_department=dept,
                attending_doctor=attending_doc,
                admission_source=AdmissionSource.DIRECT_INPATIENT,
                provisional_diagnosis=data["admission_indication"],
                chief_complaint=data["admission_indication"],
                clinical_summary=data.get("antenatal_notes", ""),
                encounter=encounter,
                bed_id=bed_id,
                bed_exception_approved=bool(data.get("bed_exception_approved")),
                bed_exception_reason=data.get("bed_exception_reason", ""),
                isolation_required=bool(data.get("isolation_required")),
                actor_user=actor.user,
                actor_role_code=actor.role_code,
                correlation_id=correlation_id,
            )

        ep_num, _, _ = allocate_sequence_number(
            "MATERNITY_EPISODE", default_prefix="MAT", default_padding=6
        )
        try:
            with transaction.atomic():
                ep = MaternityEpisode.objects.create(
                    episode_number=ep_num,
                    hospital=actor.hospital,
                    mother_patient=mother,
                    admission=adm,
                    encounter=encounter,
                    department=dept,
                    attending_obstetrician=attending_doc,
                    current_bed=adm.current_bed,
                    active_bed_allocation=adm.active_bed_allocation,
                    gravida=data["gravida"],
                    para=data["para"],
                    living_children=data["living_children"],
                    abortions=data["abortions"],
                    lmp_date=data.get("lmp_date"),
                    edd_date=data.get("edd_date"),
                    gestational_age_weeks=data.get("gestational_age_weeks"),
                    gestational_age_days=data.get("gestational_age_days"),
                    fetus_count_expected=data["fetus_count_expected"],
                    presentation=data.get("presentation", ""),
                    maternal_blood_group=data.get("maternal_blood_group") or mother.blood_group,
                    rh_status=data["rh_status"],
                    risk_category=data["risk_category"],
                    high_risk_factors=data.get("high_risk_factors", ""),
                    antenatal_notes=data.get("antenatal_notes", ""),
                    admission_indication=data["admission_indication"].strip(),
                    status=MaternityEpisodeStatus.ANTENATAL_ADMITTED,
                    admitted_at=now,
                    created_by=actor.user,
                    updated_by=actor.user,
                )
        except IntegrityError as exc:
            raise NextCareApiError(
                code="DUPLICATE_ACTIVE_MATERNITY_EPISODE",
                message=f"Mother {mother.uhid} already has an active maternity episode.",
                status_code=409,
            ) from exc

        _emit_mat_outbox(
            event_type="maternity.episode.admitted.v1",
            aggregate_type="MaternityEpisode",
            aggregate_id=ep.id,
            payload={
                "episode_id": str(ep.id),
                "episode_number": ep.episode_number,
                "mother_patient_id": str(mother.id),
                "admission_id": str(adm.id),
                "department_id": str(dept.id),
                "status": ep.status,
                "risk_category": ep.risk_category,
                "admitted_at": now.isoformat(),
            },
            correlation_id=correlation_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="mat.episode.admitted",
            module_code="FR-MAT",
            resource_type="MaternityEpisode",
            resource_id=ep.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "episode_number": ep.episode_number,
                "mother_patient_id": str(mother.id),
                "admission_id": str(adm.id),
                "status": ep.status,
            },
        )
        _try_notify_mat_event(
            workspace_slug="maternity",
            event_type="maternity.episode.admitted",
            event_key=f"mat-ep-admit-{ep.id}",
            title=f"Maternity Admission {ep.episode_number}",
            message=f"Maternal admission recorded in {dept.name} (G{ep.gravida}P{ep.para}).",
            resource_type="maternity_episode",
            resource_id=ep.id,
            department_id=dept.id,
            correlation_id=correlation_id,
            created_by=actor.user,
            priority=(
                NotificationPriority.URGENT
                if ep.risk_category in (MaternityRiskCategory.HIGH_RISK, MaternityRiskCategory.CRITICAL)
                else NotificationPriority.NORMAL
            ),
        )
        transaction.on_commit(
            lambda eid=ep.id, ever=ep.version, est=ep.status, did=dept.id: (
                _safe_emit_mat_realtime(
                    workspace_slug="maternity",
                    event_type="maternity.episode.updated",
                    resource_type="maternity_episode",
                    resource_id=eid,
                    version=ever,
                    status_value=est,
                    department_id=did,
                    correlation_id=correlation_id,
                    occurred_at=now,
                )
            )
        )
        return 201, {"episode_id": str(ep.id)}

    _, body, replayed = execute_idempotent_operation(
        scope="maternity:episodes:create",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=data,
        work_fn=_work,
    )
    return _episode_base_queryset().get(id=body["episode_id"]), replayed


_ALLOWED_EPISODE_TRANSITIONS: dict[str, frozenset[str]] = {
    MaternityEpisodeStatus.ANTENATAL_ADMITTED: frozenset(
        {
            MaternityEpisodeStatus.ANTENATAL_ADMITTED,
            MaternityEpisodeStatus.IN_LABOUR,
            MaternityEpisodeStatus.DELIVERED_POSTNATAL,
        }
    ),
    MaternityEpisodeStatus.IN_LABOUR: frozenset(
        {
            MaternityEpisodeStatus.IN_LABOUR,
            MaternityEpisodeStatus.DELIVERED_POSTNATAL,
        }
    ),
    MaternityEpisodeStatus.DELIVERED_POSTNATAL: frozenset(
        {MaternityEpisodeStatus.DELIVERED_POSTNATAL}
    ),
}


def update_maternity_episode(
    request, episode_id: Any, data: dict[str, Any]
) -> MaternityEpisode:
    actor, ep = get_authorized_maternity_episode(
        request,
        episode_id,
        required_permissions=[("FR-MAT", "admission", PermissionAction.UPDATE)],
    )
    correlation_id = getattr(request, "correlation_id", uuid.uuid4())
    now = timezone.now()
    with transaction.atomic():
        MaternityEpisode.objects.select_for_update().order_by().only("id").get(id=ep.id)
        ep = _episode_base_queryset().get(id=ep.id)
        if ep.status in TERMINAL_MATERNITY_EPISODE_STATUSES:
            raise NextCareApiError(
                code="INVALID_MATERNITY_STATE",
                message=f"Maternity episode {ep.episode_number} is closed ('{ep.status}').",
                status_code=409,
            )
        next_status = data.get("status")
        if next_status is not None and next_status != ep.status:
            allowed_targets = _ALLOWED_EPISODE_TRANSITIONS.get(ep.status, frozenset())
            if next_status not in allowed_targets:
                raise NextCareApiError(
                    code="INVALID_MATERNITY_STATE",
                    message=f"Maternity episode {ep.episode_number} cannot transition backwards from '{ep.status}' to '{next_status}'.",
                    status_code=409,
                )
        prev_risk = ep.risk_category
        before = {"status": ep.status, "risk_category": ep.risk_category, "version": ep.version}
        for field in (
            "status",
            "risk_category",
            "gestational_age_weeks",
            "gestational_age_days",
            "fetus_count_expected",
            "presentation",
            "maternal_blood_group",
            "rh_status",
            "high_risk_factors",
            "antenatal_notes",
        ):
            if field in data:
                setattr(ep, field, data[field])
        if ep.status == MaternityEpisodeStatus.IN_LABOUR and ep.labour_started_at is None:
            ep.labour_started_at = now
        ep.version += 1
        ep.updated_by = actor.user
        ep.save()
        if (
            ep.risk_category in (MaternityRiskCategory.HIGH_RISK, MaternityRiskCategory.CRITICAL)
            and ep.risk_category != prev_risk
        ):
            _try_notify_mat_event(
                workspace_slug="maternity",
                event_type="maternity.episode.risk_escalated",
                event_key=f"mat-risk-{ep.id}-v{ep.version}",
                title=f"Obstetric Risk Escalated: {ep.episode_number}",
                message=f"Risk category updated from {prev_risk} to {ep.risk_category}.",
                resource_type="maternity_episode",
                resource_id=ep.id,
                department_id=ep.department_id,
                correlation_id=correlation_id,
                created_by=actor.user,
                priority=NotificationPriority.URGENT,
            )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="mat.episode.updated",
            module_code="FR-MAT",
            resource_type="MaternityEpisode",
            resource_id=ep.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot=before,
            after_snapshot={
                "status": ep.status,
                "risk_category": ep.risk_category,
                "version": ep.version,
            },
        )
        transaction.on_commit(
            lambda eid=ep.id, ever=ep.version, est=ep.status, did=ep.department_id: (
                _safe_emit_mat_realtime(
                    workspace_slug="maternity",
                    event_type="maternity.episode.updated",
                    resource_type="maternity_episode",
                    resource_id=eid,
                    version=ever,
                    status_value=est,
                    department_id=did,
                    correlation_id=correlation_id,
                    occurred_at=now,
                )
            )
        )
    return _episode_base_queryset().get(id=ep.id)


def upsert_labour_delivery_record(
    request, episode_id: Any, data: dict[str, Any]
) -> tuple[LabourDeliveryRecord, bool]:
    actor, ep = get_authorized_maternity_episode(
        request,
        episode_id,
        required_permissions=[
            ("FR-MAT", "labour", PermissionAction.CREATE),
            ("FR-MAT", "labour", PermissionAction.UPDATE),
        ],
    )
    correlation_id = getattr(request, "correlation_id", uuid.uuid4())
    now = timezone.now()
    with transaction.atomic():
        MaternityEpisode.objects.select_for_update().order_by().only("id").get(id=ep.id)
        ep = _episode_base_queryset().get(id=ep.id)
        if ep.status in TERMINAL_MATERNITY_EPISODE_STATUSES:
            raise NextCareApiError(
                code="INVALID_MATERNITY_STATE",
                message=f"Maternity episode {ep.episode_number} is '{ep.status}' and cannot modify labour/delivery.",
                status_code=409,
            )

        delivered_by = _resolve_maternity_doctor(
            actor, data.get("delivered_by_id") or ep.attending_obstetrician_id
        )
        existing = getattr(ep, "labour_record", None)
        created = existing is None
        labour_started_at = data.get("labour_started_at") or (
            existing.labour_started_at if existing is not None else now
        )
        delivery_completed_at = (
            data.get("delivery_completed_at")
            if "delivery_completed_at" in data and data.get("delivery_completed_at") is not None
            else (existing.delivery_completed_at if existing is not None else None)
        )
        effective_delivery_mode = (
            data.get("delivery_mode")
            if data.get("delivery_mode")
            else (existing.delivery_mode if existing is not None else None)
        )
        if delivery_completed_at is not None and not effective_delivery_mode:
            raise ValidationError(
                {
                    "delivery_mode": [
                        "delivery_mode is required when recording completed delivery."
                    ]
                }
            )
        if delivery_completed_at is not None and delivery_completed_at < labour_started_at:
            raise ValidationError(
                {
                    "delivery_completed_at": [
                        "delivery_completed_at cannot precede labour_started_at."
                    ]
                }
            )

        if existing is None:
            del_num, _, _ = allocate_sequence_number(
                "MATERNITY_DELIVERY", default_prefix="MATDEL", default_padding=6
            )
            record = LabourDeliveryRecord.objects.create(
                delivery_number=del_num,
                episode=ep,
                hospital=ep.hospital,
                mother_patient=ep.mother_patient,
                labour_onset_type=data["labour_onset_type"],
                labour_started_at=labour_started_at,
                membranes_ruptured_at=data.get("membranes_ruptured_at"),
                full_dilation_at=data.get("full_dilation_at"),
                delivery_completed_at=delivery_completed_at,
                delivery_mode=data.get("delivery_mode"),
                partogram_summary=data.get("partogram_summary") or {},
                oxytocin_used=bool(data.get("oxytocin_used")),
                analgesia_type=data.get("analgesia_type", ""),
                episiotomy_performed=bool(data.get("episiotomy_performed")),
                estimated_blood_loss_ml=data.get("estimated_blood_loss_ml"),
                placenta_delivered_complete=bool(
                    data.get("placenta_delivered_complete", True)
                ),
                third_stage_notes=data.get("third_stage_notes", ""),
                maternal_outcome=data["maternal_outcome"],
                delivered_by=delivered_by,
                assisted_by=actor.user,
                recorded_by=actor.user,
            )
        else:
            record = existing
            for field in (
                "labour_onset_type",
                "membranes_ruptured_at",
                "full_dilation_at",
                "partogram_summary",
                "oxytocin_used",
                "analgesia_type",
                "episiotomy_performed",
                "estimated_blood_loss_ml",
                "placenta_delivered_complete",
                "third_stage_notes",
                "maternal_outcome",
            ):
                if field in data:
                    setattr(record, field, data[field])
            if delivery_completed_at is not None:
                record.delivery_completed_at = delivery_completed_at
            if effective_delivery_mode:
                record.delivery_mode = effective_delivery_mode
            if "labour_started_at" in data:
                record.labour_started_at = data["labour_started_at"]
            record.delivered_by = delivered_by

        if ep.labour_started_at is None:
            ep.labour_started_at = record.labour_started_at
        if delivery_completed_at is not None:
            ep.delivered_at = delivery_completed_at
            ep.status = MaternityEpisodeStatus.DELIVERED_POSTNATAL
        elif ep.status == MaternityEpisodeStatus.ANTENATAL_ADMITTED:
            ep.status = MaternityEpisodeStatus.IN_LABOUR

        if delivery_completed_at is not None and record.ipd_progress_note_id is None:
            emr_note = None
            if django_apps.is_installed("apps.emr"):
                emr_note = _create_emr_final_note(
                    encounter=ep.encounter,
                    patient=ep.mother_patient,
                    actor_user=actor.user,
                    now=now,
                    content={
                        "source": "FR-MAT",
                        "delivery_number": record.delivery_number,
                        "episode_number": ep.episode_number,
                        "delivery_mode": record.delivery_mode or "",
                        "maternal_outcome": record.maternal_outcome,
                        "third_stage_notes": record.third_stage_notes,
                    },
                )
            pnote_num, _, _ = allocate_sequence_number(
                "IPD_PROGRESS_NOTE", default_prefix="IPN", default_padding=6
            )
            ipd_note = AdmissionProgressNote.objects.create(
                note_number=pnote_num,
                admission=ep.admission,
                patient=ep.mother_patient,
                encounter=ep.encounter,
                note_type=IpdProgressNoteType.PROCEDURE_NOTE,
                recorded_at=now,
                subjective=f"Maternity Delivery {record.delivery_number}",
                objective=(
                    f"Mode: {record.delivery_mode or 'recorded'}; "
                    f"Blood loss: {record.estimated_blood_loss_ml or 0} mL"
                ),
                assessment=f"Maternal delivery outcome: {record.maternal_outcome}",
                plan=record.third_stage_notes or "Continue postnatal monitoring.",
                author=actor.user,
                author_role_code=actor.role_code,
                emr_clinical_note=emr_note,
                is_finalized=True,
            )
            record.emr_clinical_note = emr_note
            record.ipd_progress_note = ipd_note

        record.save()
        ep.version += 1
        ep.updated_by = actor.user
        ep.save()

        _emit_mat_outbox(
            event_type="maternity.labour.recorded.v1",
            aggregate_type="LabourDeliveryRecord",
            aggregate_id=record.id,
            payload={
                "labour_record_id": str(record.id),
                "delivery_number": record.delivery_number,
                "episode_id": str(ep.id),
                "maternal_outcome": record.maternal_outcome,
                "delivery_mode": record.delivery_mode or "",
                "delivered": delivery_completed_at is not None,
            },
            correlation_id=correlation_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="mat.labour.recorded" if created else "mat.labour.updated",
            module_code="FR-MAT",
            resource_type="LabourDeliveryRecord",
            resource_id=record.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "delivery_number": record.delivery_number,
                "episode_id": str(ep.id),
                "episode_status": ep.status,
                "maternal_outcome": record.maternal_outcome,
            },
        )
        transaction.on_commit(
            lambda rid=record.id, est=ep.status, did=ep.department_id: (
                _safe_emit_mat_realtime(
                    workspace_slug="maternity",
                    event_type="maternity.labour.updated",
                    resource_type="maternity_labour",
                    resource_id=rid,
                    version=ep.version,
                    status_value="delivered" if delivery_completed_at is not None else "in_labour",
                    department_id=did,
                    correlation_id=correlation_id,
                    occurred_at=now,
                )
            )
        )
    return (
        LabourDeliveryRecord.objects.select_related(
            "delivered_by", "delivered_by__user", "recorded_by"
        ).get(id=record.id),
        created,
    )


def list_newborns_for_episode(request, episode_id: Any) -> list[NewbornRecord]:
    _, ep = get_authorized_maternity_episode(
        request,
        episode_id,
        required_permissions=[("FR-MAT", "newborn", PermissionAction.VIEW)],
    )
    return list(
        ep.newborns.select_related(
            "mother_patient", "newborn_patient", "crib_bed", "recorded_by"
        ).order_by("birth_order", "delivered_at")
    )


def register_newborn_record(
    request, episode_id: Any, data: dict[str, Any]
) -> tuple[NewbornRecord, bool]:
    actor, ep = get_authorized_maternity_episode(
        request,
        episode_id,
        required_permissions=[("FR-MAT", "newborn", PermissionAction.CREATE)],
    )
    correlation_id = getattr(request, "correlation_id", uuid.uuid4())
    now = timezone.now()
    delivered_at = data.get("delivered_at") or now
    birth_order = int(data["birth_order"])
    plurality_total = int(data["plurality_total"])

    def _work() -> tuple[int, dict[str, Any]]:
        MaternityEpisode.objects.select_for_update().order_by().only("id").get(id=ep.id)
        ep_locked = _episode_base_queryset().get(id=ep.id)
        if ep_locked.status in TERMINAL_MATERNITY_EPISODE_STATUSES:
            raise NextCareApiError(
                code="INVALID_MATERNITY_STATE",
                message=f"Maternity episode {ep_locked.episode_number} is '{ep_locked.status}' and cannot register newborns.",
                status_code=409,
            )
        if NewbornRecord.objects.filter(episode=ep_locked, birth_order=birth_order).exists():
            raise NextCareApiError(
                code="DUPLICATE_NEWBORN_BIRTH_ORDER",
                message=f"Birth order #{birth_order} is already registered for maternity episode {ep_locked.episode_number}.",
                status_code=409,
            )

        mother = ep_locked.mother_patient
        newborn_uhid = allocate_uhid(at=delivered_at)
        mother_label = (mother.first_name or mother.uhid).strip()
        baby_first_name = (
            data.get("baby_first_name", "").strip()
            or (
                f"Baby of {mother_label}"
                if plurality_total == 1
                else f"Baby {birth_order} of {mother_label}"
            )
        )[:100]
        baby_middle_name = data.get("baby_middle_name", "").strip()[:100] or None

        newborn_patient = Patient.objects.create(
            hospital=ep_locked.hospital,
            uhid=newborn_uhid,
            patient_type=PatientType.REGULAR,
            first_name=baby_first_name,
            middle_name=baby_middle_name,
            last_name=mother.last_name,
            date_of_birth=delivered_at.astimezone(IST_ZONE).date(),
            age_years_estimate=0,
            sex_at_registration=data["sex"],
            mobile_primary=mother.mobile_primary,
            preferred_language=mother.preferred_language,
            address_line_1=mother.address_line_1,
            address_line_2=mother.address_line_2,
            village_or_locality=mother.village_or_locality,
            mandal_or_taluk=mother.mandal_or_taluk,
            district=mother.district,
            state=mother.state,
            pin_code=mother.pin_code,
            identity_status=IdentityStatus.VERIFIED,
            registration_source=RegistrationSource.COUNTER,
            shared_phone_belongs_to="Mother",
            registered_at=delivered_at,
            created_by_id=actor.user.id,
            updated_by_id=actor.user.id,
        )
        mother_guardian = PatientGuardian.objects.create(
            patient=newborn_patient,
            guardian_name=(mother.full_name or mother.uhid)[:160],
            relationship="mother",
            mobile=mother.mobile_primary,
            address=mother.address_line_1,
            is_primary=True,
            is_legal_guardian=True,
            is_active=True,
        )
        enc_num, _, _ = allocate_sequence_number(
            "ENCOUNTER", default_prefix="ENC", default_padding=6
        )
        newborn_encounter = Encounter.objects.create(
            encounter_number=enc_num,
            patient=newborn_patient,
            doctor=ep_locked.attending_obstetrician,
            department=ep_locked.department,
            consultation_service_snapshot_status=ConsultationServiceSnapshotStatus.UNCONFIGURED,
            consultation_service_snapshot_at=delivered_at,
            visit_type=VisitType.NEW,
            status=EncounterStatus.IN_PROGRESS,
            reason=f"Newborn birth {ep_locked.episode_number} (#{birth_order} of {plurality_total})"[:300],
            started_at=delivered_at,
            created_by=actor.user,
        )

        crib_bed = None
        crib_allocation = None
        crib_bed_id = data.get("crib_bed_id")
        if crib_bed_id is not None:
            crib_bed, crib_allocation = allocate_bed_for_admission(
                hospital_id=ep_locked.hospital_id,
                bed_id=crib_bed_id,
                patient=newborn_patient,
                admission_id=None,
                encounter=newborn_encounter,
                actor_user=actor.user,
                notes=f"Newborn Crib ({ep_locked.episode_number} #{birth_order})",
                correlation_id=correlation_id,
            )

        emr_note = None
        if django_apps.is_installed("apps.emr"):
            emr_note = _create_emr_final_note(
                encounter=newborn_encounter,
                patient=newborn_patient,
                actor_user=actor.user,
                now=now,
                content={
                    "source": "FR-MAT",
                    "event": "newborn_birth_registration",
                    "episode_number": ep_locked.episode_number,
                    "mother_uhid": mother.uhid,
                    "newborn_uhid": newborn_patient.uhid,
                    "birth_order": birth_order,
                    "plurality_total": plurality_total,
                    "delivery_outcome": data["delivery_outcome"],
                    "apgar_1_min": data.get("apgar_1_min"),
                    "apgar_5_min": data.get("apgar_5_min"),
                    "birth_weight_grams": data.get("birth_weight_grams"),
                },
            )

        nb_num, _, _ = allocate_sequence_number(
            "MATERNITY_NEWBORN", default_prefix="NB", default_padding=6
        )
        labour_record = getattr(ep_locked, "labour_record", None)
        try:
            with transaction.atomic():
                nb = NewbornRecord.objects.create(
                    newborn_record_number=nb_num,
                    hospital=ep_locked.hospital,
                    episode=ep_locked,
                    labour_record=labour_record,
                    mother_patient=mother,
                    newborn_patient=newborn_patient,
                    newborn_encounter=newborn_encounter,
                    mother_guardian_record=mother_guardian,
                    birth_order=birth_order,
                    plurality_total=plurality_total,
                    delivery_outcome=data["delivery_outcome"],
                    sex=data["sex"],
                    delivered_at=delivered_at,
                    birth_weight_grams=data.get("birth_weight_grams"),
                    birth_length_cm=data.get("birth_length_cm"),
                    head_circumference_cm=data.get("head_circumference_cm"),
                    apgar_1_min=data.get("apgar_1_min"),
                    apgar_5_min=data.get("apgar_5_min"),
                    resuscitation_notes=data.get("resuscitation_notes", ""),
                    congenital_anomalies_notes=data.get("congenital_anomalies_notes", ""),
                    vitamin_k_given=bool(data.get("vitamin_k_given")),
                    bcg_given=bool(data.get("bcg_given")),
                    opv_zero_given=bool(data.get("opv_zero_given")),
                    hep_b_zero_given=bool(data.get("hep_b_zero_given")),
                    feeding_initiated=data["feeding_initiated"],
                    crib_bed=crib_bed,
                    crib_allocation=crib_allocation,
                    care_status=data["care_status"],
                    emr_clinical_note=emr_note,
                    recorded_by=actor.user,
                )
        except IntegrityError as exc:
            raise NextCareApiError(
                code="DUPLICATE_NEWBORN_BIRTH_ORDER",
                message=f"Duplicate newborn birth order #{birth_order} on episode {ep_locked.episode_number}.",
                status_code=409,
            ) from exc

        service_code = (data.get("service_code") or "").strip()
        if service_code:
            charge_key = f"MAT-NB-{nb.id.hex[:12]}"
            charge_rec = post_external_inpatient_charge(
                admission_id=ep_locked.admission_id,
                service_code=service_code,
                charge_key=charge_key,
                quantity=Decimal("1.000"),
                description=f"Newborn Birth Care ({nb.newborn_record_number})",
                actor_user=actor.user,
                charge_type=IpdChargeType.PROCEDURE,
                correlation_id=correlation_id,
            )
            MaternityBillingTrace.objects.create(
                episode=ep_locked,
                newborn=nb,
                charge_key=charge_key,
                service=charge_rec.service,
                quantity=Decimal("1.000"),
                description=f"Newborn Birth Care ({nb.newborn_record_number})",
                outbox_event_id=charge_rec.outbox_event_id,
                ordered_by=actor.user,
            )

        if ep_locked.delivered_at is None:
            ep_locked.delivered_at = delivered_at
        if ep_locked.status in (
            MaternityEpisodeStatus.ANTENATAL_ADMITTED,
            MaternityEpisodeStatus.IN_LABOUR,
        ):
            ep_locked.status = MaternityEpisodeStatus.DELIVERED_POSTNATAL
        if data["delivery_outcome"] in (
            NewbornDeliveryOutcome.LIVE_BIRTH,
            NewbornDeliveryOutcome.NEONATAL_RESUSCITATION_REQUIRED,
        ):
            ep_locked.living_children += 1
        ep_locked.para = max(ep_locked.para, ep_locked.newborns.count())
        ep_locked.version += 1
        ep_locked.updated_by = actor.user
        ep_locked.save()

        _emit_mat_outbox(
            event_type="maternity.newborn.registered.v1",
            aggregate_type="NewbornRecord",
            aggregate_id=nb.id,
            payload={
                "newborn_record_id": str(nb.id),
                "newborn_record_number": nb.newborn_record_number,
                "newborn_patient_id": str(newborn_patient.id),
                "newborn_uhid": newborn_patient.uhid,
                "mother_patient_id": str(mother.id),
                "mother_uhid": mother.uhid,
                "episode_id": str(ep_locked.id),
                "birth_order": birth_order,
                "plurality_total": plurality_total,
                "delivery_outcome": nb.delivery_outcome,
                "care_status": nb.care_status,
            },
            correlation_id=correlation_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="mat.newborn.registered",
            module_code="FR-MAT",
            resource_type="NewbornRecord",
            resource_id=nb.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "newborn_record_number": nb.newborn_record_number,
                "newborn_uhid": newborn_patient.uhid,
                "mother_uhid": mother.uhid,
                "episode_id": str(ep_locked.id),
                "birth_order": birth_order,
            },
        )
        _try_notify_mat_event(
            workspace_slug="maternity",
            event_type="maternity.newborn.registered",
            event_key=f"mat-nb-reg-{nb.id}",
            title=f"Newborn Registered {newborn_patient.uhid}",
            message=f"Newborn #{birth_order} of {ep_locked.episode_number} registered ({nb.delivery_outcome}).",
            resource_type="newborn_record",
            resource_id=nb.id,
            department_id=ep_locked.department_id,
            correlation_id=correlation_id,
            created_by=actor.user,
        )
        transaction.on_commit(
            lambda nbid=nb.id, nbver=nb.version, nbst=nb.care_status, did=ep_locked.department_id: (
                _safe_emit_mat_realtime(
                    workspace_slug="maternity",
                    event_type="maternity.newborn.updated",
                    resource_type="newborn_record",
                    resource_id=nbid,
                    version=nbver,
                    status_value=nbst,
                    department_id=did,
                    correlation_id=correlation_id,
                    occurred_at=now,
                )
            )
        )
        return 201, {"newborn_id": str(nb.id)}

    _, body, replayed = execute_idempotent_operation(
        scope=f"maternity:episodes:{ep.id}:newborns:create",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload={"episode_id": str(ep.id), **data},
        work_fn=_work,
    )
    return (
        NewbornRecord.objects.select_related(
            "mother_patient", "newborn_patient", "crib_bed", "recorded_by"
        ).get(id=body["newborn_id"]),
        replayed,
    )


_TERMINAL_NEWBORN_STATUSES = frozenset(
    {
        NewbornCareStatus.DISCHARGED,
        NewbornCareStatus.REFERRED_OUT,
        NewbornCareStatus.EXPIRED,
    }
)


def update_newborn_record(
    request, newborn_id: Any, data: dict[str, Any]
) -> NewbornRecord:
    actor, nb = get_authorized_newborn(
        request,
        newborn_id,
        required_permissions=[("FR-MAT", "newborn", PermissionAction.UPDATE)],
    )
    correlation_id = getattr(request, "correlation_id", uuid.uuid4())
    now = timezone.now()
    with transaction.atomic():
        NewbornRecord.objects.select_for_update().order_by().only("id").get(id=nb.id)
        nb = NewbornRecord.objects.select_related(
            "episode", "mother_patient", "newborn_patient", "newborn_encounter", "crib_bed", "recorded_by"
        ).get(id=nb.id)
        if nb.care_status in _TERMINAL_NEWBORN_STATUSES:
            raise NextCareApiError(
                code="INVALID_NEWBORN_STATE",
                message=f"Newborn {nb.newborn_record_number} is closed ('{nb.care_status}') and cannot be modified.",
                status_code=409,
            )
        before = {"care_status": nb.care_status, "version": nb.version}
        for field in (
            "vitamin_k_given",
            "bcg_given",
            "opv_zero_given",
            "hep_b_zero_given",
            "feeding_initiated",
            "care_status",
            "discharge_notes",
            "follow_up_date",
        ):
            if field in data:
                setattr(nb, field, data[field])

        if nb.care_status in (
            NewbornCareStatus.DISCHARGED,
            NewbornCareStatus.REFERRED_OUT,
            NewbornCareStatus.EXPIRED,
        ):
            if nb.discharged_at is None:
                nb.discharged_at = now
                nb.discharged_by = actor.user
            if nb.crib_bed_id is not None and nb.crib_allocation_id is not None:
                release_bed_for_discharge(
                    hospital_id=nb.hospital_id,
                    bed_id=nb.crib_bed_id,
                    allocation_id=nb.crib_allocation_id,
                    actor_user=actor.user,
                    reason=f"Newborn {nb.newborn_record_number} ({nb.care_status})",
                    correlation_id=correlation_id,
                )
                nb.crib_bed = None
                nb.crib_allocation = None
            if nb.newborn_encounter.status != EncounterStatus.COMPLETED:
                nb.newborn_encounter.status = EncounterStatus.COMPLETED
                nb.newborn_encounter.completed_at = now
                nb.newborn_encounter.save(update_fields=["status", "completed_at", "updated_at"])

        nb.version += 1
        nb.save()
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="mat.newborn.updated",
            module_code="FR-MAT",
            resource_type="NewbornRecord",
            resource_id=nb.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot=before,
            after_snapshot={"care_status": nb.care_status, "version": nb.version},
        )
        transaction.on_commit(
            lambda nbid=nb.id, nbver=nb.version, nbst=nb.care_status, did=nb.episode.department_id: (
                _safe_emit_mat_realtime(
                    workspace_slug="maternity",
                    event_type="maternity.newborn.updated",
                    resource_type="newborn_record",
                    resource_id=nbid,
                    version=nbver,
                    status_value=nbst,
                    department_id=did,
                    correlation_id=correlation_id,
                    occurred_at=now,
                )
            )
        )
    return NewbornRecord.objects.select_related(
        "mother_patient", "newborn_patient", "crib_bed", "recorded_by"
    ).get(id=nb.id)


def list_postnatal_checks_for_episode(
    request, episode_id: Any
) -> list[MaternityPostnatalCheck]:
    actor, ep = get_authorized_maternity_episode(
        request,
        episode_id,
        required_permissions=[("FR-MAT", "postnatal", PermissionAction.VIEW)],
    )
    qs = ep.postnatal_checks.select_related("recorded_by", "newborn").order_by(
        "-recorded_at", "-created_at"
    )
    if not actor_can_access_newborns(actor, department_id=ep.department_id):
        qs = qs.filter(subject_type=PostnatalSubjectType.MATERNAL)
    return list(qs)


def record_postnatal_check(
    request, episode_id: Any, data: dict[str, Any]
) -> MaternityPostnatalCheck:
    actor, ep = get_authorized_maternity_episode(
        request,
        episode_id,
        required_permissions=[("FR-MAT", "postnatal", PermissionAction.CREATE)],
    )
    subject_type = data["subject_type"]
    newborn = None
    if subject_type == PostnatalSubjectType.NEWBORN:
        if not actor_can_access_newborns(
            actor, department_id=ep.department_id, action=PermissionAction.CREATE
        ) and not actor_can_access_newborns(
            actor, department_id=ep.department_id, action=PermissionAction.VIEW
        ):
            record_audit_event(
                request=request,
                actor_user=actor.user,
                actor_role_code=actor.role_code,
                action="auth.permission_denied",
                module_code="FR-MAT",
                resource_type="NewbornRecord",
                resource_id=data.get("newborn_id"),
                outcome=AuditOutcome.DENIED,
                reason="missing_newborn_permission_for_postnatal_check",
            )
            raise PermissionDenied(
                "FR-MAT:newborn permission is required to record newborn postnatal checks."
            )
        newborn = NewbornRecord.objects.select_related(
            "newborn_patient", "newborn_encounter"
        ).filter(id=data["newborn_id"], episode=ep).first()
        if newborn is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Newborn record was not found for this maternity episode.",
                status_code=404,
            )

    correlation_id = getattr(request, "correlation_id", uuid.uuid4())
    now = timezone.now()
    recorded_at = data.get("recorded_at") or now

    with transaction.atomic():
        if ep.status in TERMINAL_MATERNITY_EPISODE_STATUSES:
            raise NextCareApiError(
                code="INVALID_MATERNITY_STATE",
                message=f"Maternity episode {ep.episode_number} is '{ep.status}' and closed.",
                status_code=409,
            )

        nursing_assessment = None
        if data.get("sync_to_nursing", True):
            nur_num, _, _ = allocate_sequence_number(
                "NURSING_ASSESSMENT", default_prefix="NUR", default_padding=6
            )
            target_patient = (
                newborn.newborn_patient
                if newborn is not None
                else ep.mother_patient
            )
            target_encounter = (
                newborn.newborn_encounter if newborn is not None else ep.encounter
            )
            target_admission = None if newborn is not None else ep.admission
            nursing_assessment = NursingAssessment.objects.create(
                assessment_number=nur_num,
                encounter=target_encounter,
                admission=target_admission,
                care_context=CareSetting.WARD,
                patient=target_patient,
                department=ep.department,
                assigned_doctor=ep.attending_obstetrician,
                recorded_by=actor.user,
                completed_by=actor.user,
                assessment_type=AssessmentType.WARD_SHIFT_VITALS,
                status=NursingAssessmentStatus.COMPLETED,
                temperature_c=data.get("temperature_c"),
                pulse_bpm=data.get("pulse_bpm"),
                respiratory_rate=data.get("respiratory_rate"),
                systolic_bp_mmhg=data.get("systolic_bp_mmhg"),
                diastolic_bp_mmhg=data.get("diastolic_bp_mmhg"),
                spo2_percent=data.get("spo2_percent"),
                observations=(
                    data.get("clinical_observations", "")
                    or f"FR-MAT {subject_type} postnatal check"
                ),
                escalation_flag=bool(data.get("escalation_needed")),
                escalation_note=(
                    data.get("clinical_observations", "")
                    if data.get("escalation_needed")
                    else ""
                ),
                recorded_at=recorded_at,
                completed_at=now,
            )

        chk_num, _, _ = allocate_sequence_number(
            "MATERNITY_POSTNATAL", default_prefix="MATPN", default_padding=6
        )
        check = MaternityPostnatalCheck.objects.create(
            check_number=chk_num,
            episode=ep,
            newborn=newborn,
            subject_type=subject_type,
            recorded_at=recorded_at,
            temperature_c=data.get("temperature_c"),
            pulse_bpm=data.get("pulse_bpm"),
            respiratory_rate=data.get("respiratory_rate"),
            systolic_bp_mmhg=data.get("systolic_bp_mmhg"),
            diastolic_bp_mmhg=data.get("diastolic_bp_mmhg"),
            spo2_percent=data.get("spo2_percent"),
            fundus_status=data.get("fundus_status", ""),
            lochia_status=data.get("lochia_status", ""),
            wound_status=data.get("wound_status", ""),
            newborn_jaundice_checked=bool(data.get("newborn_jaundice_checked")),
            newborn_cord_clean=bool(data.get("newborn_cord_clean", True)),
            feeding_adequacy_notes=data.get("feeding_adequacy_notes", ""),
            clinical_observations=data.get("clinical_observations", ""),
            escalation_needed=bool(data.get("escalation_needed")),
            nursing_assessment=nursing_assessment,
            recorded_by=actor.user,
        )

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="mat.postnatal.recorded",
            module_code="FR-MAT",
            resource_type="MaternityPostnatalCheck",
            resource_id=check.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "check_number": check.check_number,
                "episode_id": str(ep.id),
                "subject_type": subject_type,
                "escalation_needed": check.escalation_needed,
            },
        )
        if check.escalation_needed:
            _try_notify_mat_event(
                workspace_slug="maternity",
                event_type="maternity.postnatal.escalated",
                event_key=f"mat-pn-esc-{check.id}",
                title=f"Postnatal Escalation {ep.episode_number}",
                message=f"Clinical escalation flagged during {subject_type} postnatal check {check.check_number}.",
                resource_type="maternity_postnatal",
                resource_id=check.id,
                department_id=ep.department_id,
                correlation_id=correlation_id,
                created_by=actor.user,
                priority=NotificationPriority.URGENT,
            )
        transaction.on_commit(
            lambda cid=check.id, est=ep.status, did=ep.department_id: (
                _safe_emit_mat_realtime(
                    workspace_slug="maternity",
                    event_type="maternity.postnatal.updated",
                    resource_type="maternity_postnatal",
                    resource_id=cid,
                    version=1,
                    status_value="escalated" if check.escalation_needed else "recorded",
                    department_id=did,
                    correlation_id=correlation_id,
                    occurred_at=now,
                )
            )
        )
    return MaternityPostnatalCheck.objects.select_related(
        "recorded_by", "newborn"
    ).get(id=check.id)


def post_maternity_charge(
    request, episode_id: Any, data: dict[str, Any]
) -> tuple[MaternityBillingTrace, bool]:
    actor, ep = get_authorized_maternity_episode(
        request,
        episode_id,
        required_permissions=[("FR-MAT", "charge", PermissionAction.CREATE)],
    )
    correlation_id = getattr(request, "correlation_id", uuid.uuid4())

    def _work() -> tuple[int, dict[str, Any]]:
        MaternityEpisode.objects.select_for_update().order_by().only("id").get(id=ep.id)
        ep_locked = _episode_base_queryset().get(id=ep.id)
        if ep_locked.status in TERMINAL_MATERNITY_EPISODE_STATUSES:
            raise NextCareApiError(
                code="INVALID_MATERNITY_STATE",
                message=f"Maternity episode {ep_locked.episode_number} is '{ep_locked.status}' and cannot post charges.",
                status_code=409,
            )

        newborn = None
        if data.get("newborn_id"):
            newborn = NewbornRecord.objects.filter(
                id=data["newborn_id"], episode=ep_locked
            ).first()
            if newborn is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Newborn record was not found for this maternity episode.",
                    status_code=404,
                )

        charge_key = data["charge_key"].strip()
        if MaternityBillingTrace.objects.filter(
            episode=ep_locked, charge_key=charge_key
        ).exists():
            raise NextCareApiError(
                code="DUPLICATE_MATERNITY_CHARGE",
                message=f"Charge key '{charge_key}' already exists for episode {ep_locked.episode_number}.",
                status_code=409,
            )

        service_code = data["service_code"].strip()
        resolve_active_tariff(service_code=service_code)
        svc = ServiceCatalog.objects.filter(service_code=service_code, is_active=True).first()
        if svc is None:
            raise NextCareApiError(
                code="SERVICE_NOT_CONFIGURED",
                message=f"ServiceCatalog '{service_code}' is missing or inactive.",
                status_code=422,
            )

        charge_rec = post_external_inpatient_charge(
            admission_id=ep_locked.admission_id,
            service_code=service_code,
            charge_key=charge_key,
            quantity=data["quantity"],
            description=data["description"].strip(),
            actor_user=actor.user,
            charge_type=IpdChargeType.PROCEDURE,
            correlation_id=correlation_id,
        )
        trace = MaternityBillingTrace.objects.create(
            episode=ep_locked,
            newborn=newborn,
            charge_key=charge_key,
            service=svc,
            quantity=data["quantity"],
            description=data["description"].strip(),
            outbox_event_id=charge_rec.outbox_event_id,
            ordered_by=actor.user,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="mat.charge.posted",
            module_code="FR-MAT",
            resource_type="MaternityBillingTrace",
            resource_id=trace.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "episode_id": str(ep_locked.id),
                "service_code": service_code,
                "charge_key": charge_key,
                "quantity": str(data["quantity"]),
            },
        )
        return 201, {"billing_trace_id": str(trace.id)}

    _, body, replayed = execute_idempotent_operation(
        scope=f"maternity:episodes:{ep.id}:charges:create",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload={"episode_id": str(ep.id), **data},
        work_fn=_work,
    )
    return (
        MaternityBillingTrace.objects.select_related("service").get(
            id=body["billing_trace_id"]
        ),
        replayed,
    )


def list_maternity_blood_requests(
    request, episode_id: Any
) -> list[MaternityBloodBankLink]:
    _, ep = get_authorized_maternity_episode(
        request,
        episode_id,
        required_permissions=[("FR-MAT", "blood_request", PermissionAction.VIEW)],
    )
    return list(ep.blood_requests.select_related("blood_request").order_by("-created_at"))


def create_maternity_blood_request(
    request, episode_id: Any, data: dict[str, Any]
) -> tuple[MaternityBloodBankLink, bool]:
    actor, ep = get_authorized_maternity_episode(
        request,
        episode_id,
        required_permissions=[("FR-MAT", "blood_request", PermissionAction.CREATE)],
    )
    correlation_id = getattr(request, "correlation_id", uuid.uuid4())
    now = timezone.now()

    def _work() -> tuple[int, dict[str, Any]]:
        MaternityEpisode.objects.select_for_update().order_by().only("id").get(id=ep.id)
        ep_locked = _episode_base_queryset().get(id=ep.id)
        if ep_locked.status in TERMINAL_MATERNITY_EPISODE_STATUSES:
            raise NextCareApiError(
                code="INVALID_MATERNITY_STATE",
                message=f"Maternity episode {ep_locked.episode_number} is '{ep_locked.status}' and cannot raise blood requests.",
                status_code=409,
            )
        submission_id = data["submission_id"]
        blood_req = BloodRequest.objects.select_related("encounter__patient").select_for_update().filter(
            encounter=ep_locked.encounter, requested_by=actor.user, submission_id=submission_id,
        ).first()
        if blood_req is None:
            raise NextCareApiError(
                code="BBK_INTAKE_REQUIRED",
                message="Submit the request through Blood Bank intake before linking it.",
                status_code=424,
            )
        if blood_req.encounter.patient.hospital_id != ep_locked.hospital_id:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="BloodRequest does not belong to the active hospital.",
                status_code=404,
            )
        if MaternityBloodBankLink.objects.filter(blood_request=blood_req).exists():
            raise NextCareApiError(
                code="DUPLICATE_BLOOD_REQUEST",
                message="Duplicate BloodRequest submission_id for this maternal encounter.",
                status_code=409,
            )
        if any(
            getattr(blood_req, field) != data[field]
            for field in ("component", "quantity", "indication", "priority")
        ):
            raise NextCareApiError(
                code="BLOOD_REQUEST_CONFLICT",
                message="Request details differ from the Blood Bank intake.", status_code=409,
            )
        link = MaternityBloodBankLink.objects.create(
            episode=ep_locked,
            blood_request=blood_req,
            indication_category=data["indication_category"],
            notes=data.get("notes", ""),
            requested_by=actor.user,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="mat.blood_request.created",
            module_code="FR-MAT",
            resource_type="MaternityBloodBankLink",
            resource_id=link.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "episode_id": str(ep_locked.id),
                "blood_request_id": str(blood_req.id),
                "indication_category": link.indication_category,
            },
        )
        _emit_mat_outbox(
            event_type="maternity.blood_request.created.v1",
            aggregate_type="MaternityBloodBankLink",
            aggregate_id=link.id,
            payload={
                "blood_link_id": str(link.id),
                "blood_request_id": str(blood_req.id),
                "episode_id": str(ep_locked.id),
                "component": blood_req.component,
                "quantity": blood_req.quantity,
                "priority": blood_req.priority,
            },
            correlation_id=correlation_id,
            occurred_at=now,
        )
        return 201, {"blood_link_id": str(link.id)}

    _, body, replayed = execute_idempotent_operation(
        scope=f"maternity:episodes:{ep.id}:blood_requests:create",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload={"episode_id": str(ep.id), **data},
        work_fn=_work,
    )
    return (
        MaternityBloodBankLink.objects.select_related("blood_request").get(
            id=body["blood_link_id"]
        ),
        replayed,
    )


def check_or_issue_maternity_blood(
    request, episode_id: Any, data: dict[str, Any]
) -> dict[str, Any]:
    actor, ep = get_authorized_maternity_episode(
        request,
        episode_id,
        required_permissions=[("FR-MAT", "blood_request", PermissionAction.CREATE)],
    )
    issue_fn = validate_bbk_fulfillment_contract_available()
    return issue_fn(
        hospital_id=ep.hospital_id,
        encounter_id=ep.encounter_id,
        patient_id=ep.mother_patient_id,
        actor_user=actor.user,
        **data,
    )


def discharge_maternity_episode(
    request, episode_id: Any, data: dict[str, Any]
) -> tuple[MaternityEpisode, bool]:
    actor, ep = get_authorized_maternity_episode(
        request,
        episode_id,
        required_permissions=[("FR-MAT", "postnatal", PermissionAction.RELEASE)],
    )
    correlation_id = getattr(request, "correlation_id", uuid.uuid4())
    now = timezone.now()

    def _work() -> tuple[int, dict[str, Any]]:
        MaternityEpisode.objects.select_for_update().order_by().only("id").get(id=ep.id)
        ep_locked = _episode_base_queryset().get(id=ep.id)
        if ep_locked.status in TERMINAL_MATERNITY_EPISODE_STATUSES:
            raise NextCareApiError(
                code="INVALID_MATERNITY_STATE",
                message=f"Maternity episode {ep_locked.episode_number} is already '{ep_locked.status}'.",
                status_code=409,
            )

        adm = Admission.objects.select_for_update().order_by().get(id=ep_locked.admission_id)
        require_specialty_bed_match(adm, ep_locked)
        complete_ipd_discharge_from_maternity_contract(
            request=request,
            admission=adm,
            discharge_type=data["discharge_type"],
            final_diagnosis=data["final_diagnosis"].strip(),
            hospital_course=data["hospital_course"].strip(),
            procedures_performed=data.get("procedures_performed", ""),
            discharge_medications_note=data.get("discharge_medications_note", ""),
            follow_up_instructions=data.get("follow_up_instructions", ""),
            follow_up_date=data.get("follow_up_date"),
            condition_at_discharge=data.get(
                "condition_at_discharge", "Stable / Postnatal Discharged"
            ),
            discharge_notes=data.get("discharge_notes", ""),
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            correlation_id=correlation_id,
        )

        target_status = (
            MaternityEpisodeStatus.REFERRED_OUT
            if data["discharge_type"]
            in (DischargeType.REFERRED, DischargeType.TRANSFER_OUT)
            else MaternityEpisodeStatus.DISCHARGED
        )
        ep_locked.status = target_status
        ep_locked.discharged_at = now
        ep_locked.discharged_by = actor.user
        ep_locked.discharge_notes = data.get("discharge_notes", "")
        ep_locked.follow_up_date = data.get("follow_up_date")
        ep_locked.current_bed = None
        ep_locked.active_bed_allocation = None
        ep_locked.version += 1
        ep_locked.updated_by = actor.user
        ep_locked.save()

        nb_ids = list(
            NewbornRecord.objects.select_for_update()
            .order_by()
            .only("id")
            .filter(
                episode=ep_locked,
                care_status__in=[
                    NewbornCareStatus.ROOMING_IN_STABLE,
                    NewbornCareStatus.OBSERVATION_NURSERY,
                ],
            )
            .values_list("id", flat=True)
        )
        rooming_newborns = list(
            NewbornRecord.objects.select_related("newborn_encounter").filter(id__in=nb_ids)
        )
        nb_notes = data.get("newborn_discharge_notes") or data.get("discharge_notes", "")
        for nb in rooming_newborns:
            if nb.crib_bed_id is not None and nb.crib_allocation_id is not None:
                release_bed_for_discharge(
                    hospital_id=ep_locked.hospital_id,
                    bed_id=nb.crib_bed_id,
                    allocation_id=nb.crib_allocation_id,
                    actor_user=actor.user,
                    reason=f"Maternity discharge ({ep_locked.episode_number} / {nb.newborn_record_number})",
                    correlation_id=correlation_id,
                )
                nb.crib_bed = None
                nb.crib_allocation = None
            nb.care_status = NewbornCareStatus.DISCHARGED
            nb.discharged_at = now
            nb.discharged_by = actor.user
            nb.follow_up_date = data.get("follow_up_date")
            nb.discharge_notes = nb_notes
            nb.version += 1
            nb.save()
            if nb.newborn_encounter.status != EncounterStatus.COMPLETED:
                nb.newborn_encounter.status = EncounterStatus.COMPLETED
                nb.newborn_encounter.completed_at = now
                nb.newborn_encounter.save(
                    update_fields=["status", "completed_at", "updated_at"]
                )

        _emit_mat_outbox(
            event_type="maternity.episode.discharged.v1",
            aggregate_type="MaternityEpisode",
            aggregate_id=ep_locked.id,
            payload={
                "episode_id": str(ep_locked.id),
                "episode_number": ep_locked.episode_number,
                "mother_patient_id": str(ep_locked.mother_patient_id),
                "admission_id": str(ep_locked.admission_id),
                "status": ep_locked.status,
                "discharge_type": data["discharge_type"],
                "discharged_at": now.isoformat(),
                "discharged_newborn_count": len(rooming_newborns),
            },
            correlation_id=correlation_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="mat.episode.discharged",
            module_code="FR-MAT",
            resource_type="MaternityEpisode",
            resource_id=ep_locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "episode_number": ep_locked.episode_number,
                "status": ep_locked.status,
                "discharged_newborns": len(rooming_newborns),
                "follow_up_date": (
                    data["follow_up_date"].isoformat()
                    if data.get("follow_up_date")
                    else None
                ),
            },
        )
        _try_notify_mat_event(
            workspace_slug="maternity",
            event_type="maternity.episode.discharged",
            event_key=f"mat-ep-disch-{ep_locked.id}",
            title=f"Maternity Discharge {ep_locked.episode_number}",
            message=f"Maternal discharge completed ({ep_locked.status}) with {len(rooming_newborns)} rooming-in newborn(s).",
            resource_type="maternity_episode",
            resource_id=ep_locked.id,
            department_id=ep_locked.department_id,
            correlation_id=correlation_id,
            created_by=actor.user,
        )
        transaction.on_commit(
            lambda eid=ep_locked.id, ever=ep_locked.version, est=ep_locked.status, did=ep_locked.department_id: (
                _safe_emit_mat_realtime(
                    workspace_slug="maternity",
                    event_type="maternity.episode.updated",
                    resource_type="maternity_episode",
                    resource_id=eid,
                    version=ever,
                    status_value=est,
                    department_id=did,
                    correlation_id=correlation_id,
                    occurred_at=now,
                )
            )
        )
        return 200, {"episode_id": str(ep_locked.id)}

    _, body, replayed = execute_idempotent_operation(
        scope=f"maternity:episodes:{ep.id}:discharge",
        actor_user=actor.user,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload={"episode_id": str(ep.id), **data},
        work_fn=_work,
    )
    return _episode_base_queryset().get(id=body["episode_id"]), replayed


def get_labour_delivery_for_episode(
    request, episode_id: Any
) -> LabourDeliveryRecord | None:
    """Return intrapartum labour & delivery record for an authorized episode."""
    _, ep = get_authorized_maternity_episode(
        request,
        episode_id,
        required_permissions=[("FR-MAT", "labour", PermissionAction.VIEW)],
    )
    return getattr(ep, "labour_record", None)


def list_charges_for_episode(request, episode_id: Any) -> list[MaternityBillingTrace]:
    """List billing charge traces recorded against an authorized maternity episode."""
    _, ep = get_authorized_maternity_episode(
        request,
        episode_id,
        required_permissions=[("FR-MAT", "admission", PermissionAction.VIEW)],
    )
    return list(
        ep.billing_traces.select_related("service", "newborn", "ordered_by").order_by(
            "-created_at"
        )
    )


def list_newborns_queryset(
    actor: MaternityActorContext,
    *,
    care_status: str | None = None,
    episode_id: uuid.UUID | None = None,
    search: str | None = None,
):
    qs = NewbornRecord.objects.select_related(
        "mother_patient",
        "newborn_patient",
        "episode",
        "crib_bed",
        "recorded_by",
    ).filter(hospital=actor.hospital)
    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            return qs.none()
        qs = qs.filter(episode__department_id=actor.department_id)
    if episode_id is not None:
        qs = qs.filter(episode_id=episode_id)
    if care_status:
        qs = qs.filter(care_status=care_status)
    if search:
        term = search.strip()
        if term:
            qs = qs.filter(
                Q(newborn_record_number__icontains=term)
                | Q(newborn_patient__uhid__icontains=term)
                | Q(newborn_patient__first_name__icontains=term)
                | Q(mother_patient__uhid__icontains=term)
                | Q(mother_patient__first_name__icontains=term)
                | Q(episode__episode_number__icontains=term)
            )
    return qs.order_by("-delivered_at", "birth_order")


def list_postnatal_checks_queryset(
    actor: MaternityActorContext,
    *,
    subject_type: str | None = None,
    escalation_needed: bool | None = None,
    episode_id: uuid.UUID | None = None,
    search: str | None = None,
):
    qs = MaternityPostnatalCheck.objects.select_related(
        "episode",
        "newborn",
        "newborn__newborn_patient",
        "recorded_by",
    ).filter(episode__hospital=actor.hospital)
    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            return qs.none()
        qs = qs.filter(episode__department_id=actor.department_id)
    if not actor_can_access_newborns(actor, department_id=actor.department_id):
        qs = qs.filter(subject_type=PostnatalSubjectType.MATERNAL)
    if episode_id is not None:
        qs = qs.filter(episode_id=episode_id)
    if subject_type:
        qs = qs.filter(subject_type=subject_type)
    if escalation_needed is not None:
        qs = qs.filter(escalation_needed=escalation_needed)
    if search:
        term = search.strip()
        if term:
            qs = qs.filter(
                Q(check_number__icontains=term)
                | Q(episode__episode_number__icontains=term)
                | Q(clinical_observations__icontains=term)
            )
    return qs.order_by("-recorded_at", "-created_at")


def list_maternity_blood_requests_queryset(
    actor: MaternityActorContext,
    *,
    priority: str | None = None,
    indication_category: str | None = None,
    episode_id: uuid.UUID | None = None,
    search: str | None = None,
):
    qs = MaternityBloodBankLink.objects.select_related(
        "episode",
        "episode__mother_patient",
        "blood_request",
        "requested_by",
    ).filter(episode__hospital=actor.hospital)
    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            return qs.none()
        qs = qs.filter(episode__department_id=actor.department_id)
    if episode_id is not None:
        qs = qs.filter(episode_id=episode_id)
    if priority:
        qs = qs.filter(blood_request__priority=priority)
    if indication_category:
        qs = qs.filter(indication_category=indication_category)
    if search:
        term = search.strip()
        if term:
            qs = qs.filter(
                Q(episode__episode_number__icontains=term)
                | Q(episode__mother_patient__uhid__icontains=term)
                | Q(blood_request__component__icontains=term)
                | Q(blood_request__indication__icontains=term)
            )
    return qs.order_by("-created_at")


def get_maternity_dashboard_summary(request) -> dict[str, Any]:
    """Return zero-PHI persisted MAT counts strictly scoped to active actor hospital & department."""
    actor = resolve_maternity_actor_context(
        request,
        required_permissions=[("FR-MAT", "admission", PermissionAction.VIEW)],
        audit_resource_type="MaternityEpisode",
    )
    ep_qs = MaternityEpisode.objects.filter(hospital=actor.hospital)
    nb_qs = NewbornRecord.objects.filter(hospital=actor.hospital)
    pn_qs = MaternityPostnatalCheck.objects.filter(episode__hospital=actor.hospital)
    br_qs = MaternityBloodBankLink.objects.filter(episode__hospital=actor.hospital)

    if not actor.is_hospital_scoped:
        if actor.department_id is None:
            ep_qs = ep_qs.none()
            nb_qs = nb_qs.none()
            pn_qs = pn_qs.none()
            br_qs = br_qs.none()
        else:
            ep_qs = ep_qs.filter(department_id=actor.department_id)
            nb_qs = nb_qs.filter(episode__department_id=actor.department_id)
            pn_qs = pn_qs.filter(episode__department_id=actor.department_id)
            br_qs = br_qs.filter(episode__department_id=actor.department_id)

    can_view_nb = actor_can_access_newborns(actor, department_id=actor.department_id)
    if not can_view_nb:
        pn_qs = pn_qs.filter(subject_type=PostnatalSubjectType.MATERNAL)

    return {
        "active_episodes_count": ep_qs.filter(
            status__in=list(ACTIVE_MATERNITY_EPISODE_STATUSES)
        ).count(),
        "antenatal_admitted_count": ep_qs.filter(
            status=MaternityEpisodeStatus.ANTENATAL_ADMITTED
        ).count(),
        "in_labour_count": ep_qs.filter(
            status=MaternityEpisodeStatus.IN_LABOUR
        ).count(),
        "delivered_postnatal_count": ep_qs.filter(
            status=MaternityEpisodeStatus.DELIVERED_POSTNATAL
        ).count(),
        "discharged_count": ep_qs.filter(
            status=MaternityEpisodeStatus.DISCHARGED
        ).count(),
        "high_risk_active_count": ep_qs.filter(
            status__in=list(ACTIVE_MATERNITY_EPISODE_STATUSES),
            risk_category__in=[
                MaternityRiskCategory.HIGH_RISK,
                MaternityRiskCategory.CRITICAL,
            ],
        ).count(),
        "total_newborns_count": nb_qs.count() if can_view_nb else None,
        "rooming_in_newborns_count": (
            nb_qs.filter(care_status=NewbornCareStatus.ROOMING_IN_STABLE).count()
            if can_view_nb
            else None
        ),
        "nicu_admitted_newborns_count": (
            nb_qs.filter(care_status=NewbornCareStatus.NICU_ADMITTED).count()
            if can_view_nb
            else None
        ),
        "postnatal_escalations_count": pn_qs.filter(escalation_needed=True).count(),
        "blood_requests_count": br_qs.count(),
        "bbk_fulfillment_available": False,
    }
