import asyncio
import contextlib
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from asgiref.sync import sync_to_async
from django.conf import settings as django_settings
from django.core.management import call_command
from django.db import connections
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import Department, ServiceCatalog, Tariff
from apps.appointments.tests import seed_appointment_fixtures
from apps.audit.models import AuditEvent, AuditOutcome
from apps.billing.models import (
    BillingChargeRequest,
    BillingChargeStatus,
    Invoice,
    OutpatientPayerSelection,
)
from apps.billing.services import (
    _safe_emit_billing_realtime,
    configure_outpatient_payer_selection,
    consume_billing_charge_requested_event,
)
from apps.billing.synthetic_contracts import episode, release_tariffs
from apps.common.realtime import RealtimePayloadError
from apps.iam.management.commands.seed_demo import _resolve_dev_password
from apps.iam.models import (
    AccountState,
    IdentityType,
    PortalAudience,
    Role,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)
from apps.integration.models import InboxStatus, IntegrationInbox
from apps.opd.models import Encounter, EncounterStatus
from config.asgi import application


def _seed_dev_users(settings_root):
    from apps.iam.models import RolePermission, ScopeType

    call_command("seed_demo")
    # Materialize fixture IDs once to avoid a correlated update over the seeded role matrix.
    grants = RolePermission.objects.filter(
        role__code="R-10", permission__module_code="FR-BIL", permission__resource_code="invoice",
    ).values_list("pk", flat=True)
    RolePermission.objects.filter(pk__in=list(grants)).update(scope_type=ScopeType.HOSPITAL)
    password = _resolve_dev_password(settings_root)
    admin_user = User.objects.get(username="demo.admin")
    now = timezone.now()

    fin_dept = Department.objects.filter(code="BIL").first()
    mgmt_dept = Department.objects.filter(code="ADM").first()

    # Ensure finance (R-11) & management (R-15) synthetic read users exist for RBAC matrix
    fin_ws, _ = Workspace.objects.get_or_create(
        slug="finance",
        defaults={
            "portal_index": 16,
            "name": "Finance",
            "audience": PortalAudience.STAFF,
            "is_enabled": True,
        },
    )
    mgmt_ws, _ = Workspace.objects.get_or_create(
        slug="management",
        defaults={
            "portal_index": 0,
            "name": "Management",
            "audience": PortalAudience.STAFF,
            "is_enabled": True,
        },
    )

    extra_specs = [
        ("test.cashier", "Test", "Cashier", "R-11", fin_dept, fin_ws),
        ("test.auditor", "Test", "Auditor", "R-15", mgmt_dept, mgmt_ws),
    ]
    for username, first_name, last_name, role_code, dept, ws in extra_specs:
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "first_name": first_name,
                "last_name": last_name,
                "identity_type": IdentityType.STAFF,
                "account_state": AccountState.ACTIVE,
                "is_active": True,
            },
        )
        if created:
            user.set_password(password)
            user.save(update_fields=["password"])
        role = Role.objects.get(code=role_code)
        ur, _ = UserRole.objects.get_or_create(
            user=user,
            role=role,
            department=dept,
            defaults={"valid_from": now, "assigned_by": admin_user, "is_active": True},
        )
        if not WorkspaceGrant.objects.filter(
            user_role=ur, workspace=ws, revoked_at__isnull=True
        ).exists():
            WorkspaceGrant.objects.create(
                user_role=ur, workspace=ws, valid_from=now, approved_by=admin_user
            )
    return password


def _login_client(username: str, password: str, workspace_slug: str) -> APIClient:
    client = APIClient()
    res = client.post(
        "/api/v1/auth/login/",
        {
            "username": username,
            "password": password,
            "workspace_slug": workspace_slug,
        },
        format="json",
    )
    assert res.status_code == 200, res.content
    return client


def _json_post(
    client: APIClient,
    url: str,
    payload: dict,
    *,
    idempotency_key: str | None = None,
):
    headers = {}
    if idempotency_key is not None:
        headers["HTTP_IDEMPOTENCY_KEY"] = idempotency_key
    return client.post(
        url,
        data=json.dumps(payload),
        content_type="application/json",
        **headers,
    )


@override_settings(DEBUG=True)
@pytest.mark.django_db
def test_fr_bil_rbac_matrix_and_denial_audit(settings):
    password = _seed_dev_users(settings.REPO_ROOT)

    anon = APIClient()
    assert anon.get("/api/v1/billing/charges/").status_code == 401
    assert anon.get("/api/v1/billing/invoices/").status_code == 401

    billing_client = _login_client("demo.billing", password, "billing")
    cashier_client = _login_client("test.cashier", password, "finance")
    auditor_client = _login_client("test.auditor", password, "management")
    admin_client = _login_client("demo.admin", password, "administration")
    reception_client = _login_client("demo.reception", password, "reception")
    doctor_client = _login_client("demo.doctor", password, "doctor")
    patient_client = _login_client("demo.patient", password, "patient")

    # R-10, R-11, R-15 can read charges and invoices
    for read_client in (billing_client, cashier_client, auditor_client):
        assert read_client.get("/api/v1/billing/charges/").status_code == 200
        assert read_client.get("/api/v1/billing/invoices/").status_code == 200

    # R-10 and R-01 can read reconciliation rejected queue; R-11/R-15 denied
    assert billing_client.get("/api/v1/billing/reconciliation/rejected/").status_code == 200
    admin_queue = admin_client.get("/api/v1/billing/reconciliation/rejected/")
    assert admin_queue.status_code == 200, admin_queue.content
    assert cashier_client.get("/api/v1/billing/reconciliation/rejected/").status_code == 403
    assert auditor_client.get("/api/v1/billing/reconciliation/rejected/").status_code == 403

    # R-01 denied on billing charges/invoices workspace-scoped endpoints
    assert admin_client.get("/api/v1/billing/charges/").status_code == 403
    assert admin_client.get("/api/v1/billing/invoices/").status_code == 403

    # R-05, R-03, R-14 strictly denied everywhere with AUTH_PERMISSION_DENIED + AuditEvent
    for denied_client in (reception_client, doctor_client, patient_client):
        res_c = denied_client.get("/api/v1/billing/charges/")
        assert res_c.status_code == 403
        assert res_c.json()["error"]["code"] == "AUTH_PERMISSION_DENIED"
        assert denied_client.get("/api/v1/billing/invoices/").status_code == 403
        assert (
            denied_client.get("/api/v1/billing/reconciliation/rejected/").status_code
            == 403
        )

    assert (
        AuditEvent.objects.filter(
            module_code="FR-BIL",
            action="auth.permission_denied",
            outcome=AuditOutcome.DENIED,
        ).count()
        >= 9
    )

    # R-11 cashier cannot create charges or draft invoices (403)
    sample_charge_body = {
        "patient_id": str(uuid.uuid4()),
        "source_module": "FR-BIL",
        "source_record_id": str(uuid.uuid4()),
        "charge_key": "manual-test",
        "service_code": "CONS-OPD-GEN",
        "quantity": "1.000",
        "performed_at": timezone.now().isoformat(),
    }
    assert (
        _json_post(
            cashier_client,
            "/api/v1/billing/charges/",
            sample_charge_body,
            idempotency_key=f"cashier-{uuid.uuid4()}",
        ).status_code
        == 403
    )


@override_settings(DEBUG=True)
@pytest.mark.django_db
def test_manual_charge_idempotency_canonical_charge_key_and_tariffs(settings):
    password = _seed_dev_users(settings.REPO_ROOT)
    billing_client = _login_client("demo.billing", password, "billing")
    dept = Department.objects.get(code="BIL")

    # Seed explicit 0.00 free service, inactive service, and expired service tariff
    free_svc = ServiceCatalog.objects.create(
        service_code="FREE-VACC-COUNSEL",
        name="Free Counseling",
        service_category="CONSULTATION",
        department=dept,
        is_active=True,
    )
    Tariff.objects.create(
        service=free_svc,
        payer_category="SELF_PAY",
        unit_price=Decimal("0.00"),
        effective_from=timezone.now() - timedelta(days=1),
        is_active=True,
    )

    no_tariff_svc = ServiceCatalog.objects.create(
        service_code="NO-TARIFF-SVC",
        name="Unpriced Procedure",
        service_category="PROCEDURE",
        department=dept,
        is_active=True,
    )
    Tariff.objects.create(
        service=no_tariff_svc,
        payer_category="SELF_PAY",
        unit_price=Decimal("200.00"),
        effective_from=timezone.now() - timedelta(days=10),
        effective_to=timezone.now() - timedelta(days=2),
        is_active=True,
    )

    patient_id = str(uuid.uuid4())
    src_id = str(uuid.uuid4())
    now_iso = timezone.now().isoformat()

    # Missing & invalid Idempotency-Key
    release_tariffs(ServiceCatalog.objects.get(service_code="CONS-OPD-GEN"), free_svc)
    base_payload = {
        "encounter_id": episode(patient_id),
        "patient_id": patient_id,
        "source_module": "FR-BIL",
        "source_record_id": src_id,
        "charge_key": "opd-manual-1",
        "service_code": "CONS-OPD-GEN",
        "quantity": "1.000",
        "performed_at": now_iso,
        "unit_price": "1.00",  # Client price spoof MUST be ignored
    }
    no_key_res = _json_post(billing_client, "/api/v1/billing/charges/", base_payload)
    assert no_key_res.status_code == 400
    assert no_key_res.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"

    bad_key_res = _json_post(
        billing_client,
        "/api/v1/billing/charges/",
        base_payload,
        idempotency_key="   ",
    )
    assert bad_key_res.status_code == 400
    assert bad_key_res.json()["error"]["code"] == "IDEMPOTENCY_KEY_INVALID"

    # Noncanonical charge_key variants must be rejected without silent repair
    for bad_ck in ("", " opd-manual-1", "OPD-MANUAL-1", "opd/bad", "a" * 81):
        bad_payload = dict(base_payload, charge_key=bad_ck)
        r = _json_post(
            billing_client,
            "/api/v1/billing/charges/",
            bad_payload,
            idempotency_key=f"bad-ck-{uuid.uuid4()}",
        )
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"

    # Create charge -> 201, authoritative 500.00 unit price overrides spoofed "1.00"
    idem_key = f"chg-{uuid.uuid4()}"
    created_res = _json_post(
        billing_client,
        "/api/v1/billing/charges/",
        base_payload,
        idempotency_key=idem_key,
    )
    assert created_res.status_code == 201, created_res.content
    charge_data = created_res.json()["data"]
    assert charge_data["unit_price"] == "500.00"
    assert charge_data["net_amount"] == "500.00"
    assert charge_data["charge_key"] == "opd-manual-1"

    # Exact idempotent replay -> 200 and zero duplicate charge rows
    replay_res = _json_post(
        billing_client,
        "/api/v1/billing/charges/",
        base_payload,
        idempotency_key=idem_key,
    )
    assert replay_res.status_code == 200
    assert replay_res.json()["data"]["id"] == charge_data["id"]

    # Same Idempotency-Key + different payload -> 409 IDEMPOTENCY_PAYLOAD_CONFLICT
    conflict_res = _json_post(
        billing_client,
        "/api/v1/billing/charges/",
        dict(base_payload, quantity="2.000"),
        idempotency_key=idem_key,
    )
    assert conflict_res.status_code == 409
    assert conflict_res.json()["error"]["code"] == "IDEMPOTENCY_PAYLOAD_CONFLICT"

    # Distinct Idempotency-Key + same (source_module, source_record_id, charge_key) -> 409 DUPLICATE_SOURCE_CHARGE
    dup_source_res = _json_post(
        billing_client,
        "/api/v1/billing/charges/",
        base_payload,
        idempotency_key=f"dup-src-{uuid.uuid4()}",
    )
    assert dup_source_res.status_code == 409
    assert dup_source_res.json()["error"]["code"] == "DUPLICATE_SOURCE_CHARGE"

    # Free explicit 0.00 tariff -> 201 cleanly
    free_res = _json_post(
        billing_client,
        "/api/v1/billing/charges/",
        dict(
            base_payload,
            charge_key="free-counsel",
            service_code="FREE-VACC-COUNSEL",
        ),
        idempotency_key=f"free-{uuid.uuid4()}",
    )
    assert free_res.status_code == 201
    assert free_res.json()["data"]["unit_price"] == "0.00"

    # Expired / missing tariff -> 422 TARIFF_NOT_CONFIGURED (never silent 0.00)
    missing_tariff_res = _json_post(
        billing_client,
        "/api/v1/billing/charges/",
        dict(
            base_payload,
            charge_key="expired-proc",
            service_code="NO-TARIFF-SVC",
        ),
        idempotency_key=f"notariff-{uuid.uuid4()}",
    )
    assert missing_tariff_res.status_code == 422
    assert missing_tariff_res.json()["error"]["code"] == "TARIFF_NOT_CONFIGURED"

    assert AuditEvent.objects.filter(
        module_code="FR-BIL",
        action="billing.charge.created",
        outcome=AuditOutcome.SUCCESS,
    ).count() == 2


@override_settings(DEBUG=True)
@pytest.mark.django_db
def test_reconciliation_queue_and_api_replay_workflow(settings):
    password = _seed_dev_users(settings.REPO_ROOT)
    admin_client = _login_client("demo.admin", password, "administration")
    billing_client = _login_client("demo.billing", password, "billing")
    dept = Department.objects.get(code="REC")

    reg_svc = ServiceCatalog.objects.create(
        service_code="REG-OPD-CARD",
        name="Synthetic OPD Registration Card",
        service_category="REGISTRATION",
        department=dept,
        is_active=True,
    )

    src_id = uuid.uuid4()
    ev_id = uuid.uuid4()
    event_payload = {
        "event_id": str(ev_id),
        "source_module": "FR-PAT",
        "source_record_id": str(src_id),
        "charge_key": "reg-card",
        "patient_id": str(src_id),
        "encounter_id": episode(src_id),
        "admission_id": None,
        "service_code": "REG-OPD-CARD",
        "description": "Synthetic Registration Fee",
        "quantity": "1.000",
        "unit_price": None,
        "discount_amount": "0.00",
        "tax_code": None,
        "performed_at": timezone.now().isoformat(),
        "ordered_by_user_id": str(uuid.uuid4()),
        "approved_by_user_id": None,
        "idempotency_key": f"pat-reg-{src_id}",
        "correlation_id": str(uuid.uuid4()),
    }
    rejected = consume_billing_charge_requested_event(event_payload)
    assert rejected.status == "rejected"
    assert rejected.reason_code == "TARIFF_NOT_CONFIGURED"

    # Rejected row appears on reconciliation endpoint
    list_res = admin_client.get(
        "/api/v1/billing/reconciliation/rejected/?source_module=FR-PAT"
    )
    assert list_res.status_code == 200, list_res.content
    rows = list_res.json()["data"]
    assert any(r["inbox_id"] == str(rejected.inbox.id) for r in rows)

    # Replay before tariff exists -> 422 TARIFF_NOT_CONFIGURED
    replay_url = f"/api/v1/billing/reconciliation/inbox/{rejected.inbox.id}/replay/"
    fail_replay = _json_post(
        admin_client,
        replay_url,
        {},
        idempotency_key=f"rep-fail-{uuid.uuid4()}",
    )
    assert fail_replay.status_code == 422
    assert fail_replay.json()["error"]["code"] == "TARIFF_NOT_CONFIGURED"

    # Configure tariff now, then replay as R-10 with fresh key -> 200
    Tariff.objects.create(
        service=reg_svc,
        payer_category="SELF_PAY",
        unit_price=Decimal("50.00"),
        effective_from=timezone.now() - timedelta(hours=1),
        is_active=True,
    )
    release_tariffs(reg_svc, ServiceCatalog.objects.get(service_code="CONS-OPD-GEN"))
    ok_key = f"rep-ok-{uuid.uuid4()}"
    ok_replay = _json_post(
        billing_client,
        replay_url,
        {},
        idempotency_key=ok_key,
    )
    assert ok_replay.status_code == 200, ok_replay.content
    rep_data = ok_replay.json()["data"]
    assert rep_data["replayed_from_inbox_id"] == str(rejected.inbox.id)
    assert rep_data["new_event_id"] != str(ev_id)
    assert rep_data["charge_request"]["unit_price"] == "50.00"

    # Second replay attempt with new key is blocked 409 INVALID_REPLAY_STATE
    dup_replay = _json_post(
        billing_client,
        replay_url,
        {},
        idempotency_key=f"rep-dup-{uuid.uuid4()}",
    )
    assert dup_replay.status_code == 409
    assert dup_replay.json()["error"]["code"] == "INVALID_REPLAY_STATE"

    # Exact idempotent replay with ok_key safely replays stored 200 response
    idem_replay = _json_post(
        billing_client,
        replay_url,
        {},
        idempotency_key=ok_key,
    )
    assert idem_replay.status_code == 200
    assert idem_replay.json()["data"]["new_event_id"] == rep_data["new_event_id"]

    # Override service_code replay test
    override_payload = dict(event_payload)
    override_payload["event_id"] = str(uuid.uuid4())
    override_payload["source_record_id"] = str(uuid.uuid4())
    override_payload["service_code"] = "NONEXISTENT-TEMP"
    override_payload["idempotency_key"] = f"pat-reg-ov-{override_payload['source_record_id']}"
    rej_ov = consume_billing_charge_requested_event(override_payload)
    assert rej_ov.status == "rejected"
    # Replay override failure without override first (Case A -> 422), then with CONS-OPD-GEN (Case B -> 200)
    ov_fail_res = _json_post(
        billing_client,
        f"/api/v1/billing/reconciliation/inbox/{rej_ov.inbox.id}/replay/",
        {},
        idempotency_key=f"ov-none-{uuid.uuid4()}",
    )
    assert ov_fail_res.status_code == 422
    assert ov_fail_res.json()["error"]["code"] == "TARIFF_NOT_CONFIGURED"

    ov_res = _json_post(
        billing_client,
        f"/api/v1/billing/reconciliation/inbox/{rej_ov.inbox.id}/replay/",
        {"override_service_code": "CONS-OPD-GEN"},
        idempotency_key=f"ov-key-{uuid.uuid4()}",
    )
    assert ov_res.status_code == 200
    ov_data = ov_res.json()["data"]
    assert ov_data["replayed_from_inbox_id"] == str(rej_ov.inbox.id)
    assert ov_data["charge_request"]["service_code"] == "CONS-OPD-GEN"
    assert ov_data["charge_request"]["unit_price"] == "500.00"
    assert ov_data["charge_request"]["net_amount"] == "500.00"
    assert ov_data["charge_request"]["status"] == "pending"
    rej_ov.inbox.refresh_from_db()
    assert rej_ov.inbox.status == InboxStatus.REJECTED
    assert IntegrationInbox.objects.get(id=ov_data["replayed_inbox_id"]).status == InboxStatus.PROCESSED

    # Repeated replay cannot create duplicate financial effects (409 INVALID_REPLAY_STATE)
    ov_repeat_res = _json_post(
        billing_client,
        f"/api/v1/billing/reconciliation/inbox/{rej_ov.inbox.id}/replay/",
        {"override_service_code": "CONS-OPD-GEN"},
        idempotency_key=f"ov-repeat-{uuid.uuid4()}",
    )
    assert ov_repeat_res.status_code == 409
    assert ov_repeat_res.json()["error"]["code"] == "INVALID_REPLAY_STATE"


@override_settings(DEBUG=True)
@pytest.mark.django_db
def test_draft_invoice_assembly_filters_and_already_invoiced_guard(settings):
    password = _seed_dev_users(settings.REPO_ROOT)
    billing_client = _login_client("demo.billing", password, "billing")

    patient_a = str(uuid.uuid4())
    patient_b = str(uuid.uuid4())
    enc_id = str(uuid.uuid4())

    from apps.laboratory.models import LabOrder, LabOrderItem, LabTest, LabTestCategory
    consult = ServiceCatalog.objects.get(service_code="CONS-OPD-GEN")
    lab = ServiceCatalog.objects.get(service_code="LAB-CBC")
    release_tariffs(consult, lab)
    episode(patient_a, enc_id)
    actor = User.objects.get(username="demo.doctor")
    site = lab.department.hospital
    category = LabTestCategory.objects.create(hospital=site, code="FIX", name="Test", created_by=actor)
    test = LabTest.objects.create(hospital=site, category=category, service=lab, test_code="FIX-CBC",
                                  test_name="Fixture", sample_type="Synthetic", created_by=actor)
    order = LabOrder.objects.create(hospital=site, order_number="FIX", patient_id=patient_a,
                                    encounter_id=enc_id, ordered_by=actor, created_by=actor, ordering_department=lab.department, lab_department=lab.department)
    item = LabOrderItem.objects.create(order=order, test=test, test_code_snapshot=test.test_code,
                                        test_name_snapshot=test.test_name, sample_type_snapshot=test.sample_type)
    from apps.billing.test_integration_idempotency import _build_payload

    # Clinical charges must originate from their actual source, never a manual impersonation.
    first = consume_billing_charge_requested_event(_build_payload(
        patient_id=patient_a, source_record_id=enc_id, encounter_id=enc_id,
        charge_key="consult", service_code="CONS-OPD-GEN",
    ))
    second = consume_billing_charge_requested_event(_build_payload(
        source_module="FR-LAB", patient_id=patient_a, encounter_id=enc_id, source_record_id=item.pk,
        charge_key="lab-cbc", service_code="LAB-CBC", quantity="2.000",
    ))
    assert first.status == second.status == "processed", (first.reason_code, second.reason_code)
    c1_id, c2_id = str(first.charge_request.pk), str(second.charge_request.pk)
    denied = _json_post(billing_client, "/api/v1/billing/charges/", {
        "patient_id": patient_a, "encounter_id": enc_id, "source_module": "FR-BIL",
        "source_record_id": str(uuid.uuid4()), "charge_key": "discount", "service_code": "LAB-CBC",
        "quantity": "2.000", "discount_amount": "50.00", "performed_at": timezone.now().isoformat(),
    }, idempotency_key=f"discount-{uuid.uuid4()}")
    assert denied.status_code == 422
    assert denied.json()["error"]["code"] == "BILLING_DISCOUNT_APPROVAL_REQUIRED"
    other_patient_res = _json_post(
        billing_client,
        "/api/v1/billing/charges/",
        {
            "patient_id": patient_b,
            "encounter_id": episode(patient_b),
            "source_module": "FR-BIL",
            "source_record_id": str(uuid.uuid4()),
            "charge_key": "consult-b",
            "service_code": "CONS-OPD-GEN",
            "quantity": "1.000",
            "performed_at": timezone.now().isoformat(),
        },
        idempotency_key=f"inv-c3-{uuid.uuid4()}",
    )
    assert other_patient_res.status_code == 201
    c3_id = other_patient_res.json()["data"]["id"]

    # Cross-patient charge selection must not disclose another patient
    bad_patient_inv = _json_post(
        billing_client,
        "/api/v1/billing/invoices/",
        {
            "patient_id": patient_a,
            "invoice_type": "OPD",
            "charge_request_ids": [c1_id, c3_id],
        },
        idempotency_key=f"inv-badp-{uuid.uuid4()}",
    )
    assert bad_patient_inv.status_code == 404

    # Assemble draft invoice for c1 (500.00) + c2 (2 * 350.00) without the denied discount
    inv_key = f"inv-create-{uuid.uuid4()}"
    inv_payload = {
        "patient_id": patient_a,
        "encounter_id": enc_id,
        "invoice_type": "OPD",
        "charge_request_ids": [c1_id, c2_id],
    }
    inv_res = _json_post(
        billing_client,
        "/api/v1/billing/invoices/",
        inv_payload,
        idempotency_key=inv_key,
    )
    assert inv_res.status_code == 201, inv_res.content
    inv = inv_res.json()["data"]
    assert inv["invoice_number"].startswith("INV-")
    assert inv["status"] == "draft"
    assert inv["gross_amount"] == "1200.00"
    assert inv["discount_amount"] == "0.00"
    assert inv["net_amount"] == "1200.00"
    assert inv["balance_due"] == "1200.00"
    assert len(inv["items"]) == 2
    assert inv["items"][0]["line_number"] == 1
    assert inv["items"][1]["line_number"] == 2

    # Charges transitioned pending -> invoiced
    assert (
        BillingChargeRequest.objects.get(id=c1_id).status
        == BillingChargeStatus.INVOICED
    )
    assert (
        BillingChargeRequest.objects.get(id=c2_id).status
        == BillingChargeStatus.INVOICED
    )

    # Same key + payload -> 200 idempotent replay
    inv_replay = _json_post(
        billing_client,
        "/api/v1/billing/invoices/",
        inv_payload,
        idempotency_key=inv_key,
    )
    assert inv_replay.status_code == 200
    assert inv_replay.json()["data"]["id"] == inv["id"]

    # New key selecting already-invoiced charge -> 409 CHARGE_ALREADY_INVOICED
    dup_inv = _json_post(
        billing_client,
        "/api/v1/billing/invoices/",
        {
            "patient_id": patient_a,
            "invoice_type": "OPD",
            "charge_request_ids": [c1_id],
        },
        idempotency_key=f"inv-dup-{uuid.uuid4()}",
    )
    assert dup_inv.status_code == 409
    assert dup_inv.json()["error"]["code"] == "CHARGE_ALREADY_INVOICED"

    # Filters & Detail read + 404
    list_inv = billing_client.get(
        f"/api/v1/billing/invoices/?patient_id={patient_a}&status=draft&invoice_type=OPD"
    )
    assert list_inv.status_code == 200
    assert len(list_inv.json()["data"]) == 1

    detail_res = billing_client.get(f"/api/v1/billing/invoices/{inv['id']}/")
    assert detail_res.status_code == 200
    assert len(detail_res.json()["data"]["items"]) == 2

    not_found = billing_client.get(f"/api/v1/billing/invoices/{uuid.uuid4()}/")
    assert not_found.status_code == 404
    assert Invoice.objects.count() == 1


async def _drive_billing_ws(
    path: str,
    *,
    headers: list[tuple[bytes, bytes]],
    query_string: bytes = b"",
    on_connected=None,
    connected_signal: asyncio.Event | None = None,
    expected_domain_events: int | None = None,
    handshake_timeout: float = 10.0,
    event_timeout: float = 10.0,
) -> tuple[bool, int | None, list[dict]]:
    incoming: asyncio.Queue = asyncio.Queue()
    await incoming.put({"type": "websocket.connect"})
    sent: list[dict] = []
    accepted = False
    close_code: int | None = None
    handshake_ev = asyncio.Event()
    domain_ev = asyncio.Event()
    domain_count = 0

    async def receive():
        return await incoming.get()

    async def send(message: dict):
        nonlocal accepted, close_code, domain_count
        msg_type = message["type"]
        if msg_type == "websocket.accept":
            accepted = True
        elif msg_type == "websocket.close":
            close_code = message.get("code")
            handshake_ev.set()
        elif msg_type == "websocket.send":
            parsed = json.loads(message["text"])
            sent.append(parsed)
            if parsed.get("event_type") == "workspace.ws.connected":
                handshake_ev.set()
            elif (
                parsed.get("event_type") != "notification.created"
                and expected_domain_events
                and expected_domain_events > 0
            ):
                domain_count += 1
                if domain_count >= expected_domain_events:
                    domain_ev.set()

    scope = {
        "type": "websocket",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "scheme": "ws",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string,
        "headers": headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8000),
        "subprotocols": [],
    }
    task = asyncio.create_task(application(scope, receive, send))
    try:
        await asyncio.wait_for(handshake_ev.wait(), timeout=handshake_timeout)
    except TimeoutError:
        task.cancel()
        raise

    if connected_signal is not None and accepted:
        connected_signal.set()

    if accepted:
        if on_connected is not None:
            await on_connected()
        if expected_domain_events is not None and expected_domain_events > 0:
            if domain_count < expected_domain_events:
                await asyncio.wait_for(domain_ev.wait(), timeout=event_timeout)
        elif on_connected is not None:
            await asyncio.sleep(0.25)

    await incoming.put({"type": "websocket.disconnect", "code": 1000})
    try:
        await asyncio.wait_for(task, timeout=handshake_timeout)
    except TimeoutError:
        task.cancel()
    return accepted, close_code, sent


@override_settings(DEBUG=True)
@pytest.mark.django_db(transaction=True)
def test_billing_realtime_events_on_commit_scope_zero_phi_and_no_duplicates(settings):
    password = _seed_dev_users(settings.REPO_ROOT)
    dept_bil = Department.objects.get(code="BIL")
    from apps.administration.models import HospitalProfile

    outside = HospitalProfile.objects.create(hospital_code="WS-OTHER", hospital_name="Outside test hospital")
    dept_opd = Department.objects.create(code="WS-OTHER", hospital=outside, name="Outside billing scope")
    ServiceCatalog.objects.get_or_create(
        service_code="NO-TARIFF-WS",
        defaults={
            "name": "Missing Tariff WS Test",
            "service_category": "PROCEDURE",
            "department": dept_bil,
            "is_active": True,
        },
    )

    bil_client = _login_client("demo.billing", password, "billing")
    rec_client = _login_client("demo.reception", password, "reception")
    doc_client = _login_client("demo.doctor", password, "doctor")

    cookie_name = django_settings.SESSION_COOKIE_NAME
    bil_headers = [
        (b"host", b"127.0.0.1:8000"),
        (b"origin", b"http://127.0.0.1:8000"),
        (
            b"cookie",
            f"{cookie_name}={bil_client.cookies[cookie_name].value}".encode("ascii"),
        ),
    ]
    rec_headers = [
        (b"host", b"127.0.0.1:8000"),
        (b"origin", b"http://127.0.0.1:8000"),
        (
            b"cookie",
            f"{cookie_name}={rec_client.cookies[cookie_name].value}".encode("ascii"),
        ),
    ]
    doc_headers = [
        (b"host", b"127.0.0.1:8000"),
        (b"origin", b"http://127.0.0.1:8000"),
        (
            b"cookie",
            f"{cookie_name}={doc_client.cookies[cookie_name].value}".encode("ascii"),
        ),
    ]
    connections.close_all()

    charge_payload = {
        "patient_id": str(uuid.uuid4()),
        "source_module": "FR-BIL",
        "source_record_id": str(uuid.uuid4()),
        "charge_key": "ws-live-check",
        "service_code": "CONS-OPD-GEN",
        "quantity": "1.000",
        "performed_at": timezone.now().isoformat(),
    }
    release_tariffs(ServiceCatalog.objects.get(service_code="CONS-OPD-GEN"))
    charge_payload["encounter_id"] = episode(charge_payload["patient_id"])
    manual_idem_key = f"ws-manual-{uuid.uuid4()}"

    async def _run():
        # Unauthorized clients (anonymous, wrong workspace/role, cross-department) rejected
        acc_anon, code_anon, _ = await _drive_billing_ws(
            "/ws/v1/workspace/billing/",
            headers=[(b"host", b"127.0.0.1:8000"), (b"origin", b"http://127.0.0.1:8000")],
        )
        assert not acc_anon and code_anon == 4401

        acc_rec, code_rec, _ = await _drive_billing_ws(
            "/ws/v1/workspace/billing/",
            headers=rec_headers,
        )
        assert not acc_rec and code_rec == 4403

        acc_cross, code_cross, _ = await _drive_billing_ws(
            "/ws/v1/workspace/billing/",
            headers=bil_headers,
            query_string=f"department_id={dept_opd.id}".encode("ascii"),
        )
        assert not acc_cross and code_cross == 4403

        created_charge_id: str | None = None
        rejected_inbox_id: str | None = None

        async def _trigger_billing_actions():
            nonlocal created_charge_id, rejected_inbox_id

            # 1) Create manual charge -> commits and emits billing.charge.accepted
            r1 = await sync_to_async(_json_post, thread_sensitive=True)(
                bil_client,
                "/api/v1/billing/charges/",
                charge_payload,
                idempotency_key=manual_idem_key,
            )
            assert r1.status_code == 201
            created_charge_id = r1.json()["data"]["id"]

            # 2) Duplicate idempotent replay -> returns 200 and MUST emit 0 extra WS events
            r_dup = await sync_to_async(_json_post, thread_sensitive=True)(
                bil_client,
                "/api/v1/billing/charges/",
                charge_payload,
                idempotency_key=manual_idem_key,
            )
            assert r_dup.status_code == 200

            # 3) Missing-tariff consumer event -> emits billing.charge.reconciliation_required
            ev_missing = {
                "event_id": str(uuid.uuid4()),
                "source_module": "FR-PAT",
                "source_record_id": str(uuid.uuid4()),
                "charge_key": "ws-recon-check",
                "patient_id": str(uuid.uuid4()),
                "encounter_id": None,
                "admission_id": None,
                "service_code": "NO-TARIFF-WS",
                "description": "WS Reconciliation Event",
                "quantity": "1.000",
                "unit_price": None,
                "discount_amount": "0.00",
                "tax_code": None,
                "performed_at": timezone.now().isoformat(),
                "ordered_by_user_id": str(uuid.uuid4()),
                "approved_by_user_id": None,
                "idempotency_key": f"ws-missing-{uuid.uuid4()}",
                "correlation_id": str(uuid.uuid4()),
            }
            ev_missing["encounter_id"] = await sync_to_async(episode)(ev_missing["patient_id"])
            rej_res = await sync_to_async(
                consume_billing_charge_requested_event, thread_sensitive=True
            )(ev_missing)
            assert rej_res.status == "rejected"
            rejected_inbox_id = str(rej_res.inbox.id)

            # 4) Rolled-back consumer crash -> MUST emit 0 WS events
            ev_crash = dict(
                ev_missing,
                event_id=str(uuid.uuid4()),
                service_code="CONS-OPD-GEN",
                charge_key="ws-crash-rollback",
                idempotency_key=f"ws-crash-{uuid.uuid4()}",
            )

            def _crash(_inbox, _charge):
                raise RuntimeError("simulated rollback crash")

            with contextlib.suppress(RuntimeError):
                await sync_to_async(
                    consume_billing_charge_requested_event, thread_sensitive=True
                )(ev_crash, simulated_transient_hook=_crash)

        # Connect unauthorized doctor socket concurrently? Connect authorized billing socket:
        acc_bil, _, bil_msgs = await _drive_billing_ws(
            "/ws/v1/workspace/billing/",
            headers=bil_headers,
            query_string=f"department_id={dept_bil.id}".encode("ascii"),
            on_connected=_trigger_billing_actions,
            expected_domain_events=2,
        )
        assert acc_bil is True
        # Expected messages: handshake + 1 accepted + 1 reconciliation_required (NO duplicates, NO rollback)
        domain_msgs = [
            m
            for m in bil_msgs
            if m.get("event_type") not in ("workspace.ws.connected", "notification.created")
        ]
        assert [m["event_type"] for m in domain_msgs] == [
            "billing.charge.accepted",
            "billing.charge.reconciliation_required",
        ]

        accepted_msg, recon_msg = domain_msgs
        assert accepted_msg["resource_type"] == "billing_charge_request"
        assert accepted_msg["resource_id"] == created_charge_id
        assert accepted_msg["status"] == "pending"
        assert accepted_msg["department_id"] == str(dept_bil.id)
        assert recon_msg["resource_type"] == "billing_charge_request"
        assert recon_msg["resource_id"] == rejected_inbox_id
        assert recon_msg["status"] == "on_hold_tariff"

        # Strict zero-PHI and zero-unauthorized-financial-data check
        forbidden = {
            "patient_id",
            "uhid",
            "unit_price",
            "net_amount",
            "gross_amount",
            "description",
            "service_code",
        }
        for msg in domain_msgs:
            assert forbidden.isdisjoint(msg.keys())

        # Doctor workspace MUST NOT receive billing messages
        acc_doc, _, doc_msgs = await _drive_billing_ws(
            "/ws/v1/workspace/doctor/",
            headers=doc_headers,
        )
        assert acc_doc is True
        assert all(
            not str(m.get("event_type", "")).startswith("billing.") for m in doc_msgs
        )

    asyncio.run(_run())


@pytest.mark.django_db
def test_safe_emit_billing_realtime_transport_failure_vs_programming_bug(caplog, settings):
    with override_settings(DEBUG=True):
        _seed_dev_users(settings.REPO_ROOT)
    hospital_id = Department.objects.get(code="BIL").hospital_id
    # Genuine Redis/network error is handled safely and logged as transport warning
    with patch("apps.billing.services.emit_workspace_event", side_effect=ConnectionError("redis down")):
        _safe_emit_billing_realtime(
            event_type="billing.charge.accepted",
            resource_id=str(uuid.uuid4()),
            status="pending",
            hospital_id=hospital_id,
        )
    assert any(
        "transport failure" in rec.message for rec in caplog.records
    )

    # Contract/programming defect MUST NOT be suppressed
    with pytest.raises(RealtimePayloadError):
        _safe_emit_billing_realtime(
            event_type="billing.charge.invalid_event",
            resource_id=str(uuid.uuid4()),
            status="pending",
            hospital_id=hospital_id,
        )


@override_settings(DEBUG=True)
@pytest.mark.django_db
def test_reconciliation_excludes_resolved_items_and_preserves_audit_lineage(settings):
    """FIX-RV01: resolved items drop from actionable worklist & KPI while preserving audit/history."""
    password = _seed_dev_users(settings.REPO_ROOT)
    billing_client = _login_client("demo.billing", password, "billing")

    src_1 = uuid.uuid4()
    src_2 = uuid.uuid4()
    pat_1 = uuid.uuid4()

    release_tariffs(ServiceCatalog.objects.get(service_code="CONS-OPD-GEN"))
    ev_missing_1 = {
        "event_id": str(uuid.uuid4()),
        "source_module": "FR-PAT",
        "source_record_id": str(src_1),
        "charge_key": "reg-card",
        "patient_id": str(pat_1),
        "encounter_id": episode(pat_1),
        "admission_id": None,
        "service_code": "MISSING-RV01-A",
        "description": "Missing Tariff Event A",
        "quantity": "1.000",
        "unit_price": None,
        "discount_amount": "0.00",
        "tax_code": None,
        "performed_at": timezone.now().isoformat(),
        "ordered_by_user_id": str(uuid.uuid4()),
        "approved_by_user_id": None,
        "idempotency_key": f"rv01-a-{src_1}",
        "correlation_id": str(uuid.uuid4()),
    }
    ev_missing_2 = dict(ev_missing_1)
    ev_missing_2["event_id"] = str(uuid.uuid4())
    ev_missing_2["source_module"] = "FR-OPD"
    ev_missing_2["source_record_id"] = str(src_2)
    ev_missing_2["service_code"] = "MISSING-RV01-B"
    ev_missing_2["description"] = "Missing Tariff Event B"
    ev_missing_2["idempotency_key"] = f"rv01-b-{src_2}"

    rej_a = consume_billing_charge_requested_event(ev_missing_1)
    rej_b = consume_billing_charge_requested_event(ev_missing_2)
    assert rej_a.status == "rejected"
    assert rej_b.status == "rejected"

    # Also seed an IDEMPOTENCY_PAYLOAD_CONFLICT alongside a processed event sharing the same key
    ok_seed = dict(ev_missing_1)
    ok_seed["event_id"] = str(uuid.uuid4())
    ok_seed["source_record_id"] = str(uuid.uuid4())
    ok_seed["service_code"] = "CONS-OPD-GEN"
    ok_seed["idempotency_key"] = f"rv01-conflict-{ok_seed['source_record_id']}"
    assert consume_billing_charge_requested_event(ok_seed).status == "processed"
    conflict_ev = dict(ok_seed)
    conflict_ev["event_id"] = str(uuid.uuid4())
    conflict_ev["quantity"] = "2.000"
    rej_conflict = consume_billing_charge_requested_event(conflict_ev)
    assert rej_conflict.reason_code == "IDEMPOTENCY_PAYLOAD_CONFLICT"

    # Initial unresolved KPI = 3 (rej_a, rej_b, rej_conflict), even under page_size=1 or filter
    kpi_res = billing_client.get("/api/v1/billing/reconciliation/rejected/?page_size=1")
    assert kpi_res.status_code == 200
    assert kpi_res.json()["meta"]["pagination"]["count"] == 3

    # Unsuccessful replay of rej_a (both HTTP 422 rollback AND persisted failed child) leaves rej_a actionable
    fail_http = _json_post(
        billing_client,
        f"/api/v1/billing/reconciliation/inbox/{rej_a.inbox.id}/replay/",
        {},
        idempotency_key=f"rv01-fail-{uuid.uuid4()}",
    )
    assert fail_http.status_code == 422

    failed_child = IntegrationInbox.objects.create(
        consumer_name="FR-BIL",
        event_id=uuid.uuid4(),
        event_type="billing.charge_requested.v1",
        idempotency_key=ev_missing_1["idempotency_key"],
        payload_sha256=rej_a.inbox.payload_sha256,
        payload=ev_missing_1,
        replayed_from_inbox=rej_a.inbox,
        attempt_count=2,
        last_attempt_at=timezone.now(),
        status=InboxStatus.REJECTED,
        reason_code="TARIFF_NOT_CONFIGURED",
        failure_reason="Second failed replay attempt.",
        correlation_id=rej_a.inbox.correlation_id,
    )
    still_open = billing_client.get("/api/v1/billing/reconciliation/rejected/?source_module=FR-PAT")
    still_ids = {r["inbox_id"] for r in still_open.json()["data"]}
    assert str(rej_a.inbox.id) in still_ids
    assert str(failed_child.id) in still_ids

    # Resolve failed_child (multi-hop lineage: rej_a -> failed_child -> processed_child)
    ok_res = _json_post(
        billing_client,
        f"/api/v1/billing/reconciliation/inbox/{failed_child.id}/replay/",
        {"override_service_code": "CONS-OPD-GEN"},
        idempotency_key=f"rv01-ok-{uuid.uuid4()}",
    )
    assert ok_res.status_code == 200, ok_res.content
    processed_child_id = ok_res.json()["data"]["replayed_inbox_id"]

    # Both rej_a AND intermediate failed_child vanish from default worklist; rej_b + conflict stay (KPI=2)
    after_list = billing_client.get("/api/v1/billing/reconciliation/rejected/")
    assert after_list.status_code == 200
    after_ids = {r["inbox_id"] for r in after_list.json()["data"]}
    assert str(rej_a.inbox.id) not in after_ids
    assert str(failed_child.id) not in after_ids
    assert str(rej_b.inbox.id) in after_ids
    assert str(rej_conflict.inbox.id) in after_ids
    assert after_list.json()["meta"]["pagination"]["count"] == 2

    # Unfiltered KPI remains 2 even when filtering by source_module=FR-PAT (count=1 due to rej_conflict)
    filtered = billing_client.get("/api/v1/billing/reconciliation/rejected/?source_module=FR-PAT")
    assert [r["inbox_id"] for r in filtered.json()["data"]] == [str(rej_conflict.inbox.id)]
    assert billing_client.get("/api/v1/billing/reconciliation/rejected/?page_size=1").json()["meta"]["pagination"]["count"] == 2

    # Original rejected inbox records & replay lineage remain intact in DB; repeated replay returns 409
    rej_a.inbox.refresh_from_db()
    failed_child.refresh_from_db()
    processed_child = IntegrationInbox.objects.get(id=processed_child_id)
    assert rej_a.inbox.status == InboxStatus.REJECTED
    assert failed_child.status == InboxStatus.REJECTED
    assert processed_child.status == InboxStatus.PROCESSED
    assert processed_child.replayed_from_inbox_id == failed_child.id
    assert failed_child.replayed_from_inbox_id == rej_a.inbox.id
    assert AuditEvent.objects.filter(
        action="billing.reconciliation.replayed", resource_id=processed_child.id
    ).exists()

    for target_id in (rej_a.inbox.id, failed_child.id):
        repeat = _json_post(
            billing_client,
            f"/api/v1/billing/reconciliation/inbox/{target_id}/replay/",
            {"override_service_code": "CONS-OPD-GEN"},
            idempotency_key=f"rv01-repeat-{uuid.uuid4()}",
        )
        assert repeat.status_code == 409
        assert repeat.json()["error"]["code"] == "INVALID_REPLAY_STATE"

    assert BillingChargeRequest.objects.filter(source_record_id=src_1).count() == 1


@pytest.mark.django_db
def test_outpatient_payer_selection_persists_explicit_self_pay_context():
    from apps.billing.services import ConsumerRejectionError, _event_payer_category

    fixture = seed_appointment_fixtures()
    encounter = Encounter.objects.create(
        encounter_number=f"PAYSEL-{uuid.uuid4().hex[:8]}",
        patient=fixture["patient_1"],
        department=fixture["opd_dept"],
        doctor=fixture["doc_profile_1"],
        status=EncounterStatus.COMPLETED,
        created_by=fixture["doc_user_1"],
    )
    context = {
        "admission_id": None,
        "encounter_id": encounter.id,
        "patient_id": fixture["patient_1"].id,
        "payer_category": None,
        "source_module": "FR-OPD",
    }
    with pytest.raises(ConsumerRejectionError) as raised:
        _event_payer_category(cleaned=context)
    assert raised.value.reason_code == "PAYER_CONTEXT_REQUIRED"
    selection = configure_outpatient_payer_selection(
        hospital_id=fixture["hospital"].id,
        encounter_id=encounter.id,
        actor_user=fixture["doc_user_1"],
        self_pay=True,
    )
    persisted = OutpatientPayerSelection.objects.get(encounter=encounter)
    assert persisted.id == selection.id
    assert persisted.payer_category == "SELF_PAY"
    assert persisted.insurance_policy_id is None
    assert _event_payer_category(cleaned=context) == "SELF_PAY"


@pytest.fixture(autouse=True)
def scoped_contracts(settings):
    settings.BILLING_POLICY = {}
    settings.BILLING_TAX_BINDINGS = {}
