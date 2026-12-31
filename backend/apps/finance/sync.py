"""Authenticated, resumable Billing handoff. Every write uses the owning command gate."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError

from apps.administration.models import HospitalProfile
from apps.billing.models import Invoice
from apps.common.exceptions import NextCareApiError
from apps.integration.models import IntegrationInbox, IntegrationOutbox
from apps.payments.models import Payment

from .billing_intake import (
    CONSUMER,
    PAY,
    digest,
    events,
    payment_voucher_link,
    recognized_amount,
)
from .governance import permission
from .models import FinanceVoucher, JournalEntry, ReceivableInvoice, SubledgerAllocation
from .reviews import audit
from .views import FinanceScopedView, FinanceSubledgerView, api_success

FINAL = "billing.invoice.finalized.v1"


def invoices(hospital):
    ids = IntegrationOutbox.objects.filter(event_type=FINAL, aggregate_type="billing_invoice",
        schema_version=1, payload__hospital_id=str(hospital)).values("aggregate_id")
    return Invoice.objects.filter(hospital_id=hospital, pk__in=ids, finalized_at__isnull=False)


def receivable(invoice):
    rows = list(ReceivableInvoice.objects.filter(hospital_id=invoice.hospital_id, source_system="FR-BIL",
        source_reference=str(invoice.pk))[:2])
    if len(rows) > 1:
        raise ValidationError("Conflicting receivables for this invoice.")
    return rows[0] if rows else None


def position(invoice):
    row = receivable(invoice)
    source = IntegrationOutbox.objects.get(event_type=FINAL, aggregate_type="billing_invoice",
        aggregate_id=invoice.pk, payload__hospital_id=str(invoice.hospital_id), schema_version=1)
    acknowledged = bool(row and IntegrationInbox.objects.filter(
        consumer_name="finance.billing.receivable.v1", event_id=source.event_id,
        payload__hospital_id=str(invoice.hospital_id), payload__receivable_id=str(row.pk),
        status="processed", payload_sha256=digest(source)).exists())
    paid = Decimal("0.00")
    if row:
        paid = SubledgerAllocation.objects.filter(hospital_id=invoice.hospital_id, receivable_invoice=row,
            reversed_at=None, voucher__hospital_id=invoice.hospital_id, voucher__status="posted",
            voucher__journal_entry__status="posted", voucher__journal_entry__reversal_entry__isnull=True
        ).aggregate(total=Sum("amount", default=Decimal("0.00")))["total"]
    outstanding = recognized_amount(row) - paid if row and row.journal_entry_id and row.status != "cancelled" else None
    changes = events(invoice.hospital_id).filter(payload__invoice_id=str(invoice.pk))
    receipts = IntegrationInbox.objects.filter(consumer_name=CONSUMER, status="processed",
        payload__hospital_id=str(invoice.hospital_id), payload__invoice_id=str(invoice.pk))
    accepted = dict(receipts.values_list("event_id", "payload_sha256"))
    from .billing_intake import CANCEL, allocated_payment

    pending = 0
    unresolved = []
    history = []
    posted = JournalEntry.objects.filter(hospital_id=invoice.hospital_id, source_system="FR-FIN-BILLING",
                                         status="posted")
    for event in changes.order_by("occurred_at", "pk"):
        received = accepted.get(event.event_id) == digest(event)
        data = event.payload
        key = str(event.event_id)
        if not received:
            pending += 1
            state = "Awaiting Finance review"
        elif event.event_type == CANCEL:
            state = "Cancellation acknowledged" if not row or row.status == "cancelled" else "Check cancellation"
        elif event.event_type == PAY and allocated_payment(event, invoice.hospital_id):
            state = ("Check duplicate payment" if posted.filter(source_reference=key).exists()
                     else "Receipt allocated")
        else:
            reverse = data.get("kind") == "reversal"
            reference = data.get("reversal_of_event_id") if reverse else key
            match = posted.filter(source_reference=reference, total_debit=data["amount"],
                                  total_credit=data["amount"])
            if reverse:
                match = match.filter(reversal_entry__status="posted",
                    reversal_entry__hospital_id=invoice.hospital_id, reversal_entry__total_debit=data["amount"])
            elif match.filter(reversal_entry__status="posted").exists() and not any(
                    e.payload.get("reversal_of_event_id") == key and accepted.get(e.event_id) == digest(e)
                    for e in changes):
                match = match.none()
            from .reconcile_accounts import billing_matches

            candidates = list(match[:2])
            original = next((e for e in changes if str(e.event_id) == reference), None)
            valid = (len(candidates) == 1 and original is not None
                     and accepted.get(original.event_id) == digest(original)
                     and billing_matches(candidates[0], original, reverse))
            state = "Posted" if valid else "Check posting"
        if state.startswith("Check"):
            unresolved.append(key)
        history.append({"event": key, "type": event.event_type, "state": state,
                        "attempts": event.attempt_count, "error": event.last_error_code})
    if row and row.journal_entry_id:
        gl_state = "reversed" if row.status == "cancelled" else "posted"
        if not IntegrationInbox.objects.filter(consumer_name="billing.finance.journal.v1",
                payload__hospital_id=str(invoice.hospital_id), payload__invoice_id=str(invoice.pk),
                payload__receivable_id=str(row.pk), payload__original_journal_id=str(row.journal_entry_id),
                payload__state=gl_state, status="processed").exists():
            unresolved.append(str(source.event_id))
    refunds = [{"reference": refund.refund_number, "payment": str(refund.payment_id),
                "amount": str(refund.amount), "status": refund.status}
               for refund in invoice.refunds.filter(payment__invoice=invoice).order_by("pk")]
    reversals = list(SubledgerAllocation.objects.filter(hospital_id=invoice.hospital_id,
        receivable_invoice=row, reversed_at__isnull=False).order_by("pk").values_list("pk", flat=True)) if row else []
    return {"reversals": [str(pk) for pk in reversals], "refunds": refunds, "id": str(invoice.pk), "number": invoice.invoice_number, "billing": invoice.status,
            "currency": invoice.currency, "due": str(invoice.balance_due), "acknowledged": acknowledged,
            "journal": str(row.journal_entry_id) if row and row.journal_entry_id else None,
            "receivable": str(row.pk) if row else None, "status": row.status if row else "missing",
            "outstanding": str(outstanding) if outstanding is not None else None,
            "difference": str(outstanding - invoice.balance_due) if outstanding is not None else None,
            "history": history, "unresolved": unresolved, "pending_changes": pending, "event": str(source.event_id), "delivery": source.status}


def allocate(view, request, row):
    hospital = row.hospital_id
    permission(request, "receipt_allocation", "allocate")
    if not row.journal_entry_id or row.status not in ("posted", "partial", "paid", "overdue"):
        raise ValidationError("Post the receivable before matching receipts.")
    row = ReceivableInvoice.objects.select_for_update().get(pk=row.pk, hospital_id=hospital)
    reversals = [str(pk) for pk in SubledgerAllocation.objects.filter(hospital_id=hospital,
        receivable_invoice=row, reversed_at__isnull=False).order_by("pk").values_list("pk", flat=True)]
    if reversals:
        consent = request.data.get("reviewed_reversals")
        if not isinstance(consent, dict) or consent.get(row.source_reference) != reversals:
            raise ValidationError("Reload the invoice and explicitly confirm its reversal history.")
    count = 0
    payments = events(hospital).filter(event_type=PAY, payload__invoice_id=row.source_reference)
    for event in payments.order_by("event_id"):
        payment = get_object_or_404(Payment.objects.select_for_update(), pk=event.aggregate_id,
            invoice_id=row.source_reference, invoice__hospital_id=hospital)
        direct = list(JournalEntry.objects.select_for_update().filter(
            hospital_id=hospital, source_system="FR-FIN-BILLING", source_reference=str(event.event_id)
        )[:2])
        if direct:
            from .billing_intake import payment_payload, validate_journal

            if (len(direct) != 1 or direct[0].status != "posted"
                    or direct[0].total_debit != payment.amount or direct[0].total_credit != payment.amount
                    or JournalEntry.objects.filter(reversal_of=direct[0]).exists()
                    or payment.status not in ("completed", "refunded") or payment.currency != row.currency
                    or payment_payload(payment.invoice, payment) != event.payload
                    or payment.refunds.filter(status__in=["requested", "approved"]).exists()):
                raise ValidationError("Resolve the direct payment posting before allocating receipts.")
            # Includes acknowledgement, component accounts and competing receipt checks.
            validate_journal(direct[0])
            remaining = payment.amount
            for refund in payment.refunds.select_for_update().filter(status="completed").order_by("pk"):
                payload = payment_payload(payment.invoice, refund)
                journal = get_object_or_404(JournalEntry.objects.select_for_update(), hospital_id=hospital,
                    source_system="FR-FIN-BILLING", source_reference=payload["event_id"], status="posted")
                if (journal.total_debit != refund.amount or journal.total_credit != refund.amount
                        or JournalEntry.objects.filter(reversal_of=journal).exists()
                        or not events(hospital).filter(event_id=payload["event_id"], payload=payload).exists()):
                    raise ValidationError("Reconcile the directly posted refund before allocating receipts.")
                validate_journal(journal)
                remaining -= refund.amount
            if remaining < 0 or (payment.status == "refunded" and remaining != 0):
                raise ValidationError("Payment and completed refund totals disagree.")
            continue
        amount = payment.amount - sum(r.amount for r in payment.refunds.filter(status="completed"))
        if amount < 0:
            raise ValidationError("Refunds exceed the original payment.")
        if amount == 0:
            if SubledgerAllocation.objects.filter(hospital_id=hospital, receivable_invoice=row,
                    voucher__reference_number=event.payload["receipt"], reversed_at=None).exists():
                raise ValidationError("Reverse the allocation for this fully refunded receipt.")
            continue
        vouchers = list(FinanceVoucher.objects.select_for_update().filter(
            hospital_id=hospital, voucher_type="receipt", reference_number=event.payload["receipt"],
            status="posted").exclude(journal_entry__reversal_entry__status="posted")[:2])
        if len(vouchers) != 1:
            raise ValidationError("Match exactly one posted receipt voucher for each payment.")
        voucher = vouchers[0]
        key = payment_voucher_link(voucher, row, amount)
        if not key:
            raise ValidationError("Missing payment acknowledgement.")
        if SubledgerAllocation.objects.filter(hospital_id=hospital, idempotency_key=key,
                                              reversed_at__isnull=False).exists():
            raise ValidationError("The receipt allocation was reversed. Review its replacement.")
        if SubledgerAllocation.objects.filter(hospital_id=hospital, idempotency_key=key,
                voucher=voucher, receivable_invoice=row, amount=amount, reversed_at=None).exists():
            continue
        view.apply_command(request, "ar/allocate", {"invoice_id": str(row.pk),
            "voucher_id": str(voucher.pk), "amount": str(amount), "idempotency_key": str(key)})
        count += 1
    return count


class BillingSync(FinanceScopedView):
    required_permissions = [("FR-FIN", "ar_invoice", "view")]

    def get(self, request):
        hospital = self.hospital_id(request)
        offset = serializers.IntegerField(min_value=0).run_validation(request.query_params.get("offset", 0))
        rows = invoices(hospital).order_by("-finalized_at", "-pk")
        if request.query_params.get("number"):
            rows = rows.filter(invoice_number=request.query_params["number"])
        result = []
        for invoice in rows[offset:offset + 25]:
            try:
                result.append(position(invoice))
            except (ValidationError, IntegrationOutbox.MultipleObjectsReturned):
                result.append({"id": str(invoice.pk), "number": invoice.invoice_number, "status": "conflict"})
        return api_success(result, request=request)

    def post(self, request):
        hospital = self.hospital_id(request)
        action = serializers.ChoiceField(choices=["import", "post", "allocate", "tax"]).run_validation(
            request.data.get("action"))
        if action == "tax":
            permission(request, "tax_register", "view")
            permission(request, "tax_register", "create")
        else:
            FinanceSubledgerView()._check_route_permission(request, {
                "import": "ar/import-billing", "post": "ar/post", "allocate": "ar/allocate",
            }[action])
        keys = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=25
            ).run_validation(request.data.get("invoices"))
        if action == "allocate":
            with transaction.atomic():
                results = self.batch(request, hospital, action, sorted(set(keys)))
                if any(item["failed"] for item in results):
                    transaction.set_rollback(True)
                    for item in results:
                        if not item["failed"]:
                            item.update(failed=True, message="Batch rolled back. Resolve all receipt exceptions.")
            return api_success(results, request=request)
        return api_success(self.batch(request, hospital, action, keys), request=request)

    def batch(self, request, hospital, action, keys):
        results = []
        for key in dict.fromkeys(keys):
            try:
                with transaction.atomic():
                    HospitalProfile.objects.select_for_update().get(pk=hospital)
                    invoice = get_object_or_404(invoices(hospital).select_for_update(), pk=key)
                    message = self.process(request, invoice, action)
                    audit(request, invoice, "billing.sync." + action, result=message)
                results.append({"id": str(key), "message": message, "failed": message == "Tax exception recorded"})
            except NextCareApiError as exc:
                results.append({"id": str(key), "message": str(exc.message)[:400], "failed": True})
            except (ValidationError, NotFound, Http404, IntegrationOutbox.MultipleObjectsReturned) as exc:
                detail = getattr(exc, "detail", "Source unavailable in this hospital.")
                results.append({"id": str(key), "message": str(detail)[:400], "failed": True})
        return results

    def process(self, request, invoice, action):
        from .tax_register import TaxRegister

        view = FinanceSubledgerView()
        row = receivable(invoice)
        if action == "import":
            if invoice.status == "cancelled" or (row and row.status == "cancelled"):
                raise ValidationError("Cancelled records cannot be imported.")
            view.apply_command(request, "ar/import-billing", {"billing_id": str(invoice.pk)})
            return "Receivable acknowledged"
        if not row or invoice.status == "cancelled":
            raise ValidationError("An active imported receivable is required.")
        if not position(invoice)["acknowledged"]:
            raise ValidationError("Reconcile the source acknowledgement before continuing.")
        if action == "post":
            if row.status != "approved":
                raise ValidationError("Only independently approved receivables may be posted.")
            view.apply_command(request, "ar/post", {"invoice_id": str(row.pk)})
            return "Posted"
        if action == "tax":
            response = TaxRegister().register(request, {"source_type": "ar", "source_id": str(row.pk)})
            return "Tax exception recorded" if response.status_code >= 400 else "Tax snapshot registered"
        return f"New receipt allocations: {allocate(view, request, row)}"


def integration_findings(hospital, include_matches=False):
    import hashlib
    import json

    from apps.government_schemes.models import GovSchemeSettlement
    from apps.insurance.models import InsuranceSettlement
    from apps.payroll.models import PayrollAccountingBatch

    from .models import JournalEntry
    from .reconcile_accounts import (
        orphan_findings,
        payroll_matches,
        settlement_matches,
        settlement_source,
    )
    from .source_controls import verify_settlement

    ledger = JournalEntry.objects.filter(hospital_id=hospital)
    yield from orphan_findings(hospital, ledger)
    for batch in PayrollAccountingBatch.objects.filter(hospital_id=hospital).iterator():
        entries = ledger.filter(source_system="FR-PRL", source_reference=batch.batch_reference)
        if (batch.status == "posted" and batch.total_debit == batch.total_credit
                and entries.count() == 1 and entries.filter(status="posted", total_debit=batch.total_debit,
                    total_credit=batch.total_credit, entry_number=batch.external_finance_reference,
                    reversal_entry__isnull=True).exists() and payroll_matches(entries.first(), batch)):
            if include_matches:
                yield {"id": str(batch.pk), "source": "FR-PRL", "name": batch.batch_reference,
                       "journal": str(entries.first().pk), "status": "Matched", "amount": str(batch.total_debit)}
            continue
        yield {"id": str(batch.pk), "name": batch.batch_reference, "source": "FR-PRL",
               "status": batch.status, "reason": "Check payroll accounts, totals and posting acknowledgement",
               "retry": "payroll" if batch.status == "ready_for_posting" and not entries.exists() else None}

    for model, source, deduction, event_name in (
        (InsuranceSettlement, "FR-INS", "tds_deducted_amount", "ins.claim.settled.v1"),
        (GovSchemeSettlement, "FR-GOV", "tds_or_deduction_amount", "gov.claim.settled.v1"),
    ):
        for row in model.objects.filter(hospital_id=hospital, claim__hospital_id=hospital).iterator():
            event = IntegrationOutbox.objects.filter(event_id=row.outbox_event_id, event_type=event_name,
                payload__settlement_id=str(row.pk), payload__source_module=source).first()
            entries = list(ledger.filter(source_system=source, source_reference=str(row.pk))[:2])
            amounts = {field: getattr(row, field) for field in ("settled_amount", deduction, "disallowed_amount")}
            if event and not settlement_source(event, row, amounts):
                event = None
            issue = "Missing or conflicting settlement event"
            if event:
                issue = "Posting or receipt missing"
                if len(entries) == 1 and event.status == "published" and row.finance_posting_status == "posted":
                    digest_value = hashlib.sha256(json.dumps(event.payload, sort_keys=True).encode()).hexdigest()
                    receipt = IntegrationInbox.objects.filter(consumer_name="FR-FIN", status="processed",
                        event_id=event.event_id, event_type=event_name, payload_sha256=digest_value,
                        idempotency_key=f"{source}:{row.pk}").exists()
                    try:
                        verify_settlement(entries[0], row, amounts)
                        if receipt and settlement_matches(entries[0], amounts):
                            if include_matches:
                                yield {"id": str(row.pk), "name": row.settlement_number, "source": source,
                                       "journal": str(entries[0].pk), "event": str(event.event_id),
                                       "status": "Matched", "amount": str(sum(amounts.values()))}
                            continue
                        issue = "Check settlement acknowledgement and released account pairs"
                    except ValidationError:
                        issue = "Settlement components or reversal require review"
            yield {"id": str(row.pk), "name": row.settlement_number, "source": source,
                   "status": row.finance_posting_status, "reason": issue,
                   "event": str(event.event_id) if event else None,
                   "delivery": event.status if event else None,
                   "attempts": event.attempt_count if event else None,
                   "error": event.last_error_code if event else None,
                   "retry": source if event and event.status in ("pending", "dead") and len(entries) <= 1 else None}

    for invoice in invoices(hospital).iterator():
        try:
            summary = position(invoice)
        except (ValidationError, IntegrationOutbox.MultipleObjectsReturned):
            yield {"id": str(invoice.pk), "name": invoice.invoice_number,
                   "source": "FR-BIL", "status": "Conflict", "reason": "Duplicate source or receivable"}
            continue
        if invoice.status == "cancelled" and summary["status"] in ("missing", "cancelled") and not summary["pending_changes"] and not summary["unresolved"]:
            continue
        if (summary["unresolved"] or not summary["acknowledged"] or summary["pending_changes"] or summary["difference"] is None
                or Decimal(summary["difference"]) != 0):
            yield {**summary, "name": invoice.invoice_number, "source": "FR-BIL",
                   "reason": "Review import, pending acknowledgements and receipt allocations in Receivables"}
        elif include_matches:
            yield {**summary, "name": invoice.invoice_number, "source": "FR-BIL", "status": "Matched"}


class SettlementRetry(FinanceScopedView):
    required_permissions = [("FR-FIN", "journal_entry", "release")]

    @transaction.atomic
    def post(self, request):
        from apps.insurance.reversals import model_for

        from .services import consume_settlement_outbox

        permission(request, "report", "view")
        permission(request, "journal_entry", "view")
        hospital = self.hospital_id(request)
        source = serializers.ChoiceField(choices=["FR-INS", "FR-GOV"]).run_validation(request.data.get("source"))
        key = serializers.UUIDField().run_validation(request.data.get("id"))
        model = model_for(source)
        row = get_object_or_404(model, hospital_id=hospital, claim__hospital_id=hospital, pk=key)
        event = get_object_or_404(IntegrationOutbox.objects.select_for_update(),
            event_type="ins.claim.settled.v1" if source == "FR-INS" else "gov.claim.settled.v1",
            event_id=row.outbox_event_id, payload__settlement_id=str(row.pk), payload__source_module=source,
            schema_version=1, status__in=["pending", "dead"])
        if event.payload.get("hospital_id", str(hospital)) != str(hospital):
            raise ValidationError("Settlement event scope conflict.")
        prior = event.status
        previous_error = event.last_error_code
        if prior == "dead":
            event.status = "pending"
            event.save(update_fields=["status"])
        result = consume_settlement_outbox(event.pk)
        if prior == "dead" and result == "pending":
            # Preserve quarantine on failed manual retries, including updated diagnostics.
            IntegrationOutbox.objects.filter(pk=event.pk, status="pending").update(status="dead")
            result = "dead"
        audit(request, row, "settlement.retry", prior=prior, previous_error=previous_error, event=str(event.event_id), result=result)
        return api_success({"status": result}, request=request)
