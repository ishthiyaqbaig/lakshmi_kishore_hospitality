"""Read confirmed payment evidence through a deployment-owned adapter."""
from django.conf import settings
from django.utils.module_loading import import_string
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from .models import BillingRelease


def source(invoice):
    from apps.payments.advances import deposits

    external = external_source(invoice)
    if any(str(k).startswith(("CASH-", "TENDER-")) for k in external):
        raise ValidationError("External receipt conflicts with reserved counter references.")
    local = deposits(invoice)
    from apps.payments.models import AdvanceCashMovement

    for movement in AdvanceCashMovement.objects.filter(session__hospital_id=invoice.hospital_id,
            invoice__patient_id=invoice.patient_id, refund=None).exclude(method="cash"):
        proof = external.get(movement.reference, {})
        if (not isinstance(proof, dict) or proof.get("confirmed") is not True
                or proof.get("evidence") != movement.confirmation or proof.get("method") != movement.method
                or proof.get("amount") != str(movement.amount) or proof.get("currency") != movement.session.currency
                or proof.get("patient_id") != str(invoice.patient_id)):
            raise ValidationError("Provider confirmation changed. Reconcile the registered advance.")
        local["TENDER-" + str(movement.pk)]["provider_refunds"] = proof.get("refunds", {})
    captured = {v["evidence"] for v in local.values()}
    return {**{key: row for key, row in external.items() if isinstance(row, dict)
               and row.get("evidence") not in captured}, **local}


def external_source(invoice):
    hospital = str(invoice.hospital_id)
    adapter = getattr(settings, "BILLING_ADVANCE_PROVIDER", "")
    if not adapter:
        return settings.PAYMENT_ADVANCE_RECEIPTS.get(hospital, {})
    try:
        rows = import_string(adapter)(hospital_id=hospital, patient_id=str(invoice.patient_id))
    except Exception as exc:
        raise ValidationError("Payments evidence unavailable. Retry synchronization.") from exc
    if not isinstance(rows, dict) or any(
            not isinstance(k, str) or not k.strip() or not isinstance(r, dict)
            or r.get("hospital_id") != hospital or r.get("patient_id") != str(invoice.patient_id)
            for k, r in rows.items()):
        raise ValidationError("Provider returned unscoped evidence.")
    return rows


def eligible(invoice, data):
    return all(not data.get(k) or str(data[k]) == str(getattr(invoice, k))
               for k in ("encounter_id", "admission_id"))


def evidence(invoice, reference):
    data = source(invoice).get(reference)
    if (not isinstance(data, dict) or data.get("confirmed") is not True
            or data.get("patient_id") != str(invoice.patient_id)
            or not eligible(invoice, data) or not data.get("method")
            or data.get("currency") != invoice.currency or not data.get("evidence")):
        raise ValidationError("A confirmed payment for this patient is required.")
    from apps.payments.models import PaymentMethod

    if data.get("method") not in PaymentMethod.values:
        raise ValidationError("Confirmed payment method required.")
    amount = serializers.DecimalField(max_digits=14, decimal_places=2).run_validation(data.get("amount"))
    if amount <= 0:
        raise ValidationError("Invalid advance.")
    return {"amount": str(amount), "currency": invoice.currency, "patient_id": str(invoice.patient_id),
            "evidence": str(data["evidence"]), "method": data["method"],
            **{k: str(data[k]) for k in ("encounter_id", "admission_id") if data.get(k)}}


def confirmed(invoice):
    rows = source(invoice)
    issued = BillingRelease.objects.filter(hospital_id=invoice.hospital_id, kind="receipt",
                                            decision="approved", payload__patient_id=str(invoice.patient_id))
    for release in issued:
        data = rows.get(release.reference)
        if not data or data.get("confirmed") is not True or any(str(data.get(key)) != value for key, value in release.payload.items()):
            raise ValidationError("Issued receipt differs from Payments evidence.")
    rows = {r.reference: rows[r.reference] for r in issued if r.payload.get("method")}
    return {k: v for k, v in rows.items() if isinstance(v, dict) and eligible(invoice, v)
            and v.get("patient_id") == str(invoice.patient_id)}
