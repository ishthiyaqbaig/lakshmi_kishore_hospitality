"""Hospital-owned configuration. Secrets and provider payloads never enter policy terms."""
import json
from pathlib import Path

from django.conf import settings
from rest_framework.exceptions import ValidationError

from .models import FinancePolicyProposal

SOURCES = {
    "appointments": "FINANCE_POLICY_AUTHORITIES",
    "limits": "FINANCE_LIMIT_AUTHORITIES",
    "billing": "FINANCE_BILLING_RECEIVABLES",
    "billing_journals": "FINANCE_BILLING_JOURNALS",
    "settlements": "FINANCE_PAYOUT_EVIDENCE",
    "tax_inputs": "FINANCE_TAX_SOURCES",
    "reporting": "FINANCE_REPORT_SCOPE",
    "routing": "FINANCE_APPROVAL_ROUTES",
    "corrections": "FINANCE_SOURCE_CORRECTIONS",
}


def unique_pairs(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("Duplicate configuration key")
        data[key] = value
    return data


def reject_constant(_value):
    raise ValueError("Non-finite configuration number")


def catalog(hospital):
    location = getattr(settings, "FINANCE_RELEASE_FILE", "")
    if not location:
        return {}
    try:
        path = Path(location)
        if not path.is_absolute() or path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError
        root = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs, parse_constant=reject_constant)
        data = root.get(str(hospital), {})
        if not isinstance(data, dict) or set(data)-set(SOURCES):
            raise ValueError
        return data
    except (OSError, ValueError, TypeError, AttributeError, RecursionError) as exc:
        raise ValidationError("Finance configuration cannot be read safely.") from exc


def version(hospital, category, revision):
    source = catalog(hospital).get(category, {})
    try:
        item = source[revision]
        if (item["approved"] is True and isinstance(item["reference"], str)
                and item["reference"].strip() and isinstance(item["values"], dict)):
            return item
    except (TypeError, KeyError):
        pass
    raise ValidationError("An approved configuration revision is required.")


def binding(hospital, category):
    from .governance import state

    legacy = getattr(settings, SOURCES[category], {})
    values = legacy.get(str(hospital), {}) if isinstance(legacy, dict) else {}
    if not isinstance(values, dict):
        raise ValidationError("Invalid hospital configuration.")
    if category=="appointments":
        # Bootstrap and owner appointments must never be self-administered.
        root = catalog(hospital)
        if category in root:
            if values:
                raise ValidationError("Ambiguous authority sources.")
            return version(hospital, category, "external")["values"]
        return values
    candidates = FinancePolicyProposal.objects.filter(
        hospital_id=hospital, kind="binding", terms__category=category
    ).prefetch_related("events")
    released = [r for r in candidates if any(e.action=="activate" for e in r.events.all())]
    if not released:
        return values
    active = [r for r in released if state(r)=="ACTIVE"]
    if len(active)!=1 or values:
        raise ValidationError("No unique current Finance configuration.")
    row = active[0]
    item = proposal_values(hospital, row)
    if item["reference"]!=row.owner_reference or fingerprint(item)!=row.terms["digest"]:
        raise ValidationError("Configuration changed after review.")
    if "values" in row.terms and category in ("billing", "limits", "tax_inputs", "corrections"):
        # Approval is derived exclusively from the unique, active, digest-checked revision.
        def approved(records):
            return {key: {**spec, "approved": True} for key, spec in records.items()}

        if category in ("limits", "tax_inputs"):
            return {key: approved(records) for key, records in item["values"].items()}
        return approved(item["values"])
    if category == "billing_journals" and "values" in row.terms:
        return {key: {**spec, "approved": True, "approval_reference": row.owner_reference}
                for key, spec in item["values"].items()}
    return item["values"]


def fingerprint(item):
    import hashlib

    encoded = json.dumps(item, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def validate_binding(hospital, row):
    category = row.terms["category"]
    if category not in SOURCES or category=="appointments" or row.name != category:
        raise ValidationError("Unsupported configuration category.")
    item = proposal_values(hospital, row)
    if item["reference"]!=row.owner_reference or fingerprint(item)!=row.terms["digest"]:
        raise ValidationError("The proposal must reference the reviewed configuration exactly.")
    if "values" in row.terms and category in OPERATIONAL:
        validate_records(hospital, category, item["values"])
    if getattr(settings,SOURCES[category],{}).get(str(hospital)):
        raise ValidationError("Resolve conflicting deployment configuration before release.")


def available(hospital):
    for category, revisions in catalog(hospital).items():
        if not isinstance(revisions,dict):
            raise ValidationError("Expected versioned Finance configuration.")
        for revision in revisions:
            item=version(hospital,category,revision)
            yield {"id":f"{category}/{revision}", "name":category, "revision":revision,
                   "reason":item["reference"],"digest":fingerprint(item),
                   "status":"External appointment" if category=="appointments" else "Available for review",
                   "records":len(item["values"])}


def operational_values(category, reference, values):
    """No credentials, appointment grants or provider assertions in the proposal body."""
    import re
    from uuid import UUID

    try:
        if not isinstance(values, dict) or not values or len(json.dumps(values)) > 64000:
            raise ValueError
        if category in OPERATIONAL:
            validate_records(None, category, values)
        elif category == "routing":
            if set(values) != {"financial_adjustment"}:
                raise ValueError
            route = values["financial_adjustment"]
            if (set(route) != {"reference", "steps"} or not isinstance(route["reference"], str)
                    or not route["reference"].strip() or not isinstance(route["steps"], list)
                    or not route["steps"]):
                raise ValueError
            last = -1
            for step in route["steps"]:
                delay = step["after_seconds"]
                users = step["principals"]
                if (set(step) != {"after_seconds", "principals"} or type(delay) is not int
                        or delay <= last or (last == -1 and delay != 0)
                        or not isinstance(users, list) or not users or len(set(users)) != len(users)
                        or any(str(UUID(u)) != u for u in users)):
                    raise ValueError
                last = delay
        elif category == "billing_journals":
            from decimal import Decimal
            for key, instruction in values.items():
                if (str(UUID(key)) != key or not isinstance(instruction, dict)
                        or set(instruction) != {"digest", "date", "kind", "currency", "components"}
                        or not re.fullmatch("[0-9a-f]{64}", instruction["digest"])
                        or not isinstance(instruction["components"], dict) or not instruction["components"]):
                    raise ValueError
                for component, amount in instruction["components"].items():
                    if (not component.strip() or len(component) > 80
                            or not re.fullmatch(r"[0-9]{1,12}(\.[0-9]{1,2})?", amount)
                            or Decimal(amount) <= 0):
                        raise ValueError
        elif category == "reporting":
            if set(values) - {"cash_codes", "cash_scope_verified", "department_allocations", "statements"}:
                raise ValueError
            codes = values.get("cash_codes", [])
            if (not isinstance(codes, list) or any(not isinstance(c, str) or not c.strip() for c in codes)
                    or len(set(codes)) != len(codes) or type(values.get("cash_scope_verified", False)) is not bool):
                raise ValueError
            for line, centre in values.get("department_allocations", {}).items():
                if str(UUID(line)) != line or str(UUID(centre)) != centre:
                    raise ValueError
            for key, record in values.get("statements", {}).items():
                flags = {"reconciled", "classification_verified", "opening_verified"}
                if (not re.fullmatch("[0-9a-f]{64}", key) or set(record) - flags - {"reference"}
                        or not isinstance(record["reference"], str) or not record["reference"].strip()
                        or any(type(record.get(k, False)) is not bool for k in flags)):
                    raise ValueError
        else:
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as exc:
        raise ValidationError("Invalid operational configuration.") from exc
    return {"reference": reference, "values": values}


def proposal_values(hospital, row):
    category = row.terms["category"]
    if "values" not in row.terms:
        return version(hospital, category, row.terms["revision"])
    item = operational_values(category, row.owner_reference, row.terms["values"])
    if category == "billing_journals":
        from datetime import date
        from decimal import Decimal

        from .billing_intake import digest, events

        for key, rule in item["values"].items():
            event = events(hospital).filter(event_id=key).first()
            try:
                date.fromisoformat(rule["date"])
                if (not event or digest(event) != rule["digest"]
                        or rule["currency"] != event.payload["currency"] or rule["kind"] != event.payload["kind"]
                        or sum(Decimal(v) for v in rule["components"].values()) != Decimal(event.payload["amount"])):
                    raise ValueError
            except (TypeError, ValueError, KeyError, ArithmeticError) as exc:
                raise ValidationError("Journal instructions do not match the released event.") from exc
    if category == "reporting":
        from .models import FinanceAccount, FinanceCostCentre, JournalLine

        values = item["values"]
        codes = values.get("cash_codes", [])
        links = values.get("department_allocations", {})
        if (FinanceAccount.objects.filter(hospital_id=hospital, code__in=codes, account_type="asset",
                                         is_postable=True).count() != len(codes)
                or FinanceCostCentre.objects.filter(hospital_id=hospital, pk__in=set(links.values()),
                    department__hospital_id=hospital).count() != len(set(links.values()))
                or JournalLine.objects.filter(pk__in=list(links), entry__hospital_id=hospital,
                    entry__status="posted", account__hospital_id=hospital,
                    account__account_type__in=["revenue", "expense"],
                    cost_centre__department__isnull=True).count() != len(links)):
            raise ValidationError("Reporting configuration references unavailable ledger records.")
    return item


OPERATIONAL = {"billing", "limits", "settlements", "corrections", "tax_inputs"}


def validate_records(hospital, category, values):
    """Check structure on draft and recheck hospital ownership at each release gate."""
    import re
    from datetime import date
    from uuid import UUID

    from django.utils import timezone

    from apps.billing.access import hospital_id_for_grant
    from apps.billing.models import Invoice
    from apps.iam.models import User
    from apps.iam.services import active_grants_for_user

    from .models import (
        DebtorAccount,
        FinanceExpenseDraft,
        FinancePettyCashMovement,
        FinanceTaxSnapshot,
        JournalEntry,
    )

    def check(condition):
        if not condition:
            raise ValidationError(f"Invalid or unavailable {category} record in this hospital.")

    def identity(key):
        check(isinstance(key, str) and str(UUID(key)) == key)
        return key

    def text(*items):
        check(all(isinstance(v, str) and v.strip() and len(v) <= 200 for v in items))

    def principal(key):
        identity(key)
        if hospital:
            actor = User.objects.filter(pk=key, is_active=True, account_state="active").first()
            check(actor and any(str(hospital_id_for_grant(g)) == str(hospital)
                                for g in active_grants_for_user(actor).filter(workspace__slug="finance")))

    def money(value):
        check(isinstance(value, str) and re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,2})?", value))

    try:
        for key, spec in values.items():
            check(isinstance(spec, dict) and spec)
            if category == "tax_inputs":
                check(key in ("ar", "ap", "credit"))
                for source, data in spec.items():
                    identity(source)
                    check(isinstance(data, dict) and "approved" not in data)
                    text(data["contract"])
                    common = {"contract", "lines", "amount", "gl_components", "currency"}
                    if key == "credit":
                        check(set(data) <= common | {"original", "date", "allocation", "credit_journal"})
                        identity(data["original"])
                        date.fromisoformat(data["date"])
                        money(data["amount"])
                        if hospital:
                            from .tax_register import register_credit
                            original = FinanceTaxSnapshot.objects.filter(hospital_id=hospital, pk=data["original"],
                                credit_of__isnull=True, inputs__currency=data["currency"]).first()
                            check(original and original.source_date <= date.fromisoformat(data["date"]) <= timezone.localdate())
                            prior = FinanceTaxSnapshot.objects.filter(hospital_id=hospital, source_type="credit",
                                                                      source_id=source).first()
                            if prior:
                                check(prior.inputs == {**data, "approved": True})
                            else:
                                register_credit(original.result, original.credits.filter(hospital_id=hospital)
                                                .values_list("result", flat=True), data)
                    else:
                        check(set(data) <= common | {"system", "reference", "invoice", "jurisdiction", "category",
                              "discount", "adjustment", "withholding_scope", "cumulative", "posting_splits"})
                        text(data["system"], data["reference"], data["invoice"])
                        if hospital:
                            from .tax_register import invoice, resolve
                            row = invoice(hospital, key, source)
                            check(row and data.get("currency", row.currency) == row.currency)
                            prior = FinanceTaxSnapshot.objects.filter(hospital_id=hospital, source_type=key,
                                                                     source_id=source).first()
                            if prior:
                                check(prior.inputs == {**data, "approved": True, "currency": row.currency})
                            else:
                                resolve(row, key, data)
                continue
            identity(key)
            if category == "limits":
                principal(key)
                for policy_id, grant in spec.items():
                    identity(policy_id)
                    check(isinstance(grant, dict) and set(grant) <= {"terms", "from", "until", "maximum", "delegated_by"})
                    money(grant["maximum"])
                    check(date.fromisoformat(grant["from"]) <= date.fromisoformat(grant["until"]))
                    if hospital:
                        check(FinancePolicyProposal.objects.filter(hospital_id=hospital, kind="approval",
                              pk=policy_id, terms=grant["terms"]).exists())
                    if "delegated_by" in grant:
                        parent = identity(grant["delegated_by"])
                        base = values[parent][policy_id]
                        from decimal import Decimal
                        check(parent != key and "delegated_by" not in base and grant["terms"]["delegation"] == key
                              and base["from"] <= grant["from"] <= grant["until"] <= base["until"]
                              and Decimal(grant["maximum"]) <= Decimal(base["maximum"]))
            elif category == "billing":
                fields = {"contract", "debtor_id", "number", "currency", "amount", "due_date",
                          "gross_with_separate_settlements"}
                if spec.get("automatic") is True:
                    fields.update({"automatic", "grant", "schedule"})
                    identity(spec["grant"])
                    text(spec["schedule"])
                check(set(spec) == fields and type(spec["gross_with_separate_settlements"]) is bool)
                text(spec["contract"], spec["number"], spec["currency"])
                identity(spec["debtor_id"])
                money(spec["amount"])
                due = date.fromisoformat(spec["due_date"])
                if hospital:
                    bill = Invoice.objects.filter(hospital_id=hospital, pk=key, finalized_at__isnull=False,
                        invoice_number=spec["number"], currency=spec["currency"], net_amount__gt=0).first()
                    check(bill and str(bill.net_amount) == spec["amount"] and due >= timezone.localdate(bill.finalized_at)
                          and DebtorAccount.objects.filter(hospital_id=hospital, pk=spec["debtor_id"], is_active=True).exists())
            elif category == "settlements":
                check(set(spec) == {"contract", "lookup", "provider_reference", "journal_id"})
                text(spec["contract"], spec["lookup"], spec["provider_reference"])
                identity(spec["journal_id"])
                if hospital:
                    expense = FinanceExpenseDraft.objects.filter(hospital_id=hospital, pk=key, status="approved").first()
                    check(expense and JournalEntry.objects.filter(hospital_id=hospital, status="posted",
                        pk=spec["journal_id"], source_system="FR-FIN-EXPENSE", source_reference="expense:" + key,
                        total_debit=expense.amount, total_credit=expense.amount, reversal_entry__isnull=True).exists())
            elif category == "corrections":
                text(spec["reference"])
                money(spec["amount"])
                if "advance" in spec:
                    check(set(spec) == {"reference", "advance", "amount"} and identity(spec["advance"]) != key)
                    if hospital:
                        cash = FinancePettyCashMovement.objects.filter(hospital_id=hospital, status="posted")
                        row = cash.filter(pk=key, movement_type="return").first()
                        check(row and str(row.amount) == spec["amount"] and cash.filter(
                            pk=spec["advance"], movement_type="issue", fund_id=row.fund_id, custodian_assignment_id=row.custodian_assignment_id).exists())
                else:
                    check(set(spec) == {"reference", "amount", "date", "reason", "source"})
                    text(spec["reason"])
                    identity(spec["source"])
                    day = date.fromisoformat(spec["date"])
                    if hospital:
                        movement = FinancePettyCashMovement.objects.filter(hospital_id=hospital, pk=spec["source"],
                            journal_entry_id=key, journal_entry__hospital_id=hospital, journal_entry__entry_date__lte=day,
                            status="posted").first()
                        check(movement and str(movement.amount) == spec["amount"])
    except (KeyError, TypeError, AttributeError, ArithmeticError, ValueError) as exc:
        raise ValidationError(f"Invalid {category} record shape or source reference.") from exc
