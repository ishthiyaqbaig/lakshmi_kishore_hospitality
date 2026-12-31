"""Validate explicit line allocations against the original tax snapshot."""
from decimal import Decimal

from django.conf import settings
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from apps.integration.models import IntegrationOutbox


def money(value):
    if not isinstance(value, str):
        raise ValidationError("Use reviewed decimal-string amounts.")
    return serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal(0)).run_validation(value)


def allocation(invoice, entry):
    if entry.kind == "advance":
        return None
    if entry.kind == "reversal":
        original = IntegrationOutbox.objects.filter(
            aggregate_type="billing_balance_entry", aggregate_id=entry.original_id,
            event_type="billing.balance.approved.v1", payload__hospital_id=str(invoice.hospital_id),
        ).first()
        if not original:
            raise ValidationError("Reconcile the original adjustment event before reversal.")
        from .models import PackageUse

        if PackageUse.objects.filter(hospital_id=invoice.hospital_id, entitlement="restored:" + str(original.event_id),
                                     released_at=None).exists():
            raise ValidationError("Release the replacement entitlement before reversing its credit.")
        return original.payload.get("tax_allocation")
    config = settings.BILLING_NOTE_ALLOCATIONS.get(str(invoice.hospital_id), {}).get(entry.reference)
    from .controls import configured

    config = configured(invoice.hospital_id, "note_allocations", entry.reference, config)
    if config is None:
        raise ValidationError("Documented correction evidence and tax review required.")
    if (not isinstance(config, dict) or config.get("approved") is not True
            or config.get("invoice_id") != str(invoice.pk) or config.get("kind") != entry.kind
            or not config.get("approval_reference") or config.get("currency") != invoice.currency):
        raise ValidationError("The note approval does not match this invoice.")
    particulars = config.get("particulars")
    cause = config.get("cause")
    if (not config.get("evidence") or not isinstance(particulars, dict)
            or not all(k.strip() and isinstance(v, str) and v.strip() for k, v in particulars.items())
            or cause not in ({"excess", "not_provided", "return", "tax"} if entry.kind == "credit"
                             else {"undercharge", "tax"})
            or (cause == "return" and not config.get("return_reference"))
            or (cause == "tax" and not config.get("tax_review"))):
        raise ValidationError("Check correction category, return, tax review and document particulars.")
    line_id = config.get("line_id")
    line = invoice.pricing_snapshot.get("lines", {}).get(str(line_id))
    if not line or line["policy_id"] != config.get("policy_id"):
        raise ValidationError("Identify the original invoice line and tax policy.")
    if cause == "return":
        from apps.inventory.models import StockReturn

        item = invoice.items.filter(pk=line_id, is_active=True, charge_request__source_module="FR-PHM").first()
        if not item or not StockReturn.objects.select_for_update().filter(
                hospital_id=invoice.hospital_id, return_number=config["return_reference"],
                original_movement_id=item.charge_request.source_record_id).exists():
            raise ValidationError("Return must reference the original pharmacy movement.")
        if IntegrationOutbox.objects.filter(event_type="billing.balance.approved.v1",
                payload__hospital_id=str(invoice.hospital_id),
                payload__tax_allocation__return_reference=config["return_reference"],
                payload__kind="credit").exists():
            raise ValidationError("Return already credited.")
    components = config.get("components")
    if not isinstance(components, dict) or set(components) != set(line["components"]):
        raise ValidationError("Supply the exact original tax component names.")
    amounts = {name: money(value) for name, value in components.items()}
    base = money(config.get("base"))
    tax = sum(amounts.values(), Decimal("0.00"))
    reverse = line["treatment"] == "reverse-charge"
    if base + (0 if reverse else tax) != entry.amount:
        raise ValidationError("Adjustment components do not reconcile to the note amount.")
    if entry.kind == "credit":
        used = invoice.balance_entries.filter(kind="credit", decision="approved").exclude(
            pk__in=invoice.balance_entries.filter(kind="reversal", decision="approved").values("original_id")
        )
        available = {name: Decimal(value) for name, value in line["components"].items()}
        remaining = Decimal(line["net"]) - Decimal(line["tax"])
        for previous in used:
            event = IntegrationOutbox.objects.filter(
                aggregate_type="billing_balance_entry", aggregate_id=previous.pk,
                event_type="billing.balance.approved.v1", payload__hospital_id=str(invoice.hospital_id),
            ).first()
            prior = event.payload.get("tax_allocation") if event else None
            if not prior:
                raise ValidationError("Reconcile earlier credit components first.")
            if prior["line_id"] == line_id:
                remaining -= Decimal(prior["base"])
                for name in available:
                    available[name] -= Decimal(prior["components"][name])
        if base > remaining or any(amounts[k] > available[k] for k in available):
            raise ValidationError("Credit exceeds a remaining invoice component.")
    payer = None
    if config.get("payer"):
        from apps.insurance.reversals import model_for
        from apps.insurance.contracts import payer_note_balance

        proof = config["payer"]
        if not isinstance(proof, dict) or proof.get("source") not in ("FR-INS", "FR-GOV") or not proof.get("authorization"):
            raise ValidationError("Independent payer correction authorization required.")
        model = model_for(proof["source"])._meta.get_field("claim").related_model
        claim = model.objects.select_for_update().filter(hospital_id=invoice.hospital_id,
            patient_id=invoice.patient_id, invoice=invoice, status="approved",
            pk=serializers.UUIDField().run_validation(proof.get("claim"))).first()
        if not claim or claim.version != proof.get("version"):
            raise ValidationError("Reconcile the current payer claim first.")
        balance = payer_note_balance(invoice, claim)
        if balance is None or (entry.kind == "credit" and entry.amount > balance):
            raise ValidationError("Note exceeds available payer liability.")
        payer = {**proof, "claim": str(claim.pk), "kind": entry.kind}
    package = package_effect(invoice, entry, line, config)
    return {"payer": payer, "package": package, "cause": cause, "evidence": config["evidence"], "particulars": particulars,
            "return_reference": config.get("return_reference"), "tax_review": config.get("tax_review"),
            "line_id": line_id, "policy_id": line["policy_id"], "base": str(base),
            "approval_reference": config["approval_reference"], "reverse_charge": reverse,
            "components": {name: str(value) for name, value in amounts.items()}}


def package_effect(invoice, entry, line, config):
    assignment = line.get("allocation") or {}
    if assignment.get("kind") != "package":
        return None
    if config.get("cause") == "tax":
        return None
    spec = config.get("package")
    if (not isinstance(spec, dict) or spec.get("reference") != assignment["reference"]
            or not spec.get("authorization") or spec.get("action") not in ("amend", "cancel_units")):
        raise ValidationError("Package amendment and original entitlement required.")
    effect = {"reference": assignment["reference"], "action": spec["action"],
              "authorization": spec["authorization"], "line": config["line_id"]}
    if spec["action"] == "cancel_units":
        if entry.kind != "credit" or not assignment.get("covered"):
            raise ValidationError("Use a credit against known covered units.")
        units = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001")).run_validation(spec.get("units"))
        used = restored(invoice, config["line_id"])
        if used + units > Decimal(assignment["covered"]):
            raise ValidationError("Cancelled units exceed the original entitlement.")
        if money(spec.get("refund")) != entry.amount:
            raise ValidationError("Approved refund amount must match the credit.")
        effect.update(units=str(units), refund=str(entry.amount))
    return effect


def restored(invoice, line):
    total = Decimal("0.000")
    events = IntegrationOutbox.objects.filter(event_type="billing.balance.approved.v1",
        payload__hospital_id=str(invoice.hospital_id), payload__invoice_id=str(invoice.pk),
        payload__tax_allocation__package__line=line, payload__tax_allocation__package__action="cancel_units")
    for event in events:
        total += Decimal(event.payload["tax_allocation"]["package"]["units"]) * (
            -1 if event.payload["kind"] == "reversal" else 1)
    return total
