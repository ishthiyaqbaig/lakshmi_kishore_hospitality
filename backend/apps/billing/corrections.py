import uuid

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.finance.models import ReceivableInvoice
from apps.government_schemes.models import GovSchemeClaim, GovSchemeSettlement
from apps.insurance.models import InsuranceClaim, InsuranceSettlement
from apps.integration.models import IntegrationOutbox

from .models import BillingChargeRequest, Invoice, InvoiceItem


def cancellable(invoice, *, awaiting_reversal=False):
    from apps.finance.models import JournalEntry
    from apps.integration.models import IntegrationInbox

    ar = ReceivableInvoice.objects.select_for_update().filter(
        hospital_id=invoice.hospital_id, source_system="FR-BIL", source_reference=str(invoice.pk))
    from apps.insurance.reversals import separated

    from .policy import terms

    cleared = set()
    for model in (InsuranceClaim, GovSchemeClaim):
        for claim in model.objects.select_for_update().filter(invoice_id=invoice.pk):
            offset = separated("FR-INS" if model is InsuranceClaim else "FR-GOV", claim)
            if (claim.hospital_id == invoice.hospital_id and claim.patient_id == invoice.patient_id
                    and offset and offset.payload["decision"] == "cancel_invoice"):
                cleared.add(offset.payload["settlement"])
                continue
            resolution = terms(invoice.hospital_id, "claim_resolutions", claim.pk)
            if (claim.hospital_id != invoice.hospital_id or claim.patient_id != invoice.patient_id
                    or claim.status != "rejected" or claim.settled_amount or claim.receivable_amount
                    or resolution.get("decision") != "cancel_invoice" or resolution.get("version") != claim.version
                    or resolution.get("invoice") != str(invoice.pk) or resolution.get("claim") != claim.claim_number
                    or not resolution.get("reason")):
                raise ValidationError("Resolve linked claims before cancellation.")
    if (invoice.status != "final" or invoice.balance_due != invoice.net_amount
            or invoice.payments.exclude(status="refunded").exists()
            or invoice.refunds.exclude(status__in=["completed", "rejected"]).exists()
            or invoice.balance_entries.filter(decision="pending").exists()
            or invoice.balance_entries.filter(decision="approved").exclude(kind="reversal").exclude(
                pk__in=invoice.balance_entries.filter(kind="reversal", decision="approved").values("original_id")).exists()
            or any(model.objects.filter(invoice_id=invoice.pk).exclude(pk__in=cleared).exists() for model in (
                InsuranceSettlement, GovSchemeSettlement))):
        raise ValidationError("Resolve payments, notes and claims before cancellation.")
    if awaiting_reversal and ar.count() == 1 and ar.filter(
            status__in=["posted", "overdue"], journal_entry__status="posted",
            journal_entry__hospital_id=invoice.hospital_id).exists():
        if ar.get().allocations.filter(reversed_at=None).exists():
            raise ValidationError("Reverse all AR allocations first.")
    elif ar.exists() and (ar.count() != 1 or not ar.filter(status="cancelled",
            journal_entry__reversal_entry__status="posted", journal_entry__hospital_id=invoice.hospital_id,
            journal_entry__reversal_entry__hospital_id=invoice.hospital_id).exists()):
        raise ValidationError("Reverse the original Finance receivable first.")
    if invoice.payments.exists() or invoice.balance_entries.filter(decision="approved").exists():
        from apps.insurance.contracts import remaining_invoice_balance

        if remaining_invoice_balance(invoice=invoice) != invoice.net_amount:
            raise ValidationError("Refunds and adjustments do not offset.")
        changes = IntegrationOutbox.objects.filter(payload__hospital_id=str(invoice.hospital_id),
            payload__invoice_id=str(invoice.pk), event_type__in=["payments.receipt.completed.v1",
            "payments.refund.completed.v1", "billing.balance.approved.v1"])
        if changes.count() != (invoice.payments.count() + invoice.refunds.filter(status="completed").count()
                               + invoice.balance_entries.filter(decision="approved").count()):
            raise ValidationError("Missing downstream event evidence.")
        for change in changes:
            if not IntegrationInbox.objects.filter(event_id=change.event_id, consumer_name="finance.billing.changes.v1",
                    status="processed", payload__hospital_id=str(invoice.hospital_id)).exists():
                raise ValidationError("Finance acknowledgement required for every offset.")
            from apps.finance.billing_intake import PAY, allocated_payment

            if change.event_type == PAY and allocated_payment(change, invoice.hospital_id):
                raise ValidationError("Reverse the receipt allocation before cancellation.")
            if JournalEntry.objects.filter(hospital_id=invoice.hospital_id, source_system="FR-FIN-BILLING",
                    source_reference=str(change.event_id)).exclude(reversal_entry__status="posted").exists():
                raise ValidationError("Reconcile outstanding Finance journals first.")
    if any(line.get("cumulative") for line in invoice.pricing_snapshot.get("lines", {}).values()):
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                           [f"billing-tax:{invoice.hospital_id}:{invoice.patient_id}"])
        if Invoice.objects.filter(hospital_id=invoice.hospital_id, patient_id=invoice.patient_id,
                                  finalized_at__gt=invoice.finalized_at).exclude(status="cancelled").exists():
            raise ValidationError("Review later withholding snapshots before cancellation.")
    event = IntegrationOutbox.objects.select_for_update().filter(
        aggregate_type="billing_invoice", aggregate_id=invoice.pk,
        event_type="billing.invoice.finalized.v1", payload__hospital_id=str(invoice.hospital_id),
    ).first()
    if event and ar.exists() and event.status == "published" and IntegrationInbox.objects.filter(
            consumer_name="finance.billing.receivable.v1", event_id=event.event_id, status="processed").exists():
        return event
    if not event or event.status != "pending" or event.attempt_count or event.published_at:
        raise ValidationError("Finance delivery must be reconciled before cancellation.")
    return event


def cancel_final(invoice, review):
    event = cancellable(invoice)
    items = InvoiceItem.objects.select_for_update().filter(invoice=invoice, is_active=True)
    ids = list(items.values_list("charge_request_id", flat=True))
    charges = BillingChargeRequest.objects.select_for_update().filter(
        pk__in=ids, hospital_id=invoice.hospital_id, patient_id=invoice.patient_id,
        status="invoiced", is_reversed=False,
    ).order_by("pk")
    if not ids or len(list(charges)) != len(ids):
        raise ValidationError("Charge history must be reconciled first.")
    now = timezone.now()
    invoice.package_uses.filter(released_at__isnull=True).update(released_at=now)
    items.update(is_active=False, updated_at=now)
    charges.update(status="pending", updated_at=now)
    invoice.status = "cancelled"
    invoice.balance_due = 0
    invoice.cancelled_by = review.reviewer
    invoice.cancel_reason = review.reason
    invoice.cancelled_at = now
    invoice.save(update_fields=["status", "balance_due", "cancelled_by", "cancel_reason",
                                "cancelled_at", "updated_at"])
    delivered = event.status == "published"
    if not delivered:
        event.status = "dead"
        event.last_error_code = "CANCELLED_BEFORE_DELIVERY"
        event.save(update_fields=["status", "last_error_code"])
    identity = uuid.uuid5(uuid.NAMESPACE_URL, f"billing.invoice.cancelled.v1:{invoice.pk}")
    IntegrationOutbox.objects.create(
        event_type="billing.invoice.cancelled.v1", event_id=identity,
        aggregate_type="billing_invoice", aggregate_id=invoice.pk,
        occurred_at=now, available_at=now, correlation_id=event.correlation_id,
        payload={"event_type": "billing.invoice.cancelled.v1", "schema_version": 1,
                 "event_id": str(identity), "idempotency_key": str(identity),
                 "hospital_id": str(invoice.hospital_id), "invoice_id": str(invoice.pk),
                 "review_id": str(review.pk), "reversal_of_event_id": str(event.event_id),
                 "original_delivered": delivered},
    )


def pending_ar(invoice):
    return ReceivableInvoice.objects.filter(hospital_id=invoice.hospital_id, source_system="FR-BIL",
        source_reference=str(invoice.pk), status__in=["posted", "overdue"], journal_entry__status="posted").first()


def reversal_clearance(ar, actor):
    from rest_framework.exceptions import PermissionDenied

    from .entries import authority, enforce_limit
    from .models import BillingReview

    if ar.source_system != "FR-BIL":
        raise ValidationError("Use the source invoice credit or cancellation workflow.")
    invoice = Invoice.objects.select_for_update().get(pk=ar.source_reference, hospital_id=ar.hospital_id)
    review = BillingReview.objects.select_for_update().filter(hospital_id=ar.hospital_id,
        invoice=invoice, kind="cancel", decision="approved",
        details__journal=str(ar.journal_entry_id)).first()
    if (not review or review.amount != invoice.net_amount or ar.amount != review.amount
            or ar.currency != invoice.currency or actor.pk in (review.maker_id, review.reviewer_id)
            or review.maker_id == review.reviewer_id or not review.reviewer_id):
        raise PermissionDenied("Independent, approved Billing cancellation linked to this journal required.")
    for user, action in ((review.maker, "submit_cancel"), (review.reviewer, "review_cancel")):
        if action not in authority(invoice, user):
            raise PermissionDenied("Cancellation authority expired.")
        enforce_limit(invoice, user, action, review.amount)
    cancellable(invoice, awaiting_reversal=True)
    return invoice, review
