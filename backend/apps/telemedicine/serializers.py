from rest_framework import serializers

from apps.opd.models import FollowUpPlanStatus
from apps.patients.models import ConsentStatus
from apps.prescriptions.serializers import PrescriptionItemInputSerializer

from .models import (
    TelemedicineBookingMode,
    TelemedicineChargeTrace,
    TelemedicineConsultation,
    TelemedicineConsultationStatus,
    TelemedicineModality,
    TelemedicineParticipantAccess,
    TelemedicineParticipantRole,
    TelemedicineProviderConfig,
)


class TelemedicineProviderConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = TelemedicineProviderConfig
        fields = [
            "id",
            "hospital",
            "provider_code",
            "provider_name",
            "adapter_key",
            "is_active",
            "is_regulatory_approved",
            "regulatory_reference",
            "supports_recording",
            "notes",
            "version",
            "approved_by",
            "approved_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class TelemedicineProviderConfigUpsertSerializer(serializers.Serializer):
    provider_code = serializers.CharField(max_length=40)
    provider_name = serializers.CharField(max_length=160)
    adapter_key = serializers.CharField(max_length=60, default="fail_closed")
    is_active = serializers.BooleanField(default=True)
    is_regulatory_approved = serializers.BooleanField(default=False)
    regulatory_reference = serializers.CharField(
        required=False, allow_blank=True, max_length=160, default=""
    )
    supports_recording = serializers.BooleanField(default=False)
    notes = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_provider_code(self, value: str) -> str:
        clean = value.strip().upper()
        if not clean:
            raise serializers.ValidationError("provider_code must be non-blank.")
        return clean

    def validate(self, attrs):
        if attrs.get("is_regulatory_approved") and not (
            attrs.get("regulatory_reference") or ""
        ).strip():
            raise serializers.ValidationError(
                {
                    "regulatory_reference": (
                        "Documented regulatory_reference is required when is_regulatory_approved=true."
                    )
                }
            )
        return attrs


class TelemedicineConsentRecordSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    patient = serializers.UUIDField(source="patient_id")
    consent_type = serializers.CharField()
    consent_status = serializers.ChoiceField(choices=ConsentStatus.choices)
    captured_at = serializers.DateTimeField()
    witness_name = serializers.CharField(allow_null=True)
    valid_until = serializers.DateTimeField(allow_null=True)
    withdrawn_at = serializers.DateTimeField(allow_null=True)
    withdrawal_reason = serializers.CharField(allow_null=True)


class TelemedicineConsentCaptureSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField(required=False, allow_null=True)
    consent_type = serializers.ChoiceField(
        choices=(
            ("telemedicine", "Telemedicine Video Consultation"),
            ("telemedicine_assisted", "Assisted Telemedicine Consultation"),
        ),
        default="telemedicine",
    )
    witness_name = serializers.CharField(
        required=False, allow_blank=True, max_length=160, default=""
    )
    valid_until = serializers.DateTimeField(required=False, allow_null=True)


class TelemedicineConsentWithdrawSerializer(serializers.Serializer):
    withdrawal_reason = serializers.CharField(max_length=500, min_length=3)


class TelemedicineBookingCreateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField(required=False, allow_null=True)
    doctor_id = serializers.UUIDField()
    department_id = serializers.UUIDField()
    consent_record_id = serializers.UUIDField()
    provider_config_id = serializers.UUIDField(required=False, allow_null=True)
    start_at = serializers.DateTimeField()
    end_at = serializers.DateTimeField(required=False, allow_null=True)
    service_code = serializers.CharField(
        required=False, allow_blank=True, max_length=60, default=""
    )
    payer_category = serializers.CharField(
        required=False, allow_blank=True, max_length=40, default="SELF_PAY"
    )
    modality = serializers.ChoiceField(
        choices=TelemedicineModality.choices, default=TelemedicineModality.VIDEO
    )
    chief_complaint = serializers.CharField(
        required=False, allow_blank=True, max_length=300, default=""
    )


class TelemedicineChargeTraceSerializer(serializers.ModelSerializer):
    class Meta:
        model = TelemedicineChargeTrace
        fields = [
            "id",
            "charge_key",
            "service_code",
            "amount_snapshot",
            "outbox_event_id",
            "is_reversed",
            "created_at",
        ]
        read_only_fields = fields


class TelemedicineConsultationSerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.SerializerMethodField()
    doctor_registration_number = serializers.CharField(
        source="doctor.registration_number", read_only=True
    )
    department_code = serializers.CharField(source="department.code", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    appointment_number = serializers.CharField(
        source="appointment.appointment_number", read_only=True
    )
    appointment_start_at = serializers.DateTimeField(
        source="appointment.start_at", read_only=True
    )
    appointment_end_at = serializers.DateTimeField(
        source="appointment.end_at", read_only=True
    )
    consent_status = serializers.CharField(
        source="consent_record.consent_status", read_only=True
    )
    encounter_number = serializers.SerializerMethodField()
    charge_trace = TelemedicineChargeTraceSerializer(read_only=True)

    class Meta:
        model = TelemedicineConsultation
        fields = [
            "id",
            "consultation_number",
            "hospital",
            "patient",
            "patient_uhid",
            "patient_name",
            "doctor",
            "doctor_registration_number",
            "department",
            "department_code",
            "department_name",
            "appointment",
            "appointment_number",
            "appointment_start_at",
            "appointment_end_at",
            "encounter",
            "encounter_number",
            "rural_request",
            "consent_record",
            "consent_status",
            "provider_config",
            "service",
            "service_code",
            "payer_category",
            "booking_mode",
            "modality",
            "status",
            "provider_adapter_key",
            "external_room_ref",
            "chief_complaint",
            "clinical_summary",
            "cancellation_reason",
            "started_at",
            "ended_at",
            "version",
            "charge_trace",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_patient_name(self, obj: TelemedicineConsultation) -> str:
        return obj.patient.full_name

    def get_encounter_number(self, obj: TelemedicineConsultation) -> str | None:
        return obj.encounter.encounter_number if obj.encounter_id else None


class DoctorTelemedicineConsultationDetailSerializer(TelemedicineConsultationSerializer):
    """Detail-only patient contact for the assigned Doctor; never used for lists."""

    patient_phone = serializers.CharField(
        source="patient.mobile_primary", allow_null=True, allow_blank=True, read_only=True
    )

    class Meta(TelemedicineConsultationSerializer.Meta):
        fields = (*TelemedicineConsultationSerializer.Meta.fields, "patient_phone")
        read_only_fields = fields


class TelemedicineParticipantAccessSerializer(serializers.ModelSerializer):
    class Meta:
        model = TelemedicineParticipantAccess
        fields = [
            "id",
            "consultation",
            "user",
            "role_type",
            "expires_at",
            "revoked_at",
            "accessed_at",
            "access_count",
            "created_at",
        ]
        read_only_fields = fields


class TelemedicineJoinTokenResponseSerializer(serializers.Serializer):
    consultation_id = serializers.UUIDField()
    consultation_number = serializers.CharField()
    role_type = serializers.ChoiceField(choices=TelemedicineParticipantRole.choices)
    adapter_key = serializers.CharField()
    external_room_ref = serializers.CharField()
    participant_token = serializers.CharField()
    participant_join_endpoint = serializers.CharField(allow_null=True)
    expires_at = serializers.DateTimeField()


class TelemedicineCancelSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, min_length=3)


class TelemedicineCompleteSerializer(serializers.Serializer):
    clinical_summary = serializers.CharField(required=False, allow_blank=True, default="")
    follow_up_date = serializers.DateField(required=False, allow_null=True)
    follow_up_instructions = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    follow_up_warning_signs = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    issue_billing_charge = serializers.BooleanField(default=True)

    def validate(self, attrs):
        if attrs.get("follow_up_date") and not (
            attrs.get("follow_up_instructions") or ""
        ).strip():
            raise serializers.ValidationError(
                {
                    "follow_up_instructions": (
                        "follow_up_instructions are required when follow_up_date is set."
                    )
                }
            )
        return attrs


class TelemedicineFollowUpCreateSerializer(serializers.Serializer):
    follow_up_date = serializers.DateField()
    instructions = serializers.CharField(min_length=3)
    warning_signs = serializers.CharField(required=False, allow_blank=True, default="")


class TelemedicineFollowUpPlanSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    encounter = serializers.UUIDField(source="encounter_id")
    patient = serializers.UUIDField(source="patient_id")
    doctor = serializers.UUIDField(source="doctor_id")
    department = serializers.UUIDField(source="department_id")
    follow_up_date = serializers.DateField()
    instructions = serializers.CharField()
    warning_signs = serializers.CharField()
    status = serializers.ChoiceField(choices=FollowUpPlanStatus.choices)
    created_at = serializers.DateTimeField()


class TelemedicinePrescriptionCreateSerializer(serializers.Serializer):
    """Teleconsultation-scoped prescription input (encounter/patient/dept derived from session)."""

    clinical_instructions = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    valid_until = serializers.DateField(required=False, allow_null=True, default=None)
    items = PrescriptionItemInputSerializer(many=True, required=False, default=list)


class TelemedicineEnumSchemaCoverageSerializer(serializers.Serializer):
    """Explicit schema reference covering FR-TEL enum choices cleanly."""

    booking_mode = serializers.ChoiceField(choices=TelemedicineBookingMode.choices)
    consultation_status = serializers.ChoiceField(
        choices=TelemedicineConsultationStatus.choices
    )
    modality = serializers.ChoiceField(choices=TelemedicineModality.choices)
