# FR-FIN Test and Verification Report

**Date:** 2026-12-18
**Branch / HEAD:** `integration/full-stack-44-modules` / `146260185386461fb0d039c95f856ecb8ad63ed8`

## Isolated database

- Provisioned local PostgreSQL 18 on loopback `127.0.0.1:55439` with an empty base database `nextcare_finance_test` and role `nextcare_finance_test`.
- Django's test settings were given a process-scoped `DATABASE_URL` pointing only to this local cluster. The generated Django test database was `test_nextcare_finance_test`.
- A read-only identity query verified the local server address, port and database before tests. Pytest created and populated its disposable test database, ran the project migrations there, and removed that test database at teardown. No standalone `manage.py migrate` command was run.
- No Neon, production, shared, or Windows service PostgreSQL database was accessed.

## Checks actually executed

The OpenAPI and all-suite rows below may reflect earlier executions. The dashboard-trend continuation at the end records the latest schema command, which exited 0 but emitted 4 errors (1 unique); therefore do not treat the latest complete schema generation as clean.

| Command/check | Result | Evidence and limits |
|---|---|---|
| `.venv\\Scripts\\ruff.exe check backend\\apps\\finance backend\\apps\\iam\\management\\commands\\seed_demo.py` | PASS | Finance lint passed. |
| `python manage.py check --settings=config.settings.test` with process-scoped local `DATABASE_URL` | PASS | Django system check reported no issues. |
| `python manage.py makemigrations finance --check --dry-run --settings=config.settings.test` with process-scoped local `DATABASE_URL` | PASS | No model/migration drift found; no migration was created or applied. |
| `git diff --check` | PASS | No whitespace errors. |
| `python -m pytest -q apps/finance/tests.py --basetemp <fresh workspace-local directory>` | PASS | **42 passed in 307.32s.** Migrations ran only against pytest's generated disposable local test database. Covers journal lifecycle and database triggers, legacy period overlap, bank import/matching/reconciliation, and attachment quarantine/immutability among the Finance tests. No shared DB used. |
| `npm.cmd test -- --run src/features/payments/FinanceAccountingWorkspace.test.tsx` | PASS | 1 file, 4 tests passed. |
| `npm.cmd test -- --run` | PARTIAL | 37 files: 156 passed, 4 failed. Failures are outside FIN: two login branding assertions in `src/app/App.test.tsx` expect a “Next Care” link; two Administration assertions in `src/features/administration/AdministrationWorkspace.test.tsx` fail to find expected role/permission content. jsdom also reports unsupported full-page navigation. No non-FIN files were changed to address them. |
| Changed Finance UI ESLint | PASS | Finance workspace and API client linted. |
| Prettier check for Finance workspace, API client and Finance workspace test | PASS | All three files passed after formatting. |
| `npm.cmd run build` | PASS | TypeScript and Vite production build succeeded. Vite emitted a large-chunk advisory. |
| OpenAPI duplicate-key parse and Django URL/OpenAPI parity | PASS | Static check found 742 total paths and 34 Finance paths/patterns with matching methods. Runtime schema generation was not verified. |
| `python manage.py spectacular --validate` with process-scoped local `DATABASE_URL` | PASS | Runtime schema generation/validation completed with no schema errors. This does not exercise API authorization or endpoint data behavior. |
| `python -m pytest -q` | INCOMPLETE | The all-project run reached the OPD tests and made no visible progress for several minutes while the Python process continued consuming CPU. It was interrupted. Do not treat it as a full-suite pass or failure summary. |

## Regression findings during verification

- The first Finance run exposed that the bank statement database trigger was declared `UPDATE OF` a limited column list, so an update to `reconciliation_reason` bypassed the immutability trigger. Migration `0008_bank_statement_import.py` now uses `BEFORE INSERT OR UPDATE`; the direct database regression passed in the final run.
- An overlap test used an unauthenticated request even though the endpoint writes an audit event with the request actor. The test now authenticates its fixture user; it verifies a legacy unlinked period blocks overlap while an adjacent period is accepted.
- A bank-direction parameter case incorrectly expected a match to fail even though the selected configuration and journal side matched. The test now checks the inverse mapping change after a successful match; matching behavior is covered by the passing Finance suite.
- Attachment tests initially failed during setup because the default pytest temporary directory was inaccessible. The final run supplied a new workspace-local `--basetemp`; attachment tests then passed.

## Migration and database limits

- Finance migrations `0004` through `0010` were loaded and applied by pytest only inside its generated disposable database. They were not applied to `nextcare_finance_test`, Neon, or production by a standalone migration command.
- PostgreSQL trigger SQL and the covered journal/bank/attachment protections were exercised by Finance tests. No standalone migration rollback test or concurrent period-creation stress test was run.
- The Finance migration graph/model state is clean according to the Django dry-run check. Runtime behavior under hospital concurrency still needs a focused concurrency test.

## Remaining verification blockers

- The full backend suite did not complete because it stalled in OPD. Failures/errors visible before interruption are not a reliable final suite summary.
- The full frontend suite has four failures outside Finance; owners should diagnose them in their own module scope.
- No runtime OpenAPI generation check, browser-backed end-to-end test, approved bank CSV format test, or Finance-to-BIL/PAY/PRO integration contract test was completed.
- Hospital policy remains `POLICY_PENDING` for fiscal calendar, COA taxonomy/mappings, opening balances, bank CSV debit/credit meaning, tax rules, Finance role ownership, and cash-flow classifications.
- Journal attachment downloads remain fail-closed until a malware scanner adapter is configured. Retention and at-rest storage approval are also pending.

## Safety record

## Dashboard trend continuation

- `npm.cmd test -- --run src/features/payments/FinanceAccountingWorkspace.test.tsx`: **4 passed** (executed 2026-12-18).
- Finance backend rerun for the dashboard trend: **42 passed in 338.53s** (`python -m pytest -q apps/finance/tests.py --basetemp $env:TEMP\nextcare-finance-trend-pytest-20261218`) against pytest's generated disposable database from the explicitly verified loopback PostgreSQL cluster.
- The trend regression verifies monthly posted income/expense values and that the existing date filter excludes out-of-range entries. No other-module tests were executed for this narrow change.
- Scoped Prettier check and ESLint for the changed Finance workspace/test files: PASS. Frontend production build: PASS (Vite emitted its existing large-chunk advisory).
- `manage.py check --settings=config.settings.test`: PASS, no issues.
- `makemigrations finance --check --dry-run` without an explicit database override reported no model changes, but its default settings attempted to open the configured Neon connection and the OS denied the network connection. No connection was established; this was an unintended denied attempt. No further database-sensitive command should run without explicit loopback `DATABASE_URL`.
- `spectacular --validate` exited successfully but reported 4 schema errors (1 unique) and existing IAM `CsrfBootstrapView`/enum warnings; this command is not recorded as a clean OpenAPI validation pass. A database-free YAML parse confirmed the dashboard trend schema is present at `/api/v1/finance/dashboard/` GET response 200.
- `makemigrations finance --check --dry-run --settings=config.settings.test` with process-scoped loopback `DATABASE_URL`: PASS, no model/migration drift.
- Full frontend suite `npm.cmd test -- --run`: **35 files passed, 2 failed; 156 tests passed and 4 failed**. Failures are two login route branding/link assertions in `src/app/App.test.tsx` and two Administration workspace rendering assertions in `src/features/administration/AdministrationWorkspace.test.tsx`. These are outside authorized FIN source scope; jsdom also logs unsupported navigation warnings. Focused FIN frontend file remains 4/4 green.
- Full backend suite `python -m pytest -q --basetemp $env:TEMP\nextcare-fin-allbackend-20261218`: **interrupted at about 85%** after more than two minutes without progress inside `apps/opd/tests.py`, with sustained Python CPU use. Pytest had collected 463 tests and progress displayed four failures in non-FIN test groups; the exact final list cannot be recovered because pytest was interrupted. `apps/audit/test_system_backup.py` and `apps/opd/tests.py` were visibly associated with failures. All Finance tests passed in the run. The generated `test_nextcare_finance_test` database was verified to be a local pytest database, had no active sessions, and was dropped after interruption; the base `nextcare_finance_test` database remains.

## Dashboard API regression continuation

- Added eight API-level regressions in `backend/apps/finance/tests.py` for authenticated access, unauthenticated rejection, missing `FR-FIN:report:view` permission, date range and calendar-month aggregation, period/fiscal-year filters, hospital isolation, opening-balance and unposted journal exclusion/reversal behavior, and empty periods.
- The tests use `APIClient` with the project's real `NextCareSessionAuthentication` session token, a real active Finance workspace grant, and the real `PortalPermission`; they do not monkeypatch endpoint permissions.
- `python -m pytest -q apps/finance/tests.py --basetemp <fresh workspace-local directory>`: **50 passed in 331.87s** on the final code. This full Finance run includes the eight new tests. Synthetic data was written only to pytest's generated `test_nextcare_finance_test` on loopback PostgreSQL `127.0.0.1:55439`; a post-run catalog check confirmed pytest removed that generated database. The base test database remained and the local server was stopped after verification.
- The initial focused run had 7 new tests pass and one test assertion fail because the test retained a stale ORM instance after approval. The test now refreshes the instance; the full Finance rerun passed. No dashboard implementation defect was found and no application business logic changed.
- Ruff check and formatter check pass for `apps/finance/tests.py`. No migration was created.
- Limitations remain: no full-project backend/frontend rerun in this task; the previously recorded OPD-stalled backend run and four unrelated frontend failures remain unresolved. No shared, staging, or production database was accessed.

Only the isolated local PostgreSQL cluster was accessed; pytest wrote fixtures only in the generated disposable test database. No shared Neon or production database was accessed. No dependencies were installed, no environment or credential files were changed, and no standalone migration was applied. Existing developer modifications and untracked files were preserved; no Git write operation was run.

## Local Finance dashboard preview

- Started a new disposable PostgreSQL cluster bound only to `127.0.0.1:55439` and verified its SQL identity before use. The empty `nextcare_finance_preview` database received the current project migrations, including Finance migrations `0001`–`0010`. This is a local preview database, not a shared test or production database.
- Latest full Finance suite: **52 passed in 550.73s** on pytest's separate generated database at the verified loopback target. This includes two additional live-API security regressions: missing journal-release permission is rejected, and a creator cannot self-approve even when granted the approve permission.
- `python manage.py check`: PASS. Finance UI tests (`FinanceAccountingWorkspace.test.tsx` and `FinanceWorkspace.test.tsx`): **8 passed**. Frontend production build: PASS with the existing large-chunk advisory.
- Seeded only synthetic local preview data: a local preview hospital and Finance user, one period/fiscal year, three posted journals and one cost centre. The records are explicitly local and do not establish hospital COA, fiscal-calendar, or opening-balance policy.
- Live HTTP session login to the Finance workspace and dashboard returned 200. Dashboard metrics were income `8750.00`, expenses `1250.00`, net `7500.00`, balanced trial balance, and November/December trend rows. Fourteen Finance GET routes (dashboard, audit, COA, periods, fiscal years, journals, P&L, balance sheet, mappings, cost centres, bank accounts/lines, trial balance and export) returned 200 for the synthetic Finance grant.
- The working-tree backend and Vite frontend were served on `127.0.0.1:18000` and `127.0.0.1:15173` during the isolated preview. Those processes and the loopback-only PostgreSQL cluster were stopped after switching to the Docker/Neon preview; the synthetic database files remain in the OS temp directory and the cluster is stopped.
- The rest of Finance remains partial: policy-dependent Cash Flow, tax and opening-balance reporting are inactive; BIL/PAY/PRO accounting contracts and associated vouchers/subledgers remain owner-coordination blockers; attachment downloads remain fail-closed until a scanner is configured. Dashboard preview success does not imply full Finance acceptance.

## Docker/Neon preview

- Started Docker Desktop and the Compose services `redis`, `api-web`, `realtime-asgi`, `frontend`, and `nginx`. Celery worker/beat and the profiled local database service were not started.
- The root `.env.local` database host is a Neon endpoint. The live `/api/ready/` endpoint returned `database: ok` and `redis: ok`; the database readiness check executes `SELECT 1`. No login was performed, no Finance records were seeded, and no migrations were run against Neon.
- Docker frontend and backend are reachable through Nginx at `http://127.0.0.1:8080`; `/login/finance` returned HTTP 200 and the Finance login page was opened in Chrome.
- Existing Finance preview limitations remain. This confirms service/database readiness and route availability, not full functionality or accounting acceptance.
