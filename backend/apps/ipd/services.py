import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from django.apps import apps as django_apps
from django.db import IntegrityError, transaction
from django.db.models import Case, CharField, OuterRef, Q, Subquery, When
from django.utils import timezone
from redis.exceptions import RedisError
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import Department, HospitalProfile, ServiceCatalog
from apps.administration.services import allocate_sequence_number, resolve_active_tariff
from apps.appointments.models import DoctorProfile
from apps.audit.models import AuditOutcome
from apps.beds.contracts import (
    allocate_bed_for_admission,
    release_bed_for_discharge,
    transfer_bed_for_admission,
)
from apps.beds.models import Bed
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    acquire_idempotency_lease,
    complete_idempotency_lease,
    compute_request_sha256,
    release_failed_idempotency_lease,
    validate_idempotency_key,
)
from apps.common.realtime import emit_workspace_event, validate_realtime_envelope
from apps.iam.models import PermissionAction, ScopeType, User, WorkspaceGrant
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.opd.models import (
    AdmissionRecommendationStatus,
    ConsultationServiceSnapshotStatus,
    Encounter,
    EncounterStatus,
    OpdAdmissionRecommendation,
    VisitType,
)
from apps.patients.models import IdentityStatus, Patient

from .contracts import require_ward_ownership
from .models import (
    ACTIVE_ADMISSION_STATUSES,
    Admission,
    AdmissionChargeRecord,
    AdmissionProgressNote,
    AdmissionSource,
    AdmissionStatus,
    AdmissionTeamMember,
    AdmissionTeamRole,
    DischargeSummary,
    InpatientOrder,
    InpatientOrderCategory,
    InpatientOrderStatus,
    InsurancePreauthStatus,
    IpdChargeType,
)

logger = logging.getLogger("nextcare.ipd")

HOSPITAL_SCOPED_IPD_ROLES = frozenset({"R-01", "R-02", "R-05", "R-10"})
CLINICAL_DECISION_ROLES = frozenset({"R-01", "R-03"})


@dataclass(frozen=True)
class IpdActorContext:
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
            code="RESOURCE_NOT_FOUND",
            message=f"{label} was not found.",
            status_code=404,
        ) from exc


def resolve_ipd_actor_context(
    request,
    *,
    required_permissions: list[tuple[str, str, str]] | None = None,
    target_department_id: uuid.UUID | None = None,
    audit_resource_type: str = "Admission",
    audit_resource_id: uuid.UUID | None = None,
) -> IpdActorContext:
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
    if grant is None:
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

    is_hospital_scoped = role_code in HOSPITAL_SCOPED_IPD_ROLES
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
                module_code="FR-IPD",
                resource_type=audit_resource_type,
                resource_id=audit_resource_id,
                outcome=AuditOutcome.DENIED,
                reason="missing_ipd_permission_or_scope",
            )
            raise PermissionDenied(
                "Required FR-IPD permission or department scope is not granted."
            )

    if (
        not is_hospital_scoped
        and target_department_id is not None
        and grant.user_role.department_id != target_department_id
    ):
        from apps.iam.models import RolePermission

        has_hosp_binding = RolePermission.objects.filter(
            role_id=grant.user_role.role_id,
            scope_type=ScopeType.HOSPITAL,
            permission__module_code="FR-IPD",
        ).exists()
        if not has_hosp_binding:
            record_audit_event(
                request=request,
                actor_user=user,
                actor_role_code=role_code,
                action="auth.permission_denied",
                module_code="FR-IPD",
                resource_type=audit_resource_type,
                resource_id=audit_resource_id,
                outcome=AuditOutcome.DENIED,
                reason=f"cross_department_ipd_access:{target_department_id}",
            )
            raise PermissionDenied("Cross-department inpatient access is not permitted.")

    return IpdActorContext(
        user=user,
        grant=grant,
        role_code=role_code,
        hospital=hospital,
        department_id=grant.user_role.department_id,
        is_hospital_scoped=is_hospital_scoped,
    )


def _safe_emit_ipd_realtime(
    *,
    workspace_slug: str,
    admission_id: uuid.UUID,
    version: int,
    status_value: str,
    department_id: uuid.UUID,
    correlation_id: uuid.UUID,
    occurred_at,
) -> None:
    try:
        envelope = validate_realtime_envelope(
            {
                "event_id": str(uuid.uuid4()),
                "event_type": "ipd.admission_changed",
                "schema_version": 1,
                "resource_type": "ipd_admission",
                "resource_id": str(admission_id),
                "version": version,
                "status": status_value,
                "department_id": str(department_id),
                "occurred_at": occurred_at.isoformat(),
                "correlation_id": str(correlation_id),
            }
        )
        emit_workspace_event(f"workspace_{workspace_slug}", envelope)
    except (RedisError, Exception):
        logger.warning(
            "IPD realtime dispatch skipped after non-fatal error",
            extra={"admission_id": str(admission_id)},
            exc_info=True,
        )


def _try_notify_ipd_event(
    *,
    workspace_slug: str,
    event_type: str,
    event_key: str,
    title: str,
    message: str,
    admission_id: uuid.UUID,
    department_id: uuid.UUID,
    correlation_id: uuid.UUID,
    created_by,
) -> None:
    if not django_apps.is_installed("apps.notifications"):
        return
    from apps.notifications.services import try_notify_scoped_recipients

    try_notify_scoped_recipients(
        workspace_slug=workspace_slug,
        event_type=event_type,
        event_key=event_key,
        title=title,
        message=message,
        resource_type="ipd_admission",
        resource_id=admission_id,
        module_code="FR-IPD",
        department_id=department_id,
        action_path=f"/portal/{workspace_slug}",
        correlation_id=correlation_id,
        created_by=created_by,
    )


def _emit_ipd_admission_outbox(
    *,
    event_action: str,
    admission: Admission,
    actor_user_id: uuid.UUID,
    correlation_id: uuid.UUID,
    occurred_at,
) -> None:
    event_id = uuid.uuid4()
    outbox = IntegrationOutbox.objects.create(
        event_id=event_id,
        event_type="ipd.admission_changed.v1",
        aggregate_type="Admission",
        aggregate_id=str(admission.id),
        payload={
            "event_id": str(event_id),
            "source_module": "FR-IPD",
            "event_action": event_action,
            "admission_id": str(admission.id),
            "admission_number": admission.admission_number,
            "patient_id": str(admission.patient_id),
            "encounter_id": str(admission.encounter_id),
            "department_id": str(admission.department_id),
            "admission_status": admission.status,
            "bed_id": str(admission.current_bed_id) if admission.current_bed_id else None,
            "bed_allocation_id": (
                str(admission.active_bed_allocation_id)
                if admission.active_bed_allocation_id
                else None
            ),
            "occurred_at": occurred_at.isoformat(),
            "actor_user_id": str(actor_user_id),
            "correlation_id": str(correlation_id),
        },
        occurred_at=occurred_at,
        available_at=occurred_at,
        correlation_id=correlation_id,
    )
    transaction.on_commit(lambda oid=outbox.id: schedule_outbox_dispatch(oid))


def _emit_ipd_discharge_outbox(
    *,
    admission: Admission,
    summary: DischargeSummary,
    released_bed_id: uuid.UUID | None,
    correlation_id: uuid.UUID,
) -> None:
    event_id = uuid.uuid4()
    outbox = IntegrationOutbox.objects.create(
        event_id=event_id,
        event_type="ipd.discharge_completed.v1",
        aggregate_type="Admission",
        aggregate_id=str(admission.id),
        payload={
            "event_id": str(event_id),
            "source_module": "FR-IPD",
            "admission_id": str(admission.id),
            "admission_number": admission.admission_number,
            "summary_id": str(summary.id),
            "summary_number": summary.summary_number,
            "patient_id": str(admission.patient_id),
            "encounter_id": str(admission.encounter_id),
            "department_id": str(admission.department_id),
            "discharge_type": summary.discharge_type,
            "released_bed_id": str(released_bed_id) if released_bed_id else None,
            "discharged_at": admission.discharged_at.isoformat(),
            "approved_by_user_id": str(summary.approved_by_id),
            "correlation_id": str(correlation_id),
        },
        occurred_at=admission.discharged_at,
        available_at=admission.discharged_at,
        correlation_id=correlation_id,
    )
    transaction.on_commit(lambda oid=outbox.id: schedule_outbox_dispatch(oid))


def record_inpatient_charge_internal(
    *,
    admission: Admission,
    charge_type: str,
    charge_date: date,
    charge_key: str,
    service: ServiceCatalog,
    bed: Bed | None,
    quantity: Decimal,
    discount_amount: Decimal,
    description: str,
    actor_user,
    correlation_id: uuid.UUID,
    inpatient_order: InpatientOrder | None = None,
    performed_at: datetime | None = None,
) -> AdmissionChargeRecord:
    """Atomically record an IPD charge trace and emit billing.charge_requested.v1."""
    if inpatient_order and inpatient_order.order_category in (
        InpatientOrderCategory.LABORATORY,
        InpatientOrderCategory.RADIOLOGY,
        InpatientOrderCategory.MEDICATION,
    ):
        raise NextCareApiError(
            code="FULFILLMENT_BILLING_OWNED",
            message="Charges belong to the linked clinical workflow.", status_code=409,
        )
    clean_key = charge_key.strip().lower()
    if AdmissionChargeRecord.objects.filter(
        admission=admission,
        charge_date=charge_date,
        charge_key=clean_key,
        is_reversed=False,
    ).exists():
        raise NextCareApiError(
            code="DUPLICATE_IPD_CHARGE",
            message=f"Charge '{clean_key}' for {charge_date.isoformat()} has already been posted on {admission.admission_number}.",
            status_code=409,
        )

    payer_cat = (admission.insurance_payer_category or "SELF_PAY").strip() or "SELF_PAY"
    now = timezone.now()
    if performed_at is not None and (charge_type != "bed_daily" or timezone.is_naive(performed_at)
            or performed_at > now or timezone.localdate(performed_at) != charge_date):
        raise ValidationError("The occupancy timestamp must belong to the completed charge date.")
    resolve_active_tariff(service_code=service.service_code, payer_category=payer_cat, at=performed_at or now)

    event_id = uuid.uuid4()
    idem_key = f"ipd-chg-{admission.id}-{charge_date.isoformat()}-{clean_key}"[:120]
    qty_str = format(quantity.quantize(Decimal("0.001")), "f")
    disc_str = format(discount_amount.quantize(Decimal("0.01")), "f")
    desc_clean = description.strip()[:240]

    record = AdmissionChargeRecord.objects.create(
        admission=admission,
        patient=admission.patient,
        charge_type=charge_type,
        charge_date=charge_date,
        charge_key=clean_key,
        service=service,
        service_code=service.service_code,
        bed=bed,
        inpatient_order=inpatient_order,
        quantity=quantity.quantize(Decimal("0.001")),
        discount_amount=discount_amount.quantize(Decimal("0.01")),
        description=desc_clean,
        outbox_event_id=event_id,
        ordered_by=actor_user,
        created_by=actor_user,
    )

    outbox = IntegrationOutbox.objects.create(
        event_id=event_id,
        event_type="billing.charge_requested.v1",
        aggregate_type="Admission",
        aggregate_id=str(admission.id),
        payload={
            "event_id": str(event_id),
            "source_module": "FR-IPD",
            "source_record_id": str(admission.id),
            "charge_key": clean_key,
            "patient_id": str(admission.patient_id),
            "encounter_id": str(admission.encounter_id),
            "admission_id": str(admission.id),
            "payer_category": payer_cat,
            "service_code": service.service_code,
            "description": desc_clean,
            "quantity": qty_str,
            "unit_price": None,
            "discount_amount": disc_str,
            "tax_code": None,
            "performed_at": (performed_at or now).isoformat(),
            "ordered_by_user_id": str(actor_user.id),
            "approved_by_user_id": str(actor_user.id),
            "idempotency_key": idem_key,
            "correlation_id": str(correlation_id),
        },
        occurred_at=now,
        available_at=now,
        correlation_id=correlation_id,
    )
    transaction.on_commit(lambda oid=outbox.id: schedule_outbox_dispatch(oid))
    return record


def _admission_prefetched_qs(hospital_id: uuid.UUID):
    return (
        Admission.objects.select_related(
            "hospital",
            "patient",
            "encounter",
            "admission_recommendation",
            "department",
            "admitting_doctor",
            "admitting_doctor__user",
            "attending_doctor",
            "attending_doctor__user",
            "current_bed",
            "current_bed__ward",
            "current_bed__room",
            "active_bed_allocation",
            "discharge_summary",
            "discharge_summary__approved_by",
        )
        .prefetch_related("team_members__user", "team_members__doctor_profile__user")
        .filter(hospital_id=hospital_id)
    )


def list_admissions(
    request,
    *,
    status_filter: str | None = None,
    department_id: str | None = None,
    patient_id: str | None = None,
    search: str | None = None,
):
    target_dept_uuid = _parse_uuid_or_404(department_id, "Department") if department_id else None
    scope = resolve_ipd_actor_context(request)
    permission_department = target_dept_uuid or (
        scope.department_id if not scope.is_hospital_scoped else None
    )
    ctx = resolve_ipd_actor_context(
        request,
        required_permissions=[("FR-IPD", "admission", PermissionAction.VIEW)],
        target_department_id=permission_department,
    )
    qs = _admission_prefetched_qs(ctx.hospital.id)
    if not ctx.is_hospital_scoped and ctx.department_id is not None:
        qs = qs.filter(department_id=ctx.department_id)
    if target_dept_uuid is not None:
        qs = qs.filter(department_id=target_dept_uuid)
    if status_filter:
        qs = qs.filter(status=status_filter)
    if patient_id:
        qs = qs.filter(patient_id=_parse_uuid_or_404(patient_id, "Patient"))
    if search and search.strip():
        q = search.strip()
        qs = qs.filter(
            Q(admission_number__icontains=q)
            | Q(patient__uhid__icontains=q)
            | Q(patient__first_name__icontains=q)
            | Q(patient__last_name__icontains=q)
            | Q(provisional_diagnosis__icontains=q)
        )
    return qs.order_by("-admitted_at", "-created_at")


def list_admission_recommendations(request, *, status_filter: str | None = None):
    """Return the department-scoped IPD inbox using the canonical OPD records."""
    scope = resolve_ipd_actor_context(request)
    ctx = resolve_ipd_actor_context(
        request,
        required_permissions=[("FR-IPD", "admission", PermissionAction.VIEW)],
        target_department_id=scope.department_id if not scope.is_hospital_scoped else None,
        audit_resource_type="OpdAdmissionRecommendation",
    )
    qs = OpdAdmissionRecommendation.objects.select_related(
        "patient", "recommended_by_doctor", "recommended_department"
    ).filter(patient__hospital_id=ctx.hospital.id)
    if status_filter:
        qs = qs.filter(status=status_filter)
    else:
        qs = qs.filter(status=AdmissionRecommendationStatus.RECOMMENDED)
    if not ctx.is_hospital_scoped and ctx.department_id is not None:
        qs = qs.filter(recommended_department_id=ctx.department_id)
    return qs.order_by("-created_at")


def get_authorized_admission(
    request,
    admission_id_raw: str,
    *,
    required_permissions: list[tuple[str, str, str]] | None = None,
    audit_action: str | None = None,
) -> tuple[IpdActorContext, Admission]:
    adm_uuid = _parse_uuid_or_404(admission_id_raw, "Admission")
    preview = Admission.objects.only("id", "department_id").filter(id=adm_uuid).first()
    ctx = resolve_ipd_actor_context(
        request,
        required_permissions=required_permissions or [("FR-IPD", "admission", PermissionAction.VIEW)],
        target_department_id=preview.department_id if preview else None,
        audit_resource_type="Admission",
        audit_resource_id=adm_uuid,
    )
    adm = _admission_prefetched_qs(ctx.hospital.id).filter(id=adm_uuid).first()
    if adm is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Admission was not found.", status_code=404
        )
    if audit_action:
        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action=audit_action,
            module_code="FR-IPD",
            resource_type="Admission",
            resource_id=adm.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"admission_number": adm.admission_number, "status": adm.status},
        )
    return ctx, adm


def acknowledge_opd_recommendation(
    request, recommendation_id_raw: str, *, raw_idempotency_key: str | None
) -> tuple[int, dict[str, Any]]:
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    rec_uuid = _parse_uuid_or_404(recommendation_id_raw, "OpdAdmissionRecommendation")
    preview = (
        OpdAdmissionRecommendation.objects.only("id", "recommended_department_id")
        .filter(id=rec_uuid)
        .first()
    )
    ctx = resolve_ipd_actor_context(
        request,
        required_permissions=[("FR-IPD", "admission", PermissionAction.CREATE)],
        target_department_id=preview.recommended_department_id if preview else None,
        audit_resource_type="OpdAdmissionRecommendation",
        audit_resource_id=rec_uuid,
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-IPD:ack_rec:{rec_uuid}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256({"recommendation_id": str(rec_uuid)}),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    try:
        with transaction.atomic():
            rec = (
                OpdAdmissionRecommendation.objects.select_for_update(of=("self",))
                .select_related("recommended_department", "patient")
                .filter(id=rec_uuid, patient__hospital_id=ctx.hospital.id)
                .first()
            )
            if rec is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="OPD admission recommendation was not found.",
                    status_code=404,
                )
            if rec.status == AdmissionRecommendationStatus.CANCELLED:
                raise NextCareApiError(
                    code="RECOMMENDATION_CANCELLED",
                    message="Cancelled admission recommendation cannot be acknowledged.",
                    status_code=409,
                )
            if rec.status == AdmissionRecommendationStatus.ADMITTED:
                raise NextCareApiError(
                    code="ALREADY_ADMITTED",
                    message="OPD admission recommendation has already been admitted.",
                    status_code=409,
                )
            prev_status = rec.status
            if rec.status == AdmissionRecommendationStatus.RECOMMENDED:
                rec.status = AdmissionRecommendationStatus.IPD_ACKNOWLEDGED
                rec.save(update_fields=["status", "updated_at"])

            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="ipd.recommendation_acknowledged",
                module_code="FR-IPD",
                resource_type="OpdAdmissionRecommendation",
                resource_id=rec.id,
                outcome=AuditOutcome.SUCCESS,
                before_snapshot={"status": prev_status},
                after_snapshot={"status": rec.status},
            )
            body = {
                "id": str(rec.id),
                "recommendation_number": rec.recommendation_number,
                "status": rec.status,
                "patient_id": str(rec.patient_id),
            }
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=body,
            )
            return 200, body
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def admit_patient(
    request, validated_data: dict[str, Any], *, raw_idempotency_key: str | None
) -> tuple[int, dict[str, Any]]:
    from .serializers import AdmissionSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    source = validated_data["admission_source"]
    rec_id = validated_data.get("admission_recommendation_id")
    dept_id = validated_data.get("department_id")

    preview_dept_id = dept_id
    if preview_dept_id is None and rec_id is not None:
        preview_rec = (
            OpdAdmissionRecommendation.objects.only("recommended_department_id")
            .filter(id=rec_id)
            .first()
        )
        preview_dept_id = preview_rec.recommended_department_id if preview_rec else None

    ctx = resolve_ipd_actor_context(
        request,
        required_permissions=[("FR-IPD", "admission", PermissionAction.CREATE)],
        target_department_id=preview_dept_id,
        audit_resource_type="Admission",
    )

    lease = acquire_idempotency_lease(
        scope=f"FR-IPD:admit:{ctx.hospital.id}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "source": source,
                "rec_id": str(rec_id) if rec_id else None,
                "patient_id": (
                    str(validated_data["patient_id"]) if validated_data.get("patient_id") else None
                ),
                "department_id": str(dept_id) if dept_id else None,
                "bed_id": str(validated_data["bed_id"]) if validated_data.get("bed_id") else None,
                "bed_exception_approved": bool(validated_data.get("bed_exception_approved", False)),
                "er_referral_reference": validated_data.get("er_referral_reference", ""),
            }
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    now = timezone.now()
    try:
        with transaction.atomic():
            adm_rec = None
            encounter = None
            patient = None
            dept = None
            admitting_doc = None
            attending_doc = None
            provisional_dx = validated_data.get("provisional_diagnosis", "").strip()
            chief_complaint = validated_data.get("chief_complaint", "").strip()
            clinical_summary = validated_data.get("clinical_summary", "").strip()
            isolation_required = bool(validated_data.get("isolation_required", False))

            if source == AdmissionSource.OPD_RECOMMENDATION:
                if rec_id is None:
                    raise ValidationError(
                        {
                            "admission_recommendation_id": [
                                "OPD admission recommendation ID is required for OPD admissions."
                            ]
                        }
                    )
                adm_rec = (
                    OpdAdmissionRecommendation.objects.select_for_update(of=("self",))
                    .select_related(
                        "patient",
                        "encounter",
                        "recommended_department",
                        "recommended_by_doctor",
                    )
                    .filter(id=rec_id, patient__hospital_id=ctx.hospital.id)
                    .first()
                )
                if adm_rec is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="OPD admission recommendation was not found.",
                        status_code=404,
                    )
                if adm_rec.status == AdmissionRecommendationStatus.CANCELLED:
                    raise NextCareApiError(
                        code="RECOMMENDATION_CANCELLED",
                        message="Cannot admit from a cancelled OPD recommendation.",
                        status_code=409,
                    )
                if adm_rec.status == AdmissionRecommendationStatus.ADMITTED:
                    raise NextCareApiError(
                        code="RECOMMENDATION_ALREADY_ADMITTED",
                        message="This OPD admission recommendation is already admitted.",
                        status_code=409,
                    )
                patient = adm_rec.patient
                encounter = adm_rec.encounter
                dept = (
                    Department.objects.filter(
                        id=dept_id, hospital=ctx.hospital, is_active=True, is_clinical=True
                    ).first()
                    if dept_id
                    else adm_rec.recommended_department
                )
                if dept is None:
                    raise NextCareApiError(
                        code="INVALID_DEPARTMENT",
                        message="Target department must be active and clinical.",
                        status_code=400,
                    )
                admitting_doc = adm_rec.recommended_by_doctor
                attending_doc = adm_rec.recommended_by_doctor
                if not provisional_dx:
                    provisional_dx = adm_rec.provisional_diagnosis
                if not clinical_summary:
                    clinical_summary = adm_rec.clinical_indication
                isolation_required = isolation_required or adm_rec.isolation_required
            else:
                pat_id = validated_data.get("patient_id")
                if pat_id is None:
                    raise ValidationError({"patient_id": ["patient_id is required."]})
                patient = Patient.objects.filter(id=pat_id, hospital=ctx.hospital).first()
                if patient is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Patient was not found in this hospital.",
                        status_code=404,
                    )
                target_dept_id = dept_id or ctx.department_id
                if target_dept_id is None:
                    raise ValidationError({"department_id": ["Clinical department_id is required."]})
                dept = Department.objects.filter(
                    id=target_dept_id, hospital=ctx.hospital, is_active=True, is_clinical=True
                ).first()
                if dept is None:
                    raise NextCareApiError(
                        code="INVALID_DEPARTMENT",
                        message="Target department must be active and clinical.",
                        status_code=400,
                    )
                if source == AdmissionSource.EMERGENCY_REFERRAL and not (
                    validated_data.get("er_referral_reference") or validated_data.get("encounter_id")
                ):
                    raise ValidationError(
                        {
                            "er_referral_reference": [
                                "Provide er_referral_reference or encounter_id for emergency referrals."
                            ]
                        }
                    )
                if not provisional_dx:
                    raise ValidationError(
                        {"provisional_diagnosis": ["provisional_diagnosis is required."]}
                    )

            # Enforce caller department scope on resolved clinical department
            if (
                not ctx.is_hospital_scoped
                and ctx.department_id is not None
                and dept.id != ctx.department_id
            ):
                raise PermissionDenied("Cannot admit patient into another department.")

            # Guard merged patient identity
            if (
                patient.identity_status == IdentityStatus.MERGED
                or patient.merged_into_patient_id is not None
            ):
                raise NextCareApiError(
                    code="PATIENT_MERGED",
                    message="Cannot admit a merged patient identity; use canonical patient record.",
                    status_code=409,
                )

            # Prevent duplicate active admission per patient
            if (
                Admission.objects.select_for_update(of=("self",))
                .filter(patient=patient, status__in=list(ACTIVE_ADMISSION_STATUSES))
                .exists()
            ):
                raise NextCareApiError(
                    code="DUPLICATE_ACTIVE_ADMISSION",
                    message=f"Patient {patient.uhid} already has an active inpatient admission.",
                    status_code=409,
                )

            # Resolve Doctors
            if validated_data.get("admitting_doctor_id"):
                admitting_doc = DoctorProfile.objects.filter(
                    id=validated_data["admitting_doctor_id"],
                    department__hospital=ctx.hospital,
                ).first()
                if admitting_doc is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Admitting doctor profile was not found.",
                        status_code=404,
                    )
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
            if attending_doc is None:
                attending_doc = admitting_doc
            if admitting_doc is None:
                admitting_doc = attending_doc
            if admitting_doc is None or attending_doc is None:
                raise ValidationError(
                    {"attending_doctor_id": ["Attending DoctorProfile is required."]}
                )

            # Resolve or create canonical Encounter anchor
            if validated_data.get("encounter_id"):
                encounter = Encounter.objects.filter(
                    id=validated_data["encounter_id"], patient=patient
                ).first()
                if encounter is None:
                    raise NextCareApiError(
                        code="INVALID_ENCOUNTER",
                        message="Encounter does not belong to selected patient.",
                        status_code=400,
                    )
            elif encounter is None:
                enc_num, _, _ = allocate_sequence_number(
                    "ENCOUNTER", default_prefix="ENC", default_padding=6
                )
                encounter = Encounter.objects.create(
                    encounter_number=enc_num,
                    patient=patient,
                    department=dept,
                    doctor=attending_doc,
                    consultation_service=None,
                    consultation_service_code=None,
                    consultation_service_name=None,
                    consultation_service_snapshot_status=ConsultationServiceSnapshotStatus.UNCONFIGURED,
                    consultation_service_snapshot_at=now,
                    visit_type=VisitType.NEW,
                    status=EncounterStatus.IN_PROGRESS,
                    reason=provisional_dx[:300],
                    started_at=now,
                    created_by=ctx.user,
                )

            # Bed requirement & approved exception check
            bed_id = validated_data.get("bed_id")
            bed_exception_approved = bool(validated_data.get("bed_exception_approved", False))
            bed_exception_reason = (validated_data.get("bed_exception_reason") or "").strip()

            if bed_id is None:
                if not bed_exception_approved or not bed_exception_reason:
                    raise NextCareApiError(
                        code="BED_REQUIRED_FOR_ADMISSION",
                        message="Valid bed_id is required unless an approved bed exception reason is supplied.",
                        status_code=409,
                    )
                if ctx.role_code not in CLINICAL_DECISION_ROLES:
                    raise PermissionDenied(
                        "Only R-01 or R-03 may approve an admission without bed allocation."
                    )
            else:
                if bed_exception_approved:
                    raise ValidationError(
                        {"bed_exception_approved": ["Cannot set bed exception when bed_id is provided."]}
                    )
                preview_bed = Bed.objects.select_related("ward").filter(
                    id=bed_id, hospital=ctx.hospital
                ).first()
                if preview_bed is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Selected bed was not found.",
                        status_code=404,
                    )
                if not ctx.is_hospital_scoped and preview_bed.ward.department_id != dept.id:
                    raise PermissionDenied(
                        "Selected bed belongs to a different department ward."
                    )

            adm_num, _, _ = allocate_sequence_number(
                "IPD_ADMISSION", default_prefix="IPD", default_padding=6
            )
            preauth_ref = (validated_data.get("insurance_preauth_reference") or "").strip()
            payer_cat = (validated_data.get("insurance_payer_category") or "SELF_PAY").strip()
            preauth_status = (
                InsurancePreauthStatus.PENDING
                if preauth_ref or (payer_cat.upper() != "SELF_PAY")
                else InsurancePreauthStatus.NOT_APPLICABLE
            )

            adm = Admission(
                id=uuid.uuid4(),
                admission_number=adm_num,
                hospital=ctx.hospital,
                patient=patient,
                encounter=encounter,
                admission_recommendation=adm_rec,
                er_referral_reference=(validated_data.get("er_referral_reference") or "").strip(),
                admission_source=source,
                admission_category=validated_data["admission_category"],
                department=dept,
                admitting_doctor=admitting_doc,
                attending_doctor=attending_doc,
                bed_exception_approved=bed_exception_approved,
                bed_exception_reason=bed_exception_reason if bed_exception_approved else "",
                bed_exception_approved_by=ctx.user if bed_exception_approved else None,
                insurance_payer_category=payer_cat or "SELF_PAY",
                insurance_preauth_reference=preauth_ref,
                insurance_preauth_status=preauth_status,
                provisional_diagnosis=provisional_dx[:300],
                chief_complaint=chief_complaint,
                clinical_summary=clinical_summary,
                isolation_required=isolation_required,
                status=AdmissionStatus.ADMITTED,
                admitted_at=now,
                expected_discharge_date=validated_data.get("expected_discharge_date"),
                created_by=ctx.user,
                updated_by=ctx.user,
            )

            if bed_id is not None:
                bed_obj, alloc_obj = allocate_bed_for_admission(
                    hospital_id=ctx.hospital.id,
                    bed_id=bed_id,
                    patient=patient,
                    admission_id=adm.id,
                    encounter=encounter,
                    admission_recommendation=adm_rec,
                    actor_user=ctx.user,
                    isolation_precaution=isolation_required,
                    notes=f"IPD Admission {adm_num}",
                    correlation_id=corr_id,
                )
                adm.current_bed = bed_obj
                adm.active_bed_allocation = alloc_obj

            adm.save()

            if adm_rec is not None:
                adm_rec.status = AdmissionRecommendationStatus.ADMITTED
                adm_rec.save(update_fields=["status", "updated_at"])

            AdmissionTeamMember.objects.create(
                admission=adm,
                role_in_team=AdmissionTeamRole.PRIMARY_DOCTOR,
                doctor_profile=attending_doc,
                user=attending_doc.user,
                is_primary=True,
                is_active=True,
                assigned_at=now,
                assigned_by=ctx.user,
                notes="Initial admitting/attending clinician",
            )

            if validated_data.get("post_admission_fee"):
                fee_code = (validated_data.get("admission_fee_service_code") or "").strip()
                if not fee_code:
                    raise NextCareApiError(
                        code="SERVICE_NOT_CONFIGURED",
                        message="admission_fee_service_code is required when post_admission_fee is true.",
                        status_code=422,
                    )
                fee_svc = ServiceCatalog.objects.filter(
                    service_code=fee_code, is_active=True
                ).first()
                if fee_svc is None:
                    raise NextCareApiError(
                        code="SERVICE_NOT_CONFIGURED",
                        message=f"Admission fee ServiceCatalog '{fee_code}' was not found or is inactive.",
                        status_code=422,
                    )
                record_inpatient_charge_internal(
                    admission=adm,
                    charge_type=IpdChargeType.ADMISSION_FEE,
                    charge_date=timezone.localdate(),
                    charge_key="ipd-admission",
                    service=fee_svc,
                    bed=adm.current_bed,
                    quantity=Decimal("1.000"),
                    discount_amount=Decimal("0.00"),
                    description=f"IPD Admission fee ({adm.admission_number})",
                    actor_user=ctx.user,
                    correlation_id=corr_id,
                )

            _emit_ipd_admission_outbox(
                event_action="admitted",
                admission=adm,
                actor_user_id=ctx.user.id,
                correlation_id=corr_id,
                occurred_at=now,
            )
            for target_ws in ("ipd", "nursing"):
                _try_notify_ipd_event(
                    workspace_slug=target_ws,
                    event_type="ipd.admitted",
                    event_key=f"ipd-admit-{adm.id}-{target_ws}",
                    title=f"Patient admitted ({adm.admission_number})",
                    message=f"Inpatient admission {adm.admission_number} active in {dept.name}.",
                    admission_id=adm.id,
                    department_id=dept.id,
                    correlation_id=corr_id,
                    created_by=ctx.user,
                )
            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="ipd.admitted",
                module_code="FR-IPD",
                resource_type="Admission",
                resource_id=adm.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "admission_number": adm.admission_number,
                    "bed_id": str(adm.current_bed_id) if adm.current_bed_id else None,
                    "bed_exception_approved": adm.bed_exception_approved,
                },
            )
            transaction.on_commit(
                lambda a_id=adm.id, a_ver=adm.version, a_st=adm.status, d_id=dept.id: (
                    _safe_emit_ipd_realtime(
                        workspace_slug="ipd",
                        admission_id=a_id,
                        version=a_ver,
                        status_value=a_st,
                        department_id=d_id,
                        correlation_id=corr_id,
                        occurred_at=now,
                    )
                )
            )
            loaded = _admission_prefetched_qs(ctx.hospital.id).get(id=adm.id)
            body = AdmissionSerializer(loaded).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=body,
            )
            return 201, body
    except IntegrityError as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="ADMISSION_CONCURRENCY_CONFLICT",
        )
        raise NextCareApiError(
            code="ADMISSION_CONCURRENCY_CONFLICT",
            message="Concurrent duplicate active admission or bed assignment detected.",
            status_code=409,
        ) from exc
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def add_team_member(request, admission_id_raw: str, validated_data: dict[str, Any]) -> AdmissionTeamMember:
    ctx, adm = get_authorized_admission(
        request,
        admission_id_raw,
        required_permissions=[("FR-IPD", "admission", PermissionAction.UPDATE)],
    )
    if adm.status not in ACTIVE_ADMISSION_STATUSES:
        raise NextCareApiError(
            code="ADMISSION_NOT_ACTIVE",
            message="Cannot update treating team on a closed admission.",
            status_code=409,
        )
    if ctx.role_code not in CLINICAL_DECISION_ROLES and validated_data["role_in_team"] in (
        AdmissionTeamRole.PRIMARY_DOCTOR,
        AdmissionTeamRole.CONSULTING_DOCTOR,
    ):
        raise PermissionDenied("Only R-01 or R-03 may assign primary or consulting doctors.")

    with transaction.atomic():
        doc_prof = None
        user_obj = None
        if validated_data.get("doctor_profile_id"):
            doc_prof = DoctorProfile.objects.select_related("user").filter(
                id=validated_data["doctor_profile_id"],
                department__hospital=ctx.hospital,
            ).first()
            if doc_prof is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="DoctorProfile was not found.", status_code=404
                )
            user_obj = doc_prof.user
        elif validated_data.get("user_id"):
            user_obj = User.objects.filter(id=validated_data["user_id"], is_active=True).first()
            if user_obj is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Staff user was not found.", status_code=404
                )
        else:
            raise ValidationError({"user_id": ["Provide doctor_profile_id or user_id."]})

        member = AdmissionTeamMember.objects.filter(
            admission=adm,
            user=user_obj,
            role_in_team=validated_data["role_in_team"],
            is_active=True,
        ).first()
        if member is None:
            member = AdmissionTeamMember.objects.create(
                admission=adm,
                role_in_team=validated_data["role_in_team"],
                doctor_profile=doc_prof,
                user=user_obj,
                is_primary=bool(validated_data.get("is_primary", False)),
                is_active=True,
                assigned_at=timezone.now(),
                assigned_by=ctx.user,
                notes=validated_data.get("notes", ""),
            )
        if member.is_primary and doc_prof is not None:
            adm.attending_doctor = doc_prof
            adm.version += 1
            adm.updated_by = ctx.user
            adm.save(update_fields=["attending_doctor", "version", "updated_by", "updated_at"])

        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action="ipd.team_member_assigned",
            module_code="FR-IPD",
            resource_type="Admission",
            resource_id=adm.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"user_id": str(user_obj.id), "role_in_team": member.role_in_team},
        )
        return member


def transfer_inpatient_bed(
    request,
    admission_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    from .serializers import AdmissionSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    ctx, preview_adm = get_authorized_admission(
        request,
        admission_id_raw,
        required_permissions=[("FR-IPD", "admission", PermissionAction.TRANSFER)],
    )
    to_bed_id = validated_data["to_bed_id"]
    reason = validated_data["reason"].strip()

    lease = acquire_idempotency_lease(
        scope=f"FR-IPD:transfer:{preview_adm.id}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {"admission_id": str(preview_adm.id), "to_bed_id": str(to_bed_id), "reason": reason}
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    now = timezone.now()
    try:
        with transaction.atomic():
            adm = (
                Admission.objects.select_for_update(of=("self",))
                .select_related("patient", "department")
                .filter(id=preview_adm.id, hospital=ctx.hospital)
                .first()
            )
            require_ward_ownership(adm)
            if adm.status not in (AdmissionStatus.ADMITTED, AdmissionStatus.TRANSFER_PENDING):
                raise NextCareApiError(
                    code="INVALID_ADMISSION_STATE",
                    message=f"Admission {adm.admission_number} cannot transfer beds in '{adm.status}' state.",
                    status_code=409,
                )

            target_bed = Bed.objects.select_related("ward").filter(
                id=to_bed_id, hospital=ctx.hospital
            ).first()
            if target_bed is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Destination bed was not found.", status_code=404
                )
            if not ctx.is_hospital_scoped and ctx.department_id != target_bed.ward.department_id:
                raise PermissionDenied(
                    "Department-scoped role cannot transfer inpatient to another department's ward."
                )

            if adm.current_bed_id is None:
                new_bed, new_alloc = allocate_bed_for_admission(
                    hospital_id=ctx.hospital.id,
                    bed_id=to_bed_id,
                    patient=adm.patient,
                    admission_id=adm.id,
                    encounter=adm.encounter,
                    admission_recommendation=adm.admission_recommendation,
                    actor_user=ctx.user,
                    isolation_precaution=bool(
                        validated_data.get("isolation_precaution")
                        if validated_data.get("isolation_precaution") is not None
                        else adm.isolation_required
                    ),
                    notes=reason,
                    correlation_id=corr_id,
                )
                adm.bed_exception_approved = False
                adm.bed_exception_reason = ""
                adm.bed_exception_approved_by = None
            else:
                _from_bed, new_bed, new_alloc = transfer_bed_for_admission(
                    hospital_id=ctx.hospital.id,
                    from_bed_id=adm.current_bed_id,
                    to_bed_id=to_bed_id,
                    admission_id=adm.id,
                    patient=adm.patient,
                    actor_user=ctx.user,
                    reason=reason,
                    isolation_precaution=validated_data.get("isolation_precaution"),
                    notes=validated_data.get("notes", ""),
                    correlation_id=corr_id,
                )

            adm.current_bed = new_bed
            adm.active_bed_allocation = new_alloc
            adm.department = new_bed.ward.department
            adm.status = AdmissionStatus.ADMITTED
            adm.version += 1
            adm.updated_by = ctx.user
            adm.save()

            _emit_ipd_admission_outbox(
                event_action="bed_transferred",
                admission=adm,
                actor_user_id=ctx.user.id,
                correlation_id=corr_id,
                occurred_at=now,
            )
            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="ipd.bed_transferred",
                module_code="FR-IPD",
                resource_type="Admission",
                resource_id=adm.id,
                outcome=AuditOutcome.SUCCESS,
                reason=reason,
                after_snapshot={
                    "to_bed_id": str(new_bed.id),
                    "to_bed_code": new_bed.bed_code,
                    "allocation_id": str(new_alloc.id),
                },
            )
            transaction.on_commit(
                lambda a_id=adm.id, a_ver=adm.version, a_st=adm.status, d_id=adm.department_id: (
                    _safe_emit_ipd_realtime(
                        workspace_slug="ipd",
                        admission_id=a_id,
                        version=a_ver,
                        status_value=a_st,
                        department_id=d_id,
                        correlation_id=corr_id,
                        occurred_at=now,
                    )
                )
            )
            loaded = _admission_prefetched_qs(ctx.hospital.id).get(id=adm.id)
            body = AdmissionSerializer(loaded).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=body,
            )
            return 200, body
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def list_progress_notes(request, admission_id_raw: str):
    _ctx, adm = get_authorized_admission(request, admission_id_raw)
    return AdmissionProgressNote.objects.select_related("author").filter(admission=adm)


def add_progress_note(
    request, admission_id_raw: str, validated_data: dict[str, Any]
) -> AdmissionProgressNote:
    ctx, adm = get_authorized_admission(
        request,
        admission_id_raw,
        required_permissions=[("FR-IPD", "progress_note", PermissionAction.CREATE)],
    )
    if adm.status not in ACTIVE_ADMISSION_STATUSES:
        raise NextCareApiError(
            code="ADMISSION_NOT_ACTIVE",
            message="Progress notes can only be added to active inpatient admissions.",
            status_code=409,
        )

    now = timezone.now()
    with transaction.atomic():
        note_num, _, _ = allocate_sequence_number(
            "IPD_PROGRESS_NOTE", default_prefix="IPDN", default_padding=6
        )
        emr_note = None
        if (
            validated_data.get("sync_to_emr", True)
            and django_apps.is_installed("apps.emr")
            and ctx.role_code in CLINICAL_DECISION_ROLES
        ):
            from apps.emr.models import (
                ClinicalNote,
                ClinicalNoteVersion,
                NoteStatus,
                NoteType,
                NoteVersionApprovalStatus,
            )

            emr_note = ClinicalNote.objects.create(
                encounter=adm.encounter,
                patient=adm.patient,
                note_type=NoteType.PROGRESS,
                note_status=NoteStatus.FINAL,
                current_version=1,
                created_by=ctx.user,
                finalized_by=ctx.user,
                finalized_at=now,
            )
            ClinicalNoteVersion.objects.create(
                clinical_note=emr_note,
                version_number=1,
                content={
                    "source": "FR-IPD",
                    "admission_number": adm.admission_number,
                    "note_type": validated_data["note_type"],
                    "subjective": validated_data.get("subjective", ""),
                    "objective": validated_data.get("objective", ""),
                    "assessment": validated_data["assessment"],
                    "plan": validated_data.get("plan", ""),
                },
                author=ctx.user,
                recorded_at=now,
                approval_status=NoteVersionApprovalStatus.FINAL,
            )

        note = AdmissionProgressNote.objects.create(
            note_number=note_num,
            admission=adm,
            patient=adm.patient,
            encounter=adm.encounter,
            note_type=validated_data["note_type"],
            recorded_at=now,
            subjective=validated_data.get("subjective", ""),
            objective=validated_data.get("objective", ""),
            assessment=validated_data["assessment"],
            plan=validated_data.get("plan", ""),
            vitals_snapshot=validated_data.get("vitals_snapshot", {}),
            author=ctx.user,
            author_role_code=ctx.role_code,
            emr_clinical_note=emr_note,
            is_finalized=True,
        )
        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action="ipd.progress_note_recorded",
            module_code="FR-IPD",
            resource_type="AdmissionProgressNote",
            resource_id=note.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"note_number": note.note_number, "admission_id": str(adm.id)},
        )
        return note


def list_inpatient_orders(request, admission_id_raw: str):
    _ctx, adm = get_authorized_admission(request, admission_id_raw)
    from apps.laboratory.models import LabOrder
    from apps.prescriptions.models import Prescription
    from apps.radiology.models import ImagingOrder

    # Keep the downstream status separate from the local tracking workflow.
    def status_for(model):
        return When(
            linked_resource_type=model.__name__,
            then=Subquery(model.objects.filter(
                pk=OuterRef("linked_resource_id"), patient_id=adm.patient_id,
                encounter_id=adm.encounter_id,
            ).values("status")[:1]),
        )

    return InpatientOrder.objects.select_related("service", "ordered_by").filter(
        admission=adm
    ).annotate(fulfillment_status=Case(
        status_for(LabOrder), status_for(ImagingOrder), status_for(Prescription),
        output_field=CharField(),
    ))


def _lock_fulfillment(admission, category, resource_id, actor):
    """Link only the ordering clinician's real record under the admission lock."""
    from apps.laboratory.models import LabOrder
    from apps.prescriptions.models import Prescription, PrescriptionStatus
    from apps.radiology.models import ImagingOrder

    model = {
        InpatientOrderCategory.LABORATORY: LabOrder,
        InpatientOrderCategory.RADIOLOGY: ImagingOrder,
        InpatientOrderCategory.MEDICATION: Prescription,
    }.get(category)
    if model is None:
        if resource_id:
            raise ValidationError({"linked_resource_id": "Unexpected fulfillment link."})
        return None
    if resource_id is None:
        raise NextCareApiError(
            code="FULFILLMENT_CONTRACT_REQUIRED",
            message="Link the diagnostic order or finalized prescription before creating this order.",
            status_code=424,
        )
    qs = model.objects.select_for_update(of=("self",)).filter(
        pk=resource_id, patient_id=admission.patient_id, encounter_id=admission.encounter_id
    )
    if model is Prescription:
        qs = qs.filter(
            prescribed_by=actor, department_id=admission.department_id,
            status=PrescriptionStatus.FINALIZED,
        )
    else:
        qs = qs.filter(
            ordered_by=actor, ordering_department_id=admission.department_id,
            hospital_id=admission.hospital_id,
        ).exclude(status__in=["cancelled", "rejected", "released"])
    resource = qs.first()
    if resource is None or InpatientOrder.objects.filter(
        linked_resource_type=model.__name__, linked_resource_id=resource_id
    ).exists():
        raise NextCareApiError(
            code="INVALID_FULFILLMENT_LINK",
            message="Clinical record is unavailable for this admission or already linked.",
            status_code=409,
        )
    return resource


def create_inpatient_order(
    request, admission_id_raw: str, validated_data: dict[str, Any]
) -> InpatientOrder:
    ctx, adm = get_authorized_admission(
        request,
        admission_id_raw,
        required_permissions=[("FR-IPD", "order", PermissionAction.CREATE)],
    )
    if adm.status not in ACTIVE_ADMISSION_STATUSES:
        raise NextCareApiError(
            code="ADMISSION_NOT_ACTIVE",
            message="Orders cannot be placed on a closed admission.",
            status_code=409,
        )

    now = timezone.now()
    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    with transaction.atomic():
        adm = Admission.objects.select_for_update().get(pk=adm.pk)
        if adm.status not in ACTIVE_ADMISSION_STATUSES or (
            not ctx.is_hospital_scoped and adm.department_id != ctx.department_id
        ):
            raise NextCareApiError(
                code="ADMISSION_CHANGED", message="Refresh the admission before ordering.", status_code=409
            )
        resource = _lock_fulfillment(
            adm, validated_data["order_category"], validated_data.get("linked_resource_id"), ctx.user
        )
        if resource and validated_data.get("post_charge"):
            raise NextCareApiError(
                code="FULFILLMENT_BILLING_OWNED",
                message="Charges belong to the linked clinical workflow.", status_code=409,
            )
        svc = None
        svc_code = (validated_data.get("service_code") or "").strip()
        if svc_code:
            svc = ServiceCatalog.objects.filter(service_code=svc_code, is_active=True).first()
            if svc is None:
                raise NextCareApiError(
                    code="SERVICE_NOT_CONFIGURED",
                    message=f"ServiceCatalog '{svc_code}' was not found or is inactive.",
                    status_code=422,
                )
        if validated_data.get("post_charge") and svc is None:
            raise NextCareApiError(
                code="SERVICE_NOT_CONFIGURED",
                message="service_code is required when post_charge is true.",
                status_code=422,
            )

        ord_num, _, _ = allocate_sequence_number(
            "IPD_ORDER", default_prefix="IPDO", default_padding=6
        )
        order = InpatientOrder.objects.create(
            order_number=ord_num,
            admission=adm,
            patient=adm.patient,
            encounter=adm.encounter,
            department=adm.department,
            order_category=validated_data["order_category"],
            linked_resource_type=type(resource).__name__ if resource else "",
            linked_resource_id=resource.pk if resource else None,
            priority=validated_data["priority"],
            status=InpatientOrderStatus.ORDERED,
            service=svc,
            title=validated_data["title"],
            instructions=validated_data.get("instructions", ""),
            target_specialty_code=validated_data.get("target_specialty_code", ""),
            ordered_by=ctx.user,
            ordered_at=now,
        )
        if validated_data.get("post_charge") and svc is not None:
            record_inpatient_charge_internal(
                admission=adm,
                charge_type=IpdChargeType.INPATIENT_ORDER,
                charge_date=timezone.localdate(),
                charge_key=f"ipd-order:{order.order_number.lower()}",
                service=svc,
                bed=adm.current_bed,
                inpatient_order=order,
                quantity=Decimal("1.000"),
                discount_amount=Decimal("0.00"),
                description=f"{order.order_number}: {order.title}"[:240],
                actor_user=ctx.user,
                correlation_id=corr_id,
            )
        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action="ipd.order_created",
            module_code="FR-IPD",
            resource_type="InpatientOrder",
            resource_id=order.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"order_number": order.order_number, "category": order.order_category},
        )
        order.fulfillment_status = resource.status if resource else None
        return order


def update_inpatient_order_status(
    request, order_id_raw: str, validated_data: dict[str, Any]
) -> InpatientOrder:
    order_uuid = _parse_uuid_or_404(order_id_raw, "InpatientOrder")
    preview = InpatientOrder.objects.select_related("admission").filter(id=order_uuid).first()
    ctx = resolve_ipd_actor_context(
        request,
        required_permissions=[("FR-IPD", "order", PermissionAction.UPDATE)],
        target_department_id=preview.department_id if preview else None,
        audit_resource_type="InpatientOrder",
        audit_resource_id=order_uuid,
    )
    with transaction.atomic():
        order = (
            InpatientOrder.objects.select_for_update(of=("self",))
            .select_related("admission", "service", "ordered_by")
            .filter(id=order_uuid, admission__hospital=ctx.hospital)
            .first()
        )
        if order is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND", message="Inpatient order was not found.", status_code=404
            )
        if order.order_category in (
            InpatientOrderCategory.LABORATORY,
            InpatientOrderCategory.RADIOLOGY,
            InpatientOrderCategory.MEDICATION,
        ):
            raise NextCareApiError(
                code="FULFILLMENT_STATUS_OWNED",
                message="Manage status through the linked diagnostic or prescription workflow.",
                status_code=409,
            )
        if order.status in (InpatientOrderStatus.COMPLETED, InpatientOrderStatus.CANCELLED):
            raise NextCareApiError(
                code="ORDER_CLOSED",
                message=f"Order {order.order_number} is already '{order.status}'.",
                status_code=409,
            )
        new_status = validated_data["status"]
        now = timezone.now()
        order.status = new_status
        if new_status == InpatientOrderStatus.COMPLETED:
            order.completed_by = ctx.user
            order.completed_at = now
        elif new_status == InpatientOrderStatus.CANCELLED:
            order.cancelled_by = ctx.user
            order.cancelled_at = now
            order.cancel_reason = validated_data.get("cancel_reason", "")
        order.save()
        return order


def list_admission_charges(request, admission_id_raw: str):
    _ctx, adm = get_authorized_admission(request, admission_id_raw)
    return AdmissionChargeRecord.objects.select_related("service", "bed", "ordered_by").filter(
        admission=adm
    )


def post_daily_bed_charge(
    request,
    admission_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    from .serializers import AdmissionChargeRecordSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    ctx, preview_adm = get_authorized_admission(
        request,
        admission_id_raw,
        required_permissions=[("FR-IPD", "charge", PermissionAction.CREATE)],
    )
    charge_date = validated_data.get("charge_date") or timezone.localdate()
    charge_key = f"ipd-bed:{charge_date.isoformat()}"

    lease = acquire_idempotency_lease(
        scope=f"FR-IPD:daily_bed_charge:{preview_adm.id}:{charge_date.isoformat()}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "admission_id": str(preview_adm.id),
                "charge_date": charge_date.isoformat(),
                "service_code": validated_data.get("service_code", ""),
                "quantity": str(validated_data.get("quantity", Decimal("1.000"))),
            }
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    try:
        with transaction.atomic():
            adm = (
                Admission.objects.select_for_update(of=("self",))
                .select_related(
                    "patient", "hospital", "current_bed", "current_bed__daily_charge_service"
                )
                .filter(id=preview_adm.id, hospital=ctx.hospital)
                .first()
            )
            if adm.status not in ACTIVE_ADMISSION_STATUSES:
                raise NextCareApiError(
                    code="ADMISSION_NOT_ACTIVE",
                    message="Daily bed charges cannot be posted for a discharged or cancelled admission.",
                    status_code=409,
                )

            svc = None
            explicit_code = (validated_data.get("service_code") or "").strip()
            if explicit_code:
                svc = ServiceCatalog.objects.filter(
                    service_code=explicit_code, is_active=True
                ).first()
            elif adm.current_bed_id and adm.current_bed.daily_charge_service_id:
                svc = adm.current_bed.daily_charge_service
                if not svc.is_active:
                    svc = None
            if svc is None:
                raise NextCareApiError(
                    code="SERVICE_NOT_CONFIGURED",
                    message="No active daily bed charge ServiceCatalog is configured for this bed or request.",
                    status_code=422,
                )

            bed_code_label = adm.current_bed.bed_code if adm.current_bed_id else "Bed Exception"
            desc = (
                validated_data.get("description")
                or f"Daily bed charge ({bed_code_label}) {charge_date.isoformat()}"
            )
            rec = record_inpatient_charge_internal(
                admission=adm,
                charge_type=IpdChargeType.BED_DAILY,
                charge_date=charge_date,
                charge_key=charge_key,
                service=svc,
                bed=adm.current_bed,
                quantity=validated_data.get("quantity", Decimal("1.000")),
                discount_amount=validated_data.get("discount_amount", Decimal("0.00")),
                description=desc,
                actor_user=ctx.user,
                correlation_id=corr_id,
            )
            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="ipd.daily_bed_charge_posted",
                module_code="FR-IPD",
                resource_type="AdmissionChargeRecord",
                resource_id=rec.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "admission_id": str(adm.id),
                    "charge_date": charge_date.isoformat(),
                    "charge_key": charge_key,
                    "service_code": svc.service_code,
                },
            )
            loaded = AdmissionChargeRecord.objects.select_related(
                "service", "bed", "ordered_by"
            ).get(id=rec.id)
            body = AdmissionChargeRecordSerializer(loaded).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=body,
            )
            return 201, body
    except IntegrityError as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="DUPLICATE_IPD_CHARGE",
        )
        raise NextCareApiError(
            code="DUPLICATE_IPD_CHARGE",
            message=f"Daily bed charge for {charge_date.isoformat()} has already been posted.",
            status_code=409,
        ) from exc
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def post_admission_charge(
    request,
    admission_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    from .serializers import AdmissionChargeRecordSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    ctx, preview_adm = get_authorized_admission(
        request,
        admission_id_raw,
        required_permissions=[("FR-IPD", "charge", PermissionAction.CREATE)],
    )
    charge_date = validated_data.get("charge_date") or timezone.localdate()
    charge_key = validated_data["charge_key"].strip().lower()

    lease = acquire_idempotency_lease(
        scope=f"FR-IPD:charge:{preview_adm.id}:{charge_key}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "admission_id": str(preview_adm.id),
                "charge_date": charge_date.isoformat(),
                "charge_key": charge_key,
                "service_code": validated_data["service_code"],
            }
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    try:
        with transaction.atomic():
            adm = (
                Admission.objects.select_for_update(of=("self",))
                .select_related("patient", "hospital", "current_bed")
                .filter(id=preview_adm.id, hospital=ctx.hospital)
                .first()
            )
            if adm.status not in ACTIVE_ADMISSION_STATUSES:
                raise NextCareApiError(
                    code="ADMISSION_NOT_ACTIVE",
                    message="Charges cannot be posted for a closed admission.",
                    status_code=409,
                )
            svc = ServiceCatalog.objects.filter(
                service_code=validated_data["service_code"], is_active=True
            ).first()
            if svc is None:
                raise NextCareApiError(
                    code="SERVICE_NOT_CONFIGURED",
                    message=f"ServiceCatalog '{validated_data['service_code']}' was not found or is inactive.",
                    status_code=422,
                )
            ord_obj = None
            if validated_data.get("inpatient_order_id"):
                ord_obj = InpatientOrder.objects.filter(
                    id=validated_data["inpatient_order_id"], admission=adm
                ).first()
                if ord_obj is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Linked inpatient order was not found on this admission.",
                        status_code=404,
                    )

            rec = record_inpatient_charge_internal(
                admission=adm,
                charge_type=validated_data["charge_type"],
                charge_date=charge_date,
                charge_key=charge_key,
                service=svc,
                bed=adm.current_bed,
                inpatient_order=ord_obj,
                quantity=validated_data.get("quantity", Decimal("1.000")),
                discount_amount=validated_data.get("discount_amount", Decimal("0.00")),
                description=validated_data["description"],
                actor_user=ctx.user,
                correlation_id=corr_id,
            )
            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="ipd.charge_posted",
                module_code="FR-IPD",
                resource_type="AdmissionChargeRecord",
                resource_id=rec.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "admission_id": str(adm.id),
                    "charge_key": charge_key,
                    "service_code": svc.service_code,
                },
            )
            loaded = AdmissionChargeRecord.objects.select_related(
                "service", "bed", "ordered_by"
            ).get(id=rec.id)
            body = AdmissionChargeRecordSerializer(loaded).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=body,
            )
            return 201, body
    except IntegrityError as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code="DUPLICATE_IPD_CHARGE",
        )
        raise NextCareApiError(
            code="DUPLICATE_IPD_CHARGE",
            message=f"Charge '{charge_key}' for {charge_date.isoformat()} already exists.",
            status_code=409,
        ) from exc
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def initiate_discharge(
    request, admission_id_raw: str, validated_data: dict[str, Any]
) -> Admission:
    ctx, preview_adm = get_authorized_admission(
        request,
        admission_id_raw,
        required_permissions=[("FR-IPD", "admission", PermissionAction.UPDATE)],
    )
    if ctx.role_code not in CLINICAL_DECISION_ROLES:
        raise PermissionDenied("Only R-01 or R-03 may initiate inpatient discharge.")

    now = timezone.now()
    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    with transaction.atomic():
        adm = (
            Admission.objects.select_for_update(of=("self",))
            .filter(id=preview_adm.id, hospital=ctx.hospital)
            .first()
        )
        require_ward_ownership(adm)
        if adm.status != AdmissionStatus.ADMITTED:
            raise NextCareApiError(
                code="INVALID_ADMISSION_STATE",
                message=f"Cannot initiate discharge from '{adm.status}' state.",
                status_code=409,
            )
        adm.status = AdmissionStatus.DISCHARGE_INITIATED
        adm.discharge_initiated_at = now
        adm.discharge_initiated_by = ctx.user
        if validated_data.get("discharge_notes"):
            adm.discharge_notes = validated_data["discharge_notes"]
        adm.version += 1
        adm.updated_by = ctx.user
        adm.save()

        _emit_ipd_admission_outbox(
            event_action="discharge_initiated",
            admission=adm,
            actor_user_id=ctx.user.id,
            correlation_id=corr_id,
            occurred_at=now,
        )
        for target_ws in ("ipd", "nursing", "billing"):
            _try_notify_ipd_event(
                workspace_slug=target_ws,
                event_type="ipd.discharge_initiated",
                event_key=f"ipd-dinit-{adm.id}-{target_ws}",
                title=f"Discharge initiated ({adm.admission_number})",
                message=f"Discharge preparation started for {adm.admission_number}.",
                admission_id=adm.id,
                department_id=adm.department_id,
                correlation_id=corr_id,
                created_by=ctx.user,
            )
        record_audit_event(
            request=request,
            actor_user=ctx.user,
            actor_role_code=ctx.role_code,
            action="ipd.discharge_initiated",
            module_code="FR-IPD",
            resource_type="Admission",
            resource_id=adm.id,
            outcome=AuditOutcome.SUCCESS,
        )
        transaction.on_commit(
            lambda a_id=adm.id, a_ver=adm.version, a_st=adm.status, d_id=adm.department_id: (
                _safe_emit_ipd_realtime(
                    workspace_slug="ipd",
                    admission_id=a_id,
                    version=a_ver,
                    status_value=a_st,
                    department_id=d_id,
                    correlation_id=corr_id,
                    occurred_at=now,
                )
            )
        )
    return _admission_prefetched_qs(ctx.hospital.id).get(id=adm.id)


def complete_discharge(
    request,
    admission_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> tuple[int, dict[str, Any]]:
    from .serializers import AdmissionSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    ctx, preview_adm = get_authorized_admission(
        request,
        admission_id_raw,
        required_permissions=[("FR-IPD", "admission", PermissionAction.RELEASE)],
    )
    if ctx.role_code not in CLINICAL_DECISION_ROLES:
        raise PermissionDenied("Only authorized doctors (R-03) or administration (R-01) may finalize discharge.")

    lease = acquire_idempotency_lease(
        scope=f"FR-IPD:discharge:{preview_adm.id}",
        actor_user=ctx.user,
        idempotency_key=idempotency_key,
        request_sha256=compute_request_sha256(
            {
                "admission_id": str(preview_adm.id),
                "discharge_type": validated_data["discharge_type"],
                "final_diagnosis": validated_data["final_diagnosis"],
            }
        ),
    )
    if lease.outcome == "replay":
        return 200, lease.cached_body or {}

    corr_id = getattr(request, "request_id", None) or uuid.uuid4()
    now = timezone.now()
    try:
        with transaction.atomic():
            adm = (
                Admission.objects.select_for_update(of=("self",))
                .select_related("patient", "encounter", "department")
                .filter(id=preview_adm.id, hospital=ctx.hospital)
                .first()
            )
            require_ward_ownership(adm)
            if adm.status not in (
                AdmissionStatus.ADMITTED,
                AdmissionStatus.DISCHARGE_INITIATED,
            ):
                raise NextCareApiError(
                    code="INVALID_ADMISSION_STATE",
                    message=f"Admission {adm.admission_number} cannot be discharged from '{adm.status}' state.",
                    status_code=409,
                )

            released_bed_id = adm.current_bed_id
            if adm.current_bed_id is not None and adm.active_bed_allocation_id is not None:
                release_bed_for_discharge(
                    hospital_id=ctx.hospital.id,
                    bed_id=adm.current_bed_id,
                    allocation_id=adm.active_bed_allocation_id,
                    admission_id=adm.id,
                    actor_user=ctx.user,
                    reason=f"IPD Discharge {adm.admission_number} ({validated_data['discharge_type']})",
                    correlation_id=corr_id,
                )

            dsum_num, _, _ = allocate_sequence_number(
                "IPD_DISCHARGE_SUMMARY", default_prefix="DSUM", default_padding=6
            )

            emr_note = None
            if django_apps.is_installed("apps.emr"):
                from apps.emr.models import (
                    ClinicalNote,
                    ClinicalNoteVersion,
                    NoteStatus,
                    NoteType,
                    NoteVersionApprovalStatus,
                )

                emr_note = ClinicalNote.objects.create(
                    encounter=adm.encounter,
                    patient=adm.patient,
                    note_type=NoteType.DISCHARGE,
                    note_status=NoteStatus.FINAL,
                    current_version=1,
                    created_by=ctx.user,
                    finalized_by=ctx.user,
                    finalized_at=now,
                )
                ClinicalNoteVersion.objects.create(
                    clinical_note=emr_note,
                    version_number=1,
                    content={
                        "source": "FR-IPD",
                        "admission_number": adm.admission_number,
                        "summary_number": dsum_num,
                        "discharge_type": validated_data["discharge_type"],
                        "final_diagnosis": validated_data["final_diagnosis"],
                        "hospital_course": validated_data["hospital_course"],
                        "procedures_performed": validated_data.get("procedures_performed", ""),
                        "discharge_medications_note": validated_data.get(
                            "discharge_medications_note", ""
                        ),
                        "follow_up_instructions": validated_data.get(
                            "follow_up_instructions", ""
                        ),
                    },
                    author=ctx.user,
                    recorded_at=now,
                    approval_status=NoteVersionApprovalStatus.FINAL,
                )

            dsum = DischargeSummary.objects.create(
                summary_number=dsum_num,
                admission=adm,
                patient=adm.patient,
                encounter=adm.encounter,
                discharge_type=validated_data["discharge_type"],
                final_diagnosis=validated_data["final_diagnosis"],
                hospital_course=validated_data["hospital_course"],
                procedures_performed=validated_data.get("procedures_performed", ""),
                discharge_medications_note=validated_data.get("discharge_medications_note", ""),
                follow_up_instructions=validated_data.get("follow_up_instructions", ""),
                follow_up_date=validated_data.get("follow_up_date"),
                condition_at_discharge=validated_data.get("condition_at_discharge", "Stable"),
                emr_clinical_note=emr_note,
                is_finalized=True,
                approved_by=ctx.user,
                approved_at=now,
                created_by=ctx.user,
            )

            adm.status = AdmissionStatus.DISCHARGED
            adm.discharged_at = now
            adm.discharged_by = ctx.user
            adm.discharge_type = validated_data["discharge_type"]
            if validated_data.get("discharge_notes"):
                adm.discharge_notes = validated_data["discharge_notes"]
            adm.current_bed = None
            adm.active_bed_allocation = None
            adm.version += 1
            adm.updated_by = ctx.user
            adm.save()

            if adm.encounter.status in (EncounterStatus.DRAFT, EncounterStatus.IN_PROGRESS):
                adm.encounter.status = EncounterStatus.COMPLETED
                adm.encounter.completed_at = adm.encounter.completed_at or now
                adm.encounter.save(update_fields=["status", "completed_at", "updated_at"])

            _emit_ipd_admission_outbox(
                event_action="discharged",
                admission=adm,
                actor_user_id=ctx.user.id,
                correlation_id=corr_id,
                occurred_at=now,
            )
            _emit_ipd_discharge_outbox(
                admission=adm,
                summary=dsum,
                released_bed_id=released_bed_id,
                correlation_id=corr_id,
            )
            for target_ws in ("ipd", "nursing", "billing"):
                _try_notify_ipd_event(
                    workspace_slug=target_ws,
                    event_type="ipd.discharged",
                    event_key=f"ipd-disch-{adm.id}-{target_ws}",
                    title=f"Patient discharged ({adm.admission_number})",
                    message=f"Admission {adm.admission_number} discharged ({dsum.discharge_type}); summary {dsum.summary_number} finalized.",
                    admission_id=adm.id,
                    department_id=adm.department_id,
                    correlation_id=corr_id,
                    created_by=ctx.user,
                )
            record_audit_event(
                request=request,
                actor_user=ctx.user,
                actor_role_code=ctx.role_code,
                action="ipd.discharged",
                module_code="FR-IPD",
                resource_type="Admission",
                resource_id=adm.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "admission_number": adm.admission_number,
                    "summary_number": dsum.summary_number,
                    "released_bed_id": str(released_bed_id) if released_bed_id else None,
                },
            )
            transaction.on_commit(
                lambda a_id=adm.id, a_ver=adm.version, a_st=adm.status, d_id=adm.department_id: (
                    _safe_emit_ipd_realtime(
                        workspace_slug="ipd",
                        admission_id=a_id,
                        version=a_ver,
                        status_value=a_st,
                        department_id=d_id,
                        correlation_id=corr_id,
                        occurred_at=now,
                    )
                )
            )
            loaded = _admission_prefetched_qs(ctx.hospital.id).get(id=adm.id)
            body = AdmissionSerializer(loaded).data
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=body,
            )
            return 200, body
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or exc.__class__.__name__),
        )
        raise


def get_authorized_discharge_pdf_admission(request, admission_id_raw: str) -> Admission:
    _ctx, adm = get_authorized_admission(
        request,
        admission_id_raw,
        required_permissions=[("FR-IPD", "admission", PermissionAction.VIEW)],
        audit_action="ipd.discharge_summary_pdf.downloaded",
    )
    return adm
