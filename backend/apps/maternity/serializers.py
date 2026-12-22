from decimal import Decimal

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.ipd.models import DischargeType
from apps.patients.models import BloodGroup, SexAtRegistration

from .models import (
    DeliveryMode,
    LabourDeliveryRecord,
    LabourOnsetType,
    MaternalDeliveryOutcome,
    MaternalRhStatus,
    MaternityBillingTrace,
    MaternityBloodBankLink,
    MaternityBloodIndication,
    MaternityEpisode,
    MaternityEpisodeStatus,
    MaternityPostnatalCheck,
    MaternityRiskCategory,
    NewbornCareStatus,
    NewbornDeliveryOutcome,
    NewbornFeedingMethod,
    NewbornRecord,
    PostnatalSubjectType,
)


class MaternityEpisodeCreateSerializer(serializers.Serializer):
    admission_id = serializers.UUIDField(required=False, allow_null=True)
    patient_id = serializers.UUIDField(required=False, allow_null=True)
    encounter_id = serializers.UUIDField(required=False, allow_null=True)
    department_id = serializers.UUIDField(required=False, allow_null=True)
    bed_id = serializers.UUIDField(required=False, allow_null=True)
    attending_obstetrician_id = serializers.UUIDField(required=False, allow_null=True)
    bed_exception_approved = serializers.BooleanField(default=False)
    bed_exception_reason = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=300
    )
    isolation_required = serializers.BooleanField(default=False)
    gravida = serializers.IntegerField(min_value=1, max_value=30, default=1)
    para = serializers.IntegerField(min_value=0, max_value=30, default=0)
    living_children = serializers.IntegerField(min_value=0, max_value=30, default=0)
    abortions = serializers.IntegerField(min_value=0, max_value=30, default=0)
    lmp_date = serializers.DateField(required=False, allow_null=True)
    edd_date = serializers.DateField(required=False, allow_null=True)
    gestational_age_weeks = serializers.IntegerField(
        min_value=0, max_value=45, required=False, allow_null=True
    )
    gestational_age_days = serializers.IntegerField(
        min_value=0, max_value=6, required=False, allow_null=True
    )
    fetus_count_expected = serializers.IntegerField(min_value=1, max_value=8, default=1)
    presentation = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=60
    )
    maternal_blood_group = serializers.ChoiceField(
        choices=BloodGroup.choices, required=False, allow_null=True
    )
    rh_status = serializers.ChoiceField(
        choices=MaternalRhStatus.choices, default=MaternalRhStatus.UNKNOWN
    )
    risk_category = serializers.ChoiceField(
        choices=MaternityRiskCategory.choices, default=MaternityRiskCategory.LOW_RISK
    )
    high_risk_factors = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    antenatal_notes = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    admission_indication = serializers.CharField(max_length=300)


class MaternityEpisodeUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=[
            (MaternityEpisodeStatus.ANTENATAL_ADMITTED, "Antenatal Admitted"),
            (MaternityEpisodeStatus.IN_LABOUR, "In Labour / Delivery Room"),
            (MaternityEpisodeStatus.DELIVERED_POSTNATAL, "Delivered / Postnatal Care"),
        ],
        required=False,
    )
    risk_category = serializers.ChoiceField(
        choices=MaternityRiskCategory.choices, required=False
    )
    gestational_age_weeks = serializers.IntegerField(
        min_value=0, max_value=45, required=False, allow_null=True
    )
    gestational_age_days = serializers.IntegerField(
        min_value=0, max_value=6, required=False, allow_null=True
    )
    fetus_count_expected = serializers.IntegerField(
        min_value=1, max_value=8, required=False
    )
    presentation = serializers.CharField(
        required=False, allow_blank=True, max_length=60
    )
    maternal_blood_group = serializers.ChoiceField(
        choices=BloodGroup.choices, required=False, allow_null=True
    )
    rh_status = serializers.ChoiceField(choices=MaternalRhStatus.choices, required=False)
    high_risk_factors = serializers.CharField(required=False, allow_blank=True)
    antenatal_notes = serializers.CharField(required=False, allow_blank=True)


class LabourDeliveryUpsertSerializer(serializers.Serializer):
    labour_onset_type = serializers.ChoiceField(
        choices=LabourOnsetType.choices, default=LabourOnsetType.SPONTANEOUS
    )
    labour_started_at = serializers.DateTimeField(required=False)
    membranes_ruptured_at = serializers.DateTimeField(required=False, allow_null=True)
    full_dilation_at = serializers.DateTimeField(required=False, allow_null=True)
    delivery_completed_at = serializers.DateTimeField(required=False, allow_null=True)
    delivery_mode = serializers.ChoiceField(
        choices=DeliveryMode.choices, required=False, allow_null=True
    )
    partogram_summary = serializers.DictField(required=False, default=dict)
    oxytocin_used = serializers.BooleanField(default=False)
    analgesia_type = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=80
    )
    episiotomy_performed = serializers.BooleanField(default=False)
    estimated_blood_loss_ml = serializers.IntegerField(
        min_value=0, max_value=15000, required=False, allow_null=True
    )
    placenta_delivered_complete = serializers.BooleanField(default=True)
    third_stage_notes = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    maternal_outcome = serializers.ChoiceField(
        choices=MaternalDeliveryOutcome.choices,
        default=MaternalDeliveryOutcome.STABLE,
    )
    delivered_by_id = serializers.UUIDField(required=False, allow_null=True)

    def validate(self, attrs):
        labour_start = attrs.get("labour_started_at")
        membranes_at = attrs.get("membranes_ruptured_at")
        dilation_at = attrs.get("full_dilation_at")
        delivery_at = attrs.get("delivery_completed_at")
        delivery_mode = attrs.get("delivery_mode")

        if delivery_at is not None and not delivery_mode:
            raise serializers.ValidationError(
                {
                    "delivery_mode": [
                        "delivery_mode is required when delivery_completed_at is recorded."
                    ]
                }
            )
        if labour_start is not None:
            for field_name, ts in (
                ("membranes_ruptured_at", membranes_at),
                ("full_dilation_at", dilation_at),
                ("delivery_completed_at", delivery_at),
            ):
                if ts is not None and ts < labour_start:
                    raise serializers.ValidationError(
                        {field_name: [f"{field_name} cannot precede labour_started_at."]}
                    )
        if dilation_at is not None and delivery_at is not None and delivery_at < dilation_at:
            raise serializers.ValidationError(
                {"delivery_completed_at": ["delivery_completed_at cannot precede full_dilation_at."]}
            )
        return attrs


class NewbornRegisterSerializer(serializers.Serializer):
    birth_order = serializers.IntegerField(min_value=1, max_value=8, default=1)
    plurality_total = serializers.IntegerField(min_value=1, max_value=8, default=1)
    baby_first_name = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=100
    )
    baby_middle_name = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=100
    )
    delivery_outcome = serializers.ChoiceField(
        choices=NewbornDeliveryOutcome.choices,
        default=NewbornDeliveryOutcome.LIVE_BIRTH,
    )
    sex = serializers.ChoiceField(
        choices=SexAtRegistration.choices, default=SexAtRegistration.UNSPECIFIED
    )
    delivered_at = serializers.DateTimeField(required=False)
    birth_weight_grams = serializers.IntegerField(
        min_value=200, max_value=8000, required=False, allow_null=True
    )
    birth_length_cm = serializers.DecimalField(
        max_digits=5,
        decimal_places=1,
        min_value=Decimal("15.0"),
        max_value=Decimal("80.0"),
        required=False,
        allow_null=True,
    )
    head_circumference_cm = serializers.DecimalField(
        max_digits=5,
        decimal_places=1,
        min_value=Decimal("15.0"),
        max_value=Decimal("60.0"),
        required=False,
        allow_null=True,
    )
    apgar_1_min = serializers.IntegerField(
        min_value=0, max_value=10, required=False, allow_null=True
    )
    apgar_5_min = serializers.IntegerField(
        min_value=0, max_value=10, required=False, allow_null=True
    )
    resuscitation_notes = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    congenital_anomalies_notes = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    vitamin_k_given = serializers.BooleanField(default=False)
    bcg_given = serializers.BooleanField(default=False)
    opv_zero_given = serializers.BooleanField(default=False)
    hep_b_zero_given = serializers.BooleanField(default=False)
    feeding_initiated = serializers.ChoiceField(
        choices=NewbornFeedingMethod.choices,
        default=NewbornFeedingMethod.BREASTFEEDING,
    )
    crib_bed_id = serializers.UUIDField(required=False, allow_null=True)
    care_status = serializers.ChoiceField(
        choices=NewbornCareStatus.choices,
        default=NewbornCareStatus.ROOMING_IN_STABLE,
    )
    service_code = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=60
    )

    def validate(self, attrs):
        if attrs["plurality_total"] < attrs["birth_order"]:
            raise serializers.ValidationError(
                {"plurality_total": ["plurality_total must be >= birth_order."]}
            )
        return attrs


class NewbornUpdateSerializer(serializers.Serializer):
    vitamin_k_given = serializers.BooleanField(required=False)
    bcg_given = serializers.BooleanField(required=False)
    opv_zero_given = serializers.BooleanField(required=False)
    hep_b_zero_given = serializers.BooleanField(required=False)
    feeding_initiated = serializers.ChoiceField(
        choices=NewbornFeedingMethod.choices, required=False
    )
    care_status = serializers.ChoiceField(
        choices=NewbornCareStatus.choices, required=False
    )
    discharge_notes = serializers.CharField(required=False, allow_blank=True)
    follow_up_date = serializers.DateField(required=False, allow_null=True)


class MaternityPostnatalCheckCreateSerializer(serializers.Serializer):
    subject_type = serializers.ChoiceField(
        choices=PostnatalSubjectType.choices, default=PostnatalSubjectType.MATERNAL
    )
    newborn_id = serializers.UUIDField(required=False, allow_null=True)
    recorded_at = serializers.DateTimeField(required=False)
    temperature_c = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )
    pulse_bpm = serializers.IntegerField(
        min_value=20, max_value=300, required=False, allow_null=True
    )
    respiratory_rate = serializers.IntegerField(
        min_value=4, max_value=80, required=False, allow_null=True
    )
    systolic_bp_mmhg = serializers.IntegerField(
        min_value=30, max_value=300, required=False, allow_null=True
    )
    diastolic_bp_mmhg = serializers.IntegerField(
        min_value=10, max_value=250, required=False, allow_null=True
    )
    spo2_percent = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal("0"),
        max_value=Decimal("100"),
        required=False,
        allow_null=True,
    )
    fundus_status = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=120
    )
    lochia_status = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=120
    )
    wound_status = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=120
    )
    newborn_jaundice_checked = serializers.BooleanField(default=False)
    newborn_cord_clean = serializers.BooleanField(default=True)
    feeding_adequacy_notes = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    clinical_observations = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    escalation_needed = serializers.BooleanField(default=False)
    sync_to_nursing = serializers.BooleanField(default=True)

    def validate(self, attrs):
        sbp = attrs.get("systolic_bp_mmhg")
        dbp = attrs.get("diastolic_bp_mmhg")
        if sbp is not None and dbp is not None and sbp <= dbp:
            raise serializers.ValidationError(
                {"systolic_bp_mmhg": ["systolic_bp_mmhg must be greater than diastolic_bp_mmhg."]}
            )
        if attrs["subject_type"] == PostnatalSubjectType.NEWBORN and not attrs.get("newborn_id"):
            raise serializers.ValidationError(
                {"newborn_id": ["newborn_id is required when subject_type is newborn."]}
            )
        if attrs["subject_type"] == PostnatalSubjectType.MATERNAL and attrs.get("newborn_id"):
            raise serializers.ValidationError(
                {"newborn_id": ["newborn_id must be omitted when subject_type is maternal."]}
            )
        return attrs


class MaternityChargePostSerializer(serializers.Serializer):
    newborn_id = serializers.UUIDField(required=False, allow_null=True)
    service_code = serializers.CharField(max_length=60)
    charge_key = serializers.CharField(max_length=80)
    quantity = serializers.DecimalField(
        max_digits=10,
        decimal_places=3,
        min_value=Decimal("0.001"),
        default=Decimal("1.000"),
    )
    description = serializers.CharField(max_length=240)


class MaternityBloodRequestCreateSerializer(serializers.Serializer):
    component = serializers.CharField(max_length=120)
    quantity = serializers.IntegerField(min_value=1, max_value=32767)
    indication_category = serializers.ChoiceField(
        choices=MaternityBloodIndication.choices,
        default=MaternityBloodIndication.SURGICAL_STANDBY,
    )
    indication = serializers.CharField(max_length=4000)
    priority = serializers.ChoiceField(choices=["routine", "urgent"], default="routine")
    submission_id = serializers.UUIDField()
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class MaternityBloodIssueCheckSerializer(serializers.Serializer):
    blood_request_id = serializers.UUIDField(required=False, allow_null=True)
    blood_group = serializers.ChoiceField(choices=BloodGroup.choices)
    units_requested = serializers.IntegerField(min_value=1, max_value=20, default=1)
    crossmatch_reference = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=100
    )


class MaternityDischargeSerializer(serializers.Serializer):
    discharge_type = serializers.ChoiceField(
        choices=DischargeType.choices, default=DischargeType.ROUTINE
    )
    final_diagnosis = serializers.CharField(max_length=500)
    hospital_course = serializers.CharField()
    procedures_performed = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    discharge_medications_note = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    follow_up_instructions = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    follow_up_date = serializers.DateField(required=False, allow_null=True)
    condition_at_discharge = serializers.CharField(
        required=False, allow_blank=True, default="Stable / Postnatal Discharged", max_length=200
    )
    discharge_notes = serializers.CharField(required=False, allow_blank=True, default="")
    newborn_discharge_notes = serializers.CharField(
        required=False, allow_blank=True, default=""
    )


class LabourDeliveryRecordSerializer(serializers.ModelSerializer):
    delivered_by_name = serializers.SerializerMethodField()
    recorded_by_username = serializers.CharField(
        source="recorded_by.username", read_only=True
    )

    class Meta:
        model = LabourDeliveryRecord
        fields = [
            "id",
            "delivery_number",
            "episode",
            "hospital",
            "mother_patient",
            "labour_onset_type",
            "labour_started_at",
            "membranes_ruptured_at",
            "full_dilation_at",
            "delivery_completed_at",
            "delivery_mode",
            "partogram_summary",
            "oxytocin_used",
            "analgesia_type",
            "episiotomy_performed",
            "estimated_blood_loss_ml",
            "placenta_delivered_complete",
            "third_stage_notes",
            "maternal_outcome",
            "delivered_by",
            "delivered_by_name",
            "assisted_by",
            "emr_clinical_note",
            "ipd_progress_note",
            "recorded_by",
            "recorded_by_username",
            "created_at",
            "updated_at",
        ]

    @extend_schema_field(str)
    def get_delivered_by_name(self, obj: LabourDeliveryRecord) -> str:
        u = obj.delivered_by.user
        return f"{u.first_name} {u.last_name}".strip() or u.username


class NewbornRecordSerializer(serializers.ModelSerializer):
    episode_number = serializers.CharField(source="episode.episode_number", read_only=True)
    newborn_uhid = serializers.CharField(source="newborn_patient.uhid", read_only=True)
    newborn_name = serializers.SerializerMethodField()
    mother_uhid = serializers.CharField(source="mother_patient.uhid", read_only=True)
    mother_name = serializers.SerializerMethodField()
    crib_bed_code = serializers.CharField(
        source="crib_bed.bed_code", read_only=True, allow_null=True
    )
    recorded_by_username = serializers.CharField(
        source="recorded_by.username", read_only=True
    )

    class Meta:
        model = NewbornRecord
        fields = [
            "id",
            "newborn_record_number",
            "hospital",
            "episode",
            "episode_number",
            "labour_record",
            "mother_patient",
            "mother_uhid",
            "mother_name",
            "newborn_patient",
            "newborn_uhid",
            "newborn_name",
            "newborn_encounter",
            "mother_guardian_record",
            "birth_order",
            "plurality_total",
            "delivery_outcome",
            "sex",
            "delivered_at",
            "birth_weight_grams",
            "birth_length_cm",
            "head_circumference_cm",
            "apgar_1_min",
            "apgar_5_min",
            "resuscitation_notes",
            "congenital_anomalies_notes",
            "vitamin_k_given",
            "bcg_given",
            "opv_zero_given",
            "hep_b_zero_given",
            "feeding_initiated",
            "crib_bed",
            "crib_bed_code",
            "crib_allocation",
            "care_status",
            "discharge_notes",
            "follow_up_date",
            "discharged_at",
            "discharged_by",
            "emr_clinical_note",
            "recorded_by",
            "recorded_by_username",
            "version",
            "created_at",
            "updated_at",
        ]

    @extend_schema_field(str)
    def get_newborn_name(self, obj: NewbornRecord) -> str:
        return obj.newborn_patient.full_name

    @extend_schema_field(str)
    def get_mother_name(self, obj: NewbornRecord) -> str:
        return obj.mother_patient.full_name


class MaternityPostnatalCheckSerializer(serializers.ModelSerializer):
    episode_number = serializers.CharField(source="episode.episode_number", read_only=True)
    newborn_record_number = serializers.CharField(
        source="newborn.newborn_record_number", read_only=True, allow_null=True
    )
    recorded_by_username = serializers.CharField(
        source="recorded_by.username", read_only=True
    )

    class Meta:
        model = MaternityPostnatalCheck
        fields = [
            "id",
            "check_number",
            "episode",
            "episode_number",
            "newborn",
            "newborn_record_number",
            "subject_type",
            "recorded_at",
            "temperature_c",
            "pulse_bpm",
            "respiratory_rate",
            "systolic_bp_mmhg",
            "diastolic_bp_mmhg",
            "spo2_percent",
            "fundus_status",
            "lochia_status",
            "wound_status",
            "newborn_jaundice_checked",
            "newborn_cord_clean",
            "feeding_adequacy_notes",
            "clinical_observations",
            "escalation_needed",
            "nursing_assessment",
            "recorded_by",
            "recorded_by_username",
            "created_at",
        ]


class MaternityBillingTraceSerializer(serializers.ModelSerializer):
    service_code = serializers.CharField(source="service.service_code", read_only=True)
    newborn_record_number = serializers.CharField(
        source="newborn.newborn_record_number", read_only=True, allow_null=True
    )
    ordered_by_username = serializers.CharField(source="ordered_by.username", read_only=True)

    class Meta:
        model = MaternityBillingTrace
        fields = [
            "id",
            "episode",
            "newborn",
            "newborn_record_number",
            "charge_key",
            "service",
            "service_code",
            "quantity",
            "description",
            "outbox_event_id",
            "ordered_by",
            "ordered_by_username",
            "created_at",
        ]


class MaternityBloodBankLinkSerializer(serializers.ModelSerializer):
    episode_number = serializers.CharField(source="episode.episode_number", read_only=True)
    mother_uhid = serializers.CharField(source="episode.mother_patient.uhid", read_only=True)
    component = serializers.CharField(source="blood_request.component", read_only=True)
    quantity = serializers.IntegerField(source="blood_request.quantity", read_only=True)
    indication = serializers.CharField(source="blood_request.indication", read_only=True)
    priority = serializers.CharField(source="blood_request.priority", read_only=True)
    submission_id = serializers.UUIDField(
        source="blood_request.submission_id", read_only=True
    )
    status = serializers.SerializerMethodField()

    class Meta:
        model = MaternityBloodBankLink
        fields = [
            "id",
            "episode",
            "episode_number",
            "mother_uhid",
            "blood_request",
            "indication_category",
            "component",
            "quantity",
            "indication",
            "priority",
            "submission_id",
            "status",
            "notes",
            "requested_by",
            "created_at",
        ]

    @extend_schema_field(str)
    def get_status(self, obj: MaternityBloodBankLink) -> str:
        return "pending_review"


class MaternityEpisodeSerializer(serializers.ModelSerializer):
    mother_uhid = serializers.CharField(source="mother_patient.uhid", read_only=True)
    mother_name = serializers.SerializerMethodField()
    admission_number = serializers.CharField(
        source="admission.admission_number", read_only=True
    )
    department_code = serializers.CharField(source="department.code", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    current_bed_code = serializers.CharField(
        source="current_bed.bed_code", read_only=True, allow_null=True
    )
    obstetrician_name = serializers.SerializerMethodField()
    newborn_count = serializers.SerializerMethodField()

    class Meta:
        model = MaternityEpisode
        fields = [
            "id",
            "episode_number",
            "hospital",
            "mother_patient",
            "mother_uhid",
            "mother_name",
            "admission",
            "admission_number",
            "encounter",
            "department",
            "department_code",
            "department_name",
            "attending_obstetrician",
            "obstetrician_name",
            "current_bed",
            "current_bed_code",
            "active_bed_allocation",
            "gravida",
            "para",
            "living_children",
            "abortions",
            "lmp_date",
            "edd_date",
            "gestational_age_weeks",
            "gestational_age_days",
            "fetus_count_expected",
            "presentation",
            "maternal_blood_group",
            "rh_status",
            "risk_category",
            "high_risk_factors",
            "antenatal_notes",
            "admission_indication",
            "status",
            "admitted_at",
            "labour_started_at",
            "delivered_at",
            "discharged_at",
            "discharge_notes",
            "follow_up_date",
            "newborn_count",
            "version",
            "created_at",
            "updated_at",
        ]

    @extend_schema_field(str)
    def get_mother_name(self, obj: MaternityEpisode) -> str:
        return obj.mother_patient.full_name

    @extend_schema_field(str)
    def get_obstetrician_name(self, obj: MaternityEpisode) -> str:
        u = obj.attending_obstetrician.user
        return f"{u.first_name} {u.last_name}".strip() or u.username

    @extend_schema_field(int)
    def get_newborn_count(self, obj: MaternityEpisode) -> int:
        return obj.newborns.count()


class MaternityEpisodeDetailSerializer(MaternityEpisodeSerializer):
    labour_record = LabourDeliveryRecordSerializer(read_only=True)
    newborns = serializers.SerializerMethodField()
    postnatal_checks = serializers.SerializerMethodField()
    billing_traces = MaternityBillingTraceSerializer(many=True, read_only=True)
    blood_requests = MaternityBloodBankLinkSerializer(many=True, read_only=True)

    class Meta(MaternityEpisodeSerializer.Meta):
        fields = [
            *MaternityEpisodeSerializer.Meta.fields,
            "labour_record",
            "newborns",
            "postnatal_checks",
            "billing_traces",
            "blood_requests",
        ]

    @extend_schema_field(NewbornRecordSerializer(many=True))
    def get_newborns(self, obj: MaternityEpisode):
        if not self.context.get("include_newborns", True):
            return []
        rows = obj.newborns.all().order_by("birth_order", "delivered_at")
        return NewbornRecordSerializer(rows, many=True).data

    @extend_schema_field(MaternityPostnatalCheckSerializer(many=True))
    def get_postnatal_checks(self, obj: MaternityEpisode):
        include_newborns = bool(self.context.get("include_newborns", True))
        rows = [
            row
            for row in obj.postnatal_checks.all()
            if include_newborns or row.subject_type != PostnatalSubjectType.NEWBORN
        ]
        return MaternityPostnatalCheckSerializer(rows, many=True).data
