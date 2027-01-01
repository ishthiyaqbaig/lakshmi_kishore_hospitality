import asyncio
import json
import threading
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from asgiref.sync import sync_to_async
from django.conf import settings as django_settings
from django.core.exceptions import ValidationError
from django.db import connections
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import Department, ServiceCatalog, Tariff
from apps.audit.models import AuditEvent
from apps.billing.models import Invoice, InvoiceStatus
from apps.billing.synthetic_contracts import episode, release_tariffs
from apps.billing.test_a2_invoice_lifecycle import (
    _create_charge_and_draft,
    _extract_pdf_text,
)
from apps.billing.tests import _drive_billing_ws, _login_client, _seed_dev_users
from apps.common.realtime import APPROVED_WS_EVENT_TYPES
from apps.payments.models import Payment, PaymentMethod, PaymentStatus
from apps.payments.services import compute_collections_summary


def _seed_pay_fixtures():
    from django.conf import settings as ds

    with override_settings(DEBUG=True):
        password = _seed_dev_users(ds.REPO_ROOT)

    dept_bil = Department.objects.get(code="BIL")
    svc, _ = ServiceCatalog.objects.get_or_create(
        service_code="PAY-PROC-1",
        defaults={
            "name": "OPD Payment Test Procedure",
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
    free_svc, _ = ServiceCatalog.objects.get_or_create(
        service_code="PAY-FREE-0",
        defaults={
            "name": "Zero Value Procedure",
            "service_category": "PROCEDURE",
            "department": dept_bil,
            "is_active": True,
        },
    )
    Tariff.objects.get_or_create(
        service=free_svc,
        payer_category="SELF_PAY",
        defaults={
            "unit_price": Decimal("0.00"),
            "effective_from": timezone.now() - timedelta(days=1),
            "is_active": True,
        },
    )
    from apps.iam.models import RolePermission, ScopeType, User
    from apps.payments.models import CounterSession

    release_tariffs(svc, free_svc)
    # Materialize fixture IDs once to avoid a correlated update over the seeded role matrix.
    grants = RolePermission.objects.filter(
        role__code__in=["R-10", "R-11"], permission__module_code="FR-PAY",
    ).values_list("pk", flat=True)
    RolePermission.objects.filter(pk__in=list(grants)).update(scope_type=ScopeType.HOSPITAL)
    key = str(dept_bil.hospital_id)
    ds.BILLING_POLICY[key]["refund_limits"] = {"INR": "1000.00"}
    ds.BILLING_FINANCIAL_AUTHORITIES = {key: {}}
    day = timezone.localdate().isoformat()
    for username in ["demo.billing", "demo.finance"]:
        actor = User.objects.get(username=username)
        actions = ["counter"] if username == "demo.billing" else ["review_refund"]
        ds.BILLING_FINANCIAL_AUTHORITIES[key][str(actor.pk)] = {
            "approved": True, "reference": "isolated-test", "actions": actions,
            "currency": "INR", "from": day, "until": day,
            "limits": {"review_refund": "1000.00"}, "counters": ["TEST"],
        }
        if "counter" in actions:
            CounterSession.objects.create(hospital=dept_bil.hospital, cashier=actor, counter="TEST",
                                          currency="INR", opening=0)
    return password


def _create_finalized_invoice(
    bil_client: APIClient, *, service_code: str = "PAY-PROC-1", quantity: str = "1.000"
):
    pid = uuid.uuid4()
    chg = bil_client.post(
        "/api/v1/billing/charges/",
        data={
            "patient_id": str(pid),
            "encounter_id": episode(pid),
            "source_module": "FR-BIL",
            "source_record_id": str(uuid.uuid4()),
            "charge_key": f"pay-{uuid.uuid4().hex[:8]}",
            "service_code": service_code,
            "quantity": quantity,
            "performed_at": timezone.now().isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-chg-{uuid.uuid4()}",
    )
    assert chg.status_code == 201, chg.content
    chg_id = chg.json()["data"]["id"]

    draft = bil_client.post(
        "/api/v1/billing/invoices/",
        data={
            "patient_id": str(pid),
            "invoice_type": "OPD",
            "charge_request_ids": [chg_id],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-draft-{uuid.uuid4()}",
    )
    assert draft.status_code == 201, draft.content
    inv_id = draft.json()["data"]["id"]

    from apps.billing.test_invoice_items_api import _pricing

    fin = bil_client.post(
        f"/api/v1/billing/invoices/{inv_id}/finalize/",
        data=_pricing(bil_client, inv_id),
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-fin-{uuid.uuid4()}",
    )
    assert fin.status_code == 200, fin.content
    return pid, fin.json()["data"], draft.json()["data"]


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("persisted_balance", ["0.00", "600.00"])
def test_pay_rejects_collection_when_invoice_balance_drifts_from_payment_history(
    persisted_balance,
):
    password = _seed_pay_fixtures()
    bil_client = _login_client("demo.billing", password, "billing")
    _, invoice_data, _ = _create_finalized_invoice(bil_client)
    invoice = Invoice.objects.get(id=invoice_data["id"])
    invoice.balance_due = Decimal(persisted_balance)
    invoice.save(update_fields=["balance_due"])

    response = bil_client.post(
        "/api/v1/payments/",
        data={
            "invoice_id": str(invoice.id),
            "amount": "100.00",
            "payment_method": "cash",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-d04-drift-{uuid.uuid4()}",
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INVOICE_BALANCE_RECONCILIATION_REQUIRED"
    assert Payment.objects.filter(invoice=invoice).count() == 0
    invoice.refresh_from_db()
    assert invoice.balance_due == Decimal(persisted_balance)
    assert invoice.status == InvoiceStatus.FINAL


@pytest.mark.django_db(transaction=True)
def test_pay_t01_to_t04_t14_t16_full_partial_multi_and_immutability():
    """PAY-T01..T04, PAY-T14, PAY-T16: Full/partial/multi settlements, numbers, and snapshots."""
    password = _seed_pay_fixtures()
    bil_client = _login_client("demo.billing", password, "billing")

    # PAY-T01: Full payment in single settlement (500.00 INR)
    _, full_inv, _ = _create_finalized_invoice(bil_client, quantity="1.000")
    unsupported = bil_client.post(
        "/api/v1/payments/",
        data={"invoice_id": full_inv["id"], "amount": "500.00", "payment_method": "online_gateway"},
        format="json", HTTP_IDEMPOTENCY_KEY=f"unsupported-{uuid.uuid4()}",
    )
    assert unsupported.status_code == 400
    assert not Payment.objects.filter(invoice_id=full_inv["id"]).exists()
    full_res = bil_client.post(
        "/api/v1/payments/",
        data={
            "invoice_id": full_inv["id"],
            "amount": "500.00",
            "payment_method": "cash",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-t01-{uuid.uuid4()}",
    )
    assert full_res.status_code == 201, full_res.content
    full_pay = full_res.json()["data"]
    assert full_pay["payment_number"].startswith("PAY-")
    assert full_pay["receipt_number"].startswith("RCP-")
    assert full_pay["amount"] == "500.00"
    assert full_pay["invoice_status"] == InvoiceStatus.PAID
    assert full_pay["invoice_balance_due"] == "0.00"
    assert full_pay["invoice_balance_after"] == "0.00"

    # PAY-T02..T04 & T16: Multiple partial payments (1000.00 = 300 Cash + 250 UPI + 450 Card)
    _, multi_inv, _ = _create_finalized_invoice(bil_client, quantity="2.000")
    assert multi_inv["net_amount"] == "1000.00"

    p1 = bil_client.post(
        "/api/v1/payments/",
        data={
            "invoice_id": multi_inv["id"],
            "amount": "300.00",
            "payment_method": "cash",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-t02-1-{uuid.uuid4()}",
    )
    assert p1.status_code == 201
    p1_data = p1.json()["data"]
    assert p1_data["invoice_status"] == InvoiceStatus.PART_PAID
    assert p1_data["invoice_balance_due"] == "700.00"
    assert p1_data["invoice_balance_after"] == "700.00"

    p2 = bil_client.post(
        "/api/v1/payments/",
        data={
            "invoice_id": multi_inv["id"],
            "amount": "250.00",
            "payment_method": "upi",
            "transaction_reference": "UPI-4123987654",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-t02-2-{uuid.uuid4()}",
    )
    assert p2.status_code == 201
    p2_data = p2.json()["data"]
    assert p2_data["invoice_status"] == InvoiceStatus.PART_PAID
    assert p2_data["invoice_balance_due"] == "450.00"
    assert p2_data["invoice_balance_after"] == "450.00"

    p3 = bil_client.post(
        "/api/v1/payments/",
        data={
            "invoice_id": multi_inv["id"],
            "amount": "450.00",
            "payment_method": "card",
            "transaction_reference": "CARD-AUTH-8921",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-t02-3-{uuid.uuid4()}",
    )
    assert p3.status_code == 201
    p3_data = p3.json()["data"]
    assert p3_data["invoice_status"] == InvoiceStatus.PAID
    assert p3_data["invoice_balance_due"] == "0.00"
    assert p3_data["invoice_balance_after"] == "0.00"

    # PAY-T14: Unique numbering & hard delete + immutable financial field protection
    nums = [
        full_pay["payment_number"],
        p1_data["payment_number"],
        p2_data["payment_number"],
        p3_data["payment_number"],
    ]
    rcps = [
        full_pay["receipt_number"],
        p1_data["receipt_number"],
        p2_data["receipt_number"],
        p3_data["receipt_number"],
    ]
    assert len(set(nums)) == 4
    assert len(set(rcps)) == 4

    pay_obj = Payment.objects.get(id=p1_data["id"])
    with pytest.raises(PermissionError):
        pay_obj.delete()
    with pytest.raises(PermissionError):
        Payment.objects.filter(id=pay_obj.id).delete()
    pay_obj.amount = Decimal("999.00")
    with pytest.raises(ValidationError):
        pay_obj.save()

    # PAY-T16: Finalized invoice financial fields and line items preserved untouched
    inv_obj = Invoice.objects.get(id=multi_inv["id"])
    assert inv_obj.invoice_number == multi_inv["invoice_number"]
    assert inv_obj.gross_amount == Decimal("1000.00")
    assert inv_obj.net_amount == Decimal("1000.00")
    assert inv_obj.balance_due == Decimal("0.00")
    assert inv_obj.status == InvoiceStatus.PAID


@pytest.mark.django_db(transaction=True)
def test_pay_t05_to_t11_t13_eligibility_validation_idempotency_and_rollback():
    """PAY-T05..T11, PAY-T13: Eligibility rejections, validation, idempotency, rollback."""
    password = _seed_pay_fixtures()
    bil_client = _login_client("demo.billing", password, "billing")

    # PAY-T05: Draft invoice rejected 409 INVOICE_NOT_FINALIZED
    _, _, draft = _create_charge_and_draft(bil_client, service_code="PAY-PROC-1")
    draft_pay = bil_client.post(
        "/api/v1/payments/",
        data={"invoice_id": draft["id"], "amount": "100.00", "payment_method": "cash"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-t05-{uuid.uuid4()}",
    )
    assert draft_pay.status_code == 409
    assert draft_pay.json()["error"]["code"] == "INVOICE_NOT_FINALIZED"

    # PAY-T06: Cancelled & adjusted invoices rejected
    assert (
        bil_client.post(
            f"/api/v1/billing/invoices/{draft['id']}/cancel/",
            data={"cancel_reason": "Cancelled before payment"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"pay-t06-can-{uuid.uuid4()}",
        ).status_code
        == 200
    )
    can_pay = bil_client.post(
        "/api/v1/payments/",
        data={"invoice_id": draft["id"], "amount": "100.00", "payment_method": "cash"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-t06-{uuid.uuid4()}",
    )
    assert can_pay.status_code == 409

    # PAY-T07: Zero-value finalized invoice does not accept zero payment or settle payment
    _, zero_inv, _ = _create_finalized_invoice(bil_client, service_code="PAY-FREE-0")
    zero_inv_pay = bil_client.post(
        "/api/v1/payments/",
        data={"invoice_id": zero_inv["id"], "amount": "1.00", "payment_method": "cash"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-t07-z-{uuid.uuid4()}",
    )
    assert zero_inv_pay.status_code == 409
    assert zero_inv_pay.json()["error"]["code"] == "INVOICE_ZERO_BALANCE"

    # Finalized payable invoice (500.00)
    pid, inv, _ = _create_finalized_invoice(bil_client, service_code="PAY-PROC-1")

    # PAY-T08: Zero, negative, excessive, cross-patient amounts rejected
    for bad_amt in ("0.00", "-25.00"):
        r = bil_client.post(
            "/api/v1/payments/",
            data={"invoice_id": inv["id"], "amount": bad_amt, "payment_method": "cash"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"pay-t08-bad-{uuid.uuid4()}",
        )
        assert r.status_code == 400
    over = bil_client.post(
        "/api/v1/payments/",
        data={"invoice_id": inv["id"], "amount": "500.01", "payment_method": "cash"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-t08-over-{uuid.uuid4()}",
    )
    assert over.status_code == 422
    assert over.json()["error"]["code"] == "PAYMENT_EXCEEDS_OUTSTANDING"

    cross_pat = bil_client.post(
        "/api/v1/payments/",
        data={
            "invoice_id": inv["id"],
            "patient_id": str(uuid.uuid4()),
            "amount": "100.00",
            "payment_method": "cash",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-cross-{uuid.uuid4()}",
    )
    assert cross_pat.status_code == 400

    # PAY-T09: Invalid payment method, missing non-cash ref, and PAN/CVV hygiene checks
    assert (
        bil_client.post(
            "/api/v1/payments/",
            data={"invoice_id": inv["id"], "amount": "100.00", "payment_method": "crypto"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"pay-t09-m-{uuid.uuid4()}",
        ).status_code
        == 400
    )
    assert (
        bil_client.post(
            "/api/v1/payments/",
            data={"invoice_id": inv["id"], "amount": "100.00", "payment_method": "upi"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"pay-t09-r-{uuid.uuid4()}",
        ).status_code
        == 400
    )
    assert (
        bil_client.post(
            "/api/v1/payments/",
            data={
                "invoice_id": inv["id"],
                "amount": "100.00",
                "payment_method": "card",
                "transaction_reference": "4111222233334444",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"pay-t09-pan-{uuid.uuid4()}",
        ).status_code
        == 400
    )

    # PAY-T13: Atomic rollback on simulated failure leaves zero payment or balance change
    with patch(
        "apps.payments.services.record_audit_event",
        side_effect=RuntimeError("simulated audit failure"),
    ):
        rb_res = bil_client.post(
            "/api/v1/payments/",
            data={"invoice_id": inv["id"], "amount": "100.00", "payment_method": "cash"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"pay-t13-rb-{uuid.uuid4()}",
        )
    assert rb_res.status_code == 500
    inv_obj = Invoice.objects.get(id=inv["id"])
    assert inv_obj.status == InvoiceStatus.FINAL
    assert inv_obj.balance_due == Decimal("500.00")
    assert Payment.objects.filter(invoice_id=inv["id"]).count() == 0

    # PAY-T10 & T11: Idempotent replay & changed-payload conflict
    idem = f"pay-t10-{uuid.uuid4()}"
    ok_payload = {"invoice_id": inv["id"], "amount": "200.00", "payment_method": "cash"}
    with patch("apps.payments.services._safe_emit_payment_realtime") as mock_ws:
        r1 = bil_client.post(
            "/api/v1/payments/", data=ok_payload, format="json", HTTP_IDEMPOTENCY_KEY=idem
        )
        assert r1.status_code == 201
        r2 = bil_client.post(
            "/api/v1/payments/", data=ok_payload, format="json", HTTP_IDEMPOTENCY_KEY=idem
        )
        assert r2.status_code == 200
        assert r2.json()["data"]["payment_number"] == r1.json()["data"]["payment_number"]
        assert r2.json()["data"]["receipt_number"] == r1.json()["data"]["receipt_number"]
        assert mock_ws.call_count == 1

    r_conflict = bil_client.post(
        "/api/v1/payments/",
        data={"invoice_id": inv["id"], "amount": "250.00", "payment_method": "cash"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem,
    )
    assert r_conflict.status_code == 409
    assert r_conflict.json()["error"]["code"] == "IDEMPOTENCY_PAYLOAD_CONFLICT"

    # Settle remaining 300.00 and verify PAY-T07 already-paid rejection
    assert (
        bil_client.post(
            "/api/v1/payments/",
            data={"invoice_id": inv["id"], "amount": "300.00", "payment_method": "cash"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"pay-settle-{uuid.uuid4()}",
        ).status_code
        == 201
    )
    already_paid = bil_client.post(
        "/api/v1/payments/",
        data={"invoice_id": inv["id"], "amount": "10.00", "payment_method": "cash"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-t07-paid-{uuid.uuid4()}",
    )
    assert already_paid.status_code == 409
    assert already_paid.json()["error"]["code"] == "INVOICE_ALREADY_PAID"


@pytest.mark.django_db(transaction=True)
def test_pay_t15_t17_t18_t19_rbac_receipt_pdf_history_and_collections_summary():
    """PAY-T15, T17, T18, T19: RBAC, Receipt PDF snapshots, and IST collections summary."""
    password = _seed_pay_fixtures()
    bil_client = _login_client("demo.billing", password, "billing")
    fin_client = _login_client("demo.finance", password, "finance")
    rec_client = _login_client("demo.reception", password, "reception")
    doc_client = _login_client("demo.doctor", password, "doctor")
    adm_client = _login_client("demo.admin", password, "administration")

    _, inv, _ = _create_finalized_invoice(bil_client, quantity="2.000")  # 1000.00 INR
    p1 = bil_client.post(
        "/api/v1/payments/",
        data={"invoice_id": inv["id"], "amount": "400.00", "payment_method": "cash"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-t17-1-{uuid.uuid4()}",
    ).json()["data"]
    p2 = bil_client.post(
        "/api/v1/payments/",
        data={
            "invoice_id": inv["id"],
            "amount": "600.00",
            "payment_method": "upi",
            "transaction_reference": "UPI-HIST-991",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-t17-2-{uuid.uuid4()}",
    ).json()["data"]

    # PAY-T15: Unauthorized roles denied on POST/GET/summary/receipt
    assert APIClient().get("/api/v1/payments/").status_code == 401
    for denied_client in (rec_client, doc_client, adm_client, fin_client):
        assert (
            denied_client.post(
                "/api/v1/payments/",
                data={"invoice_id": inv["id"], "amount": "10.00", "payment_method": "cash"},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"pay-deny-{uuid.uuid4()}",
            ).status_code
            == 403
        )
    for read_denied in (rec_client, doc_client, adm_client):
        assert read_denied.get("/api/v1/payments/").status_code == 403
        assert read_denied.get("/api/v1/payments/collections/summary/").status_code == 403
        assert (
            read_denied.get(
                f"/api/v1/payments/{p1['id']}/receipt/pdf/",
                HTTP_ACCEPT="application/pdf",
            ).status_code
            == 403
        )

    # PAY-T17 & T18: Receipt #1 PDF keeps historical transaction-time balance (600.00), NOT 0.00
    rcp1 = fin_client.get(
        f"/api/v1/payments/{p1['id']}/receipt/pdf/?download=1",
        HTTP_ACCEPT="application/pdf",
    )
    assert rcp1.status_code == 200
    assert rcp1["Content-Type"] == "application/pdf"
    assert rcp1.content.startswith(b"%PDF-")
    rcp1_txt = _extract_pdf_text(rcp1.content)
    assert p1["receipt_number"] in rcp1_txt
    assert p1["payment_number"] in rcp1_txt
    assert inv["invoice_number"] in rcp1_txt
    assert "400.00" in rcp1_txt
    assert "INR 600.00" in rcp1_txt  # Balance After This Payment at Receipt #1 time

    rcp2 = bil_client.get(
        f"/api/v1/payments/{p2['id']}/receipt/pdf/",
        HTTP_ACCEPT="application/pdf",
    )
    assert rcp2.status_code == 200
    rcp2_txt = _extract_pdf_text(rcp2.content)
    assert p2["receipt_number"] in rcp2_txt
    assert "UPI-HIST-991" in rcp2_txt
    assert "INR 0.00" in rcp2_txt
    assert (
        AuditEvent.objects.filter(action="payment.receipt.pdf_viewed").count() >= 2
    )

    # PAY-T19: Collections summary reflects completed transactions accurately and ignores failed
    Payment.objects.create(
        payment_number=f"PAY-FAIL-{uuid.uuid4().hex[:8]}",
        receipt_number=f"RCP-FAIL-{uuid.uuid4().hex[:8]}",
        invoice_id=inv["id"],
        patient_id=uuid.UUID(inv["patient_id"]),
        payment_method=PaymentMethod.CASH,
        amount=Decimal("999.00"),
        status=PaymentStatus.FAILED,
        invoice_net_amount_snapshot=Decimal("1000.00"),
        invoice_balance_before=Decimal("1000.00"),
        invoice_balance_after=Decimal("1000.00"),
        recorded_by_id=Payment.objects.get(id=p1["id"]).recorded_by_id,
        paid_at=timezone.now(),
    )
    sum_res = fin_client.get("/api/v1/payments/collections/summary/")
    assert sum_res.status_code == 200
    s_data = sum_res.json()["data"]
    assert Decimal(s_data["total_collected"]) >= Decimal("1000.00")
    assert s_data["methods"]["cash"]["amount"] == "400.00"
    assert s_data["methods"]["cash"]["count"] == 1
    assert s_data["methods"]["upi"]["amount"] == "600.00"
    assert s_data["methods"]["upi"]["count"] == 1
    assert s_data["methods"]["card"]["amount"] == "0.00"
    assert s_data["refund_adjusted"] is True

    # Same aggregation helper verifies empty range returns zeros
    empty_sum = compute_collections_summary(
        from_date=timezone.now().date() - timedelta(days=30),
        to_date=timezone.now().date() - timedelta(days=30),
    )
    assert empty_sum["total_collected"] == "0.00"
    assert empty_sum["payment_count"] == 0


class ConcurrentPaymentAndRealtimePGTests(TransactionTestCase):
    """PAY-T12 & PAY-T20: Real PostgreSQL concurrent overpayment guard and WS zero-PHI."""

    def test_pay_t12_concurrent_full_payments_prevent_overpayment(self):
        try:
            password = _seed_pay_fixtures()
            bil = _login_client("demo.billing", password, "billing")
            _, inv, _ = _create_finalized_invoice(bil, quantity="1.000")

            barrier = threading.Barrier(2)
            results: list[tuple[int, str]] = []
            lock = threading.Lock()

            def _worker():
                c = _login_client("demo.billing", password, "billing")
                try:
                    barrier.wait(timeout=10)
                    r = c.post(
                        "/api/v1/payments/",
                        data={
                            "invoice_id": inv["id"],
                            "amount": "500.00",
                            "payment_method": "cash",
                        },
                        format="json",
                        HTTP_IDEMPOTENCY_KEY=f"pay-conc-{uuid.uuid4()}",
                    )
                    code = r.json().get("error", {}).get("code", "") if r.status_code != 201 else "CREATED"
                    with lock:
                        results.append((r.status_code, code))
                finally:
                    connections.close_all()

            t1 = threading.Thread(target=_worker)
            t2 = threading.Thread(target=_worker)
            t1.start()
            t2.start()
            t1.join(timeout=15)
            t2.join(timeout=15)

            assert sorted(s for s, _ in results) == [201, 409]
            assert Payment.objects.filter(invoice_id=inv["id"]).count() == 1
            inv_obj = Invoice.objects.get(id=inv["id"])
            assert inv_obj.status == InvoiceStatus.PAID
            assert inv_obj.balance_due == Decimal("0.00")
        finally:
            connections.close_all()

    def test_pay_t20_realtime_payment_recorded_zero_phi_and_scoped(self):
        assert "payment.recorded" in APPROVED_WS_EVENT_TYPES
        password = _seed_pay_fixtures()
        bil_client = _login_client("demo.billing", password, "billing")
        fin_client = _login_client("demo.finance", password, "finance")
        cookie_name = django_settings.SESSION_COOKIE_NAME

        _, inv, _ = _create_finalized_invoice(bil_client, quantity="1.000")
        bil_headers = [
            (b"host", b"127.0.0.1:8000"),
            (b"origin", b"http://127.0.0.1:8000"),
            (b"cookie", f"{cookie_name}={bil_client.cookies[cookie_name].value}".encode("ascii")),
        ]
        fin_headers = [
            (b"host", b"127.0.0.1:8000"),
            (b"origin", b"http://127.0.0.1:8000"),
            (b"cookie", f"{cookie_name}={fin_client.cookies[cookie_name].value}".encode("ascii")),
        ]
        connections.close_all()

        async def _drive():
            fin_ready = asyncio.Event()
            done_evt = asyncio.Event()

            async def _trigger():
                await asyncio.wait_for(fin_ready.wait(), timeout=10.0)
                try:
                    resp = await sync_to_async(bil_client.post, thread_sensitive=True)(
                        "/api/v1/payments/",
                        data={
                            "invoice_id": inv["id"],
                            "amount": "500.00",
                            "payment_method": "upi",
                            "transaction_reference": "PRIVATE-UPI-REF-7788",
                        },
                        format="json",
                        HTTP_IDEMPOTENCY_KEY=f"pay-ws-{uuid.uuid4()}",
                    )
                    assert resp.status_code == 201
                finally:
                    done_evt.set()

            res_bil, res_fin = await asyncio.gather(
                _drive_billing_ws(
                    "/ws/v1/workspace/billing/",
                    headers=bil_headers,
                    on_connected=_trigger,
                    expected_domain_events=1,
                ),
                _drive_billing_ws(
                    "/ws/v1/workspace/finance/",
                    headers=fin_headers,
                    connected_signal=fin_ready,
                    on_connected=done_evt.wait,
                    expected_domain_events=1,
                ),
            )
            acc_bil, _, sent_bil = res_bil
            acc_fin, _, sent_fin = res_fin
            assert acc_bil and acc_fin
            pay_bil = [e for e in sent_bil if e.get("event_type") == "payment.recorded"]
            pay_fin = [e for e in sent_fin if e.get("event_type") == "payment.recorded"]
            assert len(pay_bil) == 1 and len(pay_fin) == 1
            for ev in (pay_bil[0], pay_fin[0]):
                assert ev["event_type"] == "payment.recorded"
                assert ev["resource_type"] == "payment"
                assert ev["status"] == "completed"
                raw = json.dumps(ev)
                assert "PRIVATE-UPI-REF-7788" not in raw
                assert "uhid" not in raw.lower()
                assert "amount" not in raw.lower()

        try:
            asyncio.run(_drive())
        finally:
            connections.close_all()



@pytest.mark.django_db
def test_payment_and_refund_lists_are_scoped_to_active_hospital():
    """PAY-015: Payment/refund list & detail endpoints must enforce active hospital isolation."""
    from apps.administration.models import Department, HospitalProfile
    from apps.iam.models import (
        Role,
        User,
        UserRole,
        Workspace,
        WorkspaceGrant,
    )

    password = _seed_pay_fixtures()
    bil_client = _login_client("demo.billing", password, "billing")
    _, inv, _ = _create_finalized_invoice(bil_client, quantity="1.000")
    pay_resp = bil_client.post(
        "/api/v1/payments/",
        data={"invoice_id": inv["id"], "amount": "100.00", "payment_method": "cash"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-scope-{uuid.uuid4()}",
    )
    assert pay_resp.status_code == 201
    pay_id = pay_resp.json()["data"]["id"]

    other_hospital = HospitalProfile.objects.create(
        hospital_code=f"HOSP-{uuid.uuid4().hex[:8]}",
        hospital_name="Other Isolation Hospital",
    )
    other_dept = Department.objects.create(
        hospital=other_hospital,
        code=f"D-{uuid.uuid4().hex[:6]}",
        name="Other Billing Dept",
    )
    other_user = User.objects.create_user(
        username=f"other.billing.{uuid.uuid4().hex[:6]}",
        password=password,
        identity_type="staff",
        account_state="active",
        is_staff=True,
        is_active=True,
    )
    role = Role.objects.get(code="R-10")
    ws = Workspace.objects.get(slug="billing")
    ur = UserRole.objects.create(
        user=other_user,
        role=role,
        department=other_dept,
        valid_from=timezone.now(),
        assigned_by=other_user,
        is_active=True,
    )
    WorkspaceGrant.objects.create(
        user_role=ur,
        workspace=ws,
        valid_from=timezone.now(),
        approved_by=other_user,
    )
    other_client = _login_client(other_user.username, password, "billing")
    assert [r["id"] for r in other_client.get("/api/v1/payments/").json()["data"]] == []
    assert other_client.get(f"/api/v1/payments/{pay_id}/").status_code == 404
    assert other_client.get(f"/api/v1/payments/{pay_id}/receipt/pdf/").status_code == 404
    assert [r["id"] for r in other_client.get("/api/v1/payments/refunds/").json()["data"]] == []


@pytest.fixture(autouse=True)
def scoped_contracts(settings):
    settings.BILLING_POLICY = {}
    settings.BILLING_FINANCIAL_AUTHORITIES = {}
    settings.BILLING_TAX_BINDINGS = {}


@pytest.mark.django_db
def test_reverse_collection_reconciles_counter_and_prevents_replay():
    from django.contrib.auth import get_user_model

    from apps.common.exceptions import NextCareApiError
    from apps.payments.counters import summary
    from apps.payments.services import reverse_payment

    client = _login_client("demo.billing", _seed_pay_fixtures(), "billing")
    _, data, _ = _create_finalized_invoice(client, quantity="1.000")
    response = client.post(
        "/api/v1/payments/",
        {"invoice_id": data["id"], "amount": "500.00", "payment_method": "cash"},
        format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
    )
    assert response.status_code == 201
    payment = Payment.objects.get(invoice_id=data["id"])
    invoice = payment.invoice
    counter = payment.counter_session
    args = dict(hospital_id=invoice.hospital_id, payment_id=payment.pk, reason="Duplicate tender")
    with pytest.raises(NextCareApiError):
        reverse_payment(**args, actor_user=payment.recorded_by)
    reviewer = get_user_model().objects.get(username="demo.finance")
    assert Decimal(summary(counter)["expected"]["cash"]) == counter.opening + payment.amount
    # Historical counters may predate cheque and bank transfer counts.
    counter.actual = {"cash": str(counter.opening)}
    assert summary(counter)["variance"] == {"cash": str(-payment.amount)}
    counter.refresh_from_db()
    reverse_payment(**args, actor_user=reviewer)
    invoice.refresh_from_db()
    from apps.integration.models import IntegrationOutbox
    from apps.payments.counters import REVERSAL, reversal_payload

    event = IntegrationOutbox.objects.get(event_type=REVERSAL, aggregate_id=payment.pk)
    assert event.payload == reversal_payload(invoice, payment, reviewer.pk)

    def reversal_day():
        day = timezone.localdate(event.occurred_at)
        result = client.get(f"/api/v1/billing/daybook/?date={day}")
        assert result.status_code == 200, result.content
        return next(r for r in result.json()["data"] if r["currency"] == invoice.currency)

    pending = reversal_day()
    assert Decimal(pending["reversals"]) == payment.amount
    assert pending["reversals_unconfirmed"] == 1
    from django.test import RequestFactory
    from rest_framework.exceptions import PermissionDenied

    from apps.finance.billing_intake import decide, digest

    review = RequestFactory().post("/")
    review.user = reviewer
    review.data = {"event": str(event.event_id), "digest": digest(event),
                   "decision": "processed", "reason": "Synthetic reconciliation"}
    with pytest.raises(PermissionDenied):
        decide(invoice.hospital_id, review)
    review.user = get_user_model().objects.create_user(username="synthetic-payment-review")
    assert decide(invoice.hospital_id, review)["status"] == "processed"
    assert decide(invoice.hospital_id, review)["status"] == "processed"
    assert reversal_day()["reversals_unconfirmed"] == 0
    assert invoice.balance_due == payment.amount
    assert invoice.status == InvoiceStatus.FINAL
    assert Decimal(summary(counter)["expected"]["cash"]) == counter.opening
    with pytest.raises(NextCareApiError):
        reverse_payment(**args, actor_user=reviewer)


@pytest.mark.django_db
def test_legacy_advance_cannot_bypass_review_or_debit_wallet():
    from django.contrib.auth import get_user_model

    from apps.common.exceptions import NextCareApiError
    from apps.payments.services import apply_advance_to_invoice, record_advance_deposit

    client = _login_client("demo.billing", _seed_pay_fixtures(), "billing")
    _, data, _ = _create_finalized_invoice(client, quantity="1.000")
    invoice = Invoice.objects.get(pk=data["id"])
    original = invoice.balance_due
    args = dict(hospital_id=invoice.hospital_id, amount=Decimal("10.00"),
                actor_user=get_user_model().objects.get(username="demo.billing"))
    deposit = record_advance_deposit(
        **args, patient_id=invoice.patient_id, payment_method="cash", transaction_reference="", notes="",
    )
    with pytest.raises(NextCareApiError) as error:
        apply_advance_to_invoice(**args, advance_id=deposit.pk, invoice_id=invoice.pk)
    assert error.value.code == "ADVANCE_REVIEW_REQUIRED"
    invoice.refresh_from_db()
    deposit.refresh_from_db()
    assert invoice.balance_due == original
    assert deposit.balance_remaining == deposit.amount


@pytest.mark.django_db
def test_split_atomic_replay_and_failed_second_tender():
    client = _login_client("demo.billing", _seed_pay_fixtures(), "billing")
    _, data, _ = _create_finalized_invoice(client, quantity="1.000")
    payload = {"invoice_id": data["id"], "tenders": [
        {"payment_method": "cash", "amount": "200.00"},
        {"payment_method": "bank_transfer", "amount": "301.00", "transaction_reference": "SYNTH-BANK"},
    ]}
    def submit(key):
        return client.post("/api/v1/payments/split/", payload, format="json", HTTP_IDEMPOTENCY_KEY=key)

    assert submit(str(uuid.uuid4())).status_code in (400, 409, 422)
    assert not Payment.objects.filter(invoice_id=data["id"]).exists()
    payload["tenders"][1]["amount"] = "300.00"
    key = str(uuid.uuid4())
    first = submit(key)
    assert first.status_code == 201, first.content
    assert submit(key).status_code == 200
    assert Payment.objects.filter(invoice_id=data["id"]).count() == 2


@pytest.mark.django_db
def test_released_deposit_approval_and_reversal(settings, rf):
    from django.contrib.auth import get_user_model

    from apps.billing.entries import Entries, submit_entry
    from apps.billing.models import BillingRelease
    from apps.payments.services import apply_advance_to_invoice, record_advance_deposit

    client = _login_client("demo.billing", _seed_pay_fixtures(), "billing")
    _, data, _ = _create_finalized_invoice(client, quantity="1.000")
    invoice = Invoice.objects.get(pk=data["id"])
    maker = get_user_model().objects.get(username="demo.billing")
    reviewer = get_user_model().objects.get(username="demo.finance")
    hid = invoice.hospital_id
    for actor, verb in ((maker, "submit"), (reviewer, "review")):
        config = settings.BILLING_FINANCIAL_AUTHORITIES[str(hid)][str(actor.pk)]
        for kind in ("advance", "reversal"):
            action = verb + "_" + kind
            config["actions"].append(action)
            config["limits"][action] = "100.00"
    deposit = record_advance_deposit(hospital_id=hid, actor_user=maker, patient_id=invoice.patient_id,
        payment_method="cash", amount=Decimal("50.00"), transaction_reference="", notes="")
    proof = {"method": "cash", "patient_id": str(invoice.patient_id), "amount": "50.00",
             "currency": invoice.currency, "evidence": "synthetic"}
    settings.BILLING_ADVANCE_PROVIDER = ""
    settings.PAYMENT_ADVANCE_RECEIPTS = {str(hid): {deposit.receipt_number: dict(proof, confirmed=True)}}
    BillingRelease.objects.create(hospital_id=hid, kind="receipt", reference=deposit.receipt_number,
        maker=maker, reviewer=reviewer, decision="approved", payload=proof)
    request = rf.post("/", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    request.user = maker
    args = dict(hospital_id=hid, actor_user=maker, invoice_id=invoice.pk, amount=deposit.amount,
                advance_id=deposit.pk, request=request)
    entry = apply_advance_to_invoice(**args)
    assert entry["decision"] == "pending"
    assert apply_advance_to_invoice(**args)["entry_id"] == entry["entry_id"]
    deposit.refresh_from_db()
    assert deposit.balance_remaining == deposit.amount

    def approve(pk):
        review = rf.post("/")
        review.user = reviewer
        review.data = {"decision": "approved", "reason": "synthetic review"}
        with patch("apps.billing.entries.request_hospital_id", return_value=hid):
            Entries().post(review, invoice.pk, pk)
        invoice.refresh_from_db()
        deposit.refresh_from_db()

    approve(entry["entry_id"])
    assert invoice.balance_due == Decimal("450") and deposit.balance_remaining == 0
    reversal = submit_entry(request, invoice, {"kind": "reversal", "original": entry["entry_id"],
                            "reference": str(uuid.uuid4()), "reason": "synthetic reversal"})
    approve(reversal.pk)
    assert invoice.balance_due == Decimal("500") and deposit.balance_remaining == deposit.amount
