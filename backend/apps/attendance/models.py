from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models

from apps.administration.models import Department
from apps.common.models import DecoupledAuditableModel
from apps.hr.models import Employee


class ShiftAssignmentStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    REASSIGNED = "reassigned", "Reassigned"
    CANCELLED = "cancelled", "Cancelled"


class HolidayType(models.TextChoices):
    PUBLIC = "public", "Public Holiday"
    HOSPITAL = "hospital", "Hospital Holiday"
    RESTRICTED = "restricted", "Restricted Holiday"


class AttendanceStatus(models.TextChoices):
    PRESENT = "present", "Present"
    ABSENT = "absent", "Absent"
    HALF_DAY = "half_day", "Half Day"
    LATE = "late", "Late"
    ON_LEAVE = "on_leave", "On Leave"
    HOLIDAY = "holiday", "Holiday"
    WEEK_OFF = "week_off", "Week Off"
    ON_DUTY = "on_duty", "On Duty"


class AttendanceSource(models.TextChoices):
    MANUAL = "manual", "Manual Entry"
    GEOFENCED_SELF = "geofenced_self", "Geofenced Self Check-In"
    ROSTER_SYNC = "roster_sync", "Roster Sync"
    BIOMETRIC_ADAPTER = "biometric_adapter", "Biometric Adapter"


class GeofenceStatus(models.TextChoices):
    NOT_APPLICABLE = "not_applicable", "Not Applicable"
    VERIFIED = "verified", "Verified Within Geofence"
    OUTSIDE_RADIUS = "outside_radius", "Outside Permitted Radius"
    LOCATION_UNAVAILABLE = "location_unavailable", "Location Unavailable / Denied"


class CorrectionStatus(models.TextChoices):
    PENDING = "pending", "Pending Review"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class ShiftDefinition(DecoupledAuditableModel):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=120)
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="att_shifts",
    )
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_overnight = models.BooleanField(default=False)
    grace_minutes = models.PositiveSmallIntegerField(default=15)
    break_minutes = models.PositiveSmallIntegerField(default=30)
    standard_hours = models.DecimalField(
        max_digits=4, decimal_places=2, default=Decimal("8.00")
    )
    description = models.TextField(blank=True, default="")

    class Meta:
        db_table = "att_shift_definitions"
        ordering = ["start_time", "code"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(is_overnight=True, end_time__lt=models.F("start_time"))
                    | models.Q(is_overnight=False, end_time__gt=models.F("start_time"))
                ),
                name="ck_att_shift_time_order",
            )
        ]

    def clean(self):
        super().clean()
        if self.end_time == self.start_time:
            raise ValidationError({"end_time": "Shift start and end times must differ."})
        if not self.is_overnight and self.end_time < self.start_time:
            raise ValidationError(
                {"end_time": "End time must be after start time unless overnight shift is enabled."}
            )
        if self.is_overnight and self.end_time > self.start_time:
            raise ValidationError(
                {"end_time": "An overnight shift must end before its start time."}
            )
        if self.standard_hours <= Decimal("0.00"):
            raise ValidationError({"standard_hours": "Standard hours must be greater than zero."})

    def __str__(self) -> str:
        return f"{self.code} - {self.name}"


class ShiftAssignment(DecoupledAuditableModel):
    employee = models.ForeignKey(
        Employee, on_delete=models.PROTECT, related_name="shift_assignments"
    )
    shift = models.ForeignKey(
        ShiftDefinition, on_delete=models.PROTECT, related_name="assignments"
    )
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="shift_assignments"
    )
    effective_from = models.DateField(db_index=True)
    effective_to = models.DateField(null=True, blank=True, db_index=True)
    roster_role = models.CharField(max_length=40, blank=True, default="")
    status = models.CharField(
        max_length=20,
        choices=ShiftAssignmentStatus.choices,
        default=ShiftAssignmentStatus.ACTIVE,
        db_index=True,
    )
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "att_shift_assignments"
        ordering = ["-effective_from", "employee__employee_code"]
        indexes = [
            models.Index(
                fields=["employee", "status", "effective_from"],
                name="idx_att_sa_emp_stat_from",
            ),
            models.Index(
                fields=["department", "effective_from"],
                name="idx_att_sa_dept_from",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(effective_to__isnull=True)
                | models.Q(effective_to__gte=models.F("effective_from")),
                name="ck_att_sa_date_order",
            )
        ]

    def clean(self):
        super().clean()
        if self.effective_to and self.effective_from and self.effective_to < self.effective_from:
            raise ValidationError(
                {"effective_to": "Effective end date cannot precede effective start date."}
            )

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "Shift assignment history cannot be hard-deleted; cancel or reassign instead."
        )


class HolidayCalendar(DecoupledAuditableModel):
    hospital = models.ForeignKey(
        "administration.HospitalProfile",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="attendance_holidays",
    )
    holiday_date = models.DateField()
    name = models.CharField(max_length=160)
    holiday_type = models.CharField(
        max_length=24, choices=HolidayType.choices, default=HolidayType.PUBLIC
    )
    is_optional = models.BooleanField(default=False)
    notes = models.TextField(blank=True, default="")

    class Meta:
        db_table = "att_holidays"
        ordering = ["holiday_date"]
        constraints = [
            models.UniqueConstraint(
                fields=["hospital", "holiday_date"],
                name="uq_att_holiday_hospital_date",
            )
        ]

    def __str__(self) -> str:
        return f"{self.holiday_date} - {self.name}"


class AttendanceRecord(DecoupledAuditableModel):
    employee = models.ForeignKey(
        Employee, on_delete=models.PROTECT, related_name="attendance_records"
    )
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="attendance_records"
    )
    attendance_date = models.DateField(db_index=True)
    shift_assignment = models.ForeignKey(
        ShiftAssignment,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="attendance_records",
    )
    status = models.CharField(
        max_length=24,
        choices=AttendanceStatus.choices,
        default=AttendanceStatus.PRESENT,
        db_index=True,
    )
    source = models.CharField(
        max_length=24,
        choices=AttendanceSource.choices,
        default=AttendanceSource.MANUAL,
    )
    check_in_at = models.DateTimeField(null=True, blank=True)
    check_out_at = models.DateTimeField(null=True, blank=True)
    worked_minutes = models.PositiveIntegerField(default=0)
    overtime_minutes = models.PositiveIntegerField(default=0)

    # Geofence & device audit metadata
    check_in_latitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    check_in_longitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True
    )
    check_in_distance_meters = models.PositiveIntegerField(null=True, blank=True)
    geofence_status = models.CharField(
        max_length=24,
        choices=GeofenceStatus.choices,
        default=GeofenceStatus.NOT_APPLICABLE,
    )
    device_ip = models.GenericIPAddressField(null=True, blank=True)
    device_user_agent = models.CharField(max_length=300, blank=True, default="")
    remarks = models.TextField(blank=True, default="")

    class Meta:
        db_table = "att_attendance_records"
        ordering = ["-attendance_date", "employee__employee_code"]
        constraints = [
            models.UniqueConstraint(
                fields=["employee", "attendance_date"],
                name="uq_att_emp_date",
            )
        ]
        indexes = [
            models.Index(
                fields=["department", "attendance_date"],
                name="idx_att_dept_date",
            ),
            models.Index(
                fields=["status", "attendance_date"],
                name="idx_att_status_date",
            ),
        ]

    def clean(self):
        super().clean()
        if self.check_in_at and self.check_out_at and self.check_out_at < self.check_in_at:
            raise ValidationError(
                {"check_out_at": "Check-out timestamp cannot precede check-in timestamp."}
            )

    def delete(self, *args, **kwargs):
        raise PermissionError(
            "Attendance records cannot be hard-deleted; use corrections for adjustments."
        )


class AttendanceCorrection(DecoupledAuditableModel):
    attendance_record = models.ForeignKey(
        AttendanceRecord, on_delete=models.PROTECT, related_name="corrections"
    )
    requested_by_id = models.UUIDField(db_index=True)
    requested_status = models.CharField(max_length=24, choices=AttendanceStatus.choices)
    requested_check_in_at = models.DateTimeField(null=True, blank=True)
    requested_check_out_at = models.DateTimeField(null=True, blank=True)
    reason = models.TextField()
    status = models.CharField(
        max_length=20,
        choices=CorrectionStatus.choices,
        default=CorrectionStatus.PENDING,
        db_index=True,
    )
    reviewed_by_id = models.UUIDField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.TextField(blank=True, default="")
    previous_snapshot = models.JSONField(default=dict)

    class Meta:
        db_table = "att_attendance_corrections"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["attendance_record"],
                condition=models.Q(status=CorrectionStatus.PENDING),
                name="uq_att_corr_pending_record",
            )
        ]

    def clean(self):
        super().clean()
        if (
            self.requested_check_in_at
            and self.requested_check_out_at
            and self.requested_check_out_at < self.requested_check_in_at
        ):
            raise ValidationError(
                {"requested_check_out_at": "Check-out cannot precede check-in."}
            )

    def delete(self, *args, **kwargs):
        raise PermissionError("Attendance correction history cannot be hard-deleted.")
