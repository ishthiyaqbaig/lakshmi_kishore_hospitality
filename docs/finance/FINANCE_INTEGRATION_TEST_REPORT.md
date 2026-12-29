# Finance integration test report

**Date:** 2026-12-28\
**Database policy:** only isolated test data is allowed. No shared Neon inserts or seed command were run.

## Passed

| Command | Actual result |
|---|---|
| `python scripts/validate_repo.py` | Passed: OpenAPI schema and README links verified. |
| `npx tsc -b --noEmit --pretty false` | Passed. |
| `npm run lint` | Passed with 10 warnings. |
| `npx vitest run src/features/payments/FinanceAccountingWorkspace.test.tsx src/features/payments/FinanceExpenseDraftWorkspace.test.tsx` | 2 files passed; 26 tests passed. |

## Failed

| Command | Actual result |
|---|---|
| Full `npm test -- --run` | Started, showed failures in ModuleDashboards, Administration, Blood Bank, Inventory, App, and emergency WorkspaceView tests, then was interrupted before Vitest printed a final count. The complete prior run was 70 files, 60 passed, 10 failed, 27 tests failed; it predates current fixes. |

## Blocked / not run

- Backend Ruff, Django checks, migration drift check, and pytest: **Not run in the current environment.** The active Python 3.14 interpreter has neither Ruff nor Django/Celery installed. No disposable PostgreSQL service was available locally. Do not substitute shared Neon.
- Live Neon schema/migration history, current role grants for `finance.test`, account mappings, and chart/journal data: **Not reverified** in this session. The handoff reports Finance migrations 0021–0024 applied and the user reports `finance.test` is view-only; both remain unconfirmed against the live database here.
- Payroll/Billing/Payments/Procurement/Insurance/Government end-to-end posting and reversal tests: **Not run** against an isolated PostgreSQL environment.
- Owner policy approval: **Blocked — no Finance owner approval artifact supplied.**

## Required next verification

1. Resolve and rerun the remaining full frontend suite failures.
2. Run backend Finance/API/integration tests and migration checks in CI's disposable `postgres-test` container.
3. Verify new migrations in the disposable database only; do not apply them to Neon until normal release approval.
4. Obtain authorized Finance/IAM policy and mapping approvals before enabling policy-dependent write paths.
