"""Exact charge-set releases. Never pick a primary encounter for a combined bill."""
from copy import copy

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .policy import terms


def context(hospital, patient, charges):
    encounters = {c.encounter_id for c in charges if c.encounter_id}
    admissions = {c.admission_id for c in charges if c.admission_id}
    if len(encounters) <= 1 and len(admissions) <= 1:
        return None
    from apps.ipd.models import Admission
    from apps.opd.models import Encounter

    links = dict(Admission.objects.filter(hospital_id=hospital, patient_id=patient,
        pk__in=admissions, cancelled_at__isnull=True).values_list("pk", "encounter_id"))
    if (len(links) != len(admissions) or Encounter.objects.filter(pk__in=encounters,
            department__hospital_id=hospital, patient_id=patient).count() != len(encounters)):
        raise ValidationError("Invalid consolidation episode.")
    ids = sorted(str(c.pk) for c in charges)
    rule = terms(hospital, "consolidations", ids[0])
    today = timezone.localdate().isoformat()
    from datetime import date
    try:
        for field in ("from", "until"):
            if date.fromisoformat(rule[field]).isoformat() != rule[field]:
                raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationError("Effective consolidation authorization required.") from exc
    if (len(set(ids)) != len(ids) or rule.get("patient") != str(patient)
            or not isinstance(rule.get("from"), str) or not isinstance(rule.get("until"), str)
            or not rule["from"] <= today <= rule["until"]
            or not isinstance(rule.get("charges"), dict) or sorted(rule["charges"]) != ids):
        raise ValidationError("An effective consolidation release for this exact selection is required.")
    for c in charges:
        expected = {"encounter": str(c.encounter_id) if c.encounter_id else None,
                    "admission": str(c.admission_id) if c.admission_id else None,
                    "payer": c.payer_category, "currency": c.currency}
        if (not c.encounter_id or (c.admission_id and links[c.admission_id] != c.encounter_id)
                or rule["charges"][str(c.pk)] != expected):
            raise ValidationError("Released episode or payer does not match the charge.")
    return {"approval": rule["approval"], "charges": rule["charges"]}


def incomplete(invoice, charges, lock):
    from .clinical import missing_episode_charges

    episodes = {c.admission_id: c.encounter_id for c in charges if c.admission_id}
    for admission in sorted(episodes, key=str):
        scoped = copy(invoice)
        scoped.admission_id, scoped.encounter_id = admission, episodes[admission]
        if missing_episode_charges(scoped, lock):
            return True
    return False


def trace(charge):
    return {"charge": str(charge.pk), "service": charge.service_code,
            "department": charge.tariff_snapshot.get("department"), "payer": charge.payer_category,
            "performed": charge.performed_at.isoformat(), "source": charge.source_module,
            "reference": str(charge.source_record_id), "key": charge.charge_key,
            "encounter": str(charge.encounter_id) if charge.encounter_id else None,
            "admission": str(charge.admission_id) if charge.admission_id else None,
            "tariff": str(charge.tariff_id), "price": str(charge.unit_price)}


def eligible(charge, hospital, patient, currency):
    from .models import InvoiceItem

    if (charge.hospital_id != hospital or charge.patient_id != patient or charge.currency != currency
            or charge.status != "pending" or charge.is_reversed
            or InvoiceItem.objects.filter(charge_request=charge, is_active=True).exists()):
        raise ValidationError("Unavailable, already billed or different patient, hospital or currency.")
    from apps.ipd.models import Admission
    from apps.opd.models import Encounter

    if not charge.encounter_id and not charge.admission_id:
        raise ValidationError("A valid hospital episode is required.")
    if charge.encounter_id and not Encounter.objects.filter(pk=charge.encounter_id, patient_id=patient,
            department__hospital_id=hospital).exists():
        raise ValidationError("Invalid encounter.")
    if charge.admission_id:
        admission = Admission.objects.filter(hospital_id=hospital, patient_id=patient, pk=charge.admission_id,
                                             cancelled_at__isnull=True).first()
        if not admission or (charge.encounter_id and charge.encounter_id != admission.encounter_id):
            raise ValidationError("Invalid admission or mismatched encounter.")
    snapshot = charge.tariff_snapshot
    if (not isinstance(snapshot, dict) or not charge.tariff_id or charge.tariff.service_id != charge.service_id
            or not snapshot.get("approval") or snapshot.get("id") != str(charge.tariff_id)
            or not charge.payer_category or snapshot.get("payer") != charge.payer_category
            or not charge.service.department_id or snapshot.get("department") != str(charge.service.department_id)
            or charge.service.department.hospital_id != hospital or snapshot.get("service") != charge.service_code
            or snapshot.get("price") != str(charge.unit_price) or snapshot.get("tax_code") != charge.tax_code
            or not charge.source_record_id or charge.performed_at > timezone.now()):
        raise ValidationError("Check delivered service, payer and captured tariff evidence.")
    released = sorted(str(pk) for pk in InvoiceItem.objects.filter(
        charge_request=charge, is_active=False).values_list("pk", flat=True))
    if released:
        rule = terms(hospital, "rebilling", charge.pk)
        today = timezone.localdate().isoformat()
        if (rule.get("patient") != str(patient) or rule.get("released_items") != released
                or not isinstance(rule.get("from"), str) or not isinstance(rule.get("until"), str)
                or not rule["from"] <= today <= rule["until"]):
            raise ValidationError("Released charge needs fresh authorization for its complete release history.")
        return rule["approval"]
    return None


def editable(invoice):
    from .models import BillingRelease

    if (invoice.status != "draft" or invoice.billing_reviews.filter(decision="pending").exists()
            or BillingRelease.objects.filter(hospital_id=invoice.hospital_id, decision="pending",
                payload__invoice_id=str(invoice.pk)).exists()):
        raise ValidationError("Only drafts without a pending review can be changed.")


def authorize(combined, hospital, actor, reason):
    if not combined:
        return
    from types import SimpleNamespace

    from .entries import authority

    if not reason.strip() or "consolidate" not in authority(SimpleNamespace(hospital_id=hospital), actor):
        raise ValidationError("Documented consolidation authority and a reason are required.")


def totals(invoice):
    return {field: str(getattr(invoice, field)) for field in
            ("gross_amount", "discount_amount", "tax_amount", "net_amount", "balance_due")}
