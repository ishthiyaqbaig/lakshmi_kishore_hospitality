"""Resolve immutable presentation versions for the existing document renderers."""
from io import BytesIO
from string import Formatter
from threading import Lock

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from PIL import Image, UnidentifiedImageError
from rest_framework.exceptions import ValidationError

from apps.common.audit import record_audit_event

from .models import HospitalProfile
from .presentation_models import DocumentPresentationVersion

KINDS = ("branding", "prescription", "invoice", "report")
LANGUAGES = ("en", "te", "hi", "ur")
_font_lock = Lock()


def document_font(language):
    if language == "en":
        return "Helvetica"
    import hashlib
    import os
    from pathlib import Path

    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    defaults = {"te": "NotoSansTelugu", "hi": "NotoSansDevanagari", "ur": "NotoNaskhArabic"}
    configured = getattr(settings, "NEXTCARE_DOCUMENT_FONTS", {}).get(language)
    path = configured or (str(Path(__file__).parent / "document_fonts" / (defaults[language] + "-Regular.ttf"))
                          if language in defaults else None)
    if not path or not os.path.isfile(path):
        raise ValidationError({"language": "A Unicode document font must be configured for this language."})
    name = "NC-" + hashlib.sha256(path.encode()).hexdigest()[:16]
    with _font_lock:
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, path))
    return name


def regional_presentation(language):
    if language not in LANGUAGES:
        raise ValidationError({"language": "Unsupported document language."})
    result = {}
    if language != "en":
        result["language"] = language
        from pathlib import Path
        defaults = {"te": "NotoSansTelugu", "hi": "NotoSansDevanagari", "ur": "NotoNaskhArabic"}
        result["font"] = document_font(language)
        result["font_path"] = (getattr(settings, "NEXTCARE_DOCUMENT_FONTS", {}).get(language)
            or str(Path(__file__).parent / "document_fonts" / (defaults[language] + "-Regular.ttf")))
    return result


def validate_colors(values):
    import re
    for field in ("primary_color", "accent_color"):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", values[field]):
            raise ValidationError({field: "Use a six-digit hexadecimal color."})


VARIABLES = frozenset(("hospital_name", "document_title", "document_number"))


def validate_text(value, *, template):
    if len(value) > 250 or any(ord(c) < 32 for c in value):
        raise ValidationError("Use a single line of at most 250 characters.")
    try:
        for _, field, spec, conversion in Formatter().parse(value):
            if field is not None and (not template or field not in VARIABLES or spec or conversion):
                raise ValueError()
    except ValueError:
        raise ValidationError("Only approved plain placeholders are permitted.") from None
    return value


def clean_logo(upload):
    if upload.size > 1024 * 1024:
        raise ValidationError("Logo must be at most 1 MB.")
    try:
        with Image.open(upload) as image:
            if image.format not in ("PNG", "JPEG") or not (1 <= image.width <= 1600 and 1 <= image.height <= 1600):
                raise ValidationError("Use a PNG or JPEG up to 1600 x 1600 pixels.")
            image.load()
            output = BytesIO()
            image.convert("RGBA").save(output, format="PNG")
            if output.tell() > 4 * 1024 * 1024:
                raise ValidationError("Normalized logo is too large.")
            return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValidationError("Invalid image.") from None


def save_version(request, hospital, values):
    kind = values["kind"]
    language = values.get("language", "en")
    if kind not in KINDS or language not in LANGUAGES or (kind == "branding" and language != "en"):
        raise ValidationError("Unsupported document kind or language.")
    if kind != "branding":
        document_font(language)
    clean = dict(values)
    for field in ("header", "footer"):
        clean[field] = validate_text(clean.get(field, ""), template=kind != "branding")
    validate_colors(clean)
    upload = clean.pop("logo", None)
    logo = clean_logo(upload) if upload else None
    if logo and kind != "branding":
        raise ValidationError("Only branding versions can contain a logo.")
    with transaction.atomic():
        HospitalProfile.objects.select_for_update().get(id=hospital.id)
        previous = DocumentPresentationVersion.objects.filter(hospital=hospital, kind=kind, language=language).first()
        if kind == "branding" and not upload and previous and not clean.pop("remove_logo", False):
            logo = bytes(previous.logo_png) if previous.logo_png else None
        else:
            clean.pop("remove_logo", None)
        row = DocumentPresentationVersion.objects.create(hospital=hospital, version=previous.version + 1 if previous else 1,
            created_by=request.user, logo_png=logo, **clean)
        record_audit_event(request=request, action="adm.presentation.version_created", module_code="FR-ADM",
            resource_type="DocumentPresentationVersion", resource_id=row.id, reason=row.reason,
            after_snapshot={"kind": kind, "language": language, "version": row.version, "enabled": row.enabled})
    return row


def resolve_presentation(hospital, kind, *, language="en", at=None, title="", number=""):
    if not hospital:
        return {}
    at = at or timezone.now()
    base = DocumentPresentationVersion.objects.filter(hospital=hospital, created_at__lte=at)
    brand = base.filter(kind="branding", language="en").first()
    template = base.filter(kind=kind, language=language).first()
    if template is None and language != "en":
        template = base.filter(kind=kind, language="en").first()
    if language not in LANGUAGES:
        raise ValidationError({"language": "Unsupported document language."})
    result = regional_presentation(language)
    if brand and brand.enabled:
        result.update(display_name=brand.display_name, primary_color=brand.primary_color,
            accent_color=brand.accent_color, contact_line=brand.contact_line, logo_png=bytes(brand.logo_png) if brand.logo_png else None,
            header=brand.header, footer=brand.footer)
    if template and template.enabled:
        variables = {"hospital_name": result.get("display_name") or hospital.hospital_name,
            "document_title": title, "document_number": number}
        for field in ("header", "footer"):
            if getattr(template, field):
                result[field] = getattr(template, field).format_map(variables)
    return result
