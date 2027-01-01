from decimal import Decimal
from typing import Any

from rest_framework import serializers

from .models import (
    Medicine,
    MedicineDosageForm,
    Prescription,
    PrescriptionDurationUnit,
    PrescriptionItem,
)

IMMUTABLE_PRESCRIPTION_INPUT_FIELDS = frozenset(
    {
        "prescription_number",
        "status",
        "prescribed_by",
        "prescribed_by_id",
        "prescriber_name_snapshot",
        "prescriber_registration_number_snapshot",
        "department_name_snapshot",
        "finalized_by",
        "finalized_by_id",
        "finalized_at",
        "cancelled_by",
        "cancelled_by_id",
        "cancelled_at",
        "cancellation_reason",
        "non_formulary_review_confirmed",
        "doctor",
        "doctor_id",
    }
)


def _display_user_name(user) -> str:
    if user is None:
        return ""
    full_name = (getattr(user, "full_name", "") or "").strip()
    if full_name:
        return full_name
    full = f"{getattr(user, 'first_name', '')} {getattr(user, 'last_name', '')}".strip()
    return full or getattr(user, "username", "") or str(user.id)


def _reject_immutable_fields(raw_data: Any, blocked_keys: frozenset[str]) -> None:
    if not isinstance(raw_data, dict):
        return
    present = sorted(k for k in raw_data if k in blocked_keys)
    if present:
        raise serializers.ValidationError(
            {
                key: ["This field is server-managed and cannot be supplied by clients."]
                for key in present
            }
        )


def _reject_bool_numbers(raw_data: Any, keys: tuple[str, ...]) -> None:
    if not isinstance(raw_data, dict):
        return
    errors: dict[str, list[str]] = {}
    for key in keys:
        if key in raw_data and isinstance(raw_data[key], bool):
            errors[key] = ["Must be a valid number, not a boolean."]
    if errors:
        raise serializers.ValidationError(errors)


class MedicineSerializer(serializers.ModelSerializer):
    class Meta:
        model = Medicine
        fields = [
            "id",
            "medicine_code",
            "generic_name",
            "brand_name",
            "strength",
            "dosage_form",
            "applicable_routes",
            "default_route",
            "manufacturer",
            "schedule_category",
            "is_active",
            "created_at",
            "updated_at",
        ]


class MedicineCreateSerializer(serializers.Serializer):
    medicine_code = serializers.CharField(max_length=60, trim_whitespace=True)
    generic_name = serializers.CharField(max_length=180, trim_whitespace=True)
    brand_name = serializers.CharField(
        max_length=180, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    strength = serializers.CharField(
        max_length=80, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    dosage_form = serializers.ChoiceField(choices=MedicineDosageForm.choices)
    applicable_routes = serializers.ListField(
        child=serializers.CharField(max_length=40, trim_whitespace=True),
        required=False,
        default=list,
    )
    default_route = serializers.CharField(
        max_length=40, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    manufacturer = serializers.CharField(
        max_length=160, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    schedule_category = serializers.CharField(
        max_length=30, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    is_active = serializers.BooleanField(required=False, default=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        code = attrs["medicine_code"].strip().upper()
        if not code:
            raise serializers.ValidationError(
                {"medicine_code": ["medicine_code cannot be blank."]}
            )
        attrs["medicine_code"] = code
        if not attrs["generic_name"].strip():
            raise serializers.ValidationError(
                {"generic_name": ["generic_name cannot be blank."]}
            )
        cleaned_routes = []
        seen = set()
        for raw_route in attrs.get("applicable_routes") or []:
            r = raw_route.strip().lower()
            if r and r not in seen:
                cleaned_routes.append(r)
                seen.add(r)
        default_route = attrs.get("default_route", "").strip().lower()
        if default_route and cleaned_routes and default_route not in seen:
            raise serializers.ValidationError(
                {"default_route": ["default_route must be included in applicable_routes."]}
            )
        attrs["applicable_routes"] = cleaned_routes
        attrs["default_route"] = default_route
        return attrs


class MedicineUpdateSerializer(serializers.Serializer):
    generic_name = serializers.CharField(
        max_length=180, required=False, trim_whitespace=True
    )
    brand_name = serializers.CharField(
        max_length=180, required=False, allow_blank=True, trim_whitespace=True
    )
    strength = serializers.CharField(
        max_length=80, required=False, allow_blank=True, trim_whitespace=True
    )
    dosage_form = serializers.ChoiceField(
        choices=MedicineDosageForm.choices, required=False
    )
    applicable_routes = serializers.ListField(
        child=serializers.CharField(max_length=40, trim_whitespace=True),
        required=False,
    )
    default_route = serializers.CharField(
        max_length=40, required=False, allow_blank=True, trim_whitespace=True
    )
    manufacturer = serializers.CharField(
        max_length=160, required=False, allow_blank=True, trim_whitespace=True
    )
    schedule_category = serializers.CharField(
        max_length=30, required=False, allow_blank=True, trim_whitespace=True
    )
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if isinstance(self.initial_data, dict) and "medicine_code" in self.initial_data:
            raise serializers.ValidationError(
                {"medicine_code": ["medicine_code cannot be changed after creation."]}
            )
        if "applicable_routes" in attrs:
            cleaned = []
            seen = set()
            for r in attrs["applicable_routes"]:
                norm = r.strip().lower()
                if norm and norm not in seen:
                    cleaned.append(norm)
                    seen.add(norm)
            attrs["applicable_routes"] = cleaned
        if "default_route" in attrs:
            attrs["default_route"] = attrs["default_route"].strip().lower()
        return attrs


class PrescriptionItemSerializer(serializers.ModelSerializer):
    medicine_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = PrescriptionItem
        fields = [
            "id",
            "line_number",
            "medicine_id",
            "is_non_formulary",
            "non_formulary_reason",
            "medicine_code_snapshot",
            "medicine_name_snapshot",
            "generic_name_snapshot",
            "brand_name_snapshot",
            "strength_snapshot",
            "dosage_form_snapshot",
            "dose",
            "dose_unit",
            "route",
            "frequency",
            "duration",
            "duration_unit",
            "quantity",
            "instructions",
            "substitution_allowed",
            "created_at",
            "updated_at",
        ]


class PrescriptionSerializer(serializers.ModelSerializer):
    encounter_id = serializers.UUIDField(read_only=True)
    encounter_number = serializers.CharField(
        source="encounter.encounter_number", read_only=True
    )
    encounter_status = serializers.CharField(source="encounter.status", read_only=True)
    patient_id = serializers.UUIDField(read_only=True)
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.SerializerMethodField()
    patient_date_of_birth = serializers.DateField(
        source="patient.date_of_birth", read_only=True, allow_null=True
    )
    patient_approximate_age = serializers.IntegerField(
        source="patient.age_years_estimate", read_only=True, allow_null=True
    )
    patient_sex = serializers.CharField(
        source="patient.sex_at_registration", read_only=True, allow_null=True
    )
    doctor_id = serializers.UUIDField(read_only=True)
    department_id = serializers.UUIDField(read_only=True)
    department_code = serializers.CharField(source="department.code", read_only=True)
    prescribed_by_id = serializers.UUIDField(read_only=True)
    prescribed_by_name = serializers.SerializerMethodField()
    finalized_by_id = serializers.UUIDField(read_only=True, allow_null=True)
    finalized_by_name = serializers.SerializerMethodField()
    cancelled_by_id = serializers.UUIDField(read_only=True, allow_null=True)
    cancelled_by_name = serializers.SerializerMethodField()
    amended_from_id = serializers.UUIDField(read_only=True, allow_null=True)
    amended_from_number = serializers.SerializerMethodField()
    amendment_reason = serializers.CharField(read_only=True)
    superseded_by_id = serializers.SerializerMethodField()
    superseded_by_number = serializers.SerializerMethodField()
    superseded_by_status = serializers.SerializerMethodField()
    amendment_history = serializers.SerializerMethodField()
    has_non_formulary = serializers.SerializerMethodField()
    items = PrescriptionItemSerializer(many=True, read_only=True)

    class Meta:
        model = Prescription
        fields = [
            "id",
            "prescription_number",
            "encounter_id",
            "encounter_number",
            "encounter_status",
            "patient_id",
            "patient_uhid",
            "patient_name",
            "patient_date_of_birth",
            "patient_approximate_age",
            "patient_sex",
            "doctor_id",
            "department_id",
            "department_code",
            "department_name_snapshot",
            "prescribed_by_id",
            "prescribed_by_name",
            "prescriber_name_snapshot",
            "prescriber_registration_number_snapshot",
            "status",
            "clinical_instructions",
            "valid_until",
            "has_non_formulary",
            "non_formulary_review_confirmed",
            "finalized_by_id",
            "finalized_by_name",
            "finalized_at",
            "cancelled_by_id",
            "cancelled_by_name",
            "cancelled_at",
            "cancellation_reason",
            "amended_from_id",
            "amended_from_number",
            "amendment_reason",
            "superseded_by_id",
            "superseded_by_number",
            "superseded_by_status",
            "amendment_history",
            "version",
            "items",
            "created_at",
            "updated_at",
        ]

    def _successor(self, obj: Prescription) -> Prescription | None:
        return obj.amendments.all().first() if hasattr(obj, "amendments") else None

    def get_amended_from_number(self, obj: Prescription) -> str | None:
        return obj.amended_from.prescription_number if obj.amended_from_id else None

    def get_superseded_by_id(self, obj: Prescription) -> str | None:
        child = self._successor(obj)
        return str(child.id) if child is not None else None

    def get_superseded_by_number(self, obj: Prescription) -> str | None:
        child = self._successor(obj)
        return child.prescription_number if child is not None else None

    def get_superseded_by_status(self, obj: Prescription) -> str | None:
        child = self._successor(obj)
        return child.status if child is not None else None

    def get_amendment_history(self, obj: Prescription) -> list[dict[str, Any]]:
        if not obj.amended_from_id and self._successor(obj) is None:
            return []
        chain: list[Prescription] = []
        seen: set[Any] = {obj.id}
        cursor = obj
        for _ in range(20):
            if not cursor.amended_from_id:
                break
            parent = (
                Prescription.objects.filter(id=cursor.amended_from_id)
                .only(
                    "id",
                    "prescription_number",
                    "status",
                    "version",
                    "amended_from_id",
                    "amendment_reason",
                    "created_at",
                    "finalized_at",
                    "cancelled_at",
                )
                .first()
            )
            if parent is None or parent.id in seen:
                break
            seen.add(parent.id)
            chain.append(parent)
            cursor = parent
        chain.reverse()
        chain.append(obj)
        cursor = obj
        for _ in range(20):
            nxt = (
                Prescription.objects.filter(amended_from_id=cursor.id)
                .only(
                    "id",
                    "prescription_number",
                    "status",
                    "version",
                    "amended_from_id",
                    "amendment_reason",
                    "created_at",
                    "finalized_at",
                    "cancelled_at",
                )
                .first()
            )
            if nxt is None or nxt.id in seen:
                break
            seen.add(nxt.id)
            chain.append(nxt)
            cursor = nxt
        return [
            {
                "id": str(row.id),
                "prescription_number": row.prescription_number,
                "status": row.status,
                "version": row.version,
                "amendment_reason": row.amendment_reason or "",
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "finalized_at": row.finalized_at.isoformat() if row.finalized_at else None,
                "cancelled_at": row.cancelled_at.isoformat() if row.cancelled_at else None,
            }
            for row in chain
        ]

    def get_patient_name(self, obj: Prescription) -> str:
        return obj.patient.full_name

    def get_prescribed_by_name(self, obj: Prescription) -> str:
        return _display_user_name(obj.prescribed_by)

    def get_finalized_by_name(self, obj: Prescription) -> str | None:
        if obj.finalized_by_id:
            return _display_user_name(obj.finalized_by)
        return None

    def get_cancelled_by_name(self, obj: Prescription) -> str | None:
        if obj.cancelled_by_id:
            return _display_user_name(obj.cancelled_by)
        return None

    def get_has_non_formulary(self, obj: Prescription) -> bool:
        return any(item.is_non_formulary for item in obj.items.all())


class PrescriptionEncounterSummarySerializer(serializers.Serializer):
    encounter_id = serializers.UUIDField()
    encounter_number = serializers.CharField()
    encounter_status = serializers.CharField()
    visit_type = serializers.CharField()
    reason = serializers.CharField(allow_blank=True)
    department_id = serializers.UUIDField()
    department_code = serializers.CharField()
    department_name = serializers.CharField()
    patient_id = serializers.UUIDField()
    patient_uhid = serializers.CharField()
    patient_name = serializers.CharField()
    patient_date_of_birth = serializers.DateField(allow_null=True)
    patient_approximate_age = serializers.IntegerField(allow_null=True)
    patient_sex = serializers.CharField(allow_null=True)
    doctor_id = serializers.UUIDField(allow_null=True)
    doctor_name = serializers.CharField(allow_null=True)
    created_at = serializers.DateTimeField()


class PrescriptionItemInputSerializer(serializers.Serializer):
    is_non_formulary = serializers.BooleanField(required=False, default=False)
    medicine_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    generic_name = serializers.CharField(
        max_length=180, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    brand_name = serializers.CharField(
        max_length=180, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    strength = serializers.CharField(
        max_length=80, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    dosage_form = serializers.CharField(
        max_length=60, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    non_formulary_reason = serializers.CharField(
        max_length=1000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    dose = serializers.DecimalField(
        max_digits=10, decimal_places=3, min_value=Decimal("0.001")
    )
    dose_unit = serializers.CharField(max_length=40, trim_whitespace=True)
    route = serializers.CharField(max_length=40, trim_whitespace=True)
    frequency = serializers.CharField(max_length=80, trim_whitespace=True)
    duration = serializers.IntegerField(min_value=1, max_value=365)
    duration_unit = serializers.ChoiceField(
        choices=PrescriptionDurationUnit.choices,
        default=PrescriptionDurationUnit.DAYS,
    )
    quantity = serializers.DecimalField(
        max_digits=12,
        decimal_places=3,
        required=False,
        allow_null=True,
        min_value=Decimal("0.001"),
    )
    instructions = serializers.CharField(
        max_length=1000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    substitution_allowed = serializers.BooleanField(required=False, default=False)

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        _reject_bool_numbers(data, ("dose", "duration", "quantity"))
        return super().to_internal_value(data)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        for text_key in ("dose_unit", "route", "frequency"):
            if not attrs.get(text_key, "").strip():
                raise serializers.ValidationError(
                    {text_key: [f"{text_key} cannot be blank."]}
                )
        attrs["dose_unit"] = attrs["dose_unit"].strip()
        attrs["route"] = attrs["route"].strip()
        attrs["frequency"] = attrs["frequency"].strip()

        is_nf = bool(attrs.get("is_non_formulary", False))
        med_id = attrs.get("medicine_id")
        generic_name = (attrs.get("generic_name") or "").strip()
        brand_name = (attrs.get("brand_name") or "").strip()
        strength = (attrs.get("strength") or "").strip()
        dosage_form = (attrs.get("dosage_form") or "").strip().lower()
        reason = (attrs.get("non_formulary_reason") or "").strip()

        if is_nf:
            errors: dict[str, list[str]] = {}
            if med_id is not None:
                errors["medicine_id"] = [
                    "Non-formulary items must not supply a catalogue medicine_id."
                ]
            if not generic_name:
                errors["generic_name"] = [
                    "Generic or medicine name is required for non-formulary items."
                ]
            if not strength:
                errors["strength"] = [
                    "Strength is required for non-formulary items."
                ]
            if not dosage_form:
                errors["dosage_form"] = [
                    "Dosage form is required for non-formulary items."
                ]
            if len(reason) < 3:
                errors["non_formulary_reason"] = [
                    "Mandatory non-formulary clinical reason must be at least 3 characters."
                ]
            if errors:
                raise serializers.ValidationError(errors)
        else:
            errors = {}
            if med_id is None:
                errors["medicine_id"] = [
                    "medicine_id is required for formulary medicine items."
                ]
            nf_supplied = [
                k
                for k, v in (
                    ("generic_name", generic_name),
                    ("brand_name", brand_name),
                    ("strength", strength),
                    ("dosage_form", dosage_form),
                    ("non_formulary_reason", reason),
                )
                if v
            ]
            if nf_supplied:
                for key in nf_supplied:
                    errors[key] = [
                        "Catalogue formulary items derive snapshots from Medicine master; set is_non_formulary=true for non-formulary medicines."
                    ]
            if errors:
                raise serializers.ValidationError(errors)

        attrs["is_non_formulary"] = is_nf
        attrs["generic_name"] = generic_name
        attrs["brand_name"] = brand_name
        attrs["strength"] = strength
        attrs["dosage_form"] = dosage_form
        attrs["non_formulary_reason"] = reason
        return attrs


class PrescriptionCreateSerializer(serializers.Serializer):
    encounter_id = serializers.UUIDField()
    patient_id = serializers.UUIDField(required=False, allow_null=True)
    department_id = serializers.UUIDField(required=False, allow_null=True)
    clinical_instructions = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    valid_until = serializers.DateField(required=False, allow_null=True)
    items = PrescriptionItemInputSerializer(many=True, required=False, default=list)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        _reject_immutable_fields(self.initial_data, IMMUTABLE_PRESCRIPTION_INPUT_FIELDS)
        return attrs


class PrescriptionUpdateSerializer(serializers.Serializer):
    clinical_instructions = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, trim_whitespace=True
    )
    valid_until = serializers.DateField(required=False, allow_null=True)
    items = PrescriptionItemInputSerializer(many=True, required=False)
    expected_version = serializers.IntegerField(
        min_value=1, required=False, allow_null=True
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        _reject_immutable_fields(self.initial_data, IMMUTABLE_PRESCRIPTION_INPUT_FIELDS)
        if isinstance(self.initial_data, dict):
            forbidden_refs = [
                k
                for k in ("encounter_id", "patient_id", "department_id")
                if k in self.initial_data
            ]
            if forbidden_refs:
                raise serializers.ValidationError(
                    {
                        key: ["Canonical encounter context cannot be reassigned."]
                        for key in forbidden_refs
                    }
                )
        return attrs


class PrescriptionFinalizeSerializer(serializers.Serializer):
    expected_version = serializers.IntegerField(
        min_value=1, required=False, allow_null=True
    )
    non_formulary_reviewed = serializers.BooleanField(required=False, default=False)


class PrescriptionCancelSerializer(serializers.Serializer):
    cancellation_reason = serializers.CharField(
        max_length=1000, allow_blank=False, trim_whitespace=True
    )
    expected_version = serializers.IntegerField(
        min_value=1, required=False, allow_null=True
    )

    def validate_cancellation_reason(self, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise serializers.ValidationError(
                "Cancellation reason must be at least 3 non-whitespace characters."
            )
        return cleaned


class PrescriptionAmendSerializer(serializers.Serializer):
    amendment_reason = serializers.CharField(
        max_length=1000, allow_blank=False, trim_whitespace=True
    )
    expected_version = serializers.IntegerField(
        min_value=1, required=False, allow_null=True
    )

    def validate_amendment_reason(self, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise serializers.ValidationError(
                "Amendment reason must be at least 3 non-whitespace characters."
            )
        return cleaned
