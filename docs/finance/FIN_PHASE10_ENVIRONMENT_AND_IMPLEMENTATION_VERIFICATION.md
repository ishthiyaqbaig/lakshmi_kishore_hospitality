# FIN Phase 10 — Environment and Implementation Verification

**Date:** 2026-12-17
**Verdict: PARTIALLY PASSED — safe environment/source checks completed; backend runtime validation remains blocked by the unverified local PostgreSQL target.**

This phase verifies current FIN source and reruns safe checks. It does not accept Finance, execute database-backed tests, apply migrations, or begin a new feature.

## 1. Repository and Git baseline

- Root: `D:\lakshmi_kishore_hospitality`.
- `origin` fetch/push: `https://github.com/ishthiyaqbaig/lakshmi_kishore_hospitality`.
- Branch: `feature/finance-hrms-integration`.
- HEAD: `44ef87b1d395bd7c27d5eecf8bf9c67128c88187` (`44ef87b Repair nursing demo department grants`). This matches Phase 9.
- Entry status remains the pre-existing dirty tree: modified Finance models/serializers/services/tests/urls/views, `docs/fr-finance.md`, and Finance workspace/panel files; untracked `.vite-cache/`, Finance management command, migrations `0004`–`0009`, `docs/finance/`, demo doc, and Finance frontend component/test files. No staged diff was present.
- No reset, clean, stash, checkout, branch switch, pull, merge, rebase, commit or push. No implementation file, migration, shared module, database or dependency was changed by Phase 10. Vitest may refresh the existing `.vite-cache`; the requested build refreshes ignored `frontend/dist/` output.

The requested Phase 7, 8, 9, acceptance, traceability, Phase 6 environment, cost-centre approval and integration-register documents all exist and were reviewed. `docs/design/nextcare_v4_revised.html` exists as a revised design reference, but is not the official intern allocation or BRD/FRD/SRS. Repository-wide file search found no such source documents (or `.docx`/PDF requirement package) under `docs/` or `contracts/`; prose references do not substitute for the sources. No official requirement IDs are inferred.

## 2. Python and dependency environment

Using only the existing repository `.venv`:

| Component | Local version / evidence |
|---|---|
| Python | **3.14.4** (`..\.venv\Scripts\python.exe --version` from `backend`). |
| Django | **5.2.20**. |
| Django REST Framework | **3.16.1**. |
| pytest | **8.4.2**. |
| pytest-django | **4.14.0**. |
| Ruff | **0.17.6**. |
| Project declarations | `backend/requirements.txt` declares Django 5.2, DRF 3.15–3.16, pytest 8.x and pytest-django 4.x; `backend/requirements.lock` pins the installed versions. |
| Python target | `.github/workflows/ci.yml` and `ci-owned-scope.yml` select **Python 3.11**; README documents **3.11.9**; Ruff targets `py311`. |

The project’s CI and README support Python 3.11. This local `.venv` is Python 3.14.4 and is not the CI runtime, so the local passes do not prove Python 3.11 execution. No global Python was used, no new environment was created, and no dependency was installed or upgraded.

## 3. PostgreSQL configuration and safety decision

`backend/config/settings/base.py` selects PostgreSQL using these variables: `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`. `backend/config/env.py` can read the worktree `.env` or the path in `NEXTCARE_ENV_FILE`; `manage.py`, WSGI, ASGI and Celery entrypoints call it. The direct pytest console command does not call this loader, and `backend/pytest.ini` only selects the settings module. The local `.env` and `backend/.env` are absent, and no relevant PostgreSQL or env-file selector variables are set in the current process. `.env.example` exists as a template; its values were not printed.

`.gitignore` ignores `.env` and `.env.*` except `.env.example`. No local credential values were read or displayed. The CI workflows define test-only values inline for an ephemeral CI PostgreSQL service; they are not production credentials and were not repeated here. Local credentials must remain in an ignored file or process environment, never in source/chat.

Unsafe local defaults in `base.py` are DB/user `nextcare_dev`, host `127.0.0.1`, port `5432`, and an empty password. `backend/config/settings/test.py` imports `base.py`, sets no database override and no `TEST.NAME`. Therefore the local test runner would derive a `test_nextcare_dev` database while connecting to the default `nextcare_dev` base. Loopback/default naming alone does not prove that the PostgreSQL service or role is isolated or authorized.

**Local PostgreSQL test status: BLOCKED.** No authorized isolated DB identity, dedicated role, `CREATEDB` scope, server ownership or data-retention permission was provided. No database connection was attempted, and no Finance tests or migration commands were run against this target. No password/authentication bypass was attempted. The exact unblock requirements are in [FIN_POSTGRES_TEST_ENVIRONMENT_REQUEST.md](FIN_POSTGRES_TEST_ENVIRONMENT_REQUEST.md): a dedicated disposable isolated PostgreSQL cluster, approved test-only base DB/role, explicitly authorized pytest create/use/drop of only the derived `test_...` DB, required extension availability and an approved Python 3.11 environment.

**CI is separate:** both current GitHub workflows declare a PostgreSQL 18 service for the job and set a CI-only `nextcare_test` database target. Pytest derives its test DB within that ephemeral workflow service. That does not configure or authorize the local workstation database. The workflow test role has not been verified for local use, and its CI-only credential values are not reproduced here. CI handles them as test-service configuration; this report exposes no credential values.

## 4. Backend test count and results

Current test file: `backend/apps/finance/tests.py`. Configuration: `backend/pytest.ini`, `DJANGO_SETTINGS_MODULE=config.settings.test`.

Executed safe collection command from `backend`:

```powershell
..\.venv\Scripts\python.exe -m pytest apps/finance/tests.py --collect-only -q
```

Result: **37 collected, 0 executed, 0 passed, 0 failed, 37 not executed**. Collection did not create a DB or exercise assertions. Backend test execution remains **blocked**, not passed. No migration consistency check was run because its configured target is unverified; no migration was applied.

### Test coverage matrix

| Area | Source tests / implementation evidence | Phase 10 assessment |
|---|---|---|
| Chart of Accounts CRUD | Account model/list/create/update routes exist; no dedicated named Finance account CRUD test found. | Partial; CRUD/authorization and persistence assertions missing. |
| Account hierarchy | `FinanceAccount.parent` exists. | Hierarchy, cycle, parent-postability and cross-hospital tests missing. |
| Fiscal periods | Period create fixture; `test_closed_period_rejects_journal_posting_and_preserves_draft`. | Closed-period guard covered in source; overlap and close workflow tests missing. |
| Journal creation and balancing | `test_journal_posting_balances_audits_and_preserves_posted_entry`; `test_journal_cannot_post_unbalanced_or_outside_hospital`. | Code/tests present; runtime unverified. |
| Journal posting and immutability | Posting service/model guards; migration `0002_immutable_posted_journals.py`. | Application and DB trigger paths exist; PostgreSQL enforcement unverified. |
| Journal reversal | `test_posted_journal_reversal_is_linked_balanced_and_single_use`; invoice and voucher reversal guard tests. | Sequential linked reversal covered in test source; concurrent reversal test missing. |
| General Ledger / Trial Balance / P&L / BS | `test_finance_reports_use_posted_lines_and_validate_date_filters`; `test_general_ledger_rejects_period_outside_hospital_scope`. | Posted-line and scope/report source coverage; runtime unverified. Separate report edge/permission coverage is incomplete. |
| Receipt/payment/contra vouchers | `test_receipt_payment_and_contra_voucher_foundation_posts_single_journal`. | Source test covers three voucher types; runtime unverified. |
| AR/AP invoices and approval | `test_invoice_creator_cannot_approve_own_receivable`; AP creator approve/reject/post tests; posted invoice immutability tests. | Maker-checker/posting source tests present; runtime unverified. |
| AR/AP allocations and settlement | `test_ar_posting_allocation_and_reversal_preserve_journal_and_balances`; `test_ap_posting_and_payment_allocation_preserve_accounting_and_balances`; `test_ar_ap_reconciliation_accounts_for_unallocated_advances_and_reversals`. | Allocation cap/reversal/reconciliation source tests present; runtime unverified. |
| Ageing and statements | `test_subledger_ageing_filters_customer_and_paginates`; `test_customer_statement_includes_opening_and_closing_balances`; AR/AP pagination boundary test. | Source coverage present; runtime unverified. |
| Permissions and hospital isolation | `test_finance_api_rejects_unauthenticated_access`; `test_subledger_route_permissions_are_granular_and_enforced_by_backend`; subledger isolation test. | Partial permission matrix; code/tests present, execution unverified. |
| Audit | Journal audit and rollback tests; allocation reversal and demo seed audit test. | Source code/tests present; runtime/transaction rollback unverified. |
| Idempotency / duplicate requests | Payroll replay tests, allocation mismatched-key test, allocation cap and demo allocation idempotency test; model source-reference/idempotency constraints. | Several duplicate cases covered; general duplicate voucher/payment posting matrix remains incomplete. |
| Concurrency | `test_concurrent_allocations_cannot_overdraw_posted_receipt`; reversal service uses row lock and reversal link constraint. | Allocation source test exists but unexecuted; concurrent journal reversal has no dedicated test. |
| Explicit missing account mapping | Payroll/settlement mapping source tests; services fail closed where configured mapping is required. | Mapping behavior is present and partially tested; no dedicated missing-map AR/AP invoice regression was identified in the 37 tests. |
| AP invoice journal reversal | `test_invoice_posting_journal_cannot_be_reversed_without_credit_workflow` covers invoice-linked reversal guard. | AP-specific source journal setup/no-partial-change test is missing; runtime unverified. |

Test gaps do not prove a production defect. No test was weakened or result invented.

## 5. Finance frontend verification

The live Finance components call the shared `apiRequest` client and feature endpoints for accounts, periods, journals, vouchers, ledger, Trial Balance, reports, subledger invoices, statements, ageing, reconciliation, supplier details and invoice audit/detail. The data display comes from API responses; test fixtures are mocked only inside Vitest. Finance expense remains explicitly unavailable; it does not show invented expense totals.

| UI concern | Source review |
|---|---|
| Loading | Journal panel has a loading state; subledger uses busy/loading handling. |
| Empty | Empty journal, invoice, report and supplier states exist. |
| Errors | API errors are displayed; failed AR/AP reconciliation is rendered unavailable, not a false “review required” state. Invoice/supplier detail errors are surfaced. |
| Permission visibility | Journal/account/voucher/report/subledger controls are gated from effective permissions; backend route enforcement remains authoritative. Focused test covers no-grant Finance mutation visibility. |
| Pagination/filtering | Ledger and invoice/report pagination; date, account, status, party, search and ageing/report filters exist. |
| Amount format | Dashboard figures use `Intl.NumberFormat("en-IN", {style:"currency", currency: API currency})`; invoice/subledger rows generally show API decimal strings with INR labels. Locale grouping/formatting is therefore stronger in dashboard than subledger detail. |
| Detail views | Journal edit/detail/audit and invoice detail/audit history are present; supplier detail endpoint is called from AP UI. |
| API behavior evidence | Finance panel tests mock HTTP responses. They establish UI request/render behavior, not persisted backend data or database reconciliation. |

Focused Finance command result: **3 files, 14 tests passed**. The known JSDOM unsupported-navigation diagnostic was emitted, but Vitest exited successfully.

Other Phase 10 checks:

| Check | Command/result |
|---|---|
| Finance ESLint | `npx eslint src/features/payments` — passed. |
| Selected Prettier | `npx prettier --check src/features/payments/FinanceWorkspace.tsx src/features/payments/FinanceWorkspace.test.tsx src/features/payments/FinanceJournalPanel.test.tsx` — passed. |
| TypeScript | `npx tsc -b --noEmit --pretty false` — passed. |
| Production build | `npm run build` — passed, 1,707 modules; Vite reports the existing >500 KB JS chunk warning. Ignored `frontend/dist/` output refreshed. |
| Full frontend suite | Not rerun; not necessary for this phase. Phase 8's latest result remains 162 passed / 4 failed in two non-FIN files. Keep the App and Administration failures with their owners as described in Phase 8/9 reports. |
| Browser | Not run, as prohibited by the Phase 10 brief. |

## 6. Safeguard review

“Verified by code and test” below means both corresponding source and a named regression test exist; it does **not** mean the test executed in this phase. All DB-dependent runtime evidence is blocked.

| Safeguard | Assessment |
|---|---|
| Debit equals credit | **Code and test present; execution unverified.** `post_journal_entry` totals debit/credit, validates balance; balanced and unbalanced posting tests exist. |
| Posted journal immutability | **Code present; execution unverified.** Model checks and migration trigger `0002` protect posted header/lines; tests inspect immutability, but PostgreSQL trigger behavior was not run. |
| Safe journal reversal | **Partially implemented; execution unverified.** Reversal creates linked entry, locks original, checks invoice/voucher allocation cases, and unique `reversal_of` prevents a second linked reversal. Sequential tests exist; concurrent reversal test is missing. Invoice credit/cancellation workflow remains absent. |
| Closed-period restriction | **Code and test present; execution unverified.** Open period/date checks exist; closed-period test is collected. Overlap/close workflow remains a test gap. |
| Missing account mappings | **Code present, partial tests; execution unverified.** Explicit mapping is required in payroll/settlement and invoice paths; payroll/settlement tests exist. No dedicated missing-map AR/AP invoice test was identified. |
| Hospital isolation | **Code and tests present; execution unverified.** Scoped view/query paths and cross-hospital ledger/subledger tests exist. |
| Permission enforcement | **Code and tests present, incomplete matrix; execution unverified.** Portal/Finance permission checks and granular subledger test exist. Not every route/action has a named denial test. |
| Audit | **Code and tests present; execution unverified.** Posting and allocation actions record audit; rollback-on-audit-failure tests exist. |
| Idempotency/duplicates | **Code and tests present, partial; execution unverified.** Allocation unique key/payload mismatch and payroll source replay covered. Broader financial operation duplicate matrix is incomplete. |
| Transaction atomicity | **Code and tests present; execution unverified.** Services/views use transaction boundaries and rollback tests. Actual PostgreSQL behavior not exercised. |
| Concurrency | **Partially implemented; execution unverified.** Allocation test and locks exist; no concurrent journal reversal test. |
| AR/AP settlement integrity | **Code/tests present; execution unverified.** Allocation bounds, voucher/invoice locks, reversal and reconciliation calculations have tests; current persisted demo balances remain unverified. |

Historical AR INR **75,000** and AP INR **20,000** differences remain unverified historical report evidence. No authorized DB evidence was available; no journal or subledger row was changed, and no balancing entry was invented.

## 7. Cost-centre, integrations and implementation readiness

No approval was received in Phase 10. The Phase 9 decision request is a proposal, not authorization. Department is an Administration-owned hospital-scoped master; cost-centre semantics, cardinality, inactive history, attribution, and Finance reporting remain unapproved.

| Feature | Readiness class | Current blocker |
|---|---|---|
| Cost-centre management | **B + C** — requires Finance and Administration approval | Attribution meaning/API/IAM contract not approved. No implementation started. |
| Expense management | **B + E** — requires Finance approval and official requirements | Category/evidence, payment-vs-posting, tax and mappings not approved; official BRD/FRD/SRS absent locally. |
| Petty cash | **B + E** | Fund/custody/replenishment/count/variance policy and requirements missing. |
| Bank reconciliation | **B + C + E** | Finance matching/adjustment policy, bank/source owner contract and official requirements missing. No bank contacted. |
| Cash Flow reporting | **B + E** | Account classifications, method, cutoff and tie-out policy not approved. |
| Tax reporting | **B + E** | Tax/legal jurisdiction, rates, basis, effective dates, exemptions and reports not approved/available. |
| External integrations | **C**, with Finance approvals also required | Billing and Payments have no approved FIN consumer; Procurement AP is contract-gated; Payroll batch foundation needs source contract decisions; Inventory has no approved valuation/Finance consumer. |
| Backend runtime verification | **D** | Local DB target defaults to `nextcare_dev`; no isolated/authorized local DB role/service. |

No feature is classified ready for immediate implementation. The integration register and Phase 9 report detail source IDs, amount/time, mappings, retry, audit, permissions and approval fields. Do not infer approval from documentation.

## 8. Phase 10 commands and safety outcome

Passed: `manage.py check`; Finance Ruff; Finance `compileall`; Finance pytest collection (37 only); focused Finance Vitest (14); payments ESLint; selected Finance Prettier; TypeScript; production build; and `git diff --check`. No backend assertions executed. No migration consistency command, database query, migration, browser or full frontend suite was run.

Final Git status retains the pre-existing modified/untracked paths. Only this report and the Phase 10 addition to the main acceptance report are Phase 10 source/documentation changes; no application code or unrelated module was edited. The exact final status and diff check are recorded before completion.

## 9. Next implementation phase recommendation

Before selecting a feature, provision the Phase 9 isolated disposable PostgreSQL environment and an approved CI-aligned Python 3.11 runtime; run the existing Finance suite and migration checks only against that verified target. Obtain the official intern allocation/BRD/FRD/SRS in the repository and written Finance/Administration/IAM decisions for cost-centre semantics. Then choose **one** approved Finance slice. Keep Billing/Payments/Procurement/Inventory integrations gated until their owners approve versioned contracts. This is a recommendation only; Phase 11 was not started and Finance is not accepted.
