"""Owner clearance is separate from posting a compensating Finance journal."""
import uuid

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.billing.access import request_hospital_id
from apps.billing.models import Invoice
from apps.billing.policy import terms
from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.finance.models import JournalEntry
from apps.integration.models import IntegrationInbox

CONSUMER = "billing.payer.reversal.v1"


def model_for(source):
    from apps.government_schemes.models import GovSchemeSettlement

    from .models import InsuranceSettlement

    return {"FR-INS": InsuranceSettlement, "FR-GOV": GovSchemeSettlement}[source]


def key(source, settlement):
    return uuid.uuid5(uuid.NAMESPACE_URL, f"{CONSUMER}:{source}:{settlement.pk}")


def offsets(source, hospital=None):
    rows = IntegrationInbox.objects.filter(consumer_name=CONSUMER, status="processed", payload__source=source)
    return rows.filter(payload__hospital=str(hospital)) if hospital else rows


def separated(source, claim):
    return offsets(source, claim.hospital_id).filter(payload__claim=str(claim.pk),
        payload__invoice=str(claim.invoice_id), payload__version=claim.version).first()


def resolve(source, settlement, invoice, journal):
    claim = settlement.claim
    release = terms(invoice.hospital_id, "settlement_offsets", settlement.pk)
    if (claim.status != "settled" or claim.hospital_id != invoice.hospital_id
            or claim.patient_id != invoice.patient_id or claim.invoice_id != invoice.pk
            or invoice.status not in ("final", "part_paid", "paid")
            or settlement.invoice_id != invoice.pk or settlement.hospital_id != invoice.hospital_id
            or settlement.finance_posting_status != "posted" or journal.status != "posted"
            or journal.hospital_id != invoice.hospital_id or journal.source_system != source
            or journal.source_reference != str(settlement.pk)
            or release.get("journal") != str(journal.pk) or release.get("version") != claim.version
            or release.get("claim") != str(claim.pk) or release.get("invoice") != str(invoice.pk)
            or release.get("amount") != str(settlement.settled_amount)
            or release.get("currency") != invoice.currency or not release.get("payer_evidence")
            or release.get("decision") not in ("release_to_patient", "cancel_invoice", "disputed")):
        raise ValidationError("Matching payer, settlement, journal and independent release evidence are required.")
    return {"source": source, "claim": str(claim.pk), "settlement": str(settlement.pk),
            "version": claim.version, "hospital": str(invoice.hospital_id), "invoice": str(invoice.pk),
            "journal": str(journal.pk), "approval": release["approval"], "decision": release["decision"],
            "amount": str(settlement.settled_amount), "payer_evidence": release["payer_evidence"]}


@transaction.atomic
def authorize(request, source, settlement_id):
    hospital = request_hospital_id(request)
    row = get_object_or_404(model_for(source), hospital_id=hospital, pk=settlement_id)
    journal = get_object_or_404(JournalEntry.objects.select_for_update(), hospital_id=hospital,
        source_system=source, source_reference=str(row.pk), status="posted")
    invoice = get_object_or_404(Invoice.objects.select_for_update(), pk=row.invoice_id, hospital_id=hospital)
    row = model_for(source).objects.select_for_update().select_related("claim").get(pk=row.pk)
    if request.user.pk == row.settled_by_id:
        raise PermissionDenied("An independent payer reviewer is required.")
    payload = resolve(source, row, invoice, journal)
    payload.update(reviewer=str(request.user.pk),
        reason=serializers.CharField(max_length=300).run_validation(request.data.get("reason")))
    event, created = IntegrationInbox.objects.get_or_create(consumer_name=CONSUMER, event_id=key(source,row),
        defaults={"event_type": "payer.offset.authorized.v1", "payload": payload,
                  "idempotency_key": str(key(source,row)), "status": "received"})
    if any(event.payload.get(k) != v for k,v in payload.items()):
        raise ValidationError("A different clearance exists for this settlement.")
    if created:
        record_audit_event(request=request, actor_user=request.user, action="settlement.offset.authorized",
            module_code=source, resource_type="Settlement", resource_id=row.pk, after_snapshot=payload)
    return api_success({"journal": str(journal.pk), "state": event.status}, request=request)


def check_reversal(original, actor, reversal=None, request=None):
    source = original.source_system
    if source not in ("FR-INS", "FR-GOV"):
        return
    row = get_object_or_404(model_for(source).objects.select_for_update().select_related("claim"),
        pk=original.source_reference, hospital_id=original.hospital_id)
    invoice = get_object_or_404(Invoice.objects.select_for_update(), pk=row.invoice_id, hospital_id=original.hospital_id)
    event = get_object_or_404(IntegrationInbox.objects.select_for_update(),
        consumer_name=CONSUMER, event_id=key(source,row), status="received")
    expected = resolve(source,row,invoice,original)
    if (any(event.payload.get(k) != v for k,v in expected.items())
            or actor.pk == row.settled_by_id or str(actor.pk) == event.payload["reviewer"]):
        raise PermissionDenied("A separate Finance actor and unchanged settlement clearance are required.")
    if reversal:
        from .contracts import reconcile_invoice_settlement_balance

        event.payload["reversal"] = str(reversal.pk)
        event.status = "processed"
        event.processed_at = timezone.now()
        event.save(update_fields=["payload","status","processed_at"])
        balance = reconcile_invoice_settlement_balance(invoice=invoice)
        record_audit_event(request=request, actor_user=actor, action="billing.payer.credit_reversed",
            module_code="FR-BIL", resource_type="Invoice", resource_id=invoice.pk,
            after_snapshot={"reversal": str(reversal.pk), "balance": str(balance)})
