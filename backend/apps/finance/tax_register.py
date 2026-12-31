"""Register backed by reviewed AP/AR inputs. Never creates or edits journals."""

from datetime import date
from decimal import Decimal
from uuid import UUID

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from apps.administration.models import HospitalProfile

from .configuration import binding as released_values
from .governance import append_evidence, permission, state, tax_key
from .models import (
    FinancePolicyProposal,
    FinanceTaxException,
    FinanceTaxSnapshot,
    JournalEntry,
    PayableInvoice,
    ReceivableInvoice,
)
from .reviews import audit
from .services import scoped_ap_handoffs
from .tax_engine import ROUNDINGS, calculate, credit_result, number, require
from .views import FinanceScopedView, _get_date_filters, api_success


def invoice(hospital, side, key, lock=False):
    model, party = (
        (PayableInvoice, "supplier") if side == "ap" else (ReceivableInvoice, "debtor")
    )
    rows = model.objects.filter(
        hospital_id=hospital, pk=key, **{party + "__hospital_id": hospital}
    )
    return (rows.select_for_update() if lock else rows).first()


def upstream(row, result):
    if row.source_system == "FR-PRO":
        require(
            isinstance(row, PayableInvoice)
            and row.currency == "INR"
            and scoped_ap_handoffs(row.hospital_id)
            .filter(
                pk=UUID(row.source_reference),
                supplier=row.supplier,
                net_payable_amount=row.amount,
                gross_invoice_amount=F("supplier_invoice__submitted_amount"),
                supplier_invoice__invoice_number=row.invoice_number,
                supplier_invoice__invoice_date=row.invoice_date,
                supplier_invoice__match_status="exact_match",
                status__in=["posted", "pending_finance_integration"],
            )
            .filter(
                net_payable_amount=F("gross_invoice_amount") - F("return_credit_amount")
            )
            .exists(),
            "Procurement mismatch.",
        )
    elif row.source_system == "FR-BIL":
        from apps.billing.models import Invoice

        bill = Invoice.objects.filter(pk=UUID(row.source_reference), hospital_id=row.hospital_id,
            currency=row.currency, net_amount=row.amount, status__in=["final", "part_paid", "paid"]).first()
        require(isinstance(row, ReceivableInvoice) and bill is not None, "Billing mismatch.")
        values = result.get("lines") or {"invoice": result}
        reverse = sum((Decimal(v["gst"]) for v in values.values()
                       if v["treatment"] == "reverse-charge"), Decimal("0.00"))
        require(bill.tax_amount == Decimal(result["gst"]) - reverse,
                "Billing tax differs from amounts charged to the patient.")
        snapshot = bill.pricing_snapshot or {}
        if snapshot:
            require(Decimal(snapshot["withheld"]) == Decimal(result["withheld"])
                    and Decimal(snapshot["reverse_tax"]) == reverse,
                    "Withholding or reverse charge differs from the Billing snapshot.")
            if "lines" in result:
                original = {k: v for k, v in snapshot["lines"].items() if Decimal(v["net"]) > 0}
                require(set(original) == set(values), "Use each positive Billing invoice item ID once.")
                for key, item in original.items():
                    candidate = values[key]
                    require(item["treatment"] == candidate["treatment"] and item["basis"] == candidate["basis"]
                            and Decimal(item["net"]) == Decimal(candidate["gross"])
                            and Decimal(item["withheld"]) == Decimal(candidate["withheld"])
                            and {k: Decimal(v) for k, v in item["components"].items()}
                            == {k: Decimal(v) for k, v in candidate["components"].items()},
                            "Tax line differs from the original Billing calculation.")


def approved_inputs(hospital, side, key):
    data = (
        released_values(hospital, "tax_inputs")
        .get(side, {})
        .get(str(key))
    )
    require(
        isinstance(data, dict)
        and data.get("approved") is True
        and isinstance(data.get("contract"), str)
        and data["contract"].strip(),
        "Missing approved source contract.",
    )
    return data


def resolve(row, side, data):
    require(
        row.status in ("approved", "posted", "partial", "paid", "overdue")
        and row.invoice_date <= timezone.localdate()
        and data["system"] == row.source_system
        and data["reference"] == row.source_reference
        and data["invoice"] == row.invoice_number,
        "Source must be approved and match its contract.",
    )
    require(data.get("withholding_scope") in (None, "per_line", "per_invoice", "cumulative"),
            "Unsupported withholding scope.")
    require(("cumulative" in data) == (data.get("withholding_scope") == "cumulative"),
            "Cumulative evidence must match its approved scope.")
    if "lines" in data:
        require(data.get("withholding_scope") in (None, "per_line", "cumulative"),
                "Multi-line inputs require explicit withholding scope.")
        cumulative = data.get("withholding_scope") == "cumulative"
        rules_by_line = {}
        details = data["lines"]
        require(isinstance(details, list) and 0 < len(details) <= 1000,
                "Supply approved invoice line details.")
        results = {}
        for item in details:
            require(isinstance(item, dict) and set(item) == {
                "id", "jurisdiction", "category", "amount", "discount", "adjustment"
            }, "Each tax line requires its own classification and consideration.")
            line_id = item["id"]
            require(isinstance(line_id, str) and line_id.strip() == line_id and 0 < len(line_id) <= 160
                    and line_id not in results, "Invalid or duplicate source line.")
            rule, values = line_calculation(row, side, {**item, "contract": data["contract"]})
            if not results:
                policy = rule
            if values["withholding_kind"] is not None:
                rules_by_line[line_id] = rule
                require(cumulative or data.get("withholding_scope") == "per_line",
                        "An explicit line withholding contract is required.")
            results[line_id] = {**values, "policy": str(rule.pk), "version": rule.version,
                "jurisdiction": item["jurisdiction"], "category": item["category"],
                "basis": rule.terms["basis"], "calculation_reference": rule.terms["calculation_reference"]}
        if cumulative:
            spec = data["cumulative"]
            require(isinstance(spec, dict) and rules_by_line, "Missing cumulative line configuration.")
            groups = spec.get("groups", {"": spec})
            require(isinstance(groups, dict) and 0 < len(groups) <= len(rules_by_line),
                    "Supply non-empty cumulative groups.")
            covered = set()
            for name, group in groups.items():
                require(isinstance(group, dict) and isinstance(name, str)
                        and ("groups" not in spec or (name.strip() and name == name.strip()))
                        and isinstance(group.get("line_order"), list) and group["line_order"],
                        "Each withholding group requires a stable name and ordered lines.")
                keys = group["line_order"]
                require(all(isinstance(k, str) and k in rules_by_line for k in keys)
                        and len(set(keys)) == len(keys) and not covered.intersection(keys),
                        "Invalid or repeated withholding line.")
                covered.update(keys)
                first = rules_by_line[keys[0]]
                require(all(withholding_basis(rules_by_line[k]) == withholding_basis(first) for k in keys),
                        "Group lines by compatible withholding rules.")
                group = {**group, "party": spec["party"]}
                prior = cumulative_history(row, side, first, {**data, "cumulative": group}, name)
                for key in keys:
                    results[key]["withholding_group"] = name
                    prior = cumulative_amount(rules_by_line[key], results[key], group, *prior)
            require(covered == set(rules_by_line), "Every withholding line needs a group.")
        result = line_totals(results)
    else:
        policy, result = line_calculation(row, side, data)
        if data.get("withholding_scope") == "cumulative":
            cumulative_amount(policy, result, data["cumulative"],
                              *cumulative_history(row, side, policy, data))
    require(
        Decimal(result["gross"]) == row.amount, "Calculated gross differs from source."
    )
    upstream(row, result)
    if row.source_system in ("FR-PRO", "FR-BIL"):
        # Prevent duplicate registration through a second AP/AR identity.
        require(
            str(UUID(row.source_reference)) == row.source_reference
            and not FinanceTaxSnapshot.objects.filter(
                hospital_id=row.hospital_id,
                inputs__system=row.source_system,
                inputs__reference=row.source_reference,
            ).exists(),
            "Noncanonical or previously registered upstream source.",
        )
    return policy, result


def withholding_basis(policy):
    rules = policy.terms["rules"]
    return rules["withholding"], rules["rounding"]


def cumulative_history(row, side, policy, data, group_name=""):
    """Use only explicit reviewed period, party, threshold strategy and prior evidence."""
    rules = policy.terms["rules"]
    w = rules["withholding"]
    spec = data["cumulative"]
    require(w and isinstance(spec, dict) and spec["strategy"] in ("excess", "full_on_threshold"),
            "A cumulative calculation requires approved withholding and threshold treatment.")
    start, end = date.fromisoformat(spec["from"]), date.fromisoformat(spec["until"])
    party = row.supplier_id if side == "ap" else row.debtor_id
    require(party and spec["party"] == str(party) and start <= row.invoice_date <= end,
            "Cumulative party or date mismatch.")
    prior = FinanceTaxSnapshot.objects.filter(
        hospital_id=row.hospital_id, source_type=side, inputs__currency=row.currency,
        inputs__cumulative__party=str(party), inputs__contract=data["contract"],
        source_date__range=(start, end),
    ).prefetch_related("credits")
    history_rules = {}
    base = deducted = Decimal("0.00")
    for snap in prior:
        old = snap.inputs["cumulative"]
        require(("groups" in old) == bool(group_name),
                "Reconcile historical grouping before changing cumulative scope.")
        if group_name:
            if group_name not in old["groups"]:
                continue
            old = old["groups"][group_name]
        require(snap.source_date <= row.invoice_date
                and all(old[key] == spec[key] for key in ("strategy", "from", "until")),
                "Overlapping or changed cumulative contract requires reconciliation.")
        for entry in [snap, *snap.credits.all()]:
            require(entry.hospital_id == row.hospital_id and entry.source_date <= row.invoice_date,
                    "Cumulative history has later or out-of-scope adjustments.")
            if "lines" in entry.result:
                parts = [(item["policy"], item) for item in entry.result["lines"].values()
                         if item["withholding_kind"] is not None and item.get("withholding_group", "") == group_name]
            else:
                parts = [(str(snap.proposal_id), entry.result)]
            for policy_id, part in parts:
                if policy_id not in history_rules:
                    historic = FinancePolicyProposal.objects.filter(
                        hospital_id=row.hospital_id, kind="tax", pk=policy_id).first()
                    require(historic is not None, "Missing historical withholding policy.")
                    history_rules[policy_id] = withholding_basis(historic)
                require(history_rules[policy_id] == withholding_basis(policy),
                        "Changed withholding treatment needs an approved reconciliation.")
                base += Decimal(part[w["base"]])
                deducted += Decimal(part["withheld"])
    require(base == number(spec["previous_base"]) and deducted == number(spec["previous_withheld"]),
            "Prior cumulative figures do not match the immutable register.")
    return base, deducted


def cumulative_amount(policy, result, spec, base, deducted):
    from decimal import localcontext

    rules = policy.terms["rules"]
    w = rules["withholding"]
    with localcontext() as context:
        context.prec = 80
        total = base + Decimal(result[w["base"]])
        threshold = number(w["threshold"])
        if spec["strategy"] == "excess":
            subject = max(Decimal(0), total - threshold)
        else:
            subject = total if total >= threshold else Decimal(0)
        due = (subject * number(w["rate"]) / 100).quantize(
            Decimal("0.01"), rounding=ROUNDINGS[rules["rounding"]]
        ) - deducted
        gross = Decimal(result["gross"])
        require(0 <= due <= gross, "Reconcile cumulative withholding before registration.")
        result.update(withheld=str(due), payable=str(gross - due), cumulative_base=str(total))
        return total, deducted + due


def line_calculation(row, side, data):
    key = (data["jurisdiction"], data["category"], side, row.currency, data["contract"])
    matches = [
        p
        for p in FinancePolicyProposal.objects.filter(
            hospital_id=row.hospital_id,
            kind="tax",
            effective_from__lte=row.invoice_date,
        ).prefetch_related("events")
        if state(p) == "ACTIVE"
        and (not p.effective_until or row.invoice_date <= p.effective_until)
        and tax_key(p) == key
    ]
    require(len(matches) == 1, "Missing or ambiguous effective tax policy.")
    policy = matches[0]
    result = calculate(
        policy.terms, data["amount"], data["discount"], data["adjustment"]
    )
    return policy, result


def line_totals(results):
    totals = {}
    for key in ("net", "gross", "gst", "withheld", "payable", "rounding_difference"):
        totals[key] = str(sum(Decimal(item[key]) for item in results.values()))
    components = {}
    for item in results.values():
        for name, amount in item["components"].items():
            components[name] = str(Decimal(components.get(name, "0")) + Decimal(amount))
    kinds = {item["withholding_kind"] for item in results.values() if item["withholding_kind"]}
    if len(kinds) > 1:
        require(all(item.get("withholding_group") for item in results.values() if item["withholding_kind"]),
                "Separate incompatible withholding types into explicit groups.")
    return {**totals, "lines": results, "components": components,
            "treatment": "line-specific", "withholding_kind": "mixed" if len(kinds) > 1 else next(iter(kinds), None)}


def register_credit(original, previous, data):
    if "lines" not in original:
        require("lines" not in data, "Credit granularity differs from the original.")
        return credit_result(original, previous, data)
    require("allocation" not in data, "Use only line allocations for this credit.")
    parts = data.get("lines")
    require(isinstance(parts, dict) and parts and set(parts) <= set(original["lines"]),
            "Specify credit allocations by original source line.")
    history = list(previous)
    results = {}
    for key, amount in parts.items():
        require(isinstance(amount, dict), "Invalid credit line.")
        earlier = [p["lines"][key] for p in history if key in p["lines"]]
        results[key] = credit_result(original["lines"][key], earlier, amount)
    result = line_totals(results)
    require(-Decimal(result["gross"]) == number(data["amount"]),
            "Credit lines do not match the approved amount.")
    return result


def component_check(lines, result, bindings):
    """Compare only explicitly identified account sides with immutable amounts."""
    if bindings is None:
        return "GROSS_MATCH_ONLY"
    expected = {
        "gst." + name: Decimal(value) for name, value in result["components"].items()
    }
    if result.get("lines") and any(line.get("withholding_group") for line in result["lines"].values()):
        for line in result["lines"].values():
            if line.get("withholding_group"):
                key = "withheld." + line["withholding_group"]
                expected[key] = expected.get(key, Decimal(0)) + abs(Decimal(line["withheld"]))
    elif result["withholding_kind"]:
        expected["withheld"] = Decimal(result["withheld"])
    if not expected or not isinstance(bindings, dict) or set(bindings) != set(expected):
        return "MAPPING_INCOMPLETE"
    seen = set()
    for name, amount in expected.items():
        spec = bindings[name]
        if not isinstance(spec, dict) or spec.get("side") not in ("debit", "credit"):
            return "MAPPING_INCOMPLETE"
        account = spec.get("account")
        if not isinstance(account, str) or account in seen:
            return "MAPPING_INCOMPLETE"
        seen.add(account)
        matches = [line for line in lines if str(line.account_id) == account]
        opposite = "credit" if spec["side"] == "debit" else "debit"
        if sum(getattr(line, spec["side"]) for line in matches) != amount or any(
            getattr(line, opposite) for line in matches
        ):
            return "COMPONENT_MISMATCH"
    return "COMPONENTS_MATCH"


def reconciliation(snapshot):
    if snapshot.credit_of_id:
        label = "ALLOCATED_CREDIT" if snapshot.inputs.get("allocation") or snapshot.inputs.get("lines") else "FULL_REMAINDER_CREDIT"
        binding = snapshot.inputs.get("credit_journal")
        if not isinstance(binding,dict):
            return label,"CREDIT_GL_UNVERIFIED"
        try:
            key = UUID(str(binding.get("id")))
        except ValueError:
            return label,"MISMATCH"
        entry = JournalEntry.objects.filter(
            hospital_id=snapshot.hospital_id,pk=key,status="posted",entry_date=snapshot.source_date,
            source_reference=str(snapshot.source_id),source_system=binding.get("system")
        ).first()
        amount = -Decimal(snapshot.result["gross"])
        if (not entry or not entry.source_system or entry.total_debit!=amount
                or entry.total_credit!=amount or JournalEntry.objects.filter(reversal_of=entry).exists()):
            return label,"MISMATCH"
        lines=list(entry.lines.select_related("account"))
        if (any(line.account.hospital_id!=snapshot.hospital_id for line in lines)
                or sum(line.debit for line in lines)!=amount or sum(line.credit for line in lines)!=amount):
            return label,"MISMATCH"
        positive = {**snapshot.result,"withheld":str(-Decimal(snapshot.result["withheld"])),
                    "components":{k:str(-Decimal(v)) for k,v in snapshot.result["components"].items()}}
        return label,component_check(lines,positive,snapshot.inputs.get("gl_components"))
    obj = invoice(snapshot.hospital_id, snapshot.source_type, snapshot.source_id)
    data = snapshot.inputs
    if (
        not obj
        or obj.amount != Decimal(snapshot.result["gross"])
        or obj.invoice_date != snapshot.source_date
        or obj.currency != data["currency"]
        or obj.invoice_number != data["invoice"]
        or obj.source_reference != data["reference"]
        or obj.source_system != data["system"]
        or obj.status not in ("approved", "posted", "partial", "paid", "overdue")
    ):
        return "MISMATCH", "UNVERIFIED"
    try:
        upstream(obj, snapshot.result)
    except (ValidationError, ValueError, KeyError, TypeError, ArithmeticError):
        return "MISMATCH", "UNVERIFIED"
    entry = obj.journal_entry
    if not entry:
        return "MATCH", "UNPOSTED"
    lines = list(entry.lines.select_related("account"))
    if (
        entry.hospital_id != obj.hospital_id
        or getattr(getattr(entry, "reversal_entry", None), "status", None) == "posted"
        or entry.status != "posted"
        or entry.source_system != "FR-FIN-SUBLEDGER"
        or entry.source_reference != str(obj.id)
        or any(line.account.hospital_id != obj.hospital_id for line in lines)
        or entry.total_debit != obj.amount
        or entry.total_credit != obj.amount
        or sum(line.debit for line in lines) != obj.amount
        or sum(line.credit for line in lines) != obj.amount
    ):
        return "MATCH", "MISMATCH"
    return "MATCH", component_check(lines, snapshot.result, data.get("gl_components"))


def billing_register(hospital, start, end):
    """Separate source register. Never add Billing and imported AR for the same supply."""
    from apps.billing.models import Invoice
    from apps.integration.models import IntegrationOutbox
    from apps.payments.models import InvoiceBalanceEntry

    bills = Invoice.objects.filter(hospital_id=hospital, finalized_at__isnull=False)
    notes = InvoiceBalanceEntry.objects.filter(hospital_id=hospital, invoice__hospital_id=hospital,
        decision="approved", kind__in=["credit", "debit", "reversal"]).select_related("invoice", "original")
    if start:
        bills = bills.filter(billing_date__gte=start)
        notes = notes.filter(decided_at__date__gte=start)
    if end:
        bills = bills.filter(billing_date__lte=end)
        notes = notes.filter(decided_at__date__lte=end)
    rows = []
    for invoice in bills.order_by("billing_date", "pk"):
        snapshot = invoice.pricing_snapshot
        lines = snapshot.get("lines", {})
        reconciled = (lines and sum(Decimal(v["tax"]) for v in lines.values()) == invoice.tax_amount
                      and sum(Decimal(v["net"]) for v in lines.values()) == invoice.net_amount)
        rows.append({"number": invoice.invoice_number, "date": invoice.billing_date,
                     "kind": "invoice", "currency": invoice.currency, "tax": str(invoice.tax_amount),
                     "state": "cancelled" if invoice.status == "cancelled" else "matched" if reconciled else "review",
                     "components": snapshot.get("breakdown", [])})
    for note in notes.order_by("decided_at", "pk"):
        base = note.original if note.kind == "reversal" else note
        if not base or base.kind == "advance":
            continue
        event = IntegrationOutbox.objects.filter(aggregate_id=note.pk, event_type="billing.balance.approved.v1",
            payload__hospital_id=str(hospital), payload__invoice_id=str(note.invoice_id)).first()
        spec = event.payload.get("tax_allocation") if event else None
        line = note.invoice.pricing_snapshot.get("lines", {}).get(spec.get("line_id")) if spec else None
        matched = line and line["policy_id"] == spec["policy_id"]
        tax = None
        if matched:
            sign = (-1 if base.kind == "credit" else 1) * (-1 if note.original_id else 1)
            tax = Decimal("0.00") if spec["reverse_charge"] else sum(
                map(Decimal, spec["components"].values()), Decimal("0.00"))
            matched = Decimal(spec["base"]) + tax == note.amount
            tax = str(sign * tax)
        rows.append({"number": note.reference, "date": note.decided_at.date(),
                     "invoice": note.invoice.invoice_number, "kind": note.kind,
                     "currency": note.invoice.currency, "tax": tax,
                     "components": spec.get("components") if spec else None,
                     "state": "matched" if matched else "review"})
    return rows


def report(request, hospital):
    start, end = _get_date_filters(request)
    where = {"hospital_id": hospital}
    if start:
        where["source_date__gte"] = start
    if end:
        where["source_date__lte"] = end
    rows, totals = [], {}
    for snap in (
        FinanceTaxSnapshot.objects.filter(**where)
        .select_related("proposal")
        .order_by("-source_date")
    ):
        source, gl = reconciliation(snap)
        currency = snap.inputs["currency"]
        sums = totals.setdefault(
            currency, {"gst": Decimal(0), "withheld": Decimal(0), "gross": Decimal(0)}
        )
        for field in sums:
            sums[field] += Decimal(snap.result[field])
        rows.append(
            {
                "id": str(snap.pk),
                "source": snap.source_type,
                "source_id": str(snap.source_id),
                "date": snap.source_date,
                "contract": snap.inputs["contract"],
                "currency": currency,
                "policy": snap.proposal.name if "lines" not in snap.result else "See line details",
                "version": snap.proposal.version if "lines" not in snap.result else None,
                "jurisdiction": snap.proposal.terms["jurisdiction"] if "lines" not in snap.result else "See line details",
                "classification": snap.proposal.terms["category"] if "lines" not in snap.result else "See line details",
                "basis": snap.proposal.terms["basis"] if "lines" not in snap.result else "See line details",
                "calculation_reference": snap.proposal.terms["calculation_reference"] if "lines" not in snap.result else "See line details",
                "result": snap.result,
                "source_check": source,
                "gl": gl,
                "credit_of": snap.credit_of_id,
            }
        )
    errors = list(
        FinanceTaxException.objects.filter(**where)
        .order_by("-created_at")
        .values("source_type", "source_id", "source_date", "reason", "created_at")
    )
    return {
        "billing_sources": billing_register(hospital, start, end),
        "register": rows,
        "exceptions": errors,
        "totals": {
            c: {k: str(v) for k, v in values.items()} for c, values in totals.items()
        },
        "technical": "CALCULATED" if rows else "NO_SNAPSHOTS",
        "configured_policy": "APPROVED_AT_CALCULATION" if rows else "UNVERIFIED",
        "external_statutory": "UNVERIFIED",
        "complete": False,
    }


class TaxRegister(FinanceScopedView):
    permission_map = {
        "POST": [("FR-FIN", "tax_register", "create")],
        "GET": [("FR-FIN", "tax_register", "view")],
    }

    def get(self, request):
        permission(request, "report", "view")
        return api_success(report(request, self.hospital_id(request)), request=request)

    @transaction.atomic
    def post(self, request):
        return self.register(request, request.data)

    @transaction.atomic
    def register(self, request, data):
        permission(request, "tax_register", "create")
        hospital = self.hospital_id(request)
        HospitalProfile.objects.select_for_update().get(pk=hospital)
        side = serializers.ChoiceField(choices=["ap", "ar", "credit"]).run_validation(
            data.get("source_type")
        )
        key = serializers.UUIDField().run_validation(data.get("source_id"))
        require(
            set(data) == {"source_type", "source_id"},
            "Supply source identity only.",
        )
        permission(request, "tax_register", "view")
        if side != "credit":
            permission(request, side + "_invoice", "view")
        identity = {"source_type": side, "source_id": key, "hospital_id": hospital}
        existing = FinanceTaxSnapshot.objects.filter(**identity).first()
        if existing:
            if existing.credit_of_id:
                permission(request, existing.credit_of.source_type + "_invoice", "view")
            return api_success(
                {"id": str(existing.pk), "replayed": True}, request=request
            )
        original = None
        when = timezone.localdate()
        if side != "credit":
            row = invoice(hospital, side, key, True)
            if not row:
                raise NotFound()
            when = row.invoice_date
        try:
            data = approved_inputs(hospital, side, key)
            if side == "credit":
                original = FinanceTaxSnapshot.objects.filter(
                    hospital_id=hospital,
                    pk=UUID(data["original"]),
                    credit_of__isnull=True,
                ).first()
                require(original is not None, "Missing original snapshot.")
                permission(request, original.source_type + "_invoice", "view")
                when = date.fromisoformat(data["date"])
                require(
                    original.source_date <= when <= timezone.localdate()
                    and data["currency"] == original.inputs["currency"],
                    "Credit date or currency does not match the original.",
                )
                previous = original.credits.filter(hospital_id=hospital)
                require(not previous.filter(source_date__gt=when).exists(),
                        "Credit predates an existing credit for this transaction.")
                policy = original.proposal
                result = register_credit(original.result, previous.values_list("result",flat=True), data)
            else:
                policy, result = resolve(row, side, data)
                data = {**data, "currency": row.currency}
        except (
            ValidationError,
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
            ArithmeticError,
        ) as exc:
            reason = (
                str(exc.detail[0])
                if isinstance(exc, ValidationError) and isinstance(exc.detail, list)
                else "Invalid approved source configuration."
            )
            error = FinanceTaxException.objects.create(
                **identity,
                source_date=when,
                reason=reason,
                created_by_id=request.user.pk,
            )
            audit(request, error, "tax.exception", reason=reason)
            return Response({"detail": reason}, status=400)
        snap = FinanceTaxSnapshot(
            **identity,
            source_date=when,
            proposal=policy,
            credit_of=original,
            inputs=data,
            result=result,
            created_by_id=request.user.pk,
        )
        append_evidence(snap)
        audit(request, snap, "tax.calculated", policy=str(policy.pk), source=str(key))
        return api_success(
            {"id": str(snap.pk), "replayed": False}, request=request, status=201
        )


def posting_lines(invoice_row, side, mapping):
    """Only use explicitly released pairs. Never infer the tax side from its label."""
    from types import SimpleNamespace

    from .models import FinancePostingMapping
    from .policy_bindings import mapping_authorized

    key = "ar" if side == "receivable" else "ap"
    hospital = invoice_row.hospital_id
    snapshot = FinanceTaxSnapshot.objects.filter(hospital_id=hospital, source_type=key,
        source_id=invoice_row.pk).first()
    current = released_values(hospital, "tax_inputs").get(key, {}).get(str(invoice_row.pk))
    if current is not None and not isinstance(current, dict):
        raise ValidationError("Invalid tax source configuration.")
    if not snapshot and invoice_row.source_system == "FR-BIL":
        from apps.billing.models import Invoice

        bill = Invoice.objects.filter(pk=invoice_row.source_reference, hospital_id=hospital).first()
        if not bill:
            raise ValidationError("Missing Billing source.")
        if bill.tax_amount or any(Decimal(str((bill.pricing_snapshot or {}).get(k) or "0"))
                                  for k in ("withheld", "reverse_tax")):
            raise ValidationError("Register Billing tax components before posting.")
    if current is not None and not snapshot:
        raise ValidationError("Register the approved tax source before posting.")
    if snapshot:
        require(current and {**current, "currency": invoice_row.currency} == snapshot.inputs,
                "Tax evidence changed. Reconcile the original snapshot before posting.")
        require(reconciliation(snapshot)[0] == "MATCH", "Tax source differs from the invoice.")
    pairs = snapshot.inputs.get("posting_splits") if snapshot else None
    lines = []
    if pairs is None:
        pairs = [{"component": mapping.component, "amount": str(invoice_row.amount)}]
    require(isinstance(pairs, list) and 0 < len(pairs) <= 1000, "Invalid posting components.")
    total = Decimal("0.00")
    for pair in pairs:
        require(isinstance(pair, dict) and set(pair) == {"component", "amount"}
                and isinstance(pair["component"], str), "An explicit posting component is required.")
        value = number(pair["amount"])
        require(value > 0 and value == value.quantize(Decimal("0.01")), "Invalid split amount.")
        candidates = list(FinancePostingMapping.objects.select_related("debit_account", "credit_account")
            .filter(hospital_id=hospital, source_system="FR-FIN", component=pair["component"],
                    is_active=True)[:2])
        require(len(candidates) == 1 and mapping_authorized(candidates[0], invoice_row.invoice_date),
                "Missing or ambiguous approved posting component.")
        pair_mapping = candidates[0]
        require((pair_mapping.debit_account_id == mapping.debit_account_id if key == "ar"
                 else pair_mapping.credit_account_id == mapping.credit_account_id),
                "Every split must preserve the approved subledger control account.")
        total += value
        lines.extend([
            {"account_id": pair_mapping.debit_account_id, "debit": value, "credit": Decimal("0.00")},
            {"account_id": pair_mapping.credit_account_id, "debit": Decimal("0.00"), "credit": value},
        ])
    require(total == invoice_row.amount, "Components do not match the document total.")
    if snapshot and (snapshot.inputs.get("gl_components") is not None
                     or Decimal(snapshot.result["gst"]) or Decimal(snapshot.result["withheld"])):
        require(component_check([SimpleNamespace(**line) for line in lines], snapshot.result,
                                snapshot.inputs.get("gl_components")) == "COMPONENTS_MATCH",
                "Tax component amounts or account directions do not reconcile.")
    return lines
