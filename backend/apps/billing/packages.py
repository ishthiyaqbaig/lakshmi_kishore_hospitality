from datetime import date
from decimal import Decimal

from .models import BillingRelease


def enrollment(invoice, package, reference, *, lock=False):
    from rest_framework.exceptions import ValidationError

    from apps.government_schemes.models import GovSchemeAuthorization

    from .policy import terms

    policy = terms(invoice.hospital_id, "enrollments", reference)
    episode = invoice.admission_id or invoice.encounter_id
    if (not episode or policy.get("episode") != str(episode)
            or policy.get("patient") != str(invoice.patient_id)
            or policy.get("package") != package.reference or not package.payload.get("eligibility")
            or policy.get("eligible") is not True or not isinstance(policy.get("government"), bool)):
        raise ValidationError("Verified package eligibility for this patient and episode is required.")
    if policy["government"]:
        auth = GovSchemeAuthorization.objects.filter(
            hospital_id=invoice.hospital_id, patient_id=invoice.patient_id,
            authorization_number=policy.get("authorization"), package__package_code=package.payload["code"],
            package__hospital_id=invoice.hospital_id, package__is_active=True,
            package__approved_package_rate=Decimal(package.payload["price"]),
            beneficiary__hospital_id=invoice.hospital_id, beneficiary__patient_id=invoice.patient_id,
            beneficiary__is_active=True, beneficiary__valid_from__lte=invoice.billing_date,
            beneficiary__valid_to__gte=invoice.billing_date, status__in=["approved", "partially_approved"],
            approved_amount__gte=Decimal(package.payload["price"]),
        )
        if not auth.filter(**({"admission_id": episode} if invoice.admission_id else {"encounter_id": episode})).exists():
            raise ValidationError("Government package authorization missing or insufficient.")
    if "slices" in policy:
        import hashlib
        import json

        entitlement = policy.get("entitlement")
        if not isinstance(entitlement, str) or not entitlement.strip():
            raise ValidationError("A stable entitlement reference is required.")
        signature = hashlib.sha256(json.dumps(policy["slices"], sort_keys=True).encode()).hexdigest()
        related = BillingRelease.objects.filter(hospital_id=invoice.hospital_id, kind="enrollment",
            payload__entitlement=entitlement).exclude(decision="rejected").exclude(reference=reference)
        if related.exclude(payload__signature=signature, payload__package=package.reference,
                           payload__patient_id=str(invoice.patient_id), payload__episode=str(episode)).exists():
            raise ValidationError("Package allocation plan conflicts with previous enrollment.")
        extra = {"signature": signature, "entitlement": entitlement}
    else:
        extra = {}
    if policy.get("restore_from"):
        from apps.finance.billing_intake import CONSUMER, digest
        from apps.integration.models import IntegrationInbox, IntegrationOutbox
        from apps.payments.models import InvoiceBalanceEntry

        from .models import PackageUse

        rows = IntegrationOutbox.objects
        if lock:
            rows = rows.select_for_update()
        note = rows.filter(aggregate_type="billing_balance_entry", event_type="billing.balance.approved.v1",
            payload__hospital_id=str(invoice.hospital_id), payload__kind="credit",
            payload__reference=policy["restore_from"]).first()
        if not note or not InvoiceBalanceEntry.objects.filter(
            pk=note.aggregate_id, hospital_id=invoice.hospital_id, invoice__patient_id=invoice.patient_id,
            invoice_id=note.payload.get("invoice_id"), invoice__hospital_id=invoice.hospital_id,
            reference=policy["restore_from"], kind="credit", decision="approved",
        ).exists():
            raise ValidationError("Missing original cancellation credit.")
        adjustment = (note.payload.get("tax_allocation") or {}).get("package") or {}
        original = BillingRelease.objects.filter(hospital_id=invoice.hospital_id, kind="enrollment",
            payload__patient_id=str(invoice.patient_id), payload__invoice_id=note.payload["invoice_id"],
            payload__package=package.reference, decision="approved", reference=adjustment.get("reference")).first()
        if (not original or adjustment.get("action") != "cancel_units"
                or note.status != "published" or not note.published_at
                or not IntegrationInbox.objects.filter(consumer_name=CONSUMER, payload_sha256=digest(note),
                    payload__invoice_id=note.payload["invoice_id"],
                    event_id=note.event_id, status="processed", payload__hospital_id=str(invoice.hospital_id)).exists()
                or IntegrationOutbox.objects.filter(event_type="billing.balance.approved.v1",
                    payload__hospital_id=str(invoice.hospital_id),
                    payload__reversal_of_event_id=str(note.event_id)).exists()):
            raise ValidationError("Reconcile cancellation credit with Finance before reuse.")
        from .models import Invoice

        prior = Invoice.objects.filter(hospital_id=invoice.hospital_id, patient_id=invoice.patient_id,
            pk=note.payload["invoice_id"]).exclude(status="cancelled").first()
        if not prior or prior.pk == invoice.pk:
            raise ValidationError("A separate replacement invoice is required.")
        source = prior.items.filter(pk=adjustment.get("line"), is_active=True).first()
        if not source or prior.currency != invoice.currency:
            raise ValidationError("Original package line or currency does not match.")
        service = source.service_code
        parts = allocated_services(invoice, package, reference)
        if (len(parts) != 1 or parts[0]["service"] != service
                or Decimal(parts[0]["quantity"]) != Decimal(adjustment["units"])):
            raise ValidationError("Reissue exactly the released service and quantity.")
        token = "restored:" + str(note.event_id)
        if PackageUse.objects.filter(hospital_id=invoice.hospital_id, entitlement=token, released_at=None).exists():
            raise ValidationError("Cancellation credit already consumed.")
        extra["restored"] = token
    return {**extra, "episode": str(episode), "approval": policy["approval"], "government": policy["government"],
            "authorization": policy.get("authorization")}


def allocated_services(invoice, package, reference):
    """Only consume explicit slices. Never infer prorated prices or split entitlements."""
    from rest_framework import serializers
    from rest_framework.exceptions import ValidationError

    from .policy import terms

    release = terms(invoice.hospital_id, "enrollments", reference)
    parts = package.payload["services"]
    if release.get("restore_from"):
        replacement = release.get("replacement")
        if not isinstance(replacement, dict) or not replacement.get("service") or "slices" in release:
            raise ValidationError("Use a single explicit replacement service.")
        quantity = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))
        amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0"))
        return [{"service": replacement["service"], "quantity": str(quantity.run_validation(replacement.get("quantity"))),
                 "price": str(amount.run_validation(replacement.get("price")))}]
    if "slices" not in release:
        return parts
    slices = release["slices"]
    if not isinstance(slices, dict) or not slices or not release.get("entitlement"):
        raise ValidationError("Missing package consumption plan.")
    from .models import Invoice, InvoiceStatus

    # Only allocate across real invoices of the same hospital, patient and episode.
    if not all(isinstance(key, str) for key in slices):
        raise ValidationError("Expected invoice identifiers for package slices.")
    keys = {str(serializers.UUIDField().run_validation(key)) for key in slices}
    scoped = Invoice.objects.filter(
        pk__in=keys, hospital_id=invoice.hospital_id, patient_id=invoice.patient_id,
        admission_id=invoice.admission_id, encounter_id=invoice.encounter_id,
        invoice_type=invoice.invoice_type, currency=invoice.currency,
    ).exclude(status=InvoiceStatus.CANCELLED)
    if set(slices) != {str(pk) for pk in scoped.values_list("pk", flat=True)}:
        raise ValidationError("Package slices require matching live invoices in this episode.")
    planned = {item["service"]: item for item in parts}
    if len(planned) != len(parts):
        raise ValidationError("Package services must be unique.")
    totals = {code: [Decimal(0), Decimal(0)] for code in planned}
    quantity = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))
    price = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0"))
    for values in slices.values():
        if not isinstance(values, list) or not values:
            raise ValidationError("Invalid package slice.")
        seen = set()
        for part in values:
            if not isinstance(part, dict) or not isinstance(part.get("service"), str) or part["service"] not in planned:
                raise ValidationError("Unknown included service.")
            if part["service"] in seen:
                raise ValidationError("Duplicate service in a package slice.")
            seen.add(part["service"])
            amount = totals[part["service"]]
            amount[0] += quantity.run_validation(part.get("quantity"))
            amount[1] += price.run_validation(part.get("price"))
            if not isinstance(part.get("quantity"), str) or not isinstance(part.get("price"), str):
                raise ValidationError("Use exact decimal strings for package units and prices.")
    if any(totals[k] != [Decimal(v["quantity"]), Decimal(v["price"])] for k,v in planned.items()):
        raise ValidationError("Package quantities and prices must reconcile across invoices.")
    selected = slices.get(str(invoice.pk))
    if not selected or len({part["service"] for part in selected}) != len(selected):
        raise ValidationError("A unique approved allocation is required for this invoice.")
    return selected


def active_enrollments(invoice):
    removed = BillingRelease.objects.filter(hospital_id=invoice.hospital_id, kind="withdrawal",
        decision="approved", payload__invoice_id=str(invoice.pk))
    return BillingRelease.objects.filter(hospital_id=invoice.hospital_id, kind="enrollment",
        decision="approved", payload__invoice_id=str(invoice.pk)).exclude(
            reference__in=[row.payload["selection"] for row in removed])


def matched_package(invoice, items, *, lock=False):
    selections = list(active_enrollments(invoice)[:2])
    if len(selections) > 1:
        raise ValueError("Multiple approved package enrollments require review.")
    selection = selections[0] if selections else None
    if not selection:
        return []
    package = BillingRelease.objects.filter(
        hospital_id=invoice.hospital_id, kind="package",
        decision="approved", reference=selection.payload["package"],
    ).first()
    if not package:
        raise ValueError("Missing approved package.")
    data = package.payload
    proof = enrollment(invoice, package, selection.reference, lock=lock)
    if selection.payload.get("restored") != proof.get("restored") or any(selection.payload.get(k) != v for k, v in proof.items()):
        raise ValueError
    parts = allocated_services(invoice, package, selection.reference)
    included = {part["service"] for part in data["services"]}
    if any(i.service_code in included - {part["service"] for part in parts} for i in items):
        raise ValueError
    excluded = {value.strip() for value in data["exclusions"].split(",")}
    from .policy import terms

    for item in items:
        if item.service_code not in included | excluded:
            extra = terms(invoice.hospital_id, "package_extras", item.charge_request_id)
            if extra.get("enrollment") != selection.reference or not extra.get("reason"):
                raise ValueError
    if (selection.payload["patient_id"] != str(invoice.patient_id)
            or data["currency"] != invoice.currency or data["invoice_type"] != invoice.invoice_type
            or not date.fromisoformat(data["from"]) <= invoice.billing_date <= date.fromisoformat(data["until"])):
        raise ValueError
    charges = {}
    for spec in parts:
        if sum(i.service_code == spec["service"] for i in items) != 1:
            raise ValueError
        matching = [i for i in items if i.service_code == spec["service"]
                    and i.charge_request and i.charge_request.payer_category == data["payer"]]
        if len(matching) != 1:
            raise ValueError
        item = matching[0]
        covered = Decimal(spec["quantity"])
        if item.quantity < covered:
            raise ValueError
        if item.quantity > covered:
            extra = terms(invoice.hospital_id, "package_extras", item.charge_request_id)
            if (extra.get("enrollment") != selection.reference or not extra.get("reason")
                    or extra.get("quantity") != str(item.quantity - covered)
                    or extra.get("pricing") != "original_tariff"):
                raise ValueError
        discount = (covered * item.unit_price).quantize(Decimal("0.01")) - Decimal(spec["price"])
        if discount < 0:
            raise ValueError
        charges[str(item.charge_request_id)] = {"service": item.service_code,
            "quantity": str(item.quantity), "discount": str(discount),
            "covered": str(covered), "extra": str(item.quantity - covered)}
    return [{"kind": "package", "approved": True, "reference": selection.reference,
             "approved_by": str(selection.reviewer_id), "reason": selection.reason,
             "patient_id": str(invoice.patient_id), "currency": invoice.currency,
             "valid_from": data["from"], "valid_until": data["until"],
             "package_id": data["name"], "version": data["version"],
             "split": {k: proof[k] for k in ("entitlement", "signature")} if "signature" in proof else None,
             "restored": proof.get("restored"), "eligibility_reference": selection.reference, "price": selection.payload["price"], "charges": charges}]
