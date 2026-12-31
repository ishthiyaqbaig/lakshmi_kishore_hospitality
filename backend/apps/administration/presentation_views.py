import base64
from xml.sax.saxutils import escape

from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .presentation import (
    KINDS,
    LANGUAGES,
    resolve_presentation,
    save_version,
    validate_colors,
    validate_text,
)
from .presentation_models import DocumentPresentationVersion
from .services import active_hospital_for_grant


class PresentationInput(serializers.Serializer):
    kind = serializers.ChoiceField(choices=KINDS)
    language = serializers.ChoiceField(choices=LANGUAGES, default="en")
    enabled = serializers.BooleanField(default=True)
    display_name = serializers.CharField(max_length=200, allow_blank=True, default="")
    primary_color = serializers.CharField(max_length=7, default="#102D43")
    accent_color = serializers.CharField(max_length=7, default="#087F80")
    contact_line = serializers.CharField(max_length=250, allow_blank=True, default="")
    header = serializers.CharField(max_length=250, allow_blank=True, default="")
    footer = serializers.CharField(max_length=250, allow_blank=True, default="")
    reason = serializers.CharField(max_length=500)
    logo = serializers.FileField(required=False, write_only=True)
    remove_logo = serializers.BooleanField(default=False)


def describe(row):
    return {"id": str(row.id), "kind": row.kind, "language": row.language, "version": row.version,
        "enabled": row.enabled, "display_name": row.display_name, "primary_color": row.primary_color,
        "accent_color": row.accent_color, "contact_line": row.contact_line, "header": row.header,
        "footer": row.footer, "has_logo": bool(row.logo_png), "reason": row.reason, "created_at": row.created_at,
        "created_by": str(row.created_by_id)}


class PresentationView(APIView):
    permission_classes = [PortalPermission]
    permission_map = {"GET": [("FR-ADM","master_data",PermissionAction.VIEW)],
        "POST": [("FR-ADM","master_data",PermissionAction.CONFIGURE)]}
    allowed_workspaces = ("administration",)
    audit_module_code = "FR-ADM"

    def get(self, request):
        hospital = active_hospital_for_grant(request.active_grant)
        rows = DocumentPresentationVersion.objects.filter(hospital=hospital).order_by("kind","language","-version")
        return api_success([describe(row) for row in rows], request=request)

    def post(self, request):
        hospital = active_hospital_for_grant(request.active_grant)
        serializer = PresentationInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return api_success(describe(save_version(request, hospital, serializer.validated_data)), request=request, status=201)


class PresentationPreviewView(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-ADM","master_data",PermissionAction.CONFIGURE)]
    allowed_workspaces = ("administration",)
    audit_module_code = "FR-ADM"

    def post(self, request):
        from apps.common.pdf import build_hospital_pdf_document
        hospital = active_hospital_for_grant(request.active_grant)
        serializer = PresentationInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data
        validate_colors(v)
        if v["kind"] == "branding" and v["language"] != "en":
            raise serializers.ValidationError("Branding uses the default language.")
        if v.get("logo") and v["kind"] != "branding":
            raise serializers.ValidationError("Only branding may contain a logo.")
        from .presentation import clean_logo
        logo = clean_logo(v["logo"]) if v.get("logo") else None
        from .presentation import regional_presentation
        regional = regional_presentation(v["language"])
        title = v["kind"].title() + " preview"
        variables = {"hospital_name": hospital.hospital_name, "document_title": title, "document_number": "PREVIEW"}
        header = validate_text(v["header"], template=v["kind"] != "branding").format_map(variables)
        footer = validate_text(v["footer"], template=v["kind"] != "branding").format_map(variables)
        samples = {
            "en": ("Preview", "Synthetic example"),
            "te": ("ముందస్తు వీక్షణ", "కృత్రిమ ఉదాహరణ"),
            "hi": ("पूर्वावलोकन", "कृत्रिम उदाहरण"),
            "ur": ("پیش نظارہ", "مصنوعی مثال"),
        }
        heading, example = samples[v["language"]]
        from django.http import HttpResponse
        content = build_hospital_pdf_document(hospital_name=escape(v["display_name"] or hospital.hospital_name),
            hospital_lines=[], document_title=title, document_number="PREVIEW",
            metadata_rows=[], table_headers=[heading], table_rows=[[example]],
            col_widths_mm=[170], summary_rows=[], notes=[],
            presentation={"header": header, "footer": footer, "logo_png": logo,
                "primary_color": v["primary_color"], "accent_color": v["accent_color"],
                "contact_line": v["contact_line"], **regional})
        return HttpResponse(content, content_type="application/pdf")


class CurrentBrandingView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        hospital = active_hospital_for_grant(request.auth.active_grant)
        brand = resolve_presentation(hospital, "branding")
        logo = brand.get("logo_png")
        return api_success({"display_name": brand.get("display_name") or hospital.hospital_name,
            "primary_color": brand.get("primary_color"), "accent_color": brand.get("accent_color"),
            "logo": "data:image/png;base64," + base64.b64encode(logo).decode() if logo else None}, request=request)
