"""Register backed by reviewed AP/AR inputs. Never creates or edits journals."""

from datetime import date
from decimal import Decimal
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from apps.administration.models import HospitalProfile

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
from .tax_engine import calculate, credit_result, require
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

        require(
            isinstance(row, ReceivableInvoice)
            and Invoice.objects.filter(
                pk=UUID(row.source_reference),
                hospital_id=row.hospital_id,
                currency=row.currency,
                net_amount=row.amount,
                tax_amount=Decimal(result["gst"]),
                status__in=["final", "part_paid", "paid"],
            ).exists(),
            "Billing mismatch.",
        )


def approved_inputs(hospital, side, key):
    data = (
        getattr(settings, "FINANCE_TAX_SOURCES", {})
        .get(str(hospital), {})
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


def component_check(lines, result, bindings):
    """Compare only explicitly identified account sides with immutable amounts."""
    if bindings is None:
        return "GROSS_MATCH_ONLY"
    expected = {
        "gst." + name: Decimal(value) for name, value in result["components"].items()
    }
    if result["withholding_kind"]:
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
        label = "ALLOCATED_CREDIT" if snapshot.inputs.get("allocation") else "FULL_REMAINDER_CREDIT"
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
    except (ValidationError, ValueError):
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
                "policy": snap.proposal.name,
                "version": snap.proposal.version,
                "jurisdiction": snap.proposal.terms["jurisdiction"],
                "classification": snap.proposal.terms["category"],
                "basis": snap.proposal.terms["basis"],
                "calculation_reference": snap.proposal.terms["calculation_reference"],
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
        hospital = self.hospital_id(request)
        HospitalProfile.objects.select_for_update().get(pk=hospital)
        side = serializers.ChoiceField(choices=["ap", "ar", "credit"]).run_validation(
            request.data.get("source_type")
        )
        key = serializers.UUIDField().run_validation(request.data.get("source_id"))
        require(
            set(request.data) == {"source_type", "source_id"},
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
                result = credit_result(original.result, previous.values_list("result",flat=True), data)
            else:
                policy, result = resolve(row, side, data)
                data = {**data, "currency": row.currency}
        except (
            ValidationError,
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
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
