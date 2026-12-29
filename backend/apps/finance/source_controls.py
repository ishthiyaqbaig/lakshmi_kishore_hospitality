"""Server-side evidence for source claims. These checks never grant posting rights."""
from collections import Counter
from uuid import UUID

from django.conf import settings
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.serializers import DateField, UUIDField

from apps.billing.models import Invoice

from .models import DebtorAccount, JournalEntry, ReceivableInvoice


def billing_terms(hospital, invoice_id):
    key = UUIDField().run_validation(invoice_id)
    records = getattr(settings, "FINANCE_BILLING_RECEIVABLES", {})
    hospital_records = records.get(str(hospital)) if isinstance(records,dict) else None
    source = hospital_records.get(str(key)) if isinstance(hospital_records,dict) else None
    if (not isinstance(source, dict) or source.get("approved") is not True
            or not isinstance(source.get("contract"), str) or not source["contract"].strip()):
        raise ValidationError("Approved hospital Billing-to-AR terms are required.")
    debtor = DebtorAccount.objects.select_for_update().filter(
        hospital_id=hospital, is_active=True, pk=UUIDField().run_validation(source.get("debtor_id"))
    ).first()
    invoice = Invoice.objects.select_for_update().filter(
        hospital_id=hospital, pk=key, status="final", finalized_at__isnull=False,
        net_amount__gt=0, balance_due=F("net_amount")
    ).first()
    due = DateField().run_validation(source.get("due_date"))
    if not debtor or not invoice:
        raise ValidationError("A final, wholly outstanding invoice and active hospital debtor are required.")
    day = timezone.localdate(invoice.finalized_at)
    if (due < day or str(invoice.net_amount) != source.get("amount")
            or invoice.currency != source.get("currency") or invoice.invoice_number != source.get("number")):
        raise ValidationError("Billing amount, currency, identity or due date differs from the contract.")
    return invoice, debtor, day, due, source["contract"]


def billing_draft(hospital, key):
    invoice, debtor, day, due, contract = billing_terms(hospital, key)
    label = f"Billing {invoice.invoice_number} · {contract}"
    if len(label)>300:
        raise ValidationError("Billing contract reference is too long.")
    return {"party_id": debtor.pk, "invoice_number": invoice.invoice_number,
            "invoice_date": day, "due_date": due, "amount": invoice.net_amount,
            "description": label, "currency": invoice.currency,
            "source_system":"FR-BIL", "source_reference":str(invoice.pk),
            "lines":[{"description":label,"quantity":1,"unit_price":invoice.net_amount}]}


def check_billing(row):
    data = billing_draft(row.hospital_id, row.source_reference)
    if (row.debtor_id != data["party_id"] or any(
        getattr(row, key) != data[key] for key in
        ("invoice_number","invoice_date","due_date","amount","description","currency","source_reference")
    )):
        raise ValidationError("The approved Billing handoff has changed.")
    if ReceivableInvoice.objects.filter(hospital_id=row.hospital_id,source_system="FR-BIL",
            source_reference=row.source_reference).exclude(pk=row.pk).exists():
        raise ValidationError("Duplicate Billing source.")


def supplier_ready(row):
    from apps.procurement.models import Supplier

    if not Supplier.objects.select_for_update().filter(
        pk=row.supplier_id,hospital_id=row.hospital_id,is_active=True
    ).exists():
        raise ValidationError("Supplier ownership or activity requires review.")
    if row.documents.exclude(status="safe").exists():
        raise ValidationError("Invoice evidence must pass scanning before approval or posting.")


def verify_settlement(entry, settlement, amounts):
    expected = Counter()
    for name, amount in amounts.items():
        if amount < 0:
            raise ValidationError("Negative settlement component.")
        if amount:
            expected[(name, amount, 0)] += 1
            expected[(name, 0, amount)] += 1
    lines = entry.lines.filter(account__hospital_id=settlement.hospital_id)
    actual = Counter(lines.values_list("description","debit","credit"))
    total = sum(amounts.values())
    if (not expected or entry.status!="posted" or entry.entry_date!=settlement.settlement_date
            or entry.total_debit!=total or entry.total_credit!=total or actual!=expected
            or entry.lines.count()!=sum(expected.values())
            or JournalEntry.objects.filter(reversal_of=entry).exists()):
        raise ValidationError("Existing settlement journal does not reconcile. Acknowledgement withheld.")


def source_issues(row, side):
    if side=="AR" and row.source_system=="FR-BIL":
        try:
            key = UUID(row.source_reference)
        except ValueError:
            return ["Invalid Billing reference"]
        if not Invoice.objects.filter(pk=key,hospital_id=row.hospital_id,
            invoice_number=row.invoice_number,currency=row.currency,net_amount=row.amount,
            status__in=["final","part_paid","paid"]).exists():
            return ["Missing, cancelled or changed Billing invoice"]
    if side=="AP":
        from .services import scoped_ap_handoffs

        issues = []
        if row.supplier.hospital_id != row.hospital_id or not row.supplier.is_active:
            issues.append("Review supplier ownership or status")
        if row.documents.exclude(status="safe").exists():
            issues.append("Uncleared invoice evidence")
        if row.source_system=="FR-PRO":
            try:
                key = UUID(row.source_reference)
            except ValueError:
                return issues+["Invalid Procurement reference"]
            expected = "posted" if row.journal_entry_id else "pending_finance_integration"
            handoffs = scoped_ap_handoffs(row.hospital_id).filter(
                pk=key, supplier_id=row.supplier_id,status=expected,
                supplier_invoice__invoice_number=row.invoice_number,
                supplier_invoice__invoice_date=row.invoice_date,
                supplier_invoice__match_status="exact_match",
                gross_invoice_amount=F("supplier_invoice__submitted_amount"),
                net_payable_amount=row.amount,
            ).filter(net_payable_amount=F("gross_invoice_amount")-F("return_credit_amount"))
            if row.journal_entry_id:
                handoffs=handoffs.filter(supplier_invoice__ap_handoff_status="posted")
            if not handoffs.exists():
                issues.append("Procurement amount, identity or acknowledgement mismatch")
        return issues
    return []
