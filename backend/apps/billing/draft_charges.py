"""Hospital-scoped draft eligibility and non-destructive line release."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.common.audit import record_audit_event
from apps.common.responses import api_success
from apps.iam.permissions import check_portal_permission

from .access import request_hospital_id
from .consolidation import authorize, context, editable, eligible, totals, trace
from .entries import Entries, authority
from .models import BillingChargeRequest, Invoice, InvoiceItem
from .services import recalculate_draft


class DraftCharges(Entries):
    audit_resource_type = "Invoice"

    def get(self, request, invoice_id):
        check_portal_permission(request, required_permissions=[("FR-BIL", "charge", "view")],
            allowed_workspaces=("billing",), allowed_role_codes=("R-10",),
            audit_module_code="FR-BIL", audit_resource_type="Invoice")
        hospital = request_hospital_id(request)
        invoice = get_object_or_404(Invoice, hospital_id=hospital, pk=invoice_id, status="draft")
        existing = list(BillingChargeRequest.objects.filter(hospital_id=hospital,
            invoice_items__invoice=invoice, invoice_items__is_active=True))
        candidates = BillingChargeRequest.objects.filter(hospital_id=hospital,
            patient_id=invoice.patient_id).select_related("tariff", "service__department").order_by("-performed_at", "pk")
        offset = serializers.IntegerField(min_value=0).run_validation(request.query_params.get("offset", 0))
        rows = []
        for charge in candidates[offset:offset + 50]:
            issue = ""
            try:
                editable(invoice)
                eligible(charge, hospital, invoice.patient_id, invoice.currency)
                combined = context(hospital, invoice.patient_id, [*existing, charge])
                if combined and "consolidate" not in authority(invoice, request.user):
                    raise ValidationError("Consolidation authority required.")
            except ValidationError as exc:
                issue = str(exc.detail[0] if isinstance(exc.detail, list) else exc.detail)
            rows.append({"id": str(charge.pk), "episode": charge.admission_id or charge.encounter_id,
                         "description": charge.description, "amount": charge.net_amount, "currency": charge.currency,
                         "performed": charge.performed_at, "reason": issue})
        record_audit_event(request=request, actor_user=request.user, module_code="FR-BIL",
            action="billing.draft.eligibility", resource_type="Invoice", resource_id=invoice.pk)
        return api_success(rows, request=request)

    @transaction.atomic
    def post(self, request, invoice_id):
        hospital = request_hospital_id(request)
        invoice = get_object_or_404(Invoice.objects.select_for_update(), hospital_id=hospital, pk=invoice_id)
        editable(invoice)
        if "consolidate" not in authority(invoice, request.user):
            raise PermissionDenied("Documented consolidation authority required.")
        reason = serializers.CharField(max_length=300).run_validation(request.data.get("reason"))
        key = serializers.UUIDField().run_validation(request.data.get("item"))
        items = list(InvoiceItem.objects.select_for_update().filter(invoice=invoice, is_active=True))
        item = next((i for i in items if i.pk == key), None)
        if not item or len(items) <= 1 or invoice.billing_reviews.filter(decision="approved").exists():
            raise ValidationError("Select an active line on an unapproved draft. Cancel the draft for the last line.")
        charges = BillingChargeRequest.objects.select_for_update().filter(hospital_id=hospital,
            patient_id=invoice.patient_id, currency=invoice.currency, status="invoiced", is_reversed=False,
            pk__in=[i.charge_request_id for i in items]).order_by("pk")
        by_id = {c.pk: c for c in charges}
        if len(by_id) != len(items):
            raise ValidationError("Reconcile draft source links first.")
        charge = by_id.pop(item.charge_request_id)
        remaining = list(by_id.values())
        combined = context(hospital, invoice.patient_id, remaining)
        authorize(combined, hospital, request.user, reason)
        before = totals(invoice)
        item.is_active = False
        item.save(update_fields=["is_active", "updated_at"])
        charge.status = "pending"
        charge.save(update_fields=["status", "updated_at"])
        invoice.encounter_id = None if combined else next((c.encounter_id for c in remaining if c.encounter_id), None)
        invoice.admission_id = None if combined else next((c.admission_id for c in remaining if c.admission_id), None)
        invoice.save(update_fields=["encounter_id", "admission_id", "updated_at"])
        recalculate_draft(invoice, [i for i in items if i.pk != key])
        record_audit_event(request=request, actor_user=request.user, module_code="FR-BIL",
            action="billing.draft.line_released", resource_type="Invoice", resource_id=invoice.pk,
            patient_id=invoice.patient_id, reason=reason, before_snapshot=before,
            after_snapshot={"item": str(key), "source": trace(charge), "totals": totals(invoice),
                            "consolidation": combined})
        return api_success({"released": str(key)}, request=request)
