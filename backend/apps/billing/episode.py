"""Live episode reconciliation. Never close a clinical admission from Billing."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.integration.models import IntegrationOutbox
from apps.payments.advances import deposits

from .access import request_hospital_id
from .clinical import missing_episode_charges
from .corrections import cancellable
from .entries import Entries, authority, receipts
from .models import BillingChargeRequest, BillingRelease, Invoice, InvoiceItem
from .provider import eligible
from .settlement import invoice_settlement


class Episode(Entries):
    http_method_names = ["get", "head", "options"]
    audit_resource_type = "Invoice"

    @transaction.atomic
    def get(self, request, invoice_id):
        hospital = request_hospital_id(request)
        invoice = get_object_or_404(Invoice, pk=invoice_id, hospital_id=hospital)
        scope = {"hospital_id": hospital, "patient_id": invoice.patient_id}
        from .consolidation import incomplete

        charges = list(BillingChargeRequest.objects.filter(**scope, pk__in=invoice.items.filter(
            is_active=True).values("charge_request_id")))
        admissions = {c.admission_id for c in charges if c.admission_id}
        encounters = {c.encounter_id for c in charges if c.encounter_id}
        if invoice.admission_id:
            admissions.add(invoice.admission_id)
        if invoice.encounter_id:
            encounters.add(invoice.encounter_id)
        if not admissions and not encounters:
            raise ValidationError("Resolve episode identity first.")
        episode = Q(admission_id__in=admissions) | Q(encounter_id__in=encounters, admission_id=None)
        linked = Invoice.objects.filter(**scope, items__is_active=True,
            items__charge_request__in=BillingChargeRequest.objects.filter(episode, **scope)).values("pk")
        invoices = Invoice.objects.select_for_update().filter(
            episode | Q(pk__in=linked), **scope).order_by("pk")
        issues = []
        bills = []
        totals = {k: Decimal("0.00") for k in ("net", "paid", "advance", "credit", "debit", "payer_credit",
                                             "outstanding", "patient_due", "payer_due")}
        for current in invoices:
            if current.status == "cancelled":
                continue
            bills.append({"id": str(current.pk), "number": current.invoice_number, "status": current.status})
            if current.currency != invoice.currency:
                issues.append("Separate currencies before reconciliation.")
                continue
            detail = invoice_settlement(current)
            if not detail:
                issues.append(f"Finish draft {current.invoice_number}.")
                continue
            if not detail["reconciled"] or detail["allocation_review"]:
                issues.append(f"Resolve payer or balance discrepancy on {current.invoice_number}.")
            if (current.billing_reviews.filter(decision="pending").exists()
                    or current.balance_entries.filter(decision="pending").exists()
                    or current.refunds.filter(status__in=["requested", "approved"]).exists()):
                issues.append(f"Complete pending decisions on {current.invoice_number}.")
            totals["net"] += current.net_amount
            for k in totals.keys() - {"net"}:
                totals[k] += Decimal(detail[k] or "0")
        pending = BillingChargeRequest.objects.filter(episode, **scope, is_reversed=False,
                                                       status__in=["pending", "on_hold_tariff"])
        if pending.exists() or missing_episode_charges(invoice, False) or incomplete(invoice, charges, False):
            issues.append("Review remaining or late clinical charges on a draft invoice.")
        registered = BillingRelease.objects.filter(hospital_id=hospital, kind="receipt",
            payload__patient_id=str(invoice.patient_id), decision="approved").values_list("reference", flat=True)
        if any(eligible(invoice, v) and k not in registered for k,v in deposits(invoice).items()):
            issues.append("Issue outstanding advance receipts.")
        capacity = None
        if set(authority(invoice, request.user)).intersection({"submit_advance","review_advance","review_advance_refund"}):
            ledger = receipts(invoice, register=True)
            if any(not v["reconciled"] or Decimal(v["reserved"]) for v in ledger.values()):
                issues.append("Reconcile advance reservations and payouts.")
            capacity = sum((Decimal(v["available"]) for v in ledger.values()), Decimal("0.00"))
        else:
            issues.append("An authorized cashier must review advances.")
        if totals["net"] + totals["debit"] - totals["credit"] - totals["paid"] - totals["advance"] - totals["payer_credit"] != totals["outstanding"]:
            issues.append("Episode postings do not reconcile.")
        balance = totals["patient_due"] - capacity if capacity is not None and not issues else None
        cancellation = "Only an outstanding final invoice can be cancelled."
        if invoice.billing_reviews.filter(kind="cancel", decision="approved").exists() and invoice.status == "final":
            issues.append("Finance reversal pending for approved cancellation.")
            balance = None
        if invoice.status == "final":
            try:
                cancellable(invoice)
                cancellation = "Eligible for independent cancellation review."
            except ValidationError as exc:
                cancellation = str(exc.detail[0])
        failures = IntegrationOutbox.objects.filter(payload__hospital_id=str(hospital),
            status="dead").filter(Q(payload__invoice_id__in=[r["id"] for r in bills]) |
                                  Q(payload__source_record__invoice_id__in=[r["id"] for r in bills])).values("event_type", "last_error_code")
        record_audit_event(request=request, actor_user=request.user, action="billing.episode.view",
            module_code="FR-BIL", resource_type="Invoice", resource_id=invoice.pk)
        from .note_tax import restored

        package_lines = [{"line": k, "reference": v["allocation"]["reference"],
                          "net": v["net"], "covered": v["allocation"].get("covered"),
                          "restored": str(restored(invoice,k))}
                         for k,v in invoice.pricing_snapshot.get("lines", {}).items()
                         if (v.get("allocation") or {}).get("kind") == "package"]
        # Provisional detail is separate from settled balances and never finalizes the episode.
        from django.utils import timezone

        statement = None
        if admissions or invoice.invoice_type == "ER":
            lines = InvoiceItem.objects.filter(
                invoice_id__in=[bill["id"] for bill in bills], invoice__hospital_id=hospital,
                invoice__patient_id=invoice.patient_id, invoice__currency=invoice.currency, is_active=True,
            ).filter(Q(charge_request__isnull=True) | Q(
                charge_request__hospital_id=hospital, charge_request__patient_id=invoice.patient_id,
            )).select_related("invoice", "charge_request").order_by("invoice__invoice_number", "line_number")
            detail_rows = []
            draft_net = Decimal("0.00")
            for item in lines:
                charge = item.charge_request
                if item.invoice.status == "draft":
                    draft_net += item.net_amount
                detail_rows.append({
                    "id": str(item.pk), "invoice": item.invoice.invoice_number, "status": item.invoice.status,
                    "service": item.service_code, "quantity": str(item.quantity), "net": str(item.net_amount),
                    "source": charge.source_module if charge else None,
                    "performed": charge.performed_at if charge else None,
                })
            statement = {
                "kind": "Emergency" if invoice.invoice_type == "ER" else "Inpatient",
                "as_of": timezone.now(), "currency": invoice.currency,
                "draft_net": str(draft_net), "lines": detail_rows,
            }
        return api_success({"interim": statement, "consolidation": invoice.pricing_snapshot.get("consolidation"), "packages": package_lines, "issues": issues, "invoices": bills, "cancellation": cancellation,
            "totals": {k: str(v) for k,v in totals.items()}, "available": str(capacity) if capacity is not None else None,
            "payable": str(max(balance, Decimal("0.00"))) if balance is not None else None,
            "unused": str(max(-balance, Decimal("0.00"))) if balance is not None else None,
            "pending": list(pending.values("id", "status", "service_code", "source_module", "performed_at")),
            "failures": list(failures)}, request=request)
