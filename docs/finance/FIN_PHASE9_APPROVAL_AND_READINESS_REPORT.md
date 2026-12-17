# FIN Phase 9 — Approval and Implementation Readiness

**Date:** 2026-12-17
**Verdict: PARTIALLY PASSED — approval and specification packages are prepared; key owner decisions and isolated PostgreSQL execution remain outstanding.**

PASSED in this phase would not mean Finance acceptance. No accounting workflow, permission, API, schema, migration or database record was changed.

## 1. Repository, branch and working-tree preservation

- `origin` fetch/push is `https://github.com/ishthiyaqbaig/lakshmi_kishore_hospitality`.
- Branch `feature/finance-hrms-integration`; HEAD `44ef87b1d395bd7c27d5eecf8bf9c67128c88187` (`44ef87b Repair nursing demo department grants`). This matches Phase 8.
- Initial working tree remains dirty with the same existing modified Finance source files, docs and workspace files, and untracked `.vite-cache/`, Finance management command, migrations `0004`–`0009`, Finance docs/demo docs and Finance frontend files. No staged changes were found. Initial `git diff --check` passed.
- No reset, clean, stash, branch switch, pull, merge, rebase, commit, push or remote-tip operation occurred. No DB connection, migration, dependency installation or shared-module edit occurred. Vitest may update its existing `.vite-cache`; frontend build output `frontend/dist/` is ignored and was refreshed in Phase 8, not by this phase.

## 2. Approval and workflow documents

Created the following under `docs/finance/`:

1. [FIN_COST_CENTRE_APPROVAL_REQUEST.md](FIN_COST_CENTRE_APPROVAL_REQUEST.md) — 11 explicit decisions with recommended option, alternative, impact and decision owner.
2. [FIN_EXPENSE_WORKFLOW_SPECIFICATION.md](FIN_EXPENSE_WORKFLOW_SPECIFICATION.md) — separated capture, submission, approval, payment, journal posting, reversal and history; no thresholds, tax rules or mappings invented.
3. [FIN_PETTY_CASH_WORKFLOW_SPECIFICATION.md](FIN_PETTY_CASH_WORKFLOW_SPECIFICATION.md) — fund/custodian, issue, claim, replenishment, physical count, reconciliation, audit and posting; no actual petty-cash account/balance assumed.
4. [FIN_BANK_RECONCILIATION_SPECIFICATION.md](FIN_BANK_RECONCILIATION_SPECIFICATION.md) — account master boundary, secure statement intake, stable line identity, matching, duplicate/unmatched flow, proposed adjustments, review and ledger tie-out; no bank or provider contacted.
5. [FIN_INTEGRATION_CONTRACT_REGISTER.md](FIN_INTEGRATION_CONTRACT_REGISTER.md) — producer/consumer and all requested contract fields for Billing, Payments, Procurement/Goods Receipt, Payroll and Inventory. Approved vs unknown behavior is explicitly separated.
6. [FIN_POSTGRES_TEST_ENVIRONMENT_REQUEST.md](FIN_POSTGRES_TEST_ENVIRONMENT_REQUEST.md) — Python/DB requirements, target identity, permissions, test command, ephemeral lifecycle and expected evidence.
7. This report with the Finance backend test matrix, exception evidence request and ranked backlog.

Updated `FIN_IMPLEMENTATION_ACCEPTANCE_REPORT.md` with the Phase 9 status and corrected the Phase 8 report's Department `is_active` statement after inspecting the inherited model field.

The official revised Intern allocation and BRD/FRD/SRS are referenced in project prose but are not actual files in the inspected `docs/` or `contracts/` tree. No official requirement IDs were created; existing local IDs remain local.

The Department master is hospital-scoped and separately permissioned/audited. It inherits `is_active` from `DecoupledAuditableModel`, and its list API supports `active_only`. Its use for Finance attribution and historical/inactive reference semantics remain unapproved. The Phase 8 report's earlier statement that Department had no active flag is corrected in that report and in the new cost-centre approval request.

## 3. Current integrations and owner decisions

- **Billing → Finance:** no approved Finance posting consumer/event/mapping contract. Billing’s `billing.charge_requested.v1` belongs to a Billing→Payments flow and is not a FIN contract. Billing and Finance owners must define invoice lifecycle, source IDs, tax/discount semantics, mapping, correction/reversal and idempotency.
- **Payments/refunds → Finance:** no approved Finance posting consumer. Payments owns payment/refund lifecycle. Payments and Finance must define settled/completed states, amount/tender semantics, refund reversals, source identity, retry and mapping.
- **Procurement/Goods Receipt → AP:** source contract publishes `AccountsPayableHandoff` and `procurement.ap_invoice_ready.v1` with handoff/supplier/PO/invoice identities and INR gross, returns and net payable. Procurement code explicitly says there is no approved Finance GL consumer and fails closed with 424 unless an active `SystemConfiguration` approval is present. Keep the consumer disabled pending Finance/Procurement/IAM/API approval, three-way matching and callback/idempotency tests.
- **Payroll → Finance:** existing consumer is `/api/v1/finance/payroll-batches/{batch_id}/post/`, using `PayrollAccountingBatch`; requires `READY_FOR_POSTING`, balanced totals, active `FR-PRL` mappings and one unambiguous hospital/open period. Replay checks `FR-PRL` + `batch_reference`. Batch has no explicit currency or event/outbox version; Payroll/Finance must approve currency, schema version, source corrections and HR/ATT snapshot ownership. HR and ATT feed Payroll; no direct FIN posting contract was found for them.
- **Inventory → Finance:** Inventory outbox contains operational events such as low-stock alerts, but no approved valuation/Finance posting consumer. Inventory and Finance owners must approve source movements, valuation basis, account mapping, returns/write-offs, idempotency and reversal before implementation.
- No external gateway integration was activated. No other module tables were written.

Details including timestamp, currency, idempotency, failure, audit/correlation, permission and acceptance-test status are in the register. Unknown means not contracted; it does not authorize assumed defaults.

## 4. Finance backend test matrix

Source inventory: `backend/apps/finance/tests.py`; pytest uses `backend/pytest.ini`, `config.settings.test`; Phase 8 collected 37 tests. Test code is evidence of intended coverage, not executed behavior.

| Area | Existing named source coverage | Gap / status |
|---|---|---|
| Chart of Accounts create/list | Account objects in fixtures and workflows; no dedicated positive account CRUD test identified | **Missing** dedicated create/list/update/permission validation and persistence assertions. |
| Account hierarchy | `FinanceAccount.parent` model field | **Missing** hierarchy/cycle/cross-hospital/non-postable-parent tests. |
| Fiscal period create/overlap | Fixture creates period; model validates end ≥ start | **Missing** period create boundaries and overlapping-period prevention tests. |
| Period close / adjustment approval | `test_closed_period_rejects_journal_posting_and_preserves_draft` | Closed posting guard exists; close workflow and adjustment-approval/separation tests **missing**. |
| Journal balancing/posting | `test_journal_posting_balances_audits_and_preserves_posted_entry`; `test_journal_cannot_post_unbalanced_or_outside_hospital` | Present in test source; execution **blocked**. |
| Journal immutability | Posting test; service/model and migration guards | Model/DB-level posted history and database trigger behavior require PostgreSQL execution. |
| Audit atomicity | `test_journal_create_rolls_back_when_audit_fails`; `test_journal_post_rolls_back_when_audit_fails` | Present in source; execution **blocked**. |
| General Ledger / reports | `test_finance_reports_use_posted_lines_and_validate_date_filters`; `test_general_ledger_rejects_period_outside_hospital_scope` | Includes date/scope/report scenarios; runtime **blocked**. |
| Trial Balance | `test_finance_reports_use_posted_lines_and_validate_date_filters` exercises related reports | No separately named TB permission/pagination/boundary test identified; runtime **blocked**. |
| Voucher creation/posting | `test_receipt_payment_and_contra_voucher_foundation_posts_single_journal` | All three types in source; runtime **blocked**. |
| Voucher reversal | `test_voucher_journal_reversal_requires_audited_reversal_of_every_allocation_first` | Allocation reversal guard/source audit covered; runtime **blocked**. |
| AR/AP invoice workflows | `test_ar_posting_allocation_and_reversal_preserve_journal_and_balances`; `test_ap_posting_and_payment_allocation_preserve_accounting_and_balances` | Maker-checker, posting, immutability source exists; runtime **blocked**. |
| Allocation and duplicate requests | `test_allocation_idempotency_key_reuse_with_different_payload_is_rejected`; `test_allocation_cannot_exceed_invoice_outstanding_across_vouchers`; `test_voucher_cannot_be_allocated_across_parties_by_api_or_demo_seed` | Key mismatch, amount cap and party checks present; runtime **blocked**. |
| Concurrent allocation | `test_concurrent_allocations_cannot_overdraw_posted_receipt` | PostgreSQL locking behavior **not executed**. |
| Concurrent journal reversal | No test found | **Missing**, add test for concurrent duplicate reversal and single linked reversal. |
| AP invoice journal reversal | `test_invoice_posting_journal_cannot_be_reversed_without_credit_workflow` is a general invoice-journal guard | **Missing** AP-specific assertion that its linked journal remains immutable/blocked and no partial change occurs. |
| Hospital isolation | `test_general_ledger_rejects_period_outside_hospital_scope`; `test_subledger_hospital_isolation_for_lists_details_statements_and_allocation_ids` | Source coverage exists; runtime **blocked**. |
| Permissions | `test_finance_api_rejects_unauthenticated_access`; `test_subledger_route_permissions_are_granular_and_enforced_by_backend`; AP maker-checker tests | Add per-action denial tests for accounts/period/journal/voucher/report and payroll route as needed; runtime **blocked**. |
| Settlement/payroll integration | `test_payroll_batch_requires_explicit_account_mapping_and_is_idempotent`; `test_payroll_batch_uses_hospital_configured_mapping_and_replay_is_single_post`; `test_settlement_outbox_uses_explicit_mapping_and_replay_posts_once` | Source-level contract tests exist; runtime/integration environment **blocked**. |

Do not weaken existing tests. Missing tests are not proof of a defect. Current execution status remains **37 collected / 0 executed / 0 passed / 0 failed / 37 blocked** because no authorized isolated PostgreSQL environment is available. No Finance DB suite was started.

## 5. Historical AR/AP exception investigation request

Retain AR INR 75,000 (`DEMO-JE-0002`, `DEMO-JE-0003`) and AP INR 20,000 (`DEMO-JE-0005`, including the reported debit-account/mapping mismatch) only as **historical unverified exceptions** from `FIN_AR_AP_TEST_REPORT.md`. They were not read from the current database in Phase 9.

Before disposition, Finance controller/owner should authorize a read-only, hospital-scoped evidence extract from the approved isolated demo DB containing: journal UUID/reference/status, original/reversal links, posting actor/time, entry date/period, every control/non-control account line and debit/credit; source transaction identity and matching source row or evidence of absence; effective posting mappings and seed version; all related subledger invoices/vouchers/allocations with reversal status; and recalculated GL/subledger/advance/voucher totals as-of the same cutoff. Retain query provenance, DB identity and extract time. No correction is authorized by producing this evidence. Finance owner must separately approve any later treatment; never edit posted journals, invent invoices/opening balances or book a balancing entry.

## 6. Phase 8 frontend failures retained

No App or Administration module was modified. Repeat the exact evidence from Phase 8: two `src/app/App.test.tsx` parameterized login cases expect a `/Next Care/i` link while `PortalLogin.tsx` renders `NextCare` as a `<div>` and provides a separate “Back to” link; App/IAM owner decides intended behavior. `src/features/administration/AdministrationWorkspace.test.tsx` expects exact `DEPARTMENTS` although UI DOM text is `Departments` styled uppercase; Administration owner decides assertion vs copy. Its `renders IAM roles and permissions inside Accounts tab` test expects `master_data`, but Accounts view renders role and account activity tables, not the permission catalog; Administration/IAM owners determine whether UI capability or test expectation is intended. Phase 9 did not rerun the full suite; the latest full run remains Phase 8's 162 passed / 4 failed, 38 files / 166 tests.

## 7. Ranked implementation backlog

| Rank | Feature | Readiness class | Gate / rationale |
|---:|---|---|---|
| 1 | Cost-centre master / Department association | **Ready after Finance and Administration owner approval** | Decide entity separation, cardinality, historical behavior, requiredness, revenue/expense rules and report tie-out; IAM/API approve contract. Candidate only; no implementation selected yet. |
| 2 | Expense management | **Ready after Finance approval** | Approve category/source evidence, accrual/cash basis, payment/posting separation, mappings, state/approval and correction rules; secure evidence service contract also required. |
| 3 | Petty cash | **Ready after Finance approval** | Approve fund ownership, custodian, issue, replenishment, count/variance and account treatment; IAM controls. |
| 4 | Bank reconciliation | **Ready after Finance and bank/source owner approval** | Approve bank master, statement source, duplicate/matching rules, charges/adjustments and review roles. No bank connection. |
| 5 | Cash flow reporting | **Ready after Finance approval** | Approve classifications, direct/indirect method, cash accounts and opening/closing tie-out. Depends on bank/cash classification. |
| 6 | Tax reporting | **Blocked by missing requirements** | Requires approved tax/legal jurisdiction, calculation, rounding, effective dating, exemptions and statutory outputs before schema or reporting. |
| Cross-cutting | PostgreSQL test execution | **Blocked by environment** | Separate Python 3.11 environment plus DBA-provisioned isolated disposable PostgreSQL cluster/role and explicit temporary test DB lifecycle approval. |

No feature meets “ready for implementation” now. Recommended next candidate is Department-linked cost-centre attribution **only after** decisions in the approval request are recorded. Do not select multiple features automatically.

## 8. Owner approvals required

- Finance owner/controller: cost centre and department semantics, transaction attribution, expense/petty-cash/bank/cash-flow/tax policy, historical AR/AP disposition, reporting reconciliation and approval separation.
- Administration/master-data owner: whether Finance may consume Department references, Department lifecycle/effective-date behavior and ownership boundary.
- IAM owner: least-privilege permission codes/role bindings, hospital scope, maker-checker and cross-workspace access.
- API/platform owner: versioned schemas, idempotency, timestamps/timezone, correlation, retry/dead-letter and OpenAPI change control.
- Billing, Payments, Procurement, Payroll/HR/ATT and Inventory owners: their respective source state/data/amount contracts and test fixtures. Procurement `SystemConfiguration` contract gate stays closed pending sign-off.
- Secure document service owner: protected document reference, scanning, access, retention and deletion contract before evidence upload.
- DBA/environment owner: test-only cluster, role isolation, extension availability, test DB creation/drop authorization, and Python 3.11 setup.

## 9. Phase 10 recommendation

Obtain signed decisions for cost-centre ownership/attribution and source/API/IAM contracts; obtain DBA-provisioned disposable PostgreSQL and approved Python 3.11; then execute the existing backend suite and migration/history checks. Only after those are complete should the team implement one approved Finance slice. Keep historical journal corrections and external consumers gated. This recommendation is not Phase 10 authorization and does not declare FIN accepted.

## 10. Phase 9 validation

- Focused Finance Vitest: **14 passed** across the three Finance panel/workspace test files. JSDOM emitted its known unsupported-navigation diagnostic; the test process exited successfully.
- Selected Finance Prettier: **passed** for `FinanceWorkspace.tsx`, `FinanceWorkspace.test.tsx`, and `FinanceJournalPanel.test.tsx`.
- ESLint on `frontend/src/features/payments`: **passed**.
- TypeScript `npx tsc -b --pretty false`: **passed**.
- Finance Ruff: **passed**; Finance `compileall`: **passed**; Django system check: **passed**, no issues.
- Finance pytest execution: **not run**. Prior collection remains 37; without authorized isolated PostgreSQL, execution is blocked. No database query, test DB create/drop, migration application or migration drift/history check was performed.
- Full frontend suite: **not rerun** in Phase 9; latest evidence remains Phase 8's 162 passed / 4 failed.
- `git diff --check`: **passed**. No browser testing was requested or performed.
