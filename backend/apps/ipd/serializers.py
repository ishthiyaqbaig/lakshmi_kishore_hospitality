from decimal import Decimal

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.billing.models import CHARGE_KEY_VALIDATOR
from apps.opd.models import OpdAdmissionRecommendation

from .models import (
    Admission,
    AdmissionCategory,
    AdmissionChargeRecord,
    AdmissionProgressNote,
    AdmissionSource,
    AdmissionTeamMember,
    AdmissionTeamRole,
    DischargeSummary,
    DischargeType,
    InpatientOrder,
    InpatientOrderCategory,
    InpatientOrderPriority,
    IpdChargeType,
    IpdProgressNoteType,
)


class AdmissionRecommendationInboxSerializer(serializers.ModelSerializer):
    """Read-only IPD inbox projection of the existing OPD recommendation record."""

    patient_name = serializers.SerializerMethodField()
    originating_doctor = serializers.CharField(source="recommended_by_doctor.display_name", read_only=True)
    clinical_department = serializers.CharField(source="recommended_department.name", read_only=True)

    class Meta:
        model = OpdAdmissionRecommendation
        fields = [
            "id",
            "recommendation_number",
            "patient_id",
            "patient_name",
            "originating_doctor",
            "clinical_department",
            "admission_type",
            "preferred_ward_type",
            "status",
            "created_at",
        ]
        read_only_fields = fields

    def get_patient_name(self, obj: OpdAdmissionRecommendation) -> str:
        return obj.patient.full_name


def _user_label(user) -> str:
    if user is None:
        return ""
    full = f"{getattr(user, 'first_name', '')} {getattr(user, 'last_name', '')}".strip()
    return full or getattr(user, "username", "") or str(user.id)


class AdmissionTeamMemberSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(read_only=True)
    user_name = serializers.SerializerMethodField()
    doctor_profile_id = serializers.UUIDField(read_only=True, allow_null=True)
    doctor_name = serializers.SerializerMethodField()

    class Meta:
        model = AdmissionTeamMember
        fields = [
            "id",
            "role_in_team",
            "doctor_profile_id",
            "doctor_name",
            "user_id",
            "user_name",
            "is_primary",
            "is_active",
            "assigned_at",
            "removed_at",
            "notes",
        ]

    def get_user_name(self, obj: AdmissionTeamMember) -> str:
        return _user_label(obj.user)

    def get_doctor_name(self, obj: AdmissionTeamMember) -> str | None:
        return obj.doctor_profile.display_name if obj.doctor_profile_id else None


class AdmissionProgressNoteSerializer(serializers.ModelSerializer):
    admission_id = serializers.UUIDField(read_only=True)
    patient_id = serializers.UUIDField(read_only=True)
    encounter_id = serializers.UUIDField(read_only=True)
    author_id = serializers.UUIDField(read_only=True)
    author_name = serializers.SerializerMethodField()
    emr_clinical_note_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = AdmissionProgressNote
        fields = [
            "id",
            "note_number",
            "admission_id",
            "patient_id",
            "encounter_id",
            "note_type",
            "recorded_at",
            "subjective",
            "objective",
            "assessment",
            "plan",
            "vitals_snapshot",
            "author_id",
            "author_name",
            "author_role_code",
            "emr_clinical_note_id",
            "is_finalized",
            "created_at",
        ]

    def get_author_name(self, obj: AdmissionProgressNote) -> str:
        return _user_label(obj.author)


class InpatientOrderSerializer(serializers.ModelSerializer):
    fulfillment_status = serializers.CharField(read_only=True, allow_null=True)
    admission_id = serializers.UUIDField(read_only=True)
    patient_id = serializers.UUIDField(read_only=True)
    encounter_id = serializers.UUIDField(read_only=True)
    department_id = serializers.UUIDField(read_only=True)
    service_id = serializers.UUIDField(read_only=True, allow_null=True)
    service_code = serializers.SerializerMethodField()
    ordered_by_name = serializers.SerializerMethodField()

    class Meta:
        model = InpatientOrder
        fields = [
            "id",
            "order_number",
            "admission_id",
            "patient_id",
            "encounter_id",
            "department_id",
            "order_category",
            "priority",
            "status",
            "service_id",
            "service_code",
            "title",
            "instructions",
            "target_specialty_code",
            "fulfillment_status",
            "linked_resource_type",
            "linked_resource_id",
            "ordered_by_name",
            "ordered_at",
            "completed_at",
            "cancelled_at",
            "cancel_reason",
            "created_at",
        ]

    def get_service_code(self, obj: InpatientOrder) -> str | None:
        return obj.service.service_code if obj.service_id else None

    def get_ordered_by_name(self, obj: InpatientOrder) -> str:
        return _user_label(obj.ordered_by)


class AdmissionChargeRecordSerializer(serializers.ModelSerializer):
    admission_id = serializers.UUIDField(read_only=True)
    patient_id = serializers.UUIDField(read_only=True)
    service_id = serializers.UUIDField(read_only=True)
    bed_id = serializers.UUIDField(read_only=True, allow_null=True)
    bed_code = serializers.SerializerMethodField()
    inpatient_order_id = serializers.UUIDField(read_only=True, allow_null=True)
    ordered_by_name = serializers.SerializerMethodField()

    class Meta:
        model = AdmissionChargeRecord
        fields = [
            "id",
            "admission_id",
            "patient_id",
            "charge_type",
            "charge_date",
            "charge_key",
            "service_id",
            "service_code",
            "bed_id",
            "bed_code",
            "inpatient_order_id",
            "quantity",
            "discount_amount",
            "description",
            "outbox_event_id",
            "ordered_by_name",
            "is_reversed",
            "created_at",
        ]

    def get_bed_code(self, obj: AdmissionChargeRecord) -> str | None:
        return obj.bed.bed_code if obj.bed_id else None

    def get_ordered_by_name(self, obj: AdmissionChargeRecord) -> str:
        return _user_label(obj.ordered_by)


class DischargeSummarySerializer(serializers.ModelSerializer):
    admission_id = serializers.UUIDField(read_only=True)
    patient_id = serializers.UUIDField(read_only=True)
    encounter_id = serializers.UUIDField(read_only=True)
    emr_clinical_note_id = serializers.UUIDField(read_only=True, allow_null=True)
    approved_by_name = serializers.SerializerMethodField()

    class Meta:
        model = DischargeSummary
        fields = [
            "id",
            "summary_number",
            "admission_id",
            "patient_id",
            "encounter_id",
            "discharge_type",
            "final_diagnosis",
            "hospital_course",
            "procedures_performed",
            "discharge_medications_note",
            "follow_up_instructions",
            "follow_up_date",
            "condition_at_discharge",
            "emr_clinical_note_id",
            "is_finalized",
            "approved_by_name",
            "approved_at",
            "created_at",
        ]

    def get_approved_by_name(self, obj: DischargeSummary) -> str:
        return _user_label(obj.approved_by)


class AdmissionSerializer(serializers.ModelSerializer):
    hospital_id = serializers.UUIDField(read_only=True)
    patient_id = serializers.UUIDField(read_only=True)
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.SerializerMethodField()
    encounter_id = serializers.UUIDField(read_only=True)
    encounter_number = serializers.CharField(source="encounter.encounter_number", read_only=True)
    admission_recommendation_id = serializers.UUIDField(read_only=True, allow_null=True)
    department_id = serializers.UUIDField(read_only=True)
    department_code = serializers.CharField(source="department.code", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    admitting_doctor_id = serializers.UUIDField(read_only=True)
    admitting_doctor_name = serializers.CharField(
        source="admitting_doctor.display_name", read_only=True
    )
    attending_doctor_id = serializers.UUIDField(read_only=True)
    attending_doctor_name = serializers.CharField(
        source="attending_doctor.display_name", read_only=True
    )
    current_bed_id = serializers.UUIDField(read_only=True, allow_null=True)
    current_bed_code = serializers.SerializerMethodField()
    current_ward_name = serializers.SerializerMethodField()
    current_room_number = serializers.SerializerMethodField()
    active_bed_allocation_id = serializers.UUIDField(read_only=True, allow_null=True)
    discharge_summary = serializers.SerializerMethodField()
    team_members = AdmissionTeamMemberSerializer(many=True, read_only=True)

    class Meta:
        model = Admission
        fields = [
            "id",
            "admission_number",
            "hospital_id",
            "patient_id",
            "patient_uhid",
            "patient_name",
            "encounter_id",
            "encounter_number",
            "admission_recommendation_id",
            "er_referral_reference",
            "admission_source",
            "admission_category",
            "department_id",
            "department_code",
            "department_name",
            "admitting_doctor_id",
            "admitting_doctor_name",
            "attending_doctor_id",
            "attending_doctor_name",
            "current_bed_id",
            "current_bed_code",
            "current_ward_name",
            "current_room_number",
            "active_bed_allocation_id",
            "bed_exception_approved",
            "bed_exception_reason",
            "insurance_payer_category",
            "insurance_preauth_reference",
            "insurance_preauth_status",
            "provisional_diagnosis",
            "chief_complaint",
            "clinical_summary",
            "isolation_required",
            "status",
            "admitted_at",
            "expected_discharge_date",
            "discharge_initiated_at",
            "discharged_at",
            "discharge_type",
            "discharge_notes",
            "version",
            "team_members",
            "discharge_summary",
            "created_at",
            "updated_at",
        ]

    def get_patient_name(self, obj: Admission) -> str:
        return obj.patient.full_name

    def get_current_bed_code(self, obj: Admission) -> str | None:
        return obj.current_bed.bed_code if obj.current_bed_id else None

    def get_current_ward_name(self, obj: Admission) -> str | None:
        return obj.current_bed.ward.name if obj.current_bed_id else None

    def get_current_room_number(self, obj: Admission) -> str | None:
        return obj.current_bed.room.room_number if obj.current_bed_id else None

    @extend_schema_field(DischargeSummarySerializer(allow_null=True))
    def get_discharge_summary(self, obj: Admission):
        try:
            dsum = obj.discharge_summary
        except DischargeSummary.DoesNotExist:
            return None
        return DischargeSummarySerializer(dsum).data


class AdmissionCreateSerializer(serializers.Serializer):
    admission_source = serializers.ChoiceField(
        choices=AdmissionSource.choices, default=AdmissionSource.OPD_RECOMMENDATION
    )
    admission_category = serializers.ChoiceField(
        choices=AdmissionCategory.choices, default=AdmissionCategory.MEDICAL
    )
    admission_recommendation_id = serializers.UUIDField(
        required=False, allow_null=True, default=None
    )
    patient_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    encounter_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    er_referral_reference = serializers.CharField(
        max_length=80, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    department_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    admitting_doctor_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    attending_doctor_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    bed_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    bed_exception_approved = serializers.BooleanField(required=False, default=False)
    bed_exception_reason = serializers.CharField(
        max_length=300, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    insurance_payer_category = serializers.CharField(
        max_length=40, required=False, default="SELF_PAY", trim_whitespace=True
    )
    insurance_preauth_reference = serializers.CharField(
        max_length=80, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    provisional_diagnosis = serializers.CharField(
        max_length=300, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    chief_complaint = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    clinical_summary = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    isolation_required = serializers.BooleanField(required=False, default=False)
    expected_discharge_date = serializers.DateField(required=False, allow_null=True, default=None)
    post_admission_fee = serializers.BooleanField(required=False, default=False)
    admission_fee_service_code = serializers.CharField(
        max_length=60, required=False, allow_blank=True, default="", trim_whitespace=True
    )


class AdmissionTeamAddSerializer(serializers.Serializer):
    role_in_team = serializers.ChoiceField(choices=AdmissionTeamRole.choices)
    user_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    doctor_profile_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    is_primary = serializers.BooleanField(required=False, default=False)
    notes = serializers.CharField(
        max_length=300, required=False, allow_blank=True, default="", trim_whitespace=True
    )


class AdmissionBedTransferSerializer(serializers.Serializer):
    to_bed_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=300, allow_blank=False, trim_whitespace=True)
    isolation_precaution = serializers.BooleanField(required=False, allow_null=True, default=None)
    notes = serializers.CharField(
        max_length=1000, required=False, allow_blank=True, default="", trim_whitespace=True
    )


class AdmissionProgressNoteCreateSerializer(serializers.Serializer):
    note_type = serializers.ChoiceField(
        choices=IpdProgressNoteType.choices, default=IpdProgressNoteType.ROUND_NOTE
    )
    subjective = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    objective = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    assessment = serializers.CharField(max_length=4000, allow_blank=False, trim_whitespace=True)
    plan = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    vitals_snapshot = serializers.DictField(required=False, default=dict)
    sync_to_emr = serializers.BooleanField(required=False, default=True)


class InpatientOrderCreateSerializer(serializers.Serializer):
    linked_resource_id = serializers.UUIDField(required=False)
    order_category = serializers.ChoiceField(choices=InpatientOrderCategory.choices)
    priority = serializers.ChoiceField(
        choices=InpatientOrderPriority.choices, default=InpatientOrderPriority.ROUTINE
    )
    title = serializers.CharField(max_length=200, allow_blank=False, trim_whitespace=True)
    instructions = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    service_code = serializers.CharField(
        max_length=60, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    target_specialty_code = serializers.CharField(
        max_length=40, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    post_charge = serializers.BooleanField(required=False, default=False)


class InpatientOrderStatusPatchSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=("in_progress", "completed", "cancelled"))
    cancel_reason = serializers.CharField(
        max_length=300, required=False, allow_blank=True, default="", trim_whitespace=True
    )


class DailyBedChargeCreateSerializer(serializers.Serializer):
    charge_date = serializers.DateField(required=False, allow_null=True, default=None)
    service_code = serializers.CharField(
        max_length=60, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    quantity = serializers.DecimalField(
        max_digits=12,
        decimal_places=3,
        min_value=Decimal("0.001"),
        required=False,
        default=Decimal("1.000"),
    )
    discount_amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        default=Decimal("0.00"),
    )
    description = serializers.CharField(
        max_length=240, required=False, allow_blank=True, default="", trim_whitespace=True
    )


class AdmissionChargeCreateSerializer(serializers.Serializer):
    charge_type = serializers.ChoiceField(
        choices=IpdChargeType.choices, default=IpdChargeType.PROCEDURE
    )
    charge_date = serializers.DateField(required=False, allow_null=True, default=None)
    charge_key = serializers.CharField(
        max_length=80, validators=[CHARGE_KEY_VALIDATOR], trim_whitespace=True
    )
    service_code = serializers.CharField(max_length=60, allow_blank=False, trim_whitespace=True)
    quantity = serializers.DecimalField(
        max_digits=12,
        decimal_places=3,
        min_value=Decimal("0.001"),
        required=False,
        default=Decimal("1.000"),
    )
    discount_amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        default=Decimal("0.00"),
    )
    description = serializers.CharField(max_length=240, allow_blank=False, trim_whitespace=True)
    inpatient_order_id = serializers.UUIDField(required=False, allow_null=True, default=None)


class InitiateDischargeSerializer(serializers.Serializer):
    discharge_notes = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default="", trim_whitespace=True
    )


class CompleteDischargeSerializer(serializers.Serializer):
    discharge_type = serializers.ChoiceField(
        choices=DischargeType.choices, default=DischargeType.ROUTINE
    )
    final_diagnosis = serializers.CharField(max_length=500, allow_blank=False, trim_whitespace=True)
    hospital_course = serializers.CharField(max_length=8000, allow_blank=False, trim_whitespace=True)
    procedures_performed = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    discharge_medications_note = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    follow_up_instructions = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    follow_up_date = serializers.DateField(required=False, allow_null=True, default=None)
    condition_at_discharge = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default="Stable", trim_whitespace=True
    )
    discharge_notes = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
