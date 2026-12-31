"""Synthetic cross-module receipts. Never load a deployed database."""
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.billing.models import Invoice
from apps.integration.models import IntegrationInbox, IntegrationOutbox
from apps.payments.counters import emit
from apps.payments.models import CounterSession, Payment

from .billing_intake import CONSUMER, PAY, digest, journal_plan, recognized_amount
from .models import (
    DebtorAccount,
    FinanceAccount,
    JournalEntry,
    ReceivableInvoice,
    SubledgerAllocation,
)
from .services import create_finance_voucher, create_journal_entry
from .tests import (
    _approve_and_post_entry,
    _approve_and_post_voucher,
    _posted_invoice_test_journal,
    _synthetic_posting_mapping,
)
from .tests import (
    finance_api_client as finance_api_client,
)
from .tests import (
    ledger as ledger,
)


def mixed_receipts(ledger, settings):
    h = ledger.hospital
    prefix = uuid4().hex[:8]
    day = date(2026, 8, 10)
    customer = uuid4()
    control = ledger.cash
    bank = FinanceAccount.objects.create(hospital=h, code="FIX-BANK", name="Fixture bank", account_type="asset")
    for system, component, debit, credit in [
        ("FR-FIN", "ar_invoice", control, ledger.revenue), ("FR-PAY", "receipt", bank, control)
    ]:
        _synthetic_posting_mapping(hospital=h, source_system=system, component=component,
                                   debit_account=debit, credit_account=credit)
    bill = Invoice.objects.create(hospital=h, patient_id=customer, invoice_number=f"FIX-MIX-{prefix}",
        gross_amount=100, net_amount=100, balance_due=30, status="part_paid",
        finalized_at=timezone.now(), finalized_by=ledger.actor, created_by=ledger.actor)
    debtor = DebtorAccount.objects.create(hospital=h, code="FIX", name="Fixture")
    ar = ReceivableInvoice.objects.create(hospital=h, debtor=debtor, invoice_number=bill.invoice_number,
        source_system="FR-BIL", source_reference=str(bill.pk), invoice_date=day, due_date=day,
        amount=Decimal("100.00"), status="posted", created_by_id=ledger.actor.pk,
        journal_entry=_posted_invoice_test_journal(ledger, entry_number="FIX-AR", amount=100))
    session = CounterSession.objects.create(hospital=h, cashier=ledger.actor, counter="FIX", currency="INR", opening=0)
    for index, amount, before in [(1, "40.00", 100), (2, "30.00", 60)]:
        payment = Payment.objects.create(counter_session=session, invoice=bill, patient_id=customer,
            payment_number=f"{prefix}-P{index}", receipt_number=f"{prefix}-R{index}", payment_method="cash",
            amount=Decimal(amount), invoice_net_amount_snapshot=100, invoice_balance_before=before,
            invoice_balance_after=before-Decimal(amount), recorded_by=ledger.actor, paid_at=timezone.now())
        emit(bill, payment)
        event = IntegrationOutbox.objects.get(aggregate_id=payment.pk, event_type=PAY)
        IntegrationInbox.objects.create(consumer_name=CONSUMER, event_id=event.event_id,
            event_type=PAY, correlation_id=event.event_id, payload_sha256=digest(event),
            idempotency_key=str(event.event_id), payload=event.payload, status="processed", processed_at=timezone.now())
        if index == 1:
            settings.FINANCE_BILLING_JOURNALS = {str(h.pk): {str(event.event_id): {
                "date": day.isoformat(), "digest": digest(event), "kind": "payment", "currency": "INR",
                "components": {"receipt": amount}, "approved": True, "approval_reference": "test"}}}
            plan = journal_plan(h.pk, event.event_id)
            journal = create_journal_entry(hospital_id=h.pk, actor=ledger.actor, request=None,
                data={**plan, "entry_number": "FIX-PAY", "period_id": ledger.period.pk})
            _approve_and_post_entry(ledger, journal)
    def voucher(index, amount):
        return create_finance_voucher(hospital_id=h.pk, actor=ledger.actor, request=None, data={
            "voucher_number": f"FIX-V{index}", "reference_number": f"{prefix}-R{index}", "voucher_type": "receipt",
            "voucher_date": day, "period_id": ledger.period.pk, "counterparty": "test",
            "payment_mode": "cash", "purpose": "Fixture", "amount": Decimal(amount),
            "debit_account_id": bank.pk, "credit_account_id": control.pk})
    receipt = _approve_and_post_voucher(ledger, voucher(2, "30.00"))
    return bill, ar, receipt, voucher


@pytest.mark.django_db
def test_mixed_recognition_and_reversal(ledger, settings, finance_api_client):  # noqa: F811
    from django.db import transaction

    bill, ar, receipt, voucher = mixed_receipts(ledger, settings)
    assert recognized_amount(ar) == 60
    with pytest.raises(ValidationError, match="another Finance posting"), transaction.atomic():
        _approve_and_post_voucher(ledger, voucher(1, "40.00"))
    count = JournalEntry.objects.count()
    payload = {"invoice_id": str(ar.pk), "voucher_id": str(receipt.pk), "amount": "30.00",
               "idempotency_key": str(uuid4())}
    url = "/api/v1/finance/subledger/ar/allocate/"
    response = finance_api_client.post(url, payload, format="json")
    assert response.status_code == 201, response.data
    assert Decimal(response.data["data"]["outstanding"]) == bill.balance_due
    assert finance_api_client.post(url, payload, format="json").status_code == 200
    allocation = SubledgerAllocation.objects.get(receivable_invoice=ar)
    result = finance_api_client.post("/api/v1/finance/subledger/allocations/reverse/",
        {"allocation_id": str(allocation.pk), "reason": "Synthetic reversal"}, format="json")
    assert result.status_code == 200, result.data
    allocation.refresh_from_db()
    assert allocation.reversed_at and recognized_amount(ar) == 60
    assert finance_api_client.post(url, payload, format="json").status_code == 400
    assert JournalEntry.objects.count() == count
