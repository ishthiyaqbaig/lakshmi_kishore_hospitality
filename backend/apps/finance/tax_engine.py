"""Decimal arithmetic only. No statutory rates, thresholds or jurisdiction defaults."""

import re
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, localcontext

from rest_framework.exceptions import ValidationError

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
