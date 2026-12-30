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
    item = version(hospital,category,row.terms["revision"])
    if item["reference"]!=row.owner_reference or fingerprint(item)!=row.terms["digest"]:
        raise ValidationError("Configuration changed after review.")
    return item["values"]


def fingerprint(item):
    import hashlib

    encoded = json.dumps(item, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def validate_binding(hospital, row):
    category = row.terms["category"]
    if category not in SOURCES or category=="appointments" or row.name != category:
        raise ValidationError("Unsupported configuration category.")
    item = version(hospital, category, row.terms["revision"])
    if item["reference"]!=row.owner_reference or fingerprint(item)!=row.terms["digest"]:
        raise ValidationError("The proposal must reference the reviewed configuration exactly.")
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
