from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import HospitalProfile
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.responses import api_success

from .access import request_hospital_id
from .corrections import cancel_final, cancellable, pending_ar
from .entries import Decision, Entries, authority, enforce_limit, receipts
from .models import BillingReview, Invoice
from .provider import confirmed


class RequestForm(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["cancel", "concession", "advance_refund"])
    reference = serializers.CharField(max_length=120)
    reason = serializers.CharField(max_length=300)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"), required=False)
    category = serializers.ChoiceField(choices=["staff", "hardship", "management", "insurance", "government"], required=False)
    evidence = serializers.CharField(max_length=120, required=False)
    charge = serializers.UUIDField(required=False)
    receipt = serializers.CharField(max_length=120, required=False)


def eligible(invoice, row):
    if row.kind == "cancel":
        cancellable(invoice, awaiting_reversal=True)
        ar = pending_ar(invoice)
        linked = str(ar.journal_entry_id) if ar else ""
        if row.details.get("journal", linked) != linked:
            raise ValidationError("Finance posting changed. Submit a new review.")
        if linked:
            row.details["journal"] = linked
        if invoice.net_amount != row.amount:
            raise ValidationError("The invoice amount changed.")
    elif row.kind == "concession":
        item = invoice.items.filter(is_active=True, charge_request_id=row.details["charge"]).first()
        configured = settings.BILLING_APPROVED_ALLOCATIONS.get(str(invoice.hospital_id), {}).get(str(invoice.pk), [])
        if any(row.details["charge"] in record.get("charges", {}) for record in configured):
            raise ValidationError("This service already has a configured allocation.")
        if (invoice.status != "draft" or not item or item.discount_amount
                or row.amount > (item.quantity * item.unit_price).quantize(Decimal("0.01"))
                or invoice.billing_reviews.filter(kind="concession",
                    details__charge=row.details["charge"]).exclude(pk=row.pk).exclude(decision="rejected").exists()):
            raise ValidationError("Select an unallocated draft line and a discount within its value.")
        from .policy import concession

        concession(invoice, row, item)
    else:
        ref = row.details["receipt"]
        if row.amount > Decimal(receipts(invoice, ignore_refund=row.reference).get(ref, "0")):
            raise ValidationError("Refund exceeds unallocated advance funds.")
        source = confirmed(invoice).get(ref, {})
        if ref.startswith(("CASH-", "TENDER-")):
            from apps.payments.models import AdvanceCashMovement

            if AdvanceCashMovement.objects.filter(session__hospital_id=invoice.hospital_id,
                                                   reference=row.reference).exists():
                raise ValidationError("Choose an unused cash refund reference.")
        evidence = source.get("refunds", {})
        proof = evidence.get(row.reference) if isinstance(evidence, dict) else None
        if not ref.startswith(("CASH-", "TENDER-")) and (not isinstance(proof, dict) or proof.get("completed") is not True
                or not source.get("method") or proof.get("method") != source["method"]
                or (source["method"] == "cash" and not proof.get("counter_reference"))
                or proof.get("amount") != str(row.amount) or not proof.get("evidence")):
            raise ValidationError("A matching completed Payments refund reference is required.")
        if row.reviewer_id:
            cap = settings.BILLING_POLICY.get(str(invoice.hospital_id), {}).get("refund_limits", {}).get(invoice.currency)
            limit = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal(0)).run_validation(cap)
            if row.amount > limit and "senior_refund" not in authority(invoice, row.reviewer):
                raise PermissionDenied("Senior refund approval required.")


class Reviews(Entries):
    audit_resource_type = "BillingReview"

    def get(self, request, invoice_id, review_id=None):
        invoice = get_object_or_404(Invoice, hospital_id=request_hospital_id(request), pk=invoice_id)
        actions = authority(invoice, request.user)
        kinds = ["concession"] if invoice.status == "draft" else ["cancel"] if invoice.status == "final" else []
        kinds.append("advance_refund")
        rows = invoice.billing_reviews.filter(hospital_id=invoice.hospital_id).order_by("-created_at")
        from apps.integration.models import IntegrationOutbox
        from apps.payments.advances import deposits
        from apps.payments.refund_dispatch import EVENT

        dispatch = {str(e.aggregate_id): {"state": e.status, "attempts": e.attempt_count,
                    "issue": e.last_error_code} for e in IntegrationOutbox.objects.filter(
                    event_type=EVENT, payload__hospital_id=str(invoice.hospital_id),
                    payload__invoice_id=str(invoice.pk))}
        local = deposits(invoice)
        result = [{"id": str(r.pk), "dispatch": dispatch.get(str(r.pk)), "method": local.get(r.details.get("receipt"), {}).get("method"), "reference": r.reference, "kind": r.kind,
                   "amount": str(r.amount), "reason": r.reason, "decision": r.decision,
                   "cash_due": r.kind == "advance_refund" and r.decision == "approved"
                   and r.details.get("receipt", "").startswith(("CASH-", "TENDER-")) and not hasattr(r, "advancecashmovement"),
                   "details": r.details, "decision_reason": r.decision_reason,
                   "can_review": r.decision == "pending" and r.maker_id != request.user.pk
                   and "review_" + r.kind in actions} for r in rows]
        record_audit_event(request=request, actor_user=request.user, action="billing.reviews.viewed",
                           module_code="FR-BIL", resource_type="Invoice", resource_id=invoice.pk,
                           outcome=AuditOutcome.SUCCESS)
        available = receipts(invoice) if "submit_advance_refund" in actions else {}
        for key, data in (confirmed(invoice) if "submit_advance_refund" in actions else {}).items():
            if (isinstance(data, dict) and data.get("confirmed") is True
                    and data.get("patient_id") == str(invoice.patient_id)
                    and data.get("currency") == invoice.currency and data.get("evidence")):
                available.setdefault(key, "0.00")
        return api_success({"rows": result, "kinds": [k for k in kinds if "submit_" + k in actions],
                            "receipts": available if "submit_advance_refund" in actions else {}},
                           request=request)

    @transaction.atomic
    def post(self, request, invoice_id, review_id=None):
        hospital = request_hospital_id(request)
        HospitalProfile.objects.select_for_update().get(pk=hospital)
        invoice = get_object_or_404(Invoice.objects.select_for_update(), pk=invoice_id, hospital_id=hospital)
        actions = authority(invoice, request.user)
        if review_id:
            row = get_object_or_404(BillingReview.objects.select_for_update(), hospital_id=hospital,
                                    invoice=invoice, pk=review_id)
            if row.maker_id == request.user.pk or "review_" + row.kind not in actions:
                raise PermissionDenied("An independent authorized reviewer is required.")
            form = Decision(data=request.data)
            form.is_valid(raise_exception=True)
            decision = form.validated_data["decision"]
            if row.decision != "pending":
                if (row.decision == decision and row.reviewer_id == request.user.pk
                        and row.decision_reason == form.validated_data["reason"]):
                    return api_success({"id": str(row.pk)}, request=request)
                raise ValidationError("Already decided.")
            row.decision = decision
            row.reviewer = request.user
            row.decision_reason = form.validated_data["reason"]
            row.decided_at = timezone.now()
            if decision == "approved":
                if "submit_" + row.kind not in authority(invoice, row.maker):
                    raise PermissionDenied("Submission authority expired.")
                enforce_limit(invoice, row.maker, "submit_" + row.kind, row.amount)
                enforce_limit(invoice, request.user, "review_" + row.kind, row.amount)
                eligible(invoice, row)
                if row.kind == "cancel" and not row.details.get("journal"):
                    cancel_final(invoice, row)
        else:
            form = RequestForm(data=request.data)
            form.is_valid(raise_exception=True)
            data = form.validated_data
            kind = data["kind"]
            if "submit_" + kind not in actions:
                raise PermissionDenied("No submission authority.")
            details = {}
            if kind == "concession":
                if not data.get("category") or not data.get("evidence"):
                    raise ValidationError("Concession category and evidence required.")
                details.update(category=data["category"], evidence=data["evidence"])
            if kind != "cancel":
                key = "charge" if kind == "concession" else "receipt"
                if key not in data or "amount" not in data:
                    raise ValidationError("Select the source and enter an amount.")
                details[key] = str(data[key])
            row = BillingReview(invoice=invoice, hospital_id=hospital, maker=request.user,
                                kind=kind, reason=data["reason"], reference=data["reference"],
                                amount=invoice.net_amount if kind == "cancel" else data["amount"],
                                details=details)
            existing = BillingReview.objects.filter(hospital_id=hospital, reference=row.reference).first()
            if existing:
                if kind == "concession":
                    row.details["approval"] = existing.details.get("approval")
                if all(getattr(row, k) == getattr(existing, k) for k in (
                        "invoice_id", "maker_id", "kind", "amount", "reason", "details")):
                    return api_success({"id": str(existing.pk)}, request=request)
                raise ValidationError("Reference already used.")
            if kind == "cancel" and invoice.billing_reviews.filter(kind=kind, decision__in=["pending", "approved"]).exists():
                raise ValidationError("Cancellation already pending.")
            enforce_limit(invoice, request.user, "submit_" + kind, row.amount)
            eligible(invoice, row)
        if row.kind == "advance_refund" and row.decision == "approved":
            from .entries import reconcile_wallet

            reconcile_wallet(invoice, row.details["receipt"], -row.amount)
        row.save()
        if row.kind == "advance_refund" and row.decision == "approved":
            from apps.payments.refund_dispatch import enqueue

            enqueue(row)
        record_audit_event(request=request, actor_user=request.user,
                           action=f"billing.{row.kind}.{row.decision}", module_code="FR-BIL",
                           resource_type="Invoice", resource_id=invoice.pk, outcome=AuditOutcome.SUCCESS,
                           after_snapshot={"review": str(row.pk), "reference": row.reference,
                                           "amount": str(row.amount), "status": invoice.status})
        return api_success({"id": str(row.pk), "decision": row.decision}, request=request)
