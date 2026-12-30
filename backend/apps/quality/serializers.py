from __future__ import annotations

from rest_framework import serializers

from .models import (
    CapaActionType,
    CapaStatus,
    GrievanceSourceChannel,
    IncidentDomain,
    InfectionControlRecord,
    InfectionControlStatus,
    InfectionType,
    PendingExternalModule,
    QualityAuditRun,
    QualityAuditTemplate,
    QualityCapaAction,
    QualityCategoryConfig,
    QualityDomainType,
    QualityGrievance,
    QualityIncident,
    QualitySeverity,
    QualityStatusHistory,
)


class QualityCategoryConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = QualityCategoryConfig
        fields = [
            "id",
            "hospital",
            "domain_type",
            "category_code",
            "name",
            "default_severity",
            "requires_director_closure",
            "require_capa_before_closure",
            "sla_target_hours",
            "is_hospital_approved",
            "is_active",
            "version",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class QualityCategoryUpsertSerializer(serializers.Serializer):
    domain_type = serializers.ChoiceField(choices=QualityDomainType.choices)
    category_code = serializers.CharField(max_length=64)
    name = serializers.CharField(max_length=160)
    default_severity = serializers.ChoiceField(
        choices=QualitySeverity.choices, required=False, default=QualitySeverity.MODERATE
    )
    requires_director_closure = serializers.BooleanField(required=False, default=False)
    require_capa_before_closure = serializers.BooleanField(required=False, default=True)
    sla_target_hours = serializers.IntegerField(min_value=1, max_value=720, required=False, default=48)
    is_hospital_approved = serializers.BooleanField(required=False, default=False)
    is_active = serializers.BooleanField(required=False, default=True)

    def validate_category_code(self, value: str) -> str:
        clean = value.strip().upper()
        if not clean:
            raise serializers.ValidationError("category_code must not be blank.")
        return clean


class QualityGrievanceSerializer(serializers.ModelSerializer):
    category_code = serializers.CharField(source="category_config.category_code", read_only=True)

    class Meta:
        model = QualityGrievance
        fields = [
            "id",
            "grievance_number",
            "hospital",
            "category_config",
            "category_code",
            "source_channel",
            "source_portal_feedback",
            "patient",
            "encounter",
            "admission",
            "department",
            "subject",
            "description",
            "severity",
            "status",
            "is_confidential",
            "sla_due_at",
            "submitted_by",
            "assigned_to_user",
            "assigned_department",
            "assigned_at",
            "resolution_summary",
            "root_cause_summary",
            "resolved_by",
            "resolved_at",
            "closed_by",
            "closed_at",
            "closure_notes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if self.context.get("redact_internal"):
            data["root_cause_summary"] = ""
            data["closure_notes"] = ""
            data["assigned_to_user"] = None
            data["resolved_by"] = None
            data["closed_by"] = None
            data["is_confidential"] = True
        return data


class QualityGrievanceCreateSerializer(serializers.Serializer):
    category_config_id = serializers.UUIDField()
    source_channel = serializers.ChoiceField(
        choices=GrievanceSourceChannel.choices, required=False, allow_null=True, default=None
    )
    source_portal_feedback_id = serializers.UUIDField(required=False, allow_null=True)
    patient_id = serializers.UUIDField(required=False, allow_null=True)
    encounter_id = serializers.UUIDField(required=False, allow_null=True)
    admission_id = serializers.UUIDField(required=False, allow_null=True)
    department_id = serializers.UUIDField(required=False, allow_null=True)
    subject = serializers.CharField(max_length=200)
    description = serializers.CharField(max_length=4000)
    severity = serializers.ChoiceField(
        choices=QualitySeverity.choices, required=False, allow_null=True, default=None
    )
    is_confidential = serializers.BooleanField(required=False, default=True)


class QualityGrievanceAssignSerializer(serializers.Serializer):
    assigned_to_user_id = serializers.UUIDField()
    assigned_department_id = serializers.UUIDField(required=False, allow_null=True)
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class QualityGrievanceResolveSerializer(serializers.Serializer):
    resolution_summary = serializers.CharField(max_length=4000)
    root_cause_summary = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default=""
    )


class QualityGrievanceCloseSerializer(serializers.Serializer):
    closure_notes = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default=""
    )


class QualityIncidentSerializer(serializers.ModelSerializer):
    category_code = serializers.CharField(source="category_config.category_code", read_only=True)

    class Meta:
        model = QualityIncident
        fields = [
            "id",
            "incident_number",
            "hospital",
            "category_config",
            "category_code",
            "incident_domain",
            "severity",
            "status",
            "is_confidential",
            "occurred_at",
            "department",
            "patient",
            "encounter",
            "admission",
            "emergency_visit",
            "icu_stay",
            "ot_surgery",
            "maternity_episode",
            "nursing_assessment",
            "mar_record",
            "prescription",
            "medical_record",
            "pending_external_module",
            "external_reference_code",
            "title",
            "description",
            "immediate_containment_taken",
            "harm_reached_patient",
            "is_medication_related",
            "reported_by",
            "investigator",
            "assigned_at",
            "root_cause_analysis",
            "investigation_findings",
            "reviewed_by",
            "reviewed_at",
            "closed_by",
            "closed_at",
            "closure_summary",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class QualityIncidentCreateSerializer(serializers.Serializer):
    category_config_id = serializers.UUIDField()
    incident_domain = serializers.ChoiceField(
        choices=IncidentDomain.choices, required=False, default=IncidentDomain.CLINICAL_SAFETY
    )
    severity = serializers.ChoiceField(
        choices=QualitySeverity.choices, required=False, allow_null=True, default=None
    )
    is_confidential = serializers.BooleanField(required=False, default=True)
    occurred_at = serializers.DateTimeField()
    department_id = serializers.UUIDField(required=False, allow_null=True)
    patient_id = serializers.UUIDField(required=False, allow_null=True)
    encounter_id = serializers.UUIDField(required=False, allow_null=True)
    admission_id = serializers.UUIDField(required=False, allow_null=True)
    emergency_visit_id = serializers.UUIDField(required=False, allow_null=True)
    icu_stay_id = serializers.UUIDField(required=False, allow_null=True)
    ot_surgery_id = serializers.UUIDField(required=False, allow_null=True)
    maternity_episode_id = serializers.UUIDField(required=False, allow_null=True)
    nursing_assessment_id = serializers.UUIDField(required=False, allow_null=True)
    mar_record_id = serializers.UUIDField(required=False, allow_null=True)
    prescription_id = serializers.UUIDField(required=False, allow_null=True)
    medical_record_id = serializers.UUIDField(required=False, allow_null=True)
    pending_external_module = serializers.ChoiceField(
        choices=PendingExternalModule.choices, required=False, allow_blank=True, default=""
    )
    external_reference_code = serializers.CharField(
        max_length=80, required=False, allow_blank=True, default=""
    )
    title = serializers.CharField(max_length=200)
    description = serializers.CharField(max_length=4000)
    immediate_containment_taken = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default=""
    )
    harm_reached_patient = serializers.BooleanField(required=False, default=False)
    is_medication_related = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs):
        mod = (attrs.get("pending_external_module") or "").strip()
        ref = (attrs.get("external_reference_code") or "").strip()
        if bool(mod) != bool(ref):
            raise serializers.ValidationError(
                "Provide both pending_external_module and external_reference_code together."
            )
        attrs["pending_external_module"] = mod
        attrs["external_reference_code"] = ref
        return attrs


class QualityIncidentAssignSerializer(serializers.Serializer):
    investigator_id = serializers.UUIDField()
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class QualityIncidentInvestigateSerializer(serializers.Serializer):
    root_cause_analysis = serializers.CharField(max_length=4000)
    investigation_findings = serializers.CharField(max_length=4000)
    severity = serializers.ChoiceField(
        choices=QualitySeverity.choices, required=False, allow_null=True, default=None
    )
    severity_change_reason = serializers.CharField(
        max_length=1000, required=False, allow_blank=True, default=""
    )


class QualityIncidentCloseSerializer(serializers.Serializer):
    closure_summary = serializers.CharField(max_length=2000)


class InfectionControlRecordSerializer(serializers.ModelSerializer):
    category_code = serializers.CharField(source="category_config.category_code", read_only=True)

    class Meta:
        model = InfectionControlRecord
        fields = [
            "id",
            "surveillance_number",
            "hospital",
            "category_config",
            "category_code",
            "infection_type",
            "severity",
            "status",
            "department",
            "patient",
            "admission",
            "icu_stay",
            "ot_surgery",
            "maternity_episode",
            "pending_external_module",
            "external_reference_code",
            "organism_or_exposure",
            "clinical_or_unit_notes",
            "isolation_required",
            "outbreak_flag",
            "detected_at",
            "reported_by",
            "investigator",
            "containment_notes",
            "closed_by",
            "closed_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class InfectionControlCreateSerializer(serializers.Serializer):
    category_config_id = serializers.UUIDField()
    infection_type = serializers.ChoiceField(choices=InfectionType.choices)
    severity = serializers.ChoiceField(
        choices=QualitySeverity.choices, required=False, allow_null=True, default=None
    )
    department_id = serializers.UUIDField()
    patient_id = serializers.UUIDField(required=False, allow_null=True)
    admission_id = serializers.UUIDField(required=False, allow_null=True)
    icu_stay_id = serializers.UUIDField(required=False, allow_null=True)
    ot_surgery_id = serializers.UUIDField(required=False, allow_null=True)
    maternity_episode_id = serializers.UUIDField(required=False, allow_null=True)
    pending_external_module = serializers.ChoiceField(
        choices=PendingExternalModule.choices, required=False, allow_blank=True, default=""
    )
    external_reference_code = serializers.CharField(
        max_length=80, required=False, allow_blank=True, default=""
    )
    organism_or_exposure = serializers.CharField(max_length=160)
    clinical_or_unit_notes = serializers.CharField(max_length=4000)
    isolation_required = serializers.BooleanField(required=False, default=False)
    outbreak_flag = serializers.BooleanField(required=False, default=False)
    detected_at = serializers.DateTimeField()
    investigator_id = serializers.UUIDField(required=False, allow_null=True)

    def validate(self, attrs):
        mod = (attrs.get("pending_external_module") or "").strip()
        ref = (attrs.get("external_reference_code") or "").strip()
        if bool(mod) != bool(ref):
            raise serializers.ValidationError(
                "Provide both pending_external_module and external_reference_code together."
            )
        attrs["pending_external_module"] = mod
        attrs["external_reference_code"] = ref
        return attrs


class InfectionControlStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=InfectionControlStatus.choices)
    containment_notes = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default=""
    )


class QualityCapaActionSerializer(serializers.ModelSerializer):
    class Meta:
        model = QualityCapaAction
        fields = [
            "id",
            "capa_number",
            "hospital",
            "grievance",
            "incident",
            "infection_record",
            "audit_run",
            "action_type",
            "title",
            "action_plan",
            "owner_user",
            "target_department",
            "due_date",
            "status",
            "implementation_notes",
            "implemented_at",
            "verification_notes",
            "verified_by",
            "verified_at",
            "created_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class QualityCapaCreateSerializer(serializers.Serializer):
    grievance_id = serializers.UUIDField(required=False, allow_null=True)
    incident_id = serializers.UUIDField(required=False, allow_null=True)
    infection_record_id = serializers.UUIDField(required=False, allow_null=True)
    audit_run_id = serializers.UUIDField(required=False, allow_null=True)
    action_type = serializers.ChoiceField(
        choices=CapaActionType.choices, required=False, default=CapaActionType.CORRECTIVE
    )
    title = serializers.CharField(max_length=200)
    action_plan = serializers.CharField(max_length=4000)
    owner_user_id = serializers.UUIDField()
    target_department_id = serializers.UUIDField(required=False, allow_null=True)
    due_date = serializers.DateField()

    def validate(self, attrs):
        parents = [
            attrs.get("grievance_id"),
            attrs.get("incident_id"),
            attrs.get("infection_record_id"),
            attrs.get("audit_run_id"),
        ]
        if sum(1 for p in parents if p is not None) != 1:
            raise serializers.ValidationError(
                "Provide exactly one parent reference (grievance_id, incident_id, infection_record_id, or audit_run_id)."
            )
        return attrs


class QualityCapaStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=CapaStatus.choices)
    implementation_notes = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default=""
    )
    verification_notes = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default=""
    )


class QualityAuditTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = QualityAuditTemplate
        fields = [
            "id",
            "hospital",
            "checklist_code",
            "title",
            "audit_domain",
            "items",
            "is_hospital_approved",
            "is_active",
            "version",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class QualityAuditChecklistItemSerializer(serializers.Serializer):
    item_code = serializers.CharField(max_length=40)
    question = serializers.CharField(max_length=300)
    weight = serializers.IntegerField(min_value=1, max_value=100)
    is_critical = serializers.BooleanField(required=False, default=False)


class QualityAuditTemplateUpsertSerializer(serializers.Serializer):
    checklist_code = serializers.CharField(max_length=64)
    title = serializers.CharField(max_length=200)
    audit_domain = serializers.CharField(max_length=64)
    items = QualityAuditChecklistItemSerializer(many=True, min_length=1)
    is_hospital_approved = serializers.BooleanField(required=False, default=False)
    is_active = serializers.BooleanField(required=False, default=True)


class QualityAuditRunSerializer(serializers.ModelSerializer):
    checklist_code = serializers.CharField(source="template.checklist_code", read_only=True)

    class Meta:
        model = QualityAuditRun
        fields = [
            "id",
            "audit_run_number",
            "hospital",
            "template",
            "checklist_code",
            "department",
            "icu_stay",
            "ot_surgery",
            "maternity_episode",
            "medical_record",
            "responses",
            "template_snapshot",
            "score_percent",
            "non_compliant_count",
            "critical_failure_count",
            "status",
            "findings_summary",
            "audited_by",
            "audited_at",
            "created_at",
        ]
        read_only_fields = fields


class QualityAuditResponseItemSerializer(serializers.Serializer):
    item_code = serializers.CharField(max_length=40)
    compliant = serializers.BooleanField()
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class QualityAuditRunCreateSerializer(serializers.Serializer):
    template_id = serializers.UUIDField()
    department_id = serializers.UUIDField()
    icu_stay_id = serializers.UUIDField(required=False, allow_null=True)
    ot_surgery_id = serializers.UUIDField(required=False, allow_null=True)
    maternity_episode_id = serializers.UUIDField(required=False, allow_null=True)
    medical_record_id = serializers.UUIDField(required=False, allow_null=True)
    responses = QualityAuditResponseItemSerializer(many=True, min_length=1)
    findings_summary = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default=""
    )


class QualityStatusHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = QualityStatusHistory
        fields = [
            "id",
            "hospital",
            "entity_type",
            "entity_id",
            "from_status",
            "to_status",
            "action_code",
            "actor_user",
            "actor_role_code",
            "assigned_to_user_id",
            "reason_or_notes",
            "metadata",
            "occurred_at",
        ]
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if self.context.get("redact_internal"):
            data["actor_user"] = None
            data["actor_role_code"] = ""
            data["assigned_to_user_id"] = None
            data["reason_or_notes"] = ""
            data["metadata"] = {}
        return data
