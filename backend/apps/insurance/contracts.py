"""Typed FR-INS integration contracts for IPD, BIL, PAY, FIN, GOV, EMR, and MRD."""

from __future__ import annotations

import uuid
from decimal import Decimal

from apps.common.exceptions import NextCareApiError
from apps.ipd.contracts import sync_ipd_admission_preauth as sync_ipd_admission_preauth
from apps.payments.balance import adjusted_net, collectible

FR_INS_OUTBOX_EVENTS = (
    "ins.preauth.decided.v1",
    "ins.claim.submitted.v1",
    "ins.claim.settled.v1",
    "ins.receivable.recognized.v1",
    "ins.invoice_reconciliation_requested.v1",
)

FR_INS_REALTIME_CONTRACT = {
    "events": (
        "ins.preauth.updated",
        "ins.claim.updated",
        "ins.settlement.recorded",
    ),
    "zero_phi_enforced": True,
}

FR_INS_PENDING_DEPENDENCY_GAPS = (
    "External Payer / TPA Gateway Adapter: No live third-party TPA/insurer portal credentials or API SDKs exist by default; external eligibility verification and electronic payer submission fail closed with HTTP 424 INSURANCE_PAYER_ADAPTER_UNAVAILABLE without fabricating insurer approvals.",
    "FR-FIN consumes durable INS settlement events using hospital-scoped configurable debit/credit mappings for each nonzero settlement, withholding, and disallowance component; missing mappings keep the event pending and explicitly requested posting fails closed with HTTP 424.",
    "Developer A DocumentFile (apps.documents): Claim document metadata and canonical EMR ClinicalNote / MRD index references are supported; external DocumentFile binary attachments fail closed with HTTP 424 DOCUMENT_SERVICE_UNAVAILABLE.",
)


def settled_invoice_credit(*, invoice_id: uuid.UUID) -> Decimal:
    """Read INS and GOV credits under the caller's canonical invoice row lock."""
    from django.db.models import Sum

    from apps.government_schemes.models import GovSchemeSettlement

    from .models import InsuranceSettlement

    total = Decimal("0.00")
    for model, deduction in (
        (InsuranceSettlement, "tds_deducted_amount"),
        (GovSchemeSettlement, "tds_or_deduction_amount"),
    ):
        from .reversals import offsets

        source = "FR-INS" if model is InsuranceSettlement else "FR-GOV"
        removed = offsets(source).filter(payload__invoice=str(invoice_id)).values_list("payload__settlement", flat=True)
        amounts = model.objects.filter(invoice_id=invoice_id).exclude(pk__in=list(removed)).aggregate(
            settled=Sum("settled_amount"), withheld=Sum(deduction)
        )
        total += (amounts["settled"] or 0) + (amounts["withheld"] or 0)
    return total


def remaining_invoice_balance(*, invoice) -> Decimal:
    """Caller must lock invoice first, before payments and completed refunds."""
    from apps.payments.models import Payment, PaymentStatus, Refund, RefundStatus

    paid = sum(
        Payment.objects.select_for_update().filter(
            invoice=invoice,
            status__in=(PaymentStatus.COMPLETED, PaymentStatus.REFUNDED),
        ).order_by("id").values_list("amount", flat=True)
    )
    refunded = sum(
        Refund.objects.select_for_update().filter(
            invoice=invoice, status=RefundStatus.COMPLETED
        ).order_by("id").values_list("amount", flat=True)
    )
    return collectible(invoice) - paid + refunded - settled_invoice_credit(invoice_id=invoice.id)


def reconcile_invoice_settlement_balance(*, invoice) -> Decimal:
    """Persist payer settlements/withholding in the locked invoice's canonical balance."""
    from apps.billing.models import InvoiceStatus

    balance = remaining_invoice_balance(invoice=invoice).quantize(Decimal("0.01"))
    if balance < Decimal("0.00"):
        raise NextCareApiError(
            code="INVOICE_SETTLEMENT_CREDIT_EXCEEDS_BALANCE",
            message="Completed payer credits exceed the canonical invoice balance.",
            status_code=409,
        )
    invoice.balance_due = balance
    if balance == Decimal("0.00"):
        invoice.status = InvoiceStatus.PAID
    elif balance < adjusted_net(invoice):
        invoice.status = InvoiceStatus.PART_PAID
    else:
        invoice.status = InvoiceStatus.FINAL
    invoice.save(update_fields=["balance_due", "status", "updated_at"])
    return balance


def build_finance_receivable_event_payload(
    *,
    event_id: uuid.UUID,
    claim,
    settlement,
    correlation_id: uuid.UUID,
    occurred_at_iso: str,
) -> dict:
    """Typed outbox schema published to Abhiram's BIL/PAY/FIN ledger consumers."""
    return {
        "event_id": str(event_id),
        "schema_version": 1,
        "source_module": "FR-INS",
        "settlement_id": str(settlement.id),
        "settlement_number": settlement.settlement_number,
        "claim_id": str(claim.id),
        "claim_number": claim.claim_number,
        "invoice_id": str(claim.invoice_id),
        "patient_id": str(claim.patient_id),
        "insurer_id": str(claim.insurer_id),
        "insurer_code": claim.insurer.insurer_code,
        "currency": "INR",
        "approved_amount": format(Decimal(settlement.approved_amount_snapshot), "f"),
        "settled_amount": format(Decimal(settlement.settled_amount), "f"),
        "tds_deducted_amount": format(Decimal(settlement.tds_deducted_amount), "f"),
        "disallowed_amount": format(Decimal(settlement.disallowed_amount), "f"),
        "patient_copay_amount": format(Decimal(settlement.patient_copay_amount), "f"),
        "payment_reference": settlement.payment_reference,
        "settlement_date": settlement.settlement_date.isoformat(),
        "occurred_at": occurred_at_iso,
        "correlation_id": str(correlation_id),
    }


def invoice_liability(invoice, outstanding):
    """Open claims stay outstanding. Never infer patient liability from a disputed claim."""
    from apps.government_schemes.models import GovSchemeClaim

    from .models import InsuranceClaim

    payer = Decimal("0.00")
    pending = False
    for model in (InsuranceClaim, GovSchemeClaim):
        for row in model.objects.filter(invoice_id=invoice.pk):
            if row.hospital_id != invoice.hospital_id or row.patient_id != invoice.patient_id:
                pending = True
            elif row.status == "settled":
                from .reversals import separated

                offset = separated("FR-INS" if model is InsuranceClaim else "FR-GOV", row)
                if offset and offset.payload["decision"] != "release_to_patient":
                    pending = True
            elif row.status == "approved":
                corrected = payer_note_balance(invoice,row)
                if corrected is None or corrected < 0:
                    pending = True
                else:
                    payer += corrected
            elif row.status not in ("settled", "draft"):
                from apps.billing.policy import terms

                evidence = terms(invoice.hospital_id, "claim_resolutions", row.pk)
                if not (row.status == "rejected" and evidence.get("decision") == "release_to_patient"
                        and evidence.get("claim") == row.claim_number and evidence.get("version") == row.version
                        and evidence.get("invoice") == str(invoice.pk) and evidence.get("reason")
                        and evidence.get("currency") == invoice.currency
                        and evidence.get("amount") == str(row.claimed_amount)):
                    pending = True
    unresolved = pending or payer < 0 or payer > outstanding
    return {"payer_due": str(payer), "patient_due": None if unresolved else str(outstanding - payer),
            "allocation_review": unresolved}


def patient_capacity(invoice):
    if invoice.billing_reviews.filter(kind="cancel", decision="approved").exists():
        from rest_framework.exceptions import ValidationError

        raise ValidationError("Approved cancellation awaits Finance reversal.")
    split = invoice_liability(invoice, invoice.balance_due)
    if split["allocation_review"]:
        from rest_framework.exceptions import ValidationError

        raise ValidationError("Resolve the open or disputed payer allocation before patient collection.")
    return Decimal(split["patient_due"])


def payer_balances(claims):
    """Apply reviewed corrections once per active balance entry, without rewriting claim approvals."""
    from apps.billing.entries import event_id
    from apps.integration.models import IntegrationOutbox
    from apps.payments.models import InvoiceBalanceEntry

    from .models import InsuranceClaim

    balances = {claim.pk: claim.receivable_amount for claim in claims}
    opened = {claim.pk: claim for claim in claims if claim.status == "approved"}
    if not opened:
        return balances
    active = InvoiceBalanceEntry.objects.filter(
        invoice_id__in={c.invoice_id for c in opened.values()}, decision="approved",
        kind__in=("credit", "debit"),
    ).exclude(pk__in=InvoiceBalanceEntry.objects.filter(
        decision="approved", kind="reversal", original_id__isnull=False,
        invoice_id__in={c.invoice_id for c in opened.values()},
    ).values("original_id"))
    entries = {row.pk: row for row in active}
    if not entries:
        return balances
    events = IntegrationOutbox.objects.filter(
        aggregate_type="billing_balance_entry", aggregate_id__in=entries,
        event_type="billing.balance.approved.v1",
    )
    evidence = {event.event_id: event.payload for event in events}
    by_invoice = {}
    for claim in opened.values():
        by_invoice.setdefault(claim.invoice_id, []).append(claim)
    for row in entries.values():
        payload = evidence.get(event_id(row.pk)) or {}
        allocation = payload.get("tax_allocation")
        for claim in by_invoice[row.invoice_id]:
            if (row.hospital_id != claim.hospital_id or not isinstance(allocation, dict)
                    or payload.get("hospital_id") != str(claim.hospital_id)
                    or payload.get("invoice_id") != str(row.invoice_id)
                    or payload.get("entry_id") != str(row.pk) or payload.get("kind") != row.kind
                    or payload.get("amount") != str(row.amount)):
                balances[claim.pk] = None
                continue
            target = allocation.get("payer")
            if target is None or balances[claim.pk] is None:
                continue
            if not isinstance(target, dict):
                balances[claim.pk] = None
                continue
            if target.get("claim") != str(claim.pk):
                continue
            source = "FR-INS" if isinstance(claim, InsuranceClaim) else "FR-GOV"
            if (target.get("source") != source or target.get("kind") != row.kind
                    or not isinstance(target.get("authorization"), str) or not target["authorization"].strip()
                    or type(target.get("version")) is not int or target["version"] != claim.version):
                balances[claim.pk] = None
                continue
            balances[claim.pk] += row.amount if row.kind == "debit" else -row.amount
    return balances


def report_balances(claims):
    amounts = payer_balances(claims)
    if any(value is None or value < 0 for value in amounts.values()):
        raise NextCareApiError(code="PAYER_ADJUSTMENT_REVIEW", status_code=409,
                               message="Reconcile payer corrections before reporting receivables.")
    return amounts


def payer_note_balance(invoice, claim):
    if (invoice.pk != claim.invoice_id or invoice.patient_id != claim.patient_id
            or invoice.hospital_id != claim.hospital_id):
        return None
    return payer_balances([claim])[claim.pk]
