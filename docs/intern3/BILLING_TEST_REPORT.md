# Billing Test and Verification Report

**Environment:** Windows local worktree; branch `feature/finance-hrms-integration`. Shared Neon and production were not written or migrated.

## Checks executed

| Command | Result | Notes |
|---|---|---|
| `npm test -- --run src/features/billing/BillingWorkspace.test.tsx` | **16 passed, 0 failed, 0 skipped** | Exit 0. jsdom printed expected navigation-not-implemented diagnostics from PDF link behavior; test suite passed. Includes new Finance handoff status UI assertion. |
| `npm run build` | **Passed** | TypeScript and Vite production build succeeded (2,149 modules). Existing large-chunk warning remains. |
| `.venv/Scripts/python.exe -m py_compile` on changed Billing Python files | **Passed** | Python 3.11.9 syntax validation. |
| `.venv/Scripts/python.exe -m ruff check` on changed Billing Python files | **Passed** | Ruff reports no issues after import ordering correction. |
| `manage.py check` with isolated-only test settings | **Passed** | Django system check identified no issues. The supplied test URL was constrained to `postgres-test/nextcare_test`; no database was accessed by this check. |
| `pytest --collect-only -q apps/billing` | **Passed: 40 collected** | Collection only; no Billing tests executed. |
| Billing finalized-event builder with synthetic in-memory fixture + Draft 2020-12 schema validation | **Passed** | Validates event-builder payload and schema without a database connection. This is not PostgreSQL integration evidence. |

## Checks unavailable

- Backend database tests were not executed: the project-local Python 3.11 environment and dependencies are available, but the required isolated PostgreSQL service is not reachable at `127.0.0.1:5432`.
- Docker PostgreSQL could not start or be queried: Docker API returned permission denied for `dockerDesktopLinuxEngine`.
- `manage.py makemigrations --check --dry-run billing` did not complete in the unavailable test-service environment and was stopped; it is not counted as passing. No migration was applied and no SQLite substitute was used.
- No authenticated browser E2E workflow was run.
- No Finance consumer acknowledgement or GL posting was verified; this event stays pending by design until a policy-safe consumer exists.

## Priority order for execution when isolated PostgreSQL is available

1. **P0 — BIL-001–005:** charge intake/itemization, invoice assembly, finalization immutability, cancellation, and PDF authorization. Existing backend cases cover these paths, including `test_invoice_finalization_idempotency_immutability_and_zero_tariff`, cancellation lifecycle, encounter/admission aggregation, and PDF generation. Collection succeeded; database execution is pending.
2. **P1 — BIL-006–016 and BIL-020–025:** source-stream lifecycle, payment/advance allocation, balance reconciliation, idempotency/replay, and the Billing-to-Finance handoff. Existing tests cover charge replay and isolation; the new handoff assertions are collected but require PostgreSQL to execute.
3. **Policy-gated — BIL-017–018:** run only after authorized discount and tax configurations exist. Tests must use synthetic isolated configuration and prove missing/ambiguous rules fail closed; production policy values remain inactive until approved.
4. **Configuration-dependent — BIL-014 and BIL-019:** add package and credit/debit adjustment workflow tests after the required authorized configuration and workflow are implemented.

The later encounter/admission context implementation is intentionally unverified: the user requested implementation only and no tests/checks were run after that code change.

## New regression coverage (added, not executed)

`backend/apps/billing/test_a2_invoice_lifecycle.py::test_invoice_finalization_idempotency_immutability_and_zero_tariff` now asserts that finalization writes one `billing.invoice.finalized.v1` outbox event with schema version, source lineage, Decimal totals, pending status and no false Finance acknowledgement, validates the persisted payload against `contracts/events/billing.invoice.finalized.v1.schema.json`, and confirms same-key replay does not duplicate the event. The same test requests the hospital-scoped handoff status endpoint. Existing cross-hospital invoice API coverage also asserts that this endpoint returns 404 for another hospital's invoice. These DB-backed assertions were collected but **not executed** because isolated PostgreSQL was unavailable.

## Environment isolation

`docker-compose.test.yml` defines an isolated `nextcare_test` PostgreSQL service on a dedicated network and tmpfs. Docker daemon access was denied before any service started. No database was modified. Shared Neon and production were not accessed for writes, seeds or migrations.
