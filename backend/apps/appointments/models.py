import uuid

from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField, RangeOperators
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Func, Q, Value

from apps.administration.models import Department, ServiceCatalog, Specialization
from apps.patients.models import Patient


class TsTzRange(Func):
    """PostgreSQL tstzrange(lower, upper, '[)') SQL expression for GIST exclusions."""

    function = "tstzrange"
    output_field = DateTimeRangeField()


class AppointmentDeleteGuardQuerySet(models.QuerySet):
    """Block bulk physical deletion of historical appointment and doctor records."""

    def delete(self):
        raise PermissionError(
            f"{self.model.__name__} records cannot be hard-deleted (POL-11 / FR-APT)."
        )


class NonDeletableManager(models.Manager):
    def get_queryset(self):
        return AppointmentDeleteGuardQuerySet(self.model, using=self._db)


class NonDeletableAppointmentModel(models.Model):
    """Enforce non-destructive historical retention across B-owned FR-APT tables."""

    objects = NonDeletableManager()

    class Meta:
        abstract = True

    def delete(self, *args, **kwargs):
        raise PermissionError(
            f"{self.__class__.__name__} records cannot be hard-deleted (POL-11 / FR-APT)."
        )


class AppointmentStatus(models.TextChoices):
    REQUESTED = "requested", "Requested"
    CONFIRMED = "confirmed", "Confirmed"
    REJECTED = "rejected", "Rejected"
    CHECKED_IN = "checked_in", "Checked In"
    WAITING = "waiting", "Waiting"
    IN_CONSULTATION = "in_consultation", "In Consultation"
    COMPLETED = "completed", "Completed"
    CANCELLED = "cancelled", "Cancelled"
    NO_SHOW = "no_show", "No Show"


ACTIVE_APPOINTMENT_STATUSES = (
    AppointmentStatus.CONFIRMED,
    AppointmentStatus.CHECKED_IN,
    AppointmentStatus.WAITING,
    AppointmentStatus.IN_CONSULTATION,
)

RESCHEDULABLE_APPOINTMENT_STATUSES = (
    AppointmentStatus.REQUESTED,
    AppointmentStatus.CONFIRMED,
)

CANCELLABLE_APPOINTMENT_STATUSES = (
    AppointmentStatus.REQUESTED,
    AppointmentStatus.CONFIRMED,
    AppointmentStatus.CHECKED_IN,
    AppointmentStatus.WAITING,
)


class VisitType(models.TextChoices):
    NEW = "new", "New Consultation"
    FOLLOW_UP = "follow_up", "Follow-up"
    URGENT = "urgent", "Urgent"


class BookingSource(models.TextChoices):
    COUNTER = "counter", "Counter"
    PHONE = "phone", "Phone"
    WALK_IN = "walk_in", "Walk-in"
    PORTAL = "portal", "Patient Portal"
    ASSISTED = "assisted", "Assisted"


class PhoneBookingRequest(models.Model):
    phone = models.CharField(max_length=16)
    doctor = models.ForeignKey("DoctorProfile", null=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    handled = models.BooleanField(default=False)


class DoctorProfile(NonDeletableAppointmentModel):
    """Doctor scheduling profile reusing canonical iam.User and FR-ADM masters (`FR-APT`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="doctor_profile",
    )
    employee_id = models.UUIDField(null=True, blank=True)
    registration_number = models.CharField(max_length=80, unique=True)
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="doctor_profiles",
    )
    specialization = models.ForeignKey(
        Specialization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="doctor_profiles",
    )
    consultation_duration_minutes = models.PositiveSmallIntegerField(default=15)
    consultation_room_label = models.CharField(
        max_length=40, null=True, blank=True, default=""
    )
    default_service = models.ForeignKey(
        ServiceCatalog,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="doctor_profiles",
    )
    is_available_for_booking = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "doctor_profiles"
        ordering = ["registration_number"]
        constraints = [

            models.CheckConstraint(
                condition=Q(consultation_duration_minutes__gt=0),
                name="ck_doctor_profile_duration_gt_0",
            )
        ]

    @property
    def display_name(self) -> str:
        full_name = (self.user.full_name or self.user.username or "").strip()
        if full_name.lower().startswith("dr."):
            return full_name
        return f"Dr. {full_name}"

    def clean(self):
        if self.consultation_duration_minutes <= 0:
            raise ValidationError(
                {"consultation_duration_minutes": "Must be greater than 0."}
            )
        if not self.department.is_clinical:
            raise ValidationError(
                {"department": "Doctor profile department must be clinical."}
            )

    def __str__(self) -> str:
        return f"{self.display_name} ({self.registration_number})"


class DoctorSchedule(NonDeletableAppointmentModel):
    """Fixed weekly OPD working schedule window for a bookable doctor (`FR-APT`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.PROTECT,
        related_name="schedules",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="doctor_schedules",
    )
    weekday = models.PositiveSmallIntegerField()  # ISO weekday: 1 (Mon) .. 7 (Sun)
    start_time = models.TimeField()
    end_time = models.TimeField()
    slot_duration_minutes = models.PositiveSmallIntegerField(default=15)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "doctor_schedules"
        ordering = ["weekday", "start_time"]
        indexes = [
            models.Index(
                fields=["doctor", "weekday", "effective_from", "effective_to"],
                name="idx_doc_sched_lookup",
            )
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(weekday__gte=1, weekday__lte=7),
                name="ck_doctor_schedule_weekday_1_7",
            ),
            models.CheckConstraint(
                condition=Q(end_time__gt=F("start_time")),
                name="ck_doctor_schedule_end_after_start",
            ),
            models.CheckConstraint(
                condition=Q(slot_duration_minutes__gt=0),
                name="ck_doctor_schedule_slot_gt_0",
            ),
            models.CheckConstraint(
                condition=Q(effective_to__isnull=True)
                | Q(effective_to__gte=F("effective_from")),
                name="ck_doctor_schedule_effective_range",
            ),
        ]

    def clean(self):
        if self.weekday < 1 or self.weekday > 7:
            raise ValidationError({"weekday": "Weekday must be between 1 and 7."})
        if self.end_time <= self.start_time:
            raise ValidationError({"end_time": "end_time must be after start_time."})
        if self.slot_duration_minutes <= 0:
            raise ValidationError({"slot_duration_minutes": "Must be greater than 0."})
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValidationError(
                {"effective_to": "effective_to must be on or after effective_from."}
            )
        if self.doctor_id and self.department_id and self.department_id != self.doctor.department_id:
            raise ValidationError(
                {"department": "Schedule department must match doctor department."}
            )


class Appointment(NonDeletableAppointmentModel):
    """Reception-managed appointment with PostgreSQL btree_gist exclusion protection."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    appointment_number = models.CharField(max_length=30, unique=True)
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="appointments",
    )
    portal_user = models.ForeignKey(
        "iam.User",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="pre_registration_appointments",
    )
    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.PROTECT,
        related_name="appointments",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="appointments",
    )
    schedule = models.ForeignKey(
        DoctorSchedule,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="appointments",
    )
    service = models.ForeignKey(
        ServiceCatalog,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="appointments",
    )
    service_code = models.CharField(max_length=60, blank=True, default="")
    appointment_date = models.DateField()
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    visit_type = models.CharField(
        max_length=30, choices=VisitType.choices, default=VisitType.NEW
    )
    booking_source = models.CharField(
        max_length=30, choices=BookingSource.choices, default=BookingSource.COUNTER
    )
    status = models.CharField(
        max_length=20,
        choices=AppointmentStatus.choices,
        default=AppointmentStatus.CONFIRMED,
    )
    remarks = models.CharField(max_length=300, blank=True, default="")
    booked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="booked_appointments",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_appointments",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="rejected_appointments",
    )
    rejected_at = models.DateTimeField(null=True, blank=True)
    reject_reason = models.TextField(blank=True, default="")
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cancelled_appointments",
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.TextField(blank=True, default="")
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "appointments"
        ordering = ["start_at", "-created_at"]
        indexes = [
            models.Index(fields=["doctor", "start_at", "end_at"], name="idx_appt_doc_slot"),
            models.Index(fields=["patient", "appointment_date"], name="idx_appt_pat_date"),
            models.Index(
                fields=["department", "appointment_date", "status"],
                name="idx_appt_dept_date_status",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(patient__isnull=False) | Q(portal_user__isnull=False),
                name="ck_appointment_booking_identity_present",
            ),
            models.CheckConstraint(
                condition=Q(end_at__gt=F("start_at")),
                name="ck_appointment_end_after_start",
            ),
            ExclusionConstraint(
                name="excl_appointment_active_doctor_slot",
                expressions=[
                    (TsTzRange("start_at", "end_at", Value("[)")), RangeOperators.OVERLAPS),
                    ("doctor", RangeOperators.EQUAL),
                ],
                condition=Q(status__in=ACTIVE_APPOINTMENT_STATUSES),
                index_type="GIST",
            ),
        ]

    def clean(self):
        if self.end_at <= self.start_at:
            raise ValidationError({"end_at": "end_at must be strictly after start_at."})

    def __str__(self) -> str:
        return f"{self.appointment_number} ({self.status})"


class QueueTokenStatus(models.TextChoices):
    WAITING = "waiting", "Waiting"
    CALLED = "called", "Called"
    RECALLED = "recalled", "Recalled"
    IN_SERVICE = "in_service", "In Service"
    SKIPPED = "skipped", "Skipped"
    COMPLETED = "completed", "Completed"
    CANCELLED = "cancelled", "Cancelled"


ACTIVE_QUEUE_TOKEN_STATUSES = (
    QueueTokenStatus.WAITING,
    QueueTokenStatus.CALLED,
    QueueTokenStatus.RECALLED,
    QueueTokenStatus.IN_SERVICE,
    QueueTokenStatus.SKIPPED,
)


class QueueSequence(models.Model):
    """Per-department IST daily sequential queue counter (`FR-QUE`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="queue_sequences",
    )
    queue_date = models.DateField()
    current_value = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "queue_sequences"
        constraints = [
            models.UniqueConstraint(
                fields=["department", "queue_date"],
                name="uq_queue_seq_dept_date",
            )
        ]

    def __str__(self) -> str:
        return f"{self.department.code} {self.queue_date} ({self.current_value})"


class QueueToken(NonDeletableAppointmentModel):
    """Departmental patient queue token with atomic active-appointment guard (`FR-QUE`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    token_number = models.CharField(max_length=20)
    sequence_number = models.PositiveIntegerField()
    queue_date = models.DateField()
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="queue_tokens",
    )
    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="queue_tokens",
    )
    patient = models.ForeignKey(
        Patient,
        on_delete=models.PROTECT,
        related_name="queue_tokens",
    )
    appointment = models.ForeignKey(
        Appointment,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="queue_tokens",
    )
    encounter = models.ForeignKey(
        "opd.Encounter",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="queue_tokens",
    )
    priority = models.PositiveSmallIntegerField(default=3)
    counter_label = models.CharField(max_length=40, blank=True, default="")
    status = models.CharField(
        max_length=20,
        choices=QueueTokenStatus.choices,
        default=QueueTokenStatus.WAITING,
    )
    skip_reason = models.CharField(max_length=300, blank=True, default="")
    cancel_reason = models.CharField(max_length=300, blank=True, default="")
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cancelled_queue_tokens",
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    called_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_queue_tokens",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "queue_tokens"
        ordering = ["priority", "sequence_number", "-created_at"]
        indexes = [
            models.Index(
                fields=["department", "queue_date", "status", "priority"],
                name="idx_qt_dept_date_status_prio",
            ),
            models.Index(fields=["patient", "queue_date"], name="idx_qt_patient_date"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["department", "queue_date", "token_number"],
                name="uq_queue_token_dept_date_number",
            ),
            models.UniqueConstraint(
                fields=["department", "queue_date", "sequence_number"],
                name="uq_queue_token_dept_date_seq",
            ),
            models.UniqueConstraint(
                fields=["appointment"],
                condition=Q(
                    appointment__isnull=False,
                    status__in=ACTIVE_QUEUE_TOKEN_STATUSES,
                ),
                name="uq_queue_token_active_appointment",
            ),
            models.UniqueConstraint(
                fields=["encounter"],
                condition=Q(
                    encounter__isnull=False,
                    status__in=ACTIVE_QUEUE_TOKEN_STATUSES,
                ),
                name="uq_queue_token_active_encounter",
            ),
            models.CheckConstraint(
                condition=Q(priority__gte=1, priority__lte=5),
                name="ck_queue_token_priority_1_5",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="ck_queue_token_version_gte_1",
            ),
        ]

    @property
    def display_token(self) -> str:
        return self.token_number

    def __str__(self) -> str:
        return f"{self.token_number} ({self.status})"
