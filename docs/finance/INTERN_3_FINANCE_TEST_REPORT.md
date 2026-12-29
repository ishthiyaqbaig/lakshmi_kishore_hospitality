# Intern 3 Finance verification, 29 December 2026

## Current worktree verification boundary

The source changes introducing migration 0038 and the accompanying Finance workflows are untested by request. The 318 passing cases and Chrome results below apply to the preceding revision. The new approval and mapping gates require separately authorized synthetic releases in future fixtures. No migrations, automated checks or browser runs were performed for the new revision.

## Earlier evidence

The historical run reported 193 passes and five failures. Its reported 198 items align with directory collection. The single tests.py file previously collected 171 items. Earlier retries were interrupted without a summary. Their exact process state cannot be reconstructed.

## Environment and diagnosis

Used backend/.venv Python 3.11, Django config.settings.test, NEXTCARE_TEST_MODE=isolated, postgres-test with hostaddr 127.0.0.1, disposable PostgreSQL 18 port 55487 and nextcare_test_run. No Neon connection. A sandbox startup failed before the server was ready. The loopback retry succeeded outside the sandbox. The cluster stopped cleanly.

A fresh migrate with progress logged 173 migrations over 5m52s between first and last timestamps, including both Finance branches through 0026. At 153 migrations pg_stat_activity showed ClientRead after CREATE TABLE, with no lock wait. Slow schema setup explains several minutes of silence. No specific hung test reproduced. Set PGCONNECT_TIMEOUT=4, lock_timeout=10s and statement_timeout=60s. Reused this disposable schema across runs. A first focused run had 4 passes, 2 failures (UUID in audit JSON) and 2 fixture errors. Converted UUIDs to strings and used a new unique pytest --basetemp for each run. The original fixture error cause was not independently confirmed.

## Migration verification

Initial python manage.py makemigrations finance --check --dry-run exited 1 proposing hospital. Parallel 0022 installed hospital_id, then 0020 recreated the assignment model in Django state without it. 0027 checks the non-null column and FK before restoring state only. The same command then reported No changes detected in app 'finance' (exit 0). Django check passed. Pytest applied the remaining migration on the fresh cluster. MigrationExecutor.check_consistent_history passed and the plan returned []. The custodian guard was enabled and rejected a mismatched hospital. No legacy production upgrade or rollback was exercised.

## New backend runs

From backend with PYTEST_ADDOPTS containing --reuse-db and a unique --basetemp per invocation, using the virtual environment Python.

| Command | Collected | Passed | Failed | Skipped | Errors | Deselected | Duration | Exit |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| python -m pytest apps/finance/tests.py --tb=short -k 'petty_cash_account_cost or petty_cash_issue or expense_decision_requires or rejected_expense_can or finance_dashboard_reports_posted_ar or journal_posting_balances or authority_review or concurrent_journal_post or finance_reports_use_posted' |174|10|0|0|0|164|11.42s|0|
| python -m pytest apps/finance/tests.py --tb=short |174|174|0|0|0|0|40.20s|0|
| python -m pytest apps/finance/test_serializers_unit.py --tb=short -o addopts='' -q |27|27|0|0|0|0|0.20s|0|
| Selected source tests below |3|3|0|0|0|0|4.18s|0|

```text
10 passed, 164 deselected in 11.42s
174 passed in 40.20s
27 passed in 0.20s
3 passed in 4.18s
```

Source command was python -m pytest apps/inventory/tests.py::test_inv_r11_finance_workspace_reads_are_read_only_and_hospital_scoped apps/procurement/tests.py::test_grn_inventory_rejection_and_single_ap_liability apps/procurement/tests.py::test_invoice_matching_reports_exact_variances_without_tolerance_or_posting --tb=short -q -o addopts=''.

The focused tests overlap the full file. Serializer cases do not establish persistence. The database suite covers balanced and invalid posting, two simultaneous posts with one audit effect, reversal, expense maker separation and limits, voucher review permissions, tenant scope, closed periods, missing payroll mapping, duplicate statement imports and report cutoffs. The source cases establish matching and duplicate AP liability controls. End-to-end supplier invoice identity deduplication across retries and approved production recognition remain unverified.

## Earlier frontend and static checks

From frontend, npx vitest run src/features/payments passed 65 before and 66 after changes (9 files, 45.83s final, exit 0). Mocked HTTP assertions include journal review and voucher rejection. jsdom logged unsupported navigation. No separate bank matching browser journey or live client-to-server test was verified. npx tsc -b --noEmit --pretty false, npm run lint and npm run build exited 0. Lint has 10 warnings and no errors. Vite warned about a 2,201.23 kB main chunk. Finance Ruff and git diff --check passed. No live hospital acceptance is inferred.

## Previous regression run

A private loopback PostgreSQL cluster on port 55493 held only synthetic fixtures. Django system checks passed. Finance makemigrations --check --dry-run reported no drift. MigrationExecutor verified history and an empty plan after 0029. This establishes the tested schema only.

The first combined regression run had 205 passes and one failure. A report-only client received HTTP 200 from reconciliation-exceptions because PortalPermission accepts any listed permission. The endpoint now checks report, AR and AP separately. Regression assertions cover report-only, each one-sided reader and authorized access. Final pytest run with apps/finance and the three source cases named above, --reuse-db --tb=short -q -o addopts='' passed 206, failed 0, skipped 0 in 77.50 seconds. This includes serializer tests. Earlier focused runs overlap this count.

The payments feature suite passed 68 of 68 across nine files in 58.79 seconds. TypeScript, lint, Vite production build, Finance Ruff, Python compilation and git diff --check passed. Vite warned about the 2,211.59 kB main chunk.

## Previous Chrome run with the built client and Django

Two random synthetic staff logins used separate sessions and hospital-scoped Finance grants. Both had report and period view. Both dashboard and tax readiness requests returned 200. Initial anonymous auth/me returned an expected 401 before successful unified login.

1. The policy viewer/configurer with period configure created an inactive proposal (201), saw version one and requested reopening (201).
2. The period approver had no policy editor. The queue returned 200 and approval returned 200. The browser displayed the approved request and a fresh PostgreSQL read confirmed the period was open.

This smoke test covers those paths only. Journal, bank, full AR/AP, expense release, print, financial exports and every production role still need browser acceptance. No Neon access or real hospital data.

## Extended Finance verification

Test database setup used PostgreSQL 18 on loopback, with Django test settings, explicit loopback hostaddr and nextcare_test_run. The initial attempt failed after overlapping migration runners caused a lock timeout. The replacement cluster ran a single migration executor from an empty database through 0030, then received 0031 incrementally. Migration history was consistent, the plan was empty, Django checks passed and makemigrations finance --check --dry-run detected no drift. No shared schema was checked or changed.

New coverage includes invoice line rounding, duplicate prevention, scheduling, rejection state, retry after full allocation, malformed amounts, general ledger export scope, statement column conflicts, corrected match review, invoice-to-journal differences, prior department protection, concurrent close and annual closure. The initial browser run uncovered the ageing response shape mismatch. Update tests now supply an array in data and totals in meta.summary.

### Repeating the browser test

Use a disposable migrated PostgreSQL cluster with synthetic data only. Build frontend/dist with npm run build. From backend run the project virtual environment's Python with finance_chrome_smoke.py. This requires Django config.settings.test, NEXTCARE_TEST_MODE=isolated, TEST_DATABASE_URL pointing at the project postgres-test service with database nextcare_test, user nextcare_test_runner, NEXTCARE_TEST_DB_HOSTADDR=127.0.0.1, and a migrated nextcare_test_run. The test checks the actual server address, database and current user before adding data. It runs a temporary loopback server on port 18764. It requires Google Chrome, Playwright and the frontend dependencies. Run separately from pytest because transactional tests flush synthetic records.

The test generates random staff logins and a new synthetic hospital per run. Fixture creation includes explicit synthetic mappings, two bank-match journals and posted receipt/payment vouchers. The browser uses the built application, session login and Django APIs. The vouchers are prepared through services, so this test does not establish browser creation or printing of every voucher type. Anonymous auth/me returns 401 before login as expected.

The two users exercised inactive policy creation, blocked tax output, period reopening, cost-centre creation, journal submission and independent approval/posting, AR and AP creation and posting, allocation, reversal and reallocation, bank statement mapping, manual correction and reconciliation. The runner also checks report rendering, trial-to-ledger navigation, CSV download content and exception visibility. PostgreSQL assertions cover journal attribution, invoice settlement, balanced AP posting, allocations, reconciliation and period state.

Remaining browser coverage includes complete voucher authoring, expense release, petty cash settlement, adjustments and external handoffs. Statement rendering does not certify statutory or policy-dependent calculations.

### Final rerun for this iteration

- Backend pytest with the Finance app and three Procurement/Inventory integration cases above passed 212, failed 0, skipped 0 in 95.88 seconds. Do not add earlier runs to this count.
- Frontend payments feature tests passed 70, failed 0, skipped 0 across nine files in 68.55 seconds. TypeScript and build exited 0. Lint had zero errors and ten warnings. The main Vite chunk was 2,217.20 kB. Ruff passed for Finance and the smoke runner.
- The saved headless Chrome test exited 0. It also created, deactivated and reactivated a child account, opened a ledger journal, and checked linked voucher visibility with and without voucher view. A period reopening request and the independent decision were persisted. No shared approvals, external source authorizations or production readiness are established.

## Latest isolated verification on PostgreSQL 18

The latest run used port 55493 on 127.0.0.1 with nextcare_test_runner and nextcare_test_run. The initial schema and Finance 0032/0033 applied successfully. Django reported a consistent migration history, an empty pending plan, no Finance drift and no system check issues. No production migration or shared database operation took place.

| Check | Result | Scope |
| --- | --- | --- |
| Backend pytest | 215 passed, 0 failed, 0 skipped in 49.56 s | apps/finance plus the three named Inventory and Procurement integration cases above |
| Focused frontend | 73 passed, 0 failed, 0 skipped in 46.62 s | 10 files under src/features/payments including FinancePayableSupport.test.tsx |
| TypeScript, production build | Passed | tsc -b and Vite. Main bundle 2,223.41 kB, chunk warning |
| ESLint | 0 errors, 10 warnings | Frontend. jsdom navigation warnings during Vitest were nonfatal |
| Ruff | Passed | apps/finance and finance_chrome_smoke.py |
| Headless Google Chrome | Four synthetic identities passed | Built frontend, session login, Django API and loopback PostgreSQL |

The Chrome run covered a three-person adjustment, four-person petty cash settlement, and browser creation, submission, approval, posting and print previews for receipt, payment and contra vouchers. Each voucher was checked against its expected synthetic journal accounts and amount. Print checks read the preview reference and status. No physical printer was tested. The voucher reconciliation report displayed a matched voucher for a permitted user and was unavailable to the restricted reviewer. PostgreSQL tests covered reversed journal flags and separate permission requirements.

Supplier evidence was uploaded, quarantined, passed through a synthetic scanner and downloaded by another user. A schedule revision was visible to a reviewer without editing rights. Regression tests covered missing and infected scanner responses, duplicate upload, protected history, stale version, date clearing, settlement restrictions, inconsistent Procurement amounts, cross-hospital references and replay of an imported invoice with a schedule. Production scanner deployment, external delivery, statutory reports and hospital approvals remain unverified. Individual earlier runs are historical evidence and are not added to these counts.

The final four-user Chrome rerun exited 0 after adding the FR-PRO import. With a synthetic exact-match handoff, Chrome imported 25.00 gross less 3.00 credits, scheduled payment for 15 December and verified visibility in the next user's session. PostgreSQL confirmed 22.00 net, 16 December due date, one plan, draft status and no journal. This starts from a synthetic matched handoff. It does not certify upstream approval, messaging or external acknowledgement.

## Latest expense, approval integrity and reporting checks

The later run used a separate test cluster on loopback port 55523. PostgreSQL 18 applied Finance migrations through 0034. Migration history was consistent with no outstanding migrations, no Finance model drift and no Django system check issues. The cluster was stopped between runs. No Neon access or external payment was required.

| Verification | Outcome |
| --- | --- |
| Backend Finance plus three integration cases | 221 passed, zero failed or skipped, 91.49 seconds |
| Payments frontend | 75 passed across ten files, zero failed or skipped, 39.16 seconds |
| Build | TypeScript and production Vite build passed. Main chunk 2,227.01 kB with a size warning |
| Static checks | Finance and browser runner Ruff passed. ESLint had zero errors and ten warnings. The focused frontend suite reported nonfatal jsdom navigation warnings |
| Chrome with FIN_EXPENSE_SMOKE=1 | Four isolated sessions passed against the migrated schema |
| Standard Chrome | Supplier allocation reversal and reallocation, adjustment audit filtering, semicolon statement with DD/MM/YYYY, trial and ledger, voucher previews and statement reconciliation passed |

Use the existing guarded backend/finance_chrome_smoke.py with the production frontend built against the disposable loopback database. The ordinary run launches frontend/e2e/finance-isolated.mjs. The expense flag runs frontend/e2e/finance-expense-isolated.mjs. Neither run is intended for a shared deployment.

The expense case uses a synthetic approved configuration window, in-memory evidence and a synthetic scanner. The four users reviewed and applied a department authority, entered an expense for 17.25, uploaded supporting evidence, rejected the first attempt, corrected it and submitted it again. The second attempt passed department and Finance review. A separate journal was submitted, approved, posted and reconciled back to the expense. PostgreSQL verified both attempts, decision actors, matched cost centre and amount, exactly one expense journal and no payout. The browser exposed a stale queue before the refresh fix. Retesting passed. The service tests also verified reversals, denied incomplete exception permissions, invalid release windows, immutable release records and rejected direct authority inserts.

A separate test streamed 501 ledger lines across the 500-row database cursor boundary. The final line and 5.01 running balance agreed with page 51 of the paginated ledger. This is a boundary test, not a production load benchmark. The bank-ledger prior and closing values derive solely from posted history. They do not establish a verified opening balance or an operating, investing or financing classification.

The extended Chrome run initially timed out when selecting the bank via an exact label. The test now identifies the bank dropdown by accessible role and name. The rerun passed with exit code 0. After the independent poster released the 3.25 transfer, the original maker imported and matched the outgoing and incoming statements. The second user reconciled each. Database assertions verified both matches referred to the same posted contra journal and that the reconciliation actors differed from the matcher. PostgreSQL stopped cleanly.

## FIN-020 and FIN-022 follow-up on 29 December 2026

PostgreSQL 18 ran on loopback port 55523 under config.settings.test with NEXTCARE_TEST_MODE=isolated. Only synthetic fixtures and the existing disposable nextcare_test_run schema were used. No shared connection, application seed or production migration. The runner used a separate temporary pytest directory on each invocation.

### Actual final check outputs

- Migration executor on the existing schema reported Applying finance.0035_policy_and_tax... OK, Applying finance.0036_policy_history... OK, Applying finance.0037_guard_policy_release... OK and pending []. This verifies an upgrade from 0034. A separate fresh cluster was not initialized for this pass.
- manage.py check returned System check identified no issues (0 silenced). manage.py makemigrations finance --check --dry-run returned No changes detected in app 'finance'.
- python -m pytest --basetemp <unique-temp> --reuse-db --tb=short -o addopts='' -x -q apps/finance apps/inventory/tests.py::test_inv_r11_finance_workspace_reads_are_read_only_and_hospital_scoped apps/procurement/tests.py::test_grn_inventory_rejection_and_single_ap_liability apps/procurement/tests.py::test_invoice_matching_reports_exact_variances_without_tolerance_or_posting returned 240 passed in 69.29s (0:01:09). Zero failures or skips.
- npx vitest run src/features/payments returned Test Files 11 passed (11), Tests 78 passed (78). Zero failures or skips. jsdom printed navigation diagnostics. Browser navigation was checked separately.
- npx tsc -b --noEmit --pretty false exited 0. npm run lint reported 10 warnings and 0 errors. npm run build transformed 2149 modules and finished in 22.02s with a chunk-size warning. python -m ruff check apps/finance apps/procurement/contracts.py finance_chrome_smoke.py returned All checks passed! git diff --check produced no errors.
- Combined current scope is 318 automated cases. Earlier runs and browser scenarios are excluded from the sum.

### Browser and regression evidence

The guarded finance_chrome_smoke.py runner served the production build and API locally. Playwright launched the installed Chrome channel headlessly. Standard, FIN_EXPENSE_SMOKE=1 and FIN_POLICY_SMOKE=1 runs exited 0. Standard and expense cases ran through 0036. The policy case ran again through 0037. The final upstream duplicate-source check for imported invoices was verified in pytest.

- Standard Chrome covered four authenticated roles, Procurement import and payment scheduling, AP and AR posting, allocation and reversal, adjustment audit, petty cash, vouchers, journal, reopening, ledger, reports and both bank transfer legs.
- Expense Chrome reported PASS authority release, rejection, correction, two approvals and one posted journal.
- Policy Chrome observed four successful login responses, 201 proposal, five 200 decisions, 201 tax registration and 200 replay. The runner reported PASS independent review, legal, owner and release, one snapshot after replay. The synthetic payable showed 7.00 GST, 2.00 withholding and 105.00 payable. The UI correctly indicated UNPOSTED. The separate Procurement API test verified GROSS_MATCH_ONLY after acknowledgement, and a subsequent credit discrepancy produced MISMATCH. Component matching was tested with synthetic lines, not a real hospital chart.
- The first browser assertion compared the snapshot with a bank fixture because of a reused variable. The corrected assertion compares with the supplier invoice. The first combined run had 235 passes and four failures from test assertions counting another synthetic hospital. Hospital-scoped assertions passed on the populated database. The suite then passed 239 cases and finally 240 with the additional Procurement test. Two concurrent requests returned 201 and 200 with one snapshot. Billing attempts through a second AR identity failed closed.
- No owner or legal approval, production acceptance, provider settlement or government filing was tested or granted.
