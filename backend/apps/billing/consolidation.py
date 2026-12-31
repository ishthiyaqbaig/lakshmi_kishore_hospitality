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
