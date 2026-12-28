# FIN Phase 7 — Updated Repository Baseline

**Inspection date:** 2026-12-17

**Verdict: PARTIALLY PASSED — repository identity and source baseline verified; requirement, database, and full-suite evidence remain incomplete.**

This report records a read-only inspection of the current local checkout and non-database checks. It is not Finance acceptance, does not establish the current GitHub branch tip, and does not re-verify any database records.

## 1. Repository identity and Git state

- Repository root: `D:\lakshmi_kishore_hospitality`.
- `origin` fetch and push URL: `https://github.com/ishthiyaqbaig/lakshmi_kishore_hospitality` (matches the requested repository).
- Branch: `feature/finance-hrms-integration`.
- HEAD: `44ef87b1d395bd7c27d5eecf8bf9c67128c88187` — `44ef87b Repair nursing demo department grants`.
- No fetch, pull, or other remote-tip check was performed; identity means the local remote URL and checkout were verified.
- Initial status was dirty. Initial `git diff --check` passed. There were no staged changes (`git diff --cached --stat` empty).
- Final status retains the pre-existing modified and untracked files listed below; the only new path is this report. No existing file was edited by this Phase 7 inspection. `git diff --check` passed after report creation.

Modified paths at entry and exit:

`backend/apps/finance/{models.py,serializers.py,services.py,tests.py,urls.py,views.py}`, `docs/fr-finance.md`, and `frontend/src/features/payments/{FinanceJournalPanel.tsx,FinanceWorkspace.test.tsx,FinanceWorkspace.tsx}`.

Untracked paths at entry and exit:

`.vite-cache/`, `backend/apps/finance/management/`, Finance migrations `0004`–`0009`, `docs/finance/` (including prior FIN work), `docs/fr-finance-demo.md`, and `frontend/src/features/payments/{FinanceJournalPanel.test.tsx,FinanceSubledgerPanel.test.tsx,FinanceSubledgerPanel.tsx}`. Existing ignored Python cache files and local environments were left untouched. The report itself is newly added under the already-untracked `docs/finance/` directory.

## 2. Requirements and ownership baseline

The prompt names the revised Intern 3 allocation dated 17 December 2026, Revision 2, and the BRD/FRD/SRS as requirements inputs. Those source documents are not present in the inspected checkout. `docs/fr-finance.md` also records the original detailed FR-FIN source document as unavailable. Repository references to a hospital DOCX do not mean that document exists here. Consequently, this report can confirm the prompt's ownership statement, but cannot validate it against the official allocation or certify official requirement IDs.

Per the supplied Phase 7 brief, Intern 3 leads FIN, INS, GOV and RPT, and verifies connected BIL, PAY, HR, ATT and PRL. This inspection covers FIN only and changes no module implementation. FIN traceability uses explicitly local identifiers such as `FIN-LOCAL-001` in [FIN_REQUIREMENT_TRACEABILITY.md](FIN_REQUIREMENT_TRACEABILITY.md); these are not represented as official SRS IDs.

## 3. Repository layout and implementation locations

Top-level project areas include `backend/`, `frontend/`, `docs/`, `contracts/`, `infra/`, `scripts/`, `tests/`, `.github/`, and local `.venv/`, `.ruff_cache/`, and `.vite-cache/` directories. The working tree also contains root-level configuration, package manifests and Compose files.

- Backend: `backend/`, Django 5.2 and Django REST Framework; Finance app is `backend/apps/finance/` and is registered in `backend/config/settings/base.py`.
- Frontend: `frontend/`, React 19, TypeScript and Vite; Finance UI is under `frontend/src/features/payments/` (`FinanceWorkspace.tsx`, `FinanceJournalPanel.tsx`, `FinanceSubledgerPanel.tsx`).
- API mount: `backend/config/urls.py` includes Finance at `/api/v1/finance/`; routes are defined in `backend/apps/finance/urls.py`.
- Shared browser API client: `frontend/src/lib/api/client.ts`; Finance-specific wrappers are in `frontend/src/features/payments/api.ts`.
- Database: PostgreSQL configured in `backend/config/settings/base.py` from `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, and `POSTGRES_PORT`.
- Finance migrations in the checkout: `0001_initial.py` through `0009_invoice_lines.py`. Migrations `0004`–`0009` are pre-existing untracked user work and were neither changed nor applied.
- CI configuration: `.github/workflows/ci.yml` and `.github/workflows/ci-owned-scope.yml`. Backend pytest configuration: `backend/pytest.ini`; Finance tests: `backend/apps/finance/tests.py`. Frontend Vitest tests are co-located in `frontend/src/features/payments/` and elsewhere under `frontend/src/`.
- Existing FIN reports and design notes are in `docs/finance/`; the Phase 3 reconciliation evidence is summarized in `FIN_AR_AP_TEST_REPORT.md`, and the prior acceptance and environment history is in `FIN_IMPLEMENTATION_ACCEPTANCE_REPORT.md` and `FIN_PHASE6_TEST_ENVIRONMENT.md`.

## 4. FIN implementation comparison

The local checkout contains the Finance implementation previously described in Phase 6. This is a source comparison against the current local files, not against an independently fetched GitHub revision.

| Capability | Current source status | Evidence / limit |
| --- | --- | --- |
| Chart of accounts and mappings | Present, partial | `models.py`, `serializers.py`, `views.py`; hospital-scoped account APIs and explicit posting mappings exist. Specialized approved classifications and a full hierarchy workflow are absent per `FIN_ARCHITECTURE.md`. |
| Fiscal periods | Present, partial | Finance models/services and period routes in `urls.py`; period checks are in posting services. Full overlap/close acceptance remains a test gap listed in traceability. |
| Double-entry journals and posted-history safeguards | Present | `services.py` posting and reversal paths, immutable posted journal model safeguards in `models.py`, and migrations `0002_immutable_posted_journals.py` / `0004_journalentry_reversal.py`. Static source inspection only. |
| General Ledger, Trial Balance, P&L, Balance Sheet | Present, partial | Finance views/routes and `FIN_API_REFERENCE.md`; reports use posted journals. Cost-centre breakdown, some classifications and export are absent. |
| Receipt, payment and contra vouchers | Present | `FinanceVoucher`, service/view paths and API routes. Voucher reversal is gated on active allocation reversal according to `services.py` and `FIN_AR_AP_TEST_REPORT.md`. |
| AR/AP invoices and allocations | Present, partial | Receivable/payable invoice and allocation models, invoice line model, subledger routes, UI and tests. Secure invoice documents, tax, PO/GRN matching, and a posted credit/cancellation workflow are absent (`FIN_AR_AP_API.md`). |
| Reconciliation | Present, partial | Reconciliation endpoint and UI disclose mapped control, subledger, unallocated voucher and difference amounts. No current database was read in this phase. |
| Audit history | Present | Finance posting/allocation paths call audit integration; tests include audit rollback/reversal coverage. Runtime behavior not executed against PostgreSQL here. |
| Finance permissions | Present, partial | Scoped Finance view permission checks and route permission tests are present. This phase did not exercise a database-backed permission matrix. |
| Idempotency and concurrency | Present, partial | Allocation key uniqueness and row locks appear in model/view paths; regression tests exist. PostgreSQL execution and true concurrent database behavior remain unverified here. |
| Expenses, petty cash, cost centres, bank reconciliation, cash flow and tax | Not found / not implemented | Explicitly absent from Finance models and workflows in `FIN_ARCHITECTURE.md`, traceability and prior acceptance report. Tax and accounting policy need owner decisions. |

## 5. Financial safeguards review

Source inspection found the following controls and corresponding tests in `backend/apps/finance/tests.py`:

- Journal posting totals and account/hospital scope are validated in `services.py`; period and account rows are locked on posting.
- Posted journal and voucher models reject edits/deletes through normal model operations; immutability migration `0002` adds database protection for posted journals.
- Posting mappings are explicit and required by journal/invoice/settlement flows; missing mappings fail closed in service code.
- Posting validates an open period. Reversal creates a linked journal, with source journal preserved; service paths use transactions and row locks.
- Allocation API checks posted voucher/invoice, side, party, outstanding amount, and idempotency payload; locks the voucher, invoice and existing allocation rows. Database uniqueness constraints support idempotency.
- Finance views apply authentication, permission and hospital-scoped access checks.

These are code-level findings backed by tests present in source. Since PostgreSQL tests were not executed in this phase, these safeguards are **not runtime acceptance evidence**. The collection output includes 37 Finance tests, including maker-checker for AP, posted invoice immutability, allocation limits, mismatched idempotency reuse, allocation reversal/reconciliation, permission coverage and concurrency scenarios.

No isolated confirmed code defect was found during this baseline review. No code change is proposed.

## 6. AR/AP historical exceptions

The checked-in [FIN_AR_AP_TEST_REPORT.md](FIN_AR_AP_TEST_REPORT.md) contains a prior database inspection report. It records the old `SYN-ALLOC-DIAG` over-allocation as a duplicate seed allocation created by the former direct ORM initializer path, and reports that the extra allocation was reversed through the audited API while retaining its history. It also records the initializer change to select named same-party fixtures, validate balances and audit/idempotently create allocations.

That same historical report records (after its correction) posted AR invoices INR 8,400.00, active allocations INR 900.00, outstanding INR 7,500.00; receipt vouchers INR 1,150.00, allocated INR 900.00, unallocated INR 250.00. AP invoices INR 3,850.00, active allocations INR 1,000.00, outstanding INR 2,850.00; payment vouchers INR 1,250.00, allocated INR 1,000.00, unallocated INR 250.00. Customer and supplier advances were separately held at INR 250.00 credit and INR 400.00 debit. It reports AR GL Dr INR 82,250.00 against net subledger INR 7,250.00 (difference INR 75,000.00), and AP GL Cr INR 22,600.00 against net subledger INR 2,600.00 (difference INR 20,000.00).

It identifies the historical journal rows as:

- `DEMO-JE-0002` / `DEMO-SERVICE-001`, UUID `4946adce-122b-4b9a-9516-bae8f6de25ad`, dated 2026-12-17 in `DEMO 2026 illustrative open period`: Dr `DEMO-AR` INR 125,000.00 / Cr `DEMO-REV` INR 125,000.00; illustrative GL-only service revenue, no matching invoice, not an opening balance.
- `DEMO-JE-0003` / `DEMO-RECEIPT-001`, UUID `d99c40c9-df23-4737-9080-14c56ce2ab39`, same date/period: Cr `DEMO-AR` INR 50,000.00 / Dr `DEMO-BANK` INR 50,000.00; illustrative GL-only receipt, no matching Finance receipt/subledger record, not an opening balance.
- `DEMO-JE-0005` / `DEMO-PAYABLE-001`, UUID `496c19b0-a051-4212-9a68-a95c1246a9f2`, same date/period: Cr `DEMO-AP` INR 20,000.00 / Dr `DEMO-SALARY` INR 20,000.00; illustrative GL-only supplier payable, no matching invoice. Report also notes its debit account differed from the seed's `DEMO-ADMIN` mapping.

**Phase 7 status: unverified historical evidence.** No database connection, query, initializer execution, or persisted record read was performed in this phase. Do not represent those amounts as the current database balance. Do not change the journals or create matching invoices absent Finance owner-approved treatment. The historical report requires Finance approval for disposition/reclassification and mapping treatment.

## 7. Seed initializer, integrations, and governance

The source initializer `backend/apps/finance/management/commands/seed_finance_demo.py` defines `DB_NAME = "nextcare_fin_demo"`, rejects `NEXTCARE_ENVIRONMENT=production`, and checks the database and loopback port (55434) before initialization. It uses named synthetic data, deterministic allocation idempotency, and grants the dedicated `R-FIN-LOCAL-DEMO` role; source comments and prior reports state that it does not alter shared Accountant grants. This phase only inspected source. It did **not** execute the command or verify its behavior against a live DB, so database-level idempotence and role grants remain unverified for the current environment.

Integration boundaries from `FIN_INTEGRATION_CONTRACTS.md` and source:

- **Payroll:** Finance posting service consumes configured payroll accounting batches and posts a source-referenced journal; explicit mappings and a uniquely resolvable hospital are prerequisites.
- **Insurance/Government schemes:** settlement outbox consumers and persisted settlement sources exist, require explicit mappings/open periods, and retain retry behavior for missing setup.
- **Procurement/AP:** handoff contract exists but Finance consumer is not active; source configuration and Finance mapping/acknowledgment lifecycle need owner authorization.
- **Billing and Payments/refunds:** no approved Finance accounting event/mapping contract was found in inspected files; do not add postings until source owners approve one.
- **Inventory:** no approved Inventory-to-Finance posting contract/mapping was established by this inspection; treat as unresolved and obtain the Inventory/Finance owner contract before integration.

Integration documents require explicit mappings, idempotency and audit; successful live delivery/transaction boundaries were not exercised. The Phase 6 policy register documents Finance, IAM, FIN/API, secure document service and source-module owner decisions required for an exception register, secure evidence uploads, tax, and shared-module contracts. No exception-register model, API or permission binding was found.

## 8. Python, PostgreSQL, and test readiness

- CI selects Python 3.11 (`.github/workflows/ci.yml`, `ci-owned-scope.yml`); README specifies Python 3.11.9; Ruff targets `py311`. No explicit `requires-python`, `.python-version` or `runtime.txt` was found. Current checkout `.venv` uses Python 3.14.4, so checks below do not establish CI-version parity. No interpreter or dependency was installed or changed.
- PostgreSQL settings derive connection values from the environment. The prior Phase 6 environment guide records PostgreSQL on loopback but authentication blocked (`fe_sendauth: no password supplied`), with no authorized isolated DB configuration. This Phase 7 did not retry credentials or connect to a database. Database tests, live reconciliation, migration-history validation, and demo seed verification are blocked pending a test-only DB role/configuration that cannot access shared or production data.
- Test frameworks: backend pytest + pytest-django, configured at `backend/pytest.ini`; frontend Vitest + Testing Library. `backend/apps/finance/tests.py` collection: **37 collected, 0 executed, 0 passed, 0 failed, 37 not executed**. Collection is not test execution.

Commands run from the current checkout:

| Check | Result |
| --- | --- |
| `.venv` Django `manage.py check` | Passed; no issues. |
| Ruff on `backend/apps/finance` | Passed. |
| `compileall -q apps/finance` | Passed. |
| `pytest apps/finance/tests.py --collect-only -q` | 37 collected; no assertions run. |
| Focused Finance Vitest files (journal, subledger, workspace) | 3 files, 13 tests passed. JSDOM emitted its existing unsupported navigation diagnostic. |
| ESLint on `frontend/src/features/payments` | Passed. |
| Prettier check on `src/features/payments/**/*.{ts,tsx}` | Failed: formatting warnings in `api.ts`, `FinanceWorkspace.test.tsx`, `FinanceWorkspace.tsx`, `PaymentShared.tsx`, `paymentUtils.ts`. No formatter was run in write mode. |
| Full frontend Vitest suite | Failed: 38 files, 165 tests total; 36 files/161 passed, 2 files/4 tests failed. Failures: two login routing assertions in `src/app/App.test.tsx` could not find the expected Next Care link, and two Administration workspace assertions in `src/features/administration/AdministrationWorkspace.test.tsx` (including missing `master_data`). These are outside the FIN feature. |
| `npm run build` | Passed TypeScript and Vite production build (1,707 modules); Vite reports the existing large-chunk warning. |
| `git diff --check` | Passed at entry and after report creation. |

`makemigrations --check` / migration-history checks were not run in this phase because the configured PostgreSQL authentication is unavailable; no migration was applied. Browser testing was not run, as the Phase 7 brief explicitly excludes it.

## 9. Remaining FIN scope and approvals

Current source/doc baseline marks these incomplete: expenses, petty cash, cost centres, bank reconciliation, cash flow and tax reporting; approved Billing/Payments and Procurement posting consumers; secure document uploads; some account/period acceptance coverage; and finance exception governance. Existing AR/AP also lacks PO/GRN matching, tax and posted credit/cancellation workflow. Do not treat local workflow descriptions as approval for accounting policy.

Before implementation, obtain: Finance owner approval for expense categories/limits, tax and control-account policies, legacy journal disposition, period rules and exception decisions; IAM approval for any decision permissions and bindings; relevant source owners' approval for Billing, Payments, Procurement, Inventory or Payroll contracts; and document service owner approval for secure evidence/file retention. No permission or shared module change is authorized by this report.

## 10. Prioritized Phase 8 recommendations

1. **Environment and integrity evidence:** provision the isolated test-only PostgreSQL config and CI-aligned Python 3.11 environment without using a shared/demo database; execute the existing 37 Finance tests and migration consistency checks.
2. **Resolve evidence and approvals:** have Finance review the historical AR/AP exception journals and authorize treatment; re-read persisted reconciliation only from the expressly authorized isolated demo database, retaining all posted history.
3. **Close approved core gaps:** prioritize expense/petty cash, cost centre, bank reconciliation and cash-flow requirements only after Finance policy and master-data ownership are defined; add tests and permissions with each approved contract.
4. **Complete integrations:** agree versioned event, mapping, idempotency, retry, reversal and audit contracts with Billing, Payments, Procurement and Inventory owners; validate Payroll/settlement live flows in isolated tests.
5. **Policy-dependent reporting/governance:** obtain approved tax rules and exception-register decision authority before schema, permissions or UI work.
6. **Acceptance quality:** address the current non-FIN full frontend test failures and payments-directory formatting status with the owning teams; then run the full supported-version validation and browser workflow when authorized and available.

## 11. Safety confirmation and documentation change

No database was accessed; no credentials or patient data were displayed; no financial record or migration was changed/applied; no dependency was installed; no branch switch, fetch, reset, clean, stash, commit, push or merge occurred; and no other module was modified. Existing dirty/untracked files remain present. This report is the only Phase 7 source/documentation file added. The frontend build wrote to the ignored `frontend/dist/` output directory.
