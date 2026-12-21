# Finance Database and Migration Verification

**Date:** 2026-12-19 (current source inspection supplement)
**Result:** **FINANCE TEST MIGRATIONS AND COVERED TRIGGERS VERIFIED IN A DISPOSABLE TEST DATABASE; RELEASE GATE STILL OPEN**
**Database access:** One read-only identity query verified the isolated loopback base database. Finance pytest then wrote only to its generated disposable test database; no shared or production database was accessed.

## Environment safety findings

### Current inspection supplement

The current migration inventory is `0001_initial.py` through `0010_secure_journal_attachments.py`; the Finance chain is linear. Migration 0002 originally protects posted-entry/line mutation and is extended by lifecycle trigger code in 0004. Later migrations add account metadata/hierarchy, cost-centre and tenant guards, bank import/direction/history protections, and attachment quarantine/immutability. The latest recorded all-nine backend run completed 137/137 tests on a freshly initialized loopback-only PostgreSQL 18 cluster; pytest dropped its generated database and the cluster was stopped. This inspection did not apply a standalone migration or access shared/production databases. Explicit migration forward/reverse and concurrency stress validation remain release gates.

- `backend/config/settings/test.py` imports `.base` and does not override `DATABASES` with a dedicated test host/database. Isolation therefore depends on the process-scoped connection override used for each test command.
- `backend/config/settings/base.py` reads `DATABASE_URL`; absent that, it uses `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, and `POSTGRES_PORT` (default host `127.0.0.1`).
- `backend/pytest.ini` selects `config.settings.test` and marks DB tests, but does not itself guarantee an isolated disposable server or credentials.
- Historical isolated test setup: a disposable PostgreSQL 18 cluster was run locally on loopback only (`127.0.0.1:55439`). The latest all-nine run used process-scoped test configuration against that temporary cluster; the cluster is now stopped.
- The test runner derives a temporary test database from the explicit base target. Any future database test command must set the loopback-only `DATABASE_URL` in that process and verify the target before execution.
- Therefore test settings can inherit the ordinary configured database target unless each command explicitly overrides `DATABASE_URL`. The previous test commands pinned and verified the loopback target before pytest could create its disposable test database. Do not run DB tests or migrations without that override.
- No environment variable values were read into this report or printed.

## Migration chain — static inspection only

| Migration | Dependency | Operations / constraints | Reverse and data-loss review |
|---|---|---|---|
| `0004_finance_lifecycle.py` | `0003_financepostingmapping` | FiscalYear; nullable period FY link; journal workflow/reversal fields/status constraint; PostgreSQL journal lifecycle/immutability, workflow metadata, maker-checker and posting triggers. Posting trigger requires maker-checker for manual journals, balanced line/header totals, active same-hospital accounts, a covering open period/year and posting timestamp. Trusted PRL/INS/GOV draft posting additionally requires a transaction-local marker for the same journal UUID; a client-supplied source label alone is insufficient. Submitted, approved and rejected journal headers cannot be directly deleted. | Runtime migration and covered direct-SQL regression tests passed in pytest's generated disposable PostgreSQL database. Reverse SQL is present; rollback/data-loss guard behavior itself remains untested. |
| `0005_finance_account_metadata.py` | `0004_finance_lifecycle` | COA classification/description/normal balance plus normal-balance check; same-hospital/cycle-safe hierarchy trigger serialized on the hospital row; used account code/name/type/normal-balance reclassification guard. | Forward migration was applied by pytest; covered Finance database regressions passed. Reverse data-loss guard is present but was not tested. |
| `0006_finance_cost_centres.py` | `0005_finance_account_metadata`, `administration.0001_initial` | CostCentre table, nullable journal-line FK, same-hospital department/account/cost-centre triggers, and immutable code/name after journal attribution. | Forward migration was applied by pytest; covered Finance database regressions passed. Reverse data-loss guard is present but was not tested. |
| `0007_strict_fiscal_year_range.py` | `0006_finance_cost_centres` | Preflight refuses zero-length FY records, replaces inclusive check with `ends_on > starts_on`. | Forward migration and covered period tests ran in pytest. Reverse operation/guard was not tested. |
| `0008_bank_statement_import.py` | `0007_strict_fiscal_year_range` | Bank references, import batches, statement lines, uniqueness/amount/status constraints, scope/match/reconcile/delete triggers. The statement-line trigger now runs on every update so updates to reconciliation metadata cannot bypass immutability checks. | Runtime migration and covered direct-SQL bank-line immutability tests passed in pytest's generated disposable PostgreSQL database. Rollback/data-loss guard behavior itself remains untested. |
| `0009_bank_statement_direction.py` | `0008_bank_statement_import` | Optional blank-by-default statement-debit-to-journal-side mapping, allowed-value constraint, immutable after a statement line is matched/reconciled, and PostgreSQL trigger enforcement of mapped side/date/amount for matches. | Forward migration and covered mapping tests ran in pytest. Reverse data-loss guard is present but was not tested. |
| `0010_secure_journal_attachments.py` | `0009_bank_statement_direction` | Private attachment metadata/FileField, positive-size/status constraints, insert-in-quarantine rule, immutable metadata, scanner-only quarantine-to-safe/rejected transition and delete protection. | Runtime migration and covered attachment database tests passed in pytest's generated disposable PostgreSQL database. Rollback/data-loss guard behavior itself remains untested. |

Dependency order is linear within Finance (0004 → 0005 → 0006 → 0007 → 0008 → 0009 → 0010); 0006 also depends on Administration 0001. A database-free migration graph/model-state check passed; no applied migration state was inspected.

After review fixes, a database-free Django `MigrationLoader(None)` consistency check and `MigrationAutodetector` comparison passed: the Finance graph is consistent and Finance model/migration state has no drift. This did not inspect applied migration history or connect to any database.

## Model/database protections present in source

- Hospital/account and hospital/period uniqueness constraints; journal and bank statement decimal fields use fixed precision.
- Journal line amount and status constraints are represented in models/migrations; bank rows require exactly one positive debit/credit and known status.
- PostgreSQL trigger SQL covers journal lifecycle and draft-only insertion, submitted/posted header and line immutability, cross-hospital and cycle-safe COA hierarchy, cost-centre identity protection, journal/account/cost-centre references, fiscal/bank workflow integrity, bank import/statement scope, posted match linkage, reconciled-row immutability and hard deletion guards.
- Trusted PRL/INS/GOV draft posting also requires a transaction-local `nextcare.finance.system_posting` marker tied to the journal UUID; a client-supplied source label alone is insufficient. This is a workflow guard under the configured application DB role, not a security boundary against an operator who can execute arbitrary SQL as that privileged role.
- Attachment scan transitions require a separate transaction-local `nextcare.finance.attachment_scan` marker tied to the attachment UUID. Without a configured adapter, files remain quarantined and cannot be downloaded.
- Attachment metadata is append-only at model and PostgreSQL trigger layers. The default private media root is not exposed by Django or nginx; Docker API and worker services share a named private volume. No retention/purge policy is assumed.
- Period overlap relies on transaction locks around the hospital/FY rows and application checks; there is no PostgreSQL exclusion constraint for date-range overlap. Race safety therefore requires the locked service path and must be tested concurrently.
- Open periods, draft journals and legitimate journal transitions were exercised by the 42 passing Finance tests. The migration trigger changes and covered direct SQL regression cases ran on PostgreSQL.

## Required isolated verification before release

1. Provision and explicitly approve a disposable PostgreSQL server/database and dedicated test credentials. Demonstrate the endpoint is not Neon/shared/staging/production and test credentials cannot access other databases.
2. Confirm `config.settings.test` resolves only to that disposable target without printing credentials; consider a dedicated test settings override before using pytest.
3. Run migration consistency/state checks; apply the full migration chain 0001–0010 to the generated empty disposable test database and verify model state.
4. Execute direct SQL and bulk ORM tests for posted header/line INSERT/UPDATE/DELETE and entry reassignment; verify valid draft/approval/posting/reversal paths still work.
5. Test bank import scope, row-to-batch account match, posted-line date/amount/direction, reconciled immutability and deletes.
6. Exercise fiscal-year/period overlap concurrently, posting against close, rollback on audit failure, and idempotent integration replay.
7. Test rollback only on an empty disposable database; verify reverse guards fail before destructive DDL when records exist.
8. Generate and validate the Django OpenAPI schema in the approved test environment.

## Release status

Finance schema creation and covered trigger/constraint behavior are runtime verified in pytest's generated isolated PostgreSQL database. Migration rollback guards, concurrent period creation/posting/matching stress, and the full project backend suite remain **UNVERIFIED**. This evidence does not authorize applying migrations to an application, shared or production database.

## Safe final-stage test invocation

## Dashboard trend continuation database status

The isolated PostgreSQL endpoint was rechecked with a read-only connection: current database `nextcare_finance_test`, loopback port `55439`. The focused Finance pytest run completed **42/42 in 338.53s** with a process-scoped loopback `DATABASE_URL`; pytest used its generated test database name. The full backend run collected 463 tests and was interrupted at about 85% due to prolonged no-progress in OPD. Its generated test database was verified to have no active sessions and was dropped; the base test database remains. No shared, staging, or production database was connected to. No standalone application migration was applied and no migration file was added for the dashboard trend. `makemigrations finance --check --dry-run` with the explicit loopback override reported no model/migration drift.

The dedicated loopback PostgreSQL server (`127.0.0.1:55439`) was stopped after verification. No pytest process remains active.

The final dashboard API regression rerun completed **50/50 in 331.87s**. Before execution, Django settings were verified to resolve to host `127.0.0.1`, port `55439`, base database `nextcare_finance_test`, and generated test database `test_nextcare_finance_test`. A post-run read-only catalog check found no generated test database remaining; the base database remained. The loopback server was stopped afterward.

An initial `makemigrations --check --dry-run` invocation omitted the loopback override; Django's default configuration tried to connect to its configured Neon host and the OS denied the connection before establishment. This was a denied connection attempt, not database access. The command found no model changes, but that result is not considered a safe database-isolated verification. Use the explicit loopback override for any rerun.

The following PowerShell commands were used for the Finance verification run. The `DATABASE_URL` override is process-scoped and points only to the loopback cluster. Django/pytest created and migrated `test_nextcare_finance_test`; do not remove the override or substitute the application/shared URL.

```powershell
Set-Location D:\lakshmi_kishore_hospitality\backend
$env:DATABASE_URL = 'postgresql://nextcare_finance_test@127.0.0.1:55439/nextcare_finance_test'
..\.venv\Scripts\python.exe -c "import os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.test'); import django; django.setup(); from django.db import connection; c=connection.settings_dict; print(c['HOST'], c['PORT'], c['NAME'], connection.creation._get_test_db_name()); assert c['HOST']=='127.0.0.1' and c['PORT']=='55439' and connection.creation._get_test_db_name()=='test_nextcare_finance_test'"
..\.venv\Scripts\python.exe -m pytest -q apps\finance\tests.py --basetemp <fresh-workspace-local-directory>
Remove-Item Env:DATABASE_URL
```

The first command verifies the destination before the test runner may create its test database. It printed `127.0.0.1 55439 nextcare_finance_test test_nextcare_finance_test`. Finance result: **42 passed**. Test execution wrote only to the generated test database in this disposable local cluster. The separately running PostgreSQL service on its default port is not an approved target.
## Receipt draft database continuation � 2026-12-19

Migration `0011_receipt_voucher_drafts.py` adds a hospital-scoped receipt draft table, positive `NUMERIC(18,2)` amount validation, draft-only state and null journal-link constraints. A PostgreSQL trigger blocks hard deletion and immutable identity/creator changes. The app has no journal-link or posting transition. Migration 0011 depends on 0010 and is tested only against the task-created disposable PostgreSQL server bound to `127.0.0.1`; final runtime status is in `FIN_TEST_EXECUTION_REPORT.md`.

### Final runtime evidence (2026-12-19)

Migration 0011 and focused receipt database/API tests ran only inside pytest's generated test database against the disposable loopback PostgreSQL server on `127.0.0.1:55440`: **13 passed**. The earlier pending-result note is superseded. No shared, staging, production or Neon database was accessed.

## Payment and Contra Voucher Draft Capture (2026-12-19)

- Payment draft capture is implemented at `/api/v1/finance/payment-vouchers/` and `/api/v1/finance/payment-vouchers/{voucher_id}/`; Contra draft capture is implemented at `/api/v1/finance/contra-vouchers/` and `/api/v1/finance/contra-vouchers/{voucher_id}/`. List/create and detail/PATCH use existing Finance workspace grants, hospital scope, paginated listing, audit history, and create idempotency. OpenAPI paths and schemas are present.
- Both resources are DRAFT-only. Payment records capture payee, date, positive INR Decimal(18,2), optional active same-hospital Procurement Supplier and Finance cost centre, and an existing payroll-compatible mode descriptor. Contra records capture date, positive INR Decimal(18,2), and either both unassigned bank references or two distinct active same-hospital registered bank accounts. The latter do not create a cash account taxonomy or imply an executed bank transfer.
- Finance migration `0012_payment_contra_voucher_drafts.py` adds the tables, check constraints, indexes, protected foreign keys, and PostgreSQL guards against status/currency/lifecycle changes, deletion, and invalid cross-hospital references. It depends on Finance `0011_receipt_voucher_drafts` and Procurement `0003_purchasereturnline_inventory_batch_id_and_more`. Migration drift check found no model changes missing from migrations. The migration was exercised only through pytest migrations against the disposable loopback PostgreSQL test database; no shared database was accessed.
- Backend: `python -m pytest apps/finance/tests.py -k 'payment_voucher or contra_voucher or receipt_voucher' --basetemp 'C:\Users\black\AppData\Local\Temp\nextcare-finance-voucher-combined-20261219' --tb=short -q` from `backend`, using `..\.venv\Scripts\python.exe` and `config.settings.test` with `DATABASE_URL` targeting `127.0.0.1:55441`: **38 passed, 55 deselected in 545.46s**. Separate Contra run: **13 passed, 80 deselected in 302.62s**.
- Frontend: the four focused Payment, Contra, Receipt, and accounting workspace suites passed **19/19**. Scoped ESLint and Prettier passed. OpenAPI YAML parsed (754 paths). Django system check and `makemigrations finance --check --dry-run` passed; scoped Ruff passed using the repository `.venv`; `git diff --check` passed.
- No workflow for submit, approval, journal generation/posting, GL integration, payment execution, bank transfer, attachments, cash accounts, or policy-derived mappings was added. Finance remains PARTIAL and is not accepted/release-ready. Voucher numbering, approval/role matrix, payment policy, account taxonomy/mappings, period assignment, evidence/retention requirements, and eligible contra/payment classifications remain POLICY_PENDING.
- No dependencies were installed, no Git write operation was run, and no application runtime was started for this work. Preserve all existing user and developer changes.
