import io
import uuid
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image

from apps.audit.models import AuditEvent
from apps.website.tests import _setup_web_env, _data
from apps.website.models import WebsitePresentation

BASE = "/api/v1/website/"


def post(client, path, data):
    return client.post(BASE + path, data, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))


@pytest.mark.django_db
def test_published_page_edits_remain_private_until_republished():
    env = _setup_web_env()
    admin, anon = env["admin_client"], env["anon_client"]
    created = post(admin, "admin/pages/", {"slug": "test-about", "title_en": "Original"})
    assert created.status_code == 201, created.data
    key = _data(created)["id"]
    assert anon.get(BASE + "public/pages/test-about/").status_code == 404
    assert post(admin, f"admin/pages/{key}/publish/", {"action": "publish"}).status_code == 200
    edited = admin.patch(BASE + f"admin/pages/{key}/", {"title_en": "Pending"}, format="json")
    assert edited.status_code == 200 and _data(edited)["has_draft_changes"]
    assert _data(anon.get(BASE + "public/pages/test-about/"))["title_en"] == "Original"
    assert post(admin, f"admin/pages/{key}/publish/", {"action": "publish"}).status_code == 200
    assert _data(anon.get(BASE + "public/pages/test-about/"))["title_en"] == "Pending"
    assert post(admin, f"admin/pages/{key}/publish/", {"action": "unpublish"}).status_code == 200
    assert anon.get(BASE + "public/pages/test-about/").status_code == 404
    assert AuditEvent.objects.filter(module_code="FR-WEB", action="web.page.publish").exists()


@pytest.mark.django_db
def test_site_draft_publish_restore_and_access():
    env = _setup_web_env()
    admin, anon = env["admin_client"], env["anon_client"]
    path = "admin/presentations/"
    payload = {"kind": "site", "key": "site", "content": {"hero_title": "First", "hero_primary_cta_label": "Request visit"}}
    assert post(env["doc1_client"], path, payload).status_code == 403
    saved = post(admin, path, payload)
    assert saved.status_code == 200, saved.data
    key = _data(saved)["id"]
    assert _data(anon.get(BASE + "public/overview/"))["presentation"]["site"] is None
    assert post(admin, f"admin/presentations/{key}/transition/", {"action": "publish"}).status_code == 200
    assert _data(anon.get(BASE + "public/overview/"))["presentation"]["site"]["hero_title"] == "First"
    assert _data(anon.get(BASE + "public/overview/"))["presentation"]["site"]["hero_primary_cta_label"] == "Request visit"
    payload["content"] = {"hero_title": "Draft"}
    assert post(admin, path, payload).status_code == 200
    assert _data(anon.get(BASE + "public/overview/"))["presentation"]["site"]["hero_title"] == "First"
    history = _data(admin.get(BASE + f"admin/presentations/{key}/history/"))
    assert len(history) == 1
    assert post(admin, f"admin/presentations/{key}/transition/", {"action": "restore", "version": history[0]["version"]}).status_code == 200
    assert post(admin, f"admin/presentations/{key}/transition/", {"action": "unpublish"}).status_code == 200
    assert _data(anon.get(BASE + "public/overview/"))["presentation"]["site"] is None
    assert post(admin, f"admin/presentations/{key}/transition/", {"action": "archive"}).status_code == 200


@pytest.mark.django_db
def test_master_visibility_links_notices_and_plain_text():
    env = _setup_web_env()
    admin, anon = env["admin_client"], env["anon_client"]
    path = "admin/presentations/"
    dept = env["opd_dept"]
    payload = {"kind": "department", "key": str(dept.id), "content": {"description": "Public", "visible": True}}
    saved = post(admin, path, payload)
    assert saved.status_code == 200, saved.data
    key = _data(saved)["id"]
    assert post(admin, f"admin/presentations/{key}/transition/", {"action": "publish"}).status_code == 200
    assert any(d["id"] == str(dept.id) for d in _data(anon.get(BASE + "public/overview/"))["presentation"]["departments"])
    dept.is_active = False
    dept.save(update_fields=["is_active"])
    assert not _data(anon.get(BASE + "public/overview/"))["presentation"]["departments"]
    assert post(admin, path, {"kind": "site", "key": "site", "content": {
        "navigation": [{"label": "Bad", "href": "javascript:alert(1)"}]}}).status_code == 400
    assert post(admin, "admin/pages/", {"slug": "bad-section", "title_en": "Bad",
        "body_sections": [{"body": "<script>alert(1)</script>"}]}).status_code == 400
    notice = post(admin, path, {"kind": "announcement", "key": "expired", "content": {
        "title": "Synthetic notice", "body": "Test", "starts_at": (timezone.now()-timedelta(days=2)).isoformat(),
        "ends_at": (timezone.now()-timedelta(days=1)).isoformat()}})
    assert notice.status_code == 200, notice.data
    assert post(admin, "admin/presentations/" + _data(notice)["id"] + "/transition/", {"action": "publish"}).status_code == 200
    assert not _data(anon.get(BASE + "public/overview/"))["presentation"]["announcements"]


@pytest.mark.django_db
def test_public_media_requires_validation_and_publication():
    env = _setup_web_env()
    admin, anon = env["admin_client"], env["anon_client"]
    bad = admin.post(BASE + "admin/media/", {"label": "Invalid", "file": SimpleUploadedFile("x.png", b"not an image")}, format="multipart")
    assert bad.status_code == 400
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buf, "PNG")
    uploaded = admin.post(BASE + "admin/media/", {"label": "Synthetic logo",
        "file": SimpleUploadedFile("logo.png", buf.getvalue(), content_type="image/png")}, format="multipart")
    assert uploaded.status_code == 201, uploaded.data
    key = _data(uploaded)["id"]
    assert anon.get(BASE + f"public/media/{key}/").status_code == 404
    assert post(admin, f"admin/media/{key}/publish/", {"published": True}).status_code == 200
    assert anon.get(BASE + f"public/media/{key}/").status_code == 200
    assert post(admin, "admin/presentations/", {"kind": "site", "key": "site", "content": {"logo_id": key}}).status_code == 200
    row = WebsitePresentation.objects.get(kind="site", key="site")
    assert post(admin, f"admin/presentations/{row.id}/transition/", {"action": "publish"}).status_code == 200
    usage = _data(admin.get(BASE + "admin/media/"))[0]["usage"]
    assert any(entry["kind"] == "site" and entry["status"] == "published" for entry in usage)
    assert post(admin, f"admin/media/{key}/publish/", {"published": False}).status_code == 400


@pytest.mark.django_db
def test_page_image_and_settings_are_staged_and_protected():
    env = _setup_web_env()
    admin, anon = env["admin_client"], env["anon_client"]
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buf, "PNG")
    upload = admin.post(BASE + "admin/media/", {"label": "Test banner",
        "file": SimpleUploadedFile("banner.png", buf.getvalue(), content_type="image/png")}, format="multipart")
    image = _data(upload)["id"]
    assert post(admin, f"admin/media/{image}/publish/", {"published": True}).status_code == 200
    page = post(admin, "admin/pages/", {"slug": "test-banner", "title_en": "Banner", "hero_image_id": image})
    assert page.status_code == 201, page.data
    key = _data(page)["id"]
    assert post(admin, f"admin/pages/{key}/publish/", {"action": "publish"}).status_code == 200
    assert _data(anon.get(BASE + "public/pages/test-banner/"))["hero_image_url"].endswith(image + "/")
    assert post(admin, f"admin/media/{image}/publish/", {"published": False}).status_code == 400
    assert admin.patch(BASE + "admin/settings/", {"status": "published", "copyright_text": "First"}, format="json").status_code == 200
    assert env["it_client"].patch(BASE + "admin/settings/", {"status": "published"}, format="json").status_code == 403
    assert admin.patch(BASE + "admin/settings/", {"copyright_text": "Draft"}, format="json").status_code == 200
    assert _data(anon.get(BASE + "public/overview/"))["settings"]["copyright_text"] == "First"
    assert admin.patch(BASE + "admin/settings/", {"status": "published"}, format="json").status_code == 200
    assert _data(anon.get(BASE + "public/overview/"))["settings"]["copyright_text"] == "Draft"


@pytest.mark.django_db
def test_public_intake_rate_limit(monkeypatch):
    env = _setup_web_env()
    monkeypatch.setattr("apps.iam.security_controls.source_allowed", lambda *args: False)
    response = env["anon_client"].post(BASE + "public/enquiries/", {"full_name": "Synthetic",
        "mobile_number": "9848012345", "subject": "Test", "message": "Test"}, format="json")
    assert response.status_code == 429


@pytest.mark.django_db
def test_publication_permissions_are_separate_and_audit_is_scoped():
    from apps.iam.models import RolePermission
    env = _setup_web_env()
    admin = env["admin_client"]
    saved = post(admin, "admin/presentations/", {"kind": "site", "key": "site", "content": {"hero_title": "Synthetic"}})
    key = _data(saved)["id"]
    assert post(admin, f"admin/presentations/{key}/transition/", {"action": "publish"}).status_code == 200
    audit = admin.get(BASE + "admin/audit/")
    assert audit.status_code == 200, audit.data
    assert any(e["action"] == "web.presentation.publish" for e in _data(audit))
    RolePermission.objects.filter(permission__module_code="FR-WEB", permission__resource_code="publication",
                                  permission__action="cancel").delete()
    assert post(admin, f"admin/presentations/{key}/transition/", {"action": "unpublish"}).status_code == 403
    assert _data(env["anon_client"].get(BASE + "public/overview/"))["presentation"]["site"]["hero_title"] == "Synthetic"


@pytest.mark.django_db
def test_appointment_department_routing_is_enforced():
    from apps.website.tests import _publish_synthetic_directory
    env = _setup_web_env()
    _publish_synthetic_directory(env)
    admin, anon = env["admin_client"], env["anon_client"]
    configured = admin.patch(BASE + "admin/settings/", {"status": "published",
        "public_appointment_requests_enabled": True}, format="json")
    assert configured.status_code == 200
    saved = post(admin, "admin/presentations/", {"kind": "site", "key": "site",
        "content": {"appointment_department_ids": []}})
    assert saved.status_code == 200
    key = _data(saved)["id"]
    assert post(admin, f"admin/presentations/{key}/transition/", {"action": "publish"}).status_code == 200
    denied = post(anon, "public/appointment-requests/", {"requester_name": "Synthetic Visitor",
        "mobile_number": "9848011223", "department_id": str(env["opd_dept"].id),
        "preferred_date": (timezone.localdate()+timedelta(days=2)).isoformat(),
        "visit_reason": "Synthetic request", "consent_to_contact": True})
    assert denied.status_code == 409, denied.data


@pytest.mark.django_db
def test_public_documents_are_validated_and_published_explicitly():
    from pypdf import PdfWriter
    env = _setup_web_env()
    admin, anon = env["admin_client"], env["anon_client"]
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    uploaded = admin.post(BASE + "admin/documents/", {"label": "Synthetic guide",
        "file": SimpleUploadedFile("guide.pdf", buf.getvalue(), content_type="application/pdf")}, format="multipart")
    assert uploaded.status_code == 201, uploaded.data
    key = _data(uploaded)["id"]
    assert anon.get(BASE + f"public/documents/{key}/").status_code == 404
    assert post(admin, f"admin/documents/{key}/publish/", {"published": True}).status_code == 200
    response = anon.get(BASE + f"public/documents/{key}/")
    assert response.status_code == 200 and response["Content-Type"] == "application/pdf"
    assert "attachment" in response["Content-Disposition"]
    assert post(admin, f"admin/documents/{key}/publish/", {"published": False}).status_code == 200
    assert anon.get(BASE + f"public/documents/{key}/").status_code == 404
    writer.add_js("app.alert('synthetic test')")
    bad = io.BytesIO()
    writer.write(bad)
    rejected = admin.post(BASE + "admin/documents/", {"label": "Unsafe",
        "file": SimpleUploadedFile("unsafe.pdf", bad.getvalue(), content_type="application/pdf")}, format="multipart")
    assert rejected.status_code == 400


@pytest.mark.django_db
def test_public_availability_respects_operational_closures():
    from apps.website.tests import _publish_synthetic_directory, _next_weekday_date
    from apps.administration.closure_models import OperationalClosure
    env = _setup_web_env()
    _publish_synthetic_directory(env)
    day = _next_weekday_date(1)
    OperationalClosure.objects.create(hospital=env["hospital"], department=env["opd_dept"],
        date=day, reason="Synthetic closure", updated_by=env["admin_user"])
    response = env["anon_client"].get(BASE + f"public/doctors/{env['doc_profile_1'].id}/availability/", {"date": day.isoformat()})
    assert response.status_code == 409
    assert response.data["error"]["code"] == "DEPARTMENT_CLOSED"


@pytest.mark.django_db
def test_media_publication_requires_both_management_and_approval():
    from apps.iam.models import RolePermission
    env = _setup_web_env()
    RolePermission.objects.filter(permission__module_code="FR-WEB", permission__resource_code="page",
                                  permission__action="approve").delete()
    for path in ("media", "documents"):
        response = post(env["admin_client"], f"admin/{path}/{uuid.uuid4()}/publish/", {"published": True})
        assert response.status_code == 403


@pytest.mark.django_db
def test_public_specializations_are_explicitly_selected_and_active():
    from apps.administration.models import Specialization, DepartmentSpecialization
    env = _setup_web_env()
    admin, anon = env["admin_client"], env["anon_client"]
    specialty = Specialization.objects.create(code="SYNTH-SP", name="Synthetic specialty")
    DepartmentSpecialization.objects.create(department=env["opd_dept"], specialization=specialty)
    saved = post(admin, "admin/presentations/", {"kind": "department", "key": str(env["opd_dept"].id),
        "content": {"description": "Synthetic department", "specialization_ids": [str(specialty.id)]}})
    assert saved.status_code == 200, saved.data
    key = _data(saved)["id"]
    assert post(admin, f"admin/presentations/{key}/transition/", {"action": "publish"}).status_code == 200
    depts = _data(anon.get(BASE + "public/overview/"))["presentation"]["departments"]
    assert depts[0]["specializations"] == [{"id": str(specialty.id), "name": specialty.name}]
    specialty.is_active = False
    specialty.save(update_fields=["is_active"])
    assert _data(anon.get(BASE + "public/overview/"))["presentation"]["departments"][0]["specializations"] == []


@pytest.mark.django_db
@pytest.mark.parametrize("kind,collection,content", [
    ("page", "pages", {"slug": "synthetic-page", "title_en": "First page"}),
    ("service", "services", {"slug": "synthetic-service", "title_en": "First service", "description_en": "Synthetic"})
])
def test_published_versions_restore_to_draft_with_translations(kind, collection, content):
    env = _setup_web_env()
    admin, anon = env["admin_client"], env["anon_client"]
    content = {**content, "translations": {"hi": {"title_en": "Synthetic Hindi"}}}
    created = post(admin, f"admin/{collection}/", content)
    assert created.status_code == 201, created.data
    key = _data(created)["id"]
    assert post(admin, f"admin/{collection}/{key}/publish/", {"action": "publish"}).status_code == 200
    history = admin.get(BASE + f"admin/versions/{kind}/{key}/")
    assert history.status_code == 200, history.data
    version = _data(history)[0]["version"]
    edited = admin.patch(BASE + f"admin/{collection}/{key}/", {"title_en": "Second"}, format="json")
    assert edited.status_code == 200
    assert post(admin, f"admin/{collection}/{key}/publish/", {"action": "publish"}).status_code == 200
    restored = post(admin, f"admin/versions/{kind}/{key}/", {"version": version})
    assert restored.status_code == 200, restored.data
    public = anon.get(BASE + ("public/pages/synthetic-page/" if kind == "page" else "public/services/"))
    assert public.status_code == 200
    result = _data(public) if kind == "page" else _data(public)[0]
    assert result["title_en"] == "Second"
    assert result["translations"]["hi"]["title_en"] == "Synthetic Hindi"
    assert post(admin, f"admin/{collection}/{key}/publish/", {"action": "publish"}).status_code == 200
    public = anon.get(BASE + ("public/pages/synthetic-page/" if kind == "page" else "public/services/"))
    result = _data(public) if kind == "page" else _data(public)[0]
    assert result["title_en"].startswith("First")
    invalid = admin.patch(BASE + f"admin/{collection}/{key}/", {"translations": {"ur": {"title_en": "<script>"}}}, format="json")
    assert invalid.status_code == 400


@pytest.mark.django_db
def test_canonical_branding_logo_requires_explicit_publication():
    from apps.administration.presentation_models import DocumentPresentationVersion
    env = _setup_web_env()
    admin, anon = env["admin_client"], env["anon_client"]
    image = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(image, "PNG")
    brand = DocumentPresentationVersion.objects.create(hospital=env["hospital"], kind="branding", version=1,
        logo_png=image.getvalue(), reason="Synthetic", created_by=env["admin_user"])
    private = DocumentPresentationVersion.objects.create(hospital=env["hospital"], kind="invoice", version=1,
        logo_png=image.getvalue(), reason="Synthetic", created_by=env["admin_user"])
    assert anon.get(BASE + f"public/branding-logo/{brand.id}/").status_code == 404
    assert post(admin, "admin/presentations/", {"kind": "site", "key": "site",
        "content": {"branding_version_id": str(private.id)}}).status_code == 400
    saved = post(admin, "admin/presentations/", {"kind": "site", "key": "site",
        "content": {"branding_version_id": str(brand.id)}})
    assert saved.status_code == 200
    key = _data(saved)["id"]
    assert post(admin, f"admin/presentations/{key}/transition/", {"action": "publish"}).status_code == 200
    assert anon.get(BASE + f"public/branding-logo/{brand.id}/").status_code == 200
    assert anon.get(BASE + f"public/branding-logo/{private.id}/").status_code == 404
    assert post(admin, f"admin/presentations/{key}/transition/", {"action": "unpublish"}).status_code == 200
    assert anon.get(BASE + f"public/branding-logo/{brand.id}/").status_code == 404


@pytest.mark.django_db
def test_lksh_landing_defaults_until_content_is_published():
    env = _setup_web_env()
    anon, admin = env["anon_client"], env["admin_client"]
    initial = _data(anon.get(BASE + "public/overview/"))
    assert initial["legacy_defaults"] is True
    saved = post(admin, "admin/presentations/", {"kind": "site", "key": "site",
        "content": {"hero_title": "Published customization"}})
    assert saved.status_code == 200
    assert _data(anon.get(BASE + "public/overview/"))["legacy_defaults"] is True
    key = _data(saved)["id"]
    assert post(admin, f"admin/presentations/{key}/transition/", {"action": "publish"}).status_code == 200
    current = _data(anon.get(BASE + "public/overview/"))
    assert not current.get("legacy_defaults", False)
    assert current["presentation"]["site"]["hero_title"] == "Published customization"
