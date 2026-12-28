from decimal import Decimal

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import (
    AnaesthesiaType,
    AsaClassification,
    OtAnaesthesiaRecord,
    OtBillingTrace,
    OtConsumableUsage,
    OtLaterality,
    OtOperativeNote,
    OtPostopRecovery,
    OtPreopAssessment,
    OtRoom,
    OtRoomStatus,
    OtRoomStatusHistory,
    OtRoomType,
    OtSafetyChecklist,
    OtSterileBatchValidation,
    OtSurgery,
    OtTeamMember,
    OtTeamRole,
    OtUrgency,
    PostopDisposition,
    PreopFitnessStatus,
)


class OtRoomCreateSerializer(serializers.Serializer):
    department_id = serializers.UUIDField(required=False, allow_null=True)
    room_code = serializers.CharField(max_length=30)
    name = serializers.CharField(max_length=120)
    room_type = serializers.ChoiceField(choices=OtRoomType.choices, default=OtRoomType.MAJOR_OT)
    floor_label = serializers.CharField(required=False, allow_blank=True, default="", max_length=40)
    sterile_zone_certified = serializers.BooleanField(default=True)


class OtRoomUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, max_length=120)
    room_type = serializers.ChoiceField(choices=OtRoomType.choices, required=False)
    floor_label = serializers.CharField(required=False, allow_blank=True, max_length=40)
    sterile_zone_certified = serializers.BooleanField(required=False)
    status = serializers.ChoiceField(
        choices=[
            (OtRoomStatus.AVAILABLE, "Available"),
            (OtRoomStatus.CLEANING_REQUIRED, "Cleaning Required"),
            (OtRoomStatus.OUT_OF_SERVICE, "Out of Service"),
        ],
        required=False,
    )
    status_reason = serializers.CharField(required=False, allow_blank=True, max_length=300)
    is_active = serializers.BooleanField(required=False)


class OtRoomSerializer(serializers.ModelSerializer):
    department_code = serializers.CharField(source="department.code", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)

    class Meta:
        model = OtRoom
        fields = [
            "id",
            "hospital",
            "department",
            "department_code",
            "department_name",
            "room_code",
            "name",
            "room_type",
            "floor_label",
            "sterile_zone_certified",
            "status",
            "status_reason",
            "last_cleaned_at",
            "last_cleaned_by",
            "is_active",
            "version",
            "created_at",
            "updated_at",
        ]


class OtRoomStatusHistorySerializer(serializers.ModelSerializer):
    ot_room_code = serializers.CharField(source="ot_room.room_code", read_only=True)
    ot_room_name = serializers.CharField(source="ot_room.name", read_only=True)
    surgery_number = serializers.CharField(
        source="surgery.surgery_number", read_only=True, default=None
    )
    changed_by_username = serializers.CharField(source="changed_by.username", read_only=True)
    changed_by_name = serializers.SerializerMethodField()

    class Meta:
        model = OtRoomStatusHistory
        fields = [
            "id",
            "ot_room",
            "ot_room_code",
            "ot_room_name",
            "hospital",
            "previous_status",
            "new_status",
            "surgery",
            "surgery_number",
            "reason",
            "source_action",
            "idempotency_key",
            "changed_by",
            "changed_by_username",
            "changed_by_name",
            "recorded_at",
            "created_at",
        ]

    @extend_schema_field(str)
    def get_changed_by_name(self, obj: OtRoomStatusHistory) -> str:
        u = obj.changed_by
        return f"{u.first_name} {u.last_name}".strip() or u.username


class OtTeamMemberInputSerializer(serializers.Serializer):
    role_in_ot = serializers.ChoiceField(choices=OtTeamRole.choices)
    doctor_profile_id = serializers.UUIDField(required=False, allow_null=True)
    user_id = serializers.UUIDField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="", max_length=250)


class OtSurgeryCreateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField(required=False, allow_null=True)
    admission_id = serializers.UUIDField(required=False, allow_null=True)
    encounter_id = serializers.UUIDField(required=False, allow_null=True)
    inpatient_order_id = serializers.UUIDField(required=False, allow_null=True)
    department_id = serializers.UUIDField(required=False, allow_null=True)
    ot_room_id = serializers.UUIDField()
    primary_surgeon_id = serializers.UUIDField()
    anaesthetist_id = serializers.UUIDField(required=False, allow_null=True)
    service_code = serializers.CharField(required=False, allow_blank=True, default="", max_length=60)
    procedure_name = serializers.CharField(max_length=240)
    procedure_code = serializers.CharField(required=False, allow_blank=True, default="", max_length=60)
    urgency = serializers.ChoiceField(choices=OtUrgency.choices, default=OtUrgency.ELECTIVE)
    laterality = serializers.ChoiceField(
        choices=OtLaterality.choices, default=OtLaterality.NOT_APPLICABLE
    )
    preop_diagnosis = serializers.CharField(max_length=300)
    scheduled_start_at = serializers.DateTimeField()
    scheduled_end_at = serializers.DateTimeField()
    team_members = OtTeamMemberInputSerializer(many=True, required=False, default=list)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class OtConsentVerifySerializer(serializers.Serializer):
    consent_id = serializers.UUIDField(required=False, allow_null=True)
    consent_type = serializers.CharField(required=False, default="surgical_procedure", max_length=50)


class OtPreopAssessmentCreateSerializer(serializers.Serializer):
    asa_class = serializers.ChoiceField(choices=AsaClassification.choices)
    is_emergency_asa = serializers.BooleanField(default=False)
    npo_status_confirmed = serializers.BooleanField()
    npo_hours = serializers.IntegerField(min_value=0, max_value=72, required=False, allow_null=True)
    airway_assessment = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=200
    )
    allergy_review_confirmed = serializers.BooleanField()
    baseline_vitals = serializers.DictField(required=False, default=dict)
    fitness_status = serializers.ChoiceField(choices=PreopFitnessStatus.choices)
    clinical_notes = serializers.CharField(required=False, allow_blank=True, default="")


class OtSterileBatchVerifySerializer(serializers.Serializer):
    batch_number = serializers.CharField(max_length=80)
    instrument_pack_code = serializers.CharField(max_length=80)


class OtSafetyChecklistUpdateSerializer(serializers.Serializer):
    phase = serializers.ChoiceField(
        choices=[("sign_in", "Sign-In"), ("time_out", "Time-Out"), ("sign_out", "Sign-Out")]
    )
    # Sign-In
    identity_site_confirmed = serializers.BooleanField(required=False, default=False)
    consent_confirmed = serializers.BooleanField(required=False, default=False)
    allergy_airway_checked = serializers.BooleanField(required=False, default=False)
    anaesthesia_safety_checked = serializers.BooleanField(required=False, default=False)
    # Time-Out
    team_introduced = serializers.BooleanField(required=False, default=False)
    procedure_site_confirmed = serializers.BooleanField(required=False, default=False)
    antibiotic_prophylaxis_confirmed = serializers.BooleanField(required=False, default=False)
    critical_events_reviewed = serializers.BooleanField(required=False, default=False)
    sterile_validation_id = serializers.UUIDField(required=False, allow_null=True)
    # Sign-Out
    procedure_recorded = serializers.BooleanField(required=False, default=False)
    counts_reconciled = serializers.BooleanField(required=False, default=False)
    specimens_labelled = serializers.BooleanField(required=False, default=False)
    equipment_issues_notes = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=300
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class OtAnaesthesiaCreateSerializer(serializers.Serializer):
    anaesthetist_id = serializers.UUIDField(required=False, allow_null=True)
    anaesthesia_type = serializers.ChoiceField(choices=AnaesthesiaType.choices)
    induction_at = serializers.DateTimeField(required=False, allow_null=True)
    emergence_at = serializers.DateTimeField(required=False, allow_null=True)
    airway_device = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=120
    )
    monitoring_summary = serializers.CharField(required=False, allow_blank=True, default="")
    medications_administered = serializers.ListField(
        child=serializers.DictField(), required=False, default=list
    )
    iv_fluids_ml = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    estimated_blood_loss_ml = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    complications = serializers.CharField(required=False, allow_blank=True, default="")


class OtOperativeNoteCreateSerializer(serializers.Serializer):
    surgeon_id = serializers.UUIDField(required=False, allow_null=True)
    preop_diagnosis = serializers.CharField(required=False, allow_blank=True, max_length=300)
    postop_diagnosis = serializers.CharField(max_length=300)
    procedure_performed = serializers.CharField()
    operative_findings = serializers.CharField()
    implants_used = serializers.CharField(required=False, allow_blank=True, default="")
    specimens_collected = serializers.CharField(required=False, allow_blank=True, default="")
    blood_loss_ml = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    complications = serializers.CharField(required=False, allow_blank=True, default="")
    postop_orders = serializers.CharField(required=False, allow_blank=True, default="")


class OtConsumableConsumeSerializer(serializers.Serializer):
    item_code = serializers.CharField(max_length=60)
    lot_number = serializers.CharField(max_length=80)
    quantity = serializers.DecimalField(max_digits=10, decimal_places=3, min_value=Decimal("0.001"))
    service_code = serializers.CharField(required=False, allow_blank=True, default="", max_length=60)
    description = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=240
    )


class OtChargePostSerializer(serializers.Serializer):
    service_code = serializers.CharField(max_length=60)
    charge_key = serializers.CharField(max_length=80)
    quantity = serializers.DecimalField(
        max_digits=10, decimal_places=3, min_value=Decimal("0.001"), default=Decimal("1.000")
    )
    description = serializers.CharField(max_length=240)


class OtRecoveryCreateSerializer(serializers.Serializer):
    aldrete_score = serializers.IntegerField(min_value=0, max_value=10, required=False, allow_null=True)
    pain_score = serializers.IntegerField(min_value=0, max_value=10, required=False, allow_null=True)
    vital_signs_snapshot = serializers.DictField(required=False, default=dict)
    bleeding_checked = serializers.BooleanField(default=False)
    nausea_vomiting_controlled = serializers.BooleanField(default=False)
    recovery_notes = serializers.CharField(required=False, allow_blank=True, default="")


class OtRecoveryDischargeSerializer(serializers.Serializer):
    disposition = serializers.ChoiceField(choices=PostopDisposition.choices)
    aldrete_score = serializers.IntegerField(min_value=0, max_value=10, required=False, allow_null=True)
    recovery_notes = serializers.CharField(required=False, allow_blank=True, default="")


class OtCancelSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300)


class OtRescheduleSerializer(serializers.Serializer):
    ot_room_id = serializers.UUIDField(required=False, allow_null=True)
    scheduled_start_at = serializers.DateTimeField()
    scheduled_end_at = serializers.DateTimeField()
    reason = serializers.CharField(required=False, allow_blank=True, default="", max_length=300)


class OtSurgeryReassignSerializer(serializers.Serializer):
    primary_surgeon_id = serializers.UUIDField(required=False)
    anaesthetist_id = serializers.UUIDField(required=False, allow_null=True)
    team_members = OtTeamMemberInputSerializer(many=True, required=False)
    reason = serializers.CharField(required=False, allow_blank=True, default="", max_length=300)

    def validate(self, attrs):
        if (
            "primary_surgeon_id" not in attrs
            and "anaesthetist_id" not in attrs
            and "team_members" not in attrs
        ):
            raise serializers.ValidationError(
                "Provide at least one of primary_surgeon_id, anaesthetist_id, or team_members."
            )
        return attrs


class OtCompleteProcedureSerializer(serializers.Serializer):
    service_code = serializers.CharField(required=False, allow_blank=True, default="", max_length=60)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class OtTeamMemberSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)

    class Meta:
        model = OtTeamMember
        fields = [
            "id",
            "role_in_ot",
            "doctor_profile",
            "user",
            "username",
            "is_active",
            "notes",
            "created_at",
        ]


class OtPreopAssessmentSerializer(serializers.ModelSerializer):
    assessed_by_username = serializers.CharField(source="assessed_by.username", read_only=True)

    class Meta:
        model = OtPreopAssessment
        fields = [
            "id",
            "assessment_number",
            "surgery",
            "patient",
            "asa_class",
            "is_emergency_asa",
            "npo_status_confirmed",
            "npo_hours",
            "airway_assessment",
            "allergy_review_confirmed",
            "active_allergy_snapshot",
            "baseline_vitals",
            "fitness_status",
            "clinical_notes",
            "assessed_by",
            "assessed_by_username",
            "assessed_at",
        ]


class OtSterileBatchValidationSerializer(serializers.ModelSerializer):
    validated_by_username = serializers.CharField(source="validated_by.username", read_only=True)

    class Meta:
        model = OtSterileBatchValidation
        fields = [
            "id",
            "validation_number",
            "surgery",
            "batch_number",
            "instrument_pack_code",
            "validation_status",
            "contract_source",
            "sterilized_at",
            "expires_at",
            "validation_details",
            "validated_by",
            "validated_by_username",
            "validated_at",
        ]


class OtSafetyChecklistSerializer(serializers.ModelSerializer):
    class Meta:
        model = OtSafetyChecklist
        fields = [
            "id",
            "surgery",
            "sign_in_completed",
            "sign_in_identity_site_confirmed",
            "sign_in_consent_confirmed",
            "sign_in_allergy_airway_checked",
            "sign_in_anaesthesia_safety_checked",
            "sign_in_by",
            "sign_in_at",
            "time_out_completed",
            "time_out_team_introduced",
            "time_out_procedure_site_confirmed",
            "time_out_antibiotic_prophylaxis_confirmed",
            "time_out_critical_events_reviewed",
            "time_out_sterile_batch_verified",
            "time_out_by",
            "time_out_at",
            "sign_out_completed",
            "sign_out_procedure_recorded",
            "sign_out_counts_reconciled",
            "sign_out_specimens_labelled",
            "sign_out_equipment_issues_notes",
            "sign_out_by",
            "sign_out_at",
            "notes",
        ]


class OtAnaesthesiaRecordSerializer(serializers.ModelSerializer):
    anaesthetist_username = serializers.CharField(source="anaesthetist.user.username", read_only=True)

    class Meta:
        model = OtAnaesthesiaRecord
        fields = [
            "id",
            "record_number",
            "surgery",
            "anaesthetist",
            "anaesthetist_username",
            "anaesthesia_type",
            "induction_at",
            "emergence_at",
            "airway_device",
            "monitoring_summary",
            "medications_administered",
            "iv_fluids_ml",
            "estimated_blood_loss_ml",
            "complications",
            "recorded_by",
            "created_at",
        ]


class OtOperativeNoteSerializer(serializers.ModelSerializer):
    authored_by_username = serializers.CharField(source="authored_by.username", read_only=True)

    class Meta:
        model = OtOperativeNote
        fields = [
            "id",
            "note_number",
            "surgery",
            "surgeon",
            "preop_diagnosis",
            "postop_diagnosis",
            "procedure_performed",
            "operative_findings",
            "implants_used",
            "specimens_collected",
            "blood_loss_ml",
            "complications",
            "postop_orders",
            "emr_clinical_note",
            "ipd_progress_note",
            "is_finalized",
            "authored_by",
            "authored_by_username",
            "recorded_at",
        ]


class OtConsumableUsageSerializer(serializers.ModelSerializer):
    class Meta:
        model = OtConsumableUsage
        fields = [
            "id",
            "usage_number",
            "surgery",
            "item_code",
            "item_name",
            "lot_number",
            "quantity",
            "unit_of_measure",
            "contract_source",
            "contract_reference",
            "service",
            "billing_outbox_event_id",
            "recorded_by",
            "recorded_at",
        ]


class OtPostopRecoverySerializer(serializers.ModelSerializer):
    class Meta:
        model = OtPostopRecovery
        fields = [
            "id",
            "recovery_number",
            "surgery",
            "admitted_to_pacu_at",
            "aldrete_score",
            "pain_score",
            "vital_signs_snapshot",
            "bleeding_checked",
            "nausea_vomiting_controlled",
            "recovery_notes",
            "disposition",
            "discharged_from_pacu_at",
            "discharged_by",
            "recorded_by",
        ]


class OtBillingTraceSerializer(serializers.ModelSerializer):
    service_code = serializers.CharField(source="service.service_code", read_only=True)

    class Meta:
        model = OtBillingTrace
        fields = [
            "id",
            "surgery",
            "charge_key",
            "service",
            "service_code",
            "quantity",
            "description",
            "outbox_event_id",
            "ordered_by",
            "created_at",
        ]


class OtSurgerySerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.SerializerMethodField()
    ot_room_code = serializers.CharField(source="ot_room.room_code", read_only=True)
    ot_room_name = serializers.CharField(source="ot_room.name", read_only=True)
    department_code = serializers.CharField(source="department.code", read_only=True)
    primary_surgeon_name = serializers.SerializerMethodField()
    anaesthetist_name = serializers.SerializerMethodField()

    class Meta:
        model = OtSurgery
        fields = [
            "id",
            "surgery_number",
            "hospital",
            "patient",
            "patient_uhid",
            "patient_name",
            "admission",
            "encounter",
            "inpatient_order",
            "department",
            "department_code",
            "ot_room",
            "ot_room_code",
            "ot_room_name",
            "primary_surgeon",
            "primary_surgeon_name",
            "anaesthetist",
            "anaesthetist_name",
            "service",
            "procedure_name",
            "procedure_code",
            "urgency",
            "laterality",
            "preop_diagnosis",
            "scheduled_start_at",
            "scheduled_end_at",
            "actual_start_at",
            "actual_end_at",
            "status",
            "consent_verified",
            "preop_assessment_completed",
            "who_checklist_completed",
            "cssd_sterile_verified",
            "cancellation_reason",
            "version",
            "created_at",
            "updated_at",
        ]

    @extend_schema_field(str)
    def get_patient_name(self, obj: OtSurgery) -> str:
        return obj.patient.full_name

    @extend_schema_field(str)
    def get_primary_surgeon_name(self, obj: OtSurgery) -> str:
        u = obj.primary_surgeon.user
        return f"{u.first_name} {u.last_name}".strip() or u.username

    @extend_schema_field(str)
    def get_anaesthetist_name(self, obj: OtSurgery) -> str | None:
        if obj.anaesthetist is None:
            return None
        u = obj.anaesthetist.user
        return f"{u.first_name} {u.last_name}".strip() or u.username


class OtSurgeryDetailSerializer(OtSurgerySerializer):
    team_members = OtTeamMemberSerializer(many=True, read_only=True)
    preop_assessment = OtPreopAssessmentSerializer(read_only=True)
    safety_checklist = OtSafetyChecklistSerializer(read_only=True)
    sterile_validations = OtSterileBatchValidationSerializer(many=True, read_only=True)
    anaesthesia_record = OtAnaesthesiaRecordSerializer(read_only=True)
    operative_note = OtOperativeNoteSerializer(read_only=True)
    consumable_usages = OtConsumableUsageSerializer(many=True, read_only=True)
    postop_recovery = OtPostopRecoverySerializer(read_only=True)
    billing_traces = OtBillingTraceSerializer(many=True, read_only=True)

    class Meta(OtSurgerySerializer.Meta):
        fields = [
            *OtSurgerySerializer.Meta.fields,
            "verified_consent",
            "consent_verified_at",
            "notes",
            "team_members",
            "preop_assessment",
            "safety_checklist",
            "sterile_validations",
            "anaesthesia_record",
            "operative_note",
            "consumable_usages",
            "postop_recovery",
            "billing_traces",
        ]
