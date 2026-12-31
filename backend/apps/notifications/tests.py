import asyncio
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from asgiref.sync import sync_to_async
from django.conf import settings as django_settings
from django.db import connections, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from redis.exceptions import ConnectionError as RedisConnectionError
from rest_framework.test import APIClient

from apps.administration.models import Department, ServiceCatalog, Tariff
from apps.audit.models import AuditEvent
from apps.billing.models import BillingChargeStatus
from apps.billing.tasks import consume_pending_charge_outbox
from apps.billing.tests import _json_post, _login_client, _seed_dev_users
from apps.common.realtime import (
    APPROVED_WS_EVENT_TYPES,
    validate_realtime_envelope_async,
)
from apps.iam.models import (
    AccountState,
    PermissionAction,
    Role,
    RolePermission,
    ScopeType,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)
from apps.integration.models import IntegrationOutbox, OutboxStatus
from apps.notifications.models import Notification, NotificationPriority
from apps.notifications.services import (
    create_notifications_for_users,
    notify_scoped_recipients,
    resolve_scoped_recipients,
    try_notify_scoped_recipients,
)
from config.asgi import application


@override_settings(DEBUG=True)
@pytest.mark.django_db
def test_notif_auth_session_grant_revocation_and_user_isolation(settings):
    password = _seed_dev_users(settings.REPO_ROOT)
    bil_user = User.objects.get(username="demo.billing")
    rec_user = User.objects.get(username="demo.reception")
    admin_user = User.objects.get(username="demo.admin")
    bil_ws = Workspace.objects.get(slug="billing")
    bil_role = Role.objects.get(code="R-10")
    bil_dept = Department.objects.get(code="BIL")

    other_bil = User.objects.create_user(
        username="billing.peer",
        email="billing.peer@nextcare.local",
        password=password,
        first_name="Peer",
        last_name="Billing",
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    now = timezone.now()
    other_ur = UserRole.objects.create(
        user=other_bil,
        role=bil_role,
        department=bil_dept,
        valid_from=now,
        assigned_by=admin_user,
    )
    WorkspaceGrant.objects.create(
        user_role=other_ur,
        workspace=bil_ws,
        valid_from=now,
        approved_by=admin_user,
    )

    anon = APIClient()
    assert anon.get("/api/v1/notifications/").status_code == 401
    assert anon.get("/api/v1/notifications/unread-count/").status_code == 401
    assert anon.post(f"/api/v1/notifications/{uuid.uuid4()}/read/").status_code == 401
    assert anon.post("/api/v1/notifications/read-all/").status_code == 401

    notif = create_notifications_for_users(
        recipient_users=[bil_user],
        event_type="bil.invoice_finalized",
        event_key=f"iso-inv-{uuid.uuid4()}",
        title="Invoice INV-2026-009999 finalized",
        message="Ready for settlement in Billing workspace.",
        resource_type="invoice",
        resource_id=uuid.uuid4(),
        module_code="FR-BIL",
        workspace_slug="billing",
        department_id=bil_dept.id,
        action_path="/portal/billing",
    )[0]

    # Other billing user & receptionist cannot see or mark demo.billing's notification
    peer_client = _login_client("billing.peer", password, "billing")
    assert peer_client.get("/api/v1/notifications/unread-count/").json()["data"]["unread_count"] == 0
    assert peer_client.get("/api/v1/notifications/").json()["data"] == []
    assert peer_client.post(f"/api/v1/notifications/{notif.id}/read/").status_code == 404

    rec_client = _login_client("demo.reception", password, "reception")
    assert rec_client.get("/api/v1/notifications/unread-count/").json()["data"]["unread_count"] == 0
    assert rec_client.post(f"/api/v1/notifications/{notif.id}/read/").status_code == 404

    bil_client = _login_client("demo.billing", password, "billing")
    assert bil_client.get("/api/v1/notifications/unread-count/").json()["data"]["unread_count"] == 1
    list_res = bil_client.get("/api/v1/notifications/")
    assert list_res.status_code == 200
    assert len(list_res.json()["data"]) == 1
    assert list_res.json()["data"][0]["deep_link_allowed"] is True

    # Revoking active workspace grant immediately blocks access cleanly (403)
    grant = WorkspaceGrant.objects.filter(
        user_role__user=bil_user, workspace=bil_ws, revoked_at__isnull=True
    ).first()
    assert grant is not None
    grant.revoked_at = timezone.now()
    grant.save(update_fields=["revoked_at"])

    assert bil_client.get("/api/v1/notifications/").status_code == 401
    assert bil_client.get("/api/v1/notifications/unread-count/").status_code == 401
    assert bil_client.post(f"/api/v1/notifications/{notif.id}/read/").status_code == 401
    assert bil_client.post("/api/v1/notifications/read-all/").status_code == 401
    notif.refresh_from_db()
    assert notif.read_at is None
    assert rec_user.id != bil_user.id


@override_settings(DEBUG=True)
@pytest.mark.django_db
def test_notif_server_side_recipient_resolution_and_department_isolation(settings):
    password = _seed_dev_users(settings.REPO_ROOT)
    opd_dept = Department.objects.get(code="OPD-GEN")
    emer_dept = Department.objects.get(code="EMER")
    doc_role = Role.objects.get(code="R-03")
    doc_ws = Workspace.objects.get(slug="doctor")

    doc_opd = User.objects.get(username="demo.doctor")
    admin_user = User.objects.get(username="demo.admin")
    doc_emer = User.objects.create_user(
        username="doc.emer",
        email="doc.emer@nextcare.local",
        password=password,
        first_name="Emergency",
        last_name="Doctor",
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    now = timezone.now()
    ur_emer = UserRole.objects.create(
        user=doc_emer,
        role=doc_role,
        department=emer_dept,
        valid_from=now,
        assigned_by=admin_user,
    )
    WorkspaceGrant.objects.create(
        user_role=ur_emer, workspace=doc_ws, valid_from=now, approved_by=admin_user
    )

    # Nullable-department R-03 user must NOT resolve for department-scoped notification
    doc_nullable = User.objects.create_user(
        username="doc.null",
        email="doc.null@nextcare.local",
        password=password,
        first_name="NullDept",
        last_name="Doctor",
        account_state=AccountState.ACTIVE,
        is_active=True,
    )
    ur_null = UserRole.objects.create(
        user=doc_nullable,
        role=doc_role,
        department=None,
        valid_from=now,
        assigned_by=admin_user,
    )
    WorkspaceGrant.objects.create(
        user_role=ur_null, workspace=doc_ws, valid_from=now, approved_by=admin_user
    )

    # Suspended user must NOT resolve
    doc_suspended = User.objects.create_user(
        username="doc.susp",
        email="doc.susp@nextcare.local",
        password=password,
        first_name="Suspended",
        last_name="Doctor",
        account_state=AccountState.SUSPENDED,
        is_active=False,
    )
    ur_susp = UserRole.objects.create(
        user=doc_suspended,
        role=doc_role,
        department=opd_dept,
        valid_from=now,
        assigned_by=admin_user,
    )
    WorkspaceGrant.objects.create(
        user_role=ur_susp, workspace=doc_ws, valid_from=now, approved_by=admin_user
    )

    resolved = resolve_scoped_recipients(
        workspace_slug="doctor",
        department_id=opd_dept.id,
        role_codes=("R-03",),
        required_permission=("FR-PAT", "patient", PermissionAction.VIEW),
    )
    assert [u.username for u in resolved] == ["demo.doctor"]

    created = notify_scoped_recipients(
        workspace_slug="doctor",
        department_id=opd_dept.id,
        role_codes=("R-03",),
        required_permission=("FR-PAT", "patient", PermissionAction.VIEW),
        event_type="nur.completed",
        event_key=f"nur-opd-{uuid.uuid4()}",
        title="Outpatient vitals completed",
        message="Patient vitals handoff is ready for doctor review.",
        resource_type="nursing_assessment",
        resource_id=uuid.uuid4(),
        module_code="FR-NUR",
        priority=NotificationPriority.HIGH,
        action_path="/portal/doctor",
    )
    assert len(created) == 1 and created[0].recipient_user_id == doc_opd.id

    # Cross-department doctor sees 0 OPD-GEN notifications and cannot mark read
    emer_client = _login_client("doc.emer", password, "doctor")
    assert emer_client.get("/api/v1/notifications/unread-count/").json()["data"]["unread_count"] == 0
    assert emer_client.post(f"/api/v1/notifications/{created[0].id}/read/").status_code == 404

    # Hospital-wide notification with deep link to unauthorized workspace reports deep_link_allowed=False
    grant_opd = WorkspaceGrant.objects.filter(
        user_role__user=doc_opd, workspace=doc_ws, revoked_at__isnull=True
    ).first()
    assert grant_opd is not None
    bil_dept = Department.objects.get(code="BIL")
    cross_ws_notif = create_notifications_for_users(
        recipient_users=[doc_opd],
        event_type="iam.grant_changed",
        event_key=f"iam-dl-{uuid.uuid4()}",
        title="Workspace reference updated",
        message="Billing link requires explicit Billing portal grant.",
        resource_type="workspace_grant",
        resource_id=grant_opd.id,
        module_code="FR-IAM",
        workspace_slug="",
        action_path="/portal/billing",
    )[0]
    assert bil_dept.id != opd_dept.id
    doc_client = _login_client("demo.doctor", password, "doctor")
    rows = {row["id"]: row for row in doc_client.get("/api/v1/notifications/").json()["data"]}
    assert rows[str(created[0].id)]["deep_link_allowed"] is True
    assert rows[str(cross_ws_notif.id)]["deep_link_allowed"] is False


@override_settings(DEBUG=True)
@pytest.mark.django_db
def test_notif_idempotency_uniqueness_and_phi_guards(settings):
    _seed_dev_users(settings.REPO_ROOT)
    bil_user = User.objects.get(username="demo.billing")
    shared_key = f"idemp-key-{uuid.uuid4()}"

    first = create_notifications_for_users(
        recipient_users=[bil_user, bil_user],
        event_type="bil.charge_ready",
        event_key=shared_key,
        title="Charge posted",
        message="Pending billable charge awaiting draft invoice.",
        resource_type="billing_charge_request",
        resource_id=uuid.uuid4(),
        workspace_slug="billing",
    )
    second = create_notifications_for_users(
        recipient_users=[bil_user],
        event_type="bil.charge_ready",
        event_key=shared_key,
        title="Charge posted duplicate",
        message="Duplicate replay should preserve first notification.",
        resource_type="billing_charge_request",
        resource_id=uuid.uuid4(),
        workspace_slug="billing",
    )
    assert len(first) == 1 and len(second) == 1
    assert first[0].id == second[0].id
    assert Notification.objects.filter(recipient_user=bil_user, event_key=shared_key).count() == 1

    # Validation rejects unapproved event_type, external action_path, and phone/email leaks
    with pytest.raises(ValueError, match="Unsupported notification event_type"):
        create_notifications_for_users(
            recipient_users=[bil_user],
            event_type="arbitrary.custom",
            event_key=f"bad-evt-{uuid.uuid4()}",
            title="Bad event",
            message="Should reject",
            resource_type="invoice",
        )
    with pytest.raises(ValueError, match="action_path"):
        create_notifications_for_users(
            recipient_users=[bil_user],
            event_type="bil.charge_ready",
            event_key=f"bad-url-{uuid.uuid4()}",
            title="External redirect",
            message="Blocked external link.",
            resource_type="invoice",
            action_path="https://evil.example/phish",
        )
    with pytest.raises(ValueError, match="email addresses or phone numbers"):
        create_notifications_for_users(
            recipient_users=[bil_user],
            event_type="pat.registered",
            event_key=f"bad-phi-{uuid.uuid4()}",
            title="Patient registered",
            message="Call 9876543210 immediately.",
            resource_type="patient",
        )


@override_settings(DEBUG=True)
@pytest.mark.django_db(transaction=True)
def test_notif_rollback_ws_resilience_filters_and_csrf_read_lifecycle(settings):
    password = _seed_dev_users(settings.REPO_ROOT)
    bil_user = User.objects.get(username="demo.billing")

    # 1. Transaction rollback creates 0 rows and emits 0 WS events
    rb_key = f"rb-{uuid.uuid4()}"
    with (
        patch("apps.notifications.services.emit_workspace_event") as mocked_ws,
        pytest.raises(RuntimeError, match="abort"),
        transaction.atomic(),
    ):
        create_notifications_for_users(
            recipient_users=[bil_user],
            event_type="bil.invoice_finalized",
            event_key=rb_key,
            title="Should rollback",
            message="Aborted transaction must not persist.",
            resource_type="invoice",
            workspace_slug="billing",
        )
        raise RuntimeError("abort")
    assert not Notification.objects.filter(event_key=rb_key).exists()
    assert mocked_ws.call_count == 0

    # 2. Redis/WS failure leaves durable row committed cleanly and REST still works
    ws_fail_key = f"ws-down-{uuid.uuid4()}"
    with patch(
        "apps.notifications.services.emit_workspace_event",
        side_effect=RedisConnectionError("redis offline"),
    ):
        n1 = create_notifications_for_users(
            recipient_users=[bil_user],
            event_type="pay.refund_requested",
            event_key=ws_fail_key,
            title="Refund approval pending",
            message="Refund request awaiting independent Finance review.",
            resource_type="refund",
            workspace_slug="billing",
            priority=NotificationPriority.HIGH,
            action_path="/portal/billing",
        )[0]
    n2 = create_notifications_for_users(
        recipient_users=[bil_user],
        event_type="bil.charge_reconciliation_required",
        event_key=f"rec-req-{uuid.uuid4()}",
        title="Charge held for missing tariff",
        message="Resolve missing active SELF_PAY tariff in Reconciliation.",
        resource_type="billing_charge_request",
        workspace_slug="billing",
        priority=NotificationPriority.URGENT,
        action_path="/portal/billing",
    )[0]

    # CSRF check on POST /read/ and /read-all/
    csrf_client = APIClient(enforce_csrf_checks=True)
    csrf_client.get("/api/v1/auth/portals/")
    csrf_token = csrf_client.cookies[django_settings.CSRF_COOKIE_NAME].value
    login_res = csrf_client.post(
        "/api/v1/auth/login/",
        data={"username": "demo.billing", "password": password, "workspace_slug": "billing"},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert login_res.status_code == 200
    assert csrf_client.post(f"/api/v1/notifications/{n1.id}/read/").status_code == 403

    csrf_token = csrf_client.cookies[django_settings.CSRF_COOKIE_NAME].value
    # Filtering & pagination
    urgent_list = csrf_client.get("/api/v1/notifications/?unread_only=true&priority=urgent")
    assert urgent_list.status_code == 200
    assert urgent_list.json()["meta"]["pagination"]["count"] == 1
    assert urgent_list.json()["data"][0]["id"] == str(n2.id)

    # Mark single notification read idempotently (preserves earliest read_at)
    r1 = csrf_client.post(
        f"/api/v1/notifications/{n1.id}/read/",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert r1.status_code == 200
    first_read_at = r1.json()["data"]["read_at"]
    assert r1.json()["data"]["is_read"] is True
    assert AuditEvent.objects.filter(
        action="notification.read", resource_id=n1.id
    ).count() == 1

    r1_dup = csrf_client.post(
        f"/api/v1/notifications/{n1.id}/read/",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert r1_dup.status_code == 200
    assert r1_dup.json()["data"]["read_at"] == first_read_at
    assert AuditEvent.objects.filter(
        action="notification.read", resource_id=n1.id
    ).count() == 1

    # Unread count decremented to 1, then read-all marks remaining unread
    assert csrf_client.get("/api/v1/notifications/unread-count/").json()["data"]["unread_count"] == 1
    read_all = csrf_client.post(
        "/api/v1/notifications/read-all/",
        data={},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert read_all.status_code == 200
    assert read_all.json()["data"]["updated_count"] == 1
    assert read_all.json()["data"]["unread_count"] == 0
    assert csrf_client.get("/api/v1/notifications/unread-count/").json()["data"]["unread_count"] == 0


class NotificationRealtimeAndProducerPGTests(TransactionTestCase):
    """Real PostgreSQL tests for invoice finalization, dead-outbox failure, and WS delivery."""

    def test_notif_ws_zero_phi_and_billing_finalization_plus_dead_outbox_producers(self):
        assert "notification.created" in APPROVED_WS_EVENT_TYPES
        with override_settings(DEBUG=True):
            password = _seed_dev_users(django_settings.REPO_ROOT)

        dept_bil = Department.objects.get(code="BIL")
        svc, _ = ServiceCatalog.objects.get_or_create(
            service_code="NOTIF-SVC-1",
            defaults={
                "name": "Notification Billing Test Service",
                "service_category": "PROCEDURE",
                "department": dept_bil,
                "is_active": True,
            },
        )
        Tariff.objects.get_or_create(
            service=svc,
            payer_category="SELF_PAY",
            defaults={
                "unit_price": Decimal("500.00"),
                "effective_from": timezone.now() - timedelta(days=1),
                "is_active": True,
            },
        )

        # Ensure RolePermission supports FR-BIL reconciliation on R-01 for dead-outbox admin alert
        assert RolePermission.objects.filter(
            role__code="R-01",
            permission__module_code="FR-BIL",
            permission__resource_code="reconciliation",
            permission__action=PermissionAction.UPDATE,
            scope_type=ScopeType.HOSPITAL,
        ).exists()

        bil_client = _login_client("demo.billing", password, "billing")
        doc_client = _login_client("demo.doctor", password, "doctor")
        admin_client = _login_client("demo.admin", password, "administration")

        patient_id = str(uuid.uuid4())
        chg_res = _json_post(
            bil_client,
            "/api/v1/billing/charges/",
            {
                "patient_id": patient_id,
                "source_module": "FR-BIL",
                "source_record_id": str(uuid.uuid4()),
                "charge_key": f"notif-chg-{uuid.uuid4().hex[:8]}",
                "service_code": "NOTIF-SVC-1",
                "quantity": "1.000",
                "performed_at": timezone.now().isoformat(),
            },
            idempotency_key=f"notif-chg-{uuid.uuid4()}",
        )
        assert chg_res.status_code == 201
        charge_id = chg_res.json()["data"]["id"]

        inv_res = _json_post(
            bil_client,
            "/api/v1/billing/invoices/",
            {
                "patient_id": patient_id,
                "invoice_type": "OPD",
                "charge_request_ids": [charge_id],
            },
            idempotency_key=f"notif-inv-{uuid.uuid4()}",
        )
        assert inv_res.status_code == 201
        inv_id = inv_res.json()["data"]["id"]

        cookie_name = django_settings.SESSION_COOKIE_NAME
        bil_headers = [
            (b"host", b"127.0.0.1:8000"),
            (b"origin", b"http://127.0.0.1:8000"),
            (b"cookie", f"{cookie_name}={bil_client.cookies[cookie_name].value}".encode("ascii")),
        ]
        doc_headers = [
            (b"host", b"127.0.0.1:8000"),
            (b"origin", b"http://127.0.0.1:8000"),
            (b"cookie", f"{cookie_name}={doc_client.cookies[cookie_name].value}".encode("ascii")),
        ]
        connections.close_all()

        async def _connect_and_collect(path, headers, *, trigger_fn=None, wait_for_notif=False, done_ev=None):
            incoming: asyncio.Queue = asyncio.Queue()
            await incoming.put({"type": "websocket.connect"})
            sent: list[dict] = []
            accepted = False
            connected_ev = asyncio.Event()
            notif_ev = asyncio.Event()

            async def receive():
                return await incoming.get()

            async def send(msg):
                nonlocal accepted
                if msg["type"] == "websocket.accept":
                    accepted = True
                elif msg["type"] == "websocket.send":
                    parsed = json.loads(msg["text"])
                    sent.append(parsed)
                    if parsed.get("event_type") == "workspace.ws.connected":
                        connected_ev.set()
                    elif parsed.get("event_type") == "notification.created":
                        notif_ev.set()

            scope = {
                "type": "websocket",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "scheme": "ws",
                "path": path,
                "raw_path": path.encode("ascii"),
                "query_string": b"",
                "headers": headers,
                "client": ("127.0.0.1", 12345),
                "server": ("127.0.0.1", 8000),
                "subprotocols": [],
            }
            task = asyncio.create_task(application(scope, receive, send))
            await asyncio.wait_for(connected_ev.wait(), timeout=10.0)
            if trigger_fn is not None:
                await trigger_fn()
            if wait_for_notif:
                await asyncio.wait_for(notif_ev.wait(), timeout=10.0)
            if done_ev is not None:
                await asyncio.wait_for(done_ev.wait(), timeout=10.0)
            await incoming.put({"type": "websocket.disconnect", "code": 1000})
            await asyncio.wait_for(task, timeout=10.0)
            return accepted, sent

        async def _drive():
            fin_done = asyncio.Event()

            async def _finalize():
                try:
                    resp = await sync_to_async(_json_post, thread_sensitive=True)(
                        bil_client,
                        f"/api/v1/billing/invoices/{inv_id}/finalize/",
                        {},
                        idempotency_key=f"notif-fin-{uuid.uuid4()}",
                    )
                    assert resp.status_code == 200
                finally:
                    fin_done.set()

            (acc_bil, bil_msgs), (acc_doc, doc_msgs) = await asyncio.gather(
                _connect_and_collect(
                    "/ws/v1/workspace/billing/",
                    bil_headers,
                    trigger_fn=_finalize,
                    wait_for_notif=True,
                ),
                _connect_and_collect(
                    "/ws/v1/workspace/doctor/",
                    doc_headers,
                    done_ev=fin_done,
                ),
            )
            assert acc_bil and acc_doc
            notif_bil = [m for m in bil_msgs if m.get("event_type") == "notification.created"]
            notif_doc = [m for m in doc_msgs if m.get("event_type") == "notification.created"]
            assert len(notif_bil) == 1
            assert notif_doc == []

            ev = notif_bil[0]
            await validate_realtime_envelope_async(ev)
            assert ev["resource_type"] == "notification"
            assert ev["status"] == "unread"
            assert "title" not in ev and "message" not in ev
            assert "INV-" not in json.dumps(ev)

        asyncio.run(_drive())

        # REST check on Billing after finalize
        bil_rest = bil_client.get("/api/v1/notifications/?event_type=bil.invoice_finalized")
        assert bil_rest.status_code == 200
        assert len(bil_rest.json()["data"]) == 1
        assert bil_rest.json()["data"][0]["resource_id"] == inv_id
        assert bil_rest.json()["data"][0]["deep_link_allowed"] is True

        # Dead outbox failure creates sys.processing_failure notification for administration
        dead_outbox_id = uuid.uuid4()
        dead_corr_id = uuid.uuid4()
        IntegrationOutbox.objects.create(
            id=dead_outbox_id,
            event_id=uuid.uuid4(),
            event_type="billing.charge_requested.v1",
            schema_version=1,
            aggregate_type="Encounter",
            aggregate_id=uuid.uuid4(),
            payload={
                "event_id": str(uuid.uuid4()),
                "event_type": "billing.charge_requested.v1",
                "schema_version": 1,
                "source_module": "FR-OPD",
                "source_record_id": str(uuid.uuid4()),
                "patient_id": patient_id,
                "service_code": "MISSING-TARIFF-XYZ",
                "charge_key": "consultation",
                "quantity": "1.000",
                "performed_at": timezone.now().isoformat(),
                "idempotency_key": f"dead-{dead_outbox_id}",
                "correlation_id": str(dead_corr_id),
            },
            occurred_at=timezone.now(),
            available_at=timezone.now(),
            status=OutboxStatus.PENDING,
            correlation_id=dead_corr_id,
        )
        res = consume_pending_charge_outbox(outbox_id=str(dead_outbox_id))
        assert res["rejected"] == 1
        assert IntegrationOutbox.objects.get(id=dead_outbox_id).status == OutboxStatus.DEAD
        assert BillingChargeStatus is not None

        adm_rest = admin_client.get("/api/v1/notifications/?event_type=sys.processing_failure")
        assert adm_rest.status_code == 200
        assert len(adm_rest.json()["data"]) == 1
        assert adm_rest.json()["data"][0]["priority"] == "high"
        assert adm_rest.json()["data"][0]["deep_link_allowed"] is True
        connections.close_all()


@override_settings(DEBUG=True)
@pytest.mark.django_db(transaction=True)
def test_try_notify_savepoint_preserves_outer_financial_transaction_on_db_error(settings):
    _seed_dev_users(settings.REPO_ROOT)
    dept_bil = Department.objects.get(code="BIL")
    svc_code = f"SP-{uuid.uuid4().hex[:8]}"

    def _failing_resolver(**_kwargs):
        with connections["default"].cursor() as cur:
            cur.execute("SELECT 1 / 0")
        return []

    with (
        patch(
            "apps.notifications.services.resolve_scoped_recipients",
            side_effect=_failing_resolver,
        ),
        transaction.atomic(),
    ):
        svc = ServiceCatalog.objects.create(
            service_code=svc_code,
            name="Savepoint Outer Commit Service",
            service_category="PROCEDURE",
            department=dept_bil,
            is_active=True,
        )
        rows = try_notify_scoped_recipients(
            workspace_slug="billing",
            event_type="bil.invoice_finalized",
            event_key=f"sp-fail-{uuid.uuid4()}",
            title="Should isolate DB error",
            message="Outer financial/master transaction must survive savepoint rollback.",
            resource_type="service_catalog",
            resource_id=svc.id,
        )
        assert rows == []

    assert ServiceCatalog.objects.filter(service_code=svc_code).exists()


@override_settings(DEBUG=True)
@pytest.mark.django_db
def test_adm_master_changed_notification_producer_and_workspace_isolation(settings):
    password = _seed_dev_users(settings.REPO_ROOT)
    admin_client = _login_client("demo.admin", password, "administration")
    rec_client = _login_client("demo.reception", password, "reception")
    bil_client = _login_client("demo.billing", password, "billing")

    dept_res = _json_post(
        admin_client,
        "/api/v1/admin/departments/",
        {
            "code": f"ADM-{uuid.uuid4().hex[:5].upper()}",
            "name": "Telemetry Admin Unit",
            "is_clinical": False,
            "allows_appointments": False,
        },
        idempotency_key=f"adm-dept-{uuid.uuid4()}",
    )
    assert dept_res.status_code == 201
    dept_id = dept_res.json()["data"]["id"]

    adm_list = admin_client.get("/api/v1/notifications/?event_type=adm.master_changed")
    assert adm_list.status_code == 200
    rows = adm_list.json()["data"]
    assert any(r["resource_id"] == dept_id and r["deep_link_allowed"] is True for r in rows)
    assert rec_client.get("/api/v1/notifications/?event_type=adm.master_changed").json()["data"] == []
    assert bil_client.get("/api/v1/notifications/?event_type=adm.master_changed").json()["data"] == []
