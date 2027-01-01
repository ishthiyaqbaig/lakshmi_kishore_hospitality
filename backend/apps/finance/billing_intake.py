"""Manual receipt of Billing changes. No journal or receivable mutation."""
import hashlib
import json
import uuid
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.billing.models import BillingReview, Invoice
from apps.common.audit import record_audit_event
from apps.integration.models import IntegrationInbox, IntegrationOutbox
from apps.payments.advances import COLLECT, PAYOUT, cash_event
from apps.payments.counters import PAY, REFUND, REVERSAL, reversal_payload
from apps.payments.counters import payload as payment_payload
from apps.payments.models import InvoiceBalanceEntry, Payment, Refund

from .configuration import binding as released_values

CONSUMER = "finance.billing.changes.v1"
BALANCE = "billing.balance.approved.v1"
CANCEL = "billing.invoice.cancelled.v1"


def events(hospital):
    return IntegrationOutbox.objects.filter(
        payload__hospital_id=str(hospital), event_type__in=[BALANCE, CANCEL, PAY, REFUND, REVERSAL, COLLECT, PAYOUT],
        schema_version=1,
    )


def digest(event):
    return hashlib.sha256(json.dumps(event.payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def lock_payment_reversal(invoice, payment):
    """Serialize against recognition. Only Finance can offset an existing GL entry."""
    from .models import FinanceVoucher, JournalEntry

    hospital = invoice.hospital_id
    expected = payment_payload(invoice, payment)
    event = events(hospital).select_for_update().filter(
        event_type=PAY, event_id=expected["event_id"], aggregate_id=payment.pk,
    ).first()
    if not event or event.payload != expected:
        raise ValidationError("Reconcile the original receipt with Finance before reversal.")
    journals = JournalEntry.objects.filter(
        hospital_id=hospital, source_system="FR-FIN-BILLING", source_reference=str(event.event_id),
    ).exclude(status="rejected").exclude(reversal_entry__status="posted")
    vouchers = FinanceVoucher.objects.filter(
        hospital_id=hospital, reference_number=payment.receipt_number, voucher_type="receipt",
    ).exclude(status__in=["rejected", "cancelled"]).exclude(journal_entry__reversal_entry__status="posted")
    if journals.exists() or vouchers.exists():
        raise ValidationError("Resolve the linked Finance journal or receipt voucher before reversal.")


def queue(hospital, request):
    mode = serializers.ChoiceField(choices=["pending", "processed", "rejected"]).run_validation(
        request.query_params.get("receipt_state", "pending"))
    receipts = IntegrationInbox.objects.filter(consumer_name=CONSUMER, payload__hospital_id=str(hospital))
    received = receipts.filter(status="processed")
    if mode == "pending":
        rows = events(hospital).exclude(event_id__in=received.values("event_id")).order_by("occurred_at", "pk")
    else:
        rows = events(hospital).filter(event_id__in=receipts.filter(status=mode).values("event_id")).order_by(
            "-occurred_at", "-pk")
    offset = serializers.IntegerField(min_value=0, max_value=10000000).run_validation(
        request.query_params.get("offset", 0))
    result = []
    for event in rows[offset:offset + 25]:
        data = event.payload
        previous = receipts.filter(event_id=event.event_id).first()
        changed = bool(previous and previous.payload_sha256 != digest(event))
        result.append({"event": str(event.event_id), "digest": digest(event),
                       "kind": data.get("kind") or event.event_type,
                       "receipt_state": previous.status if previous else "pending",
                       "processed_at": previous.processed_at if previous else None,
                       "attempts": event.attempt_count, "changed": changed,
                       "delivery": event.status, "reason": previous.payload.get("reason") if previous else None, "invoice": data.get("invoice_id"),
                       "reference": data.get("reference", data.get("review_id")),
                       "amount": data.get("amount"), "currency": data.get("currency"),
                       "failure": previous.failure_reason if previous else ""})
    record_audit_event(request=request, actor_user=request.user, action="finance.billing.changes_viewed",
                       module_code="FR-FIN", resource_type="HospitalProfile", resource_id=hospital,
                       after_snapshot={"count": len(result), "receipt_state": mode})
    return result


class Receipt(serializers.Serializer):
    event = serializers.UUIDField()
    digest = serializers.RegexField("^[0-9a-f]{64}$")
    decision = serializers.ChoiceField(choices=["processed", "rejected"])
    reason = serializers.CharField(max_length=300)


@transaction.atomic
def decide(hospital, request):
    form = Receipt(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    event = get_object_or_404(events(hospital).select_for_update(), event_id=data["event"])
    payload = event.payload
    fingerprint = digest(event)
    if fingerprint != data["digest"]:
        raise ValidationError("The event changed. Reload the queue.")
    invoice = get_object_or_404(Invoice, hospital_id=hospital,
                                pk=serializers.UUIDField().run_validation(payload.get("invoice_id")))
    receipt, created = IntegrationInbox.objects.get_or_create(
        consumer_name=CONSUMER, event_id=event.event_id,
        defaults={"event_type": event.event_type, "payload_sha256": fingerprint,
                  "idempotency_key": str(event.event_id), "correlation_id": event.correlation_id},
    )
    if receipt.payload_sha256 != fingerprint:
        raise ValidationError("Receipt conflicts with the original event.")
    evidence = {"hospital_id": str(hospital), "invoice_id": str(invoice.pk),
                "reviewer": str(request.user.pk), "reason": data["reason"]}
    if not created:
        if receipt.status == data["decision"] and receipt.payload == evidence:
            return {"status": receipt.status}
        if receipt.status != "rejected":
            raise ValidationError("Receipt already recorded.")
        receipt.attempt_count += 1
    if data["decision"] == "processed":
        valid = (payload.get("event_id") == payload.get("idempotency_key") == str(event.event_id)
                 and payload.get("event_type") == event.event_type and payload.get("schema_version") == 1)
        if event.event_type in (COLLECT, PAYOUT):
            from apps.payments.models import AdvanceCashMovement

            cash = get_object_or_404(AdvanceCashMovement, session__hospital_id=hospital, invoice=invoice, pk=event.aggregate_id)
            if request.user.pk in (cash.session.cashier_id, getattr(cash.refund, "reviewer_id", None),
                                   getattr(cash.refund, "maker_id", None)):
                raise PermissionDenied("Independent Finance receipt required.")
            valid = (valid and event.aggregate_type == "advance_cash" and cash_event(cash) == payload
                     and cash.session.currency == invoice.currency)
            if cash.refund_id:
                original = get_object_or_404(AdvanceCashMovement, session__hospital_id=hospital,
                    invoice__patient_id=invoice.patient_id, pk=payload["receipt"].split("-", 1)[1], refund=None)
                valid = valid and cash.refund.decision == "approved" and IntegrationInbox.objects.filter(
                    consumer_name=CONSUMER, event_id=cash_event(original)["event_id"], status="processed",
                    payload__hospital_id=str(hospital)).exists()
        elif event.event_type == REVERSAL:
            payment = get_object_or_404(Payment, pk=event.aggregate_id, invoice=invoice,
                                        counter_session__hospital_id=hospital, status="reversed")
            from apps.audit.models import AuditEvent

            actor = serializers.UUIDField().run_validation(payload.get("reversed_by"))
            valid = valid and AuditEvent.objects.filter(
                action="payment.reversed", resource_type="Payment", resource_id=payment.pk,
                module_code="FR-PAY", outcome="success", actor_user_id=actor,
            ).exists()
            if request.user.pk in (actor, payment.recorded_by_id):
                raise PermissionDenied("Independent Finance acknowledgement required.")
            lock_payment_reversal(invoice, payment)
            valid = (valid and actor != payment.recorded_by_id and event.aggregate_type == "payment_reversal"
                     and payload == reversal_payload(invoice, payment, actor))
        elif event.event_type in (PAY, REFUND):
            model = Payment if event.event_type == PAY else Refund
            row = get_object_or_404(model, invoice=invoice, pk=event.aggregate_id, counter_session__hospital_id=hospital)
            if request.user.pk in (row.counter_session.cashier_id, getattr(row, "approved_by_id", None),
                                   getattr(row, "requested_by_id", None)):
                raise PermissionDenied("Independent Finance receipt required.")
            valid = (valid and payment_payload(invoice, row) == payload and event.aggregate_type == payload["kind"]
                     and row.currency == invoice.currency and row.patient_id == invoice.patient_id
                     and row.counter_session.currency == invoice.currency)
            if model is Payment:
                valid = valid and row.status in ("completed", "refunded") and row.recorded_by_id == row.counter_session.cashier_id
            if model is Refund:
                valid = (valid and row.completed_at and row.payment.invoice_id == invoice.pk
                         and row.refund_method == row.payment.payment_method and row.status == "completed"
                         and row.completed_by_id == row.counter_session.cashier_id)
                if row.payment.counter_session_id and not IntegrationInbox.objects.filter(
                    consumer_name=CONSUMER, event_id=payload["original_event"], status="processed",
                    payload__hospital_id=str(hospital),
                ).exists():
                    raise ValidationError("Receive the original payment first.")
        elif event.event_type == BALANCE:
            row = get_object_or_404(InvoiceBalanceEntry, hospital_id=hospital, invoice=invoice,
                                    pk=event.aggregate_id, decision="approved")
            if request.user.pk in (row.maker_id, row.reviewer_id):
                raise PermissionDenied("Independent Finance receipt required.")
            from apps.billing.entries import event_id

            valid = (valid and event.aggregate_type == "billing_balance_entry"
                     and event.event_id == event_id(row.pk)
                     and payload.get("entry_id") == str(row.pk)
                     and payload.get("reference") == row.reference
                     and payload.get("currency") == invoice.currency
                     and payload.get("amount") == str(row.amount) and payload.get("kind") == row.kind
                     and payload.get("maker") == str(row.maker_id)
                     and payload.get("reviewer") == str(row.reviewer_id)
                     and payload.get("receipt") == (row.receipt or None)
                     and payload.get("reversal_of_event_id") == (
                         str(event_id(row.original_id)) if row.original_id else None))
            if row.original_id and not IntegrationInbox.objects.filter(
                consumer_name=CONSUMER, event_id=event_id(row.original_id), status="processed",
                payload__hospital_id=str(hospital),
            ).exists():
                raise ValidationError("Receive the original entry first.")
            delta = row.amount if row.kind == "debit" else -row.amount
            if row.original_id:
                delta = -row.amount if row.original.kind == "debit" else row.amount
            try:
                valid = valid and Decimal(payload["balance_after"]) - Decimal(payload["balance_before"]) == delta
            except (InvalidOperation, KeyError, TypeError):
                valid = False
        else:
            review = get_object_or_404(BillingReview, invoice=invoice, hospital_id=hospital,
                                        kind="cancel", decision="approved")
            if request.user.pk in (review.maker_id, review.reviewer_id):
                raise PermissionDenied("Independent Finance receipt required.")
            valid = (valid and invoice.status == "cancelled" and event.aggregate_id == invoice.pk
                     and event.event_id == uuid.uuid5(uuid.NAMESPACE_URL, f"{CANCEL}:{invoice.pk}")
                     and payload.get("review_id") == str(review.pk)
                     and ((payload.get("original_delivered") is True and IntegrationOutbox.objects.filter(
                         event_id=payload.get("reversal_of_event_id"), aggregate_id=invoice.pk, status="published",
                         event_type="billing.invoice.finalized.v1", payload__hospital_id=str(hospital)).exists()
                         and invoice_ar_reversed(hospital, invoice)) or (payload.get("original_delivered") is False
                     and IntegrationOutbox.objects.filter(
                         event_id=serializers.UUIDField().run_validation(payload.get("reversal_of_event_id")),
                         aggregate_id=invoice.pk, event_type="billing.invoice.finalized.v1",
                         payload__hospital_id=str(hospital), status="dead",
                         last_error_code="CANCELLED_BEFORE_DELIVERY",
                     ).exists())))
        if not valid:
            raise ValidationError("Source mismatch. Reject the event for reconciliation.")
    now = timezone.now()
    receipt.status = data["decision"]
    receipt.payload = evidence
    receipt.last_attempt_at = now
    receipt.processed_at = now if receipt.status == "processed" else None
    receipt.reason_code = "" if receipt.processed_at else "FINANCE_REVIEW_REQUIRED"
    receipt.failure_reason = "" if receipt.processed_at else data["reason"]
    receipt.save()
    event.status = "published" if receipt.processed_at else "dead"
    event.published_at = receipt.processed_at
    event.last_error_code = receipt.reason_code
    event.attempt_count += 1
    event.save(update_fields=["status", "published_at", "last_error_code", "attempt_count"])
    record_audit_event(request=request, actor_user=request.user,
                       action="finance.billing.change_" + receipt.status, module_code="FR-FIN",
                       resource_type="IntegrationInbox", resource_id=receipt.pk,
                       after_snapshot={**evidence, "event": str(event.event_id), "digest": fingerprint})
    return {"status": receipt.status}


def journal_sync(ar, journal, actor, request, *, reversal=False):
    from apps.finance.models import SubledgerAllocation

    source = journal.reversal_of if reversal else journal
    invoice = get_object_or_404(Invoice.objects.select_for_update(), hospital_id=ar.hospital_id,
                                pk=ar.source_reference)
    if (source.hospital_id != ar.hospital_id or ar.journal_entry_id != source.pk
            or source.source_system != "FR-FIN-SUBLEDGER" or source.source_reference != str(ar.pk)
            or invoice.invoice_number != ar.invoice_number or invoice.currency != ar.currency
            or source.status != "posted" or journal.status != "posted"
            or not invoice.net_amount == ar.amount == journal.total_debit == journal.total_credit
            or source.total_debit != ar.amount or source.total_credit != ar.amount):
        raise ValidationError("Billing, receivable and journal amounts or references disagree.")
    if reversal:
        if SubledgerAllocation.objects.filter(receivable_invoice=ar, reversed_at__isnull=True).exists():
            raise ValidationError("Reverse active receivable allocations first.")
        ar.status = "cancelled"
        ar.updated_by_id = actor.pk
        ar.save(update_fields=["status", "updated_by_id", "updated_at"])
    kind = "reversed" if reversal else "posted"
    identity = uuid.uuid5(uuid.NAMESPACE_URL, f"billing.gl.{kind}.v1:{journal.pk}")
    payload = {"hospital_id": str(ar.hospital_id), "invoice_id": str(invoice.pk),
               "receivable_id": str(ar.pk), "journal_id": str(journal.pk),
               "original_journal_id": str(source.pk), "amount": str(ar.amount),
               "currency": ar.currency, "state": kind}
    now = timezone.now()
    ack, created = IntegrationInbox.objects.get_or_create(
        consumer_name="billing.finance.journal.v1", event_id=identity,
        defaults={"event_type": f"finance.billing.{kind}.v1", "payload": payload,
                  "status": "processed", "idempotency_key": str(identity),
                  "processed_at": now, "last_attempt_at": now},
    )
    if ack.payload != payload:
        raise ValidationError("Conflicting journal acknowledgement.")
    if created:
        record_audit_event(request=request, actor_user=actor, action="billing.journal." + kind,
                           module_code="FR-FIN", resource_type="ReceivableInvoice",
                           resource_id=ar.pk, after_snapshot=payload)


def journal_plan(hospital, key):
    from .models import JournalEntry

    event = get_object_or_404(events(hospital).select_for_update(), event_id=key)
    receipt = get_object_or_404(IntegrationInbox, event_id=key, consumer_name=CONSUMER,
                                status="processed", payload__hospital_id=str(hospital))
    terms = released_values(hospital, "billing_journals").get(str(key))
    data = event.payload
    if (event.event_type not in (PAY, REFUND, BALANCE, COLLECT, PAYOUT) or receipt.payload_sha256 != digest(event)
            or not isinstance(terms, dict) or terms.get("approved") is not True
            or not terms.get("approval_reference") or terms.get("digest") != digest(event)
            or terms.get("currency") != data["currency"] or terms.get("kind") != data["kind"]):
        raise ValidationError("An acknowledged event and matching approved Finance terms are required.")
    from .reconcile_accounts import live_change
    if not live_change(event, hospital) or events(hospital).filter(event_type=event.event_type,
            aggregate_id=event.aggregate_id).exclude(pk=event.pk).exists():
        raise ValidationError("Resolve duplicate or changed source records before journal recognition.")
    if event.event_type == PAY:
        from .models import FinanceVoucher, FinanceVoucherType

        if FinanceVoucher.objects.filter(hospital_id=hospital, reference_number=data["receipt"],
                voucher_type=FinanceVoucherType.RECEIPT, journal_entry__isnull=False).exists():
            raise ValidationError("Existing payment voucher must be reconciled through AR.")
    if event.event_type == BALANCE and data["kind"] != "reversal" and InvoiceBalanceEntry.objects.filter(
            hospital_id=hospital, original_id=event.aggregate_id, decision="approved").exists():
        raise ValidationError("The source adjustment has already been reversed.")
    if event.event_type not in (COLLECT, PAYOUT) and not Invoice.objects.filter(
            hospital_id=hospital, pk=data["invoice_id"], status__in=["final", "paid", "part_paid"]).exists():
        raise ValidationError("Cancelled or unfinalized invoice cannot generate a posting.")
    day = serializers.DateField().run_validation(terms.get("date"))
    original = data.get("original_event") or data.get("reversal_of_event_id")
    if original:
        journal = JournalEntry.objects.select_for_update().filter(hospital_id=hospital,
            source_system="FR-FIN-BILLING", source_reference=original, status="posted").first()
        if data["kind"] == "refund":
            from .models import SubledgerAllocation

            payment_event = get_object_or_404(events(hospital), event_id=original, event_type=PAY,
                payload__invoice_id=data["invoice_id"], payload__payment_id=data["payment_id"])
            refund = get_object_or_404(Refund, pk=event.aggregate_id, status="completed",
                                        invoice__hospital_id=hospital, payment_id=payment_event.aggregate_id)
            refunded = sum(Refund.objects.filter(payment_id=refund.payment_id,
                status="completed").values_list("amount", flat=True), Decimal("0"))
            if refunded > Decimal(payment_event.payload["amount"]):
                raise ValidationError("Refund total exceeds the original payment.")
            voucher = SubledgerAllocation.objects.select_for_update().filter(hospital_id=hospital,
                voucher__reference_number=payment_event.payload["receipt"], voucher__hospital_id=hospital,
                voucher__journal_entry__status="posted", receivable_invoice__source_reference=data["invoice_id"]
            ).order_by("reversed_at", "pk").first()
            if voucher and SubledgerAllocation.objects.filter(voucher=voucher.voucher, reversed_at=None).exists():
                raise ValidationError("Reverse previous receipt allocations first.")
            if voucher:
                if not voucher.reversed_at:
                    raise ValidationError("Reverse the original full receipt allocation before refund posting.")
                journal = voucher.voucher.journal_entry
        if not journal:
            raise ValidationError("Original posted payment journal required.")
        if data["kind"] == "reversal":
            raise ValidationError("Use the linked Finance reversal workflow for the original journal.")
        if hasattr(journal, "reversal_entry"):
            raise ValidationError("Original payment journal has a reversal.")
    return component_plan(hospital, key, data, terms, day, lock=True)


def component_plan(hospital, key, data, terms, day, *, lock=False):
    from .models import FinancePostingMapping
    from .policy_bindings import mapping_authorized

    components = terms.get("components")
    if not isinstance(components, dict) or not components:
        raise ValidationError("Approved posting components required.")
    lines = []
    total = Decimal("0.00")
    for component, raw in sorted(components.items()):
        amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01")).run_validation(raw)
        mappings = FinancePostingMapping.objects.select_related("debit_account", "credit_account")
        if lock:
            mappings = mappings.select_for_update(of=("self",))
        candidates = list(mappings.filter(
            hospital_id=hospital, source_system=data["source_system"], component=component, is_active=True)[:2])
        mapping = candidates[0] if len(candidates) == 1 else None
        if not mapping or not mapping_authorized(mapping, day) or mapping.debit_account_id == mapping.credit_account_id:
            raise ValidationError("Active, authorized Finance account pair required.")
        total += amount
        lines.extend([{"account_id": mapping.debit_account_id, "debit": amount, "credit": Decimal("0.00"), "description": component},
                      {"account_id": mapping.credit_account_id, "credit": amount, "debit": Decimal("0.00"), "description": component}])
    if total != Decimal(data["amount"]):
        raise ValidationError("Posting components must reconcile to the source.")
    return {"lines": lines, "entry_date": day, "source_system": "FR-FIN-BILLING",
            "source_reference": str(key), "description": f'{data["kind"]} {data["reference"]} / {terms["approval_reference"]}'}


@transaction.atomic
def prepare_journal(hospital, request):
    from .models import JournalEntry
    from .services import create_journal_entry

    key = serializers.UUIDField().run_validation(request.data.get("billing_event"))
    plan = journal_plan(hospital, key)
    prior = JournalEntry.objects.filter(hospital_id=hospital, source_system=plan["source_system"],
                                         source_reference=str(key)).first()
    if prior:
        return prior
    plan["entry_number"] = serializers.CharField(max_length=80).run_validation(request.data.get("entry_number"))
    plan["period_id"] = serializers.UUIDField().run_validation(request.data.get("period_id"))
    return create_journal_entry(hospital_id=hospital, actor=request.user, request=request, data=plan)


def validate_journal(entry):
    from collections import Counter

    plan = journal_plan(entry.hospital_id, entry.source_reference)
    expected = Counter((line["account_id"], line["debit"], line["credit"], line["description"]) for line in plan["lines"])
    actual = Counter(entry.lines.values_list("account_id", "debit", "credit", "description"))
    if expected != actual or entry.entry_date != plan["entry_date"] or entry.description != plan["description"]:
        raise ValidationError("Journal differs from the current Finance release.")


def invoice_ar_reversed(hospital, invoice):
    from .models import ReceivableInvoice

    return ReceivableInvoice.objects.filter(hospital_id=hospital, source_reference=str(invoice.pk),
        source_system="FR-BIL", status="cancelled", journal_entry__reversal_entry__status="posted",
        journal_entry__reversal_entry__hospital_id=hospital).exists()


def payment_voucher_link(voucher, invoice=None, amount=None):
    """Match an existing receipt by canonical payment number, never by date or amount alone."""
    from .models import FinanceVoucher, FinanceVoucherType, JournalEntry

    if voucher.voucher_type != FinanceVoucherType.RECEIPT or not voucher.reference_number:
        return None
    hospital = voucher.hospital_id
    matches = list(events(hospital).select_for_update().filter(event_type=PAY,
        payload__receipt=voucher.reference_number)[:2])
    if not matches:
        if Payment.objects.filter(invoice__hospital_id=hospital, receipt_number=voucher.reference_number).exists():
            raise ValidationError("Payment exists without a Finance source event. Reconcile before posting.")
        return None
    if len(matches) != 1:
        raise ValidationError("Duplicate payment events require investigation.")
    event = matches[0]
    if str(event.event_id) != event.payload.get("event_id"):
        raise ValidationError("Payment recognition identity differs from the source.")
    if (FinanceVoucher.objects.filter(hospital_id=hospital, voucher_type=FinanceVoucherType.RECEIPT,
            reference_number=voucher.reference_number, journal_entry__isnull=False)
            .exclude(pk=voucher.pk).exclude(journal_entry__reversal_entry__status="posted").exists()
            or JournalEntry.objects.filter(hospital_id=hospital, source_system="FR-FIN-BILLING",
                                           source_reference=str(event.event_id)).exists()):
        raise ValidationError("Receipt already has another Finance posting.")
    payment = get_object_or_404(Payment, pk=event.aggregate_id, invoice__hospital_id=hospital)
    refunds = list(payment.refunds.filter(status="completed").order_by("pk"))
    remaining = payment.amount - sum(r.amount for r in refunds)
    if refunds:
        for refund in refunds:
            refund_key = payment_payload(payment.invoice, refund)["event_id"]
            if not JournalEntry.objects.filter(hospital_id=hospital, source_system="FR-FIN-BILLING",
                    source_reference=refund_key, status="posted", total_debit=refund.amount,
                    total_credit=refund.amount).exclude(reversal_entry__status="posted").exists():
                raise ValidationError("Post and reconcile every partial refund before reallocating.")
    if (remaining <= 0 or payment.status != "completed" or payment.amount != voucher.amount
            or payment_payload(payment.invoice, payment) != event.payload
            or payment.refunds.filter(status__in=["requested", "approved"]).exists()
            or not IntegrationInbox.objects.filter(consumer_name=CONSUMER, event_id=event.event_id,
                payload__hospital_id=str(hospital), status="processed", payload_sha256=digest(event)).exists()):
        raise ValidationError("Reconcile this receipt, refunds and Finance acknowledgement first.")
    if invoice and (invoice.source_system != "FR-BIL" or invoice.source_reference != str(payment.invoice_id)
                    or payment.currency != invoice.currency or amount != remaining):
        raise ValidationError("Allocate the exact receipt to its originating Billing invoice.")
    return allocation_identity(event, refunds, hospital)


def allocation_identity(event, refunds, hospital):
    from .models import SubledgerAllocation

    key = uuid.uuid5(event.event_id, ",".join(str(r.pk) for r in refunds)) if refunds else event.event_id
    # Anchor replacement keys to immutable reversal history. A stale request cannot recreate a reversal.
    previous = SubledgerAllocation.objects.filter(hospital_id=hospital, reversed_at__isnull=False,
        voucher__hospital_id=hospital, voucher__reference_number=event.payload["receipt"],
        receivable_invoice__source_system="FR-BIL", receivable_invoice__source_reference=event.payload["invoice_id"]
    ).order_by("-reversed_at", "-pk").first()
    return uuid.uuid5(key, str(previous.pk)) if previous else key


def allocated_payment(event, hospital):
    from .models import SubledgerAllocation

    payment = Payment.objects.filter(pk=event.aggregate_id, invoice__hospital_id=hospital).first()
    if not payment:
        return False
    refunds = list(payment.refunds.filter(status="completed").order_by("pk"))
    key = allocation_identity(event, refunds, hospital)
    return SubledgerAllocation.objects.filter(
        hospital_id=hospital, idempotency_key=key, reversed_at=None,
        receivable_invoice__hospital_id=hospital, receivable_invoice__source_system="FR-BIL",
        receivable_invoice__source_reference=event.payload["invoice_id"],
        voucher__hospital_id=hospital, voucher__reference_number=event.payload["receipt"],
        voucher__journal_entry__status="posted", amount=payment.amount - sum(r.amount for r in refunds),
    ).exclude(voucher__journal_entry__reversal_entry__status="posted").exists()


def posted_effects(rows, as_of=None, statement=None):
    """Net only acknowledged event journals against the original posted AR control.

    Voucher-backed receipts and refunds already contribute through net allocations.
    Resolve historical cutoffs without rewriting the original invoice amount.
    """
    from collections import defaultdict

    from .models import JournalEntry, JournalLine, ReceivableInvoice

    results = defaultdict(Decimal)
    sources = {row.source_reference: row for row in rows if isinstance(row, ReceivableInvoice)
               and row.source_system == "FR-BIL" and row.journal_entry_id and row.status != "cancelled"}
    if not sources:
        return results
    hospital = next(iter(sources.values())).hospital_id
    if any(row.hospital_id != hospital for row in sources.values()):
        raise ValidationError("Receivables must belong to one hospital.")
    controls = defaultdict(set)
    for entry, account in JournalLine.objects.filter(
            entry_id__in=[r.journal_entry_id for r in sources.values()], entry__hospital_id=hospital,
            entry__status="posted", account__hospital_id=hospital, debit__gt=0
    ).values_list("entry_id", "account_id"):
        controls[entry].add(account)
    candidates = events(hospital).filter(event_type__in=[BALANCE, PAY, REFUND],
        payload__invoice_id__in=list(sources))
    accepted = dict(IntegrationInbox.objects.filter(consumer_name=CONSUMER,
        payload__hospital_id=str(hospital), status="processed", event_id__in=candidates.values("event_id")
    ).values_list("event_id", "payload_sha256"))
    verified = {str(e.event_id): e for e in candidates if accepted.get(e.event_id) == digest(e)}
    entries = JournalEntry.objects.filter(hospital_id=hospital, status="posted",
        source_system="FR-FIN-BILLING", source_reference__in=list(verified))
    if as_of:
        entries = entries.filter(entry_date__lte=as_of)
    posted = {entry.source_reference: entry for entry in
              entries.select_related("reversal_entry").prefetch_related("lines")}
    for reference, entry in posted.items():
        event = verified[reference]
        row = sources[event.payload["invoice_id"]]
        if event.event_type == REFUND and event.payload.get("original_event") not in posted:
            continue
        accounts = controls[row.journal_entry_id]
        if (len(accounts) != 1 or event.payload.get("currency") != row.currency
                or not entry.total_debit == entry.total_credit == Decimal(event.payload["amount"])):
            continue
        delta = sum((line.debit - line.credit for line in entry.lines.all()
                     if line.account_id in accounts), Decimal("0.00"))
        if not delta:
            continue
        reversal = getattr(entry, "reversal_entry", None)
        movements = [(entry, delta)]
        if (reversal and reversal.status == "posted" and reversal.hospital_id == hospital
                and (not as_of or reversal.entry_date <= as_of)):
            movements.append((reversal, -delta))
        for movement, value in movements:
            results[row.pk] += value
            if statement is not None:
                statement.append({"date": movement.entry_date, "type": "billing_adjustment",
                    "reference": movement.entry_number, "description": row.invoice_number,
                    "debit": max(value, Decimal("0.00")), "credit": max(-value, Decimal("0.00")),
                    "amount": abs(value)})
    return results


def recognized_amount(row):
    return row.amount + posted_effects([row])[row.pk]


def sync_recognition(entry, actor):
    from django.db.models import Sum

    from .models import ReceivableInvoice, SubledgerAllocation

    source = entry.reversal_of if entry.reversal_of_id else entry
    if source.source_system == "FR-FIN-BILLING":
        event = get_object_or_404(events(entry.hospital_id), event_id=source.source_reference)
        key = event.payload["invoice_id"]
    elif entry.source_system == "FR-FIN-SUBLEDGER":
        key = ReceivableInvoice.objects.filter(hospital_id=entry.hospital_id,
            journal_entry=entry, source_system="FR-BIL").values_list("source_reference", flat=True).first()
    else:
        return
    if not key:
        return
    row = ReceivableInvoice.objects.select_for_update().filter(hospital_id=entry.hospital_id,
        source_system="FR-BIL", source_reference=key, journal_entry__status="posted").exclude(
        status="cancelled").first()
    if not row:
        return
    allocated = SubledgerAllocation.objects.filter(hospital_id=row.hospital_id, receivable_invoice=row,
        voucher__hospital_id=row.hospital_id, voucher__status="posted", reversed_at=None,
        voucher__journal_entry__status="posted").exclude(voucher__journal_entry__reversal_entry__status="posted"
        ).aggregate(amount=Sum("amount", default=Decimal("0.00")))["amount"]
    due = recognized_amount(row) - allocated
    if due < 0:
        raise ValidationError("Reconcile excess allocations or refunds before posting.")
    status = "paid" if not due else "partial" if due < row.amount else "posted"
    if status != row.status:
        row.status = status
        row.updated_by_id = actor.pk
        row.save(update_fields=["status", "updated_by_id", "updated_at"])


def posted_voucher_refunds(voucher, cutoff=None):
    """A returned receipt is no longer available as unallocated patient credit."""
    from datetime import date

    from .models import JournalEntry

    zero = Decimal("0.00")
    if voucher.voucher_type != "receipt" or not voucher.reference_number:
        return zero
    hospital = voucher.hospital_id
    source = events(hospital).filter(event_type=PAY, payload__receipt=voucher.reference_number).first()
    if not source or source.payload.get("currency") is None:
        return zero
    if not IntegrationInbox.objects.filter(consumer_name=CONSUMER, event_id=source.event_id,
            payload__hospital_id=str(hospital), status="processed", payload_sha256=digest(source)).exists():
        return zero
    if cutoff and isinstance(cutoff, str):
        cutoff = date.fromisoformat(cutoff)
    returns = events(hospital).filter(event_type=REFUND, payload__original_event=str(source.event_id),
        payload__invoice_id=source.payload["invoice_id"], payload__currency=source.payload["currency"])
    total = zero
    for event in returns:
        if not IntegrationInbox.objects.filter(consumer_name=CONSUMER, event_id=event.event_id,
                payload__hospital_id=str(hospital), status="processed", payload_sha256=digest(event)).exists():
            continue
        matches = JournalEntry.objects.filter(hospital_id=hospital, source_system="FR-FIN-BILLING",
            source_reference=str(event.event_id), status="posted",
            total_debit=event.payload["amount"], total_credit=event.payload["amount"])
        if cutoff:
            matches = matches.filter(entry_date__lte=cutoff).exclude(
                reversal_entry__status="posted", reversal_entry__entry_date__lte=cutoff)
        else:
            matches = matches.exclude(reversal_entry__status="posted")
        for entry in matches:
            total += sum((line.debit - line.credit for line in entry.lines.filter(
                account_id=voucher.credit_account_id, account__hospital_id=hospital)), zero)
    if not zero <= total <= voucher.amount:
        raise ValidationError("Receipt refund postings require review.")
    return total
