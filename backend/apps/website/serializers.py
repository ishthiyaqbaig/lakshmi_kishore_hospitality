import re

from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.appointments.models import DoctorProfile, DoctorSchedule
from apps.patients.models import PreferredLanguage

from .models import (
    EnquiryStatus,
    EnquiryType,
    PublicAppointmentRequest,
    PublicAppointmentRequestStatus,
    PublicEnquiry,
    WebsiteContentStatus,
    WebsitePage,
    WebsitePageType,
    WebsiteServiceHighlight,
    WebsiteSettings,
)

MOBILE_REGEX = re.compile(r"^\+?[0-9]{10,15}$")


def _clean_mobile(value: str) -> str:
    cleaned = re.sub(r"[\s-]+", "", (value or "").strip())
    if not MOBILE_REGEX.fullmatch(cleaned):
        raise serializers.ValidationError(
            "Enter a valid 10 to 15 digit mobile number."
        )
    return cleaned


class PublicHospitalContactSerializer(serializers.Serializer):
    hospital_code = serializers.CharField()
    hospital_name = serializers.CharField()
    registration_number = serializers.CharField()
    address_line = serializers.CharField()
    district = serializers.CharField()
    state = serializers.CharField()
    pin_code = serializers.CharField()
    contact_number = serializers.CharField()
    emergency_number = serializers.CharField()
    email = serializers.EmailField(allow_blank=True)
    website = serializers.URLField(allow_blank=True)
    timezone_name = serializers.CharField()


class PublicWebsiteSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebsiteSettings
        fields = [
            "hero_primary_cta_label_en",
            "hero_primary_cta_label_te",
            "hero_secondary_cta_label_en",
            "hero_secondary_cta_label_te",
            "consultation_hours_en",
            "consultation_hours_te",
            "directions_note_en",
            "directions_note_te",
            "directions_url",
            "emergency_banner_en",
            "emergency_banner_te",
            "copyright_text",
            "public_enquiries_enabled",
            "public_appointment_requests_enabled",
            "published_at",
        ]


class PublicWebsitePageSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = WebsitePage
        fields = [
            "translations",
            "slug",
            "page_type",
            "title_en",
            "title_te",
            "summary_en",
            "summary_te",
            "show_in_nav",
            "display_order",
            "published_at",
        ]


class PublicWebsitePageSerializer(serializers.ModelSerializer):
    hero_image_url = serializers.SerializerMethodField()

    def get_hero_image_url(self, obj):
        if obj.hero_image_id and obj.hero_image.published and obj.hero_image.hospital_id == obj.hospital_id:
            return f"/api/v1/website/public/media/{obj.hero_image_id}/"
        return None
    class Meta:
        model = WebsitePage
        fields = [
            "translations",
            "id",
            "slug",
            "hero_image_url",
            "page_type",
            "title_en",
            "title_te",
            "summary_en",
            "summary_te",
            "hero_badge_en",
            "hero_badge_te",
            "hero_title_en",
            "hero_title_te",
            "hero_subtitle_en",
            "hero_subtitle_te",
            "body_sections",
            "meta_title",
            "meta_description",
            "show_in_nav",
            "display_order",
            "version",
            "published_at",
        ]


class PublicServiceHighlightSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()

    def get_image_url(self, obj):
        if obj.image_id and obj.image.published and obj.image.hospital_id == obj.hospital_id:
            return f"/api/v1/website/public/media/{obj.image_id}/"
        return None
    department_code = serializers.CharField(
        source="department.code", read_only=True, allow_null=True
    )
    department_name = serializers.CharField(
        source="department.name", read_only=True, allow_null=True
    )
    service_code = serializers.CharField(
        source="service.service_code", read_only=True, allow_null=True
    )
    service_category = serializers.CharField(
        source="service.service_category", read_only=True, allow_null=True
    )

    class Meta:
        model = WebsiteServiceHighlight
        fields = [
            "translations",
            "id",
            "slug",
            "image_url",
            "title_en",
            "title_te",
            "description_en",
            "description_te",
            "category_label",
            "icon_key",
            "is_featured",
            "display_order",
            "department_code",
            "department_name",
            "service_code",
            "service_category",
            "published_at",
        ]


class PublicDoctorScheduleSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True)

    class Meta:
        model = DoctorSchedule
        fields = [
            "weekday",
            "start_time",
            "end_time",
            "slot_duration_minutes",
            "department_name",
        ]


class PublicDoctorSerializer(serializers.ModelSerializer):
    display_name = serializers.SerializerMethodField()

    def get_display_name(self, obj):
        from .models import WebsitePresentation
        row = WebsitePresentation.objects.filter(hospital=obj.department.hospital, kind="doctor",
            key=str(obj.id), archived=False).first()
        return (row.published or {}).get("display_name", "") if row else ""
    department_id = serializers.UUIDField(source="department.id", read_only=True)
    department_code = serializers.CharField(source="department.code", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    specialization_name = serializers.CharField(
        source="specialization.name", read_only=True, allow_null=True
    )
    schedules = serializers.SerializerMethodField()

    class Meta:
        model = DoctorProfile
        fields = [
            "id",
            "display_name",
            "department_id",
            "department_code",
            "department_name",
            "specialization_name",
            "consultation_duration_minutes",
            "schedules",
        ]

    @extend_schema_field(PublicDoctorScheduleSerializer(many=True))
    def get_schedules(self, obj: DoctorProfile):
        from .models import WebsitePresentation
        row = WebsitePresentation.objects.filter(hospital=obj.department.hospital, kind="doctor",
            key=str(obj.id), archived=False).first()
        if not row or not (row.published or {}).get("show_schedule"):
            return []
        active_scheds = [s for s in obj.schedules.all() if s.is_active]
        return PublicDoctorScheduleSerializer(active_scheds, many=True).data


class PublicDepartmentSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()
    allows_appointments = serializers.BooleanField()


class PublicOverviewSerializer(serializers.Serializer):
    presentation = serializers.DictField()
    hospital = PublicHospitalContactSerializer()
    settings = PublicWebsiteSettingsSerializer(allow_null=True)
    navigation_pages = PublicWebsitePageSummarySerializer(many=True)
    featured_services = PublicServiceHighlightSerializer(many=True)
    clinical_departments = PublicDepartmentSummarySerializer(many=True)
    available_doctors_count = serializers.IntegerField()


class PublicEnquiryCreateSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=160, trim_whitespace=True)
    mobile_number = serializers.CharField(max_length=20, trim_whitespace=True)
    email = serializers.EmailField(required=False, allow_blank=True, default="")
    enquiry_type = serializers.ChoiceField(
        choices=EnquiryType.choices, default=EnquiryType.GENERAL
    )
    department_id = serializers.UUIDField(required=False, allow_null=True)
    subject = serializers.CharField(max_length=200, trim_whitespace=True)
    message = serializers.CharField(max_length=2000, trim_whitespace=True)
    preferred_language = serializers.ChoiceField(
        choices=PreferredLanguage.choices, default=PreferredLanguage.EN
    )

    def validate_full_name(self, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise serializers.ValidationError("Full name is required.")
        return clean

    def validate_mobile_number(self, value: str) -> str:
        return _clean_mobile(value)

    def validate_subject(self, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise serializers.ValidationError("Enquiry subject is required.")
        return clean

    def validate_message(self, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise serializers.ValidationError("Enquiry message is required.")
        return clean


class PublicEnquiryReceiptSerializer(serializers.ModelSerializer):
    class Meta:
        model = PublicEnquiry
        fields = [
            "id",
            "enquiry_number",
            "enquiry_type",
            "preferred_language",
            "status",
            "created_at",
        ]


class PublicAppointmentRequestCreateSerializer(serializers.Serializer):
    requester_name = serializers.CharField(max_length=160, trim_whitespace=True)
    mobile_number = serializers.CharField(max_length=20, trim_whitespace=True)
    email = serializers.EmailField(required=False, allow_blank=True, default="")
    preferred_language = serializers.ChoiceField(
        choices=PreferredLanguage.choices, default=PreferredLanguage.EN
    )
    department_id = serializers.UUIDField()
    doctor_id = serializers.UUIDField(required=False, allow_null=True)
    preferred_date = serializers.DateField()
    preferred_slot_note = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    visit_reason = serializers.CharField(max_length=300, trim_whitespace=True)
    consent_to_contact = serializers.BooleanField()

    def validate_requester_name(self, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise serializers.ValidationError("Requester name is required.")
        return clean

    def validate_mobile_number(self, value: str) -> str:
        return _clean_mobile(value)

    def validate_visit_reason(self, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise serializers.ValidationError("Visit reason is required.")
        return clean

    def validate_preferred_date(self, value):
        if value < timezone.localdate():
            raise serializers.ValidationError(
                "Preferred appointment date cannot be in the past."
            )
        return value

    def validate_consent_to_contact(self, value: bool) -> bool:
        if not value:
            raise serializers.ValidationError(
                "Explicit consent to contact is required before submitting an appointment request."
            )
        return value


class PublicAppointmentRequestReceiptSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True)
    doctor_name = serializers.SerializerMethodField()

    class Meta:
        model = PublicAppointmentRequest
        fields = [
            "id",
            "request_number",
            "department",
            "department_name",
            "doctor",
            "doctor_name",
            "preferred_date",
            "preferred_slot_note",
            "status",
            "requested_at",
        ]

    @extend_schema_field(str)
    def get_doctor_name(self, obj: PublicAppointmentRequest) -> str | None:
        return obj.doctor.display_name if obj.doctor_id else None


class AdminDraftRepresentation:
    """Show pending edits to authorized editors only."""

    def to_representation(self, instance):
        result = super().to_representation(instance)
        changes = instance.draft_changes
        for key, value in changes.items():
            output_key = {"department_id": "department", "service_id": "service"}.get(key, key)
            if output_key in result:
                result[output_key] = value
        result["has_draft_changes"] = bool(changes)
        return result


def validate_localized_copy(value, *, service=False):
    allowed = {"title_en", "description_en", "category_label"} if service else {
        "title_en", "summary_en", "hero_badge_en", "hero_title_en", "hero_subtitle_en",
        "body_sections", "meta_title", "meta_description"}
    if not isinstance(value, dict) or set(value) - {"te", "hi", "ur"}:
        raise serializers.ValidationError("Use Telugu, Hindi or Urdu translations.")
    for copy in value.values():
        if not isinstance(copy, dict) or set(copy) - allowed:
            raise serializers.ValidationError("Unsupported translated fields.")
        for key, text in copy.items():
            if key == "body_sections":
                if not isinstance(text, list) or len(text) > 50 or any(not isinstance(x, dict) for x in text):
                    raise serializers.ValidationError("Invalid translated sections.")
                validate_plain_sections(text)
            elif not isinstance(text, str) or len(text) > 12000 or "<" in text or ">" in text:
                raise serializers.ValidationError("Translations must contain plain text.")
    return value


class PageTranslations(serializers.JSONField):
    def to_internal_value(self, data):
        return validate_localized_copy(super().to_internal_value(data))


class ServiceTranslations(serializers.JSONField):
    def to_internal_value(self, data):
        return validate_localized_copy(super().to_internal_value(data), service=True)


class WebsitePageSerializer(AdminDraftRepresentation, serializers.ModelSerializer):
    hero_image_id = serializers.UUIDField(read_only=True, allow_null=True)
    published_by_username = serializers.CharField(
        source="published_by.username", read_only=True, allow_null=True
    )

    class Meta:
        model = WebsitePage
        fields = [
            "translations",
            "id",
            "hospital",
            "slug",
            "hero_image_id",
            "page_type",
            "title_en",
            "title_te",
            "summary_en",
            "summary_te",
            "hero_badge_en",
            "hero_badge_te",
            "hero_title_en",
            "hero_title_te",
            "hero_subtitle_en",
            "hero_subtitle_te",
            "body_sections",
            "meta_title",
            "meta_description",
            "status",
            "is_system_page",
            "show_in_nav",
            "display_order",
            "version",
            "published_at",
            "published_by",
            "published_by_username",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]


def validate_plain_sections(sections):
    for section in sections:
        if set(section) - {"heading", "body"}:
            raise serializers.ValidationError("Sections support heading and body only.")
        for value in section.values():
            if not isinstance(value, str) or len(value) > 12000 or "<" in value or ">" in value:
                raise serializers.ValidationError("Sections must contain plain text.")
    return sections


class WebsitePageCreateSerializer(serializers.Serializer):
    translations = PageTranslations(required=False)
    hero_image_id = serializers.UUIDField(required=False, allow_null=True)
    def validate_slug(self, value):
        if value.lower() in {"login", "admin", "public", "portal", "api", "staff-login"}:
            raise serializers.ValidationError("This slug is reserved.")
        return value.lower()

    def validate_body_sections(self, value):
        return validate_plain_sections(value)

    slug = serializers.SlugField(max_length=80)
    page_type = serializers.ChoiceField(
        choices=WebsitePageType.choices, default=WebsitePageType.CUSTOM
    )
    title_en = serializers.CharField(max_length=200, trim_whitespace=True)
    title_te = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    summary_en = serializers.CharField(required=False, allow_blank=True, default="")
    summary_te = serializers.CharField(required=False, allow_blank=True, default="")
    hero_badge_en = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    hero_badge_te = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    hero_title_en = serializers.CharField(max_length=220, required=False, allow_blank=True, default="")
    hero_title_te = serializers.CharField(max_length=220, required=False, allow_blank=True, default="")
    hero_subtitle_en = serializers.CharField(required=False, allow_blank=True, default="")
    hero_subtitle_te = serializers.CharField(required=False, allow_blank=True, default="")
    body_sections = serializers.ListField(
        child=serializers.DictField(), required=False, default=list
    )
    meta_title = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    meta_description = serializers.CharField(max_length=320, required=False, allow_blank=True, default="")
    show_in_nav = serializers.BooleanField(default=True)
    display_order = serializers.IntegerField(min_value=0, max_value=999, default=10)


class WebsitePageUpdateSerializer(serializers.Serializer):
    translations = PageTranslations(required=False)
    hero_image_id = serializers.UUIDField(required=False, allow_null=True)
    def validate_body_sections(self, value):
        return validate_plain_sections(value)

    page_type = serializers.ChoiceField(choices=WebsitePageType.choices, required=False)
    title_en = serializers.CharField(max_length=200, trim_whitespace=True, required=False)
    title_te = serializers.CharField(max_length=200, required=False, allow_blank=True)
    summary_en = serializers.CharField(required=False, allow_blank=True)
    summary_te = serializers.CharField(required=False, allow_blank=True)
    hero_badge_en = serializers.CharField(max_length=120, required=False, allow_blank=True)
    hero_badge_te = serializers.CharField(max_length=120, required=False, allow_blank=True)
    hero_title_en = serializers.CharField(max_length=220, required=False, allow_blank=True)
    hero_title_te = serializers.CharField(max_length=220, required=False, allow_blank=True)
    hero_subtitle_en = serializers.CharField(required=False, allow_blank=True)
    hero_subtitle_te = serializers.CharField(required=False, allow_blank=True)
    body_sections = serializers.ListField(child=serializers.DictField(), required=False)
    meta_title = serializers.CharField(max_length=200, required=False, allow_blank=True)
    meta_description = serializers.CharField(max_length=320, required=False, allow_blank=True)
    show_in_nav = serializers.BooleanField(required=False)
    display_order = serializers.IntegerField(min_value=0, max_value=999, required=False)


class WebsitePublishActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(
        choices=[("publish", "publish"), ("unpublish", "unpublish"), ("archive", "archive")]
    )


class WebsiteServiceHighlightSerializer(AdminDraftRepresentation, serializers.ModelSerializer):
    image_id = serializers.UUIDField(read_only=True, allow_null=True)
    department_code = serializers.CharField(
        source="department.code", read_only=True, allow_null=True
    )
    department_name = serializers.CharField(
        source="department.name", read_only=True, allow_null=True
    )
    service_code = serializers.CharField(
        source="service.service_code", read_only=True, allow_null=True
    )

    class Meta:
        model = WebsiteServiceHighlight
        fields = [
            "translations",
            "id",
            "hospital",
            "slug",
            "image_id",
            "service",
            "service_code",
            "department",
            "department_code",
            "department_name",
            "title_en",
            "title_te",
            "description_en",
            "description_te",
            "category_label",
            "icon_key",
            "is_featured",
            "display_order",
            "status",
            "version",
            "published_at",
            "published_by",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        ]


class WebsiteServiceHighlightCreateSerializer(serializers.Serializer):
    translations = ServiceTranslations(required=False)
    image_id = serializers.UUIDField(required=False, allow_null=True)
    slug = serializers.SlugField(max_length=80)
    service_id = serializers.UUIDField(required=False, allow_null=True)
    department_id = serializers.UUIDField(required=False, allow_null=True)
    title_en = serializers.CharField(max_length=180, trim_whitespace=True)
    title_te = serializers.CharField(max_length=180, required=False, allow_blank=True, default="")
    description_en = serializers.CharField(trim_whitespace=True)
    description_te = serializers.CharField(required=False, allow_blank=True, default="")
    category_label = serializers.CharField(
        max_length=80, required=False, allow_blank=True, default="Clinical Care"
    )
    icon_key = serializers.CharField(
        max_length=40, required=False, allow_blank=True, default="stethoscope"
    )
    is_featured = serializers.BooleanField(default=True)
    display_order = serializers.IntegerField(min_value=0, max_value=999, default=10)


class WebsiteServiceHighlightUpdateSerializer(serializers.Serializer):
    translations = ServiceTranslations(required=False)
    image_id = serializers.UUIDField(required=False, allow_null=True)
    service_id = serializers.UUIDField(required=False, allow_null=True)
    department_id = serializers.UUIDField(required=False, allow_null=True)
    title_en = serializers.CharField(max_length=180, trim_whitespace=True, required=False)
    title_te = serializers.CharField(max_length=180, required=False, allow_blank=True)
    description_en = serializers.CharField(trim_whitespace=True, required=False)
    description_te = serializers.CharField(required=False, allow_blank=True)
    category_label = serializers.CharField(max_length=80, required=False, allow_blank=True)
    icon_key = serializers.CharField(max_length=40, required=False, allow_blank=True)
    is_featured = serializers.BooleanField(required=False)
    display_order = serializers.IntegerField(min_value=0, max_value=999, required=False)


class WebsiteSettingsSerializer(AdminDraftRepresentation, serializers.ModelSerializer):
    hospital_contact = serializers.SerializerMethodField()

    class Meta:
        model = WebsiteSettings
        fields = [
            "id",
            "hospital",
            "hospital_contact",
            "status",
            "hero_primary_cta_label_en",
            "hero_primary_cta_label_te",
            "hero_secondary_cta_label_en",
            "hero_secondary_cta_label_te",
            "consultation_hours_en",
            "consultation_hours_te",
            "directions_note_en",
            "directions_note_te",
            "directions_url",
            "emergency_banner_en",
            "emergency_banner_te",
            "copyright_text",
            "public_enquiries_enabled",
            "public_appointment_requests_enabled",
            "version",
            "published_at",
            "published_by",
            "updated_by",
            "updated_at",
        ]

    @extend_schema_field(PublicHospitalContactSerializer)
    def get_hospital_contact(self, obj: WebsiteSettings):
        h = obj.hospital
        return {
            "hospital_code": h.hospital_code,
            "hospital_name": h.hospital_name,
            "registration_number": h.registration_number,
            "address_line": h.address_line,
            "district": h.district,
            "state": h.state,
            "pin_code": h.pin_code,
            "contact_number": h.contact_number,
            "emergency_number": h.emergency_number,
            "email": h.email,
            "website": h.website,
            "timezone_name": h.timezone_name,
        }


class WebsiteSettingsUpdateSerializer(serializers.Serializer):
    def validate_directions_url(self, value):
        from .presentation import safe_link
        if value and not value.startswith("https://"):
            raise serializers.ValidationError("Use an HTTPS map link.")
        return safe_link(value)

    hero_primary_cta_label_en = serializers.CharField(max_length=80, required=False)
    hero_primary_cta_label_te = serializers.CharField(max_length=80, required=False, allow_blank=True)
    hero_secondary_cta_label_en = serializers.CharField(max_length=80, required=False)
    hero_secondary_cta_label_te = serializers.CharField(max_length=80, required=False, allow_blank=True)
    consultation_hours_en = serializers.CharField(max_length=200, required=False, allow_blank=True)
    consultation_hours_te = serializers.CharField(max_length=200, required=False, allow_blank=True)
    directions_note_en = serializers.CharField(required=False, allow_blank=True)
    directions_note_te = serializers.CharField(required=False, allow_blank=True)
    directions_url = serializers.URLField(required=False, allow_blank=True)
    emergency_banner_en = serializers.CharField(max_length=220, required=False, allow_blank=True)
    emergency_banner_te = serializers.CharField(max_length=220, required=False, allow_blank=True)
    copyright_text = serializers.CharField(max_length=200, required=False, allow_blank=True)
    public_enquiries_enabled = serializers.BooleanField(required=False)
    public_appointment_requests_enabled = serializers.BooleanField(required=False)
    status = serializers.ChoiceField(
        choices=[
            (WebsiteContentStatus.DRAFT, "Draft"),
            (WebsiteContentStatus.PUBLISHED, "Published"),
        ],
        required=False,
    )


class AdminPublicEnquirySerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(
        source="department.name", read_only=True, allow_null=True
    )

    class Meta:
        model = PublicEnquiry
        fields = [
            "id",
            "enquiry_number",
            "hospital",
            "department",
            "department_name",
            "full_name",
            "mobile_number",
            "email",
            "enquiry_type",
            "subject",
            "message",
            "preferred_language",
            "status",
            "assigned_to",
            "resolution_notes",
            "resolved_at",
            "resolved_by",
            "created_at",
            "updated_at",
        ]


class AdminEnquiryUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=EnquiryStatus.choices)
    assigned_to_id = serializers.UUIDField(required=False, allow_null=True)
    resolution_notes = serializers.CharField(
        max_length=2000, required=False, allow_blank=True, default=""
    )


class AdminPublicAppointmentRequestSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True)
    doctor_name = serializers.SerializerMethodField()

    class Meta:
        model = PublicAppointmentRequest
        fields = [
            "id",
            "request_number",
            "hospital",
            "department",
            "department_name",
            "doctor",
            "doctor_name",
            "requester_name",
            "mobile_number",
            "email",
            "preferred_language",
            "preferred_date",
            "preferred_slot_note",
            "visit_reason",
            "consent_to_contact",
            "status",
            "handled_by",
            "handled_at",
            "handling_notes",
            "converted_appointment",
            "requested_at",
            "created_at",
            "updated_at",
        ]

    @extend_schema_field(str)
    def get_doctor_name(self, obj: PublicAppointmentRequest) -> str | None:
        return obj.doctor.display_name if obj.doctor_id else None


class AdminAppointmentRequestDecideSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=[
            (PublicAppointmentRequestStatus.CONTACTED, "Contacted"),
            (PublicAppointmentRequestStatus.CONVERTED, "Converted"),
            (PublicAppointmentRequestStatus.REJECTED, "Rejected"),
            (PublicAppointmentRequestStatus.CANCELLED, "Cancelled"),
        ]
    )
    handling_notes = serializers.CharField(
        max_length=300, required=False, allow_blank=True, default=""
    )
    converted_appointment_id = serializers.UUIDField(required=False, allow_null=True)
