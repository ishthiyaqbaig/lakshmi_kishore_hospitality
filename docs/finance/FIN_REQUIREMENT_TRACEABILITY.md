# FR-FIN Requirement Traceability

**Baseline:** `integration/full-stack-44-modules` at `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b` (2026-12-19), after `git fetch origin`.
**Source limits:** The hospital DOCX is available and Section 4.3(G) is the FR-FIN business requirement source. The Intern 3 allocation PDF was supplied as project context and need not be tracked in Git. Hospital accounting policy values remain pending.
**Evidence rule:** A source file alone is not runtime evidence. Covered Finance PostgreSQL cases ran against the approved isolated disposable test database. Requirements outside those tests, including concurrency stress and full API authorization, remain unverified or blocked.

## Post-merge reconciliation (2026-12-22)

This is the current source snapshot after reconciling PR #26 with `integration/full-stack-44-modules`. It supersedes older 2026-12-19 statements below that say voucher, AR/AP, expense, petty-cash, or bank-reconciliation models and routes do not exist. The older sections remain historical inspection notes and are not current implementation status.

| Requirement area | Current source evidence | Verification status and remaining boundary |
|---|---|---|
| Receipt/payment/contra accounting vouchers | `FinanceVoucher`, `FinanceVoucherListCreateView`, `FinanceVoucherPostView`, and `/api/v1/finance/vouchers/` support Finance voucher posting; separate receipt/payment/contra draft models and routes remain available for operational capture. | Source present; Finance tests collected 134 cases but were not executed against PostgreSQL. Reconcile the two capture lifecycles in business acceptance before treating them as one workflow. |
| Accounts receivable and payable | `DebtorAccount`, `ReceivableInvoice`, `PayableInvoice`, invoice lines, `SubledgerAllocation`, and `/api/v1/finance/subledger/{resource}/` support invoice posting, allocation, statements, ageing, and reconciliation. | Source present; database-backed tests remain unverified. Billing, Payments, and Procurement contracts and accounting mappings remain owner-dependent. |
| Expense and petty cash | `FinanceExpenseDraft`, evidence/category models, `FinancePettyCashFund`, and their Finance routes provide the expense and petty cash foundation. | Source present; approval and posting acceptance, runtime evidence, and owner policy decisions remain to be verified. |
| Bank reconciliation | Bank account, statement import, matching, and reconciliation models/routes exist on the default branch. | Source present; do not treat it as external bank connectivity or business-accepted reconciliation until runtime and policy evidence is recorded. |
| Cross-module accounting | Payroll, Insurance, and Government settlement consumers remain separate from Billing, Payments, and Procurement source contracts. | BIL/PAY/PRO owner contracts and mappings remain pending; no approval is inferred by the merge. |
| Merge validation | Django system check passed, Finance Ruff passed, migration autodetection reported no model changes, and 134 Finance tests collected. | Runtime database tests were not run because no disposable authenticated PostgreSQL test service was available. |

## Baseline before this continuation

## Current code-inspection supplement (2026-12-19)

The Finance source and the supplied FR-FIN SRS section were reviewed at HEAD `ad5a9ed`. The SRS requires vouchers, AR/AP, supplier invoices, expenses/petty cash, department reporting, four statements, closing/adjustments, tax subject to sign-off, and BIL/PAY/Procurement/Payroll integration. The current worktree still has no Finance voucher, AR/AP, supplier invoice, expense, petty-cash, cash-flow or tax models/routes. P&L and balance sheet remain explicitly provisional; department attribution is incomplete. The department movement endpoint was added in the continuation below. The broader feature-by-feature findings and exact paths are in [`FIN_CODE_LEVEL_INSPECTION_REPORT.md`](../intern-3/FIN_CODE_LEVEL_INSPECTION_REPORT.md).

Evidence available from the immediately preceding run at this same code HEAD: **137 backend tests passed across nine app targets** against disposable loopback PostgreSQL; the frontend suite reported **187 passed across 43 files**. These tests do not verify the missing workflows, full cross-module reconciliation, or hospital policy acceptance.

The worktree already contained the Finance core changes from the previous FIN task: account hierarchy validation, fiscal years/periods, journal submit/approve/reject, reversal, immutable-posting migration 0004, GL/TB calculations, Finance accounting UI and tests. Existing developer changes in `docker-compose.yml`, `infra/nginx/default.conf`, and `.dockerignore` were present and preserved. Migration 0004 was not applied. The original completion report and tracker classified Finance as partial.

## Traceability matrix

| Requirement | Existing implementation/evidence | Current status | Remaining proof or work |
|---|---|---|---|
| Finance dashboard | `FinanceDashboardView` and Finance workspace summary cards. Revenue/expense from posted lines; unsupported cash/AR/AP is null/unavailable. | IMPLEMENTED_NOT_TESTED | Run PostgreSQL/API tests; add source-backed cash, AR/AP and invoice measures after contracts. |
| Chart of accounts | Hospital-scoped CRUD, hierarchy checks, code uniqueness, classification/description/normal-balance metadata, activation and posting lifecycle. | IMPLEMENTED_NOT_TESTED | Run DB/API tests; ensure approved taxonomy/numbering before enforcing classification policies. |
| Fiscal years | `FiscalYear`, lifecycle services/views/routes; migrations 0004 and 0007. | IMPLEMENTED_NOT_TESTED | PostgreSQL migration and concurrency tests. |
| Periods | `FinancialPeriod` with legacy nullable FY relation, linked/unlinked overlap checks under hospital lock, edit/close routes. | IMPLEMENTED_NOT_TESTED | Linked/unlinked overlap, concurrent writes, close audit test. |
| Journals | Header/lines, Decimal(18,2), balanced posting, filters and workflow. | IMPLEMENTED_NOT_TESTED | Runtime tests; complete journal drilldown/pagination and add dashboard/report linkage. |
| Maker-checker | Server checks and new granular `journal_entry:submit/approve/reject/release/reverse` catalog entries. Role grants remain explicit. | IMPLEMENTED_NOT_TESTED | Verify grants through approved isolated IAM fixture. |
| Reversal | Exact-opposite linked reversal draft and reason in `services.py`, migration 0004. | IMPLEMENTED_NOT_TESTED | Test duplicate/concurrent reversal and audit in isolated PostgreSQL. |
| DB integrity | Posted-entry workflow/immutability in migration 0004; same-hospital journal/account/cost-centre checks in migration 0006. | IMPLEMENTED_NOT_TESTED | Execute direct insert/update/delete/reassignment/scope SQL tests in PostgreSQL. |
| General ledger | Posted-only lines, hospital scope, date/period/FY/reference filters, normal-balance movement, opening/running/closing balances and journal IDs in `views.py`. | IMPLEMENTED_NOT_TESTED | Verify paging and ledger-to-journal drill-down at runtime. |
| Trial balance | Posted-only balances, period/FY/date/type filters, difference and separately permission-gated CSV export. | IMPLEMENTED_NOT_TESTED | Execute reconciliation/export tests on isolated PostgreSQL. |
| P&L and balance sheet | Provisional posted-movement endpoints and report cards; both state that opening balances are incomplete. | IMPLEMENTED_NOT_TESTED | Confirm classifications/opening-balance policy before producing complete financial statements. |
| Finance audit history | Read-only paginated FR-FIN endpoint scoped through active-hospital Finance resource IDs. | IMPLEMENTED_NOT_TESTED | Verify audit query and data-scope permissions in isolated tests. |
| Cost centres and department report | Hospital-scoped cost centres optionally link posted journal lines to same-hospital departments. New `DepartmentRevenueExpenseView` reports posted revenue/expense from explicit links and preserves unlinked amounts as unattributed. | PARTIALLY_IMPLEMENTED; new endpoint API tests passed 2/2 on isolated loopback PostgreSQL | Allocation/required-attribution policy and reconciliation remain blocked; no allocation is inferred. |
| Receipt/payment/contra vouchers | No Finance-owned voucher model/API found; PAY owns operational transactions. | BLOCKED | Define accounting-side reference workflow only after PAY/BIL ownership and mapping contract approval. |
| AR | No Finance AR subledger or allocation records found; BIL/PAY ownership contracts unavailable. | BLOCKED | Obtain canonical invoice/payment contracts and reconciliation policy. |
| AP/suppliers | No Finance AP supplier invoice subledger found; procurement ownership contract unavailable. | BLOCKED | Obtain approved supplier/invoice contracts and tax policy. |
| Expenses/petty cash | No Finance-owned workflow found. | BLOCKED | Build configurable foundation after approval limits/categories and account mapping are defined. |
| Bank reconciliation | Hospital-scoped bank reference; exact-file replay idempotency; CSV row preservation; exact date/amount/direction matching to posted journal lines; reasoned reconciliation, audit, and DB scope/history protections. No external bank connectivity or automatic matching. Without a bank-provided unique transaction ID, overlapping imports cannot be safely deduplicated at row level. | IMPLEMENTED_UNVERIFIED | PostgreSQL import/matching/reconciliation regressions passed. Hospital bank statement convention remains POLICY_PENDING; concurrency/API/security tests remain. |
| Cash flow/tax | No FIN statement or tax report found. | BLOCKED | Requires cash-flow classifications and jurisdiction-approved tax rules. |
| Finance audit history | Sensitive writes call `record_audit_event`; new read-only view filters FR-FIN events to active-hospital Finance resource IDs. | IMPLEMENTED_NOT_TESTED | Verify audit query and scope through isolated tests. |
| OpenAPI | Finance live URL patterns have entries in the static YAML; new routes, filters, workflow schemas and permissions were added. | STATICALLY_REVIEWED | Validate all method/schema/status details against runtime-generated schema when startup environment is approved. |
| Integration | INS/GOV settlement outbox and PRL batch posting exist; BIL/PAY/PRO posting contracts are absent. | PARTIAL | Preserve idempotency and fail-closed behavior; no duplicate operational source records. |
| Frontend workspace | Finance Accounting covers COA, FY/periods, journals/workflow, dashboard, GL, TB, provisional P&L/BS, audit history and cost-centre master. | IMPLEMENTED_NOT_TESTED | Add journal-line cost-centre selection after attribution approval; complete operational workflows and interactions. |

## Baseline repository files inspected

`backend/apps/finance/models.py`, `serializers.py`, `services.py`, `views.py`, `urls.py`, `tests.py`, `tasks.py`, `migrations/0001_initial.py`, `0002_immutable_posted_journals.py`, `0003_financepostingmapping.py`, `0004_finance_lifecycle.py`; `frontend/src/features/payments/FinanceWorkspace.tsx`, `FinanceJournalPanel.tsx`, `FinanceAccountingWorkspace.tsx`, `FinanceAccountingWorkspace.test.tsx`; `frontend/src/features/iam/portals.ts`, `WorkspaceView.tsx`; `contracts/openapi/nextcare-v1.yaml`; `docs/fr-finance.md`; `docs/finance/FIN_IMPLEMENTATION_PROGRESS_TRACKER.md`; `backend/apps/common/audit.py`; IAM permissions model and seed catalog.
## Voucher capture continuation — 2026-12-19

| Requirement area | Current evidence | Status / boundary |
|---|---|---|
| Receipt voucher draft capture (FR-FIN §4.3(G)) | `FinanceReceiptVoucher`, draft API/services, audit, idempotency, UI and tests | PARTIAL — unposted draft only; recognition, numbering, source linkage, approval and posting remain pending. |
| Payment vouchers | No Finance model, API or UI workflow | NOT IMPLEMENTED / POLICY_PENDING — mappings, AP semantics and source contracts required. |
| Contra vouchers | No Finance model, API or UI workflow | NOT IMPLEMENTED / POLICY_PENDING — eligible cash/bank classifications and role policy required. |

## Payment and Contra Voucher Draft Capture (2026-12-19)

- Payment draft capture is implemented at `/api/v1/finance/payment-vouchers/` and `/api/v1/finance/payment-vouchers/{voucher_id}/`; Contra draft capture is implemented at `/api/v1/finance/contra-vouchers/` and `/api/v1/finance/contra-vouchers/{voucher_id}/`. List/create and detail/PATCH use existing Finance workspace grants, hospital scope, paginated listing, audit history, and create idempotency. OpenAPI paths and schemas are present.
- Both resources are DRAFT-only. Payment records capture payee, date, positive INR Decimal(18,2), optional active same-hospital Procurement Supplier and Finance cost centre, and an existing payroll-compatible mode descriptor. Contra records capture date, positive INR Decimal(18,2), and either both unassigned bank references or two distinct active same-hospital registered bank accounts. The latter do not create a cash account taxonomy or imply an executed bank transfer.
- Finance migration `0012_payment_contra_voucher_drafts.py` adds the tables, check constraints, indexes, protected foreign keys, and PostgreSQL guards against status/currency/lifecycle changes, deletion, and invalid cross-hospital references. It depends on Finance `0011_receipt_voucher_drafts` and Procurement `0003_purchasereturnline_inventory_batch_id_and_more`. Migration drift check found no model changes missing from migrations. The migration was exercised only through pytest migrations against the disposable loopback PostgreSQL test database; no shared database was accessed.
- Backend: `python -m pytest apps/finance/tests.py -k 'payment_voucher or contra_voucher or receipt_voucher' --basetemp 'C:\Users\black\AppData\Local\Temp\nextcare-finance-voucher-combined-20261219' --tb=short -q` from `backend`, using `..\.venv\Scripts\python.exe` and `config.settings.test` with `DATABASE_URL` targeting `127.0.0.1:55441`: **38 passed, 55 deselected in 545.46s**. Separate Contra run: **13 passed, 80 deselected in 302.62s**.
- Frontend: the four focused Payment, Contra, Receipt, and accounting workspace suites passed **19/19**. Scoped ESLint and Prettier passed. OpenAPI YAML parsed (754 paths). Django system check and `makemigrations finance --check --dry-run` passed; scoped Ruff passed using the repository `.venv`; `git diff --check` passed.
- No workflow for submit, approval, journal generation/posting, GL integration, payment execution, bank transfer, attachments, cash accounts, or policy-derived mappings was added. Finance remains PARTIAL and is not accepted/release-ready. Voucher numbering, approval/role matrix, payment policy, account taxonomy/mappings, period assignment, evidence/retention requirements, and eligible contra/payment classifications remain POLICY_PENDING.
- No dependencies were installed, no Git write operation was run, and no application runtime was started for this work. Preserve all existing user and developer changes.
