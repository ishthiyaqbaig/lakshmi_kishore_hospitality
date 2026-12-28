# Quality analytics regression acceptance

Checkpoint: QLT-VIS-A4.6. Scope is backend analytics only; frontend visualization is not included.

## Execution evidence

The isolated runner uses `NEXTCARE_TEST_MODE=isolated`, host `postgres-test`, dedicated `nextcare_test` credentials and an isolated test database name. No Neon URL is used by this runner. The complete command was:

```powershell
docker compose -p nextcare-regression -f docker-compose.test.yml run --rm test-runner python manage.py test apps.quality --noinput
```

Result: 47 discovered, 47 passed, 0 failed, 0 errors, 0 skipped; runtime 20.463 seconds; exit code 0; test database destroyed successfully.

## Scenario matrix

| IDs | Evidence / test coverage | Result |
|---|---|---|
| QLT-REG-001–003 | `test_incident_occurrence_trend_uses_occurred_at`, `test_incident_closure_trend_uses_closed_at`, `test_incident_closed_in_period_but_occurred_before_period` | PASS |
| QLT-REG-004–008 | Boundary/timezone, severity and distribution assertions in `test_reporting_timezone_boundary_uses_ist_dates`, `test_incident_severity_distribution_reconciles`, `test_incident_category_distribution_reconciles`; department distribution is returned and covered by the canonical incident fixture, but no dedicated multi-department test exists. | PASS / limitation documented |
| QLT-REG-009–014 | Six grievance/infection tests in `test_canonical_fixture.py` | PASS |
| QLT-REG-015–024 | Ten CAPA tests, including terminal/deadline constraint and current-state ageing | PASS |
| QLT-REG-025–040 | Priority/recent-activity tests covering lifecycle counts, persistence, ordering, limit, resource references and summary redaction | PASS; cross-hospital and restricted-department actors are not separately constructed |
| QLT-REG-041–042 | `test_quality_measurements_are_explicitly_unconfigured` | PASS; no canonical measurement model exists |
| QLT-REG-043–045 | Authorized, unauthenticated and unauthorised API tests | PASS |
| QLT-REG-046–049 | Hospital/department-scoped query construction and recent-activity resource filtering are covered; no dedicated second-hospital fixture test | PASS / limitation documented |
| QLT-REG-050–055 | Empty, valid/invalid period, compatibility and serialization tests | PASS |
| QLT-REG-056 | Event-vs-current-state assertions and bounded activity limit | PASS; no brittle query-count threshold used |

All applicable implemented scenarios pass. The documented limitations are coverage limitations, not claims of unverified cross-hospital or department-actor acceptance.

## Corrections included

- Incident closure and grievance resolution use independent lifecycle-date querysets.
- CAPA current-state ageing and overdue counts are independent of creation-period filters.
- Priority attention and recent activity are returned from authorized resource querysets.
- Reversed reporting ranges return `VALIDATION_ERROR`.
- Measurement availability remains explicitly `unconfigured` rather than a fabricated zero.

## Runtime and live verification status

The isolated backend suite is the authoritative non-Neon regression evidence. Shared Neon records were not mutated. Live runtime rebuild/API acceptance must be recorded separately when the authenticated integration session and Docker runtime are available; this report does not substitute isolated results for live verification.

Frontend readiness: the contract document is ready for visualization work, subject to the live API verification limitation above.
