"""Decimal arithmetic only. No statutory rates, thresholds or jurisdiction defaults."""

import re
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, localcontext
from typing import Any

from django.db import transaction
from django.db.models import Count, DecimalField, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from apps.common.audit import record_audit_event

from .models import (
    FinanceTaxConfiguration,
    FinanceTaxDirection,
    FinanceTaxTransaction,
)

ZERO = Decimal("0.00")


def _q2(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

ROUNDINGS = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN, "down": ROUND_DOWN}
TREATMENTS = ("taxable", "exempt", "nil-rated", "non-GST", "reverse-charge")


def require(condition, message):
    if not condition:
        raise ValidationError(message)


def number(raw, signed=False):
    require(
        isinstance(raw, str) and re.fullmatch(r"-?[0-9]{1,16}(?:\.[0-9]{1,6})?", raw),
        "Use plain decimal strings with at most six decimal places.",
    )
    value = Decimal(raw)
    require(signed or value >= 0, "Unexpected negative value.")
    return value


def validate_rules(rules):
    require(
        isinstance(rules, dict)
        and set(rules)
        == {
            "treatment",
            "components",
            "withholding",
            "rounding",
            "currency",
            "source",
            "contract",
        },
        "Supply the full tax contract and calculation rules.",
    )
    require(
        rules["treatment"] in TREATMENTS
        and rules["rounding"] in tuple(ROUNDINGS)
        and rules["source"] in ("ap", "ar")
        and isinstance(rules["contract"], str)
        and 0 < len(rules["contract"].strip()) <= 120
        and isinstance(rules["currency"], str)
        and re.fullmatch("[A-Z]{3}", rules["currency"]),
        "Invalid treatment, rounding, currency or source contract.",
    )
    parts = rules["components"]
    taxable = rules["treatment"] in ("taxable", "reverse-charge")
    require(
        isinstance(parts, dict) and bool(parts) == taxable and len(parts) <= 32,
        "Explicit components required for taxable and reverse-charge supplies only.",
    )
    for label, rate in parts.items():
        require(
            isinstance(label, str)
            and 0 < len(label.strip()) <= 50
            and number(rate) > 0,
            "Invalid GST component.",
        )
    w = rules["withholding"]
    if w is not None:
        require(
            isinstance(w, dict)
            and set(w) == {"kind", "base", "threshold", "rate"}
            and w["kind"] in ("TDS", "other")
            and w["base"] in ("net", "gross")
            and number(w["rate"]) > 0
            and number(w["threshold"]) >= 0,
            "Specify withholding kind, base, threshold and rate or explicit null.",
        )


def calculate(terms, amount, discount, adjustment):
    rules = terms.get("rules")
    validate_rules(rules)
    basis = terms.get("basis")
    require(
        basis in ("inclusive", "exclusive"), "Specify inclusive or exclusive pricing."
    )
    reverse = rules["treatment"] == "reverse-charge"
    require(
        not reverse or basis == "exclusive",
        "Reverse charge requires separate tax amounts.",
    )
    with localcontext() as ctx:
        ctx.prec = 80

        def money(v):
            return v.quantize(Decimal("0.01"), rounding=ROUNDINGS[rules["rounding"]])

        price, reduction = number(amount), number(discount)
        adjusted = price - reduction + number(adjustment, signed=True)
        require(
            reduction <= price and adjusted > 0 and adjusted == money(adjusted),
            "Invalid adjusted consideration.",
        )
        rates = {key: number(value) / 100 for key, value in rules["components"].items()}
        base = (
            adjusted / (1 + sum(rates.values())) if basis == "inclusive" else adjusted
        )
        components = {key: money(base * rate) for key, rate in rates.items()}
        gst = sum(components.values(), Decimal("0.00"))
        net = adjusted - gst if basis == "inclusive" else adjusted
        gross = net if reverse else net + gst
        require(net > 0, "Rounded tax exhausts the consideration.")
        w = rules["withholding"]
        withheld = Decimal("0.00")
        if w is not None:
            subject = net if w["base"] == "net" else gross
            if subject >= number(w["threshold"]):
                withheld = money(subject * number(w["rate"]) / 100)
        require(withheld <= gross, "Withholding exceeds the gross amount.")
        return {
            "net": str(money(net)),
            "gross": str(money(gross)),
            "gst": str(gst),
            "components": {k: str(v) for k, v in components.items()},
            "withheld": str(withheld),
            "payable": str(money(gross - withheld)),
            "treatment": rules["treatment"],
            "withholding_kind": w["kind"] if w else None,
            "rounding_difference": str(money(net) - money(base)),
        }


def credit_result(original, earlier, data):
    """Only accept explicit component allocations for partial credits, never prorate."""
    keys = ("net", "gross", "gst", "withheld", "payable", "rounding_difference")
    remaining = {k:Decimal(original[k]) for k in keys}
    parts = {k:Decimal(v) for k,v in original["components"].items()}
    for previous in earlier:
        for key in keys:
            remaining[key] += Decimal(previous[key])
        for name in parts:
            parts[name] += Decimal(previous["components"][name])
    amount = number(data.get("amount"))
    require(0 < amount <= remaining["gross"], "Credit exceeds the remaining original amount.")
    allocation = data.get("allocation")
    if allocation is None:
        require(amount==remaining["gross"], "Partial credit requires an approved allocation.")
        allocation = {**{k:str(v) for k,v in remaining.items()},
                      "components":{k:str(v) for k,v in parts.items()}}
    require(isinstance(allocation,dict) and set(allocation)=={*keys,"components"}
            and isinstance(allocation["components"],dict) and set(allocation["components"])==set(parts),
            "Credit must identify all original components and totals.")
    values = {k:number(allocation[k],signed=k=="rounding_difference") for k in keys}
    components = {k:number(v) for k,v in allocation["components"].items()}
    require(all(v==v.quantize(Decimal("0.01")) for v in [*values.values(),*components.values()]),
            "Credit amounts must use the precision of the original.")
    require(all(min(0,remaining[k])<=values[k]<=max(0,remaining[k]) for k in keys)
            and all(v<=parts[k] for k,v in components.items()),"Credit exceeds an original component.")
    charge = Decimal(0) if original["treatment"]=="reverse-charge" else values["gst"]
    require(values["gross"]==amount==values["net"]+charge
            and values["payable"]==amount-values["withheld"]
            and values["gst"]==sum(components.values()),"Credit totals do not reconcile.")
    if amount==remaining["gross"]:
        require(values==remaining and components==parts,"Final credit must clear every remaining component.")
    return full_credit({**original,**{k:f"{v:.2f}" for k,v in values.items()},
                        "components":{k:f"{v:.2f}" for k,v in components.items()}})


def full_credit(result):
    return {
        **result,
        **{
            key: str(-Decimal(result[key]))
            for key in (
                "net",
                "gross",
                "gst",
                "withheld",
                "payable",
                "rounding_difference",
            )
        },
        "components": {k: str(-Decimal(v)) for k, v in result["components"].items()},
    }


def _validate_tax_links(hospital_id, category, rate, account_ids):
    from .models import FinanceAccount, FinanceTaxCategory

    if category not in FinanceTaxCategory.values or not ZERO <= rate <= Decimal("100"):
        raise ValidationError({"rate_percent": "Check the tax category and percentage."})
    if category == FinanceTaxCategory.EXEMPT and rate != ZERO:
        raise ValidationError({"rate_percent": "An exempt configuration cannot charge tax."})
    ids = {key for key in account_ids if key is not None}
    if ids and FinanceAccount.objects.filter(
        hospital_id=hospital_id, pk__in=ids, is_active=True, is_postable=True
    ).count() != len(ids):
        raise ValidationError({"accounts": "Select active postable accounts in this hospital."})


@transaction.atomic
def propose_tax_configuration(*, hospital_id, actor, values, request=None):
    from apps.administration.models import HospitalProfile

    HospitalProfile.objects.select_for_update().get(pk=hospital_id)
    start, end = values["effective_from"], values.get("effective_to")
    if end and end < start:
        raise ValidationError({"effective_to": "The end date precedes the effective date."})
    _validate_tax_links(hospital_id, values.get("tax_category"), values["rate_percent"],
                        [values.get("input_tax_account_id"), values.get("output_tax_account_id")])
    peers = FinanceTaxConfiguration.objects.filter(hospital_id=hospital_id, tax_code=values["tax_code"])
    if peers.filter(effective_from=start).exists():
        raise ValidationError({"effective_from": "This tax version already exists."})
    if values.get("is_active", True):
        overlaps = peers.filter(is_active=True).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=start))
        if end:
            overlaps = overlaps.filter(effective_from__lte=end)
        if overlaps.exists():
            raise ValidationError({"effective_from": "Resolve overlapping tax periods before submission."})
    cfg = FinanceTaxConfiguration.objects.create(
        hospital_id=hospital_id, created_by_id=actor.pk, updated_by_id=actor.pk,
        is_hospital_approved=False, **values,
    )
    record_audit_event(request=request, actor_user=actor, action="finance.tax_config.proposed",
                       module_code="FR-FIN", resource_type="FinanceTaxConfiguration",
                       resource_id=cfg.pk, after_snapshot={"tax_code": cfg.tax_code, "effective_from": str(start)})
    return cfg


def resolve_approved_tax_configuration(
    *,
    hospital_id,
    tax_code: str,
    on_date: date | None = None,
) -> FinanceTaxConfiguration:
    """Resolve an active, hospital-approved tax configuration or fail closed."""
    clean_code = (tax_code or "").strip()
    if not clean_code:
        raise ValidationError({"tax_code": "tax_code is required; missing tax config is not treated as zero tax."})
    target_date = on_date or timezone.localdate()
    matches = list(
        FinanceTaxConfiguration.objects.filter(
            hospital_id=hospital_id,
            tax_code=clean_code,
            is_active=True,
            effective_from__lte=target_date,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=target_date))
        .order_by("-effective_from")[:2]
    )
    if len(matches) > 1:
        raise ValidationError({"tax_code": "Overlapping effective tax configurations require review."})
    if not matches:
        raise ValidationError(
            {"tax_code": f"No active tax configuration found for '{clean_code}' on {target_date.isoformat()}."}
        )
    cfg = matches[0]
    if not cfg.is_hospital_approved or not cfg.approved_by_id or not cfg.approved_at:
        raise ValidationError(
            {"tax_code": f"Tax configuration '{clean_code}' is pending hospital owner/Finance approval."}
        )
    _validate_tax_links(hospital_id, cfg.tax_category, cfg.rate_percent,
                        [cfg.input_tax_account_id, cfg.output_tax_account_id])
    return cfg


def calculate_tax_amount(
    *,
    hospital_id,
    tax_code: str,
    taxable_amount: Decimal,
    on_date: date | None = None,
) -> dict[str, Any]:
    """Calculate tax using an approved configuration; fails closed when unapproved/missing."""
    if taxable_amount < ZERO:
        raise ValidationError({"taxable_amount": "taxable_amount cannot be negative."})
    cfg = resolve_approved_tax_configuration(
        hospital_id=hospital_id, tax_code=tax_code, on_date=on_date
    )
    if cfg.tax_category == "tds":
        raise ValidationError({"tax_code": "Use the withholding workflow instead of adding TDS to a charge."})
    tax_amt = _q2((Decimal(taxable_amount) * Decimal(cfg.rate_percent)) / Decimal("100"))
    return {
        "tax_config_id": str(cfg.id),
        "tax_code": cfg.tax_code,
        "tax_category": cfg.tax_category,
        "rate_percent": str(cfg.rate_percent),
        "taxable_amount": str(_q2(taxable_amount)),
        "tax_amount": str(tax_amt),
        "total_with_tax": str(_q2(Decimal(taxable_amount) + tax_amt)),
        "is_hospital_approved": True,
    }


@transaction.atomic
def approve_tax_configuration(
    *,
    hospital_id,
    config_id,
    actor,
    request=None,
) -> FinanceTaxConfiguration:
    cfg = (
        FinanceTaxConfiguration.objects.select_for_update()
        .filter(id=config_id, hospital_id=hospital_id)
        .first()
    )
    if cfg is None:
        raise NotFound("Tax configuration was not found.")
    if cfg.created_by_id and str(cfg.created_by_id) == str(actor.id):
        raise ValidationError({"approver": "Maker-checker separation prevents approving your own tax configuration."})
    if cfg.is_hospital_approved:
        return cfg
    _validate_tax_links(hospital_id, cfg.tax_category, cfg.rate_percent,
                        [cfg.input_tax_account_id, cfg.output_tax_account_id])
    if not cfg.is_active or (cfg.effective_to and cfg.effective_to < cfg.effective_from):
        raise ValidationError({"effective_from": "Check the active tax period."})
    overlaps = FinanceTaxConfiguration.objects.filter(
        hospital_id=hospital_id, tax_code=cfg.tax_code, is_active=True,
    ).exclude(pk=cfg.pk).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=cfg.effective_from))
    if cfg.effective_to:
        overlaps = overlaps.filter(effective_from__lte=cfg.effective_to)
    if overlaps.exists():
        raise ValidationError({"effective_from": "Resolve overlapping tax periods before approval."})
    cfg.is_hospital_approved = True
    cfg.approved_by_id = actor.id
    cfg.approved_at = timezone.now()
    cfg.updated_by_id = actor.id
    cfg.save(update_fields=["is_hospital_approved", "approved_by_id", "approved_at", "updated_by_id", "updated_at"])
    record_audit_event(
        request=request,
        actor_user=actor,
        action="finance.tax_config.approved",
        module_code="FR-FIN",
        resource_type="FinanceTaxConfiguration",
        resource_id=cfg.id,
        after_snapshot={"tax_code": cfg.tax_code, "rate_percent": str(cfg.rate_percent)},
    )
    return cfg


def build_statutory_tax_summary(
    *,
    hospital_id,
    start_date: date,
    end_date: date,
) -> dict[str, Any]:
    out_field = DecimalField(max_digits=18, decimal_places=2)
    tx_qs = FinanceTaxTransaction.objects.filter(
        hospital_id=hospital_id,
        transaction_date__gte=start_date,
        transaction_date__lte=end_date,
    )
    out_agg = tx_qs.filter(direction=FinanceTaxDirection.OUTPUT).aggregate(
        cnt=Count("id"),
        taxable=Coalesce(Sum("taxable_amount"), ZERO, output_field=out_field),
        tax=Coalesce(Sum("tax_amount"), ZERO, output_field=out_field),
    )
    in_agg = tx_qs.filter(direction=FinanceTaxDirection.INPUT).aggregate(
        cnt=Count("id"),
        taxable=Coalesce(Sum("taxable_amount"), ZERO, output_field=out_field),
        tax=Coalesce(Sum("tax_amount"), ZERO, output_field=out_field),
    )
    unapproved_count = FinanceTaxConfiguration.objects.filter(
        hospital_id=hospital_id, is_active=True, is_hospital_approved=False
    ).count()
    output_tax = _q2(out_agg["tax"])
    input_tax = _q2(in_agg["tax"])
    return {
        "date_from": start_date.isoformat(),
        "date_to": end_date.isoformat(),
        "output_tax": {
            "count": int(out_agg["cnt"]),
            "taxable_amount_inr": str(_q2(out_agg["taxable"])),
            "tax_amount_inr": str(output_tax),
        },
        "input_tax": {
            "count": int(in_agg["cnt"]),
            "taxable_amount_inr": str(_q2(in_agg["taxable"])),
            "tax_amount_inr": str(input_tax),
        },
        "net_statutory_payable_inr": str(_q2(output_tax - input_tax)),
        "unapproved_active_tax_configs_count": unapproved_count,
        "policy_note": "Only hospital-approved FinanceTaxConfiguration entries may be used for tax calculation.",
    }
