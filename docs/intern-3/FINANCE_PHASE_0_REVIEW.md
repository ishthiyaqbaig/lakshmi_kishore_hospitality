# Finance Module — Phase 0 Existing Implementation and Migration Review

**Review date:** 2026-12-21  
**Repository:** `D:\lakshmi_kishore_hospitality`  
**Branch / HEAD:** `integration/full-stack-44-modules` / `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`  
**Review type:** Static, read-only source and documentation review. No test, migration, database, or runtime commands were run.

## 1. Executive Summary

Finance has a substantial source implementation for hospital-scoped journals, approval/posting, General Ledger, report calculations, bank statement reconciliation, cost centres, audit history, attachments, and voucher **draft capture**. Its present state is not a complete operational accounting module. In particular, receipt/payment/contra vouchers stop at draft, Finance has no AR or AP subledger, no supplier-invoice consumer, no expense or petty-cash workflow, and no Cash Flow or tax report. Several reports are intentionally provisional because opening balances and approved account classifications are absent.

This review classifies 26 areas: **5 COMPLETE, 14 PARTIAL, 2 MISSING, 5 BLOCKED**. “Complete” means the source implements the named slice; it does not claim release readiness, policy approval, runtime verification in this review, or end-to-end reconciliation. Earlier local reports document historical focused tests, but this review did not execute them.

Migrations `0011_receipt_voucher_drafts.py`, `0012_payment_contra_voucher_drafts.py`, and Payroll `0002_payroll_accounting_batch_hospital.py` are present but untracked in this worktree. Finance `0012` depends on Procurement `0003`. Dependencies are visible in source; whether any of these migrations have been applied in any environment is **unknown**. No database was contacted.

**Phase 0 conclusion: READY FOR PHASE 1 WITH BLOCKERS.** Finance-owned, policy-independent work can be planned and implemented in a later approved phase, but operational posting/reporting integrations and production migration release must wait on accounting policy, owner contracts, and release-history evidence.

## 2. Git and Worktree Status

At inspection:

- Branch: `integration/full-stack-44-modules`
- HEAD: `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`
- Cached upstream: `origin/integration/full-stack-44-modules`; status reported ahead 1 / behind 29. No fetch was done, so this is cached tracking information.
- The index was clean; all listed tracked changes were unstaged. The worktree already contained many developer changes. They were preserved.
- The requested report did not exist before this task. This report is the only file created by this task.

### Existing modified tracked files

```text
backend/apps/finance/models.py
backend/apps/finance/serializers.py
backend/apps/finance/services.py
backend/apps/finance/tests.py
backend/apps/finance/urls.py
backend/apps/finance/views.py
backend/apps/payroll/models.py
backend/apps/payroll/serializers.py
backend/apps/payroll/services.py
backend/apps/payroll/tests.py
backend/apps/payroll/views.py
contracts/openapi/nextcare-v1.yaml
docs/finance/FIN_API_DOCUMENTATION.md
docs/finance/FIN_API_VERIFICATION_REPORT.md
docs/finance/FIN_DATABASE_VERIFICATION.md
docs/finance/FIN_IMPLEMENTATION_PROGRESS_TRACKER.md
docs/finance/FIN_INTEGRATION_CONTRACTS.md
docs/finance/FIN_INTEGRATION_VERIFICATION.md
docs/finance/FIN_POLICY_DEPENDENCIES.md
docs/finance/FIN_REMAINING_GAPS.md
docs/finance/FIN_REQUIREMENT_TRACEABILITY.md
docs/finance/FIN_SECURITY_REVIEW.md
docs/finance/FIN_TEST_EXECUTION_REPORT.md
docs/intern-3/FIN_COMPLETION_REPORT.md
frontend/src/features/iam/portals.ts
frontend/src/features/insurance/InsuranceWorkspace.test.tsx
frontend/src/features/insurance/InsuranceWorkspace.tsx
frontend/src/features/insurance/api.ts
frontend/src/features/insurance/types.ts
frontend/src/features/payments/FinanceAccountingWorkspace.test.tsx
frontend/src/features/payments/FinanceAccountingWorkspace.tsx
frontend/src/features/payroll/types.ts
```

### Existing untracked files/directories

```text
.vite-cache/
backend/apps/finance/migrations/0011_receipt_voucher_drafts.py
backend/apps/finance/migrations/0012_payment_contra_voucher_drafts.py
backend/apps/payroll/migrations/0002_payroll_accounting_batch_hospital.py
docs/intern-3/FINANCE_CURRENT_STATE_REASSESSMENT.md
docs/intern-3/FIN_CODE_LEVEL_INSPECTION_REPORT.md
docs/intern-3/FIN_COMPLETION_AUDIT.md
docs/intern-3/FIN_CROSS_MODULE_ACCOUNTING_CONTRACT_PROPOSAL.md
docs/intern-3/FIN_CROSS_MODULE_ACCOUNTING_OWNER_REVIEW_PACK.md
docs/intern-3/FIN_INS_COMPLETION_REPORT.md
docs/intern-3/FIN_PRE_MERGE_REMEDIATION.md
docs/intern-3/FIN_PRE_PUSH_VALIDATION_REPORT.md
docs/intern-3/FIN_REQUIREMENT_COMPLETION_MATRIX.md
docs/intern-3/INSURANCE_HOSPITAL_CONTEXT_OWNER_DECISION.md
docs/intern-3/INSURANCE_IDEMPOTENCY_FIX_REPORT.md
docs/intern-3/INS_FRONTEND_BACKEND_CONTRACT_REVIEW.md
docs/intern-3/INTERN_3_COMPLETE_BASELINE_AUDIT.md
docs/intern-3/INTERN_3_COMPLETE_VERIFICATION_REPORT.md
docs/intern-3/INTERN_3_MASTER_BASELINE.md
docs/intern-3/INTERN_3_PROGRESS_TRACKER.md
docs/intern-3/INTERN_3_REQUIREMENT_COMPLETION_MATRIX.md
frontend/src/features/insurance/InsuranceSetupWorkspace.test.tsx
frontend/src/features/insurance/InsuranceSetupWorkspace.tsx
frontend/src/features/insurance/api.test.ts
frontend/src/features/payments/FinanceContraVoucherDraftWorkspace.test.tsx
frontend/src/features/payments/FinanceContraVoucherDraftWorkspace.tsx
frontend/src/features/payments/FinancePaymentVoucherDraftWorkspace.test.tsx
frontend/src/features/payments/FinancePaymentVoucherDraftWorkspace.tsx
frontend/src/features/payments/FinanceReceiptVoucherDraftWorkspace.test.tsx
frontend/src/features/payments/FinanceReceiptVoucherDraftWorkspace.tsx
```

Potential overlap: Finance/Payroll backend models, services, tests and migrations; Finance UI housed in `features/payments`; shared OpenAPI and IAM portal navigation; and Insurance/Payments integration surfaces. Do not replace or reconcile these files wholesale without examining the local diff and coordinating ownership.

## 3. Finance Backend Architecture

### Main code map

- Models and constraints: `backend/apps/finance/models.py` (FinanceAccount, FiscalYear, FinancialPeriod, JournalEntry/Line, FinanceCostCentre, bank accounts/statements, posting mappings, attachments, and voucher draft models).
- API validation: `backend/apps/finance/serializers.py`.
- Transactional operations: `backend/apps/finance/services.py` (journal lifecycle, Payroll and settlement posting, close operations, bank reconciliation and draft voucher services).
- HTTP endpoints and query scoping: `backend/apps/finance/views.py` and `backend/apps/finance/urls.py`.
- Attachment handling: `backend/apps/finance/attachment_services.py` and `backend/apps/finance/tasks.py`.
- Tests: `backend/apps/finance/tests.py`.
- Frontend API/types/workspaces: `frontend/src/features/payments/api.ts`, `FinanceAccountingWorkspace.tsx`, `FinanceWorkspace.tsx`, and the `Finance*VoucherDraftWorkspace.tsx` files.

The frontend Finance screens are under `frontend/src/features/payments/`, not a `features/finance/` directory. `FinanceAccountingWorkspace` uses API requests and permission-filtered sections, and has loading/error/empty handling in source. `FinanceWorkspace` explicitly renders “Expenses API unavailable” for its Expenses tab (around line 815). These are source observations, not browser verification.

### Feature matrix

Status is based on the full named requirement, not the presence of a screen or model. A source-complete slice can still be operationally unaccepted.

| # | Feature | Status | Evidence and remaining gap |
|---:|---|---|---|
| 1 | Dashboard | PARTIAL | `views.py:224` derives journal/report and bank metrics; `FinanceAccountingWorkspace.tsx` renders them and monthly movements. Missing values remain unavailable where there is no opening balance, AR/AP or source integration. Not a complete authoritative hospital-finance dashboard. |
| 2 | Chart of Accounts | PARTIAL | `models.py:76` and account serializers/views implement hospital-scoped account records, uniqueness, hierarchy checks and used-account protections. Production taxonomy and mappings are not approved/populated. |
| 3 | Fiscal years and accounting periods | PARTIAL | Models and list/detail/close views support dates, statuses, fiscal-year linkage, overlap checks including legacy unlinked periods and period validation. Fiscal calendar, adjustment/reopen rules and concurrency stress verification remain unresolved. |
| 4 | General Ledger | PARTIAL | `views.py:2103` calculates posted-line movement, opening/running/closing balances and filters. Approved opening-balance import/reconciliation is absent, so balances are not complete from the hospital’s actual starting position. |
| 5 | Journal entries and double-entry | COMPLETE (source lifecycle) | `services.py:254` and model/serializer validation implement journal/line creation and balanced decimal movement checks. This is only the journal foundation; source/runtime acceptance is separate. |
| 6 | Journal approval and posting | COMPLETE (source lifecycle) | `services.py:514,553,577,652` implements submit, approve, reject and post; API views have explicit permission actions; maker-checker checks exist. Production role matrix and current runtime verification remain outstanding. |
| 7 | Journal reversal | COMPLETE (source lifecycle) | `services.py:604` creates a linked reversal path with reason/date/period handling. Accounting treatment/authorization acceptance and current runtime verification are not asserted here. |
| 8 | Receipt vouchers | PARTIAL | `services.py:310,331`, receipt API views and draft workspace support audited/idempotent draft create/list/detail/edit. No submit, approval, posting, journal linkage, or Billing/Payments receipt reconciliation. Migration `0011` is untracked. |
| 9 | Payment vouchers | PARTIAL | Draft-only API/service and workspace exist (`services.py:406,450`; corresponding view classes). No execution, approval, AP settlement or journal posting. Migration `0012` is untracked. |
| 10 | Contra vouchers | PARTIAL | Draft-only API/service and workspace exist (`services.py:414,458`). Registered bank references do not constitute an executed transfer or approved accounting mapping. Migration `0012` is untracked. |
| 11 | Accounts Receivable | BLOCKED | No Finance AR subledger/allocations/ageing. Billing and Payments own source transactions; recognition and allocation contract/policy must be approved. |
| 12 | Accounts Payable | BLOCKED | No Finance AP subledger consumer. Procurement exposes an AP handoff, but no established Finance consumer/verified acknowledgement flow is present. |
| 13 | Supplier invoice management | BLOCKED | Supplier invoices and AP handoff originate in Procurement. Finance does not consume them into AP/ledger; tax and recognition mapping/ownership are unresolved. |
| 14 | Expense management | MISSING | No Finance expense API/model/workflow established; Finance UI says backend API unavailable. |
| 15 | Petty cash | MISSING | No petty-cash workflow/model/API. Bank accounts and contra draft capture do not supply custodians, replenishment, imprest or settlement controls. |
| 16 | Bank reconciliation | PARTIAL | Bank accounts, CSV imports, match/reconcile operations, idempotency and direction configuration exist (`services.py:907–1067`, views around 2368–2653). Per-bank CSV meaning requires approval; no bank feed and no complete opening balance reconciliation. |
| 17 | Cost centres | COMPLETE (source capability) | `models.py:176`, CRUD endpoints and journal-line attribution exist, with hospital scoping/immutability protections. Attribution completeness across every transaction is not established. |
| 18 | Department-wise financial reports | PARTIAL | `views.py:626` reports attributed/unattributed posted revenue/expense. An incomplete marker/unattributed amount means it cannot claim complete department allocation. |
| 19 | Trial Balance | PARTIAL | `views.py:1971` computes posted balances, totals/difference and export. Approved opening balances and reconciliation against source subledgers are missing. |
| 20 | Profit and Loss | PARTIAL | `views.py:565` calculates posted revenue/expense movement with filters; opening balances and approved account taxonomy/mappings are not fully represented. |
| 21 | Balance Sheet | PARTIAL | `views.py:752` calculates posted asset/liability/equity movement but marks opening balances/report completeness false. Not a reconciled full statement. |
| 22 | Cash Flow | BLOCKED | No active cash-flow report found. Requires approved operating/investing/financing classes and cash opening/closing reconciliation policy. |
| 23 | Tax reporting | BLOCKED | No Finance tax reporting workflow. Jurisdiction, rates, calculation basis, account mappings and filing responsibility require Finance/Legal approval. |
| 24 | Period closing and adjustments | PARTIAL | Period/year close routes and services block known invalid close/post states. A dedicated adjustment approval, reopen policy and full close-control/reconciliation package are not established. |
| 25 | Audit history | COMPLETE (source capability) | `views.py:854` exposes Finance audit history; services record events for sensitive journal, voucher, bank and attachment operations. Full retention/owner acceptance is not verified. |
| 26 | Attachments/supporting documents | PARTIAL | Journal-only upload/download with private path, type/size checks, quarantine, scanner hook and audit exists (`attachment_services.py`, migration `0010`). Downloads fail closed until a configured scanner clears files; scanner operations, retention, storage approval and voucher evidence linkage remain blockers. |

**Counts:** COMPLETE 5; PARTIAL 14; MISSING 2; BLOCKED 5. The five COMPLETE entries are the journal foundation, journal approval/posting, reversal, cost-centre source capability and audit-history source capability.

## 4. Finance Frontend Review

### Discovered structure

- Main Finance/Accounting workspace: `frontend/src/features/payments/FinanceAccountingWorkspace.tsx`.
- Finance portal/legacy payments workspace: `frontend/src/features/payments/FinanceWorkspace.tsx`.
- Journal panel: `frontend/src/features/payments/FinanceJournalPanel.tsx`.
- Receipt/payment/contra draft workspaces and tests: `frontend/src/features/payments/Finance{Receipt,Payment,Contra}VoucherDraftWorkspace*`.
- API service: `frontend/src/features/payments/api.ts`.
- Portal placement/navigation is shared with IAM (`frontend/src/features/iam/WorkspaceView.tsx`, `portals.ts`).

The accounting workspace calls Finance endpoints for dashboard, accounts, periods, journals, bank reconciliation, cost centres, ledger and reports. It includes client-side permission-based section visibility. Backend permission checks are independently implemented in `views.py`; frontend visibility is not the security boundary.

### Gaps

- Receipt/payment/contra screens clearly describe draft-only behavior; no submit/approve/post lifecycle is present.
- Expenses is explicitly unavailable. No petty-cash, Cash Flow, tax, AR/AP or supplier-invoice accounting UI is established.
- P&L, Balance Sheet and Trial Balance screens surface provisional server results; they cannot create missing opening balances or reconciliation.
- Form/error/loading behavior exists for implemented endpoints, but source presence is not a verified responsive/browser workflow.
- Finance frontend tests are colocated in `features/payments`; historical test results in docs are not rerun in Phase 0.

## 5. Database and Migration Audit

### Source chain

| App | Migration history present in worktree | Tracking/dependency observation |
|---|---|---|
| Finance | `0001` through `0010`, plus `0011_receipt_voucher_drafts.py` and `0012_payment_contra_voucher_drafts.py` | `0001–0010` tracked; `0011–0012` untracked. `0011` depends on `0010`; `0012` depends on `0011` and Procurement `0003`. |
| Payroll | `0001_initial.py`, plus `0002_payroll_accounting_batch_hospital.py` | `0001` tracked; `0002` untracked. `0002` depends on Administration `0001` and Payroll `0001`. It adds nullable hospital attribution, backfills only a single unambiguous non-null employee-department hospital and has a reverse guard when batches exist. |
| Procurement | `0001–0003` | All migration files present/tracked. Finance `0012` has an explicit dependency on Procurement `0003`. |
| Billing | `0001–0004` | Migration chain present; Payments `0001` still references Billing `0002`, while Billing `0003` adds hospital scope. This is an existing ordering detail for release review, not evidence of a failure. |
| Payments | `0001–0003` | Chain depends on Billing `0002`; no Finance migration consumer is present in the inspected route. |

The Finance tracked chain is linear through `0010`; untracked `0011` then `0012` extend it. No duplicate Finance migration number was found in the inspected directories. The direct Finance-to-Procurement edge in `0012` is explicit, not missing in source. The generated migration graph, branch-to-branch graph compatibility and applied environment history were not checked because no Django migration command or database access was allowed.

### Integrity and deployment risks

- `0002_immutable_posted_journals.py` initially creates a journal-line trigger for UPDATE/DELETE only. `0004_finance_lifecycle.py` later drops/replaces it and creates `BEFORE INSERT OR UPDATE OR DELETE` coverage, with rules for submitted/approved/posted states and system posting. Assess the final migration chain, not `0002` in isolation. This is static SQL evidence; trigger execution was not tested in this review.
- The system posting exception uses transaction-local `current_setting('nextcare.finance.system_posting', true)` and Finance service code sets that value around the integration post (`0004` and `services.py:703–708`). The trusted DB/application boundary warrants security review; this static finding alone does not establish an API exploit.
- `0011` and `0012` contain irreversible-data guards on reversal and PostgreSQL trigger SQL. Payroll `0002` preserves ambiguous rows as null and refuses reversal when batches exist. These require release review before any deployment.
- Migration files are currently untracked; a local working-tree test in prior documentation does not make them part of a branch, release, or deployed schema.
- Applied/unapplied state for every migration in every environment is **UNKNOWN**. No migration was run and no database was contacted.

## 6. Cross-Module Integration Status

| Dependency | Existing source behavior | Finance side / stop point | Status and approvals |
|---|---|---|---|
| Billing (BIL) | Invoice lifecycle and hospital-scoped invoice source exist in Billing. Billing-to-Finance accounting event/consumer was not established. | No invoice recognition/AR consumer. A finalized invoice is not shown becoming a Finance journal/subledger entry. | BLOCKED; Billing + Finance must approve recognition timing, identifiers, replay, adjustments/credit notes and mapping. |
| Payments (PAY) | Canonical payment/refund lifecycle is implemented in Payments and consumed by Billing/other source workflows. | No durable Finance consumer for ordinary payments/refunds or allocations. Draft payment voucher does not consume a Payment event. | BLOCKED; Payments + Finance approve partial/multiple payment, refund/cancellation, allocation, reversal and idempotency. |
| Procurement (PRO) | Supplier invoices and `AccountsPayableHandoff`/pending handoff APIs exist. Procurement contract notes Finance AP consumer pending. | No Finance AP consumer and no demonstrated acknowledgement conditioned on a persisted, balanced, correct-hospital posted journal. | BLOCKED; Procurement + Finance approve AP recognition/tax/returns and acknowledgement proof. Migration `0012` also requires Procurement `0003`. |
| Payroll (PRL) | Payroll creates accounting batches; Finance has `/payroll-batches/{batch_id}/post/` and mapping/idempotency logic (`services.py:720`, `views.py:2205`). | This is the strongest established source integration. Worktree `payroll/0002` makes hospital explicit and splits runs per hospital; ambiguous historical batches remain null. | PARTIAL; HR/Payroll must approve null-hospital disposition and validate backfill before migration release. Finance mapping/period/roles remain policy-bound. |
| Insurance (INS) | Settlement flow can produce an outbox/handoff with Finance posting status and payload contract. | `services.py:48` consumes settlement outbox and requires explicit mapping. This is settlement-specific, not ordinary BIL/PAY flow. | PARTIAL/BLOCKED for activation; Insurance + Finance approve event lifecycle, mappings and reconciliation. |
| Government Schemes (GOV) | Government settlement flow produces a Finance-directed event/status. | Same Finance settlement outbox consumer/mapping path; no general patient billing/payment accounting coverage is implied. | PARTIAL/BLOCKED for activation; GOV + Finance approve scheme/settlement mapping and failure/retry ownership. |
| Human Resources (HR) | HR employee/department data informs Payroll attribution. | Finance consumes Payroll batch hospital identifiers, not HR transactions directly. | Dependency through PRL; HR + PRL resolve legacy hospital attribution and employee scope. |

No accounting mapping is inferred by this report. Existing contract proposals remain proposals and are not approvals.

## 7. Security and Hospital Isolation Review

### Confirmed source controls

- Finance views derive tenant scope through `FinanceScopedView` (`views.py:98–104`) and `request_hospital_id()` in `apps/billing/access.py`; endpoints define `permission_map` requirements and use hospital filters for objects/lists.
- Journal service functions take an explicit `hospital_id`; account, period, journal, bank and voucher validation checks hospital consistency.
- `PortalPermission` is invoked through Finance views. It checks authentication/portal permission; tenant query scoping is implemented separately by Finance view/service logic.
- API tests in `tests.py` include dashboard auth/permission/hospital isolation, journal post permission, maker-checker, voucher scope and database trigger cases.
- Finance audit events and hospital-scoped attachment lookup/download checks exist in source.

### Risks or unverified points

- This review did not execute security tests, inspect live grants, or try cross-hospital requests. Runtime authorization is therefore unverified here.
- The transaction-local journal system-posting setting is part of the database trust boundary. Review whether untrusted SQL execution with the application DB role could set the value and whether the role/connection boundary prevents this. Do not label it exploitable without evidence.
- Attachment scanning depends on a configured scanner hook; unsafe/quarantined files are not downloadable. Malware scanning, retention, backup, storage encryption and operational configuration are not verified.
- Maker/checker and service scope checks are source evidence, not confirmation that the production role matrix or grants are correct.

## 8. Testing and Quality Review

No tests, Django checks, OpenAPI generation, lint, migration command or database command was run in Phase 0.

`backend/apps/finance/tests.py` has meaningful source tests for journal balancing/posting/reversal, PostgreSQL triggers/direct SQL, account hierarchy, period overlap (including legacy unlinked periods), hospital isolation/permissions, report math, Payroll and settlement posting, bank import/match/reconcile, attachments, and draft vouchers. The report has no current execution evidence beyond prior reports. Concurrency races, complete migration rollback/upgrade in supported release topology, full subledger reconciliation, browser-driven journeys, and approved BIL/PAY/PRO consumer contracts remain missing or unverified.

Historical evidence exists in `docs/finance/FIN_TEST_EXECUTION_REPORT.md` and `docs/intern-3/FINANCE_CURRENT_STATE_REASSESSMENT.md`: the latter records a prior nine-module run of 137 backend tests and full frontend run of 187 tests, and other scoped Finance runs. These are historical snapshots with prior test configuration and working-tree state; they are not tests performed here and do not cover missing functionality. The prior full frontend record elsewhere notes four unrelated failures; no fresh all-project result is asserted.

| Area | Coverage found in source | Phase 0 execution |
|---|---|---|
| Journal balance, workflow, reversal | Present and meaningful, including direct-DB guard cases | Not run |
| Permissions and hospital scope | Present for selected API paths; some direct API cases in Finance tests | Not run; full endpoint matrix not established |
| Period/FY validation | Present, including legacy unlinked overlap tests | Not run; concurrency not established |
| Voucher lifecycle | Draft operations covered; submit/approve/post are absent, so their tests are also absent | Not run |
| Bank reconciliation | Import/match/reconcile, direction and idempotency tests present | Not run; bank-specific approved source files unavailable |
| Reports/reconciliation | Journal-derived report tests exist; full opening/subledger reconciliation absent | Not run |
| Cross-module accounting | Payroll/settlement tests exist; ordinary BIL/PAY and PRO/AP consumer acceptance absent | Not run |
| Migration behavior | Trigger and data behavior test code exists; release graph/applied state/rollback not verified here | Not run |
| Concurrency | Some locking exists in services/views; race/stress coverage not established | Not run |

## 9. Requirements Completion Matrix

The detailed 26-row matrix is in Section 3. Summary:

| Status | Count | Interpretation |
|---|---:|---|
| COMPLETE | 5 | Source slice exists for journal foundation/approval/posting/reversal, cost-centre capability and audit history; not release acceptance. |
| PARTIAL | 14 | Core code exists but requirements depend on missing balances, workflows, controls, approval, broader coverage or runtime verification. |
| MISSING | 2 | No meaningful Finance expense or petty-cash workflow. |
| BLOCKED | 5 | AR, AP, supplier invoices, Cash Flow and tax reporting cannot be safely completed without source contract and/or owner policy decisions. |

No percentage is presented because the requirements differ materially in scope and this review does not define a validated weighting model.

## 10. Prioritized Findings Register

| ID | Severity | Module | File path / source | Finding and impact | Dependency / recommended action | Status |
|---|---|---|---|---|---|---|
| FIN-P0-01 | CRITICAL | FIN/Release | `backend/apps/finance/migrations/0011_receipt_voucher_drafts.py`; `0012_payment_contra_voucher_drafts.py`; `backend/apps/payroll/migrations/0002_payroll_accounting_batch_hospital.py` | Three migration files are untracked and not part of HEAD. Deployment state is unknown. | Release owner inventories applied migrations per environment and confirms target branch graph before inclusion/application. | Open |
| FIN-P0-02 | CRITICAL | FIN/DB Security | `backend/apps/finance/migrations/0004_finance_lifecycle.py:146–184`; `backend/apps/finance/services.py:703–708` | Journal line protection in final source migration covers INSERT/UPDATE/DELETE, but integration posting depends on a transaction-local GUC. Trust boundary needs explicit security review. | DB/security owner reviews app DB role, SQL reachability and authorization design; do not infer exploitability from static code. | Open |
| FIN-P1-01 | HIGH | FIN/BIL/PAY | `backend/apps/billing/`, `backend/apps/payments/`, `backend/apps/finance/services.py` | Ordinary finalized invoice, payment allocation and refund accounting do not have an established Finance consumer. | Billing/Payments/Finance owners approve a durable accounting contract and acceptance tests before implementation. | Open / Blocked |
| FIN-P1-02 | HIGH | FIN/PRO | `backend/apps/procurement/contracts.py`, `backend/apps/procurement/views.py:1650–1714`, Finance API/service | AP handoff producer exists; Finance AP consumer and posted-journal-verified acknowledgement are not established. | Procurement/Finance approve payload, invoice/tax/return mapping, idempotency and acknowledgement semantics. | Open / Blocked |
| FIN-P1-03 | HIGH | FIN/PRL/HR | `backend/apps/payroll/migrations/0002_payroll_accounting_batch_hospital.py` | Backfill leaves ambiguous/null batches without hospital; assigning them incorrectly risks cross-hospital posting. | HR/Payroll owners provide row disposition evidence and approve manual hold/resolution before data migration release. | Open / Blocked |
| FIN-P1-04 | HIGH | FIN | `backend/apps/finance/models.py`, `serializers.py`, `services.py`, `views.py`; voucher workspaces | All three voucher types are draft-only; no complete review/post-to-ledger lifecycle. | Finance owner approves numbering, account treatment, role separation, period and reversal policy. Keep draft-only until then. | Open / Policy blocked |
| FIN-P1-05 | HIGH | FIN | `backend/apps/finance/views.py:752` and opening-balance/report paths | Balance Sheet and other statements cannot be fully reconciled without approved opening balances and source subledgers. | Finance owner provides signed opening trial balance/effective date and reconciliation criteria. | Open / Policy blocked |
| FIN-P1-06 | HIGH | FIN | `backend/apps/finance/views.py:565,626,1971,2103`; `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | P&L, department report, TB and GL are journal-derived/provisional and do not substitute for complete subledger reconciliation. | Approve COA mappings, opening balances and source-consumer ownership; add reconciliation acceptance tests. | Open |
| FIN-P2-01 | MEDIUM | FIN | `backend/apps/finance/services.py:883–905`; period views/tests | Period close exists but adjustment/reopen governance and concurrency acceptance are not established. | Finance owner defines close/adjustment roles and treatment; separately test races in approved local PostgreSQL. | Open |
| FIN-P2-02 | MEDIUM | FIN | `backend/apps/finance/services.py:907–1067`; `models.py` bank direction field | Bank import/reconciliation is configurable and fail-closed without direction. Wrong bank CSV semantics could reverse accounting direction. | Finance/bank owners approve per-format examples and expected sign/match results. | Blocked |
| FIN-P2-03 | MEDIUM | FIN | `backend/apps/finance/attachment_services.py`, `tasks.py`, migration `0010` | Upload is quarantine/scanner-hook based; download remains unavailable until safe scan and retention/storage operations need confirmation. | Security/records owner approves scanner, private storage, retention and audit controls. | Open |
| FIN-P2-04 | MEDIUM | FIN | Finance tests and report docs | Historical tests are not current runtime proof; no complete concurrency/reconciliation/migration deployment verification. | Establish approved isolated DB and run focused then integration/release suites after code/migration ownership is settled. | Open |
| FIN-P2-05 | MEDIUM | FIN | Finance UI and reports | No Cash Flow or tax UI/API; expenses/petty cash also absent. | Implement only after expense ownership and cash-flow/tax policy decisions; no invented defaults. | Open / Blocked |

## 11. Migration Risks and Dependencies

1. Keep `0011` and `0012` in sequence after `0010`; `0012` also requires Procurement `0003` because its Supplier FK points to the Procurement model.
2. Payroll `0002` alters hospital attribution for accounting batches and adds uniqueness per run/hospital. Its data migration backfills only a single resolved hospital and intentionally leaves ambiguous rows null; Finance post service must continue to reject unresolved scope.
3. Compare these files to the exact target branch and all deployed `django_migrations` histories before deciding merge/reconciliation. No environment migration history was inspected.
4. Review PostgreSQL trigger SQL and reverse operations. Receipt, Payment, Contra and Payroll migrations include history-preservation guards; rollback may intentionally fail once records exist.
5. Do not infer “applied” from a prior pytest-created database: test databases are disposable, and no applied status is established here.
6. Do not apply any migration based on this report. Migration ordering, data disposition, backup and release approvals are prerequisites.

## 12. Blocked Owner Decisions

The current policy register `docs/finance/FIN_POLICY_DEPENDENCIES.md` marks these as `POLICY_PENDING`:

- Fiscal-year start/end and first applicable period.
- COA taxonomy, account names/codes/hierarchy/normal balances and source mappings.
- Opening balances and effective date, with reconciled source evidence.
- Bank debit/credit meaning per bank CSV format.
- Tax jurisdiction, rates, basis, rounding, mappings and filing ownership.
- Finance owner and maker/checker/approver/poster/close role matrix.
- Cash-flow operating/investing/financing classifications.

Voucher-specific pending decisions also cover number formats, receipt/payment recognition and source ownership, eligible contra accounts, thresholds, cancellation/reversal, voucher period rules, and required attachment evidence/retention. These values must come from authorized owners; they are not defined by code or this review.

## 13. Recommended Phase 1 Entry Tasks

Do not start a broad financial integration implementation immediately. Safe preparation tasks are:

1. **Release/migration evidence collection:** obtain read-only migration history for each approved environment, current target-branch migration files, and release-owner confirmation of what is deployed. This is needed before migration reconciliation; it does not require a database write.
2. **Journal authorization design review:** document who can set the posting GUC under actual DB access paths; security owner reviews the DB role and trust boundary. No bypass should be added to ordinary user flows.
3. **Owner contract approval:** finalize BIL/PAY/PRO source identifiers, lifecycle, idempotency, retries, acknowledgements and mapping ownership; preserve source modules as transaction owners and Finance as accounting consumer.
4. **Isolated runtime verification:** only after a disposable local PostgreSQL target is explicitly approved and host/name verified, run focused tests for current Finance code, including triggers and migration chain. No shared DB.
5. **Policy-dependent implementation:** keep AR/AP/source postings, complete vouchers, cash flow, tax, opening balances and production mappings blocked until written approvals are recorded.

Potential policy-independent Finance work may include improving tests/observability or addressing a confirmed Finance-owned correctness defect, provided it preserves existing contracts and does not assume accounting classification, voucher policy, or alter another module.

## 14. Final Phase 0 Readiness Assessment

### What is verified from source

- Current repository branch/HEAD and the dirty worktree snapshot above.
- Finance journal, posting/reversal, reports, bank, cost-centre, audit, attachment and draft voucher source paths exist.
- Finance frontend is under `frontend/src/features/payments/` and uses real Finance API requests for implemented paths.
- Migration dependencies stated in files include Finance `0012` → Finance `0011` + Procurement `0003`, and Payroll `0002` → Payroll `0001` + Administration `0001`.
- The final source trigger introduced by `0004` covers journal-line INSERT/UPDATE/DELETE; `0002` alone does not.
- Ordinary BIL/PAY AR accounting and Finance AP handoff consumption are not established in the inspected source.

### What remains unknown

- Runtime behavior of the current dirty worktree, current test results, migration graph as loaded by Django, and migration state in any database.
- Whether any pending migrations were applied in development, staging or production.
- Hospital-approved fiscal/COA/opening-balance/tax/bank/cash-flow/voucher/role decisions.
- Operational scanner, attachment retention and production DB trust configuration.
- End-to-end BIL/PAY/PRO integration behavior and user acceptance.

**Selected status: READY FOR PHASE 1 WITH BLOCKERS.** Phase 1 may safely begin with release-history gathering, owner contract review, security design and isolated test planning. Implementation or release of policy-dependent accounting and untracked migrations is not ready until its evidence and approvals are supplied. No Phase 1 code was started.

### Exact files inspected

```text
backend/apps/finance/models.py
backend/apps/finance/serializers.py
backend/apps/finance/services.py
backend/apps/finance/views.py
backend/apps/finance/urls.py
backend/apps/finance/tests.py
backend/apps/finance/attachment_services.py
backend/apps/finance/migrations/0001_initial.py
backend/apps/finance/migrations/0002_immutable_posted_journals.py
backend/apps/finance/migrations/0003_financepostingmapping.py
backend/apps/finance/migrations/0004_finance_lifecycle.py
backend/apps/finance/migrations/0005_finance_account_metadata.py
backend/apps/finance/migrations/0006_finance_cost_centres.py
backend/apps/finance/migrations/0007_strict_fiscal_year_range.py
backend/apps/finance/migrations/0008_bank_statement_import.py
backend/apps/finance/migrations/0009_bank_statement_direction.py
backend/apps/finance/migrations/0010_secure_journal_attachments.py
backend/apps/finance/migrations/0011_receipt_voucher_drafts.py
backend/apps/finance/migrations/0012_payment_contra_voucher_drafts.py
backend/apps/payroll/models.py
backend/apps/payroll/services.py
backend/apps/payroll/views.py
backend/apps/payroll/migrations/0001_initial.py
backend/apps/payroll/migrations/0002_payroll_accounting_batch_hospital.py
backend/apps/procurement/contracts.py
backend/apps/procurement/models.py
backend/apps/procurement/services.py
backend/apps/procurement/views.py
backend/apps/procurement/urls.py
backend/apps/procurement/migrations/0001_initial.py
backend/apps/procurement/migrations/0002_accountspayablehandoff_procurementapprovalpolicy_and_more.py
backend/apps/procurement/migrations/0003_purchasereturnline_inventory_batch_id_and_more.py
backend/apps/billing/access.py
backend/apps/billing/models.py
backend/apps/billing/services.py
backend/apps/billing/views.py
backend/apps/billing/migrations/0001_initial.py
backend/apps/billing/migrations/0002_remove_invoiceitem_uq_invoice_item_charge_request_and_more.py
backend/apps/billing/migrations/0003_billing_hospital_scope.py
backend/apps/billing/migrations/0004_outpatientpayerselection.py
backend/apps/payments/models.py
backend/apps/payments/views.py
backend/apps/payments/migrations/0001_initial.py
backend/apps/payments/migrations/0002_refund.py
backend/apps/payments/migrations/0003_alter_payment_payment_method_and_more.py
backend/apps/insurance/contracts.py
backend/apps/insurance/services.py
backend/apps/insurance/models.py
backend/apps/government_schemes/services.py
backend/apps/government_schemes/models.py
backend/apps/iam/permissions.py
frontend/src/features/payments/api.ts
frontend/src/features/payments/FinanceWorkspace.tsx
frontend/src/features/payments/FinanceWorkspace.test.tsx
frontend/src/features/payments/FinanceAccountingWorkspace.tsx
frontend/src/features/payments/FinanceAccountingWorkspace.test.tsx
frontend/src/features/payments/FinanceJournalPanel.tsx
frontend/src/features/payments/FinanceReceiptVoucherDraftWorkspace.tsx
frontend/src/features/payments/FinanceReceiptVoucherDraftWorkspace.test.tsx
frontend/src/features/payments/FinancePaymentVoucherDraftWorkspace.tsx
frontend/src/features/payments/FinancePaymentVoucherDraftWorkspace.test.tsx
frontend/src/features/payments/FinanceContraVoucherDraftWorkspace.tsx
frontend/src/features/payments/FinanceContraVoucherDraftWorkspace.test.tsx
frontend/src/features/iam/WorkspaceView.tsx
frontend/src/features/iam/portals.ts
contracts/openapi/nextcare-v1.yaml
docs/finance/FIN_INTEGRATION_VERIFICATION.md
docs/finance/FIN_POLICY_DEPENDENCIES.md
docs/finance/FIN_REMAINING_GAPS.md
docs/finance/FIN_TEST_EXECUTION_REPORT.md
docs/intern-3/FINANCE_CURRENT_STATE_REASSESSMENT.md
docs/intern-3/FIN_CODE_LEVEL_INSPECTION_REPORT.md
```

No application code, existing migration, database, or pre-existing developer file was modified. No test, migration, database command, package installation, stage/commit/push, or branch operation was performed.
