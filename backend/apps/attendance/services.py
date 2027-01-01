import math
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import Department, SystemConfiguration
from apps.common.audit import client_ip_from_request, record_audit_event
from apps.hr.models import (
    Employee,
    EmployeeLeaveRecord,
    EmploymentStatus,
    LeaveRecordStatus,
)

from .models import (
    AttendanceCorrection,
    AttendanceRecord,
    AttendanceSource,
    AttendanceStatus,
    CorrectionStatus,
    GeofenceStatus,
    HolidayCalendar,
    ShiftAssignment,
    ShiftAssignmentStatus,
    ShiftDefinition,
)

IST_ZONE = ZoneInfo("Asia/Kolkata")


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    r = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return int(round(r * c))


def _full_clean_drf(instance) -> None:
    try:
        instance.full_clean()
    except DjangoValidationError as exc:
        detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
        raise ValidationError(detail) from exc


def get_geofence_config() -> dict[str, Any]:
    cfg = SystemConfiguration.objects.filter(
        config_key="attendance.geofence", is_active=True
    ).first()
    if cfg and isinstance(cfg.config_value, dict):
        return cfg.config_value
    return {"enabled": False}


def _compute_worked_and_overtime(
    check_in_at: datetime | None,
    check_out_at: datetime | None,
    shift_assignment: ShiftAssignment | None,
) -> tuple[int, int]:
    if not check_in_at or not check_out_at or check_out_at <= check_in_at:
        return 0, 0
    total_mins = int((check_out_at - check_in_at).total_seconds() // 60)
    if shift_assignment and shift_assignment.shift:
        break_mins = shift_assignment.shift.break_minutes or 0
        net_mins = max(0, total_mins - break_mins)
        standard_mins = int(shift_assignment.shift.standard_hours * 60)
        overtime_mins = max(0, net_mins - standard_mins)
        return net_mins, overtime_mins
    return total_mins, 0


def _active_shift_for_employee(employee: Employee, on_date: date) -> ShiftAssignment | None:
    return (
        ShiftAssignment.objects.select_related("shift", "department")
        .filter(
            employee=employee,
            status=ShiftAssignmentStatus.ACTIVE,
            is_active=True,
            effective_from__lte=on_date,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=on_date))
        .order_by("-effective_from")
        .first()
    )


def _assert_employee_active(employee: Employee) -> None:
    if (
        not employee.is_active
        or employee.separation_date is not None
        or employee.employment_status
        in {
            EmploymentStatus.SUSPENDED,
            EmploymentStatus.RESIGNED,
            EmploymentStatus.TERMINATED,
            EmploymentStatus.RETIRED,
            EmploymentStatus.INACTIVE,
        }
    ):
        raise ValidationError(
            {"employee": "Cannot schedule or record attendance for an inactive or separated employee."}
        )


def _approved_leave_exists(employee: Employee, on_date: date) -> bool:
    return EmployeeLeaveRecord.objects.filter(
        employee=employee,
        status=LeaveRecordStatus.APPROVED,
        start_date__lte=on_date,
        end_date__gte=on_date,
    ).exists()


def _validate_attendance_leave_status(
    employee: Employee, on_date: date, status: str
) -> None:
    approved_leave = _approved_leave_exists(employee, on_date)
    if approved_leave and status != AttendanceStatus.ON_LEAVE:
        raise ValidationError(
            {"status": "Approved HR leave covers this date; attendance cannot be recorded as working or absent."}
        )
    if status == AttendanceStatus.ON_LEAVE and not approved_leave:
        raise ValidationError(
            {"status": "On-leave attendance requires an approved FR-HR leave record for this date."}
        )


def create_shift_definition(*, request, validated_data: dict) -> ShiftDefinition:
    actor = request.user
    with transaction.atomic():
        shift = ShiftDefinition(
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        _full_clean_drf(shift)
        shift.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="att.shift_definition.created",
            module_code="FR-ATT",
            resource_type="ShiftDefinition",
            resource_id=shift.id,
            after_snapshot={"code": shift.code, "name": shift.name},
        )
    return shift


def update_shift_definition(
    *, request, shift: ShiftDefinition, validated_data: dict
) -> ShiftDefinition:
    actor = request.user
    with transaction.atomic():
        locked = ShiftDefinition.objects.select_for_update().get(id=shift.id)
        before = {"code": locked.code, "name": locked.name, "is_active": locked.is_active}
        for key, value in validated_data.items():
            setattr(locked, key, value)
        locked.updated_by_id = actor.id
        _full_clean_drf(locked)
        locked.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="att.shift_definition.updated",
            module_code="FR-ATT",
            resource_type="ShiftDefinition",
            resource_id=locked.id,
            before_snapshot=before,
            after_snapshot={
                "code": locked.code,
                "name": locked.name,
                "is_active": locked.is_active,
            },
        )
    return locked


def assign_shift(
    *,
    request,
    employee: Employee,
    shift: ShiftDefinition,
    department: Department,
    effective_from: date,
    effective_to: date | None = None,
    roster_role: str = "",
    notes: str = "",
    reassign_existing: bool = False,
) -> ShiftAssignment:
    actor = request.user
    with transaction.atomic():
        locked_emp = Employee.objects.select_for_update().get(id=employee.id)
        _assert_employee_active(locked_emp)

        if department.id != locked_emp.department_id:
            raise ValidationError(
                {"department": "Shift assignment department must match the employee's current FR-HR department."}
            )
        if shift.department_id and shift.department_id != department.id:
            raise ValidationError(
                {"shift": "This shift is configured for a different department."}
            )
        if not shift.is_active:
            raise ValidationError({"shift": "Inactive shifts cannot be assigned."})

        if effective_to and effective_to < effective_from:
            raise ValidationError(
                {"effective_to": "Effective end date cannot precede effective start date."}
            )

        overlapping_qs = ShiftAssignment.objects.select_for_update().filter(
            employee=locked_emp,
            status=ShiftAssignmentStatus.ACTIVE,
            is_active=True,
        )
        if effective_to is not None:
            overlapping_qs = overlapping_qs.filter(effective_from__lte=effective_to)
        overlapping_qs = overlapping_qs.filter(
            Q(effective_to__isnull=True) | Q(effective_to__gte=effective_from)
        )

        conflicts = list(overlapping_qs)
        if conflicts:
            if not reassign_existing:
                raise ValidationError(
                    {
                        "effective_from": (
                            "Employee already has an active overlapping shift assignment. "
                            "Enable reassignment or choose non-overlapping dates."
                        )
                    }
                )
            for old in conflicts:
                old.status = ShiftAssignmentStatus.REASSIGNED
                old.effective_to = (
                    effective_from - timedelta(days=1)
                    if old.effective_from < effective_from
                    else old.effective_from
                )
                old.updated_by_id = actor.id
                old.save(update_fields=["status", "effective_to", "updated_by_id", "updated_at"])

        assignment = ShiftAssignment(
            employee=locked_emp,
            shift=shift,
            department=department,
            effective_from=effective_from,
            effective_to=effective_to,
            roster_role=roster_role,
            status=ShiftAssignmentStatus.ACTIVE,
            notes=notes,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        assignment.full_clean()
        assignment.save()

        record_audit_event(
            request=request,
            actor_user=actor,
            action="att.shift_assignment.created",
            module_code="FR-ATT",
            resource_type="ShiftAssignment",
            resource_id=assignment.id,
            after_snapshot={
                "employee_id": str(locked_emp.id),
                "shift_id": str(shift.id),
                "department_id": str(department.id),
                "effective_from": effective_from.isoformat(),
                "reassigned_count": len(conflicts),
            },
        )
    return assignment


def cancel_shift_assignment(*, request, assignment: ShiftAssignment) -> ShiftAssignment:
    actor = request.user
    with transaction.atomic():
        locked = ShiftAssignment.objects.select_for_update().get(id=assignment.id)
        before = {"status": locked.status, "is_active": locked.is_active}
        locked.status = ShiftAssignmentStatus.CANCELLED
        locked.is_active = False
        locked.updated_by_id = actor.id
        locked.save(update_fields=["status", "is_active", "updated_by_id", "updated_at"])
        record_audit_event(
            request=request,
            actor_user=actor,
            action="att.shift_assignment.cancelled",
            module_code="FR-ATT",
            resource_type="ShiftAssignment",
            resource_id=locked.id,
            before_snapshot=before,
            after_snapshot={"status": locked.status, "is_active": locked.is_active},
        )
    return locked


def create_holiday(*, request, validated_data: dict) -> HolidayCalendar:
    actor = request.user
    with transaction.atomic():
        holiday = HolidayCalendar(
            **validated_data,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        holiday.full_clean()
        holiday.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="att.holiday.created",
            module_code="FR-ATT",
            resource_type="HolidayCalendar",
            resource_id=holiday.id,
            after_snapshot={
                "holiday_date": holiday.holiday_date.isoformat(),
                "name": holiday.name,
            },
        )
    return holiday


def record_attendance(*, request, validated_data: dict) -> AttendanceRecord:
    actor = request.user
    employee = validated_data["employee"]
    att_date = validated_data["attendance_date"]
    if validated_data.get("source", AttendanceSource.MANUAL) != AttendanceSource.MANUAL:
        raise ValidationError({"source": "Manual records cannot claim device, roster or geofence evidence."})
    with transaction.atomic():
        locked_emp = Employee.objects.select_for_update().get(id=employee.id)
        _assert_employee_active(locked_emp)

        if AttendanceRecord.objects.filter(
            employee=locked_emp, attendance_date=att_date
        ).exists():
            raise ValidationError(
                {"attendance_date": "Attendance record already exists for this employee and date."}
            )

        shift_assignment = validated_data.get("shift_assignment") or _active_shift_for_employee(
            locked_emp, att_date
        )
        if shift_assignment:
            if shift_assignment.employee_id != locked_emp.id:
                raise ValidationError(
                    {"shift_assignment": "Shift assignment belongs to a different employee."}
                )
            if (
                shift_assignment.status != ShiftAssignmentStatus.ACTIVE
                or not shift_assignment.is_active
                or shift_assignment.effective_from > att_date
                or (shift_assignment.effective_to and shift_assignment.effective_to < att_date)
            ):
                raise ValidationError(
                    {"shift_assignment": "Shift assignment is not active for the attendance date."}
                )
            if (
                shift_assignment.shift.department_id
                and shift_assignment.shift.department_id != shift_assignment.department_id
            ):
                raise ValidationError(
                    {"shift_assignment": "Assigned shift and department do not match."}
                )
        department = validated_data.get("department") or (
            shift_assignment.department if shift_assignment else locked_emp.department
        )
        if not shift_assignment and department.id != locked_emp.department_id:
            raise ValidationError(
                {"department": "Attendance department must match the employee's FR-HR department."}
            )
        if shift_assignment and department.id != shift_assignment.department_id:
            raise ValidationError(
                {"department": "Attendance department must match the assigned shift department."}
            )
        att_status = validated_data.get("status", AttendanceStatus.PRESENT)
        _validate_attendance_leave_status(locked_emp, att_date, att_status)
        worked_mins, overtime_mins = _compute_worked_and_overtime(
            validated_data.get("check_in_at"),
            validated_data.get("check_out_at"),
            shift_assignment,
        )

        rec = AttendanceRecord(
            employee=locked_emp,
            department=department,
            attendance_date=att_date,
            shift_assignment=shift_assignment,
            status=att_status,
            source=validated_data.get("source", AttendanceSource.MANUAL),
            check_in_at=validated_data.get("check_in_at"),
            check_out_at=validated_data.get("check_out_at"),
            worked_minutes=worked_mins,
            overtime_minutes=overtime_mins,
            device_ip=client_ip_from_request(request),
            device_user_agent=(
                request.META.get("HTTP_USER_AGENT", "")[:300] if request else ""
            ),
            remarks=validated_data.get("remarks", ""),
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        rec.full_clean()
        rec.save()

        record_audit_event(
            request=request,
            actor_user=actor,
            action="att.attendance.recorded",
            module_code="FR-ATT",
            resource_type="AttendanceRecord",
            resource_id=rec.id,
            after_snapshot={
                "employee_id": str(locked_emp.id),
                "attendance_date": att_date.isoformat(),
                "status": rec.status,
                "source": rec.source,
            },
        )
    return rec


def check_in_employee(
    *,
    request,
    employee: Employee,
    latitude: float | None = None,
    longitude: float | None = None,
    allow_exception: bool = False,
    remarks: str = "",
) -> AttendanceRecord:
    actor = request.user
    now = timezone.now()
    today = now.astimezone(IST_ZONE).date()

    geo_cfg = get_geofence_config()
    geofence_status = GeofenceStatus.NOT_APPLICABLE
    distance_m: int | None = None

    if geo_cfg.get("enabled"):
        target_lat = float(geo_cfg["latitude"])
        target_lon = float(geo_cfg["longitude"])
        radius_m = int(geo_cfg.get("radius_meters", 250))

        if latitude is None or longitude is None:
            geofence_status = GeofenceStatus.LOCATION_UNAVAILABLE
            if not allow_exception or not remarks.strip():
                raise ValidationError(
                    {
                        "latitude": (
                            "GPS location is required for geofenced check-in. "
                            "Submit an exception remark if location permission is unavailable."
                        )
                    }
                )
        else:
            distance_m = _haversine_meters(latitude, longitude, target_lat, target_lon)
            if distance_m > radius_m:
                geofence_status = GeofenceStatus.OUTSIDE_RADIUS
                if not allow_exception or not remarks.strip():
                    raise ValidationError(
                        {
                            "geofence": (
                                f"Check-in location is {distance_m}m away "
                                f"(permitted radius: {radius_m}m). Exception remark required."
                            )
                        }
                    )
            else:
                geofence_status = GeofenceStatus.VERIFIED

    with transaction.atomic():
        locked_emp = Employee.objects.select_for_update().get(id=employee.id)
        _assert_employee_active(locked_emp)
        if _approved_leave_exists(locked_emp, today):
            raise ValidationError(
                {"attendance_date": "An approved FR-HR leave record covers today; check-in is unavailable."}
            )

        if AttendanceRecord.objects.filter(employee=locked_emp, attendance_date=today).exists():
            raise ValidationError(
                {"attendance_date": "Employee has already checked in for today."}
            )

        shift_assignment = _active_shift_for_employee(locked_emp, today)
        department = shift_assignment.department if shift_assignment else locked_emp.department

        att_status = AttendanceStatus.PRESENT
        if shift_assignment and shift_assignment.shift:
            shift_start_dt = datetime.combine(
                today, shift_assignment.shift.start_time, tzinfo=IST_ZONE
            )
            grace_cutoff = shift_start_dt + timedelta(
                minutes=shift_assignment.shift.grace_minutes
            )
            if now.astimezone(IST_ZONE) > grace_cutoff:
                att_status = AttendanceStatus.LATE

        rec = AttendanceRecord.objects.create(
            employee=locked_emp,
            department=department,
            attendance_date=today,
            shift_assignment=shift_assignment,
            status=att_status,
            source=AttendanceSource.GEOFENCED_SELF,
            check_in_at=now,
            check_in_latitude=Decimal(str(latitude)) if latitude is not None else None,
            check_in_longitude=Decimal(str(longitude)) if longitude is not None else None,
            check_in_distance_meters=distance_m,
            geofence_status=geofence_status,
            device_ip=client_ip_from_request(request),
            device_user_agent=(
                request.META.get("HTTP_USER_AGENT", "")[:300] if request else ""
            ),
            remarks=remarks,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )

        record_audit_event(
            request=request,
            actor_user=actor,
            action="att.attendance.checked_in",
            module_code="FR-ATT",
            resource_type="AttendanceRecord",
            resource_id=rec.id,
            after_snapshot={
                "employee_id": str(locked_emp.id),
                "attendance_date": today.isoformat(),
                "status": rec.status,
                "geofence_status": rec.geofence_status,
                "distance_meters": distance_m,
            },
        )
    return rec


def check_out_employee(*, request, record: AttendanceRecord) -> AttendanceRecord:
    actor = request.user
    now = timezone.now()
    with transaction.atomic():
        locked = (
            AttendanceRecord.objects.select_for_update(of=("self",))
            .select_related("shift_assignment", "shift_assignment__shift")
            .get(id=record.id)
        )
        if locked.check_out_at is not None:
            raise ValidationError({"check_out_at": "Employee has already checked out."})
        if locked.check_in_at is not None and now < locked.check_in_at:
            raise ValidationError({"check_out_at": "Check-out cannot precede check-in."})

        worked_mins, overtime_mins = _compute_worked_and_overtime(
            locked.check_in_at, now, locked.shift_assignment
        )
        locked.check_out_at = now
        locked.worked_minutes = worked_mins
        locked.overtime_minutes = overtime_mins
        locked.updated_by_id = actor.id
        locked.save(
            update_fields=[
                "check_out_at",
                "worked_minutes",
                "overtime_minutes",
                "updated_by_id",
                "updated_at",
            ]
        )
        record_audit_event(
            request=request,
            actor_user=actor,
            action="att.attendance.checked_out",
            module_code="FR-ATT",
            resource_type="AttendanceRecord",
            resource_id=locked.id,
            after_snapshot={
                "worked_minutes": worked_mins,
                "overtime_minutes": overtime_mins,
            },
        )
    return locked


def request_attendance_correction(
    *,
    request,
    record: AttendanceRecord,
    requested_status: str,
    requested_check_in_at: datetime | None,
    requested_check_out_at: datetime | None,
    reason: str,
) -> AttendanceCorrection:
    actor = request.user
    with transaction.atomic():
        locked = AttendanceRecord.objects.select_for_update().get(id=record.id)
        snapshot = {
            "status": locked.status,
            "check_in_at": locked.check_in_at.isoformat() if locked.check_in_at else None,
            "check_out_at": locked.check_out_at.isoformat() if locked.check_out_at else None,
            "worked_minutes": locked.worked_minutes,
            "overtime_minutes": locked.overtime_minutes,
        }
        if AttendanceCorrection.objects.filter(
            attendance_record=locked, status=CorrectionStatus.PENDING
        ).exists():
            raise ValidationError(
                {"status": "An attendance correction is already awaiting review."}
            )
        correction = AttendanceCorrection(
            attendance_record=locked,
            requested_by_id=actor.id,
            requested_status=requested_status,
            requested_check_in_at=requested_check_in_at,
            requested_check_out_at=requested_check_out_at,
            reason=reason,
            status=CorrectionStatus.PENDING,
            previous_snapshot=snapshot,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        correction.full_clean()
        correction.save()
        record_audit_event(
            request=request,
            actor_user=actor,
            action="att.correction.requested",
            module_code="FR-ATT",
            resource_type="AttendanceCorrection",
            resource_id=correction.id,
            after_snapshot={"attendance_record_id": str(locked.id), "requested_status": requested_status},
        )
    return correction


def review_attendance_correction(
    *,
    request,
    correction: AttendanceCorrection,
    decision: str,
    review_notes: str = "",
) -> AttendanceCorrection:
    actor = request.user
    if decision not in {CorrectionStatus.APPROVED, CorrectionStatus.REJECTED}:
        raise ValidationError({"status": "Decision must be approved or rejected."})

    with transaction.atomic():
        locked = (
            AttendanceCorrection.objects.select_for_update(of=("self",))
            .select_related(
                "attendance_record",
                "attendance_record__shift_assignment",
                "attendance_record__shift_assignment__shift",
            )
            .get(id=correction.id)
        )
        if locked.status != CorrectionStatus.PENDING:
            raise ValidationError({"status": "Correction has already been reviewed."})
        if actor.id in (locked.requested_by_id, locked.attendance_record.employee.user_id):
            raise PermissionDenied("Self-approval of attendance corrections is not permitted.")

        locked.status = decision
        locked.reviewed_by_id = actor.id
        locked.reviewed_at = timezone.now()
        locked.review_notes = review_notes
        locked.updated_by_id = actor.id
        locked.save()

        if decision == CorrectionStatus.APPROVED:
            att = locked.attendance_record
            _validate_attendance_leave_status(
                att.employee, att.attendance_date, locked.requested_status
            )
            att.status = locked.requested_status
            if locked.requested_check_in_at is not None:
                att.check_in_at = locked.requested_check_in_at
            if locked.requested_check_out_at is not None:
                att.check_out_at = locked.requested_check_out_at
            worked_mins, overtime_mins = _compute_worked_and_overtime(
                att.check_in_at, att.check_out_at, att.shift_assignment
            )
            att.worked_minutes = worked_mins
            att.overtime_minutes = overtime_mins
            att.updated_by_id = actor.id
            att.full_clean()
            att.save()

        record_audit_event(
            request=request,
            actor_user=actor,
            action=f"att.correction.{decision}",
            module_code="FR-ATT",
            resource_type="AttendanceCorrection",
            resource_id=locked.id,
            before_snapshot=locked.previous_snapshot,
            after_snapshot={"status": locked.status, "review_notes": review_notes},
        )
    return locked


def build_monthly_attendance_report(
    *,
    start_date: date,
    end_date: date,
    department_id: str | None = None,
    employee_id: str | None = None,
    status: str | None = None,
    hospital_id=None,
) -> dict[str, list[dict[str, Any]]]:
    qs = AttendanceRecord.objects.select_related("employee", "department").filter(
        attendance_date__gte=start_date,
        attendance_date__lte=end_date,
    )
    if hospital_id is not None:
        qs = qs.filter(department__hospital_id=hospital_id)
    if department_id:
        qs = qs.filter(department_id=department_id)
    if employee_id:
        qs = qs.filter(employee_id=employee_id)
    if status:
        qs = qs.filter(status=status)

    rows = (
        qs.values(
            "employee_id",
            "employee__employee_code",
            "employee__first_name",
            "employee__last_name",
            "department__name",
        )
        .annotate(
            total_days=Count("id"),
            present_days=Count("id", filter=Q(status=AttendanceStatus.PRESENT)),
            late_days=Count("id", filter=Q(status=AttendanceStatus.LATE)),
            half_days=Count("id", filter=Q(status=AttendanceStatus.HALF_DAY)),
            absent_days=Count("id", filter=Q(status=AttendanceStatus.ABSENT)),
            on_leave_days=Count("id", filter=Q(status=AttendanceStatus.ON_LEAVE)),
            holiday_days=Count("id", filter=Q(status=AttendanceStatus.HOLIDAY)),
            week_off_days=Count("id", filter=Q(status=AttendanceStatus.WEEK_OFF)),
            on_duty_days=Count("id", filter=Q(status=AttendanceStatus.ON_DUTY)),
            total_worked_minutes=Sum("worked_minutes"),
            total_overtime_minutes=Sum("overtime_minutes"),
        )
        .order_by("employee__employee_code")
    )

    result: dict[str, dict[str, Any]] = {
        str(r["employee_id"]): {
            "employee_id": str(r["employee_id"]),
            "employee_code": r["employee__employee_code"],
            "employee_name": f"{r['employee__first_name']} {r['employee__last_name']}".strip(),
            "department_name": r["department__name"],
            "total_days": r["total_days"],
            "present_days": r["present_days"],
            "late_days": r["late_days"],
            "early_departure_days": 0,
            "half_days": r["half_days"],
            "absent_days": r["absent_days"],
            "on_leave_days": r["on_leave_days"],
            "holiday_days": r["holiday_days"],
            "week_off_days": r["week_off_days"],
            "on_duty_days": r["on_duty_days"],
            "total_worked_minutes": r["total_worked_minutes"] or 0,
            "total_overtime_minutes": r["total_overtime_minutes"] or 0,
            "approved_leave_records": [],
        }
        for r in rows
    }

    # Compare recorded times only. This is not a deduction or a status change.
    departures = qs.filter(
        check_in_at__isnull=False, check_out_at__isnull=False, shift_assignment__isnull=False,
    ).values_list("employee_id", "attendance_date", "check_out_at",
                  "shift_assignment__shift__end_time", "shift_assignment__shift__is_overnight")
    for departed_employee_id, day, checked_out, end_time, overnight in departures.iterator():
        end = datetime.combine(day, end_time, tzinfo=IST_ZONE)
        if overnight:
            end += timedelta(days=1)
        row = result.get(str(departed_employee_id))
        if row is not None and checked_out < end:
            row["early_departure_days"] += 1

    approved_leaves = EmployeeLeaveRecord.objects.select_related(
        "employee", "employee__department"
    ).filter(
        status=LeaveRecordStatus.APPROVED,
        start_date__lte=end_date,
        end_date__gte=start_date,
    )
    if hospital_id is not None:
        approved_leaves = approved_leaves.filter(
            employee__department__hospital_id=hospital_id
        )
    if department_id:
        approved_leaves = approved_leaves.filter(employee__department_id=department_id)
    if employee_id:
        approved_leaves = approved_leaves.filter(employee_id=employee_id)

    for leave in approved_leaves.order_by("employee__employee_code", "start_date"):
        employee_key = str(leave.employee_id)
        if employee_key not in result:
            result[employee_key] = {
                "employee_id": employee_key,
                "employee_code": leave.employee.employee_code,
                "employee_name": leave.employee.full_name,
                "department_name": leave.employee.department.name,
                "total_days": 0,
                "present_days": 0,
                "late_days": 0,
                "early_departure_days": 0,
                "half_days": 0,
                "absent_days": 0,
                "on_leave_days": 0,
                "holiday_days": 0,
                "week_off_days": 0,
                "on_duty_days": 0,
                "total_worked_minutes": 0,
                "total_overtime_minutes": 0,
                "approved_leave_records": [],
            }
        result[employee_key]["approved_leave_records"].append(
            {
                "id": str(leave.id),
                "leave_type": leave.leave_type,
                "start_date": leave.start_date.isoformat(),
                "end_date": leave.end_date.isoformat(),
                "days_count": str(leave.days_count),
            }
        )

    return {
        "rows": sorted(result.values(), key=lambda row: row["employee_code"]),
        "approved_leave_records": [
            {
                "id": str(leave.id),
                "employee_id": str(leave.employee_id),
                "employee_code": leave.employee.employee_code,
                "employee_name": leave.employee.full_name,
                "department_name": leave.employee.department.name,
                "leave_type": leave.leave_type,
                "start_date": leave.start_date.isoformat(),
                "end_date": leave.end_date.isoformat(),
                "days_count": str(leave.days_count),
            }
            for leave in approved_leaves.order_by("employee__employee_code", "start_date")
        ],
    }
