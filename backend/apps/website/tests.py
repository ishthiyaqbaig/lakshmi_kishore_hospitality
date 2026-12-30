"""FR-WEB Hospital Website Management Section 12/13 backend & integration test suite."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import (
    Department,
    DocumentNumberSequence,
    ServiceCatalog,
)
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent, AuditOutcome
from apps.iam.management.commands.seed_demo import V4_PORTALS
from apps.iam.models import (
    AccountState,
    IdentityType,
    Permission,
    PermissionAction,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)
from apps.integration.models import IntegrationOutbox
from apps.notifications.models import Notification
from apps.website.models import (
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
from apps.website.serializers import (
    AdminAppointmentRequestDecideSerializer,
    AdminEnquiryUpdateSerializer,
    AdminPublicAppointmentRequestSerializer,
    AdminPublicEnquirySerializer,
    PublicAppointmentRequestCreateSerializer,
    PublicAppointmentRequestReceiptSerializer,
    PublicDepartmentSummarySerializer,
    PublicDoctorScheduleSerializer,
    PublicDoctorSerializer,
    PublicEnquiryCreateSerializer,
    PublicEnquiryReceiptSerializer,
    PublicHospitalContactSerializer,
    PublicOverviewSerializer,
    PublicServiceHighlightSerializer,
    PublicWebsitePageSerializer,
    PublicWebsitePageSummarySerializer,
    PublicWebsiteSettingsSerializer,
    WebsitePageCreateSerializer,
    WebsitePageSerializer,
    WebsitePageUpdateSerializer,
    WebsitePublishActionSerializer,
    WebsiteServiceHighlightCreateSerializer,
    WebsiteServiceHighlightSerializer,
    WebsiteServiceHighlightUpdateSerializer,
    WebsiteSettingsSerializer,
    WebsiteSettingsUpdateSerializer,
)

IST_ZONE = ZoneInfo("Asia/Kolkata")
PASSWORD = "synthetic-dev-password-only"


def _err_ctx(response) -> str:
    body = getattr(response, "data", None)
    if body is None:
        raw = getattr(response, "content", b"") or b""
        text = (
            raw.decode("utf-8", errors="replace")[:400]
            if isinstance(raw, (bytes, bytearray))
            else str(raw)[:400]
        )
    else:
        text = json.dumps(body, default=str)[:400]
    return f"status={response.status_code} body={text}"


def _data(response):
    body = getattr(response, "data", None)
    assert isinstance(body, dict) and "data" in body, _err_ctx(response)
    assert "meta" in body, _err_ctx(response)
    return body["data"]


def _next_weekday_date(weekday_iso: int):
    today = timezone.localdate()
    days_ahead = (weekday_iso - today.isoweekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return today + timedelta(days=days_ahead)


def _grant_perm(
    role: Role,
    module_code: str,
    resource_code: str,
    action: str,
    scope_type: str = ScopeType.HOSPITAL,
):
    perm, _ = Permission.objects.get_or_create(
        module_code=module_code,
        resource_code=resource_code,
        action=action,
    )
    RolePermission.objects.get_or_create(
        role=role,
        permission=perm,
        scope_type=scope_type,
    )
    return perm


def _setup_web_env():
    fx = seed_appointment_fixtures()
    hospital = fx["hospital"]
    hospital.address_line = "MG Road, Labbipet"
    hospital.district = "NTR District"
    hospital.state = "Andhra Pradesh"
    hospital.pin_code = "520010"
    hospital.contact_number = "08662400100"
    hospital.emergency_number = "08662400911"
    hospital.email = "care@lksh-demo.example"
    hospital.website = "https://lksh-demo.example"
    hospital.save()

    now = timezone.now()
    r01, _ = Role.objects.get_or_create(
        code="R-01",
        defaults={"name": "Hospital Administrator", "is_system_role": True},
    )
    r05 = Role.objects.get(code="R-05")
    r16, _ = Role.objects.get_or_create(
        code="R-16",
        defaults={"name": "IT Administrator", "is_system_role": True},
    )

    for res, act in (
        ("page", PermissionAction.VIEW),
        ("page", PermissionAction.CREATE),
        ("page", PermissionAction.UPDATE),
        ("page", PermissionAction.APPROVE),
        ("service", PermissionAction.VIEW),
        ("service", PermissionAction.CREATE),
        ("service", PermissionAction.UPDATE),
        ("service", PermissionAction.APPROVE),
        ("settings", PermissionAction.VIEW),
        ("settings", PermissionAction.CONFIGURE),
        ("preview", PermissionAction.VIEW),
        ("publication", PermissionAction.CANCEL),
        ("publication", PermissionAction.REVERSE),
        ("media", PermissionAction.CONFIGURE),
        ("history", PermissionAction.VIEW),
        ("audit", PermissionAction.VIEW),
        ("enquiry", PermissionAction.VIEW),
        ("enquiry", PermissionAction.UPDATE),
        ("appointment_request", PermissionAction.VIEW),
        ("appointment_request", PermissionAction.APPROVE),
    ):
        _grant_perm(r01, "FR-WEB", res, act, ScopeType.HOSPITAL)

    for res, act in (
        ("page", PermissionAction.VIEW),
        ("page", PermissionAction.CREATE),
        ("page", PermissionAction.UPDATE),
        ("service", PermissionAction.VIEW),
        ("service", PermissionAction.CREATE),
        ("service", PermissionAction.UPDATE),
        ("settings", PermissionAction.VIEW),
        ("settings", PermissionAction.CONFIGURE),
    ):
        _grant_perm(r16, "FR-WEB", res, act, ScopeType.HOSPITAL)

    for res, act in (
        ("enquiry", PermissionAction.VIEW),
        ("enquiry", PermissionAction.UPDATE),
        ("appointment_request", PermissionAction.VIEW),
        ("appointment_request", PermissionAction.APPROVE),
    ):
        _grant_perm(r05, "FR-WEB", res, act, ScopeType.HOSPITAL)

    adm_portal = next(p for p in V4_PORTALS if p["slug"] == "administration")
    ws_adm, _ = Workspace.objects.get_or_create(
        slug="administration",
        defaults={
            "portal_index": adm_portal["index"],
            "name": adm_portal["name"],
            "audience": adm_portal["audience"],
            "accent_hex": adm_portal["accent"],
            "requires_grant": adm_portal["requires_grant"],
            "is_enabled": True,
        },
    )

    adm_dept, _ = Department.objects.get_or_create(
        code="ADM",
        defaults={
            "hospital": hospital,
            "name": "Hospital Administration",
            "is_clinical": False,
            "allows_appointments": False,
            "is_active": True,
        },
    )

    admin_user = User.objects.create_user(
        username=f"webadm_{uuid.uuid4().hex[:6]}",
        password=PASSWORD,
        first_name="Web",
        last_name="Admin",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    adm_role = UserRole.objects.create(
        user=admin_user,
        role=r01,
        department=adm_dept,
        valid_from=now,
        assigned_by=admin_user,
        is_active=True,
    )
    adm_grant = WorkspaceGrant.objects.create(
        user_role=adm_role,
        workspace=ws_adm,
        valid_from=now,
        approved_by=admin_user,
    )

    it_user = User.objects.create_user(
        username=f"webit_{uuid.uuid4().hex[:6]}",
        password=PASSWORD,
        first_name="Web",
        last_name="Editor",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    it_role = UserRole.objects.create(
        user=it_user,
        role=r16,
        department=adm_dept,
        valid_from=now,
        assigned_by=admin_user,
        is_active=True,
    )
    it_grant = WorkspaceGrant.objects.create(
        user_role=it_role,
        workspace=ws_adm,
        valid_from=now,
        approved_by=admin_user,
    )

    def _client_for(user: User, grant: WorkspaceGrant) -> APIClient:
        cli = APIClient()
        _attach_session(cli, user, grant)
        return cli

    return {
        **fx,
        "hospital": hospital,
        "adm_dept": adm_dept,
        "admin_user": admin_user,
        "adm_grant": adm_grant,
        "it_user": it_user,
        "it_grant": it_grant,
        "client_for": _client_for,
        "anon_client": APIClient(),
        "admin_client": _client_for(admin_user, adm_grant),
        "it_client": _client_for(it_user, it_grant),
        "rec_client": _client_for(fx["rec_user"], fx["rec_grant"]),
        "doc1_client": _client_for(fx["doc_user_1"], fx["doc1_grant"]),
        "pat_client": _client_for(fx["pat_user"], fx["pat_grant"]),
    }


def _publish_synthetic_directory(env):
    """Explicitly approve the synthetic public directory for public workflow tests."""
    admin = env["admin_client"]
    base = "/api/v1/website/admin/presentations/"
    entries = [
        ("department", str(env["opd_dept"].id), {"description": "Synthetic department", "visible": True}),
        ("doctor", str(env["doc_profile_1"].id), {"display_name": "Synthetic Doctor",
            "visible": True, "booking_enabled": True, "show_schedule": True}),
    ]
    for kind, key, content in entries:
        response = admin.post(base, {"kind": kind, "key": key, "content": content}, format="json")
        assert response.status_code == 200, _err_ctx(response)
        published = admin.post(base + str(_data(response)["id"]) + "/transition/",
            {"action": "publish"}, format="json")
        assert published.status_code == 200, _err_ctx(published)


@pytest.mark.django_db
def test_web_models_non_deletable_constraints_and_serializers():
    env = _setup_web_env()
    now = timezone.now()

    page = WebsitePage.objects.create(
        hospital=env["hospital"],
        slug="test-page",
        page_type=WebsitePageType.CUSTOM,
        title_en="Test Page",
        created_by=env["admin_user"],
    )
    with pytest.raises(PermissionError):
        page.delete()
    with pytest.raises(PermissionError):
        WebsitePage.objects.filter(id=page.id).delete()

    svc = WebsiteServiceHighlight.objects.create(
        hospital=env["hospital"],
        slug="test-svc",
        title_en="OPD Consult",
        description_en="General outpatient consultation",
        created_by=env["admin_user"],
    )
    with pytest.raises(PermissionError):
        svc.delete()
    with pytest.raises(PermissionError):
        WebsiteServiceHighlight.objects.filter(id=svc.id).delete()

    ws_cfg = WebsiteSettings.objects.create(
        hospital=env["hospital"],
        copyright_text=env["hospital"].hospital_name,
        updated_by=env["admin_user"],
    )
    with pytest.raises(PermissionError):
        ws_cfg.delete()
    with pytest.raises(PermissionError):
        WebsiteSettings.objects.filter(id=ws_cfg.id).delete()

    enq = PublicEnquiry.objects.create(
        enquiry_number=f"WEQ-{uuid.uuid4().hex[:8].upper()}",
        hospital=env["hospital"],
        full_name="Ramesh Babu",
        mobile_number="9848011223",
        subject="OPD timings",
        message="Need general medicine timings.",
    )
    with pytest.raises(PermissionError):
        enq.delete()
    with pytest.raises(PermissionError):
        PublicEnquiry.objects.filter(id=enq.id).delete()

    apt_req = PublicAppointmentRequest.objects.create(
        request_number=f"WAR-{uuid.uuid4().hex[:8].upper()}",
        hospital=env["hospital"],
        department=env["opd_dept"],
        requester_name="Sita Devi",
        mobile_number="9848011224",
        preferred_date=timezone.localdate() + timedelta(days=1),
        visit_reason="Fever evaluation",
        consent_to_contact=True,
    )
    with pytest.raises(PermissionError):
        apt_req.delete()
    with pytest.raises(PermissionError):
        PublicAppointmentRequest.objects.filter(id=apt_req.id).delete()

    with pytest.raises(IntegrityError), transaction.atomic():
        WebsitePage.objects.create(
            hospital=env["hospital"],
            slug="",
            title_en="Invalid",
            created_by=env["admin_user"],
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        WebsitePage.objects.create(
            hospital=env["hospital"],
            slug="pub-no-meta",
            title_en="Missing Meta",
            status=WebsiteContentStatus.PUBLISHED,
            published_at=None,
            created_by=env["admin_user"],
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        PublicAppointmentRequest.objects.create(
            request_number=f"WAR-{uuid.uuid4().hex[:8].upper()}",
            hospital=env["hospital"],
            department=env["opd_dept"],
            requester_name="No Consent",
            mobile_number="9848011225",
            preferred_date=(now + timedelta(days=1)).date(),
            visit_reason="Checkup",
            consent_to_contact=False,
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        PublicEnquiry.objects.create(
            enquiry_number=f"WEQ-{uuid.uuid4().hex[:8].upper()}",
            hospital=env["hospital"],
            full_name="",
            mobile_number="9848011226",
            subject="Subject",
            message="Body",
        )

    for cls in (
        PublicHospitalContactSerializer,
        PublicWebsiteSettingsSerializer,
        PublicWebsitePageSummarySerializer,
        PublicWebsitePageSerializer,
        PublicServiceHighlightSerializer,
        PublicDoctorScheduleSerializer,
        PublicDoctorSerializer,
        PublicDepartmentSummarySerializer,
        PublicOverviewSerializer,
        PublicEnquiryCreateSerializer,
        PublicEnquiryReceiptSerializer,
        PublicAppointmentRequestCreateSerializer,
        PublicAppointmentRequestReceiptSerializer,
        WebsitePageSerializer,
        WebsitePageCreateSerializer,
        WebsitePageUpdateSerializer,
        WebsitePublishActionSerializer,
        WebsiteServiceHighlightSerializer,
        WebsiteServiceHighlightCreateSerializer,
        WebsiteServiceHighlightUpdateSerializer,
        WebsiteSettingsSerializer,
        WebsiteSettingsUpdateSerializer,
        AdminPublicEnquirySerializer,
        AdminEnquiryUpdateSerializer,
        AdminPublicAppointmentRequestSerializer,
        AdminAppointmentRequestDecideSerializer,
    ):
        assert len(cls().fields) > 0


@pytest.mark.django_db
def test_web_cms_draft_isolation_publication_rbac_audit_and_outbox():
    env = _setup_web_env()
    anon = env["anon_client"]
    admin_cli = env["admin_client"]
    it_cli = env["it_client"]
    doc_cli = env["doc1_client"]
    pat_cli = env["pat_client"]

    # Unauthorized roles rejected
    assert doc_cli.get("/api/v1/website/admin/pages/").status_code == 403
    assert pat_cli.get("/api/v1/website/admin/pages/").status_code == 403

    # R-16 IT Admin creates draft page with idempotency
    page_key = f"web-pg-{uuid.uuid4()}"
    page_payload = {
        "slug": "emergency-care",
        "page_type": WebsitePageType.CUSTOM,
        "title_en": "24x7 Emergency & Trauma Care",
        "title_te": "24x7 అత్యవసర మరియు ట్రామా సేవలు",
        "summary_en": "Immediate triage and stabilization.",
        "body_sections": [{"heading": "Triage", "body": "24-hour emergency desk."}],
        "show_in_nav": True,
        "display_order": 4,
    }
    p_create = it_cli.post(
        "/api/v1/website/admin/pages/",
        page_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=page_key,
    )
    assert p_create.status_code == 201, _err_ctx(p_create)
    page_data = _data(p_create)
    page_id = str(page_data["id"])
    assert page_data["status"] == WebsiteContentStatus.DRAFT

    p_replay = it_cli.post(
        "/api/v1/website/admin/pages/",
        page_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=page_key,
    )
    assert p_replay.status_code == 200, _err_ctx(p_replay)
    assert str(_data(p_replay)["id"]) == page_id

    p_mismatch = it_cli.post(
        "/api/v1/website/admin/pages/",
        {**page_payload, "title_en": "Mismatch Title"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=page_key,
    )
    assert p_mismatch.status_code == 409, _err_ctx(p_mismatch)

    # Draft page is hidden from anonymous public readers
    assert anon.get("/api/v1/website/public/pages/emergency-care/").status_code == 404

    # IT Admin updates draft, cannot approve publication without R-01/R-02 APPROVE permission
    p_patch = it_cli.patch(
        f"/api/v1/website/admin/pages/{page_id}/",
        {"summary_en": "Immediate clinical emergency stabilization."},
        format="json",
    )
    assert p_patch.status_code == 200, _err_ctx(p_patch)
    assert _data(p_patch)["version"] == 2

    it_pub = it_cli.post(
        f"/api/v1/website/admin/pages/{page_id}/publish/",
        {"action": "publish"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"it-pub-{uuid.uuid4()}",
    )
    assert it_pub.status_code == 403, _err_ctx(it_pub)

    # R-01 Admin publishes page -> public endpoint exposes non-internal projection
    adm_pub = admin_cli.post(
        f"/api/v1/website/admin/pages/{page_id}/publish/",
        {"action": "publish"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"adm-pub-{uuid.uuid4()}",
    )
    assert adm_pub.status_code == 200, _err_ctx(adm_pub)
    assert _data(adm_pub)["status"] == WebsiteContentStatus.PUBLISHED
    assert AuditEvent.objects.filter(
        module_code="FR-WEB", action="web.page.publish", outcome=AuditOutcome.SUCCESS
    ).exists()
    assert IntegrationOutbox.objects.filter(
        event_type="web.page.published.v1", aggregate_id=page_id
    ).exists()

    pub_res = anon.get("/api/v1/website/public/pages/emergency-care/")
    assert pub_res.status_code == 200, _err_ctx(pub_res)
    pub_page = _data(pub_res)
    assert pub_page["slug"] == "emergency-care"
    assert "created_by" not in pub_page
    assert "published_by" not in pub_page

    # Unpublishing hides page from public immediately
    adm_unpub = admin_cli.post(
        f"/api/v1/website/admin/pages/{page_id}/publish/",
        {"action": "unpublish"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"adm-unpub-{uuid.uuid4()}",
    )
    assert adm_unpub.status_code == 200, _err_ctx(adm_unpub)
    assert anon.get("/api/v1/website/public/pages/emergency-care/").status_code == 404

    # Settings PATCH works and preserves HospitalProfile authority
    cfg_patch = admin_cli.patch(
        "/api/v1/website/admin/settings/",
        {
            "consultation_hours_en": "Mon-Sat 08:30-19:30 IST",
            "status": WebsiteContentStatus.PUBLISHED,
        },
        format="json",
    )
    assert cfg_patch.status_code == 200, _err_ctx(cfg_patch)
    cfg_data = _data(cfg_patch)
    assert cfg_data["consultation_hours_en"] == "Mon-Sat 08:30-19:30 IST"
    assert cfg_data["hospital_contact"]["hospital_name"] == env["hospital"].hospital_name


@pytest.mark.django_db
def test_web_public_discovery_doctors_services_availability_and_no_phi():
    env = _setup_web_env()
    _publish_synthetic_directory(env)
    anon = env["anon_client"]
    admin_cli = env["admin_client"]

    # Publish settings and pages
    cfg_res = admin_cli.patch(
        "/api/v1/website/admin/settings/",
        {"consultation_hours_en": "Mon-Sat 09:00-18:00 IST", "status": WebsiteContentStatus.PUBLISHED},
        format="json",
    )
    assert cfg_res.status_code == 200, _err_ctx(cfg_res)
    p_res = admin_cli.post(
        "/api/v1/website/admin/pages/",
        {
            "slug": "about",
            "page_type": WebsitePageType.ABOUT,
            "title_en": "About NextCare Hospital",
            "title_te": "నెక్స్ట్‌కేర్ ఆసుపత్రి గురించి",
            "summary_en": "Coordinated multispeciality clinical services.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pg-about-{uuid.uuid4()}",
    )
    assert p_res.status_code == 201, _err_ctx(p_res)
    pub_about_res = admin_cli.post(
        f"/api/v1/website/admin/pages/{_data(p_res)['id']}/publish/",
        {"action": "publish"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pub-about-{uuid.uuid4()}",
    )
    assert pub_about_res.status_code == 200, _err_ctx(pub_about_res)

    # Create active published service highlight + highlight linked to inactive ServiceCatalog
    s1 = admin_cli.post(
        "/api/v1/website/admin/services/",
        {
            "slug": "general-medicine-opd",
            "service_id": str(env["svc_gen"].id),
            "department_id": str(env["opd_dept"].id),
            "title_en": "General Medicine Outpatient",
            "description_en": "Primary adult consultations and follow-up clinics.",
            "is_featured": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"svc1-{uuid.uuid4()}",
    )
    assert s1.status_code == 201, _err_ctx(s1)
    pub_s1_res = admin_cli.post(
        f"/api/v1/website/admin/services/{_data(s1)['id']}/publish/",
        {"action": "publish"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pub-svc1-{uuid.uuid4()}",
    )
    assert pub_s1_res.status_code == 200, _err_ctx(pub_s1_res)

    inactive_svc = ServiceCatalog.objects.create(
        service_code="ARCHIVED-SVC",
        name="Archived Service",
        service_category="CONSULTATION",
        department=env["opd_dept"],
        is_active=True,
    )
    s2 = admin_cli.post(
        "/api/v1/website/admin/services/",
        {
            "slug": "retired-clinic",
            "service_id": str(inactive_svc.id),
            "department_id": str(env["opd_dept"].id),
            "title_en": "Retired Clinic",
            "description_en": "Should disappear when inactive.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"svc2-{uuid.uuid4()}",
    )
    assert s2.status_code == 201, _err_ctx(s2)
    pub_s2_res = admin_cli.post(
        f"/api/v1/website/admin/services/{_data(s2)['id']}/publish/",
        {"action": "publish"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pub-svc2-{uuid.uuid4()}",
    )
    assert pub_s2_res.status_code == 200, _err_ctx(pub_s2_res)
    inactive_svc.is_active = False
    inactive_svc.save(update_fields=["is_active"])

    # Disable booking on doc_profile_2 to verify public exclusion
    env["doc_profile_2"].is_available_for_booking = False
    env["doc_profile_2"].save(update_fields=["is_available_for_booking"])

    ov = anon.get("/api/v1/website/public/overview/")
    assert ov.status_code == 200, _err_ctx(ov)
    ov_data = _data(ov)
    assert ov_data["hospital"]["contact_number"] == "08662400100"
    assert ov_data["hospital"]["emergency_number"] == "08662400911"
    assert ov_data["available_doctors_count"] == 1
    assert [p["slug"] for p in ov_data["navigation_pages"]] == ["about"]
    assert [s["slug"] for s in ov_data["featured_services"]] == ["general-medicine-opd"]

    pages_res = anon.get("/api/v1/website/public/pages/")
    assert pages_res.status_code == 200, _err_ctx(pages_res)
    assert pages_res.data["meta"]["pagination"]["count"] == 1

    svc_res = anon.get("/api/v1/website/public/services/")
    assert svc_res.status_code == 200, _err_ctx(svc_res)
    assert [s["slug"] for s in _data(svc_res)] == ["general-medicine-opd"]

    doc_res = anon.get("/api/v1/website/public/doctors/")
    assert doc_res.status_code == 200, _err_ctx(doc_res)
    doc_items = _data(doc_res)
    assert len(doc_items) == 1
    assert str(doc_items[0]["id"]) == str(env["doc_profile_1"].id)
    assert "email" not in doc_items[0]
    assert "username" not in doc_items[0]
    assert len(doc_items[0]["schedules"]) >= 1

    monday = _next_weekday_date(1)
    avail_res = anon.get(
        f"/api/v1/website/public/doctors/{env['doc_profile_1'].id}/availability/",
        {"date": monday.isoformat()},
    )
    assert avail_res.status_code == 200, _err_ctx(avail_res)
    avail_data = _data(avail_res)
    assert len(avail_data["slots"]) > 0
    assert "patient_id" not in avail_data["slots"][0]

    hidden_doc_avail = anon.get(
        f"/api/v1/website/public/doctors/{env['doc_profile_2'].id}/availability/",
        {"date": monday.isoformat()},
    )
    assert hidden_doc_avail.status_code == 404, _err_ctx(hidden_doc_avail)


@pytest.mark.django_db
def test_web_public_enquiry_and_appointment_request_intake_triage_and_gates():
    env = _setup_web_env()
    _publish_synthetic_directory(env)
    anon = env["anon_client"]
    admin_cli = env["admin_client"]
    rec_cli = env["rec_client"]

    # 1. Fail-closed 424 gates when disabled in WebsiteSettings
    dis_cfg = admin_cli.patch(
        "/api/v1/website/admin/settings/",
        {
            "status": WebsiteContentStatus.PUBLISHED,
            "public_enquiries_enabled": False,
            "public_appointment_requests_enabled": False,
        },
        format="json",
    )
    assert dis_cfg.status_code == 200, _err_ctx(dis_cfg)
    disabled_enq = anon.post(
        "/api/v1/website/public/enquiries/",
        {
            "full_name": "Kiran Kumar",
            "mobile_number": "9848011223",
            "subject": "Hours",
            "message": "OPD hours?",
        },
        format="json",
    )
    assert disabled_enq.status_code == 424, _err_ctx(disabled_enq)
    assert disabled_enq.data["error"]["code"] == "PUBLIC_ENQUIRY_DISABLED"

    disabled_apt = anon.post(
        "/api/v1/website/public/appointment-requests/",
        {
            "requester_name": "Kiran Kumar",
            "mobile_number": "9848011223",
            "department_id": str(env["opd_dept"].id),
            "preferred_date": (timezone.localdate() + timedelta(days=2)).isoformat(),
            "visit_reason": "Routine consult",
            "consent_to_contact": True,
        },
        format="json",
    )
    assert disabled_apt.status_code == 424, _err_ctx(disabled_apt)
    assert disabled_apt.data["error"]["code"] == "PUBLIC_APPOINTMENT_REQUEST_DISABLED"

    # Re-enable public forms
    en_cfg = admin_cli.patch(
        "/api/v1/website/admin/settings/",
        {
            "status": WebsiteContentStatus.PUBLISHED,
            "public_enquiries_enabled": True,
            "public_appointment_requests_enabled": True,
        },
        format="json",
    )
    assert en_cfg.status_code == 200, _err_ctx(en_cfg)

    # 2. Enquiry validation, idempotent replay/mismatch, notification & Reception resolution
    bad_mobile = anon.post(
        "/api/v1/website/public/enquiries/",
        {
            "full_name": "Bad Phone",
            "mobile_number": "123",
            "subject": "Hours",
            "message": "Invalid phone test",
        },
        format="json",
    )
    assert bad_mobile.status_code == 400, _err_ctx(bad_mobile)

    enq_key = f"pub-enq-{uuid.uuid4()}"
    enq_payload = {
        "full_name": "Vamsi Krishna",
        "mobile_number": "9848012345",
        "email": "vamsi@example.invalid",
        "enquiry_type": EnquiryType.SERVICE_INFO,
        "department_id": str(env["opd_dept"].id),
        "subject": "Cardiology & OPD Consultation",
        "message": "Please call back with OPD consultation timings.",
        "preferred_language": "te",
    }
    enq_res = anon.post(
        "/api/v1/website/public/enquiries/",
        enq_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=enq_key,
    )
    assert enq_res.status_code == 201, _err_ctx(enq_res)
    enq_data = _data(enq_res)
    enq_id = str(enq_data["id"])
    assert enq_data["enquiry_number"].startswith("WEQ-")
    assert enq_data["status"] == EnquiryStatus.NEW
    assert IntegrationOutbox.objects.filter(
        event_type="web.enquiry.submitted.v1", aggregate_id=enq_id
    ).exists()
    assert Notification.objects.filter(
        recipient_user=env["rec_user"],
        module_code="FR-WEB",
        resource_id=enq_id,
        event_type="web.enquiry_received",
    ).exists()

    enq_replay = anon.post(
        "/api/v1/website/public/enquiries/",
        enq_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=enq_key,
    )
    assert enq_replay.status_code == 200, _err_ctx(enq_replay)
    assert str(_data(enq_replay)["id"]) == enq_id

    enq_mismatch = anon.post(
        "/api/v1/website/public/enquiries/",
        {**enq_payload, "subject": "Tampered"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=enq_key,
    )
    assert enq_mismatch.status_code == 409, _err_ctx(enq_mismatch)

    enq_list = rec_cli.get("/api/v1/website/admin/enquiries/")
    assert enq_list.status_code == 200, _err_ctx(enq_list)
    assert enq_list.data["meta"]["pagination"]["count"] == 1

    enq_resolve = rec_cli.post(
        f"/api/v1/website/admin/enquiries/{enq_id}/update/",
        {
            "status": EnquiryStatus.RESOLVED,
            "assigned_to_id": str(env["rec_user"].id),
            "resolution_notes": "Called back and shared OPD schedule.",
        },
        format="json",
    )
    assert enq_resolve.status_code == 200, _err_ctx(enq_resolve)
    assert _data(enq_resolve)["status"] == EnquiryStatus.RESOLVED

    # 3. Appointment request validation, doctor-department scope, notification & Reception conversion
    no_consent = anon.post(
        "/api/v1/website/public/appointment-requests/",
        {
            "requester_name": "Lakshmi Prasad",
            "mobile_number": "9848055443",
            "department_id": str(env["opd_dept"].id),
            "preferred_date": (timezone.localdate() + timedelta(days=2)).isoformat(),
            "visit_reason": "Follow-up",
            "consent_to_contact": False,
        },
        format="json",
    )
    assert no_consent.status_code == 400, _err_ctx(no_consent)

    wrong_doc = anon.post(
        "/api/v1/website/public/appointment-requests/",
        {
            "requester_name": "Lakshmi Prasad",
            "mobile_number": "9848055443",
            "department_id": str(env["opd_dept"].id),
            "doctor_id": str(env["doc_profile_2"].id),
            "preferred_date": (timezone.localdate() + timedelta(days=2)).isoformat(),
            "visit_reason": "Department mismatch",
            "consent_to_contact": True,
        },
        format="json",
    )
    assert wrong_doc.status_code == 409, _err_ctx(wrong_doc)
    assert wrong_doc.data["error"]["code"] == "DOCTOR_NOT_BOOKABLE"

    monday = _next_weekday_date(1)
    apt_req_res = anon.post(
        "/api/v1/website/public/appointment-requests/",
        {
            "requester_name": "Lakshmi Prasad",
            "mobile_number": "9848055443",
            "department_id": str(env["opd_dept"].id),
            "doctor_id": str(env["doc_profile_1"].id),
            "preferred_date": monday.isoformat(),
            "preferred_slot_note": "Morning 09:00-10:00",
            "visit_reason": "Persistent cough evaluation",
            "consent_to_contact": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pub-apt-{uuid.uuid4()}",
    )
    assert apt_req_res.status_code == 201, _err_ctx(apt_req_res)
    apt_req_data = _data(apt_req_res)
    req_id = str(apt_req_data["id"])
    assert apt_req_data["request_number"].startswith("WAR-")
    assert apt_req_data["status"] == PublicAppointmentRequestStatus.PENDING_REVIEW
    assert Notification.objects.filter(
        recipient_user=env["rec_user"],
        module_code="FR-WEB",
        resource_id=req_id,
        event_type="apt.requested",
    ).exists()

    # Converting without linked canonical Appointment fails 422
    bad_conv = rec_cli.post(
        f"/api/v1/website/admin/appointment-requests/{req_id}/decide/",
        {"decision": PublicAppointmentRequestStatus.CONVERTED},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"conv-bad-{uuid.uuid4()}",
    )
    assert bad_conv.status_code == 422, _err_ctx(bad_conv)

    # Book real FR-APT appointment via Reception and convert website request
    start_at = datetime(monday.year, monday.month, monday.day, 9, 0, tzinfo=IST_ZONE)
    book_res = rec_cli.post(
        "/api/v1/appointments/",
        {
            "patient_id": str(env["patient_1"].id),
            "doctor_id": str(env["doc_profile_1"].id),
            "department_id": str(env["opd_dept"].id),
            "start_at": start_at.isoformat(),
            "visit_type": "new",
            "booking_source": "phone",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"rec-book-{uuid.uuid4()}",
    )
    assert book_res.status_code == 201, _err_ctx(book_res)
    appt_id = str(_data(book_res)["id"])

    mismatched = PublicAppointmentRequest.objects.get(pk=req_id)
    mismatched.pk = uuid.uuid4()
    mismatched.request_number = "WAR-MISMATCH"
    mismatched.idempotency_key = "web-mismatch"
    mismatched.doctor = env["doc_profile_2"]
    mismatched.department = mismatched.doctor.department
    mismatched.save(force_insert=True)
    wrong = rec_cli.post(
        f"/api/v1/website/admin/appointment-requests/{mismatched.pk}/decide/",
        {"decision": PublicAppointmentRequestStatus.CONVERTED, "converted_appointment_id": appt_id},
        format="json", HTTP_IDEMPOTENCY_KEY="wrong-appointment",
    )
    assert wrong.status_code == 409, wrong.content
    mismatched.refresh_from_db()
    assert mismatched.converted_appointment_id is None

    good_conv = rec_cli.post(
        f"/api/v1/website/admin/appointment-requests/{req_id}/decide/",
        {
            "decision": PublicAppointmentRequestStatus.CONVERTED,
            "converted_appointment_id": appt_id,
            "handling_notes": "Confirmed phone callback & booked 09:00 slot.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"conv-ok-{uuid.uuid4()}",
    )
    assert good_conv.status_code == 200, _err_ctx(good_conv)
    conv_data = _data(good_conv)
    assert conv_data["status"] == PublicAppointmentRequestStatus.CONVERTED
    assert str(conv_data["converted_appointment"]) == appt_id
    relink = rec_cli.post(
        f"/api/v1/website/admin/appointment-requests/{req_id}/decide/",
        {"decision": PublicAppointmentRequestStatus.CONVERTED,
         "converted_appointment_id": str(uuid.uuid4())},
        format="json", HTTP_IDEMPOTENCY_KEY="website-relink-denied",
    )
    assert relink.status_code == 409
    assert PublicAppointmentRequest.objects.get(pk=req_id).converted_appointment_id == uuid.UUID(appt_id)


@pytest.mark.django_db(transaction=True)
def test_web_transaction_rollback_and_concurrency_safety(monkeypatch):
    env = _setup_web_env()
    _publish_synthetic_directory(env)
    configured = env["admin_client"].patch("/api/v1/website/admin/settings/",
        {"status": WebsiteContentStatus.PUBLISHED, "public_enquiries_enabled": True,
         "public_appointment_requests_enabled": True}, format="json")
    assert configured.status_code == 200, _err_ctx(configured)
    anon = env["anon_client"]

    # 1. Transaction rollback: outbox failure returns canonical 500 and rolls back enquiry,
    #    sequence, outbox, audit, notification, and idempotency state.
    monkeypatch.setattr(
        "apps.website.services._emit_web_outbox",
        Mock(side_effect=RuntimeError("Outbox DB failure")),
    )
    before_enq_count = PublicEnquiry.objects.count()
    before_outbox_count = IntegrationOutbox.objects.count()
    before_audit_count = AuditEvent.objects.exclude(action="sys.operational_failure").count()
    before_notif_count = Notification.objects.count()
    before_seq = DocumentNumberSequence.objects.filter(
        document_type="WEBSITE_ENQUIRY"
    ).first()
    before_seq_val = before_seq.current_value if before_seq else None
    rb_key = f"rb-{uuid.uuid4()}"
    rb_payload = {
        "full_name": "Rollback Test",
        "mobile_number": "9848099887",
        "subject": "Rollback",
        "message": "Should roll back completely",
    }
    try:
        rb_res = anon.post(
            "/api/v1/website/public/enquiries/",
            rb_payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=rb_key,
        )
    finally:
        monkeypatch.undo()
    assert rb_res.status_code == 500, _err_ctx(rb_res)
    assert rb_res.data["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert PublicEnquiry.objects.count() == before_enq_count
    assert IntegrationOutbox.objects.count() == before_outbox_count
    assert AuditEvent.objects.exclude(action="sys.operational_failure").count() == before_audit_count
    assert AuditEvent.objects.filter(action="sys.operational_failure", request_id=rb_res.data["error"]["request_id"]).exists()
    assert Notification.objects.count() == before_notif_count
    after_seq = DocumentNumberSequence.objects.filter(
        document_type="WEBSITE_ENQUIRY"
    ).first()
    assert (after_seq.current_value if after_seq else None) == before_seq_val

    retry_res = anon.post(
        "/api/v1/website/public/enquiries/",
        rb_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=rb_key,
    )
    assert retry_res.status_code == 201, _err_ctx(retry_res)
    assert PublicEnquiry.objects.count() == before_enq_count + 1

    # 2. Concurrent duplicate public enquiry with same Idempotency-Key -> 1x 201 + 3x 200 replay
    shared_key = f"conc-enq-{uuid.uuid4()}"
    shared_payload = {
        "full_name": "Concurrent Visitor",
        "mobile_number": "9848033221",
        "subject": "Duplicate Click",
        "message": "Testing concurrent double-submit protection.",
    }

    def _same_key_worker(_idx: int) -> int:
        try:
            cli = APIClient()
            resp = cli.post(
                "/api/v1/website/public/enquiries/",
                shared_payload,
                format="json",
                HTTP_IDEMPOTENCY_KEY=shared_key,
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        enq_statuses = list(pool.map(_same_key_worker, range(4)))
    assert sorted(enq_statuses) == [200, 200, 200, 201], enq_statuses
    assert PublicEnquiry.objects.filter(idempotency_key=shared_key).count() == 1

    # 3. 4 concurrent unique public appointment requests allocate distinct WAR- sequence numbers
    pref_date = (timezone.localdate() + timedelta(days=3)).isoformat()

    def _distinct_apt_worker(idx: int) -> tuple[int, str]:
        try:
            cli = APIClient()
            resp = cli.post(
                "/api/v1/website/public/appointment-requests/",
                {
                    "requester_name": f"Visitor {idx}",
                    "mobile_number": f"98480100{idx:02d}",
                    "department_id": str(env["opd_dept"].id),
                    "preferred_date": pref_date,
                    "visit_reason": f"Consult #{idx}",
                    "consent_to_contact": True,
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"conc-apt-{idx}-{uuid.uuid4()}",
            )
            req_num = _data(resp)["request_number"] if resp.status_code in (200, 201) else ""
            return resp.status_code, req_num
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        apt_results = list(pool.map(_distinct_apt_worker, range(4)))
    assert all(code == 201 for code, _ in apt_results), apt_results
    req_numbers = {num for _, num in apt_results}
    assert len(req_numbers) == 4


@pytest.mark.django_db
def test_web_seed_demo_idempotency(settings):
    _setup_web_env()
    settings.DEBUG = True
    call_command("seed_demo")
    ws_count_1 = Workspace.objects.count()
    page_count_1 = WebsitePage.objects.filter(is_system_page=True).count()
    call_command("seed_demo")

    assert Workspace.objects.count() == ws_count_1 == len(V4_PORTALS)
    assert Workspace.objects.get(slug="public-website").portal_index == 23
    assert Permission.objects.filter(module_code="FR-WEB").exclude(resource_code__in=["preview", "publication", "media", "history", "audit"]).count() == 14
    assert WebsitePage.objects.filter(is_system_page=True).count() == page_count_1 == 5
    assert WebsiteSettings.objects.count() == 1
    assert DocumentNumberSequence.objects.filter(document_type="WEBSITE_ENQUIRY").exists()
    assert DocumentNumberSequence.objects.filter(document_type="WEBSITE_APPT_REQUEST").exists()


@pytest.mark.django_db
def test_seed_demo_can_preserve_frozen_public_website(settings):
    _setup_web_env()
    settings.DEBUG = True

    call_command(
        "seed_demo", skip_public_website=True, preserve_existing_permissions=True
    )

    role = Role.objects.get(code="R-05")
    permission = Permission.objects.get(
        module_code="FR-PAT", resource_code="patient", action=PermissionAction.VIEW
    )
    binding = RolePermission.objects.create(
        role=role, permission=permission, scope_type=ScopeType.DEPARTMENT
    )

    call_command(
        "seed_demo", skip_public_website=True, preserve_existing_permissions=True
    )

    assert WebsiteSettings.objects.count() == 0
    assert WebsitePage.objects.count() == 0
    assert RolePermission.objects.filter(pk=binding.pk).exists()
