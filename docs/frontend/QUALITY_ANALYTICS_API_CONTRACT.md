# Quality analytics API contract

Endpoint: `GET /api/v1/quality/indicators/`

Authentication is required. The response is hospital-scoped and, for department-scoped grants, department-scoped. Optional inclusive filters are `date_from` and `date_to` in `YYYY-MM-DD` format. Event metrics use their event timestamp; current-state metrics (CAPA ageing, overdue and priority) are independent of creation-period filtering.

## Response groups

| Path | Key fields | Semantics |
|---|---|---|
| `incidents` | `total`, `open_count`, `closed_count`, `by_severity`, `by_domain`, `trend`, `closed_trend`, `by_department`, `by_category` | `trend` groups `occurred_at`; `closed_trend` groups `closed_at`. |
| `grievances` | `total`, `open_count`, `closed_count`, `by_status`, `trend`, `resolution_trend` | Receipt uses `created_at`; resolution uses `resolved_at`. |
| `infection_control` | `total`, `open_count`, `closed_count`, `active_outbreak_count`, `by_type`, `trend` | Detection trend uses `detected_at`; it is a count, not a rate. |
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
  "quality_measurements": {"status": "unavailable", "measurements": []}
}
```

No patient names, contact details, narratives, raw audit payloads or credentials are returned by the analytics summary. Measurement targets are not implemented.

## E1 operational filters — verification pending

Paths below are relative to `/api/v1/quality/`. Existing authorized querysets are filtered before deterministic ordering and pagination.

| Endpoint | Date parameters and underlying fields | Other supported filters |
| --- | --- | --- |
| incidents/ | date_from/to: occurred_at; closed_from/to: closed_at | department_id, category_id, severity, status, incident_domain, priority=critical_unresolved |
| grievances/ | date_from/to: created_at; resolved_from/to: resolved_at | department_id (origin or assigned), category_id, severity, status, priority=unresolved |
| infections/ | date_from/to: detected_at | department_id, category_id, status, infection_type, priority=review |
| capas/ | date_from/to: created_at | department_id (target), status, incident_id, ageing, priority=overdue or awaiting_verification |
| checklists/runs/ | date_from/to: audited_at | department_id, status |
| indicators/ | date_from/to: existing per-event reporting fields | department_id |

Dates use inclusive Asia/Kolkata boundaries. Closure and resolution queries do not implicitly restrict occurrence or receipt dates. Current-state priority/ageing filters reject reporting-date combinations. CAPA ageing accepts not_overdue, 1_7_days, 8_14_days, 15_30_days and over_30_days; due today is not overdue. Only open, in-progress and implemented actions qualify. no_deadline is inapplicable because due_date is mandatory. Overdue priority includes open/in-progress actions; awaiting verification means implemented.

Department filters must resolve within the authorized hospital, and department-scoped callers cannot select another department. Existing confidential-grievance rules remain in effect. Unknown enum values, invalid dates, reversed ranges and unsupported ageing/priority values fail validation. Pagination keeps the existing envelope; meta.pagination.count is the full filtered count, not the number on a page.

Owner and due-date range filters remain unsupported. Measurement configuration remains unavailable; unconfigured is reserved for a supported but unused capability. Missing or failed responses must not be presented as unconfigured. No configured measurement implementation exists.

## Shared scope, record lookup and navigation

Analytics metadata includes `available_departments` (active authorized department IDs/names),
`date_from`, `date_to`, `department_id` and `timezone`. Operational resource permissions and
record visibility are evaluated before aggregating incidents, grievances, infections and CAPA.
Recent activity uses authorized record IDs and the history event timestamp within the selected
period, including events on records created before that period.

All five collection endpoints accept `record_id` for exact authorized lookup. Hidden or
out-of-scope records return an empty collection; missing endpoint permission remains 403.
The four operational collections accept `state=open|closed`: closed means `closed`, except
CAPA where it means `verified|cancelled`; open is the complement. Checklist runs reject state.
Hospital-scoped collection callers may filter `department_id=unassigned`; analytics accepts
only department UUIDs. Grievances are unassigned only when both origin and assignment are null.
The grievance priority `unresolved` retains its existing not-closed meaning, including resolved
records awaiting closure. Enum filtering also supports infection severity.

The dashboard stores applied scope in `q_period`, `q_from`, `q_to`, `q_department` URL keys.
Draft changes do not request data until Apply. Clear applies the last 30 days/all authorized
departments. Refresh repeats the applied request. Sidebar tabs retain applied scope and remove
obsolete drill-down keys. Browser history and reload restore explicit applied dates. Presets
use inclusive Asia/Kolkata calendar dates. Priority and ageing links omit reporting dates;
closure/resolution links use their corresponding date parameters only.

Drill-down keys are `q_resource`, `q_query`, `q_label`, `q_record`, `q_page`. Lists request
server pagination; details use the authorized collection with `record_id`, independent of
reporting dates. Returning restores the list query/page or applied dashboard scope. Record
details include infection `surveillance_number` and CAPA `action_plan`. Requests are aborted
on scope changes/unmount and late responses are ignored. Department choices remain visible
while refreshing. Charts have keyboard-accessible matching-record buttons beside their visuals.

Implementation is local; interactive acceptance and consolidated regression remain pending.
The original 53/58 result predates these corrections and is not verification of this code.
