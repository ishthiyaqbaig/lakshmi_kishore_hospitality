from rest_framework import serializers

from .models import (
    Designation,
    Employee,
    EmployeeDocument,
    EmployeeEmergencyContact,
    EmployeeLeaveRecord,
    EmployeeLifecycleEvent,
    EmployeePerformanceReview,
    EmployeeQualification,
    EmployeeTrainingRecord,
    EmploymentType,
    LifecycleEventType,
    OnboardingRecord,
    ProfessionalCredential,
    RecruitmentRecord,
    VerificationStatus,
)


class DesignationSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True, default="")

    class Meta:
        model = Designation
        fields = [
            "id",
            "code",
            "name",
            "department",
            "department_name",
            "category",
            "grade_level",
            "description",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class EmploymentTypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmploymentType
        fields = [
            "id",
            "code",
            "name",
            "description",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class EmployeeSummarySerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    department_code = serializers.CharField(source="department.code", read_only=True)
    designation_name = serializers.CharField(source="designation.name", read_only=True)
    employment_type_name = serializers.CharField(source="employment_type.name", read_only=True)
    user_username = serializers.CharField(source="user.username", read_only=True, default=None)

    class Meta:
        model = Employee
        fields = [
            "id",
            "employee_code",
            "full_name",
            "first_name",
            "last_name",
            "work_email",
            "phone",
            "department",
            "department_code",
            "department_name",
            "designation",
            "designation_name",
            "employment_type",
            "employment_type_name",
            "employment_status",
            "joining_date",
            "user",
            "user_username",
            "doctor_profile_id",
            "is_active",
            "created_at",
        ]


class EmployeeDetailSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    department_code = serializers.CharField(source="department.code", read_only=True)
    designation_name = serializers.CharField(source="designation.name", read_only=True)
    employment_type_name = serializers.CharField(source="employment_type.name", read_only=True)
    user_username = serializers.CharField(source="user.username", read_only=True, default=None)
    reporting_manager_name = serializers.CharField(
        source="reporting_manager.full_name", read_only=True, default=None
    )

    class Meta:
        model = Employee
        fields = [
            "id",
            "employee_code",
            "user",
            "user_username",
            "doctor_profile_id",
            "first_name",
            "middle_name",
            "last_name",
            "full_name",
            "date_of_birth",
            "gender",
            "blood_group",
            "work_email",
            "personal_email",
            "phone",
            "alternate_phone",
            "address_line",
            "city",
            "district",
            "state",
            "pin_code",
            "department",
            "department_code",
            "department_name",
            "designation",
            "designation_name",
            "employment_type",
            "employment_type_name",
            "reporting_manager",
            "reporting_manager_name",
            "employment_status",
            "joining_date",
            "confirmation_date",
            "separation_date",
            "separation_reason",
            "pan_number",
            "aadhaar_last4",
            "bank_account_last4",
            "confidential_notes",
            "is_active",
            "created_at",
            "updated_at",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self.context.get("can_view_confidential", False):
            for secret_field in (
                "pan_number",
                "aadhaar_last4",
                "bank_account_last4",
                "confidential_notes",
            ):
                data.pop(secret_field, None)
        return data


class EmployeeCreateSerializer(serializers.ModelSerializer):
    employee_code = serializers.CharField(required=False, allow_blank=True, max_length=30)

    class Meta:
        model = Employee
        fields = [
            "employee_code",
            "user",
            "doctor_profile_id",
            "first_name",
            "middle_name",
            "last_name",
            "date_of_birth",
            "gender",
            "blood_group",
            "work_email",
            "personal_email",
            "phone",
            "alternate_phone",
            "address_line",
            "city",
            "district",
            "state",
            "pin_code",
            "department",
            "designation",
            "employment_type",
            "reporting_manager",
            "employment_status",
            "joining_date",
            "confirmation_date",
            "pan_number",
            "aadhaar_last4",
            "bank_account_last4",
            "confidential_notes",
        ]


class EmployeePatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Employee
        fields = [
            "user",
            "doctor_profile_id",
            "first_name",
            "middle_name",
            "last_name",
            "date_of_birth",
            "gender",
            "blood_group",
            "work_email",
            "personal_email",
            "phone",
            "alternate_phone",
            "address_line",
            "city",
            "district",
            "state",
            "pin_code",
            "department",
            "designation",
            "employment_type",
            "reporting_manager",
            "employment_status",
            "confirmation_date",
            "pan_number",
            "aadhaar_last4",
            "bank_account_last4",
            "confidential_notes",
            "is_active",
        ]


class EmployeeLifecycleTransitionSerializer(serializers.Serializer):
    event_type = serializers.ChoiceField(choices=LifecycleEventType.choices)
    effective_date = serializers.DateField()
    to_department = serializers.UUIDField(required=False, allow_null=True)
    to_designation = serializers.UUIDField(required=False, allow_null=True)
    to_status = serializers.CharField(required=False, allow_blank=True, max_length=30)
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class EmployeeLifecycleEventSerializer(serializers.ModelSerializer):
    from_department_name = serializers.CharField(
        source="from_department.name", read_only=True, default=None
    )
    to_department_name = serializers.CharField(
        source="to_department.name", read_only=True, default=None
    )
    from_designation_name = serializers.CharField(
        source="from_designation.name", read_only=True, default=None
    )
    to_designation_name = serializers.CharField(
        source="to_designation.name", read_only=True, default=None
    )

    class Meta:
        model = EmployeeLifecycleEvent
        fields = [
            "id",
            "employee",
            "event_type",
            "effective_date",
            "from_department",
            "from_department_name",
            "to_department",
            "to_department_name",
            "from_designation",
            "from_designation_name",
            "to_designation",
            "to_designation_name",
            "from_status",
            "to_status",
            "reason",
            "metadata",
            "recorded_by_id",
            "created_at",
        ]


class EmployeeDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeDocument
        fields = [
            "id",
            "employee",
            "document_type",
            "title",
            "original_filename",
            "mime_type",
            "file_size_bytes",
            "sha256_checksum",
            "version",
            "replaces_document",
            "is_latest",
            "is_confidential",
            "uploaded_by_id",
            "notes",
            "created_at",
        ]


class EmployeeDocumentUploadSerializer(serializers.Serializer):
    file = serializers.FileField()
    document_type = serializers.ChoiceField(
        choices=EmployeeDocument._meta.get_field("document_type").choices
    )
    title = serializers.CharField(max_length=200)
    is_confidential = serializers.BooleanField(default=True)
    replaces_document = serializers.UUIDField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class RecruitmentRecordSerializer(serializers.ModelSerializer):
    requisition_code = serializers.CharField(required=False, allow_blank=True, max_length=30)
    department_name = serializers.CharField(source="department.name", read_only=True)
    designation_name = serializers.CharField(source="designation.name", read_only=True)
    employment_type_name = serializers.CharField(source="employment_type.name", read_only=True)

    class Meta:
        model = RecruitmentRecord
        fields = [
            "id",
            "requisition_code",
            "candidate_name",
            "candidate_email",
            "candidate_phone",
            "department",
            "department_name",
            "designation",
            "designation_name",
            "employment_type",
            "employment_type_name",
            "status",
            "source",
            "applied_date",
            "expected_joining_date",
            "interviewer_notes",
            "hired_employee",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "hired_employee", "created_at", "updated_at"]


class HireCandidateSerializer(serializers.Serializer):
    joining_date = serializers.DateField()
    phone = serializers.CharField(required=False, allow_blank=True, max_length=20)
    iam_access_requested = serializers.BooleanField(default=False)


class OnboardingRecordSerializer(serializers.ModelSerializer):
    employee_code = serializers.CharField(source="employee.employee_code", read_only=True)
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    department_name = serializers.CharField(source="employee.department.name", read_only=True)

    class Meta:
        model = OnboardingRecord
        fields = [
            "id",
            "employee",
            "employee_code",
            "employee_name",
            "department_name",
            "recruitment_record",
            "joining_date",
            "status",
            "checklist",
            "iam_access_requested",
            "completed_at",
            "completed_by_id",
            "notes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "employee",
            "recruitment_record",
            "completed_at",
            "completed_by_id",
            "created_at",
            "updated_at",
        ]


class EmployeeQualificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeQualification
        fields = [
            "id",
            "employee",
            "qualification_type",
            "degree_or_certificate",
            "specialization",
            "institution",
            "year_completed",
            "verification_status",
            "verified_by_id",
            "verified_at",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "employee",
            "verified_by_id",
            "verified_at",
            "created_at",
        ]


class ProfessionalCredentialSerializer(serializers.ModelSerializer):
    employee_code = serializers.CharField(source="employee.employee_code", read_only=True)
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    department_name = serializers.CharField(source="employee.department.name", read_only=True)

    class Meta:
        model = ProfessionalCredential
        fields = [
            "id",
            "employee",
            "employee_code",
            "employee_name",
            "department_name",
            "credential_name",
            "registration_number",
            "issuing_authority",
            "issued_date",
            "expiry_date",
            "verification_status",
            "verified_by_id",
            "verified_at",
            "notes",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "employee",
            "verified_by_id",
            "verified_at",
            "created_at",
        ]


class VerifyCredentialSerializer(serializers.Serializer):
    verification_status = serializers.ChoiceField(choices=VerificationStatus.choices)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class EmployeeLeaveRecordSerializer(serializers.ModelSerializer):
    def validate_status(self, value):
        if value != "recorded":
            raise serializers.ValidationError("Use the dedicated leave decision workflow.")
        return value

    class Meta:
        model = EmployeeLeaveRecord
        fields = [
            "id",
            "employee",
            "leave_type",
            "start_date",
            "end_date",
            "days_count",
            "status",
            "external_att_reference",
            "reason",
            "notes",
            "recorded_by_id",
            "created_at",
        ]
        read_only_fields = ["id", "employee", "recorded_by_id", "created_at"]


class EmployeeTrainingRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeTrainingRecord
        fields = [
            "id",
            "employee",
            "program_name",
            "category",
            "provider",
            "start_date",
            "completion_date",
            "status",
            "certificate_reference",
            "notes",
            "created_at",
        ]
        read_only_fields = ["id", "employee", "created_at"]


class EmployeePerformanceReviewSerializer(serializers.ModelSerializer):
    reviewer_employee_name = serializers.CharField(
        source="reviewer_employee.full_name", read_only=True, default=None
    )

    class Meta:
        model = EmployeePerformanceReview
        fields = [
            "id",
            "employee",
            "review_period",
            "review_date",
            "reviewer_employee",
            "reviewer_employee_name",
            "reviewer_name",
            "rating",
            "status",
            "summary",
            "goals",
            "created_at",
        ]
        read_only_fields = ["id", "employee", "created_at"]


class EmployeeEmergencyContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeEmergencyContact
        fields = [
            "id",
            "employee",
            "contact_name",
            "relationship",
            "phone",
            "alternate_phone",
            "address",
            "is_primary",
            "created_at",
        ]
        read_only_fields = ["id", "employee", "created_at"]
