# FIN Phase 8 — Quality and Implementation Readiness

**Date:** 2026-12-17
**Verdict: PARTIALLY PASSED — Finance frontend quality items improved; backend database tests and approval-dependent implementation remain blocked.**

This is a follow-on to [the Phase 7 baseline](FIN_PHASE7_UPDATED_REPOSITORY_BASELINE_REPORT.md). It does not declare Finance accepted. The checkout remains at branch `feature/finance-hrms-integration`, HEAD `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`, with the same remote URL as Phase 7. No fetch or branch operation was performed.

## Formatting and Finance frontend changes

Phase 7's Prettier check of `src/features/payments/**/*.{ts,tsx}` had warnings in five files: `api.ts`, `FinanceWorkspace.test.tsx`, `FinanceWorkspace.tsx`, `PaymentShared.tsx` and `paymentUtils.ts`. The three latter paths other than the workspace pair are shared payments code and were left unchanged. A focused check confirmed the two Finance workspace files genuinely failed Prettier; `FinanceJournalPanel.tsx` and the co-located journal/subledger panel tests passed.

The applicable formatter is Prettier (frontend package declares `^3.4.2`) using `frontend/.prettierrc`: semicolons, double quotes, 2-space indentation and trailing commas. The corrections wrap long imports/JSX props/expressions and normalize multiline JSX; there was no behavior rule or API schema involved.

Ran Prettier write mode only on:

- `frontend/src/features/payments/FinanceWorkspace.tsx`
- `frontend/src/features/payments/FinanceWorkspace.test.tsx`

Both were already modified in the user's working tree before Phase 8. The formatter only normalized layout/wrapping; no component logic, API names/payloads, test assertions or test cases were intentionally changed by formatting. An existing Finance Journal Panel mount test and implementation were already part of that dirty baseline.

Added one UI permission assertion in the existing Finance test file `frontend/src/features/payments/FinanceJournalPanel.test.tsx`: without grants, the journal creation form, Accounts section and voucher section are absent. This verifies frontend visibility only; it does not prove backend authorization or persisted behavior. No component or API contract was changed for this test.

Focused frontend test review:

| Area | Existing coverage found | Missing or weak coverage |
| --- | --- | --- |
| Accounts / chart | Create account and refresh; overview loads API resources | No dedicated empty/invalid response tests or edit/deactivate/parent hierarchy tests. |
| Periods | Fixture loads periods; the report screen uses a period | No dedicated create/close/overlap UI tests. |
| Journals / GL / TB | Journal reversal request, GL/TB report request, overview load | No P&L/Balance Sheet request/render test; no duplicate submission or invalid report response test. UI reversals are API mocked. |
| Vouchers | Receipt voucher request with explicit data | No dedicated payment/contra and allocation reversal UI workflow tests. |
| AR/AP | Invoice line calculation/create, statements request, supplier detail | No UI tests for ageing pagination, allocation/reversal, report empty/error, permission denial by side, invalid response or duplicate submission. |
| Reconciliation | Both AR/AP show reconciled mocked payloads; endpoint failures render unavailable | Does not validate persisted GL/subledger reconciliation. |
| Permission-aware actions | Added no-grant section/form visibility assertion; Finance workspace includes refund separation checks | Permission test is narrow and complements, not replaces, backend denial tests. |
| Loading, empty and failures | API failure for reconciliation, empty rows in fixture/report cases | No consistent loading/empty/failure/invalid-payload coverage across all Finance screens. |

The focused component tests use mocked HTTP responses and are UI contract tests only. Do not treat them as backend persistence evidence. The checked-in `FinanceJournalPanel.test.tsx`, `FinanceSubledgerPanel.test.tsx`, and `FinanceWorkspace.test.tsx` now total **14 passing tests**.

## Full frontend suite failures

The complete Vitest run was repeated after the formatting and test change: **38 test files; 166 tests; 162 passed, 4 failed.** The same four cases recorded in Phase 7 failed; the new Finance test accounts for the increase from 161 to 162 passing tests.

| Test case | Observed failure / source cause | Classification and owner action |
| --- | --- | --- |
| `src/app/App.test.tsx` — `signs in through /login and opens the assigned workspace` | Test expects a link named `/Next Care/i`. `PortalLogin.tsx` renders the `NextCare` wordmark in a `<div>` and has a separate “Back to” link; no matching brand link exists. | Existing non-FIN assertion/UI contract mismatch (recorded in Phase 7); IAM/App owner should decide whether the test or login UX is authoritative. |
| `src/app/App.test.tsx` — same case for `/staff-login` | Same missing-link expectation and same rendered markup. | Same owner action; no test skip or weakening applied. |
| `src/features/administration/AdministrationWorkspace.test.tsx` — `renders live Overview metrics without backend implementation details` | Test asks Testing Library for exact text `DEPARTMENTS`. The view renders `t.depts` as normal text and applies uppercase through CSS; CSS text transformation does not change the queried text node. | Existing non-FIN test/DOM assertion mismatch; Administration owner to confirm intended visible/content contract. |
| `src/features/administration/AdministrationWorkspace.test.tsx` — `renders IAM roles and permissions inside Accounts tab` | Fixture returns an IAM permission with `resource_code: "master_data"`, but the Accounts tab renders roles and account activity, not a permission catalog. | Unclear whether test expectation or missing Administration functionality is authoritative. Administration/IAM owners should resolve; no shared module changed. |

The full-suite failure files are outside FIN ownership. The same failures were recorded by the Phase 7 suite before this phase. None was caused by the two formatter operations or the added Finance test. They were reproduced and left unchanged.

## Backend test readiness

The Finance pytest configuration remains `backend/pytest.ini` selecting `config.settings.test`; test settings import the PostgreSQL config from `backend/config/settings/base.py`. The current command remains valid:

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest apps/finance/tests.py -q
```

Collection with `--collect-only -q` reports **37 collected, 0 executed**. Local `.venv` Python is **3.14.4**, while CI and README target Python 3.11 / 3.11.9. The Phase 6 guide documents the missing PostgreSQL authentication and the need for an explicitly isolated test database/role. No authorized isolated PostgreSQL configuration became available. No secret values were inspected or printed, no database was connected to, and no test database was created or dropped. Runtime Finance backend tests remain **BLOCKED**. Migration drift/history checks were skipped because the configured PostgreSQL target is not confirmed isolated; this avoids contacting the default `nextcare_dev` database.

## FIN functionality gap inventory

Finance models/routes were inspected in `backend/apps/finance/models.py`, `views.py`, `urls.py`, `serializers.py`, and `services.py`; screens are in `frontend/src/features/payments/`. No schema, route or product code for the following gaps was added.

| Area | Current implementation / missing functionality | Permissions, audit, tests and dependencies / decisions |
| --- | --- | --- |
| **Expenses** | No Finance expense/category model, expense entry or history/report endpoint. `FinanceWorkspace.tsx` has a disabled “Add expense unavailable” notice; no working screen/API. Journal entry and mapping foundations exist but do not define expense workflow. | Needs Finance-approved category/source evidence, amount/tax rules, approver separation, limits, eligible accounts and posting stage. Proposed actions need distinct create/submit/approve/post/view grants, hospital scope, immutable audit, and atomic mapped posting. No expense-specific tests. Depends on secure document storage if evidence is attached. |
| **Petty cash** | No petty-cash float, issue, expense, replenishment, count or reconciliation model/API/UI. General cash accounts and vouchers do not implement custody/float control. | Requires Finance approval for float ownership, permitted uses, custody, replenishment threshold, count/reconciliation and short/over handling. Requires permissioned maker/checker, immutable history, balanced mapped journals, transactions and tests for duplicates, overdraw and reconciliation. No petty-cash tests. |
| **Cost centres / department attribution** | No Finance cost-centre master, JournalLine dimension, API filter or report UI. Existing `apps.administration.Department` is hospital-linked with code/name and is used by other modules, but there is no approved contract equating department with cost centre or defining Finance attribution. | Needs Finance plus Administration/master-data owner agreement on semantics, lifecycle and cross-hospital validation. Requires journal create/update and report permissions, same-hospital FK validation, audit on draft attribution, immutable posted lines, atomic writes, and tests for invalid/cross-hospital IDs and report totals. No cost-centre tests. |
| **Bank reconciliation** | No Finance bank-account configuration, statement/line persistence, import/input, matching, unmatched/duplicate review, reconciliation approval or UI. General accounts/vouchers are only foundations. | Needs approved bank account classification, statement source/format, reference and date tolerances, duplicate definition, matching and approval rules. Needs separate import/reconcile/approve/view permissions, source/audit history, transaction boundaries, idempotent import, and tests for duplicates/unmatched/partial matches. Depends on bank/provider input owner; no bank reconciliation tests. |
| **Cash flow** | No operating/investing/financing classification, cash-flow endpoint/report UI, or cash movement reconciliation. Cash/bank report values are explicitly unavailable absent classification. | Finance must approve classifications, indirect/direct basis, opening/closing balance treatment and tie-out. Requires report permission, reproducible posted-ledger derivation, data lineage, tests tying cash movement to GL. Depends on account and transaction classifications; no cash-flow tests. |
| **Tax reporting** | Finance invoices do not calculate/store tax components or offer tax reports. Other modules' `tax_code` fields do not amount to Finance tax support. | Requires Finance and qualified tax owner approval of jurisdiction, rates, inclusive/exclusive basis, exemptions, rounding, dates and statutory output. Requires restricted configuration/write and report permissions, immutable applied tax snapshots and audit; tests only after signed policy. No Finance tax tests. |

Other reported FIN limitations remain: no secure Finance invoice uploads, no tax or PO/GRN matching, no posted invoice credit/cancellation workflow, missing account hierarchy/period-close acceptance coverage, and incomplete report dimensions/export. These are not silently treated as Phase 8 requirements or accepted.

## One candidate implementation slice — proposal only

**Candidate:** add optional department attribution to Finance journal lines and expose a department filter on approved Finance ledger/report views, reusing the existing hospital-scoped Administration Department master. The current existence of the master is evidence that a reference source exists, but **does not establish owner approval that Finance department attribution equals cost-centre accounting**. There is no Finance/Administration attribution contract. Therefore the candidate is **not ready for implementation**, and no code or migration was created.

If Finance and Administration approve this meaning, a bounded first slice could include:

- **Scope:** optional department dimension for manually created draft journal lines and read-only GL/TB/P&L/BS filters; no automatic Billing, Payroll, expense or inventory attribution, new department master, or posting/account mapping behavior.
- **Files to reuse/likely touch:** `backend/apps/administration/models.py` Department as source of reference only; `backend/apps/finance/models.py` JournalLine; Finance serializers, journal/report views, `urls.py` only if filter routes require it, and `tests.py`; frontend `FinanceJournalPanel.tsx` and its test; Finance API/traceability docs. Avoid modifying Administration schema/endpoints.
- **Proposed API:** draft journal create/update accepts optional `department_id` per line; read responses return department ID and display code/name; reports accept optional `department_id`. Use the existing Administration department-list contract to select values. Exact endpoint and payload need API-owner agreement before coding.
- **Permission matrix:** reuse Finance journal create/update for draft attribution; `report:view` for read/report filters; existing backend hospital/portal/role checks remain mandatory. No new permission binding or ability to create departments is implied.
- **Audit/validation:** validate referenced department belongs to the same hospital; preserve existing balanced journal validation, open-period checks, transactional posting, audit events, idempotency where relevant and posted-line immutability. Correction: Department inherits `is_active` from `DecoupledAuditableModel` and its list API supports `active_only`; Finance rules for inactive and historical references remain unapproved.
- **Tests:** create/update valid draft attribution; reject nonexistent and cross-hospital departments; verify report filters include only matching posted lines and totals still reconcile to unfiltered GL; enforce existing permissions; prove posted journal/line attribution cannot be edited; audit and rollback on failure.
- **Migration:** likely nullable protected FK on JournalLine; no data backfill or account reclassification. Must reconcile the dirty migrations `0004`–`0009`, obtain owner approval and run drift checks against an authorized isolated DB before creating or applying any migration.
- **Dependencies/approval gates:** Finance owner approves whether department/cost-centre semantics and attribution rules are valid; Administration master-data owner approves Finance reference usage and ownership; API/IAM owners confirm permission/contract behavior. If departments are not the cost-centre master, redesign and obtain Finance master-data ownership before any schema work.

Because this approval is absent, Phase 8 selects this only as the next design candidate. Phase 9 must begin with approvals and contract confirmation, not implementation.

## Integration dependencies and outstanding approvals

- **BIL → FIN / PAY → FIN:** no approved Finance accounting consumer/mapping contracts found in `FIN_INTEGRATION_CONTRACTS.md`. Billing and Payments owners must define source event/transaction identity, amounts, refund/reversal behavior, replay, idempotency, audit and acknowledgment before Finance posting work.
- **Procurement / goods receipt → AP:** producer handoff contracts are present; a Finance consumer remains inactive/deferred behind explicit configuration and Finance mapping. Procurement and Finance owners must approve PO/receipt matching, credit/return and acknowledgment lifecycle.
- **HR / ATT / PRL → payroll accounting:** Finance has a payroll accounting batch posting service consuming `PayrollAccountingBatch`; it requires explicit mappings and a uniquely resolvable active hospital. No direct Finance-to-HR or Finance-to-ATT accounting contract was found; PRL owns aggregation of source data and must approve the batch content, period/date, totals, replay and correction contract with Finance.
- **Inventory → FIN:** no approved Finance accounting event/mapping consumer was found. Inventory and Finance owners must approve event semantics, valuation/account mapping, idempotency and reversal.
- No external payment gateway was activated or modified.

Other approvals needed before new workflows: Finance approval for expenses, petty cash, bank and cash-flow policy, tax policy, legacy AR/AP journal disposition and reconciliation exceptions; IAM approval for any new capability/role bindings; document service owner approval for secure evidence, scanning and retention; and source owners' approval for each cross-module contract.

The revised Intern 3 allocation and original BRD/FRD/SRS are referenced by repository documents but were not found as actual files under `docs/` or `contracts/` in this checkout; official Finance requirement IDs therefore remain unavailable. Use the supplied assignment context and local `FIN-LOCAL-*` traceability only until the source requirements are provided in the repository.

## Validation results

| Check | Phase 8 result |
| --- | --- |
| Focused Finance Vitest files | **14 passed**, 3 files. JSDOM still logs its unsupported navigation diagnostic. |
| Payments/Finance ESLint | **Passed** (`npx eslint src/features/payments`). |
| Prettier on selected Finance files | **Passed** for `FinanceWorkspace.tsx`, `FinanceWorkspace.test.tsx`, and `FinanceJournalPanel.test.tsx`. Shared `api.ts`, `PaymentShared.tsx` and `paymentUtils.ts` were not formatted; their Phase 7 warnings remain outside this targeted Finance pass. |
| TypeScript | **Passed** (`npx tsc -b --pretty false`). |
| Production build | **Passed**, 1,707 modules; Vite reports the existing large-chunk warning. It wrote ignored output to `frontend/dist/`. |
| Finance Ruff | **Passed**. |
| Finance Python compilation | **Passed**. |
| Django system check | **Passed**, no issues. |
| Finance pytest collection | **37 collected, 0 executed**. PostgreSQL runtime remains blocked. |
| Full frontend Vitest | **162 passed, 4 failed**, 38 files / 166 tests; all four failures are the two App and two Administration cases above. |
| Migration drift / history | **Not run**: no authorized isolated DB; configured default target must not be contacted. |
| Browser | **Not run**, as directed for Phase 8. |
| `git diff --check` | **Passed** after changes. |

## Files changed during Phase 8

- `frontend/src/features/payments/FinanceWorkspace.tsx` — Prettier formatting of a pre-existing dirty file.
- `frontend/src/features/payments/FinanceWorkspace.test.tsx` — Prettier formatting of a pre-existing dirty file.
- `frontend/src/features/payments/FinanceJournalPanel.test.tsx` — one permission-visibility test added to a pre-existing untracked Finance test file.
- `docs/finance/FIN_PHASE8_QUALITY_AND_IMPLEMENTATION_READINESS.md` — this report.
- `docs/finance/FIN_IMPLEMENTATION_ACCEPTANCE_REPORT.md` — appended Phase 8 status without replacing Phase 4–7 history.

Existing modified/untracked Finance models, services, API code, tests, migrations `0004`–`0009`, demo initializer, docs, and other Finance frontend files were preserved. No shared IAM, Administration, Billing, Payments API, Payroll, Procurement or Inventory source was changed. No database records, dependencies, migrations, branch refs or commits were changed. The ignored frontend build output was refreshed by the requested build.

The initial and final `git status --short` show the same user-owned modified and untracked path set as Phase 7; the two workspace files were already modified and the Finance panel test file was already untracked before this phase. The tracked diff stat changed from the Phase 7 baseline of **10 files, 8,114 insertions / 264 deletions** to **10 files, 8,322 insertions / 343 deletions** due primarily to whole-file Prettier layout changes on the two selected files. New Phase 8 documentation is inside the already-untracked `docs/finance/` directory and is not included in tracked `git diff --stat`. The test runner uses the configured cache path `.vite-cache/`; its cache/result output may have been refreshed by Vitest. No cache cleanup was performed.

## Phase 9 recommendation

First provision an authorized isolated PostgreSQL test environment and CI-aligned Python 3.11; execute all 37 backend Finance tests and safe migration checks. Obtain written Finance/Administration/IAM approval for the department/cost-centre semantics and API/permission contract. Then implement the bounded journal-line attribution slice only if approved. Keep the App and Administration failures with their owners. Do not treat this recommendation as Phase 9 authorization or FIN acceptance.
