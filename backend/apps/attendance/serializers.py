from rest_framework import serializers

from .models import (
    AttendanceCorrection,
    AttendanceRecord,
    CorrectionStatus,
    HolidayCalendar,
    ShiftAssignment,
    ShiftDefinition,
)


class ShiftDefinitionSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(
        source="department.name", read_only=True, default=""
    )

    class Meta:
        model = ShiftDefinition
        fields = [
            "id",
            "code",
            "name",
            "department",
            "department_name",
            "start_time",
            "end_time",
            "is_overnight",
            "grace_minutes",
            "break_minutes",
            "standard_hours",
            "description",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class ShiftAssignmentSerializer(serializers.ModelSerializer):
    employee_code = serializers.CharField(source="employee.employee_code", read_only=True)
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    shift_code = serializers.CharField(source="shift.code", read_only=True)
    shift_name = serializers.CharField(source="shift.name", read_only=True)
    start_time = serializers.TimeField(source="shift.start_time", read_only=True)
    end_time = serializers.TimeField(source="shift.end_time", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)

    class Meta:
        model = ShiftAssignment
        fields = [
            "id",
            "employee",
            "employee_code",
            "employee_name",
            "shift",
            "shift_code",
            "shift_name",
            "start_time",
            "end_time",
            "department",
            "department_name",
            "effective_from",
            "effective_to",
            "roster_role",
            "status",
            "notes",
            "is_active",
            "created_at",
        ]


class ShiftAssignmentCreateSerializer(serializers.Serializer):
    employee = serializers.UUIDField()
    shift = serializers.UUIDField()
    department = serializers.UUIDField(required=False, allow_null=True)
    effective_from = serializers.DateField()
    effective_to = serializers.DateField(required=False, allow_null=True)
    roster_role = serializers.CharField(required=False, allow_blank=True, max_length=40, default="")
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    reassign_existing = serializers.BooleanField(default=False)


class HolidayCalendarSerializer(serializers.ModelSerializer):
    class Meta:
        model = HolidayCalendar
        fields = [
            "id",
            "holiday_date",
            "name",
            "holiday_type",
            "is_optional",
            "notes",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]


class AttendanceRecordSerializer(serializers.ModelSerializer):
    employee_code = serializers.CharField(source="employee.employee_code", read_only=True)
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    shift_name = serializers.CharField(
        source="shift_assignment.shift.name", read_only=True, default=None
    )

    class Meta:
        model = AttendanceRecord
        fields = [
            "id",
            "employee",
            "employee_code",
            "employee_name",
            "department",
            "department_name",
            "attendance_date",
            "shift_assignment",
            "shift_name",
            "status",
            "source",
            "check_in_at",
            "check_out_at",
            "worked_minutes",
            "overtime_minutes",
            "check_in_distance_meters",
            "geofence_status",
            "device_ip",
            "remarks",
            "created_at",
        ]


class AttendanceRecordCreateSerializer(serializers.ModelSerializer):
    department = serializers.UUIDField(required=False, allow_null=True)

    class Meta:
        model = AttendanceRecord
        fields = [
            "employee",
            "department",
            "attendance_date",
            "shift_assignment",
            "status",
            "source",
            "check_in_at",
            "check_out_at",
            "remarks",
        ]


class CheckInSerializer(serializers.Serializer):
    employee = serializers.UUIDField()
    latitude = serializers.FloatField(required=False, allow_null=True)
    longitude = serializers.FloatField(required=False, allow_null=True)
    allow_exception = serializers.BooleanField(default=False)
    remarks = serializers.CharField(required=False, allow_blank=True, default="")


class AttendanceCorrectionSerializer(serializers.ModelSerializer):
    employee_code = serializers.CharField(
        source="attendance_record.employee.employee_code", read_only=True
    )
    employee_name = serializers.CharField(
        source="attendance_record.employee.full_name", read_only=True
    )
    attendance_date = serializers.DateField(
        source="attendance_record.attendance_date", read_only=True
    )

    class Meta:
        model = AttendanceCorrection
        fields = [
            "id",
            "attendance_record",
            "employee_code",
            "employee_name",
            "attendance_date",
            "requested_by_id",
            "requested_status",
            "requested_check_in_at",
            "requested_check_out_at",
            "reason",
            "status",
            "reviewed_by_id",
            "reviewed_at",
            "review_notes",
            "previous_snapshot",
            "created_at",
        ]


class AttendanceCorrectionCreateSerializer(serializers.Serializer):
    requested_status = serializers.ChoiceField(
        choices=AttendanceRecord._meta.get_field("status").choices
    )
    requested_check_in_at = serializers.DateTimeField(required=False, allow_null=True)
    requested_check_out_at = serializers.DateTimeField(required=False, allow_null=True)
    reason = serializers.CharField()


class AttendanceCorrectionReviewSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=CorrectionStatus.choices)
    review_notes = serializers.CharField(required=False, allow_blank=True, default="")


class ApprovedLeaveReportSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    employee_id = serializers.UUIDField()
    employee_code = serializers.CharField()
    employee_name = serializers.CharField()
    department_name = serializers.CharField()
    leave_type = serializers.CharField()
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    days_count = serializers.CharField()


class AttendanceReportLeaveSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    leave_type = serializers.CharField()
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    days_count = serializers.CharField()


class AttendanceReportRowSerializer(serializers.Serializer):
    employee_id = serializers.UUIDField()
    employee_code = serializers.CharField()
    employee_name = serializers.CharField()
    department_name = serializers.CharField()
    total_days = serializers.IntegerField()
    present_days = serializers.IntegerField()
    late_days = serializers.IntegerField()
    early_departure_days = serializers.IntegerField()
    half_days = serializers.IntegerField()
    absent_days = serializers.IntegerField()
    on_leave_days = serializers.IntegerField()
    holiday_days = serializers.IntegerField()
    week_off_days = serializers.IntegerField()
    on_duty_days = serializers.IntegerField()
    total_worked_minutes = serializers.IntegerField()
    total_overtime_minutes = serializers.IntegerField()
    approved_leave_records = AttendanceReportLeaveSerializer(many=True)


class AttendanceReportSerializer(serializers.Serializer):
    month = serializers.CharField(allow_null=True)
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    rows = AttendanceReportRowSerializer(many=True)
    approved_leave_records = ApprovedLeaveReportSerializer(many=True)
