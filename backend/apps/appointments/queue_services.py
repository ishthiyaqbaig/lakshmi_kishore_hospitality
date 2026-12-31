import logging
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.apps import apps as django_apps
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date
from redis.exceptions import RedisError
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import Department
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
from apps.common.queries import parse_ordering_param
from apps.common.realtime import (
    RealtimePayloadError,
    emit_workspace_event,
    get_approved_counters_for_department,
    is_valid_counter_label,
)
from apps.iam.models import AccountState, PermissionAction
from apps.integration.models import IntegrationOutbox
from apps.opd.models import Encounter
from apps.opd.services import (
    QUEUE_CLINICAL_PERMISSIONS,
    authorize_doctor_encounter_access,
    complete_encounter_from_queue,
    create_walkin_encounter_for_token,
    ensure_encounter,
    resolve_active_r03_doctor_context,
    start_encounter_from_queue,
)
from apps.patients.models import IdentityStatus, Patient

from .models import (
    ACTIVE_QUEUE_TOKEN_STATUSES,
    Appointment,
    AppointmentStatus,
    DoctorProfile,
    QueueSequence,
    QueueToken,
    QueueTokenStatus,
    VisitType,
)
from .queue_serializers import EncounterSummarySerializer, QueueTokenSerializer
from .serializers import AppointmentDetailSerializer
from .services import (
    IST_ZONE,
    _appointment_detail_queryset,
    _caller_role_and_dept,
    _enforce_r03_department_scope,
    _enforce_reception_hospital_scope,
    _parse_uuid_or_404,
    _run_with_pg_retry,
)

logger = logging.getLogger("nextcare.queue")

QUEUE_ALLOWED_ORDERINGS = (
    "priority",
    "sequence_number",
    "-created_at",
    "created_at",
)

DISPLAY_ALLOWED_STATUSES = (
    QueueTokenStatus.WAITING,
    QueueTokenStatus.CALLED,
    QueueTokenStatus.RECALLED,
    QueueTokenStatus.IN_SERVICE,
    QueueTokenStatus.SKIPPED,
)


@dataclass(frozen=True)
class QueueActionResult:
    status_code: int
    payload: dict[str, Any]


def _queue_token_queryset():
    return QueueToken.objects.select_related(
        "department",
        "doctor",
        "doctor__user",
        "patient",
        "appointment",
        "encounter",
    )


def _format_display_token(department_code: str, seq_value: int) -> str:
    sanitized = re.sub(r"[^A-Z0-9-]+", "-", (department_code or "OPD").upper()).strip("-")
    prefix = sanitized[:10] or "OPD"
    return f"Q-{prefix}-{seq_value:03d}"


def _resolve_allowlisted_counter_label(
    raw_counter_label: str | None,
    *,
    department: Department,
    doctor: DoctorProfile | None = None,
) -> str:
    """Validate optional client counter_label against department allow-list without echo."""
    approved = get_approved_counters_for_department(str(department.id))

    if raw_counter_label is not None and raw_counter_label != "":
        if not is_valid_counter_label(raw_counter_label) or raw_counter_label not in approved:
            # Never echo rejected client-supplied counter strings back in API/WS/logs.
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message="Counter label is not in the approved room/counter allow-list for this department.",
                status_code=400,
                field_errors={
                    "counter_label": [
                        "Must match an approved configured counter label for this department."
                    ]
                },
            )
        return raw_counter_label

    if (
        doctor is not None
        and doctor.consultation_room_label
        and is_valid_counter_label(doctor.consultation_room_label)
        and doctor.consultation_room_label in approved
    ):
        return doctor.consultation_room_label

    return ""


def _build_ws_envelope(
    *,
    event_type: str,
    resource_type: str,
    resource_id: uuid.UUID,
    version: int,
    occurred_at: datetime,
    correlation_id: uuid.UUID,
    department_id: uuid.UUID,
    status_value: str,
    display_token: str | None = None,
    counter_label: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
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
    if display_token:
        payload["display_token"] = display_token
    if counter_label:
        approved = get_approved_counters_for_department(str(department_id))
        if counter_label in approved and is_valid_counter_label(counter_label):
            payload["counter_label"] = counter_label
    return payload


def _safe_emit_realtime_events(envelopes: list[dict[str, Any]]) -> None:
    for payload in envelopes:
        for group_name in ("workspace_reception", "workspace_doctor"):
            try:
                emit_workspace_event(group_name, payload)
            except RealtimePayloadError:
                raise
            except (OSError, ConnectionError, TimeoutError, RedisError) as exc:
                logger.warning(
                    "queue_ws_emit_skipped group=%s reason=%s",
                    group_name,
                    exc.__class__.__name__,
                )


def _record_outbox_event(
    *,
    payload: dict[str, Any],
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    occurred_at: datetime,
) -> None:
    IntegrationOutbox.objects.create(
        event_id=uuid.UUID(payload["event_id"]),
        event_type=payload["event_type"],
        schema_version=payload["schema_version"],
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
        occurred_at=occurred_at,
        available_at=occurred_at,
        correlation_id=uuid.UUID(payload["correlation_id"]),
    )


def _notify_queue_in_app(
    *,
    token: QueueToken,
    event_type: str,
    event_key_prefix: str,
    title: str,
    message: str,
    priority: str,
    correlation_id: uuid.UUID | None,
    created_by,
) -> None:
    if not django_apps.is_installed("apps.notifications"):
        return
    from apps.notifications.services import (
        try_notify_scoped_recipients,
        try_notify_users,
    )

    if event_type in ("que.checked_in", "que.called", "que.recalled", "que.cancelled"):
        from apps.notifications.services import notify_patient_event
        state = {"que.checked_in": "checked in", "que.called": "called",
                 "que.recalled": "called again", "que.cancelled": "cancelled"}[event_type]
        notify_patient_event(patient_id=token.patient_id, hospital_id=token.department.hospital_id,
            department_id=token.department_id, event_type=event_type,
            event_key=f"{event_key_prefix}-patient-{token.id}-v{token.version}",
            title="Your queue token was " + state, message="Token " + token.token_number + " was " + state + ".",
            resource_type="queue_token", resource_id=token.id, module_code="FR-QUE",
            action_path="/portal/patient", correlation_id=correlation_id, created_by=created_by)
    if token.doctor_id and getattr(token.doctor, "user", None) is not None:
        try_notify_users(
            recipient_users=[token.doctor.user],
            event_type=event_type,
            event_key=f"{event_key_prefix}-doc-{token.id}-v{token.version}",
            title=title,
            message=message,
            resource_type="queue_token",
            resource_id=token.id,
            module_code="FR-QUE",
            workspace_slug="doctor",
            department_id=token.department_id,
            priority=priority,
            action_path="/portal/doctor",
            correlation_id=correlation_id,
            created_by=created_by,
        )
    try_notify_scoped_recipients(
        workspace_slug="reception",
        required_permission=("FR-QUE", "queue_token", PermissionAction.VIEW),
        event_type=event_type,
        event_key=f"{event_key_prefix}-rec-{token.id}-v{token.version}",
        title=title,
        message=message,
        resource_type="queue_token",
        resource_id=token.id,
        module_code="FR-QUE",
        priority=priority,
        action_path="/portal/reception",
        correlation_id=correlation_id,
        created_by=created_by,
    )


def allocate_queue_token(
    *,
    department: Department,
    patient: Patient,
    doctor: DoctorProfile | None = None,
    appointment: Appointment | None = None,
    encounter=None,
    priority: int = 3,
    counter_label: str = "",
    created_by=None,
    queue_date=None,
) -> QueueToken:
    """Atomically allocate daily IST sequence & create QueueToken inside caller's tx."""
    ist_date = queue_date or timezone.now().astimezone(IST_ZONE).date()

    seq = (
        QueueSequence.objects.select_for_update()
        .filter(department=department, queue_date=ist_date)
        .first()
    )
    if seq is None:
        try:
            with transaction.atomic():
                QueueSequence.objects.create(
                    department=department,
                    queue_date=ist_date,
                    current_value=0,
                )
        except IntegrityError:
            pass
        seq = QueueSequence.objects.select_for_update().get(
            department=department, queue_date=ist_date
        )

    next_val = seq.current_value + 1
    seq.current_value = next_val
    seq.save(update_fields=["current_value", "updated_at"])

    token_number = _format_display_token(department.code, next_val)
    try:
        with transaction.atomic():
            return QueueToken.objects.create(
                token_number=token_number,
                sequence_number=next_val,
                queue_date=ist_date,
                department=department,
                doctor=doctor,
                patient=patient,
                appointment=appointment,
                encounter=encounter,
                priority=priority,
                counter_label=counter_label,
                status=QueueTokenStatus.WAITING,
                created_by=created_by,
            )
    except IntegrityError as exc:
        if "uq_queue_token_active_appointment" in str(exc):
            raise NextCareApiError(
                code="QUEUE_DUPLICATE_ACTIVE_TOKEN",
                message="Appointment already has an active queue token.",
                status_code=409,
            ) from exc
        raise


def check_in_appointment(
    request,
    appointment_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> QueueActionResult:
    """Atomic check-in: lock Appointment -> ensure_encounter -> allocate QueueToken."""
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    appt_uuid = _parse_uuid_or_404(appointment_id_raw, "Appointment")
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)

    raw_counter = validated_data.get("counter_label", "")
    raw_priority = validated_data.get("priority")
    hash_payload: dict[str, Any] = {
        "appointment_id": str(appt_uuid),
        "counter_label": raw_counter,
    }
    if raw_priority is not None:
        hash_payload["priority"] = raw_priority
    request_sha256 = compute_request_sha256(hash_payload)
    lease = acquire_idempotency_lease(
        scope=f"FR-APT:check_in:{appt_uuid}",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return QueueActionResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()
    corr_id = getattr(request, "request_id", None) or uuid.uuid4()

    def _attempt_check_in() -> dict[str, Any]:
        with transaction.atomic():
            appt = (
                Appointment.objects.select_for_update(of=("self",))
                .select_related("patient", "doctor", "doctor__user", "department")
                .filter(id=appt_uuid)
                .first()
            )
            if appt is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Appointment was not found.",
                    status_code=404,
                )

            _enforce_reception_hospital_scope(
                request, hospital_id=appt.department.hospital_id
            )

            DoctorProfile.objects.select_for_update(of=("self",)).get(id=appt.doctor_id)

            if appt.status != AppointmentStatus.CONFIRMED:
                raise NextCareApiError(
                    code="APPOINTMENT_INVALID_TRANSITION",
                    message=(
                        f"Appointment with status '{appt.status}' cannot be checked in; "
                        "receptionist confirmation is required first."
                    ),
                    status_code=409,
                )

            if (
                QueueToken.objects.filter(
                    appointment=appt, status__in=ACTIVE_QUEUE_TOKEN_STATUSES
                ).exists()
            ):
                raise NextCareApiError(
                    code="QUEUE_DUPLICATE_ACTIVE_TOKEN",
                    message="Appointment already has an active queue token.",
                    status_code=409,
                )

            counter_label = _resolve_allowlisted_counter_label(
                raw_counter if raw_counter else None,
                department=appt.department,
                doctor=appt.doctor,
            )

            # B3 Contract: atomically create or reuse canonical Encounter
            encounter = ensure_encounter(appt.id, actor_user=actor_user)

            # Allocate unique IST QueueToken inside the exact same transaction
            resolved_priority = (
                raw_priority
                if raw_priority is not None
                else (2 if appt.visit_type == "urgent" else 3)
            )
            token = allocate_queue_token(
                department=appt.department,
                patient=appt.patient,
                doctor=appt.doctor,
                appointment=appt,
                encounter=encounter,
                priority=resolved_priority,
                counter_label=counter_label,
                created_by=actor_user,
            )

            before_status = appt.status
            appt.status = AppointmentStatus.CHECKED_IN
            appt.version += 1
            appt.save(update_fields=["status", "version", "updated_at"])

            appt = _appointment_detail_queryset().get(id=appt.id)
            token = _queue_token_queryset().get(id=token.id)

            response_payload = {
                "appointment_id": str(appt.id),
                "encounter_id": str(encounter.id),
                "token_id": str(token.id),
                "display_token": token.display_token,
                "appointment": AppointmentDetailSerializer(appt).data,
                "encounter": EncounterSummarySerializer(encounter).data,
                "queue_token": QueueTokenSerializer(token).data,
            }

            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action="appointment.checked_in",
                module_code="FR-APT",
                resource_type="Appointment",
                resource_id=appt.id,
                outcome=AuditOutcome.SUCCESS,
                before_snapshot={"status": before_status},
                after_snapshot={
                    "status": appt.status,
                    "encounter_id": str(encounter.id),
                    "token_id": str(token.id),
                    "display_token": token.display_token,
                },
            )
            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action="queue.token.created",
                module_code="FR-QUE",
                resource_type="QueueToken",
                resource_id=token.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "display_token": token.display_token,
                    "department_id": str(token.department_id),
                    "appointment_id": str(appt.id),
                    "encounter_id": str(encounter.id),
                    "status": token.status,
                },
            )

            appt_ws = _build_ws_envelope(
                event_type="appointment.status_changed",
                resource_type="appointment",
                resource_id=appt.id,
                version=appt.version,
                occurred_at=now,
                correlation_id=corr_id,
                department_id=appt.department_id,
                status_value=appt.status,
            )
            token_ws = _build_ws_envelope(
                event_type="queue.token.created",
                resource_type="queue_token",
                resource_id=token.id,
                version=token.version,
                occurred_at=now,
                correlation_id=corr_id,
                department_id=token.department_id,
                status_value=token.status,
                display_token=token.display_token,
                counter_label=token.counter_label or None,
            )
            _record_outbox_event(
                payload=appt_ws,
                aggregate_type="Appointment",
                aggregate_id=appt.id,
                occurred_at=now,
            )
            _record_outbox_event(
                payload=token_ws,
                aggregate_type="QueueToken",
                aggregate_id=token.id,
                occurred_at=now,
            )
            transaction.on_commit(lambda evs=[appt_ws, token_ws]: _safe_emit_realtime_events(evs))
            _notify_queue_in_app(
                token=token,
                event_type="que.checked_in",
                event_key_prefix="que-checkin",
                title=f"Token {token.display_token} checked in",
                message=f"Patient checked in for {token.department.name}.",
                priority="normal",
                correlation_id=corr_id,
                created_by=actor_user,
            )

            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=response_payload,
            )
            return response_payload

    try:
        payload = _run_with_pg_retry(_attempt_check_in)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return QueueActionResult(status_code=200, payload=payload)


def create_queue_token_record(
    request, validated_data: dict[str, Any], *, raw_idempotency_key: str | None
) -> QueueActionResult:
    """Issue a walk-in or linked queue token (`POST /api/v1/queue/tokens/`)."""
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)

    raw_counter = validated_data.get("counter_label", "")
    raw_priority = validated_data.get("priority")
    # Validate allowlisted counter before committing/replaying bad payloads
    dept_preview = Department.objects.filter(
        id=validated_data["department_id"], is_active=True
    ).first()
    if dept_preview is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Department was not found or is inactive.",
            status_code=404,
        )
    if raw_counter != "":
        _resolve_allowlisted_counter_label(raw_counter, department=dept_preview)

    request_sha256 = compute_request_sha256(
        {
            "patient_id": str(validated_data["patient_id"]),
            "department_id": str(validated_data["department_id"]),
            "doctor_id": (
                str(validated_data["doctor_id"])
                if validated_data.get("doctor_id")
                else None
            ),
            "appointment_id": (
                str(validated_data["appointment_id"])
                if validated_data.get("appointment_id")
                else None
            ),
            "priority": raw_priority if raw_priority is not None else 3,
            "counter_label": raw_counter,
        }
    )
    lease = acquire_idempotency_lease(
        scope="FR-QUE:create_token",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return QueueActionResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()
    corr_id = getattr(request, "request_id", None) or uuid.uuid4()

    def _attempt_create() -> dict[str, Any]:
        with transaction.atomic():
            patient = Patient.objects.filter(id=validated_data["patient_id"]).first()
            if patient is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Patient was not found.",
                    status_code=404,
                )
            if patient.identity_status == IdentityStatus.MERGED:
                raise NextCareApiError(
                    code="PATIENT_IDENTITY_MERGED",
                    message="Merged patient identity cannot be issued a queue token.",
                    status_code=409,
                )

            department = Department.objects.filter(
                id=validated_data["department_id"], is_active=True
            ).first()
            if department is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Department was not found.",
                    status_code=404,
                )

            doctor: DoctorProfile | None = None
            if validated_data.get("doctor_id"):
                doctor = (
                    DoctorProfile.objects.select_related("department")
                    .filter(id=validated_data["doctor_id"])
                    .first()
                )
                if doctor is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Doctor profile was not found.",
                        status_code=404,
                    )
                if doctor.department_id != department.id:
                    raise NextCareApiError(
                        code="VALIDATION_ERROR",
                        message="Doctor does not belong to selected department.",
                        status_code=400,
                    )

            appointment: Appointment | None = None
            encounter = None
            if validated_data.get("appointment_id"):
                appointment = (
                    Appointment.objects.select_for_update(of=("self",))
                    .filter(id=validated_data["appointment_id"])
                    .first()
                )
                if appointment is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Appointment was not found.",
                        status_code=404,
                    )
                if (
                    appointment.patient_id != patient.id
                    or appointment.department_id != department.id
                ):
                    raise NextCareApiError(
                        code="VALIDATION_ERROR",
                        message="Appointment patient/department does not match token request.",
                        status_code=400,
                    )
                if appointment.status != AppointmentStatus.CONFIRMED:
                    raise NextCareApiError(
                        code="APPOINTMENT_INVALID_TRANSITION",
                        message=(
                            f"Appointment with status '{appointment.status}' cannot be queued; "
                            "receptionist confirmation is required first."
                        ),
                        status_code=409,
                    )
                if QueueToken.objects.filter(
                    appointment=appointment, status__in=ACTIVE_QUEUE_TOKEN_STATUSES
                ).exists():
                    raise NextCareApiError(
                        code="QUEUE_DUPLICATE_ACTIVE_TOKEN",
                        message="Appointment already has an active queue token.",
                        status_code=409,
                    )
                encounter = ensure_encounter(appointment.id, actor_user=actor_user)
                appointment.status = AppointmentStatus.CHECKED_IN
                appointment.version += 1
                appointment.save(update_fields=["status", "version", "updated_at"])

            counter_label = _resolve_allowlisted_counter_label(
                raw_counter if raw_counter else None,
                department=department,
                doctor=doctor,
            )

            resolved_priority = (
                raw_priority
                if raw_priority is not None
                else (
                    2
                    if appointment is not None and appointment.visit_type == VisitType.URGENT
                    else 3
                )
            )
            token = allocate_queue_token(
                department=department,
                patient=patient,
                doctor=doctor,
                appointment=appointment,
                encounter=encounter,
                priority=resolved_priority,
                counter_label=counter_label,
                created_by=actor_user,
            )
            token = _queue_token_queryset().get(id=token.id)
            detail = QueueTokenSerializer(token).data

            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action="queue.token.created",
                module_code="FR-QUE",
                resource_type="QueueToken",
                resource_id=token.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "display_token": token.display_token,
                    "department_id": str(token.department_id),
                    "patient_id": str(token.patient_id),
                    "status": token.status,
                },
            )
            ws_payload = _build_ws_envelope(
                event_type="queue.token.created",
                resource_type="queue_token",
                resource_id=token.id,
                version=token.version,
                occurred_at=now,
                correlation_id=corr_id,
                department_id=token.department_id,
                status_value=token.status,
                display_token=token.display_token,
                counter_label=token.counter_label or None,
            )
            _record_outbox_event(
                payload=ws_payload,
                aggregate_type="QueueToken",
                aggregate_id=token.id,
                occurred_at=now,
            )
            transaction.on_commit(lambda ev=[ws_payload]: _safe_emit_realtime_events(ev))
            _notify_queue_in_app(
                token=token,
                event_type="que.checked_in",
                event_key_prefix="que-checkin",
                title=f"Token {token.display_token} checked in",
                message=f"Patient checked in for {token.department.name}.",
                priority="normal",
                correlation_id=corr_id,
                created_by=actor_user,
            )
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=detail,
            )
            return detail

    try:
        detail = _run_with_pg_retry(_attempt_create)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return QueueActionResult(status_code=201, payload=detail)


def _enforce_r03_queue_token_scope(
    request,
    *,
    token: QueueToken,
    required_permissions: tuple[tuple[str, str, str], ...],
    record_denial_audit: bool = True,
    denial_sink: dict[str, Any] | None = None,
) -> None:
    """Enforce strict assigned-doctor + active departmental Doctor grant on QueueToken."""
    role_code, _ = _caller_role_and_dept(request)
    if role_code != "R-03":
        return

    doctor_ctx = resolve_active_r03_doctor_context(
        request=request,
        required_permissions=required_permissions,
        target_department_id=token.department_id,
        target_resource_id=token.id,
        audit_module_code="FR-QUE",
        audit_resource_type="QueueToken",
        record_denial_audit=record_denial_audit,
        denial_sink=denial_sink,
    )

    if token.doctor_id is None or token.doctor_id != doctor_ctx.doctor_profile.id:
        reason = (
            "unassigned_queue_token_denied"
            if token.doctor_id is None
            else f"not_assigned_queue_doctor:{token.id}"
        )
        msg = (
            "Unassigned queue token cannot be operated by a clinician directly."
            if token.doctor_id is None
            else "Only the assigned doctor may access or transition this queue token."
        )
        payload = {
            "request": request,
            "actor_user": request.user,
            "actor_role_code": "R-03",
            "action": "auth.permission_denied",
            "module_code": "FR-QUE",
            "resource_type": "QueueToken",
            "resource_id": token.id,
            "outcome": AuditOutcome.DENIED,
            "reason": reason,
        }
        if denial_sink is not None:
            denial_sink.clear()
            denial_sink.update(payload)
        elif record_denial_audit:
            record_audit_event(**payload)
        raise PermissionDenied(msg)

    if token.encounter_id is not None:
        authorize_doctor_encounter_access(
            token.encounter,
            request=request,
            doctor_ctx=doctor_ctx,
            required_permissions=required_permissions,
            audit_module_code="FR-QUE",
            record_denial_audit=record_denial_audit,
            denial_sink=denial_sink,
        )


def _enforce_r03_operational_queue_department_scope(
    request,
    *,
    target_department_id: uuid.UUID,
    token_id: uuid.UUID,
    denial_sink: dict[str, Any],
) -> None:
    """Enforce R-03 department-only scope on operational call/recall/skip transitions."""
    role_code, grant_dept_id = _caller_role_and_dept(request)
    if role_code != "R-03":
        return
    if grant_dept_id is None or grant_dept_id != target_department_id:
        denial_sink.clear()
        denial_sink.update(
            {
                "request": request,
                "actor_user": request.user,
                "actor_role_code": role_code,
                "action": "auth.permission_denied",
                "module_code": "FR-QUE",
                "resource_type": "QueueToken",
                "resource_id": token_id,
                "outcome": AuditOutcome.DENIED,
                "reason": f"cross_department_access:{target_department_id}",
            }
        )
        raise PermissionDenied("Cross-department queue access is not permitted.")


def list_queue_tokens_queryset(request):
    queryset = _queue_token_queryset()
    role_code, grant_dept_id = _caller_role_and_dept(request)
    if role_code == "R-03":
        queryset = queryset.filter(department_id=grant_dept_id)

    dept_raw = (request.query_params.get("department_id") or "").strip()
    if dept_raw:
        dept_uuid = _parse_uuid_or_404(dept_raw, "Department")
        _enforce_r03_department_scope(
            request, target_department_id=dept_uuid, resource_type="QueueToken"
        )
        queryset = queryset.filter(department_id=dept_uuid)

    doc_raw = (request.query_params.get("doctor_id") or "").strip()
    if doc_raw:
        queryset = queryset.filter(doctor_id=_parse_uuid_or_404(doc_raw, "Doctor"))

    pat_raw = (request.query_params.get("patient_id") or "").strip()
    if pat_raw:
        queryset = queryset.filter(patient_id=_parse_uuid_or_404(pat_raw, "Patient"))

    date_raw = (request.query_params.get("queue_date") or "").strip()
    if date_raw:
        parsed_date = parse_date(date_raw)
        if parsed_date is None:
            raise ValidationError({"queue_date": ["queue_date must be YYYY-MM-DD."]})
        queryset = queryset.filter(queue_date=parsed_date)

    status_raw = (request.query_params.get("status") or "").strip()
    if status_raw:
        if status_raw not in QueueTokenStatus.values:
            raise ValidationError({"status": [f"Unsupported status '{status_raw}'."]})
        queryset = queryset.filter(status=status_raw)

    active_only_raw = (request.query_params.get("active_only") or "").strip().lower()
    if active_only_raw in ("1", "true", "yes"):
        queryset = queryset.filter(status__in=ACTIVE_QUEUE_TOKEN_STATUSES)

    search_raw = (request.query_params.get("search") or "").strip()
    if search_raw:
        queryset = queryset.filter(
            Q(token_number__icontains=search_raw)
            | Q(patient__uhid__icontains=search_raw)
            | Q(patient__first_name__icontains=search_raw)
            | Q(patient__last_name__icontains=search_raw)
        )

    ordering = parse_ordering_param(
        request, allowed=QUEUE_ALLOWED_ORDERINGS, default="priority"
    )
    if ordering == "priority":
        return queryset.order_by("priority", "sequence_number", "id")
    if ordering == "sequence_number":
        return queryset.order_by("sequence_number", "id")
    return queryset.order_by(ordering, "priority", "sequence_number", "id")


def get_queue_token_or_404(request, token_id_raw: str) -> QueueToken:
    token_uuid = _parse_uuid_or_404(token_id_raw, "QueueToken")
    token = _queue_token_queryset().filter(id=token_uuid).first()
    if token is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Queue token was not found.",
            status_code=404,
        )
    _enforce_r03_department_scope(
        request, target_department_id=token.department_id, resource_type="QueueToken"
    )
    return token


def ensure_walkin_encounter_for_queue_token(
    request,
    token_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> QueueActionResult:
    """Reception-only (`R-05`) atomic creation/linkage of canonical Encounter for walk-in QueueToken."""
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    token_uuid = _parse_uuid_or_404(token_id_raw, "QueueToken")
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)
    grant = getattr(request, "active_grant", None)
    ws_slug = grant.workspace.slug if grant is not None and grant.workspace_id else ""

    if role_code != "R-05" or ws_slug != "reception":
        record_audit_event(
            request=request,
            actor_user=actor_user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-QUE",
            resource_type="QueueToken",
            resource_id=token_uuid,
            outcome=AuditOutcome.DENIED,
            reason=f"role_or_workspace_forbidden_walkin_encounter:{role_code}:{ws_slug}",
        )
        raise PermissionDenied(
            "Only authorized Reception staff (R-05) may link or create walk-in encounters."
        )

    raw_doc_id = validated_data.get("doctor_id")
    visit_type = validated_data.get("visit_type", VisitType.NEW)
    reason_clean = (validated_data.get("reason") or "").strip()[:300]
    expected_version = validated_data.get("expected_version")

    request_sha256 = compute_request_sha256(
        {
            "token_id": str(token_uuid),
            "doctor_id": str(raw_doc_id) if raw_doc_id is not None else None,
            "visit_type": visit_type,
            "reason": reason_clean,
            "expected_version": expected_version,
        }
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-QUE:ensure_encounter:{token_uuid}",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return QueueActionResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()
    corr_id = getattr(request, "request_id", None) or uuid.uuid4()

    def _attempt_ensure() -> tuple[int, dict[str, Any]]:
        with transaction.atomic():
            # Pre-read identifiers to preserve global lock ordering:
            # Appointment -> Encounter -> QueueToken
            pre = (
                QueueToken.objects.filter(id=token_uuid)
                .values("id", "appointment_id", "encounter_id")
                .first()
            )
            if pre is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Queue token was not found.",
                    status_code=404,
                )

            if pre["appointment_id"] is not None:
                Appointment.objects.select_for_update(of=("self",)).filter(
                    id=pre["appointment_id"]
                ).first()
            if pre["encounter_id"] is not None:
                Encounter.objects.select_for_update(of=("self",)).filter(
                    id=pre["encounter_id"]
                ).first()

            token = (
                QueueToken.objects.select_for_update(of=("self",))
                .select_related(
                    "department",
                    "doctor",
                    "doctor__user",
                    "patient",
                    "appointment",
                    "appointment__doctor",
                    "encounter",
                )
                .filter(id=token_uuid)
                .first()
            )
            if token is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Queue token was not found.",
                    status_code=404,
                )

            if token.status in (QueueTokenStatus.COMPLETED, QueueTokenStatus.CANCELLED):
                raise NextCareApiError(
                    code="QUEUE_INVALID_TRANSITION",
                    message=f"Cannot link an encounter to a '{token.status}' queue token.",
                    status_code=409,
                )

            if token.encounter_id is not None:
                if expected_version is not None and token.version != expected_version:
                    raise NextCareApiError(
                        code="VERSION_CONFLICT",
                        message="Queue token has been modified concurrently.",
                        status_code=409,
                    )
                linked_enc = token.encounter
                if (
                    linked_enc.patient_id != token.patient_id
                    or linked_enc.department_id != token.department_id
                    or (token.doctor_id is not None and linked_enc.doctor_id != token.doctor_id)
                    or (raw_doc_id is not None and linked_enc.doctor_id != raw_doc_id)
                ):
                    raise NextCareApiError(
                        code="QUEUE_ENCOUNTER_CONFLICT",
                        message="Queue token is already linked to a different encounter or doctor.",
                        status_code=409,
                    )
                token_refetched = _queue_token_queryset().get(id=token.id)
                payload = {
                    "queue_token": QueueTokenSerializer(token_refetched).data,
                    "encounter_id": str(linked_enc.id),
                    "encounter_number": linked_enc.encounter_number,
                    "encounter_created": False,
                    "doctor_id": str(linked_enc.doctor_id),
                    "department_id": str(linked_enc.department_id),
                    "visit_type": linked_enc.visit_type,
                }
                complete_idempotency_lease(
                    lease_id=lease.lease_id,
                    lease_token=lease.lease_token,
                    response_status=200,
                    response_body=payload,
                )
                return 200, payload

            # New linkage mutation: expected_version is required.
            if expected_version is None:
                raise ValidationError(
                    {"expected_version": ["expected_version is required for new encounter linkage."]}
                )
            if token.version != expected_version:
                raise NextCareApiError(
                    code="VERSION_CONFLICT",
                    message="Queue token has been modified concurrently.",
                    status_code=409,
                )

            if token.patient.identity_status == IdentityStatus.MERGED:
                raise NextCareApiError(
                    code="PATIENT_IDENTITY_MERGED",
                    message="Cannot create an encounter for a merged patient identity.",
                    status_code=409,
                )
            if not token.department.is_active or not token.department.is_clinical:
                raise NextCareApiError(
                    code="ENCOUNTER_INVALID_CONTEXT",
                    message="Queue token department must be active and clinical.",
                    status_code=409,
                )

            if token.appointment_id is not None:
                appt = token.appointment
                if raw_doc_id is not None and raw_doc_id != appt.doctor_id:
                    raise NextCareApiError(
                        code="QUEUE_ENCOUNTER_CONFLICT",
                        message="Requested doctor does not match the linked appointment.",
                        status_code=409,
                    )
                existed_before = Encounter.objects.filter(appointment_id=appt.id).exists()
                encounter = ensure_encounter(appt.id, actor_user=actor_user)
                encounter_created = not existed_before
                target_doctor = appt.doctor
            else:
                if token.doctor_id is not None and raw_doc_id is not None and raw_doc_id != token.doctor_id:
                    raise NextCareApiError(
                        code="QUEUE_ENCOUNTER_CONFLICT",
                        message="Queue token is already assigned to another doctor.",
                        status_code=409,
                    )
                target_doctor_id = raw_doc_id or token.doctor_id
                if target_doctor_id is None:
                    raise ValidationError(
                        {
                            "doctor_id": [
                                "doctor_id is required when the queue token has no assigned doctor."
                            ]
                        }
                    )
                target_doctor = (
                    DoctorProfile.objects.select_related("user", "department", "default_service")
                    .filter(id=target_doctor_id)
                    .first()
                )
                if target_doctor is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Doctor profile was not found.",
                        status_code=404,
                    )
                if target_doctor.department_id != token.department_id:
                    raise ValidationError(
                        {
                            "doctor_id": [
                                "Selected doctor does not belong to the queue token's department."
                            ]
                        }
                    )
                if (
                    not target_doctor.user.is_active
                    or target_doctor.user.account_state != AccountState.ACTIVE
                ):
                    raise NextCareApiError(
                        code="DOCTOR_UNAVAILABLE",
                        message="Selected doctor account is inactive.",
                        status_code=409,
                    )
                existed_before = Encounter.objects.filter(origin_queue_token=token).exists()
                encounter = create_walkin_encounter_for_token(
                    token=token,
                    doctor=target_doctor,
                    visit_type=visit_type,
                    reason=reason_clean,
                    actor_user=actor_user,
                )
                encounter_created = not existed_before

            before_tok_version = token.version
            token.encounter = encounter
            token.doctor = target_doctor
            token.version += 1
            try:
                with transaction.atomic():
                    token.save(update_fields=["encounter", "doctor", "version", "updated_at"])
            except IntegrityError as exc:
                if "uq_queue_token_active_encounter" in str(exc):
                    raise NextCareApiError(
                        code="QUEUE_ENCOUNTER_CONFLICT",
                        message="Encounter already has an active linked queue token.",
                        status_code=409,
                    ) from exc
                raise

            if encounter_created:
                record_audit_event(
                    request=request,
                    actor_user=actor_user,
                    actor_role_code=role_code,
                    action="opd.encounter.created",
                    module_code="FR-OPD",
                    resource_type="Encounter",
                    resource_id=encounter.id,
                    outcome=AuditOutcome.SUCCESS,
                    after_snapshot={
                        "encounter_number": encounter.encounter_number,
                        "patient_id": str(encounter.patient_id),
                        "doctor_id": str(encounter.doctor_id),
                        "department_id": str(encounter.department_id),
                        "origin_queue_token_id": (
                            str(encounter.origin_queue_token_id)
                            if encounter.origin_queue_token_id
                            else None
                        ),
                        "consultation_service_code": encounter.consultation_service_code,
                        "consultation_service_snapshot_status": (
                            encounter.consultation_service_snapshot_status
                        ),
                    },
                )

            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action="queue.token.encounter_linked",
                module_code="FR-QUE",
                resource_type="QueueToken",
                resource_id=token.id,
                outcome=AuditOutcome.SUCCESS,
                before_snapshot={"encounter_id": None, "version": before_tok_version},
                after_snapshot={
                    "encounter_id": str(encounter.id),
                    "doctor_id": str(token.doctor_id),
                    "version": token.version,
                },
            )

            token_ws = _build_ws_envelope(
                event_type="queue.token.created",
                resource_type="queue_token",
                resource_id=token.id,
                version=token.version,
                occurred_at=now,
                correlation_id=corr_id,
                department_id=token.department_id,
                status_value=token.status,
                display_token=token.display_token,
                counter_label=token.counter_label or None,
            )
            _record_outbox_event(
                payload=token_ws,
                aggregate_type="QueueToken",
                aggregate_id=token.id,
                occurred_at=now,
            )
            transaction.on_commit(lambda ev=[token_ws]: _safe_emit_realtime_events(ev))

            token_refetched = _queue_token_queryset().get(id=token.id)
            response_status = 201 if encounter_created else 200
            payload = {
                "queue_token": QueueTokenSerializer(token_refetched).data,
                "encounter_id": str(encounter.id),
                "encounter_number": encounter.encounter_number,
                "encounter_created": encounter_created,
                "doctor_id": str(encounter.doctor_id),
                "department_id": str(encounter.department_id),
                "visit_type": encounter.visit_type,
            }
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=response_status,
                response_body=payload,
            )
            return response_status, payload

    try:
        http_status, payload = _run_with_pg_retry(_attempt_ensure)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return QueueActionResult(status_code=http_status, payload=payload)


def transition_queue_token(
    request,
    token_id_raw: str,
    *,
    action: str,
    validated_data: dict[str, Any],
) -> QueueToken:
    token_uuid = _parse_uuid_or_404(token_id_raw, "QueueToken")
    actor_user = request.user
    role_code, grant_dept_id = _caller_role_and_dept(request)
    actor_grant = getattr(request, "active_grant", None)
    now = timezone.now()
    corr_id = getattr(request, "request_id", None) or uuid.uuid4()

    if action in ("start", "complete") and role_code != "R-03":
        record_audit_event(
            request=request,
            actor_user=actor_user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-QUE",
            resource_type="QueueToken",
            resource_id=token_uuid,
            outcome=AuditOutcome.DENIED,
            reason=f"role_forbidden_clinical_queue:{role_code}",
        )
        raise PermissionDenied("Only authorized clinicians (R-03) may perform this action.")

    if action == "cancel":
        ws_slug = (
            actor_grant.workspace.slug
            if actor_grant is not None and getattr(actor_grant, "workspace_id", None)
            else ""
        )
        if role_code != "R-05" or ws_slug != "reception":
            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action="auth.permission_denied",
                module_code="FR-QUE",
                resource_type="QueueToken",
                resource_id=token_uuid,
                outcome=AuditOutcome.DENIED,
                reason=f"role_or_workspace_forbidden_queue_cancel:{role_code}:{ws_slug}",
            )
            raise PermissionDenied(
                "Only authorized Reception staff (R-05) may cancel queue tokens."
            )

    if action in ("start", "complete"):
        token_ref = (
            QueueToken.objects.filter(id=token_uuid)
            .values("id", "encounter_id")
            .first()
        )
        if token_ref is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Queue token was not found.",
                status_code=404,
            )
        if token_ref["encounter_id"] is not None:
            delegate = (
                start_encounter_from_queue
                if action == "start"
                else complete_encounter_from_queue
            )
            delegate(
                encounter_id=token_ref["encounter_id"],
                actor_user=actor_user,
                actor_role_code=role_code,
                grant_department_id=grant_dept_id,
                actor_grant=actor_grant,
                request=request,
                required_permissions=QUEUE_CLINICAL_PERMISSIONS,
                audit_module_code="FR-QUE",
                record_denial_audit=True,
                expected_token_id=token_uuid,
                expected_token_version=validated_data.get("expected_version"),
            )
            return _queue_token_queryset().get(id=token_uuid)

    allowed_from: dict[str, tuple[str, ...]] = {
        "call": (QueueTokenStatus.WAITING,),
        "recall": (QueueTokenStatus.CALLED, QueueTokenStatus.SKIPPED),
        "skip": (
            QueueTokenStatus.WAITING,
            QueueTokenStatus.CALLED,
            QueueTokenStatus.RECALLED,
        ),
        "cancel": (
            QueueTokenStatus.WAITING,
            QueueTokenStatus.CALLED,
            QueueTokenStatus.RECALLED,
            QueueTokenStatus.SKIPPED,
        ),
        "priority": (
            QueueTokenStatus.WAITING,
            QueueTokenStatus.CALLED,
            QueueTokenStatus.RECALLED,
            QueueTokenStatus.SKIPPED,
        ),
        "start": (QueueTokenStatus.CALLED, QueueTokenStatus.RECALLED),
        "complete": (QueueTokenStatus.IN_SERVICE,),
    }
    target_status_map = {
        "call": QueueTokenStatus.CALLED,
        "recall": QueueTokenStatus.RECALLED,
        "skip": QueueTokenStatus.SKIPPED,
        "cancel": QueueTokenStatus.CANCELLED,
        "start": QueueTokenStatus.IN_SERVICE,
        "complete": QueueTokenStatus.COMPLETED,
    }
    ws_event_map = {
        "call": "queue.token.called",
        "recall": "queue.token.recalled",
        "skip": "queue.token.skipped",
        "cancel": "queue.token.cancelled",
        "priority": "queue.token.priority_updated",
        "start": "queue.token.started",
        "complete": "queue.token.completed",
    }

    denial_sink: dict[str, Any] = {}
    try:
        with transaction.atomic():
            token = (
                QueueToken.objects.select_for_update(of=("self",))
                .select_related(
                    "department",
                    "doctor",
                    "doctor__user",
                    "patient",
                    "appointment",
                    "encounter",
                    "encounter__doctor",
                    "encounter__doctor__user",
                )
                .filter(id=token_uuid)
                .first()
            )
            if token is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Queue token was not found.",
                    status_code=404,
                )

            if action in ("start", "complete"):
                _enforce_r03_queue_token_scope(
                    request,
                    token=token,
                    required_permissions=(
                        ("FR-QUE", "queue_token", PermissionAction.UPDATE),
                    ),
                    record_denial_audit=False,
                    denial_sink=denial_sink,
                )
                if token.encounter_id is None:
                    raise NextCareApiError(
                        code="ENCOUNTER_REQUIRED",
                        message=(
                            "Queue token must be linked to an assigned Encounter before "
                            "starting or completing consultation."
                        ),
                        status_code=409,
                    )
            else:
                _enforce_r03_operational_queue_department_scope(
                    request,
                    target_department_id=token.department_id,
                    token_id=token.id,
                    denial_sink=denial_sink,
                )

            expected_version = validated_data.get("expected_version")
            if expected_version is not None and token.version != expected_version:
                raise NextCareApiError(
                    code="VERSION_CONFLICT",
                    message="Queue token has been modified concurrently.",
                    status_code=409,
                )

            if token.status not in allowed_from[action]:
                raise NextCareApiError(
                    code="QUEUE_INVALID_TRANSITION",
                    message=f"Cannot '{action}' token from status '{token.status}'.",
                    status_code=409,
                )

            if action in ("call", "recall"):
                raw_counter = validated_data.get("counter_label", "")
                if raw_counter != "":
                    token.counter_label = _resolve_allowlisted_counter_label(
                        raw_counter, department=token.department, doctor=token.doctor
                    )
                elif not token.counter_label and token.doctor_id:
                    token.counter_label = _resolve_allowlisted_counter_label(
                        None, department=token.department, doctor=token.doctor
                    )
                token.called_at = now

            if action == "skip":
                reason_clean = (validated_data.get("reason") or "").strip()
                if not reason_clean:
                    raise ValidationError({"reason": ["Skip reason cannot be blank."]})
                token.skip_reason = reason_clean

            if action == "cancel":
                reason_clean = (validated_data.get("reason") or "").strip()
                if not reason_clean:
                    raise ValidationError(
                        {"reason": ["Cancellation reason cannot be blank."]}
                    )
                token.cancel_reason = reason_clean
                token.cancelled_by = actor_user
                token.cancelled_at = now

            before_priority = token.priority
            if action == "priority":
                new_priority = int(validated_data["priority"])
                token.priority = new_priority

            outbox_events: list[dict[str, Any]] = []
            if action == "start":
                if token.encounter_id is not None:
                    start_encounter_from_queue(
                        encounter_id=token.encounter_id,
                        actor_user=actor_user,
                        actor_role_code=role_code,
                        grant_department_id=grant_dept_id,
                        actor_grant=actor_grant,
                        request=request,
                        required_permissions=QUEUE_CLINICAL_PERMISSIONS,
                        audit_module_code="FR-QUE",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                token.started_at = now
                if token.appointment_id is not None:
                    appt = Appointment.objects.select_for_update().get(id=token.appointment_id)
                    appt.status = AppointmentStatus.IN_CONSULTATION
                    appt.version += 1
                    appt.save(update_fields=["status", "version", "updated_at"])
                    appt_ws = _build_ws_envelope(
                        event_type="appointment.status_changed",
                        resource_type="appointment",
                        resource_id=appt.id,
                        version=appt.version,
                        occurred_at=now,
                        correlation_id=corr_id,
                        department_id=appt.department_id,
                        status_value=appt.status,
                    )
                    outbox_events.append(appt_ws)
                    _record_outbox_event(
                        payload=appt_ws,
                        aggregate_type="Appointment",
                        aggregate_id=appt.id,
                        occurred_at=now,
                    )

            if action == "complete":
                if token.encounter_id is not None:
                    complete_encounter_from_queue(
                        encounter_id=token.encounter_id,
                        actor_user=actor_user,
                        actor_role_code=role_code,
                        grant_department_id=grant_dept_id,
                        actor_grant=actor_grant,
                        request=request,
                        required_permissions=QUEUE_CLINICAL_PERMISSIONS,
                        audit_module_code="FR-QUE",
                        record_denial_audit=False,
                        denial_sink=denial_sink,
                    )
                token.completed_at = now
                if token.appointment_id is not None:
                    appt = Appointment.objects.select_for_update().get(id=token.appointment_id)
                    appt.status = AppointmentStatus.COMPLETED
                    appt.version += 1
                    appt.save(update_fields=["status", "version", "updated_at"])
                    appt_ws = _build_ws_envelope(
                        event_type="appointment.status_changed",
                        resource_type="appointment",
                        resource_id=appt.id,
                        version=appt.version,
                        occurred_at=now,
                        correlation_id=corr_id,
                        department_id=appt.department_id,
                        status_value=appt.status,
                    )
                    outbox_events.append(appt_ws)
                    _record_outbox_event(
                        payload=appt_ws,
                        aggregate_type="Appointment",
                        aggregate_id=appt.id,
                        occurred_at=now,
                    )

            before_status = token.status
            token.status = target_status_map.get(action, token.status)
            token.version += 1
            token.save()

            before_snapshot = {
                "status": before_status,
                "priority": before_priority,
                "version": token.version - 1,
            }
            after_snapshot = {
                "status": token.status,
                "priority": token.priority,
                "version": token.version,
                "display_token": token.display_token,
                "counter_label": token.counter_label,
            }
            if action == "cancel":
                after_snapshot["cancel_reason"] = token.cancel_reason

            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action=ws_event_map[action],
                module_code="FR-QUE",
                resource_type="QueueToken",
                resource_id=token.id,
                outcome=AuditOutcome.SUCCESS,
                before_snapshot=before_snapshot,
                after_snapshot=after_snapshot,
                reason=validated_data.get("reason", ""),
            )

            token_ws = _build_ws_envelope(
                event_type=ws_event_map[action],
                resource_type="queue_token",
                resource_id=token.id,
                version=token.version,
                occurred_at=now,
                correlation_id=corr_id,
                department_id=token.department_id,
                status_value=token.status,
                display_token=token.display_token,
                counter_label=token.counter_label or None,
            )
            outbox_events.append(token_ws)
            _record_outbox_event(
                payload=token_ws,
                aggregate_type="QueueToken",
                aggregate_id=token.id,
                occurred_at=now,
            )
            transaction.on_commit(lambda evs=outbox_events: _safe_emit_realtime_events(evs))
            if action in ("call", "recall", "cancel"):
                event = {"call": "que.called", "recall": "que.recalled", "cancel": "que.cancelled"}[action]
                counter = token.counter_label or "consultation counter"
                _notify_queue_in_app(
                    token=token, event_type=event, event_key_prefix="que-" + action,
                    title=f"Token {token.display_token} {action}",
                    message=f"Token status updated. Counter: {counter}.",
                    priority="high" if action in ("call", "recall") else "normal",
                    correlation_id=corr_id, created_by=actor_user,
                )
    except PermissionDenied:
        if denial_sink:
            record_audit_event(**denial_sink)
        raise

    return _queue_token_queryset().get(id=token.id)


def cancel_queue_token_record(
    request,
    token_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None = None,
) -> QueueActionResult:
    """Cancel a non-clinical queue token (`R-05` only) with optional Idempotency-Key."""
    if not raw_idempotency_key:
        token = transition_queue_token(
            request,
            token_id_raw,
            action="cancel",
            validated_data=validated_data,
        )
        return QueueActionResult(status_code=200, payload=QueueTokenSerializer(token).data)

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    token_uuid = _parse_uuid_or_404(token_id_raw, "QueueToken")
    actor_user = request.user
    reason_clean = (validated_data.get("reason") or "").strip()
    if not reason_clean:
        raise ValidationError({"reason": ["Cancellation reason cannot be blank."]})
    request_sha256 = compute_request_sha256(
        {
            "token_id": str(token_uuid),
            "reason": reason_clean,
            "expected_version": validated_data.get("expected_version"),
        }
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-QUE:cancel:{token_uuid}",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return QueueActionResult(status_code=200, payload=lease.cached_body or {})

    try:
        token = transition_queue_token(
            request,
            str(token_uuid),
            action="cancel",
            validated_data=validated_data,
        )
        payload = QueueTokenSerializer(token).data
        complete_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            response_status=200,
            response_body=payload,
        )
        return QueueActionResult(status_code=200, payload=payload)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise


def list_queue_departments(request) -> list[dict[str, Any]]:
    """Return active clinical departments and their allowlisted queue counters."""
    role_code, grant_dept_id = _caller_role_and_dept(request)
    qs = Department.objects.filter(is_active=True, is_clinical=True).order_by("name")
    if role_code == "R-03":
        if grant_dept_id is None:
            return []
        qs = qs.filter(id=grant_dept_id)
    return [
        {
            "id": str(dept.id),
            "code": dept.code,
            "name": dept.name,
            "allows_appointments": dept.allows_appointments,
            "approved_counters": sorted(get_approved_counters_for_department(str(dept.id))),
        }
        for dept in qs
    ]


def _build_display_projection(
    *,
    department: Department,
    queue_date,
    include_token_ids: bool,
) -> tuple[list[dict[str, Any]], list[str], dict[str, int]]:
    approved_counters = get_approved_counters_for_department(str(department.id))
    rows = (
        QueueToken.objects.filter(
            department=department,
            queue_date=queue_date,
            status__in=DISPLAY_ALLOWED_STATUSES,
        )
        .only("id", "token_number", "status", "priority", "counter_label", "updated_at")
        .order_by("priority", "sequence_number")
    )

    tokens_projection = []
    for row in rows:
        safe_counter = (
            row.counter_label
            if (row.counter_label in approved_counters and is_valid_counter_label(row.counter_label))
            else ""
        )
        entry: dict[str, Any] = {
            "token_number": row.token_number,
            "display_token": row.token_number,
            "status": row.status,
            "priority": row.priority,
            "counter_label": safe_counter,
            "updated_at": row.updated_at.isoformat(),
        }
        if include_token_ids:
            entry["id"] = str(row.id)
        tokens_projection.append(entry)

    counts_by_status = {
        status_val: 0
        for status_val in (
            QueueTokenStatus.WAITING,
            QueueTokenStatus.CALLED,
            QueueTokenStatus.RECALLED,
            QueueTokenStatus.IN_SERVICE,
            QueueTokenStatus.SKIPPED,
        )
    }
    for row in tokens_projection:
        if row["status"] in counts_by_status:
            counts_by_status[row["status"]] += 1

    completed_today = QueueToken.objects.filter(
        department=department,
        queue_date=queue_date,
        status=QueueTokenStatus.COMPLETED,
    ).count()

    summary = {
        **counts_by_status,
        "completed": completed_today,
        "active_total": len(tokens_projection),
    }
    return tokens_projection, sorted(approved_counters), summary


def get_queue_display_board(request, *, department_id_raw: str | None = None) -> dict[str, Any]:
    """Return zero-PHI queue display board for an authorized clinical department."""
    role_code, grant_dept_id = _caller_role_and_dept(request)

    raw_dept = (
        department_id_raw or request.query_params.get("department_id") or ""
    ).strip()
    if raw_dept:
        dept_uuid = _parse_uuid_or_404(raw_dept, "Department")
        _enforce_r03_department_scope(
            request, target_department_id=dept_uuid, resource_type="QueueToken"
        )
        department = Department.objects.filter(id=dept_uuid, is_active=True).first()
    elif role_code == "R-03" and grant_dept_id is not None:
        department = Department.objects.filter(id=grant_dept_id, is_active=True).first()
    else:
        department = (
            Department.objects.filter(is_active=True, is_clinical=True, allows_appointments=True)
            .order_by("name")
            .first()
        )

    if department is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Department was not found.",
            status_code=404,
        )

    date_raw = (request.query_params.get("queue_date") or "").strip()
    queue_date = parse_date(date_raw) if date_raw else timezone.now().astimezone(IST_ZONE).date()
    if queue_date is None:
        raise ValidationError({"queue_date": ["queue_date must be YYYY-MM-DD."]})

    tokens_projection, approved_counters, summary = _build_display_projection(
        department=department,
        queue_date=queue_date,
        include_token_ids=True,
    )

    return {
        "department_id": str(department.id),
        "department_code": department.code,
        "department_name": department.name,
        "queue_date": queue_date.isoformat(),
        "timezone": "Asia/Kolkata",
        "approved_counters": approved_counters,
        "summary": summary,
        "tokens": tokens_projection,
    }


def get_public_queue_display_board(
    request, *, department_id_raw: str | None = None
) -> dict[str, Any]:
    """Return strictly zero-PHI public lobby display board for today's IST OPD queues."""
    public_depts = list(
        Department.objects.filter(
            is_active=True, is_clinical=True, allows_appointments=True
        ).order_by("name")
    )
    if not public_depts:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="No public clinical queue departments are configured.",
            status_code=404,
        )

    raw_dept = (
        department_id_raw or request.query_params.get("department_id") or ""
    ).strip()
    if raw_dept:
        dept_uuid = _parse_uuid_or_404(raw_dept, "Department")
        department = next((d for d in public_depts if d.id == dept_uuid), None)
        if department is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Department was not found for public queue display.",
                status_code=404,
            )
    else:
        department = public_depts[0]

    today_ist = timezone.now().astimezone(IST_ZONE).date()
    tokens_projection, _, summary = _build_display_projection(
        department=department,
        queue_date=today_ist,
        include_token_ids=False,
    )
    # Public displays need only the visible token, operational status, and
    # approved counter label. Keep triage priority and internal timestamps private.
    public_tokens = [
        {
            "display_token": item["display_token"],
            "status": item["status"],
            "counter_label": item["counter_label"],
        }
        for item in tokens_projection
    ]

    now_serving = [
        item
        for item in public_tokens
        if item["status"]
        in (QueueTokenStatus.CALLED, QueueTokenStatus.RECALLED, QueueTokenStatus.IN_SERVICE)
    ]
    waiting_next = [
        item
        for item in public_tokens
        if item["status"] in (QueueTokenStatus.WAITING, QueueTokenStatus.SKIPPED)
    ]

    return {
        "department_id": str(department.id),
        "department_code": department.code,
        "department_name": department.name,
        "queue_date": today_ist.isoformat(),
        "timezone": "Asia/Kolkata",
        "departments": [
            {"id": str(d.id), "code": d.code, "name": d.name} for d in public_depts
        ],
        "now_serving": now_serving,
        "waiting_next": waiting_next,
        "summary": summary,
        "tokens": public_tokens,
    }
