"""Invoice review against hospital-approved service bindings and Finance policies."""
import hashlib
import json
import re
from datetime import date
from decimal import Decimal

from django.conf import settings
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.finance.models import FinancePolicyProposal
from apps.finance.tax_engine import calculate


def approved_reductions(invoice, items, *, lock=False):
    """Only consume explicit allocations to stable charge IDs, never prorate."""
    records = getattr(settings, "BILLING_APPROVED_ALLOCATIONS", {}).get(
        str(invoice.hospital_id), {}
    ).get(str(invoice.pk), [])
    from .packages import matched_package

    # Direct allocations may only express a version-bound tariff discount.
    # Patient packages and concessions must pass the independent release/review flows.
    for record in records:
        if (record.get("kind") != "tariff" or not record.get("requested_by")
                or record["requested_by"] == record.get("approved_by") or not record.get("approved_at")):
            raise ValueError
    records = [*records, *matched_package(invoice, items, lock=lock)]
    charges = {str(item.charge_request_id): item for item in items}
    reductions = {}
    references = set()
    for record in records:
        kind = record["kind"]
        reference = record["reference"].strip()
        if (kind not in ("package", "tariff") or record["approved"] is not True
                or not reference or reference in references
                or not record["approved_by"].strip() or not record["reason"].strip()
                or record["patient_id"] != str(invoice.patient_id)
                or record["currency"] != invoice.currency
                or not date.fromisoformat(record["valid_from"]) <= invoice.billing_date
                <= date.fromisoformat(record["valid_until"])
                or not record["charges"]):
            raise ValueError
        references.add(reference)
        net = Decimal("0.00")
        for key, spec in record["charges"].items():
            item = charges[key]
            if (key in reductions or spec["service"] != item.service_code
                    or spec["quantity"] != str(item.quantity)
                    or not re.fullmatch(r"[0-9]{1,12}[.][0-9]{2}", spec["discount"])):
                raise ValueError
            if kind == "tariff":
                snapshot = item.charge_request.tariff_snapshot
                if (not snapshot or spec.get("tariff") != snapshot["id"]
                        or spec.get("version") != snapshot["version"]
                        or record["reference"] != snapshot["approval"]):
                    raise ValueError
            discount = Decimal(spec["discount"])
            gross = (item.quantity * item.unit_price).quantize(Decimal("0.01"))
            if discount > gross or item.discount_amount not in (0, discount):
                raise ValueError
            covered = Decimal(spec["covered"]) if kind == "package" else item.quantity
            net += (covered * item.unit_price).quantize(Decimal("0.01")) - discount
            reductions[key] = {
                "kind": kind, "reference": reference, "discount": spec["discount"],
                "approved_by": record["approved_by"], "reason": record["reason"],
            }
            if kind == "tariff":
                reductions[key].update(requested_by=record["requested_by"], approved_at=record["approved_at"])
            if kind == "package":
                if (not record["package_id"].strip() or not record["version"].strip()
                        or not record["eligibility_reference"].strip()):
                    raise ValueError
                if record.get("split"):
                    reductions[key]["split"] = record["split"]
                reductions[key].update(covered=spec["covered"], extra=spec["extra"], restored=record.get("restored"))
                reductions[key].update({field: record[field] for field in (
                    "package_id", "version", "eligibility_reference", "price"
                )})
        if kind == "package" and record["price"] != str(net):
            raise ValueError
    for row in invoice.billing_reviews.filter(
        hospital_id=invoice.hospital_id, kind="concession", decision="approved"
    ):
        key = row.details["charge"]
        if key in reductions or key not in charges or row.reference in references:
            raise ValueError
        from .policy import concession

        try:
            concession(invoice, row, charges[key])
        except (ValidationError, PermissionDenied) as exc:
            raise ValueError from exc
        reductions[key] = {"kind": "concession", "category": row.details["category"],
                           "evidence": row.details["evidence"], "reference": row.reference,
                           "discount": str(row.amount), "approved_by": str(row.reviewer_id),
                           "reason": row.reason}
    from .models import PackageUse

    entitlements = {}
    for allocation in reductions.values():
        if allocation["kind"] == "package":
            ref = allocation["eligibility_reference"].strip()
            if len(ref) > 120 or entitlements.setdefault(ref, allocation["reference"]) != allocation["reference"]:
                raise ValueError
    if PackageUse.objects.filter(hospital_id=invoice.hospital_id, entitlement__in=entitlements,
                                 released_at__isnull=True).exists():
        raise ValueError
    return reductions


def review(invoice, items, lock=False):
    from apps.finance.governance import state, tax_key

    from .models import BillingRelease
    from .source_validation import source_valid
    from .tax_summary import breakdown, cumulative

    def blocked(message):
        return {"ready": False, "message": message}

    if not invoice.hospital_id or not items:
        return blocked("A hospital and active invoice lines are required.")
    from .clinical import missing_episode_charges
    from .consolidation import context, incomplete

    charges = [item.charge_request for item in items]
    if not all(charges):
        return blocked("Missing source charge.")
    try:
        combined = context(invoice.hospital_id, invoice.patient_id, charges)
    except ValidationError:
        return blocked("Review the exact consolidation release and episode references.")
    if combined and (invoice.encounter_id or invoice.admission_id):
        return blocked("Combined invoice has a single episode header.")
    missing = incomplete(invoice, charges, lock) if combined else missing_episode_charges(invoice, lock)
    if missing:
        return blocked("Import and consolidate remaining admission charges before finalization.")
    if BillingRelease.objects.filter(hospital_id=invoice.hospital_id, kind__in=["enrollment", "withdrawal"], decision="pending", payload__invoice_id=str(invoice.pk)).exists():
        return blocked("Review pending package enrollment.")
    if invoice.billing_reviews.filter(kind="concession", decision="pending").exists():
        return blocked("Finish the pending concession review before finalizing.")
    config = getattr(settings, "BILLING_TAX_BINDINGS", {}).get(str(invoice.hospital_id), {})
    policies = FinancePolicyProposal.objects.filter(
        hospital_id=invoice.hospital_id, kind="tax", effective_from__lte=invoice.billing_date,
    ).order_by("pk").prefetch_related("events")
    if lock:
        policies = policies.select_for_update()
    active = [p for p in policies if state(p) == "ACTIVE" and
              (not p.effective_until or p.effective_until >= invoice.billing_date)]
    try:
        allocations = approved_reductions(invoice, items, lock=lock)
    except (ValidationError, TypeError, KeyError, AttributeError, ValueError):
        return blocked("Review the approved package or concession allocation for this invoice.")
    prior = {}
    lines = {}
    total = Decimal("0.00")
    tax = Decimal("0.00")
    for item in items:
        charge = item.charge_request
        if (not charge or charge.hospital_id != invoice.hospital_id
                or charge.patient_id != invoice.patient_id or charge.currency != invoice.currency
                or charge.is_reversed or charge.status != "invoiced"
                or not charge.tariff_id or charge.tariff.service_id != item.service_id
                or (not combined and (charge.encounter_id not in (None, invoice.encounter_id)
                    or charge.admission_id not in (None, invoice.admission_id)))
                or any(getattr(item, k) != getattr(charge, k) for k in (
                    "service_id", "service_code", "quantity", "unit_price",
                    "discount_amount", "tax_amount", "net_amount"))):
            return blocked("Reconcile the source charge and tariff before finalization.")
        snapshot = charge.tariff_snapshot
        if (not snapshot or snapshot.get("id") != str(charge.tariff_id)
                or snapshot.get("price") != str(charge.unit_price)
                or snapshot.get("payer") != charge.payer_category or snapshot.get("service") != item.service_code
                or snapshot.get("tax_code") != charge.tax_code or not snapshot.get("approval")):
            return blocked("Verify the original approved tariff snapshot before billing.")
        if not source_valid(charge, lock):
            return blocked(f"Reconcile the cancelled or unmatched {charge.source_module} source.")
        allocation = allocations.get(str(charge.pk))
        discount = Decimal(allocation["discount"]) if allocation else Decimal("0.00")
        if item.discount_amount and not allocation:
            return blocked("A discount requires documented concession approval.")
        binding = config.get(item.service_code) if isinstance(config, dict) else None
        from .controls import configured

        binding = configured(invoice.hospital_id, "tax_bindings", item.service_code, binding)
        if (not isinstance(binding, dict) or binding.get("approved") is not True
                or binding.get("tax_code") != charge.tax_code
                or not all(isinstance(binding.get(k), str) and binding[k].strip()
                           for k in ("jurisdiction", "category", "contract", "approval_reference"))):
            return blocked(f"Approved tax classification required for {item.service_code}.")
        if (not isinstance(binding.get("hsn_sac_required"), bool)
                or (binding["hsn_sac_required"] and not str(binding.get("hsn_sac") or "").strip())):
            return blocked(f"Review HSN/SAC requirements for {item.service_code}.")
        key = (binding["jurisdiction"], binding["category"], "ar", invoice.currency, binding["contract"])
        matches = [p for p in active if tax_key(p) == key]
        if len(matches) != 1:
            return blocked(f"Exactly one active Finance tax policy is required for {item.service_code}.")
        policy = matches[0]
        terms = policy.terms
        rules = terms["rules"]
        if rules["withholding"] is not None and binding.get("withholding_scope") not in ("per_line", "cumulative"):
            return blocked("An approved withholding calculation scope is required.")
        gross = (item.quantity * item.unit_price).quantize(Decimal("0.01"))
        if item.net_amount != gross - item.discount_amount + item.tax_amount:
            return blocked("The draft line amount does not reconcile.")
        try:
            result = calculate(terms, str(gross), str(discount), "0.00") if gross > discount else None
            period = None
            if result and rules["withholding"] and binding["withholding_scope"] == "cumulative":
                period = cumulative(invoice, binding, rules, result, prior, lock)
        except (ValidationError, ValueError, TypeError, AttributeError, KeyError):
            return blocked("Finance rejected the tax calculation. Review the service configuration.")
        if result is None and rules["components"]:
            return blocked("Free taxable services require an approved valuation.")
        amount = result["gross"] if result else "0.00"
        gst = result["gst"] if result else "0.00"
        reverse = rules["treatment"] == "reverse-charge"
        charged = "0.00" if reverse else gst
        lines[str(item.id)] = {
            "tariff": snapshot, "hsn_sac": binding.get("hsn_sac"),
            "rates": rules["components"], "cumulative": period,
            "basis": terms["basis"], "reverse_tax": gst if reverse else "0.00",
            "withheld": result["withheld"] if result else "0.00",
            "payable": result["payable"] if result else "0.00",
            "gross_before_tax": str(Decimal(amount) + discount - Decimal(charged)),
            "allocation": allocation, "discount": str(discount),
            "charge_id": str(charge.id), "policy_id": str(policy.pk),
            "approval_reference": binding["approval_reference"], "tax_code": charge.tax_code,
            "treatment": rules["treatment"], "components": result["components"] if result else {},
            "tax": charged, "net": amount, "payer": charge.payer_category,
            "quantity": str(item.quantity), "unit_price": str(item.unit_price),
        }
        tax += Decimal(charged)
        total += Decimal(amount)
    if total >= Decimal("1000000000000"):
        return blocked("The total exceeds invoice precision.")
    data = {"ready": True, "invoice": str(invoice.id), "currency": invoice.currency,
            "date": invoice.billing_date.isoformat(), "lines": lines, "tax": str(tax), "net": str(total)}
    for key in ("withheld", "reverse_tax", "payable"):
        data[key] = str(sum(Decimal(line[key]) for line in lines.values()))
    packages = {}
    for line in lines.values():
        spec = line["allocation"]
        if spec and spec["kind"] == "package":
            ref = spec["reference"]
            detail = packages.setdefault(ref, {"price": spec["price"], "actual": "0.00"})
            actual = (Decimal(line["unit_price"]) * Decimal(spec["covered"])).quantize(Decimal("0.01"))
            if spec.get("restored"):
                detail["replacement"] = True
            if spec.get("split"):
                detail["split"] = True
            detail["actual"] = str(Decimal(detail["actual"]) + actual)
            detail["difference"] = str(Decimal(detail["actual"]) - Decimal(detail["price"]))
    if combined:
        by_payer = {}
        for line in lines.values():
            payer = line["payer"]
            by_payer[payer] = str(Decimal(by_payer.get(payer, "0")) + Decimal(line["net"]))
        data["consolidation"] = {**combined, "payer_totals": by_payer}
    data["packages"] = packages
    data["breakdown"] = breakdown(lines)
    data["revision"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    return data
