from decimal import Decimal

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import (
    Department,
    DocumentNumberSequence,
    HospitalProfile,
    ServiceCatalog,
    Specialization,
    Tariff,
)


def _reject_unexpected_keys(attrs: dict, *, initial_data, allow_list: set[str]):
    if isinstance(initial_data, dict):
        disallowed = set(initial_data.keys()) - allow_list
        if disallowed:
            errors = {}
            for key in sorted(disallowed):
                if key == "current_value":
                    errors[key] = (
                        "Sequence counter decrement, rollback, or manual modification is blocked."
                    )
                else:
                    errors[key] = f"Field '{key}' is immutable or not permitted on PATCH."
            raise serializers.ValidationError(errors)
    return attrs


class HospitalProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = HospitalProfile
        fields = (
            "id",
            "hospital_code",
            "hospital_name",
            "registration_number",
            "address_line",
            "district",
            "state",
            "pin_code",
            "contact_number",
            "emergency_number",
            "email",
            "website",
            "tax_registration",
            "timezone_name",
        )
        read_only_fields = fields


class HospitalProfilePatchSerializer(serializers.Serializer):
    PATCH_ALLOW_LIST = {
        "hospital_name",
        "registration_number",
        "address_line",
        "district",
        "state",
        "pin_code",
        "contact_number",
        "emergency_number",
        "email",
        "website",
        "tax_registration",
        "timezone_name",
    }
    hospital_name = serializers.CharField(max_length=200, required=False)
    registration_number = serializers.CharField(max_length=100, required=False, allow_blank=True)
    address_line = serializers.CharField(required=False, allow_blank=True)
    district = serializers.CharField(max_length=100, required=False, allow_blank=True)
    state = serializers.CharField(max_length=100, required=False, allow_blank=True)
    pin_code = serializers.CharField(max_length=12, required=False, allow_blank=True)
    contact_number = serializers.CharField(max_length=20, required=False, allow_blank=True)
    emergency_number = serializers.CharField(max_length=20, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    website = serializers.URLField(required=False, allow_blank=True)
    tax_registration = serializers.CharField(max_length=80, required=False, allow_blank=True)
    timezone_name = serializers.CharField(max_length=64, required=False)

    def validate_timezone_name(self, value):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise serializers.ValidationError("Use a valid IANA timezone.") from None
        return value

    def validate(self, attrs):
        _reject_unexpected_keys(
            attrs,
            initial_data=self.initial_data,
            allow_list=self.PATCH_ALLOW_LIST,
        )
        if not attrs:
            raise serializers.ValidationError("At least one permitted profile field is required.")
        for key, value in attrs.items():
            if isinstance(value, str):
                attrs[key] = value.strip()
        if "hospital_name" in attrs and not attrs["hospital_name"]:
            raise serializers.ValidationError({"hospital_name": "This field may not be blank."})
        return attrs


class SpecializationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Specialization
        fields = ["id", "code", "name", "is_active"]


class SpecializationCreateSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=30)
    name = serializers.CharField(max_length=120)
    is_active = serializers.BooleanField(required=False, default=True)

    def validate_code(self, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise serializers.ValidationError("code must be non-empty.")
        return cleaned

    def validate_name(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("name must be non-empty.")
        return cleaned


class SpecializationPatchSerializer(serializers.Serializer):
    PATCH_ALLOW_LIST = {"name", "is_active"}
    name = serializers.CharField(max_length=120, required=False)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        _reject_unexpected_keys(attrs, initial_data=self.initial_data, allow_list=self.PATCH_ALLOW_LIST)
        if not attrs:
            raise serializers.ValidationError("At least one permitted specialization field is required.")
        if "name" in attrs:
            attrs["name"] = attrs["name"].strip()
            if not attrs["name"]:
                raise serializers.ValidationError({"name": "name must be non-empty."})
        return attrs


class DepartmentSerializer(serializers.ModelSerializer):
    specializations = serializers.SerializerMethodField()

    class Meta:
        model = Department
        fields = [
            "id",
            "code",
            "name",
            "is_clinical",
            "allows_appointments",
            "specializations",
            "is_active",
        ]

    def get_specializations(self, obj: Department) -> list[dict]:
        links = getattr(obj, "prefetched_specializations", None)
        if links is None:
            links = obj.department_specializations.select_related("specialization").all()
        return [
            {
                "id": str(link.specialization.id),
                "code": link.specialization.code,
                "name": link.specialization.name,
                "is_active": link.specialization.is_active,
            }
            for link in links
        ]


class DepartmentCreateSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=30)
    name = serializers.CharField(max_length=120)
    is_clinical = serializers.BooleanField(required=False, default=True)
    allows_appointments = serializers.BooleanField(required=False, default=True)
    specialization_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, default=list
    )
    is_active = serializers.BooleanField(required=False, default=True)

    def validate_code(self, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise serializers.ValidationError("code must be non-empty.")
        return cleaned

    def validate_name(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("name must be non-empty.")
        return cleaned


class DepartmentPatchSerializer(serializers.Serializer):
    PATCH_ALLOW_LIST = {
        "name",
        "is_clinical",
        "allows_appointments",
        "specialization_ids",
        "is_active",
    }

    name = serializers.CharField(max_length=120, required=False)
    is_clinical = serializers.BooleanField(required=False)
    allows_appointments = serializers.BooleanField(required=False)
    specialization_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False
    )
    is_active = serializers.BooleanField(required=False)

    def validate_name(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("name must be non-empty.")
        return cleaned

    def validate(self, attrs):
        return _reject_unexpected_keys(
            attrs,
            initial_data=getattr(self, "initial_data", None),
            allow_list=self.PATCH_ALLOW_LIST,
        )


class ServiceCatalogSerializer(serializers.ModelSerializer):
    department_id = serializers.UUIDField(allow_null=True, read_only=True)
    department_name = serializers.CharField(
        source="department.name", allow_null=True, default=None, read_only=True
    )
    department_ids = serializers.SerializerMethodField()
    department_names = serializers.SerializerMethodField()

    class Meta:
        model = ServiceCatalog
        fields = [
            "id",
            "service_code",
            "name",
            "service_category",
            "department_id",
            "department_name",
            "department_ids",
            "department_names",
            "tax_code",
            "is_active",
        ]

    @extend_schema_field(serializers.ListField(child=serializers.UUIDField()))
    def get_department_ids(self, obj):
        return [str(item.id) for item in obj.departments.all()]

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_department_names(self, obj):
        return [item.name for item in obj.departments.all()]


class ServiceCatalogCreateSerializer(serializers.Serializer):
    service_code = serializers.CharField(max_length=60)
    name = serializers.CharField(max_length=200)
    service_category = serializers.CharField(max_length=40)
    department_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    department_ids = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)
    tax_code = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    is_active = serializers.BooleanField(required=False, default=True)

    def validate_service_code(self, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise serializers.ValidationError("service_code must be non-empty.")
        return cleaned

    def validate_name(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("name must be non-empty.")
        return cleaned

    def validate_service_category(self, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise serializers.ValidationError("service_category must be non-empty.")
        return cleaned


class ServiceCatalogPatchSerializer(serializers.Serializer):
    PATCH_ALLOW_LIST = {
        "name",
        "service_category",
        "department_id",
        "department_ids",
        "tax_code",
        "is_active",
    }

    name = serializers.CharField(max_length=200, required=False)
    service_category = serializers.CharField(max_length=40, required=False)
    department_id = serializers.UUIDField(required=False, allow_null=True)
    department_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    tax_code = serializers.CharField(max_length=40, required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        return _reject_unexpected_keys(
            attrs,
            initial_data=getattr(self, "initial_data", None),
            allow_list=self.PATCH_ALLOW_LIST,
        )


class TariffSerializer(serializers.ModelSerializer):
    service_id = serializers.UUIDField(read_only=True)
    service_code = serializers.CharField(source="service.service_code", read_only=True)
    service_name = serializers.CharField(source="service.name", read_only=True)
    currency = serializers.SerializerMethodField()

    class Meta:
        model = Tariff
        fields = [
            "id",
            "service_id",
            "service_code",
            "service_name",
            "payer_category",
            "unit_price",
            "currency",
            "effective_from",
            "effective_to",
            "is_active",
        ]

    def get_currency(self, obj: Tariff) -> str:
        return "INR"


class TariffResolveSerializer(serializers.Serializer):
    tariff_id = serializers.UUIDField(source="id")
    service_id = serializers.UUIDField()
    service_code = serializers.CharField(source="service.service_code")
    payer_category = serializers.CharField()
    unit_price = serializers.DecimalField(max_digits=14, decimal_places=2)
    currency = serializers.SerializerMethodField()
    effective_from = serializers.DateTimeField()
    effective_to = serializers.DateTimeField(allow_null=True)

    def get_currency(self, obj: Tariff) -> str:
        return "INR"


class TariffCreateSerializer(serializers.Serializer):
    service_id = serializers.UUIDField()
    payer_category = serializers.CharField(max_length=40)
    unit_price = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00")
    )
    effective_from = serializers.DateTimeField()
    effective_to = serializers.DateTimeField(required=False, allow_null=True, default=None)
    is_active = serializers.BooleanField(required=False, default=True)

    def validate_payer_category(self, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise serializers.ValidationError("payer_category must be non-empty.")
        return cleaned


class TariffPatchSerializer(serializers.Serializer):
    PATCH_ALLOW_LIST = {"unit_price", "effective_from", "effective_to", "is_active"}

    unit_price = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
    )
    effective_from = serializers.DateTimeField(required=False)
    effective_to = serializers.DateTimeField(required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        return _reject_unexpected_keys(
            attrs,
            initial_data=getattr(self, "initial_data", None),
            allow_list=self.PATCH_ALLOW_LIST,
        )


class TariffRevisionCreateSerializer(serializers.Serializer):
    """Schedule a replacement rate without rewriting the rate used by past charges."""

    unit_price = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00")
    )
    effective_from = serializers.DateTimeField()
    effective_to = serializers.DateTimeField(required=False, allow_null=True, default=None)
    is_active = serializers.BooleanField(required=False, default=True)

    def validate(self, attrs):
        effective_to = attrs.get("effective_to")
        if effective_to is not None and effective_to <= attrs["effective_from"]:
            raise serializers.ValidationError(
                {"effective_to": "effective_to must be later than effective_from."}
            )
        return attrs


class DocumentNumberSequenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = DocumentNumberSequence
        fields = [
            "id",
            "document_type",
            "prefix",
            "financial_year",
            "current_value",
            "padding_length",
        ]


class DocumentNumberSequenceCreateSerializer(serializers.Serializer):
    document_type = serializers.CharField(max_length=40)
    prefix = serializers.CharField(max_length=20)
    financial_year = serializers.CharField(
        max_length=16, required=False, allow_blank=True, default=""
    )
    current_value = serializers.IntegerField(min_value=0, required=False, default=0)
    padding_length = serializers.IntegerField(
        min_value=4, max_value=10, required=False, default=6
    )

    def validate_prefix(self, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise serializers.ValidationError("prefix must be non-empty.")
        return cleaned


class DocumentNumberSequencePatchSerializer(serializers.Serializer):
    PATCH_ALLOW_LIST = {"prefix", "padding_length"}

    prefix = serializers.CharField(max_length=20, required=False)
    padding_length = serializers.IntegerField(min_value=4, max_value=10, required=False)

    def validate_prefix(self, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise serializers.ValidationError("prefix must be non-empty.")
        return cleaned

    def validate(self, attrs):
        return _reject_unexpected_keys(
            attrs,
            initial_data=getattr(self, "initial_data", None),
            allow_list=self.PATCH_ALLOW_LIST,
        )
