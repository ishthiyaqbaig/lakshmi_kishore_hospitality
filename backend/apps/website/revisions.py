"""Published CMS snapshots and controlled restoration to a draft."""
from uuid import UUID
from django.db import transaction
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from rest_framework import serializers
from .models import WebsiteContentRevision, WebsitePage, WebsiteServiceHighlight
from .services import resolve_hospital, _role_code_for_request

PAGE_FIELDS = ("hero_image_id", "page_type", "title_en", "title_te", "summary_en", "summary_te",
    "hero_badge_en", "hero_badge_te", "hero_title_en", "hero_title_te", "hero_subtitle_en",
    "hero_subtitle_te", "body_sections", "meta_title", "meta_description", "show_in_nav", "display_order", "translations")
SERVICE_FIELDS = ("image_id", "service_id", "department_id", "title_en", "title_te", "description_en",
    "description_te", "category_label", "icon_key", "is_featured", "display_order", "translations")


def snapshot(instance, version):
    page = isinstance(instance, WebsitePage)
    fields = PAGE_FIELDS if page else SERVICE_FIELDS
    content = {key: str(value) if isinstance(value, UUID) else value
               for key in fields for value in [getattr(instance, key)]}
    WebsiteContentRevision.objects.create(**({"page": instance} if page else {"service": instance}),
        version=version, content=content, actor=instance.updated_by)


def get_owner(request, kind, key, *, lock=False):
    model = WebsitePage if kind == "page" else WebsiteServiceHighlight
    qs = model.objects.filter(hospital=resolve_hospital(request), id=key)
    if lock:
        qs = qs.select_for_update()
    owner = qs.first()
    if not owner:
        raise serializers.ValidationError("Content not found.")
    return owner


@transaction.atomic
def restore(request, kind, key, version):
    from .serializers import WebsitePageUpdateSerializer, WebsiteServiceHighlightUpdateSerializer
    from .services import update_website_page, update_website_service
    owner = get_owner(request, kind, key, lock=True)
    revision = owner.revisions.filter(version=version).first()
    if not revision:
        raise serializers.ValidationError("Version not found.")
    schema = (WebsitePageUpdateSerializer if kind == "page" else WebsiteServiceHighlightUpdateSerializer)(
        data=revision.content, partial=True)
    schema.is_valid(raise_exception=True)
    if owner.status == "archived":
        if kind == "page" and owner.is_system_page:
            raise serializers.ValidationError("System pages cannot be restored from archive.")
        owner.status = "draft"
        owner.save(update_fields=["status", "updated_at"])
    result = (update_website_page if kind == "page" else update_website_service)(request, str(key), schema.validated_data)
    record_audit_event(request=request, actor_user=request.user, actor_role_code=_role_code_for_request(request),
        action="web." + kind + ".restored", module_code="FR-WEB", resource_type=type(owner).__name__,
        resource_id=owner.id, outcome=AuditOutcome.SUCCESS, after_snapshot={"restored_version": version, "version": result.version})
    return result
