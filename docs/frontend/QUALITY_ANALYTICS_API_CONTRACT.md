# Quality analytics API contract

Endpoint: `GET /api/v1/quality/indicators/`

Authentication is required. The response is hospital-scoped and, for department-scoped grants, department-scoped. Optional inclusive filters are `date_from` and `date_to` in `YYYY-MM-DD` format. Event metrics use their event timestamp; current-state metrics (CAPA ageing, overdue and priority) are independent of creation-period filtering.

## Response groups

| Path | Key fields | Semantics |
|---|---|---|
| `incidents` | `total`, `open_count`, `closed_count`, `by_severity`, `by_domain`, `trend`, `closed_trend`, `by_department`, `by_category` | `trend` groups `occurred_at`; `closed_trend` groups `closed_at`. |
| `grievances` | `total`, `open_count`, `closed_count`, `by_status`, `trend`, `resolution_trend` | Receipt uses `created_at`; resolution uses `resolved_at`. |
| `infection_control` | `total`, `active_outbreak_count`, `by_type`, `trend` | Detection trend uses `detected_at`; it is a count, not a rate. |
| `capas` | `total`, `open_count`, `verified_count`, `overdue_open_count`, `by_status`, `ageing` | Ageing is current-state and applies to `open`, `in_progress`, `implemented`; deadlines are mandatory. |
| `priority_attention` | `critical_unresolved_incidents`, `overdue_capa`, `awaiting_capa_verification`, `unresolved_grievances`, `infection_reports_requiring_review` | Canonical lifecycle states only. |
| `recent_activity` | `id`, `entity_type`, `entity_id`, `action_code`, `to_status`, `occurred_at` | Authorized resources only; newest first; maximum 25 rows. |
| `quality_measurements` | `status`, `measurements` | Currently `{status: "unavailable", measurements: []}` because measurement and target configuration is not implemented; this is not a measured zero. |

Identifiers are UUID strings. `day` values are ISO-8601 timestamps in `Asia/Kolkata`; counts are integers. Empty datasets use zero counts and empty arrays. Invalid dates and reversed ranges return the canonical `VALIDATION_ERROR` envelope.

Synthetic example (not production data):

```json
{
  "hospital_id": "00000000-0000-0000-0000-000000000001",
  "department_id": null,
  "timezone": "Asia/Kolkata",
  "incidents": {"total": 0, "trend": [], "closed_trend": [], "by_severity": [], "by_domain": [], "by_department": [], "by_category": []},
  "grievances": {"total": 0, "trend": [], "resolution_trend": [], "by_status": []},
  "infection_control": {"total": 0, "trend": [], "by_type": []},
  "capas": {"total": 0, "by_status": [], "ageing": []},
  "priority_attention": {"critical_unresolved_incidents": 0, "overdue_capa": 0, "awaiting_capa_verification": 0, "unresolved_grievances": 0, "infection_reports_requiring_review": 0},
  "recent_activity": [],
  "quality_measurements": {"status": "unconfigured", "measurements": []}
}
```

No patient names, contact details, narratives, raw audit payloads or credentials are returned by the analytics summary. Drill-down routes and measurement targets are not part of this contract.
