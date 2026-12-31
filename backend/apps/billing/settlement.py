from decimal import Decimal

from django.db import transaction

from apps.payments.balance import collectible, movements

from .models import Invoice, InvoiceStatus


@transaction.atomic
def invoice_settlement(invoice):
    from apps.insurance.contracts import invoice_liability
    from apps.payments.services import _reconcile_invoice_net_and_outstanding

    if invoice.status not in (InvoiceStatus.FINAL, InvoiceStatus.PART_PAID, InvoiceStatus.PAID):
        return None
    current = Invoice.objects.select_for_update().get(pk=invoice.pk, hospital_id=invoice.hospital_id)
    collected, refunded, paid, outstanding = _reconcile_invoice_net_and_outstanding(
        invoice=invoice,
        payments=list(invoice.payments.all()),
        refunds=list(invoice.refunds.all()),
    )
    return {
        **{k: str(v) for k, v in movements(invoice).items()},
        **invoice_liability(current, outstanding),
        "claims": payer_positions(current),
        "collected": str(collected),
        "refunded": str(refunded),
        "paid": str(paid),
        "payer_credit": str(collectible(invoice) - paid - outstanding),
        "outstanding": str(outstanding),
        "reconciled": outstanding == current.balance_due == invoice.balance_due and outstanding >= Decimal("0"),
    }


def payer_positions(invoice):
    from apps.government_schemes.models import GovSchemeClaim
    from apps.insurance.models import InsuranceClaim, InsuranceEligibilityRecord

    scope = dict(hospital_id=invoice.hospital_id, patient_id=invoice.patient_id, invoice=invoice)
    rows = []
    for model in (InsuranceClaim, GovSchemeClaim):
        insurance = model is InsuranceClaim
        for claim in model.objects.filter(**scope):
            if insurance:
                if (claim.policy.hospital_id != invoice.hospital_id or claim.policy.patient_id != invoice.patient_id
                        or claim.insurer.hospital_id != invoice.hospital_id):
                    continue
                eligibility = InsuranceEligibilityRecord.objects.filter(
                    hospital_id=invoice.hospital_id, patient_id=invoice.patient_id, policy=claim.policy,
                    admission_id=claim.admission_id, encounter_id=claim.encounter_id,
                ).order_by("-checked_at").values_list("eligibility_status", flat=True).first()
                auth = claim.preauth
                payer = claim.insurer.name
                if claim.tpa_id and claim.tpa.hospital_id == invoice.hospital_id:
                    payer += " / " + claim.tpa.name
                reference = "…" + claim.policy.policy_number[-4:]
            else:
                if claim.beneficiary.hospital_id != invoice.hospital_id or claim.beneficiary.patient_id != invoice.patient_id:
                    continue
                eligibility = claim.beneficiary.verification_status
                auth = claim.authorization
                payer = "Government scheme"
                reference = str(claim.scheme_info_id)
            if auth and (auth.hospital_id != invoice.hospital_id or auth.patient_id != invoice.patient_id):
                auth = None
            from apps.finance.models import JournalEntry
            from apps.insurance.contracts import payer_note_balance
            from apps.insurance.reversals import model_for, separated

            corrected = payer_note_balance(invoice, claim) if claim.status == "approved" else claim.receivable_amount
            source = "FR-INS" if insurance else "FR-GOV"
            offset = separated(source, claim)
            paid = model_for(source).objects.filter(hospital_id=invoice.hospital_id, invoice=invoice, claim=claim).first()
            journal = JournalEntry.objects.filter(hospital_id=invoice.hospital_id, source_system=source,
                source_reference=str(paid.pk), status="posted").first() if paid else None
            rows.append({"source": source, "settlement": str(paid.pk) if paid else None,
                         "journal": str(journal.pk) if journal else None, "offset": offset.payload["decision"] if offset else None,
                         "id": str(claim.pk), "version": claim.version, "payer": payer, "reference": reference, "eligibility": eligibility,
                         "claim": claim.claim_number, "status": claim.status,
                         "authorization": auth.status if auth else None,
                         "preapproved": str(auth.approved_amount) if auth else None,
                         "claimed": str(claim.claimed_amount), "approved": str(claim.approved_amount),
                         "contribution": str(claim.patient_copay_amount if insurance else claim.patient_contribution_amount),
                         "disallowed": str(claim.disallowed_amount), "settled": "0.00" if offset else str(claim.settled_amount),
                         "receivable": str(corrected) if corrected is not None else "Reconcile"})
    return rows


def validate_resolution(hospital, key, values):
    from rest_framework import serializers
    from rest_framework.exceptions import ValidationError

    from apps.government_schemes.models import GovSchemeClaim
    from apps.insurance.models import InsuranceClaim

    invoice = Invoice.objects.select_for_update().filter(hospital_id=hospital,
        pk=serializers.UUIDField().run_validation(values["invoice"])).first()
    if not invoice or values["decision"] not in ("release_to_patient", "cancel_invoice"):
        raise ValidationError("A valid invoice and resolution are required.")
    matches = []
    for model in (InsuranceClaim, GovSchemeClaim):
        matches.extend(model.objects.select_for_update().filter(hospital_id=hospital,
            patient_id=invoice.patient_id, invoice=invoice, status="rejected",
            pk=serializers.UUIDField().run_validation(key), claim_number=values["claim"],
            settled_amount=0, receivable_amount=0))
    if (len(matches) != 1 or matches[0].version != values["version"]
            or str(matches[0].claimed_amount) != values["amount"] or values["currency"] != invoice.currency):
        raise ValidationError("Reload the latest rejected claim without live settlements.")
