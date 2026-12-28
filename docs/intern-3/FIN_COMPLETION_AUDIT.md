# Finance Completion Audit — Phase 1

**Audit date:** 2026-12-19  
**Repository:** `D:\lakshmi_kishore_hospitality`  
**Branch / HEAD:** `integration/full-stack-44-modules` / `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`  
**Scope:** Phase 1 audit plus the Phase 2 COA/fiscal-period foundation review. One PostgreSQL regression test was added. No migration, environment configuration, database, branch, or Git history was changed. Database tests were not run because no approved disposable local PostgreSQL listener was available.

## Executive finding

Finance is **partially implemented and not hospital-accepted or release-ready**. It has a real accounting foundation: hospital-scoped accounts and periods, journal lifecycle and database guards, ledger and trial balance, provisional P&L and balance sheet, bank-statement workflows, cost centres, journal attachments, audit history, and draft-only receipt/payment/contra capture. The largest functional gaps are the absence of complete voucher lifecycles, AR/AP and supplier-invoice accounting, expenses/petty cash, cash-flow and tax reporting, and approved end-to-end source integrations. The current statements also lack approved opening balances/classifications and explicitly remain provisional.

Source presence and historical test records are not treated as proof that a feature is fully working. This audit did not execute tests or runtime checks. Prior test evidence is summarized only as recorded in existing reports, with its limitations.

## Repository baseline and preservation

- Branch `integration/full-stack-44-modules`; HEAD `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`.
- Tracking ref `origin/integration/full-stack-44-modules` is `29e19129cc2695bb82b40c61563f6d3ed16753d5`; the cached divergence is ahead 1 / behind 14. No fetch or synchronization was performed for this audit.
- Worktree had pre-existing modified Finance backend, OpenAPI, documentation and Finance UI files; untracked Finance migrations `0011`/`0012`, voucher workspaces/tests, Intern 3 reports and `.vite-cache`. These were preserved. The two files created by this Phase 1 audit are this report and `FIN_REQUIREMENT_COMPLETION_MATRIX.md`.
- No database was accessed. No test, migration, dependency installation or application startup was performed.

## Sources and inspection boundary

Business scope was taken from the supplied hospital requirements document, FR-FIN section, and the attached end-to-end Finance completion instruction. Accounting policy values were taken only from the recorded policy register; none were inferred. Code inventory covered Finance models, serializers, services, views, URLs, attachment services, tasks, migrations 0001–0012, backend tests, Finance frontend workspaces/tests, module routing, OpenAPI contract, Finance documentation, and static integration references in Billing, Payments, Procurement, Payroll, Insurance, Government Schemes and Reporting.

Principal inspected files:

- Backend: `backend/apps/finance/models.py`, `serializers.py`, `services.py`, `views.py`, `urls.py`, `tests.py`, `tasks.py`, `attachment_services.py`; `backend/apps/finance/migrations/0001_initial.py` through `0012_payment_contra_voucher_drafts.py`.
- Frontend: `frontend/src/features/payments/FinanceAccountingWorkspace.tsx`, `FinanceWorkspace.tsx`, `FinanceJournalPanel.tsx`, their tests, plus the Receipt/Payment/Contra draft workspaces and tests; `frontend/src/features/iam/WorkspaceView.tsx`; `frontend/src/features/modules/ModuleDashboards.tsx` and `moduleRegistry.ts`.
- Contract/docs: `contracts/openapi/nextcare-v1.yaml`; `docs/finance/FIN_API_DOCUMENTATION.md`, `FIN_API_VERIFICATION_REPORT.md`, `FIN_DATABASE_VERIFICATION.md`, `FIN_IMPLEMENTATION_PROGRESS_TRACKER.md`, `FIN_INTEGRATION_CONTRACTS.md`, `FIN_INTEGRATION_VERIFICATION.md`, `FIN_POLICY_DEPENDENCIES.md`, `FIN_REMAINING_GAPS.md`, `FIN_REQUIREMENT_TRACEABILITY.md`, `FIN_SECURITY_REVIEW.md`, `FIN_TEST_EXECUTION_REPORT.md`; `docs/intern-3/FIN_CODE_LEVEL_INSPECTION_REPORT.md`, `FIN_COMPLETION_REPORT.md` and existing Intern 3 tracker/matrix reports.

## Current implementation inventory

### Accounting foundation

- **Chart of Accounts:** `FinanceAccount` supports hospital ownership, account type/normal balance, parent hierarchy, active/postable lifecycle, uniqueness and protected references. Serializers/services/views provide account APIs. Static tests cover hierarchy, circular/cross-hospital parents and identity changes after use. The approved hospital taxonomy, codes and posting mappings are not supplied.
- **Fiscal years and periods:** `FiscalYear` and `FinancialPeriod` models, list/detail/create/close endpoints and services exist. Overlap validation includes legacy periods without a fiscal-year link. Database constraints and journal-period gates exist. Fiscal boundaries, reopening and adjustment policy remain pending; concurrency behavior was not tested in this audit.
- **Journals and double entry:** journal headers/lines use fixed-precision Decimal fields and checks. Draft/edit, submit, maker-checker approve/reject, post and reversal services/endpoints exist, with atomic operations, row locking, audit events and PostgreSQL protection. Tests in the repository cover balance, rejected posting, reversal and direct SQL guards. This static audit does not establish that all API role, concurrency and database-trigger cases pass in the present environment.
- **General Ledger and Trial Balance:** posted-line ledger, filters, running balance, trial-balance calculation and export endpoints/UI exist. Opening-balance completeness and business reconciliation to approved opening data are absent.
- **Statements and dashboard:** dashboard metrics and calendar-month revenue/expense movement derive from scoped posted journal lines; the trend excludes opening balances. P&L and balance sheet endpoints/UI exist but identify themselves as incomplete/provisional. No cash-flow report exists. Dashboard cash/bank, AR/AP and supplier invoice values are unavailable where configuration/source data is missing.
- **Cost centres and departmental movement:** cost-centre master and optional journal-line department attribution exist. Department revenue/expense report groups explicit posted movement and keeps unattributed amounts separate. Allocation policy and completeness of attribution remain unresolved.
- **Bank reconciliation:** bank account, statement import/line, match and reconcile models/services/API/UI exist. File replay/idempotency and direction validation are represented in tests. Debit/credit mapping fails closed until configured. No approved mapping per bank format, reconciliation sign-off policy or external bank feed is present.
- **Attachments and audit:** journal attachments have private/quarantine/scanner workflow and database protection. Audit history and sensitive-operation audit service are present. The scanner is not configured by default; retention, evidence and storage policy remain outstanding. Voucher attachments do not exist.

### Voucher and subledger status

- **Receipt voucher:** the current worktree includes a draft-only receipt capture model, API, serializer/service, UI, OpenAPI paths and focused tests. It supports hospital-scoped draft create/list/detail/edit with audit/idempotency patterns. It has no approved human voucher numbering, submit/approve/reject/post, journal generation, evidence attachment, print/PDF, receipt history beyond drafts or verified Billing/Payments source linkage.
- **Payment voucher:** current worktree includes a draft-only capture model/API/UI and migration `0012`. It records draft details and optional same-hospital supplier/cost-centre references. It does not execute or verify a payment, create a journal, settle AP, support approval/posting or attach evidence.
- **Contra voucher:** current worktree includes a draft-only capture model/API/UI and migration `0012`. Draft account references do not prove an executed transfer or establish approved cash/bank classifications. Submit/approval/posting and journal linkage are absent.
- **AR, AP and supplier invoices:** no Finance subledger, ageing/allocation workflow, supplier-invoice ledger or Finance AP consumer was found. Billing/Payments/Procurement retain canonical source records; a Finance draft is not a substitute.
- **Expenses and petty cash:** no Finance expense/petty-cash workflow or API was found. Cost-centre master data alone does not implement expense management.

## API, OpenAPI and security

`backend/apps/finance/urls.py` registers routes for voucher draft capture, bank accounts/import/statement lines/match/reconcile, cost centres, dashboard, audit history, P&L, department revenue/expense, balance sheet, posting mappings, accounts, periods/fiscal years and close, journal CRUD/workflow/attachments, ledger, trial balance/export, and Payroll batch posting. The OpenAPI contract contains Finance routes and schemas, including the locally added voucher draft paths. Existing reports record route/schema parity, but this audit did not regenerate or validate the schema. Missing business workflows are not merely missing OpenAPI entries; many have no route or implementation.

Finance API views inherit authenticated portal permission enforcement and resolve hospital scope from the request. Write views add action-specific grants; service and database checks provide additional protection. Static code and prior tests show meaningful controls, but the present audit did not execute real API authorization tests. The Finance test module includes both API-facing tests and lower-level tests that replace permissions for service/view isolation; therefore coverage should be reviewed test-by-test before claiming an endpoint-wide authorization matrix. Hospital isolation, maker-checker, closed-period, idempotency and direct-SQL protection have named regression cases in source, but this phase did not run them.

## Integration findings

- **PRL:** Finance consumes `PayrollAccountingBatch` through an authorized posting route, using configured mappings and idempotency. Existing reports record focused tests. Full payroll-run-to-Finance reconciliation was not verified in this phase.
- **INS/GOV:** Finance consumes settlement transactional outbox events with configured account mappings, canonical source reload and replay protection. Cross-app producer/consumer runtime coverage and operational reconciliation remain incomplete.
- **BIL/PAY:** existing events are notifications/invalidation signals, not approved durable Finance accounting contracts. Finance has no invoice-recognition, collection, allocation, refund or payment-clearing consumer. Source ownership, stable IDs and reversal semantics must be coordinated.
- **Procurement:** Procurement exposes an AP handoff, but its own contract identifies the Finance AP consumer as unregistered/pending. No AP posting is implemented.
- **HR/ATT:** no direct Finance source consumer was found; payroll is the accounting boundary. Changes to HR/ATT are outside Finance ownership.
- **RPT:** operational summaries are not a GL-reconciled Finance statement. RPT must not present its aggregates as Finance-ledger figures without an agreed/reconciled contract.

## Pending hospital policy

The policy register marks these as `POLICY_PENDING`: fiscal-year boundaries; COA taxonomy/account codes and source mappings; opening balances/effective date; bank CSV debit/credit interpretation by bank/format; tax jurisdiction/rates/basis/accounts; Finance owner and preparer/approver/poster roles; and cash-flow classifications. Voucher-specific pending decisions include numbering, account/source mappings, canonical source ownership, voucher role/threshold matrix, edit/cancel/rejection lifecycle, reversal and period behavior, evidence/retention requirements, and eligible contra accounts. Expense/petty-cash limits, categories, settlements, and documents also require approval. These decisions block activation of dependent posting/reporting paths; configurable inactive mechanisms may be designed later without inventing defaults.

## Test and verification evidence

No tests were run as part of this audit. Existing documentation records prior focused disposable-loopback PostgreSQL test runs and Finance frontend test runs, including the most recent voucher-focused record of 38 backend tests passed (55 deselected) and 19 focused frontend tests passed. Other reports contain older counts and broader runs that were interrupted or had unrelated failures. These are historical evidence only; they do not verify the present tree in this Phase 1 session. Full-project backend testing lacked a final summary in prior records, and full frontend testing recorded four failures outside Finance. Concurrency stress, complete permission matrix, source-to-Finance integration reconciliation, final statement reconciliation, voucher lifecycle tests, and hospital acceptance tests remain missing or not evidenced.

## Documentation consistency issues

Several Finance reports contain historical snapshots that predate current voucher additions and call Receipt/Payment/Contra unimplemented. Current code has draft-only capture for all three. Reports also use different historical baselines and test counts. Treat the current source inventory and dated report supplements as authoritative; consolidate stale summaries during later implementation/documentation work rather than overwriting historical records in this audit.

## Prioritized next phases

1. **Phase 2 — foundation verification and safe independent fixes:** review current model/database/API invariants and the 0011/0012 migration chain; establish an approved isolated PostgreSQL test target; run focused tests and close any confirmed integrity/security defects. No shared database.
2. **Phase 3 — journal/GL acceptance:** complete real API permission, tenant isolation, concurrency, close/post race, idempotency and reversal regression coverage; reconcile TB and statements once approved opening data/classifications exist.
3. **Phase 4 — complete voucher lifecycles:** coordinate voucher/source ownership, roles and numbering; then implement only approved transitions, posting, audit, attachments and source links.
4. **Phases 5–7 — AR/AP, suppliers, expenses, petty cash and bank workflow:** first finalize Billing/Payments/Procurement contracts and Finance policy; preserve canonical ownership and make retries/reversals idempotent.
5. **Phases 8–9 — reporting, close/adjustments and tax:** implement department allocations, cash flow, final statements, adjustment approvals and tax only after required classifications and approvals are recorded.
6. **Phases 10–12 — integrations, frontend and acceptance:** complete producer-consumer reconciliation, API/role UI behavior and full regression/build checks in an isolated environment; obtain hospital stakeholder acceptance separately.

## Acceptance decision

Finance is **not implementation complete, not runtime verified by this audit, and not hospital accepted**. Phase 2 found no confirmed COA/period behavior defect; its new direct-SQL regression test remains blocked on an approved disposable loopback PostgreSQL database. The next safe action is to provision/approve that isolated test target, run the focused Phase 2 and existing foundation tests, and record results before moving to journal/GL acceptance. Policy-dependent workflows remain blocked until written decisions and owners are recorded.

## Phase 2 — COA and fiscal-year/period foundation

The existing foundation already implements the policy-independent core, so no production behavior change was justified by inspection:

- COA create/list/detail/patch APIs include search, type/status filtering, pagination, same-hospital parent checks, cycle prevention, per-hospital account-code uniqueness, and protection of historical account identity. Migration `0005_finance_account_metadata.py` enforces parent hospital and hierarchy-cycle rules in PostgreSQL; it locks the hospital row while validating hierarchy changes. Existing tests cover application-level cross-hospital/cycle rejection and a direct SQL cycle update.
- Fiscal-year creation locks the hospital row and validates date order, duplicate name and overlap. Period create and edit also lock the hospital row, validate fiscal-year ownership/status and date bounds, and check overlaps across all hospital periods, including legacy periods without a fiscal-year link. This serializes cooperating application writes; no concurrent PostgreSQL test was run in this phase.
- Period close and fiscal-year close are audited and enforce unresolved-journal/period conditions. Reopening and adjustment approval remain intentionally unavailable pending hospital policy.

**Phase 2 changes:** added `test_finance_account_database_hierarchy_guard_rejects_cross_hospital_parent` and `test_period_update_overlap_includes_legacy_unlinked_periods` in `backend/apps/finance/tests.py`. The first uses `QuerySet.update()` to bypass model validation and asserts the PostgreSQL hierarchy trigger rejects a foreign-hospital parent. The second exercises the existing period PATCH overlap path against a legacy unlinked period. Neither test was executed: Django resolves the test target to Neon, not an approved disposable local database. No shared database was contacted. No migration was required or created.

**Phase 2 status:** implementation for the inspected foundation is already present; the additional hierarchy and period-update regression tests are added but runtime verification is blocked. Existing direct SQL tests and the new tests need execution on an approved loopback PostgreSQL database before this foundation can be runtime-verified. The next phase should first complete this isolated database verification, then proceed to the journal/GL acceptance gaps.
