"""Validated public presentation, separate from operational master records."""
from urllib.parse import urlsplit, parse_qs

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from apps.administration.models import Department
from apps.administration.presentation import clean_logo
from apps.administration.services import active_hospital_for_grant
from apps.appointments.models import DoctorProfile
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.iam.models import AccountState
from .models import EnquiryType, WebsitePresentation, WebsitePresentationRevision, WebsitePublicMedia
from .services import _role_code_for_request, resolve_hospital

SECTIONS = ("hero", "departments", "doctors", "services", "about", "statistics", "announcements", "contact")


def safe_link(value):
    if not value:
        return value
    if any(ord(c) < 32 for c in value) or "\\" in value:
        raise serializers.ValidationError("Invalid link.")
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
    except ValueError as exc:
        raise serializers.ValidationError("Invalid link.") from exc
    if value.startswith("#") and len(value) > 1:
        return value
    if value.startswith("/public/") and not value.startswith("//") and not parsed.netloc and ".." not in parsed.path.split("/"):
        return value
    if parsed.scheme == "https" and hostname and not parsed.username and not parsed.password:
        return value
    raise serializers.ValidationError("Use an HTTPS URL, a /public/ path or a page anchor.")


class Link(serializers.Serializer):
    label = serializers.CharField(max_length=100)
    href = serializers.CharField(max_length=500, validators=[safe_link])


class Statistic(serializers.Serializer):
    label = serializers.CharField(max_length=100)
    value = serializers.CharField(max_length=60)


class TranslatedCopy(serializers.Serializer):
    tagline = serializers.CharField(max_length=220, required=False, allow_blank=True)
    description = serializers.CharField(max_length=3000, required=False, allow_blank=True)
    about = serializers.CharField(max_length=6000, required=False, allow_blank=True)
    hero_primary_cta_label = serializers.CharField(max_length=80, required=False, allow_blank=True)
    hero_secondary_cta_label = serializers.CharField(max_length=80, required=False, allow_blank=True)
    appointment_instructions = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    hero_title = serializers.CharField(max_length=220, required=False, allow_blank=True)
    hero_description = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    display_name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    designation = serializers.CharField(max_length=160, required=False, allow_blank=True)
    qualifications = serializers.CharField(max_length=300, required=False, allow_blank=True)
    experience = serializers.CharField(max_length=160, required=False, allow_blank=True)
    biography = serializers.CharField(max_length=3000, required=False, allow_blank=True)
    title = serializers.CharField(max_length=200, required=False, allow_blank=True)
    body = serializers.CharField(max_length=6000, required=False, allow_blank=True)


class Translations(serializers.Serializer):
    te = TranslatedCopy(required=False)
    hi = TranslatedCopy(required=False)
    ur = TranslatedCopy(required=False)


class LocalizedPresentation(serializers.Serializer):
    translations = Translations(required=False)


class Site(LocalizedPresentation):
    tagline = serializers.CharField(max_length=220, required=False, allow_blank=True)
    description = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    about = serializers.CharField(max_length=6000, required=False, allow_blank=True)
    established_year = serializers.IntegerField(min_value=1800, max_value=2100, required=False, allow_null=True)
    accreditations = serializers.ListField(child=serializers.CharField(max_length=200), max_length=30, required=False)
    certifications = serializers.ListField(child=serializers.CharField(max_length=200), max_length=30, required=False)
    ambulance_number = serializers.RegexField(r"^\+?[0-9 ()-]{7,20}$", required=False, allow_blank=True)
    social_links = Link(many=True, required=False)
    navigation = Link(many=True, required=False)
    footer_links = Link(many=True, required=False)
    copyright = serializers.CharField(max_length=200, required=False, allow_blank=True)
    hero_primary_cta_label = serializers.CharField(max_length=80, required=False, allow_blank=True)
    hero_secondary_cta_label = serializers.CharField(max_length=80, required=False, allow_blank=True)
    hero_title = serializers.CharField(max_length=220, required=False, allow_blank=True)
    hero_description = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    cta = Link(required=False)
    branding_version_id = serializers.UUIDField(required=False, allow_null=True)
    logo_id = serializers.UUIDField(required=False, allow_null=True)
    banner_id = serializers.UUIDField(required=False, allow_null=True)
    section_order = serializers.ListField(child=serializers.ChoiceField(choices=SECTIONS), max_length=len(SECTIONS), required=False)
    visible_sections = serializers.ListField(child=serializers.ChoiceField(choices=SECTIONS), max_length=len(SECTIONS), required=False)
    statistics = Statistic(many=True, required=False)
    enquiry_categories = serializers.ListField(child=serializers.ChoiceField(choices=EnquiryType.choices), required=False)
    appointment_instructions = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    appointment_department_ids = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=100)
    enquiry_department_ids = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=100)


class DepartmentPresentation(LocalizedPresentation):
    specialization_ids = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=100)
    description = serializers.CharField(max_length=3000, allow_blank=True)
    image_id = serializers.UUIDField(required=False, allow_null=True)
    order = serializers.IntegerField(min_value=0, max_value=9999, default=10)
    featured = serializers.BooleanField(default=False)
    visible = serializers.BooleanField(default=True)


class DoctorPresentation(LocalizedPresentation):
    display_name = serializers.CharField(max_length=200)
    designation = serializers.CharField(max_length=160, required=False, allow_blank=True)
    qualifications = serializers.CharField(max_length=300, required=False, allow_blank=True)
    experience = serializers.CharField(max_length=160, required=False, allow_blank=True)
    biography = serializers.CharField(max_length=3000, required=False, allow_blank=True)
    image_id = serializers.UUIDField(required=False, allow_null=True)
    order = serializers.IntegerField(min_value=0, max_value=9999, default=10)
    featured = serializers.BooleanField(default=False)
    visible = serializers.BooleanField(default=True)
    booking_enabled = serializers.BooleanField(default=False)
    show_schedule = serializers.BooleanField(default=False)


class Announcement(LocalizedPresentation):
    title = serializers.CharField(max_length=200)
    body = serializers.CharField(max_length=6000)
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField(required=False, allow_null=True)
    priority = serializers.ChoiceField(choices=("normal", "high", "urgent"), default="normal")
    visible = serializers.BooleanField(default=True)

    def validate(self, data):
        if data.get("ends_at") and data["ends_at"] <= data["starts_at"]:
            raise serializers.ValidationError("End must follow start.")
        return data


SCHEMAS = {"site": Site, "department": DepartmentPresentation, "doctor": DoctorPresentation, "announcement": Announcement}


def master_exists(hospital, kind, key, *, active=True):
    if kind == "department":
        return Department.objects.filter(id=key, hospital=hospital, **({"is_active": True} if active else {})).exists()
    if kind == "doctor":
        return DoctorProfile.objects.filter(id=key, department__hospital=hospital,
            **({"department__is_active": True, "user__is_active": True, "user__account_state": AccountState.ACTIVE} if active else {})).exists()
    return True


def validate_content(hospital, kind, key, content, publishing=False):
    import json
    from uuid import UUID
    if kind not in SCHEMAS:
        raise serializers.ValidationError("Unknown presentation type.")
    if kind in ("department", "doctor"):
        try:
            UUID(key)
        except ValueError:
            raise serializers.ValidationError("Invalid master identifier.")
    if kind == "site" and key != "site":
        raise serializers.ValidationError("Website key must be site.")
    if not master_exists(hospital, kind, key):
        raise serializers.ValidationError("Active master not found in this hospital.")
    schema = SCHEMAS[kind](data=content)
    schema.is_valid(raise_exception=True)
    # Convert DRF UUID and datetime values to JSON-safe strings.
    clean = json.loads(json.dumps(schema.data))
    for department_id in clean.get("enquiry_department_ids", []) + clean.get("appointment_department_ids", []):
        if not Department.objects.filter(id=department_id, hospital=hospital, is_active=True).exists():
            raise serializers.ValidationError({"enquiry_department_ids": "Select active departments in this hospital."})
    if kind == "department":
        from apps.administration.models import DepartmentSpecialization
        selected = clean.get("specialization_ids", [])
        linked = set(str(x) for x in DepartmentSpecialization.objects.filter(
            department_id=key, department__hospital=hospital, specialization__is_active=True,
            specialization_id__in=selected).values_list("specialization_id", flat=True))
        if linked != set(selected):
            raise serializers.ValidationError({"specialization_ids": "Select active specializations linked to this department."})
    if kind == "doctor" and publishing and clean.get("visible", True):
        doctor = DoctorProfile.objects.get(id=key)
        department = WebsitePresentation.objects.filter(hospital=hospital, kind="department",
            key=str(doctor.department_id), archived=False).first()
        if not department or not (department.published or {}).get("visible", False):
            raise serializers.ValidationError("Publish the doctor's department first.")
    for field in ("logo_id", "banner_id", "image_id"):
        if clean.get(field) and not WebsitePublicMedia.objects.filter(id=clean[field], hospital=hospital, published=True).exists():
            raise serializers.ValidationError({field: "Select a published image in this hospital."})
    for field in ("social_links", "navigation", "footer_links", "statistics", "accreditations", "certifications"):
        if len(clean.get(field, [])) > 30:
            raise serializers.ValidationError({field: "Maximum 30 entries."})
    for field in ("section_order", "visible_sections"):
        if len(set(clean.get(field, []))) != len(clean.get(field, [])):
            raise serializers.ValidationError({field: "Duplicate sections are not allowed."})
    if kind == "site" and clean.get("branding_version_id"):
        from apps.administration.presentation_models import DocumentPresentationVersion
        if clean.get("logo_id"):
            raise serializers.ValidationError("Choose a public logo or canonical branding logo.")
        if not DocumentPresentationVersion.objects.filter(id=clean["branding_version_id"], hospital=hospital,
                kind="branding", enabled=True, logo_png__isnull=False).exists():
            raise serializers.ValidationError("Choose an enabled branding version with a logo.")
    if kind == "site" and publishing:
        from .models import WebsitePage
        for field in ("navigation", "footer_links", "social_links"):
            labels = [link["label"].casefold() for link in clean.get(field, [])]
            if len(labels) != len(set(labels)):
                raise serializers.ValidationError({field: "Duplicate labels are not allowed."})
        for link in clean.get("navigation", []) + clean.get("footer_links", []) + ([clean["cta"]] if clean.get("cta") else []):
            href = link["href"]
            if href.startswith("/public/"):
                url = urlsplit(href)
                params = parse_qs(url.query)
                if url.path != "/public/" or len(params) != 1 or not set(params) <= {"page", "directory"}:
                    raise serializers.ValidationError("Use a published page or supported directory link.")
                if "page" in params and not WebsitePage.objects.filter(hospital=hospital, slug=params["page"][0], status="published").exists():
                    raise serializers.ValidationError("Navigation pages must be published.")
                if "directory" in params and params["directory"][0] not in ("departments", "doctors", "services", "documents"):
                    raise serializers.ValidationError("Unknown directory.")
    return clean


def describe(row):
    return {"id": str(row.id), "kind": row.kind, "key": row.key, "draft": row.draft,
        "published": row.published, "archived": row.archived, "version": row.version,
        "published_at": row.published_at}


def audit(request, row, action, before=None):
    record_audit_event(request=request, actor_user=request.user, actor_role_code=_role_code_for_request(request),
        action="web.presentation." + action, module_code="FR-WEB", resource_type="WebsitePresentation",
        resource_id=row.id, outcome=AuditOutcome.SUCCESS, before_snapshot=before,
        after_snapshot={"kind": row.kind, "key": row.key, "version": row.version, "archived": row.archived})


@transaction.atomic
def save_draft(request, kind, key, content):
    hospital = active_hospital_for_grant(request.active_grant)
    clean = validate_content(hospital, kind, key, content)
    row, created = WebsitePresentation.objects.select_for_update().get_or_create(
        hospital=hospital, kind=kind, key=key, defaults={"updated_by": request.user, "draft": clean})
    if row.archived:
        raise serializers.ValidationError("Archived content cannot be edited.")
    before = {"version": row.version}
    if not created:
        row.draft = clean
        row.version += 1
        row.updated_by = request.user
        row.save()
    audit(request, row, "created" if created else "updated", before)
    return row


@transaction.atomic
def transition(request, row_id, action, restore_version=None):
    hospital = active_hospital_for_grant(request.active_grant)
    row = WebsitePresentation.objects.select_for_update().filter(id=row_id, hospital=hospital).first()
    if row is None:
        raise serializers.ValidationError("Presentation not found.")
    before = {"version": row.version, "published": row.published is not None}
    if action == "publish":
        if row.archived:
            raise serializers.ValidationError("Archived content cannot be published.")
        row.published = validate_content(hospital, row.kind, row.key, row.draft, publishing=True)
        row.published_at = timezone.now()
        row.published_by = request.user
    elif action == "unpublish":
        row.published = None
        row.published_at = None
        row.published_by = None
    elif action == "archive":
        row.published = None
        row.archived = True
    elif action == "restore":
        revision = row.revisions.filter(version=restore_version).first()
        if revision is None:
            raise serializers.ValidationError("Version not found.")
        row.draft = validate_content(hospital, row.kind, row.key, revision.content)
        row.archived = False
    else:
        raise serializers.ValidationError("Invalid action.")
    row.version += 1
    row.updated_by = request.user
    row.save()
    if action == "publish":
        WebsitePresentationRevision.objects.create(presentation=row, version=row.version, content=row.published, actor=request.user)
    audit(request, row, action, before)
    return row


def public_presentations(hospital):
    from django.utils.dateparse import parse_datetime
    now = timezone.now()
    result = {"site": None, "departments": [], "doctors": [], "announcements": []}
    rows = list(WebsitePresentation.objects.filter(hospital=hospital, published__isnull=False, archived=False))
    visible_departments = {row.key for row in rows if row.kind == "department"
        and (row.published or {}).get("visible", True) and master_exists(hospital, "department", row.key)}
    for row in rows:
        if not master_exists(hospital, row.kind, row.key):
            continue
        data = dict(row.published)
        if not data.get("visible", True):
            continue
        if row.kind == "announcement":
            start, end = parse_datetime(data["starts_at"]), parse_datetime(data.get("ends_at") or "")
            if not start or start > now or (end and end <= now):
                continue
        for key in ("logo_id", "banner_id", "image_id"):
            if data.get(key):
                media_id = data.pop(key)
                exists = WebsitePublicMedia.objects.filter(id=media_id, hospital=hospital, published=True).exists()
                data[key.replace("_id", "_url")] = f"/api/v1/website/public/media/{media_id}/" if exists else ""
        if row.kind == "site":
            if data.get("branding_version_id"):
                from apps.administration.presentation_models import DocumentPresentationVersion
                version = data["branding_version_id"]
                if DocumentPresentationVersion.objects.filter(id=version, hospital=hospital, kind="branding",
                        enabled=True, logo_png__isnull=False).exists():
                    data["logo_url"] = f"/api/v1/website/public/branding-logo/{version}/"
                data.pop("branding_version_id", None)
            from .models import WebsitePage
            published_slugs = set(WebsitePage.objects.filter(hospital=hospital, status="published").values_list("slug", flat=True))
            def available_link(link):
                href = link.get("href", "")
                query = parse_qs(urlsplit(href).query) if href.startswith("/public/") else {}
                return "page" not in query or query["page"][0] in published_slugs
            for field in ("navigation", "footer_links", "social_links"):
                if field in data:
                    data[field] = [link for link in data[field] if available_link(link)]
            if data.get("cta") and not available_link(data["cta"]):
                data.pop("cta")
            result["site"] = data
        else:
            data["id"] = row.key if row.kind in ("department", "doctor") else str(row.id)
            if row.kind == "department":
                dept = Department.objects.get(id=row.key, hospital=hospital)
                data.update(name=dept.name, code=dept.code, allows_appointments=dept.allows_appointments)
                from apps.administration.models import Specialization
                selected = data.pop("specialization_ids", [])
                data["specializations"] = [{"id": str(x.id), "name": x.name} for x in
                    Specialization.objects.filter(is_active=True, id__in=selected,
                        department_links__department=dept).distinct()]
            if row.kind == "doctor":
                doctor = DoctorProfile.objects.select_related("department", "specialization").get(id=row.key)
                if str(doctor.department_id) not in visible_departments:
                    continue
                data.update(department_id=str(doctor.department_id), department_name=doctor.department.name,
                    specialization_name=doctor.specialization.name if doctor.specialization_id else None,
                    booking_enabled=bool(data.get("booking_enabled") and doctor.is_available_for_booking
                        and doctor.department.allows_appointments))
                if data.get("show_schedule"):
                    data["consultation_times"] = [{"weekday": x.weekday, "start_time": str(x.start_time),
                        "end_time": str(x.end_time)} for x in doctor.schedules.filter(is_active=True)]
            result[{"department": "departments", "doctor": "doctors", "announcement": "announcements"}[row.kind]].append(data)
    for key in ("departments", "doctors"):
        result[key].sort(key=lambda item: item.get("order", 10))
    result["announcements"].sort(key=lambda item: ({"urgent": 0, "high": 1, "normal": 2}.get(item.get("priority"), 2), item.get("starts_at", "")), reverse=False)
    return result


def create_media(request, upload, label):
    hospital = active_hospital_for_grant(request.active_grant)
    try:
        png = clean_logo(upload)
    except DjangoValidationError as exc:
        raise serializers.ValidationError({"file": exc.messages}) from exc
    row = WebsitePublicMedia.objects.create(hospital=hospital, label=label, png=png, created_by=request.user)
    record_audit_event(request=request, actor_user=request.user, actor_role_code=_role_code_for_request(request),
        action="web.media.created", module_code="FR-WEB", resource_type="WebsitePublicMedia",
        resource_id=row.id, outcome=AuditOutcome.SUCCESS, after_snapshot={"label": label})
    return row
