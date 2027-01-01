"""Server-side evidence for source claims. These checks never grant posting rights."""
from collections import Counter
from uuid import UUID

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.serializers import DateField, UUIDField

from apps.billing.models import Invoice

from .configuration import binding as released_values
from .models import DebtorAccount, JournalEntry, ReceivableInvoice


def billing_terms(hospital, invoice_id):
    key = UUIDField().run_validation(invoice_id)
    hospital_records = released_values(hospital, "billing")
    source = hospital_records.get(str(key)) if isinstance(hospital_records,dict) else None
    if (not isinstance(source, dict) or source.get("approved") is not True
            or not isinstance(source.get("contract"), str) or not source["contract"].strip()):
        raise ValidationError("Approved hospital Billing-to-AR terms are required.")
    debtor = DebtorAccount.objects.select_for_update().filter(
        hospital_id=hospital, is_active=True, pk=UUIDField().run_validation(source.get("debtor_id"))
    ).first()
    invoice = Invoice.objects.select_for_update().filter(
        hospital_id=hospital, pk=key, status__in=["final", "part_paid", "paid"], finalized_at__isnull=False,
        net_amount__gt=0
    ).first()
    due = DateField().run_validation(source.get("due_date"))
    if not debtor or not invoice:
        raise ValidationError("A finalized positive invoice and active hospital debtor are required.")
    from apps.insurance.contracts import remaining_invoice_balance

    if invoice.balance_due != remaining_invoice_balance(invoice=invoice):
        raise ValidationError("Reconcile the patient and payer balance before import.")
    if invoice.balance_due != invoice.net_amount and source.get("gross_with_separate_settlements") is not True:
        raise ValidationError("Gross AR with separate settlement reconciliation requires explicit terms.")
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


def acknowledge_billing_import(row):
    """Record AR intake only, inside the authorized Finance import transaction."""
    import hashlib
    import json
    import uuid

    from apps.billing.services import _persist_finance_invoice_outbox
    from apps.integration.models import IntegrationInbox, IntegrationOutbox

    invoice = Invoice.objects.select_for_update().get(
        hospital_id=row.hospital_id, pk=row.source_reference,
    )
    events = IntegrationOutbox.objects.select_for_update().filter(
        aggregate_type="billing_invoice", aggregate_id=invoice.pk,
        event_type="billing.invoice.finalized.v1",
    )
    event = events.first()
    if not event and not invoice.pricing_snapshot:
        return  # Legacy invoices have no source event.
    expected = uuid.uuid5(uuid.NAMESPACE_URL,
                          f"nextcare:billing.invoice.finalized.v1:{invoice.hospital_id}:{invoice.pk}:1")
    if (not event or event.event_id != expected or events.count() != 1
            or event.schema_version != 1 or event.status == "processing"
            or event.last_error_code == "CANCELLED_BEFORE_DELIVERY"):
        raise ValidationError("Reconcile the finalized Billing event before importing.")
    if not invoice.pricing_snapshot:
        raise ValidationError("Historical event requires a verified pricing snapshot.")
    items = list(invoice.items.filter(is_active=True).select_related("charge_request").order_by("line_number", "id"))
    if not items or set(invoice.pricing_snapshot.get("lines", {})) != {str(i.pk) for i in items}:
        raise ValidationError("Invoice snapshots no longer match.")
    _persist_finance_invoice_outbox(invoice=invoice, items=items, correlation_id=event.correlation_id)
    digest = hashlib.sha256(json.dumps(event.payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    receipt = {"hospital_id": str(row.hospital_id), "invoice_id": str(invoice.pk),
               "receivable_id": str(row.pk)}
    now = timezone.now()
    ack, created = IntegrationInbox.objects.get_or_create(
        consumer_name="finance.billing.receivable.v1", event_id=event.event_id,
        defaults={"event_type": event.event_type, "idempotency_key": str(event.event_id),
                  "payload_sha256": digest, "payload": receipt, "correlation_id": event.correlation_id,
                  "status": "processed", "last_attempt_at": now, "processed_at": now},
    )
    if not created and (ack.payload_sha256 != digest or ack.payload != receipt or ack.status != "processed"):
        raise ValidationError("Conflicting Finance acknowledgement.")
    if event.status != "published":
        event.status = "published"
        event.published_at = now
        event.attempt_count += 1
        event.last_error_code = ""
        event.save(update_fields=["status", "published_at", "attempt_count", "last_error_code"])


@transaction.atomic
def create_receivable(hid, data, actor, request):
    from decimal import ROUND_HALF_UP, Decimal

    from apps.common.audit import record_audit_event

    from .models import SubledgerInvoiceLine, SubledgerStatus

    debtor = DebtorAccount.objects.filter(
        id=data["party_id"], hospital_id=hid, is_active=True
    ).first()
    if debtor is None:
        raise ValidationError(
            {"party_id": "Active hospital debtor is required."}
        )
    if ReceivableInvoice.objects.filter(
        hospital_id=hid, invoice_number=data["invoice_number"]
    ).exists():
        raise ValidationError(
            {
                "invoice_number": "Invoice number already exists in this hospital."
            }
        )
    obj = ReceivableInvoice.objects.create(
        hospital_id=hid,
        debtor=debtor,
        currency=data.get("currency", ReceivableInvoice._meta.get_field("currency").get_default()),
        invoice_number=data["invoice_number"],
        invoice_date=data["invoice_date"],
        due_date=data["due_date"],
        description=data["description"],
        amount=data["amount"],
        source_system=data.get("source_system", "manual_demo"),
        source_reference=data.get("source_reference", ""),
        status=SubledgerStatus.DRAFT,
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    for line_number, line in enumerate(data["lines"], start=1):
        line_total = (line["quantity"] * line["unit_price"]).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        SubledgerInvoiceLine.objects.create(
            receivable_invoice=obj,
            line_number=line_number,
            description=line["description"],
            quantity=line["quantity"],
            unit_price=line["unit_price"],
            line_total=line_total,
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.receivable.created",
        module_code="FR-FIN",
        resource_type="ReceivableInvoice",
        resource_id=obj.id,
        after_snapshot={
            "invoice_number": obj.invoice_number,
            "amount": str(obj.amount),
            "source_system": obj.source_system,
        },
    )
    return obj


@transaction.atomic
def import_final_invoice(hospital, key, actor, request=None):
    from apps.administration.models import HospitalProfile

    HospitalProfile.objects.select_for_update().get(pk=hospital)
    data = billing_draft(hospital, key)
    existing = ReceivableInvoice.objects.select_for_update().filter(
        hospital_id=hospital, source_system="FR-BIL", source_reference=data["source_reference"]
    ).first()
    if existing:
        if existing.status == "cancelled":
            raise ValidationError("Cancelled receivable requires a reviewed correction.")
        check_billing(existing)
    row = existing or create_receivable(hospital, data, actor, request)
    acknowledge_billing_import(row)
    return row, existing is None
