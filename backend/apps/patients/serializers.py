import re

from django.utils import timezone
from rest_framework import serializers

from .models import (
    BloodGroup,
    ConsentStatus,
    Patient,
    PatientConsent,
    PatientEmergencyContact,
    PatientGuardian,
    PatientIdentifier,
    PreferredLanguage,
    ReferralSourceType,
    RegistrationSource,
    SexAtRegistration,
)

PIN_CODE_RE = re.compile(r"^[0-9]{6}$")
PHONE_RE = re.compile(r"^[0-9+\-\s()]{6,20}$")
ABHA_NUMBER_RE = re.compile(r"^(?:\d{14}|\d{2}-\d{4}-\d{4}-\d{4})$")
ABHA_ADDRESS_RE = re.compile(r"^[A-Za-z0-9._-]{4,60}@[A-Za-z0-9.-]{2,30}$")
ALLOWED_COUNTER_SOURCES = (
    (RegistrationSource.COUNTER, RegistrationSource.COUNTER.label),
    (RegistrationSource.RURAL, RegistrationSource.RURAL.label),
)
INITIAL_CONSENT_STATUS_CHOICES = (
    (ConsentStatus.GRANTED, ConsentStatus.GRANTED.label),
    (ConsentStatus.DENIED, ConsentStatus.DENIED.label),
)


def _clean_optional_str(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class GuardianInputSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=160, trim_whitespace=True)
    relationship = serializers.CharField(
        max_length=40, required=False, allow_null=True, allow_blank=True
    )
    phone = serializers.CharField(
        max_length=20, required=False, allow_null=True, allow_blank=True
    )
    email = serializers.EmailField(
        max_length=254, required=False, allow_null=True, allow_blank=True
    )
    address = serializers.CharField(
        required=False, allow_null=True, allow_blank=True
    )
    is_primary = serializers.BooleanField(required=False, default=True)
    is_legal_guardian = serializers.BooleanField(required=False, default=False)

    def validate_full_name(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Guardian full_name cannot be blank.")
        return cleaned

    def validate(self, attrs):
        attrs["relationship"] = _clean_optional_str(attrs.get("relationship"))
        attrs["phone"] = _clean_optional_str(attrs.get("phone"))
        attrs["email"] = _clean_optional_str(attrs.get("email"))
        attrs["address"] = _clean_optional_str(attrs.get("address"))
        if attrs["phone"] and not PHONE_RE.match(attrs["phone"]):
            raise serializers.ValidationError({"phone": "Enter a valid phone number."})
        return attrs


class EmergencyContactInputSerializer(serializers.Serializer):
    contact_name = serializers.CharField(max_length=160, trim_whitespace=True)
    relationship = serializers.CharField(
        max_length=40, required=False, allow_null=True, allow_blank=True
    )
    phone = serializers.CharField(
        max_length=20, required=False, allow_null=True, allow_blank=True
    )
    priority_order = serializers.IntegerField(required=False, default=1, min_value=1, max_value=20)

    def validate_contact_name(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Emergency contact_name cannot be blank.")
        return cleaned

    def validate(self, attrs):
        attrs["relationship"] = _clean_optional_str(attrs.get("relationship"))
        attrs["phone"] = _clean_optional_str(attrs.get("phone"))
        if attrs["phone"] and not PHONE_RE.match(attrs["phone"]):
            raise serializers.ValidationError({"phone": "Enter a valid phone number."})
        return attrs


class ConsentInputSerializer(serializers.Serializer):
    consent_type = serializers.CharField(max_length=50, trim_whitespace=True)
    consent_status = serializers.ChoiceField(choices=INITIAL_CONSENT_STATUS_CHOICES)
    witness_name = serializers.CharField(
        max_length=160, required=False, allow_null=True, allow_blank=True
    )
    valid_until = serializers.DateTimeField(required=False, allow_null=True)
    document_id = serializers.UUIDField(required=False, allow_null=True)

    def validate_consent_type(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("consent_type cannot be blank.")
        return cleaned

    def validate_document_id(self, value):
        if value is not None:
            raise serializers.ValidationError(
                "Consent document attachments are disabled until authorized DocumentFile integration is available."
            )
        return None

    def validate(self, attrs):
        attrs["witness_name"] = _clean_optional_str(attrs.get("witness_name"))
        return attrs


def _validate_identifier_payload(
    *,
    identifier_type: str | None,
    identifier_value: str | None,
    valid_from,
    valid_to,
) -> None:
    if (
        identifier_type == "abha_number"
        and identifier_value is not None
        and not ABHA_NUMBER_RE.match(identifier_value)
    ):
        raise serializers.ValidationError(
            {
                "identifier_value": (
                    "ABHA number must be 14 digits (or formatted XX-XXXX-XXXX-XXXX)."
                )
            }
        )
    if (
        identifier_type == "abha_address"
        and identifier_value is not None
        and not ABHA_ADDRESS_RE.match(identifier_value)
    ):
        raise serializers.ValidationError(
            {"identifier_value": "Enter a valid ABHA address (e.g. name@abdm)."}
        )
    if valid_from is not None and valid_to is not None and valid_to < valid_from:
        raise serializers.ValidationError(
            {"valid_to": "valid_to cannot be earlier than valid_from."}
        )


class IdentifierInputSerializer(serializers.Serializer):
    identifier_type = serializers.CharField(max_length=30, trim_whitespace=True)
    identifier_value = serializers.CharField(max_length=100, trim_whitespace=True)
    issuing_authority = serializers.CharField(
        max_length=100, required=False, allow_null=True, allow_blank=True
    )
    is_verified = serializers.BooleanField(required=False, default=False)
    valid_from = serializers.DateField(required=False, allow_null=True)
    valid_to = serializers.DateField(required=False, allow_null=True)

    def validate_identifier_type(self, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise serializers.ValidationError("identifier_type cannot be blank.")
        return cleaned

    def validate_identifier_value(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("identifier_value cannot be blank.")
        return cleaned

    def validate(self, attrs):
        attrs["issuing_authority"] = _clean_optional_str(attrs.get("issuing_authority"))
        _validate_identifier_payload(
            identifier_type=attrs.get("identifier_type"),
            identifier_value=attrs.get("identifier_value"),
            valid_from=attrs.get("valid_from"),
            valid_to=attrs.get("valid_to"),
        )
        return attrs


class PatientRegistrationRequestSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=100, trim_whitespace=True)
    middle_name = serializers.CharField(
        max_length=100, required=False, allow_null=True, allow_blank=True
    )
    last_name = serializers.CharField(
        max_length=100, required=False, allow_null=True, allow_blank=True
    )
    date_of_birth = serializers.DateField(required=False, allow_null=True)
    approximate_age = serializers.IntegerField(
        required=False, allow_null=True, min_value=0, max_value=130
    )
    sex = serializers.ChoiceField(
        choices=SexAtRegistration.choices,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    gender_identity = serializers.CharField(
        max_length=40, required=False, allow_null=True, allow_blank=True
    )
    blood_group = serializers.ChoiceField(
        choices=BloodGroup.choices,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    phone = serializers.CharField(
        max_length=20, required=False, allow_null=True, allow_blank=True
    )
    mobile_secondary = serializers.CharField(
        max_length=20, required=False, allow_null=True, allow_blank=True
    )
    email = serializers.EmailField(
        max_length=254, required=False, allow_null=True, allow_blank=True
    )
    preferred_language = serializers.ChoiceField(
        choices=PreferredLanguage.choices,
        required=False,
        default=PreferredLanguage.EN,
    )
    address_line = serializers.CharField(
        max_length=200, required=False, allow_null=True, allow_blank=True
    )
    address_line_2 = serializers.CharField(
        max_length=200, required=False, allow_null=True, allow_blank=True
    )
    village = serializers.CharField(
        max_length=120, required=False, allow_null=True, allow_blank=True
    )
    mandal = serializers.CharField(
        max_length=120, required=False, allow_null=True, allow_blank=True
    )
    district = serializers.CharField(
        max_length=100, required=False, allow_null=True, allow_blank=True
    )
    state = serializers.CharField(
        max_length=100, required=False, allow_null=True, allow_blank=True
    )
    pin_code = serializers.CharField(
        max_length=6, required=False, allow_null=True, allow_blank=True
    )
    registration_source = serializers.ChoiceField(
        choices=ALLOWED_COUNTER_SOURCES,
        required=False,
        default=RegistrationSource.COUNTER,
    )
    is_assisted_registration = serializers.BooleanField(required=False, default=False)
    shared_phone_belongs_to = serializers.CharField(
        max_length=80, required=False, allow_null=True, allow_blank=True
    )
    referral_source_type = serializers.ChoiceField(
        choices=ReferralSourceType.choices,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    referring_party_name = serializers.CharField(
        max_length=160, required=False, allow_null=True, allow_blank=True
    )
    referring_contact = serializers.CharField(
        max_length=20, required=False, allow_null=True, allow_blank=True
    )
    referral_notes = serializers.CharField(
        required=False, allow_null=True, allow_blank=True
    )
    guardian = GuardianInputSerializer(required=False, allow_null=True)
    guardians = GuardianInputSerializer(many=True, required=False)
    emergency_contact = EmergencyContactInputSerializer(required=False, allow_null=True)
    emergency_contacts = EmergencyContactInputSerializer(many=True, required=False)
    consents = ConsentInputSerializer(many=True, required=False, default=list)
    identifiers = IdentifierInputSerializer(many=True, required=False, default=list)

    def validate_first_name(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("first_name is required.")
        return cleaned

    def validate_date_of_birth(self, value):
        if value is not None and value > timezone.localdate():
            raise serializers.ValidationError("date_of_birth cannot be in the future.")
        return value

    def validate_pin_code(self, value: str | None) -> str | None:
        cleaned = _clean_optional_str(value)
        if cleaned is not None and not PIN_CODE_RE.match(cleaned):
            raise serializers.ValidationError("pin_code must be exactly 6 digits.")
        return cleaned

    def validate(self, attrs):
        for key in (
            "middle_name",
            "last_name",
            "sex",
            "gender_identity",
            "blood_group",
            "phone",
            "mobile_secondary",
            "email",
            "address_line",
            "address_line_2",
            "village",
            "mandal",
            "district",
            "state",
            "shared_phone_belongs_to",
            "referral_source_type",
            "referring_party_name",
            "referring_contact",
            "referral_notes",
        ):
            attrs[key] = _clean_optional_str(attrs.get(key))

        if attrs.get("phone") and not PHONE_RE.match(attrs["phone"]):
            raise serializers.ValidationError({"phone": "Enter a valid phone number."})
        if attrs.get("mobile_secondary") and not PHONE_RE.match(attrs["mobile_secondary"]):
            raise serializers.ValidationError(
                {"mobile_secondary": "Enter a valid secondary phone number."}
            )
        if attrs.get("referring_contact") and not PHONE_RE.match(attrs["referring_contact"]):
            raise serializers.ValidationError(
                {"referring_contact": "Enter a valid referring phone number."}
            )
        if attrs.get("email"):
            attrs["email"] = attrs["email"].lower()

        if attrs.get("date_of_birth") is None and attrs.get("approximate_age") is None:
            raise serializers.ValidationError(
                {
                    "date_of_birth": [
                        "Provide date_of_birth or approximate_age for regular registration."
                    ]
                }
            )
        return attrs


class GuardianOutputSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(source="guardian_name")
    phone = serializers.CharField(source="mobile", allow_null=True)

    class Meta:
        model = PatientGuardian
        fields = [
            "id",
            "full_name",
            "relationship",
            "phone",
            "email",
            "address",
            "is_primary",
            "is_legal_guardian",
            "is_active",
        ]


class EmergencyContactOutputSerializer(serializers.ModelSerializer):
    class Meta:
        model = PatientEmergencyContact
        fields = [
            "id",
            "contact_name",
            "relationship",
            "phone",
            "priority_order",
            "is_active",
        ]


class ConsentOutputSerializer(serializers.ModelSerializer):
    class Meta:
        model = PatientConsent
        fields = [
            "id",
            "consent_type",
            "consent_status",
            "captured_at",
            "captured_by_id",
            "witness_name",
            "document_id",
            "valid_until",
            "withdrawn_at",
            "withdrawal_reason",
        ]


class IdentifierOutputSerializer(serializers.ModelSerializer):
    class Meta:
        model = PatientIdentifier
        fields = [
            "id",
            "identifier_type",
            "identifier_value",
            "issuing_authority",
            "is_verified",
            "verification_source",
            "verified_by_id",
            "verified_at",
            "valid_from",
            "valid_to",
            "is_active",
            "created_at",
        ]


class DuplicateCandidateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    uhid = serializers.CharField()
    full_name = serializers.CharField()
    date_of_birth = serializers.DateField(allow_null=True)
    approximate_age = serializers.IntegerField(allow_null=True)
    sex = serializers.CharField(allow_null=True)
    phone_masked = serializers.CharField(allow_null=True)
    village = serializers.CharField(allow_null=True)
    district = serializers.CharField(allow_null=True)
    match_score = serializers.IntegerField()
    matched_on = serializers.ListField(child=serializers.CharField())
    advisory_only = serializers.BooleanField(default=True)


class PatientSummarySerializer(serializers.ModelSerializer):
    """Contract-aligned patient directory summary (`GET /api/v1/patients/` — zero clinical notes)."""

    approximate_age = serializers.IntegerField(source="age_years_estimate", allow_null=True)
    sex = serializers.CharField(source="sex_at_registration", allow_null=True)
    phone = serializers.CharField(source="mobile_primary", allow_null=True)
    village = serializers.CharField(source="village_or_locality", allow_null=True)
    full_name = serializers.CharField(read_only=True)

    class Meta:
        model = Patient
        fields = [
            "id",
            "uhid",
            "patient_type",
            "first_name",
            "last_name",
            "full_name",
            "date_of_birth",
            "approximate_age",
            "sex",
            "phone",
            "email",
            "village",
            "district",
            "identity_status",
            "merged_into_patient_id",
            "registered_at",
        ]


IMMUTABLE_PATIENT_PATCH_FIELDS = frozenset(
    {
        "id",
        "uhid",
        "patient_type",
        "hospital",
        "hospital_id",
        "identity_status",
        "merged_into_patient",
        "merged_into_patient_id",
        "registered_at",
        "registration_source",
        "created_at",
        "updated_at",
        "created_by_id",
        "updated_by_id",
        "identifiers",
        "consents",
        "portal_user",
        "portal_user_id",
    }
)


class PatientPatchRequestSerializer(serializers.Serializer):
    """Permitted demographics and contacts update allow-list (`PATCH /api/v1/patients/{id}/`)."""

    first_name = serializers.CharField(max_length=100, trim_whitespace=True, required=False)
    middle_name = serializers.CharField(
        max_length=100, required=False, allow_null=True, allow_blank=True
    )
    last_name = serializers.CharField(
        max_length=100, required=False, allow_null=True, allow_blank=True
    )
    date_of_birth = serializers.DateField(required=False, allow_null=True)
    approximate_age = serializers.IntegerField(
        required=False, allow_null=True, min_value=0, max_value=130
    )
    sex = serializers.ChoiceField(
        choices=SexAtRegistration.choices,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    gender_identity = serializers.CharField(
        max_length=40, required=False, allow_null=True, allow_blank=True
    )
    blood_group = serializers.ChoiceField(
        choices=BloodGroup.choices,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    phone = serializers.CharField(
        max_length=20, required=False, allow_null=True, allow_blank=True
    )
    mobile_secondary = serializers.CharField(
        max_length=20, required=False, allow_null=True, allow_blank=True
    )
    email = serializers.EmailField(
        max_length=254, required=False, allow_null=True, allow_blank=True
    )
    preferred_language = serializers.ChoiceField(
        choices=PreferredLanguage.choices, required=False
    )
    address_line = serializers.CharField(
        max_length=200, required=False, allow_null=True, allow_blank=True
    )
    address_line_2 = serializers.CharField(
        max_length=200, required=False, allow_null=True, allow_blank=True
    )
    village = serializers.CharField(
        max_length=120, required=False, allow_null=True, allow_blank=True
    )
    mandal = serializers.CharField(
        max_length=120, required=False, allow_null=True, allow_blank=True
    )
    district = serializers.CharField(
        max_length=100, required=False, allow_null=True, allow_blank=True
    )
    state = serializers.CharField(
        max_length=100, required=False, allow_null=True, allow_blank=True
    )
    pin_code = serializers.CharField(
        max_length=6, required=False, allow_null=True, allow_blank=True
    )
    is_assisted_registration = serializers.BooleanField(required=False)
    shared_phone_belongs_to = serializers.CharField(
        max_length=80, required=False, allow_null=True, allow_blank=True
    )
    referral_source_type = serializers.ChoiceField(
        choices=ReferralSourceType.choices,
        required=False,
        allow_null=True,
        allow_blank=True,
    )
    referring_party_name = serializers.CharField(
        max_length=160, required=False, allow_null=True, allow_blank=True
    )
    referring_contact = serializers.CharField(
        max_length=20, required=False, allow_null=True, allow_blank=True
    )
    referral_notes = serializers.CharField(
        required=False, allow_null=True, allow_blank=True
    )
    guardian = GuardianInputSerializer(required=False, allow_null=True)
    emergency_contact = EmergencyContactInputSerializer(required=False, allow_null=True)

    def validate_first_name(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("first_name cannot be blank.")
        return cleaned

    def validate_date_of_birth(self, value):
        if value is not None and value > timezone.localdate():
            raise serializers.ValidationError("date_of_birth cannot be in the future.")
        return value

    def validate_pin_code(self, value: str | None) -> str | None:
        cleaned = _clean_optional_str(value)
        if cleaned is not None and not PIN_CODE_RE.match(cleaned):
            raise serializers.ValidationError("pin_code must be exactly 6 digits.")
        return cleaned

    def validate(self, attrs):
        if isinstance(self.initial_data, dict):
            immutable_hits = {
                key: ["This field is immutable and cannot be updated."]
                for key in self.initial_data
                if key in IMMUTABLE_PATIENT_PATCH_FIELDS
            }
            if immutable_hits:
                raise serializers.ValidationError(immutable_hits)
            unknown_hits = {
                key: ["Unsupported field for patient update."]
                for key in self.initial_data
                if key not in self.fields
            }
            if unknown_hits:
                raise serializers.ValidationError(unknown_hits)

        optional_str_keys = (
            "middle_name",
            "last_name",
            "sex",
            "gender_identity",
            "blood_group",
            "phone",
            "mobile_secondary",
            "email",
            "address_line",
            "address_line_2",
            "village",
            "mandal",
            "district",
            "state",
            "shared_phone_belongs_to",
            "referral_source_type",
            "referring_party_name",
            "referring_contact",
            "referral_notes",
        )
        for key in optional_str_keys:
            if key in attrs:
                attrs[key] = _clean_optional_str(attrs.get(key))

        if attrs.get("phone") and not PHONE_RE.match(attrs["phone"]):
            raise serializers.ValidationError({"phone": "Enter a valid phone number."})
        if attrs.get("mobile_secondary") and not PHONE_RE.match(attrs["mobile_secondary"]):
            raise serializers.ValidationError(
                {"mobile_secondary": "Enter a valid secondary phone number."}
            )
        if attrs.get("referring_contact") and not PHONE_RE.match(attrs["referring_contact"]):
            raise serializers.ValidationError(
                {"referring_contact": "Enter a valid referring phone number."}
            )
        if attrs.get("email"):
            attrs["email"] = attrs["email"].lower()

        if not attrs:
            raise serializers.ValidationError("Provide at least one permitted field to update.")
        return attrs


class PatientDetailSerializer(serializers.ModelSerializer):
    hospital_name = serializers.CharField(source="hospital.hospital_name", read_only=True)
    portal_account_linked = serializers.SerializerMethodField()
    approximate_age = serializers.IntegerField(source="age_years_estimate", allow_null=True)
    sex = serializers.CharField(source="sex_at_registration", allow_null=True)
    phone = serializers.CharField(source="mobile_primary", allow_null=True)
    address_line = serializers.CharField(source="address_line_1", allow_null=True)
    village = serializers.CharField(source="village_or_locality", allow_null=True)
    mandal = serializers.CharField(source="mandal_or_taluk", allow_null=True)
    full_name = serializers.CharField(read_only=True)
    guardians = GuardianOutputSerializer(many=True, read_only=True)
    emergency_contacts = EmergencyContactOutputSerializer(many=True, read_only=True)
    consents = ConsentOutputSerializer(many=True, read_only=True)
    identifiers = IdentifierOutputSerializer(many=True, read_only=True)

    def get_portal_account_linked(self, obj):
        """Expose only the canonical Patient link, never the IAM account ID."""
        return obj.portal_user_id is not None

    class Meta:
        model = Patient
        fields = [
            "id",
            "hospital_name",
            "uhid",
            "patient_type",
            "first_name",
            "middle_name",
            "last_name",
            "full_name",
            "date_of_birth",
            "approximate_age",
            "sex",
            "gender_identity",
            "blood_group",
            "phone",
            "mobile_secondary",
            "email",
            "preferred_language",
            "address_line",
            "address_line_2",
            "village",
            "mandal",
            "district",
            "state",
            "pin_code",
            "identity_status",
            "portal_account_linked",
            "merged_into_patient_id",
            "registration_source",
            "is_assisted_registration",
            "shared_phone_belongs_to",
            "referral_source_type",
            "referring_party_name",
            "referring_contact",
            "referral_notes",
            "registered_at",
            "guardians",
            "emergency_contacts",
            "consents",
            "identifiers",
        ]


class GuardianPatchSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=160, trim_whitespace=True, required=False)
    relationship = serializers.CharField(
        max_length=40, required=False, allow_null=True, allow_blank=True
    )
    phone = serializers.CharField(
        max_length=20, required=False, allow_null=True, allow_blank=True
    )
    email = serializers.EmailField(
        max_length=254, required=False, allow_null=True, allow_blank=True
    )
    address = serializers.CharField(
        required=False, allow_null=True, allow_blank=True
    )
    is_primary = serializers.BooleanField(required=False)
    is_legal_guardian = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)

    def validate_full_name(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Guardian full_name cannot be blank.")
        return cleaned

    def validate(self, attrs):
        for key in ("relationship", "phone", "email", "address"):
            if key in attrs:
                attrs[key] = _clean_optional_str(attrs.get(key))
        if attrs.get("phone") and not PHONE_RE.match(attrs["phone"]):
            raise serializers.ValidationError({"phone": "Enter a valid phone number."})
        if not attrs:
            raise serializers.ValidationError("Provide at least one guardian field to update.")
        return attrs


class EmergencyContactPatchSerializer(serializers.Serializer):
    contact_name = serializers.CharField(max_length=160, trim_whitespace=True, required=False)
    relationship = serializers.CharField(
        max_length=40, required=False, allow_null=True, allow_blank=True
    )
    phone = serializers.CharField(
        max_length=20, required=False, allow_null=True, allow_blank=True
    )
    priority_order = serializers.IntegerField(required=False, min_value=1, max_value=20)
    is_active = serializers.BooleanField(required=False)

    def validate_contact_name(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Emergency contact_name cannot be blank.")
        return cleaned

    def validate(self, attrs):
        for key in ("relationship", "phone"):
            if key in attrs:
                attrs[key] = _clean_optional_str(attrs.get(key))
        if attrs.get("phone") and not PHONE_RE.match(attrs["phone"]):
            raise serializers.ValidationError({"phone": "Enter a valid phone number."})
        if not attrs:
            raise serializers.ValidationError(
                "Provide at least one emergency contact field to update."
            )
        return attrs


class IdentifierPatchSerializer(serializers.Serializer):
    issuing_authority = serializers.CharField(
        max_length=100, required=False, allow_null=True, allow_blank=True
    )
    is_verified = serializers.BooleanField(required=False)
    valid_from = serializers.DateField(required=False, allow_null=True)
    valid_to = serializers.DateField(required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if "issuing_authority" in attrs:
            attrs["issuing_authority"] = _clean_optional_str(attrs.get("issuing_authority"))
        if (
            attrs.get("valid_from") is not None
            and attrs.get("valid_to") is not None
            and attrs["valid_to"] < attrs["valid_from"]
        ):
            raise serializers.ValidationError(
                {"valid_to": "valid_to cannot be earlier than valid_from."}
            )
        if not attrs:
            raise serializers.ValidationError("Provide at least one identifier field to update.")
        return attrs


class ConsentWithdrawSerializer(serializers.Serializer):
    withdrawal_reason = serializers.CharField(max_length=500, trim_whitespace=True)

    def validate_withdrawal_reason(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("withdrawal_reason is required.")
        return cleaned
