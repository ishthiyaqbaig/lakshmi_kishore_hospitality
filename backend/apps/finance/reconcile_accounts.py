"""Read-only comparisons against current releases. Never reconstruct a missing policy."""
from collections import Counter
from datetime import date
from decimal import Decimal
from functools import wraps

from django.core.exceptions import ObjectDoesNotExist
from django.core.exceptions import ValidationError as FieldError
from django.http import Http404
from rest_framework.exceptions import ValidationError

from .billing_intake import (
    BALANCE,
    COLLECT,
    CONSUMER,
    PAY,
    PAYOUT,
    REFUND,
    cash_event,
    component_plan,
    digest,
    events,
    payment_payload,
)
from .configuration import binding
from .models import (
    FinanceAccount,
    FinancePostingMapping,
    PayableInvoice,
    ReceivableInvoice,
)
from .policy_bindings import mapping_authorized


def comparison(fn):
    @wraps(fn)
    def checked(*args):
        try:
            return fn(*args)
        except (ValidationError, FieldError, ObjectDoesNotExist, Http404, KeyError,
                ValueError, TypeError, ArithmeticError, AttributeError):
            return False
    return checked


def mapping(entry, system, component):
    pairs = list(FinancePostingMapping.objects.select_related("debit_account", "credit_account")
                 .filter(hospital_id=entry.hospital_id, source_system=system,
                         component=component, is_active=True)[:2])
    if len(pairs) != 1 or not mapping_authorized(pairs[0], entry.entry_date):
        raise ValidationError("Account pair unavailable for comparison.")
    return pairs[0]


def matches(entry, lines):
    actual = Counter(entry.lines.values_list("account_id", "debit", "credit"))
    return (bool(lines) and actual == Counter(lines)
            and entry.total_debit == sum(d for _, d, _ in lines)
            and entry.total_credit == sum(c for _, _, c in lines))


@comparison
def subledger_matches(row, side):
    from .tax_register import posting_lines

    entry = row.journal_entry
    pair = mapping(entry, "FR-FIN", side.lower() + "_invoice")
    lines = posting_lines(row, "receivable" if side == "AR" else "payable", pair)
    return entry.entry_date == row.invoice_date and matches(
        entry, [(v["account_id"], v["debit"], v["credit"]) for v in lines])


@comparison
def settlement_matches(entry, amounts):
    lines = []
    for component, amount in amounts.items():
        if amount:
            pair = mapping(entry, entry.source_system, component)
            lines.extend([(pair.debit_account_id, amount, 0), (pair.credit_account_id, 0, amount)])
    return matches(entry, lines)


@comparison
def payroll_matches(entry, batch):
    lines = []
    for item in batch.journal_lines:
        debit, credit = (Decimal(str(item.get(k, 0))) for k in ("debit", "credit"))
        if min(debit, credit) < 0 or (debit > 0) == (credit > 0):
            return False
        if item.get("mapping_key"):
            pair = mapping(entry, "FR-PRL", item["mapping_key"])
            account = pair.debit_account_id if debit else pair.credit_account_id
        else:
            account = FinanceAccount.objects.get(hospital_id=entry.hospital_id, code=item["account_code"]).pk
        lines.append((account, debit, credit))
    return entry.entry_date == batch.payroll_run.period.end_date and matches(entry, lines)


@comparison
def billing_matches(entry, event, reverse):
    key = str(event.event_id)
    terms = binding(entry.hospital_id, "billing_journals")[key]
    if (terms["approved"] is not True or not terms["approval_reference"] or terms["digest"] != digest(event)
            or terms["currency"] != event.payload["currency"] or terms["kind"] != event.payload["kind"]
            or date.fromisoformat(terms["date"]) != entry.entry_date):
        return False
    plan = component_plan(entry.hospital_id, key, event.payload, terms, entry.entry_date)
    lines = [(v["account_id"], v["debit"], v["credit"]) for v in plan["lines"]]
    return matches(entry, lines) and (not reverse or matches(
        entry.reversal_entry, [(account, credit, debit) for account, debit, credit in lines]))


@comparison
def settlement_source(event, row, amounts):
    data = event.payload
    return (event.schema_version == data["schema_version"] == 1 and event.aggregate_id == row.pk
            and data["currency"] == "INR"
            and data["event_id"] == str(event.event_id) and row.outbox_event_id == event.event_id
            and row.claim.hospital_id == row.hospital_id
            and data.get("hospital_id", str(row.hospital_id)) == str(row.hospital_id)
            and data["claim_id"] == str(row.claim_id) and data["invoice_id"] == str(row.claim.invoice_id)
            and data["settlement_number"] == row.settlement_number
            and data["settlement_date"] == row.settlement_date.isoformat()
            and all(Decimal(data[name]) == value for name, value in amounts.items()))


@comparison
def live_change(event, hospital):
    from apps.integration.models import IntegrationInbox
    from apps.payments.models import (
        AdvanceCashMovement,
        InvoiceBalanceEntry,
        Payment,
        Refund,
    )

    data = event.payload
    if not IntegrationInbox.objects.filter(consumer_name=CONSUMER, event_id=event.event_id,
            payload__hospital_id=str(hospital), status="processed", payload_sha256=digest(event)).exists():
        return False
    scope = {"pk": event.aggregate_id, "invoice_id": data["invoice_id"], "invoice__hospital_id": hospital}
    if event.event_type in (PAY, REFUND):
        model = Payment if event.event_type == PAY else Refund
        row = model.objects.select_related("invoice").get(**scope, counter_session__hospital_id=hospital)
        return (row.status in (("completed", "refunded") if model == Payment else ("completed",))
                and payment_payload(row.invoice, row) == data)
    if event.event_type in (COLLECT, PAYOUT):
        return cash_event(AdvanceCashMovement.objects.get(**scope, session__hospital_id=hospital)) == data
    if event.event_type == BALANCE:
        return InvoiceBalanceEntry.objects.filter(**scope, hospital_id=hospital, decision="approved",
            reference=data["reference"], kind=data["kind"], amount=Decimal(data["amount"])).exists()
    return False


def orphan_findings(hospital, ledger):
    from apps.government_schemes.models import GovSchemeSettlement
    from apps.insurance.models import InsuranceSettlement
    from apps.payroll.models import PayrollAccountingBatch

    def refs(rows, field="pk"):
        return {str(v) for v in rows.values_list(field, flat=True).iterator()}

    sources = {
        "FR-PRL": refs(PayrollAccountingBatch.objects.filter(hospital_id=hospital), "batch_reference"),
        "FR-INS": refs(InsuranceSettlement.objects.filter(hospital_id=hospital, claim__hospital_id=hospital)),
        "FR-GOV": refs(GovSchemeSettlement.objects.filter(hospital_id=hospital, claim__hospital_id=hospital)),
        "FR-FIN-BILLING": {str(event.event_id): event for event in events(hospital).iterator()},
    }
    linked = {(str(pk), journal) for model in (PayableInvoice, ReceivableInvoice)
              for pk, journal in model.objects.filter(hospital_id=hospital, journal_entry__isnull=False)
              .values_list("pk", "journal_entry_id").iterator()}
    for entry in ledger.filter(status="posted", reversal_of__isnull=True,
                               source_system__in=[*sources, "FR-FIN-SUBLEDGER"]).iterator():
        if entry.source_system == "FR-FIN-SUBLEDGER":
            found = (entry.source_reference, entry.pk) in linked
        elif entry.source_system == "FR-FIN-BILLING":
            event = sources[entry.source_system].get(entry.source_reference)
            found = event and live_change(event, hospital)
            if found and not billing_matches(entry, event, False):
                yield {"id": str(entry.pk), "source": entry.source_system, "name": entry.entry_number,
                       "status": "Review", "reason": "Check account lines against released Billing components"}
        else:
            found = entry.source_reference in sources[entry.source_system]
        if not found:
            yield {"id": str(entry.pk), "source": entry.source_system, "name": entry.entry_number,
                   "status": "Unlinked", "reason": "No matching hospital source for this posted journal"}
