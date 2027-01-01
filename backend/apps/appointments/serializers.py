from rest_framework import serializers

from apps.administration.models import Department

from .models import (
    Appointment,
    BookingSource,
    DoctorProfile,
    DoctorSchedule,
    VisitType,
)


class DoctorScheduleSummarySerializer(serializers.ModelSerializer):
    department_id = serializers.UUIDField(read_only=True)
    start_time = serializers.TimeField(format="%H:%M", read_only=True)
    end_time = serializers.TimeField(format="%H:%M", read_only=True)

    class Meta:
        model = DoctorSchedule
        fields = [
            "id",
            "department_id",
            "weekday",
            "start_time",
            "end_time",
            "slot_duration_minutes",
            "effective_from",
            "effective_to",
            "is_active",
        ]


class DoctorProfileSerializer(serializers.ModelSerializer):
    display_name = serializers.CharField(read_only=True)
    department_id = serializers.UUIDField(read_only=True)
    department_code = serializers.CharField(source="department.code", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    specialization_id = serializers.UUIDField(read_only=True)
    specialization_name = serializers.SerializerMethodField()
    default_service_code = serializers.SerializerMethodField()
    schedules = DoctorScheduleSummarySerializer(many=True, read_only=True)

    class Meta:
        model = DoctorProfile
        fields = [
            "id",
            "user_id",
            "display_name",
            "registration_number",
            "department_id",
            "department_code",
            "department_name",
            "specialization_id",
            "specialization_name",
            "consultation_duration_minutes",
            "consultation_room_label",
            "default_service_code",
            "is_available_for_booking",
            "schedules",
        ]

    def get_specialization_name(self, obj: DoctorProfile) -> str | None:
        return obj.specialization.name if obj.specialization_id else None

    def get_default_service_code(self, obj: DoctorProfile) -> str | None:
        return obj.default_service.service_code if obj.default_service_id else None


class PublicDoctorDirectorySerializer(serializers.ModelSerializer):
    """Deliberately limited public doctor information; no staff identifiers or schedules."""
    display_name = serializers.CharField(read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    specialization_name = serializers.CharField(source="specialization.name", read_only=True, allow_null=True)

    class Meta:
        model = DoctorProfile
        fields = ["id", "display_name", "department_name", "specialization_name"]


class RestrictedPatientDepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ["id", "code", "name"]


class RestrictedPatientDoctorSerializer(serializers.ModelSerializer):
    display_name = serializers.CharField(read_only=True)
    department_id = serializers.UUIDField(read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    specialization_name = serializers.CharField(
        source="specialization.name", read_only=True, allow_null=True
    )

    class Meta:
        model = DoctorProfile
        fields = ["id", "display_name", "department_id", "department_name", "specialization_name"]


class PreRegistrationAppointmentRequestSerializer(serializers.Serializer):
    """A request deliberately excludes patient, account, and hospital ownership fields."""

    doctor_id = serializers.UUIDField()
    department_id = serializers.UUIDField()
    start_at = serializers.DateTimeField()
    end_at = serializers.DateTimeField(required=False, allow_null=True)
    visit_type = serializers.ChoiceField(
        choices=VisitType.choices, required=False, default=VisitType.NEW
    )
    remarks = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    service_code = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")

    def validate_remarks(self, value):
        return (value or "").strip()

    def validate_service_code(self, value):
        return (value or "").strip()

    def validate(self, attrs):
        if hasattr(self.initial_data, "keys"):
            unsupported = sorted(set(self.initial_data.keys()) - set(self.fields.keys()))
            if unsupported:
                raise serializers.ValidationError(
                    {field: ["This field is not accepted."] for field in unsupported}
                )
        return attrs


class PreRegistrationAppointmentStatusSerializer(serializers.ModelSerializer):
    doctor_id = serializers.UUIDField(read_only=True)
    doctor_name = serializers.CharField(source="doctor.display_name", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)

    class Meta:
        model = Appointment
        fields = [
              "id", "appointment_number", "doctor_id", "doctor_name", "department_name",
            "appointment_date", "start_at", "end_at", "status", "remarks",
            "created_at", "approved_at",
        ]
        read_only_fields = fields


class EligibleStaffUserSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    username = serializers.CharField(read_only=True)
    full_name = serializers.CharField(read_only=True)


class DoctorProfileCreateSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    registration_number = serializers.CharField(max_length=80, trim_whitespace=True)
    department_id = serializers.UUIDField()
    specialization_id = serializers.UUIDField(required=False, allow_null=True)
    consultation_duration_minutes = serializers.IntegerField(
        min_value=5, max_value=240, required=False, default=15
    )
    consultation_room_label = serializers.CharField(
        max_length=40, required=False, allow_blank=True, default=""
    )
    default_service_code = serializers.CharField(
        max_length=60, required=False, allow_blank=True, default=""
    )
    is_available_for_booking = serializers.BooleanField(required=False, default=True)

    def validate_registration_number(self, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            raise serializers.ValidationError("registration_number cannot be blank.")
        return cleaned

    def validate_consultation_room_label(self, value: str) -> str:
        return (value or "").strip()

    def validate_default_service_code(self, value: str) -> str:
        return (value or "").strip()


class DoctorProfileUpdateSerializer(serializers.Serializer):
    registration_number = serializers.CharField(
        max_length=80, required=False, trim_whitespace=True
    )
    department_id = serializers.UUIDField(required=False)
    specialization_id = serializers.UUIDField(required=False, allow_null=True)
    consultation_duration_minutes = serializers.IntegerField(
        min_value=5, max_value=240, required=False
    )
    consultation_room_label = serializers.CharField(
        max_length=40, required=False, allow_blank=True
    )
    default_service_code = serializers.CharField(
        max_length=60, required=False, allow_blank=True
    )
    is_available_for_booking = serializers.BooleanField(required=False)

    def validate_registration_number(self, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            raise serializers.ValidationError("registration_number cannot be blank.")
        return cleaned

    def validate_consultation_room_label(self, value: str) -> str:
        return (value or "").strip()

    def validate_default_service_code(self, value: str) -> str:
        return (value or "").strip()


class DoctorScheduleCreateSerializer(serializers.Serializer):
    weekday = serializers.IntegerField(min_value=1, max_value=7)
    start_time = serializers.TimeField(format="%H:%M", input_formats=["%H:%M", "%H:%M:%S"])
    end_time = serializers.TimeField(format="%H:%M", input_formats=["%H:%M", "%H:%M:%S"])
    slot_duration_minutes = serializers.IntegerField(
        min_value=5, max_value=240, required=False, default=15
    )
    effective_from = serializers.DateField()
    effective_to = serializers.DateField(required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False, default=True)

    def validate(self, attrs):
        if attrs["end_time"] <= attrs["start_time"]:
            raise serializers.ValidationError(
                {"end_time": ["end_time must be strictly after start_time."]}
            )
        if (
            attrs.get("effective_to") is not None
            and attrs["effective_to"] < attrs["effective_from"]
        ):
            raise serializers.ValidationError(
                {"effective_to": ["effective_to must be on or after effective_from."]}
            )
        return attrs


class DoctorScheduleUpdateSerializer(serializers.Serializer):
    weekday = serializers.IntegerField(min_value=1, max_value=7, required=False)
    start_time = serializers.TimeField(
        format="%H:%M", input_formats=["%H:%M", "%H:%M:%S"], required=False
    )
    end_time = serializers.TimeField(
        format="%H:%M", input_formats=["%H:%M", "%H:%M:%S"], required=False
    )
    slot_duration_minutes = serializers.IntegerField(
        min_value=5, max_value=240, required=False
    )
    effective_from = serializers.DateField(required=False)
    effective_to = serializers.DateField(required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False)


class AppointmentBookingRequestSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    doctor_id = serializers.UUIDField()
    department_id = serializers.UUIDField()
    start_at = serializers.DateTimeField()
    end_at = serializers.DateTimeField(required=False, allow_null=True)
    visit_type = serializers.ChoiceField(
        choices=VisitType.choices, required=False, default=VisitType.NEW
    )
    appointment_type = serializers.ChoiceField(
        choices=VisitType.choices, required=False, write_only=True
    )
    booking_source = serializers.ChoiceField(
        choices=BookingSource.choices, required=False, default=BookingSource.COUNTER
    )
    booking_channel = serializers.ChoiceField(
        choices=BookingSource.choices, required=False, write_only=True
    )
    remarks = serializers.CharField(
        max_length=300, required=False, allow_blank=True, default=""
    )
    reason = serializers.CharField(
        max_length=300, required=False, allow_blank=True, write_only=True
    )
    service_code = serializers.CharField(
        max_length=60, required=False, allow_blank=True, default=""
    )

    def validate(self, attrs):
        if "appointment_type" in attrs and "visit_type" not in self.initial_data:
            attrs["visit_type"] = attrs["appointment_type"]
        if "booking_channel" in attrs and "booking_source" not in self.initial_data:
            attrs["booking_source"] = attrs["booking_channel"]
        if "reason" in attrs and "remarks" not in self.initial_data:
            attrs["remarks"] = attrs["reason"]
        attrs["remarks"] = (attrs.get("remarks") or "").strip()
        attrs["service_code"] = (attrs.get("service_code") or "").strip()
        return attrs


class AppointmentRescheduleRequestSerializer(serializers.Serializer):
    new_doctor_id = serializers.UUIDField(required=False, allow_null=True)
    new_department_id = serializers.UUIDField(required=False, allow_null=True)
    new_start_at = serializers.DateTimeField()
    new_end_at = serializers.DateTimeField(required=False, allow_null=True)
    reason = serializers.CharField(
        max_length=300, required=False, allow_blank=True, default=""
    )
    service_code = serializers.CharField(
        max_length=60, required=False, allow_blank=True, default=""
    )

    def validate_reason(self, value: str) -> str:
        return (value or "").strip()

    def validate_service_code(self, value: str) -> str:
        return (value or "").strip()


class AppointmentCancelRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, allow_blank=False, trim_whitespace=True)


class AppointmentApproveRequestSerializer(serializers.Serializer):
    remarks = serializers.CharField(
        max_length=300, required=False, allow_blank=True, default=""
    )

    def validate_remarks(self, value: str) -> str:
        return (value or "").strip()


class AppointmentRejectRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, allow_blank=False, trim_whitespace=True)


class AppointmentNoShowRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default=""
    )

    def validate_reason(self, value: str) -> str:
        return (value or "").strip()


class AppointmentReminderRequestSerializer(serializers.Serializer):
    channel = serializers.ChoiceField(
        choices=[("in_app", "In-App")], required=False, default="in_app"
    )
    note = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default=""
    )

    def validate_note(self, value: str) -> str:
        return (value or "").strip()


class AppointmentDetailSerializer(serializers.ModelSerializer):
    patient_id = serializers.UUIDField(read_only=True)
    uhid = serializers.SerializerMethodField()
    portal_user_id = serializers.UUIDField(read_only=True)
    patient_name = serializers.SerializerMethodField()
    doctor_id = serializers.UUIDField(read_only=True)
    doctor_name = serializers.CharField(source="doctor.display_name", read_only=True)
    doctor_registration_number = serializers.CharField(
        source="doctor.registration_number", read_only=True
    )
    consultation_room_label = serializers.CharField(
        source="doctor.consultation_room_label", read_only=True
    )
    department_id = serializers.UUIDField(read_only=True)
    department_code = serializers.CharField(source="department.code", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    service_name = serializers.SerializerMethodField()

    class Meta:
        model = Appointment
        fields = [
            "id",
            "appointment_number",
            "patient_id",
            "portal_user_id",
            "uhid",
            "patient_name",
            "doctor_id",
            "doctor_name",
            "doctor_registration_number",
            "consultation_room_label",
            "department_id",
            "department_code",
            "department_name",
            "schedule_id",
            "service_code",
            "service_name",
            "appointment_date",
            "start_at",
            "end_at",
            "visit_type",
            "booking_source",
            "status",
            "remarks",
            "booked_by_id",
            "approved_by_id",
            "approved_at",
            "rejected_by_id",
            "rejected_at",
            "reject_reason",
            "cancelled_by_id",
            "cancelled_at",
            "cancel_reason",
            "version",
            "created_at",
            "updated_at",
        ]

    def get_patient_name(self, obj: Appointment) -> str | None:
        return obj.patient.full_name if obj.patient_id else None

    def get_uhid(self, obj: Appointment) -> str | None:
        return obj.patient.uhid if obj.patient_id else None

    def get_service_name(self, obj: Appointment) -> str | None:
        return obj.service.name if obj.service_id else None
