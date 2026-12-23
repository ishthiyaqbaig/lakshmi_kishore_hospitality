# FR-FIN Code-Level Inspection Report

**Inspection date:** 2026-12-19  
**Repository:** `D:\lakshmi_kishore_hospitality`  
**Branch / HEAD:** `integration/full-stack-44-modules` / `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`  
**Verdict:** **PARTIALLY INTEGRATED**  
**Scope:** Static inspection of Finance source, frontend, URLs/OpenAPI, migrations, tests, existing Finance documentation and the supplied hospital SRS. No application files were changed in this inspection.

## 1. Git and source-document baseline

- `git fetch origin` completed. The fetched `origin/integration/full-stack-44-modules` remains `7e32f276ed4df2c9a075734f4b55b10d642bcc87`; local HEAD is one Docker configuration commit ahead.
- A rebase was requested and attempted, but Git refused because the worktree contains unstaged changes. The attached instructions prohibit stashing or overwriting developer work, so I left the worktree untouched. Since local HEAD's parent is the fetched remote HEAD, the local commit is already based on that remote tip; no remote commits needed replaying.
- Preserved pre-existing changes: modified `backend/apps/finance/tests.py`; untracked `.vite-cache/`; `INTERN_3_COMPLETE_BASELINE_AUDIT.md`, `INTERN_3_COMPLETE_VERIFICATION_REPORT.md`, `INTERN_3_MASTER_BASELINE.md`, `INTERN_3_PROGRESS_TRACKER.md`, and `INTERN_3_REQUIREMENT_COMPLETION_MATRIX.md`.
- The attached DOCX was inspected as the business source. Section 4.3(G), “FR-FIN — Finance and Accounting,” is treated as the Finance requirement source. Other text in the document describing developer ownership and delivery sequencing is implementation guidance, not additional accounting policy approval.
- The local commit `ad5a9ed` changes `docker-compose.yml` and `infra/nginx/default.conf`; those are not Finance source changes and are excluded from the Finance code inventory.

## 2. FR-FIN requirement traceability

| SRS requirement | Current code evidence | Finding / status | Remaining acceptance evidence |
|---|---|---|---|
| Chart of accounts and fiscal periods | `backend/apps/finance/models.py` (`FinanceAccount`, `FiscalYear`, `FinancialPeriod`); serializers, services, views and routes; migrations 0001, 0004–0007 | **PARTIALLY IMPLEMENTED** — hospital-scoped accounts, hierarchy, uniqueness, active/postable lifecycle, fiscal years, periods and overlap/close controls exist. Legacy periods may remain unlinked. | Approved COA taxonomy and fiscal calendar; concurrency and full role/API matrix. |
| General ledger and double-entry journals | `JournalEntry`, `JournalLine`; `services.py`; `views.py` ledger/TB endpoints; PostgreSQL triggers in migrations 0002/0004/0005/0006 | **PARTIALLY IMPLEMENTED** — Decimal debit/credit lines, draft workflow, balance validation, posting, approval, reversal, hospital scoping and immutability controls exist. Migration 0004 replaces/extends the initial 0002 trigger behavior. | Full API authorization matrix, concurrency stress, final source-ledger reconciliation and approved roles. |
| Receipt, payment and contra vouchers | No Finance voucher model, serializer, service or route found. `FinanceWorkspace.tsx` is connected to Payments collections/refunds, not Finance GL vouchers. | **NOT IMPLEMENTED** — operational payment records are not accounting vouchers. | Agree voucher ownership and linkage with Billing/Payments; approve numbering, authorization and mappings. |
| Accounts receivable | No Finance AR subledger or aging/allocation routes found. Billing and Payments own invoices/payments. | **NOT IMPLEMENTED / EXTERNAL DEPENDENCY BLOCKED** | Approved canonical invoice, allocation, credit/refund and reconciliation contract. |
| Accounts payable and supplier invoices | No Finance AP supplier-invoice subledger or consumer route found. Existing Procurement handoff has no registered Finance consumer. | **NOT IMPLEMENTED / EXTERNAL DEPENDENCY BLOCKED** | Procurement owner approves event lifecycle, supplier invoice/tax semantics, retry/reversal and mappings. |
| Expenses, petty cash and cost centres | `FinanceCostCentre` plus optional journal-line attribution and CRUD. No expense or petty-cash workflow found. | **PARTIALLY IMPLEMENTED** — cost-centre master exists; expense/petty cash and department allocation report do not. | Expense policy/limits, documents, settlement ownership, required attribution and approved account mappings. |
| Bank reconciliation | `FinanceBankAccount`, import/line models; CSV import, exact-file replay protection, matching and reconciliation in services/views/UI; migrations 0008/0009 | **PARTIALLY IMPLEMENTED** — source code fails closed if debit direction is not configured; statement transaction direction remains hospital/bank-format policy. No direct bank feed or guaranteed partial-file row dedup without a stable bank transaction ID. | Signed debit/credit convention per bank format, reconciliation approval roles and operational reconciliation evidence. |
| Department-wise revenue/expenditure | Cost centre/department references and dashboard summaries exist; no complete department statement/allocation report found. | **PARTIALLY IMPLEMENTED** | Approved allocation rules and report reconciliation to posted journal lines. |
| Trial balance, P&L, balance sheet and cash flow | Trial balance and export, provisional P&L and balance sheet exist in `views.py`; no cash-flow endpoint/model/UI found. | **PARTIALLY IMPLEMENTED** — P&L/BS explicitly indicate incomplete opening balances; cash flow is absent. | Opening balances and statement classifications; cash-flow policy and reconciliation. |
| Period closing and adjustment approvals | Financial period/fiscal-year close routes and services exist; journal reversal exists. No separate adjustment approval workflow/checklist was found. | **PARTIALLY IMPLEMENTED** | Approved close/reopen rules, adjustment authority, checklist and role matrix. |
| Applicable tax reporting, subject to Finance sign-off | No Finance tax report, tax configuration or tax route found. | **POLICY APPROVAL REQUIRED / NOT IMPLEMENTED** | Tax jurisdiction, rates, effective dates, calculation basis, account mappings and Finance/Legal approval. |
| Billing, Payments, Procurement and Payroll integration | Finance consumes INS/GOV settlement outbox and PRL accounting batches. BIL/PAY produce notifications rather than durable Finance accounting events; Procurement's AP handoff has no Finance consumer. | **PARTIALLY IMPLEMENTED / EXTERNAL DEPENDENCY BLOCKED** | Owner-approved contracts, mapping setup, retry/reversal semantics and isolated end-to-end reconciliation tests. |

## 3. Source inventory and execution chains

### Backend and database

- Core: [`backend/apps/finance/models.py`](../../backend/apps/finance/models.py), `serializers.py`, `services.py`, `views.py`, `urls.py`, `tasks.py`, `attachment_services.py`, `tests.py`.
- Models found: `FinanceAccount`, `FinancePostingMapping`, `FinanceCostCentre`, `FinanceBankAccount`, `FinanceBankStatementImport`, `FinanceBankStatementLine`, `FiscalYear`, `FinancialPeriod`, `JournalEntry`, `JournalLine`, and `FinanceJournalAttachment`. No voucher, AR/AP, supplier-invoice, expense, petty-cash, cash-flow-classification or tax model was found.
- Journal path: URL → `FinanceScopedView` permission/hospital scope → serializer → transaction service → PostgreSQL constraints/triggers → audit event → serialized response. `create_journal_entry`, submit/approve/reject/post/reverse operations use atomic transactions and row locks. Posting validates positive balanced totals, account scope/eligibility, entry date and open period. Posted history is guarded in application and database code.
- Bank path: configured bank account → CSV parse/import → statement lines → exact posted journal-line match → reasoned reconciliation. The bank side mapping defaults blank and is fail-closed.
- Period overlap logic includes linked and unlinked legacy periods. The regression `test_period_creation_overlap_includes_legacy_unlinked_periods` covers the linked/unlinked case; this inspection did not rerun tests.
- Migrations present: `0001_initial.py` through `0010_secure_journal_attachments.py`, a linear Finance chain. Migrations add lifecycle/immutability, mapping, account metadata, cost centres, stricter fiscal bounds, bank import/direction and private attachment protections. The earlier 0002 protection is extended by later lifecycle migration 0004. No new migration was created here.

### API and OpenAPI

- `backend/apps/finance/urls.py` registers 34 route patterns. They cover bank accounts/import/lines, cost centres, dashboard/audit, P&L/BS, mappings, accounts, periods/FYs, journals and workflow actions, attachments, GL, TB/export and PRL batch posting.
- `contracts/openapi/nextcare-v1.yaml` contains 34 Finance path entries. Existing Finance API documentation records the method/route inventory. No runtime schema generation was run during this inspection.
- `FinanceScopedView` applies `IsAuthenticated` and `PortalPermission` for the Finance workspace; the dashboard requires FR-FIN report/view. Individual write views define more specific permission maps. Tenant scope is obtained through `request_hospital_id` and applied in Finance query/service paths.
- Frontend API calls in `FinanceAccountingWorkspace.tsx` are connected for the implemented screens. The absence of backend routes for vouchers, AR/AP, expenses, cash flow and tax is an actual feature gap rather than an OpenAPI omission.

### Frontend

- Finance entry points: `frontend/src/features/iam/WorkspaceView.tsx`, `frontend/src/features/modules/ModuleDashboards.tsx`, and `frontend/src/features/modules/moduleRegistry.ts`.
- Accounting screens: `frontend/src/features/payments/FinanceAccountingWorkspace.tsx`; journal/payment workspace paths: `FinanceJournalPanel.tsx`, `FinanceWorkspace.tsx`; supporting client: `frontend/src/features/payments/api.ts`; component tests are adjacent.
- The Accounting workspace exposes Dashboard, Chart of Accounts, Fiscal Years & Periods, Cost Centres, Bank & Reconciliation, Journals, General Ledger, Trial Balance, P&L, Balance Sheet, Finance Audit History, and an “Other Finance Workflows” card. That card explicitly labels vouchers, AR/AP, expenses/petty cash, cash flow and tax as unavailable; it is not a functioning workflow.

### Workflow verification matrix

| Workflow | Initial state → action | API/backend path | Database effect / final state | Evidence and status |
|---|---|---|---|---|
| Manual journal | Draft → submit → approve/reject → post | `/journal-entries/`, `/<id>/submit/`, `/approve/`, `/reject/`, `/post/`; Finance services | Header/lines persist; posting records totals and posted metadata; posted history becomes immutable | Tests cover balancing, audit, maker-checker, permissions and direct SQL guards. **IMPLEMENTED; PARTIALLY ACCEPTED** pending role/concurrency matrix. |
| Reversal | Posted original → create reversal draft → normal approval/post | `/<id>/reverse/`; `reverse_journal_entry` | One-to-one reversal link; opposite lines; original stays posted | Idempotent linked reversal test exists. **IMPLEMENTED; PARTIALLY ACCEPTED** pending authorized runtime role/concurrency evidence. |
| Period close | Open → close | `/periods/<id>/close/`; `close_financial_period` | Closed status/actor/time; subsequent posting is rejected | Close and closed-period tests exist. **PARTIAL** because adjustment approvals/reopen policy are absent. |
| Bank reconciliation | Imported unmatched → match posted line → reconcile with reason | `/bank-accounts/<id>/statement-imports/`, `/bank-statement-lines/<id>/match/`, `/reconcile/` | Import/line history, match link, reconciled status and audit | Import/match/reconcile tests cover replay and configured direction. **PARTIAL / POLICY_PENDING** until bank convention and sign-off roles are approved. |
| Journal evidence | Upload → quarantined → scanner clean/infected | `/journal-entries/<id>/attachments/`, scanner task, download route | Append-only metadata/file; safe or rejected status | Quarantine/scanner tests exist. **PARTIAL / INACTIVE** while scanner and retention are unconfigured. |
| PRL/INS/GOV accounting | Approved batch or settlement outbox → Finance consume/post | `/payroll-batches/<id>/post/`; `consume_settlement_outbox` | Idempotent source journal with configured mapping | Isolated unit/database tests cover replay. **PARTIAL** pending complete cross-module reconciliation and approved mappings. |
| Voucher, AR/AP, supplier invoice, expense/petty cash, cash flow and tax | No initial workflow or action exists | No Finance route/service/model | No Finance-owned persistence | **NOT IMPLEMENTED** or **POLICY/OWNER BLOCKED** as described in the traceability table. |

### Frontend/backend/API mapping

| Feature | Frontend | API call family | Backend handler | Status |
|---|---|---|---|---|
| Dashboard and statements | `FinanceAccountingWorkspace.tsx` | `/dashboard/`, `/reports/profit-and-loss/`, `/reports/balance-sheet/` | `FinanceDashboardView`, `ProfitAndLossView`, `BalanceSheetView` | Connected for available posted-ledger metrics; P&L/BS provisional; no cash flow. |
| COA and periods | `FinanceAccountingWorkspace.tsx` | `/accounts/`, `/fiscal-years/`, `/periods/`, close actions | account/year/period list/detail/close views | Connected; policy taxonomy/calendar pending. |
| Journals and files | `FinanceAccountingWorkspace.tsx`, `FinanceJournalPanel.tsx` | `/journal-entries/` workflow, attachment upload/download | journal views and attachment services | Connected for implemented lifecycle; scanner is inactive by default. |
| GL/TB and cost centres | `FinanceAccountingWorkspace.tsx` | `/ledger/<account>/`, `/trial-balance/`, `/trial-balance/export/`, `/cost-centres/` | `GeneralLedgerView`, `TrialBalanceView`, cost-centre views | Connected for available data; department allocation report remains incomplete. |
| Bank reconciliation | `FinanceAccountingWorkspace.tsx` | bank account/import/line/match/reconcile paths | bank views and services | Connected; bank-specific direction is blank/fail-closed pending approval. |
| Missing operations | Unavailable-workflows card only | No route | No handler/model | Disconnected by design because no implementation or approval contract exists. |

## 4. Integrity, security and issue register

### Verified from source and available test evidence

- Monetary calculations use `Decimal`; Finance journal/statement model fields and serializers currently specify precision `(18,2)`. No floating-point financial arithmetic was found in the inspected Finance service paths.
- Journal and period critical writes use `transaction.atomic` and `select_for_update`; service code writes audit events for sensitive journal, mapping, bank and attachment actions.
- Model/API/DB controls cover hospital-scoped account and line references, account hierarchy cycles, draft-only journal creation, maker-checker separation, balanced posting/open period, posted-entry and line immutability, reversal linkage, idempotent source posting, bank history scope and quarantined append-only attachments.
- Attachment uploads validate size, extension, MIME and signature, use private random paths, and remain quarantined until an explicitly configured scanner clears them. An unconfigured scanner fails closed for download.
- Tests in `backend/apps/finance/tests.py` include API dashboard authentication/permission/filter/hospital-isolation tests; period overlap (including legacy periods); posting/reversal; direct SQL trigger checks; bank matching/reconciliation; attachment quarantine; and source replay idempotency.

### Confirmed gaps

| Issue | Severity | Location / evidence | Impact and safe next action |
|---|---|---|---|
| Finance vouchers, AR/AP, supplier invoice accounting, expenses and petty cash are absent | P1 | No corresponding models/URLs in Finance; UI unavailable card in `FinanceAccountingWorkspace.tsx` | Obtain Billing/Payments/Procurement ownership and accounting policy before designing records or duplication rules. |
| Cash-flow and tax statements are absent | P1 | No FIN route/view/model; policy register | Implement only after written classifications and tax/legal approval. |
| Department-wise finance allocation report is incomplete | P2 | Cost-centre model exists, but no complete report/attribution workflow | Obtain allocation policy; then add source-backed report and reconciliation tests. |
| Adjustment approval/period close governance is incomplete | P1 | Close and reversal exist; separate adjustment approval/checklist not found | Obtain role and close/reopen policy; retain fail-closed posting rules. |
| BIL/PAY/PRO lack approved Finance posting consumers | P1 | `docs/finance/FIN_INTEGRATION_CONTRACTS.md`; Finance service has only PRL and INS/GOV consumers | Coordinate stable event contracts, idempotency, cancellation/refund semantics and owners; do not infer from notifications. |
| Finance decimal precision differs from the attached implementation handover convention | P2 / REVIEW REQUIRED | `models.py`, `serializers.py`, migration 0001 use `(18,2)`; Billing and common transaction amounts use `(14,2)` | Not a confirmed SRS defect because FR-FIN itself does not specify precision and greater integer capacity may be intentional. Decide whether ledger `(18,2)` is deliberate before proposing a narrowing schema migration; inspect production values only under approved controls. |
| Financial statements cannot be complete without opening balances and mappings | P1 / POLICY APPROVAL REQUIRED | Dashboard and P&L/BS report incomplete/unavailable values; `FIN_POLICY_DEPENDENCIES.md` | Obtain reconciled opening trial balance/date and signed COA/report mappings. Keep reports explicitly provisional until then. |
| Rebase is blocked by dirty worktree | P2 / GIT BLOCKER | `git rebase origin/integration/full-stack-44-modules` rejected existing unstaged changes | Remote did not advance and current commit already has the fetched remote as parent. Do not stash or overwrite. Retry only after the owner chooses a safe way to preserve/temporarily move the worktree changes if branch history later diverges. |

## 5. Verification evidence and limits

Evidence available from the immediately preceding verification at the same HEAD (the application source has not changed since):

- All nine module backend targets: **137 passed** in 744.76 seconds against a freshly initialized loopback-only PostgreSQL 18 cluster. Pytest's temporary database was confirmed dropped; the cluster was stopped afterward. This is not full Finance acceptance or shared database verification.
- Frontend suite: **187 passed** across 43 files. ESLint passed with seven warnings; production build passed. Prettier check reported 168 files requiring formatting.
- Ruff, Django model checks, offline Finance migration graph loading and `git diff --check` passed.
- ESLint passed with seven warnings; the production build passed. The Prettier check reported 168 files needing formatting, and no repository-wide formatting rewrite was made.
- No test command, migration, or database request was run as part of this static inspection. No Finance runtime browser or shared database inspection was performed in this task.

Known gaps in test evidence include Finance vouchers/subledgers/statements that do not exist, cross-module BIL/PAY/PRO reconciliation, full role/grant matrices, stress concurrency and live browser/API persistence. Existing mock-based frontend tests do not prove live service integration.

## 6. Owner approvals and implementation order

The following remain `POLICY_PENDING`: fiscal-year boundaries; COA taxonomy/codes/source mappings; opening balances/effective date; bank CSV debit/credit interpretation per bank format; tax jurisdiction/rates/basis/accounts; Finance owner and maker-checker/poster roles; cash-flow classifications; and expense/petty-cash authorization and settlement rules. The written approvals should identify owner, effective date and source document.

1. Preserve and release-verify the existing accounting foundation and migrations on an approved disposable PostgreSQL environment; add stress tests for period close/posting/reconciliation races.
2. Coordinate canonical Billing/Payments/Procurement contracts and ownership; then implement only the approved Finance accounting-side ledgers/vouchers and source consumers.
3. Obtain Finance policy approvals for expense/petty cash, department allocation, fiscal calendar, opening balances, tax and cash-flow classification.
4. Add approved period-adjustment/closing governance and run end-to-end reconciliation against synthetic data in isolated PostgreSQL.
5. Complete browser-based role, loading/error/empty, persistence and report/export review; update final acceptance only with reproducible evidence.

## 7. Documentation mapping

To avoid duplicating existing Finance reports, this inspection is the new code-level entry point. The related existing documents remain the detailed source for their areas:

| Requested document purpose | Existing maintained document |
|---|---|
| Requirement traceability | `docs/finance/FIN_REQUIREMENT_TRACEABILITY.md` |
| Frontend/backend/API matrix | `docs/finance/FIN_API_DOCUMENTATION.md` and `FIN_API_VERIFICATION_REPORT.md` |
| Workflow verification | `docs/finance/FIN_DATABASE_VERIFICATION.md` and `FIN_TEST_EXECUTION_REPORT.md` |
| Accounting integrity/security | `docs/finance/FIN_SECURITY_REVIEW.md` and `FIN_DATABASE_VERIFICATION.md` |
| Cross-module integration | `docs/finance/FIN_INTEGRATION_CONTRACTS.md` and `FIN_INTEGRATION_VERIFICATION.md` |
| Policy approval register | `docs/finance/FIN_POLICY_DEPENDENCIES.md` |
| Issue register | `docs/finance/FIN_REMAINING_GAPS.md` |
| Implementation changelog | `docs/finance/FIN_IMPLEMENTATION_PROGRESS_TRACKER.md` |
| Final acceptance | `docs/intern-3/FIN_COMPLETION_REPORT.md` |

**Final result:** core Finance foundation is **partially integrated**. No fully accepted Finance module is claimed. Operational finance, final statements, policy-controlled workflows and several upstream integrations remain incomplete or blocked.
# Worktree continuation — 2026-12-19

The department-wise reporting gap now has a partial implementation: `DepartmentRevenueExpenseView` exposes posted movement grouped by explicit same-hospital cost-centre department attribution, with unattributed amounts preserved. See `docs/finance/FIN_REMAINING_GAPS.md` and `FIN_API_DOCUMENTATION.md`. The report remains incomplete pending approved account/department mappings and attribution policy; no allocation is inferred. Focused API tests passed 2/2 on disposable loopback PostgreSQL and the Finance workspace test file passed 5/5. Other gaps listed in this inspection remain open.
