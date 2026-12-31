import time
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from datetime import time as dt_time
from typing import Any
from zoneinfo import ZoneInfo

from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Prefetch, Q
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import Department, ServiceCatalog, Specialization
from apps.administration.services import allocate_sequence_number
from apps.audit.models import AuditEvent, AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.exceptions import NextCareApiError
from apps.common.idempotency import (
    acquire_idempotency_lease,
    complete_idempotency_lease,
    compute_request_sha256,
    release_failed_idempotency_lease,
    validate_idempotency_key,
)
from apps.common.queries import parse_bool_param, parse_ordering_param
from apps.iam.models import AccountState, IdentityType, PermissionAction, User, UserRole
from apps.integration.models import IntegrationOutbox
from apps.patients.models import IdentityStatus, Patient

from .models import (
    ACTIVE_APPOINTMENT_STATUSES,
    CANCELLABLE_APPOINTMENT_STATUSES,
    RESCHEDULABLE_APPOINTMENT_STATUSES,
    Appointment,
    AppointmentStatus,
    BookingSource,
    DoctorProfile,
    DoctorSchedule,
    VisitType,
)
from .serializers import AppointmentDetailSerializer


def require_clinical_patient_for_appointment(appointment: Appointment) -> Patient:
    """Clinical workflow boundary: portal ownership never substitutes for identity."""
    if appointment.patient_id is None:
        raise NextCareApiError(
            code="CLINICAL_IDENTITY_REQUIRED",
            message="Clinical patient verification is required before this operation.",
            status_code=409,
        )
    patient = appointment.patient
    if patient.hospital_id != appointment.department.hospital_id:
        raise NextCareApiError(code="PATIENT_HOSPITAL_MISMATCH", message="Patient is outside the appointment hospital scope.", status_code=403)
    return patient

IST_ZONE = ZoneInfo("Asia/Kolkata")
TRANSIENT_PG_SQLSTATES = frozenset({"40001", "40P01"})
CONSULTATION_SERVICE_CATEGORY = "CONSULTATION"
EXCLUSION_PG_SQLSTATE = "23P01"
MAX_PG_SERIALIZATION_RETRIES = 3

DOCTOR_ALLOWED_ORDERINGS = (
    "user__first_name",
    "-user__first_name",
    "registration_number",
    "-registration_number",
)

APPOINTMENT_ALLOWED_ORDERINGS = (
    "start_at",
    "-start_at",
    "-created_at",
    "created_at",
)


@dataclass(frozen=True)
class AppointmentMutationResult:
    status_code: int
    payload: dict[str, Any]


def _pgcode_from_exc(exc: BaseException) -> str | None:
    cause = getattr(exc, "__cause__", None) or exc
    return getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)


def _is_transient_pg_error(exc: BaseException) -> bool:
    return _pgcode_from_exc(exc) in TRANSIENT_PG_SQLSTATES


def _is_exclusion_overlap_error(exc: IntegrityError) -> bool:
    pgcode = _pgcode_from_exc(exc)
    if pgcode == EXCLUSION_PG_SQLSTATE:
        return True
    return "excl_appointment_active_doctor_slot" in str(exc)


def _run_with_pg_retry(fn):
    for attempt in range(1, MAX_PG_SERIALIZATION_RETRIES + 1):
        try:
            return fn()
        except OperationalError as exc:
            if _is_transient_pg_error(exc) and attempt < MAX_PG_SERIALIZATION_RETRIES:
                time.sleep(0.02 * attempt)
                continue
            raise


def _parse_uuid_or_404(raw_id: str, label: str = "Resource") -> uuid.UUID:
    try:
        return uuid.UUID(str(raw_id))
    except (ValueError, TypeError) as exc:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message=f"{label} was not found.",
            status_code=404,
        ) from exc


def _caller_role_and_dept(request) -> tuple[str, uuid.UUID | None]:
    grant = getattr(request, "active_grant", None)
    if grant is None:
        return "", None
    return grant.user_role.role.code, grant.user_role.department_id


def _enforce_r03_department_scope(
    request, *, target_department_id: uuid.UUID, resource_type: str = "Appointment"
) -> None:
    role_code, grant_dept_id = _caller_role_and_dept(request)
    if role_code != "R-03":
        return
    if grant_dept_id is None or grant_dept_id != target_department_id:
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-APT",
            resource_type=resource_type,
            outcome=AuditOutcome.DENIED,
            reason=f"cross_department_access:{target_department_id}",
        )
        raise PermissionDenied("Cross-department appointment access is not permitted.")


def _active_r03_doctor_profile(request) -> DoctorProfile:
    """Resolve and validate the authenticated doctor's active scheduling scope."""
    grant = getattr(request, "active_grant", None)
    role_code, grant_dept_id = _caller_role_and_dept(request)
    doctor = (
        DoctorProfile.objects.select_related("department__hospital")
        .filter(user_id=request.user.id)
        .first()
    )
    if (
        grant is None
        or grant.workspace.slug != "doctor"
        or role_code != "R-03"
        or doctor is None
        or grant_dept_id is None
        or grant_dept_id != doctor.department_id
        or not doctor.department.is_active
        or not doctor.department.is_clinical
        or not doctor.department.hospital.is_active
    ):
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-APT",
            resource_type="Appointment",
            outcome=AuditOutcome.DENIED,
            reason="doctor_profile_or_department_grant_mismatch",
        )
        raise PermissionDenied(
            "Doctor appointment access requires an active profile and matching department grant."
        )
    return doctor


def _enforce_r03_appointment_owner(request, *, doctor_profile_id) -> None:
    role_code, _ = _caller_role_and_dept(request)
    if role_code != "R-03":
        return
    doctor = _active_r03_doctor_profile(request)
    if doctor.id == doctor_profile_id:
        return
    record_audit_event(
        request=request,
        actor_user=request.user,
        actor_role_code=role_code,
        action="auth.permission_denied",
        module_code="FR-APT",
        resource_type="Appointment",
        resource_id=doctor_profile_id,
        outcome=AuditOutcome.DENIED,
        reason="doctor_requested_other_profile_appointments",
    )
    raise PermissionDenied("Doctors may only read appointments assigned to themselves.")


def _reception_hospital_id(request) -> uuid.UUID | None:
    """Derive the R-05 hospital boundary from its assigned Reception department."""
    role_code, grant_dept_id = _caller_role_and_dept(request)
    if role_code != "R-05":
        return None
    if grant_dept_id is None:
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-APT",
            resource_type="HospitalScope",
            outcome=AuditOutcome.DENIED,
            reason="reception_grant_missing_department",
        )
        raise PermissionDenied("Reception access requires a hospital-associated department grant.")
    hospital_id = Department.objects.filter(id=grant_dept_id).values_list(
        "hospital_id", flat=True
    ).first()
    if hospital_id is None:
        record_audit_event(
            request=request,
            actor_user=request.user,
            actor_role_code=role_code,
            action="auth.permission_denied",
            module_code="FR-APT",
            resource_type="HospitalScope",
            outcome=AuditOutcome.DENIED,
            reason="reception_department_missing_hospital",
        )
        raise PermissionDenied("Reception department has no hospital scope.")
    return hospital_id


def _enforce_reception_hospital_scope(request, hospital_id: uuid.UUID) -> None:
    scoped_hospital_id = _reception_hospital_id(request)
    if scoped_hospital_id is None or str(scoped_hospital_id) == str(hospital_id):
        return
    role_code, _ = _caller_role_and_dept(request)
    record_audit_event(
        request=request,
        actor_user=request.user,
        actor_role_code=role_code,
        action="auth.permission_denied",
        module_code="FR-APT",
        resource_type="HospitalScope",
        outcome=AuditOutcome.DENIED,
        reason=f"cross_hospital_appointment_access:{hospital_id}",
    )
    raise PermissionDenied("Cross-hospital appointment access is not permitted.")


def _validate_consultation_service_candidate(
    *,
    service: ServiceCatalog | None,
    code_label: str,
    department: Department,
    allow_inactive: bool = False,
) -> tuple[ServiceCatalog, str]:
    """Validate that a ServiceCatalog row is a consultation service compatible with department."""
    if service is None:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Service code '{code_label}' is not configured for department '{department.code}'.",
            status_code=400,
            field_errors={"service_code": [f"Unknown consultation service_code '{code_label}'."]},
        )
    if (service.service_category or "").strip().upper() != CONSULTATION_SERVICE_CATEGORY:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=(
                f"Service code '{service.service_code}' is not a consultation service "
                f"(service_category='{service.service_category}')."
            ),
            status_code=400,
            field_errors={"service_code": ["Selected service must have service_category='CONSULTATION'."]},
        )
    if service.department_id is not None and service.department_id != department.id:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=(
                f"Service code '{service.service_code}' is incompatible with "
                f"department '{department.code}'."
            ),
            status_code=400,
            field_errors={
                "service_code": [
                    f"Service '{service.service_code}' is not valid for department '{department.code}'."
                ]
            },
        )
    if not allow_inactive and not service.is_active:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message=f"Service code '{service.service_code}' is inactive.",
            status_code=400,
            field_errors={"service_code": [f"Inactive service_code '{service.service_code}'."]},
        )
    return service, service.service_code


def _validate_configured_service(
    *,
    raw_service_code: str,
    department: Department,
    doctor: DoctorProfile,
) -> tuple[ServiceCatalog, str]:
    explicit_code = (raw_service_code or "").strip()
    if explicit_code:
        service = ServiceCatalog.objects.filter(service_code=explicit_code).first()
        return _validate_consultation_service_candidate(
            service=service,
            code_label=explicit_code,
            department=department,
            allow_inactive=False,
        )

    if not doctor.default_service_id:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="A configured consultation service_code is required.",
            status_code=400,
            field_errors={"service_code": ["Configured service_code is required."]},
        )

    return _validate_consultation_service_candidate(
        service=doctor.default_service,
        code_label=doctor.default_service.service_code,
        department=department,
        allow_inactive=False,
    )


def _validate_reschedule_service(
    *,
    appt: Appointment,
    explicit_service_code: str,
    target_department: Department,
) -> tuple[ServiceCatalog, str]:
    explicit_code = (explicit_service_code or "").strip()
    if explicit_code:
        svc = ServiceCatalog.objects.filter(service_code=explicit_code).first()
        return _validate_consultation_service_candidate(
            service=svc,
            code_label=explicit_code,
            department=target_department,
            allow_inactive=False,
        )

    existing_svc = appt.service
    if existing_svc is None and (appt.service_code or "").strip():
        existing_svc = ServiceCatalog.objects.filter(
            service_code=appt.service_code.strip()
        ).first()
    if existing_svc is None:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Appointment has no valid consultation service; specify an explicit service_code.",
            status_code=400,
            field_errors={
                "service_code": [
                    "Specify a valid consultation service_code for the rescheduled appointment."
                ]
            },
        )
    return _validate_consultation_service_candidate(
        service=existing_svc,
        code_label=existing_svc.service_code,
        department=target_department,
        allow_inactive=False,
    )


def _active_schedules_for_doctor_on_date(
    *,
    doctor: DoctorProfile,
    department: Department,
    ist_date: date,
) -> list[DoctorSchedule]:
    return list(
        DoctorSchedule.objects.filter(
            doctor=doctor,
            department=department,
            weekday=ist_date.isoweekday(),
            is_active=True,
            effective_from__lte=ist_date,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=ist_date))
        .order_by("start_time")
    )


def _assert_department_open_for_date(*, department: Department, ist_date: date) -> None:
    from apps.administration.closure_models import OperationalClosure
    from apps.administration.models import HospitalProfile
    from django.db import connection

    if connection.in_atomic_block:
        HospitalProfile.objects.select_for_update().get(id=department.hospital_id)
    departments = Department.objects
    if connection.in_atomic_block:
        departments = departments.select_for_update()
    current = departments.filter(id=department.id, hospital_id=department.hospital_id).first()
    if current is None:
        raise NextCareApiError(code="VALIDATION_ERROR", message="Selected department does not allow appointments.",
            status_code=400, field_errors={"department_id": ["Department does not allow appointments."]})
    if OperationalClosure.objects.filter(hospital_id=current.hospital_id, date=ist_date, active=True).filter(
        Q(department__isnull=True) | Q(department=current)
    ).exists():
        raise NextCareApiError(code="DEPARTMENT_CLOSED", message="The department is closed on this date.",
            status_code=409, field_errors={"start_at": ["The department is closed on this date."]})
    if not current.is_active or not current.is_clinical or not current.allows_appointments:
        raise NextCareApiError(code="VALIDATION_ERROR", message="Selected department does not allow appointments.",
            status_code=400, field_errors={"department_id": ["Department does not allow appointments."]})



def _resolve_schedule_and_slot_window(
    *,
    doctor: DoctorProfile,
    department: Department,
    start_at: datetime,
    end_at: datetime | None,
    booking_source: str,
) -> tuple[DoctorSchedule, datetime, datetime, date]:
    if timezone.is_naive(start_at):
        start_at = timezone.make_aware(start_at, IST_ZONE)
    start_ist = start_at.astimezone(IST_ZONE)
    ist_date = start_ist.date()
    _assert_department_open_for_date(department=department, ist_date=ist_date)

    schedules = _active_schedules_for_doctor_on_date(
        doctor=doctor, department=department, ist_date=ist_date
    )
    if not schedules:
        raise NextCareApiError(
            code="OUTSIDE_DOCTOR_SCHEDULE",
            message="Doctor has no active OPD schedule on the requested date.",
            status_code=400,
            field_errors={"start_at": ["No active doctor schedule on this date."]},
        )

    if end_at is None:
        # Derive duration from the covering active schedule window or doctor's consultation duration
        matching_start_sched = next(
            (s for s in schedules if s.start_time <= start_ist.time() < s.end_time),
            None,
        )
        if matching_start_sched is None:
            raise NextCareApiError(
                code="OUTSIDE_DOCTOR_SCHEDULE",
                message="Requested start time falls outside configured doctor working hours.",
                status_code=400,
                field_errors={"start_at": ["Start time is outside doctor schedule."]},
            )
        end_at = start_at + timedelta(minutes=matching_start_sched.slot_duration_minutes)

    if timezone.is_naive(end_at):
        end_at = timezone.make_aware(end_at, IST_ZONE)

    if end_at <= start_at:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Appointment end_at must be strictly after start_at.",
            status_code=400,
            field_errors={"end_at": ["end_at must be strictly after start_at."]},
        )

    end_ist = end_at.astimezone(IST_ZONE)
    if end_ist.date() != ist_date:
        raise NextCareApiError(
            code="OUTSIDE_DOCTOR_SCHEDULE",
            message="Appointment start and end must fall on the same IST date.",
            status_code=400,
            field_errors={"end_at": ["Appointment cannot span midnight IST."]},
        )

    covering: DoctorSchedule | None = None
    for sched in schedules:
        if sched.start_time <= start_ist.time() and end_ist.time() <= sched.end_time:
            covering = sched
            break

    if covering is None:
        raise NextCareApiError(
            code="OUTSIDE_DOCTOR_SCHEDULE",
            message="Requested time range falls outside configured doctor schedule window.",
            status_code=400,
            field_errors={"start_at": ["Time range is outside doctor working hours."]},
        )

    duration_seconds = int((end_at - start_at).total_seconds())
    slot_seconds = covering.slot_duration_minutes * 60
    if booking_source != BookingSource.WALK_IN:
        sched_start_ist = datetime.combine(ist_date, covering.start_time, tzinfo=IST_ZONE)
        offset_seconds = int((start_ist - sched_start_ist).total_seconds())
        if offset_seconds % slot_seconds != 0 or duration_seconds != slot_seconds:
            raise NextCareApiError(
                code="INVALID_APPOINTMENT_SLOT",
                message=(
                    f"Scheduled slot must match {covering.slot_duration_minutes}-minute "
                    "schedule grid alignment."
                ),
                status_code=400,
                field_errors={
                    "start_at": [
                        f"Slot must align to {covering.slot_duration_minutes}-minute intervals."
                    ]
                },
            )

    return covering, start_at, end_at, ist_date


def _assert_bookable_department_and_doctor(
    *, doctor: DoctorProfile, department_id: uuid.UUID
) -> Department:
    department = Department.objects.filter(id=department_id, is_active=True).first()
    if department is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Department was not found or is inactive.",
            status_code=404,
        )
    if not department.is_clinical or not department.allows_appointments:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Selected department does not allow appointment bookings.",
            status_code=400,
            field_errors={"department_id": ["Department does not allow appointments."]},
        )
    if doctor.department_id != department.id:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Selected doctor is not assigned to the specified department.",
            status_code=400,
            field_errors={"doctor_id": ["Doctor does not belong to this department."]},
        )
    if not doctor.is_available_for_booking:
        raise NextCareApiError(
            code="DOCTOR_UNAVAILABLE",
            message="Selected doctor is currently unavailable for booking.",
            status_code=409,
        )
    if not doctor.user.is_active or doctor.user.account_state != AccountState.ACTIVE:
        raise NextCareApiError(
            code="DOCTOR_UNAVAILABLE",
            message="Selected doctor account is inactive.",
            status_code=409,
        )

    return department


def _assert_bookable_patient_and_department(
    *,
    patient_id: uuid.UUID,
    doctor: DoctorProfile,
    department_id: uuid.UUID,
) -> tuple[Patient, Department]:
    patient = Patient.objects.filter(id=patient_id).first()
    if patient is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Patient was not found.",
            status_code=404,
        )
    if patient.identity_status == IdentityStatus.MERGED:
        raise NextCareApiError(
            code="PATIENT_IDENTITY_MERGED",
            message="Merged patient identity cannot be used directly for new appointments.",
            status_code=409,
            details={"canonical_patient_id": str(patient.merged_into_patient_id or "")},
        )

    department = _assert_bookable_department_and_doctor(
        doctor=doctor, department_id=department_id
    )
    if patient.hospital_id != department.hospital_id:
        raise NextCareApiError(
            code="APPOINTMENT_INVALID_CONTEXT",
            message="Patient and appointment department belong to different hospitals.",
            status_code=409,
        )

    return patient, department


def create_telemedicine_appointment(
    *, patient, doctor, department, service, start_at, end_at, booking_source, actor_user,
    remarks, now,
):
    """Reserve the slot under the caller's doctor lock, including assisted dispatch."""
    patient, department = _assert_bookable_patient_and_department(
        patient_id=patient.pk, doctor=doctor, department_id=department.pk
    )
    if booking_source == BookingSource.ASSISTED:
        schedule = None
        ist_date = start_at.astimezone(IST_ZONE).date()
        _assert_department_open_for_date(department=department, ist_date=ist_date)
    else:
        schedule, start_at, end_at, ist_date = _resolve_schedule_and_slot_window(
            doctor=doctor, department=department, start_at=start_at, end_at=end_at,
            booking_source=booking_source,
        )
    if Appointment.objects.filter(
        doctor=doctor, status__in=ACTIVE_APPOINTMENT_STATUSES,
        start_at__lt=end_at, end_at__gt=start_at,
    ).exists():
        raise NextCareApiError(
            code=("TELEMEDICINE_DISPATCH_CONFLICT" if booking_source == BookingSource.ASSISTED
                  else "APPOINTMENT_SLOT_UNAVAILABLE"),
            message="Doctor slot overlaps an active booking.", status_code=409,
        )
    requested = booking_source == BookingSource.PORTAL
    number, _, _ = allocate_sequence_number("APPOINTMENT", default_prefix="APT", default_padding=6)
    appt = Appointment(
        appointment_number=number, patient=patient, doctor=doctor, department=department,
        schedule=schedule, service=service, service_code=service.service_code,
        appointment_date=ist_date, start_at=start_at, end_at=end_at, visit_type=VisitType.NEW,
        booking_source=booking_source,
        status=AppointmentStatus.REQUESTED if requested else AppointmentStatus.CONFIRMED,
        remarks=remarks, booked_by=actor_user, approved_by=None if requested else actor_user,
        approved_at=None if requested else now,
    )
    appt.full_clean()
    _save_telemedicine_appointment(appt)
    return appt


def _save_telemedicine_appointment(appt):
    try:
        with transaction.atomic():
            appt.save()
    except IntegrityError as exc:
        if _is_exclusion_overlap_error(exc):
            raise NextCareApiError(
                code="APPOINTMENT_SLOT_UNAVAILABLE", message="Doctor slot overlaps an active booking.",
                status_code=409,
            ) from exc
        raise


def transition_telemedicine_appointment(*, consultation, status, actor_user, now, reason=""):
    """Update only the appointment belonging to this locked consultation."""
    appt = Appointment.objects.select_for_update().filter(
        pk=consultation.appointment_id, patient_id=consultation.patient_id,
        doctor_id=consultation.doctor_id, department_id=consultation.department_id,
        service_id=consultation.service_id,
    ).first()
    allowed = {
        AppointmentStatus.CONFIRMED: (AppointmentStatus.REQUESTED,),
        AppointmentStatus.IN_CONSULTATION: (AppointmentStatus.CONFIRMED,),
        AppointmentStatus.COMPLETED: (AppointmentStatus.IN_CONSULTATION,),
        AppointmentStatus.CANCELLED: (
            AppointmentStatus.REQUESTED, AppointmentStatus.CONFIRMED,
            AppointmentStatus.IN_CONSULTATION,
        ),
    }
    if appt is None or appt.status not in allowed.get(status, ()):
        raise NextCareApiError(
            code="APPOINTMENT_INVALID_TRANSITION",
            message="Appointment and teleconsultation are inconsistent.", status_code=409,
        )
    if status == AppointmentStatus.CONFIRMED:
        appt.approved_by = actor_user
        appt.approved_at = now
    elif status == AppointmentStatus.CANCELLED:
        appt.cancelled_by = actor_user
        appt.cancelled_at = now
        appt.cancel_reason = reason
    appt.status = status
    appt.version += 1
    _save_telemedicine_appointment(appt)
    return appt


def _emit_appointment_notification_outbox(
    *,
    appointment: Appointment,
    template_code: str,
    correlation_id: uuid.UUID | None,
    occurred_at: datetime,
    reminder_key: str | None = None,
) -> None:
    """Emit zero-PHI INT-10A notification request inside the caller's DB transaction."""
    event_uuid = uuid.uuid4()
    corr_uuid = correlation_id or uuid.uuid4()
    start_ist = appointment.start_at.astimezone(IST_ZONE)
    outbox_idemp_suffix = (
        f"rem-{reminder_key}"
        if template_code == "apt_reminder" and reminder_key
        else str(appointment.version)
    )
    payload = {
        "event_id": str(event_uuid),
        "event_type": "communications.notification_requested.v1",
        "schema_version": 1,
        "template_code": template_code,
        "source_module": "FR-APT",
        "reminder_key": reminder_key,
        "appointment_version": appointment.version,
        "recipient_user_id": str(appointment.doctor.user_id),
        "patient_id": str(appointment.patient_id) if appointment.patient_id else None,
        "preferred_channel": "in_app",
        "language": appointment.patient.preferred_language if appointment.patient_id else "en",
        "safe_variables": {
            "appointment_number": appointment.appointment_number,
            "scheduled_date_ist": start_ist.date().isoformat(),
            "scheduled_time_ist": start_ist.strftime("%H:%M"),
            "department_name": appointment.department.name,
            "doctor_display_name": appointment.doctor.display_name,
            "token_number": None,
        },
        "occurred_at": occurred_at.isoformat(),
        "idempotency_key": (
            f"apt-notif-{appointment.id}-{template_code}-{outbox_idemp_suffix}"
        ),
        "correlation_id": str(corr_uuid),
    }
    event = IntegrationOutbox.objects.create(
        event_id=event_uuid,
        event_type="communications.notification_requested.v1",
        schema_version=1,
        aggregate_type="Appointment",
        aggregate_id=appointment.id,
        payload=payload,
        occurred_at=occurred_at,
        available_at=occurred_at,
        correlation_id=corr_uuid,
    )
    from apps.notifications.com_services import consume_in_app_outbox

    if template_code != "apt_no_show":
        consume_in_app_outbox(event.id)


def deliver_appointment_notification(event, event_type):
    from apps.notifications.services import (
        create_notifications_for_users,
        notify_scoped_recipients,
    )

    appointment = Appointment.objects.get(pk=event.aggregate_id)
    payload = event.payload
    appointment_patient_id = (
        str(appointment.patient_id) if appointment.patient_id is not None else None
    )
    if (
        appointment_patient_id != payload.get("patient_id")
        or str(appointment.doctor.user_id) != payload.get("recipient_user_id")
        or appointment.version != payload.get("appointment_version")
    ):
        raise NextCareApiError(
            code="APPOINTMENT_EVENT_MISMATCH", message="Appointment event mismatch.", status_code=409
        )
    template_code = payload["template_code"]
    reminder_key = payload.get("reminder_key")
    start_ist = appointment.start_at.astimezone(IST_ZONE)
    corr_uuid = event.correlation_id
    title_map = {
        "apt_requested": f"Appointment request {appointment.appointment_number} pending",
        "apt_confirmed": f"Appointment {appointment.appointment_number} confirmed",
        "apt_rejected": f"Appointment request {appointment.appointment_number} rejected",
        "apt_rescheduled": f"Appointment {appointment.appointment_number} rescheduled",
        "apt_cancelled": f"Appointment {appointment.appointment_number} cancelled",
        "apt_reminder": f"Reminder: Appointment {appointment.appointment_number}",
    }
    slot_summary = (
        f"{start_ist.date().isoformat()} {start_ist.strftime('%H:%M')} IST "
        f"({appointment.department.name})"
    )
    msg_map = {
        "apt_requested": f"Patient portal booking request for {slot_summary} awaits reception review.",
        "apt_confirmed": f"Confirmed for {slot_summary}.",
        "apt_rejected": f"Patient appointment request for {slot_summary} was declined.",
        "apt_rescheduled": f"Rescheduled to {slot_summary}.",
        "apt_cancelled": "Scheduled appointment was cancelled.",
        "apt_reminder": f"Upcoming consultation reminder for {slot_summary}.",
    }
    title = title_map[template_code]
    message = msg_map[template_code]
    priority = "high" if template_code in ("apt_cancelled", "apt_rejected") else "normal"
    actor = (
        appointment.cancelled_by
        if template_code == "apt_cancelled"
        else (
            appointment.rejected_by
            if template_code == "apt_rejected"
            else (appointment.approved_by or appointment.booked_by)
        )
    )

    if (
        template_code in ("apt_confirmed", "apt_rescheduled", "apt_cancelled")
        and appointment.doctor_id
        and getattr(appointment.doctor, "user", None) is not None
    ):
        create_notifications_for_users(
            recipient_users=[appointment.doctor.user],
            event_type=event_type,
            event_key=f"apt-{template_code}-doc-{appointment.id}-v{appointment.version}",
            title=title,
            message=message,
            resource_type="appointment",
            resource_id=appointment.id,
            module_code="FR-APT",
            workspace_slug="doctor",
            department_id=appointment.department_id,
            priority=priority,
            action_path="/portal/doctor",
            correlation_id=corr_uuid,
            created_by=actor,
        )

    portal_user = appointment.portal_user or getattr(appointment.patient, "portal_user", None)
    if (
        template_code in (
            "apt_requested",
            "apt_confirmed",
            "apt_rejected",
            "apt_rescheduled",
            "apt_cancelled",
            "apt_reminder",
        )
        and portal_user is not None
        and portal_user.is_active
        and portal_user.account_state == AccountState.ACTIVE
    ):
        pat_event_key = (
            f"apt-reminder-pat-{appointment.id}-{reminder_key[:80]}"
            if template_code == "apt_reminder" and reminder_key
            else f"apt-{template_code}-pat-{appointment.id}-v{appointment.version}"
        )
        create_notifications_for_users(
            recipient_users=[portal_user],
            event_type=event_type,
            event_key=pat_event_key,
            title=title,
            message=message,
            resource_type="appointment",
            resource_id=appointment.id,
            module_code="FR-APT",
            workspace_slug="patient",
            department_id=appointment.department_id,
            priority=priority,
            action_path="/portal/patient",
            correlation_id=corr_uuid,
            created_by=actor,
        )

    if template_code != "apt_reminder":
        notify_scoped_recipients(
            workspace_slug="reception",
            department_id=appointment.department_id,
            required_permission=("FR-APT", "appointment", PermissionAction.VIEW),
            event_type=event_type,
            event_key=f"apt-{template_code}-rec-{appointment.id}-v{appointment.version}",
            title=title,
            message=message,
            resource_type="appointment",
            resource_id=appointment.id,
            module_code="FR-APT",
            priority=priority,
            action_path="/portal/reception",
            correlation_id=corr_uuid,
            created_by=actor,
        )


def _appointment_detail_queryset():
    return Appointment.objects.select_related(
        "patient",
        "patient__portal_user",
        "doctor",
        "doctor__user",
        "department",
        "doctor__specialization",
        "service",
        "schedule",
    )


def list_bookable_doctors(request):
    include_inactive = parse_bool_param(request, "include_inactive_schedules")
    sched_qs = DoctorSchedule.objects.order_by("weekday", "start_time")
    if not include_inactive:
        sched_qs = sched_qs.filter(is_active=True)

    queryset = (
        DoctorProfile.objects.select_related(
            "user", "department", "specialization", "default_service"
        )
        .prefetch_related(Prefetch("schedules", queryset=sched_qs))
        .filter(
            user__is_active=True,
            user__account_state=AccountState.ACTIVE,
            department__is_active=True,
        )
    )

    role_code, grant_dept_id = _caller_role_and_dept(request)
    if role_code == "R-03":
        queryset = queryset.filter(department_id=grant_dept_id)
    elif role_code == "R-05":
        queryset = queryset.filter(department__hospital_id=_reception_hospital_id(request))

    dept_id_raw = (request.query_params.get("department_id") or "").strip()
    if dept_id_raw:
        dept_uuid = _parse_uuid_or_404(dept_id_raw, "Department")
        _enforce_r03_department_scope(
            request, target_department_id=dept_uuid, resource_type="DoctorProfile"
        )
        queryset = queryset.filter(department_id=dept_uuid)

    spec_id_raw = (request.query_params.get("specialization_id") or "").strip()
    if spec_id_raw:
        spec_uuid = _parse_uuid_or_404(spec_id_raw, "Specialization")
        queryset = queryset.filter(specialization_id=spec_uuid)

    available_only = parse_bool_param(request, "available_only")
    if available_only is not None:
        queryset = queryset.filter(is_available_for_booking=available_only)

    search = (request.query_params.get("search") or "").strip()
    if search:
        queryset = queryset.filter(
            Q(user__first_name__icontains=search)
            | Q(user__last_name__icontains=search)
            | Q(registration_number__icontains=search)
        )

    ordering = parse_ordering_param(
        request, allowed=DOCTOR_ALLOWED_ORDERINGS, default="user__first_name"
    )
    return queryset.order_by(ordering, "id")


def _audit_restricted_appointment_denial(request, *, reason: str, resource_id=None):
    actor = getattr(request, "user", None)
    record_audit_event(
        request=request,
        actor_user=actor if getattr(actor, "is_authenticated", False) else None,
        actor_role_code="R-14",
        action="appointment.restricted_account_access_denied",
        module_code="FR-APT",
        resource_type="Appointment",
        resource_id=resource_id,
        outcome=AuditOutcome.DENIED,
        reason=reason,
    )


def _restricted_patient_hospital(request):
    """Resolve the account's hospital from its active, validated restricted grant."""
    from apps.iam.services import (
        PatientEnrollmentError,
        require_verified_patient_enrollment,
        restricted_patient_grant_is_valid,
    )

    user = getattr(request, "user", None)
    grant = getattr(request, "active_grant", None)
    session = getattr(request, "auth", None)
    if (
        not user
        or not getattr(user, "is_authenticated", False)
        or grant is None
        or grant.user_role.user_id != user.id
        or grant.access_class != "restricted"
        or not grant.hospital_id
        or not grant.hospital.is_active
        or session is None
        or getattr(session, "active_grant_id", None) != grant.id
        or not restricted_patient_grant_is_valid(grant)
    ):
        _audit_restricted_appointment_denial(
            request, reason="restricted_patient_account_or_hospital_scope_invalid"
        )
        raise NextCareApiError(
            code="PATIENT_ENROLLMENT_REQUIRED",
            message="An active restricted Patient Portal account is required.",
            status_code=403,
        )
    try:
        challenge = require_verified_patient_enrollment(user, hospital=grant.hospital)
    except PatientEnrollmentError as exc:
        _audit_restricted_appointment_denial(
            request, reason="restricted_patient_enrollment_invalid"
        )
        raise NextCareApiError(
            code="PATIENT_ENROLLMENT_REQUIRED",
            message="Active verified patient enrollment is required.",
            status_code=403,
        ) from exc
    phone = "".join(character for character in str(user.phone or "") if character.isdigit())
    if challenge.enrollment_identifier != phone or str(user.username) != challenge.enrollment_identifier:
        _audit_restricted_appointment_denial(
            request, reason="restricted_patient_enrollment_identity_mismatch"
        )
        raise NextCareApiError(
            code="PATIENT_ENROLLMENT_REQUIRED",
            message="Patient enrollment identity is not eligible for account-scoped appointments.",
            status_code=403,
        )
    return grant.hospital_id


def list_restricted_patient_departments(request):
    """List only appointment-capable departments in the enrolled hospital."""
    hospital_id = _restricted_patient_hospital(request)
    return Department.objects.filter(
        hospital_id=hospital_id,
        hospital__is_active=True,
        is_active=True,
        is_clinical=True,
        allows_appointments=True,
        doctor_profiles__is_available_for_booking=True,
        doctor_profiles__user__is_active=True,
        doctor_profiles__user__account_state=AccountState.ACTIVE,
    ).distinct().order_by("name", "id")


def list_restricted_patient_doctors(request):
    """List bookable Doctors only from the account's server-derived hospital."""
    hospital_id = _restricted_patient_hospital(request)
    queryset = DoctorProfile.objects.select_related(
        "user", "department", "specialization"
    ).filter(
        department__hospital_id=hospital_id,
        department__hospital__is_active=True,
        department__is_active=True,
        department__is_clinical=True,
        department__allows_appointments=True,
        user__is_active=True,
        user__account_state=AccountState.ACTIVE,
        is_available_for_booking=True,
    )
    department_raw = (request.query_params.get("department_id") or "").strip()
    if department_raw:
        department_id = _parse_uuid_or_404(department_raw, "Department")
        if not Department.objects.filter(
            id=department_id, hospital_id=hospital_id, is_active=True,
            is_clinical=True, allows_appointments=True,
        ).exists():
            _audit_restricted_appointment_denial(
                request, reason="restricted_patient_department_out_of_scope"
            )
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Department was not found.",
                status_code=404,
            )
        queryset = queryset.filter(department_id=department_id)
    return queryset.order_by("user__first_name", "user__last_name", "id")


def get_restricted_patient_doctor_availability(request) -> dict[str, Any]:
    """Reuse canonical OPD slot calculation after restricting the Doctor to the grant hospital."""
    hospital_id = _restricted_patient_hospital(request)
    doctor_id = _parse_uuid_or_404(
        (request.query_params.get("doctor_id") or "").strip(), "DoctorProfile"
    )
    doctor = DoctorProfile.objects.select_related("department").filter(
        id=doctor_id,
        department__hospital_id=hospital_id,
        department__hospital__is_active=True,
        department__is_active=True,
        department__is_clinical=True,
        department__allows_appointments=True,
        user__is_active=True,
        user__account_state=AccountState.ACTIVE,
        is_available_for_booking=True,
    ).first()
    if doctor is None:
        _audit_restricted_appointment_denial(
            request,
            reason="restricted_patient_doctor_out_of_scope_or_unavailable",
            resource_id=doctor_id,
        )
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Doctor profile was not found.",
            status_code=404,
        )
    department_raw = (request.query_params.get("department_id") or "").strip()
    if department_raw and _parse_uuid_or_404(department_raw, "Department") != doctor.department_id:
        _audit_restricted_appointment_denial(
            request,
            reason="restricted_patient_doctor_department_mismatch",
            resource_id=doctor.id,
        )
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Doctor profile was not found.",
            status_code=404,
        )
    return get_doctor_availability(request)


def list_restricted_patient_appointments(request):
    """Return status rows owned by this unlinked Portal account only."""
    hospital_id = _restricted_patient_hospital(request)
    return _appointment_detail_queryset().filter(
        portal_user_id=request.user.id,
        patient__isnull=True,
        department__hospital_id=hospital_id,
    ).order_by("-created_at", "id")


def get_doctor_availability(request) -> dict[str, Any]:
    doctor_id_raw = (request.query_params.get("doctor_id") or "").strip()
    date_raw = (request.query_params.get("date") or "").strip()
    dept_raw = (request.query_params.get("department_id") or "").strip()

    field_errors: dict[str, list[str]] = {}
    if not doctor_id_raw:
        field_errors["doctor_id"] = ["doctor_id query parameter is required."]
    if not date_raw:
        field_errors["date"] = ["date (YYYY-MM-DD) query parameter is required."]
    if field_errors:
        raise ValidationError(field_errors)

    parsed_date = parse_date(date_raw)
    if parsed_date is None:
        raise ValidationError({"date": ["date must be YYYY-MM-DD format."]})

    doctor_uuid = _parse_uuid_or_404(doctor_id_raw, "Doctor")
    doctor = (
        DoctorProfile.objects.select_related("user", "department")
        .filter(id=doctor_uuid)
        .first()
    )
    if doctor is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Doctor profile was not found.",
            status_code=404,
        )

    _enforce_r03_department_scope(
        request, target_department_id=doctor.department_id, resource_type="DoctorProfile"
    )
    _enforce_reception_hospital_scope(
        request, hospital_id=doctor.department.hospital_id
    )

    if dept_raw:
        dept_uuid = _parse_uuid_or_404(dept_raw, "Department")
        if dept_uuid != doctor.department_id:
            raise ValidationError(
                {"department_id": ["Doctor does not belong to specified department."]}
            )

    schedules = _active_schedules_for_doctor_on_date(
        doctor=doctor, department=doctor.department, ist_date=parsed_date
    )

    day_start = datetime.combine(parsed_date, dt_time.min, tzinfo=IST_ZONE)
    day_end = day_start + timedelta(days=1)
    active_appointments = list(
        Appointment.objects.filter(
            doctor=doctor,
            status__in=ACTIVE_APPOINTMENT_STATUSES,
            start_at__lt=day_end,
            end_at__gt=day_start,
        ).only("id", "start_at", "end_at")
    )

    slots: list[dict[str, Any]] = []
    for sched in schedules:
        cursor = datetime.combine(parsed_date, sched.start_time, tzinfo=IST_ZONE)
        window_end = datetime.combine(parsed_date, sched.end_time, tzinfo=IST_ZONE)
        delta = timedelta(minutes=sched.slot_duration_minutes)
        while cursor + delta <= window_end:
            slot_end = cursor + delta
            is_booked = any(
                appt.start_at < slot_end and cursor < appt.end_at
                for appt in active_appointments
            )
            if not doctor.is_available_for_booking:
                slot_status = "blocked"
                remaining = 0
            elif is_booked:
                slot_status = "booked"
                remaining = 0
            else:
                slot_status = "available"
                remaining = 1

            slots.append(
                {
                    "schedule_id": str(sched.id),
                    "start_at": cursor.astimezone(UTC).isoformat(),
                    "end_at": slot_end.astimezone(UTC).isoformat(),
                    "start_ist": cursor.strftime("%H:%M"),
                    "end_ist": slot_end.strftime("%H:%M"),
                    "status": slot_status,
                    "remaining_capacity": remaining,
                }
            )
            cursor = slot_end

    return {
        "doctor_id": str(doctor.id),
        "doctor_name": doctor.display_name,
        "department_id": str(doctor.department_id),
        "department_name": doctor.department.name,
        "date_ist": parsed_date.isoformat(),
        "timezone": "Asia/Kolkata",
        "slots": slots,
    }


def list_appointments_queryset(request):
    queryset = _appointment_detail_queryset()
    role_code, grant_dept_id = _caller_role_and_dept(request)
    if role_code == "R-03":
        doctor = _active_r03_doctor_profile(request)

        requested_doctor_id = (request.query_params.get("doctor_id") or "").strip()
        requested_doctor_uuid = (
            _parse_uuid_or_404(requested_doctor_id, "DoctorProfile")
            if requested_doctor_id
            else None
        )
        if requested_doctor_uuid:
            _enforce_r03_appointment_owner(
                request, doctor_profile_id=requested_doctor_uuid
            )

        queryset = queryset.filter(
            doctor_id=doctor.id,
            department_id=doctor.department_id,
            department__hospital_id=doctor.department.hospital_id,
        )
    elif role_code == "R-05":
        queryset = queryset.filter(department__hospital_id=_reception_hospital_id(request))

    date_raw = (request.query_params.get("date") or "").strip()
    if date_raw:
        parsed_date = parse_date(date_raw)
        if parsed_date is None:
            raise ValidationError({"date": ["date must be YYYY-MM-DD format."]})
        queryset = queryset.filter(appointment_date=parsed_date)

    doctor_raw = (request.query_params.get("doctor_id") or "").strip()
    if doctor_raw:
        queryset = queryset.filter(doctor_id=_parse_uuid_or_404(doctor_raw, "Doctor"))

    dept_raw = (request.query_params.get("department_id") or "").strip()
    if dept_raw:
        dept_uuid = _parse_uuid_or_404(dept_raw, "Department")
        _enforce_r03_department_scope(request, target_department_id=dept_uuid)
        queryset = queryset.filter(department_id=dept_uuid)

    pat_raw = (request.query_params.get("patient_id") or "").strip()
    if pat_raw:
        queryset = queryset.filter(patient_id=_parse_uuid_or_404(pat_raw, "Patient"))

    status_raw = (request.query_params.get("status") or "").strip()
    if status_raw:
        if status_raw not in AppointmentStatus.values:
            raise ValidationError({"status": [f"Unsupported status '{status_raw}'."]})
        queryset = queryset.filter(status=status_raw)

    search = (request.query_params.get("search") or "").strip()
    if search:
        queryset = queryset.filter(
            Q(appointment_number__icontains=search)
            | Q(patient__uhid__icontains=search)
            | Q(patient__first_name__icontains=search)
            | Q(patient__last_name__icontains=search)
            | Q(doctor__user__first_name__icontains=search)
            | Q(doctor__user__last_name__icontains=search)
        )

    ordering = parse_ordering_param(
        request, allowed=APPOINTMENT_ALLOWED_ORDERINGS, default="start_at"
    )
    return queryset.order_by(ordering, "id")


def get_appointment_detail_or_404(request, appointment_id_raw: str) -> Appointment:
    appt_uuid = _parse_uuid_or_404(appointment_id_raw, "Appointment")
    appt = _appointment_detail_queryset().filter(id=appt_uuid).first()
    if appt is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Appointment was not found.",
            status_code=404,
        )
    _enforce_r03_department_scope(request, target_department_id=appt.department_id)
    _enforce_r03_appointment_owner(request, doctor_profile_id=appt.doctor_id)
    _enforce_reception_hospital_scope(request, hospital_id=appt.department.hospital_id)
    return appt


def _validate_appointment_booking_resources(*, doctor_id, department_id, start_at, end_at=None, service_code="", booking_source="counter"):
    """Validate scheduling resources without requiring a clinical Patient identity."""
    doctor = DoctorProfile.objects.select_related("department", "default_service").filter(id=doctor_id).first()
    if doctor is None:
        raise NextCareApiError(code="RESOURCE_NOT_FOUND", message="Doctor profile was not found.", status_code=404)
    department = Department.objects.filter(id=department_id, is_active=True).first()
    if department is None or doctor.department_id != department.id:
        raise NextCareApiError(code="VALIDATION_ERROR", message="Doctor and department do not match.", status_code=400)
    service, resolved_service_code = _validate_configured_service(raw_service_code=service_code, department=department, doctor=doctor)
    schedule, resolved_start, resolved_end, ist_date = _resolve_schedule_and_slot_window(
        doctor=doctor, department=department, start_at=start_at, end_at=end_at, booking_source=booking_source
    )
    return {"doctor": doctor, "department": department, "service": service, "service_code": resolved_service_code, "schedule": schedule, "start_at": resolved_start, "end_at": resolved_end, "appointment_date": ist_date}


def _persist_appointment_booking(
    request,
    *,
    actor_user: User,
    actor_role_code: str,
    patient: Patient | None,
    portal_user: User | None,
    doctor: DoctorProfile,
    validated_data: dict[str, Any],
    shared: dict[str, Any],
    status: str,
    audit_action: str,
    notification_template_code: str | None,
    occurred_at: datetime,
) -> dict[str, Any]:
    """Persist a validated booking inside the caller's transaction and audit it."""
    start_at = shared["start_at"]
    end_at = shared["end_at"]
    department = shared["department"]
    if patient is None and portal_user is None:
        raise NextCareApiError(
            code="APPOINTMENT_IDENTITY_REQUIRED",
            message="A verified booking identity is required.",
            status_code=403,
        )

    overlap_exists = Appointment.objects.filter(
        doctor=doctor,
        status__in=ACTIVE_APPOINTMENT_STATUSES,
        start_at__lt=end_at,
        end_at__gt=start_at,
    ).exists()
    if overlap_exists:
        raise NextCareApiError(
            code="APPOINTMENT_SLOT_UNAVAILABLE",
            message="Selected doctor slot overlaps an existing active booking.",
            status_code=409,
            details={"doctor_id": str(doctor.id), "start_at": start_at.isoformat()},
        )

    appointment_number, _, _ = allocate_sequence_number(
        "APPOINTMENT", default_prefix="APT", default_padding=6
    )
    appointment = Appointment(
        appointment_number=appointment_number,
        patient=patient,
        portal_user=portal_user,
        doctor=doctor,
        department=department,
        schedule=shared["schedule"],
        service=shared["service"],
        service_code=shared["service_code"],
        appointment_date=shared["appointment_date"],
        start_at=start_at,
        end_at=end_at,
        visit_type=validated_data["visit_type"],
        booking_source=validated_data["booking_source"],
        status=status,
        remarks=validated_data["remarks"],
        booked_by=actor_user,
    )
    appointment.full_clean()
    try:
        with transaction.atomic():
            appointment.save()
    except IntegrityError as exc:
        if _is_exclusion_overlap_error(exc):
            raise NextCareApiError(
                code="APPOINTMENT_SLOT_UNAVAILABLE",
                message="Selected doctor slot overlaps an existing active booking.",
                status_code=409,
                details={"doctor_id": str(doctor.id), "start_at": start_at.isoformat()},
            ) from exc
        raise

    appointment = _appointment_detail_queryset().get(id=appointment.id)
    detail = AppointmentDetailSerializer(appointment).data
    after_snapshot = {
        "appointment_number": appointment.appointment_number,
        "patient_id": str(patient.id) if patient else None,
        "doctor_id": str(doctor.id),
        "department_id": str(department.id),
        "start_at": start_at.isoformat(),
        "end_at": end_at.isoformat(),
        "booking_source": appointment.booking_source,
        "visit_type": appointment.visit_type,
        "service_code": appointment.service_code,
        "status": appointment.status,
    }
    if portal_user is not None:
        after_snapshot["portal_user_id"] = str(portal_user.id)
    record_audit_event(
        request=request,
        actor_user=actor_user,
        actor_role_code=actor_role_code,
        action=audit_action,
        module_code="FR-APT",
        resource_type="Appointment",
        resource_id=appointment.id,
        outcome=AuditOutcome.SUCCESS,
        after_snapshot=after_snapshot,
    )
    if notification_template_code:
        _emit_appointment_notification_outbox(
            appointment=appointment,
            template_code=notification_template_code,
            correlation_id=getattr(request, "request_id", None),
            occurred_at=occurred_at,
        )
    return detail


def book_appointment(
    request, validated_data: dict[str, Any], *, raw_idempotency_key: str | None
) -> AppointmentMutationResult:
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)

    request_sha256 = compute_request_sha256(
        {
            "patient_id": str(validated_data["patient_id"]),
            "doctor_id": str(validated_data["doctor_id"]),
            "department_id": str(validated_data["department_id"]),
            "start_at": validated_data["start_at"].isoformat(),
            "end_at": (
                validated_data["end_at"].isoformat()
                if validated_data.get("end_at") is not None
                else None
            ),
            "visit_type": validated_data["visit_type"],
            "booking_source": validated_data["booking_source"],
            "remarks": validated_data["remarks"],
            "service_code": validated_data["service_code"],
        }
    )

    lease = acquire_idempotency_lease(
        scope="FR-APT:book",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return AppointmentMutationResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()

    def _attempt_book() -> dict[str, Any]:
        with transaction.atomic():
            doctor = (
                DoctorProfile.objects.select_for_update(of=("self",))
                .select_related("user", "department", "default_service")
                .filter(id=validated_data["doctor_id"])
                .first()
            )
            if doctor is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Doctor profile was not found.",
                    status_code=404,
                )

            _enforce_reception_hospital_scope(
                request, hospital_id=doctor.department.hospital_id
            )

            patient, department = _assert_bookable_patient_and_department(
                patient_id=validated_data["patient_id"],
                doctor=doctor,
                department_id=validated_data["department_id"],
            )
            shared = _validate_appointment_booking_resources(
                doctor_id=doctor.id, department_id=department.id,
                start_at=validated_data["start_at"], end_at=validated_data.get("end_at"),
                service_code=validated_data["service_code"], booking_source=validated_data["booking_source"],
            )

            detail = _persist_appointment_booking(
                request,
                actor_user=actor_user,
                actor_role_code=role_code,
                patient=patient,
                portal_user=None,
                doctor=doctor,
                validated_data=validated_data,
                shared=shared,
                status=AppointmentStatus.CONFIRMED,
                audit_action="appointment.booked",
                notification_template_code="apt_confirmed",
                occurred_at=now,
            )
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=detail,
            )
            return detail

    try:
        detail = _run_with_pg_retry(_attempt_book)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return AppointmentMutationResult(status_code=201, payload=detail)


def create_preregistration_appointment(
    request, validated_data: dict[str, Any], *, raw_idempotency_key: str | None
) -> AppointmentMutationResult:
    """Create an account-owned request after restricted-session authorization."""
    from apps.iam.models import PatientEnrollmentChallenge, PatientEnrollmentPurpose
    from apps.iam.services import (
        PatientEnrollmentError,
        require_verified_patient_enrollment,
    )

    actor_user = getattr(request, "user", None)
    if not actor_user or not getattr(actor_user, "is_authenticated", False):
        raise NextCareApiError(
            code="AUTHENTICATION_REQUIRED",
            message="Authentication is required.",
            status_code=401,
        )
    if any(key in validated_data for key in ("patient_id", "portal_user", "portal_user_id", "hospital_id")):
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Pre-registration booking does not accept patient, account, or hospital ownership fields.",
            status_code=400,
        )

    if Patient.objects.filter(portal_user_id=actor_user.id).exists():
        _audit_restricted_appointment_denial(
            request, reason="linked_patient_must_use_clinical_booking"
        )
        raise NextCareApiError(
            code="CLINICAL_BOOKING_REQUIRED",
            message="Linked patients must use the existing clinical appointment workflow.",
            status_code=403,
        )

    def _verified_challenge(user: User):
        try:
            challenge = require_verified_patient_enrollment(user)
        except PatientEnrollmentError as exc:
            raise NextCareApiError(
                code="PATIENT_ENROLLMENT_REQUIRED",
                message="Active verified patient enrollment is required.",
                status_code=403,
            ) from exc
        normalized_phone = "".join(character for character in str(user.phone or "") if character.isdigit())
        if (
            not challenge.hospital_id
            or not normalized_phone
            or challenge.enrollment_identifier != normalized_phone
            or str(user.username) != challenge.enrollment_identifier
        ):
            raise NextCareApiError(
                code="PATIENT_ENROLLMENT_REQUIRED",
                message="Patient enrollment identity or hospital scope is not eligible for booking.",
                status_code=403,
            )
        return challenge

    _restricted_patient_hospital(request)
    try:
        initial_challenge = _verified_challenge(actor_user)
    except NextCareApiError as exc:
        _audit_restricted_appointment_denial(
            request,
            reason=f"preregistration_enrollment_denied:{exc.code}",
        )
        raise
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    booking_data = {
        "doctor_id": str(validated_data["doctor_id"]),
        "department_id": str(validated_data["department_id"]),
        "start_at": validated_data["start_at"].isoformat(),
        "end_at": validated_data["end_at"].isoformat() if validated_data.get("end_at") else None,
        "visit_type": validated_data.get("visit_type", VisitType.NEW),
        "booking_source": BookingSource.PORTAL,
        "remarks": (validated_data.get("remarks") or "").strip(),
        "service_code": (validated_data.get("service_code") or "").strip(),
        "hospital_id": str(initial_challenge.hospital_id),
    }
    request_sha256 = compute_request_sha256(booking_data)
    lease = acquire_idempotency_lease(
        scope=f"FR-APT:preregistration:{actor_user.id}",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return AppointmentMutationResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()

    def _attempt_request() -> dict[str, Any]:
        with transaction.atomic():
            locked_user = User.objects.select_for_update().filter(id=actor_user.id).first()
            if locked_user is None:
                raise NextCareApiError(
                    code="PATIENT_ENROLLMENT_REQUIRED",
                    message="Active verified patient enrollment is required.",
                    status_code=403,
                )
            challenge = _verified_challenge(locked_user)
            locked_challenge = (
                PatientEnrollmentChallenge.objects.select_for_update()
                .filter(
                    id=challenge.id,
                    enrolled_user=locked_user,
                    purpose=PatientEnrollmentPurpose.ACCOUNT_ENROLLMENT,
                    delivery_status="submitted",
                    verified_at__isnull=False,
                    invalidated_at__isnull=True,
                    revoked_at__isnull=True,
                    hospital_id=initial_challenge.hospital_id,
                )
                .first()
            )
            if locked_challenge is None:
                raise NextCareApiError(
                    code="PATIENT_ENROLLMENT_REQUIRED",
                    message="Active verified patient enrollment is required.",
                    status_code=403,
                )
            if Patient.objects.filter(portal_user_id=locked_user.id).exists():
                raise NextCareApiError(
                    code="CLINICAL_BOOKING_REQUIRED",
                    message="Linked patients must use the existing clinical appointment workflow.",
                    status_code=403,
                )

            doctor = (
                DoctorProfile.objects.select_for_update(of=("self",))
                .select_related("user", "department", "default_service")
                .filter(id=validated_data["doctor_id"])
                .first()
            )
            if doctor is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Doctor profile was not found.",
                    status_code=404,
                )
            shared = _validate_appointment_booking_resources(
                doctor_id=doctor.id,
                department_id=validated_data["department_id"],
                start_at=validated_data["start_at"],
                end_at=validated_data.get("end_at"),
                service_code=booking_data["service_code"],
                booking_source=BookingSource.PORTAL,
            )
            if shared["department"].hospital_id != locked_challenge.hospital_id:
                raise NextCareApiError(
                    code="HOSPITAL_SCOPE_DENIED",
                    message="Appointment resources are outside the enrolled hospital scope.",
                    status_code=403,
                )
            if Appointment.objects.filter(
                portal_user=locked_user,
                doctor=doctor,
                status__in=(*ACTIVE_APPOINTMENT_STATUSES, AppointmentStatus.REQUESTED),
                start_at__lt=shared["end_at"],
                end_at__gt=shared["start_at"],
            ).exists():
                raise NextCareApiError(
                    code="APPOINTMENT_DUPLICATE_REQUEST",
                    message="This account already has an active or pending request for the selected slot.",
                    status_code=409,
                )

            persisted_data = {
                **validated_data,
                "booking_source": BookingSource.PORTAL,
                "visit_type": validated_data.get("visit_type", VisitType.NEW),
                "remarks": booking_data["remarks"],
            }
            detail = _persist_appointment_booking(
                request,
                actor_user=locked_user,
                actor_role_code="R-14",
                patient=None,
                portal_user=locked_user,
                doctor=doctor,
                validated_data=persisted_data,
                shared=shared,
                status=AppointmentStatus.REQUESTED,
                audit_action="appointment.requested",
                notification_template_code="apt_requested",
                occurred_at=now,
            )
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=detail,
            )
            return detail

    try:
        detail = _run_with_pg_retry(_attempt_request)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        _audit_restricted_appointment_denial(
            request,
            reason=f"preregistration_request_denied:{err_code}",
        )
        raise
    return AppointmentMutationResult(status_code=201, payload=detail)


def cancel_preregistration_own_appointment(
    request,
    *,
    appointment_id_raw: str,
    reason: str,
    raw_idempotency_key: str | None,
) -> AppointmentMutationResult:
    """Cancel only the authenticated restricted account's unlinked appointment."""
    from apps.iam.services import (
        PatientEnrollmentError,
        require_verified_patient_enrollment,
    )

    actor = request.user
    hospital_id = _restricted_patient_hospital(request)
    if Patient.objects.filter(portal_user_id=actor.id).exists():
        raise NextCareApiError(
            code="CLINICAL_BOOKING_REQUIRED",
            message="Linked patients must use the existing clinical appointment workflow.",
            status_code=403,
        )
    try:
        enrollment = require_verified_patient_enrollment(actor)
    except PatientEnrollmentError as exc:
        raise NextCareApiError(
            code="PATIENT_ENROLLMENT_REQUIRED",
            message="Active verified Patient enrollment is required.",
            status_code=403,
        ) from exc
    if enrollment.hospital_id != hospital_id:
        raise NextCareApiError(
            code="HOSPITAL_SCOPE_DENIED",
            message="Patient appointment is outside the enrolled hospital.",
            status_code=403,
        )

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    appointment_id = _parse_uuid_or_404(appointment_id_raw, "Appointment")
    reason_clean = (reason or "").strip()
    if not reason_clean:
        raise ValidationError({"reason": ["Cancellation reason cannot be blank."]})
    request_sha256 = compute_request_sha256(
        {"portal_user_id": str(actor.id), "appointment_id": str(appointment_id), "reason": reason_clean}
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-APT:restricted_cancel:{actor.id}:{appointment_id}",
        actor_user=actor,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return AppointmentMutationResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()

    def _attempt_cancel():
        with transaction.atomic():
            appointment = (
                Appointment.objects.select_for_update(of=("self",))
                .select_related("doctor", "department", "portal_user")
                .filter(
                    id=appointment_id,
                    portal_user_id=actor.id,
                    patient__isnull=True,
                    department__hospital_id=hospital_id,
                )
                .first()
            )
            if appointment is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND", message="Appointment was not found.", status_code=404
                )
            if appointment.status not in (AppointmentStatus.REQUESTED, AppointmentStatus.CONFIRMED):
                raise NextCareApiError(
                    code="APPOINTMENT_INVALID_TRANSITION",
                    message=f"Appointment with status '{appointment.status}' cannot be cancelled from Patient Portal.",
                    status_code=409,
                )
            before = {"status": appointment.status, "version": appointment.version}
            appointment.status = AppointmentStatus.CANCELLED
            appointment.cancel_reason = reason_clean
            appointment.cancelled_by = actor
            appointment.cancelled_at = now
            appointment.version += 1
            appointment.save(
                update_fields=[
                    "status", "cancel_reason", "cancelled_by", "cancelled_at", "version", "updated_at"
                ]
            )
            from .serializers import PreRegistrationAppointmentStatusSerializer

            response = PreRegistrationAppointmentStatusSerializer(appointment).data
            record_audit_event(
                request=request,
                actor_user=actor,
                actor_role_code="R-14",
                action="appointment.cancelled",
                module_code="FR-APT",
                resource_type="Appointment",
                resource_id=appointment.id,
                outcome=AuditOutcome.SUCCESS,
                before_snapshot=before,
                after_snapshot={"status": appointment.status, "version": appointment.version},
                reason=reason_clean,
            )
            _emit_appointment_notification_outbox(
                appointment=appointment,
                template_code="apt_cancelled",
                correlation_id=getattr(request, "request_id", None),
                occurred_at=now,
            )
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=response,
            )
            return response

    try:
        response = _run_with_pg_retry(_attempt_cancel)
    except Exception as exc:
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(getattr(exc, "code", None) or type(exc).__name__),
        )
        _audit_restricted_appointment_denial(
            request, reason=f"preregistration_cancel_denied:{getattr(exc, 'code', type(exc).__name__)}", resource_id=appointment_id
        )
        raise
    return AppointmentMutationResult(status_code=200, payload=response)


def reschedule_appointment(
    request,
    appointment_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> AppointmentMutationResult:
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    appt_uuid = _parse_uuid_or_404(appointment_id_raw, "Appointment")
    get_appointment_detail_or_404(request, appointment_id_raw)
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)

    request_sha256 = compute_request_sha256(
        {
            "appointment_id": str(appt_uuid),
            "new_doctor_id": (
                str(validated_data["new_doctor_id"])
                if validated_data.get("new_doctor_id")
                else None
            ),
            "new_department_id": (
                str(validated_data["new_department_id"])
                if validated_data.get("new_department_id")
                else None
            ),
            "new_start_at": validated_data["new_start_at"].isoformat(),
            "new_end_at": (
                validated_data["new_end_at"].isoformat()
                if validated_data.get("new_end_at") is not None
                else None
            ),
            "reason": validated_data.get("reason", ""),
            "service_code": validated_data.get("service_code", ""),
        }
    )

    lease = acquire_idempotency_lease(
        scope=f"FR-APT:reschedule:{appt_uuid}",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return AppointmentMutationResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()

    def _attempt_reschedule() -> dict[str, Any]:
        with transaction.atomic():
            appt = (
                Appointment.objects.select_for_update(of=("self",))
                .select_related("patient", "portal_user", "doctor", "department", "service")
                .filter(id=appt_uuid)
                .first()
            )
            if appt is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Appointment was not found.",
                    status_code=404,
                )

            target_doctor_id = validated_data.get("new_doctor_id") or appt.doctor_id
            doctor_ids_to_lock = sorted(
                {appt.doctor_id, target_doctor_id}, key=lambda x: str(x)
            )
            locked_doctors = {
                d.id: d
                for d in DoctorProfile.objects.select_for_update(of=("self",))
                .select_related("user", "department", "default_service")
                .filter(id__in=doctor_ids_to_lock)
                .order_by("id")
            }
            new_doctor = locked_doctors.get(target_doctor_id)
            if new_doctor is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Target doctor profile was not found.",
                    status_code=404,
                )

            if appt.status not in RESCHEDULABLE_APPOINTMENT_STATUSES:
                raise NextCareApiError(
                    code="APPOINTMENT_INVALID_TRANSITION",
                    message=(
                        f"Appointment with status '{appt.status}' cannot be rescheduled."
                    ),
                    status_code=409,
                )

            target_department_id = (
                validated_data.get("new_department_id") or new_doctor.department_id
            )
            if appt.patient_id is not None:
                _, target_department = _assert_bookable_patient_and_department(
                    patient_id=appt.patient_id,
                    doctor=new_doctor,
                    department_id=target_department_id,
                )
            else:
                if appt.portal_user_id is None:
                    raise NextCareApiError(
                        code="APPOINTMENT_IDENTITY_REQUIRED",
                        message="Appointment account ownership is unavailable.",
                        status_code=409,
                    )
                from apps.iam.services import (
                    PatientEnrollmentError,
                    require_verified_patient_enrollment,
                )

                try:
                    require_verified_patient_enrollment(
                        appt.portal_user, hospital=appt.department.hospital
                    )
                except PatientEnrollmentError as exc:
                    raise NextCareApiError(
                        code="PATIENT_ENROLLMENT_REQUIRED",
                        message="The pre-registration account is no longer eligible for rescheduling.",
                        status_code=409,
                    ) from exc
                if Patient.objects.filter(portal_user_id=appt.portal_user_id).exists():
                    raise NextCareApiError(
                        code="CLINICAL_BOOKING_REQUIRED",
                        message="Linked patients must use the existing clinical appointment workflow.",
                        status_code=409,
                    )
                target_department = _assert_bookable_department_and_doctor(
                    doctor=new_doctor, department_id=target_department_id
                )
                if target_department.hospital_id != appt.department.hospital_id:
                    raise NextCareApiError(
                        code="HOSPITAL_SCOPE_DENIED",
                        message="Pre-registration appointment cannot be moved to another hospital.",
                        status_code=403,
                    )
            resched_service, resched_service_code = _validate_reschedule_service(
                appt=appt,
                explicit_service_code=validated_data.get("service_code", ""),
                target_department=target_department,
            )

            new_end_input = validated_data.get("new_end_at")
            if new_end_input is None:
                preserved_duration = appt.end_at - appt.start_at
                new_end_input = validated_data["new_start_at"] + preserved_duration

            schedule, start_at, end_at, ist_date = _resolve_schedule_and_slot_window(
                doctor=new_doctor,
                department=target_department,
                start_at=validated_data["new_start_at"],
                end_at=new_end_input,
                booking_source=appt.booking_source,
            )

            overlap_exists = (
                Appointment.objects.filter(
                    doctor=new_doctor,
                    status__in=ACTIVE_APPOINTMENT_STATUSES,
                    start_at__lt=end_at,
                    end_at__gt=start_at,
                )
                .exclude(id=appt.id)
                .exists()
            )
            if overlap_exists:
                raise NextCareApiError(
                    code="APPOINTMENT_SLOT_UNAVAILABLE",
                    message="Selected reschedule slot overlaps an existing active booking.",
                    status_code=409,
                    details={
                        "doctor_id": str(new_doctor.id),
                        "start_at": start_at.isoformat(),
                    },
                )

            before_snapshot = {
                "doctor_id": str(appt.doctor_id),
                "department_id": str(appt.department_id),
                "start_at": appt.start_at.isoformat(),
                "end_at": appt.end_at.isoformat(),
                "service_code": appt.service_code,
                "status": appt.status,
                "version": appt.version,
            }

            appt.doctor = new_doctor
            appt.department = target_department
            appt.schedule = schedule
            appt.service = resched_service
            appt.service_code = resched_service_code
            appt.appointment_date = ist_date
            appt.start_at = start_at
            appt.end_at = end_at
            if validated_data.get("reason"):
                appt.remarks = validated_data["reason"]
            appt.version += 1
            appt.full_clean()
            try:
                with transaction.atomic():
                    appt.save()
            except IntegrityError as exc:
                if _is_exclusion_overlap_error(exc):
                    raise NextCareApiError(
                        code="APPOINTMENT_SLOT_UNAVAILABLE",
                        message="Selected reschedule slot overlaps an existing active booking.",
                        status_code=409,
                        details={
                            "doctor_id": str(new_doctor.id),
                            "start_at": start_at.isoformat(),
                        },
                    ) from exc
                raise

            appt = _appointment_detail_queryset().get(id=appt.id)
            detail = AppointmentDetailSerializer(appt).data

            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action="appointment.rescheduled",
                module_code="FR-APT",
                resource_type="Appointment",
                resource_id=appt.id,
                outcome=AuditOutcome.SUCCESS,
                before_snapshot=before_snapshot,
                after_snapshot={
                    "patient_id": str(appt.patient_id),
                    "doctor_id": str(appt.doctor_id),
                    "department_id": str(appt.department_id),
                    "start_at": appt.start_at.isoformat(),
                    "end_at": appt.end_at.isoformat(),
                    "service_code": appt.service_code,
                    "status": appt.status,
                    "version": appt.version,
                },
                reason=validated_data.get("reason", ""),
            )
            _emit_appointment_notification_outbox(
                appointment=appt,
                template_code="apt_rescheduled",
                correlation_id=getattr(request, "request_id", None),
                occurred_at=now,
            )
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=detail,
            )
            return detail

    try:
        detail = _run_with_pg_retry(_attempt_reschedule)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return AppointmentMutationResult(status_code=200, payload=detail)


def cancel_appointment(
    request,
    appointment_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> AppointmentMutationResult:
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    appt_uuid = _parse_uuid_or_404(appointment_id_raw, "Appointment")
    get_appointment_detail_or_404(request, appointment_id_raw)
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)

    reason_clean = (validated_data.get("reason") or "").strip()
    if not reason_clean:
        raise ValidationError({"reason": ["Cancellation reason cannot be blank."]})

    request_sha256 = compute_request_sha256(
        {"appointment_id": str(appt_uuid), "reason": reason_clean}
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-APT:cancel:{appt_uuid}",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return AppointmentMutationResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()

    def _attempt_cancel() -> dict[str, Any]:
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

            if appt.status not in CANCELLABLE_APPOINTMENT_STATUSES:
                raise NextCareApiError(
                    code="APPOINTMENT_INVALID_TRANSITION",
                    message=(
                        f"Appointment with status '{appt.status}' cannot be cancelled."
                    ),
                    status_code=409,
                )

            before_snapshot = {"status": appt.status, "version": appt.version}

            appt.status = AppointmentStatus.CANCELLED
            appt.cancel_reason = reason_clean
            appt.cancelled_by = actor_user
            appt.cancelled_at = now
            appt.version += 1
            appt.save(
                update_fields=[
                    "status",
                    "cancel_reason",
                    "cancelled_by",
                    "cancelled_at",
                    "version",
                    "updated_at",
                ]
            )

            appt = _appointment_detail_queryset().get(id=appt.id)
            detail = AppointmentDetailSerializer(appt).data

            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action="appointment.cancelled",
                module_code="FR-APT",
                resource_type="Appointment",
                resource_id=appt.id,
                outcome=AuditOutcome.SUCCESS,
                before_snapshot=before_snapshot,
                after_snapshot={
                    "patient_id": str(appt.patient_id),
                    "status": appt.status,
                    "cancel_reason": appt.cancel_reason,
                    "cancelled_at": appt.cancelled_at.isoformat() if appt.cancelled_at else None,
                    "version": appt.version,
                },
                reason=reason_clean,
            )
            _emit_appointment_notification_outbox(
                appointment=appt,
                template_code="apt_cancelled",
                correlation_id=getattr(request, "request_id", None),
                occurred_at=now,
            )
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=detail,
            )
            return detail

    try:
        detail = _run_with_pg_retry(_attempt_cancel)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return AppointmentMutationResult(status_code=200, payload=detail)



def _assert_no_overlapping_doctor_schedule(
    *,
    doctor: DoctorProfile,
    weekday: int,
    start_time: dt_time,
    end_time: dt_time,
    slot_duration_minutes: int,
    effective_from: date,
    effective_to: date | None,
    is_active: bool,
    exclude_schedule_id: uuid.UUID | None = None,
) -> None:
    window_minutes = (end_time.hour * 60 + end_time.minute) - (
        start_time.hour * 60 + start_time.minute
    )
    if window_minutes < slot_duration_minutes:
        raise NextCareApiError(
            code="VALIDATION_ERROR",
            message="Schedule window duration must be at least one slot_duration_minutes.",
            status_code=400,
            field_errors={
                "slot_duration_minutes": [
                    "slot_duration_minutes cannot exceed total schedule window length."
                ]
            },
        )
    if not is_active:
        return

    siblings = DoctorSchedule.objects.filter(
        doctor=doctor,
        weekday=weekday,
        is_active=True,
        start_time__lt=end_time,
        end_time__gt=start_time,
    )
    if exclude_schedule_id is not None:
        siblings = siblings.exclude(id=exclude_schedule_id)
    siblings = siblings.filter(
        Q(effective_to__isnull=True) | Q(effective_to__gte=effective_from)
    )
    if effective_to is not None:
        siblings = siblings.filter(effective_from__lte=effective_to)
    if siblings.exists():
        raise NextCareApiError(
            code="SCHEDULE_WINDOW_OVERLAP",
            message="Doctor already has an overlapping active schedule on this weekday and date range.",
            status_code=409,
        )


def _doctor_profile_queryset():
    return DoctorProfile.objects.select_related(
        "user", "department", "specialization", "default_service"
    ).prefetch_related(
        Prefetch(
            "schedules",
            queryset=DoctorSchedule.objects.order_by("weekday", "start_time"),
        )
    )


def _user_has_active_r03_role(
    *, user: User, department_id: uuid.UUID
) -> bool:
    now = timezone.now()
    return (
        UserRole.objects.filter(
            user=user,
            role__code="R-03",
            is_active=True,
            valid_from__lte=now,
        )
        .filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now))
        .filter(Q(department_id=department_id) | Q(department__isnull=True))
        .exists()
    )


def list_eligible_doctor_staff(request):
    now = timezone.now()
    qs = (
        User.objects.filter(
            identity_type=IdentityType.STAFF,
            account_state=AccountState.ACTIVE,
            is_active=True,
            doctor_profile__isnull=True,
            user_roles__role__code="R-03",
            user_roles__is_active=True,
            user_roles__valid_from__lte=now,
        )
        .filter(
            Q(user_roles__valid_until__isnull=True)
            | Q(user_roles__valid_until__gt=now)
        )
        .distinct()
    )
    search = (request.query_params.get("search") or "").strip()
    if search:
        qs = qs.filter(
            Q(username__icontains=search)
            | Q(first_name__icontains=search)
            | Q(last_name__icontains=search)
        )
    return qs.order_by("first_name", "username")


def create_doctor_profile(
    request, validated_data: dict[str, Any], *, raw_idempotency_key: str | None
) -> AppointmentMutationResult:
    from .serializers import DoctorProfileSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)

    request_sha256 = compute_request_sha256(
        {
            "user_id": str(validated_data["user_id"]),
            "registration_number": validated_data["registration_number"],
            "department_id": str(validated_data["department_id"]),
            "specialization_id": (
                str(validated_data["specialization_id"])
                if validated_data.get("specialization_id")
                else None
            ),
            "consultation_duration_minutes": validated_data.get(
                "consultation_duration_minutes", 15
            ),
            "consultation_room_label": validated_data.get("consultation_room_label", ""),
            "default_service_code": validated_data.get("default_service_code", ""),
            "is_available_for_booking": validated_data.get(
                "is_available_for_booking", True
            ),
        }
    )
    lease = acquire_idempotency_lease(
        scope="FR-APT:doctor_profile:create",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return AppointmentMutationResult(status_code=200, payload=lease.cached_body or {})

    def _attempt() -> dict[str, Any]:
        with transaction.atomic():
            staff_user = (
                User.objects.select_for_update()
                .filter(id=validated_data["user_id"])
                .first()
            )
            if staff_user is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Staff user was not found.",
                    status_code=404,
                )
            if (
                staff_user.identity_type != IdentityType.STAFF
                or not staff_user.is_active
                or staff_user.account_state != AccountState.ACTIVE
            ):
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="Doctor profile requires an active staff user account.",
                    status_code=400,
                    field_errors={"user_id": ["User must be an active staff account."]},
                )
            if DoctorProfile.objects.filter(user=staff_user).exists():
                raise NextCareApiError(
                    code="DOCTOR_PROFILE_EXISTS",
                    message="A doctor profile already exists for this staff user.",
                    status_code=409,
                )

            reg_no = validated_data["registration_number"]
            if DoctorProfile.objects.filter(registration_number=reg_no).exists():
                raise NextCareApiError(
                    code="DUPLICATE_REGISTRATION_NUMBER",
                    message="Registration number is already assigned to another doctor.",
                    status_code=409,
                )

            dept = Department.objects.filter(
                id=validated_data["department_id"], is_active=True
            ).first()
            if dept is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Department was not found or is inactive.",
                    status_code=404,
                )
            _enforce_reception_hospital_scope(request, hospital_id=dept.hospital_id)
            if not dept.is_clinical:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="Doctor profile department must be a clinical department.",
                    status_code=400,
                    field_errors={"department_id": ["Department must be clinical."]},
                )
            if not _user_has_active_r03_role(user=staff_user, department_id=dept.id):
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message=(
                        "Staff account must hold an active Doctor (R-03) role covering "
                        "the selected clinical department."
                    ),
                    status_code=400,
                    field_errors={
                        "user_id": [
                            "User must hold an active R-03 Doctor role for this department."
                        ]
                    },
                )

            spec = None
            if validated_data.get("specialization_id"):
                spec = Specialization.objects.filter(
                    id=validated_data["specialization_id"], is_active=True
                ).first()
                if spec is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Specialization was not found or is inactive.",
                        status_code=404,
                    )

            default_svc = None
            raw_svc_code = validated_data.get("default_service_code", "")
            if raw_svc_code:
                svc_candidate = ServiceCatalog.objects.filter(
                    service_code=raw_svc_code
                ).first()
                default_svc, _ = _validate_consultation_service_candidate(
                    service=svc_candidate,
                    code_label=raw_svc_code,
                    department=dept,
                    allow_inactive=False,
                )

            profile = DoctorProfile(
                user=staff_user,
                registration_number=reg_no,
                department=dept,
                specialization=spec,
                consultation_duration_minutes=validated_data.get(
                    "consultation_duration_minutes", 15
                ),
                consultation_room_label=validated_data.get(
                    "consultation_room_label", ""
                ),
                default_service=default_svc,
                is_available_for_booking=validated_data.get(
                    "is_available_for_booking", True
                ),
            )
            profile.full_clean()
            profile.save()
            profile = _doctor_profile_queryset().get(id=profile.id)
            detail = DoctorProfileSerializer(profile).data

            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action="doctor_profile.created",
                module_code="FR-APT",
                resource_type="DoctorProfile",
                resource_id=profile.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "user_id": str(staff_user.id),
                    "registration_number": profile.registration_number,
                    "department_id": str(dept.id),
                    "is_available_for_booking": profile.is_available_for_booking,
                },
            )
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=detail,
            )
            return detail

    try:
        detail = _run_with_pg_retry(_attempt)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return AppointmentMutationResult(status_code=201, payload=detail)


def update_doctor_profile(
    request, doctor_id_raw: str, validated_data: dict[str, Any]
) -> dict[str, Any]:
    from .serializers import DoctorProfileSerializer

    doctor_uuid = _parse_uuid_or_404(doctor_id_raw, "DoctorProfile")
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)

    with transaction.atomic():
        profile = (
            DoctorProfile.objects.select_for_update(of=("self",))
            .select_related("user", "department", "specialization", "default_service")
            .filter(id=doctor_uuid)
            .first()
        )
        if profile is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Doctor profile was not found.",
                status_code=404,
            )

        _enforce_reception_hospital_scope(
            request, hospital_id=profile.department.hospital_id
        )

        before_snapshot = {
            "registration_number": profile.registration_number,
            "department_id": str(profile.department_id),
            "specialization_id": str(profile.specialization_id)
            if profile.specialization_id
            else None,
            "consultation_duration_minutes": profile.consultation_duration_minutes,
            "consultation_room_label": profile.consultation_room_label or "",
            "default_service_code": profile.default_service.service_code
            if profile.default_service_id
            else "",
            "is_available_for_booking": profile.is_available_for_booking,
        }

        if "registration_number" in validated_data:
            reg_no = validated_data["registration_number"]
            if (
                DoctorProfile.objects.filter(registration_number=reg_no)
                .exclude(id=profile.id)
                .exists()
            ):
                raise NextCareApiError(
                    code="DUPLICATE_REGISTRATION_NUMBER",
                    message="Registration number is already assigned to another doctor.",
                    status_code=409,
                )
            profile.registration_number = reg_no

        target_dept = profile.department
        if (
            "department_id" in validated_data
            and validated_data["department_id"] != profile.department_id
        ):
            dept = Department.objects.filter(
                id=validated_data["department_id"], is_active=True
            ).first()
            if dept is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Department was not found or is inactive.",
                    status_code=404,
                )
            _enforce_reception_hospital_scope(request, hospital_id=dept.hospital_id)
            if not dept.is_clinical:
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message="Doctor profile department must be a clinical department.",
                    status_code=400,
                    field_errors={"department_id": ["Department must be clinical."]},
                )
            if not _user_has_active_r03_role(user=profile.user, department_id=dept.id):
                raise NextCareApiError(
                    code="VALIDATION_ERROR",
                    message=(
                        "Doctor account must hold an active Doctor (R-03) role covering "
                        "the target clinical department."
                    ),
                    status_code=400,
                    field_errors={
                        "department_id": [
                            "Doctor does not hold an active R-03 role in target department."
                        ]
                    },
                )
            if (
                DoctorSchedule.objects.filter(doctor=profile, is_active=True).exists()
                or Appointment.objects.filter(
                    doctor=profile, status__in=ACTIVE_APPOINTMENT_STATUSES
                ).exists()
            ):
                raise NextCareApiError(
                    code="DOCTOR_DEPARTMENT_CHANGE_BLOCKED",
                    message=(
                        "Deactivate active schedules and complete/cancel active appointments "
                        "before changing doctor department."
                    ),
                    status_code=409,
                )
            profile.department = dept
            target_dept = dept

        if "specialization_id" in validated_data:
            spec_id = validated_data["specialization_id"]
            if spec_id is None:
                profile.specialization = None
            else:
                spec = Specialization.objects.filter(id=spec_id, is_active=True).first()
                if spec is None:
                    raise NextCareApiError(
                        code="RESOURCE_NOT_FOUND",
                        message="Specialization was not found or is inactive.",
                        status_code=404,
                    )
                profile.specialization = spec

        if "consultation_duration_minutes" in validated_data:
            profile.consultation_duration_minutes = validated_data[
                "consultation_duration_minutes"
            ]
        if "consultation_room_label" in validated_data:
            profile.consultation_room_label = validated_data["consultation_room_label"]
        if "is_available_for_booking" in validated_data:
            profile.is_available_for_booking = validated_data["is_available_for_booking"]

        if "default_service_code" in validated_data:
            raw_code = validated_data["default_service_code"]
            if raw_code == "":
                profile.default_service = None
            else:
                svc = ServiceCatalog.objects.filter(service_code=raw_code).first()
                validated_svc, _ = _validate_consultation_service_candidate(
                    service=svc,
                    code_label=raw_code,
                    department=target_dept,
                    allow_inactive=False,
                )
                profile.default_service = validated_svc

        profile.full_clean()
        profile.save()
        profile = _doctor_profile_queryset().get(id=profile.id)

        record_audit_event(
            request=request,
            actor_user=actor_user,
            actor_role_code=role_code,
            action="doctor_profile.updated",
            module_code="FR-APT",
            resource_type="DoctorProfile",
            resource_id=profile.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot=before_snapshot,
            after_snapshot={
                "registration_number": profile.registration_number,
                "department_id": str(profile.department_id),
                "specialization_id": str(profile.specialization_id)
                if profile.specialization_id
                else None,
                "consultation_duration_minutes": profile.consultation_duration_minutes,
                "consultation_room_label": profile.consultation_room_label or "",
                "default_service_code": profile.default_service.service_code
                if profile.default_service_id
                else "",
                "is_available_for_booking": profile.is_available_for_booking,
            },
        )
        return DoctorProfileSerializer(profile).data


def list_doctor_schedules(request, doctor_id_raw: str):
    doctor_uuid = _parse_uuid_or_404(doctor_id_raw, "DoctorProfile")
    doctor = DoctorProfile.objects.filter(id=doctor_uuid).first()
    if doctor is None:
        raise NextCareApiError(
            code="RESOURCE_NOT_FOUND",
            message="Doctor profile was not found.",
            status_code=404,
        )
    _enforce_r03_department_scope(
        request, target_department_id=doctor.department_id, resource_type="DoctorSchedule"
    )
    _enforce_reception_hospital_scope(
        request, hospital_id=doctor.department.hospital_id
    )
    qs = DoctorSchedule.objects.filter(doctor=doctor).order_by("weekday", "start_time")
    active_only = parse_bool_param(request, "active_only")
    if active_only is not None:
        qs = qs.filter(is_active=active_only)
    return qs


def create_doctor_schedule(
    request,
    doctor_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> AppointmentMutationResult:
    from .serializers import DoctorScheduleSummarySerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    doctor_uuid = _parse_uuid_or_404(doctor_id_raw, "DoctorProfile")
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)

    request_sha256 = compute_request_sha256(
        {
            "doctor_id": str(doctor_uuid),
            "weekday": validated_data["weekday"],
            "start_time": validated_data["start_time"].strftime("%H:%M"),
            "end_time": validated_data["end_time"].strftime("%H:%M"),
            "slot_duration_minutes": validated_data.get("slot_duration_minutes", 15),
            "effective_from": validated_data["effective_from"].isoformat(),
            "effective_to": (
                validated_data["effective_to"].isoformat()
                if validated_data.get("effective_to")
                else None
            ),
            "is_active": validated_data.get("is_active", True),
        }
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-APT:doctor_schedule:create:{doctor_uuid}",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return AppointmentMutationResult(status_code=200, payload=lease.cached_body or {})

    def _attempt() -> dict[str, Any]:
        with transaction.atomic():
            doctor = (
                DoctorProfile.objects.select_for_update(of=("self",))
                .select_related("department")
                .filter(id=doctor_uuid)
                .first()
            )
            if doctor is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Doctor profile was not found.",
                    status_code=404,
                )
            _enforce_reception_hospital_scope(
                request, hospital_id=doctor.department.hospital_id
            )
            _assert_no_overlapping_doctor_schedule(
                doctor=doctor,
                weekday=validated_data["weekday"],
                start_time=validated_data["start_time"],
                end_time=validated_data["end_time"],
                slot_duration_minutes=validated_data.get("slot_duration_minutes", 15),
                effective_from=validated_data["effective_from"],
                effective_to=validated_data.get("effective_to"),
                is_active=validated_data.get("is_active", True),
            )
            sched = DoctorSchedule(
                doctor=doctor,
                department=doctor.department,
                weekday=validated_data["weekday"],
                start_time=validated_data["start_time"],
                end_time=validated_data["end_time"],
                slot_duration_minutes=validated_data.get("slot_duration_minutes", 15),
                effective_from=validated_data["effective_from"],
                effective_to=validated_data.get("effective_to"),
                is_active=validated_data.get("is_active", True),
            )
            sched.full_clean()
            sched.save()
            detail = DoctorScheduleSummarySerializer(sched).data

            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action="doctor_schedule.created",
                module_code="FR-APT",
                resource_type="DoctorSchedule",
                resource_id=sched.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "doctor_id": str(doctor.id),
                    "weekday": sched.weekday,
                    "start_time": sched.start_time.strftime("%H:%M"),
                    "end_time": sched.end_time.strftime("%H:%M"),
                    "slot_duration_minutes": sched.slot_duration_minutes,
                    "is_active": sched.is_active,
                },
            )
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=detail,
            )
            return detail

    try:
        detail = _run_with_pg_retry(_attempt)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return AppointmentMutationResult(status_code=201, payload=detail)


def update_doctor_schedule(
    request, schedule_id_raw: str, validated_data: dict[str, Any]
) -> dict[str, Any]:
    from .serializers import DoctorScheduleSummarySerializer

    sched_uuid = _parse_uuid_or_404(schedule_id_raw, "DoctorSchedule")
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)

    with transaction.atomic():
        target_doctor_id = (
            DoctorSchedule.objects.filter(id=sched_uuid)
            .values_list("doctor_id", flat=True)
            .first()
        )
        if target_doctor_id is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Doctor schedule was not found.",
                status_code=404,
            )
        # Lock DoctorProfile BEFORE DoctorSchedule to preserve global lock ordering
        DoctorProfile.objects.select_for_update(of=("self",)).get(id=target_doctor_id)
        sched = (
            DoctorSchedule.objects.select_for_update(of=("self",))
            .select_related("doctor", "department")
            .filter(id=sched_uuid)
            .first()
        )
        if sched is None:
            raise NextCareApiError(
                code="RESOURCE_NOT_FOUND",
                message="Doctor schedule was not found.",
                status_code=404,
            )
        _enforce_reception_hospital_scope(
            request, hospital_id=sched.department.hospital_id
        )

        before_snapshot = {
            "weekday": sched.weekday,
            "start_time": sched.start_time.strftime("%H:%M"),
            "end_time": sched.end_time.strftime("%H:%M"),
            "slot_duration_minutes": sched.slot_duration_minutes,
            "effective_from": sched.effective_from.isoformat(),
            "effective_to": sched.effective_to.isoformat() if sched.effective_to else None,
            "is_active": sched.is_active,
        }

        for field in (
            "weekday",
            "start_time",
            "end_time",
            "slot_duration_minutes",
            "effective_from",
            "effective_to",
            "is_active",
        ):
            if field in validated_data:
                setattr(sched, field, validated_data[field])

        if sched.end_time <= sched.start_time:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message="end_time must be strictly after start_time.",
                status_code=400,
                field_errors={"end_time": ["end_time must be strictly after start_time."]},
            )
        if sched.effective_to is not None and sched.effective_to < sched.effective_from:
            raise NextCareApiError(
                code="VALIDATION_ERROR",
                message="effective_to must be on or after effective_from.",
                status_code=400,
                field_errors={
                    "effective_to": ["effective_to must be on or after effective_from."]
                },
            )

        _assert_no_overlapping_doctor_schedule(
            doctor=sched.doctor,
            weekday=sched.weekday,
            start_time=sched.start_time,
            end_time=sched.end_time,
            slot_duration_minutes=sched.slot_duration_minutes,
            effective_from=sched.effective_from,
            effective_to=sched.effective_to,
            is_active=sched.is_active,
            exclude_schedule_id=sched.id,
        )

        sched.full_clean()
        sched.save()

        record_audit_event(
            request=request,
            actor_user=actor_user,
            actor_role_code=role_code,
            action="doctor_schedule.updated",
            module_code="FR-APT",
            resource_type="DoctorSchedule",
            resource_id=sched.id,
            outcome=AuditOutcome.SUCCESS,
            before_snapshot=before_snapshot,
            after_snapshot={
                "weekday": sched.weekday,
                "start_time": sched.start_time.strftime("%H:%M"),
                "end_time": sched.end_time.strftime("%H:%M"),
                "slot_duration_minutes": sched.slot_duration_minutes,
                "effective_from": sched.effective_from.isoformat(),
                "effective_to": sched.effective_to.isoformat()
                if sched.effective_to
                else None,
                "is_active": sched.is_active,
            },
        )
        return DoctorScheduleSummarySerializer(sched).data


def approve_appointment(
    request,
    appointment_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> AppointmentMutationResult:
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    appt_uuid = _parse_uuid_or_404(appointment_id_raw, "Appointment")
    get_appointment_detail_or_404(request, appointment_id_raw)
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)
    remarks_in = (validated_data.get("remarks") or "").strip()

    request_sha256 = compute_request_sha256(
        {"appointment_id": str(appt_uuid), "action": "approve", "remarks": remarks_in}
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-APT:approve:{appt_uuid}",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return AppointmentMutationResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()

    def _attempt_approve() -> dict[str, Any]:
        with transaction.atomic():
            appt = (
                Appointment.objects.select_for_update(of=("self",))
                .select_related(
                    "patient",
                    "patient__portal_user",
                    "portal_user",
                    "doctor",
                    "doctor__user",
                    "doctor__default_service",
                    "department",
                    "service",
                )
                .filter(id=appt_uuid)
                .first()
            )
            if appt is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Appointment was not found.",
                    status_code=404,
                )

            doctor = (
                DoctorProfile.objects.select_for_update(of=("self",))
                .select_related("user", "department", "default_service")
                .get(id=appt.doctor_id)
            )
            if appt.status != AppointmentStatus.REQUESTED:
                raise NextCareApiError(
                    code="APPOINTMENT_INVALID_TRANSITION",
                    message=(
                        f"Only pending 'requested' appointments can be approved "
                        f"(current status: '{appt.status}')."
                    ),
                    status_code=409,
                )

            if appt.patient_id is None:
                if appt.portal_user_id is None:
                    raise NextCareApiError(
                        code="APPOINTMENT_IDENTITY_REQUIRED",
                        message="A verified appointment account is required.",
                        status_code=409,
                    )
                from apps.iam.services import (
                    PatientEnrollmentError,
                    require_verified_patient_enrollment,
                )

                try:
                    enrollment = require_verified_patient_enrollment(
                        appt.portal_user, hospital=appt.department.hospital
                    )
                except PatientEnrollmentError as exc:
                    raise NextCareApiError(
                        code="PATIENT_ENROLLMENT_REQUIRED",
                        message="The pre-registration account is no longer eligible for approval.",
                        status_code=409,
                    ) from exc
                phone = "".join(
                    character for character in str(appt.portal_user.phone or "")
                    if character.isdigit()
                )
                if (
                    enrollment.consumed_at is None
                    or enrollment.enrollment_identifier != phone
                    or str(appt.portal_user.username) != enrollment.enrollment_identifier
                    or Patient.objects.filter(portal_user_id=appt.portal_user_id).exists()
                ):
                    raise NextCareApiError(
                        code="PATIENT_ENROLLMENT_REQUIRED",
                        message="The pre-registration account is no longer eligible for approval.",
                        status_code=409,
                    )
                department = _assert_bookable_department_and_doctor(
                    doctor=doctor, department_id=appt.department_id
                )
                if enrollment.hospital_id != department.hospital_id:
                    raise NextCareApiError(
                        code="HOSPITAL_SCOPE_DENIED",
                        message="Appointment request is outside its enrolled hospital scope.",
                        status_code=403,
                    )
            else:
                _, department = _assert_bookable_patient_and_department(
                    patient_id=appt.patient_id,
                    doctor=doctor,
                    department_id=appt.department_id,
                )
            service, service_code = _validate_reschedule_service(
                appt=appt,
                explicit_service_code="",
                target_department=department,
            )
            schedule, start_at, end_at, ist_date = _resolve_schedule_and_slot_window(
                doctor=doctor,
                department=department,
                start_at=appt.start_at,
                end_at=appt.end_at,
                booking_source=appt.booking_source,
            )

            overlap_exists = (
                Appointment.objects.filter(
                    doctor=doctor,
                    status__in=ACTIVE_APPOINTMENT_STATUSES,
                    start_at__lt=end_at,
                    end_at__gt=start_at,
                )
                .exclude(id=appt.id)
                .exists()
            )
            if overlap_exists:
                raise NextCareApiError(
                    code="APPOINTMENT_SLOT_UNAVAILABLE",
                    message="Requested doctor slot is no longer available.",
                    status_code=409,
                    details={
                        "doctor_id": str(doctor.id),
                        "start_at": start_at.isoformat(),
                    },
                )

            before_snapshot = {"status": appt.status, "version": appt.version}
            appt.schedule = schedule
            appt.service = service
            appt.service_code = service_code
            appt.appointment_date = ist_date
            appt.status = AppointmentStatus.CONFIRMED
            appt.approved_by = actor_user
            appt.approved_at = now
            if remarks_in:
                appt.remarks = remarks_in
            appt.version += 1
            appt.full_clean()
            try:
                with transaction.atomic():
                    appt.save()
            except IntegrityError as exc:
                if _is_exclusion_overlap_error(exc):
                    raise NextCareApiError(
                        code="APPOINTMENT_SLOT_UNAVAILABLE",
                        message="Requested doctor slot is no longer available.",
                        status_code=409,
                        details={
                            "doctor_id": str(doctor.id),
                            "start_at": start_at.isoformat(),
                        },
                    ) from exc
                raise

            appt = _appointment_detail_queryset().get(id=appt.id)
            detail = AppointmentDetailSerializer(appt).data

            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action="appointment.approved",
                module_code="FR-APT",
                resource_type="Appointment",
                resource_id=appt.id,
                outcome=AuditOutcome.SUCCESS,
                before_snapshot=before_snapshot,
                after_snapshot={
                    "status": appt.status,
                    "approved_by_id": str(actor_user.id),
                    "approved_at": now.isoformat(),
                    "version": appt.version,
                },
                reason=remarks_in,
            )
            _emit_appointment_notification_outbox(
                appointment=appt,
                template_code="apt_confirmed",
                correlation_id=getattr(request, "request_id", None),
                occurred_at=now,
            )
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=detail,
            )
            return detail

    try:
        detail = _run_with_pg_retry(_attempt_approve)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return AppointmentMutationResult(status_code=200, payload=detail)


def reject_appointment(
    request,
    appointment_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> AppointmentMutationResult:
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    appt_uuid = _parse_uuid_or_404(appointment_id_raw, "Appointment")
    get_appointment_detail_or_404(request, appointment_id_raw)
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)

    reason_clean = (validated_data.get("reason") or "").strip()
    if not reason_clean:
        raise ValidationError({"reason": ["Rejection reason cannot be blank."]})

    request_sha256 = compute_request_sha256(
        {"appointment_id": str(appt_uuid), "action": "reject", "reason": reason_clean}
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-APT:reject:{appt_uuid}",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return AppointmentMutationResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()

    def _attempt_reject() -> dict[str, Any]:
        with transaction.atomic():
            appt = (
                Appointment.objects.select_for_update(of=("self",))
                .select_related(
                    "patient", "patient__portal_user", "doctor", "doctor__user", "department"
                )
                .filter(id=appt_uuid)
                .first()
            )
            if appt is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Appointment was not found.",
                    status_code=404,
                )
            if appt.status != AppointmentStatus.REQUESTED:
                raise NextCareApiError(
                    code="APPOINTMENT_INVALID_TRANSITION",
                    message=(
                        f"Only pending 'requested' appointments can be rejected "
                        f"(current status: '{appt.status}')."
                    ),
                    status_code=409,
                )

            before_snapshot = {"status": appt.status, "version": appt.version}
            appt.status = AppointmentStatus.REJECTED
            appt.rejected_by = actor_user
            appt.rejected_at = now
            appt.reject_reason = reason_clean
            appt.version += 1
            appt.save(
                update_fields=[
                    "status",
                    "rejected_by",
                    "rejected_at",
                    "reject_reason",
                    "version",
                    "updated_at",
                ]
            )

            appt = _appointment_detail_queryset().get(id=appt.id)
            detail = AppointmentDetailSerializer(appt).data

            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action="appointment.rejected",
                module_code="FR-APT",
                resource_type="Appointment",
                resource_id=appt.id,
                outcome=AuditOutcome.SUCCESS,
                before_snapshot=before_snapshot,
                after_snapshot={
                    "status": appt.status,
                    "rejected_by_id": str(actor_user.id),
                    "rejected_at": now.isoformat(),
                    "reject_reason": reason_clean,
                    "version": appt.version,
                },
                reason=reason_clean,
            )
            _emit_appointment_notification_outbox(
                appointment=appt,
                template_code="apt_rejected",
                correlation_id=getattr(request, "request_id", None),
                occurred_at=now,
            )
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=detail,
            )
            return detail

    try:
        detail = _run_with_pg_retry(_attempt_reject)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return AppointmentMutationResult(status_code=200, payload=detail)


def mark_no_show_appointment(
    request,
    appointment_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> AppointmentMutationResult:
    from .models import ACTIVE_QUEUE_TOKEN_STATUSES, QueueToken

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    appt_uuid = _parse_uuid_or_404(appointment_id_raw, "Appointment")
    get_appointment_detail_or_404(request, appointment_id_raw)
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)
    reason_clean = (validated_data.get("reason") or "").strip()

    request_sha256 = compute_request_sha256(
        {"appointment_id": str(appt_uuid), "action": "no_show", "reason": reason_clean}
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-APT:no_show:{appt_uuid}",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return AppointmentMutationResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()

    def _attempt_no_show() -> dict[str, Any]:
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
            if appt.status != AppointmentStatus.CONFIRMED:
                raise NextCareApiError(
                    code="APPOINTMENT_INVALID_TRANSITION",
                    message=(
                        f"Only confirmed appointments can be marked no_show "
                        f"(current status: '{appt.status}')."
                    ),
                    status_code=409,
                )
            if QueueToken.objects.filter(
                appointment=appt, status__in=ACTIVE_QUEUE_TOKEN_STATUSES
            ).exists():
                raise NextCareApiError(
                    code="APPOINTMENT_INVALID_TRANSITION",
                    message="Checked-in appointment with active queue token cannot be marked no_show.",
                    status_code=409,
                )

            before_snapshot = {"status": appt.status, "version": appt.version}
            appt.status = AppointmentStatus.NO_SHOW
            if reason_clean:
                appt.remarks = reason_clean
            appt.version += 1
            appt.save(update_fields=["status", "remarks", "version", "updated_at"])

            appt = _appointment_detail_queryset().get(id=appt.id)
            detail = AppointmentDetailSerializer(appt).data

            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action="appointment.no_show",
                module_code="FR-APT",
                resource_type="Appointment",
                resource_id=appt.id,
                outcome=AuditOutcome.SUCCESS,
                before_snapshot=before_snapshot,
                after_snapshot={"status": appt.status, "version": appt.version},
                reason=reason_clean,
            )
            _emit_appointment_notification_outbox(
                appointment=appt,
                template_code="apt_no_show",
                correlation_id=getattr(request, "request_id", None),
                occurred_at=now,
            )
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=detail,
            )
            return detail

    try:
        detail = _run_with_pg_retry(_attempt_no_show)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return AppointmentMutationResult(status_code=200, payload=detail)


def queue_appointment_reminder(
    request,
    appointment_id_raw: str,
    validated_data: dict[str, Any],
    *,
    raw_idempotency_key: str | None,
) -> AppointmentMutationResult:
    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    appt_uuid = _parse_uuid_or_404(appointment_id_raw, "Appointment")
    get_appointment_detail_or_404(request, appointment_id_raw)
    actor_user = request.user
    role_code, _ = _caller_role_and_dept(request)

    channel = validated_data.get("channel", "in_app")
    note = (validated_data.get("note") or "").strip()

    request_sha256 = compute_request_sha256(
        {"appointment_id": str(appt_uuid), "channel": channel, "note": note}
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-APT:remind:{appt_uuid}",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return AppointmentMutationResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()

    def _attempt_remind() -> dict[str, Any]:
        with transaction.atomic():
            appt = (
                Appointment.objects.select_for_update(of=("self",))
                .select_related(
                    "patient",
                    "patient__portal_user",
                    "doctor",
                    "doctor__user",
                    "department",
                )
                .filter(id=appt_uuid)
                .first()
            )
            if appt is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Appointment was not found.",
                    status_code=404,
                )
            if appt.status != AppointmentStatus.CONFIRMED:
                raise NextCareApiError(
                    code="APPOINTMENT_INVALID_TRANSITION",
                    message="Reminders can only be queued for confirmed appointments.",
                    status_code=409,
                )

            _emit_appointment_notification_outbox(
                appointment=appt,
                template_code="apt_reminder",
                correlation_id=getattr(request, "request_id", None),
                occurred_at=now,
                reminder_key=idempotency_key,
            )
            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code=role_code,
                action="appointment.reminder_queued",
                module_code="FR-APT",
                resource_type="Appointment",
                resource_id=appt.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "appointment_number": appt.appointment_number,
                    "channel": channel,
                },
                reason=note,
            )
            payload = {
                "appointment_id": str(appt.id),
                "appointment_number": appt.appointment_number,
                "queued": True,
                "channel": channel,
                "outbox_event_type": "communications.notification_requested.v1",
                "template_code": "apt_reminder",
            }
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=payload,
            )
            return payload

    try:
        payload = _run_with_pg_retry(_attempt_remind)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return AppointmentMutationResult(status_code=200, payload=payload)


def get_appointment_history(request, appointment_id_raw: str) -> dict[str, Any]:
    appt = get_appointment_detail_or_404(request, appointment_id_raw)
    events = AuditEvent.objects.filter(
        resource_type="Appointment", resource_id=appt.id
    ).order_by("event_time")
    return {
        "appointment": AppointmentDetailSerializer(appt).data,
        "events": [
            {
                "id": str(ev.id),
                "action": ev.action,
                "outcome": ev.outcome,
                "actor_role_code": ev.actor_role_code,
                "occurred_at": ev.event_time.isoformat(),
                "reason": ev.reason,
                "before_snapshot": ev.before_snapshot,
                "after_snapshot": ev.after_snapshot,
            }
            for ev in events
        ],
    }


def list_patient_portal_doctors(request):
    qs = (
        DoctorProfile.objects.select_related(
            "user", "department", "specialization", "default_service"
        )
        .prefetch_related(
            Prefetch(
                "schedules",
                queryset=DoctorSchedule.objects.filter(is_active=True).order_by(
                    "weekday", "start_time"
                ),
            )
        )
        .filter(
            is_available_for_booking=True,
            user__is_active=True,
            user__account_state=AccountState.ACTIVE,
            department__is_active=True,
            department__is_clinical=True,
            department__allows_appointments=True,
        )
    )
    dept_raw = (request.query_params.get("department_id") or "").strip()
    if dept_raw:
        qs = qs.filter(department_id=_parse_uuid_or_404(dept_raw, "Department"))
    search = (request.query_params.get("search") or "").strip()
    if search:
        qs = qs.filter(
            Q(user__first_name__icontains=search)
            | Q(user__last_name__icontains=search)
            | Q(department__name__icontains=search)
        )
    return qs.order_by("user__first_name", "id")


def submit_patient_appointment_request(
    request,
    *,
    patient: Patient,
    validated_data: dict[str, Any],
    raw_idempotency_key: str | None,
) -> AppointmentMutationResult:
    from apps.patients.portal_serializers import PatientPortalAppointmentSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    actor_user = request.user

    request_sha256 = compute_request_sha256(
        {
            "patient_id": str(patient.id),
            "doctor_id": str(validated_data["doctor_id"]),
            "department_id": (
                str(validated_data["department_id"])
                if validated_data.get("department_id")
                else None
            ),
            "start_at": validated_data["start_at"].isoformat(),
            "end_at": (
                validated_data["end_at"].isoformat()
                if validated_data.get("end_at") is not None
                else None
            ),
            "visit_type": validated_data.get("visit_type", VisitType.NEW),
            "remarks": validated_data.get("remarks", ""),
        }
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-POR:apt_request:{patient.id}",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return AppointmentMutationResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()

    def _attempt_request() -> dict[str, Any]:
        with transaction.atomic():
            doctor = (
                DoctorProfile.objects.select_for_update(of=("self",))
                .select_related("user", "department", "default_service")
                .filter(id=validated_data["doctor_id"])
                .first()
            )
            if doctor is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Doctor profile was not found.",
                    status_code=404,
                )

            target_department_id = (
                validated_data.get("department_id") or doctor.department_id
            )
            _, department = _assert_bookable_patient_and_department(
                patient_id=patient.id,
                doctor=doctor,
                department_id=target_department_id,
            )

            service = None
            resolved_service_code = ""
            if doctor.default_service_id:
                service, resolved_service_code = _validate_consultation_service_candidate(
                    service=doctor.default_service,
                    code_label=doctor.default_service.service_code,
                    department=department,
                    allow_inactive=False,
                )
            else:
                fallback_svc = (
                    ServiceCatalog.objects.filter(
                        service_category=CONSULTATION_SERVICE_CATEGORY,
                        is_active=True,
                    )
                    .filter(Q(department=department) | Q(department__isnull=True))
                    .order_by("service_code")
                    .first()
                )
                service, resolved_service_code = _validate_consultation_service_candidate(
                    service=fallback_svc,
                    code_label="CONSULTATION",
                    department=department,
                    allow_inactive=False,
                )

            schedule, start_at, end_at, ist_date = _resolve_schedule_and_slot_window(
                doctor=doctor,
                department=department,
                start_at=validated_data["start_at"],
                end_at=validated_data.get("end_at"),
                booking_source=BookingSource.PORTAL,
            )

            overlap_exists = Appointment.objects.filter(
                doctor=doctor,
                status__in=ACTIVE_APPOINTMENT_STATUSES,
                start_at__lt=end_at,
                end_at__gt=start_at,
            ).exists()
            if overlap_exists:
                raise NextCareApiError(
                    code="APPOINTMENT_SLOT_UNAVAILABLE",
                    message="Selected doctor slot is already occupied.",
                    status_code=409,
                )

            dup_patient_req = Appointment.objects.filter(
                patient=patient,
                doctor=doctor,
                status=AppointmentStatus.REQUESTED,
                start_at__lt=end_at,
                end_at__gt=start_at,
            ).exists()
            if dup_patient_req:
                raise NextCareApiError(
                    code="APPOINTMENT_DUPLICATE_REQUEST",
                    message="You already have a pending request for this slot.",
                    status_code=409,
                )

            appt_number, _, _ = allocate_sequence_number(
                "APPOINTMENT", default_prefix="APT", default_padding=6
            )
            appointment = Appointment(
                appointment_number=appt_number,
                patient=patient,
                doctor=doctor,
                department=department,
                schedule=schedule,
                service=service,
                service_code=resolved_service_code,
                appointment_date=ist_date,
                start_at=start_at,
                end_at=end_at,
                visit_type=validated_data.get("visit_type", VisitType.NEW),
                booking_source=BookingSource.PORTAL,
                status=AppointmentStatus.REQUESTED,
                remarks=validated_data.get("remarks", ""),
                booked_by=actor_user,
            )
            appointment.full_clean()
            appointment.save()

            appointment = _appointment_detail_queryset().get(id=appointment.id)
            detail = PatientPortalAppointmentSerializer(appointment).data

            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code="R-14",
                action="appointment.requested",
                module_code="FR-APT",
                resource_type="Appointment",
                resource_id=appointment.id,
                outcome=AuditOutcome.SUCCESS,
                after_snapshot={
                    "appointment_number": appointment.appointment_number,
                    "patient_id": str(patient.id),
                    "doctor_id": str(doctor.id),
                    "department_id": str(department.id),
                    "start_at": start_at.isoformat(),
                    "end_at": end_at.isoformat(),
                    "booking_source": appointment.booking_source,
                    "status": appointment.status,
                },
            )
            _emit_appointment_notification_outbox(
                appointment=appointment,
                template_code="apt_requested",
                correlation_id=getattr(request, "request_id", None),
                occurred_at=now,
            )
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=201,
                response_body=detail,
            )
            return detail

    try:
        detail = _run_with_pg_retry(_attempt_request)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return AppointmentMutationResult(status_code=201, payload=detail)


def cancel_patient_own_appointment(
    request,
    *,
    patient: Patient,
    appointment_id_raw: str,
    validated_data: dict[str, Any],
    raw_idempotency_key: str | None,
) -> AppointmentMutationResult:
    from apps.patients.portal_serializers import PatientPortalAppointmentSerializer

    idempotency_key = validate_idempotency_key(raw_idempotency_key)
    appt_uuid = _parse_uuid_or_404(appointment_id_raw, "Appointment")
    actor_user = request.user
    reason_clean = (validated_data.get("reason") or "").strip()
    if not reason_clean:
        raise ValidationError({"reason": ["Cancellation reason cannot be blank."]})

    request_sha256 = compute_request_sha256(
        {"patient_id": str(patient.id), "appointment_id": str(appt_uuid), "reason": reason_clean}
    )
    lease = acquire_idempotency_lease(
        scope=f"FR-POR:apt_cancel:{patient.id}:{appt_uuid}",
        actor_user=actor_user,
        idempotency_key=idempotency_key,
        request_sha256=request_sha256,
    )
    if lease.outcome == "replay":
        return AppointmentMutationResult(status_code=200, payload=lease.cached_body or {})

    now = timezone.now()

    def _attempt_cancel() -> dict[str, Any]:
        with transaction.atomic():
            appt = (
                Appointment.objects.select_for_update(of=("self",))
                .select_related(
                    "patient", "patient__portal_user", "doctor", "doctor__user", "department"
                )
                .filter(id=appt_uuid, patient=patient)
                .first()
            )
            if appt is None:
                raise NextCareApiError(
                    code="RESOURCE_NOT_FOUND",
                    message="Appointment was not found.",
                    status_code=404,
                )
            if appt.status not in (
                AppointmentStatus.REQUESTED,
                AppointmentStatus.CONFIRMED,
            ):
                raise NextCareApiError(
                    code="APPOINTMENT_INVALID_TRANSITION",
                    message=(
                        f"Appointment with status '{appt.status}' cannot be cancelled from Patient Portal."
                    ),
                    status_code=409,
                )

            before_snapshot = {"status": appt.status, "version": appt.version}
            appt.status = AppointmentStatus.CANCELLED
            appt.cancel_reason = reason_clean
            appt.cancelled_by = actor_user
            appt.cancelled_at = now
            appt.version += 1
            appt.save(
                update_fields=[
                    "status",
                    "cancel_reason",
                    "cancelled_by",
                    "cancelled_at",
                    "version",
                    "updated_at",
                ]
            )

            appt = _appointment_detail_queryset().get(id=appt.id)
            detail = PatientPortalAppointmentSerializer(appt).data

            record_audit_event(
                request=request,
                actor_user=actor_user,
                actor_role_code="R-14",
                action="appointment.cancelled",
                module_code="FR-APT",
                resource_type="Appointment",
                resource_id=appt.id,
                outcome=AuditOutcome.SUCCESS,
                before_snapshot=before_snapshot,
                after_snapshot={
                    "status": appt.status,
                    "cancel_reason": appt.cancel_reason,
                    "cancelled_by_role": "R-14",
                    "version": appt.version,
                },
                reason=reason_clean,
            )
            _emit_appointment_notification_outbox(
                appointment=appt,
                template_code="apt_cancelled",
                correlation_id=getattr(request, "request_id", None),
                occurred_at=now,
            )
            complete_idempotency_lease(
                lease_id=lease.lease_id,
                lease_token=lease.lease_token,
                response_status=200,
                response_body=detail,
            )
            return detail

    try:
        detail = _run_with_pg_retry(_attempt_cancel)
    except Exception as exc:
        err_code = getattr(exc, "code", None) or exc.__class__.__name__
        release_failed_idempotency_lease(
            lease_id=lease.lease_id,
            lease_token=lease.lease_token,
            error_code=str(err_code),
        )
        raise

    return AppointmentMutationResult(status_code=200, payload=detail)
