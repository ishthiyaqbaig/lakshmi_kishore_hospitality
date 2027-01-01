"""Compare same-day source activity and posted receivables without netting unrelated flows."""
from decimal import Decimal

from django.db.models import Sum
from rest_framework import serializers

from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.finance.models import ReceivableInvoice
from apps.integration.models import IntegrationInbox, IntegrationOutbox
from apps.payments.counters import PAY, REFUND, REVERSAL
from apps.payments.models import AdvanceCashMovement, Payment, Refund

from .access import request_hospital_id
from .entries import Entries
from .models import Invoice


class Daybook(Entries):
    http_method_names = ["get", "head", "options"]
    audit_resource_type = "HospitalProfile"

    def get(self, request):
        hospital = request_hospital_id(request)
        day = serializers.DateField().run_validation(request.query_params.get("date"))
        invoices = Invoice.objects.filter(hospital_id=hospital, finalized_at__date=day)
        payments = Payment.objects.filter(invoice__hospital_id=hospital, paid_at__date=day,
                                          status__in=["completed", "refunded"])
        refunds = Refund.objects.filter(invoice__hospital_id=hospital, completed_at__date=day)
        # Reversal is a distinct operation. Use its event date, never the
        # original receipt date or the mutable payment update timestamp.
        reversals = IntegrationOutbox.objects.filter(
            event_type=REVERSAL, occurred_at__date=day, payload__hospital_id=str(hospital),
        )
        reversed_payments = Payment.objects.filter(
            invoice__hospital_id=hospital, status="reversed",
            pk__in=reversals.values("aggregate_id"),
        )
        cash = AdvanceCashMovement.objects.filter(session__hospital_id=hospital, invoice__hospital_id=hospital,
                                                   posted__date=day)
        currencies = set(cash.values_list("session__currency", flat=True))
        currencies.update(IntegrationOutbox.objects.filter(payload__hospital_id=str(hospital),
            occurred_at__date=day, event_type="billing.balance.approved.v1").values_list("payload__currency", flat=True))
        for rows in (invoices, payments, refunds, reversed_payments):
            currencies.update(rows.values_list("currency", flat=True))
        result = []
        for currency in sorted(currencies):
            bills = invoices.filter(currency=currency).exclude(status="cancelled")
            ar = ReceivableInvoice.objects.filter(
                hospital_id=hospital, source_system="FR-BIL", currency=currency,
                journal_entry__hospital_id=hospital, journal_entry__status="posted",
            ).exclude(journal_entry__reversal_entry__status="posted").select_related("journal_entry")
            by_invoice = {}
            for row in ar.filter(source_reference__in=[str(k) for k in bills.values_list("pk", flat=True)]):
                by_invoice.setdefault(row.source_reference, []).append(row)
            billed = posted = Decimal("0.00")
            exceptions = []
            for invoice in bills:
                billed += invoice.net_amount
                matches = by_invoice.get(str(invoice.pk), [])
                posted += sum(r.journal_entry.total_debit for r in matches)
                if len(matches) != 1 or not (
                        matches[0].invoice_number == invoice.invoice_number
                        and matches[0].journal_entry.source_reference == str(matches[0].pk)
                        and matches[0].journal_entry.total_credit == matches[0].journal_entry.total_debit
                        == matches[0].amount == invoice.net_amount):
                    exceptions.append(invoice.invoice_number)
            detail = {"currency": currency, "billed": str(billed), "posted": str(posted),
                      "difference": str(billed - posted), "exceptions": exceptions}
            for key, rows, name in (
                ("receipts", payments, PAY),
                ("refunds", refunds, REFUND),
                ("reversals", reversed_payments, REVERSAL),
            ):
                scoped = rows.filter(currency=currency)
                accepted = IntegrationInbox.objects.filter(
                    consumer_name="finance.billing.changes.v1", status="processed",
                    payload__hospital_id=str(hospital), event_type=name)
                events = reversals if name == REVERSAL else IntegrationOutbox.objects.all()
                received = events.filter(
                    event_type=name, payload__hospital_id=str(hospital),
                    event_id__in=accepted.values("event_id"))
                detail[key] = str(scoped.aggregate(total=Sum("amount"))["total"] or Decimal("0.00"))
                detail[key + "_unconfirmed"] = scoped.exclude(pk__in=received.values("aggregate_id")).count()
            for label, collection in (("advance_collected", True), ("advance_paid_out", False)):
                detail[label] = str(cash.filter(session__currency=currency, refund__isnull=collection)
                                    .aggregate(amount=Sum("amount"))["amount"] or Decimal("0.00"))
            from apps.finance.models import JournalEntry

            movement_events = IntegrationOutbox.objects.filter(payload__hospital_id=str(hospital),
                payload__currency=currency, occurred_at__date=day, event_type__in=[
                    PAY, REFUND, "payments.advance.collected.v1", "payments.advance.refunded.v1",
                    "billing.balance.approved.v1"])
            mismatches = []
            from apps.finance.billing_intake import allocated_payment

            for event in movement_events:
                if event.event_type == PAY and allocated_payment(event, hospital):
                    continue
                entry = JournalEntry.objects.filter(hospital_id=hospital, source_system="FR-FIN-BILLING",
                    source_reference=str(event.event_id), status="posted").first()
                if event.payload.get("kind") == "reversal":
                    if not JournalEntry.objects.filter(hospital_id=hospital, source_system="FR-FIN-BILLING",
                            source_reference=event.payload.get("reversal_of_event_id"), status="posted",
                            reversal_entry__status="posted", reversal_entry__hospital_id=hospital,
                            reversal_entry__total_debit=Decimal(event.payload["amount"])).exists():
                        mismatches.append(str(event.event_id))
                elif (not entry or not entry.total_debit == entry.total_credit == Decimal(event.payload["amount"])
                      or (getattr(getattr(entry, "reversal_entry", None), "status", None) == "posted"
                          and not IntegrationOutbox.objects.filter(payload__hospital_id=str(hospital),
                              event_type="billing.balance.approved.v1",
                              payload__reversal_of_event_id=str(event.event_id)).exists())):
                    mismatches.append(str(event.event_id))
            detail["journal_exceptions"] = mismatches
            result.append(detail)
        record_audit_event(request=request, actor_user=request.user, module_code="FR-BIL",
                           action="billing.daybook.view", resource_type="HospitalProfile", resource_id=hospital,
                           after_snapshot={"date": str(day)})
        return api_success(result, request=request)
