# FR-FIN implementation and acceptance report

**Inspection baseline:** 2026-12-17  
**Repository:** `D:\lakshmi_kishore_hospitality`  
**Branch:** `feature/finance-hrms-integration`  
**HEAD at inspection:** `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`  
**Scope:** Finance & Accounting (FR-FIN) only. This report preserves and evaluates the pre-existing dirty Finance changes; it does not treat their presence as proof of correctness.

## Verdict

**INSUFFICIENT EVIDENCE for full FR-FIN acceptance; current implementation is PARTIALLY INTEGRATED.** In this pass, the Finance overview was corrected to calculate posted AR/AP invoice balances from persisted invoice and active-allocation rows. Several operational and report areas remain unimplemented; some depend on owner-approved classifications or source contracts. The official SRS and task allocation source documents were not found in this checkout, and the current PostgreSQL connection remains unavailable. No claim of full runtime, production, or browser acceptance is made.

This report records the Phase A baseline and subsequent safe FIN-only progress. Existing dirty and untracked files were inspected before editing and preserved; changes in this pass are limited to the Finance dashboard, its tests, Finance documentation, and this report.

## Source-of-truth review

Repository search found no NextCare SRS, Intern Task Allocation document, FR-FIN BRD/FRD, or complete canonical Finance mapping register. The repository contains `docs/fr-finance.md`, Finance-local API/workflow/approval/traceability documents, and `contracts/openapi/nextcare-v1.yaml`. The local Finance documentation itself says the original ERP DOCX and detailed FR-FIN specification are absent (`docs/fr-finance.md`, final paragraph). Therefore the only exact feature inventory available for this review is the developer-provided FR-FIN request, recorded below under local IDs `FIN-LOCAL-*`; these IDs are not presented as official SRS identifiers.

Relevant inspected sources include:

- Backend: `backend/apps/finance/models.py`, `serializers.py`, `views.py`, `services.py`, `urls.py`, `tests.py`, `tasks.py`, `management/commands/seed_finance_demo.py`, and migrations `0001`–`0009`.
- Frontend: `frontend/src/features/payments/FinanceJournalPanel.tsx`, `FinanceSubledgerPanel.tsx`, `FinanceWorkspace.tsx`, `api.ts`, and their colocated tests.
- Routing and contracts: `backend/config/urls.py`, `frontend/src/app/App.tsx`, `contracts/openapi/nextcare-v1.yaml`.
- Local Finance references: `docs/fr-finance.md`, `docs/fr-finance-demo.md`, `docs/finance/FIN_ARCHITECTURE.md`, `FIN_API_REFERENCE.md`, `FIN_AR_AP_API.md`, `FIN_AR_AP_WORKFLOWS.md`, `FIN_ACCOUNTING_WORKFLOWS.md`, `FIN_INTEGRATION_CONTRACTS.md`, `FIN_POLICY_APPROVAL_REGISTER.md`, `FIN_REQUIREMENT_TRACEABILITY.md`, `FIN_TEST_REPORT.md`, and `FIN_AR_AP_TEST_REPORT.md`.

## Existing implementation assessment

The Finance Django app is mounted under `/api/v1/finance/` (`backend/config/urls.py:87`). Its URL table includes accounts, fiscal periods, journals, vouchers, ledger, trial balance, P&L, balance sheet, payroll posting, and a generic subledger resource (`backend/apps/finance/urls.py:24-87`). `FinanceScopedView` requires authenticated users, a Finance workspace grant, and `PortalPermission`; its hospital scope is taken from the active workspace grant (`backend/apps/finance/views.py:88-94`). The account list query filters by hospital (`views.py:104-108`); account parents are also checked against that hospital (`views.py:154-160`).

Persisted Finance entities include hospital-owned accounts, mappings, periods, journal entries/lines, vouchers, debtors, receivable/payable invoices, invoice lines, and allocations (`models.py:39-76`, `79-136`, `139-253`, `254-322`, `335-493`, `494-595`, `598-670`). The core posting service creates balanced journal/voucher postings and writes audit events (`services.py:218-307`, `314-482`); period close checks for unresolved draft journals/vouchers (`services.py:577-603`). Current models do not include expense claims, petty-cash transactions, cost centres, bank statement/reconciliation records, tax configuration, or cash-flow classification.

Finance-specific frontend is mounted within `FinanceWorkspace` (`frontend/src/features/payments/FinanceWorkspace.tsx:906-908`). `FinanceJournalPanel` calls account, period, journal, posting-mapping, voucher and dashboard APIs (`FinanceJournalPanel.tsx:206-216`) and provides account, period, voucher, journal, ledger, trial-balance and P&L/balance-sheet views. It mounts AR and AP panels (`FinanceJournalPanel.tsx:1863-1871`). `FinanceSubledgerPanel` calls invoice, party, ageing, statement, allocation, unallocated-voucher and reconciliation routes (`FinanceSubledgerPanel.tsx:117-130`, `185-201`). It also loads supplier detail from the Finance subledger API (`FinanceSubledgerPanel.tsx:473-488`). Existing component tests use mocked API responses and do not establish backend/frontend runtime integration.

`FinanceWorkspace` also owns the existing Payments portal interaction, including collections and refund activity (`FinanceWorkspace.tsx:442`, `569-587`). That presentation consumes source-owned Payments/Billing workflows; it does not establish an approved Finance GL posting contract for those transactions. `docs/fr-finance.md` explicitly says Billing collections/refunds are not auto-posted without an approved contract.

## Frontend-to-backend endpoint synchronization

The frontend uses the shared `apiRequest`/`list` functions imported by Finance components. HTTP methods and payloads below are visible at the listed component lines. Backend authorization is enforced by Finance views, not just hidden UI controls. Generic subledger resource branches share one handler and select permissions by resource/action in `views.py:1000-1065` and later resource dispatch blocks.

| Feature | Frontend evidence / action | Method and URL | Backend handler | Contract match / status |
|---|---|---|---|---|
| Overview | `FinanceJournalPanel.tsx:206-216,677-725` load/render | GET `/finance/dashboard/` | `FinanceDashboardView`, `urls.py:25`, `views.py:613-687` | Implemented; revenue/expenses from posted lines, AR/AP from posted invoices less active allocations, cash/bank unavailable until classification. OpenAPI finance paths omit dashboard. |
| Chart of accounts | `FinanceJournalPanel.tsx:206,351,563,1363` | GET/POST/PATCH `/finance/accounts/`, `/finance/accounts/{id}/` | `FinanceAccountListCreateView`, `FinanceAccountDetailView`; `urls.py:35-40` | Implemented foundation; account code uniqueness is hospital scoped; hierarchy is parent FK. OpenAPI describes only GET/POST list and PATCH detail; detail GET exists in view. |
| Periods | `FinanceJournalPanel.tsx:207,376,1473` | GET/POST `/finance/periods/`; POST `/finance/periods/{id}/close/` | Period views; `urls.py:41-46` | Implemented foundation; overlap/date safeguards and close checks exist. Close checklist/adjustment queue absent. |
| Journals | `FinanceJournalPanel.tsx:208,318,528,541,580,596` | GET/POST `/finance/journal-entries/`; PATCH detail; POST `post/`, `reverse/` | Journal views; `urls.py:47-66` | Implemented foundation; audit, balanced posting and reversal. OpenAPI omits reverse and detail GET; generated contract appears stale/incomplete. |
| Vouchers | `FinanceJournalPanel.tsx:213,400,424` | GET/POST `/finance/vouchers/`; POST `/{id}/post/` | Voucher views; `urls.py:67-72` | Receipt/payment/contra manual draft and posting are implemented. OpenAPI finance paths omit voucher routes. |
| GL | `FinanceJournalPanel.tsx:467` | GET `/finance/ledger/{account_id}/?period_id&from_date&to_date&page` | `GeneralLedgerView`; `urls.py:73-77` | Implemented, posted lines only, pagination and opening/running balance. No export/cost-centre dimension. OpenAPI omits date/page parameters. |
| Trial balance | `FinanceJournalPanel.tsx:490` | GET `/finance/trial-balance/?period_id&from_date&to_date` | `TrialBalanceView`; `urls.py:83` | Implemented foundation; movement totals and balanced flag. OpenAPI lists path but omits filters/response detail. |
| P&L / Balance Sheet | `FinanceJournalPanel.tsx:500-518` | GET `/finance/reports/profit-loss/?from_date&to_date`; GET `/finance/reports/balance-sheet/?as_of_date` | `ProfitAndLossView`, `BalanceSheetView`; `urls.py:25-30` | Implemented foundation, persisted posted lines; classification and retained earnings limitations remain. OpenAPI finance paths omit both. |
| AR/AP account and invoice list/create | `FinanceSubledgerPanel.tsx:117-130,155,269-276` | GET/POST `/finance/subledger/ar/accounts/`, `ar/invoices/`, `ap/suppliers/`, `ap/invoices/` | `FinanceSubledgerView`; `urls.py:73-77` | Implemented, Finance-owned hospital-scoped entities (supplier master remains Procurement-owned). Not in OpenAPI finance paths. |
| AR/AP invoice detail/actions | `FinanceSubledgerPanel.tsx:600-758` | GET detail; POST approve/reject/submit/post/cancel actions via `/finance/subledger/{resource}/` | `FinanceSubledgerView` | Implemented at code level; maker/checker and action permissions. No official endpoint-specific shared contract. |
| Supplier detail | `FinanceSubledgerPanel.tsx:473-488` | GET `/finance/subledger/ap/suppliers/{supplier_id}/` | `FinanceSubledgerView` supplier branch | Implemented and component test exists; test is mocked. |
| Ageing/statements/allocations/reconciliation | `FinanceSubledgerPanel.tsx:185-201,881-884` | GET `/finance/subledger/{side}/ageing/`, `statements/{party_id}/`, `allocations/`, `unallocated/`, `reconciliation/`; shared reports endpoint | `FinanceSubledgerView` report branches | Implemented API/UI foundation; report pagination/reconciliation tests exist. No committed OpenAPI definitions for these routes. |
| Allocation/reversal | `FinanceSubledgerPanel.tsx:155-163` and action handlers | POST `ar/allocate`, `ap/allocate`, `allocations/reverse` | `FinanceSubledgerView`; allocation services in `views.py:2295-2536` | Implemented with idempotency, balance/party validation, audit, reversal; prior demo seed bypass defect corrected in seed command and regression tests. |
| Payroll / settlements | Not a Finance panel action | POST `/finance/payroll-batches/{id}/post/`; durable INS/GOV outbox consumer | `PayrollBatchPostView`; `services.py:32-190,485-575` | Backend integration foundation only; requires configured mappings and upstream contract/data. |

The committed OpenAPI document contains Finance entries only for accounts, journals, ledger, payroll batch, periods, posting mappings and trial balance (`contracts/openapi/nextcare-v1.yaml:9651-9995`). It omits multiple live Finance routes and does not encode the shared Finance permission semantics. This is an API contract documentation gap, not evidence that the runtime endpoints do not exist. The YAML is a shared canonical artifact; no change is proposed here pending confirmation of its ownership/update process.

### Request, response and persistence contract details

Finance components call the shared `apiRequest` helper directly (`FinanceJournalPanel.tsx:4`, `FinanceSubledgerPanel.tsx:4`); the local `list<T>` helper in `FinanceJournalPanel.tsx:139` unwraps the standard `{data, meta, links}` envelope. Requests use the same-origin authenticated client and backend `FinanceScopedView`/`PortalPermission` (`views.py:88-94`). Concrete schemas are defined in Finance serializers and the local references `FIN_API_REFERENCE.md` and `FIN_AR_AP_API.md`; the shared OpenAPI gap above means not every route's schema is represented in that canonical YAML.

| API helper / action | Query or request payload | Response / serializer | Permission and database effect |
|---|---|---|---|
| `list<T>` / `apiRequest` — accounts | GET filters `search`, `account_type`, `is_active`, `is_postable`, `parent_id`, `ordering`, page/page_size; POST account code/name/type/parent/postable; PATCH selected mutable account fields | `FinanceAccountSerializer`, `FinanceAccountPatchSerializer`; paginated list envelope | `account:view/configure`; reads/writes `FinanceAccount` scoped by hospital; unique hospital/code constraint. |
| `apiRequest` — periods | GET list; POST name, starts/ends dates; close POST has no body | `FinancialPeriodSerializer` | `period:view/configure`; persists `FinancialPeriod`; close service validates draft journals/vouchers and records actor/time. |
| `apiRequest` — journals | GET page/filter; POST entry number, period, date, description/source fields and debit/credit lines; PATCH draft metadata; post POST no body; reverse POST period/date/reason | `JournalEntrySerializer`, nested `JournalLineSerializer`; envelope | `journal_entry:view/create/update/approve`; persists entry/lines and linked reversal; posting service validates balanced totals/accounts/period and audits. |
| `apiRequest` — vouchers | GET optional type/status/page; POST number/type/date/period/counterparty/mode/reference/purpose/amount/debit and credit account IDs; post POST no body | `FinanceVoucherSerializer` | `voucher:view/create`, posting `journal_entry:approve`; persists voucher and linked journal atomically. |
| `apiRequest` — GL/reports | GL filters account path and period/date/page; TB period/date; P&L date/period; BS `as_of_date` | Report dictionaries assembled from posted `JournalLine`/`JournalEntry`; no dedicated typed frontend response schema for all report shapes | `report:view`; read-only hospital-scoped posted journal queries. |
| `apiRequest` — AR/AP invoices | GET page/status/party/date filters; POST party, invoice number/date/due date/description/amount/lines/source; action POST invoice ID plus reason where applicable | `SubledgerInvoiceInputSerializer`, line input serializer; `_invoice_data`/paginated envelope | Separate debtor/AR/AP view/create/submit/approve/reject/release/cancel permissions; writes `DebtorAccount`, invoices and `SubledgerInvoiceLine`, then journal on post. |
| `apiRequest` — allocation/reversal | Allocate: invoice ID, voucher ID, amount, idempotency key; reverse: allocation ID and reason | Allocation ID/amount/reversal result and report envelope | receipt/payment allocate and subledger-allocation reverse permissions; transactionally updates allocation/reversal history and invoice status; original voucher journal stays posted. |
| `apiRequest` — supplier detail/statements/ageing/reconciliation | Supplier or party path; report `side`, `as_of_date`, date/page filters | Supplier detail values; report/statements dictionaries assembled from Procurement supplier and Finance subledger/journal records | supplier invoice view or report view; supplier lookup accepts same-hospital or global active `Supplier`; Finance records are hospital-scoped. |

There is no Finance-specific frontend API module for these Finance routes: the direct helper calls are the API functions. `frontend/src/features/payments/api.ts` is Payments/Billing collection and refund traffic; it is not the Finance GL client. This ownership distinction matters because its responses are not evidence of Finance accounting persistence.

## Workflow verification matrix

| Workflow | Initial state and user action | Backend persistence / control | Current status and missing acceptance |
|---|---|---|---|
| Account | Finance user creates/configures account | Hospital-scoped account and unique hospital/code; accounts used by journal line are protected from rename/reclassification | Partial: no configured subtypes/control/cash classifications; active toggle should be reviewed against posted use. |
| Fiscal period | Authorized user creates period, closes it | Date/overlap validation, closed status, checks draft journals/vouchers, audited close | Partial: no close checklist, reconciliation gating, adjustment workflow, reopen process. |
| Journal | Create draft, edit, post, reverse | Transactional posting, period/account validation, balanced debit/credit lines, immutable posted entries, linked reversal and reason | Partial: no configurable submit/approve queue beyond posting permission; full history/detail UX needs review. |
| Voucher | Create receipt/payment/contra draft and post | Validates same-hospital accounts, account types, open period; posts linked balanced journal | Partial: no approval/cancel workflow for drafts/posted voucher, receipt PDF/attachments. |
| AR | Create debtor/invoice, approve, post, allocate/reverse, report | Invoice lines and totals; creator separation; mapped AR posting; voucher/invoice lock and outstanding caps; idempotency; audit | Partial: no Billing accounting consumer contract or posted credit-note/cancellation workflow. |
| AP/supplier | Select Procurement supplier, create/submit/reject/approve/post, allocate/reverse, report | Finance-owned payable; supplier is existing Procurement record; mapped AP posting; maker/checker; allocation validation and audit | Partial: no Procurement AP consumer approval, PO/GRN matching, tax, secure documents. Supplier detail present. |
| Expense/petty cash | No UI/API/model found | No Finance persistence or posting workflow found | Not implemented; policy/approval limits and categories require Finance owner requirements. |
| Cost centre/department | No Finance dimension found in journal lines | No model/relationship or report dimension found | Not implemented; department attribution source and ownership need approval. |
| Bank reconciliation | No statement/account matching models or APIs found | No bank import/match/reconciliation persistence found | Not implemented; bank classification, tolerances and statement format need approval. |
| Statements | Finance user requests ledger/accounting reports | Reports derive from posted journal lines; date/period filters | Partial: P&L and Balance Sheet foundation exists; Cash Flow absent; retained earnings/account policy remains unresolved. |
| Tax | No Finance tax models/config found | No tax calculation/report persistence | Not implemented; rates, basis and legal treatment require approved tax policy. |
| Billing, Payments, Procurement, Payroll | Source event/handoff is received only under explicit contract/config | Payroll and INS/GOV settlement consumers have explicit mappings; Billing/Payments consumer absent; Procurement AP consumer deferred | Partial/dependency blocked; do not synthesize postings. |

No browser, Playwright, or screenshot check was performed, as instructed. Mocked frontend component tests are not treated as integration evidence.

## FR-FIN traceability and sequential implementation plan

Official requirement IDs beyond `FR-FIN` were unavailable. The following local references track the developer brief and actual evidence. Phase ordering follows the requested sequence; a phase is not marked complete merely because an endpoint exists.

| Local requirement | Scope and existing code evidence | Gap / frontend and backend plan | Dependencies / acceptance condition | Status |
|---|---|---|---|---|
| FIN-LOCAL-001 | Chart of Accounts: `models.py:39-76`; account views/serializer; Finance panel account section | Verify inactive/postable use and parent behavior; add tests for safe activation/deactivation and hierarchy if policies permit | Account classification policy; hospital-scoped API tests; no posted-history mutation | Partial |
| FIN-LOCAL-002 | Fiscal periods: `models.py:110-137`, period views/services | Verify overlap and close behavior; define checklist and adjustment approach without reopening | Finance owner close policy; date boundaries and audit acceptance | Partial |
| FIN-LOCAL-003 | GL and journals: `models.py:139-253`, `services.py:314-482`, panel | Verify all post/reverse, immutability, list/detail, and pagination paths; reconcile OpenAPI coverage | PostgreSQL test access; every post balanced and immutable | Partial |
| FIN-LOCAL-004 | Receipt/payment/contra: `models.py:254-322`, `services.py:218-307` | Verify account pairs, duplicate numbers, repeat posting, history; add display/filters if missing | Voucher numbering and approval policy; unique/atomic post tests | Partial |
| FIN-LOCAL-005 | AR: debtor/invoice/line/allocation models and subledger view | Keep prior allocation correction; verify front/back reports, invoice edit safety, posted cancellation/credit notes | Approved Billing/Payments contract for source-originating invoices/collections | Partial |
| FIN-LOCAL-006 | AP/supplier: payable model and supplier-detail branch | Verify line editing and statement/reconciliation; integrate producer handoff only after owner contract | Procurement contract approval, tax/PO/GRN matching and secure document requirements | Partial |
| FIN-LOCAL-007 | Expenses | No Finance expense model/API/UI found | Define categories, source evidence, workflow and posting rules; then add Finance-owned schema/API/UI/tests | Not implemented; owner policy dependency |
| FIN-LOCAL-008 | Petty cash | No Finance petty-cash model/API/UI found | Cash account classification, replenishment/settlement rules and approval ownership | Not implemented; owner policy dependency |
| FIN-LOCAL-009 | Cost centres | No cost-centre dimension/model found in Finance journal lines | Identify approved department/cost-centre master and transaction attribution before schema/report | Not implemented; master-data owner dependency |
| FIN-LOCAL-010 | Bank reconciliation | No bank statement/reconciliation records or UI found | Define bank account class, supported import/input format, matching tolerance and duplicate identity | Not implemented; owner/bank-format dependency |
| FIN-LOCAL-011 | Trial Balance | `TrialBalanceView`, `/trial-balance/`, panel | Verify openings, balances, filters and pagination; add export only with approved format | Reconciled persisted journals and runtime DB access | Partial |
| FIN-LOCAL-012 | Profit & Loss | `ProfitAndLossView`, account type grouping | Add period semantics and dimensions only if source classification exists | Approved account/subtype, department and reporting-basis policy | Partial |
| FIN-LOCAL-013 | Balance Sheet | `BalanceSheetView`, account type grouping | Verify as-of balances and presentation; do not plug retained earnings | Approved equity/retained earnings and current/noncurrent classification | Partial |
| FIN-LOCAL-014 | Cash Flow | No cash-flow endpoint/view found | Add persisted ledger-derived report after cash/bank account classifications and treatment are approved | Finance owner reporting policy | Not implemented; owner policy dependency |
| FIN-LOCAL-015 | Department revenue/expenditure | No department relation on Finance journal lines | Add only using approved source department references, then filter/report in API/UI | Shared department master/attribution contracts | Not implemented; external/owner dependency |
| FIN-LOCAL-016 | Tax reporting | No Finance tax model/report found | Build supported configuration/report only after tax treatment, rates and source data contract approval | Finance owner and tax/legal policy | Not implemented; approval required |
| FIN-LOCAL-017 | Period close/adjustments | Period close checks drafts in service | Expand checks and create controlled adjustment approval only after policy | Close/reconciliation checklist and adjustment roles | Partial |
| FIN-LOCAL-018 | Journal reversal/audit | Reversal links original entry, stores reason; audit service in services | Verify immutable record, one reversal, audit completeness through tests | Runtime database and permission tests | Implemented foundation; runtime status pending |
| FIN-LOCAL-019 | Billing/Payments integration | Finance docs and integration register report no approved GL event contract | Do not post; specify Finance adapter after source owners approve event and refund/reversal semantics | Billing/Payments owner contract | External dependency blocked |
| FIN-LOCAL-020 | Procurement integration | Producer exposes AP handoff; Finance consumer absent/deferred | Implement consumer only when SystemConfiguration approval and consumer contract are available | Procurement and Finance owner approval | External dependency blocked |
| FIN-LOCAL-021 | Payroll integration | `post_payroll_accounting_batch` consumes explicit component mappings | Verify idempotency/mapping/period tests; no changes to Payroll module | Payroll source contract and configured mappings | Implemented foundation; runtime pending |
| FIN-LOCAL-022 | INS/GOV settlement integration | `consume_settlement_outbox` uses explicit mappings | Read-only dependency audit only; no other-module modifications | Configured hospital mappings, PostgreSQL tests | Implemented foundation; runtime pending |
| FIN-LOCAL-023 | Finance frontend integration | Finance panel plus `FinanceSubledgerPanel`; route mounted in workspace | Cover all supported actions, permission-denied/loading/error/empty states; keep unsupported functions unavailable | Component tests plus API contract/runtime check | Partial |
| FIN-LOCAL-024 | Secure support documents | No shared Finance DocumentFile integration found in inspected sources | Do not add local insecure uploads; implement only against an approved shared secure service | Shared document service availability and access contract | External dependency blocked |

## Database, accounting integrity, access, and history

The current Finance schema uses decimal monetary columns and hospital foreign keys for Finance-owned ledger records; account codes and posting mappings have hospital-scoped uniqueness constraints. Migrations `0004_journalentry_reversal` through `0009_invoice_lines` are present in the preserved working tree and were not created/applied during this inspection. `makemigrations --check --dry-run --noinput` reported no model drift, but Django warned that it could not connect to PostgreSQL to verify migration history. Existing historical `0004`–`0009` files are untracked in Git at baseline and must remain preserved.

Prior persisted demo evidence is carried forward from `FIN_AR_AP_TEST_REPORT.md`; it was not re-read from PostgreSQL during this code inspection. After the audited allocation reversals, the report records: AR posted invoice gross INR 8,400, active allocations INR 900, invoice outstanding INR 7,500, control receipt vouchers INR 1,150, unallocated mapped receipts INR 250, AR control GL debit INR 82,250 and net subledger INR 7,250, leaving INR 75,000 difference. AP posted invoice gross INR 3,850, active allocations INR 1,000, invoice outstanding INR 2,850, control payments INR 1,250, unallocated mapped payments INR 250, AP control GL credit INR 22,600 and net subledger INR 2,600, leaving INR 20,000 difference. Separate customer advance INR 250 and supplier advance INR 400 use separate advance accounts. The prior report traces the residuals to `DEMO-JE-0002`, `DEMO-JE-0003`, and `DEMO-JE-0005`; it identifies the AP debit-account/seed mapping mismatch. These remain Finance owner approval exceptions, not opening balances.

The local acceptance report documents the `SYN-ALLOC-DIAG` duplicate seed allocation, its valid original allocation, two cross-party seed allocations, audited reversal reasons and final voucher unallocated amounts. The initializer was changed to use named same-party invoices, validate active balances, preserve reversed rows and add audit/idempotency evidence. No seed database reset is reported. This baseline does not independently verify the database contents because the current PostgreSQL credentials are unavailable.

### Finance owner approval record: legacy journals

The following are persisted journal details previously read from the isolated demo database and carried forward from `FIN_AR_AP_TEST_REPORT.md`; the database was not accessible for a new read in this pass. All three entries are dated **2026-12-17** in `DEMO 2026 illustrative open period` (2026-01-01 through 2026-12-31). They are synthetic GL-only illustrative entries, not confirmed opening balances and not timing differences.

| Journal ID | Journal number / source reference | Debit and credit lines | Explanation and classification |
|---|---|---|---|
| `4946adce-122b-4b9a-9516-bae8f6de25ad` | `DEMO-JE-0002` / `DEMO-SERVICE-001` | Dr `DEMO-AR` INR 125,000; Cr `DEMO-REV` INR 125,000 | Description: illustrative service revenue. No AR invoice or subledger source record matches it. GL-only illustration; not an opening balance. |
| `d99c40c9-df23-4737-9080-14c56ce2ab39` | `DEMO-JE-0003` / `DEMO-RECEIPT-001` | Dr `DEMO-BANK` INR 50,000; Cr `DEMO-AR` INR 50,000 | Description: illustrative partial receipt. No Finance receipt voucher/subledger source record matches it. GL-only illustration; not an opening balance. |
| `496c19b0-a051-4212-9a68-a95c1246a9f2` | `DEMO-JE-0005` / `DEMO-PAYABLE-001` | Dr `DEMO-SALARY` INR 20,000; Cr `DEMO-AP` INR 20,000 | Description: illustrative supplier payable. No payable invoice/subledger source record matches it. GL-only illustration; not an opening balance. Persisted debit account `DEMO-SALARY` conflicts with the seed mapping/source label `DEMO-ADMIN`. |

The Finance owner can approve one of three treatments for each exception: (1) retain as an explicitly documented GL-only legacy exception, with no subledger match; (2) approve a new, traceable journal reclassification if the account-side mapping is wrong; or (3) approve creation/import of genuine source-side subledger evidence if primary records exist. Option 3 must not be fabricated and may affect customer/supplier balances and aging; option 2 changes current-period account presentation but preserves the posted original journal; option 1 leaves the control reconciliation difference visible. No option should rewrite or delete a posted journal. The AP debit mismatch separately requires approval of the correct expense/asset account and mapping treatment.

### Reconciliation exception register decision

No persistent exception/approval register model or endpoint exists in the inspected Finance schema/routes. A persistent decision record cannot safely be added by reusing `report:view` (read-only reporting) or `journal_entry:approve` (journal workflow): neither permission expressly authorizes a Finance owner to accept/reclassify a reconciliation exception. The requested approval state also has no defined approver role or decision policy, and PostgreSQL access is currently blocked. Therefore this pass does not create an unprotected table or route.

Safe proposal for owner review: a Finance-owned `FinanceReconciliationException` record with exception identifier, hospital, reconciliation side, control account, journal/reference, amount, computed difference, evidence summary, optional source/subledger reference, state (`unmatched`, `pending_approval`, `approved`, `rejected`, `blocked`), decision/reason, deciding user/time, and audit event reference. Read access can use the report permission; decision writes require a dedicated Finance exception decision permission added through the IAM owner, plus a defined Finance owner role. The account/journal/subledger references should be protected foreign keys where records exist, never edits to those records. Acceptance needs duplicate/idempotency rules, audit snapshots, hospital isolation tests, and a migration validated on isolated PostgreSQL. Until the owner defines the decision authority and shared IAM owner approves the permission, the exception remains in this report and existing reconciliation output.

Permission evidence in code: Finance APIs use `IsAuthenticated` and `PortalPermission` (`views.py:88-94`); permission mapping is selected per subledger resource/action (`views.py:1000-1065`); hospital scoping comes from the active Finance workspace. Local API tests cover fine-grained route permissions and hospital isolation, but current DB execution is blocked. Audit events are written for journal/voucher/subledger actions in Finance services/views. Posted journal/invoice/voucher protections exist in model/service paths. Do not regard frontend permission gating alone as authorization.

## Mocks, placeholders, and external dependencies

- Finance component tests stub `apiRequest` with synthetic return objects. They verify rendering/action request shape only, not live integration.
- Demo initializer records are explicitly synthetic and isolated; dashboard response marks synthetic demo classification. They are not production evidence.
- Dashboard AR/AP metrics use persisted posted invoices and active allocations (`views.py:88-112,613-687`); cash/bank remains null with an explicit classification reason. Dashboard outstanding amounts are invoice balances and do not include unallocated voucher balances or assert that control-account reconciliation passes.
- Billing invoice/collection/refund and Payments settlement-to-GL contracts are not approved in Finance docs; no Finance automatic posting should occur without a contract.
- Procurement AP handoff is present as a producer contract but the Finance consumer is documented deferred pending explicit configuration/approval.
- Payroll and INS/GOV posting paths depend on explicit mappings and upstream persisted events.
- No Finance central secure document service was found; uploads remain blocked.
- Official SRS/task-allocation documents and any authoritative Finance approval matrix are absent from this checkout.

## Prioritized issue register

| Issue | Req | Severity | Evidence and actual behavior | Expected behavior / impact | Root cause and ownership | Correction / verification |
|---|---|---|---|---|---|---|
| FIN-I-001 Legacy AR GL-only residual | FIN-LOCAL-003/005/011 | P1 | `docs/finance/FIN_AR_AP_TEST_REPORT.md`; JEs `DEMO-JE-0002` and `0003` affect DEMO-AR with no subledger source | Approved, traceable control-account reconciliation | Synthetic legacy journals; Finance owner | Preserve journals; owner selects approved source evidence, new reclassification journal, or exception acceptance; verify actual PostgreSQL lines. |
| FIN-I-002 Legacy AP GL-only residual and debit mapping conflict | FIN-LOCAL-003/006/011 | P1 | Same report; `DEMO-JE-0005` credits DEMO-AP and persisted debit account disagrees with seed mapping | Approved AP reconciliation and source/account treatment | Historical posted entry and policy; Finance owner | Never edit posted entry; approve correction/exception; verify journal and mapping with Finance owner. |
| FIN-I-003 PostgreSQL runtime verification blocked | All DB-backed requirements | P1 | Test connection: `127.0.0.1:5432`, `fe_sendauth: no password supplied` | Execute Finance tests/migration-history checks on authorized PostgreSQL | Environment access | Provide authorized test DB configuration; rerun pytest and migration checks. No SQLite substitution or Docker access. |
| FIN-I-004 Official FR-FIN source documents absent | All | P1 | Repository search; `docs/fr-finance.md` notes original ERP DOCX/detailed spec absent | Requirement-by-requirement conformance to official IDs | Source documents not in checkout | Supply/locate authoritative docs in workspace; until then use local refs and mark evidence gap. |
| FIN-I-005 Operational Finance workflows missing | FIN-LOCAL-007–010 | P1 | Finance models/views/urls have no expense, petty cash, cost centre, bank reconciliation structures | Persisted, permissioned, audited operational workflows | Finance policy and source classifications absent | Define requirements/policies and sources; phase D implementation with migrations/API/UI/tests after approval inputs. |
| FIN-I-006 Cash flow, department, and tax reports missing | FIN-LOCAL-014–016 | P1 | No corresponding Finance views/routes/models; account and journal lines lack classifications | Reports derived from posted records and approved attribution | Classification, department attribution, tax policies absent | Obtain owner approvals/contracts; fail closed and do not fabricate reports meanwhile. |
| FIN-I-007 Canonical OpenAPI Finance coverage incomplete | FIN-LOCAL-003–006/023 | P2 | Runtime `urls.py:24-87` vs contract Finance paths `nextcare-v1.yaml:9651-9995` | Canonical schema describes all supported methods/payloads/responses/permissions | Shared contract artifact ownership unclear | Reconcile via approved schema generation/update workflow; no shared contract edits made. |
| FIN-I-008 Draft invoice line editing unsupported | FIN-LOCAL-005/006 | P2 | `models.py:553-585` rejects changed existing lines even before posting; subledger permission map has no invoice `UPDATE` action (`views.py:1008-1049`) | Edit draft line detail and total atomically; posted lines remain immutable and changes audited | Conservative immutable-history rule plus shared IAM permission catalog lacks an invoice update permission | Obtain IAM owner approval for a distinct `ar_invoice:update` / `ap_invoice:update`; then implement atomic total recompute and audit snapshots and test draft edits/posting immutability. Do not reuse `CREATE` permission. |
| FIN-I-009 Period close/adjustment controls incomplete | FIN-LOCAL-002/017 | P2 | `services.py:577-603` checks draft journals/vouchers only | Approved close checklist, reconciliation gating, controlled adjustments | Close/adjustment policy missing | Finance owner defines close criteria, roles, and adjustment approval, then implement. |
| FIN-I-010 Supplier detail / document workflow | FIN-LOCAL-006/024 | P2 | Supplier detail route and UI exist (`FinanceSubledgerPanel.tsx:473-488`); secure document service absent | Supplier detail verified; secure file handling only through shared service | Runtime verification and external service | Supplier endpoint component test exists but is mocked; use live test when PostgreSQL/API environment available; defer uploads. |
| FIN-I-011 Report dimensions/export | FIN-LOCAL-011–016 | P2 | GL/TB/P&L/BS foundations omit cost centre, department, cash flow, tax and export | Reports meet approved dimensions and formats | Missing attributed data/policies | Do not infer dimensions; implement after ownership/policy contracts. |

## External module and shared-service integration matrix

| Module/service | Integration requirement | Current Finance implementation | Status | Required dependency/owner action |
|---|---|---|---|---|
| Billing (BIL) | Finalized invoice/credit-note event to AR | No approved Finance posting event or mapping contract; no automatic AR posting | EXTERNAL DEPENDENCY BLOCKED | Billing and Finance owners approve lifecycle, reversals, identifiers and accounting payload. |
| Payments (PAY) | Collection/refund event to Finance journals and AR allocations | Payments workspace displays source collection/refund activity; Finance GL consumer is absent | EXTERNAL DEPENDENCY BLOCKED | Payments and Finance owners approve receipt/refund/reversal contract and allocation identity. |
| Procurement | Supplier invoice/PO/receipt handoff to AP | Producer `AccountsPayableHandoff` and event exist; Finance consumer is deferred/gated | PARTIALLY IMPLEMENTED | Procurement and Finance owners approve consumer/acknowledgment lifecycle and `SystemConfiguration` gate. |
| Payroll (PRL) | Payroll batches mapped to Finance journal entries | Finance consumer posts immutable batches using configured component mappings | IMPLEMENTED FOUNDATION; runtime verification pending | Supply an authorized PostgreSQL test connection and configure hospital mappings. No Payroll changes in scope. |
| Insurance (INS) | Settlement outbox to Finance | Durable consumer exists; explicit component mappings required | IMPLEMENTED FOUNDATION; runtime verification pending | Verify on PostgreSQL with valid approved mappings; no INS changes in scope. |
| Government schemes (GOV) | Settlement outbox to Finance | Durable consumer exists; explicit component mappings required | IMPLEMENTED FOUNDATION; runtime verification pending | Verify on PostgreSQL with valid approved mappings; no GOV changes in scope. |
| IAM | Finance workspace and route-specific permissions | Existing `PortalPermission` and `FR-FIN` permissions protect Finance routes | IMPLEMENTED FOUNDATION | Draft invoice edit and exception decisions need new explicit permissions; obtain IAM owner approval before changing shared catalog. |
| Shared documents | Secure invoice/supporting-file attachment | No Finance integration with a shared secure document service found | EXTERNAL DEPENDENCY BLOCKED | Document service owner must provide approved storage, authorization, scan and retrieval contract. |

## Sequential implementation plan

1. **Phase A — inspection and baseline:** completed at code/document level in this report; source SRS and live PostgreSQL are explicit evidence gaps.
2. **Phase B — core accounting:** inspect/test accounts, period boundary/overlap, journal lifecycle, voucher idempotency, GL and trial balance. Fix only demonstrated Finance-owned defects. Existing foundations are present; runtime verification waits on PostgreSQL.
3. **Phase C — AR/AP:** preserve audited allocation reversals; verify API/service invariants; implement safe draft line edits with an audit-preserving design if implementation can be validated; complete supplier detail and statements. No Billing/Payments or Procurement consumer before approved contracts.
4. **Phase D — operational Finance:** define approved expense, petty cash, cost centre and bank reconciliation requirements and attribution/classifications first. Build Finance-owned schema/APIs/UI and permissions only where policies permit; avoid guessed approval limits or fabricated bank activity.
5. **Phase E — financial reporting:** verify existing TB/P&L/BS; add Cash Flow, department and tax reports only after approved account classifications, retained earnings, source department attribution, and tax policy are available.
6. **Phase F — close and integrations:** add close checklist/adjustment workflow after owner-approved rules; implement only approved Billing/Payments/Procurement/Payroll integration contracts. Existing Payroll/INS/GOV consumers are dependencies to verify, not authorization to alter those modules.
7. **Phase G — verification:** Finance backend suite on authorized PostgreSQL, focused and full frontend tests, type/lint/format/build, Django checks, migration drift, Ruff/compile, reconciliation, file diff and acceptance report. No browser testing in this task per instructions.

Independent work proceeds only when it does not assume missing business rules or modify other modules/shared infrastructure. No posted history, existing demo data, migration, branch or unrelated dirty work is to be reset or rewritten.

## Verification and environment status

- `git status --short --branch`: branch is `feature/finance-hrms-integration`; pre-existing Finance files are modified/untracked. No cleanup or branch operation was performed.
- `git rev-parse HEAD`: `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`.
- `python -m pytest apps/finance/tests.py -k finance_dashboard --create-db` from `backend`: 2 selected, both blocked at setup by `fe_sendauth: no password supplied` on `127.0.0.1:5432`. The full Finance file now contains 35 tests; no SQLite fallback.
- Full Finance backend suite after this change: **BLOCKED** by the same PostgreSQL authentication error; the dashboard regression tests did not execute.
- `python manage.py check`: passed, no issues.
- `python manage.py makemigrations --check --dry-run --noinput`: “No changes detected”; migration-history consistency check warned that PostgreSQL authentication was unavailable.
- Ruff for the Finance seed command and Finance tests: passed.
- `python -m compileall -q apps/finance`: passed.
- Focused Finance frontend tests rerun after the dashboard change: **12 passed**. JSDOM emitted its existing unsupported navigation diagnostic from login coverage.
- Frontend production build rerun after the dashboard change (`npm.cmd run build`): passed; TypeScript build included; 1,707 modules. Vite reported the existing 1,474.80 kB main chunk warning.
- `ruff check apps/finance/views.py apps/finance/tests.py` and `python -m compileall -q apps/finance`: passed after the change.
- Finance-only ESLint on `FinanceJournalPanel.tsx` and its test: passed.
- Full frontend suite after the dashboard change: first run reported 159 passed/5 failed; rerun reported 160 passed/4 failed. The additional failure from the first run was not reproduced. The four repeat failures are the two known App login assertions and two Administration Overview/IAM assertions; no Finance test failed.
- Finance frontend ESLint (three Finance components): passed. Full frontend ESLint: blocked by existing unused variable `error` at `src/features/iam/PortalLogin.tsx:284`; six warnings in unrelated components.
- Full frontend test suite: results and repeatability are recorded above; the repeat failures remain outside Finance.
- Prettier check of `FinanceJournalPanel.tsx` and its test passed after formatting the changed paragraph. The dirty `FinanceWorkspace.tsx` and `FinanceWorkspace.test.tsx` remain flagged by the prior targeted check; full `format:check` reports 145 files. No mass formatting was applied to preserve the existing dirty tree.
- Full backend Ruff: two existing IAM import-order findings in `apps/iam/urls.py` and `apps/iam/views.py`; Finance-targeted Ruff passed.
- `git diff --check`: passed.
- Previous focused/full frontend results and previous PostgreSQL test run are recorded in `FIN_AR_AP_TEST_REPORT.md`; they are historical evidence and have not been rerun as part of this source baseline.
- Browser tests: not performed, as instructed.

## Working tree and changes

The Finance dashboard implementation, its test, `docs/fr-finance.md`, `docs/finance/FIN_REQUIREMENT_TRACEABILITY.md`, and this acceptance report were changed in this pass. Existing modified/untracked Finance source and migrations `0004`–`0009`, demo seed/records/docs, `.vite-cache/`, and unrelated dirty files remain preserved. No migration was created or applied. No database reset, cleanup, credential change, branch switch, commit, or push occurred.

## Consolidated area assessment

| Finance area | Requirements coverage | Frontend integration | Backend implementation | Database integrity | Outstanding issues | Verdict |
|---|---|---|---|---|---|---|
| Accounts/periods/journals/vouchers | Core foundation; partial lifecycle | Main panel connected to routes | Hospital-scoped APIs and transactional posting foundation | Constraints/immutability present; PostgreSQL checks unavailable | classifications, approval/close workflow and runtime verification | PARTIALLY INTEGRATED |
| GL/Trial Balance/P&L/Balance Sheet | Persisted-ledger foundations | Main panel calls APIs | Implemented report views | Based on posted journal lines | opening/classification policies and demo residuals | PARTIALLY INTEGRATED |
| AR/AP/supplier invoices | Substantial workflow foundation | Subledger panel connected | Invoice, maker-checker, allocation, reversal and reports | Prior audited demo corrections documented; DB not reread now | legacy GL differences, safe draft editing, source contracts, documents | PARTIALLY INTEGRATED |
| Expenses/petty cash/cost centres/bank reconciliation | Not implemented | No equivalent Finance sections found | No Finance models/routes found | No persisted Finance records/models | policy, account classification and transaction source requirements | BLOCKED BY FINANCE OWNER APPROVAL |
| Cash Flow/department/tax reports | Not implemented | No corresponding report tabs found | No corresponding Finance report endpoints | Required source dimensions/config absent | Owner-approved report/classification rules | BLOCKED BY FINANCE OWNER APPROVAL |
| Billing/Payments/Procurement/Payroll integrations | Payroll foundation; others partial/deferred | Payments workspace surfaces source activity; no GL consumer UI | Explicit Payroll/INS/GOV consumers; Billing/Payments missing; Procurement deferred | Mappings and source rows required | approved contracts and runtime DB verification | BLOCKED BY EXTERNAL DEPENDENCY |
| End-to-end acceptance | No complete evidence | No browser run by instruction | Backend tests blocked in current environment | Migration state cannot be checked against live DB | official SRS absent, PostgreSQL auth unavailable | INSUFFICIENT EVIDENCE |

## Phase 4 reconciliation readiness update — 2026-12-17

**Current verdict: PARTIALLY IMPLEMENTED.** This update records code-level reconciliation controls and frontend presentation. It does not upgrade the result to accepted: no PostgreSQL-backed test or persisted-data reconciliation was possible in this environment, and no live database records were queried or changed.

- `backend/apps/finance/services.py`: generic reversal now refuses direct reversal of an AR/AP invoice posting journal because no approved credit-note/cancellation workflow exists. A posted receipt/payment journal cannot be reversed while any allocation remains active. The caller must use the audited allocation reversal route first. No posted history was rewritten.
- `backend/apps/finance/views.py`: dashboard outstanding totals now include only posted invoice journals in posted/partial/paid states and subtract only active allocations attached to posted vouchers whose journals remain effective. Dashboard response also separates posted AR/AP invoice gross from effective receipt/payment allocations. Ageing, statements and reconciliation use posted invoice/voucher evidence; allocation impact ignores reversed voucher journals. As-of reports account for the reversal entry date.
- `frontend/src/features/payments/FinanceJournalPanel.tsx`: Finance overview displays posted AR/AP invoice gross, effective allocations, outstanding balances and the existing AR/AP reconciliation API results: GL control balance, subledger balance, unallocated control vouchers and difference. It labels a nonzero difference `Review required`; missing responses are `Reconciliation unavailable`. Cash/bank remains unavailable pending approved account classification.
- `backend/apps/finance/tests.py`: expanded dashboard coverage to assert gross/allocated/outstanding separation and exclusion of unposted and draft invoices. Added regression tests that invoice journals cannot be directly reversed and voucher journals with active allocations cannot be reversed. These database tests are added but **not executed** in this environment.
- `frontend/src/features/payments/FinanceJournalPanel.test.tsx`: verifies the added reconciliation panels and metrics using mocked responses. These tests do not prove backend/database correctness.
- No exception-register model, permission catalog change, migration, seed rewrite, database correction or non-FIN module change was made. Exception register remains a design/approval item, as before.

### Phase 4 verification performed

- Focused frontend tests: `npm.cmd test -- --run src/features/payments/FinanceJournalPanel.test.tsx src/features/payments/FinanceSubledgerPanel.test.tsx` — **7 passed**.
- Frontend production build: `npm.cmd run build` — **passed** (1,707 modules; existing large main-chunk warning).
- Finance-panel ESLint and Prettier checks — **passed** after formatting the edited panel.
- `python -m compileall -q apps/finance` — **passed** (Python syntax only).
- Backend Ruff, Django checks and migration drift checks could not run: Ruff is not installed in the active environment, and Django startup fails because the environment lacks the `celery` Python package. No packages were installed.
- No `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`, `DATABASE_URL` or `DJANGO_SETTINGS_MODULE` environment variables are set. The repository test settings use PostgreSQL (`backend/config/settings/test.py` imports `base.py`; `base.py` configures PostgreSQL). Prior test attempt in this repository reported `fe_sendauth: no password supplied` at `127.0.0.1:5432`; no credential was printed or requested, no alternate database was used, and Docker was not invoked.
- Therefore the new backend tests, full Finance backend suite, Django system checks, and migration drift against PostgreSQL are **blocked**, not passed. Actual demo AR/AP reconciliation is **not reverified** in this pass. Historical demo figures and journal exceptions elsewhere in this report are prior evidence only and remain unaltered; approval is still required before any posted-journal correction.
- Browser acceptance was not performed, consistent with the supplied Phase 4 instruction. No API test was represented as browser verification.

The working tree remains dirty on `feature/finance-hrms-integration`. No reset, clean, stash, branch change, commit, push, migration, dependency install, demo initialization, or database mutation was performed during this update.

## Phase 5 backend recovery and regression verification — 2026-12-17

**Current acceptance status: BLOCKED.** Phase 5 confirmed that the previous Celery/Ruff limitation was caused by invoking the global Python interpreter rather than the repository virtual environment. The backend can now start and its static checks pass. PostgreSQL authentication still blocks executing database-backed tests and reading persisted demo reconciliation data.

### Initial state recorded before Phase 5 edits

- Branch `feature/finance-hrms-integration`; HEAD `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`.
- The tree was already dirty: Finance models/serializers/services/tests/URLs/views, Finance docs, Finance frontend panel, and Finance workspace files were modified; Finance migrations `0004`–`0009`, Finance demo command/docs, Finance acceptance documents/tests, `.vite-cache/`, and other Finance frontend files were untracked. No prior changes were overwritten.
- The Phase 4 safeguards and tests were inspected in `backend/apps/finance/services.py`, `views.py`, `tests.py`, `frontend/src/features/payments/FinanceJournalPanel.tsx`, and `FinanceJournalPanel.test.tsx` before this update.
- Backend dependency manifests are `backend/requirements.txt` and `backend/requirements.lock`; `backend/pyproject.toml` configures Ruff. `backend/pytest.ini` selects `config.settings.test`, which inherits PostgreSQL settings from `base.py`.

### Phase 5 verification and changes

- **Celery — PASSED.** `backend/requirements.txt` declares `celery>=5.4,<6.0`, `requirements.lock` pins `celery==5.7.0`, and `.venv` contains Celery 5.7.0. The repository `.venv` also contains Django 5.2.20, psycopg 3.3.9, pytest/pytest-django, and Ruff 0.17.6. `..\.venv\Scripts\python.exe manage.py check` completed with no issues. The earlier `ModuleNotFoundError: celery` came from the global `C:\Python314\python.exe`, outside `.venv`; Celery integration was not removed or disabled.
- The repository README documents Python 3.11.9, while both global Python and `.venv` currently report 3.14.4. The virtual environment’s installed dependencies support the checks executed here, but the documented Python version mismatch remains an environment consistency item; it did not prevent the system check.
- **PostgreSQL — BLOCKED.** `postgresql-x64-18` is running and `127.0.0.1:5432` accepts TCP connections. The checkout `.env` and documented `D:\Nextcare\.env` / `.env.integration` are absent; no PostgreSQL credential/database environment variables are set. `base.py` therefore falls back to database/user `nextcare_dev` and an empty password. The documented test database names are `test_nextcare_dev` and `test_nextcare_integration`. `makemigrations --check` emitted `fe_sendauth: no password supplied` during its migration-history check. The PostgreSQL Windows service configuration query returned Access Denied; no `pg_hba.conf` setting was inspected or changed. No password was displayed, requested, hardcoded, or bypassed. No database query or test execution was attempted against an unspecified target.
- **Backend Finance tests — BLOCKED.** With the project virtual environment, `python -m pytest apps/finance/tests.py --collect-only -q` collected **37** tests. Executed: **0**; passed: **0**; failed: **0**; blocked from execution: **37** pending an authorized isolated PostgreSQL test configuration. Collection is not reported as test execution. No repeated test run was made against the known authentication failure.
- **Reversal safeguards — code review PASSED; database regression execution BLOCKED.** Invoice-linked posting journals fail closed before reversal creation pending an approved credit/cancellation workflow. Voucher journal reversal checks for remaining active allocations. The focused regression now exercises rejection with multiple fully allocated receipt allocations, confirms the failed request leaves allocations and reversal history unchanged, reverses allocations through the authorized endpoint, confirms duplicate allocation reversal returns not found, confirms the journal remains blocked while partially allocated, confirms both reversals are audited, and permits journal reversal only after all allocations are reversed. Existing tests cover single-use journal reversal, posted invoice immutability, route permission enforcement including allocation reversal, hospital isolation, and concurrent allocation protection. These PostgreSQL-backed tests remain unexecuted.
- **Dashboard — code review PASSED; database regression execution BLOCKED.** The dashboard query is hospital-scoped and only includes invoices with posted journals and posted/partial/paid status. It separately returns gross posted invoices, effective active allocations, and outstanding invoice balance; allocation totals require a posted voucher and posted, unreversed voucher journal, and reversed allocations are excluded. Outstanding is floored at zero; Decimal columns and `:.2f` serialization preserve cents. Empty ledger tests assert zero values. The expanded backend test adds an unposted invoice, a draft invoice and another hospital’s posted invoice; these regression assertions were collected but not executed. Invoice balances are explicitly labeled separately from GL reconciliation. The overview displays the reconciliation API’s GL control, subledger, unallocated voucher and difference fields; failed/malformed reconciliation responses now display `Reconciliation unavailable`, not `Review required`. Cash/bank stays unavailable. These conclusions are from code and mocked frontend responses, not persisted data.
- **Frontend — PASSED.** Focused Finance panel/subledger tests: **8 passed**. The new UI case verifies failed reconciliation requests render unavailable status. `npm.cmd run build` passed with TypeScript compilation and 1,707 transformed modules; Vite emitted the existing large-main-chunk warning. Finance panel ESLint and Prettier passed. No browser acceptance was performed.
- **Django / migration validation.** `manage.py check` — **PASSED**. `manage.py makemigrations --check --dry-run --noinput` reported **No changes detected**, so model state has no migration drift; the migration-history consistency query was **BLOCKED** by PostgreSQL authentication. No migration was created or applied.
- **Ruff / syntax — PASSED.** Project-declared Ruff ran through `.venv` on `apps/finance` and reported all checks passed. `python -m compileall -q apps/finance` passed. No dependency was installed or version changed.
- **AR and AP reconciliation — BLOCKED.** No demo DB records were accessed. Retain the previously reported AR INR 75,000 (`DEMO-JE-0002` / `DEMO-JE-0003`) and AP INR 20,000 (`DEMO-JE-0005`, including the seed-account mismatch) as prior, unverified persisted-data exceptions. No journals or balances were altered, and no reconciliation was marked passed.
- **Exception register — BLOCKED pending approval.** No exception model, endpoint or decision permission was found. `report:view` is read-only and `journal_entry:approve` does not authorize exception decisions. Before implementation, the Finance owner must define decision authority, eligible approver role, review/approval/rejection policy and evidence requirements; the IAM owner must approve distinct permissions for exception viewing, evidence submission, review and approve/reject decisions. The existing shared Accountant/role permission catalog must not be reused to imply decision authority. No migration or permission change was made.

### Required next actions

1. Provide through the repository’s approved secret store or an ignored local environment file the PostgreSQL host/port, database/user and password for an isolated test database (documented `test_nextcare_dev` or `test_nextcare_integration`), plus confirmation that this account may use/create only that test database. Do not send credentials in chat. Then run the 37 Finance tests and migration-history validation.
2. Obtain the Finance and IAM approvals listed above before creating any exception register schema, route or permission.
3. Reconcile the demo data only after access to the approved isolated demo database is provided; until then keep both control-account differences unverified and unchanged.

No branch operation, commit, push, reset, clean, stash, Docker command, dependency installation, migration application, shared-database access, or posted-record mutation occurred in Phase 5.

## Phase 6 acceptance preparation — 2026-12-17

**Current FIN acceptance status: BLOCKED.** Phase 6 prepared the CI-aligned Python and isolated PostgreSQL test plan, expanded requirement/test traceability, and reviewed existing Phase 4/5 changes. It did not repeat business logic implementation or access a database. Final runtime and persisted reconciliation evidence still require owner-provisioned infrastructure.

### Initial and final repository state

- Initial and final branch: `feature/finance-hrms-integration`.
- Initial and final HEAD: `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`.
- Initial dirty/untracked state was captured before edits. Modified paths included Finance models/serializers/services/tests/URLs/views, `docs/fr-finance.md`, and the Finance workspace/panel. Untracked paths included `.vite-cache/`, Finance management command, Finance migrations `0004`–`0009`, `docs/finance/`, demo documentation, and Finance frontend component/test files. Final status preserves these files; this phase added documentation and did not delete or replace pre-existing work.
- `git diff --check` was run after the documentation changes and passed. No branch, index, commit, or remote operation occurred.

### Python compatibility — BLOCKED for CI parity

- Local source of supported version: both `.github/workflows/ci.yml` and `.github/workflows/ci-owned-scope.yml` select Python `3.11`; `README.md` documents Python `3.11.9`; `backend/pyproject.toml` sets Ruff `target-version = "py311"`. There is no `requires-python`, `.python-version`, or `runtime.txt` declaration found. CI is the strongest machine-readable runtime target: Python 3.11.
- The existing `.venv` is Python 3.14.4. It contains the locked Django 5.2.20, Celery 5.7.0, psycopg 3.3.9, pytest/pytest-django and Ruff packages and worked for Django system check, Finance Ruff, Python compilation and test collection. Those results do not establish supported CI compatibility on Python 3.14.
- No Python interpreter, virtual environment or package was installed, upgraded, downgraded, recreated or removed. The prepared plan is to obtain approval to install Python 3.11.9 side by side, create a separate `.venv311`, install the existing lockfile there, and preserve `.venv`. Commands are in `docs/finance/FIN_PHASE6_TEST_ENVIRONMENT.md` and were not executed.

### PostgreSQL readiness and exact test procedure — BLOCKED

- `backend/config/settings/test.py` imports `base.py`, which uses PostgreSQL and reads `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, and `POSTGRES_PORT`. `config.env.load_nextcare_env()` reads the repository `.env` by default or a path selected by `NEXTCARE_ENV_FILE`; neither `.env` nor the documented `D:\Nextcare\.env` / `.env.integration` exists here. Environment-variable names only were inspected; no values were exposed.
- The local PostgreSQL 18 service is running and loopback port 5432 accepts TCP. Authentication is still **BLOCKED** (`fe_sendauth: no password supplied`). Windows denied service-configuration inspection. No auth rules, role, database, credential, or financial row was queried or changed.
- `pytest.ini` selects `config.settings.test`; no test database name override or `--reuse-db` option exists. Django/pytest-django derives the temporary database as `test_<POSTGRES_DB>` (default convention). Normal pytest setup creates the test database, applies migrations there, executes the tests and tears it down on normal completion. Creation requires access to an isolated base database and `CREATEDB` capability; test migrations/data are confined to that temporary test database. The setup guide documents the exact process-local variables, command and interrupted-run cleanup precautions. No database create/drop/cleanup command was run.
- Prepared command after local provisioning: from repo root, set `DJANGO_SETTINGS_MODULE=config.settings.test`, `POSTGRES_DB=nextcare_fin_test_base`, a local test-only `POSTGRES_USER` and hidden/local `POSTGRES_PASSWORD`, `POSTGRES_HOST=127.0.0.1`, and `POSTGRES_PORT=5432`; then run from `backend`: `..\.venv311\Scripts\python.exe -m pytest apps/finance/tests.py -q`. The test target will be `test_nextcare_fin_test_base`. Full setup and secret cleanup instructions: `docs/finance/FIN_PHASE6_TEST_ENVIRONMENT.md`.

### Backend test suite and coverage — collection PASSED; execution BLOCKED

- Command: `..\.venv\Scripts\python.exe -m pytest apps/finance/tests.py --collect-only -q` from `backend`.
- Collected: **37**. Executed: **0**. Passed: **0**. Failed: **0**. Blocked from execution: **37**, because credentials for an approved isolated PostgreSQL test configuration are absent. Collection did not create a database, apply migrations or run test assertions. No test was retried against the known authentication failure.
- `docs/finance/FIN_REQUIREMENT_TRACEABILITY.md` now includes a Phase 6 requirement-to-code/API/frontend/permission/test/status crosswalk for local requirements `FIN-LOCAL-001`–`FIN-LOCAL-024` and the 37-test inventory. The official Finance Section G/SRS was not present; the local IDs remain explicitly local and are not presented as official identifiers.
- Coverage represented in the collected suite includes journals and period guards; audit rollback; payroll/settlement mappings and idempotency; AR/AP invoice posting, maker-checker and immutability; voucher/allocation integrity and reversal; dashboard/reconciliation; hospital isolation; permissions; ageing pagination/statements; idempotency and concurrent allocation. The crosswalk identifies gaps, including positive chart-of-accounts CRUD/hierarchy, fiscal-period overlap/close workflow, concurrent journal reversal, and a dedicated AP invoice-journal reversal case. These are test gaps, not confirmed production defects.

### Phase 4/5 code review and frontend readiness

- Invoice journal reversal protection rejects both AR/AP-linked invoice journals before reversal creation until an approved credit/cancellation workflow exists. Voucher journal reversal rejects while any active allocation remains; allocation reversal runs through the audited endpoint, duplicate reversal requests do not reverse again, and the linked journal reversal is single-use. Regression tests cover multiple allocations and no partial change after rejected attempts. Code review: **PASSED**; database execution: **BLOCKED**.
- Dashboard implementation has separate posted invoice gross, effective allocations and outstanding AR/AP totals, and loads control-account reconciliation separately from invoice balances. Hospital filters, posted status, voucher journal status, allocation reversal, decimal values and zero defaults are present. UI labels unallocated voucher amounts via reconciliation and keeps cash/bank unavailable. Malformed/failed reconciliation responses display unavailable rather than a false review result. Code review: **PASSED**; API/database execution: **BLOCKED**.
- Latest safe frontend checks: focused Finance panel/subledger tests **8 passed**; Finance ESLint **PASSED**; Prettier **PASSED**; `npm run build` including TypeScript **PASSED** (1,707 modules; large bundle warning retained). No browser acceptance is claimed.

### AR/AP reconciliation exceptions — BLOCKED pending authorized persisted data

No database records were rechecked in Phase 6. Carry forward the previous documented values only as **unverified persisted-data exceptions**: AR INR 75,000 from `DEMO-JE-0002` (Dr `DEMO-AR` INR 125,000) and `DEMO-JE-0003` (Cr `DEMO-AR` INR 50,000); AP INR 20,000 from `DEMO-JE-0005` (Cr `DEMO-AP` INR 20,000), with the previously reported debit-account mismatch. No posted journal was edited, deleted, balanced, or marked reconciled. The historical persisted amounts/source explanations in earlier report sections are prior evidence, not a Phase 6 re-verification.

### Reconciliation exception register approval specification — proposal only

No exception-register model, API, or permission exists. The policy/action enum in `backend/apps/iam/models.py` provides `view`, `create`, `update`, `submit`, `approve`, and `reject`; distinct resource codes can keep capabilities separate without reusing `report:view` or `journal_entry:approve` as decision authority. Proposed permission names (no bindings granted):

| Capability | Proposed permission | Boundary |
|---|---|---|
| Read exception list/detail | `FR-FIN:reconciliation_exception:view` | Hospital-scoped read; no evidence or decision writes |
| Submit evidence | `FR-FIN:reconciliation_exception_evidence:create` | Append evidence/reference and actor/time; evidence storage must use the approved secure document service |
| Conduct review | `FR-FIN:reconciliation_exception_review:update` | Mark review activity/notes; cannot approve or reject |
| Approve | `FR-FIN:reconciliation_exception:approve` | Decision reason, actor and timestamp required |
| Reject | `FR-FIN:reconciliation_exception:reject` | Decision reason, actor and timestamp required |
| Read decision/audit history | `FR-FIN:reconciliation_exception_audit:view` | Read-only access to immutable exception action history |

Suggested API shape, pending approval: GET `/finance/reconciliation-exceptions/` and `/{id}/`; POST `/{id}/evidence/`, `/{id}/review/`, `/{id}/approve/`, and `/{id}/reject/`; GET `/{id}/audit/`. Suggested persistence is a hospital-scoped exception record plus append-only evidence/decision records or an equivalent immutable decision history, with protected references to accounts/journals/subledger rows and an `AuditEvent` for each mutation. Never modify posted financial records. Suggested roles are separate Finance preparer/evidence contributor, reviewer, approver and auditor capabilities, scoped to hospital; no current role is mapped in this proposal.

The Finance owner must define eligibility, status transitions, evidence standard, decision thresholds, maker-checker/separation-of-duties rules, reassessment/reopening and treatment of legacy exceptions. The IAM owner must approve resource/action codes, scope enforcement, role bindings and permission-catalog changes. The FIN module owner must approve API/schema ownership, idempotency, immutable audit behavior and migration plan. Secure evidence storage must be approved by its service owner. Until these approvals exist, no register or migration is authorized.

### Remaining gaps and classification

| Gap | Classification | Current safe behavior / next action |
|---|---|---|
| Test DB credentials and isolated database role | Environment blocker | Developer/DBA provisions the isolated test-only base database and role described in the guide; do not use `nextcare_dev` |
| Python 3.14 `.venv` vs CI Python 3.11 | Environment blocker | Preserve `.venv`; approve separate Python 3.11.9 environment for CI-aligned final run |
| Finance backend runtime test assertions and migration history | Environment blocker | Run 37 tests and migration history checks only after authorized PostgreSQL setup |
| Dashboard/AR/AP persisted reconciliation and known journal differences | Environment blocker + Finance owner approval | Re-read only approved isolated demo evidence; Finance owner decides exceptions; do not write balancing transactions |
| Reconciliation exception register/decision authority | Finance owner approval + IAM owner approval + FIN owner approval | Approve workflow, permissions, roles and schema before implementation |
| Expenses, petty cash, cost centres, bank reconciliation, Cash Flow and tax | Implementation gap + Finance owner approval | No guessed scope, classification or policy; define rules first |
| Billing/Payments and Procurement posting consumers | Shared-module dependency | Source owners approve event, idempotency, reversal, and acknowledgment contracts |
| Secure invoice evidence uploads | Shared-service dependency | Wait for approved DocumentFile/storage access, scanning, and retention contract |
| Positive account CRUD, period overlap/close, concurrent journal reversal, dedicated AP invoice reversal tests | Test coverage gap | Add only if required after focused Finance owner acceptance plan; no defect is confirmed |
| INS, GOV, HRMS or other-module implementation | Not applicable to this FIN-only phase | No work performed |

### Phase 6 validation results

- Repository `.venv` `manage.py check`: **PASSED** (Phase 5 result; no code/config change since).
- `makemigrations --check --dry-run --noinput`: no model changes detected (**PASSED** for model drift); migration-history query **BLOCKED** by PostgreSQL authentication.
- Finance Ruff: **PASSED**; Finance `compileall`: **PASSED**; test collection: **PASSED** (37 collected, no execution).
- Focused Finance frontend tests: **PASSED** (8); Finance ESLint: **PASSED**; Prettier: **PASSED**; TypeScript/production build: **PASSED**; `git diff --check`: **PASSED**.
- Database-backed Finance assertions and persisted-data reconciliation: **BLOCKED**. Browser acceptance: **NOT RUN**. No migration, database creation/drop, credential change, dependency installation, or database record access occurred.

### Exact developer actions for final acceptance

1. Approve and provision Python 3.11.9 side by side; create `.venv311` and install only the already locked requirements, leaving `.venv` untouched.
2. Through an approved local secret mechanism, provide process-only PostgreSQL variables for an isolated base DB such as `nextcare_fin_test_base`; ensure its test role cannot access `nextcare_dev` or shared/production databases and has permission to create the temporary `test_nextcare_fin_test_base` database. Do not send credentials in chat.
3. Run the exact Finance pytest command in `FIN_PHASE6_TEST_ENVIRONMENT.md`, record collected/executed/passed/failed counts, then run Django system and migration checks against that authorized environment.
4. Obtain Finance/IAM/FIN-owner decisions in the exception-register section before any permission, schema, role, or migration work.
5. Re-read the persisted demo reconciliation only with approved access; preserve the AR/AP exceptions until evidence and Finance approval support a treatment.
6. After backend and persisted-data evidence, execute the approved browser workflow and update the verdict. Until then the acceptance status remains **BLOCKED**.

## Phase 8 quality stabilization — 2026-12-17

**Phase 8 verdict: PARTIALLY PASSED. FIN is not accepted.** The repository remained on `feature/finance-hrms-integration` at `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`; the pre-existing dirty Finance tree was preserved. Phase 8 formatted only the Finance workspace pair that failed Prettier, added one focused Finance permission-visibility assertion, and created `FIN_PHASE8_QUALITY_AND_IMPLEMENTATION_READINESS.md`. The prior Phase 4–7 findings above remain historical evidence.

Phase 8 checks: focused Finance frontend suite **14 passed**; selected Finance Prettier **passed**; payments ESLint **passed**; TypeScript **passed**; production build **passed** with the large-chunk warning; Finance Ruff, Python compilation and Django system check **passed**; Finance backend **37 collected / 0 executed**, blocked by unavailable authorized isolated PostgreSQL; full frontend **162 passed / 4 failed** in 38 files. The four failures repeat in non-FIN App/Administration tests and their selector/rendered UI mismatches are detailed in the Phase 8 report. No owner modules were changed. Migration drift was not checked because the configured DB target is not confirmed isolated; no browser testing was performed.

The historical AR INR 75,000 and AP INR 20,000 reconciliation differences remain unverified against current persisted data. No DB was accessed and no financial record or migration was changed. Expenses, petty cash, bank reconciliation, cash-flow and tax remain policy-dependent gaps. Department attribution/cost-centre reporting is only a design candidate: the existing hospital-scoped Administration Department master has no approved Finance attribution contract. Phase 9 must obtain Finance, Administration and IAM/API approval before any schema or implementation work, and provision the isolated PostgreSQL/Python 3.11 validation environment before claiming backend test execution.

## Phase 9 approval readiness — 2026-12-17

**Phase 9 verdict: PARTIALLY PASSED. FIN remains unaccepted.** Added decision/specification documents for cost-centre attribution, expense workflow, petty cash, bank reconciliation, cross-module Finance integration contracts and isolated PostgreSQL provisioning, plus a Phase 9 approval/readiness report. No application code, migrations, database records, permissions or shared contracts were changed.

The current contract register confirms no approved Billing→Finance, Payments→Finance or Inventory→Finance accounting consumer; Procurement publishes a pending AP handoff but explicitly gates its Finance consumer pending approval; Payroll→Finance has a batch API foundation with explicit mappings but no versioned outbox contract or currency field. Cost-centre attribution remains blocked on Finance/Administration/IAM decisions. Expense, petty-cash, bank, cash-flow and tax policies remain unsigned. The 37 Finance tests remain collected but unexecuted because no isolated PostgreSQL environment was authorized/provisioned. Historical AR INR 75,000 and AP INR 20,000 remain unverified and unchanged. The Phase 8 full frontend status remains 162 passed / 4 non-FIN failures; this phase did not rerun the full suite.

The detailed Phase 9 report ranks the next steps and records the exact database evidence and owner approvals required. No next feature is implementation-ready until its approval gates are recorded; Phase 10 was not started.

## Phase 10 environment and implementation verification — 2026-12-17

**Phase 10 verdict: PARTIALLY PASSED. FIN is not accepted.** Repository identity, branch and HEAD match Phase 9. The existing dirty tree was preserved. Phase 10 added `FIN_PHASE10_ENVIRONMENT_AND_IMPLEMENTATION_VERIFICATION.md`; no application logic, migration, database record, permission or shared module changed.

Current `.venv` is Python 3.14.4 with Django 5.2.20, DRF 3.16.1, pytest 8.4.2, pytest-django 4.14.0 and Ruff 0.17.6. CI selects Python 3.11 and README documents 3.11.9. Local PostgreSQL settings still default to `nextcare_dev`/`nextcare_dev`, empty password, loopback port 5432; `.env` and process DB variables are absent, and test settings do not override the base database. No local database isolation/role authorization was verified, so Finance pytest execution and migration checks were **not run**. Safe collection confirmed **37 collected, 0 executed**.

Focused Finance frontend suite: **14 passed**. Payments ESLint, selected Finance Prettier, TypeScript, production build (with existing large chunk warning), Finance Ruff, Python compilation, Django system check and `git diff --check` passed. The full frontend suite was not rerun; retain Phase 8's 162 passed / 4 non-FIN failures. Cost-centre, expense, petty cash, bank reconciliation, cash flow, tax and external accounting consumers remain approval/requirements-gated. Historical AR INR 75,000 and AP INR 20,000 remain unverified. No Finance acceptance or Phase 11 authorization is implied.

