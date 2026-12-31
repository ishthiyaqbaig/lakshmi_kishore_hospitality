"""Live reconciliation classifications and evidence. Reviews never clear a posting."""
import json
from collections import Counter

from django.core.serializers.json import DjangoJSONEncoder
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditEvent
from apps.common.responses import api_success

from .billing_intake import events
from .reviews import audit


def classify(row):
    if (row.get("status") == "Matched" and not row.get("error") and not row.get("unresolved")
            and not row.get("pending_changes") and row.get("acknowledged") is not False
            and row.get("delivery", "published") == "published"
            and row.get("difference") in (None, "0.00", "0")
            and not any(item.get("error") for item in row.get("history", []))):
        return "Matched", []
    reason = row.get("reason", "").lower()
    tags = []
    if row.get("status") == "Unlinked" or "no matching hospital" in reason:
        tags.append("Orphan")
    if "repeated" in reason or "duplicate" in reason or row.get("status") == "Conflict":
        tags.append("Duplicate")
    if "missing posting" in reason or "unposted" in reason or "posting or receipt missing" in reason:
        tags.append("Missing posting")
    if "amount" in reason or "total" in reason or row.get("difference") not in (None, "0.00", "0"):
        tags.append("Amount review")
    if "account" in reason or "mapping" in reason or row.get("unresolved"):
        tags.append("Account review")
    if "revers" in reason:
        tags.append("Reversal")
    if row.get("acknowledged") is False or row.get("pending_changes") or row.get("delivery") in ("pending", "dead"):
        tags.append("Unacknowledged")
    if row.get("delivery") == "dead" or row.get("error") or any(
            item.get("error") for item in row.get("history", [])):
        return "Failed", tags
    if "Duplicate" in tags or "Orphan" in tags:
        return "Exception", tags
    if row.get("retry") or "Unacknowledged" in tags:
        return "Pending", tags
    return "Exception", tags


def enrich(hospital, rows, full):
    from .configuration import fingerprint
    from .models import JournalEntry

    history = {}
    for event in AuditEvent.objects.filter(module_code="FR-FIN", resource_type="HospitalProfile",
            resource_id=hospital, action="finance.reconciliation.review").order_by("-event_time"):
        evidence = event.after_snapshot or {}
        history.setdefault(evidence.get("source_key"), []).append({
            "actor": str(event.actor_user_id), "time": event.event_time, **evidence})
    seen = set()
    changes = list(events(hospital).values("event_type", "aggregate_id", "event_id", "status",
                                           "last_error_code", "attempt_count"))
    counts = Counter((c["event_type"], c["aggregate_id"]) for c in changes)
    for change in changes:
        duplicate = counts[change["event_type"], change["aggregate_id"]] > 1
        if duplicate or change["status"] != "published":
            rows.append({"id": str(change["event_id"]), "source": "Integration", "name": change["event_type"],
                         "reference": str(change["aggregate_id"]), "delivery": change["status"],
                         "error": change["last_error_code"], "attempts": change["attempt_count"],
                         "reason": "Duplicate source event" if duplicate else "Awaiting acknowledgement",
                         "status": "Conflict" if duplicate else "Pending", "acknowledged": False})
    from collections import defaultdict

    from django.db.models import Count

    ledger = JournalEntry.objects.filter(hospital_id=hospital, status="posted")
    duplicates = ledger.exclude(source_reference="").filter(reversal_of__isnull=True).values(
        "source_system", "source_reference").annotate(n=Count("pk")).filter(n__gt=1)
    for item in duplicates:
        rows.append({"id": item["source_reference"], "name": item["source_reference"],
                     "source": item["source_system"], "side": "duplicate", "status": "Conflict",
                     "reason": "Duplicate posted source identity", "count": item["n"]})
    by_journal = defaultdict(list)
    for row in rows:
        if row.get("journal"):
            by_journal[row["journal"]].append(row)
    for journal in ledger.select_related("period", "reversal_of").iterator():
        for row in by_journal[str(journal.pk)]:
            row["journal_evidence"] = {"number": journal.entry_number, "period": str(journal.period_id),
                "approved_by": str(journal.approved_by_id) if journal.approved_by_id else None,
                "posted_by": str(journal.posted_by_id) if journal.posted_by_id else None,
                "debit": str(journal.total_debit), "credit": str(journal.total_credit)}
        if journal.reversal_of_id:
            original = journal.reversal_of
            if (original.hospital_id != hospital or original.status != "posted"
                    or original.total_debit != journal.total_credit or original.total_credit != journal.total_debit
                    or Counter(original.lines.values_list("account_id", "cost_centre_id", "credit", "debit"))
                    != Counter(journal.lines.values_list("account_id", "cost_centre_id", "debit", "credit"))):
                rows.append({"id": str(journal.pk), "name": journal.entry_number, "side": "reversal",
                             "source": journal.source_system, "status": "Exception",
                             "reason": "Reversal account or amount differs from original journal"})
        if (journal.period.hospital_id != hospital or not journal.period.starts_on <= journal.entry_date <= journal.period.ends_on
                or not journal.source_reference.strip()):
            rows.append({"id": str(journal.pk), "name": journal.entry_number, "source": journal.source_system,
                         "status": "Unlinked" if not journal.source_reference.strip() else "Exception",
                         "reason": "Review missing source reference or incorrect posting period"})
    for row in rows:
        key = "/".join([row.get("source") or "unknown", row.get("side", ""), row["id"]])
        if key in seen:
            key += "/" + row["status"]
        seen.add(key)
        state, tags = classify(row)
        row.update(source_key=key, classification=state, categories=tags)
        row["revision"] = fingerprint(json.loads(json.dumps(row, cls=DjangoJSONEncoder)))
        row["reviews"] = history.get(key, [])
    if full:
        for key, records in history.items():
            if key and key not in seen:
                rows.append({"id": key, "source_key": key, "name": key, "status": "History",
                             "classification": "History", "reviews": records})
    return rows


def document_review(request, hospital, rows):
    revision = serializers.RegexField("^[a-f0-9]{64}$").run_validation(request.data.get("revision"))
    matches = [r for r in rows if r.get("revision") == revision and r["classification"] != "Matched"]
    if len(matches) != 1:
        raise ValidationError("Finding changed. Reload the report before reviewing.")
    row = matches[0]
    details = {key: serializers.CharField(max_length=300).run_validation(request.data.get(key))
               for key in ("reason", "evidence")}
    if any(r["revision"] == revision and r["actor"] == str(request.user.pk)
           and all(r[k] == v for k, v in details.items()) for r in row["reviews"]):
        return api_success({"status": "already recorded"}, request=request)
    audit(request, hospital, "reconciliation.review", source_key=row["source_key"], revision=revision,
          finding={k: v for k, v in row.items() if k != "reviews"}, **details)
    return api_success({"status": "recorded"}, request=request)
