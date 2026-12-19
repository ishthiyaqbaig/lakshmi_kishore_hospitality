# FR-FIN Requirement Traceability

**Baseline:** `integration/full-stack-44-modules` at `146260185386461fb0d039c95f856ecb8ad63ed8` (2026-12-18). The branch was already two commits behind its configured origin.
**Source limits:** The supplied FIN master prompt and checked-in Finance documentation were available. The official hospital SRS and Intern 3 allocation PDF were not available; the user approved proceeding on supplied criteria and leaving policy-dependent items blocked.
**Evidence rule:** A source file alone is not runtime evidence. Covered Finance PostgreSQL cases ran against the approved isolated disposable test database. Requirements outside those tests, including concurrency stress and full API authorization, remain unverified or blocked.

## Baseline before this continuation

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
| Cost centres | Configurable hospital-scoped cost-centre master linked optionally to same-hospital department; journal-line reference is nullable. | IMPLEMENTED_NOT_TESTED | Departmental reporting/required attribution remain blocked pending owner allocation rules. |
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
