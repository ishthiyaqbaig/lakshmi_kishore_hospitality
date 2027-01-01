import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from django.apps import apps as django_apps
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.administration.models import (
    Department,
    HospitalProfile,
    ServiceCatalog,
    SystemConfiguration,
    Tariff,
)
from apps.administration.services import allocate_sequence_number
from apps.appointments.models import Appointment, DoctorProfile, QueueToken, VisitType
from apps.audit.models import AuditOutcome
from apps.beds.contracts import allocate_bed_for_admission, release_bed_for_discharge
from apps.beds.models import (
    AllocationSourceContext,
    Bed,
    BedAllocation,
    BedTransferHistory,
    WardType,
)
from apps.billing.models import BillingChargeRequest, Invoice
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    acquire_idempotency_lease,
    complete_idempotency_lease,
    compute_request_sha256,
    release_failed_idempotency_lease,
    validate_idempotency_key,
)
from apps.common.realtime import emit_workspace_event
from apps.emr.models import (
    AllergyStatus,
    ClinicalDiagnosis,
    ClinicalNote,
    ClinicalNoteVersion,
    DiagnosisStatus,
    DiagnosisType,
    NoteStatus,
    NoteType,
    NoteVersionApprovalStatus,
    PatientAllergy,
)
from apps.iam.models import (
    AccountState,
    PermissionAction,
    RolePermission,
    ScopeType,
    WorkspaceGrant,
)
from apps.iam.permissions import assigned_list_department
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.integration.models import IntegrationOutbox, OutboxStatus
from apps.integration.services import schedule_outbox_dispatch
from apps.ipd.contracts import admit_patient_from_emergency_contract
from apps.ipd.models import (
    ACTIVE_ADMISSION_STATUSES,
    Admission,
    AdmissionChargeRecord,
    AdmissionProgressNote,
    DischargeSummary,
    InpatientOrder,
)
from apps.laboratory.models import LabOrder, LabOrderPriority
from apps.laboratory.services import LabWorkflowError, create_lab_order
from apps.nursing.models import (
    AssessmentType,
    CareSetting,
    IntakeOutputRecord,
    MedicationAdministrationRecord,
    NursingAssessment,
    NursingAssessmentStatus,
    NursingCarePlan,
    SeniorNursingApproval,
)
from apps.opd.models import (
    ConsultationServiceSnapshotStatus,
    Encounter,
    EncounterStatus,
    OpdAdmissionRecommendation,
    OpdFollowUpPlan,
    OpdMedicalCertificate,
    OpdReferral,
    ReferralStatus,
    ReferralType,
    ReferralUrgency,
)
from apps.patients.models import (
    IdentifierVerificationSource,
    IdentityStatus,
    MergeStatus,
    Patient,
    PatientConsent,
    PatientEmergencyContact,
    PatientGuardian,
    PatientIdentifier,
    PatientIdentityMerge,
    PatientType,
    RegistrationSource,
)
from apps.patients.services import SharedAdminUhidAllocator
from apps.payments.models import Payment, Refund
from apps.prescriptions.models import Medicine, Prescription
from apps.radiology.models import ImagingOrder, ImagingPriority, ImagingProcedure
from apps.radiology.services import create_order as create_radiology_order

from .models import (
    ACTIVE_ER_VISIT_STATUSES,
    TERMINAL_ER_DISPOSITION_STATUSES,
    EmergencyBillingException,
    EmergencyClinicalAssessment,
    EmergencyReconciliationRecord,
    EmergencyStatOrder,
    EmergencyTriage,
    EmergencyVisit,
    ErBillingExceptionStatus,
    ErDispositionType,
    ErReconciliationDecisionStatus,
    ErReconciliationMode,
    ErReconciliationStatus,
    ErStatOrderStatus,
    ErStatOrderType,
    ErTriageCategory,
    ErVisitStatus,
)

logger = logging.getLogger("nextcare.emergency")

HOSPITAL_SCOPED_ER_ROLES = frozenset({"R-01", "R-02", "R-05", "R-10", "R-15"})

DEFAULT_TRIAGE_PRIORITY_MAP: dict[str, int] = {
    ErTriageCategory.RED: 1,
    ErTriageCategory.ORANGE: 2,
    ErTriageCategory.YELLOW: 3,
    ErTriageCategory.GREEN: 4,
    ErTriageCategory.BLACK: 5,
}


@dataclass(frozen=True)
class ErActorContext:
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


def resolve_er_actor_context(
    request,
    *,
    required_permissions: list[tuple[str, str, str]] | None = None,
    target_department_id: uuid.UUID | None = None,
    audit_resource_type: str = "EmergencyVisit",
    audit_resource_id: uuid.UUID | None = None,
) -> ErActorContext:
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
    if grant is None or not user or not user.is_active or user.account_state != AccountState.ACTIVE:
        raise PermissionDenied("Active workspace grant is required.")

    role_code = grant.user_role.role.code
    dept = grant.user_role.department
    hospital = (
        dept.hospital
        if dept is not None
        else HospitalProfile.objects.filter(is_active=True).order_by("created_at").first()
    )
    if hospital is None:
        raise NextCareApiError(
            code="HOSPITAL_NOT_CONFIGURED",
            message="No active HospitalProfile is configured.",
            status_code=409,
        )

    is_hospital_scoped = role_code in HOSPITAL_SCOPED_ER_ROLES
    if required_permissions:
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
                module_code="FR-ER",
                resource_type=audit_resource_type,
                resource_id=audit_resource_id,
                outcome=AuditOutcome.DENIED,
                reason="missing_er_permission_or_scope",
            )
            raise PermissionDenied("Required FR-ER permission or department scope is not granted.")

    if (
        not is_hospital_scoped
        and target_department_id is not None
        and grant.user_role.department_id != target_department_id
    ):
        has_hosp_binding = RolePermission.objects.filter(
            role_id=grant.user_role.role_id,
            scope_type=ScopeType.HOSPITAL,
            permission__module_code="FR-ER",
        ).exists()
        if not has_hosp_binding:
            record_audit_event(
                request=request,
                actor_user=user,
                actor_role_code=role_code,
                action="auth.permission_denied",
                module_code="FR-ER",
                resource_type=audit_resource_type,
                resource_id=audit_resource_id,
                outcome=AuditOutcome.DENIED,
                reason="cross_department_er_denied",
            )
            raise PermissionDenied("Cannot access emergency records outside assigned department.")

    return ErActorContext(
        user=user,
        grant=grant,
        role_code=role_code,
        hospital=hospital,
        department_id=dept.id if dept else None,
        is_hospital_scoped=is_hospital_scoped,
    )


def _safe_emit_er_realtime(
    *,
    event_type: str,
    resource_type: str,
    resource_id: uuid.UUID,
    version: int,
    status_value: str,
    department_id: uuid.UUID | None,
    correlation_id: uuid.UUID,
    occurred_at,
) -> None:
    if department_id is None:
        return
    try:
        payload = {
            "event_id": str(uuid.uuid4()),
            "event_type": event_type,
            "schema_version": 1,
            "resource_type": resource_type,
            "resource_id": str(resource_id),
            "version": max(1, int(version)),
            "occurred_at": occurred_at.isoformat(),
            "correlation_id": str(correlation_id),
            "department_id": str(department_id),
            "status": status_value,
        }
        emit_workspace_event(f"ws:emergency:dept:{department_id}", payload)
    except Exception as exc:
        logger.warning("ER realtime skipped after non-fatal error: %s", exc)


def _try_notify_er_event(
    *,
    event_type: str,
    event_key: str,
    title: str,
    message: str,
    resource_id: uuid.UUID,
    department_id: uuid.UUID | None,
    correlation_id: uuid.UUID,
    created_by,
    workspace_slug: str = "emergency",
    priority: str = "normal",
) -> None:
    if not django_apps.is_installed("apps.notifications"):
        return
    from apps.notifications.services import try_notify_scoped_recipients

    try_notify_scoped_recipients(
        workspace_slug=workspace_slug,
        department_id=department_id,
        required_permission=("FR-ER", "visit", PermissionAction.VIEW),
        event_type=event_type,
        event_key=event_key,
        title=title[:160],
        message=message[:400],
        resource_type="emergency_visit",
        resource_id=resource_id,
        module_code="FR-ER",
        action_path="/portal/emergency",
        priority=priority,
        correlation_id=correlation_id,
        created_by=created_by,
    )


def _visit_detail_queryset():
    return (
        EmergencyVisit.objects.select_related(
            "hospital",
            "department",
            "patient",
            "temporary_patient",
            "encounter",
            "attending_doctor",
            "attending_doctor__user",
            "triage_nurse",
            "observation_bed",
            "observation_bed_allocation",
            "admitted_admission",
            "opd_referral",
        )
        .prefetch_related(
            "triages__triaged_by",
            "assessments__recorded_by",
            "assessments__clinician",
            "billing_exceptions__approved_by",
            "stat_orders__ordered_by",
            "reconciliation_records__requested_by",
            "reconciliation_records__approved_by",
        )
    )


def _resolve_triage_priority_policy(
    *, category: str, explicit_score: int | None
) -> tuple[int, str]:
    now = timezone.now()
    cfg = (
        SystemConfiguration.objects.filter(
            config_key="er.triage_priority_policy",
            is_active=True,
            effective_from__lte=now,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=now))
        .order_by("-effective_from")
        .first()
    )
    policy_map = dict(DEFAULT_TRIAGE_PRIORITY_MAP)
    policy_source = "er_default_acuity_map"
    allow_override = False
    if cfg is not None and isinstance(cfg.config_value, dict):
        cat_map = cfg.config_value.get("category_priority_map")
        if isinstance(cat_map, dict):
            for k, v in cat_map.items():
                if k in ErTriageCategory.values and isinstance(v, int) and 1 <= v <= 5:
                    policy_map[k] = v
            policy_source = "system_config:er.triage_priority_policy"
        allow_override = bool(cfg.config_value.get("allow_manual_priority_override", False))

    if explicit_score is not None and allow_override:
        return explicit_score, f"{policy_source}:override"
    return policy_map[category], policy_source


def _record_triage_internal(
    *,
    request,
    visit: EmergencyVisit,
    ctx: ErActorContext,
    triage_data: dict[str, Any],
    now,
    correlation_id: uuid.UUID,
) -> EmergencyTriage:
    category = triage_data["triage_category"]
    score, policy_source = _resolve_triage_priority_policy(
        category=category, explicit_score=triage_data.get("priority_score")
    )
    triage_num, _, _ = allocate_sequence_number(
        "ER_TRIAGE", default_prefix="ERT", default_padding=6
    )

    # Create linked canonical NursingAssessment for cross-portal visibility (NUR / Doctor / EMR)
    nur_num, _, _ = allocate_sequence_number(
        "NURSING_ASSESSMENT", default_prefix="NUR", default_padding=6
    )
    sys_bp = triage_data.get("systolic_bp_mmhg")
    dia_bp = triage_data.get("diastolic_bp_mmhg")
    pulse = triage_data.get("pulse_bpm")
    resp = triage_data.get("respiratory_rate")
    temp = triage_data.get("temperature_c")
    spo2 = triage_data.get("spo2_percent")
    pain = triage_data.get("pain_score")

    obs_parts = [f"ER Triage Category: {category} (Priority {score})"]
    if triage_data.get("airway_status"):
        obs_parts.append(f"Airway: {triage_data['airway_status']}")
    if triage_data.get("breathing_status"):
        obs_parts.append(f"Breathing: {triage_data['breathing_status']}")
    if triage_data.get("circulation_status"):
        obs_parts.append(f"Circulation: {triage_data['circulation_status']}")
    if triage_data.get("clinical_notes"):
        obs_parts.append(triage_data["clinical_notes"].strip())

    # Respect NursingAssessment DB check bounds if vitals exceed nursing constraint ranges
    nur_temp = temp if temp is not None and Decimal("25.00") <= temp <= Decimal("45.00") else None
    nur_pulse = pulse if pulse is not None and 20 <= pulse <= 300 else None
    nur_resp = resp if resp is not None and 4 <= resp <= 80 else None
    nur_sys = sys_bp if sys_bp is not None and 30 <= sys_bp <= 300 else None
    nur_dia = dia_bp if dia_bp is not None and 10 <= dia_bp <= 250 else None
    if nur_sys is not None and nur_dia is not None and nur_sys <= nur_dia:
        nur_sys, nur_dia = None, None

    nur_assessment = NursingAssessment.objects.create(
        assessment_number=nur_num,
        encounter=visit.encounter,
        care_context=CareSetting.OUTPATIENT,
        patient=visit.patient,
        department=visit.department,
        assigned_doctor=visit.attending_doctor,
        recorded_by=ctx.user,
        completed_by=ctx.user,
        assessment_type=AssessmentType.OUTPATIENT_VITALS,
        status=NursingAssessmentStatus.COMPLETED,
        temperature_c=nur_temp,
        pulse_bpm=nur_pulse,
        respiratory_rate=nur_resp,
        systolic_bp_mmhg=nur_sys,
        diastolic_bp_mmhg=nur_dia,
        spo2_percent=spo2,
        pain_score=pain,
        observations=" | ".join(obs_parts),
        escalation_flag=bool(triage_data.get("escalation_flag", False) or category == ErTriageCategory.RED),
        escalation_note=(
            triage_data.get("escalation_reason", "").strip()
            or ("Critical Red ER Triage" if category == ErTriageCategory.RED else "")
        ),
        handoff_confirmed=True,
        handoff_note=f"ER Triage {triage_num}",
        recorded_at=now,
        completed_at=now,
    )

    triage = EmergencyTriage.objects.create(
        triage_number=triage_num,
        hospital=ctx.hospital,
        emergency_visit=visit,
        patient=visit.patient,
        encounter=visit.encounter,
        department=visit.department,
        triage_category=category,
        priority_score=score,
        is_retriage=bool(triage_data.get("is_retriage", False)),
        policy_source=policy_source,
        temperature_c=temp,
        pulse_bpm=pulse,
        respiratory_rate=resp,
        systolic_bp_mmhg=sys_bp,
        diastolic_bp_mmhg=dia_bp,
        spo2_percent=spo2,
        gcs_score=triage_data.get("gcs_score"),
        pain_score=pain,
        blood_glucose_mg_dl=triage_data.get("blood_glucose_mg_dl"),
        airway_status=triage_data.get("airway_status", "").strip(),
        breathing_status=triage_data.get("breathing_status", "").strip(),
        circulation_status=triage_data.get("circulation_status", "").strip(),
        presenting_complaints=triage_data.get("presenting_complaints", "").strip(),
        clinical_notes=triage_data.get("clinical_notes", "").strip(),
        escalation_flag=bool(triage_data.get("escalation_flag", False)),
        escalation_reason=triage_data.get("escalation_reason", "").strip(),
        nursing_assessment=nur_assessment,
        triaged_by=ctx.user,
        triaged_at=now,
    )

    visit.current_triage_category = category
    visit.current_priority_score = score
    visit.triage_escalated = visit.triage_escalated or bool(triage.escalation_flag)
    visit.triage_completed_at = visit.triage_completed_at or now
    visit.triage_nurse = ctx.user
    if visit.status == ErVisitStatus.REGISTERED:
        visit.status = ErVisitStatus.TRIAGED
    visit.updated_by = ctx.user
    visit.version += 1
    visit.save(
        update_fields=[
            "current_triage_category",
            "current_priority_score",
            "triage_escalated",
            "triage_completed_at",
            "triage_nurse",
            "status",
            "updated_by",
            "version",
            "updated_at",
        ]
    )

    record_audit_event(
        request=request,
        actor_user=ctx.user,
        actor_role_code=ctx.role_code,
        action="er.triage_recorded",
        module_code="FR-ER",
        resource_type="EmergencyTriage",
        resource_id=triage.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={
            "triage_number": triage.triage_number,
            "visit_number": visit.visit_number,
            "category": category,
            "priority_score": score,
            "is_retriage": triage.is_retriage,
        },
    )
    if category == ErTriageCategory.RED or triage.escalation_flag:
        _try_notify_er_event(
            event_type="er.triage_critical",
            event_key=f"er-crit-{triage.id}",
            title=f"Critical ER Triage: {visit.visit_number}",
            message=f"Patient triaged {category.upper()} (priority {score}) requiring immediate attention.",
            resource_id=visit.id,
            department_id=visit.department_id,
            correlation_id=correlation_id,
            created_by=ctx.user,
            priority="high",
        )
    transaction.on_commit(
        lambda t_id=triage.id, v_num=visit.version, cat=category, d_id=visit.department_id, v_id=visit.id, v_st=visit.status: (
            _safe_emit_er_realtime(
                event_type="er.triage.recorded",
                resource_type="emergency_triage",
                resource_id=t_id,
                version=v_num,
                status_value=cat,
                department_id=d_id,
                correlation_id=correlation_id,
                occurred_at=now,
            ),
            _safe_emit_er_realtime(
                event_type="er.visit.updated",
                resource_type="emergency_visit",
                resource_id=v_id,
                version=v_num,
                status_value=v_st,
                department_id=d_id,
                correlation_id=correlation_id,
                occurred_at=now,
            ),
        )
    )
    return triage


def list_er_visits_queryset(request):
    dept_param = request.query_params.get("department_id")
    dept_uuid = _parse_uuid_or_404(dept_param, "Department") if dept_param else None
    ctx = resolve_er_actor_context(
        request,
        required_permissions=[("FR-ER", "visit", PermissionAction.VIEW)],
        target_department_id=dept_uuid or assigned_list_department(request),
    )
    qs = EmergencyVisit.objects.select_related(
        "department",
        "patient",
        "temporary_patient",
        "encounter",
        "attending_doctor",
        "observation_bed",
    ).filter(hospital=ctx.hospital)

    if not ctx.is_hospital_scoped and ctx.department_id is not None:
        qs = qs.filter(department_id=ctx.department_id)
    elif dept_uuid is not None:
        qs = qs.filter(department_id=dept_uuid)

    status_filter = (request.query_params.get("status") or "").strip()
    if status_filter:
        if status_filter == "active":
            qs = qs.filter(status__in=list(ACTIVE_ER_VISIT_STATUSES))
        else:
            qs = qs.filter(status=status_filter)
    triage_cat = (request.query_params.get("triage_category") or "").strip()
    if triage_cat:
        qs = qs.filter(current_triage_category=triage_cat)
    recon_status = (request.query_params.get("reconciliation_status") or "").strip()
    if recon_status:
        qs = qs.filter(reconciliation_status=recon_status)
    temp_flag = (request.query_params.get("is_temporary_identity") or "").strip().lower()
    if temp_flag in ("true", "1"):
        qs = qs.filter(is_temporary_identity=True)
    elif temp_flag in ("false", "0"):
        qs = qs.filter(is_temporary_identity=False)
    mlc_flag = (request.query_params.get("is_mlc") or "").strip().lower()
    if mlc_flag in ("true", "1"):
        qs = qs.filter(is_mlc=True)
    search = (request.query_params.get("search") or "").strip()
    if search:
        qs = qs.filter(
            Q(visit_number__icontains=search)
            | Q(chief_complaint__icontains=search)
            | Q(patient__uhid__icontains=search)
            | Q(patient__normalized_name__icontains=search.lower())
            | Q(unknown_patient_descriptor__icontains=search)
        )
    return qs


def get_er_visit_detail(request, visit_id_raw: str) -> EmergencyVisit:
    visit_uuid = _parse_uuid_or_404(visit_id_raw, "EmergencyVisit")
    preview = EmergencyVisit.objects.only("department_id").filter(id=visit_uuid).first()
    ctx = resolve_er_actor_context(
        request,
        required_permissions=[("FR-ER", "visit", PermissionAction.VIEW)],
        target_department_id=preview.department_id if preview else None,
        audit_resource_id=visit_uuid,
    )
    visit = _visit_detail_queryset().filter(id=visit_uuid, hospital=ctx.hospital).first()
    if visit is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Emergency visit was not found.", status_code=404
        )
    return visit


def register_er_visit(
    request, validated_data: dict[str, Any], *, raw_idempotency_key: str | None
) -> tuple[int, dict[str, Any]]:
    from .serializers import EmergencyVisitDetailSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    req_dept_id = validated_data.get("department_id")
    ctx = resolve_er_actor_context(
        request,
        required_permissions=[("FR-ER", "visit", PermissionAction.CREATE)],
        target_department_id=req_dept_id,
    )

    target_dept = None
    if req_dept_id is not None:
        target_dept = Department.objects.filter(
            id=req_dept_id, hospital=ctx.hospital, is_active=True, is_clinical=True
        ).first()
    else:
        target_dept = (
            Department.objects.filter(
                code="EMER", hospital=ctx.hospital, is_active=True, is_clinical=True
            ).first()
            or Department.objects.filter(
                id=ctx.department_id, hospital=ctx.hospital, is_active=True, is_clinical=True
            ).first()
        )
    if target_dept is None:
        raise NextCareApiError(
            code="INVALID_DEPARTMENT",
            message="Active clinical Emergency department ('EMER') is not configured.",
            status_code=400,
        )
    # Re-verify caller department scope against resolved ER department
    if (
        not ctx.is_hospital_scoped
        and ctx.department_id is not None
        and ctx.department_id != target_dept.id
    ):
        raise PermissionDenied("Cannot register emergency visit outside assigned department.")

    temp_input = validated_data.get("temporary_patient")
    lease = acquire_idempotency_lease(
        scope=f"FR-ER:register:{ctx.hospital.id}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "patient_id": (
                    str(validated_data["patient_id"]) if validated_data.get("patient_id") else None
                ),
                "temp_desc": (temp_input or {}).get("unknown_patient_descriptor", ""),
                "temp_name": (temp_input or {}).get("first_name", ""),
                "department_id": str(target_dept.id),
                "chief_complaint": validated_data["chief_complaint"],
            }
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    now = timezone.now()
    try:
        with transaction.atomic():
            if validated_data.get("patient_id"):
                patient = (
                    Patient.objects.select_for_update(of=("self",))
                    .filter(id=validated_data["patient_id"], hospital=ctx.hospital)
                    .first()
                )
                if patient is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Patient was not found in this hospital.",
                        status_code=404,
                    )
                if (
                    patient.identity_status == IdentityStatus.MERGED
                    or patient.merged_into_patient_id is not None
                ):
                    raise NextCareApiError(
                        code="PATIENT_MERGED",
                        message="Cannot register ER visit on a merged patient identity.",
                        status_code=409,
                    )
                is_temp = patient.patient_type == PatientType.TEMPORARY
                temp_patient_ref = patient if is_temp else None
                recon_status = (
                    ErReconciliationStatus.PENDING_RECONCILIATION
                    if is_temp
                    else ErReconciliationStatus.NOT_REQUIRED
                )
                unknown_desc = ""
            else:
                temp_uhid, _, _ = allocate_sequence_number(
                    "ER_TEMP_PATIENT", default_prefix="TMP", default_padding=6
                )
                first_name = (temp_input.get("first_name") or "").strip() or "Unknown ER Patient"
                unknown_desc = (temp_input.get("unknown_patient_descriptor") or "").strip()
                patient = Patient(
                    hospital=ctx.hospital,
                    uhid=temp_uhid,
                    patient_type=PatientType.TEMPORARY,
                    first_name=first_name,
                    last_name=(temp_input.get("last_name") or "").strip() or None,
                    age_years_estimate=temp_input.get("approximate_age"),
                    sex_at_registration=temp_input.get("sex") or "unspecified",
                    preferred_language=temp_input.get("preferred_language") or "en",
                    mobile_primary=(temp_input.get("phone") or "").strip() or None,
                    identity_status=IdentityStatus.UNVERIFIED,
                    registered_at=now,
                    registration_source=RegistrationSource.ER,
                    created_by_id=ctx.user.id,
                    updated_by_id=ctx.user.id,
                )
                patient.full_clean()
                patient.save()
                is_temp = True
                temp_patient_ref = patient
                recon_status = ErReconciliationStatus.PENDING_RECONCILIATION

            if (
                EmergencyVisit.objects.select_for_update(of=("self",))
                .filter(patient=patient, status__in=list(ACTIVE_ER_VISIT_STATUSES))
                .exists()
            ):
                raise NextCareApiError(
                    code="DUPLICATE_ACTIVE_ER_VISIT",
                    message=f"Patient {patient.uhid} already has an active Emergency visit.",
                    status_code=409,
                )

            attending_doc = None
            if validated_data.get("attending_doctor_id"):
                attending_doc = DoctorProfile.objects.filter(
                    id=validated_data["attending_doctor_id"],
                    department__hospital=ctx.hospital,
                ).first()
                if attending_doc is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Attending doctor profile was not found.",
                        status_code=404,
                    )

            enc_num, _, _ = allocate_sequence_number(
                "ENCOUNTER", default_prefix="ENC", default_padding=6
            )
            encounter = Encounter.objects.create(
                encounter_number=enc_num,
                patient=patient,
                department=target_dept,
                doctor=attending_doc,
                consultation_service=None,
                consultation_service_code=None,
                consultation_service_name=None,
                consultation_service_snapshot_status=ConsultationServiceSnapshotStatus.UNCONFIGURED,
                consultation_service_snapshot_at=now,
                visit_type=VisitType.NEW,
                status=EncounterStatus.IN_PROGRESS,
                reason=validated_data["chief_complaint"].strip()[:300],
                started_at=now,
                created_by=ctx.user,
            )

            visit_num, _, _ = allocate_sequence_number(
                "ER_VISIT", default_prefix="ER", default_padding=6
            )
            visit = EmergencyVisit.objects.create(
                visit_number=visit_num,
                hospital=ctx.hospital,
                department=target_dept,
                patient=patient,
                temporary_patient=temp_patient_ref,
                encounter=encounter,
                attending_doctor=attending_doc,
                is_temporary_identity=is_temp,
                reconciliation_status=recon_status,
                arrival_mode=validated_data["arrival_mode"],
                arrived_at=now,
                chief_complaint=validated_data["chief_complaint"].strip(),
                unknown_patient_descriptor=unknown_desc,
                brought_by_name=(validated_data.get("brought_by_name") or "").strip(),
                brought_by_contact=(validated_data.get("brought_by_contact") or "").strip(),
                is_mlc=bool(validated_data.get("is_mlc", False)),
                mlc_reference=(validated_data.get("mlc_reference") or "").strip(),
                status=ErVisitStatus.REGISTERED,
                created_by=ctx.user,
                updated_by=ctx.user,
            )

            exc_reason = (validated_data.get("billing_exception_reason") or "").strip()
            if exc_reason:
                can_approve_exc = has_scoped_permission(
                    ctx.user,
                    ctx.grant,
                    module_code="FR-ER",
                    resource_code="billing_exception",
                    action=PermissionAction.APPROVE,
                    department_id=target_dept.id,
                )
                if not can_approve_exc:
                    raise PermissionDenied(
                        "Only authorized approvers may create an approved emergency billing exception."
                    )
                exc_num, _, _ = allocate_sequence_number(
                    "ER_BILLING_EXCEPTION", default_prefix="ERBX", default_padding=6
                )
                EmergencyBillingException.objects.create(
                    exception_number=exc_num,
                    hospital=ctx.hospital,
                    emergency_visit=visit,
                    patient=patient,
                    encounter=encounter,
                    exception_type=validated_data["billing_exception_type"],
                    status=ErBillingExceptionStatus.ACTIVE,
                    clinical_urgency_reason=exc_reason,
                    approved_by=ctx.user,
                    approved_at=now,
                )

            if validated_data.get("initial_triage"):
                if not has_scoped_permission(
                    ctx.user,
                    ctx.grant,
                    module_code="FR-ER",
                    resource_code="triage",
                    action=PermissionAction.CREATE,
                    department_id=target_dept.id,
                ):
                    raise PermissionDenied("Caller lacks FR-ER:triage:create permission.")
                _record_triage_internal(
                    request=request,
                    visit=visit,
                    ctx=ctx,
                    triage_data=validated_data["initial_triage"],
                    now=now,
                    correlation_id=corr_id,
                )

            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="er.visit_registered",
                module_code="FR-ER",
                resource_type="EmergencyVisit",
                resource_id=visit.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "visit_number": visit.visit_number,
                    "is_temporary_identity": is_temp,
                    "arrival_mode": visit.arrival_mode,
                    "is_mlc": visit.is_mlc,
                },
            )
            _try_notify_er_event(
                event_type="er.registered",
                event_key=f"er-reg-{visit.id}",
                title=f"ER Arrival {visit.visit_number}",
                message="Emergency visit registered and awaiting clinical triage/care.",
                resource_id=visit.id,
                department_id=visit.department_id,
                correlation_id=corr_id,
                created_by=ctx.user,
            )
            transaction.on_commit(
                lambda v_id=visit.id, v_ver=visit.version, v_st=visit.status, d_id=visit.department_id: (
                    _safe_emit_er_realtime(
                        event_type="er.visit.updated",
                        resource_type="emergency_visit",
                        resource_id=v_id,
                        version=v_ver,
                        status_value=v_st,
                        department_id=d_id,
                        correlation_id=corr_id,
                        occurred_at=now,
                    )
                )
            )
            loaded = _visit_detail_queryset().get(id=visit.id)
            body = EmergencyVisitDetailSerializer(loaded).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=body,
            )
            return 201, body
    except IntegrityError as exc:
        release_failed_idempotency_lease(lease_id=lease.lease_id, lease_token=lease.lease_token)
        raise NextCareApiError(
            code="DUPLICATE_ACTIVE_ER_VISIT",
            message="Patient already has an active Emergency visit or conflicting registration.",
            status_code=409,
        ) from exc
    except Exception:
        release_failed_idempotency_lease(lease_id=lease.lease_id, lease_token=lease.lease_token)
        raise


def record_er_triage(
    request, visit_id_raw: str, validated_data: dict[str, Any], *, raw_idempotency_key: str | None
) -> tuple[int, dict[str, Any]]:
    from .serializers import EmergencyTriageSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    visit_uuid = _parse_uuid_or_404(visit_id_raw, "EmergencyVisit")
    preview = EmergencyVisit.objects.only("department_id").filter(id=visit_uuid).first()
    ctx = resolve_er_actor_context(
        request,
        required_permissions=[("FR-ER", "triage", PermissionAction.CREATE)],
        target_department_id=preview.department_id if preview else None,
        audit_resource_type="EmergencyTriage",
        audit_resource_id=visit_uuid,
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-ER:triage:{visit_uuid}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "visit_id": str(visit_uuid),
                "triage_category": validated_data["triage_category"],
                "is_retriage": bool(validated_data.get("is_retriage", False)),
                "pulse_bpm": validated_data.get("pulse_bpm"),
                "systolic_bp_mmhg": validated_data.get("systolic_bp_mmhg"),
            }
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    now = timezone.now()
    try:
        with transaction.atomic():
            visit = (
                EmergencyVisit.objects.select_for_update(of=("self",))
                .select_related("encounter", "patient", "department", "attending_doctor")
                .filter(id=visit_uuid, hospital=ctx.hospital)
                .first()
            )
            if visit is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Emergency visit was not found.", status_code=404
                )
            if visit.status in TERMINAL_ER_DISPOSITION_STATUSES:
                raise NextCareApiError(
                    code="ER_VISIT_CLOSED",
                    message=f"Visit {visit.visit_number} is closed ('{visit.status}') and cannot be triaged.",
                    status_code=409,
                )
            triage = _record_triage_internal(
                request=request,
                visit=visit,
                ctx=ctx,
                triage_data=validated_data,
                now=now,
                correlation_id=corr_id,
            )
            body = EmergencyTriageSerializer(triage).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=body,
            )
            return 201, body
    except Exception:
        release_failed_idempotency_lease(lease_id=lease.lease_id, lease_token=lease.lease_token)
        raise


def record_er_clinical_assessment(
    request, visit_id_raw: str, validated_data: dict[str, Any]
) -> EmergencyClinicalAssessment:
    visit_uuid = _parse_uuid_or_404(visit_id_raw, "EmergencyVisit")
    preview = EmergencyVisit.objects.only("department_id").filter(id=visit_uuid).first()
    ctx = resolve_er_actor_context(
        request,
        required_permissions=[("FR-ER", "assessment", PermissionAction.CREATE)],
        target_department_id=preview.department_id if preview else None,
        audit_resource_type="EmergencyClinicalAssessment",
        audit_resource_id=visit_uuid,
    )
    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    now = timezone.now()

    with transaction.atomic():
        visit = (
            EmergencyVisit.objects.select_for_update(of=("self",))
            .select_related("encounter", "patient", "department", "attending_doctor")
            .filter(id=visit_uuid, hospital=ctx.hospital)
            .first()
        )
        if visit is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Emergency visit was not found.", status_code=404
            )
        if visit.status in TERMINAL_ER_DISPOSITION_STATUSES:
            raise NextCareApiError(
                code="ER_VISIT_CLOSED",
                message=f"Visit {visit.visit_number} is closed ('{visit.status}').",
                status_code=409,
            )

        doc_profile = (
            DoctorProfile.objects.filter(user=ctx.user, department__hospital=ctx.hospital).first()
            if ctx.role_code == "R-03"
            else None
        )
        if doc_profile is not None and visit.attending_doctor_id is None:
            visit.attending_doctor = doc_profile
            visit.encounter.doctor = doc_profile
            visit.encounter.save(update_fields=["doctor", "updated_at"])

        clinical_note = None
        clinical_dx = None
        if validated_data.get("sync_to_emr", True):
            clinical_note = ClinicalNote.objects.create(
                encounter=visit.encounter,
                patient=visit.patient,
                note_type=NoteType.PROGRESS,
                note_status=NoteStatus.FINAL,
                current_version=1,
                created_by=ctx.user,
                finalized_by=ctx.user,
                finalized_at=now,
            )
            ClinicalNoteVersion.objects.create(
                clinical_note=clinical_note,
                version_number=1,
                content={
                    "source": "FR-ER",
                    "visit_number": visit.visit_number,
                    "assessment_summary": validated_data["assessment_summary"],
                    "primary_survey_notes": validated_data.get("primary_survey_notes", ""),
                    "treatment_given": validated_data.get("treatment_given", ""),
                },
                author=ctx.user,
                recorded_at=now,
                approval_status=NoteVersionApprovalStatus.FINAL,
            )
            dx_text = (validated_data.get("provisional_diagnosis_text") or "").strip()
            if dx_text:
                clinical_dx = ClinicalDiagnosis.objects.create(
                    encounter=visit.encounter,
                    patient=visit.patient,
                    diagnosis_text=dx_text[:300],
                    diagnosis_type=DiagnosisType.PROVISIONAL,
                    is_primary=not ClinicalDiagnosis.objects.filter(
                        encounter=visit.encounter, is_primary=True
                    ).exists(),
                    recorded_by=ctx.user,
                    recorded_at=now,
                    status=DiagnosisStatus.ACTIVE,
                )

        assessment = EmergencyClinicalAssessment.objects.create(
            emergency_visit=visit,
            hospital=ctx.hospital,
            patient=visit.patient,
            encounter=visit.encounter,
            department=visit.department,
            clinician=doc_profile or visit.attending_doctor,
            recorded_by=ctx.user,
            assessment_summary=validated_data["assessment_summary"].strip(),
            primary_survey_notes=validated_data.get("primary_survey_notes", "").strip(),
            treatment_given=validated_data.get("treatment_given", "").strip(),
            provisional_diagnosis_text=validated_data.get("provisional_diagnosis_text", "").strip(),
            escalation_required=bool(validated_data.get("escalation_required", False)),
            escalation_note=validated_data.get("escalation_note", "").strip(),
            clinical_note=clinical_note,
            clinical_diagnosis=clinical_dx,
            recorded_at=now,
        )

        if visit.status in (ErVisitStatus.REGISTERED, ErVisitStatus.TRIAGED):
            visit.status = ErVisitStatus.IN_TREATMENT
        visit.updated_by = ctx.user
        visit.version += 1
        visit.save(update_fields=["attending_doctor", "status", "updated_by", "version", "updated_at"])

        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action="er.clinical_assessment_recorded",
            module_code="FR-ER",
            resource_type="EmergencyClinicalAssessment",
            resource_id=assessment.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "visit_number": visit.visit_number,
                "synced_to_emr": clinical_note is not None,
            },
        )
        transaction.on_commit(
            lambda v_id=visit.id, v_ver=visit.version, v_st=visit.status, d_id=visit.department_id: (
                _safe_emit_er_realtime(
                    event_type="er.visit.updated",
                    resource_type="emergency_visit",
                    resource_id=v_id,
                    version=v_ver,
                    status_value=v_st,
                    department_id=d_id,
                    correlation_id=corr_id,
                    occurred_at=now,
                )
            )
        )
        return assessment


def assign_er_observation_bed(
    request, visit_id_raw: str, validated_data: dict[str, Any], *, raw_idempotency_key: str | None
) -> tuple[int, dict[str, Any]]:
    from .serializers import EmergencyVisitDetailSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    visit_uuid = _parse_uuid_or_404(visit_id_raw, "EmergencyVisit")
    preview = EmergencyVisit.objects.only("department_id").filter(id=visit_uuid).first()
    ctx = resolve_er_actor_context(
        request,
        required_permissions=[("FR-ER", "visit", PermissionAction.UPDATE)],
        target_department_id=preview.department_id if preview else None,
        audit_resource_id=visit_uuid,
    )
    bed_uuid = validated_data["bed_id"]
    lease = acquire_idempotency_lease(
        scope=f"FR-ER:obs_bed:{visit_uuid}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {"visit_id": str(visit_uuid), "bed_id": str(bed_uuid)}
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    try:
        with transaction.atomic():
            visit = (
                EmergencyVisit.objects.select_for_update(of=("self",))
                .select_related("patient", "encounter", "department")
                .filter(id=visit_uuid, hospital=ctx.hospital)
                .first()
            )
            if visit is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Emergency visit was not found.", status_code=404
                )
            if visit.status in TERMINAL_ER_DISPOSITION_STATUSES:
                raise NextCareApiError(
                    code="ER_VISIT_CLOSED",
                    message=f"Visit {visit.visit_number} is closed ('{visit.status}').",
                    status_code=409,
                )
            if visit.observation_bed_allocation_id is not None:
                raise NextCareApiError(
                    code="ER_OBSERVATION_BED_ALREADY_ASSIGNED",
                    message="Visit already has an active ER observation bed.",
                    status_code=409,
                )
            bed_preview = Bed.objects.select_related("ward").filter(
                id=bed_uuid, hospital=ctx.hospital
            ).first()
            if bed_preview is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Selected ER bed was not found.", status_code=404
                )
            if (
                bed_preview.ward.ward_type != WardType.EMERGENCY
                and bed_preview.ward.department_id != visit.department_id
            ):
                raise NextCareApiError(
                    code="INVALID_ER_OBSERVATION_BED",
                    message="ER observation bed must belong to an Emergency ward or ER department.",
                    status_code=409,
                )

            bed_obj, alloc_obj = allocate_bed_for_admission(
                hospital_id=ctx.hospital.id,
                bed_id=bed_uuid,
                patient=visit.patient,
                admission_id=None,
                encounter=visit.encounter,
                actor_user=ctx.user,
                source_context=AllocationSourceContext.EMERGENCY,
                isolation_precaution=bool(validated_data.get("isolation_precaution", False)),
                notes=validated_data.get("notes") or f"ER Observation ({visit.visit_number})",
                correlation_id=corr_id,
            )
            visit.observation_bed = bed_obj
            visit.observation_bed_allocation = alloc_obj
            visit.status = ErVisitStatus.UNDER_OBSERVATION
            visit.updated_by = ctx.user
            visit.version += 1
            visit.save(
                update_fields=[
                    "observation_bed",
                    "observation_bed_allocation",
                    "status",
                    "updated_by",
                    "version",
                    "updated_at",
                ]
            )
            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="er.observation_bed_assigned",
                module_code="FR-ER",
                resource_type="EmergencyVisit",
                resource_id=visit.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "visit_number": visit.visit_number,
                    "bed_id": str(bed_obj.id),
                    "bed_code": bed_obj.bed_code,
                },
            )
            body = EmergencyVisitDetailSerializer(_visit_detail_queryset().get(id=visit.id)).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=body,
            )
            return 200, body
    except IntegrityError as exc:
        release_failed_idempotency_lease(lease_id=lease.lease_id, lease_token=lease.lease_token)
        raise NextCareApiError(
            code="ER_BED_CONCURRENCY_CONFLICT",
            message="Concurrent observation bed assignment detected.",
            status_code=409,
        ) from exc
    except Exception:
        release_failed_idempotency_lease(lease_id=lease.lease_id, lease_token=lease.lease_token)
        raise


def create_er_billing_exception(
    request, visit_id_raw: str, validated_data: dict[str, Any], *, raw_idempotency_key: str | None
) -> tuple[int, dict[str, Any]]:
    from .serializers import EmergencyBillingExceptionSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    visit_uuid = _parse_uuid_or_404(visit_id_raw, "EmergencyVisit")
    preview = EmergencyVisit.objects.only("department_id").filter(id=visit_uuid).first()
    ctx = resolve_er_actor_context(
        request,
        required_permissions=[("FR-ER", "billing_exception", PermissionAction.APPROVE)],
        target_department_id=preview.department_id if preview else None,
        audit_resource_type="EmergencyBillingException",
        audit_resource_id=visit_uuid,
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-ER:bil_exc:{visit_uuid}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "visit_id": str(visit_uuid),
                "exception_type": validated_data["exception_type"],
                "reason": validated_data["clinical_urgency_reason"],
            }
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    now = timezone.now()
    try:
        with transaction.atomic():
            visit = (
                EmergencyVisit.objects.select_for_update(of=("self",))
                .filter(id=visit_uuid, hospital=ctx.hospital)
                .first()
            )
            if visit is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Emergency visit was not found.", status_code=404
                )
            if visit.status in TERMINAL_ER_DISPOSITION_STATUSES:
                raise NextCareApiError(
                    code="ER_VISIT_CLOSED",
                    message=f"Visit {visit.visit_number} is closed ('{visit.status}').",
                    status_code=409,
                )
            exc_num, _, _ = allocate_sequence_number(
                "ER_BILLING_EXCEPTION", default_prefix="ERBX", default_padding=6
            )
            exc_obj = EmergencyBillingException.objects.create(
                exception_number=exc_num,
                hospital=ctx.hospital,
                emergency_visit=visit,
                patient=visit.patient,
                encounter=visit.encounter,
                exception_type=validated_data["exception_type"],
                status=ErBillingExceptionStatus.ACTIVE,
                clinical_urgency_reason=validated_data["clinical_urgency_reason"].strip(),
                notes=validated_data.get("notes", "").strip(),
                approved_by=ctx.user,
                approved_at=now,
            )
            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="er.billing_exception_approved",
                module_code="FR-ER",
                resource_type="EmergencyBillingException",
                resource_id=exc_obj.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "exception_number": exc_obj.exception_number,
                    "exception_type": exc_obj.exception_type,
                    "visit_number": visit.visit_number,
                },
            )
            body = EmergencyBillingExceptionSerializer(exc_obj).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=body,
            )
            return 201, body
    except Exception:
        release_failed_idempotency_lease(lease_id=lease.lease_id, lease_token=lease.lease_token)
        raise


def place_er_stat_order(
    request, visit_id_raw: str, validated_data: dict[str, Any], *, raw_idempotency_key: str | None
) -> tuple[int, dict[str, Any]]:
    from .serializers import EmergencyStatOrderSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    visit_uuid = _parse_uuid_or_404(visit_id_raw, "EmergencyVisit")
    preview = EmergencyVisit.objects.only("department_id").filter(id=visit_uuid).first()
    ctx = resolve_er_actor_context(
        request,
        required_permissions=[("FR-ER", "stat_order", PermissionAction.CREATE)],
        target_department_id=preview.department_id if preview else None,
        audit_resource_type="EmergencyStatOrder",
        audit_resource_id=visit_uuid,
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-ER:stat:{visit_uuid}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256({"visit_id": visit_uuid, **validated_data}),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    now = timezone.now()
    try:
        with transaction.atomic():
            visit = (
                EmergencyVisit.objects.select_for_update(of=("self",))
                .select_related("encounter", "patient", "department", "attending_doctor")
                .filter(id=visit_uuid, hospital=ctx.hospital)
                .first()
            )
            if visit is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Emergency visit was not found.", status_code=404
                )
            if visit.status in TERMINAL_ER_DISPOSITION_STATUSES:
                raise NextCareApiError(
                    code="ER_VISIT_CLOSED",
                    message=f"Visit {visit.visit_number} is closed ('{visit.status}').",
                    status_code=409,
                )

            # Resolve or atomically approve emergency billing exception so STAT care is never delayed
            billing_exc = None
            if validated_data.get("billing_exception_id"):
                billing_exc = EmergencyBillingException.objects.filter(
                    id=validated_data["billing_exception_id"],
                    emergency_visit=visit,
                    status=ErBillingExceptionStatus.ACTIVE,
                ).first()
                if billing_exc is None:
                    raise NextCareApiError(
                        code="INVALID_BILLING_EXCEPTION",
                        message="Specified billing_exception_id is not active on this ER visit.",
                        status_code=409,
                    )
            else:
                billing_exc = (
                    EmergencyBillingException.objects.filter(
                        emergency_visit=visit, status=ErBillingExceptionStatus.ACTIVE
                    )
                    .order_by("-approved_at")
                    .first()
                )
                if billing_exc is None:
                    inline_reason = (validated_data.get("billing_exception_reason") or "").strip()
                    if not inline_reason:
                        raise NextCareApiError(
                            code="EMERGENCY_BILLING_EXCEPTION_REQUIRED",
                            message=(
                                "Approved EmergencyBillingException or inline billing_exception_reason is required for STAT orders."
                            ),
                            status_code=409,
                        )
                    can_approve = has_scoped_permission(
                        ctx.user,
                        ctx.grant,
                        module_code="FR-ER",
                        resource_code="billing_exception",
                        action=PermissionAction.APPROVE,
                        department_id=visit.department_id,
                    )
                    if not can_approve:
                        raise PermissionDenied(
                            "Caller lacks FR-ER:billing_exception:approve permission."
                        )
                    exc_num, _, _ = allocate_sequence_number(
                        "ER_BILLING_EXCEPTION", default_prefix="ERBX", default_padding=6
                    )
                    billing_exc = EmergencyBillingException.objects.create(
                        exception_number=exc_num,
                        hospital=ctx.hospital,
                        emergency_visit=visit,
                        patient=visit.patient,
                        encounter=visit.encounter,
                        exception_type=validated_data["billing_exception_type"],
                        status=ErBillingExceptionStatus.ACTIVE,
                        clinical_urgency_reason=inline_reason,
                        approved_by=ctx.user,
                        approved_at=now,
                    )

            # Bind attending ER doctor onto visit/encounter cleanly if unassigned
            caller_doc = DoctorProfile.objects.filter(
                user=ctx.user, department__hospital=ctx.hospital
            ).first()
            if caller_doc is not None and visit.encounter.doctor_id is None:
                visit.attending_doctor = caller_doc
                visit.encounter.doctor = caller_doc
                visit.encounter.save(update_fields=["doctor", "updated_at"])

            otype = validated_data["order_type"]
            lab_order_obj = None
            rad_order_obj = None
            rx_obj = None

            if otype == ErStatOrderType.LABORATORY:
                try:
                    lab_order_obj, _ = create_lab_order(
                        hospital_id=ctx.hospital.id,
                        actor=ctx.user,
                        patient_id=visit.patient_id,
                        encounter_id=visit.encounter_id,
                        ordering_department_id=visit.department_id,
                        lab_department_id=validated_data["lab_department_id"],
                        test_ids=validated_data.get("test_ids", []),
                        package_ids=validated_data.get("package_ids", []),
                        priority=LabOrderPriority.STAT,
                        clinical_notes=validated_data["clinical_indication"],
                        idempotency_key=f"er-stat-{idempotency_key}"[:120],
                        request=request,
                    )
                except LabWorkflowError as exc:
                    raise NextCareApiError(
                        code=exc.code, message=exc.message, status_code=exc.http_status
                    ) from exc

            elif otype == ErStatOrderType.RADIOLOGY:
                rad_dept = Department.objects.filter(
                    id=validated_data["radiology_department_id"],
                    hospital=ctx.hospital,
                    is_active=True,
                ).first()
                proc = ImagingProcedure.objects.filter(
                    id=validated_data["procedure_id"],
                    hospital=ctx.hospital,
                    is_active=True,
                ).first()
                if rad_dept is None or proc is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Active Radiology department or ImagingProcedure was not found.",
                        status_code=404,
                    )
                rad_order_obj = create_radiology_order(
                    hospital_id=ctx.hospital.id,
                    patient=visit.patient,
                    encounter=visit.encounter,
                    procedure=proc,
                    ordering_department=visit.department,
                    radiology_department=rad_dept,
                    actor=ctx.user,
                    data={
                        "priority": ImagingPriority.STAT,
                        "clinical_indication": validated_data["clinical_indication"],
                        "instructions": validated_data.get("instructions", ""),
                        "idempotency_key": f"er-rad-{idempotency_key}"[:120],
                    },
                )

            elif otype == ErStatOrderType.MEDICATION:
                doc_prof = caller_doc or visit.attending_doctor
                if doc_prof is None:
                    raise NextCareApiError(
                        code="ATTENDING_DOCTOR_REQUIRED",
                        message="Active DoctorProfile is required to prescribe STAT emergency medications.",
                        status_code=409,
                    )
                from apps.prescriptions.serializers import PrescriptionCreateSerializer
                from apps.prescriptions.services import (
                    create_prescription,
                    finalize_prescription,
                )

                items = []
                for item in validated_data["items"]:
                    med = None
                    if item.get("medicine_id"):
                        med = Medicine.objects.filter(
                            id=item["medicine_id"], is_active=True
                        ).first()
                        if med is None:
                            raise NextCareApiError(
                                code="RESOURCE_NOT_FOUND",
                                message="Selected formulary medicine was not found or is inactive.",
                                status_code=404,
                            )
                        active_allergies = list(
                            PatientAllergy.objects.filter(
                                patient=visit.patient, status=AllergyStatus.ACTIVE
                            ).values_list("substance", flat=True)
                        )
                        med_tokens = {med.generic_name.lower(), (med.brand_name or "").lower()}
                        for sub in active_allergies:
                            if sub and any(sub.lower() in t or t in sub.lower() for t in med_tokens if t):
                                raise NextCareApiError(
                                    code="ALLERGY_CONFLICT",
                                    message=f"Patient has documented active allergy to '{sub}'.",
                                    status_code=409,
                                )
                    line = dict(item)
                    if med:
                        for field in ("dosage_form", "strength", "non_formulary_reason"):
                            line.pop(field, None)
                    else:
                        line.pop("medicine_id", None)
                        line.update(
                            is_non_formulary=True,
                            generic_name=item["non_formulary_medicine_name"],
                            brand_name=item.get("non_formulary_brand_name", ""),
                        )
                    items.append(line)
                serializer = PrescriptionCreateSerializer(data={
                    "encounter_id": visit.encounter_id, "patient_id": visit.patient_id,
                    "department_id": visit.department_id, "items": items,
                    "clinical_instructions": f"ER STAT: {validated_data['clinical_indication']}",
                })
                serializer.is_valid(raise_exception=True)
                draft = create_prescription(
                    request, serializer.validated_data,
                    raw_idempotency_key=f"er-rx-{lease.lease_id}",
                )
                rx_id = draft.payload["id"]
                finalize_prescription(
                    request, str(rx_id),
                    {"non_formulary_reviewed": validated_data.get("non_formulary_reviewed", False)},
                    raw_idempotency_key=f"er-finalize-{rx_id}",
                )
                rx_obj = Prescription.objects.get(pk=rx_id)

            stat_num, _, _ = allocate_sequence_number(
                "ER_STAT_ORDER", default_prefix="ERST", default_padding=6
            )
            svc_code = (validated_data.get("service_code") or "").strip()
            charge_status = "deferred_emergency_exception"
            stat_order = EmergencyStatOrder.objects.create(
                stat_order_number=stat_num,
                hospital=ctx.hospital,
                emergency_visit=visit,
                patient=visit.patient,
                encounter=visit.encounter,
                department=visit.department,
                order_type=otype,
                status=ErStatOrderStatus.ORDERED,
                priority="stat",
                clinical_indication=validated_data["clinical_indication"].strip(),
                instructions=validated_data.get("instructions", "").strip(),
                service_code=svc_code,
                billing_exception=billing_exc,
                billing_bypass_applied=True,
                billing_charge_status=charge_status,
                lab_order=lab_order_obj,
                imaging_order=rad_order_obj,
                prescription=rx_obj,
                ordered_by=ctx.user,
                ordered_at=now,
            )

            # Emit canonical billing.charge_requested.v1 ONLY when authoritative ServiceCatalog + Tariff exist
            if svc_code:
                svc = ServiceCatalog.objects.filter(service_code=svc_code, is_active=True).first()
                has_tariff = (
                    svc is not None
                    and Tariff.objects.filter(
                        service=svc, is_active=True, effective_from__lte=now
                    )
                    .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=now))
                    .exists()
                )
                if svc is not None and has_tariff:
                    ev_id = uuid.uuid4()
                    charge_event = IntegrationOutbox.objects.create(
                        event_id=ev_id,
                        event_type="billing.charge_requested.v1",
                        schema_version=1,
                        aggregate_type="EmergencyStatOrder",
                        aggregate_id=stat_order.id,
                        payload={
                            "event_id": str(ev_id),
                            "source_module": "FR-ER",
                            "source_record_id": str(stat_order.id),
                            "charge_key": f"er-stat:{stat_order.stat_order_number.lower()}",
                            "patient_id": str(visit.patient_id),
                            "encounter_id": str(visit.encounter_id),
                            "admission_id": None,
                            "service_code": svc.service_code,
                            "description": f"ER STAT {otype}: {stat_order.stat_order_number}"[:240],
                            "quantity": "1.000",
                            "unit_price": None,
                            "discount_amount": "0.00",
                            "tax_code": svc.tax_code or "",
                            "performed_at": now.isoformat(),
                            "ordered_by_user_id": str(ctx.user.id),
                            "approved_by_user_id": str(billing_exc.approved_by_id),
                            "idempotency_key": f"er-chg-{stat_order.id}",
                            "correlation_id": str(corr_id),
                        },
                        occurred_at=now,
                        available_at=now,
                        status=OutboxStatus.PENDING,
                        correlation_id=corr_id,
                    )
                    transaction.on_commit(
                        lambda oid=charge_event.id: schedule_outbox_dispatch(oid)
                    )
                    stat_order.billing_charge_status = "charge_emitted"
                    stat_order.save(update_fields=["billing_charge_status", "updated_at"])

            if visit.status in (ErVisitStatus.REGISTERED, ErVisitStatus.TRIAGED):
                visit.status = ErVisitStatus.IN_TREATMENT
            visit.updated_by = ctx.user
            visit.version += 1
            visit.save(update_fields=["attending_doctor", "status", "updated_by", "version", "updated_at"])

            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="er.stat_order_created",
                module_code="FR-ER",
                resource_type="EmergencyStatOrder",
                resource_id=stat_order.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "stat_order_number": stat_order.stat_order_number,
                    "order_type": otype,
                    "billing_exception_number": billing_exc.exception_number,
                    "billing_charge_status": stat_order.billing_charge_status,
                },
            )
            _try_notify_er_event(
                event_type="er.stat_order_created",
                event_key=f"er-stat-{stat_order.id}",
                title=f"ER STAT {otype.upper()}: {stat_order.stat_order_number}",
                message="Urgent STAT emergency order initiated under approved billing exception.",
                resource_id=visit.id,
                department_id=visit.department_id,
                correlation_id=corr_id,
                created_by=ctx.user,
                priority="high",
            )
            transaction.on_commit(
                lambda s_id=stat_order.id, s_ver=stat_order.version, s_st=stat_order.status, d_id=visit.department_id: (
                    _safe_emit_er_realtime(
                        event_type="er.stat_order.updated",
                        resource_type="emergency_stat_order",
                        resource_id=s_id,
                        version=s_ver,
                        status_value=s_st,
                        department_id=d_id,
                        correlation_id=corr_id,
                        occurred_at=now,
                    )
                )
            )
            body = EmergencyStatOrderSerializer(stat_order).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=body,
            )
            return 201, body
    except Exception:
        release_failed_idempotency_lease(lease_id=lease.lease_id, lease_token=lease.lease_token)
        raise


def cancel_er_stat_order(
    request, order_id_raw: str, validated_data: dict[str, Any]
) -> EmergencyStatOrder:
    order_uuid = _parse_uuid_or_404(order_id_raw, "EmergencyStatOrder")
    preview = EmergencyStatOrder.objects.only("department_id").filter(id=order_uuid).first()
    ctx = resolve_er_actor_context(
        request,
        required_permissions=[("FR-ER", "stat_order", PermissionAction.UPDATE)],
        target_department_id=preview.department_id if preview else None,
        audit_resource_type="EmergencyStatOrder",
        audit_resource_id=order_uuid,
    )
    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    now = timezone.now()

    with transaction.atomic():
        stat_order = (
            EmergencyStatOrder.objects.select_for_update(of=("self",))
            .select_related("emergency_visit", "prescription")
            .filter(id=order_uuid, hospital=ctx.hospital)
            .first()
        )
        if stat_order is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="ER STAT order was not found.", status_code=404
            )
        if stat_order.status == ErStatOrderStatus.CANCELLED:
            raise NextCareApiError(
                code="ALREADY_CANCELLED", message="ER STAT order is already cancelled.", status_code=409
            )
        if stat_order.status == ErStatOrderStatus.COMPLETED:
            raise NextCareApiError(
                code="ORDER_COMPLETED", message="Completed ER STAT order cannot be cancelled.", status_code=409
            )

        reason = validated_data["cancellation_reason"].strip()
        if stat_order.billing_charge_status == "charge_emitted" or IntegrationOutbox.objects.filter(
            event_type="billing.charge_requested.v1", aggregate_id=stat_order.id
        ).exists():
            raise NextCareApiError(
                code="BILLING_REVERSAL_REQUIRED",
                message="A billed STAT order requires a coordinated billing reversal.",
                status_code=424,
            )
        if stat_order.order_type == ErStatOrderType.LABORATORY and stat_order.lab_order_id:
            from apps.laboratory.services import cancel_lab_order

            try:
                cancel_lab_order(stat_order.lab_order, actor=ctx.user, reason=reason, request=request)
            except LabWorkflowError as exc:
                raise NextCareApiError(
                    code=exc.code, message=exc.message, status_code=exc.http_status
                ) from exc
        elif stat_order.order_type == ErStatOrderType.RADIOLOGY and stat_order.imaging_order_id:
            from apps.radiology.services import transition

            transition(stat_order.imaging_order, to_status="cancelled", actor=ctx.user, reason=reason)
        elif stat_order.order_type == ErStatOrderType.MEDICATION and stat_order.prescription_id:
            from apps.prescriptions.services import cancel_prescription

            cancel_prescription(
                request, str(stat_order.prescription_id), {"cancellation_reason": reason},
                raw_idempotency_key=f"er-cancel-{stat_order.id}",
            )
        elif stat_order.order_type != ErStatOrderType.PROCEDURE:
            raise NextCareApiError(
                code="STAT_ORDER_LINK_REQUIRED",
                message="Cannot confirm cancellation without a linked clinical order.",
                status_code=424,
            )
        stat_order.status = ErStatOrderStatus.CANCELLED
        stat_order.cancelled_by = ctx.user
        stat_order.cancelled_at = now
        stat_order.cancellation_reason = reason
        stat_order.version += 1
        stat_order.save()

        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action="er.stat_order_cancelled",
            module_code="FR-ER",
            resource_type="EmergencyStatOrder",
            resource_id=stat_order.id,
            outcome=AuditOutcome.SUCCESS,
            reason=reason,
        )
        transaction.on_commit(
            lambda s_id=stat_order.id, s_ver=stat_order.version, d_id=stat_order.department_id: (
                _safe_emit_er_realtime(
                    event_type="er.stat_order.updated",
                    resource_type="emergency_stat_order",
                    resource_id=s_id,
                    version=s_ver,
                    status_value=ErStatOrderStatus.CANCELLED,
                    department_id=d_id,
                    correlation_id=corr_id,
                    occurred_at=now,
                )
            )
        )
        return stat_order


def _repoint_temporary_patient_references(
    *, temp_patient: Patient, target_patient: Patient
) -> dict[str, int]:
    """Preserve clinical, diagnostic, billing, and financial records onto canonical target_patient."""
    counts: dict[str, int] = {}

    def _mv(label: str, qs) -> None:
        updated = qs.update(patient=target_patient)
        if updated:
            counts[label] = updated

    # The dispatcher locks outbox before inbox. Never rewrite a payload which
    # may already be in flight, or let an unconsumed charge survive the merge.
    from apps.billing.services import BILLING_CONSUMER_NAME, compute_charge_event_sha256
    from apps.integration.models import InboxStatus, IntegrationInbox

    events = IntegrationOutbox.objects.select_for_update().filter(
        event_type="billing.charge_requested.v1", payload__patient_id=str(temp_patient.id)
    ).order_by("id")
    for event in events:
        if not IntegrationInbox.objects.select_for_update().filter(
            consumer_name=BILLING_CONSUMER_NAME,
            event_id=event.payload.get("event_id"),
            event_type=event.event_type,
            payload_sha256=compute_charge_event_sha256(event.payload),
            status=InboxStatus.PROCESSED,
        ).exists():
            raise NextCareApiError(
                code="PATIENT_BILLING_PENDING",
                message="Resolve outstanding billing events before merging this identity.",
                status_code=409,
            )
    charges = BillingChargeRequest.objects.filter(patient_id=temp_patient.id)
    # Do not reparent a charge concurrently with invoice creation.
    charge_states = list(
        charges.select_for_update().order_by("id").values_list("status", flat=True)
    )
    if any(state != "pending" for state in charge_states) or any(
        model.objects.filter(patient_id=temp_patient.id).exists()
        for model in (Invoice, Payment, Refund)
    ):
        raise NextCareApiError(
            code="FINANCIAL_IDENTITY_HANDOFF_REQUIRED",
            message="Issued financial documents require a billing identity transfer.",
            status_code=424,
        )

    _mv("appointments", Appointment.objects.filter(patient=temp_patient))
    _mv("queue_tokens", QueueToken.objects.filter(patient=temp_patient))
    _mv("encounters", Encounter.objects.filter(patient=temp_patient))
    _mv("opd_referrals", OpdReferral.objects.filter(patient=temp_patient))
    _mv("opd_admission_recs", OpdAdmissionRecommendation.objects.filter(patient=temp_patient))
    _mv("opd_certificates", OpdMedicalCertificate.objects.filter(patient=temp_patient))
    _mv("opd_followups", OpdFollowUpPlan.objects.filter(patient=temp_patient))
    _mv("emr_allergies", PatientAllergy.objects.filter(patient=temp_patient))
    _mv("emr_diagnoses", ClinicalDiagnosis.objects.filter(patient=temp_patient))
    _mv("emr_notes", ClinicalNote.objects.filter(patient=temp_patient))
    _mv("nursing_assessments", NursingAssessment.objects.filter(patient=temp_patient))
    _mv("nursing_care_plans", NursingCarePlan.objects.filter(patient=temp_patient))
    _mv("nursing_mar", MedicationAdministrationRecord.objects.filter(patient=temp_patient))
    _mv("nursing_io", IntakeOutputRecord.objects.filter(patient=temp_patient))
    _mv("nursing_senior_approvals", SeniorNursingApproval.objects.filter(patient=temp_patient))
    _mv("bed_allocations", BedAllocation.objects.filter(patient=temp_patient))
    _mv("bed_transfers", BedTransferHistory.objects.filter(patient=temp_patient))
    _mv("ipd_admissions", Admission.objects.filter(patient=temp_patient))
    _mv("ipd_charges", AdmissionChargeRecord.objects.filter(patient=temp_patient))
    _mv("ipd_progress_notes", AdmissionProgressNote.objects.filter(patient=temp_patient))
    _mv("ipd_orders", InpatientOrder.objects.filter(patient=temp_patient))
    _mv("ipd_discharge_summaries", DischargeSummary.objects.filter(patient=temp_patient))
    _mv("lab_orders", LabOrder.objects.filter(patient=temp_patient))
    _mv("imaging_orders", ImagingOrder.objects.filter(patient=temp_patient))
    _mv("prescriptions", Prescription.objects.filter(patient=temp_patient))
    _mv("patient_guardians", PatientGuardian.objects.filter(patient=temp_patient))
    _mv("patient_emergency_contacts", PatientEmergencyContact.objects.filter(patient=temp_patient))
    _mv("patient_consents", PatientConsent.objects.filter(patient=temp_patient))
    _mv("er_triages", EmergencyTriage.objects.filter(patient=temp_patient))
    _mv("er_assessments", EmergencyClinicalAssessment.objects.filter(patient=temp_patient))
    _mv("er_billing_exceptions", EmergencyBillingException.objects.filter(patient=temp_patient))
    _mv("er_stat_orders", EmergencyStatOrder.objects.filter(patient=temp_patient))
    _mv("er_visits", EmergencyVisit.objects.filter(patient=temp_patient))
    if charge_states:
        counts["billing_charges"] = charges.update(patient_id=target_patient.id)

    for ident in PatientIdentifier.objects.filter(patient=temp_patient, is_active=True):
        conflict = PatientIdentifier.objects.filter(
            identifier_type=ident.identifier_type,
            issuing_authority=ident.issuing_authority,
            identifier_value=ident.identifier_value,
            is_active=True,
        ).exclude(patient=temp_patient).exists()
        if not conflict:
            ident.patient = target_patient
            ident.save(update_fields=["patient"])
            counts["patient_identifiers"] = counts.get("patient_identifiers", 0) + 1

    # Preserve temporary ER UHID as verified historical alias on canonical target_patient
    if not PatientIdentifier.objects.filter(
        identifier_type="ER_TEMP_ID",
        identifier_value=temp_patient.uhid,
        is_active=True,
    ).exists():
        PatientIdentifier.objects.create(
            patient=target_patient,
            identifier_type="ER_TEMP_ID",
            identifier_value=temp_patient.uhid,
            issuing_authority=temp_patient.hospital.hospital_code,
            is_verified=True,
            verification_source=IdentifierVerificationSource.MANUAL_STAFF_SIGHTING,
            verified_at=timezone.now(),
        )
    return counts


def initiate_er_reconciliation(
    request, visit_id_raw: str, validated_data: dict[str, Any], *, raw_idempotency_key: str | None
) -> tuple[int, dict[str, Any]]:
    from .serializers import EmergencyReconciliationRecordSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    visit_uuid = _parse_uuid_or_404(visit_id_raw, "EmergencyVisit")
    preview = EmergencyVisit.objects.only("department_id").filter(id=visit_uuid).first()
    ctx = resolve_er_actor_context(
        request,
        required_permissions=[("FR-ER", "reconciliation", PermissionAction.CREATE)],
        target_department_id=preview.department_id if preview else None,
        audit_resource_type="EmergencyReconciliationRecord",
        audit_resource_id=visit_uuid,
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-ER:reconcile:{visit_uuid}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "visit_id": str(visit_uuid),
                "mode": validated_data["mode"],
                "target_patient_id": (
                    str(validated_data["target_patient_id"])
                    if validated_data.get("target_patient_id")
                    else None
                ),
                "first_name": validated_data.get("first_name", ""),
                "verification_method": validated_data["verification_method"],
            }
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    now = timezone.now()
    try:
        with transaction.atomic():
            visit = (
                EmergencyVisit.objects.select_for_update(of=("self",))
                .select_related("patient", "temporary_patient")
                .filter(id=visit_uuid, hospital=ctx.hospital)
                .first()
            )
            if visit is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Emergency visit was not found.", status_code=404
                )
            if not visit.is_temporary_identity or visit.temporary_patient_id is None:
                raise NextCareApiError(
                    code="NOT_TEMPORARY_ER_VISIT",
                    message="Only temporary ER visits can be reconciled.",
                    status_code=409,
                )
            if visit.reconciliation_status in (
                ErReconciliationStatus.RECONCILED_PROMOTED,
                ErReconciliationStatus.RECONCILED_MERGED,
            ):
                raise NextCareApiError(
                    code="ALREADY_RECONCILED",
                    message="Temporary ER identity has already been reconciled.",
                    status_code=409,
                )
            temp_patient = Patient.objects.select_for_update(of=("self",)).get(
                id=visit.temporary_patient_id
            )
            if temp_patient.identity_status == IdentityStatus.MERGED:
                raise NextCareApiError(
                    code="ALREADY_MERGED",
                    message="Temporary patient identity is already merged.",
                    status_code=409,
                )

            mode = validated_data["mode"]
            rec_num, _, _ = allocate_sequence_number(
                "ER_RECONCILIATION", default_prefix="ERREC", default_padding=6
            )

            if mode == ErReconciliationMode.MERGE_INTO_EXISTING:
                target_pat = (
                    Patient.objects.select_for_update(of=("self",))
                    .filter(id=validated_data["target_patient_id"], hospital=ctx.hospital)
                    .first()
                )
                if target_pat is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Target permanent Patient was not found.",
                        status_code=404,
                    )
                if target_pat.id == temp_patient.id:
                    raise NextCareApiError(
                        code="INVALID_MERGE_TARGET",
                        message="Target permanent patient must differ from temporary patient.",
                        status_code=409,
                    )
                if (
                    target_pat.patient_type != PatientType.REGULAR
                    or target_pat.identity_status == IdentityStatus.MERGED
                ):
                    raise NextCareApiError(
                        code="INVALID_MERGE_TARGET",
                        message="Target patient must be an active permanent (regular) patient.",
                        status_code=409,
                    )
                rec = EmergencyReconciliationRecord.objects.create(
                    reconciliation_number=rec_num,
                    hospital=ctx.hospital,
                    emergency_visit=visit,
                    temporary_patient=temp_patient,
                    target_patient=target_pat,
                    mode=mode,
                    status=ErReconciliationDecisionStatus.PENDING_APPROVAL,
                    verification_method=validated_data["verification_method"].strip(),
                    verification_evidence=validated_data["verification_evidence"].strip(),
                    requested_by=ctx.user,
                    requested_at=now,
                )
                visit.reconciliation_status = ErReconciliationStatus.PENDING_MERGE_APPROVAL
                visit.updated_by = ctx.user
                visit.version += 1
                visit.save(update_fields=["reconciliation_status", "updated_by", "version", "updated_at"])

                record_audit_event(
                    request=request,
                    actor_user=ctx.user,
                    actor_role_code=ctx.role_code,
                    action="er.reconciliation_requested",
                    module_code="FR-ER",
                    resource_type="EmergencyReconciliationRecord",
                    resource_id=rec.id,
                    outcome=AuditOutcome.SUCCESS,
                    after_snapshot={
                        "reconciliation_number": rec.reconciliation_number,
                        "mode": mode,
                        "target_patient_id": str(target_pat.id),
                    },
                )
                _try_notify_er_event(
                    event_type="er.reconciliation_requested",
                    event_key=f"er-rec-req-{rec.id}",
                    title=f"ER Reconciliation Verification Needed ({visit.visit_number})",
                    message="Temporary ER patient match awaits secondary verification approval.",
                    resource_id=visit.id,
                    department_id=visit.department_id,
                    correlation_id=corr_id,
                    created_by=ctx.user,
                )
            else:
                can_approve = has_scoped_permission(
                    ctx.user,
                    ctx.grant,
                    module_code="FR-ER",
                    resource_code="reconciliation",
                    action=PermissionAction.APPROVE,
                    department_id=visit.department_id,
                )
                if not can_approve:
                    raise PermissionDenied(
                        "Promotion to permanent UHID requires FR-ER:reconciliation:approve permission."
                    )
                old_temp_uhid = temp_patient.uhid
                perm_uhid = SharedAdminUhidAllocator().allocate_uhid(hospital=ctx.hospital)
                temp_patient.uhid = perm_uhid
                temp_patient.patient_type = PatientType.REGULAR
                temp_patient.identity_status = IdentityStatus.VERIFIED
                temp_patient.first_name = validated_data["first_name"].strip()
                if validated_data.get("middle_name"):
                    temp_patient.middle_name = validated_data["middle_name"].strip()
                if validated_data.get("last_name"):
                    temp_patient.last_name = validated_data["last_name"].strip()
                if validated_data.get("date_of_birth") is not None:
                    temp_patient.date_of_birth = validated_data["date_of_birth"]
                if validated_data.get("approximate_age") is not None:
                    temp_patient.age_years_estimate = validated_data["approximate_age"]
                if validated_data.get("sex"):
                    temp_patient.sex_at_registration = validated_data["sex"]
                if validated_data.get("phone"):
                    temp_patient.mobile_primary = validated_data["phone"].strip()
                temp_patient.updated_by_id = ctx.user.id
                temp_patient.full_clean()
                temp_patient.save()

                if not PatientIdentifier.objects.filter(
                    identifier_type="ER_TEMP_ID", identifier_value=old_temp_uhid, is_active=True
                ).exists():
                    PatientIdentifier.objects.create(
                        patient=temp_patient,
                        identifier_type="ER_TEMP_ID",
                        identifier_value=old_temp_uhid,
                        issuing_authority=ctx.hospital.hospital_code,
                        is_verified=True,
                        verification_source=IdentifierVerificationSource.MANUAL_STAFF_SIGHTING,
                        verified_by_id=ctx.user.id,
                        verified_at=now,
                    )

                visit.reconciliation_status = ErReconciliationStatus.RECONCILED_PROMOTED
                visit.reconciled_by = ctx.user
                visit.reconciled_at = now
                visit.updated_by = ctx.user
                visit.version += 1
                visit.save(
                    update_fields=[
                        "reconciliation_status",
                        "reconciled_by",
                        "reconciled_at",
                        "updated_by",
                        "version",
                        "updated_at",
                    ]
                )
                rec = EmergencyReconciliationRecord.objects.create(
                    reconciliation_number=rec_num,
                    hospital=ctx.hospital,
                    emergency_visit=visit,
                    temporary_patient=temp_patient,
                    target_patient=temp_patient,
                    mode=mode,
                    status=ErReconciliationDecisionStatus.EXECUTED,
                    verification_method=validated_data["verification_method"].strip(),
                    verification_evidence=validated_data["verification_evidence"].strip(),
                    requested_by=ctx.user,
                    requested_at=now,
                    approved_by=ctx.user,
                    approved_at=now,
                    repointed_records_summary={
                        "old_temp_uhid": old_temp_uhid,
                        "new_permanent_uhid": perm_uhid,
                    },
                )
                record_audit_event(
                    request=request,
                    actor_user=ctx.user,
                    actor_role_code=ctx.role_code,
                    action="er.reconciliation_promoted",
                    module_code="FR-ER",
                    resource_type="EmergencyReconciliationRecord",
                    resource_id=rec.id,
                    outcome=AuditOutcome.SUCCESS,
                    after_snapshot={
                        "old_temp_uhid": old_temp_uhid,
                        "new_permanent_uhid": perm_uhid,
                    },
                )
                _try_notify_er_event(
                    event_type="er.reconciled",
                    event_key=f"er-rec-prom-{rec.id}",
                    title=f"ER Temporary Identity Promoted ({visit.visit_number})",
                    message=f"Temporary ER identity promoted to permanent UHID {perm_uhid}.",
                    resource_id=visit.id,
                    department_id=visit.department_id,
                    correlation_id=corr_id,
                    created_by=ctx.user,
                )

            body = EmergencyReconciliationRecordSerializer(rec).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=body,
            )
            return 201, body
    except Exception:
        release_failed_idempotency_lease(lease_id=lease.lease_id, lease_token=lease.lease_token)
        raise


def decide_er_reconciliation(
    request,
    rec_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    from .serializers import EmergencyReconciliationRecordSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    rec_uuid = _parse_uuid_or_404(rec_id_raw, "EmergencyReconciliationRecord")
    preview = (
        EmergencyReconciliationRecord.objects.select_related("emergency_visit")
        .filter(id=rec_uuid)
        .first()
    )
    ctx = resolve_er_actor_context(
        request,
        required_permissions=[("FR-ER", "reconciliation", PermissionAction.APPROVE)],
        target_department_id=preview.emergency_visit.department_id if preview else None,
        audit_resource_type="EmergencyReconciliationRecord",
        audit_resource_id=rec_uuid,
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-ER:reconcile_decide:{rec_uuid}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {"rec_id": str(rec_uuid), "decision": validated_data["decision"]}
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    now = timezone.now()
    try:
        with transaction.atomic():
            rec = (
                EmergencyReconciliationRecord.objects.select_for_update(of=("self",))
                .select_related("emergency_visit", "temporary_patient", "target_patient")
                .filter(id=rec_uuid, hospital=ctx.hospital)
                .first()
            )
            if rec is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="ER reconciliation request was not found.",
                    status_code=404,
                )
            if rec.status != ErReconciliationDecisionStatus.PENDING_APPROVAL:
                raise NextCareApiError(
                    code="RECONCILIATION_ALREADY_DECIDED",
                    message=f"Reconciliation {rec.reconciliation_number} is already '{rec.status}'.",
                    status_code=409,
                )

            visit = EmergencyVisit.objects.select_for_update(of=("self",)).get(
                id=rec.emergency_visit_id
            )
            decision = validated_data["decision"]

            if decision == "reject":
                rec.status = ErReconciliationDecisionStatus.REJECTED
                rec.approved_by = ctx.user
                rec.approved_at = now
                rec.rejection_reason = validated_data.get("notes", "").strip()
                rec.save(
                    update_fields=[
                        "status",
                        "approved_by",
                        "approved_at",
                        "rejection_reason",
                        "updated_at",
                    ]
                )
                visit.reconciliation_status = ErReconciliationStatus.PENDING_RECONCILIATION
                visit.updated_by = ctx.user
                visit.version += 1
                visit.save(
                    update_fields=["reconciliation_status", "updated_by", "version", "updated_at"]
                )
                record_audit_event(
                    request=request,
                    actor_user=ctx.user,
                    actor_role_code=ctx.role_code,
                    action="er.reconciliation_rejected",
                    module_code="FR-ER",
                    resource_type="EmergencyReconciliationRecord",
                    resource_id=rec.id,
                    outcome=AuditOutcome.SUCCESS,
                    reason=rec.rejection_reason,
                )
            else:
                if rec.requested_by_id == ctx.user.id:
                    raise PermissionDenied(
                        "Segregated duty forbids self-approving temporary-to-permanent patient merges."
                    )
                temp_patient = Patient.objects.select_for_update(of=("self",)).get(
                    id=rec.temporary_patient_id
                )
                target_patient = Patient.objects.select_for_update(of=("self",)).get(
                    id=rec.target_patient_id
                )
                if (
                    temp_patient.identity_status == IdentityStatus.MERGED
                    or target_patient.identity_status == IdentityStatus.MERGED
                ):
                    raise NextCareApiError(
                        code="INVALID_MERGE_STATE",
                        message="Source or target patient identity is already merged.",
                        status_code=409,
                    )

                # Guard against DB constraint collisions if target already holds conflicting active records
                if (
                    visit.status in ACTIVE_ER_VISIT_STATUSES
                    and EmergencyVisit.objects.filter(
                        patient=target_patient, status__in=list(ACTIVE_ER_VISIT_STATUSES)
                    )
                    .exclude(id=visit.id)
                    .exists()
                ):
                    raise NextCareApiError(
                        code="CONFLICTING_ACTIVE_ER_VISIT",
                        message="Target permanent patient already has another active ER visit.",
                        status_code=409,
                    )
                if (
                    Admission.objects.filter(
                        patient=temp_patient, status__in=list(ACTIVE_ADMISSION_STATUSES)
                    ).exists()
                    and Admission.objects.filter(
                        patient=target_patient, status__in=list(ACTIVE_ADMISSION_STATUSES)
                    ).exists()
                ):
                    raise NextCareApiError(
                        code="CONFLICTING_ACTIVE_ADMISSION",
                        message="Cannot merge while both temporary and target patients hold active IPD admissions.",
                        status_code=409,
                    )
                if (
                    BedAllocation.objects.filter(
                        patient=temp_patient, allocation_status="active"
                    ).exists()
                    and BedAllocation.objects.filter(
                        patient=target_patient, allocation_status="active"
                    ).exists()
                ):
                    raise NextCareApiError(
                        code="CONFLICTING_ACTIVE_BED_ALLOCATION",
                        message="Cannot merge while both temporary and target patients hold active bed allocations.",
                        status_code=409,
                    )

                merge = PatientIdentityMerge.objects.create(
                    source_patient=temp_patient,
                    target_patient=target_patient,
                    match_reason=rec.verification_method[:40],
                    evidence_summary=rec.verification_evidence,
                    requested_by_id=rec.requested_by_id,
                    approved_by_id=ctx.user.id,
                    approved_at=now,
                    merge_status=MergeStatus.EXECUTED,
                    executed_at=now,
                )
                repointed = _repoint_temporary_patient_references(
                    temp_patient=temp_patient, target_patient=target_patient
                )
                temp_patient.identity_status = IdentityStatus.MERGED
                temp_patient.merged_into_patient = target_patient
                temp_patient.updated_by_id = ctx.user.id
                temp_patient.save(
                    update_fields=[
                        "identity_status",
                        "merged_into_patient",
                        "updated_by_id",
                        "updated_at",
                    ]
                )

                visit.refresh_from_db()
                visit.patient = target_patient
                visit.reconciliation_status = ErReconciliationStatus.RECONCILED_MERGED
                visit.identity_merge = merge
                visit.reconciled_by = ctx.user
                visit.reconciled_at = now
                visit.updated_by = ctx.user
                visit.version += 1
                visit.save(
                    update_fields=[
                        "patient",
                        "reconciliation_status",
                        "identity_merge",
                        "reconciled_by",
                        "reconciled_at",
                        "updated_by",
                        "version",
                        "updated_at",
                    ]
                )

                rec.status = ErReconciliationDecisionStatus.EXECUTED
                rec.identity_merge = merge
                rec.approved_by = ctx.user
                rec.approved_at = now
                rec.repointed_records_summary = repointed
                rec.save(
                    update_fields=[
                        "status",
                        "identity_merge",
                        "approved_by",
                        "approved_at",
                        "repointed_records_summary",
                        "updated_at",
                    ]
                )

                record_audit_event(
                    request=request,
                    actor_user=ctx.user,
                    actor_role_code=ctx.role_code,
                    action="er.reconciliation_merged",
                    module_code="FR-ER",
                    resource_type="EmergencyReconciliationRecord",
                    resource_id=rec.id,
                    outcome=AuditOutcome.SUCCESS,
                    after_snapshot={
                        "temporary_patient_id": str(temp_patient.id),
                        "target_patient_id": str(target_patient.id),
                        "merge_id": str(merge.id),
                        "repointed_counts": repointed,
                    },
                )
                _try_notify_er_event(
                    event_type="er.reconciled",
                    event_key=f"er-rec-merge-{rec.id}",
                    title=f"ER Temporary Identity Reconciled ({visit.visit_number})",
                    message=f"Temporary ER record merged cleanly into permanent UHID {target_patient.uhid}.",
                    resource_id=visit.id,
                    department_id=visit.department_id,
                    correlation_id=corr_id,
                    created_by=ctx.user,
                )
                transaction.on_commit(
                    lambda v_id=visit.id, v_ver=visit.version, v_st=visit.status, d_id=visit.department_id: (
                        _safe_emit_er_realtime(
                            event_type="er.visit.updated",
                            resource_type="emergency_visit",
                            resource_id=v_id,
                            version=v_ver,
                            status_value=v_st,
                            department_id=d_id,
                            correlation_id=corr_id,
                            occurred_at=now,
                        )
                    )
                )

            body = EmergencyReconciliationRecordSerializer(rec).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=body,
            )
            return 200, body
    except Exception:
        release_failed_idempotency_lease(lease_id=lease.lease_id, lease_token=lease.lease_token)
        raise


def execute_er_disposition(
    request, visit_id_raw: str, validated_data: dict[str, Any], *, raw_idempotency_key: str | None
) -> tuple[int, dict[str, Any]]:
    from .serializers import EmergencyVisitDetailSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    visit_uuid = _parse_uuid_or_404(visit_id_raw, "EmergencyVisit")
    preview = EmergencyVisit.objects.only("department_id").filter(id=visit_uuid).first()
    ctx = resolve_er_actor_context(
        request,
        required_permissions=[("FR-ER", "disposition", PermissionAction.CREATE)],
        target_department_id=preview.department_id if preview else None,
        audit_resource_id=visit_uuid,
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-ER:disposition:{visit_uuid}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "visit_id": str(visit_uuid),
                "disposition_type": validated_data["disposition_type"],
                "target_department_id": (
                    str(validated_data["target_department_id"])
                    if validated_data.get("target_department_id")
                    else None
                ),
                "bed_id": str(validated_data["bed_id"]) if validated_data.get("bed_id") else None,
            }
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    now = timezone.now()
    try:
        with transaction.atomic():
            visit = (
                EmergencyVisit.objects.select_for_update(of=("self",))
                .select_related(
                    "patient",
                    "encounter",
                    "department",
                    "attending_doctor",
                    "observation_bed",
                    "observation_bed_allocation",
                )
                .filter(id=visit_uuid, hospital=ctx.hospital)
                .first()
            )
            if visit is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Emergency visit was not found.", status_code=404
                )
            if visit.status in TERMINAL_ER_DISPOSITION_STATUSES:
                raise NextCareApiError(
                    code="ER_DISPOSITION_ALREADY_COMPLETED",
                    message=f"Visit {visit.visit_number} already completed disposition '{visit.disposition_type}'.",
                    status_code=409,
                )

            # Release active ER observation bed into cleaning_required before IPD allocation or exit
            if visit.observation_bed_allocation_id and visit.observation_bed_id:
                obs_alloc = visit.observation_bed_allocation
                if obs_alloc.allocation_status == "active":
                    release_bed_for_discharge(
                        hospital_id=ctx.hospital.id,
                        bed_id=visit.observation_bed_id,
                        allocation_id=visit.observation_bed_allocation_id,
                        actor_user=ctx.user,
                        reason=f"ER Disposition ({validated_data['disposition_type']}) for {visit.visit_number}",
                        correlation_id=corr_id,
                    )

            dtype = validated_data["disposition_type"]
            admission_obj = None
            referral_obj = None
            caller_doc = (
                DoctorProfile.objects.filter(user=ctx.user, department__hospital=ctx.hospital).first()
                or visit.attending_doctor
            )

            if dtype == ErDispositionType.ADMIT_IPD:
                if caller_doc is None:
                    raise NextCareApiError(
                        code="ATTENDING_DOCTOR_REQUIRED",
                        message="Active DoctorProfile is required for ER-to-IPD admission.",
                        status_code=409,
                    )
                target_dept_id = validated_data.get("target_department_id") or visit.department_id
                target_dept = Department.objects.filter(
                    id=target_dept_id, hospital=ctx.hospital, is_active=True, is_clinical=True
                ).first()
                if target_dept is None:
                    raise NextCareApiError(
                        code="INVALID_DEPARTMENT",
                        message="Target IPD department must be active and clinical.",
                        status_code=400,
                    )
                admission_obj = admit_patient_from_emergency_contract(
                    request=request,
                    hospital=ctx.hospital,
                    patient=visit.patient,
                    encounter=visit.encounter,
                    target_department=target_dept,
                    attending_doctor=caller_doc,
                    admission_category=validated_data.get("admission_category", "medical"),
                    provisional_diagnosis=validated_data["provisional_diagnosis"],
                    chief_complaint=visit.chief_complaint,
                    clinical_summary=validated_data.get("clinical_summary", ""),
                    er_referral_reference=visit.visit_number,
                    bed_id=validated_data.get("bed_id"),
                    bed_exception_approved=bool(validated_data.get("bed_exception_approved", False)),
                    bed_exception_reason=validated_data.get("bed_exception_reason", ""),
                    isolation_required=bool(validated_data.get("isolation_required", False)),
                    actor_user=ctx.user,
                    actor_role_code=ctx.role_code,
                    correlation_id=corr_id,
                )
                visit.status = ErVisitStatus.ADMITTED_TO_IPD
                visit.admitted_admission = admission_obj

            elif dtype == ErDispositionType.REFER_INTERNAL_OPD:
                if caller_doc is None:
                    raise NextCareApiError(
                        code="ATTENDING_DOCTOR_REQUIRED",
                        message="Active DoctorProfile is required to create an OPD referral.",
                        status_code=409,
                    )
                target_dept = Department.objects.filter(
                    id=validated_data["target_department_id"],
                    hospital=ctx.hospital,
                    is_active=True,
                    is_clinical=True,
                ).first()
                if target_dept is None:
                    raise NextCareApiError(
                        code="INVALID_DEPARTMENT",
                        message="Target referral department was not found.",
                        status_code=404,
                    )
                target_doc = None
                if validated_data.get("target_doctor_id"):
                    target_doc = DoctorProfile.objects.filter(
                        id=validated_data["target_doctor_id"],
                        department=target_dept,
                    ).first()
                ref_num, _, _ = allocate_sequence_number(
                    "OPD_REFERRAL", default_prefix="REF", default_padding=6
                )
                referral_obj = OpdReferral.objects.create(
                    referral_number=ref_num,
                    encounter=visit.encounter,
                    patient=visit.patient,
                    referring_doctor=caller_doc,
                    referring_department=visit.department,
                    referral_type=ReferralType.INTERNAL_DEPARTMENT,
                    target_department=target_dept,
                    target_doctor=target_doc,
                    urgency=ReferralUrgency.EMERGENCY,
                    reason=(validated_data.get("notes") or visit.chief_complaint)[:500],
                    clinical_summary=validated_data.get("clinical_summary", ""),
                    status=ReferralStatus.ACTIVE,
                    created_by=ctx.user,
                )
                visit.opd_referral = referral_obj
                visit.status = ErVisitStatus.REFERRED_OUT
                visit.encounter.status = EncounterStatus.COMPLETED
                visit.encounter.completed_at = now
                visit.encounter.save(update_fields=["status", "completed_at", "updated_at"])

            elif dtype == ErDispositionType.REFER_EXTERNAL:
                visit.status = ErVisitStatus.REFERRED_OUT
                visit.encounter.status = EncounterStatus.COMPLETED
                visit.encounter.completed_at = now
                visit.encounter.save(update_fields=["status", "completed_at", "updated_at"])

            else:
                status_map = {
                    ErDispositionType.DISCHARGE_HOME: ErVisitStatus.DISCHARGED,
                    ErDispositionType.LAMA: ErVisitStatus.LAMA,
                    ErDispositionType.ABSCONDED: ErVisitStatus.ABSCONDED,
                    ErDispositionType.EXPIRED: ErVisitStatus.EXPIRED,
                }
                visit.status = status_map[dtype]
                visit.encounter.status = EncounterStatus.COMPLETED
                visit.encounter.completed_at = now
                visit.encounter.save(update_fields=["status", "completed_at", "updated_at"])

            visit.disposition_type = dtype
            visit.disposition_notes = validated_data.get("notes", "").strip()
            visit.disposition_destination = validated_data.get("destination", "").strip()
            visit.disposition_decided_by = ctx.user
            visit.disposition_decided_at = now
            visit.updated_by = ctx.user
            visit.version += 1
            visit.save()
            if dtype == ErDispositionType.EXPIRED:
                from apps.mortuary.services import create_expired_er_handover

                create_expired_er_handover(visit=visit, actor_user=ctx.user)

            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="er.disposition_completed",
                module_code="FR-ER",
                resource_type="EmergencyVisit",
                resource_id=visit.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "visit_number": visit.visit_number,
                    "disposition_type": dtype,
                    "visit_status": visit.status,
                    "admitted_admission_id": (
                        str(visit.admitted_admission_id) if visit.admitted_admission_id else None
                    ),
                    "opd_referral_id": (
                        str(visit.opd_referral_id) if visit.opd_referral_id else None
                    ),
                },
            )
            _try_notify_er_event(
                event_type="er.disposition_completed",
                event_key=f"er-disp-{visit.id}",
                title=f"ER Disposition Complete: {visit.visit_number}",
                message=f"Emergency visit disposition recorded ({dtype}).",
                resource_id=visit.id,
                department_id=visit.department_id,
                correlation_id=corr_id,
                created_by=ctx.user,
            )
            transaction.on_commit(
                lambda v_id=visit.id, v_ver=visit.version, v_st=visit.status, d_id=visit.department_id: (
                    _safe_emit_er_realtime(
                        event_type="er.visit.updated",
                        resource_type="emergency_visit",
                        resource_id=v_id,
                        version=v_ver,
                        status_value=v_st,
                        department_id=d_id,
                        correlation_id=corr_id,
                        occurred_at=now,
                    )
                )
            )
            body = EmergencyVisitDetailSerializer(_visit_detail_queryset().get(id=visit.id)).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=body,
            )
            return 200, body
    except IntegrityError as exc:
        release_failed_idempotency_lease(lease_id=lease.lease_id, lease_token=lease.lease_token)
        raise NextCareApiError(
            code="ER_DISPOSITION_CONFLICT",
            message="Concurrent disposition or admission conflict occurred.",
            status_code=409,
        ) from exc
    except Exception:
        release_failed_idempotency_lease(lease_id=lease.lease_id, lease_token=lease.lease_token)
        raise
