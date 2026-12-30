from datetime import date
from decimal import Decimal

from django.db import connection
from rest_framework.exceptions import ValidationError

from apps.finance.tax_engine import ROUNDINGS, number

from rest_framework import serializers
from rest_framework.views import APIView

from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.iam.models import PermissionAction
from apps.iam.permissions import PortalPermission

from .access import request_hospital_id
from .models import Invoice


def cumulative(invoice, binding, rules, result, prior, lock):
    spec = binding.get("cumulative")
    if not isinstance(spec, dict) or spec.get("subject") != "patient":
        raise ValidationError("An approved cumulative subject is required.")
    start = date.fromisoformat(spec["from"])
    end = date.fromisoformat(spec["until"])
    group = spec["group"].strip()
    if not group or not start <= invoice.billing_date <= end:
        raise ValidationError("Invalid cumulative period.")
    if group not in prior:
        if lock:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                               [f"billing-tax:{invoice.hospital_id}:{invoice.patient_id}"])
        value = number(spec["opening_base"])
        history = Invoice.objects.filter(
            hospital_id=invoice.hospital_id, patient_id=invoice.patient_id,
            billing_date__range=(start, end), currency=invoice.currency,
            finalized_at__isnull=False,
        ).exclude(status="cancelled").exclude(pk=invoice.pk)
        for day, snapshot in history.values_list("billing_date", "pricing_snapshot"):
            if not snapshot.get("lines"):
                raise ValidationError("Missing cumulative history.")
            for line in snapshot["lines"].values():
                part = line.get("cumulative")
                if part and part["group"] == group:
                    if day > invoice.billing_date or part["terms"] != spec:
                        raise ValidationError("Cumulative history requires reconciliation.")
                    value += Decimal(part["subject_amount"])
        prior[group] = (value, spec)
    before, original = prior[group]
    if original != spec:
        raise ValidationError("Ambiguous cumulative terms.")
    w = rules["withholding"]
    subject = Decimal(result[w["base"]])
    after = before + subject
    threshold = number(w["threshold"])
    if spec["mode"] == "excess":
        taxable = max(Decimal(0), after - max(before, threshold))
    elif spec["mode"] == "current_when_reached":
        taxable = subject if after >= threshold else Decimal(0)
    else:
        raise ValidationError("Unsupported cumulative treatment.")
    withheld = (taxable * number(w["rate"]) / 100).quantize(
        Decimal("0.01"), rounding=ROUNDINGS[rules["rounding"]])
    if withheld > Decimal(result["gross"]):
        raise ValidationError("Withholding exceeds the line total.")
    prior[group] = (after, spec)
    result.update(withheld=str(withheld), payable=str(Decimal(result["gross"]) - withheld))
    return {"group": group, "terms": spec, "subject_amount": str(subject),
            "before": str(before), "after": str(after)}


def breakdown(lines):
    groups = {}
    for line in lines.values():
        for label, value in line["components"].items():
            key = (label, line["rates"][label], line["treatment"])
            groups[key] = groups.get(key, Decimal("0.00")) + Decimal(value)
    return [{"component": k[0], "rate": k[1], "treatment": k[2], "amount": str(v)}
            for k, v in sorted(groups.items())]


def corrected_tax(invoice):
    from apps.integration.models import IntegrationInbox, IntegrationOutbox
    from .entries import event_id

    total = invoice.tax_amount
    for row in invoice.balance_entries.filter(decision="approved", hospital_id=invoice.hospital_id).select_related("original"):
        base = row.original if row.kind == "reversal" else row
        if base is None or base.invoice_id != invoice.pk:
            return None, "Invalid original adjustment"
        if base.kind == "advance":
            continue
        event = IntegrationOutbox.objects.filter(event_id=event_id(row.pk), aggregate_id=row.pk,
            event_type="billing.balance.approved.v1", payload__hospital_id=str(invoice.hospital_id),
            payload__invoice_id=str(invoice.pk)).first()
        details = event.payload.get("tax_allocation") if event else None
        line = invoice.pricing_snapshot.get("lines", {}).get(details.get("line_id")) if details else None
        if not line or line["policy_id"] != details.get("policy_id") or not details.get("approval_reference"):
            return None, "Review note evidence " + row.reference
        from apps.finance.billing_intake import CONSUMER, digest

        if not IntegrationInbox.objects.filter(consumer_name=CONSUMER, event_id=event.event_id,
                status="processed", payload_sha256=digest(event), payload__hospital_id=str(invoice.hospital_id)).exists():
            return None, "Finance receipt pending for " + row.reference
        tax = Decimal("0.00") if details["reverse_charge"] else sum(map(Decimal, details["components"].values()), Decimal("0.00"))
        if Decimal(details["base"]) + tax != row.amount:
            return None, "Reconcile tax components for " + row.reference
        total += tax * (-1 if base.kind == "credit" else 1) * (-1 if row.original_id else 1)
    return str(total), ""


class ExceptionsReport(APIView):
    permission_classes = [PortalPermission]
    required_permissions = [("FR-BIL", "invoice", PermissionAction.VIEW)]
    allowed_workspaces = ("billing",)
    allowed_role_codes = ("R-10",)

    def get(self, request):
        from .pricing import review

        hospital = request_hospital_id(request)
        start, end = [serializers.DateField().run_validation(request.query_params.get(k))
                      for k in ("start", "end")]
        if end < start:
            raise ValidationError("Invalid reporting period.")
        offset = serializers.IntegerField(min_value=0).run_validation(request.query_params.get("offset", 0))
        rows = Invoice.objects.filter(hospital_id=hospital, billing_date__range=(start, end)).exclude(
            status="cancelled").order_by("billing_date", "pk")[offset:offset + 26]
        data = []
        for invoice in list(rows)[:25]:
            snapshot = invoice.pricing_snapshot or {}
            issue = ""
            revised = None
            if invoice.status == "draft":
                preview = review(invoice, list(invoice.items.filter(is_active=True).select_related("charge_request__tariff")))
                issue = preview.get("message", "Draft awaiting finalization")
            elif not snapshot.get("lines"):
                issue = "Missing historical tax snapshot"
            elif snapshot["tax"] != str(invoice.tax_amount) or snapshot["net"] != str(invoice.net_amount):
                issue = "Invoice totals differ from snapshot"
            else:
                revised, issue = corrected_tax(invoice)
            data.append({"revised": revised, "id": str(invoice.pk), "number": invoice.invoice_number, "date": invoice.billing_date,
                         "tax": str(invoice.tax_amount), "issue": issue,
                         "withheld": snapshot.get("withheld"), "reverse": snapshot.get("reverse_tax")})
        record_audit_event(request=request, actor_user=request.user, module_code="FR-BIL",
                           action="billing.tax.reviewed", resource_type="HospitalProfile",
                           resource_id=hospital, outcome=AuditOutcome.SUCCESS,
                           after_snapshot={"start": str(start), "end": str(end), "offset": offset})
        return api_success({"rows": data, "more": len(rows) > 25}, request=request)
