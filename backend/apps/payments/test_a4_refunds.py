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

from apps.administration.models import Department
from apps.audit.models import AuditEvent, AuditOutcome
from apps.billing.models import Invoice, InvoiceStatus
from apps.billing.test_a2_invoice_lifecycle import _extract_pdf_text
from apps.billing.tests import _login_client
from apps.common.realtime import APPROVED_WS_EVENT_TYPES
from apps.iam.models import (
    AccountState,
    IdentityType,
    Role,
    User,
    UserRole,
    Workspace,
    WorkspaceGrant,
)
from apps.payments.models import (
    Payment,
    PaymentMethod,
    PaymentStatus,
    Refund,
    RefundStatus,
)
from apps.payments.services import IST_ZONE, compute_collections_summary
from apps.payments.tests import _create_finalized_invoice, _seed_pay_fixtures
from config.asgi import application


def _record_full_cash_payment(bil_client, invoice_id: str, amount: str = "500.00") -> dict:
    res = bil_client.post(
        "/api/v1/payments/",
        data={
            "invoice_id": invoice_id,
            "amount": amount,
            "payment_method": "cash",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"pay-{uuid.uuid4()}",
    )
    assert res.status_code == 201, res.content
    return res.json()["data"]


@pytest.mark.django_db(transaction=True)
def test_documented_bank_transfer_and_cheque_payments_require_references_and_reconcile():
    password = _seed_pay_fixtures()
    bil_client = _login_client("demo.billing", password, "billing")
    fin_client = _login_client("demo.finance", password, "finance")
    _, invoice, _ = _create_finalized_invoice(bil_client)

    for method, reference in (
        (PaymentMethod.BANK_TRANSFER, "NEFT-REF-101"),
        (PaymentMethod.CHEQUE, "CHQ-REF-202"),
    ):
        missing_reference = bil_client.post(
            "/api/v1/payments/",
            data={
                "invoice_id": invoice["id"],
                "amount": "50.00",
                "payment_method": method,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"pay-{method}-missing-{uuid.uuid4()}",
        )
        assert missing_reference.status_code == 400
        assert "transaction_reference" in missing_reference.json()["error"]["field_errors"]

        recorded = bil_client.post(
            "/api/v1/payments/",
            data={
                "invoice_id": invoice["id"],
                "amount": "50.00",
                "payment_method": method,
                "transaction_reference": reference,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"pay-{method}-{uuid.uuid4()}",
        )
        assert recorded.status_code == 201, recorded.content
        assert recorded.json()["data"]["payment_method"] == method
        assert recorded.json()["data"]["transaction_reference"] == reference

    summary = fin_client.get("/api/v1/payments/collections/summary/")
    assert summary.status_code == 200
    methods = summary.json()["data"]["methods"]
    assert methods["bank_transfer"] == {"amount": "50.00", "count": 1}
    assert methods["cheque"] == {"amount": "50.00", "count": 1}


@override_settings(DEBUG=True)
@pytest.mark.django_db(transaction=True)
def test_ref_t01_to_t05_t07_t08_t12_to_t16_t18_to_t24_refund_lifecycle_and_reconciliation():
    """REF-T01..T05, T07..T08, T12..T16, T18..T24: Complete A4 refund lifecycle & financial math."""
    password = _seed_pay_fixtures()
    bil_client = _login_client("demo.billing", password, "billing")
    fin_client = _login_client("demo.finance", password, "finance")
    aud_client = _login_client("test.auditor", password, "management")
    adm_client = _login_client("demo.admin", password, "administration")
    rec_client = _login_client("demo.reception", password, "reception")
    doc_client = _login_client("demo.doctor", password, "doctor")

    _, inv, _ = _create_finalized_invoice(bil_client, service_code="PAY-PROC-1")
    pay = _record_full_cash_payment(bil_client, inv["id"], amount="500.00")

    # REF-T03: Missing reason & zero/negative amounts rejected 400
    assert (
        bil_client.post(
            "/api/v1/payments/refunds/",
            data={"payment_id": pay["id"], "amount": "100.00", "reason": "   "},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"ref-bad-r-{uuid.uuid4()}",
        ).status_code
        == 400
    )
    for bad_amt in ("0.00", "-10.00"):
        assert (
            bil_client.post(
                "/api/v1/payments/refunds/",
                data={"payment_id": pay["id"], "amount": bad_amt, "reason": "Test"},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"ref-bad-a-{uuid.uuid4()}",
            ).status_code
            == 400
        )

    # REF-T05: Over-refund rejected 422
    over_req = bil_client.post(
        "/api/v1/payments/refunds/",
        data={"payment_id": pay["id"], "amount": "500.01", "reason": "Excess"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ref-over-{uuid.uuid4()}",
    )
    assert over_req.status_code == 422
    assert over_req.json()["error"]["code"] == "REFUND_EXCEEDS_REFUNDABLE_BALANCE"

    # REF-T04: Ineligible failed payment rejected 409
    bad_pay = Payment.objects.create(
        payment_number=f"PAY-FAIL-{uuid.uuid4().hex[:6]}",
        receipt_number=f"RCP-FAIL-{uuid.uuid4().hex[:6]}",
        invoice_id=inv["id"],
        patient_id=inv["patient_id"],
        payment_method=PaymentMethod.CASH,
        amount=Decimal("50.00"),
        currency="INR",
        status=PaymentStatus.FAILED,
        invoice_net_amount_snapshot=Decimal("500.00"),
        invoice_balance_before=Decimal("50.00"),
        invoice_balance_after=Decimal("50.00"),
        recorded_by=User.objects.get(username="demo.billing"),
        paid_at=timezone.now(),
    )
    inelig = bil_client.post(
        "/api/v1/payments/refunds/",
        data={"payment_id": str(bad_pay.id), "amount": "10.00", "reason": "Failed tx"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ref-fail-{uuid.uuid4()}",
    )
    assert inelig.status_code == 409
    assert inelig.json()["error"]["code"] == "PAYMENT_NOT_ELIGIBLE_FOR_REFUND"

    # REF-T02, T07, T08: Partial refund request 200.00 + idempotent replay + conflict
    req_idem = f"ref-req-{uuid.uuid4()}"
    req_payload = {
        "payment_id": pay["id"],
        "amount": "200.00",
        "reason": "Duplicate billing charge for OPD visit",
    }
    r1 = bil_client.post(
        "/api/v1/payments/refunds/",
        data=req_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=req_idem,
    )
    assert r1.status_code == 201, r1.content
    ref1 = r1.json()["data"]
    assert ref1["refund_number"].startswith("RFD-")
    assert ref1["status"] == RefundStatus.REQUESTED

    r1_rep = bil_client.post(
        "/api/v1/payments/refunds/",
        data=req_payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY=req_idem,
    )
    assert r1_rep.status_code == 200
    assert r1_rep.json()["data"]["id"] == ref1["id"]

    r1_conf = bil_client.post(
        "/api/v1/payments/refunds/",
        data={**req_payload, "amount": "150.00"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=req_idem,
    )
    assert r1_conf.status_code == 409

    # Pending request reserves capacity (only 300.00 remaining; 301.00 rejected)
    assert (
        bil_client.post(
            "/api/v1/payments/refunds/",
            data={"payment_id": pay["id"], "amount": "301.00", "reason": "Exceeds"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"ref-resv-{uuid.uuid4()}",
        ).status_code
        == 422
    )

    # Create a second pending request for 150.00 and reject it -> reservation released (REF-T12)
    r_temp = bil_client.post(
        "/api/v1/payments/refunds/",
        data={"payment_id": pay["id"], "amount": "150.00", "reason": "Temp request"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ref-temp-{uuid.uuid4()}",
    )
    assert r_temp.status_code == 201
    temp_id = r_temp.json()["data"]["id"]

    # Rejection without reason fails 400
    assert (
        fin_client.post(
            f"/api/v1/payments/refunds/{temp_id}/reject/",
            data={"rejection_reason": "   "},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"ref-rej0-{uuid.uuid4()}",
        ).status_code
        == 400
    )
    rej_res = fin_client.post(
        f"/api/v1/payments/refunds/{temp_id}/reject/",
        data={"rejection_reason": "Verified original visit occurred"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ref-rej1-{uuid.uuid4()}",
    )
    assert rej_res.status_code == 200
    assert rej_res.json()["data"]["status"] == RefundStatus.REJECTED

    # Released 150.00 reservation allows requesting full remaining 300.00 later; test 300.00 reserve now
    r_300 = bil_client.post(
        "/api/v1/payments/refunds/",
        data={"payment_id": pay["id"], "amount": "300.00", "reason": "Full remaining test"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ref-300-{uuid.uuid4()}",
    )
    assert r_300.status_code == 201
    assert (
        fin_client.post(
            f"/api/v1/payments/refunds/{r_300.json()['data']['id']}/reject/",
            data={"rejection_reason": "Releasing reservation for partial steps"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"ref-rej300-{uuid.uuid4()}",
        ).status_code
        == 200
    )

    # REF-T11: Unauthorized roles denied on approve/reject/complete/request
    assert (
        bil_client.post(
            f"/api/v1/payments/refunds/{ref1['id']}/approve/",
            data={},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"unauth-a-{uuid.uuid4()}",
        ).status_code
        == 403
    )
    assert (
        aud_client.post(
            "/api/v1/payments/refunds/",
            data=req_payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"unauth-aud-{uuid.uuid4()}",
        ).status_code
        == 403
    )
    for bad_client in (adm_client, rec_client, doc_client):
        assert bad_client.get("/api/v1/payments/refunds/").status_code == 403

    # REF-T14: Completion before approval blocked 409
    assert (
        bil_client.post(
            f"/api/v1/payments/refunds/{ref1['id']}/complete/",
            data={"completion_confirmed": True, "refund_method": "cash"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"unapp-comp-{uuid.uuid4()}",
        ).status_code
        == 409
    )

    # REF-T09 & T13: Independent accountant approves ref1 -> invoice & collections unchanged
    app_res = fin_client.post(
        f"/api/v1/payments/refunds/{ref1['id']}/approve/",
        data={"notes": "Accountant verified eligibility"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"app-{uuid.uuid4()}",
    )
    assert app_res.status_code == 200
    assert app_res.json()["data"]["status"] == RefundStatus.APPROVED

    inv_after_app = Invoice.objects.get(id=inv["id"])
    assert inv_after_app.status == InvoiceStatus.PAID
    assert inv_after_app.balance_due == Decimal("0.00")
    sum_before_comp = compute_collections_summary()
    assert sum_before_comp["refunded_total"] == "0.00"
    assert sum_before_comp["net_collected"] == sum_before_comp["gross_collected"]

    # REF-T18: Atomic rollback on simulated failure during completion
    with patch(
        "apps.payments.services.record_audit_event",
        side_effect=RuntimeError("simulated completion audit failure"),
    ):
        rb_res = bil_client.post(
            f"/api/v1/payments/refunds/{ref1['id']}/complete/",
            data={"completion_confirmed": True, "refund_method": "cash"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"rb-comp-{uuid.uuid4()}",
        )
    assert rb_res.status_code == 500
    assert Refund.objects.get(id=ref1["id"]).status == RefundStatus.APPROVED
    assert Invoice.objects.get(id=inv["id"]).balance_due == Decimal("0.00")

    # Completion requires completion_confirmed=True and non-cash ref when UPI/Card
    assert (
        bil_client.post(
            f"/api/v1/payments/refunds/{ref1['id']}/complete/",
            data={"completion_confirmed": False, "refund_method": "cash"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"unconf-{uuid.uuid4()}",
        ).status_code
        == 400
    )
    assert (
        bil_client.post(
            f"/api/v1/payments/refunds/{ref1['id']}/complete/",
            data={"completion_confirmed": True, "refund_method": "upi"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"noupi-{uuid.uuid4()}",
        ).status_code
        == 400
    )

    # Reject a different method even when a reference is present.
    comp_res = bil_client.post(
        f"/api/v1/payments/refunds/{ref1['id']}/complete/",
        data={
            "completion_confirmed": True,
            "refund_method": "upi",
            "transaction_reference": "UTR-RFD-2001",
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"comp1-{uuid.uuid4()}",
    )
    assert comp_res.status_code == 409, comp_res.content
    assert comp_res.json()["error"]["code"] == "REFUND_SOURCE"
    assert Refund.objects.get(pk=ref1["id"]).status == RefundStatus.APPROVED
    assert Invoice.objects.get(pk=inv["id"]).balance_due == Decimal("0.00")
    comp_res = bil_client.post(
        f"/api/v1/payments/refunds/{ref1['id']}/complete/",
        data={"completion_confirmed": True, "refund_method": "cash"},
        format="json", HTTP_IDEMPOTENCY_KEY=f"comp-original-{uuid.uuid4()}",
    )
    assert comp_res.status_code == 200, comp_res.content
    assert comp_res.json()["data"]["status"] == RefundStatus.COMPLETED

    # Invoice reopens to part_paid with balance_due=200.00; original Payment & Invoice net untouched (REF-T19)
    inv_reopen = Invoice.objects.get(id=inv["id"])
    assert inv_reopen.status == InvoiceStatus.PART_PAID
    assert inv_reopen.balance_due == Decimal("200.00")
    assert inv_reopen.net_amount == Decimal("500.00")
    pay_after_p1 = Payment.objects.get(id=pay["id"])
    assert pay_after_p1.status == PaymentStatus.COMPLETED
    assert pay_after_p1.amount == Decimal("500.00")
    assert pay_after_p1.invoice_balance_after == Decimal("0.00")

    # Duplicate completion blocked 409
    assert (
        bil_client.post(
            f"/api/v1/payments/refunds/{ref1['id']}/complete/",
            data={"completion_confirmed": True, "refund_method": "cash"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"dup-comp-{uuid.uuid4()}",
        ).status_code
        == 409
    )

    # Acknowledgement PDF works cleanly
    ack_pdf = aud_client.get(f"/api/v1/payments/refunds/{ref1['id']}/acknowledgement/pdf/")
    assert ack_pdf.status_code == 200
    assert ack_pdf["Content-Type"] == "application/pdf"
    ack_text = _extract_pdf_text(ack_pdf.content)
    assert ref1["refund_number"] in ack_text
    assert "200.00" in ack_text

    # REF-T22 & T16: Cumulative partial refunds (150.00 + 150.00 -> total 500.00) -> Payment REFUNDED & Invoice FINAL
    r_p2 = bil_client.post(
        "/api/v1/payments/refunds/",
        data={"payment_id": pay["id"], "amount": "150.00", "reason": "Second partial"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ref-p2-{uuid.uuid4()}",
    ).json()["data"]
    assert (
        bil_client.post(
            "/api/v1/payments/refunds/",
            data={"payment_id": pay["id"], "amount": "150.01", "reason": "Too high"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"ref-over2-{uuid.uuid4()}",
        ).status_code
        == 422
    )
    r_p3 = bil_client.post(
        "/api/v1/payments/refunds/",
        data={"payment_id": pay["id"], "amount": "150.00", "reason": "Final remaining"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"ref-p3-{uuid.uuid4()}",
    ).json()["data"]

    for rid, method, tref in ((r_p2["id"], "cash", ""), (r_p3["id"], "cash", "")):
        assert (
            fin_client.post(
                f"/api/v1/payments/refunds/{rid}/approve/",
                data={},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"app-{rid}",
            ).status_code
            == 200
        )
        assert (
            bil_client.post(
                f"/api/v1/payments/refunds/{rid}/complete/",
                data={
                    "completion_confirmed": True,
                    "refund_method": method,
                    "transaction_reference": tref,
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"comp-{rid}",
            ).status_code
            == 200
        )

    pay_full_ref = Payment.objects.get(id=pay["id"])
    assert pay_full_ref.status == PaymentStatus.REFUNDED
    inv_full_ref = Invoice.objects.get(id=inv["id"])
    assert inv_full_ref.status == InvoiceStatus.FINAL
    assert inv_full_ref.balance_due == Decimal("500.00")

    # REF-T20: Historical receipt retains original 500.00 snapshot & shows REFUNDED watermark
    rcp_pdf = fin_client.get(f"/api/v1/payments/{pay['id']}/receipt/pdf/")
    assert rcp_pdf.status_code == 200
    rcp_text = _extract_pdf_text(rcp_pdf.content)
    assert pay["receipt_number"] in rcp_text
    assert "REFUNDED" in rcp_text
    assert "500.00" in rcp_text

    # REF-T23: Collections summary reflects gross=500, refunded=500, net=0 (no double-subtraction!) and method totals
    sum_after = compute_collections_summary()
    assert sum_after["refund_adjusted"] is True
    assert sum_after["gross_collected"] == "500.00"
    assert sum_after["refunded_total"] == "500.00"
    assert sum_after["net_collected"] == "0.00"
    assert sum_after["methods"]["cash"]["amount"] == "500.00"
    assert sum_after["refund_methods"]["upi"]["amount"] == "0.00"
    assert sum_after["refund_methods"]["cash"]["amount"] == "500.00"
    assert sum_after["refund_methods"]["card"]["amount"] == "0.00"

    # REF-T21: Record replacement full payment 500.00 -> invoice becomes PAID again
    rep_pay = _record_full_cash_payment(bil_client, inv["id"], amount="500.00")
    assert rep_pay["invoice_status"] == InvoiceStatus.PAID
    assert rep_pay["invoice_balance_before"] == "500.00"
    assert rep_pay["invoice_balance_after"] == "0.00"

    # REF-T24: Backdated payment yesterday + refund completed today -> negative today net collections
    yesterday_ist = timezone.now().astimezone(IST_ZONE).date() - timedelta(days=1)
    _, inv_prev, _ = _create_finalized_invoice(bil_client, service_code="PAY-PROC-1")
    pay_prev = _record_full_cash_payment(bil_client, inv_prev["id"], amount="500.00")
    Payment.objects.filter(id=pay_prev["id"]).update(
        paid_at=timezone.now() - timedelta(days=1)
    )
    prev_ref = bil_client.post(
        "/api/v1/payments/refunds/",
        data={"payment_id": pay_prev["id"], "amount": "200.00", "reason": "Next-day partial"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"prev-req-{uuid.uuid4()}",
    ).json()["data"]
    fin_client.post(
        f"/api/v1/payments/refunds/{prev_ref['id']}/approve/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"prev-app-{uuid.uuid4()}",
    )
    bil_client.post(
        f"/api/v1/payments/refunds/{prev_ref['id']}/complete/",
        data={"completion_confirmed": True, "refund_method": "cash"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"prev-comp-{uuid.uuid4()}",
    )
    yest_summary = compute_collections_summary(from_date=yesterday_ist, to_date=yesterday_ist)
    assert yest_summary["gross_collected"] == "500.00"
    assert yest_summary["refunded_total"] == "0.00"
    assert yest_summary["net_collected"] == "500.00"

    # Immutability & delete guard check (REF-T19)
    final_refund = Refund.objects.get(id=ref1["id"])
    with pytest.raises(PermissionError):
        final_refund.delete()
    with pytest.raises(PermissionError):
        Refund.objects.filter(id=ref1["id"]).delete()
    final_refund.notes = "Attempted tamper"
    with pytest.raises(ValidationError):
        final_refund.save()


@override_settings(DEBUG=True)
@pytest.mark.django_db(transaction=True)
def test_ref_t01_full_refund_and_t10_multi_role_user_cannot_self_approve_or_reject():
    """REF-T01 & REF-T10: Full refund + multi-role R-10/R-11 user blocked from approving own request."""
    password = _seed_pay_fixtures()
    bil_client = _login_client("demo.billing", password, "billing")
    fin_client = _login_client("demo.finance", password, "finance")

    # Create dual-role user holding BOTH R-10 (billing) and R-11 (finance)
    dual_user, created = User.objects.get_or_create(
        username="dual.finbil",
        defaults={
            "first_name": "Dual",
            "last_name": "Role",
            "identity_type": IdentityType.STAFF,
            "account_state": AccountState.ACTIVE,
            "is_active": True,
        },
    )
    if created:
        dual_user.set_password(password)
        dual_user.save(update_fields=["password"])
    admin_user = User.objects.get(username="demo.admin")
    dept_bil = Department.objects.get(code="BIL")
    for role_code, ws_slug in (("R-10", "billing"), ("R-11", "finance")):
        ur, _ = UserRole.objects.get_or_create(
            user=dual_user,
            role=Role.objects.get(code=role_code),
            department=dept_bil,
            defaults={
                "valid_from": timezone.now(),
                "assigned_by": admin_user,
                "is_active": True,
            },
        )
        ws = Workspace.objects.get(slug=ws_slug)
        if not WorkspaceGrant.objects.filter(
            user_role=ur, workspace=ws, revoked_at__isnull=True
        ).exists():
            WorkspaceGrant.objects.create(
                user_role=ur,
                workspace=ws,
                valid_from=timezone.now(),
                approved_by=admin_user,
            )

    from django.conf import settings

    from apps.payments.models import CounterSession

    CounterSession.objects.create(hospital=dept_bil.hospital, cashier=dual_user,
                                  counter="DUAL", currency="INR", opening=0)
    settings.BILLING_FINANCIAL_AUTHORITIES[str(dept_bil.hospital_id)][str(dual_user.pk)] = {
        "approved": True, "reference": "synthetic", "actions": ["counter", "review_refund"],
        "currency": "INR", "counters": ["DUAL"], "limits": {"review_refund": "500.00"},
        "from": timezone.localdate().isoformat(), "until": timezone.localdate().isoformat(),
    }
    dual_bil = _login_client("dual.finbil", password, "billing")
    dual_fin = _login_client("dual.finbil", password, "finance")

    _, inv, _ = _create_finalized_invoice(bil_client, service_code="PAY-PROC-1")
    pay = _record_full_cash_payment(dual_bil, inv["id"], amount="500.00")

    # REF-T01: Full 500.00 refund request by dual user
    req = dual_bil.post(
        "/api/v1/payments/refunds/",
        data={"payment_id": pay["id"], "amount": "500.00", "reason": "Full reversal"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"dual-req-{uuid.uuid4()}",
    )
    assert req.status_code == 201
    rid = req.json()["data"]["id"]

    # REF-T10: Same user logged into Finance workspace cannot approve or reject own request
    self_app = dual_fin.post(
        f"/api/v1/payments/refunds/{rid}/approve/",
        data={},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"self-app-{uuid.uuid4()}",
    )
    assert self_app.status_code == 403
    assert self_app.json()["error"]["code"] == "SELF_APPROVAL_NOT_ALLOWED"

    self_rej = dual_fin.post(
        f"/api/v1/payments/refunds/{rid}/reject/",
        data={"rejection_reason": "Self reject"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"self-rej-{uuid.uuid4()}",
    )
    assert self_rej.status_code == 403
    assert self_rej.json()["error"]["code"] == "SELF_DECISION_NOT_ALLOWED"
    assert (
        AuditEvent.objects.filter(
            module_code="FR-PAY",
            action="refund.approval_denied_self",
            outcome=AuditOutcome.DENIED,
        ).count()
        == 1
    )

    # Independent demo.finance can approve & billing completes -> Invoice returns to FINAL
    assert (
        fin_client.post(
            f"/api/v1/payments/refunds/{rid}/approve/",
            data={},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"ind-app-{uuid.uuid4()}",
        ).status_code
        == 200
    )
    # The independent cashier has no cash. Only the collecting counter holds the tender.
    empty_counter = bil_client.post(
        f"/api/v1/payments/refunds/{rid}/complete/",
        data={"completion_confirmed": True, "refund_method": "cash"},
        format="json", HTTP_IDEMPOTENCY_KEY=f"empty-counter-{uuid.uuid4()}",
    )
    assert empty_counter.status_code == 409
    assert Refund.objects.get(pk=rid).status == RefundStatus.APPROVED
    assert (
        dual_bil.post(
            f"/api/v1/payments/refunds/{rid}/complete/",
            data={"completion_confirmed": True, "refund_method": "cash"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"ind-comp-{uuid.uuid4()}",
        ).status_code
        == 200
    )
    assert Invoice.objects.get(id=inv["id"]).status == InvoiceStatus.FINAL
    assert Payment.objects.get(id=pay["id"]).status == PaymentStatus.REFUNDED


@override_settings(DEBUG=True)
class ConcurrentRefundAndRealtimePGTests(TransactionTestCase):
    """REF-T06, REF-T17, REF-T25: Real PostgreSQL concurrent reservation, completion, and WS."""

    def test_ref_t06_concurrent_requests_enforce_refundable_limit(self):
        password = _seed_pay_fixtures()
        bil_client = _login_client("demo.billing", password, "billing")
        _, inv, _ = _create_finalized_invoice(bil_client, service_code="PAY-PROC-1")
        pay = _record_full_cash_payment(bil_client, inv["id"], amount="500.00")

        barrier = threading.Barrier(2)
        codes: list[int] = []
        lock = threading.Lock()

        def _worker():
            connections.close_all()
            c = _login_client("demo.billing", password, "billing")
            barrier.wait(timeout=10)
            resp = c.post(
                "/api/v1/payments/refunds/",
                data={"payment_id": pay["id"], "amount": "300.00", "reason": "Race test"},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"race-req-{uuid.uuid4()}",
            )
            with lock:
                codes.append(resp.status_code)
            connections.close_all()

        t1 = threading.Thread(target=_worker)
        t2 = threading.Thread(target=_worker)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        assert sorted(codes) == [201, 422]
        assert Refund.objects.filter(payment_id=pay["id"]).count() == 1

    def test_ref_t17_concurrent_completions_allow_only_one(self):
        password = _seed_pay_fixtures()
        bil_client = _login_client("demo.billing", password, "billing")
        fin_client = _login_client("demo.finance", password, "finance")
        _, inv, _ = _create_finalized_invoice(bil_client, service_code="PAY-PROC-1")
        pay = _record_full_cash_payment(bil_client, inv["id"], amount="500.00")
        bil_client.raise_request_exception = True
        req_res = bil_client.post(
            "/api/v1/payments/refunds/",
            data={"payment_id": pay["id"], "amount": "200.00", "reason": "Race completion"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"req-comp-{uuid.uuid4()}",
        )
        assert req_res.status_code == 201, req_res.content
        req = req_res.json()["data"]
        fin_client.post(
            f"/api/v1/payments/refunds/{req['id']}/approve/",
            data={},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"app-comp-{uuid.uuid4()}",
        )

        barrier = threading.Barrier(2)
        codes: list[int] = []
        lock = threading.Lock()

        def _worker():
            connections.close_all()
            c = _login_client("demo.billing", password, "billing")
            barrier.wait(timeout=10)
            resp = c.post(
                f"/api/v1/payments/refunds/{req['id']}/complete/",
                data={"completion_confirmed": True, "refund_method": "cash"},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"race-comp-{uuid.uuid4()}",
            )
            with lock:
                codes.append(resp.status_code)
            connections.close_all()

        t1 = threading.Thread(target=_worker)
        t2 = threading.Thread(target=_worker)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        assert sorted(codes) == [200, 409]
        assert Invoice.objects.get(id=inv["id"]).balance_due == Decimal("200.00")

    def test_ref_t25_realtime_refund_status_changed_zero_phi_and_scoped(self):
        assert "refund.status_changed" in APPROVED_WS_EVENT_TYPES
        password = _seed_pay_fixtures()
        bil_client = _login_client("demo.billing", password, "billing")
        fin_client = _login_client("demo.finance", password, "finance")
        cookie_name = django_settings.SESSION_COOKIE_NAME

        _, inv, _ = _create_finalized_invoice(bil_client, service_code="PAY-PROC-1")
        pay = _record_full_cash_payment(bil_client, inv["id"], amount="500.00")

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

        async def _run_ws_session(path: str, headers: list[tuple[bytes, bytes]], ready_evt: asyncio.Event, stop_evt: asyncio.Event):
            incoming: asyncio.Queue = asyncio.Queue()
            await incoming.put({"type": "websocket.connect"})
            sent: list[dict] = []
            delivered = asyncio.Event()
            accepted = False

            async def receive():
                return await incoming.get()

            async def send(message: dict):
                nonlocal accepted
                msg_type = message["type"]
                if msg_type == "websocket.accept":
                    accepted = True
                elif msg_type == "websocket.send":
                    frame = json.loads(message["text"])
                    sent.append(frame)
                    if frame.get("event_type") == "refund.status_changed" and frame.get("status") == "approved":
                        delivered.set()
                    if frame.get("event_type") == "workspace.ws.connected":
                        ready_evt.set()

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
            await asyncio.wait_for(ready_evt.wait(), timeout=5.0)
            await stop_evt.wait()
            await asyncio.wait_for(delivered.wait(), timeout=5)
            await incoming.put({"type": "websocket.disconnect", "code": 1000})
            await asyncio.wait_for(task, timeout=3.0)
            return accepted, sent

        async def _drive():
            bil_ready = asyncio.Event()
            fin_ready = asyncio.Event()
            stop_evt = asyncio.Event()

            async def _trigger():
                await asyncio.wait_for(asyncio.gather(bil_ready.wait(), fin_ready.wait()), timeout=5.0)
                try:
                    r_req = await sync_to_async(bil_client.post, thread_sensitive=True)(
                        "/api/v1/payments/refunds/",
                        data={
                            "payment_id": pay["id"],
                            "amount": "200.00",
                            "reason": "Confidential patient dispute note",
                        },
                        format="json",
                        HTTP_IDEMPOTENCY_KEY=f"ws-req-{uuid.uuid4()}",
                    )
                    assert r_req.status_code == 201
                    rid = r_req.json()["data"]["id"]
                    r_app = await sync_to_async(fin_client.post, thread_sensitive=True)(
                        f"/api/v1/payments/refunds/{rid}/approve/",
                        data={},
                        format="json",
                        HTTP_IDEMPOTENCY_KEY=f"ws-app-{uuid.uuid4()}",
                    )
                    assert r_app.status_code == 200
                finally:
                    stop_evt.set()

            res_bil, res_fin, _ = await asyncio.wait_for(
                asyncio.gather(
                    _run_ws_session("/ws/v1/workspace/billing/", bil_headers, bil_ready, stop_evt),
                    _run_ws_session("/ws/v1/workspace/finance/", fin_headers, fin_ready, stop_evt),
                    _trigger(),
                ),
                timeout=15.0,
            )
            acc_bil, sent_bil = res_bil
            acc_fin, sent_fin = res_fin
            assert acc_bil and acc_fin
            ref_bil = [e for e in sent_bil if e.get("event_type") == "refund.status_changed"]
            ref_fin = [e for e in sent_fin if e.get("event_type") == "refund.status_changed"]
            assert [e["status"] for e in ref_bil] == ["requested", "approved"]
            assert [e["status"] for e in ref_fin] == ["requested", "approved"]
            for ev in ref_bil + ref_fin:
                assert ev["resource_type"] == "refund"
                raw = json.dumps(ev)
                assert "Confidential patient dispute" not in raw
                assert "200.00" not in raw
                assert "uhid" not in raw.lower()

        try:
            asyncio.run(_drive())
        finally:
            connections.close_all()


@pytest.fixture(autouse=True)
def scoped_contracts(settings):
    settings.BILLING_POLICY = {}
    settings.BILLING_FINANCIAL_AUTHORITIES = {}
    settings.BILLING_TAX_BINDINGS = {}
