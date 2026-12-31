"""Deployment-owned signed evidence. These adapters never initiate transfers."""
from pathlib import Path

from django.conf import settings
from django.core.signing import TimestampSigner
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError


def read_feed(hospital_id, kind):
    config = settings.PAYMENT_EVIDENCE_FEEDS.get(str(hospital_id), {}).get(kind)
    if not isinstance(config, dict) or config.get("enabled") is not True:
        raise ValidationError("Evidence feed unavailable.")
    path = Path(config["path"])
    key = config["key"]
    age = config["max_age_seconds"]
    if (not path.is_absolute() or not path.is_file() or path.stat().st_size > 16 * 1024 * 1024
            or not isinstance(key, str) or len(key.strip()) < 32 or key == settings.SECRET_KEY
            or type(age) is not int or age <= 0):
        raise ValidationError("Invalid evidence feed configuration.")
    signer = TimestampSigner(key=key, fallback_keys=[],
                             salt=f"nextcare.evidence.v1.{hospital_id}.{kind}")
    data = signer.unsign_object(path.read_text(encoding="ascii").strip(), max_age=age)
    start = parse_datetime(data["issued_at"])
    end = parse_datetime(data["expires_at"])
    if (not start or not end or not timezone.is_aware(start) or not timezone.is_aware(end)
            or not start <= timezone.now() < end or (end-start).total_seconds() > age
            or data.get("hospital_id") != str(hospital_id) or data.get("kind") != kind
            or data.get("version") != 1 or not isinstance(data.get("records"), dict)):
        raise ValidationError("Evidence expired or scope mismatch.")
    return data["records"]


def advances(*, hospital_id, patient_id):
    records = read_feed(hospital_id, "advances").get(patient_id, {})
    seen = set()
    for reference, item in records.items():
        if (not reference.strip() or item.get("patient_id") != patient_id
                or item.get("hospital_id") != hospital_id or not item.get("evidence")
                or item["evidence"] in seen or not isinstance(item.get("refunds", {}), dict)):
            raise ValidationError("Conflicting provider receipt.")
        seen.add(item["evidence"])
    return records


class PayoutReader:
    def fetch_verified(self, *, hospital_id, expense_id, contract, lookup, timeout):
        item = read_feed(hospital_id, "payouts").get(lookup)
        if (not item or item.get("expense_id") != expense_id or item.get("contract") != contract
                or item.get("hospital_id") != hospital_id or item.get("verified") is not True):
            raise ValidationError("No verified payout evidence.")
        return item
