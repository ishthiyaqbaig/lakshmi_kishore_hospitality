# Finance Current-State Reassessment

**Date:** 2026-12-21  
**Repository:** `D:\lakshmi_kishore_hospitality`  
**Branch / HEAD:** `integration/full-stack-44-modules` / `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`  
**Mode:** Read-only source reassessment; no tests or database commands run.

## Executive summary

Finance is **PARTIAL, not accepted or release-ready**. Compared with early gaps, the current working tree contains substantially more accounting infrastructure: a hospital-scoped chart and periods, journal workflow and database guards, ledger/trial balance and provisional statements, cost centres, bank statement reconciliation, audit history, journal attachments, Payroll/INS/GOV posting paths, and draft-only receipt/payment/contra capture.

The worktree also contains untracked migrations `0011` and `0012` and untracked voucher UI/test files. These are present in this working tree but are not part of HEAD and must be treated as pending integration/release changes. `0012` depends on Procurement migration `0003`; the migration chain and deployment state were not verified in a database during this review.

The central unresolved work is no longer the journal/ledger foundation. It is the operational subledger and lifecycle layer: AR, AP and supplier-invoice consumption; complete voucher approval/posting; expenses/petty cash; cash flow and tax reporting; approved accounting mappings and opening balances; and durable BIL/PAY/PRO integrations.

## Repository state and preservation

- Branch: `integration/full-stack-44-modules`
- HEAD: `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`
- Cached tracking divergence: ahead 1 / behind 29. No fetch was performed.
- The index/worktree were already dirty. Modified paths included Finance and Payroll backend, OpenAPI, Finance documentation, IAM navigation, Insurance frontend and Payments/Finance frontend. Untracked paths included `.vite-cache`, Finance migrations `0011`/`0012`, Payroll migration `0002`, numerous Intern 3 reports, and voucher UI/tests.
- All existing files were preserved. Only this report was created. No application code, migration, Git state, or database was changed.

## Feature completion matrix

Status assesses source coverage of the requirement. Runtime evidence and owner acceptance are separate; source presence is not proof of current runtime behavior.

| Feature | Source status | Current source evidence / remaining gap | Runtime and owner acceptance |
|---|---|---|---|
| 1. Dashboard | PARTIAL | Posted journal metrics, recent activity, bank status, period/cost-centre summaries and calendar-month revenue/expense trend exist. Cash/bank, AR/AP and some invoice metrics are explicitly unavailable. | Prior docs record focused tests and a local preview; not rerun here. Not owner-accepted. |
| 2. Chart of Accounts | PARTIAL | Hospital-scoped CRUD, type/normal balance, parent hierarchy, uniqueness, cycle/cross-hospital checks and used-account identity protection exist. No approved production taxonomy/codes/mappings are loaded. | Historical tests documented; present tree not rerun. COA policy pending. |
| 3. Fiscal years and periods | PARTIAL | Create/list/update/close, date bounds, linked/unlinked overlap validation, period/fiscal-year membership and posting checks exist. Concurrent create/update and close/post race behavior lack reported stress verification; fiscal calendar is unapproved. | Historical overlap tests documented; no fresh execution. Fiscal dates/reopen rules pending. |
| 4. General Ledger | PARTIAL | Posted-line account ledger, date/period filters, opening/running/closing movement balances and drilldown exist. Approved opening-balance import/reconciliation is absent. | Historical GL/TB test documented; no fresh execution or opening-balance acceptance. |
| 5. Double-entry journals | COMPLETE (source lifecycle) | Decimal(18,2) headers/lines; balanced validation; active same-hospital account checks; draft/edit/submit/maker-checker/reject/approve/post/reverse; audit and PostgreSQL guards. | Historical isolated PostgreSQL test records cover lifecycle/trigger cases. This review did not rerun them; not release-certified. |
| 6. Receipt vouchers | PARTIAL | Current worktree adds audited, hospital-scoped, idempotent draft create/list/detail/edit with DB draft-only protection. No submit/approve/post, journal or source receipt linkage. | Historical voucher-focused tests documented, but no current run. Migration `0011` is untracked. |
| 7. Payment vouchers | PARTIAL | Draft capture, edit/list/detail and optional supplier/cost-centre links; no payment execution, AP settlement, approval or journal posting. | Historical tests documented; not rerun. Migration `0012` is untracked. |
| 8. Contra vouchers | PARTIAL | Draft capture and same-hospital bank references; no executed transfer or approved accounting classification/posting. | Historical tests documented; not rerun. Migration `0012` is untracked. |
| 9. Accounts Receivable | MISSING | No Finance AR subledger, allocations, advances, credit notes or ageing. Billing/Payments own canonical transactions; a Finance consumer also needs an approved contract. | Not runtime-verified; source contract approval required. |
| 10. Accounts Payable | BLOCKED | No Finance AP subledger or Procurement handoff consumer. | Procurement exposes pending handoff; no approved Finance consumer. |
| 11. Supplier invoices | BLOCKED | Procurement owns supplier invoices and has an AP handoff; Finance does not recognize/consume it into its ledger. | Requires Procurement/Finance contract and approved tax/posting mappings. |
| 12. Expenses | MISSING | No Finance expense workflow/API/model. Finance `Expenses` portal view explicitly says the backend expense API is unavailable. | Not implemented; expense policy/ownership pending. |
| 13. Petty cash | MISSING | No Finance petty-cash workflow/model/API. Bank-account references do not provide petty cash management. | Not implemented; limits, custody and settlement policy pending. |
| 14. Cost centres | COMPLETE (source capability) | Hospital-scoped CRUD, optional department link, journal-line attribution and identity protection after use exist. This does not mean every transaction is attributed. | Historical checks documented; not rerun. Department attribution completeness/owner acceptance pending. |
| 15. Bank reconciliation | PARTIAL | Bank account references, CSV import, idempotent import, match to posted journal lines, reconciliation and configured debit-side mapping exist. No bank feed; direction mapping must be approved/configured per CSV. | Historical PostgreSQL tests documented; no fresh run. Bank conventions/sign-off pending. |
| 16. Department-wise financial reporting | PARTIAL | Posted revenue/expense movement by department/cost centre; unattributed movement is disclosed rather than assigned. Response marks `complete: false`. | Historical test evidence exists; no fresh run. Account classifications and attribution policy pending. |
| 17. Trial Balance | PARTIAL | Posted-line balances, totals, difference, filters and export endpoint/UI exist. Without approved opening balances it is not a complete opening-to-date trial balance. | Historical GL/TB checks documented; no fresh execution or reconciliation acceptance. |
| 18. Profit and Loss | PARTIAL | Posted-line revenue/expense calculation with date/period/year filters. Response explicitly sets `complete: false` and excludes opening balances. | Historical test evidence documented; not rerun. Account taxonomy/mapping approval pending. |
| 19. Balance Sheet | PARTIAL | Posted asset/liability/equity movement and balancing difference are returned, but response sets `opening_balances_complete: false` and `complete: false`. | No full financial reconciliation verified; opening balances/equity policy pending. |
| 20. Cash Flow | MISSING | No cash-flow endpoint, model or Finance UI report found. | Implementation depends on approved operating/investing/financing classifications and opening cash policy. |
| 21. Period closing and adjustments | PARTIAL | Period/year close endpoints block unresolved journals and closed-period posting. No distinct approved adjustment/reopen workflow or complete close-control package is established. | Historical checks exist; concurrency/authorization acceptance not freshly verified. Adjustment/role policy pending. |
| 22. Tax reporting | MISSING | No Finance tax-report endpoint/workflow found. | Implementation depends on approved jurisdiction, rates, basis, mappings and filing owner. |
| 23. Audit history | COMPLETE (source capability) | Finance audit-history route and filters consume the audit event store; sensitive workflows record events. | Historical tests/checks documented; not rerun and no hospital acceptance. |
| 24. Billing integration | BLOCKED | Billing invoice finalization emits realtime invalidation/notification behavior; Finance has no invoice-recognition/AR consumer. Insurance/settlement linkage is not ordinary Billing-to-Finance posting. | Contract and source owner approval required. |
| 25. Payments integration | BLOCKED | Finance has no durable Payment/refund accounting consumer or clearing/allocation workflow. Draft payment vouchers do not consume payment events. | Contract and allocation/refund/reversal policy required. |
| 26. Procurement integration | BLOCKED | Procurement has durable AP handoff data/event but its contract says Finance AP consumer is not registered; no Finance AP posting consumer exists. | Contract, acknowledgement and accounting/tax mapping approval required. |
| 27. Payroll integration | PARTIAL | Finance has a hospital-filtered Payroll batch post endpoint; it validates balance, period, mappings and idempotent source reference before posting. Current worktree includes Payroll migration `0002` to group batches by hospital; legacy ambiguous batches remain unresolved. | Historical tests are documented but no current integration run. Migration `0002` is untracked/unapplied and requires release/history review. |

### Weighted source-level assessment

For a reproducible estimate, the 27 listed requirements each receive weight **1**. Scoring is based on source coverage only: `COMPLETE = 1`, `PARTIAL = 0.5`, `MISSING/BLOCKED/UNVERIFIED = 0`. This produces:

- COMPLETE: 3 × 1 = 3
- PARTIAL: 14 × 0.5 = 7
- BLOCKED: 5 × 0 = 0
- MISSING: 5 × 0 = 0
- **Source-level weighted completion: 10 / 27 = 37.0%**

This score intentionally treats policy- or contract-blocked scope as not complete and does not award points for UI screens, model files or route count alone. It is not a runtime pass percentage or an owner-acceptance score. Runtime/owner acceptance remains unverified for this review; existing reports contain historical scoped runs but no tests were executed now.

The prior **56%** estimate cannot be reconstructed from the repository: no denominator, requirement weights, status-to-score mapping or evidence table for that exact estimate was found. Therefore 56% is **unverified**. “Finance is partial” remains a sound qualitative conclusion, but 56% is not a reproducible metric. The 37.0% result is the explicit current method above and should not be presented as a direct recalculation of 56%.

## What changed since the earlier gap list

Source now includes more than the early “foundation missing” summary implied:

- Double-entry journal lifecycle, posting/reversal and database protections are present.
- General Ledger, Trial Balance/export, provisional P&L and Balance Sheet are present.
- Cost-centre management and department-attributed movement reporting are present.
- Bank CSV import, matching, reconciliation and configured direction validation are present.
- Journal attachment quarantine/scanning hooks and audit history are present.
- Receipt, Payment and Contra **draft capture only** exist in current worktree changes.
- Payroll has a Finance batch consumer, and Insurance/Government settlement outbox consumers also exist in source.
- Dashboard now has monthly posted revenue/expense trends; this does not supply unavailable AR/AP/cash metrics.

Still absent or incomplete are the full voucher lifecycles, AR/AP, supplier invoice recognition, expense/petty cash, cash flow, tax reporting, approved opening balances, complete statements, bank-specific conventions, approved mapping/configuration and BIL/PAY/PRO accounting consumers. The latest source and documentation also expose release concerns not captured by a simple percentage: Finance `0011`/`0012` and Payroll `0002` are untracked; `0012` depends on Procurement `0003`; and migration deployment history was not inspected.

## Existing implementation map

| Area | Files / source map |
|---|---|
| Data model and lifecycle | `backend/apps/finance/models.py`: FinanceAccount, FinancePostingMapping, FinanceCostCentre, FinanceBankAccount, statement models, FiscalYear, FinancialPeriod, JournalEntry/Line, attachments and draft voucher models. |
| Business services | `backend/apps/finance/services.py`: journal creation/submit/approve/reject/post/reversal; payroll batch posting; settlement outbox consumption; period/year close; bank import/match/reconcile; voucher drafts. |
| HTTP/API and authorization | `backend/apps/finance/views.py`, `urls.py`, `serializers.py`; Finance scoped base permission and hospital filtering are used by views/services. |
| Database history | `backend/apps/finance/migrations/0001_initial.py`–`0010_secure_journal_attachments.py` are in the branch; `0011_receipt_voucher_drafts.py` and `0012_payment_contra_voucher_drafts.py` are untracked. `0012` depends on Procurement `0003`. Payroll `0002_payroll_accounting_batch_hospital.py` is also untracked. No migration was applied in this reassessment. |
| Finance frontend | There is no `frontend/src/features/finance/` directory. Finance accounting UI is under `frontend/src/features/payments/`: `FinanceAccountingWorkspace.tsx`, `FinanceJournalPanel.tsx`, `FinanceWorkspace.tsx`, and draft voucher workspaces/tests. `WorkspaceView.tsx` embeds the Finance accounting panel under the Finance portal’s Accounting tab. Expenses remain explicitly unavailable. |
| Tests | `backend/apps/finance/tests.py`; UI tests under `frontend/src/features/payments/Finance*Workspace.test.tsx` and voucher draft test files. |
| Contract and evidence | `contracts/openapi/nextcare-v1.yaml`; `docs/finance/FIN_*`; `docs/intern-3/FIN_COMPLETION_AUDIT.md`, `FIN_COMPLETION_REPORT.md`, and related integration reports. The current OpenAPI worktree includes voucher paths, but schema generation was not run here. |

Finance view tenant context uses `FinanceScopedView` with `IsAuthenticated` and `PortalPermission`, then `request_hospital_id()` (`backend/apps/finance/views.py:98–104`). That helper comes from `backend/apps/billing/access.py`: a grant department resolves its department hospital; a department-free grant resolves only if exactly one active hospital exists, otherwise it returns `HOSPITAL_SCOPE_UNRESOLVED` (403). This is source-level scoping evidence, not a substitute for a current runtime cross-hospital API test.

## Runtime evidence, limitations and owner acceptance

This reassessment executed **no tests**, Django checks, OpenAPI generation or database operations. Historical reports document different scopes/counts (including focused Finance, voucher-focused, nine-module and frontend runs), so their numbers must not be combined or treated as a fresh result for the current uncommitted tree. `FIN_COMPLETION_AUDIT.md` itself says its audit did not execute runtime checks; the test reports separately record prior runs and limitations. Current migration application state is unknown. No feature is declared hospital-accepted from source inspection.

Accounting policy items still pending in `docs/finance/FIN_POLICY_DEPENDENCIES.md` include fiscal-year boundaries, COA taxonomy/codes/mappings, opening balances/effective date, bank CSV debit/credit convention per bank, tax jurisdiction/rates/basis/account mappings, Finance preparer/approver/poster roles and cash-flow classifications. Voucher numbering, approval/posting rules, evidence retention and eligible payment/contra classifications also remain pending.

## Cross-module dependencies

- **Billing:** canonical invoice finalization exists, but current notifications are not a durable accounting event; Finance has no AR-recognition consumer.
- **Payments:** canonical payment/refund lifecycle exists, but Finance has no durable accounting consumer, invoice allocation or refund reversal contract.
- **Procurement:** `AccountsPayableHandoff`/event exists in Procurement; its contract explicitly leaves Finance AP consumption pending. Finance `0012` also depends on Procurement `0003` for supplier linkage.
- **Payroll:** Finance consumes a `PayrollAccountingBatch` and posts a balanced mapped journal; worktree migration `0002` adds hospital attribution. Null/ambiguous legacy batches remain unresolved; the migration and integration were not verified during this task.
- **Insurance/Government:** source includes settlement outbox producers and Finance consumer/mapping code, but this is distinct from ordinary Billing/Payments accounting and remains policy/mapping-dependent.
- **Reporting:** Finance statements derive from posted journal lines; external Reports integration must not substitute non-ledger aggregates for reconciled financial statements.

## Recommended first development task — exactly one

**Close the PostgreSQL concurrency-verification gap for accounting-period overlap create/update and verify the Finance UI displays the server rejection.**

This is useful financial-integrity work, reuses the existing hospital-row locking and overlap validation, changes no accounting classification or fiscal calendar policy, and remains Finance-owned. Existing source tests already cover linked/unlinked legacy overlap in single requests (`backend/apps/finance/tests.py` around `test_period_creation_overlap_includes_legacy_unlinked_periods` and `test_period_update_overlap_includes_legacy_unlinked_periods`); the documented gap is concurrent create/update behavior. The UI already submits period create/update via Finance APIs and has a common error path.

Likely files:

- `backend/apps/finance/tests.py` — add PostgreSQL-only concurrent API/service regressions for overlapping create/create and edit/create races, and preserve adjacent non-overlap acceptance.
- `frontend/src/features/payments/FinanceAccountingWorkspace.test.tsx` — assert an overlap response is shown as an error and no success state is shown.
- `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` — only if the focused UI test confirms the existing error path hides or misreports the server rejection.
- `docs/finance/FIN_TEST_EXECUTION_REPORT.md` or a focused follow-up report — record exact command, isolated DB identity and result after authorized testing.

Acceptance criteria for that one task:

1. Tests use synthetic data in an explicitly approved disposable loopback PostgreSQL test database; no shared DB.
2. Concurrent requests cannot commit overlapping periods for one hospital; at most one overlapping proposal succeeds and the loser gets the documented validation response.
3. Concurrent update/create cannot introduce overlap; existing valid adjacent periods remain accepted.
4. The real API permission and hospital scope path is used; tests do not mock overlap validation or permission checks.
5. UI shows a server overlap rejection, does not display success, and leaves the existing period values unchanged.
6. No fiscal dates, adjustment rules, or reopening policy are introduced.

## Exact files inspected

- `backend/apps/finance/models.py`
- `backend/apps/finance/serializers.py`
- `backend/apps/finance/services.py`
- `backend/apps/finance/views.py`
- `backend/apps/finance/urls.py`
- `backend/apps/finance/attachment_services.py`
- `backend/apps/finance/tests.py` (test names/source only; not run)
- `backend/apps/finance/migrations/0001_initial.py` through `0012_payment_contra_voucher_drafts.py` (files inspected; `0011`/`0012` are untracked)
- `frontend/src/features/payments/FinanceAccountingWorkspace.tsx`
- `frontend/src/features/payments/FinanceAccountingWorkspace.test.tsx`
- `frontend/src/features/payments/FinanceWorkspace.tsx`
- `frontend/src/features/payments/FinanceWorkspace.test.tsx`
- `frontend/src/features/payments/FinanceJournalPanel.tsx`
- `frontend/src/features/payments/FinanceReceiptVoucherDraftWorkspace.tsx` and test
- `frontend/src/features/payments/FinancePaymentVoucherDraftWorkspace.tsx` and test
- `frontend/src/features/payments/FinanceContraVoucherDraftWorkspace.tsx` and test
- `frontend/src/features/iam/WorkspaceView.tsx`
- `frontend/src/features/modules/ModuleDashboards.tsx`
- `contracts/openapi/nextcare-v1.yaml`
- `backend/apps/billing/access.py`
- `backend/apps/billing/services.py`
- `backend/apps/payments/services.py`
- `backend/apps/procurement/contracts.py`
- `backend/apps/procurement/services.py`
- `backend/apps/payroll/services.py`
- `backend/apps/payroll/models.py`
- `backend/apps/payroll/migrations/0002_payroll_accounting_batch_hospital.py`
- `docs/finance/FIN_ACCEPTANCE_CHECKLIST.md`
- `docs/finance/FIN_API_DOCUMENTATION.md`
- `docs/finance/FIN_API_VERIFICATION_REPORT.md`
- `docs/finance/FIN_DATABASE_VERIFICATION.md`
- `docs/finance/FIN_IMPLEMENTATION_PROGRESS_TRACKER.md`
- `docs/finance/FIN_INTEGRATION_CONTRACTS.md`
- `docs/finance/FIN_INTEGRATION_VERIFICATION.md`
- `docs/finance/FIN_POLICY_DEPENDENCIES.md`
- `docs/finance/FIN_REMAINING_GAPS.md`
- `docs/finance/FIN_REQUIREMENT_TRACEABILITY.md`
- `docs/finance/FIN_SECURITY_REVIEW.md`
- `docs/finance/FIN_TEST_EXECUTION_REPORT.md`
- `docs/intern-3/FIN_COMPLETION_AUDIT.md`
- `docs/intern-3/FIN_COMPLETION_REPORT.md`
- `docs/intern-3/FIN_CODE_LEVEL_INSPECTION_REPORT.md`

