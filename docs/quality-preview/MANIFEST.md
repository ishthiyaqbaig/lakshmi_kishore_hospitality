# Synthetic Quality preview manifest

Generated for 2026-12-28 (Asia/Kolkata). No real patients/staff.

## Record counts

| Module | Count |
| --- | ---: |
| incidents | 30 |
| grievances | 20 |
| infections | 15 |
| capas | 25 |

## All-department reporting totals

| Period | Incidents | Grievances | Infections | CAPA |
| --- | ---: | ---: | ---: | ---: |
| 7 days | 9 | 6 | 6 | 3 |
| 30 days | 15 | 10 | 10 | 12 |
| 90 days | 24 | 16 | 13 | 19 |

## Exclusive date bands

- incidents: last_7_days=9, days_8_to_30=6, days_31_to_90=9, older_than_90_days=6
- grievances: last_7_days=6, days_8_to_30=4, days_31_to_90=6, older_than_90_days=4
- infections: last_7_days=6, days_8_to_30=4, days_31_to_90=3, older_than_90_days=2
- capas: last_7_days=3, days_8_to_30=9, days_31_to_90=7, older_than_90_days=6

## Current priorities

- critical_unresolved_incidents: 5
- overdue_capa: 6
- awaiting_capa_verification: 4
- unresolved_grievances: 16
- infection_reports_requiring_review: 12

## Current CAPA ageing

- 15_30_days: 2
- 1_7_days: 3
- 8_14_days: 2
- not_overdue: 3
- over_30_days: 2

## Department totals (all dates)

| Department | Incidents | Grievances | Infections | CAPA |
| --- | ---: | ---: | ---: | ---: |
| SYNTHETIC Department A | 6 | 4 | 3 | 5 |
| SYNTHETIC Department B | 6 | 4 | 3 | 5 |
| SYNTHETIC Department C | 6 | 4 | 3 | 5 |
| SYNTHETIC Department D | 6 | 4 | 3 | 5 |
| SYNTHETIC Department E | 6 | 4 | 3 | 5 |

## Status distributions

- incidents: assigned=5, capa_pending=5, closed=5, investigation_reviewed=5, reported=5, under_investigation=5
- grievances: assigned=4, closed=4, registered=4, resolved=4, under_review=4
- infections: closed=3, contained=4, detected=4, under_surveillance=4
- capas: cancelled=1, implemented=4, in_progress=4, open=4, verified=12

## QLT-UI-002: all departments, Last 30 days

Expected KPI/list totals are in the 30-day row above.

Incident severity values:
- critical_sentinel: 3
- major: 3
- minor: 4
- moderate: 2
- near_miss: 3

Occurrence trend:
- 2026-12-08T00:00:00+05:30: 3
- 2026-12-16T00:00:00+05:30: 3
- 2026-12-23T00:00:00+05:30: 3
- 2026-12-25T00:00:00+05:30: 3
- 2026-12-27T00:00:00+05:30: 3

Closure trend:
- 2026-12-08T00:00:00+05:30: 1
- 2026-12-16T00:00:00+05:30: 1
- 2026-12-24T00:00:00+05:30: 1
- 2026-12-27T00:00:00+05:30: 1
- 2026-12-28T00:00:00+05:30: 1

Grievance resolution trend:
- 2026-12-16T00:00:00+05:30: 2
- 2026-12-24T00:00:00+05:30: 2
- 2026-12-27T00:00:00+05:30: 2
- 2026-12-28T00:00:00+05:30: 2

Measurement state: unavailable

Full department/period queries, distributions, recent activity IDs and expected list totals: [manifest.json](manifest.json).

HTTP validation:
- 18 reporting scopes reconciled across four collection totals
- All department priority and ageing totals reconciled
- Normal CSRF/password login passed for both accounts
- Department B denied to Department A reviewer (403)
