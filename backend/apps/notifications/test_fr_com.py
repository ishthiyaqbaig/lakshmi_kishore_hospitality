from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.db import IntegrityError, connections, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import (
    Department,
    DocumentNumberSequence,
    HospitalProfile,
)
from apps.appointments.tests import _attach_session, seed_appointment_fixtures
from apps.audit.models import AuditEvent
from apps.iam.constants import V4_PORTALS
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
from apps.integration.models import IntegrationInbox, IntegrationOutbox
from apps.patients.models import IdentityStatus

from .com_services import (
    seed_default_templates_for_hospital,
    try_notify_with_com_isolation,
)
from .models import (
    CommunicationChannel,
    CommunicationDispatch,
    DeliveryStatus,
    HospitalAnnouncement,
    Notification,
    NotificationPreference,
    NotificationTemplate,
    TemplateLanguage,
)
from .serializers import (
    CommunicationDispatchCreateSerializer,
    CommunicationDispatchRetrySerializer,
    CommunicationDispatchSerializer,
    CommunicationEventIngestResponseSerializer,
    CommunicationEventIngestSerializer,
    HospitalAnnouncementCreateSerializer,
    HospitalAnnouncementSerializer,
    NotificationPreferenceSerializer,
    NotificationPreferenceUpdateSerializer,
    NotificationTemplateSerializer,
    NotificationTemplateUpsertSerializer,
)

PASSWORD = "synthetic-dev-password-only"

COM_PERMISSIONS_ALL = [
    ("template", PermissionAction.VIEW),
    ("template", PermissionAction.CONFIGURE),
    ("dispatch", PermissionAction.VIEW),
    ("dispatch", PermissionAction.CREATE),
    ("dispatch", PermissionAction.UPDATE),
    ("announcement", PermissionAction.VIEW),
    ("announcement", PermissionAction.CREATE),
    ("report", PermissionAction.VIEW),
]


def _err_ctx(resp) -> str:
    body = getattr(resp, "data", None)
    if body is None:
        raw = getattr(resp, "content", b"") or b""
        return (
            raw.decode("utf-8", errors="replace")[:400]
            if isinstance(raw, (bytes, bytearray))
            else str(raw)[:400]
        )
    return str(body)[:400]


def _data(resp):
    body = getattr(resp, "data", None)
    assert isinstance(body, dict) and "data" in body, _err_ctx(resp)
    assert "meta" in body, _err_ctx(resp)
    return body["data"]


def _grant_perm(
    role: Role,
    module_code: str,
    resource_code: str,
    action: str,
    scope_type: str = ScopeType.HOSPITAL,
) -> Permission:
    perm, _ = Permission.objects.get_or_create(
        module_code=module_code,
        resource_code=resource_code,
        action=action,
        defaults={"description": f"{module_code} {resource_code} {action}"},
    )
    RolePermission.objects.get_or_create(
        role=role,
        permission=perm,
        scope_type=scope_type,
    )
    return perm


def _get_portal_ws(slug: str) -> Workspace:
    portal = next(p for p in V4_PORTALS if p["slug"] == slug)
    ws, _ = Workspace.objects.get_or_create(
        slug=portal["slug"],
        defaults={
            "portal_index": portal["index"],
            "name": portal["name"],
            "audience": portal["audience"],
            "accent_hex": portal["accent"],
            "requires_grant": portal["requires_grant"],
            "is_enabled": True,
        },
    )
    return ws


def _setup_com_env():
    fx = seed_appointment_fixtures()
    now = timezone.now()

    for doc_type, prefix in (
        ("COM_DISPATCH", "COMDSP"),
        ("COM_ANNOUNCEMENT", "ANN"),
    ):
        DocumentNumberSequence.objects.get_or_create(
            document_type=doc_type,
            financial_year="2026-27",
            defaults={"prefix": prefix, "current_value": 1000, "padding_length": 6},
        )

    p1 = fx["patient_1"]
    p1.portal_user = fx["pat_user"]
    p1.mobile_primary = "9848011223"
    p1.email = "patient1@nextcare.local"
    p1.preferred_language = TemplateLanguage.TE
    p1.save(update_fields=["portal_user", "mobile_primary", "email", "preferred_language"])

    p2 = fx["patient_2"]
    p2.mobile_primary = "9848099887"
    p2.email = "patient2@nextcare.local"
    p2.save(update_fields=["mobile_primary", "email"])

    r01, _ = Role.objects.get_or_create(
        code="R-01",
        defaults={"name": "Hospital Administrator", "is_system_role": True},
    )
    r05 = Role.objects.get(code="R-05")
    r10 = Role.objects.get(code="R-10")
    r13, _ = Role.objects.get_or_create(
        code="R-13",
        defaults={"name": "Pharmacist", "is_system_role": True},
    )
    r14 = Role.objects.get(code="R-14")
    r15, _ = Role.objects.get_or_create(
        code="R-15",
        defaults={"name": "Auditor", "is_system_role": True},
    )
    r16, _ = Role.objects.get_or_create(
        code="R-16",
        defaults={"name": "IT Administrator", "is_system_role": True},
    )

    for res, act in COM_PERMISSIONS_ALL:
        _grant_perm(r01, "FR-COM", res, act, ScopeType.HOSPITAL)
    for res, act in (
        ("template", PermissionAction.VIEW),
        ("dispatch", PermissionAction.VIEW),
        ("dispatch", PermissionAction.CREATE),
        ("dispatch", PermissionAction.UPDATE),
        ("announcement", PermissionAction.VIEW),
    ):
        _grant_perm(r05, "FR-COM", res, act, ScopeType.HOSPITAL)
        _grant_perm(r13, "FR-COM", res, act, ScopeType.HOSPITAL)
    for res, act in (
        ("dispatch", PermissionAction.VIEW),
        ("dispatch", PermissionAction.CREATE),
        ("announcement", PermissionAction.VIEW),
    ):
        _grant_perm(r10, "FR-COM", res, act, ScopeType.HOSPITAL)
    for res in ("template", "dispatch", "announcement", "report"):
        _grant_perm(r15, "FR-COM", res, PermissionAction.VIEW, ScopeType.HOSPITAL)

    ws_adm = _get_portal_ws("administration")
    ws_qual = _get_portal_ws("quality")
    ws_phm = _get_portal_ws("pharmacy")
    ws_pat = _get_portal_ws("patient")
    _get_portal_ws("reception")

    def _mk_actor(prefix: str, role: Role, ws: Workspace, id_type=IdentityType.STAFF):
        u = User.objects.create_user(
            username=f"{prefix}_{uuid.uuid4().hex[:6]}",
            email=f"{prefix}_{uuid.uuid4().hex[:6]}@nextcare.local",
            password=PASSWORD,
            first_name=prefix.title(),
            last_name="User",
            identity_type=id_type,
            account_state=AccountState.ACTIVE,
            is_active=True,
        )
        ur = UserRole.objects.create(
            user=u,
            role=role,
            department=None,
            valid_from=now,
            assigned_by=u,
            is_active=True,
        )
        gr = WorkspaceGrant.objects.create(
            user_role=ur,
            workspace=ws,
            valid_from=now,
            approved_by=u,
        )
        cli = APIClient()
        _attach_session(cli, u, gr)
        return u, gr, cli

    admin_user, admin_grant, admin_client = _mk_actor("comadm", r01, ws_adm)
    auditor_user, auditor_grant, auditor_client = _mk_actor("comaud", r15, ws_qual)
    it_user, it_grant, it_client = _mk_actor("comit", r16, ws_adm)
    phm_user, phm_grant, phm_client = _mk_actor("comphm", r13, ws_phm)
    pat2_user, pat2_grant, pat2_client = _mk_actor(
        "compat2", r14, ws_pat, id_type=IdentityType.PATIENT
    )
    p2.portal_user = pat2_user
    p2.save(update_fields=["portal_user"])

    rec_client = APIClient()
    _attach_session(rec_client, fx["rec_user"], fx["rec_grant"])
    bil_client = APIClient()
    _attach_session(bil_client, fx["bil_user"], fx["bil_grant"])
    pat1_client = APIClient()
    _attach_session(pat1_client, fx["pat_user"], fx["pat_grant"])

    seed_default_templates_for_hospital(hospital=fx["hospital"], actor_user=admin_user)

    return {
        **fx,
        "admin_user": admin_user,
        "admin_grant": admin_grant,
        "admin_client": admin_client,
        "auditor_user": auditor_user,
        "auditor_client": auditor_client,
        "it_user": it_user,
        "it_client": it_client,
        "phm_user": phm_user,
        "phm_client": phm_client,
        "rec_client": rec_client,
        "bil_client": bil_client,
        "pat1_client": pat1_client,
        "pat2_user": pat2_user,
        "pat2_client": pat2_client,
    }


@pytest.mark.django_db
def test_com_models_constraints_serializers_and_non_deletable_guards():
    env = _setup_com_env()
    hosp = env["hospital"]
    admin = env["admin_user"]

    for serializer_cls in (
        NotificationPreferenceSerializer,
        NotificationPreferenceUpdateSerializer,
        NotificationTemplateSerializer,
        NotificationTemplateUpsertSerializer,
        CommunicationDispatchSerializer,
        CommunicationDispatchCreateSerializer,
        CommunicationDispatchRetrySerializer,
        HospitalAnnouncementSerializer,
        HospitalAnnouncementCreateSerializer,
        CommunicationEventIngestSerializer,
        CommunicationEventIngestResponseSerializer,
    ):
        assert len(serializer_cls().fields) > 0

    tpl = NotificationTemplate.objects.create(
        hospital=hosp,
        template_code="CUSTOM_TEST_TPL",
        event_type="apt.confirmed",
        language=TemplateLanguage.EN,
        channel=CommunicationChannel.SMS,
        subject_template="Appointment Confirmed",
        body_template="Your appointment {appointment_number} is confirmed.",
        contains_phi_allowed=False,
        created_by=admin,
        updated_by=admin,
    )
    with pytest.raises(PermissionError):
        tpl.delete()
    with pytest.raises(PermissionError):
        NotificationTemplate.objects.filter(id=tpl.id).delete()

    with pytest.raises(IntegrityError), transaction.atomic():
        NotificationTemplate.objects.create(
            hospital=hosp,
            template_code="CUSTOM_TEST_TPL",
            event_type="apt.confirmed",
            language=TemplateLanguage.EN,
            channel=CommunicationChannel.SMS,
            subject_template="Dup",
            body_template="Dup body",
            contains_phi_allowed=False,
            created_by=admin,
            updated_by=admin,
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        NotificationTemplate.objects.create(
            hospital=hosp,
            template_code="BAD_EXT_PHI",
            event_type="apt.confirmed",
            language=TemplateLanguage.EN,
            channel=CommunicationChannel.SMS,
            subject_template="Test",
            body_template="Body",
            contains_phi_allowed=True,
            created_by=admin,
            updated_by=admin,
        )

    dsp = CommunicationDispatch.objects.create(
        dispatch_number="COMDSP-900001",
        hospital=hosp,
        dedup_key=f"test-{uuid.uuid4()}",
        event_type="apt.confirmed",
        event_key="k1",
        resource_type="Appointment",
        recipient_user=env["pat_user"],
        channel=CommunicationChannel.IN_APP,
        language=TemplateLanguage.EN,
        rendered_subject="Ok",
        rendered_body="Message body",
        dispatched_by=admin,
    )
    with pytest.raises(PermissionError):
        dsp.delete()
    with pytest.raises(PermissionError):
        CommunicationDispatch.objects.filter(id=dsp.id).delete()

    with pytest.raises(IntegrityError), transaction.atomic():
        CommunicationDispatch.objects.create(
            dispatch_number="COMDSP-900002",
            hospital=hosp,
            dedup_key=f"bad-{uuid.uuid4()}",
            event_type="apt.confirmed",
            event_key="k2",
            resource_type="Appointment",
            recipient_user=env["pat_user"],
            channel=CommunicationChannel.IN_APP,
            language=TemplateLanguage.EN,
            rendered_subject="",
            rendered_body="Body",
            dispatched_by=admin,
        )

    ann = HospitalAnnouncement.objects.create(
        announcement_number="ANN-900001",
        hospital=hosp,
        title="Notice",
        message="Clean notice",
        outbox_event_id=uuid.uuid4(),
        published_by=admin,
        published_at=timezone.now(),
    )
    with pytest.raises(PermissionError):
        ann.delete()
    with pytest.raises(PermissionError):
        HospitalAnnouncement.objects.filter(id=ann.id).delete()

    with pytest.raises(IntegrityError), transaction.atomic():
        HospitalAnnouncement.objects.create(
            announcement_number="ANN-900002",
            hospital=hosp,
            title="",
            message="Body",
            outbox_event_id=uuid.uuid4(),
            published_by=admin,
            published_at=timezone.now(),
        )


@pytest.mark.django_db
def test_com_multilingual_templates_dispatches_and_requirements_1_to_6():
    env = _setup_com_env()
    admin = env["admin_client"]
    rec = env["rec_client"]
    pat1_cli = env["pat1_client"]
    phm_cli = env["phm_client"]
    bil = env["bil_client"]
    p1 = env["patient_1"]

    # Upsert custom Urdu template and filter Telugu templates
    tpl_resp = admin.post(
        "/api/v1/notifications/templates/",
        {
            "template_code": "OPD_CUSTOM_FOLLOWUP",
            "event_type": "opd.followup_reminder",
            "language": "ur",
            "channel": "in_app",
            "subject_template": "فالو اپ یاددہانی",
            "body_template": "آپ کا فالو اپ {visit_date} کو مقرر ہے۔",
            "is_active": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tpl-{uuid.uuid4()}",
    )
    assert tpl_resp.status_code == 201, _err_ctx(tpl_resp)
    assert _data(tpl_resp)["language"] == "ur"

    te_list = admin.get("/api/v1/notifications/templates/?language=te")
    assert te_list.status_code == 200, _err_ctx(te_list)
    assert len(_data(te_list)) >= 6

    # Req 1-4: Dispatch APT, QUE, LAB/RAD, PAY, OPD follow-up using role-scoped actors & EN/TE/UR templates
    cases = [
        (
            rec,
            "apt.confirmed",
            "APT_CONFIRM_DEFAULT",
            "en",
            {"ref": "APT-101", "date": "2026-12-15", "time": "10:30 AM", "department": "OPD-GEN"},
        ),
        (
            rec,
            "que.called",
            "QUE_CALLED_DEFAULT",
            "te",
            {"token": "Q-014", "counter": "Counter 2", "department": "OPD-GEN"},
        ),
        (admin, "lab.report_released", "LAB_REPORT_READY_DEFAULT", "en", {"ref": "LAB-501"}),
        (admin, "rad.report_released", "RAD_REPORT_READY_DEFAULT", "ur", {"ref": "RAD-301"}),
        (bil, "pay.payment_recorded", "PAY_RECEIPT_DEFAULT", "te", {"receipt": "RCP-8001", "amount": "500.00"}),
        (rec, "opd.followup_reminder", "OPD_CUSTOM_FOLLOWUP", "ur", {"visit_date": "2026-12-20"}),
    ]
    for idx, (caller, evt, tpl_code, lang, ctx) in enumerate(cases):
        resp = caller.post(
            "/api/v1/notifications/dispatches/",
            {
                "event_type": evt,
                "event_key": f"req-{idx}-{uuid.uuid4().hex[:6]}",
                "source_module": "FR-COM",
                "resource_type": "CommunicationEvent",
                "workspace_slug": "patient",
                "recipient_patient_id": str(p1.id),
                "channel": "in_app",
                "language": lang,
                "template_code": tpl_code,
                "context": ctx,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"dsp-{idx}-{uuid.uuid4()}",
        )
        assert resp.status_code == 201, _err_ctx(resp)
        d = _data(resp)
        assert d["status"] == DeliveryStatus.DELIVERED
        assert d["language"] == lang
        assert d["notification"] is not None

    # Req 5: Hospital announcement fans out into canonical Notifications inbox with staff/patient isolation
    ann_resp = admin.post(
        "/api/v1/notifications/announcements/",
        {
            "title": "Monsoon Health Camp Schedule",
            "message": "Outpatient registration desk opens at 08:00 AM tomorrow.",
            "language": "en",
            "target_workspace_slug": "reception",
            "target_role_codes": ["R-05"],
            "priority": "high",
            "publish_externally": False,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ann-{uuid.uuid4()}",
    )
    assert ann_resp.status_code == 201, _err_ctx(ann_resp)
    ann_data = _data(ann_resp)
    assert ann_data["recipient_count"] >= 1
    assert IntegrationOutbox.objects.filter(
        event_type="com.announcement.published.v1",
        aggregate_id=ann_data["id"],
    ).exists()
    assert AuditEvent.objects.filter(
        module_code="FR-COM",
        action="com.announcement.published",
        resource_id=ann_data["id"],
    ).exists()

    rec_inbox = rec.get("/api/v1/notifications/")
    assert rec_inbox.status_code == 200
    assert any(n["event_type"] == "com.hospital_announcement" for n in _data(rec_inbox))

    staff_brief = admin.post(
        "/api/v1/notifications/announcements/",
        {
            "title": "Internal Staff Shift Briefing",
            "message": "Monthly emergency drill roster updated.",
            "language": "en",
            "target_workspace_slug": "",
            "target_role_codes": [],
            "priority": "normal",
            "publish_externally": False,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ann-staff-{uuid.uuid4()}",
    )
    assert staff_brief.status_code == 201, _err_ctx(staff_brief)
    pat_after_staff_ann = pat1_cli.get("/api/v1/notifications/")
    assert not any(
        n["title"] == "Internal Staff Shift Briefing" for n in _data(pat_after_staff_ann)
    )

    # Req 6: Low-stock (INV) and equipment-maintenance (AST) alerts via event ingestion
    for evt, src in (
        ("inv.low_stock_alert", "FR-INV"),
        ("ast.maintenance_alert", "FR-AST"),
    ):
        ev_id = str(uuid.uuid4())
        ev_resp = admin.post(
            "/api/v1/notifications/events/",
            {
                "event_id": ev_id,
                "event_type": evt,
                "source_module": src,
                "resource_type": "SystemAlert",
                "workspace_slug": "pharmacy",
                "language": "en",
                "channels": ["in_app"],
                "payload": {
                    "item_code": "STOCK-PCM-TAB",
                    "store": "Main Pharmacy",
                    "asset_code": "XR-02",
                    "department": "Radiology",
                },
            },
            format="json",
        )
        assert ev_resp.status_code == 201, _err_ctx(ev_resp)
        assert _data(ev_resp)["deduplicated"] is False

    phm_inbox = phm_cli.get("/api/v1/notifications/")
    assert phm_inbox.status_code == 200
    inbox_events = {n["event_type"] for n in _data(phm_inbox)}
    assert "inv.low_stock_alert" in inbox_events
    assert "ast.maintenance_alert" in inbox_events

    pat_inbox = pat1_cli.get("/api/v1/notifications/")
    assert pat_inbox.status_code == 200
    assert len(_data(pat_inbox)) >= 6


@pytest.mark.django_db
def test_com_external_privacy_guard_fail_closed_and_preferences():
    env = _setup_com_env()
    admin = env["admin_client"]
    rec = env["rec_client"]
    pat1_cli = env["pat1_client"]
    p1 = env["patient_1"]

    from .tasks import process_pending_deliveries
    NotificationPreference.objects.update_or_create(user=env["pat_user"], defaults={
        "sms_opt_in": True, "email_opt_in": True, "whatsapp_opt_in": True,
    })

    # Req 8: External SMS/Email/WhatsApp require approved template, fail closed & mask destination
    for ch in ("sms", "email", "whatsapp"):
        resp = rec.post(
            "/api/v1/notifications/dispatches/",
            {
                "event_type": "apt.reminder",
                "event_key": f"ext-fc-{ch}-{uuid.uuid4().hex[:6]}",
                "source_module": "FR-APT",
                "resource_type": "Appointment",
                "recipient_patient_id": str(p1.id),
                "channel": ch,
                "language": "en",
                "template_code": "APT_REMINDER_DEFAULT",
                "context": {
                    "ref": "APT-202",
                    "date": "2026-12-20",
                    "time": "10:00 AM",
                    "department": "OPD-GEN",
                },
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"ext-{ch}-{uuid.uuid4()}",
        )
        assert resp.status_code == 201, _err_ctx(resp)
        d = _data(resp)
        assert d["status"] == DeliveryStatus.PENDING
        assert d["delivered_at"] is None
        process_pending_deliveries()
        dispatch = CommunicationDispatch.objects.get(pk=d["id"])
        assert dispatch.status == DeliveryStatus.BLOCKED_PROVIDER_UNAVAILABLE
        assert dispatch.provider_key == "fail_closed"
        assert dispatch.attempts.count() == 1
        process_pending_deliveries()
        assert dispatch.attempts.count() == 1
        assert "9848011223" not in str(d)
        assert "patient1@nextcare.local" not in str(d)
        assert "*" in d["destination_masked"]

    # Free-form external message without approved template is rejected (400 EXTERNAL_TEMPLATE_REQUIRED)
    no_tpl_ext = rec.post(
        "/api/v1/notifications/dispatches/",
        {
            "event_type": "apt.reminder",
            "event_key": f"no-tpl-{uuid.uuid4().hex[:6]}",
            "source_module": "FR-APT",
            "resource_type": "Appointment",
            "recipient_patient_id": str(p1.id),
            "channel": "sms",
            "subject": "Appointment Reminder",
            "body": "Free-form external text not allowed.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"no-tpl-{uuid.uuid4()}",
    )
    assert no_tpl_ext.status_code == 400, _err_ctx(no_tpl_ext)
    assert no_tpl_ext.data["error"]["code"] == "EXTERNAL_TEMPLATE_REQUIRED"

    # Destination override requires FR-COM administrator privilege
    override_denied = rec.post(
        "/api/v1/notifications/dispatches/",
        {
            "event_type": "apt.reminder",
            "event_key": f"ov-den-{uuid.uuid4().hex[:6]}",
            "source_module": "FR-APT",
            "resource_type": "Appointment",
            "recipient_patient_id": str(p1.id),
            "channel": "sms",
            "template_code": "APT_REMINDER_DEFAULT",
            "context": {"ref": "APT-203", "date": "2026-12-20", "time": "11:00 AM", "department": "OPD"},
            "destination_override": "9999988888",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ov-den-{uuid.uuid4()}",
    )
    assert override_denied.status_code == 403, _err_ctx(override_denied)

    # External announcement fails closed with HTTP 424
    ext_ann = admin.post(
        "/api/v1/notifications/announcements/",
        {
            "title": "Camp Notice",
            "message": "Rural clinic camp starts at 09:00 AM.",
            "language": "en",
            "publish_externally": True,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ext-ann-{uuid.uuid4()}",
    )
    assert ext_ann.status_code == 424, _err_ctx(ext_ann)

    # Req 10: Allowlisted placeholders + external PHI guard reject unapproved placeholders & PHI context
    unapproved_tpl = admin.post(
        "/api/v1/notifications/templates/",
        {
            "template_code": "BAD_PLACEHOLDER_TPL",
            "event_type": "lab.report_released",
            "language": "en",
            "channel": "sms",
            "subject_template": "Lab Notice",
            "body_template": "Update for {diagnosis} value {ref}.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"bad-ph-tpl-{uuid.uuid4()}",
    )
    assert unapproved_tpl.status_code == 400, _err_ctx(unapproved_tpl)
    assert unapproved_tpl.data["error"]["code"] == "EXTERNAL_PHI_PROHIBITED"

    extra_ctx_ext = admin.post(
        "/api/v1/notifications/dispatches/",
        {
            "event_type": "lab.report_released",
            "event_key": f"extra-ctx-{uuid.uuid4().hex[:6]}",
            "source_module": "FR-LAB",
            "resource_type": "LabOrder",
            "recipient_patient_id": str(p1.id),
            "channel": "sms",
            "template_code": "LAB_REPORT_READY_DEFAULT",
            "context": {"ref": "LAB-101", "diagnosis": "Type 2 Diabetes"},
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"extra-ctx-{uuid.uuid4()}",
    )
    assert extra_ctx_ext.status_code == 400, _err_ctx(extra_ctx_ext)
    assert extra_ctx_ext.data["error"]["code"] == "EXTERNAL_PHI_PROHIBITED"

    bad_phi_ctx = admin.post(
        "/api/v1/notifications/dispatches/",
        {
            "event_type": "apt.confirmed",
            "event_key": f"phi-ctx-{uuid.uuid4().hex[:6]}",
            "source_module": "FR-APT",
            "resource_type": "Appointment",
            "recipient_patient_id": str(p1.id),
            "channel": "sms",
            "template_code": "APT_CONFIRM_DEFAULT",
            "context": {"ref": "APT-1", "date": "2026-12-20", "time": "10AM", "department": "ICD-10 E11"},
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"phi-ctx-{uuid.uuid4()}",
    )
    assert bad_phi_ctx.status_code == 400, _err_ctx(bad_phi_ctx)
    assert bad_phi_ctx.data["error"]["code"] == "EXTERNAL_PHI_PROHIBITED"

    incomplete_ctx = admin.post(
        "/api/v1/notifications/dispatches/",
        {
            "event_type": "apt.confirmed",
            "event_key": f"inc-ctx-{uuid.uuid4().hex[:6]}",
            "source_module": "FR-APT",
            "resource_type": "Appointment",
            "recipient_patient_id": str(p1.id),
            "channel": "sms",
            "template_code": "APT_CONFIRM_DEFAULT",
            "context": {"ref": "APT-1"},
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"inc-ctx-{uuid.uuid4()}",
    )
    assert incomplete_ctx.status_code == 400, _err_ctx(incomplete_ctx)
    assert incomplete_ctx.data["error"]["code"] == "EXTERNAL_TEMPLATE_CONTEXT_INCOMPLETE"

    phi_tpl = admin.post(
        "/api/v1/notifications/templates/",
        {
            "template_code": "BAD_SMS_TPL",
            "event_type": "lab.report_released",
            "language": "en",
            "channel": "whatsapp",
            "subject_template": "Lab Note",
            "body_template": "Clinical note: ICD-10 R50 fever",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"phi-tpl-{uuid.uuid4()}",
    )
    assert phi_tpl.status_code == 400, _err_ctx(phi_tpl)

    # Create approved non-PHI SMS template for critical lab contact notice
    crit_tpl_resp = admin.post(
        "/api/v1/notifications/templates/",
        {
            "template_code": "LAB_CRITICAL_CONTACT_SMS",
            "event_type": "lab.result_critical",
            "language": "ur",
            "channel": "sms",
            "subject_template": "Urgent Contact ({ref})",
            "body_template": "Please contact NextCare Care Desk regarding reference {ref}.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"crit-tpl-{uuid.uuid4()}",
    )
    assert crit_tpl_resp.status_code == 201, _err_ctx(crit_tpl_resp)

    # Req 9: User preferences (EN/TE/UR, opt-out, critical alert protection)
    pref_get = pat1_cli.get("/api/v1/notifications/preferences/")
    assert pref_get.status_code == 200

    bad_mute = pat1_cli.put(
        "/api/v1/notifications/preferences/",
        {"muted_event_types": ["lab.result_critical"]},
        format="json",
    )
    assert bad_mute.status_code == 409, _err_ctx(bad_mute)

    pref_put = pat1_cli.put(
        "/api/v1/notifications/preferences/",
        {
            "preferred_language": "ur",
            "allow_sms": False,
            "allow_email": True,
            "muted_event_types": ["com.hospital_announcement"],
        },
        format="json",
    )
    assert pref_put.status_code == 200, _err_ctx(pref_put)
    assert _data(pref_put)["preferred_language"] == "ur"

    suppressed_resp = rec.post(
        "/api/v1/notifications/dispatches/",
        {
            "event_type": "apt.reminder",
            "event_key": f"pref-sup-{uuid.uuid4().hex[:6]}",
            "source_module": "FR-APT",
            "resource_type": "Appointment",
            "recipient_patient_id": str(p1.id),
            "channel": "sms",
            "template_code": "APT_REMINDER_DEFAULT",
            "context": {
                "ref": "APT-209",
                "date": "2026-12-21",
                "time": "11:00 AM",
                "department": "OPD-GEN",
            },
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pref-sup-{uuid.uuid4()}",
    )
    assert suppressed_resp.status_code == 201, _err_ctx(suppressed_resp)
    assert _data(suppressed_resp)["status"] == DeliveryStatus.SUPPRESSED_BY_PREFERENCE
    assert _data(suppressed_resp)["language"] == "ur"

    # Safety-critical alert ignores SMS opt-out and attempts dispatch (blocked_provider_unavailable)
    crit_resp = admin.post(
        "/api/v1/notifications/dispatches/",
        {
            "event_type": "lab.result_critical",
            "event_key": f"crit-{uuid.uuid4().hex[:6]}",
            "source_module": "FR-LAB",
            "resource_type": "LabOrder",
            "recipient_patient_id": str(p1.id),
            "channel": "sms",
            "template_code": "LAB_CRITICAL_CONTACT_SMS",
            "context": {"ref": "LAB-CRIT-01"},
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"crit-{uuid.uuid4()}",
    )
    assert crit_resp.status_code == 201, _err_ctx(crit_resp)
    assert _data(crit_resp)["status"] == DeliveryStatus.PENDING
    process_pending_deliveries()
    assert CommunicationDispatch.objects.get(pk=_data(crit_resp)["id"]).status == DeliveryStatus.BLOCKED_PROVIDER_UNAVAILABLE


@pytest.mark.django_db
def test_com_retry_delivery_event_dedup_and_transaction_isolation():
    env = _setup_com_env()
    admin = env["admin_client"]
    rec = env["rec_client"]
    p1 = env["patient_1"]

    from .tasks import process_pending_deliveries
    NotificationPreference.objects.update_or_create(user=env["pat_user"], defaults={"sms_opt_in": True})

    dsp_resp = rec.post(
        "/api/v1/notifications/dispatches/",
        {
            "event_type": "apt.confirmed",
            "event_key": f"retry-case-{uuid.uuid4().hex[:6]}",
            "source_module": "FR-APT",
            "resource_type": "Appointment",
            "recipient_patient_id": str(p1.id),
            "channel": "sms",
            "template_code": "APT_CONFIRM_DEFAULT",
            "context": {
                "ref": "APT-55",
                "date": "2026-12-20",
                "time": "10:00 AM",
                "department": "OPD-GEN",
            },
            "max_retries": 2,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"retry-init-{uuid.uuid4()}",
    )
    assert dsp_resp.status_code == 201, _err_ctx(dsp_resp)
    dsp_id = _data(dsp_resp)["id"]
    assert _data(dsp_resp)["status"] == DeliveryStatus.PENDING
    dispatch = CommunicationDispatch.objects.get(pk=dsp_id)
    assert dispatch.delivered_at is None
    process_pending_deliveries()
    dispatch.refresh_from_db()
    assert dispatch.status == DeliveryStatus.BLOCKED_PROVIDER_UNAVAILABLE
    assert dispatch.attempts.count() == 1
    retry = admin.post(f"/api/v1/notifications/dispatches/{dsp_id}/retry/", {}, format="json")
    assert retry.status_code == 200, _err_ctx(retry)
    assert _data(retry)["status"] == DeliveryStatus.PENDING
    adapter = type("TestAdapter", (), {"adapter_key": "test", "send": lambda self, **kw: {
        "provider_message_id": "sms-msg-1001", "delivery_confirmed": False,
    }})()
    with patch("apps.notifications.com_services.get_external_channel_adapter", return_value=adapter), patch(
        "apps.notifications.adapters.hospital_channel_enabled", return_value=True
    ):
        process_pending_deliveries()
        process_pending_deliveries()
    dispatch.refresh_from_db()
    assert dispatch.status == DeliveryStatus.SENT
    assert dispatch.delivered_at is None
    assert dispatch.provider_message_id == "sms-msg-1001"
    assert dispatch.attempts.count() == 2

    # IntegrationInbox deduplication on duplicate event_id
    ev_id = str(uuid.uuid4())
    ev_payload = {
        "event_id": ev_id,
        "event_type": "pay.payment_recorded",
        "source_module": "FR-PAY",
        "resource_type": "Payment",
        "recipient_patient_id": str(p1.id),
        "language": "en",
        "channels": ["in_app"],
        "payload": {"receipt": "RCP-777", "amount": "500.00"},
    }
    first_ev = admin.post("/api/v1/notifications/events/", ev_payload, format="json")
    assert first_ev.status_code == 201, _err_ctx(first_ev)
    assert _data(first_ev)["deduplicated"] is False
    assert IntegrationInbox.objects.filter(consumer_name="FR-COM", event_id=ev_id).count() == 1

    second_ev = admin.post("/api/v1/notifications/events/", ev_payload, format="json")
    assert second_ev.status_code == 200, _err_ctx(second_ev)
    assert _data(second_ev)["deduplicated"] is True

    # Trusted producer checks: mismatched payload -> 409, untrusted source -> 400, non-admin -> 403
    tampered_ev = {**ev_payload, "payload": {"receipt": "RCP-888", "amount": "500.00"}}
    tampered_resp = admin.post("/api/v1/notifications/events/", tampered_ev, format="json")
    assert tampered_resp.status_code == 409, _err_ctx(tampered_resp)
    assert tampered_resp.data["error"]["code"] == "EVENT_PAYLOAD_MISMATCH"

    bad_src_resp = admin.post(
        "/api/v1/notifications/events/",
        {
            "event_id": str(uuid.uuid4()),
            "event_type": "lab.result_critical",
            "source_module": "FR-APT",
            "recipient_patient_id": str(p1.id),
            "payload": {"summary": "Critical order ready"},
        },
        format="json",
    )
    assert bad_src_resp.status_code == 400, _err_ctx(bad_src_resp)
    assert bad_src_resp.data["error"]["code"] == "UNTRUSTED_EVENT_SOURCE"

    assert (
        rec.post(
            "/api/v1/notifications/events/",
            {
                "event_id": str(uuid.uuid4()),
                "event_type": "apt.confirmed",
                "source_module": "FR-APT",
                "recipient_patient_id": str(p1.id),
            },
            format="json",
        ).status_code
        == 403
    )

    # Source-transaction failure isolation: notification exception never rolls back caller
    pref_id = NotificationPreference.objects.create(user=env["auditor_user"]).id
    with patch(
        "apps.notifications.com_services.notify_scoped_recipients",
        side_effect=RuntimeError("Simulated notification channel failure"),
    ) as mock_notify, transaction.atomic():
        pref = NotificationPreference.objects.get(id=pref_id)
        pref.preferred_language = TemplateLanguage.TE
        pref.save(update_fields=["preferred_language"])
        res = try_notify_with_com_isolation(
            workspace_slug="reception",
            event_type="apt.confirmed",
            event_key=f"iso-{uuid.uuid4()}",
            title="Test",
            message="Test message",
            resource_type="Appointment",
        )
        assert res == []
    assert mock_notify.called
    assert NotificationPreference.objects.get(id=pref_id).preferred_language == TemplateLanguage.TE


@pytest.mark.django_db
def test_com_rbac_patient_isolation_and_merged_patient_protection():
    env = _setup_com_env()
    anon = APIClient()
    pat1_cli = env["pat1_client"]
    aud_cli = env["auditor_client"]
    it_cli = env["it_client"]
    rec = env["rec_client"]
    p2 = env["patient_2"]

    assert anon.get("/api/v1/notifications/preferences/").status_code == 401
    assert anon.get("/api/v1/notifications/templates/").status_code == 401
    assert anon.get("/api/v1/notifications/dispatches/").status_code == 401

    # R-14 patient allowed self preferences/notifications, denied staff COM APIs
    assert pat1_cli.get("/api/v1/notifications/preferences/").status_code == 200
    assert pat1_cli.get("/api/v1/notifications/templates/").status_code == 403
    assert pat1_cli.get("/api/v1/notifications/dispatches/").status_code == 403
    assert pat1_cli.get("/api/v1/notifications/announcements/").status_code == 403
    assert (
        pat1_cli.post(
            "/api/v1/notifications/events/",
            {"event_id": str(uuid.uuid4()), "event_type": "apt.confirmed"},
            format="json",
        ).status_code
        == 403
    )

    # R-15 auditor read-only
    assert aud_cli.get("/api/v1/notifications/templates/").status_code == 200
    assert aud_cli.get("/api/v1/notifications/dispatches/").status_code == 200
    assert aud_cli.get("/api/v1/notifications/announcements/").status_code == 200
    assert (
        aud_cli.post(
            "/api/v1/notifications/announcements/",
            {"title": "Blocked", "message": "Auditor cannot publish."},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"aud-{uuid.uuid4()}",
        ).status_code
        == 403
    )

    # R-16 IT admin denied FR-COM
    assert it_cli.get("/api/v1/notifications/templates/").status_code == 403
    assert it_cli.get("/api/v1/notifications/dispatches/").status_code == 403

    # Receptionist cannot dispatch billing or critical clinical alerts (role event allowlist)
    assert (
        rec.post(
            "/api/v1/notifications/dispatches/",
            {
                "event_type": "lab.result_critical",
                "event_key": f"rec-blk-{uuid.uuid4().hex[:6]}",
                "source_module": "FR-LAB",
                "resource_type": "LabOrder",
                "recipient_patient_id": str(p2.id),
                "channel": "in_app",
                "subject": "Blocked",
                "body": "Reception cannot inject lab critical notice.",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rec-blk-{uuid.uuid4()}",
        ).status_code
        == 403
    )

    # Cross-hospital recipient isolation
    other_hosp = HospitalProfile.objects.create(
        hospital_code="OTH99",
        hospital_name="Other NextCare Branch",
        district="Warangal",
        state="Telangana",
        is_active=True,
    )
    other_dept = Department.objects.create(
        hospital=other_hosp,
        code="OTH-OPD",
        name="Other Branch OPD",
        is_clinical=True,
    )
    other_user = User.objects.create_user(
        username=f"other_{uuid.uuid4().hex[:6]}",
        email="other@nextcare.local",
        password=PASSWORD,
        first_name="Other",
        last_name="Staff",
        identity_type=IdentityType.STAFF,
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    other_ur = UserRole.objects.create(
        user=other_user,
        role=Role.objects.get(code="R-05"),
        department=other_dept,
        valid_from=timezone.now(),
        assigned_by=other_user,
        is_active=True,
    )
    WorkspaceGrant.objects.create(
        user_role=other_ur,
        workspace=_get_portal_ws("reception"),
        valid_from=timezone.now(),
        approved_by=other_user,
    )
    assert (
        rec.post(
            "/api/v1/notifications/dispatches/",
            {
                "event_type": "apt.confirmed",
                "event_key": f"xhosp-{uuid.uuid4().hex[:6]}",
                "source_module": "FR-APT",
                "resource_type": "Appointment",
                "recipient_user_id": str(other_user.id),
                "channel": "in_app",
                "subject": "Cross Hospital",
                "body": "Should fail hospital isolation.",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"xhosp-{uuid.uuid4()}",
        ).status_code
        == 404
    )

    # Merged patient rejected
    p2.identity_status = IdentityStatus.MERGED
    p2.save(update_fields=["identity_status"])
    merged_resp = rec.post(
        "/api/v1/notifications/dispatches/",
        {
            "event_type": "apt.confirmed",
            "event_key": f"mrg-{uuid.uuid4().hex[:6]}",
            "source_module": "FR-APT",
            "resource_type": "Appointment",
            "recipient_patient_id": str(p2.id),
            "channel": "in_app",
            "subject": "Test",
            "body": "Test message",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"mrg-{uuid.uuid4()}",
    )
    assert merged_resp.status_code == 409, _err_ctx(merged_resp)


@pytest.mark.django_db(transaction=True)
def test_com_concurrency_idempotent_dispatch_and_retry_cap():
    env = _setup_com_env()
    p1 = env["patient_1"]
    idem_key = f"conc-dsp-{uuid.uuid4()}"
    event_key = f"conc-evt-{uuid.uuid4().hex[:8]}"

    def _fire_dispatch():
        try:
            cli = APIClient()
            _attach_session(cli, env["rec_user"], env["rec_grant"])
            resp = cli.post(
                "/api/v1/notifications/dispatches/",
                {
                    "event_type": "que.called",
                    "event_key": event_key,
                    "source_module": "FR-QUE",
                    "resource_type": "QueueToken",
                    "workspace_slug": "patient",
                    "recipient_patient_id": str(p1.id),
                    "channel": "in_app",
                    "subject": "Token Called",
                    "body": "Token Q-999 called at Counter 1.",
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=idem_key,
            )
            return resp.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(lambda _: _fire_dispatch(), range(4)))
    assert sorted(statuses).count(201) == 1, statuses
    assert CommunicationDispatch.objects.filter(event_key=event_key).count() == 1

    # Concurrent retry respects max_retries=1 strictly under lock
    sms_tpl = NotificationTemplate.objects.filter(
        hospital=env["hospital"],
        template_code="APT_REMINDER_DEFAULT",
        channel=CommunicationChannel.SMS,
        language=TemplateLanguage.EN,
        is_active=True,
    ).first()
    assert sms_tpl is not None
    dsp = CommunicationDispatch.objects.create(
        dispatch_number=f"COMDSP-{uuid.uuid4().hex[:8].upper()}",
        hospital=env["hospital"],
        template=sms_tpl,
        dedup_key=f"conc-retry-{uuid.uuid4()}",
        event_type="apt.reminder",
        event_key=f"conc-rt-{uuid.uuid4().hex[:6]}",
        resource_type="Appointment",
        recipient_patient_id=p1.id,
        channel=CommunicationChannel.SMS,
        language=TemplateLanguage.EN,
        destination_masked="******1223",
        rendered_subject="Reminder",
        rendered_body="Your appointment is scheduled.",
        status=DeliveryStatus.FAILED,
        retry_count=0,
        max_retries=1,
        dispatched_by=env["admin_user"],
    )

    class _AlwaysFailAdapter:
        adapter_key = "mock_fail_gateway"

        def send(self, **_kwargs):
            raise RuntimeError("Downstream error")

    def _fire_retry():
        try:
            cli = APIClient()
            _attach_session(cli, env["admin_user"], env["admin_grant"])
            resp = cli.post(f"/api/v1/notifications/dispatches/{dsp.id}/retry/", {}, format="json")
            return resp.status_code
        finally:
            connections.close_all()

    with patch(
        "apps.notifications.com_services.get_external_channel_adapter",
        return_value=_AlwaysFailAdapter(),
    ), ThreadPoolExecutor(max_workers=4) as pool:
        retry_statuses = list(pool.map(lambda _: _fire_retry(), range(4)))

    assert retry_statuses.count(200) == 1, retry_statuses
    assert retry_statuses.count(409) == 3, retry_statuses
    dsp.refresh_from_db()
    assert dsp.retry_count == 1
    assert Notification.objects.filter(event_key=event_key).count() == 1


@pytest.mark.django_db
def test_com_in_app_template_rejects_unsupported_and_missing_variables():
    env = _setup_com_env()
    admin = env["admin_client"]
    rec = env["rec_client"]
    patient = env["patient_1"]

    unsupported = admin.post(
        "/api/v1/notifications/templates/",
        {
            "template_code": "INAPP_UNSUPPORTED_VAR",
            "event_type": "apt.confirmed",
            "language": "en",
            "channel": "in_app",
            "subject_template": "Appointment {diagnosis}",
            "body_template": "See {ref}.",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"tpl-invalid-{uuid.uuid4()}",
    )
    assert unsupported.status_code == 400, _err_ctx(unsupported)
    assert unsupported.data["error"]["code"] == "INVALID_TEMPLATE_VARIABLE"

    missing = rec.post(
        "/api/v1/notifications/dispatches/",
        {
            "event_type": "apt.confirmed",
            "event_key": f"inapp-missing-{uuid.uuid4().hex[:8]}",
            "source_module": "FR-APT",
            "resource_type": "Appointment",
            "recipient_patient_id": str(patient.id),
            "channel": "in_app",
            "template_code": "APT_CONFIRM_DEFAULT",
            "context": {},
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dsp-missing-{uuid.uuid4()}",
    )
    assert missing.status_code == 400, _err_ctx(missing)
    assert missing.data["error"]["code"] == "TEMPLATE_CONTEXT_INCOMPLETE"


@override_settings(DEBUG=True)
@pytest.mark.django_db
def test_com_seed_demo_idempotency():
    call_command("seed_demo")
    first_tpl_count = NotificationTemplate.objects.count()
    first_perm_count = Permission.objects.filter(module_code="FR-COM").count()
    call_command("seed_demo")

    assert Workspace.objects.count() == len(V4_PORTALS)
    assert first_perm_count == 11
    assert Permission.objects.filter(module_code="FR-COM").count() == 11
    assert first_tpl_count == NotificationTemplate.objects.count()
    assert set(
        NotificationTemplate.objects.values_list("language", flat=True).distinct()
    ) == {"en", "te", "ur"}
    assert DocumentNumberSequence.objects.filter(
        document_type__in=["COM_DISPATCH", "COM_ANNOUNCEMENT"]
    ).count() == 2
