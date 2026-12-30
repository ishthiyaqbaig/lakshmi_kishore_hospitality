from django.http import HttpResponse
from django.db import transaction
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from apps.administration.models import Department
from apps.administration.services import active_hospital_for_grant
from apps.appointments.models import DoctorProfile
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.iam.models import AccountState, PermissionAction
from apps.iam.permissions import check_portal_permission
from .models import WebsitePresentation, WebsitePublicMedia
from .permissions import WebsitePortalPermission
from .presentation import create_media, describe, save_draft, transition
from .services import _role_code_for_request, resolve_hospital


class PresentationCollection(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"GET": [("FR-WEB", "settings", PermissionAction.VIEW)],
                      "POST": [("FR-WEB", "settings", PermissionAction.CONFIGURE)]}

    def get(self, request):
        hospital = active_hospital_for_grant(request.active_grant)
        rows = WebsitePresentation.objects.filter(hospital=hospital).order_by("kind", "key")
        return api_success([describe(row) for row in rows], request=request)

    def post(self, request):
        class Input(serializers.Serializer):
            kind = serializers.ChoiceField(choices=WebsitePresentation.Kind.choices)
            key = serializers.CharField(max_length=80)
            content = serializers.DictField()
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        hospital = active_hospital_for_grant(request.active_grant)
        exists = WebsitePresentation.objects.filter(hospital=hospital, kind=v["kind"], key=v["key"]).exists()
        if v["kind"] != "site":
            check_portal_permission(request, required_permissions=[("FR-WEB", "page",
                PermissionAction.UPDATE if exists else PermissionAction.CREATE)],
                allowed_workspaces=("administration",), audit_module_code="FR-WEB")
        return api_success(describe(save_draft(request, v["kind"], v["key"], v["content"])), request=request)


class PresentationTransition(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"POST": [("FR-WEB", "page", PermissionAction.APPROVE)]}
    allowed_role_codes = ("R-01", "R-02")

    def post(self, request, row_id):
        class Input(serializers.Serializer):
            action = serializers.ChoiceField(choices=("publish", "unpublish", "archive", "restore"))
            version = serializers.IntegerField(min_value=1, required=False)
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        extra = {"unpublish": "cancel", "archive": "reverse", "restore": "reverse"}.get(v["action"])
        if extra:
            check_portal_permission(request, required_permissions=[("FR-WEB", "publication", extra)],
                allowed_workspaces=("administration",), audit_module_code="FR-WEB")
        return api_success(describe(transition(request, row_id, v["action"], v.get("version"))), request=request)


class PresentationHistory(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"GET": [("FR-WEB", "history", PermissionAction.VIEW)]}

    def get(self, request, row_id):
        hospital = active_hospital_for_grant(request.active_grant)
        rows = WebsitePresentation.objects.filter(id=row_id, hospital=hospital).first()
        if not rows:
            raise serializers.ValidationError("Presentation not found.")
        return api_success([{"version": r.version, "content": r.content, "created_at": r.created_at}
                            for r in rows.revisions.order_by("-version")], request=request)


class PresentationTargets(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"GET": [("FR-WEB", "settings", PermissionAction.VIEW)]}

    def get(self, request):
        hospital = active_hospital_for_grant(request.active_grant)
        departments = Department.objects.filter(hospital=hospital, is_active=True).order_by("name")
        doctors = DoctorProfile.objects.filter(department__hospital=hospital, department__is_active=True,
            user__is_active=True, user__account_state=AccountState.ACTIVE).select_related("user", "department")
        from apps.administration.presentation_models import DocumentPresentationVersion
        branding = DocumentPresentationVersion.objects.filter(hospital=hospital, kind="branding", enabled=True,
            logo_png__isnull=False).values("id", "version", "language").order_by("-version")
        return api_success({"branding": [{"id": str(b["id"]), "name": b["language"] + " · version " + str(b["version"])} for b in branding],
            "departments": [{"id": str(d.id), "name": d.name,
            "specializations": [{"id": str(link.specialization_id), "name": link.specialization.name}
                for link in d.department_specializations.select_related("specialization").filter(specialization__is_active=True)]}
            for d in departments],
            "doctors": [{"id": str(d.id), "name": d.display_name, "department": d.department.name} for d in doctors]}, request=request)


def image_usage(hospital, media_id):
    from django.db.models import Q
    from .models import WebsitePage, WebsiteServiceHighlight
    key = str(media_id)
    usage = []
    for model, field, kind in ((WebsitePage, "hero_image_id", "page"),
                               (WebsiteServiceHighlight, "image_id", "service")):
        query = Q(**{field: media_id}) | Q(**{"draft_changes__" + field: key})
        for obj in model.objects.filter(query, hospital=hospital).values("slug", "status"):
            usage.append({"kind": kind, "label": obj["slug"], "status": obj["status"]})
    query = Q()
    for field in ("logo_id", "banner_id", "image_id"):
        query |= Q(**{"draft__" + field: key}) | Q(**{"published__" + field: key})
    for obj in WebsitePresentation.objects.filter(query, hospital=hospital).values("kind", "key", "published"):
        usage.append({"kind": obj["kind"], "label": obj["key"], "status": "published" if obj["published"] else "draft"})
    return usage


class MediaCollection(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"GET": [("FR-WEB", "settings", PermissionAction.VIEW)],
                      "POST": [("FR-WEB", "media", PermissionAction.CONFIGURE)]}

    def get(self, request):
        hospital = active_hospital_for_grant(request.active_grant)
        rows = WebsitePublicMedia.objects.filter(hospital=hospital).defer("png").order_by("-created_at")
        return api_success([{"id": str(r.id), "label": r.label, "published": r.published,
            "usage": image_usage(hospital, r.id)} for r in rows], request=request)

    def post(self, request):
        class Input(serializers.Serializer):
            label = serializers.CharField(max_length=160)
            file = serializers.FileField()
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        r = create_media(request, data.validated_data["file"], data.validated_data["label"])
        return api_success({"id": str(r.id), "label": r.label, "published": False}, request=request, status=201)


class MediaPublication(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"POST": [("FR-WEB", "media", PermissionAction.CONFIGURE)]}
    allowed_role_codes = ("R-01", "R-02")

    def post(self, request, media_id):
        check_portal_permission(request, required_permissions=[("FR-WEB", "page", PermissionAction.APPROVE)],
            allowed_workspaces=("administration",), audit_module_code="FR-WEB")
        from django.db import transaction
        class Input(serializers.Serializer):
            published = serializers.BooleanField()
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        if not data.validated_data["published"]:
            check_portal_permission(request, required_permissions=[("FR-WEB", "publication", PermissionAction.CANCEL)],
                allowed_workspaces=("administration",), audit_module_code="FR-WEB")
        hospital = active_hospital_for_grant(request.active_grant)
        with transaction.atomic():
            r = WebsitePublicMedia.objects.select_for_update().filter(id=media_id, hospital=hospital).first()
            if not r:
                raise serializers.ValidationError("Image not found.")
            if not data.validated_data["published"]:
                referenced = WebsitePresentation.objects.filter(hospital=hospital, published__isnull=False, archived=False)
                from .models import WebsitePage, WebsiteServiceHighlight
                in_use = WebsitePage.objects.filter(hospital=hospital, hero_image=r, status="published").exists() or WebsiteServiceHighlight.objects.filter(hospital=hospital, image=r, status="published").exists()
                if in_use or any(str(r.id) in (str(v) for v in row.published.values()) for row in referenced):
                    raise serializers.ValidationError("Image is used by published content. Remove the reference first.")
            r.published = data.validated_data["published"]
            r.save(update_fields=["published", "updated_at"])
            record_audit_event(request=request, actor_user=request.user, actor_role_code=_role_code_for_request(request),
                action="web.media.publication", module_code="FR-WEB", resource_type="WebsitePublicMedia",
                resource_id=r.id, outcome=AuditOutcome.SUCCESS, after_snapshot={"published": r.published})
        return api_success({"id": str(r.id), "published": r.published}, request=request)


class PublicMedia(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, media_id):
        from django.http import Http404
        hospital = resolve_hospital(required_status=404)
        row = WebsitePublicMedia.objects.filter(id=media_id, hospital=hospital, published=True).first()
        if not row:
            raise Http404
        response = HttpResponse(bytes(row.png), content_type="image/png")
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "no-store"
        return response


class MediaPreview(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"GET": [("FR-WEB", "preview", PermissionAction.VIEW)]}

    def get(self, request, media_id):
        from django.http import Http404
        hospital = active_hospital_for_grant(request.active_grant)
        row = WebsitePublicMedia.objects.filter(id=media_id, hospital=hospital).first()
        if not row:
            raise Http404
        response = HttpResponse(bytes(row.png), content_type="image/png")
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        return response


class WebsiteAuditHistory(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"GET": [("FR-WEB", "audit", PermissionAction.VIEW)]}

    def get(self, request):
        from apps.audit.models import AuditEvent
        hospital = active_hospital_for_grant(request.active_grant)
        events = AuditEvent.objects.filter(hospital_id=hospital.id, module_code="FR-WEB").order_by("-event_time")[:100]
        return api_success([{"id": str(e.id), "action": e.action, "resource_type": e.resource_type,
            "resource_id": str(e.resource_id or ""), "created_at": e.event_time} for e in events], request=request)


class PresentationPreview(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"GET": [("FR-WEB", "preview", PermissionAction.VIEW)]}

    def get(self, request, row_id):
        hospital = active_hospital_for_grant(request.active_grant)
        row = WebsitePresentation.objects.filter(id=row_id, hospital=hospital).first()
        if not row:
            raise serializers.ValidationError("Presentation not found.")
        return api_success(describe(row), request=request)


class DocumentCollection(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"GET": [("FR-WEB", "settings", PermissionAction.VIEW)],
                      "POST": [("FR-WEB", "media", PermissionAction.CONFIGURE)]}

    def get(self, request):
        from .models import WebsitePublicDocument
        hospital = active_hospital_for_grant(request.active_grant)
        rows = WebsitePublicDocument.objects.filter(hospital=hospital).defer("pdf").order_by("-created_at")
        return api_success([{"id": str(r.id), "label": r.label, "published": r.published} for r in rows], request=request)

    @transaction.atomic
    def post(self, request):
        from .models import WebsitePublicDocument
        from .public_documents import clean_public_pdf
        class Input(serializers.Serializer):
            label = serializers.CharField(max_length=160)
            file = serializers.FileField()
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        hospital = active_hospital_for_grant(request.active_grant)
        pdf = clean_public_pdf(data.validated_data["file"])
        row = WebsitePublicDocument.objects.create(hospital=hospital, label=data.validated_data["label"],
            pdf=pdf, created_by=request.user)
        record_audit_event(request=request, actor_user=request.user, actor_role_code=_role_code_for_request(request),
            action="web.document.created", module_code="FR-WEB", resource_type="WebsitePublicDocument",
            resource_id=row.id, after_snapshot={"published": False})
        return api_success({"id": str(row.id), "label": row.label, "published": False}, request=request, status=201)


class DocumentPublication(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"POST": [("FR-WEB", "media", PermissionAction.CONFIGURE)]}
    allowed_role_codes = ("R-01", "R-02")

    def post(self, request, document_id):
        check_portal_permission(request, required_permissions=[("FR-WEB", "page", PermissionAction.APPROVE)],
            allowed_workspaces=("administration",), audit_module_code="FR-WEB")
        from django.db import transaction
        from .models import WebsitePublicDocument
        class Input(serializers.Serializer):
            published = serializers.BooleanField()
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        if not data.validated_data["published"]:
            check_portal_permission(request, required_permissions=[("FR-WEB", "publication", PermissionAction.CANCEL)],
                allowed_workspaces=("administration",), audit_module_code="FR-WEB")
        hospital = active_hospital_for_grant(request.active_grant)
        with transaction.atomic():
            row = WebsitePublicDocument.objects.select_for_update().filter(id=document_id, hospital=hospital).first()
            if not row:
                raise serializers.ValidationError("Document not found.")
            row.published = data.validated_data["published"]
            row.save(update_fields=["published", "updated_at"])
            record_audit_event(request=request, actor_user=request.user, actor_role_code=_role_code_for_request(request),
                action="web.document.publication", module_code="FR-WEB", resource_type="WebsitePublicDocument",
                resource_id=row.id, after_snapshot={"published": row.published})
        return api_success({"id": str(row.id), "published": row.published}, request=request)


class PublicDocuments(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, document_id=None):
        from .models import WebsitePublicDocument
        from django.http import Http404
        hospital = resolve_hospital(required_status=404)
        rows = WebsitePublicDocument.objects.filter(hospital=hospital, published=True)
        if document_id is None:
            return api_success([{"id": str(r.id), "label": r.label} for r in rows.defer("pdf").order_by("label")], request=request)
        row = rows.filter(id=document_id).first()
        if not row:
            raise Http404
        response = HttpResponse(bytes(row.pdf), content_type="application/pdf")
        response["Content-Disposition"] = 'attachment; filename="hospital-information.pdf"'
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "no-store"
        return response


class DocumentPreview(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"GET": [("FR-WEB", "preview", PermissionAction.VIEW)]}

    def get(self, request, document_id):
        from .models import WebsitePublicDocument
        from django.http import Http404
        hospital = active_hospital_for_grant(request.active_grant)
        row = WebsitePublicDocument.objects.filter(id=document_id, hospital=hospital).first()
        if not row:
            raise Http404
        response = HttpResponse(bytes(row.pdf), content_type="application/pdf")
        response["Content-Disposition"] = 'attachment; filename="hospital-information.pdf"'
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        return response


class ContentVersions(APIView):
    permission_classes = [WebsitePortalPermission]
    permission_map = {"GET": [("FR-WEB", "history", PermissionAction.VIEW)],
                      "POST": [("FR-WEB", "publication", PermissionAction.REVERSE)]}
    allowed_role_codes = ("R-01", "R-02")

    def check_kind(self, request, kind, action):
        if kind not in ("page", "service"):
            raise serializers.ValidationError("Unknown content type.")
        check_portal_permission(request, required_permissions=[("FR-WEB", kind, action)],
            allowed_workspaces=("administration",), audit_module_code="FR-WEB")

    def get(self, request, kind, content_id):
        from .revisions import get_owner
        self.check_kind(request, kind, PermissionAction.VIEW)
        owner = get_owner(request, kind, content_id)
        return api_success([{"version": r.version, "content": r.content, "created_at": r.created_at}
            for r in owner.revisions.order_by("-version")], request=request)

    def post(self, request, kind, content_id):
        from .revisions import restore
        self.check_kind(request, kind, PermissionAction.UPDATE)
        class Input(serializers.Serializer):
            version = serializers.IntegerField(min_value=1)
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        owner = restore(request, kind, content_id, data.validated_data["version"])
        from .serializers import WebsitePageSerializer, WebsiteServiceHighlightSerializer
        schema = WebsitePageSerializer if kind == "page" else WebsiteServiceHighlightSerializer
        return api_success(schema(owner).data, request=request)


class PublicBrandingLogo(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, version_id):
        from django.http import Http404
        from apps.administration.presentation_models import DocumentPresentationVersion
        hospital = resolve_hospital(required_status=404)
        site = WebsitePresentation.objects.filter(hospital=hospital, kind="site", key="site", archived=False).first()
        if not site or not site.published or site.published.get("branding_version_id") != str(version_id):
            raise Http404
        row = DocumentPresentationVersion.objects.filter(id=version_id, hospital=hospital, kind="branding",
            enabled=True, logo_png__isnull=False).first()
        if not row:
            raise Http404
        response = HttpResponse(bytes(row.logo_png), content_type="image/png")
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "no-store"
        return response
