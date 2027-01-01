from datetime import date
from decimal import Decimal
from xml.sax.saxutils import escape

from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import HospitalProfile
from apps.audit.models import AuditOutcome
from apps.common.audit import record_audit_event
from apps.common.pdf import build_hospital_pdf_document
from apps.common.responses import api_success

from .access import request_hospital_id
from .entries import Decision, Entries, NoteDocument, authority, enforce_limit
from .models import BillingRelease, Invoice
from .pdf import _resolve_hospital_header
from .provider import evidence


class Component(serializers.Serializer):
    service = serializers.CharField(max_length=60)
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal("0.001"))
    price = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal(0))


class Package(serializers.Serializer):
    code = serializers.CharField(max_length=60)
    scope = serializers.CharField(max_length=150)
    eligibility = serializers.CharField(max_length=300)
    exclusions = serializers.CharField(max_length=1000)
    extras = serializers.CharField(max_length=300)
    cancellation = serializers.CharField(max_length=300)
    refunds = serializers.CharField(max_length=300)
    name = serializers.CharField(max_length=100)
    version = serializers.CharField(max_length=32)
    payer = serializers.CharField(max_length=40)
    start = serializers.DateField()
    end = serializers.DateField()
    price = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal(0))
    services = Component(many=True, allow_empty=False)


def resolved(invoice, kind, reference, data):
    if kind == "withdrawal":
        from .packages import active_enrollments

        selection = get_object_or_404(active_enrollments(invoice), reference=data.get("selection"))
        if invoice.status != "draft":
            raise ValidationError("Use a reviewed correction for a finalized package.")
        return {"selection": selection.reference, "invoice_id": str(invoice.pk),
                "price": selection.payload["price"], "currency": invoice.currency,
                "reason": serializers.CharField(max_length=300).run_validation(data.get("reason"))}
    if kind == "receipt":
        return evidence(invoice, reference)
    if kind == "package":
        form = Package(data=data)
        form.is_valid(raise_exception=True)
        values = form.validated_data
        parts = values["services"]
        excluded = {v.strip() for v in values["exclusions"].split(",") if v.strip()}
        if not excluded or excluded.intersection(p["service"] for p in parts):
            raise ValidationError("Record exclusions separately from included services.")
        if BillingRelease.objects.filter(hospital_id=invoice.hospital_id, kind="package",
                payload__code=values["code"], payload__version=values["version"]).exclude(
                reference=reference).exclude(decision="rejected").exists():
            raise ValidationError("Package code and version already registered.")
        if (values["start"] > values["end"] or len({p["service"] for p in parts}) != len(parts)
                or sum(p["price"] for p in parts) != values["price"]):
            raise ValidationError("Check validity, unique services and allocated package prices.")
        return {**form.data, "from": form.data["start"], "until": form.data["end"],
                "invoice_type": invoice.invoice_type, "currency": invoice.currency}
    if kind != "enrollment" or invoice.status != "draft":
        raise ValidationError("Select a draft invoice for package enrollment.")
    package = get_object_or_404(BillingRelease, hospital_id=invoice.hospital_id, kind="package",
                                reference=data.get("package"), decision="approved")
    terms = package.payload
    from .packages import enrollment

    proof = enrollment(invoice, package, reference)
    if (terms["invoice_type"] != invoice.invoice_type or terms["currency"] != invoice.currency
            or not date.fromisoformat(terms["from"]) <= invoice.billing_date <= date.fromisoformat(terms["until"])
            or invoice.billing_reviews.filter(kind="concession").exclude(decision="rejected").exists()):
        raise ValidationError("Package incompatible with invoice context or concessions.")
    from .packages import allocated_services

    parts = allocated_services(invoice, package, reference)
    for part in parts:
        lines = invoice.items.filter(is_active=True, service_code=part["service"],
                                     charge_request__payer_category=terms["payer"])
        if lines.count() != 1 or lines.first().quantity < Decimal(part["quantity"]):
            raise ValidationError("Included service, quantity or payer mismatch.")
        line = lines.first()
        excess = line.quantity - Decimal(part["quantity"])
        if excess:
            from .policy import terms as approved_terms

            extra = approved_terms(invoice.hospital_id, "package_extras", line.charge_request_id)
            if (extra.get("enrollment") != reference or not extra.get("reason")
                    or extra.get("quantity") != str(excess) or extra.get("pricing") != "original_tariff"):
                raise ValidationError("Additional units require approved tariff evidence.")
    return {**proof, "invoice_id": str(invoice.pk), "patient_id": str(invoice.patient_id),
            "package": package.reference, "price": f'{sum(Decimal(part["price"]) for part in parts):.2f}', "currency": invoice.currency}


def scoped(invoice):
    from django.db.models import Q

    return BillingRelease.objects.filter(hospital_id=invoice.hospital_id).filter(
        Q(kind="package") | Q(kind="receipt", payload__patient_id=str(invoice.patient_id))
        | Q(kind__in=["enrollment", "withdrawal"], payload__invoice_id=str(invoice.pk)))


def log(request, invoice, action, row=None):
    record_audit_event(request=request, actor_user=request.user, module_code="FR-BIL",
                       action="billing.release." + action, resource_type="Invoice",
                       resource_id=invoice.pk, outcome=AuditOutcome.SUCCESS,
                       after_snapshot={"release": str(row.pk) if row else None})


class Releases(Entries):
    def get(self, request, invoice_id, release_id=None):
        invoice = get_object_or_404(Invoice, pk=invoice_id, hospital_id=request_hospital_id(request))
        actions = authority(invoice, request.user)
        rows = [{"id": str(r.pk), "kind": r.kind, "reference": r.reference, "state": r.decision,
                 "reason": r.reason, "terms": {k:v for k,v in r.payload.items() if k != "evidence"},
                 "review": r.decision == "pending" and r.maker_id != request.user.pk
                 and "review_" + r.kind in actions} for r in scoped(invoice).order_by("-created_at")]
        log(request, invoice, "view")
        from apps.payments.advances import deposits

        unused = {}
        if "submit_receipt" in actions:
            from .provider import eligible

            registered = set(scoped(invoice).filter(kind="receipt").exclude(decision="rejected").values_list("reference", flat=True))
            unused = {key: data["amount"] for key, data in deposits(invoice).items()
                      if key not in registered and eligible(invoice, data) and data["currency"] == invoice.currency}
        from .packages import active_enrollments

        return api_success({"actions": actions, "rows": rows, "cash": unused,
                            "active": list(active_enrollments(invoice).values_list("reference", flat=True))}, request=request)

    @transaction.atomic
    def post(self, request, invoice_id, release_id=None):
        hospital = request_hospital_id(request)
        HospitalProfile.objects.select_for_update().get(pk=hospital)
        invoice = get_object_or_404(Invoice.objects.select_for_update(), hospital_id=hospital, pk=invoice_id)
        actions = authority(invoice, request.user)
        if release_id:
            row = get_object_or_404(scoped(invoice).select_for_update(), pk=release_id)
            if row.maker_id == request.user.pk or "review_" + row.kind not in actions:
                raise PermissionDenied("Independent review required.")
            form = Decision(data=request.data)
            form.is_valid(raise_exception=True)
            if row.decision != "pending":
                raise ValidationError("Already reviewed.")
            row.decision = form.validated_data["decision"]
            row.reason = form.validated_data["reason"]
            row.reviewer = request.user
            row.decided_at = timezone.now()
            if row.decision == "approved":
                if "submit_" + row.kind not in authority(invoice, row.maker):
                    raise PermissionDenied("Submission authority expired.")
                if row.kind == "receipt" and row.reference.startswith(("CASH-", "TENDER-")):
                    from apps.payments.models import AdvanceCashMovement

                    if AdvanceCashMovement.objects.filter(pk=row.reference.split("-", 1)[1],
                            session__hospital_id=hospital, session__cashier=request.user).exists():
                        raise PermissionDenied("The original cashier cannot approve this receipt.")
                if resolved(invoice, row.kind, row.reference, row.payload) != row.payload:
                    raise ValidationError("Source changed. Reject and reconcile.")
                amount = Decimal(row.payload.get("price", row.payload.get("amount")))
                enforce_limit(invoice, row.maker, "submit_" + row.kind, amount)
                enforce_limit(invoice, request.user, "review_" + row.kind, amount)
        else:
            kind = serializers.ChoiceField(choices=["receipt", "package", "enrollment", "withdrawal"]).run_validation(request.data.get("kind"))
            if "submit_" + kind not in actions:
                raise PermissionDenied("Submission authority required.")
            ref = serializers.CharField(max_length=120).run_validation(request.data.get("reference"))
            if ref.startswith(("restored:", "slice:")):
                raise ValidationError("Reserved package consumption reference.")
            payload = resolved(invoice, kind, ref, request.data)
            enforce_limit(invoice, request.user, "submit_" + kind, Decimal(payload.get("price", payload.get("amount"))))
            if kind == "receipt" and BillingRelease.objects.filter(
                hospital_id=hospital, kind="receipt", payload__evidence=payload["evidence"]
            ).exclude(decision="rejected").exists():
                raise ValidationError("Payment evidence already registered.")
            if BillingRelease.objects.filter(hospital_id=hospital, kind=kind, reference=ref).exists():
                raise ValidationError("Reference already registered.")
            from .packages import active_enrollments

            if kind in ("enrollment", "withdrawal") and scoped(invoice).filter(
                    kind__in=["enrollment", "withdrawal"], decision="pending").exists():
                raise ValidationError("Review the existing request first.")
            if kind == "enrollment" and active_enrollments(invoice).exists():
                raise ValidationError("Package enrollment already exists.")
            row = BillingRelease(hospital_id=hospital, maker=request.user, kind=kind, reference=ref, payload=payload)
        row.save()
        log(request, invoice, row.decision, row)
        return api_success({"id": str(row.pk)}, request=request)


class AdvancePDF(NoteDocument):
    def get(self, request, invoice_id, release_id):
        invoice = get_object_or_404(Invoice, pk=invoice_id, hospital_id=request_hospital_id(request))
        row = get_object_or_404(scoped(invoice), pk=release_id, kind="receipt", decision="approved")
        name, address = _resolve_hospital_header(invoice.hospital)
        body = build_hospital_pdf_document(
            hospital_name=name, hospital_lines=address, document_title="ADVANCE RECEIPT",
            document_number=str(row.pk), metadata_rows=[("Issued", row.decided_at.isoformat()),
                ("Patient", str(invoice.patient_id))], table_headers=["Payment reference", "Amount"],
            table_rows=[[escape(row.reference), row.payload["amount"]]], col_widths_mm=[120, 50],
            summary_rows=[("Received", row.payload["currency"] + " " + row.payload["amount"])])
        log(request, invoice, "download", row)
        return HttpResponse(body, content_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="advance-{row.pk}.pdf"', "Cache-Control": "no-store"})
