# Intern 3 — Complete Baseline Audit

Audit date: 2026-12-18  
Scope: FIN, INS, GOV, RPT (primary); BIL, PAY, HR, ATT, PRL (integration).  
Method: Static source and documentation review only. No tests, application runtime, browser session, database, migration, or external provider was exercised.

## 1. Repository baseline

| Item | Observed |
|---|---|
| Checkout | D:\lakshmi_kishore_hospitality |
| Branch | integration/full-stack-44-modules |
| HEAD | 146260185386461fb0d039c95f856ecb8ad63ed8 |
| Remote | origin fetch/push: https://github.com/ishthiyaqbaig/lakshmi_kishore_hospitality (matches supplied repository) |
| Tracking | origin/integration/full-stack-44-modules; branch reports behind 2 commits; no fetch performed |
| Pre-existing user changes | Modified docker-compose.yml and infra/nginx/default.conf; untracked .dockerignore. Preserved. |
| Audit target | Absent before this report was created. |

The repository uses Django apps under backend/apps, React features under frontend/src/features, route includes in backend/config/urls.py, and integration documentation under docs.

## 2. Executive summary

Substantial source implementations exist for the nine assigned modules. FIN includes a hospital-scoped chart of accounts, periods, journal drafts/lines, balanced posting, ledger/trial-balance reads, posting mappings and integration consumers. INS/GOV maintain local eligibility, authorization, claim, status-history and settlement records with fail-closed external adapters. BIL/PAY implement invoice, payment and refund operations. HR/ATT/PRL provide staff, attendance and payroll records. RPT provides role-aware aggregate reporting and exports.

No feature is classified IMPLEMENTED_AND_RUNTIME_VERIFIED: this audit did not start the application or execute tests. Source tests and historic run reports do not establish current runtime behavior. Repository integration docs identify partial workflows and outstanding provider, policy, persistence and reconciliation checks.

Critical Finance gaps: no fiscal-year model/API or submit/approve/reject maker-checker state transition was found; no reversal relation/service/API was found; and no complete voucher/AR/AP/expense/petty-cash/bank-reconciliation or full financial-statement suite was found. Posting is permission-guarded but transitions directly from draft to posted. A PostgreSQL trigger protects posted journal UPDATE/DELETE but does not handle insertion of lines into an already-posted journal.

## 3. Feature status matrix

Statuses are source-based, not runtime claims. IMPLEMENTED_NOT_RUNTIME_VERIFIED means implementation exists but was not executed. PARTIALLY_IMPLEMENTED denotes material workflow/integration gaps. BLOCKED_BY_DEPENDENCY denotes unavailable/unapproved provider dependency. REQUIRES_HOSPITAL_POLICY_APPROVAL denotes a decision that must come from authorized hospital owners.

| Module | Feature | Status | Evidence / limitation |
|---|---|---|---|
| FIN | Hospital-scoped COA, code uniqueness, classification and hierarchy | IMPLEMENTED_NOT_RUNTIME_VERIFIED | finance models/serializers/views; unique hospital+code and parent relation. Cross-hospital parent/cycle enforcement needs focused tests. |
| FIN | Fiscal years | NOT_IMPLEMENTED | FinancialPeriod exists; fiscal-year entity/API not found. |
| FIN | Period create, date boundaries, open/closed and close action | IMPLEMENTED_NOT_RUNTIME_VERIFIED | FinancialPeriod and close/list/create endpoints/services; no runtime or concurrency verification. |
| FIN | Journal headers/lines and draft create/edit | IMPLEMENTED_NOT_RUNTIME_VERIFIED | JournalEntry/JournalLine, serializers and service layer. |
| FIN | Decimal precision, one-sided lines and balanced posting | IMPLEMENTED_NOT_RUNTIME_VERIFIED | Decimal(18,2), DB line check and service posting balance checks; not executed. |
| FIN | Submit/approve/reject and maker-checker | NOT_IMPLEMENTED | Status choices are draft/posted; no approval state/actions found. Post permission is a direct post transition. |
| FIN | Permission-guarded posting and open-period check | IMPLEMENTED_NOT_RUNTIME_VERIFIED | View permission map and posting service checks; no permission-denial test run. |
| FIN | Reversal journal and linkage | NOT_IMPLEMENTED | No reverse endpoint/service or original/reversal relation found. |
| FIN | Posted header/line immutability | PARTIALLY_IMPLEMENTED | Model guards and PostgreSQL UPDATE/DELETE trigger exist; no INSERT trigger for posted parent. |
| FIN | General ledger and trial balance | IMPLEMENTED_NOT_RUNTIME_VERIFIED | Views aggregate posted lines; reconciliation not executed. |
| FIN | Vouchers, AR/AP, supplier accounting, expenses, petty cash, bank reconciliation, cost centres | NOT_IMPLEMENTED | No complete Finance subledger/API found; BIL/PAY are adjacent operational modules, not a general ledger subledger. |
| FIN | P&L, balance sheet, cash flow, tax and adjustment approvals | PARTIALLY_IMPLEMENTED | Trial balance exists; full statements/tax/adjustment approval absent. Policy/basis requires owner approval. |
| FIN | INS/GOV/payroll mappings and integrated posting | REQUIRES_HOSPITAL_POLICY_APPROVAL | Mapping models/consumers exist, but actual account mappings and policies are hospital-owned. |
| INS | Insurer/TPA masters and patient policy linkage | IMPLEMENTED_NOT_RUNTIME_VERIFIED | insurance models, APIs and migrations; not executed. |
| INS | Eligibility and preauthorization | PARTIALLY_IMPLEMENTED | Local records/actions exist; external verification is gated. |
| INS | Claims, review, resubmission, documents, status history | IMPLEMENTED_NOT_RUNTIME_VERIFIED | Domain models/services/routes/tests exist; full UI persistence unverified. |
| INS | Settlements and patient invoice/payment linkage | PARTIALLY_IMPLEMENTED | Settlement/payment and FIN outbox path exist; remittance-to-ledger reconciliation not proven. |
| INS | External payer/TPA exchange | BLOCKED_BY_DEPENDENCY | Provider contract, credentials and connectivity unavailable/unapproved; adapters are gated. |
| INS | Frontend claims/preauthorization lifecycle | PARTIALLY_IMPLEMENTED | InsuranceWorkspace/API exist; implementation matrix says write-workflow UI/provider transmission incomplete. |
| GOV | Scheme/package masters and beneficiary enrollment | IMPLEMENTED_NOT_RUNTIME_VERIFIED | government_schemes models, services and routes; runtime unverified. |
| GOV | External eligibility verification | BLOCKED_BY_DEPENDENCY | No actual scheme provider response verified; external integration gated. |
| GOV | Local authorization submission/decision | PARTIALLY_IMPLEMENTED | Local actions exist; external decision path absent. |
| GOV | Claims, contribution, documents, settlement and invoice/payment link | PARTIALLY_IMPLEMENTED | Local records/services exist; end-to-end external settlement/reconciliation incomplete. |
| GOV | Government provider integration | BLOCKED_BY_DEPENDENCY | Requires approved provider contract, credentials and response semantics. |
| GOV | Frontend scheme workspace | PARTIALLY_IMPLEMENTED | Registry marks partial; generic workspace serves some actions; no dedicated feature folder found. |
| RPT | Role-scoped dashboards and aggregate APIs | IMPLEMENTED_NOT_RUNTIME_VERIFIED | reporting services/views; output authorization not executed. |
| RPT | Operational volume, department, lab, pharmacy and occupancy reports | IMPLEMENTED_NOT_RUNTIME_VERIFIED | Services/routes exist; source reconciliation not run. |
| RPT | Financial summary | PARTIALLY_IMPLEMENTED | Endpoint exists; not equivalent to reconciled financial statements. |
| RPT | Export creation/download | IMPLEMENTED_NOT_RUNTIME_VERIFIED | Models/services/routes exist; authorization/file lifecycle not exercised. |
| RPT | Filters, drilldown and reconciliation | PARTIALLY_IMPLEMENTED | Some aggregation/drilldown exists; docs identify remaining filters/export/downstream acceptance. |
| BIL | Charges, invoice create/finalize/cancel/history | IMPLEMENTED_NOT_RUNTIME_VERIFIED | billing models/services/API/frontend and tests; not executed. |
| BIL | Hospital scope and replay/idempotency controls | IMPLEMENTED_NOT_RUNTIME_VERIFIED | Scope migrations and integration tests exist; DB not exercised. |
| BIL | Payer linkage and insurer/scheme reconciliation | PARTIALLY_IMPLEMENTED | Payer selection exists; complete external transmission/response reconciliation is missing. |
| BIL | Automatic posting to FIN | NOT_IMPLEMENTED | No approved BIL/PAY-to-FIN accounting contract/mapping found. |
| PAY | Collections/payment records and receipts | IMPLEMENTED_NOT_RUNTIME_VERIFIED | payments models/services/API and frontend exist; not run. |
| PAY | Refund request/review/approve/reject/complete | IMPLEMENTED_NOT_RUNTIME_VERIFIED | Refund model/actions/tests exist; server authorization/accounting outcomes unverified. |
| PAY | Refund/payment reconciliation and idempotency | PARTIALLY_IMPLEMENTED | Some controls exist; ledger parity and full reconciliation lifecycle not evidenced. |
| PAY | Automatic FIN posting | NOT_IMPLEMENTED | No complete mapping-backed journal contract found. |
| HR | Employee directory, employment, documents and lifecycle | IMPLEMENTED_NOT_RUNTIME_VERIFIED | HR models/services/API/UI and tests exist; not run. |
| HR | Recruitment, onboarding, leave, training, performance | IMPLEMENTED_NOT_RUNTIME_VERIFIED | Source workflows exist; persistence and permissions unverified at runtime. |
| HR | HR-to-ATT/PRL handoff | PARTIALLY_IMPLEMENTED | Entity references exist; live cross-role persistence was not verified. |
| ATT | Shifts, assignments, check-in/out and attendance records | IMPLEMENTED_NOT_RUNTIME_VERIFIED | Backend and frontend workspaces/tests exist; not executed. |
| ATT | Corrections, holidays and review | IMPLEMENTED_NOT_RUNTIME_VERIFIED | Models/services/routes exist; permissions/audit not run. |
| ATT | Attendance/leave input to payroll | PARTIALLY_IMPLEMENTED | Payroll references inputs; source-to-payroll reconciliation unverified. |
| PRL | Periods, runs, employee payroll records and payslips | IMPLEMENTED_NOT_RUNTIME_VERIFIED | Models/services/routes/UI exist; not run. |
| PRL | Salary components, structures and compensation | IMPLEMENTED_NOT_RUNTIME_VERIFIED | Configuration models/APIs exist; policy suitability not verified. |
| PRL | Statutory deductions and tax | REQUIRES_HOSPITAL_POLICY_APPROVAL | Configurable implementation exists; current legal rates/policy need HR/finance/legal sign-off. |
| PRL | Payroll accounting batch to FIN | PARTIALLY_IMPLEMENTED | Batch and FIN consumer exist; mapping and end-to-end posting unverified. |

**Feature count:** 48. **Status tally:** 22 IMPLEMENTED_NOT_RUNTIME_VERIFIED; 15 PARTIALLY_IMPLEMENTED; 6 NOT_IMPLEMENTED; 3 BLOCKED_BY_DEPENDENCY; 2 REQUIRES_HOSPITAL_POLICY_APPROVAL; 0 IMPLEMENTED_AND_RUNTIME_VERIFIED; 0 FRONTEND_ONLY; 0 BACKEND_ONLY. This tally covers the checklist above only.

## 4. Backend, frontend and API inventory

Backend organization follows Django model/serializer/view/service/URL conventions. Root routes include billing, payments, insurance, government_schemes, reporting, HR, attendance, payroll and finance under api/v1. Finance route groups cover accounts, posting mappings, periods/close, journal entries/update/post, ledger, trial balance and payroll batch posting. Other API groups cover claim/preauth/beneficiary/scheme lifecycles, invoices/payments/refunds, staff subresources, shifts/attendance, payroll and reports/exports.

Finance models: FinanceAccount, FinancePostingMapping, FinancialPeriod, JournalEntry and JournalLine. Evidence includes hospital foreign keys, protected references, unique hospital/account and hospital/journal numbers, period range check, nonnegative totals, mapping distinct-account check and exactly-one-positive-side line check. Important writes use service functions/atomic transactions, hospital scoping, row locks and audit events. INS/GOV settlements use outbox/inbox consumers; payroll exposes an accounting batch to FIN.

Frontend implementation matrix classifies BIL/PAY/HR/ATT/PRL as API-connected and FIN/INS/GOV/RPT as partial. FIN files are under features/payments; INS has InsuranceWorkspace; RPT has ReportingDashboard; GOV uses the general operational workspace rather than a dedicated feature folder. Frontend tests do not establish server persistence or authorization. Server-side permission enforcement is authoritative.

OpenAPI is generated by drf-spectacular via api/schema. Schema generation was not run, so endpoint/schema completeness is unverified; URL modules, serializers and view annotations should be reconciled before claiming contract coverage.

## 5. Integration dependency map

| Flow | Evidence | Finding |
|---|---|---|
| BIL → PAY | Invoice/payment models and APIs associate payments with billing records. | Collection workflow exists; full accounting/reconciliation is incomplete. |
| PAY → FIN | No complete mapping-backed journal contract for ordinary payments/refunds found. | Missing; approval and mapping needed. |
| INS → FIN | Finance consumes settlement outbox events and requires explicit hospital component mappings. | Integration source exists; runtime reconciliation and owner mappings remain. |
| GOV → FIN | Similar settlement outbox/mapping consumer exists. | Integration source exists; external settlement and runtime reconciliation remain. |
| HR → ATT → PRL | Staff, leave and attendance references feed payroll services. | Source integration exists; cross-workflow runtime evidence absent. |
| PRL → FIN | PayrollAccountingBatch and Finance batch posting path. | Implemented integration point; requires mappings and verification. |
| Transactions → RPT | Reporting services aggregate operational and financial modules. | Broad aggregation exists; reconciliation and role checks not run. |

Preserve outbox/inbox, source identities, retry handling and idempotency foundations. They do not replace approved mappings, reconciliation, observability or runtime tests.

## 6. Security and data integrity

Positive static evidence: hospital-scoped finance queries, uniqueness constraints, protected references, active/postable account checks, open-period posting checks, Decimal fields, action permission maps, audit calls, scoped module APIs and fail-closed external adapters.

Confirmed/likely defects requiring follow-up:

1. Migration 0002 creates journal and line triggers for UPDATE/DELETE only. The line trigger has no INSERT operation. JournalLine.save blocks ordinary inserts into posted parents but cannot protect bulk ORM or direct SQL. This is a static database-protection gap; no PostgreSQL runtime test was run.
2. Journal state only defines draft and posted. There is no submit/approve/reject maker-checker flow, so creator/submitter separation is not enforceable as an approval transition.
3. Reversal linkage and reversal generation are absent from the inspected Finance model/API.
4. Account parent same-hospital enforcement and cycle prevention were not established from inspected code; add focused tests and enforce if absent.
5. Debit-credit equality is service/posting validation rather than a cross-row database constraint. Bypass paths need careful restriction or database-safe invariants.
6. No runtime verification of hospital isolation, permission denial, audit events, concurrency, idempotency, trigger behavior or reporting reconciliation occurred.

## 7. Migrations and test coverage

Static migration inventory: FIN 0001–0003; INS 0001; GOV 0001; RPT 0001; BIL 0001–0004; PAY 0001–0003; HR 0001; ATT 0001–0002; PRL 0001. No migrations were applied.

Matching test declaration scan found approximately FIN 8, INS 8, GOV 7, RPT 7, BIL 43, PAY 14, HR 4, ATT 3 and PRL 2 declarations. This is a text-based inventory, not execution or a coverage measure. Existing test/run documentation is historical evidence and may refer to earlier snapshots.

| Acceptance area | Evidence | Result |
|---|---|---|
| FIN balance/post/period | Finance tests and source validation exist. | Runtime unverified. |
| DB immutability insert/update/delete | Trigger migration present; no test executed; insert operation missing statically. | Defect and test gap. |
| Maker-checker | No workflow state/API found. | Not implemented. |
| INS/GOV claim and settlement | Domain tests exist; providers gated. | Runtime blocked/unverified. |
| BIL/PAY lifecycle/idempotency | Multiple test files exist. | Runtime unverified. |
| HR/ATT/PRL | Test files exist, limited cross-flow evidence. | Runtime unverified. |
| RPT permissions/reconciliation/export | Test file exists. | Runtime unverified. |

No database settings values or secrets were read. No tests or test collection were executed because no isolated test database was approved for this audit.

## 8. Missing functionality and approvals

Missing or materially incomplete: fiscal years; maker-checker journal lifecycle; reversal journals; financial voucher subledgers; AR/AP; supplier invoice accounting; expenses/petty cash; bank reconciliation; cost centres; full P&L/balance sheet/cash flow/tax reporting; BIL/PAY automatic journal posting; completed external payer/scheme response and remittance reconciliation; end-to-end runtime acceptance.

Hospital owners must approve COA numbering, fiscal-year/closing/adjustment policy, mappings, reporting basis and tax treatments. HR/finance/legal owners must approve statutory payroll configuration. External payer/government connectivity requires provider endpoints, credentials, contracts and response semantics. Do not infer these rules or fabricate provider outcomes.

## 9. Recommended Batch 2 sequence

1. Add database protection for inserting lines into posted journals and PostgreSQL regressions for insert/update/delete while preserving drafts and valid posting.
2. Implement server-enforced submit/approve/reject maker-checker with creator/submitter separation, action permissions, audit and atomic state transitions.
3. Implement reversal linkage/workflow with approved accounting semantics, period checks and idempotency.
4. Confirm owner decisions, then implement fiscal-year/period and close/adjustment rules with overlap/concurrency tests.
5. Approve explicit BIL/PAY/INS/GOV/PRL account mapping and reconciliation contracts; preserve fail-closed behavior.
6. Build missing accounting subledgers and financial statements from approved requirements, not duplicate adjacent operational records.
7. Complete frontend lifecycle/actions and test API-backed persistence and denied actions.
8. Run focused suites only against an explicitly approved isolated database; reconcile reports to posted source transactions.

## 10. Exact files inspected

Repository/routing: backend/config/urls.py; frontend/src/features/modules/moduleRegistry.ts; frontend/src/features/modules/moduleRegistry.test.ts.

FIN: backend/apps/finance/{models.py,serializers.py,views.py,services.py,urls.py,tasks.py,tests.py}; migrations 0001_initial.py, 0002_immutable_posted_journals.py, 0003_financepostingmapping.py; frontend/src/features/payments/{FinanceWorkspace.tsx,FinanceJournalPanel.tsx,api.ts,FinanceWorkspace.test.tsx}.

INS: backend/apps/insurance/{models.py,serializers.py,views.py,services.py,permissions.py,adapters.py,contracts.py,urls.py,tests.py,migrations/0001_initial.py}; frontend/src/features/insurance/{InsuranceWorkspace.tsx,api.ts,types.ts,InsuranceWorkspace.test.tsx}.

GOV: backend/apps/government_schemes/{models.py,serializers.py,views.py,services.py,permissions.py,adapters.py,contracts.py,urls.py,tests.py,migrations/0001_initial.py}.

RPT: backend/apps/reporting/{models.py,serializers.py,views.py,services.py,exports.py,urls.py,tests.py,migrations/0001_initial.py}; frontend/src/features/reporting/{ReportingDashboard.tsx,api.ts,ReportingDashboard.test.tsx}.

BIL: backend/apps/billing/{models.py,serializers.py,views.py,services.py,access.py,tasks.py,urls.py,tests.py,test_integration_idempotency.py,test_a2_invoice_lifecycle.py,test_invoice_items_api.py}; migrations 0001–0004; frontend/src/features/billing/{BillingWorkspace.tsx,api.ts,BillingWorkspace.test.tsx}.

PAY: backend/apps/payments/{models.py,serializers.py,views.py,services.py,urls.py,tests.py,test_a4_refunds.py}; migrations 0001–0003; frontend/src/features/payments/{PaymentShared.tsx,api.ts}.

HR: backend/apps/hr/{models.py,serializers.py,views.py,services.py,urls.py,tests.py,migrations/0001_initial.py}; frontend/src/features/hr/{HrWorkspace.tsx,EmployeeProfilePanel.tsx,RecruitmentOnboardingPanel.tsx,api.ts,types.ts,HrWorkspace.test.tsx}.

ATT: backend/apps/attendance/{models.py,serializers.py,views.py,services.py,urls.py,tests.py}; migrations 0001–0002; frontend/src/features/attendance/{AttendanceWorkspace.tsx,api.ts,types.ts,AttendanceWorkspace.test.tsx}.

PRL: backend/apps/payroll/{models.py,serializers.py,views.py,services.py,urls.py,tests.py,migrations/0001_initial.py}; frontend/src/features/payroll/{PayrollWorkspace.tsx,api.ts,types.ts,PayrollWorkspace.test.tsx}.

Project docs: README.md; docs/fr-finance.md, docs/fr-payroll.md, docs/fr-attendance.md; docs/frontend/MODULE_IMPLEMENTATION_MATRIX.md, API_INTEGRATION_MATRIX.md, BACKEND_INTEGRATION_BLOCKERS.md; docs/integration/ROLE_MODULE_ACTION_MATRIX.md, FRONTEND_BACKEND_INTEGRATION_MATRIX.md, 05_CROSS_MODULE_WORKFLOW_VERIFICATION.md, 07_TEST_EXECUTION_REPORT.md, 08_REMAINING_BLOCKERS.md, 04_DATABASE_INTEGRITY_REPORT.md.

The audit scope is the nine assigned modules, not every unrelated clinical application in the repository.

## 11. Checks performed and final disposition

- Read the supplied task, checked branch/HEAD/remote/status, and inspected relevant source, migration, frontend and integration documentation.
- Counted matching test declarations with a text scan; did not execute tests.
- Did not run Django startup, test collection, frontend build, browser, OpenAPI generation, migrations, SQL, Docker or external API calls.
- No database was accessed. No application source, environment, dependencies or database records were modified. Existing user changes were preserved.
- The only file created for this audit is this report.

Disposition: preserve the existing modules and incrementally correct the verified gaps. The nine-module scope is not fully accepted or runtime-verified. Do not begin broader accounting automation until the integrity workflow and required owner/provider decisions are resolved.
