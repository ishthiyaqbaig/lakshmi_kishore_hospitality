import hashlib
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.apps import apps as django_apps
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from redis.exceptions import RedisError
from rest_framework.exceptions import PermissionDenied

from apps.administration.models import HospitalProfile, ServiceCatalog
from apps.administration.services import allocate_sequence_number, resolve_active_tariff
from apps.appointments.models import (
    AppointmentStatus,
    BookingSource,
    DoctorProfile,
)
from apps.appointments.services import (
    IST_ZONE,
    _assert_bookable_patient_and_department,
    _validate_configured_service,
    create_telemedicine_appointment,
    transition_telemedicine_appointment,
)
from apps.audit.models import AuditOutcome
from apps.billing.services import validate_charge_requested_payload
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    execute_idempotent_operation,
    validate_idempotency_key,
)
from apps.common.realtime import emit_workspace_event, validate_realtime_envelope
from apps.emr.services import (
    create_encounter_clinical_note,
    finalize_encounter_draft_notes,
)
from apps.iam.models import PermissionAction, RolePermission, ScopeType, User
from apps.iam.services import active_grants_for_user, has_scoped_permission
from apps.integration.models import IntegrationOutbox
from apps.integration.services import schedule_outbox_dispatch
from apps.opd.models import (
    FollowUpPlanStatus,
    OpdFollowUpPlan,
)
from apps.patients.models import ConsentStatus, IdentityStatus, Patient, PatientConsent
from apps.patients.portal_services import resolve_portal_patient_context
from apps.patients.services import enforce_doctor_department_patient_scope
from apps.prescriptions.services import create_prescription

from .adapters import (
    get_video_provider_adapter,
    validate_provider_and_regulatory_readiness,
)
from .models import (
    TelemedicineBookingMode,
    TelemedicineChargeTrace,
    TelemedicineConsultation,
    TelemedicineConsultationStatus,
    TelemedicineParticipantAccess,
    TelemedicineParticipantRole,
    TelemedicineProviderConfig,
)

logger = logging.getLogger("nextcare.telemedicine")

APPROVED_TELEMEDICINE_CONSENT_TYPES = ("telemedicine", "telemedicine_assisted")


@dataclass(frozen=True)
class TelActorContext:
    user: User
    grant: Any
    role_code: str
    workspace_slug: str
    hospital: HospitalProfile
    department_id: uuid.UUID | None
    is_hospital_scoped: bool
    portal_patient: Patient | None = None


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
    hospital = HospitalProfile.objects.filter(is_active=True).order_by("created_at").first()
    if hospital is None:
        raise NextCareApiError(
            code="HOSPITAL_NOT_CONFIGURED",
            message="No active HospitalProfile is configured.",
            status_code=required_status,
        )
    return hospital


def _constraint_name(exc: IntegrityError) -> str:
    return getattr(getattr(exc.__cause__, "diag", None), "constraint_name", "") or ""


def _is_constraint(exc: IntegrityError, *names: str) -> bool:
    cname = _constraint_name(exc)
    if cname in names:
        return True
    msg = str(exc)
    return any(name in msg for name in names)


def _idempotency_lock_key(scope: str, actor_user_id: uuid.UUID, key: str) -> int:
    digest = hashlib.sha256(f"{scope}:{actor_user_id}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _execute_serialized_idempotent(
    *,
    scope: str,
    actor: TelActorContext,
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


def _emit_tel_outbox(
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


def _safe_emit_tel_realtime(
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
        group = "workspace_doctor" if department_id else "workspace_reception"
        emit_workspace_event(group, envelope)
    except (RedisError, Exception):
        logger.warning(
            "FR-TEL realtime dispatch skipped after non-fatal error",
            extra={"resource_id": str(resource_id), "event_type": event_type},
            exc_info=True,
        )


def _try_notify_tel_users(
    *,
    recipient_users: list[User],
    workspace_slug: str,
    event_type: str,
    event_key: str,
    title: str,
    message: str,
    resource_id: uuid.UUID,
    department_id: uuid.UUID | None,
    correlation_id: uuid.UUID,
    created_by: User,
    action_path: str | None = None,
) -> None:
    if not django_apps.is_installed("apps.notifications") or not recipient_users:
        return
    from apps.notifications.services import try_notify_users

    try_notify_users(
        recipient_users=recipient_users,
        event_type=event_type,
        event_key=event_key,
        title=title,
        message=message,
        resource_type="telemedicine_consultation",
        resource_id=resource_id,
        module_code="FR-TEL",
        workspace_slug=workspace_slug,
        department_id=department_id,
        action_path=action_path or f"/portal/{workspace_slug}",
        correlation_id=correlation_id,
        created_by=created_by,
    )


def _notify_tel_doctor_confirmed(
    *, consultation: TelemedicineConsultation, actor_user: User, correlation_id: uuid.UUID
) -> None:
    """Persist one zero-PHI Doctor notification for a newly confirmed booking."""
    start_ist = consultation.appointment.start_at.astimezone(IST_ZONE)
    _try_notify_tel_users(
        recipient_users=[consultation.doctor.user],
        workspace_slug="doctor",
        event_type="tel.session_ready",
        event_key=f"tel-conf-{consultation.id}",
        title=f"Telemedicine appointment {consultation.consultation_number} confirmed",
        message=(
            "New Telemedicine appointment scheduled for "
            f"{start_ist.strftime('%d %b at %I:%M %p')} IST."
        ),
        resource_id=consultation.id,
        department_id=consultation.department_id,
        correlation_id=correlation_id,
        created_by=actor_user,
        action_path="/portal/doctor/modules/TEL",
    )


def _try_notify_tel_scoped(
    *,
    workspace_slug: str,
    event_type: str,
    event_key: str,
    title: str,
    message: str,
    resource_id: uuid.UUID,
    department_id: uuid.UUID | None,
    correlation_id: uuid.UUID,
    created_by: User,
    role_codes: tuple[str, ...],
) -> None:
    if not django_apps.is_installed("apps.notifications"):
        return
    from apps.notifications.services import try_notify_scoped_recipients

    try_notify_scoped_recipients(
        workspace_slug=workspace_slug,
        role_codes=role_codes,
        event_type=event_type,
        event_key=event_key,
        title=title,
        message=message,
        resource_type="telemedicine_consultation",
        resource_id=resource_id,
        module_code="FR-TEL",
        department_id=department_id,
        action_path=f"/portal/{workspace_slug}",
        correlation_id=correlation_id,
        created_by=created_by,
    )


def resolve_tel_actor_context(
    request,
    *,
    required_permissions: list[tuple[str, str, str]],
    target_department_id: uuid.UUID | None = None,
    audit_resource_type: str = "TelemedicineConsultation",
    audit_resource_id: uuid.UUID | None = None,
    portal_scope: str | None = "appointments",
) -> TelActorContext:
    user = request.user
    session = getattr(request, "auth", None)
    grant = getattr(request, "active_grant", None)
    if grant is None and session is not None:
        grant = active_grants_for_user(user).filter(id=session.active_grant_id).first()
    if grant is None:
        raise PermissionDenied("Active workspace grant is missing or revoked.")

    if target_department_id is None:
        # Set only by TelemedicinePortalPermission after resolving the active
        # grant and (for detail routes) the consultation within its hospital.
        target_department_id = getattr(request, "tel_target_department_id", None)

    hospital = resolve_hospital(request)
    role = grant.user_role.role
    role_code = role.code
    is_hospital_scoped = RolePermission.objects.filter(
        role_id=role.id,
        permission__module_code="FR-TEL",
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
            module_code="FR-TEL",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason="missing_telemedicine_permission_or_scope",
        )
        raise PermissionDenied("Required FR-TEL permission or scope is not granted.")

    portal_patient = None
    if role_code == "R-14":
        portal_patient, _ = resolve_portal_patient_context(
            request, required_scope=portal_scope, touch_activity=False
        )
    elif (
        not is_hospital_scoped
        and target_department_id is not None
        and grant.user_role.department_id != target_department_id
    ):
        record_audit_event(
            request=request,
            actor_user=user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-TEL",
            resource_type=audit_resource_type,
            resource_id=audit_resource_id,
            outcome=AuditOutcome.DENIED,
            reason=f"cross_department_telemedicine_access:{target_department_id}",
        )
        raise PermissionDenied("Cross-department telemedicine access is not permitted.")

    return TelActorContext(
        user=user,
        grant=grant,
        role_code=role_code,
        workspace_slug=grant.workspace.slug,
        hospital=hospital,
        department_id=grant.user_role.department_id,
        is_hospital_scoped=is_hospital_scoped,
        portal_patient=portal_patient,
    )


def _resolve_active_tel_patient(
    request,
    actor: TelActorContext,
    raw_patient_id: Any | None,
) -> Patient:
    if actor.role_code == "R-14":
        if actor.portal_patient is None:
            raise PermissionDenied("Patient portal context is required.")
        if raw_patient_id is not None and uuid.UUID(str(raw_patient_id)) != actor.portal_patient.id:
            raise PermissionDenied("Patient cannot access or book for an unauthorized record.")
        return actor.portal_patient

    if raw_patient_id is None:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="patient_id is required for staff telemedicine workflows.",
            status_code=400,
        )
    pat_uuid = parse_uuid_or_404(raw_patient_id, "Patient")
    patient = Patient.objects.filter(id=pat_uuid, hospital=actor.hospital).first()
    if patient is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Patient was not found.", status_code=404
        )
    if patient.identity_status == IdentityStatus.MERGED:
        raise NextCareApiError(
            code="PATIENT_MERGED_CANONICAL_REQUIRED",
            message="Merged patient records cannot be used directly; reference the canonical patient.",
            status_code=409,
        )
    enforce_doctor_department_patient_scope(request, patient)
    return patient


def _assert_valid_telemedicine_consent(
    consent: PatientConsent | None, patient_id: uuid.UUID
) -> PatientConsent:
    now = timezone.now()
    if (
        consent is None
        or consent.patient_id != patient_id
        or consent.consent_type not in APPROVED_TELEMEDICINE_CONSENT_TYPES
        or consent.consent_status != ConsentStatus.GRANTED
        or (consent.valid_until is not None and consent.valid_until <= now)
    ):
        raise NextCareApiError(
            code="CONSENT_NOT_GRANTED",
            message="Current purpose-specific telemedicine consent is required or was withdrawn/expired.",
            status_code=409,
        )
    return consent


def _assert_consultation_readable(
    request, actor: TelActorContext, consult: TelemedicineConsultation
) -> None:
    if actor.role_code == "R-14":
        if actor.portal_patient is None or consult.patient_id != actor.portal_patient.id:
            raise PermissionDenied("Teleconsultation belongs to another patient.")
        return
    if actor.role_code == "R-03" and consult.doctor.user_id != actor.user.id:
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="auth.permission_denied",
            module_code="FR-TEL",
            resource_type="TelemedicineConsultation",
            resource_id=consult.id,
            outcome=AuditOutcome.DENIED,
            reason="non_assigned_practitioner_blocked",
        )
        raise PermissionDenied("Only the assigned consulting doctor may access this session.")
    if not actor.is_hospital_scoped:
        if actor.department_id is None or consult.department_id != actor.department_id:
            raise PermissionDenied("Teleconsultation belongs to another clinical department.")
        enforce_doctor_department_patient_scope(request, consult.patient)


def _assert_assigned_practitioner(
    request, actor: TelActorContext, consult: TelemedicineConsultation
) -> None:
    if actor.role_code != "R-03":
        raise PermissionDenied("Only the assigned practitioner (R-03) can conduct sessions.")
    if actor.department_id is None or consult.department_id != actor.department_id:
        raise PermissionDenied("Practitioner department scope mismatch.")
    if consult.doctor.user_id != actor.user.id:
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="auth.permission_denied",
            module_code="FR-TEL",
            resource_type="TelemedicineConsultation",
            resource_id=consult.id,
            outcome=AuditOutcome.DENIED,
            reason="non_assigned_practitioner_blocked",
        )
        raise PermissionDenied("Only the assigned consulting doctor may conduct this session.")


def _detailed_consult_qs():
    return TelemedicineConsultation.objects.select_related(
        "hospital",
        "patient",
        "doctor",
        "doctor__user",
        "department",
        "appointment",
        "encounter",
        "rural_request",
        "consent_record",
        "provider_config",
        "service",
        "charge_trace",
    )


def _get_consult_or_404(hospital: HospitalProfile, consultation_id_raw: str) -> TelemedicineConsultation:
    cid = parse_uuid_or_404(consultation_id_raw, "TelemedicineConsultation")
    consult = _detailed_consult_qs().filter(id=cid, hospital=hospital).first()
    if consult is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Telemedicine consultation was not found.",
            status_code=404,
        )
    return consult


# ---------------------------------------------------------------------------
# Provider Configuration (Non-secret metadata + Regulatory Reference)
# ---------------------------------------------------------------------------


def list_provider_configs(request):
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "provider_config", PermissionAction.VIEW)],
        audit_resource_type="TelemedicineProviderConfig",
    )
    return TelemedicineProviderConfig.objects.filter(hospital=actor.hospital).order_by(
        "provider_code", "id"
    )


def upsert_provider_config(
    request, data: dict[str, Any]
) -> tuple[TelemedicineProviderConfig, bool]:
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "provider_config", PermissionAction.CONFIGURE)],
        audit_resource_type="TelemedicineProviderConfig",
    )
    payload_for_hash = {
        "provider_code": data["provider_code"],
        "provider_name": data["provider_name"].strip(),
        "adapter_key": data["adapter_key"].strip(),
        "is_active": bool(data.get("is_active", True)),
        "is_regulatory_approved": bool(data.get("is_regulatory_approved", False)),
        "regulatory_reference": (data.get("regulatory_reference") or "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        now = timezone.now()
        obj = (
            TelemedicineProviderConfig.objects.select_for_update()
            .filter(hospital=actor.hospital, provider_code=data["provider_code"])
            .first()
        )
        is_approved = bool(data.get("is_regulatory_approved", False))
        reg_ref = (data.get("regulatory_reference") or "").strip()
        created = False
        if obj is None:
            obj = TelemedicineProviderConfig.objects.create(
                hospital=actor.hospital,
                provider_code=data["provider_code"],
                provider_name=data["provider_name"].strip(),
                adapter_key=data["adapter_key"].strip(),
                is_active=bool(data.get("is_active", True)),
                is_regulatory_approved=is_approved,
                regulatory_reference=reg_ref,
                supports_recording=bool(data.get("supports_recording", False)),
                notes=(data.get("notes") or "").strip(),
                approved_by=actor.user if is_approved else None,
                approved_at=now if is_approved else None,
                created_by=actor.user,
                updated_by=actor.user,
            )
            created = True
        else:
            obj.provider_name = data["provider_name"].strip()
            obj.adapter_key = data["adapter_key"].strip()
            obj.is_active = bool(data.get("is_active", True))
            obj.is_regulatory_approved = is_approved
            obj.regulatory_reference = reg_ref
            obj.supports_recording = bool(data.get("supports_recording", False))
            obj.notes = (data.get("notes") or "").strip()
            if is_approved and obj.approved_at is None:
                obj.approved_by = actor.user
                obj.approved_at = now
            elif not is_approved:
                obj.approved_by = None
                obj.approved_at = None
            obj.version += 1
            obj.updated_by = actor.user
            obj.save()

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="tel.provider_config.configured",
            module_code="FR-TEL",
            resource_type="TelemedicineProviderConfig",
            resource_id=obj.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "provider_code": obj.provider_code,
                "is_regulatory_approved": obj.is_regulatory_approved,
                "version": obj.version,
            },
        )
        return (201 if created else 200), {"config_id": str(obj.id), "created": created}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-TEL:provider_config:configure",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return TelemedicineProviderConfig.objects.get(id=body["config_id"]), (
        replayed or not body.get("created", False)
    )


# ---------------------------------------------------------------------------
# Consent Management (Reuses canonical patients.PatientConsent)
# ---------------------------------------------------------------------------


def list_telemedicine_consents(request):
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "consent", PermissionAction.VIEW)],
        audit_resource_type="PatientConsent",
        portal_scope="records",
    )
    qs = PatientConsent.objects.filter(
        consent_type__in=APPROVED_TELEMEDICINE_CONSENT_TYPES,
        patient__hospital=actor.hospital,
    )
    if actor.role_code == "R-14":
        qs = qs.filter(patient=actor.portal_patient)
    elif pat_raw := (request.query_params.get("patient_id") or "").strip():
        pat = _resolve_active_tel_patient(request, actor, pat_raw)
        qs = qs.filter(patient=pat)
    return qs.order_by("-captured_at", "id")


def capture_telemedicine_consent(
    request, data: dict[str, Any]
) -> tuple[PatientConsent, bool]:
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "consent", PermissionAction.CREATE)],
        audit_resource_type="PatientConsent",
    )
    patient = _resolve_active_tel_patient(request, actor, data.get("patient_id"))
    payload_for_hash = {
        "patient_id": str(patient.id),
        "consent_type": data["consent_type"],
        "witness_name": (data.get("witness_name") or "").strip(),
        "valid_until": data["valid_until"].isoformat() if data.get("valid_until") else None,
    }

    def _work() -> tuple[int, dict[str, Any]]:
        consent = PatientConsent.objects.create(
            patient=patient,
            consent_type=data["consent_type"],
            consent_status=ConsentStatus.GRANTED,
            captured_by_id=actor.user.id,
            witness_name=(data.get("witness_name") or "").strip() or None,
            valid_until=data.get("valid_until"),
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="tel.consent.granted",
            module_code="FR-TEL",
            resource_type="PatientConsent",
            resource_id=consent.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "patient_id": str(patient.id),
                "consent_type": consent.consent_type,
            },
        )
        return 201, {"consent_id": str(consent.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-TEL:consent:capture",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return PatientConsent.objects.get(id=body["consent_id"]), replayed


def withdraw_telemedicine_consent(
    request, consent_id_raw: str, data: dict[str, Any]
) -> PatientConsent:
    cid = parse_uuid_or_404(consent_id_raw, "PatientConsent")
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "consent", PermissionAction.CREATE)],
        audit_resource_type="PatientConsent",
        audit_resource_id=cid,
    )
    consent = PatientConsent.objects.select_related("patient").filter(id=cid).first()
    if consent is None or consent.patient.hospital_id != actor.hospital.id:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Consent record was not found.", status_code=404
        )
    if actor.role_code == "R-14" and (
        actor.portal_patient is None or consent.patient_id != actor.portal_patient.id
    ):
        raise PermissionDenied("Cannot withdraw consent belonging to another patient.")

    with transaction.atomic():
        locked = PatientConsent.objects.select_for_update().get(id=consent.id)
        if locked.consent_status == ConsentStatus.WITHDRAWN:
            return locked
        now = timezone.now()
        locked.consent_status = ConsentStatus.WITHDRAWN
        locked.withdrawn_at = now
        locked.withdrawal_reason = data["withdrawal_reason"].strip()
        locked.save()

        # Immediately revoke participant tokens AND terminate/revoke linked non-completed sessions
        TelemedicineParticipantAccess.objects.filter(
            consultation__consent_record_id=locked.id,
            revoked_at__isnull=True,
        ).update(revoked_at=now)

        active_consults = list(
            TelemedicineConsultation.objects.select_for_update()
            .filter(
                consent_record_id=locked.id,
                status__in=(
                    TelemedicineConsultationStatus.REQUESTED,
                    TelemedicineConsultationStatus.CONFIRMED,
                    TelemedicineConsultationStatus.READY,
                    TelemedicineConsultationStatus.IN_SESSION,
                ),
            )
            .order_by("id")
        )
        vendor_revocation_pending = False
        for ac in active_consults:
            if ac.status == TelemedicineConsultationStatus.IN_SESSION and ac.provider_config_id:
                try:
                    pcfg = TelemedicineProviderConfig.objects.get(id=ac.provider_config_id)
                    get_video_provider_adapter(pcfg).revoke_session(
                        consultation=ac,
                        provider_config=pcfg,
                        reason=locked.withdrawal_reason or "Consent withdrawn",
                    )
                except NextCareApiError:
                    vendor_revocation_pending = True
                if ac.ended_at is None:
                    ac.ended_at = now
            transition_telemedicine_appointment(
                consultation=ac, status=AppointmentStatus.CANCELLED, actor_user=actor.user,
                now=now, reason="Telemedicine consent withdrawn by patient",
            )

            ac.status = TelemedicineConsultationStatus.CANCELLED
            ac.cancellation_reason = "Consent withdrawn by patient"
            ac.version += 1
            ac.updated_by = actor.user
            ac.save()

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="tel.consent.withdrawn",
            module_code="FR-TEL",
            resource_type="PatientConsent",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "patient_id": str(locked.patient_id),
                "withdrawn_at": now.isoformat(),
                "revoked_sessions": len(active_consults),
                "vendor_revocation_pending": vendor_revocation_pending,
            },
        )
    return locked


# ---------------------------------------------------------------------------
# Teleconsultation Booking, Approval, Listing & Lifecycle
# ---------------------------------------------------------------------------


def _require_billable_payer(payer_category: str) -> None:
    if (payer_category or "SELF_PAY") != "SELF_PAY":
        raise NextCareApiError(
            code="PAYER_BILLING_CONTRACT_REQUIRED",
            message="Billing cannot yet honor the teleconsultation payer tariff.",
            status_code=424,
        )


def book_telemedicine_consultation(
    request, data: dict[str, Any]
) -> tuple[TelemedicineConsultation, bool]:
    hospital = resolve_hospital(request)
    doctor = (
        DoctorProfile.objects.select_related("user", "department", "default_service")
        .filter(id=data["doctor_id"], department__hospital=hospital)
        .first()
    )
    if doctor is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND", message="Doctor profile was not found.", status_code=404
        )
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "booking", PermissionAction.CREATE)],
        target_department_id=doctor.department_id,
        audit_resource_type="TelemedicineConsultation",
    )
    patient = _resolve_active_tel_patient(request, actor, data.get("patient_id"))
    if str(data["department_id"]) != str(doctor.department_id):
        raise NextCareApiError(
            code="DEPARTMENT_DOCTOR_MISMATCH",
            message="Doctor does not belong to the requested department.",
            status_code=400,
        )

    consent = PatientConsent.objects.filter(id=data["consent_record_id"]).first()
    _assert_valid_telemedicine_consent(consent, patient.id)

    provider_cfg = None
    if data.get("provider_config_id") is not None:
        provider_cfg = TelemedicineProviderConfig.objects.filter(
            id=data["provider_config_id"], hospital=hospital
        ).first()
        if provider_cfg is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Provider configuration was not found.",
                status_code=404,
            )

    raw_svc = (data.get("service_code") or "").strip()
    if not raw_svc and doctor.default_service is not None:
        raw_svc = doctor.default_service.service_code

    payload_for_hash = {
        "patient_id": str(patient.id),
        "doctor_id": str(doctor.id),
        "department_id": str(doctor.department_id),
        "consent_record_id": str(consent.id),
        "start_at": data["start_at"].isoformat(),
        "end_at": data["end_at"].isoformat() if data.get("end_at") else None,
        "service_code": raw_svc,
        "payer_category": (data.get("payer_category") or "SELF_PAY").strip(),
        "modality": data["modality"],
        "chief_complaint": (data.get("chief_complaint") or "").strip(),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        locked_doc = (
            DoctorProfile.objects.select_for_update(of=("self",))
            .select_related("user", "department", "default_service")
            .get(id=doctor.id)
        )
        locked_pat, dept = _assert_bookable_patient_and_department(
            patient_id=patient.id, doctor=locked_doc, department_id=locked_doc.department_id
        )
        service, resolved_svc_code = _validate_configured_service(
            raw_service_code=raw_svc, department=dept, doctor=locked_doc
        )
        payer_cat = (data.get("payer_category") or "SELF_PAY").strip() or "SELF_PAY"
        # Require active tariff configuration up front so unpriced services fail closed cleanly
        _require_billable_payer(payer_cat)
        resolve_active_tariff(service_code=service.service_code, payer_category=payer_cat)

        is_patient_portal = actor.role_code == "R-14"
        booking_source = BookingSource.PORTAL if is_patient_portal else BookingSource.COUNTER
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        tel_status = (
            TelemedicineConsultationStatus.REQUESTED
            if is_patient_portal
            else TelemedicineConsultationStatus.CONFIRMED
        )
        booking_mode = (
            TelemedicineBookingMode.PORTAL_REQUESTED
            if is_patient_portal
            else TelemedicineBookingMode.SCHEDULED
        )

        appt = create_telemedicine_appointment(
            patient=locked_pat, doctor=locked_doc, department=dept, service=service,
            start_at=data["start_at"], end_at=data.get("end_at"), booking_source=booking_source,
            actor_user=actor.user, remarks=f"Telemedicine ({data['modality']})", now=now,
        )
        tel_num, _, _ = allocate_sequence_number(
            "TELEMEDICINE_SESSION", default_prefix="TEL", default_padding=6
        )
        consult = TelemedicineConsultation.objects.create(
            consultation_number=tel_num,
            hospital=hospital,
            patient=locked_pat,
            doctor=locked_doc,
            department=dept,
            appointment=appt,
            consent_record=consent,
            provider_config=provider_cfg,
            service=service,
            service_code=resolved_svc_code,
            payer_category=payer_cat,
            booking_mode=booking_mode,
            modality=data["modality"],
            status=tel_status,
            provider_adapter_key=provider_cfg.adapter_key if provider_cfg else "",
            chief_complaint=(data.get("chief_complaint") or "").strip(),
            created_by=actor.user,
            updated_by=actor.user,
        )

        _emit_tel_outbox(
            event_type="tel.consultation.booked.v1",
            aggregate_type="TelemedicineConsultation",
            aggregate_id=consult.id,
            payload={
                "consultation_id": str(consult.id),
                "consultation_number": consult.consultation_number,
                "appointment_id": str(appt.id),
                "patient_id": str(locked_pat.id),
                "doctor_id": str(locked_doc.id),
                "status": consult.status,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="tel.consultation.booked",
            module_code="FR-TEL",
            resource_type="TelemedicineConsultation",
            resource_id=consult.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "consultation_number": consult.consultation_number,
                "patient_id": str(locked_pat.id),
                "status": consult.status,
            },
        )
        if is_patient_portal:
            _try_notify_tel_scoped(
                workspace_slug="reception",
                event_type="tel.booking_requested",
                event_key=f"tel-req-{consult.id}",
                title=f"Teleconsultation Request {consult.consultation_number}",
                message=f"Patient portal teleconsultation request for {dept.name} awaits approval.",
                resource_id=consult.id,
                department_id=dept.id,
                correlation_id=corr_id,
                created_by=actor.user,
                role_codes=("R-01", "R-05"),
            )
        else:
            _notify_tel_doctor_confirmed(
                consultation=consult,
                actor_user=actor.user,
                correlation_id=corr_id,
            )
        transaction.on_commit(
            lambda cid=consult.id, st=consult.status, did=consult.department_id, crid=corr_id, ts=now: _safe_emit_tel_realtime(
                event_type="tel.consultation.updated",
                resource_type="telemedicine_consultation",
                resource_id=cid,
                version=1,
                status_value=st,
                department_id=did,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
        return 201, {"consultation_id": str(consult.id)}

    _, body, replayed = _execute_serialized_idempotent(
        scope="FR-TEL:booking:create",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return _detailed_consult_qs().get(id=body["consultation_id"]), replayed


def approve_telemedicine_booking(request, consultation_id_raw: str) -> TelemedicineConsultation:
    cid = parse_uuid_or_404(consultation_id_raw, "TelemedicineConsultation")
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "booking", PermissionAction.APPROVE)],
        audit_resource_type="TelemedicineConsultation",
        audit_resource_id=cid,
    )
    consult = _get_consult_or_404(actor.hospital, str(cid))
    with transaction.atomic():
        locked = TelemedicineConsultation.objects.select_for_update().get(id=consult.id)
        if locked.status != TelemedicineConsultationStatus.REQUESTED:
            raise NextCareApiError(
                code="INVALID_TELEMEDICINE_STATUS",
                message="Only requested patient teleconsultations require receptionist approval.",
                status_code=409,
            )
        _assert_valid_telemedicine_consent(locked.consent_record, locked.patient_id)
        now = timezone.now()
        transition_telemedicine_appointment(
            consultation=locked, status=AppointmentStatus.CONFIRMED, actor_user=actor.user, now=now
        )
        locked.status = TelemedicineConsultationStatus.CONFIRMED
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="tel.consultation.approved",
            module_code="FR-TEL",
            resource_type="TelemedicineConsultation",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": locked.status, "patient_id": str(locked.patient_id)},
        )
        _notify_tel_doctor_confirmed(
            consultation=locked,
            actor_user=actor.user,
            correlation_id=getattr(request, "request_id", None) or uuid.uuid4(),
        )
    return _get_consult_or_404(actor.hospital, str(consult.id))


def list_telemedicine_consultations_queryset(request):
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "session", PermissionAction.VIEW)],
        audit_resource_type="TelemedicineConsultation",
    )
    qs = _detailed_consult_qs().filter(hospital=actor.hospital)
    if actor.role_code == "R-03":
        # Doctor lists are always restricted to consultations assigned to the
        # authenticated Doctor, including when their effective grant is
        # hospital-scoped. Department or hospital visibility alone must not
        # expose another practitioner's patient schedule.
        qs = qs.filter(doctor__user_id=actor.user.id)
    elif actor.role_code == "R-14":
        qs = qs.filter(patient=actor.portal_patient)
    elif not actor.is_hospital_scoped:
        if actor.department_id is None:
            return qs.none()
        qs = qs.filter(department_id=actor.department_id)
    if status_val := (request.query_params.get("status") or "").strip():
        qs = qs.filter(status=status_val)
    if patient_id := (request.query_params.get("patient_id") or "").strip():
        pat = _resolve_active_tel_patient(request, actor, patient_id)
        qs = qs.filter(patient=pat)
    return qs.order_by("-created_at", "id")


def get_telemedicine_consultation_detail(
    request, consultation_id_raw: str
) -> TelemedicineConsultation:
    cid = parse_uuid_or_404(consultation_id_raw, "TelemedicineConsultation")
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "session", PermissionAction.VIEW)],
        audit_resource_type="TelemedicineConsultation",
        audit_resource_id=cid,
    )
    consult = _get_consult_or_404(actor.hospital, str(cid))
    _assert_consultation_readable(request, actor, consult)
    return consult


# ---------------------------------------------------------------------------
# Live Session Activation, Secure Join Access, Documentation, Rx & Billing
# ---------------------------------------------------------------------------


def start_telemedicine_session(request, consultation_id_raw: str) -> TelemedicineConsultation:
    cid = parse_uuid_or_404(consultation_id_raw, "TelemedicineConsultation")
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "session", PermissionAction.CREATE)],
        audit_resource_type="TelemedicineConsultation",
        audit_resource_id=cid,
    )
    consult = _get_consult_or_404(actor.hospital, str(cid))
    _assert_assigned_practitioner(request, actor, consult)

    with transaction.atomic():
        locked = TelemedicineConsultation.objects.select_for_update().get(id=consult.id)
        if locked.status == TelemedicineConsultationStatus.IN_SESSION:
            return _get_consult_or_404(actor.hospital, str(locked.id))
        if locked.status not in (
            TelemedicineConsultationStatus.CONFIRMED,
            TelemedicineConsultationStatus.READY,
        ):
            raise NextCareApiError(
                code="INVALID_TELEMEDICINE_STATUS",
                message="Only confirmed or ready teleconsultations can be started.",
                status_code=409,
            )

        _assert_valid_telemedicine_consent(locked.consent_record, locked.patient_id)
        provider_cfg = validate_provider_and_regulatory_readiness(
            actor.hospital, locked.provider_config
        )
        svc_code = locked.service_code or (
            locked.doctor.default_service.service_code if locked.doctor.default_service else ""
        )
        if not svc_code:
            raise NextCareApiError(
                code="SERVICE_NOT_CONFIGURED",
                message="Teleconsultation consultation service code is missing.",
                status_code=422,
            )
        _require_billable_payer(locked.payer_category)
        resolve_active_tariff(
            service_code=svc_code, payer_category=locked.payer_category or "SELF_PAY"
        )

        from apps.opd.services import start_telemedicine_encounter

        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()
        appt = transition_telemedicine_appointment(
            consultation=locked, status=AppointmentStatus.IN_CONSULTATION, actor_user=actor.user, now=now
        )
        enc = start_telemedicine_encounter(
            appointment=appt, actor_user=actor.user, reason=locked.chief_complaint, now=now
        )
        adapter = get_video_provider_adapter(provider_cfg)
        prov_res = adapter.provision_session(
            consultation=locked, provider_config=provider_cfg
        )

        locked.encounter = enc
        locked.provider_config = provider_cfg
        locked.provider_adapter_key = prov_res.adapter_key
        locked.external_room_ref = prov_res.external_room_ref
        locked.status = TelemedicineConsultationStatus.IN_SESSION
        if locked.started_at is None:
            locked.started_at = now
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        _emit_tel_outbox(
            event_type="tel.consultation.started.v1",
            aggregate_type="TelemedicineConsultation",
            aggregate_id=locked.id,
            payload={
                "consultation_id": str(locked.id),
                "encounter_id": str(enc.id),
                "patient_id": str(locked.patient_id),
                "provider_adapter_key": locked.provider_adapter_key,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="tel.session.started",
            module_code="FR-TEL",
            resource_type="TelemedicineConsultation",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "encounter_id": str(enc.id),
                "adapter_key": locked.provider_adapter_key,
            },
        )
        transaction.on_commit(
            lambda cid=locked.id, ver=locked.version, did=locked.department_id, crid=corr_id, ts=now: _safe_emit_tel_realtime(
                event_type="tel.session.updated",
                resource_type="telemedicine_consultation",
                resource_id=cid,
                version=ver,
                status_value=TelemedicineConsultationStatus.IN_SESSION,
                department_id=did,
                correlation_id=crid,
                occurred_at=ts,
            )
        )
    return _get_consult_or_404(actor.hospital, str(consult.id))


def issue_participant_join_token(request, consultation_id_raw: str) -> dict[str, Any]:
    cid = parse_uuid_or_404(consultation_id_raw, "TelemedicineConsultation")
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "session", PermissionAction.VIEW)],
        audit_resource_type="TelemedicineConsultation",
        audit_resource_id=cid,
    )
    consult = _get_consult_or_404(actor.hospital, str(cid))

    if actor.role_code == "R-03":
        if consult.doctor.user_id != actor.user.id:
            raise PermissionDenied("Only the assigned practitioner may join this teleconsultation.")
        role_type = TelemedicineParticipantRole.DOCTOR
    elif actor.role_code == "R-14":
        if actor.portal_patient is None or consult.patient_id != actor.portal_patient.id:
            raise PermissionDenied("Patient portal caller does not own this teleconsultation.")
        role_type = TelemedicineParticipantRole.PATIENT
    elif actor.role_code in ("R-04", "R-05") and consult.rural_request_id is not None:
        role_type = TelemedicineParticipantRole.RURAL_COORDINATOR
    else:
        raise PermissionDenied("User is not a permitted live participant for this session.")

    if consult.status not in (
        TelemedicineConsultationStatus.READY,
        TelemedicineConsultationStatus.IN_SESSION,
    ):
        raise NextCareApiError(
            code="SESSION_NOT_ACTIVE",
            message="Participant join access requires an active or ready teleconsultation session.",
            status_code=409,
        )

    _assert_valid_telemedicine_consent(consult.consent_record, consult.patient_id)
    provider_cfg = validate_provider_and_regulatory_readiness(
        actor.hospital, consult.provider_config
    )
    adapter = get_video_provider_adapter(provider_cfg)
    now = timezone.now()
    expires_at = now + timedelta(minutes=15)
    join_info = adapter.issue_participant_join(
        consultation=consult,
        provider_config=provider_cfg,
        role_type=role_type,
        participant_user_id=str(actor.user.id),
        expires_at=expires_at,
    )

    raw_token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(raw_token.encode()).hexdigest()
    TelemedicineParticipantAccess.objects.create(
        consultation=consult,
        user=actor.user,
        role_type=role_type,
        token_digest=digest,
        expires_at=expires_at,
        accessed_at=now,
        access_count=1,
        created_by=actor.user,
    )
    record_audit_event(
        request=request,
        actor_user=actor.user,
        actor_role_code=actor.role_code,
        action="tel.session.join_token_issued",
        module_code="FR-TEL",
        resource_type="TelemedicineConsultation",
        resource_id=consult.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot={"role_type": role_type, "expires_at": expires_at.isoformat()},
    )
    return {
        "consultation_id": consult.id,
        "consultation_number": consult.consultation_number,
        "role_type": role_type,
        "adapter_key": provider_cfg.adapter_key,
        "external_room_ref": consult.external_room_ref,
        "participant_token": raw_token,
        "participant_join_endpoint": join_info.get("participant_join_endpoint"),
        "expires_at": expires_at,
    }


def record_telemedicine_clinical_note(
    request, consultation_id_raw: str, note_data: dict[str, Any]
) -> tuple[int, dict[str, Any]]:
    cid = parse_uuid_or_404(consultation_id_raw, "TelemedicineConsultation")
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "clinical_note", PermissionAction.CREATE)],
        audit_resource_type="TelemedicineConsultation",
        audit_resource_id=cid,
    )
    consult = _get_consult_or_404(actor.hospital, str(cid))
    _assert_assigned_practitioner(request, actor, consult)
    if consult.status != TelemedicineConsultationStatus.IN_SESSION or consult.encounter_id is None:
        raise NextCareApiError(
            code="SESSION_NOT_IN_PROGRESS",
            message="Clinical notes require an active started teleconsultation encounter.",
            status_code=409,
        )
    _assert_valid_telemedicine_consent(consult.consent_record, consult.patient_id)
    payload = {**note_data, "patient_id": consult.patient_id}
    return create_encounter_clinical_note(
        request,
        str(consult.encounter_id),
        payload,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
    )


def create_telemedicine_prescription(
    request, consultation_id_raw: str, rx_data: dict[str, Any]
) -> tuple[int, dict[str, Any]]:
    cid = parse_uuid_or_404(consultation_id_raw, "TelemedicineConsultation")
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "prescription", PermissionAction.CREATE)],
        audit_resource_type="TelemedicineConsultation",
        audit_resource_id=cid,
    )
    consult = _get_consult_or_404(actor.hospital, str(cid))
    _assert_assigned_practitioner(request, actor, consult)
    if (
        consult.status
        not in (TelemedicineConsultationStatus.IN_SESSION, TelemedicineConsultationStatus.COMPLETED)
        or consult.encounter_id is None
    ):
        raise NextCareApiError(
            code="SESSION_NOT_ACTIVE",
            message="Prescriptions require a started teleconsultation encounter.",
            status_code=409,
        )
    _assert_valid_telemedicine_consent(consult.consent_record, consult.patient_id)
    payload = {
        **rx_data,
        "encounter_id": consult.encounter_id,
        "patient_id": consult.patient_id,
        "department_id": consult.department_id,
    }
    res = create_prescription(
        request,
        payload,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
    )
    return res.status_code, res.payload


def complete_telemedicine_session(
    request, consultation_id_raw: str, data: dict[str, Any]
) -> TelemedicineConsultation:
    cid = parse_uuid_or_404(consultation_id_raw, "TelemedicineConsultation")
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "session", PermissionAction.CREATE)],
        audit_resource_type="TelemedicineConsultation",
        audit_resource_id=cid,
    )
    consult = _get_consult_or_404(actor.hospital, str(cid))
    _assert_assigned_practitioner(request, actor, consult)

    payload_for_hash = {
        "consultation_id": str(consult.id),
        "clinical_summary": (data.get("clinical_summary") or "").strip(),
        "follow_up_date": (
            data["follow_up_date"].isoformat() if data.get("follow_up_date") else None
        ),
        "issue_billing_charge": bool(data.get("issue_billing_charge", True)),
    }

    def _work() -> tuple[int, dict[str, Any]]:
        locked = TelemedicineConsultation.objects.select_for_update().get(id=consult.id)
        if locked.status != TelemedicineConsultationStatus.IN_SESSION or locked.encounter_id is None:
            raise NextCareApiError(
                code="INVALID_TELEMEDICINE_STATUS",
                message="Only active IN_SESSION teleconsultations can be completed.",
                status_code=409,
            )
        _assert_valid_telemedicine_consent(locked.consent_record, locked.patient_id)
        now = timezone.now()
        corr_id = getattr(request, "request_id", None) or uuid.uuid4()

        from apps.opd.services import complete_telemedicine_encounter

        appt = transition_telemedicine_appointment(
            consultation=locked, status=AppointmentStatus.COMPLETED, actor_user=actor.user, now=now
        )
        enc = complete_telemedicine_encounter(
            appointment=appt, encounter_id=locked.encounter_id, now=now
        )

        finalize_encounter_draft_notes(
            encounter=enc,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            now=now,
            request=request,
            correlation_id=corr_id,
        )

        if data.get("follow_up_date") is not None:
            OpdFollowUpPlan.objects.get_or_create(
                encounter=enc,
                defaults={
                    "patient_id": locked.patient_id,
                    "doctor_id": locked.doctor_id,
                    "department_id": locked.department_id,
                    "follow_up_date": data["follow_up_date"],
                    "follow_up_department_id": locked.department_id,
                    "instructions": data["follow_up_instructions"].strip(),
                    "warning_signs": (data.get("follow_up_warning_signs") or "").strip(),
                    "status": FollowUpPlanStatus.SCHEDULED,
                    "created_by": actor.user,
                    "updated_by": actor.user,
                },
            )

        if data.get("issue_billing_charge", True):
            if TelemedicineChargeTrace.objects.filter(
                consultation=locked, is_reversed=False
            ).exists():
                raise NextCareApiError(
                    code="DUPLICATE_TELEMEDICINE_CHARGE",
                    message="Teleconsultation charge was already emitted for this consultation.",
                    status_code=409,
                )
            svc = locked.service or (
                locked.doctor.default_service
                or ServiceCatalog.objects.filter(
                    service_code=locked.service_code, is_active=True
                ).first()
            )
            if svc is None:
                raise NextCareApiError(
                    code="SERVICE_NOT_CONFIGURED",
                    message="Teleconsultation ServiceCatalog entry is missing for billing.",
                    status_code=422,
                )
            _require_billable_payer(locked.payer_category)
            tariff = resolve_active_tariff(
                service_code=svc.service_code,
                payer_category=locked.payer_category or "SELF_PAY",
                at=now,
            )
            evt_id = uuid.uuid4()
            charge_payload = {
                "event_id": str(evt_id),
                "source_module": "FR-TEL",
                "source_record_id": str(locked.id),
                "charge_key": "tel-consult",
                "patient_id": str(locked.patient_id),
                "encounter_id": str(enc.id),
                "admission_id": None,
                "service_code": svc.service_code,
                "description": f"Teleconsultation {locked.consultation_number} ({svc.name})"[:240],
                "quantity": "1.000",
                "unit_price": None,
                "discount_amount": "0.00",
                "tax_code": (svc.tax_code or "").strip() or None,
                "performed_at": now.isoformat(),
                "ordered_by_user_id": str(actor.user.id),
                "approved_by_user_id": None,
                "idempotency_key": f"tel-cons-{locked.id}",
                "correlation_id": str(corr_id),
            }
            validate_charge_requested_payload(charge_payload)
            try:
                with transaction.atomic():
                    TelemedicineChargeTrace.objects.create(
                        consultation=locked,
                        hospital=actor.hospital,
                        patient_id=locked.patient_id,
                        encounter=enc,
                        service=svc,
                        service_code=svc.service_code,
                        tariff=tariff,
                        charge_key="tel-consult",
                        outbox_event_id=evt_id,
                        amount_snapshot=Decimal(tariff.unit_price),
                        created_by=actor.user,
                    )
            except IntegrityError as exc:
                if _is_constraint(exc, "uq_tel_active_charge_per_consult"):
                    raise NextCareApiError(
                        code="DUPLICATE_TELEMEDICINE_CHARGE",
                        message="Teleconsultation charge was already emitted.",
                        status_code=409,
                    ) from exc
                raise

            outbox_chg = IntegrationOutbox.objects.create(
                event_id=evt_id,
                event_type="billing.charge_requested.v1",
                schema_version=1,
                aggregate_type="TelemedicineConsultation",
                aggregate_id=locked.id,
                payload=charge_payload,
                occurred_at=now,
                available_at=now,
                correlation_id=corr_id,
            )
            transaction.on_commit(lambda oid=outbox_chg.id: schedule_outbox_dispatch(oid))

        if locked.rural_request_id is not None:
            from apps.rural_healthcare.services import (
                complete_assisted_telemedicine_request,
            )

            complete_assisted_telemedicine_request(locked)

        locked.status = TelemedicineConsultationStatus.COMPLETED
        if data.get("clinical_summary"):
            locked.clinical_summary = data["clinical_summary"].strip()
        locked.ended_at = now
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        # Revoke active session tokens on completion
        TelemedicineParticipantAccess.objects.filter(
            consultation_id=locked.id, revoked_at__isnull=True
        ).update(revoked_at=now)

        _emit_tel_outbox(
            event_type="tel.consultation.completed.v1",
            aggregate_type="TelemedicineConsultation",
            aggregate_id=locked.id,
            payload={
                "consultation_id": str(locked.id),
                "encounter_id": str(enc.id),
                "patient_id": str(locked.patient_id),
                "status": locked.status,
            },
            correlation_id=corr_id,
            occurred_at=now,
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="tel.session.completed",
            module_code="FR-TEL",
            resource_type="TelemedicineConsultation",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "encounter_id": str(enc.id),
                "status": locked.status,
            },
        )
        _try_notify_tel_scoped(
            workspace_slug="billing",
            event_type="tel.session_completed",
            event_key=f"tel-done-{locked.id}",
            title=f"Teleconsultation Completed {locked.consultation_number}",
            message="Teleconsultation completed; charge ready if configured.",
            resource_id=locked.id,
            department_id=locked.department_id,
            correlation_id=corr_id,
            created_by=actor.user,
            role_codes=("R-01", "R-10"),
        )
        return 200, {"consultation_id": str(locked.id)}

    _, body, _ = _execute_serialized_idempotent(
        scope=f"FR-TEL:session:complete:{consult.id}",
        actor=actor,
        raw_idempotency_key=request.headers.get("Idempotency-Key"),
        payload=payload_for_hash,
        work_fn=_work,
    )
    return _get_consult_or_404(actor.hospital, body["consultation_id"])


def cancel_telemedicine_session(
    request, consultation_id_raw: str, data: dict[str, Any]
) -> TelemedicineConsultation:
    cid = parse_uuid_or_404(consultation_id_raw, "TelemedicineConsultation")
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "booking", PermissionAction.UPDATE)],
        audit_resource_type="TelemedicineConsultation",
        audit_resource_id=cid,
    )
    consult = _get_consult_or_404(actor.hospital, str(cid))
    _assert_consultation_readable(request, actor, consult)

    with transaction.atomic():
        locked = TelemedicineConsultation.objects.select_for_update().get(id=consult.id)
        if locked.status not in (
            TelemedicineConsultationStatus.REQUESTED,
            TelemedicineConsultationStatus.CONFIRMED,
            TelemedicineConsultationStatus.READY,
        ):
            raise NextCareApiError(
                code="INVALID_TELEMEDICINE_STATUS",
                message="Completed or already live sessions cannot be cancelled via booking cancel.",
                status_code=409,
            )
        now = timezone.now()
        reason = data["reason"].strip()
        transition_telemedicine_appointment(
            consultation=locked, status=AppointmentStatus.CANCELLED,
            actor_user=actor.user, now=now, reason=reason,
        )

        locked.status = TelemedicineConsultationStatus.CANCELLED
        locked.cancellation_reason = reason
        locked.version += 1
        locked.updated_by = actor.user
        locked.save()

        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="tel.consultation.cancelled",
            module_code="FR-TEL",
            resource_type="TelemedicineConsultation",
            resource_id=locked.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={"status": locked.status},
        )
    return _get_consult_or_404(actor.hospital, str(consult.id))


def schedule_telemedicine_follow_up(
    request, consultation_id_raw: str, data: dict[str, Any]
) -> OpdFollowUpPlan:
    cid = parse_uuid_or_404(consultation_id_raw, "TelemedicineConsultation")
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "follow_up", PermissionAction.CREATE)],
        audit_resource_type="TelemedicineConsultation",
        audit_resource_id=cid,
    )
    consult = _get_consult_or_404(actor.hospital, str(cid))
    _assert_assigned_practitioner(request, actor, consult)
    if consult.encounter_id is None:
        raise NextCareApiError(
            code="ENCOUNTER_REQUIRED_FOR_FOLLOWUP",
            message="Follow-up plans require an active or completed teleconsultation encounter.",
            status_code=409,
        )

    with transaction.atomic():
        plan, _ = OpdFollowUpPlan.objects.get_or_create(
            encounter_id=consult.encounter_id,
            defaults={
                "patient_id": consult.patient_id,
                "doctor_id": consult.doctor_id,
                "department_id": consult.department_id,
                "follow_up_date": data["follow_up_date"],
                "follow_up_department_id": consult.department_id,
                "instructions": data["instructions"].strip(),
                "warning_signs": (data.get("warning_signs") or "").strip(),
                "status": FollowUpPlanStatus.SCHEDULED,
                "created_by": actor.user,
                "updated_by": actor.user,
            },
        )
        record_audit_event(
            request=request,
            actor_user=actor.user,
            actor_role_code=actor.role_code,
            action="tel.followup.scheduled",
            module_code="FR-TEL",
            resource_type="OpdFollowUpPlan",
            resource_id=plan.id,
            outcome=AuditOutcome.SUCCESS,
            after_snapshot={
                "patient_id": str(plan.patient_id),
                "follow_up_date": plan.follow_up_date.isoformat(),
            },
        )
    return plan


def list_patient_telemedicine_history(request):
    actor = resolve_tel_actor_context(
        request,
        required_permissions=[("FR-TEL", "session", PermissionAction.VIEW)],
        audit_resource_type="TelemedicineConsultation",
        portal_scope="records",
    )
    qs = _detailed_consult_qs().filter(hospital=actor.hospital)
    if actor.role_code == "R-14":
        qs = qs.filter(patient=actor.portal_patient)
    else:
        pat_raw = (request.query_params.get("patient_id") or "").strip()
        if not pat_raw:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message="patient_id query parameter is required for staff history lookup.",
                status_code=400,
            )
        patient = _resolve_active_tel_patient(request, actor, pat_raw)
        qs = qs.filter(patient=patient)
        if not actor.is_hospital_scoped:
            if actor.department_id is None:
                return qs.none()
            qs = qs.filter(department_id=actor.department_id)
    return qs.order_by("-created_at", "id")
