import pytest
from rest_framework.test import APIClient
from django.utils import timezone

from apps.appointments.tests import _attach_session
from apps.iam.models import Workspace, WorkspaceGrant, Role, PermissionAction, ScopeType
from .test_fr_com import _setup_com_env, _grant_perm, _get_portal_ws
from .models import HospitalAnnouncement, Notification


@pytest.mark.django_db
def test_staff_workspace_rejects_other_audiences_and_hospital_routes():
    fx = _setup_com_env()
    admin = fx["admin_client"]
    assert admin.get("/api/v1/notifications/staff/announcements/").status_code == 403
    role = Role.objects.get(code="R-01")
    for action in (PermissionAction.VIEW, PermissionAction.CREATE, PermissionAction.UPDATE):
        _grant_perm(role, "FR-COM", "staff_announcement", action, ScopeType.HOSPITAL)
    grant = WorkspaceGrant.objects.create(user_role=fx["admin_grant"].user_role,
        workspace=_get_portal_ws("hrms"), valid_from=timezone.now(), approved_by=fx["admin_user"])
    client = APIClient()
    _attach_session(client, fx["admin_user"], grant)
    url = "/api/v1/notifications/staff/announcements/"
    payload = {"title": "Staff notice", "message": "Check the staff workspace.", "language": "en"}
    assert client.post(url, {**payload, "target_workspace_slug": "patient"}, format="json").status_code == 400
    assert client.post(url, {**payload, "target_role_codes": ["R-14"]}, format="json").status_code == 400
    created = client.post(url, payload, format="json")
    assert created.status_code == 201, created.content
    row = HospitalAnnouncement.objects.get(pk=created.json()["data"]["id"])
    assert row.target_workspace_slug == "hrms"
    assert client.get(url).status_code == 200
    import uuid
    published = client.post(url + str(row.id) + "/transition/", {"action": "publish"},
        format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert published.status_code == 200, published.content
    notifications = Notification.objects.filter(resource_id=row.id, event_type="com.hospital_announcement")
    assert notifications.exists()
    assert not notifications.exclude(recipient_user__identity_type="staff").exists()
    history = client.get("/api/v1/notifications/staff/history/")
    assert history.status_code == 200
    assert history.json()["data"]
    assert client.get(url + str(row.id) + "/history/").status_code == 200
    assert admin.get(url + str(row.id) + "/history/").status_code == 403


@pytest.mark.django_db
def test_reminder_settings_are_permission_checked_and_persisted():
    fx = _setup_com_env()
    assert fx["pat1_client"].get("/api/v1/notifications/reminders/").status_code == 403
    client = fx["admin_client"]
    url = "/api/v1/notifications/reminders/"
    values = {"appointment_minutes": [60, 30, 60], "followup_days": -1, "maintenance_days": 3}
    assert client.put(url, {**values, "appointment_minutes": [0]}, format="json").status_code == 400
    response = client.put(url, values, format="json")
    assert response.status_code == 200, response.content
    assert client.get(url).json()["data"]["appointment_minutes"] == [30, 60]
    from .reminder_config import reminder_settings
    assert reminder_settings(fx["hospital"].id)["maintenance_days"] == 3
    assert client.get("/api/v1/notifications/configuration/history/").status_code == 200
    assert client.get("/api/v1/notifications/configuration/diagnostics/").status_code == 200
    from unittest.mock import patch
    from .tasks import process_reminders
    with patch("apps.notifications.tasks._process_reminders_for_hospital") as worker:
        process_reminders()
    worker.assert_any_call(fx["hospital"].id, [30, 60], -1, 3)

def test_external_consent_does_not_suppress_in_app():
    from .com_services import _is_suppressed_by_preference
    from .models import NotificationPreference
    pref = NotificationPreference(sms_opt_in=False, email_opt_in=False, whatsapp_opt_in=False, allow_in_app=True)
    assert _is_suppressed_by_preference(pref=pref, channel="sms", event_type="apt.confirmed")
    assert not _is_suppressed_by_preference(pref=pref, channel="in_app", event_type="apt.confirmed")
