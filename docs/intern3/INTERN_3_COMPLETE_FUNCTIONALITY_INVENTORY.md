# Intern 3 — Complete Functionality Inventory (All 212 Requirements)

**Audit Date:** 2026-12-31  
**Current Branch / HEAD:** `integration/full-stack-44-modules` / `54b9d0ec631796d08009ec47ab6b84cb6680440e` (+ uncommitted P0 fixes)  
**Latest Finance/Billing Branch (Inspected):** `origin/feature/finance-hrms-integration` / `ac71863`  
**Total Requirements:** 212 (`FIN` 24, `INS` 16, `GOV` 40, `RPT` 47, `BIL` 25, `PAY` 17, `HR` 15, `ATT` 14, `PRL` 14)

> **Note on SRS Baseline:** The external Word/PDF documents referenced in historical repo notes are not committed in this checkout. Functional descriptions and stable audit IDs (`FIN-001`..`PRL-014`) are grounded in the committed functional specs (`docs/fr-finance.md`, `docs/fr-attendance.md`, `docs/fr-payroll.md`, `docs/QUALITY_FULL_STACK_TRACEABILITY.md`, `docs/finance/*`, `docs/intern-3/*`, `docs/pending-policy-register.md`) and inspected source code. Full 12-field tables per module are in each module's `*_COMPLETE_AUDIT.md`.

---

## 1. FIN — Finance and Accounting (24 Requirements | Strict: 0.0% | Source-Complete: 41.7%)
- **Source-Complete / Verification Pending (10):** `FIN-001` Chart of Accounts, `FIN-002` General Ledger, `FIN-005` Trial Balance & Export, `FIN-006` Journal Entries & Balanced Posting, `FIN-007` Maker-Checker & Reversal, `FIN-013` Cost Centres, `FIN-014` Dept Revenue & Expenditure, `FIN-017` Financial Adjustments (mounted in `urls.py`), `FIN-019` Journal Attachments (scan task fixed), `FIN-020` Fiscal Years & Period Close.
- **Partially Implemented (10):** `FIN-003` AR Subledger (manual only on `54b9d0e`; `ac71863` adds `billing_intake.py`/`sync.py`), `FIN-004` AP Subledger, `FIN-008` Receipt Vouchers, `FIN-009` Payment Vouchers, `FIN-010` Contra Vouchers, `FIN-011` Expense Management (`scan_finance_expense_evidence_task` still missing in `tasks.py` on `54b9d0e`, fixed on `ac71863`), `FIN-012` Petty Cash, `FIN-015` P&L & Balance Sheet, `FIN-016` Cash Flow Statement, `FIN-024` Bank Reconciliation.
- **Not Implemented (1):** `FIN-018` Tax Calculations & Statutory Reporting.
- **Blocked — Policy / Authority Approval (3):** `FIN-021` Finance Policy Governance & Opening Balances, `FIN-022` BIL/PAY-to-Finance GL Integration, `FIN-023` INS/GOV/PRL GL Mapping Activation.
- **Detailed Audit:** [FIN_COMPLETE_AUDIT.md](FIN_COMPLETE_AUDIT.md)

## 2. INS — Insurance (16 Requirements | Strict: 0.0% | Source-Complete: 50.0%)
- **Source-Complete / Verification Pending (8):** `INS-001` Insurer Master, `INS-002` TPA Master, `INS-003` Patient Insurance Policy, `INS-004` Local Policy Validation, `INS-007` Claim Preparation, `INS-008` Claim Submission & Status Tracking, `INS-009` Query/Rejection & Resubmission, `INS-012` Patient/Insurer Liability & Copay.
- **Partially Implemented (5):** `INS-005` Eligibility Verification (local only), `INS-006` Preauthorization Lifecycle (local only), `INS-010` Settlement Processing (local advice only), `INS-011` Short-Payment & Deduction Handling, `INS-013` Insurance Reconciliation & Receivables (`ins.claim.settled.v1` FIN mapping pending).
- **Not Implemented (1):** `INS-014` Insurance Reporting (frontend calls `/insurance/reports/claims/`, missing in backend `urls.py`).
- **Blocked — External Dependency (2):** `INS-015` External Payer/TPA Gateway (424), `INS-016` External Document Binary Storage (`apps.documents` unavailable, 424).
- **Detailed Audit:** [INS_COMPLETE_AUDIT.md](INS_COMPLETE_AUDIT.md)

## 3. GOV — Government Schemes, Quality & System Admin (40 Requirements | Strict: 0.0% | Source-Complete: 97.5%)
- **Implemented — Verification Pending (39):**
  - *Quality (`FR-QLT §49`):* `GOV-001` Categories/Severity, `GOV-002` Incident/Grievance Registration, `GOV-003` Status History & Audit Trail (`QualityEntityHistoryView` + `QualityRecordActions.tsx`), `GOV-004` Quality Indicator Analytics & Dashboard, `GOV-015` Med/Safety Incidents, `GOV-016` Incident Investigation, `GOV-017` Grievance Resolution/Closure, `GOV-018` Patient Feedback Capture & Escalation (`GET`/`POST /quality/feedback/`, `linked_grievance_*`), `GOV-019` Infection Control, `GOV-020` CAPA Management, `GOV-021` Audit Checklists (`activate`/`retire`) & Runs, `GOV-024` End-to-End Incident/Grievance Traceability.
  - *Gov Schemes (`FR-GOV §31`):* `GOV-005` Scheme Master (`activate`/`suspend`/`retire`), `GOV-006` Beneficiary Enrollment & Correction, `GOV-007` Local Eligibility Documentation, `GOV-008` Package & Treatment Info (`GovTreatmentPackageVersion`, `effective_from/to`, `activate`/`retire`), `GOV-009` Authorization Tracking (`submit`/`decide`/`resubmit`), `GOV-010` Claim Documentation & Verification (`GovClaimDocumentVerifyView`, fail-closed `424` binary guard), `GOV-011` Claim Status Tracking, `GOV-012` Settlement Tracking & Reversal (`settle/reverse/`), `GOV-013` Patient Contribution Recording, `GOV-014` Scheme Utilization Reporting & Export, `GOV-025` Scheme Financial Transaction & Settlement Tracking (`/financial-transactions/`).
  - *System Admin (`FR-SYS §52`):* `GOV-022` Security/Compliance Evidence & Retention (`ComplianceEvidenceRecord` + `ComplianceEvidencePanel.tsx`), `GOV-026` System Configuration, `GOV-027` User Activity Monitoring, `GOV-028` Login History, `GOV-029` Clinical Access Audit, `GOV-030` Financial Audit, `GOV-031` Permission Audit, `GOV-032` Data Export Audit, `GOV-033` System Error Logging (`/audit/errors/`), `GOV-034` Automated DB Backups, `GOV-035` File Storage Backups (`file_storage_status` + `SystemBackupRetryView`), `GOV-036` Backup Verification, `GOV-037` Controlled Restoration, `GOV-038` System Health Monitoring, `GOV-039` Authorized Configuration History & Rollback, `GOV-040` Authorized Audit Record Retrieval (`sys.audit.viewed`).
- **Partially Implemented (0):** None.
- **External Blocked (1):** `GOV-023` External Government Scheme Eligibility/Authorization Interface (`GovExternalRequestLog` local tracking implemented; live portal `424` until empanelment & approved interface).
- **Blocked — Policy / Authority Approval (3):** `GOV-013` Official Empanelment & Tariffs, `GOV-039` Holiday/Working Hours Governance, `GOV-040` Extended Bed/Store/Logo Policy.
- **Blocked — External Dependency (2):** `GOV-006` External Scheme Eligibility (424), `GOV-007` External Scheme Claim Transmission (424).
- **Detailed Audit:** [GOV_COMPLETE_AUDIT.md](GOV_COMPLETE_AUDIT.md)

## 4. RPT — Reports and Analytics (47 Requirements | Strict: 0.0% | Source-Complete: 95.7%)
- **Implemented — Verification Pending (45):**
  - *Dashboard Metrics (`RPT-001`..`011`, `RPT-013`..`018`):* Patient totals, daily visits, OPD/IPD/ER volumes, appointments, bed occupancy, lab, pharmacy, collections, revenue, receivables, insurance claims, employee attendance (`attendance_summary`), inventory alerts, equipment-maintenance alerts (`asset_maintenance`), and patient feedback.
  - *Operational Report Families (`RPT-019`..`028`, `RPT-030`..`035`):* Reception, OPD, IPD, Nursing/MAR (`/nursing-mar/`), Emergency, OT (`/ot-utilization/`), Lab, Radiology, Pharmacy, Billing discount/refund, Insurance settlement, HR/Attendance/Leave/Payroll (`/hr-summary/`, `/attendance-summary/`, `/payroll-summary/`), Inventory, Asset maintenance/calibration (`/asset-maintenance/`), Quality incident/CAPA, and Consolidated management reports.
  - *Filters, Sorting, Exports, Reconciliation & Security (`RPT-036`..`047`):* Date-range, department, hospital-scoped doctor (`resolve_scoped_doctor`), model-validated status (`resolve_status_filter`), search, allowlisted query/aggregate sorting (`resolve_ordering_param`), pagination, PDF/XLSX export, print-ready output, source reconciliation (`/reconciliation/`), and export permission/hospital isolation.
- **Partially Implemented (2):** `RPT-012` Expense dashboard metric (distinguishes `FinanceExpenseDraft` lifecycle, `FinanceExpensePayout` releases, and posted GL `EXPENSE` lines; full GL recognition pending approved `FR-FIN` account mappings), `RPT-029` Finance GL/TB/P&L/BS/AR/AP reports (Trial Balance from posted `JournalLine`s, AR/AP subledgers, and unmapped exceptions surfaced; opening balances & period-close policies remain provisional until Finance policy approval).
- **Detailed Audit:** [RPT_COMPLETE_AUDIT.md](RPT_COMPLETE_AUDIT.md)

## 5. BIL — Billing (25 Requirements | Strict: 0.0% | Source-Complete: 52.0%)
- **Source-Complete / Verification Pending (13):** `BIL-001` Charge Intake, `BIL-002` Consolidated Invoices, `BIL-003` Finalization & Immutable Totals, `BIL-004` Draft Cancellation, `BIL-005` Invoice PDF, `BIL-006` OPD Billing, `BIL-008` Lab Billing, `BIL-009` Radiology Billing, `BIL-010` Pharmacy Billing, `BIL-011` OT/Procedure Billing, `BIL-021` Invoice Fields & Traceability, `BIL-022` Gross/Net/Outstanding Calculations, `BIL-023` Duplicate Prevention & Idempotency.
- **Partially Implemented (8):** `BIL-007` IPD Billing (no `IPD` enum), `BIL-012` Room & Bed Billing (no daily accrual), `BIL-013` Nursing Billing, `BIL-015` Emergency Billing (no `ER` enum), `BIL-016` Advance Adjustment (depends on PAY-008), `BIL-017` Discounts & Concessions (no approval workflow), `BIL-020` Payer Selection (UI not wired), `BIL-025` Reconciliation Replay.
- **Not Implemented (3):** `BIL-014` Package Billing, `BIL-018` Tax Calculations (hardcoded `0.00`), `BIL-019` Credit & Debit Adjustments (409 `INVOICE_CANCELLATION_REQUIRES_CREDIT_NOTE`).
- **Blocked — Policy / Authority Approval (1):** `BIL-024` Billing-to-Finance GL Integration.
- **Detailed Audit:** [BIL_COMPLETE_AUDIT.md](BIL_COMPLETE_AUDIT.md)

## 6. PAY — Payments (17 Requirements | Strict: 0.0% | Source-Complete: 52.9%)
- **Source-Complete / Verification Pending (9):** `PAY-001` Payment Collection, `PAY-002` Cash Mode, `PAY-003` UPI & Card Modes, `PAY-006` Partial & Full Payments, `PAY-009` Receipt PDF, `PAY-010` Invoice Allocation & Balance Updates, `PAY-011` Refund Request & Maker-Checker, `PAY-012` Refund Completion & Acknowledgement PDF, `PAY-015` Multi-Hospital Isolation on Payment/Refund Lists (fixed on `54b9d0e`; still open on `ac71863`).
- **Partially Implemented (4):** `PAY-004` Bank Transfer & Cheque (frontend omits them), `PAY-005` Insurance Settlement Linkage, `PAY-014` Cash Counter & Collections Summary (no drawer close), `PAY-017` Payment-to-Finance GL Integration.
- **Not Implemented (3):** `PAY-007` Split Multi-Method Payment, `PAY-008` Advance Receipts & Deposit Wallet, `PAY-013` Payment Reversals.
- **Blocked — External Dependency (1):** `PAY-016` Online Payment Gateway Integration.
- **Detailed Audit:** [PAY_COMPLETE_AUDIT.md](PAY_COMPLETE_AUDIT.md)

## 7. HR — Human Resources (15 Requirements | Strict: 0.0% | Source-Complete: 66.7%)
- **Source-Complete / Verification Pending (10):** `HR-001` Employee Master, `HR-002` Onboarding & Checklist, `HR-003` Documents & Versioning, `HR-004` Dept & Designation Master, `HR-005` Employment Types & Lifecycle, `HR-006` Transfers & Separation, `HR-008` Qualifications & Credentials, `HR-009` Training & Performance, `HR-010` Emergency Contacts, `HR-012` Confidential Field Access.
- **Partially Implemented (5):** `HR-007` Leave Records & Approval (no approve/reject endpoint), `HR-011` Recruitment & Hiring (`HrWorkspace.tsx` has Attendance placeholder), `HR-013` IAM User & Doctor Linking (raw UUID input), `HR-014` HR-to-ATT/PRL Integration, `HR-015` HR Reporting & Overview.
- **Detailed Audit:** [HR_COMPLETE_AUDIT.md](HR_COMPLETE_AUDIT.md)

## 8. ATT — Attendance (14 Requirements | Strict: 0.0% | Source-Complete: 50.0%)
- **Source-Complete / Verification Pending (7):** `ATT-001` Attendance Capture & History, `ATT-004` Shift Definitions, `ATT-005` Shift Assignments, `ATT-007` Corrections & Maker-Checker, `ATT-010` Overtime Calculation, `ATT-011` HR Leave Integration, `ATT-013` Monthly Reports & CSV.
- **Partially Implemented (6):** `ATT-002` Check-In/Check-Out (no UI), `ATT-003` Geofenced Self Check-In (`R-12` blocks self-service, no UI), `ATT-006` Holiday Calendar (no `hospital` FK, no UI), `ATT-008` Late/Early Tracking (manual only), `ATT-009` Absence/Week-Off Tracking (manual only), `ATT-014` ATT-to-PRL Integration (`HrWorkspace` placeholder).
- **Blocked — External Dependency (1):** `ATT-012` Biometric Device Integration.
- **Detailed Audit:** [ATT_COMPLETE_AUDIT.md](ATT_COMPLETE_AUDIT.md)

## 9. PRL — Payroll (14 Requirements | Strict: 0.0% | Source-Complete: 57.1%)
- **Source-Complete / Verification Pending (8):** `PRL-001` Salary Components, `PRL-002` Salary Structures, `PRL-004` Period & Run Calculation, `PRL-005` Earnings & Proration, `PRL-007` Overtime & Night Shift Allowance, `PRL-010` Payslip PDF & Self-Service (hospital-scoped on `54b9d0e`), `PRL-011` Salary Disbursement (hospital-scoped on `54b9d0e`), `PRL-013` Payroll Register CSV (hospital-scoped on `54b9d0e`).
- **Partially Implemented (8):** `PRL-003` Payroll Profiles (`is_payroll_eligible: false` hardcoded, no PATCH), `PRL-006` ATT/Leave Snapshot (missing `hospital_id` scoping on PRL views), `PRL-009` Maker-Checker Approval/Rejection (UI lacks Reject button), `PRL-010` Payslip PDF & Self-Service (missing `hospital_id` scoping), `PRL-011` Salary Disbursement (missing `hospital_id` scoping), `PRL-012` Adjustments & Advances (no create UI), `PRL-013` Payroll Register CSV (missing `hospital_id` scoping), `PRL-014` Payroll-to-FIN Batch (no UI post trigger, FIN mapping policy-gated).
- **Blocked — Policy / Authority Approval (1):** `PRL-008` Statutory Deductions PF/ESI/PT/TDS (legal rates unapproved; UI lacks create form).
- **Detailed Audit:** [PRL_COMPLETE_AUDIT.md](PRL_COMPLETE_AUDIT.md)
