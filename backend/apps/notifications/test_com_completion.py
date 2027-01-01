from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.test import override_settings

from .adapters import (
    FailClosedExternalChannelAdapter,
    get_external_channel_adapter,
)
from .com_services import (
    _attempt_external_delivery,
    _is_suppressed_by_preference,
    _validate_in_app_template_definition,
)
from .models import DeliveryStatus, NotificationPreference


@override_settings(NEXTCARE_COM_GATEWAYS={})
def test_external_channels_fail_closed_without_configuration():
    for channel in ("email", "sms", "whatsapp"):
        assert isinstance(get_external_channel_adapter(channel), FailClosedExternalChannelAdapter)


def test_provider_acceptance_is_not_delivery():
    row = SimpleNamespace(channel="email", template_id=None, rendered_subject="Notice", rendered_body="Available",
        language="en", last_error_code="", last_error_message="", next_retry_at=None)
    adapter = SimpleNamespace(adapter_key="test", send=lambda **kw: {"provider_message_id": "accepted-1"})
    with patch("apps.notifications.com_services.get_external_channel_adapter", return_value=adapter):
        _attempt_external_delivery(dispatch=row, raw_destination="test@example.org", correlation_id=uuid4())
    assert row.status == DeliveryStatus.SENT
    assert row.delivered_at is None


def test_whatsapp_requires_explicit_opt_in():
    pref = NotificationPreference(allow_whatsapp=True, whatsapp_opt_in=False)
    assert _is_suppressed_by_preference(pref=pref, channel="whatsapp", event_type="apt.confirmed")
    pref.whatsapp_opt_in = True
    assert not _is_suppressed_by_preference(pref=pref, channel="whatsapp", event_type="apt.confirmed")
    assert _is_suppressed_by_preference(pref=None, channel="whatsapp", event_type="apt.confirmed")


def test_template_rejects_attribute_expressions():
    from apps.common.exceptions import NextCareApiError
    with pytest.raises(NextCareApiError):
        _validate_in_app_template_definition(subject_template="Notice", body_template="{patient.secret}")


@pytest.mark.django_db
def test_template_versions_and_preview_are_scoped():
    from .models import NotificationTemplateVersion
    from .test_fr_com import _setup_com_env
    fx = _setup_com_env()
    client = fx["admin_client"]
    payload = {"template_code": "TEST_COM_HISTORY", "event_type": "apt.confirmed", "language": "en",
        "channel": "in_app", "subject_template": "Visit {ref}", "body_template": "Visit reference {ref}.", "is_active": True}
    first = client.post("/api/v1/notifications/templates/", payload, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()))
    assert first.status_code in (200, 201), first.content
    template_id = first.json()["data"]["id"]
    payload["body_template"] = "Updated reference {ref}."
    second = client.post("/api/v1/notifications/templates/", payload, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()))
    assert second.status_code == 200, second.content
    assert list(NotificationTemplateVersion.objects.filter(template_id=template_id).order_by("version").values_list("version", flat=True)) == [1, 2]
    preview = client.post("/api/v1/notifications/templates/preview/", {"channel": "in_app",
        "subject_template": "Visit {ref}", "body_template": "Reference {ref}.", "context": {"ref": "A1"}}, format="json")
    assert preview.status_code == 200, preview.content
    assert preview.json()["data"]["subject"] == "Visit A1"
    denied = fx["pat1_client"].get("/api/v1/notifications/templates/" + template_id + "/history/")
    assert denied.status_code in (401, 403)


@pytest.mark.django_db
def test_worker_records_attempt_and_does_not_claim_delivery():
    from .models import CommunicationDispatch
    from .tasks import process_pending_deliveries
    from .test_fr_com import _setup_com_env
    fx = _setup_com_env()
    NotificationPreference.objects.update_or_create(user=fx["pat_user"], defaults={"email_opt_in": True})
    row = CommunicationDispatch.objects.create(dispatch_number="TEST-WORKER-1", hospital=fx["hospital"],
        dedup_key="test-worker", event_type="apt.confirmed", event_key="test-worker",
        resource_type="Appointment", recipient_user=fx["pat_user"], recipient_patient_id=fx["patient_1"].id,
        channel="email", language="en", rendered_subject="Notice", rendered_body="Visit available.")
    adapter = SimpleNamespace(adapter_key="test", send=lambda **kw: {"provider_message_id": "accepted-1"})
    with patch("apps.notifications.com_services.get_external_channel_adapter", return_value=adapter):
        process_pending_deliveries()
    row.refresh_from_db()
    assert row.status == DeliveryStatus.SENT
    assert row.delivered_at is None
    assert row.attempts.count() == 1
    process_pending_deliveries()
    assert row.attempts.count() == 1


@pytest.mark.django_db
def test_announcement_draft_publish_withdraw_and_audit():
    from apps.audit.models import AuditEvent
    from apps.iam.models import PermissionAction, Role

    from .models import HospitalAnnouncement
    from .test_fr_com import _grant_perm, _setup_com_env
    fx = _setup_com_env()
    _grant_perm(Role.objects.get(code="R-01"), "FR-COM", "announcement", PermissionAction.UPDATE)
    client = fx["admin_client"]
    data = {"title": "Operational notice", "message": "Please check the staff workspace.",
            "language": "en", "priority": "normal", "target_workspace_slug": "reception",
            "target_department_id": str(fx["department"].id) if "department" in fx else None}
    result = client.post("/api/v1/notifications/announcements/drafts/", data, format="json")
    assert result.status_code == 201, result.content
    pk = result.json()["data"]["id"]
    path = "/api/v1/notifications/announcements/" + pk + "/transition/"
    published = client.post(path, {"action": "publish"}, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()))
    assert published.status_code == 200, published.content
    withdrawn = client.post(path, {"action": "withdraw"}, format="json")
    assert withdrawn.status_code == 200, withdrawn.content
    assert HospitalAnnouncement.objects.get(pk=pk).status == "withdrawn"
    assert AuditEvent.objects.filter(resource_id=pk, action="com.announcement.withdraw").exists()


@pytest.mark.django_db
@override_settings(NEXTCARE_COM_GATEWAYS={"sms": {"callback_secret": "diagnostic-secret", "provider": "test-gateway"}})
def test_signed_receipt_rejects_forgery_and_is_idempotent():
    import hashlib
    import hmac
    import json
    import time

    from rest_framework.test import APIClient

    from .models import CommunicationDispatch
    from .test_fr_com import _setup_com_env
    fx = _setup_com_env()
    row = CommunicationDispatch.objects.create(dispatch_number="TEST-RECEIPT-1", hospital=fx["hospital"],
        dedup_key="test-receipt", event_type="apt.confirmed", event_key="test-receipt",
        resource_type="Appointment", recipient_user=fx["pat_user"], channel="sms", language="en",
        rendered_subject="Notice", rendered_body="Visit available.", status="sent",
        provider_key="test-gateway", provider_message_id="provider-123")
    body = json.dumps({"correlation_id": str(row.id), "provider_message_id": "provider-123", "status": "delivered"})
    stamp = str(int(time.time()))
    signature = hmac.new(b"diagnostic-secret", (stamp + "." + body).encode(), hashlib.sha256).hexdigest()
    client = APIClient()
    url = "/api/v1/notifications/receipts/sms/"
    assert client.post(url, body, content_type="application/json", HTTP_X_NEXTCARE_TIMESTAMP=stamp,
                       HTTP_X_NEXTCARE_SIGNATURE="invalid").status_code == 403
    for _ in range(2):
        response = client.post(url, body, content_type="application/json", HTTP_X_NEXTCARE_TIMESTAMP=stamp,
                               HTTP_X_NEXTCARE_SIGNATURE=signature)
        assert response.status_code == 200, response.content
    row.refresh_from_db()
    assert row.status == "delivered" and row.delivered_at is not None


@pytest.mark.django_db
def test_scheduled_delivery_waits_until_due():
    from datetime import timedelta

    from django.utils import timezone

    from .models import CommunicationDispatch
    from .tasks import process_pending_deliveries
    from .test_fr_com import _setup_com_env
    fx = _setup_com_env()
    NotificationPreference.objects.update_or_create(user=fx["pat_user"], defaults={"email_opt_in": True})
    row = CommunicationDispatch.objects.create(dispatch_number="TEST-SCHEDULED-1", hospital=fx["hospital"],
        dedup_key="test-scheduled", event_type="apt.confirmed", event_key="test-scheduled",
        resource_type="Appointment", recipient_user=fx["pat_user"], recipient_patient_id=fx["patient_1"].id,
        channel="email", language="en", rendered_subject="Notice", rendered_body="Visit available.",
        status=DeliveryStatus.SCHEDULED, scheduled_at=timezone.now() + timedelta(hours=1))
    adapter = SimpleNamespace(adapter_key="test", send=lambda **kw: {"provider_message_id": "accepted-2"})
    with patch("apps.notifications.com_services.get_external_channel_adapter", return_value=adapter):
        process_pending_deliveries()
        row.refresh_from_db()
        assert row.status == DeliveryStatus.SCHEDULED and not row.attempts.exists()
        row.scheduled_at = timezone.now() - timedelta(seconds=1)
        row.save(update_fields=["scheduled_at"])
        process_pending_deliveries()
    row.refresh_from_db()
    assert row.status == DeliveryStatus.SENT and row.attempts.count() == 1


@pytest.mark.django_db
def test_scoped_reporting_and_export_are_audited():
    from apps.audit.models import AuditEvent
    from apps.iam.models import PermissionAction, Role

    from .test_fr_com import _grant_perm, _setup_com_env
    fx = _setup_com_env()
    client = fx["admin_client"]
    denied = client.post("/api/v1/notifications/reports/export/", {}, format="json")
    assert denied.status_code == 403
    _grant_perm(Role.objects.get(code="R-01"), "FR-COM", "report", PermissionAction.EXPORT)
    overview = client.get("/api/v1/notifications/overview/")
    assert overview.status_code == 200, overview.content
    assert "attempt_outcomes" in overview.json()["data"]
    exported = client.post("/api/v1/notifications/reports/export/", {}, format="json")
    assert exported.status_code == 200, exported.content
    assert "rendered_body" not in exported.json()["data"]["fields"]
    assert AuditEvent.objects.filter(action="com.report.exported").exists()


@pytest.mark.django_db
def test_in_app_language_template_is_pinned_on_replay():
    from .models import CommunicationDispatch, NotificationTemplate
    from .services import create_notifications_for_users
    from .test_fr_com import _setup_com_env
    fx = _setup_com_env()
    user = fx["pat_user"]
    NotificationPreference.objects.update_or_create(user=user, defaults={"preferred_language": "te"})
    template = NotificationTemplate.objects.create(hospital=fx["hospital"], template_code="AAA_TEST_TE",
        event_type="apt.confirmed", language="te", channel="in_app",
        subject_template="తెలుగు సమాచారం", body_template="మీ అపాయింట్‌మెంట్ నిర్ధారించబడింది.",
        created_by=user, updated_by=user)
    kwargs = dict(recipient_users=[user], event_type="apt.confirmed", event_key="test-language",
        title="Appointment confirmed", message="Your appointment is confirmed.", resource_type="appointment",
        resource_id=uuid4(), module_code="FR-APT", workspace_slug="patient", hospital_id=fx["hospital"].id)
    first = create_notifications_for_users(**kwargs)[0]
    assert first.title == template.subject_template
    assert CommunicationDispatch.objects.get(notification=first).template_id == template.id
    template.subject_template = "Updated"
    template.version = 2
    template.save()
    assert create_notifications_for_users(**kwargs)[0].title == first.title


@pytest.mark.django_db
def test_revoked_grant_cannot_access_communication():
    from django.utils import timezone
    from rest_framework.exceptions import PermissionDenied

    from apps.iam.models import PermissionAction, WorkspaceGrant

    from .com_services import resolve_com_actor_context
    from .test_fr_com import _setup_com_env
    fx = _setup_com_env()
    user = fx["admin_user"]
    grant = WorkspaceGrant.objects.filter(user_role__user=user, revoked_at__isnull=True).first()
    assert grant is not None
    grant.revoked_at = timezone.now()
    grant.save(update_fields=["revoked_at"])
    request = SimpleNamespace(user=user, active_grant=grant, auth=None)
    with pytest.raises(PermissionDenied):
        resolve_com_actor_context(request, required_permissions=[("FR-COM", "dispatch", PermissionAction.VIEW)])
