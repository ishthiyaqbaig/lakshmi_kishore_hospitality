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


def check_remaining(invoice, line_id, line, base, amounts, *, exclude=None):
    """Reconstruct active adjustments from immutable evidence under the invoice lock."""
    rows = invoice.balance_entries.filter(hospital_id=invoice.hospital_id, decision="approved")
    reversed_ids = rows.filter(kind="reversal", original_id__isnull=False).values("original_id")
    active = rows.filter(kind__in=["credit", "debit"]).exclude(pk__in=reversed_ids).exclude(pk=exclude)
    evidence = dict(IntegrationOutbox.objects.filter(
        aggregate_type="billing_balance_entry", aggregate_id__in=active.values("pk"),
        event_type="billing.balance.approved.v1", payload__hospital_id=str(invoice.hospital_id),
        payload__invoice_id=str(invoice.pk),
    ).values_list("aggregate_id", "payload"))
    available = {name: money(value) for name, value in line["components"].items()}
    remaining = money(line["net"]) - money(line["tax"])
    for row in active:
        event = evidence.get(row.pk, {})
        prior = event.get("tax_allocation")
        if (not isinstance(prior, dict) or not prior.get("line_id") or event.get("kind") != row.kind
                or event.get("currency") != invoice.currency or money(event.get("amount")) != row.amount):
            raise ValidationError("Reconcile earlier adjustment components first.")
        if prior["line_id"] != line_id:
            continue
        components = prior.get("components")
        if (prior.get("policy_id") != line["policy_id"] or not isinstance(components, dict)
                or set(components) != set(available)):
            raise ValidationError("Reconcile earlier tax snapshots first.")
        sign = 1 if row.kind == "debit" else -1
        remaining += sign * money(prior.get("base"))
        for name in available:
            available[name] += sign * money(components[name])
    if base > remaining or any(amounts[k] > available[k] for k in available):
        raise ValidationError("Correction exceeds a remaining invoice component.")


def allocation(invoice, entry):
    if entry.kind == "advance":
        return None
    if entry.kind == "reversal":
        original = IntegrationOutbox.objects.select_for_update().filter(
            aggregate_type="billing_balance_entry", aggregate_id=entry.original_id,
            event_type="billing.balance.approved.v1", payload__hospital_id=str(invoice.hospital_id),
        ).first()
        if not original:
            raise ValidationError("Reconcile the original adjustment event before reversal.")
        from .models import PackageUse

        if PackageUse.objects.filter(hospital_id=invoice.hospital_id, entitlement="restored:" + str(original.event_id),
                                     released_at=None).exists():
            raise ValidationError("Release the replacement entitlement before reversing its credit.")
        payload = original.payload
        if (payload.get("invoice_id") != str(invoice.pk)
                or payload.get("entry_id") != str(entry.original_id)
                or payload.get("kind") != entry.original.kind
                or payload.get("currency") != invoice.currency
                or money(payload.get("amount")) != entry.amount
                or (entry.original.kind != "advance" and not payload.get("tax_allocation"))):
            raise ValidationError("Reconcile the original note and its tax evidence before reversal.")
        prior = payload.get("tax_allocation")
        if prior and prior.get("payer") is not None:
            validate_payer(invoice, prior["payer"], entry.amount if entry.original.kind == "credit" else -entry.amount)
        if entry.original.kind == "debit":
            line_id = prior.get("line_id")
            line = invoice.pricing_snapshot.get("lines", {}).get(line_id)
            if not line or line.get("policy_id") != prior.get("policy_id"):
                raise ValidationError("Reconcile the original debit snapshot first.")
            check_remaining(invoice, line_id, line, Decimal(0),
                            dict.fromkeys(line["components"], Decimal(0)), exclude=entry.original_id)
        return prior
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
            or not particulars or not all(isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip() for k, v in particulars.items())
            or cause not in ({"excess", "not_provided", "return", "tax"} if entry.kind == "credit"
                             else {"undercharge", "tax"})
            or (cause == "return" and not config.get("return_reference"))
            or (cause == "tax" and not config.get("tax_review"))):
        raise ValidationError("Check correction category, return, tax review and document particulars.")
    line_id = config.get("line_id")
    if not isinstance(line_id, str) or not line_id.strip():
        raise ValidationError("A stable invoice line identifier is required.")
    line = invoice.pricing_snapshot.get("lines", {}).get(str(line_id))
    if not line or line["policy_id"] != config.get("policy_id"):
        raise ValidationError("Identify the original invoice line and tax policy.")
    if cause == "return":
        from apps.inventory.models import ReturnSource, StockMovementType, StockReturn

        item = invoice.items.filter(
            pk=line_id, is_active=True, charge_request__source_module="FR-PHM",
            charge_request__hospital_id=invoice.hospital_id, charge_request__patient_id=invoice.patient_id,
            charge_request__is_reversed=False,
        ).first()
        if not item or not StockReturn.objects.select_for_update().filter(
                hospital_id=invoice.hospital_id, store__hospital_id=invoice.hospital_id,
                return_source=ReturnSource.PHARMACY, return_number=config["return_reference"],
                original_movement__source_module="FR-PHM", original_movement__reference_type="Dispensation",
                original_movement__movement_type=StockMovementType.ISSUE,
                original_movement__store__hospital_id=invoice.hospital_id,
                original_movement_id=item.charge_request.source_record_id).exists():
            raise ValidationError("Return must reference the original pharmacy movement.")
        from apps.payments.models import InvoiceBalanceEntry

        approved = InvoiceBalanceEntry.objects.filter(hospital_id=invoice.hospital_id, decision="approved")
        active_credits = approved.filter(kind="credit").exclude(
            pk__in=approved.filter(kind="reversal", original_id__isnull=False).values("original_id"))
        if IntegrationOutbox.objects.filter(event_type="billing.balance.approved.v1",
                aggregate_type="billing_balance_entry", aggregate_id__in=active_credits.values("pk"),
                payload__hospital_id=str(invoice.hospital_id),
                payload__tax_allocation__return_reference=config["return_reference"],
                payload__kind="credit").exists():
            raise ValidationError("Return already credited.")
    elif config.get("return_reference"):
        raise ValidationError("Only a reviewed pharmacy return may reference a stock return.")
    components = config.get("components")
    if not isinstance(components, dict) or set(components) != set(line["components"]):
        raise ValidationError("Supply the exact original tax component names.")
    amounts = {name: money(value) for name, value in components.items()}
    base = money(config.get("base"))
    tax = sum(amounts.values(), Decimal("0.00"))
    reverse = line["treatment"] == "reverse-charge"
    if cause == "tax" and (base or not tax):
        raise ValidationError("Tax-only corrections require tax components without a base change.")
    if base + (0 if reverse else tax) != entry.amount:
        raise ValidationError("Adjustment components do not reconcile to the note amount.")
    if entry.kind == "credit":
        check_remaining(invoice, line_id, line, base, amounts)
    payer = None
    if config.get("payer") is not None:
        proof = config["payer"]
        claim = validate_payer(invoice, proof, entry.amount if entry.kind == "debit" else -entry.amount)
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


def validate_payer(invoice, proof, delta):
    from apps.insurance.contracts import payer_note_balance
    from apps.insurance.reversals import model_for

    if (not isinstance(proof, dict) or proof.get("source") not in ("FR-INS", "FR-GOV")
            or not isinstance(proof.get("authorization"), str) or not proof["authorization"].strip()
            or type(proof.get("version")) is not int):
        raise ValidationError("Independent payer correction authorization required.")
    model = model_for(proof["source"])._meta.get_field("claim").related_model
    claim = model.objects.select_for_update().filter(hospital_id=invoice.hospital_id,
        patient_id=invoice.patient_id, invoice=invoice, status="approved",
        pk=serializers.UUIDField().run_validation(proof.get("claim"))).first()
    if not claim or claim.version != proof.get("version"):
        raise ValidationError("Reconcile the current payer claim first.")
    balance = payer_note_balance(invoice, claim)
    if balance is None or not 0 <= balance + delta <= claim.approved_amount:
        raise ValidationError("Note exceeds available payer liability.")
    return claim
