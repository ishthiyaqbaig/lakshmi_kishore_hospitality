# Intern 3 Requirement Completion Matrix

**Baseline:** `integration/full-stack-44-modules` at `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`  
**Matrix date:** 2026-12-19

## Interpretation

The supplied DOCX is a four-developer implementation handover dated 2026-12-10 and points to a historic baseline; it is not the original BRD/FRD/SRS. Its referenced source requirements and a standalone Intern 3 allocation are absent from the checkout. The user’s current request assigns FIN, INS, GOV, RPT, BIL, PAY, HR, ATT and PRL. The matrix therefore preserves the supplied functional descriptions without inventing official requirement IDs. Each row shows **“Not supplied”** in the ID field until the official source identifiers are available.

`IMPLEMENTED_NOT_VERIFIED` means a source path exists but the current runtime was not exercised. `PARTIALLY_IMPLEMENTED` and `NOT_IMPLEMENTED` reflect known functional incompleteness. `BLOCKED_BY_DEPENDENCY` and `REQUIRES_OWNER_APPROVAL` identify external or policy gates. No row is marked `COMPLETED_AND_VERIFIED` because no current database-backed workflow was executed.

## FIN — Finance

| Requirement ID | Expected functionality | Existing implementation and status | Backend / frontend / database / API / test status | Dependency and acceptance evidence |
|---|---|---|---|---|
| Not supplied | Hospital-scoped chart of accounts, classifications, hierarchy, lifecycle and mappings | COA models, APIs and constraints exist — **IMPLEMENTED_NOT_VERIFIED** | Backend/API/database source present; Finance views are connected to UI; runtime and authorization tests blocked | **REQUIRES_OWNER_APPROVAL:** approved taxonomy, codes, mapping, account lifecycle and opening balance. Accept after isolation/uniqueness/cycle tests and signed mapping review. |
| Not supplied | Fiscal years and financial periods, boundaries, overlap, close and reopen rules | Models, services, APIs and DB controls exist — **IMPLEMENTED_NOT_VERIFIED** | Static migration graph loads; no DB execution; UI is partial | **REQUIRES_OWNER_APPROVAL:** fiscal calendar/close policy. Accept after boundaries, legacy periods, overlap race, closed-period posting and adjustment tests. |
| Not supplied | Journal drafts, lines, decimal validation, balanced posting, numbering and idempotency | Service/model/API controls exist — **IMPLEMENTED_NOT_VERIFIED** | Finance journal panel exists; PostgreSQL tests declared but not run in current audit | Accept only after PostgreSQL balance/precision/atomicity/idempotency and period tests. Journal numbering policy remains owner-controlled. |
| Not supplied | Submit/approve/reject maker-checker and authorized posting | Workflow services, permissions and DB transition triggers exist — **IMPLEMENTED_NOT_VERIFIED** | API/source tests declared; current DB authorization suite blocked; UI controls present | **REQUIRES_OWNER_APPROVAL:** approved preparer/checker/poster role matrix. Accept with real API denial/creator-separation/audit evidence. |
| Not supplied | Reversal journal linked to original, balanced and audited | Service, model link and API action exist — **IMPLEMENTED_NOT_VERIFIED** | Source-level only for this run | Accept after PostgreSQL reversal, duplicate, audit, period and immutability tests. Reversal policy must be approved. |
| Not supplied | Posted journal/line immutability for ORM, bulk and direct SQL | Later lifecycle migration 0004 replaces 0002 and defines DB triggers; existing test edit includes direct SQL and reassignment cases — **IMPLEMENTED_NOT_VERIFIED** | Migration source/graph verified offline; PostgreSQL trigger suite not run | Accept after disposable PostgreSQL verifies insert/update/delete, moves, posting and reversal. No shared migration applied. |
| Not supplied | General ledger and trial balance with export/reconciliation | Source query/API/report paths exist — **IMPLEMENTED_NOT_VERIFIED** | UI drilldown/export completeness and DB result not verified | Accept after trial balance equals posted ledger and reconciles to controlled source journals. |
| Not supplied | Profit & Loss, balance sheet, cash flow, department revenue/expense and tax | Provisional P&L/balance sheet, monthly movement, and a department movement report using explicit cost-centre department links exist; cash-flow/tax and complete department accounting remain incomplete — **PARTIALLY_IMPLEMENTED** | Department report API tests passed 2/2 on isolated loopback PostgreSQL; Finance UI tests passed 5/5. Attribution remains optional and unattributed amounts are shown separately; no allocation is inferred. | **REQUIRES_OWNER_APPROVAL:** opening balances, account/department mapping, cash-flow classification, tax jurisdiction/rates/basis. Accept after signed policy and full statement reconciliation. |
| Not supplied | Receipt/payment/contra vouchers, AR/AP and supplier invoice accounting | No complete Finance subledger/voucher workflows found — **NOT_IMPLEMENTED** | No complete backend/UI/API/database flows | Needs ownership and contracts with BIL/PAY/Procurement before design. Accept only with approved source-of-truth, audit and reconciliation. |
| Not supplied | Expense, petty cash, cost centres and bank reconciliation | Cost centre and bank import/match/reconcile source exists; expense/petty-cash accounting missing — **PARTIALLY_IMPLEMENTED** | UI/API/source exists for selected functions; PostgreSQL and bank-file runtime not verified | **REQUIRES_OWNER_APPROVAL:** bank CSV direction by bank/format and expense controls. Accept after source preservation, dedup, direction, authorization and reconciliation tests. |
| Not supplied | Secure journal attachment upload/download and audit | Private file metadata, validation/quarantine and scanner hook exist — **PARTIALLY_IMPLEMENTED** | DB migration/source present, UI path exists; runtime storage/scanner unavailable | Scanner, retention and storage policy required. Accept after malware adapter, download access-control and audit tests. |
| Not supplied | BIL/PAY/INS/GOV/PRL accounting integrations | INS/GOV settlement outbox and PRL batch posting paths exist; ordinary BIL/PAY posting is deferred — **PARTIALLY_IMPLEMENTED** | Source contracts present in some paths; no current DB replay/reconciliation | **REQUIRES_OWNER_APPROVAL:** mappings, owner roles, event contract and source reconciliation. No guessed journal mapping. |

## INS — Insurance and TPA

| Requirement ID | Expected functionality | Existing implementation and status | Backend / frontend / database / API / test status | Dependency and acceptance evidence |
|---|---|---|---|---|
| Not supplied | Insurer/TPA masters and patient policies | Models, serializers, views and routes exist — **IMPLEMENTED_NOT_VERIFIED** | Dedicated workspace and API client exist; DB migration not applied in this audit | Accept after hospital isolation, authorization, audit and CRUD runtime tests. |
| Not supplied | Eligibility verification and preauthorization lifecycle | Local records/actions exist; external adapter is fail-closed — **PARTIALLY_IMPLEMENTED** | UI includes submit/decision paths; tests are declared, not executed now | Provider contract and verified external response required. Never mark unverified coverage approved. |
| Not supplied | Claims, documents, review/reject/resubmit, settlement and copay | Services/models/routes and frontend actions exist — **IMPLEMENTED_NOT_VERIFIED** | No live API or private document test this run | Accept after insurer invoice linkage, permissions, document privacy, state, idempotency and audit tests. |
| Not supplied | Remittance, insurer receivables and Finance reconciliation | Settlement/outbox and receivables exist — **PARTIALLY_IMPLEMENTED** | Static integration only; no posting replay or report reconciliation | **BLOCKED_BY_DEPENDENCY:** payer remittance contract and approved Finance mapping. |

## GOV — Government schemes

| Requirement ID | Expected functionality | Existing implementation and status | Backend / frontend / database / API / test status | Dependency and acceptance evidence |
|---|---|---|---|---|
| Not supplied | Scheme/package configuration and beneficiary records | Models/API/services and migration exist — **IMPLEMENTED_NOT_VERIFIED** | Generic operational module uses live API client in source; component test uses mocked response | Accept after scheme scoping, permission, audit and persisted API tests. |
| Not supplied | Eligibility verification and authorization | Local beneficiary/authorization review exists — **PARTIALLY_IMPLEMENTED** | No external provider response or authenticated runtime verified | **BLOCKED_BY_DEPENDENCY:** approved scheme rules, package mapping and provider/owner response contract. |
| Not supplied | Claim creation, submit/review/resubmit, documents, contribution and settlement | Source claims and settlement paths exist; frontend exposes only a subset — **PARTIALLY_IMPLEMENTED** | Backend tests declared; no live persistence or downstream read | Accept after full UI/API lifecycle and verified decision/settlement evidence. No fabricated responses. |
| Not supplied | Finance and reporting integration | Outbox/Finance consumer paths and utilization/report surfaces exist — **PARTIALLY_IMPLEMENTED** | No test DB replay or reconciliation run | Approved mapping/contract and settlement evidence required. |

## RPT — Reporting

| Requirement ID | Expected functionality | Existing implementation and status | Backend / frontend / database / API / test status | Dependency and acceptance evidence |
|---|---|---|---|---|
| Not supplied | Role-scoped management dashboard and operational reports | Aggregate dashboard, patient volume, appointments, beds, labs, pharmacy and department summary APIs exist — **IMPLEMENTED_NOT_VERIFIED** | React reporting dashboard and test exist; unit suite passed but API mocks are used | Accept after authenticated role matrix and persisted source reconciliation. |
| Not supplied | Date/department filters and authorized drilldowns | Source query/filter paths and separate patient drilldown exist — **IMPLEMENTED_NOT_VERIFIED** | No live API test or tenant isolation run | Accept after date boundaries, hospital scope, patient/employee visibility and denial tests. |
| Not supplied | Finance, billing, payment, insurance, GOV, HR, attendance and payroll reporting | Selected aggregate sources exist; financial reporting is incomplete — **PARTIALLY_IMPLEMENTED** | UI/API sources exist for subsets; no reconciliation executed | Depends on source ownership, policy mappings and complete source data. Accept only when each total reconciles. |
| Not supplied | Export/download authorization | Export and download endpoints exist — **IMPLEMENTED_NOT_VERIFIED** | No live authorization, data leakage or file response test | Accept after allowed/denied role tests and synthetic export content review. |

## BIL — Billing

| Requirement ID | Expected functionality | Existing implementation and status | Backend / frontend / database / API / test status | Dependency and acceptance evidence |
|---|---|---|---|---|
| Not supplied | Charge creation, tariff snapshots and source linkage | Charge/invoice-item services and source event paths exist — **IMPLEMENTED_NOT_VERIFIED** | Billing API/workspace/test files exist; no DB workflow run | Accept after source traceability, tariff snapshot and duplicate/replay tests. |
| Not supplied | Invoice generation, consolidation, finalization, PDF and history | Invoice lifecycle/API/PDF source exists — **IMPLEMENTED_NOT_VERIFIED** | UI and tests exist; runtime unverified | Accept after charge-to-invoice totals, PDF authorization and immutable finalization evidence. |
| Not supplied | Cancellation, credit/debit notes, discounts and payer linkage | Payer selection and cancellation controls exist in some areas; full notes/approval workflow incomplete — **PARTIALLY_IMPLEMENTED** | No live role or API exercise | Owner approval required for discounts and accounting semantics. Accept with audited, reversible adjustments. |
| Not supplied | Billing-to-PAY | Payment resources integrated into Billing workspace — **IMPLEMENTED_NOT_VERIFIED** | Source/API boundary only | Accept after full/partial collection, receipt, duplicate prevention and invoice balance reconciliation in isolated DB. |

## PAY — Payments and Refunds

| Requirement ID | Expected functionality | Existing implementation and status | Backend / frontend / database / API / test status | Dependency and acceptance evidence |
|---|---|---|---|---|
| Not supplied | Full/partial payments, multiple modes, invoice allocation and receipts | Models/services/API and UI paths exist — **IMPLEMENTED_NOT_VERIFIED** | Test source exists; no current DB execution | Accept after receipt totals, unapplied/advance balances and idempotent retries reconcile. |
| Not supplied | Duplicate prevention and payment callbacks | Idempotency/reconciliation code exists — **IMPLEMENTED_NOT_VERIFIED** | No current transaction/retry tests executed | Payment-provider callback semantics require vendor contract if used. |
| Not supplied | Refund request, maker-checker, execution and acknowledgement | Refund models/actions/tests exist — **IMPLEMENTED_NOT_VERIFIED** | UI/API source exists; runtime permission matrix blocked | Accept with checker separation, full audit trail and refund/payment balance tests. |
| Not supplied | Cash counter/cashier close and Finance events | Some finance audit/realtime exists; complete counter reconciliation/Finance posting is incomplete — **PARTIALLY_IMPLEMENTED** | No live handoff | **REQUIRES_OWNER_APPROVAL:** cashier policy and Finance mapping. |

## HR — Human Resources

| Requirement ID | Expected functionality | Existing implementation and status | Backend / frontend / database / API / test status | Dependency and acceptance evidence |
|---|---|---|---|---|
| Not supplied | Employee onboarding, profiles, records and lifecycle | Employee/profile/onboarding models, services, API and panels exist — **IMPLEMENTED_NOT_VERIFIED** | Component test and backend tests exist; no live database | Accept after hospital isolation, identity uniqueness, controlled lifecycle and audit tests. |
| Not supplied | Credentials, role/workspace grants and account status | Some account/role integration exists; HR-to-IAM lifecycle and full employee credential process not demonstrated — **PARTIALLY_IMPLEMENTED** | Shared IAM coordination required | Accept after coordinated IAM API contract and allowed/denied role tests; no direct cross-module table writes. |
| Not supplied | Recruitment, leave, training/performance and ATT/PRL linkage | Recruitment/onboarding and HR leave services exist; lifecycle coverage is partial — **PARTIALLY_IMPLEMENTED** | Frontend panels exist; runtime persistence not verified | HR owner approval for leave/status process; verify employee IDs and ATT/PRL read-after-write. |

## ATT — Attendance

| Requirement ID | Expected functionality | Existing implementation and status | Backend / frontend / database / API / test status | Dependency and acceptance evidence |
|---|---|---|---|---|
| Not supplied | Shifts, assignments, holidays and schedule conflicts | Models/services/routes exist — **IMPLEMENTED_NOT_VERIFIED** | Workspace/API and tests exist | Accept after overlap/concurrency, role and department-scope tests. |
| Not supplied | Check-in/out, geofence/device evidence and duplicate prevention | Check-in/out and geofence validation source exists — **IMPLEMENTED_NOT_VERIFIED** | No live device/API verification | Geofence coordinates and permitted radius require approved Administration configuration; biometric integration needs vendor contract. |
| Not supplied | Attendance corrections, leave requests/approvals and calculations | Attendance corrections/reporting and HR leave reads exist; full leave ownership is split — **PARTIALLY_IMPLEMENTED** | No cross-role live verification | Confirm HR/ATT ownership; accept after approver separation, audit, calculation and PRL snapshot tests. |
| Not supplied | Payroll and monthly report integration | Reporting and payroll input paths exist — **IMPLEMENTED_NOT_VERIFIED** | No cross-module test DB run | Reconcile approved attendance/leave totals with payroll run inputs. |

## PRL — Payroll

| Requirement ID | Expected functionality | Existing implementation and status | Backend / frontend / database / API / test status | Dependency and acceptance evidence |
|---|---|---|---|---|
| Not supplied | Salary components/structures, compensation and deductions | Models, serializers and services exist — **IMPLEMENTED_NOT_VERIFIED** | Payroll UI/API/test source exists; no current DB tests | Accept with effective dates, non-overlap and permission tests. |
| Not supplied | Payroll periods/runs, attendance/leave inputs and calculations | Calculation service snapshots HR/ATT data — **IMPLEMENTED_NOT_VERIFIED** | No current calculation runtime evidence | Validate synthetic fixtures and totals only after approved rules/fixtures. |
| Not supplied | Statutory deductions and tax configuration | Configuration model exists, but production legal rates/values are not approved — **REQUIRES_OWNER_APPROVAL** | No legal/statutory output verified | HR, Finance and Legal must sign jurisdiction, rates, effective periods, rounding and mappings. |
| Not supplied | Maker-checker approval, payment records and payslips | Run approval, payment, PDF and accounting-batch paths exist — **IMPLEMENTED_NOT_VERIFIED** | Backend/frontend tests declared, not run now | Accept after checker, PDF access, payment reconciliation and audit tests. |
| Not supplied | PRL-to-FIN accounting batch | Finance posting service and explicit mapping checks exist — **BLOCKED_BY_DEPENDENCY** | No current PostgreSQL posting execution | Approved account mapping, Finance role and open-period contract required; verify idempotency and reconciliation. |

## Global acceptance gates

| Gate | Current result | Acceptance evidence still required |
|---|---|---|
| Backend/runtime behavior | **PARTIALLY_VERIFIED** | All nine app test targets ran against a newly initialized loopback-only PostgreSQL 18 cluster: **137 passed in 744.76s**. The run used a fresh pytest `--basetemp` after an initial run hit Windows temp-directory permissions. Pytest's temporary DB was confirmed dropped; the local server was stopped. This is test-suite evidence at the current HEAD, not comprehensive feature acceptance or shared database verification. |
| Frontend | **PARTIALLY_IMPLEMENTED** | Current unit suite passed 187/187; still need browser-driven API persistence, role visibility, errors/empty/loading states and responsive verification. Prettier currently fails on 168 files. |
| Security and isolation | **IMPLEMENTED_NOT_VERIFIED** | Current runtime API auth, object/hospital/workspace isolation, file access and audit denial tests. |
| Migration integrity | **PARTIALLY_VERIFIED** | Migration graph loaded offline, and the full collected suite exercised test migrations against disposable PostgreSQL. Explicit forward/reverse migration validation and drift comparison remain outstanding; never against Neon without release approval. |
| Cross-module integration | **BLOCKED_BY_DEPENDENCY** | BIL→PAY, HR→ATT→PRL, PRL/INS/GOV→FIN and source→RPT write/read reconciliation in isolated DB; external provider dependencies remain fail-closed. |
| Business policy and acceptance | **REQUIRES_OWNER_APPROVAL** | Written Finance, statutory payroll, discount, role, bank, tax and provider decisions where listed above. |

## Payment and Contra Voucher Draft Capture (2026-12-19)

- Payment draft capture is implemented at `/api/v1/finance/payment-vouchers/` and `/api/v1/finance/payment-vouchers/{voucher_id}/`; Contra draft capture is implemented at `/api/v1/finance/contra-vouchers/` and `/api/v1/finance/contra-vouchers/{voucher_id}/`. List/create and detail/PATCH use existing Finance workspace grants, hospital scope, paginated listing, audit history, and create idempotency. OpenAPI paths and schemas are present.
- Both resources are DRAFT-only. Payment records capture payee, date, positive INR Decimal(18,2), optional active same-hospital Procurement Supplier and Finance cost centre, and an existing payroll-compatible mode descriptor. Contra records capture date, positive INR Decimal(18,2), and either both unassigned bank references or two distinct active same-hospital registered bank accounts. The latter do not create a cash account taxonomy or imply an executed bank transfer.
- Finance migration `0012_payment_contra_voucher_drafts.py` adds the tables, check constraints, indexes, protected foreign keys, and PostgreSQL guards against status/currency/lifecycle changes, deletion, and invalid cross-hospital references. It depends on Finance `0011_receipt_voucher_drafts` and Procurement `0003_purchasereturnline_inventory_batch_id_and_more`. Migration drift check found no model changes missing from migrations. The migration was exercised only through pytest migrations against the disposable loopback PostgreSQL test database; no shared database was accessed.
- Backend: `python -m pytest apps/finance/tests.py -k 'payment_voucher or contra_voucher or receipt_voucher' --basetemp 'C:\Users\black\AppData\Local\Temp\nextcare-finance-voucher-combined-20261219' --tb=short -q` from `backend`, using `..\.venv\Scripts\python.exe` and `config.settings.test` with `DATABASE_URL` targeting `127.0.0.1:55441`: **38 passed, 55 deselected in 545.46s**. Separate Contra run: **13 passed, 80 deselected in 302.62s**.
- Frontend: the four focused Payment, Contra, Receipt, and accounting workspace suites passed **19/19**. Scoped ESLint and Prettier passed. OpenAPI YAML parsed (754 paths). Django system check and `makemigrations finance --check --dry-run` passed; scoped Ruff passed using the repository `.venv`; `git diff --check` passed.
- No workflow for submit, approval, journal generation/posting, GL integration, payment execution, bank transfer, attachments, cash accounts, or policy-derived mappings was added. Finance remains PARTIAL and is not accepted/release-ready. Voucher numbering, approval/role matrix, payment policy, account taxonomy/mappings, period assignment, evidence/retention requirements, and eligible contra/payment classifications remain POLICY_PENDING.
- No dependencies were installed, no Git write operation was run, and no application runtime was started for this work. Preserve all existing user and developer changes.
