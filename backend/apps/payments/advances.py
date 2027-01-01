import uuid
from decimal import Decimal

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import HospitalProfile
from apps.billing.access import request_hospital_id
from apps.billing.entries import Entries, authority, enforce_limit
from apps.billing.models import BillingReview, Invoice
from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.iam.models import PermissionAction

from .counters import active_counter
from .models import AdvanceCashMovement, Payment, PaymentMethod

COLLECT = "payments.advance.collected.v1"
PAYOUT = "payments.advance.refunded.v1"


def cash_event(row):
    name = PAYOUT if row.refund_id else COLLECT
    key = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{name}:{row.pk}"))
    metadata = {"method": row.method, "confirmation": row.confirmation} if row.method != "cash" else {}
    return {**metadata, "source_system": "FR-PAY", "event_type": name, "schema_version": 1,
            "hospital_id": str(row.session.hospital_id), "invoice_id": str(row.invoice_id),
            "event_id": key, "idempotency_key": key, "amount": str(row.amount),
            "reference": row.reference, "currency": row.session.currency, "counter_id": str(row.session_id),
            "kind": "advance_refund" if row.refund_id else "advance_collection",
            "receipt": row.refund.details["receipt"] if row.refund_id else receipt_id(row)}


def receipt_id(row):
    return ("CASH-" if row.method == "cash" else "TENDER-") + str(row.pk)


def confirm_tender(invoice, reference, method, amount, review):
    from apps.billing.provider import external_source

    records = external_source(invoice)
    if review:
        original = get_object_or_404(AdvanceCashMovement, session__hospital_id=invoice.hospital_id,
            invoice__patient_id=invoice.patient_id, pk=review.details["receipt"][7:], refund=None, method=method)
        source = records.get(original.reference) or {}
        if (source.get("evidence") != original.confirmation or source.get("confirmed") is not True
                or source.get("patient_id") != str(invoice.patient_id) or source.get("method") != method
                or source.get("amount") != str(original.amount) or source.get("currency") != invoice.currency
                or not isinstance(source.get("refunds", {}), dict)):
            raise ValidationError("Reconcile the original provider receipt first.")
        proof = source.get("refunds", {}).get(reference)
        status = "completed"
    else:
        proof = records.get(reference)
        status = "confirmed"
    if (not isinstance(proof, dict) or proof.get(status) is not True
            or proof.get("currency") != invoice.currency or proof.get("method") != method
            or proof.get("amount") != str(amount) or proof.get("patient_id") != str(invoice.patient_id)
            or any(str(proof.get(k) or "") != str(getattr(invoice, k) or "")
                   for k in ("encounter_id", "admission_id"))):
        raise ValidationError("Provider evidence pending or mismatched. Retry the same reference after confirmation.")
    evidence = serializers.CharField(max_length=180).run_validation(proof.get("evidence"))
    from apps.billing.models import BillingRelease
    if (AdvanceCashMovement.objects.filter(session__hospital_id=invoice.hospital_id, confirmation=evidence).exists()
            or BillingRelease.objects.filter(hospital_id=invoice.hospital_id, kind="receipt",
                payload__evidence=evidence).exclude(decision="rejected").exists()
            or Payment.objects.filter(invoice__hospital_id=invoice.hospital_id,
                transaction_reference=reference).exists()):
        raise ValidationError("Provider evidence already recorded.")
    return evidence


def deposits(invoice):
    rows = AdvanceCashMovement.objects.filter(
        session__hospital_id=invoice.hospital_id, invoice__hospital_id=invoice.hospital_id,
        invoice__patient_id=invoice.patient_id, refund=None,
    ).select_related("invoice", "session")
    return {receipt_id(row): {
        "confirmed": True, "method": row.method, "evidence": row.confirmation or str(row.pk),
        "amount": str(row.amount), "patient_id": str(invoice.patient_id),
        "currency": row.session.currency, "native": True,
        **{k: str(getattr(row.invoice, k)) for k in ("admission_id", "encounter_id")
           if getattr(row.invoice, k)},
    } for row in rows}


class CashAdvance(Entries):
    http_method_names = ["post", "options"]
    permission_map = {"POST": [("FR-PAY", "payment", PermissionAction.CREATE),
                               ("FR-BIL", "invoice", PermissionAction.UPDATE)]}
    audit_module_code = "FR-PAY"
    audit_resource_type = "AdvanceCashMovement"
    payout = False

    @transaction.atomic
    def post(self, request, invoice_id):
        hospital = request_hospital_id(request)
        HospitalProfile.objects.select_for_update().get(pk=hospital)
        invoice = get_object_or_404(Invoice.objects.select_for_update(), pk=invoice_id, hospital_id=hospital)
        reference = serializers.CharField(max_length=120).run_validation(request.data.get("reference"))
        method = serializers.ChoiceField(choices=PaymentMethod.values).run_validation(request.data.get("method", "cash"))
        review = None
        if self.payout:
            review = get_object_or_404(BillingReview, hospital_id=hospital, invoice=invoice,
                                       reference=reference, kind="advance_refund", decision="approved")
            if (review.reviewer_id == request.user.pk or review.details["receipt"] not in deposits(invoice)):
                raise PermissionDenied("A separate cashier and native deposit are required.")
            method = deposits(invoice)[review.details["receipt"]]["method"]
            amount = review.amount
            action = "pay_advance_refund"
        else:
            amount = serializers.DecimalField(max_digits=14, decimal_places=2,
                min_value=Decimal("0.01")).run_validation(request.data.get("amount"))
            action = "collect_advance"
        if action not in authority(invoice, request.user):
            raise PermissionDenied("Advance transaction authority required.")
        enforce_limit(invoice, request.user, action, amount)
        existing = AdvanceCashMovement.objects.filter(session__hospital_id=hospital, reference=reference).first()
        if self.payout and not existing and request.data.get("retry") is True:
            from django.utils import timezone

            from apps.integration.models import IntegrationOutbox

            from .refund_dispatch import EVENT, identity

            job = get_object_or_404(IntegrationOutbox.objects.select_for_update(), event_type=EVENT,
                event_id=identity(review), status="dead", payload__hospital_id=str(hospital))
            job.status = "pending"
            job.available_at = timezone.now()
            job.save(update_fields=["status", "available_at"])
            record_audit_event(request=request, actor_user=request.user, module_code="FR-PAY",
                action="payments.advance.retry", resource_type="BillingReview", resource_id=review.pk)
            return api_success({"reference": reference, "queued": True}, request=request)
        if existing:
            if (existing.method != method or existing.invoice_id != invoice.pk or existing.amount != amount
                    or existing.session.cashier_id != request.user.pk or existing.refund != review):
                raise ValidationError("Cash reference already used.")
            row = existing
        else:
            if not self.payout and invoice.status not in ("draft", "final", "part_paid"):
                raise ValidationError("Select a draft or outstanding invoice.")
            session = active_counter(invoice, request.user)
            confirmation = "" if method == "cash" else confirm_tender(invoice, reference, method, amount, review)
            if self.payout:
                from apps.billing.entries import receipts

                from .counters import summary

                ledger = receipts(invoice, register=True).get(review.details["receipt"])
                if (not ledger or not ledger["reconciled"] or Decimal(ledger["reserved"]) < amount
                        or (method == "cash" and Decimal(summary(session)["expected"]["cash"]) < amount)):
                    raise ValidationError("Check the reserved advance and available counter cash.")
            row = AdvanceCashMovement.objects.create(session=session,
                invoice=invoice, reference=reference, amount=amount, refund=review,
                method=method, confirmation=confirmation)
            from apps.integration.models import IntegrationOutbox

            if review and method != "cash":
                from .refund_dispatch import EVENT, identity

                IntegrationOutbox.objects.filter(event_id=identity(review), event_type=EVENT).update(
                    status="published", published_at=row.posted, last_error_code="")
            data = cash_event(row)
            IntegrationOutbox.objects.create(event_id=data["event_id"], event_type=data["event_type"],
                schema_version=1, aggregate_type="advance_cash", aggregate_id=row.pk, payload=data,
                occurred_at=row.posted, available_at=row.posted, correlation_id=data["event_id"])
            record_audit_event(request=request, actor_user=request.user, module_code="FR-PAY",
                               action="payments." + action, resource_type="AdvanceCashMovement",
                               resource_id=row.pk, after_snapshot={"reference": reference, "amount": str(amount)})
        return api_success({"reference": "OUT-" + str(row.pk) if self.payout else receipt_id(row)}, request=request)


class CashPayout(CashAdvance):
    payout = True
    permission_map = {"POST": [("FR-PAY", "refund", PermissionAction.UPDATE),
                               ("FR-BIL", "invoice", PermissionAction.UPDATE)]}
