"""Versioned operational proposals. Signing authority is never editable here."""
import hashlib
import json
from types import SimpleNamespace

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.administration.models import HospitalProfile
from apps.common.audit import record_audit_event
from apps.common.responses import api_success

from .access import request_hospital_id
from .entries import Entries, authority
from .models import BillingRelease


GROUPS = {
    "rebilling": ("patient", "released_items", "from", "until"),
    "consolidations": ("patient", "charges", "from", "until"),
    "settlement_offsets": ("claim", "invoice", "journal", "payer_evidence", "version", "decision", "currency", "amount"),
    "claim_resolutions": ("invoice", "version", "decision", "claim", "reason", "currency", "amount"),
    "tax_bindings": ("approval_reference", "jurisdiction", "category", "contract", "tax_code", "hsn_sac_required"),
    "note_allocations": ("invoice_id", "kind", "line_id", "policy_id", "currency", "evidence", "cause", "approval_reference"),
    "daily_beds": ("basis", "quantity", "from", "until"),
    "occupancy": ("allocation", "service", "quantity", "day", "start", "end", "reason"),
    "enrollments": ("patient", "episode", "package"),
    "package_extras": ("enrollment", "reason"),
    "concessions": ("category", "invoice", "charge", "currency", "amount", "from", "until"),
    "tariffs": ("version", "unit", "price", "service", "department", "tax_code", "payer"),
}


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def activated(row):
    proof = settings.BILLING_RELEASE_EVIDENCE.get(str(row.hospital_id), {}).get(row.reference)
    if not isinstance(proof, dict):
        return False
    from datetime import date

    try:
        current = date.fromisoformat(proof["from"]) <= timezone.localdate() <= date.fromisoformat(proof["until"])
    except (KeyError, ValueError, TypeError):
        return False
    return (current and row.decision == "approved" and row.reviewer_id and row.maker_id != row.reviewer_id
            and isinstance(proof, dict) and proof.get("approved") is True
            and proof.get("digest") == fingerprint(row.payload)
            and proof.get("approval") == row.payload["approval"]
            and (row.payload["group"] not in ("tax_bindings", "note_allocations")
                 or proof.get("tax_legal") is True))


def configured(hospital, group, key, fallback):
    row = BillingRelease.objects.filter(hospital_id=hospital, kind="configuration",
        decision="approved", payload__group=group, payload__key=str(key)).order_by("-decided_at", "-pk").first()
    if not row:
        return fallback
    if not activated(row):
        return {}
    return {**row.payload["values"], "approval": row.payload["approval"], "approved": True}


class Controls(Entries):
    audit_resource_type = "BillingRelease"

    def get(self, request):
        hospital = request_hospital_id(request)
        actions = authority(SimpleNamespace(hospital_id=hospital), request.user)
        groups = [group for group in GROUPS if any(p + group in actions for p in ("submit_", "review_"))]
        if not groups:
            raise PermissionDenied("Configuration authority required.")
        rows = BillingRelease.objects.filter(hospital_id=hospital, kind="configuration",
            payload__group__in=groups).order_by("-created_at")
        record_audit_event(request=request, actor_user=request.user, module_code="FR-BIL",
            action="billing.configuration.view", resource_type="HospitalProfile", resource_id=hospital)
        return api_success({"fields": {k: GROUPS[k] for k in groups}, "actions": actions,
            "rows": [{"id": str(r.pk), "reference": r.reference, "digest": fingerprint(r.payload),
                      "payload": r.payload, "state": r.decision, "reason": r.reason,
                      "released": bool(activated(r)), "review": r.decision == "pending"
                      and r.maker_id != request.user.pk and "review_" + r.payload["group"] in actions}
                     for r in rows]}, request=request)

    @transaction.atomic
    def post(self, request):
        hospital = request_hospital_id(request)
        HospitalProfile.objects.select_for_update().get(pk=hospital)
        context = SimpleNamespace(hospital_id=hospital)
        actions = authority(context, request.user)
        data = request.data
        text = serializers.CharField(max_length=120)
        reason = serializers.CharField(max_length=300).run_validation(data.get("reason"))
        records = BillingRelease.objects.select_for_update().filter(hospital_id=hospital, kind="configuration")
        if data.get("id"):
            row = get_object_or_404(records, pk=serializers.UUIDField().run_validation(data["id"]))
            group = row.payload["group"]
            if (row.maker_id == request.user.pk or "review_" + group not in actions
                    or row.decision != "pending" or data.get("digest") != fingerprint(row.payload)):
                raise PermissionDenied("Independent review of the exact pending version required.")
            row.decision = serializers.ChoiceField(choices=["approved", "rejected"]).run_validation(data.get("decision"))
            if row.decision == "approved" and ("submit_" + group not in authority(context, row.maker)
                                                or not activated_for_review(row, request.user)):
                raise ValidationError("Matching hospital release evidence is required before approval.")
            row.reviewer = request.user
            row.decided_at = timezone.now()
            row.reason = reason
        else:
            group = serializers.ChoiceField(choices=list(GROUPS)).run_validation(data.get("group"))
            if "submit_" + group not in actions:
                raise PermissionDenied("Proposal authority required.")
            key = text.run_validation(data.get("key"))
            reference = text.run_validation(data.get("reference"))
            values = serializers.DictField().run_validation(data.get("values"))
            if len(json.dumps(values)) > 32000 or not all(k in values and values[k] not in (None, "") for k in GROUPS[group]):
                raise ValidationError("Supply the required fields and keep the proposal under 32 KB.")
            if group == "tax_bindings" and (not isinstance(values["hsn_sac_required"], bool)
                    or (values["hsn_sac_required"] and not values.get("hsn_sac"))):
                raise ValidationError("Supply an explicit classification decision and code when required.")
            if records.filter(reference=reference).exists() or records.filter(
                    payload__key=key, payload__group=group, decision="pending").exists():
                raise ValidationError("Existing reference or pending proposal for this key.")
            if group == "settlement_offsets" and values["decision"] not in ("disputed", "release_to_patient", "cancel_invoice"):
                raise ValidationError("Choose a documented post-reversal liability disposition.")
            if group == "claim_resolutions":
                from .settlement import validate_resolution

                validate_resolution(hospital, key, values)
            row = BillingRelease(kind="configuration", hospital_id=hospital, maker=request.user,
                reference=reference, payload={"key": key, "group": group, "values": values,
                "hospital": str(hospital), "reference": reference, "maker": str(request.user.pk),
                "approval": text.run_validation(data.get("approval")), "reason": reason})
        row.save()
        record_audit_event(request=request, actor_user=request.user, module_code="FR-BIL",
            action="billing.configuration." + row.decision, resource_type="BillingRelease",
            resource_id=row.pk, after_snapshot={"digest": fingerprint(row.payload), "reason": reason})
        return api_success({"reference": row.reference, "digest": fingerprint(row.payload)}, request=request)


def activated_for_review(row, reviewer):
    row.reviewer = reviewer
    if row.payload["group"] == "claim_resolutions":
        from .settlement import validate_resolution

        validate_resolution(row.hospital_id, row.payload["key"], row.payload["values"])
    return activated(row)
