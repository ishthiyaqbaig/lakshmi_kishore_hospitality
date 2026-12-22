# FIN Strict Acceptance Checklist

**Date:** 2026-12-18
**Branch / HEAD:** `integration/full-stack-44-modules` / `146260185386461fb0d039c95f856ecb8ad63ed8`
**Release decision:** **BLOCKED — NOT READY FOR RELEASE**

**Expense status update (2026-12-22):** The expense rows below are superseded by [`FR_FIN_EXPENSE_WORKFLOW.md`](FR_FIN_EXPENSE_WORKFLOW.md). Finance expense draft, evidence-policy, dual-approval, authority, register, accounting and payout APIs are implemented and the 170-test Finance module passed in an isolated PostgreSQL test database. Shared-Neon migration approval, effective IAM grants, Finance configuration, and the Payments/Integration provider adapter remain release dependencies; this is not end-to-end acceptance.

The acceptance gate requires every applicable feature and verification to be PASS. A present source file or historical test result is not runtime proof. In this checklist, **BLOCKED** includes features awaiting safe test infrastructure or explicit hospital/source-owner policy; **FAIL** denotes a currently observed failing criterion or incomplete required behavior.

| Requirement | Status | Evidence / remaining action |
|---|---|---|
| A. Dashboard income, expenditure, net result | BLOCKED | Posted-ledger calculations exist; API/DB runtime and reconciliation are unverified. |
| A. Cash/bank balances, receivables, payables, invoices | PARTIAL | Dashboard exposes each unavailable measure as `null` with an explicit reason; it does not misrepresent absent opening balances or subledgers as zero. Authoritative balances require approved opening balances/account taxonomy and source contracts. |
| A. Pending/draft/posted journal counts and recent activity | BLOCKED | Source implementation exists; the focused Finance DB suite passed, but dashboard endpoint/hospital-scope API verification remains incomplete. |
| A. Bank status, period summaries, cost-centre summaries, audit recent activity | BLOCKED | Dashboard now returns posted-ledger period and cost-centre summaries, statement status counts, and recent scoped audit events. PostgreSQL/API reconciliation and hospital-isolation tests remain blocked. |
| A. Dashboard date/period filters and UI loading/error states | BLOCKED | Source exists; interaction/runtime verification incomplete. |
| B. Hospital-scoped COA CRUD, hierarchy, duplicate/cycle validation, lifecycle | BLOCKED | Static implementation exists; PostgreSQL/API/security tests not run. |
| B. COA database parent scope/cycle protection | PARTIAL | Model/migration trigger and covered Finance DB regressions passed in isolated PostgreSQL. Full API authorization and cross-hospital runtime matrix remains. |
| B. COA historical identity protection | PARTIAL | Model/migration trigger and covered Finance DB regressions passed in isolated PostgreSQL. Full API/security matrix remains. |
| B. Approved account taxonomy/numbering and debit/credit policy | BLOCKED | Hospital-owner policy is unavailable; no taxonomy invented. |
| C. Fiscal-year/period lifecycle, overlap, close and closed-period guards | PARTIAL | Finance tests and migration triggers ran on isolated PostgreSQL, including linked/unlinked overlap and valid adjacency. Concurrent stress and full API/audit matrix remain. |
| C. Adjustment/reopen policy and authorized workflow | BLOCKED | Hospital policy and applicable role controls are not established. |
| D. Journal draft/edit/submit/approve/reject/post/reverse | PARTIAL | Focused Finance DB tests passed on isolated PostgreSQL; API permission matrix, audit-failure rollback, full concurrency and journal-number policy remain. |
| D. Decimal, balancing, line/account/hospital validation, atomicity and audit | PARTIAL | Covered service and database trigger tests passed. Full API permissions, rollback-on-audit-failure and concurrency remain. |
| D. Attachments/supporting-document references | PARTIAL | Upload validation, quarantine, clean/infected scanner transitions, and direct-SQL append-only protections passed isolated PostgreSQL tests. Download remains fail-closed until a scanner is configured; retention/storage policy remains pending. |
| E. Backend maker-checker, role permissions, concurrency and rejection reason | PARTIAL | Maker-checker service cases passed in Finance tests; effective production grants, complete API denial matrix and concurrent posting remain unverified. |
| F. Reversal linkage, amount inversion, idempotency and period checks | PARTIAL | Reversal behavior is covered by the passing Finance DB suite. Complete integration replay and concurrency coverage remains. |
| F. Posted journal/header/line PostgreSQL immutability | PARTIAL | Migration 0004 and covered direct SQL journal regressions passed in the disposable PostgreSQL test database; no production migration applied. |
| F. Database posting/workflow gate | PARTIAL | Covered PostgreSQL trigger regressions passed, including forged source posting and lifecycle guards; complete role/API and concurrency matrix remains. |
| F. Journal lifecycle insertion/deletion protection | PARTIAL | Covered direct SQL/ORM protection tests passed against the disposable PostgreSQL database. |
| G. GL posted-only ledger, balances, filters, references | BLOCKED | Implementation exists; report reconciliation/drilldown tests not run. |
| G. Trial Balance reconciliation/export | BLOCKED | Implementation exists; database verification not run. |
| H. P&L / Balance Sheet | BLOCKED | Provisional posted-movement source exists; opening balances are incomplete and runtime reconciliation is absent. |
| H. Cash Flow, period comparisons, cost-centre summaries, report exports | PARTIAL | Dashboard period/cost-centre movement summaries were added from posted journal lines. Cash-flow statement and report comparisons/exports remain unavailable pending opening-balance and classification policy. |
| I. Cost-centre master and optional journal attribution | BLOCKED | Source/migration exists; DB/API tests not run. Department summaries and allocation policy are absent. |
| I. Cost-centre historical identity | BLOCKED | Model, serializer and migration trigger now prevent code/name edits after journal attribution; DB trigger regression is added but unexecuted. |
| J. Bank references, CSV import, dedup, manual matching, reconcile and audit | PARTIAL | Finance import/matching/reconcile and trigger tests passed in isolated PostgreSQL. Mapping remains blank pending hospital approval; no bank feed exists and partial-file dedup requires stable bank IDs. |
| K.1 Finance expense lifecycle | IMPLEMENTED IN SOURCE; RELEASE DEPENDENCIES PENDING | Expense workflow APIs and workspace are implemented; see the current workflow document. Do not mark fully accepted until approved IAM grants and Finance configuration are verified, migration 0021 is released to shared Neon, and the Payments/Integration provider adapter is connected. |
| K.2 AR/AP, invoices, receipt/payment/contra/journal vouchers, petty cash | BLOCKED / SEPARATE WORK | These are not completed by the expense workflow. Keep their source-owner contracts, Finance policy and implementation placeholders separate. |
| L. INS/GOV/PRL event identity, idempotence, retries, audit and scope | BLOCKED | Existing source posting paths retained; current database/integration suite was not run. |
| L. BIL/PAY/PRO posting | NOT_APPLICABLE (deferred) | No approved source event/mapping contract; do not duplicate upstream operational transactions. Reassess when approved. |
| M. Finance route/method parity | PASS (static only) | 34 live URL patterns and 34 Finance OpenAPI paths; static parity has zero route/method gaps. Generated schema/runtime behavior remain blocked. |
| M. Generated Django schema, serializers, errors, pagination and auth behavior | PARTIAL | `manage.py spectacular --validate` passed; full endpoint response, pagination and auth behavior remain unverified. |
| N. Finance workspace for available implemented screens | BLOCKED | Source and 3 focused tests exist; core flows build, but end-to-end permissions/persistence/responsive/error behavior not verified. |
| N. Voucher/subledger/cashflow/tax screens | FAIL | Not implemented; no approved policy/source integration. |
| Security and hospital isolation | PARTIAL | Focused Finance DB tests exercised several hospital-scope and database protection paths. Complete runtime authorization matrix and security review remain. |
| Backend Finance tests and migration tests | PASS (focused) | `pytest -q apps/finance/tests.py`: 42 passed on isolated PostgreSQL; migrations applied only by pytest to the generated test database. |
| Focused Finance frontend tests | PASS | `npm.cmd test -- --run src/features/payments/FinanceAccountingWorkspace.test.tsx`: 4 passed. |
| Latest full frontend suite | PARTIAL | 37 files: 156 passed / 4 failed in App login branding and Administration rendering tests outside FIN; jsdom logged unsupported-navigation warnings. |
| Frontend production build, changed-file ESLint/Prettier | PASS | Commands passed; Vite emitted large-chunk advisory. |
| Last completed full frontend regression suite | FAIL | Historical completed run: 37 files, 155 passed, 4 failed in App login branding and Administration rendering tests. A fresh clean-baseline comparison is unavailable; latest rerun was interrupted as noted above. |
| Ruff, Python compile, diff check | PASS | Static checks passed; do not prove runtime behavior. |
| Migration application and PostgreSQL trigger verification | PARTIAL | Migrations 0004–0010 ran in pytest's generated disposable test DB; covered triggers passed. No standalone migration rollback-guard or concurrent stress verification was performed. |
| Docs and acceptance evidence | PASS (partial documentation) | Completion, API, security, database, test and checklist reports exist; findings show the incomplete gate. |
| No unrelated modules changed / existing work preserved | PASS (worktree review) | Finance plus narrow IAM/UI/OpenAPI integration changes; existing Docker/Nginx modifications and untracked paths preserved. |

## Required release blockers

1. Complete migration rollback-guard and concurrent period/posting stress tests in the isolated disposable PostgreSQL environment.
2. Complete the all-project backend suite after diagnosing the slow OPD test stall and upstream failures.
3. Resolve the four full frontend suite failures or establish their prior-baseline status with safe evidence.
4. Obtain policies for account taxonomy, fiscal calendar/adjustments, opening balances, bank CSV direction, cash flow/tax, expenses/petty cash, department attribution and approval grants.
5. Agree Finance ownership and contracts for AR/AP/vouchers/supplier invoices and any BIL/PAY/PRO accounting events.
6. Implement Finance attachments only after private storage/retention/scanning controls are agreed; finish cash-flow, subledger and voucher workflows after the relevant policy and source contracts are approved.
7. Reconcile and runtime-verify dashboard/report/OpenAPI/security behavior in the approved isolated PostgreSQL environment.

## Final gate

## Dashboard trend continuation update

- Monthly posted revenue/expense trend: **PARTIAL** — implemented in dashboard API/UI/OpenAPI; backend regression passed within the 42-test Finance suite and Finance UI regression passed 4/4. The value is posted movement, excludes opening balances and does not provide a cash-flow statement.
- Current Finance backend rerun: **42 passed in 338.53s** on the disposable local PostgreSQL test database. This covers the Finance test file, not the complete backend project suite.
- Full frontend rerun: **156 passed, 4 failed** across 37 files; failures are in App login branding/link assertions and Administration rendering, outside FIN. The suite completed with jsdom unsupported-navigation warnings.
- Full backend project suite: **interrupted at about 85%** after more than two minutes without progress in OPD. 463 tests were collected; four non-FIN failures had appeared, including failures associated with Audit and OPD. No final pytest summary was produced. Finance tests passed in this run; the generated test database was cleaned up after interruption.
- Static Django system check passed. The latest OpenAPI generation command exited 0 but reported 4 errors (1 unique), so the full schema command is not treated as a clean validation. The YAML parses and the dashboard trend property is present; the failure should be diagnosed separately without modifying other modules.
- A migration dry-run without an explicit DB URL made a denied network connection attempt to the configured Neon endpoint; no connection was established. Future DB-sensitive checks require the loopback override.
- No migration was required. Policy, ownership, external-contract and acceptance blockers remain.

## Dashboard API regression continuation

- Authenticated dashboard API coverage: **PASS** for the eight new cases within `apps/finance/tests.py`; tests use real session authentication, Finance workspace grant, permission enforcement and hospital scope.
- Latest full Finance backend file: **50 passed in 331.87s** on the isolated loopback PostgreSQL test cluster. No dashboard business logic or migration changed.
- Full frontend failures, full backend OPD stall, schema-generation diagnostics, and accounting-policy/integration blockers remain unresolved; this regression work does not change the overall FIN acceptance status.

Applicable requirements remain FAIL or BLOCKED. **100% acceptance is not met. Do not push, create a release commit, open a release PR, or merge into `main`.**
