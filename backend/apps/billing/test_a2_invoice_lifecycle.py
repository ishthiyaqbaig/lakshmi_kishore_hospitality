import base64
import json
import re
import threading
import uuid
import zlib
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import jsonschema
import pytest
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.administration.models import (
    Department,
    HospitalProfile,
    ServiceCatalog,
    Tariff,
)
from apps.audit.models import AuditEvent
from apps.billing.models import (
    BillingChargeRequest,
    BillingChargeStatus,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
)
from apps.billing.synthetic_contracts import admission, episode, release_tariffs
from apps.billing.test_invoice_items_api import _pricing
from apps.billing.tests import _login_client, _seed_dev_users
from apps.integration.models import IntegrationOutbox, OutboxStatus


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    """Decode ReportLab ASCII85/Flate PDF content streams to assert rendered text."""
    chunks: list[str] = []
    for raw_stream in re.findall(rb"stream\r?\n(.*?)endstream", pdf_bytes, flags=re.S):
        cleaned = raw_stream.strip()
        try:
            decoded = base64.a85decode(cleaned, adobe=True) if cleaned.endswith(b"~>") else cleaned
            chunks.append(zlib.decompress(decoded).decode("latin-1", errors="ignore"))
        except (ValueError, zlib.error):
            chunks.append(cleaned.decode("latin-1", errors="ignore"))
    return "\n".join(chunks)


def _seed_test_users():
    from django.conf import settings as django_settings

    with override_settings(DEBUG=True):
        return _seed_dev_users(django_settings.REPO_ROOT)


def _seed_tariff_and_patient():
    dept_bil = Department.objects.get(code="BIL")
    svc, _ = ServiceCatalog.objects.get_or_create(
        service_code="A2-CONSULT",
        defaults={
            "name": "A2 Consultation Service",
            "service_category": "CONSULTATION",
            "department": dept_bil,
            "is_active": True,
        },
    )
    tariff, _ = Tariff.objects.get_or_create(
        service=svc,
        payer_category="SELF_PAY",
        defaults={
            "unit_price": Decimal("450.00"),
            "effective_from": timezone.now() - timezone.timedelta(days=1),
            "is_active": True,
        },
    )
    free_svc, _ = ServiceCatalog.objects.get_or_create(
        service_code="A2-FREE",
        defaults={
            "name": "A2 Zero Tariff Service",
            "service_category": "CONSULTATION",
            "department": dept_bil,
            "is_active": True,
        },
    )
    Tariff.objects.get_or_create(
        service=free_svc,
        payer_category="SELF_PAY",
        defaults={
            "unit_price": Decimal("0.00"),
            "effective_from": timezone.now() - timezone.timedelta(days=1),
            "is_active": True,
        },
    )
    release_tariffs(svc, free_svc)
    return svc, tariff, free_svc


def _create_charge_and_draft(bil_client: APIClient, *, service_code: str = "A2-CONSULT", patient_id: uuid.UUID | None = None, encounter_id=None):
    pid = patient_id or uuid.uuid4()
    c_resp = bil_client.post(
        "/api/v1/billing/charges/",
        data={
            "patient_id": str(pid),
            "encounter_id": episode(pid, encounter_id),
            "source_module": "FR-BIL",
            "source_record_id": str(uuid.uuid4()),
            "charge_key": f"a2-{uuid.uuid4().hex[:8]}",
            "service_code": service_code,
            "quantity": "2.000",
            "performed_at": timezone.now().isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-chg-{uuid.uuid4()}",
    )
    assert c_resp.status_code == 201, c_resp.content
    charge_id = c_resp.json()["data"]["id"]

    inv_resp = bil_client.post(
        "/api/v1/billing/invoices/",
        data={
            "patient_id": str(pid),
            "invoice_type": "OPD",
            "charge_request_ids": [charge_id],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-draft-{uuid.uuid4()}",
    )
    assert inv_resp.status_code == 201, inv_resp.content
    return pid, charge_id, inv_resp.json()["data"]


@pytest.mark.django_db(transaction=True)
def test_invoice_finalization_idempotency_immutability_and_zero_tariff():
    password = _seed_test_users()
    svc, tariff, _ = _seed_tariff_and_patient()
    bil_client = _login_client("demo.billing", password, "billing")

    _, charge_id, draft = _create_charge_and_draft(bil_client, service_code="A2-CONSULT")
    inv_id = draft["id"]
    orig_number = draft["invoice_number"]
    assert draft["status"] == InvoiceStatus.DRAFT
    assert draft["net_amount"] == "900.00"

    revision = _pricing(bil_client, inv_id)
    # Modify master tariff AFTER draft creation to confirm stored snapshot immutability
    tariff.unit_price = Decimal("999.00")
    tariff.save(update_fields=["unit_price", "updated_at"])

    idem_key = f"a2-fin-{uuid.uuid4()}"
    with patch("apps.billing.services._safe_emit_billing_realtime") as mock_ws:
        fin_resp = bil_client.post(
            f"/api/v1/billing/invoices/{inv_id}/finalize/",
            data=revision,
            format="json",
            HTTP_IDEMPOTENCY_KEY=idem_key,
        )
    assert fin_resp.status_code == 200, fin_resp.content
    fin_data = fin_resp.json()["data"]
    assert fin_data["status"] == InvoiceStatus.FINAL
    assert fin_data["invoice_number"] == orig_number
    assert fin_data["net_amount"] == "900.00"
    assert fin_data["balance_due"] == "900.00"
    assert fin_data["finalized_by_id"] is not None
    assert fin_data["finalized_at"] is not None
    mock_ws.assert_called_once()
    ws_kwargs = mock_ws.call_args.kwargs
    assert ws_kwargs["event_type"] == "billing.invoice.finalized"
    assert ws_kwargs["resource_type"] == "invoice"
    assert ws_kwargs["resource_id"] == inv_id
    assert ws_kwargs["status"] == InvoiceStatus.FINAL

    finance_event = IntegrationOutbox.objects.get(
        event_type="billing.invoice.finalized.v1",
        aggregate_type="billing_invoice",
        aggregate_id=uuid.UUID(inv_id),
    )
    assert finance_event.schema_version == 1
    assert finance_event.status == OutboxStatus.PENDING
    assert finance_event.payload["source_system"] == "FR-BIL"
    assert finance_event.payload["source_record"]["finalized_by_user_id"]
    assert finance_event.payload["totals"] == {
        "gross_amount": "900.00",
        "discount_amount": "0.00",
        "tax_amount": "0.00",
        "net_amount": "900.00",
    }
    assert finance_event.payload["lines"][0]["source_record_id"]
    assert finance_event.payload["lines"][0]["currency"] == "INR"
    assert finance_event.payload["reversal_of_event_id"] is None
    contract_schema = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "contracts"
            / "events"
            / "billing.invoice.finalized.v1.schema.json"
        ).read_text(encoding="utf-8")
    )
    contract_validator = jsonschema.Draft202012Validator(
        contract_schema, format_checker=jsonschema.FormatChecker()
    )
    contract_validator.validate(finance_event.payload)
    assert IntegrationOutbox.objects.filter(
        event_type="billing.invoice.finalized.v1",
        aggregate_id=uuid.UUID(inv_id),
    ).count() == 1
    handoff_response = bil_client.get(
        f"/api/v1/billing/invoices/{inv_id}/finance-handoff/"
    )
    assert handoff_response.status_code == 200, handoff_response.content
    handoff = handoff_response.json()["data"]
    assert handoff["finance_acknowledged"] is False
    assert handoff["event"]["status"] == OutboxStatus.PENDING
    assert handoff["message"] == "Awaiting authorized Finance receivable import."

    # Same-key replay succeeds cleanly without extra transitions or extra audit logs
    fin_replay = bil_client.post(
        f"/api/v1/billing/invoices/{inv_id}/finalize/",
        data=revision,
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem_key,
    )
    assert fin_replay.status_code == 200
    assert fin_replay.json()["data"]["invoice_number"] == orig_number
    assert IntegrationOutbox.objects.filter(
        event_type="billing.invoice.finalized.v1",
        aggregate_id=uuid.UUID(inv_id),
    ).count() == 1

    # Different-key repeat finalization fails cleanly with 409 INVOICE_INVALID_TRANSITION
    fin_dup = bil_client.post(
        f"/api/v1/billing/invoices/{inv_id}/finalize/",
        data=revision,
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-fin-dup-{uuid.uuid4()}",
    )
    assert fin_dup.status_code == 409
    assert fin_dup.json()["error"]["code"] == "INVOICE_INVALID_TRANSITION"
    assert (
        AuditEvent.objects.filter(
            resource_id=uuid.UUID(inv_id), action="billing.invoice.finalized"
        ).count()
        == 1
    )

    # Cross-patient protection rejects mixing charges across patients cleanly
    release_tariffs(svc)
    other_pid = uuid.uuid4()
    other_charge = bil_client.post(
        "/api/v1/billing/charges/",
        data={
            "patient_id": str(other_pid),
            "encounter_id": episode(other_pid),
            "source_module": "FR-BIL",
            "source_record_id": str(uuid.uuid4()),
            "charge_key": f"a2-other-{uuid.uuid4().hex[:8]}",
            "service_code": "A2-CONSULT",
            "quantity": "1.000",
            "performed_at": timezone.now().isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-other-chg-{uuid.uuid4()}",
    ).json()["data"]["id"]
    p1_id = uuid.uuid4()
    p1_charge = bil_client.post(
        "/api/v1/billing/charges/",
        data={
            "patient_id": str(p1_id),
            "encounter_id": episode(p1_id),
            "source_module": "FR-BIL",
            "source_record_id": str(uuid.uuid4()),
            "charge_key": f"a2-p1-{uuid.uuid4().hex[:8]}",
            "service_code": "A2-CONSULT",
            "quantity": "1.000",
            "performed_at": timezone.now().isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-p1-chg-{uuid.uuid4()}",
    ).json()["data"]["id"]
    cross_inv = bil_client.post(
        "/api/v1/billing/invoices/",
        data={
            "patient_id": str(other_pid),
            "invoice_type": "OPD",
            "charge_request_ids": [other_charge, p1_charge],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-cross-{uuid.uuid4()}",
    )
    assert cross_inv.status_code == 404

    # Zero-priced free service finalizes cleanly with 0.00 balance
    _, _, free_draft = _create_charge_and_draft(bil_client, service_code="A2-FREE")
    free_fin = bil_client.post(
        f"/api/v1/billing/invoices/{free_draft['id']}/finalize/",
        data=_pricing(bil_client, free_draft["id"]),
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-free-fin-{uuid.uuid4()}",
    )
    assert free_fin.status_code == 200
    assert free_fin.json()["data"]["status"] == InvoiceStatus.FINAL
    assert free_fin.json()["data"]["net_amount"] == "0.00"
    assert free_fin.json()["data"]["balance_due"] == "0.00"


@pytest.mark.django_db(transaction=True)
def test_invoice_cancellation_lifecycle_charge_release_and_rejections():
    password = _seed_test_users()
    _seed_tariff_and_patient()
    bil_client = _login_client("demo.billing", password, "billing")

    pid, charge_id, draft = _create_charge_and_draft(bil_client)
    inv_id = draft["id"]

    # Missing/blank reason rejected 400
    blank_resp = bil_client.post(
        f"/api/v1/billing/invoices/{inv_id}/cancel/",
        data={"cancel_reason": "   "},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-can-blank-{uuid.uuid4()}",
    )
    assert blank_resp.status_code == 400

    cancel_key = f"a2-can-{uuid.uuid4()}"
    with patch("apps.billing.services._safe_emit_billing_realtime") as mock_ws:
        cancel_resp = bil_client.post(
            f"/api/v1/billing/invoices/{inv_id}/cancel/",
            data={"cancel_reason": "Duplicate OPD registration check"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=cancel_key,
        )
    assert cancel_resp.status_code == 200, cancel_resp.content
    c_data = cancel_resp.json()["data"]
    assert c_data["status"] == InvoiceStatus.CANCELLED
    assert c_data["balance_due"] == "0.00"
    assert c_data["net_amount"] == "900.00"
    assert c_data["cancel_reason"] == "Duplicate OPD registration check"
    assert c_data["cancelled_by_id"] is not None
    assert c_data["cancelled_at"] is not None
    mock_ws.assert_called_once()
    assert mock_ws.call_args.kwargs["event_type"] == "billing.invoice.cancelled"
    history_response = bil_client.get(
        f"/api/v1/billing/invoices/{inv_id}/history/"
    )
    assert history_response.status_code == 200
    assert [row["action"] for row in history_response.json()["data"]] == [
        "billing.charge.created",
        "billing.invoice.created",
        "billing.invoice.cancelled",
    ]

    # Historical invoice and inactive item preserved (no hard delete) while charge is released
    inv_obj = Invoice.objects.get(id=inv_id)
    assert inv_obj.status == InvoiceStatus.CANCELLED
    item_obj = InvoiceItem.objects.get(invoice=inv_obj)
    assert item_obj.is_active is False
    charge_obj = BillingChargeRequest.objects.get(id=charge_id)
    assert charge_obj.status == BillingChargeStatus.PENDING

    from django.conf import settings

    today = timezone.localdate().isoformat()
    settings.BILLING_POLICY[str(inv_obj.hospital_id)]["rebilling"] = {str(charge_id): {
        "patient": str(inv_obj.patient_id), "released_items": [str(item_obj.pk)],
        "from": today, "until": today, "approved": True, "approval": "synthetic rebilling",
    }}
    re_inv_resp = bil_client.post(
        "/api/v1/billing/invoices/",
        data={
            "patient_id": str(pid),
            "invoice_type": "OPD",
            "charge_request_ids": [charge_id],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-rebill-{uuid.uuid4()}",
    )
    assert re_inv_resp.status_code == 201

    # Different-key repeat cancel fails 409; same-key replays 200
    assert (
        bil_client.post(
            f"/api/v1/billing/invoices/{inv_id}/cancel/",
            data={"cancel_reason": "Duplicate OPD registration check"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=cancel_key,
        ).status_code
        == 200
    )
    repeat_cancel = bil_client.post(
        f"/api/v1/billing/invoices/{inv_id}/cancel/",
        data={"cancel_reason": "Second attempt"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-can-dup-{uuid.uuid4()}",
    )
    assert repeat_cancel.status_code == 409
    assert repeat_cancel.json()["error"]["code"] == "INVOICE_INVALID_TRANSITION"

    # Finalized invoice cannot be cancelled without credit note workflow
    new_inv_id = re_inv_resp.json()["data"]["id"]
    assert (
        bil_client.post(
            f"/api/v1/billing/invoices/{new_inv_id}/finalize/",
            data=_pricing(bil_client, new_inv_id),
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"a2-fin-2-{uuid.uuid4()}",
        ).status_code
        == 200
    )
    fin_cancel = bil_client.post(
        f"/api/v1/billing/invoices/{new_inv_id}/cancel/",
        data={"cancel_reason": "Try cancel finalized"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-can-fin-{uuid.uuid4()}",
    )
    assert fin_cancel.status_code == 409
    assert fin_cancel.json()["error"]["code"] == "INVOICE_CANCELLATION_REQUIRES_CREDIT_NOTE"

    # Part-paid / Paid statuses explicitly rejected
    for protected_status in (InvoiceStatus.PART_PAID, InvoiceStatus.PAID):
        Invoice.objects.filter(id=new_inv_id).update(status=protected_status)
        paid_cancel = bil_client.post(
            f"/api/v1/billing/invoices/{new_inv_id}/cancel/",
            data={"cancel_reason": "Try cancel paid"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"a2-can-{protected_status}-{uuid.uuid4()}",
        )
        assert paid_cancel.status_code == 409
        assert paid_cancel.json()["error"]["code"] == "INVOICE_CANCELLATION_NOT_ALLOWED"


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("bill_type", ["OTHER", "IPD"])
def test_invoice_aggregates_patient_encounter_and_admission_charges(bill_type):
    password = _seed_test_users()
    _seed_tariff_and_patient()
    bil_client = _login_client("demo.billing", password, "billing")

    patient_id = uuid.uuid4()
    encounter_id = uuid.uuid4()
    admission_id = uuid.uuid4()
    admission(patient_id, encounter_id, admission_id)
    charge_ids = []
    for index, quantity in enumerate(("1.000", "2.000"), start=1):
        response = bil_client.post(
            "/api/v1/billing/charges/",
            data={
                "patient_id": str(patient_id),
                "encounter_id": str(encounter_id),
                "admission_id": str(admission_id),
                "source_module": "FR-BIL",
                "source_record_id": str(uuid.uuid4()),
                "charge_key": f"a2-admission-{index}-{uuid.uuid4().hex[:8]}",
                "service_code": "A2-CONSULT",
                "quantity": quantity,
                "performed_at": timezone.now().isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"a2-admission-charge-{uuid.uuid4()}",
        )
        assert response.status_code == 201, response.content
        charge_ids.append(response.json()["data"]["id"])

    invoice_response = bil_client.post(
        "/api/v1/billing/invoices/",
        data={
            "patient_id": str(patient_id),
            "encounter_id": str(encounter_id),
            "admission_id": str(admission_id),
            "invoice_type": bill_type,
            "charge_request_ids": charge_ids,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-admission-invoice-{uuid.uuid4()}",
    )

    assert invoice_response.status_code == 201, invoice_response.content
    invoice = invoice_response.json()["data"]
    assert invoice["patient_id"] == str(patient_id)
    assert invoice["encounter_id"] == str(encounter_id)
    assert invoice["admission_id"] == str(admission_id)
    assert [item["charge_request_id"] for item in invoice["items"]] == charge_ids
    assert invoice["gross_amount"] == "1350.00"
    assert invoice["net_amount"] == "1350.00"
    report = bil_client.get(f"/api/v1/billing/invoices/{invoice['id']}/episode/")
    assert report.status_code == 200, report.content
    interim = report.json()["data"]["interim"]
    assert interim["kind"] == "Inpatient"
    assert interim["draft_net"] == "1350.00"
    assert len(interim["lines"]) == 2


@pytest.mark.django_db(transaction=True)
def test_invoice_rejects_charges_linked_to_a_different_encounter_or_admission():
    password = _seed_test_users()
    _seed_tariff_and_patient()
    bil_client = _login_client("demo.billing", password, "billing")

    patient_id = uuid.uuid4()
    charge_encounter_id = uuid.uuid4()
    charge_admission_id = uuid.uuid4()
    admission(patient_id, charge_encounter_id, charge_admission_id)
    charge_response = bil_client.post(
        "/api/v1/billing/charges/",
        data={
            "patient_id": str(patient_id),
            "encounter_id": str(charge_encounter_id),
            "admission_id": str(charge_admission_id),
            "source_module": "FR-BIL",
            "source_record_id": str(uuid.uuid4()),
            "charge_key": f"a2-scope-{uuid.uuid4().hex[:8]}",
            "service_code": "A2-CONSULT",
            "quantity": "1.000",
            "performed_at": timezone.now().isoformat(),
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-scope-charge-{uuid.uuid4()}",
    )
    assert charge_response.status_code == 201, charge_response.content
    charge_id = charge_response.json()["data"]["id"]

    for invoice_scope in (
        {
            "encounter_id": str(uuid.uuid4()),
            "admission_id": str(charge_admission_id),
        },
        {
            "encounter_id": str(charge_encounter_id),
            "admission_id": str(uuid.uuid4()),
        },
    ):
        response = bil_client.post(
            "/api/v1/billing/invoices/",
            data={
                "patient_id": str(patient_id),
                "invoice_type": "OTHER",
                "charge_request_ids": [charge_id],
                **invoice_scope,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"a2-scope-invoice-{uuid.uuid4()}",
        )
        assert response.status_code == 404, response.content
        assert response.json()["error"]["code"] == "BILLING_CONTEXT_INVALID"

    charge = BillingChargeRequest.objects.get(id=charge_id)
    assert charge.status == BillingChargeStatus.PENDING
    assert Invoice.objects.filter(patient_id=patient_id).count() == 0


@pytest.mark.django_db(transaction=True)
def test_invoice_pdf_generation_authorization_and_stored_values():
    password = _seed_test_users()
    _, tariff, _ = _seed_tariff_and_patient()

    bil_client = _login_client("demo.billing", password, "billing")
    cashier_client = _login_client("test.cashier", password, "finance")
    auditor_client = _login_client("test.auditor", password, "management")
    rec_client = _login_client("demo.reception", password, "reception")
    doc_client = _login_client("demo.doctor", password, "doctor")

    _, _, draft = _create_charge_and_draft(bil_client, service_code="A2-CONSULT")
    draft_id = draft["id"]

    # Unauthenticated & unauthorized roles denied
    anon_resp = APIClient().get(f"/api/v1/billing/invoices/{draft_id}/pdf/")
    assert anon_resp.status_code == 401
    assert rec_client.get(f"/api/v1/billing/invoices/{draft_id}/pdf/").status_code == 403
    assert doc_client.get(f"/api/v1/billing/invoices/{draft_id}/pdf/").status_code == 403
    assert cashier_client.post(
        f"/api/v1/billing/invoices/{draft_id}/finalize/",
        data=_pricing(bil_client, draft_id),
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-rbac-fin-{uuid.uuid4()}",
    ).status_code == 403
    assert auditor_client.post(
        f"/api/v1/billing/invoices/{draft_id}/cancel/",
        data={"cancel_reason": "Unauthorized"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=f"a2-rbac-can-{uuid.uuid4()}",
    ).status_code == 403

    # Authorized DRAFT PDF includes valid PDF header, hospital config, and stored amounts
    HospitalProfile.objects.filter(is_active=True).first()
    draft_pdf = bil_client.get(
        f"/api/v1/billing/invoices/{draft_id}/pdf/",
        HTTP_ACCEPT="application/pdf",
    )
    assert draft_pdf.status_code == 200
    assert draft_pdf["Content-Type"] == "application/pdf"
    assert draft_pdf.content.startswith(b"%PDF-")
    assert len(draft_pdf.content) > 1200
    draft_pdf_text = _extract_pdf_text(draft_pdf.content)
    assert draft["invoice_number"] in draft_pdf_text
    assert "DRAFT - NOT FINALIZED" in draft_pdf_text
    assert "A2-CONSULT" in draft_pdf_text
    assert "900.00" in draft_pdf_text
    assert "Lakshmi Kishore" in draft_pdf_text

    # The regional download must consume the hospital template through the real renderer.
    from apps.administration.presentation_models import DocumentPresentationVersion
    from apps.common.regional_pdf import render_regional_pdf
    invoice = Invoice.objects.get(id=draft_id)
    DocumentPresentationVersion.objects.create(
        hospital=invoice.hospital, kind="invoice", language="te", version=1,
        header="Synthetic invoice {document_number}", reason="Synthetic test",
        created_by=invoice.created_by,
    )
    with patch("apps.common.regional_pdf.render_regional_pdf", wraps=render_regional_pdf) as renderer:
        regional = bil_client.get(f"/api/v1/billing/invoices/{draft_id}/pdf/?language=te")
    assert regional.status_code == 200 and regional.content.startswith(b"%PDF-")
    assert renderer.call_args.kwargs["presentation"]["header"] == f"Synthetic invoice {invoice.invoice_number}"
    assert renderer.call_args.kwargs["presentation"]["language"] == "te"
    assert rec_client.get(f"/api/v1/billing/invoices/{draft_id}/pdf/?language=te").status_code == 403

    # Finalize then mutate current Tariff: finalized PDF stays authorized for R-10/R-11/R-15
    assert (
        bil_client.post(
            f"/api/v1/billing/invoices/{draft_id}/finalize/",
            data=_pricing(bil_client, draft_id),
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"a2-pdf-fin-{uuid.uuid4()}",
        ).status_code
        == 200
    )
    tariff.unit_price = Decimal("1200.00")
    tariff.save(update_fields=["unit_price", "updated_at"])
    release_tariffs(tariff.service)

    final_pdf_r11 = cashier_client.get(
        f"/api/v1/billing/invoices/{draft_id}/pdf/?download=1",
        HTTP_ACCEPT="application/pdf",
    )
    assert final_pdf_r11.status_code == 200
    assert final_pdf_r11["Content-Type"] == "application/pdf"
    assert "attachment" in final_pdf_r11["Content-Disposition"]
    assert final_pdf_r11.content.startswith(b"%PDF-")
    final_pdf_text = _extract_pdf_text(final_pdf_r11.content)
    assert draft["invoice_number"] in final_pdf_text
    assert "900.00" in final_pdf_text
    assert "1200.00" not in final_pdf_text
    assert "DRAFT - NOT FINALIZED" not in final_pdf_text

    final_pdf_r15 = auditor_client.get(
        f"/api/v1/billing/invoices/{draft_id}/pdf/",
        HTTP_ACCEPT="application/pdf",
    )
    assert final_pdf_r15.status_code == 200
    assert (
        AuditEvent.objects.filter(
            resource_id=uuid.UUID(draft_id), action="billing.invoice.pdf_viewed"
        ).count()
        == 4  # Includes the regional draft download above.
    )

    # Cancelled draft PDF also renders cleanly
    _, _, draft2 = _create_charge_and_draft(bil_client, service_code="A2-CONSULT")
    assert (
        bil_client.post(
            f"/api/v1/billing/invoices/{draft2['id']}/cancel/",
            data={"cancel_reason": "Cancelled draft PDF check"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"a2-pdf-can-{uuid.uuid4()}",
        ).status_code
        == 200
    )
    cancelled_pdf = bil_client.get(f"/api/v1/billing/invoices/{draft2['id']}/pdf/")
    assert cancelled_pdf.status_code == 200
    assert cancelled_pdf.content.startswith(b"%PDF-")
    cancelled_pdf_text = _extract_pdf_text(cancelled_pdf.content)
    assert "CANCELLED" in cancelled_pdf_text
    assert "Cancelled draft PDF check" in cancelled_pdf_text


class ConcurrentInvoiceFinalizationPGTests(TransactionTestCase):
    """Real PostgreSQL concurrency test preventing double invoice finalization."""

    def test_concurrent_finalize_with_distinct_keys_permits_only_one(self):
        from django.db import connections

        password = _seed_test_users()
        _seed_tariff_and_patient()
        bil_client = _login_client("demo.billing", password, "billing")
        _, _, draft = _create_charge_and_draft(bil_client)
        inv_id = draft["id"]

        revision = _pricing(bil_client, inv_id)
        barrier = threading.Barrier(2)
        statuses: list[int] = []
        lock = threading.Lock()

        def _worker():
            c = _login_client("demo.billing", password, "billing")
            try:
                barrier.wait(timeout=10)
                r = c.post(
                    f"/api/v1/billing/invoices/{inv_id}/finalize/",
                    data=revision,
                    format="json",
                    HTTP_IDEMPOTENCY_KEY=f"a2-conc-{uuid.uuid4()}",
                )
                with lock:
                    statuses.append(r.status_code)
            finally:
                connections.close_all()

        t1 = threading.Thread(target=_worker)
        t2 = threading.Thread(target=_worker)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        assert sorted(statuses) == [200, 409]
        inv = Invoice.objects.get(id=inv_id)
        assert inv.status == InvoiceStatus.FINAL
        assert (
            AuditEvent.objects.filter(
                resource_id=uuid.UUID(inv_id), action="billing.invoice.finalized"
            ).count()
            == 1
        )


@pytest.fixture(autouse=True)
def scoped_contracts(settings):
    settings.BILLING_POLICY = {}
    settings.BILLING_TAX_BINDINGS = {}
