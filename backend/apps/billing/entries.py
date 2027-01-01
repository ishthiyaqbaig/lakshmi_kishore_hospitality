import uuid
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.views import APIView

from apps.administration.models import HospitalProfile
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission
from apps.insurance.contracts import (
    patient_capacity,
    reconcile_invoice_settlement_balance,
    remaining_invoice_balance,
)
from apps.integration.models import IntegrationInbox, IntegrationOutbox
from apps.payments.models import InvoiceBalanceEntry as Entry

from .access import request_hospital_id
from .models import Invoice
from .provider import confirmed


class Proposal(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["advance", "credit", "debit", "reversal"])
    reference = serializers.CharField(max_length=120)
    receipt = serializers.CharField(max_length=120, required=False, default="", allow_blank=True)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"), required=False)
    reason = serializers.CharField(max_length=300)
    original = serializers.UUIDField(required=False)


class Decision(serializers.Serializer):
    decision = serializers.ChoiceField(choices=["approved", "rejected"])
    reason = serializers.CharField(max_length=300)


def authority(invoice, user):
    config = settings.BILLING_FINANCIAL_AUTHORITIES.get(str(invoice.hospital_id), {})
    row = config.get(str(user.pk), {})
    if (not user.is_active or not isinstance(row, dict) or row.get("approved") is not True
            or not isinstance(row.get("reference"), str) or not row["reference"].strip()):
        return []
    try:
        active = date.fromisoformat(row["from"]) <= timezone.localdate() <= date.fromisoformat(row["until"])
    except (KeyError, TypeError, ValueError):
        return []
    if not active:
        return []
    return row.get("actions") if isinstance(row.get("actions"), list) else []


def enforce_limit(invoice, user, action, amount):
    config = settings.BILLING_FINANCIAL_AUTHORITIES[str(invoice.hospital_id)][str(user.pk)]
    limits = config.get("limits", {})
    limit = limits.get(action) if isinstance(limits, dict) else None
    if config.get("currency") != invoice.currency or not isinstance(limit, str):
        raise PermissionDenied("A documented authorization limit is required.")
    ceiling = serializers.DecimalField(max_digits=14, decimal_places=2).run_validation(limit)
    if amount > ceiling:
        raise PermissionDenied("This amount exceeds the documented authorization limit.")


def event_id(entry_id):
    return uuid.uuid5(uuid.NAMESPACE_URL, f"billing.balance.approved.v1:{entry_id}")


def emit_balance_entry(invoice, row, previous, tax_allocation):
    identity = event_id(row.pk)
    event_type = "billing.balance.approved.v1"
    IntegrationOutbox.objects.create(
        event_id=identity, event_type=event_type, schema_version=1,
        aggregate_type="billing_balance_entry", aggregate_id=row.pk,
        occurred_at=row.decided_at, available_at=row.decided_at, correlation_id=identity,
        payload={
            "event_id": str(identity), "schema_version": 1, "event_type": event_type,
            "source_system": "FR-BIL", "idempotency_key": str(identity),
            "hospital_id": str(invoice.hospital_id), "invoice_id": str(invoice.pk),
            "tax_allocation": tax_allocation,
            "entry_id": str(row.pk), "reference": row.reference, "kind": row.kind,
            "currency": invoice.currency, "amount": str(row.amount),
            "receipt": row.receipt or None, "balance_before": str(previous),
            "balance_after": str(invoice.balance_due), "approved_at": row.decided_at.isoformat(),
            "maker": str(row.maker_id), "reviewer": str(row.reviewer_id),
            "reversal_of_event_id": str(event_id(row.original_id)) if row.original_id else None,
        },
    )


def receipts(invoice, *, ignore_refund=None, register=False):
    result = {}
    for ref, data in confirmed(invoice).items():
        if (not isinstance(data, dict) or data.get("confirmed") is not True
                or data.get("patient_id") != str(invoice.patient_id)
                or data.get("currency") != invoice.currency or not data.get("evidence")):
            continue
        total = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01")).run_validation(data.get("amount"))
        used = Entry.objects.filter(hospital_id=invoice.hospital_id, receipt=ref,
                                    decision="approved")
        from .models import BillingReview

        refunds = dict(BillingReview.objects.filter(
            hospital_id=invoice.hospital_id, kind="advance_refund", decision="approved",
            details__receipt=ref,
        ).values_list("reference", "amount"))
        for key, proof in data.get("refunds", {}).items():
            if proof.get("completed") is True and key != ignore_refund:
                value = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01")).run_validation(proof.get("amount"))
                if refunds.setdefault(key, value) != value:
                    raise ValidationError("Refund evidence differs from the approved register.")
        reserved = Decimal("0.00")
        if data.get("native"):
            reserved = sum(BillingReview.objects.filter(hospital_id=invoice.hospital_id,
                kind="advance_refund", decision="approved", details__receipt=ref,
                advancecashmovement__isnull=True).values_list("amount", flat=True), Decimal("0.00"))
        provider_refunds = data.get("provider_refunds", {})
        if not isinstance(provider_refunds, dict):
            raise ValidationError("Provider refund evidence unavailable.")
        for reference, evidence in provider_refunds.items():
            if not isinstance(evidence, dict):
                raise ValidationError("Malformed refund evidence.")
            if evidence.get("completed") is True and (
                reference not in refunds or str(refunds[reference]) != evidence.get("amount")
            ):
                raise ValidationError("An external refund differs from the reserved amount. Reconcile before allocation.")
        refunded = sum(refunds.values())
        allocated = sum((-e.amount if e.kind == "reversal" else e.amount for e in used), Decimal("0.00"))
        remaining = total - refunded - allocated
        if register:
            result[ref] = {"received": str(total), "refunded": f"{refunded - reserved:.2f}", "reserved": str(reserved),
                           "allocated": str(allocated), "available": str(remaining),
                           "reconciled": remaining >= 0 and allocated >= 0}
        elif remaining > 0 and allocated >= 0:
            result[ref] = str(remaining)
    return result


def reconcile_wallet(invoice, reference, delta):
    """Mirror the reviewed receipt movement on a matching legacy wallet under the same lock."""
    from apps.payments.models import AdvanceDepositStatus, PatientAdvanceDeposit

    wallet = PatientAdvanceDeposit.objects.select_for_update().filter(
        hospital_id=invoice.hospital_id, receipt_number=reference
    ).first()
    if wallet is None:
        return
    data = confirmed(invoice).get(reference, {})
    register = receipts(invoice, register=True).get(reference)
    if (wallet.patient_id != invoice.patient_id or wallet.payment_method != data.get("method")
            or wallet.status not in (AdvanceDepositStatus.ACTIVE, AdvanceDepositStatus.EXHAUSTED)
            or not register or not register["reconciled"]
            or wallet.amount != Decimal(register["received"])
            or wallet.balance_remaining != Decimal(register["available"])):
        raise ValidationError("Reconcile the deposit with the confirmed receipt before approval.")
    remaining = wallet.balance_remaining + delta
    if not Decimal("0") <= remaining <= wallet.amount:
        raise ValidationError("This decision exceeds the available deposit.")
    wallet.balance_remaining = remaining
    wallet.status = AdvanceDepositStatus.ACTIVE if remaining else AdvanceDepositStatus.EXHAUSTED
    wallet.save(update_fields=["balance_remaining", "status", "updated_at"])


def audit(request, row):
    record_audit_event(
        request=request, actor_user=request.user, module_code="FR-BIL",
        action="billing.balance." + row.decision, outcome=AuditOutcome.SUCCESS,
        resource_type="InvoiceBalanceEntry", resource_id=row.pk,
        after_snapshot={"invoice": str(row.invoice_id), "kind": row.kind,
                        "reference": row.reference, "amount": str(row.amount),
                        "original": str(row.original_id) if row.original_id else None,
                        "authority": settings.BILLING_FINANCIAL_AUTHORITIES[str(row.hospital_id)][str(request.user.pk)]["reference"]},
    )


class Entries(APIView):
    permission_classes = [PortalPermission]
    permission_map = {
        "GET": [("FR-BIL", "invoice", PermissionAction.VIEW)],
        "HEAD": [("FR-BIL", "invoice", PermissionAction.VIEW)],
        "POST": [("FR-BIL", "invoice", PermissionAction.UPDATE)],
    }
    allowed_workspaces = ("billing",)
    allowed_role_codes = ("R-10",)
    audit_module_code = "FR-BIL"
    audit_resource_type = "InvoiceBalanceEntry"

    def invoice(self, request, invoice_id, lock=False):
        hospital = request_hospital_id(request)
        rows = Invoice.objects.filter(hospital_id=hospital, status__in=["final", "part_paid", "paid"])
        if lock:
            # Serialize allocations across invoices sharing a hospital receipt namespace.
            HospitalProfile.objects.select_for_update().get(pk=hospital)
            rows = rows.select_for_update()
        return get_object_or_404(rows, pk=invoice_id)

    def get(self, request, invoice_id, entry_id=None):
        invoice = self.invoice(request, invoice_id)
        actions = authority(invoice, request.user)
        entries = invoice.balance_entries.filter(hospital_id=invoice.hospital_id).order_by("-created_at")
        entries = list(entries)
        events = {event.aggregate_id: event.status for event in IntegrationOutbox.objects.filter(
            event_type="billing.balance.approved.v1", aggregate_type="billing_balance_entry",
            payload__hospital_id=str(invoice.hospital_id), aggregate_id__in=[e.pk for e in entries],
        )}
        receipts_by_event = dict(IntegrationInbox.objects.filter(
            consumer_name="finance.billing.changes.v1", payload__hospital_id=str(invoice.hospital_id),
            payload__invoice_id=str(invoice.pk), event_id__in=[event_id(e.pk) for e in entries],
        ).values_list("event_id", "status"))
        rows = [{"finance_receipt": receipts_by_event.get(event_id(e.pk)), "handoff": events.get(e.pk), "id": str(e.pk), "kind": e.kind, "reference": e.reference,
                 "receipt": e.receipt, "amount": str(e.amount), "reason": e.reason,
                 "decision": e.decision, "decision_reason": e.decision_reason,
                 "original": str(e.original_id) if e.original_id else None,
                 "can_review": e.maker_id != request.user.pk and e.decision == "pending"
                 and "review_" + e.kind in actions} for e in entries]
        record_audit_event(
            request=request, actor_user=request.user, module_code="FR-BIL",
            action="billing.balance.viewed", outcome=AuditOutcome.SUCCESS,
            resource_type="Invoice", resource_id=invoice.pk,
        )
        balances = receipts(invoice) if "submit_advance" in actions else {}
        available = sum(map(Decimal, balances.values()), Decimal("0.00"))
        from apps.insurance.contracts import invoice_liability

        patient = invoice_liability(invoice, invoice.balance_due)["patient_due"]
        return api_success({"entries": rows, "actions": actions,
                            "payable_after_advances": str(max(Decimal("0.00"), Decimal(patient) - available)) if patient else "Under review",
                            "unused_after_allocation": str(max(Decimal("0.00"), available - Decimal(patient))) if patient else "Under review",
                            "register": receipts(invoice, register=True) if any(
                                a in actions for a in ("submit_advance", "review_advance", "review_advance_refund")
                            ) else {},
                            "receipts": balances},
                           request=request)

    @transaction.atomic
    def post(self, request, invoice_id, entry_id=None):
        invoice = self.invoice(request, invoice_id, True)
        actions = authority(invoice, request.user)
        if invoice.billing_reviews.filter(kind="cancel", decision="approved").exists():
            raise ValidationError("Finish the Finance reversal before changing this invoice.")
        entries = invoice.balance_entries.filter(hospital_id=invoice.hospital_id)
        if entry_id:
            row = get_object_or_404(entries.select_for_update(), pk=entry_id)
            if row.maker_id == request.user.pk or "review_" + row.kind not in actions:
                raise PermissionDenied("Independent authorized review required.")
            form = Decision(data=request.data)
            form.is_valid(raise_exception=True)
            data = form.validated_data
            if row.decision != "pending":
                if (row.reviewer_id == request.user.pk and row.decision == data["decision"]
                        and row.decision_reason == data["reason"]):
                    return api_success({"id": str(row.pk)}, request=request)
                raise ValidationError("This entry has already been decided.")
            row.decision = data["decision"]
            row.reviewer = request.user
            row.decision_reason = data["reason"]
            row.decided_at = timezone.now()
            if row.decision == "approved":
                if "submit_" + row.kind not in authority(invoice, row.maker):
                    raise ValidationError("The original submission authority is no longer active.")
                enforce_limit(invoice, row.maker, "submit_" + row.kind, row.amount)
                enforce_limit(invoice, request.user, "review_" + row.kind, row.amount)
                if remaining_invoice_balance(invoice=invoice) != invoice.balance_due:
                    raise ValidationError("Reconcile the invoice before approval.")
                if row.kind == "advance" and row.amount > Decimal(receipts(invoice).get(row.receipt, "0")):
                    raise ValidationError("Advance no longer available.")
                if (row.kind == "advance"
                    and row.amount < min(patient_capacity(invoice), Decimal(receipts(invoice)[row.receipt]))
                    and "override_advance" not in authority(invoice, row.maker)):
                    raise PermissionDenied("Allocation override authority required.")
                change = row.amount if row.kind in ("credit", "advance") else -row.amount
                if row.kind == "reversal":
                    change = row.amount if row.original.kind == "debit" else -row.amount
                from .note_tax import allocation

                tax_allocation = allocation(invoice, row)
                payer_note = (tax_allocation or {}).get("payer")
                if payer_note:
                    from apps.insurance.reversals import model_for

                    model = model_for(payer_note["source"])._meta.get_field("claim").related_model
                    if not model.objects.select_for_update().filter(hospital_id=invoice.hospital_id,
                            invoice=invoice, pk=payer_note["claim"], status="approved",
                            version=payer_note["version"]).exists():
                        raise ValidationError("Resolve payer settlement before changing this note.")
                if change > 0 and not payer_note and change > patient_capacity(invoice):
                    raise ValidationError("Resolve payer allocation before reducing its receivable.")
                if not 0 <= invoice.balance_due - change < Decimal("1000000000000"):
                    raise ValidationError("Entry would exceed the permitted balance range.")
            if row.decision == "approved" and row.receipt:
                reconcile_wallet(invoice, row.receipt, -row.amount if row.kind == "advance" else row.amount)
            row.save()
            if row.decision == "approved":
                previous = invoice.balance_due
                balance = reconcile_invoice_settlement_balance(invoice=invoice)
                emit_balance_entry(invoice, row, previous, tax_allocation)
                if payer_note:
                    from apps.insurance.contracts import invoice_liability

                    if invoice_liability(invoice, balance)["allocation_review"]:
                        raise ValidationError("Payer change leaves unresolved receivables.")
                if balance >= Decimal("1000000000000"):
                    raise ValidationError("Invoice balance exceeds precision.")
        else:
            row = submit_entry(request, invoice, request.data)
        if entry_id:
            audit(request, row)
        return api_success({"id": str(row.pk), "decision": row.decision}, request=request)


def submit_entry(request, invoice, payload):
    # Caller holds the hospital and invoice locks.
    actions = authority(invoice, request.user)
    entries = invoice.balance_entries.filter(hospital_id=invoice.hospital_id)
    if invoice.billing_reviews.filter(kind="cancel", decision="approved").exists():
        raise ValidationError("Finish the Finance reversal before changing this invoice.")
    form = Proposal(data=payload)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    kind = data["kind"]
    if "submit_" + kind not in actions:
        raise PermissionDenied("No active authority for this entry.")
    if kind == "reversal":
        origin = get_object_or_404(entries.filter(decision="approved").exclude(kind="reversal"),
                                   pk=data.pop("original", None))
        data.update(original=origin, amount=origin.amount, receipt=origin.receipt)
    elif kind == "advance" and "amount" not in data and "original" not in data:
        prior = entries.filter(kind="advance", reference=data["reference"], maker=request.user,
                               receipt=data["receipt"], reason=data["reason"]).first()
        if prior:
            return prior
        data["amount"] = min(patient_capacity(invoice), Decimal(receipts(invoice).get(data["receipt"], "0")))
        if data["amount"] <= 0:
            raise ValidationError("No advance balance available to allocate.")
    elif "original" in data or "amount" not in data or (kind == "advance") != bool(data["receipt"]):
        raise ValidationError("Provide an amount and select a receipt only for advances.")
    existing = Entry.objects.filter(hospital_id=invoice.hospital_id, reference=data["reference"]).first()
    if existing:
        if (existing.invoice_id == invoice.pk and existing.maker_id == request.user.pk
                and all(getattr(existing, k) == v for k, v in data.items())):
            return existing
        raise ValidationError("Reference already used.")
    if kind == "reversal" and entries.filter(original=origin).exclude(decision="rejected").exists():
        raise ValidationError("A reversal already exists.")
    if kind == "advance" and data["amount"] < min(patient_capacity(invoice), Decimal(receipts(invoice).get(data["receipt"], "0"))) and "override_advance" not in actions:
        raise PermissionDenied("An alternative allocation requires override authority and a reason.")
    if kind == "advance" and data["amount"] > Decimal(receipts(invoice).get(data["receipt"], "0")):
        raise ValidationError("Advance unavailable or insufficient.")
    if ((kind == "advance" and data["amount"] > patient_capacity(invoice))
            or (kind == "credit" and data["amount"] > invoice.balance_due)):
        raise ValidationError("Amount exceeds the outstanding balance.")
    enforce_limit(invoice, request.user, "submit_" + kind, data["amount"])
    row = Entry.objects.create(invoice=invoice, hospital_id=invoice.hospital_id,
                               maker=request.user, **data)
    audit(request, row)
    return row


class NoteDocument(Entries):
    from rest_framework.renderers import JSONRenderer

    from apps.common.pdf import PdfBinaryRenderer

    renderer_classes = [PdfBinaryRenderer, JSONRenderer]
    http_method_names = ["get", "head", "options"]

    def get(self, request, invoice_id, entry_id):
        from xml.sax.saxutils import escape

        from django.http import HttpResponse

        from apps.common.pdf import build_hospital_pdf_document

        from .pdf import _resolve_hospital_header

        invoice = self.invoice(request, invoice_id)
        row = get_object_or_404(Entry, pk=entry_id, invoice=invoice, hospital_id=invoice.hospital_id,
                                decision="approved")
        title, address = _resolve_hospital_header(invoice.hospital)
        event = IntegrationOutbox.objects.filter(event_id=event_id(row.pk),
            payload__hospital_id=str(invoice.hospital_id)).first()
        tax = event.payload.get("tax_allocation") if event else None
        summary = [("Adjustment", str(row.amount))]
        if tax:
            summary.append(("Base", tax["base"]))
            summary.extend((escape(k), escape(v)) for k, v in tax.get("particulars", {}).items())
            summary.extend((escape(name), value) for name, value in tax["components"].items())
            if tax["reverse_charge"]:
                summary.append(("Tax treatment", "Reverse charge"))
        elif row.kind in ("credit", "debit"):
            summary.append(("Tax allocation", "Pending Finance review"))
        content = build_hospital_pdf_document(
            hospital_name=title, hospital_lines=address, document_title=row.kind.upper() + " NOTE",
            document_number=escape(row.reference),
            metadata_rows=[("Invoice", escape(invoice.invoice_number)),
                           ("Approved", row.decided_at.isoformat()),
                           ("Original reference", escape(row.original.reference) if row.original else "-"),
                           ("Advance receipt", escape(row.receipt or "-"))],
            table_headers=["Reason", "Currency", "Amount"],
            table_rows=[[escape(row.reason), escape(invoice.currency), str(row.amount)]],
            col_widths_mm=[105, 30, 35],
            summary_rows=summary,
            notes=["Billing balance document. Statutory tax adjustments require separate approval."],
        )
        record_audit_event(request=request, actor_user=request.user, module_code="FR-BIL",
                           action="billing.note.downloaded", resource_type="InvoiceBalanceEntry",
                           resource_id=row.pk, outcome=AuditOutcome.SUCCESS)
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="note-{row.pk}.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response
