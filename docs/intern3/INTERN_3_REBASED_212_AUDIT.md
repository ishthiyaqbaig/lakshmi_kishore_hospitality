# Intern 3 | rebased source trace

Baseline 0fcd29e plus local fixes. The nine module checklists supply the denominator. Finance uses the supplied Section 32 numbering. References below are literal definition or filename matches from the earlier audit, excluding tests and migrations. A match identifies a review location only. Missing references need manual tracing. No completion percentage is inferred. See the verification notes for separate runtime results.

## Verification record

The 212 rows are source trace candidates. A shared workspace or model can cover several rows. The references are not individual acceptance results. No tests accessed Neon. All test users, approvals, monetary amounts, grants, counters and mappings were synthetic. No hospital settings were applied.

| Scope | Isolated PostgreSQL tests passed | Evidence and limits |
|---|---:|---|
| FIN | 272 | Journal controls, policy, AP acknowledgement rollback, duplicate posting and reversal. FIN-022 remains BLOCKED — PENDING FINANCE OWNER APPROVAL. |
| BIL | 42 | Charge intake uses the transaction hospital for one tax calculation. Consolidation, cancellation, replay and invoice PDF checked. |
| PAY | 14 | Payment history, collections, refunds and concurrent access. No live payment provider. |
| HR | 4 | Employee records and scope. Ancillary department lookup denied for the browser fixture. |
| ATT | 4 | Shifts, attendance, corrections and leave. No physical device acceptance. |
| PRL | 5 | Payroll profiles use employee department scope. Approved batch posted and replayed once in Finance in the extended test. |
| INS | 9 | Eligibility, authorization, copay, settlement, claim summary, isolation and concurrent collection. See limitations below. |
| GOV | 132 | Nine Government schemes tests and 123 Quality cases as collected. Includes repeated fixture cases. No live portal acceptance. |
| RPT | 12 | Reporting tests cover several metrics per case. See the last column of the reporting table. |

### Reproduction and evidence

- Backend from backend/ with config.settings.test, isolated mode and PostgreSQL 18 on loopback. The combined nine-module run passed 494 cases with zero failures and skips (allninefinal.xml). The table above describes this run. After subsequent coverage and payment changes the separate Insurance run passed 9 and Payments passed 15 (inslast.xml and revpay.xml). Finally payguard.xml recorded two passing cases and eight deselected, including a new guard for legacy advance applications. Totals overlap. No full rerun after these changes. A legacy wallet cannot spend through direct application. The API returns 409 pending reconciliation to a confirmed receipt. Test reviewed Billing advances separately.
- Authenticated Chrome on loopback passed the four-user Finance scenario (auditfin9), including procurement import, AP posting and reallocation, AR, funded petty cash settlement, financial adjustment, voucher posting, bank reconciliation and period reopening checked in PostgreSQL. Corrections were to the isolated fixture and browser selectors. The initial unapproved mapping, missing reviewer limit and insufficient cash scenarios were rejected. The separate expense scenario (auditexp) exercised correction and approval. The eight browser probes in scopeall used authenticated sessions and are included in that separate 24-case selection. Logs are in ../nc-verify-ac71863 outside source control.
- See [policy traceability](FIN_BIL_PAY_INS_POLICY_TRACEABILITY.md) for 82 Finance, Billing, Payments and Insurance entries.
- Django check reported no issues and makemigrations --check --dry-run detected no changes. Payments 0008 once again depends on 0007, leaving branch convergence to the existing merge migration. Both fresh test schemas and the existing isolated preview upgrade ran. No deployment migration was attempted.
- Frontend from frontend/ with npm test -- src/features/payments src/features/billing src/features/insurance src/features/hr src/features/attendance src/features/payroll src/features/quality src/features/reporting finance (26 files, 128 passed). Selection does not prove every feature has its own suite. npm run build passed with a chunk size warning.
- Chrome used a built frontend, isolated API and loopback-only requests. The Finance policy runner used browser logins for Billing and Finance and checked draft editing, reversal history, missing AP posting visibility, separation of duties, policy version comparison and replay. Other Chrome probes used authenticated test sessions. These are page and response checks, not full mutation workflows. Evidence files outside Git are revchrome5, probe1, probe2 and probe4 in the same verification directory.
- The initial payroll-only account received 403 on HR and Attendance and a genuine 500 on payroll profiles. After correction and separate role fixtures, Payroll profiles and accounting batches, HR employees, Attendance shifts and monthly records, Insurance claims summary, Government scheme filtering, Quality indicators, management report queries and Payments/refunds responded 200. Some secondary HR and department calls still returned 403. Permissions were not expanded to silence these errors.

### Outstanding acceptance

- The extended test_prl_end_to_end_calculation_maker_checker_payment_and_pdf uses employee and attendance data, a separate approver, all four generated payroll components, balanced journal totals and a single posted source after replay. The Finance service is invoked directly. An operator-driven multi-session handoff remains unverified.
- INS-011 needs evidence for the complete short-payment dispute and correction lifecycle. INS-014 now displays the protected claims report by status and totals. Scoped insurer and TPA totals, expiry filters and a claim creation snapshot have isolated coverage. Live payer parity remains unverified. INS-015 uses FailClosedExternalPayerAdapter. INS-016 needs binary-storage and scanning acceptance beyond metadata. Do not infer Finance posting from an insurance receipt.
- Government scheme verification without an authorized provider must fail closed. The local verification covers PostgreSQL locking, CSV negotiation, authorization, reconciliation and controlled posting with synthetic mappings. Quality scenarios include investigation, review, corrective action and template approval prerequisites.
- Hospital representatives must decide POL-001 through POL-010, mappings, recognition, taxes, custody limits and production authority. External owners must validate payer, scheme, payment, biometric and document interfaces. No actual signoff is recorded.
- Before release, finish the report-by-report reconciliations below, validate the full role matrix, and run operator-driven Chrome creation, rejection, correction and reversal across all workspaces. Completion remains unquantified.

## FIN (24)

| ID | Requirement | Backend reference | Frontend reference |
|---|---|---|---|
| FIN-001 | Chart of accounts | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` |
| FIN-002 | General ledger | `backend/apps/finance/views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` |
| FIN-003 | Accounts receivable | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceSubledgerPanel.tsx` |
| FIN-004 | Accounts payable | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceSubledgerPanel.tsx` |
| FIN-005 | Supplier invoices | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceSubledgerPanel.tsx` |
| FIN-006 | Department revenue and expenditure | `backend/apps/finance/views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` |
| FIN-007 | Trial balance | `backend/apps/finance/views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` |
| FIN-008 | Journals | `backend/apps/inventory/contracts.py` | `frontend/src/features/payments/FinanceJournalPanel.tsx` |
| FIN-009 | Receipt vouchers | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceDraftVoucherWorkflow.tsx` |
| FIN-010 | Payment vouchers | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceDraftVoucherWorkflow.tsx` |
| FIN-011 | Contra vouchers | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceDraftVoucherWorkflow.tsx` |
| FIN-012 | Expenses | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceExpenseDraftWorkspace.tsx` |
| FIN-013 | Petty cash | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinancePettyCashFundWorkspace.tsx` |
| FIN-014 | Bank reconciliation | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` |
| FIN-015 | Cost centres | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` |
| FIN-016 | Profit and loss | `backend/apps/finance/views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` |
| FIN-017 | Balance sheet | `backend/apps/finance/views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` |
| FIN-018 | Cash flow | `backend/apps/patients/radiology_portal_views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` |
| FIN-019 | Adjustments | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceAdjustmentWorkspace.tsx` |
| FIN-020 | Tax reporting | `backend/apps/finance/tax_register.py` | `frontend/src/features/payments/FinanceGovernance.tsx` |
| FIN-021 | Source reconciliation | `backend/apps/finance/source_controls.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` |
| FIN-022 | Policy governance | `backend/apps/finance/governance.py` | `frontend/src/features/payments/FinanceGovernance.tsx` |
| FIN-023 | Balanced posting | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceJournalPanel.tsx` |
| FIN-024 | Period close | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` |

## BIL (25)

| ID | Requirement | Backend reference | Frontend reference |
|---|---|---|---|
| BIL-001 | Charge Intake & Itemization | `backend/apps/billing/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-002 | Consolidated Patient Invoices | `backend/apps/billing/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-003 | Invoice Finalization & Immutable Totals | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-004 | Draft Invoice Cancellation | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-005 | Invoice PDF & Download | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-006 | OPD Billing | `backend/apps/billing/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-007 | IPD Billing | `backend/apps/billing/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-008 | Laboratory Billing | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-009 | Radiology Billing | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-010 | Pharmacy Billing | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-011 | Procedure & Surgery (OT) Billing | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-012 | Room & Bed Billing | `backend/apps/billing/clinical.py` | `frontend/src/features/billing/BillingOperations.tsx` |
| BIL-013 | Nursing & Service Billing | `backend/apps/billing/clinical.py` | `frontend/src/features/billing/BillingOperations.tsx` |
| BIL-014 | Package Billing | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-015 | Emergency Billing | `backend/apps/billing/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-016 | Advance Payment Adjustment | `backend/apps/payments/advances.py` | `frontend/src/features/billing/BillingOperations.tsx` |
| BIL-017 | Discounts & Concessions | `backend/apps/billing/policy.py` | `frontend/src/features/billing/BillingOperations.tsx` |
| BIL-018 | Tax Calculations | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingOperations.tsx` |
| BIL-019 | Credit & Debit Adjustments | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingOperations.tsx` |
| BIL-020 | Outstanding Balances & Payer Selection | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-021 | Required Invoice Fields & Traceability | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-022 | Gross, Net & Outstanding Calculations | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-023 | Duplicate Billing Prevention & Idempotency | `backend/apps/integration/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| BIL-024 | Billing-to-Finance GL Integration | `backend/apps/finance/source_controls.py` | `frontend/src/features/billing/BillingOperations.tsx` |
| BIL-025 | Charge Idempotency & Reconciliation Replay | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |

## PAY (17)

| ID | Requirement | Backend reference | Frontend reference |
|---|---|---|---|
| PAY-001 | Payment Collection | `backend/apps/payments/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| PAY-002 | Cash Payment Mode | `backend/apps/payments/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| PAY-003 | UPI & Card Payment Modes | `backend/apps/payments/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| PAY-004 | Bank Transfer & Cheque Modes | `backend/apps/payments/models.py` | `frontend/src/features/payments/paymentUtils.ts` |
| PAY-005 | Insurance Settlement Payments | `backend/apps/payments/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| PAY-006 | Partial & Full Payments | `backend/apps/payments/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| PAY-007 | Multiple Split Payment Methods | `backend/apps/payments/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| PAY-008 | Advance Receipts & Deposit Wallet | `backend/apps/payments/views.py` | `frontend/src/features/billing/BillingOperations.tsx` |
| PAY-009 | Payment References & Receipt PDF | `backend/apps/payments/views.py` | `frontend/src/features/payments/PaymentShared.tsx` |
| PAY-010 | Invoice Allocation & Balance Updates | `backend/apps/payments/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| PAY-011 | Refund Request & Maker-Checker Approval | `backend/apps/payments/views.py` | `frontend/src/features/payments/PaymentShared.tsx` |
| PAY-012 | Refund Completion & Acknowledgement PDF | `backend/apps/payments/views.py` | `frontend/src/features/payments/PaymentShared.tsx` |
| PAY-013 | Payment Reversals | `backend/apps/payments/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` |
| PAY-014 | Cash Counter & Daily Collections Summary | `backend/apps/payments/views.py` | `frontend/src/features/payments/PaymentShared.tsx` |
| PAY-015 | Multi-Hospital Isolation on Payment Lists | `backend/apps/payments/views.py` | `frontend/src/features/payments/PaymentShared.tsx` |
| PAY-016 | Online Payment Gateway Integration | Trace pending | Trace pending |
| PAY-017 | Payment-to-Finance GL Integration | `backend/apps/finance/reconcile_accounts.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` |

## HR (15)

| ID | Requirement | Backend reference | Frontend reference |
|---|---|---|---|
| HR-001 | Employee Master Records | `backend/apps/hr/models.py` | `frontend/src/features/hr/HrWorkspace.tsx` |
| HR-002 | Employee Onboarding & Checklist | `backend/apps/hr/models.py` | `frontend/src/features/hr/RecruitmentOnboardingPanel.tsx` |
| HR-003 | Employee Documents & Versioning | `backend/apps/hr/models.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` |
| HR-004 | Department & Designation Master | `backend/apps/hr/models.py` | `frontend/src/features/hr/HrWorkspace.tsx` |
| HR-005 | Employment Types & Lifecycle Events | `backend/apps/hr/models.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` |
| HR-006 | Employee Transfers & Separation | `backend/apps/hr/services.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` |
| HR-007 | Leave Records & Approval Workflow | `backend/apps/hr/models.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` |
| HR-008 | Qualifications & Professional Credentials | `backend/apps/hr/models.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` |
| HR-009 | Training & Performance Reviews | `backend/apps/hr/models.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` |
| HR-010 | Emergency Contacts | `backend/apps/hr/models.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` |
| HR-011 | Recruitment & Hiring Workflow | `backend/apps/hr/models.py` | `frontend/src/features/hr/RecruitmentOnboardingPanel.tsx` |
| HR-012 | Role-Based & Confidential Field Access | `backend/apps/hr/views.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` |
| HR-013 | IAM User & Doctor Profile Linking | `backend/apps/hr/services.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` |
| HR-014 | HR-to-ATT / PRL Integration | `backend/apps/hr/models.py` | `frontend/src/features/hr/HrWorkspace.tsx` |
| HR-015 | HR Reporting & Overview | `backend/apps/hr/views.py` | `frontend/src/features/hr/HrWorkspace.tsx` |

## ATT (14)

| ID | Requirement | Backend reference | Frontend reference |
|---|---|---|---|
| ATT-001 | Attendance Capture & History | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` |
| ATT-002 | Check-In & Check-Out Workflow | `backend/apps/attendance/views.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` |
| ATT-003 | Geofenced Self Check-In | `backend/apps/attendance/services.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` |
| ATT-004 | Shift Definitions | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` |
| ATT-005 | Effective-Date Shift & Roster Assignments | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` |
| ATT-006 | Holiday Calendar | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` |
| ATT-007 | Attendance Corrections & Maker-Checker | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` |
| ATT-008 | Late Arrival & Early Departure Tracking | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` |
| ATT-009 | Absence & Week-Off Tracking | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` |
| ATT-010 | Overtime Calculation | `backend/apps/attendance/services.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` |
| ATT-011 | HR Leave Integration | `backend/apps/attendance/services.py` | `frontend/src/features/inventory/InventoryReportsWorkspace.tsx` |
| ATT-012 | Biometric Device Integration | `backend/apps/attendance/models.py` | Trace pending |
| ATT-013 | Employee & Department Monthly Reports | `backend/apps/attendance/views.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` |
| ATT-014 | Attendance-to-Payroll Integration | `backend/apps/payroll/services.py` | `frontend/src/features/hr/HrWorkspace.tsx` |

## PRL (14)

| ID | Requirement | Backend reference | Frontend reference |
|---|---|---|---|
| PRL-001 | Salary Components | `backend/apps/payroll/models.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` |
| PRL-002 | Salary Structures & Mapping | `backend/apps/payroll/models.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` |
| PRL-003 | Employee Payroll Profiles & Compensation | `backend/apps/payroll/views.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` |
| PRL-004 | Payroll Period & Run Calculation | `backend/apps/payroll/models.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` |
| PRL-005 | Earnings & Proration | `backend/apps/payroll/services.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` |
| PRL-006 | Attendance & Leave Snapshot Integration | `backend/apps/payroll/services.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` |
| PRL-007 | Overtime & Night Shift Allowance | `backend/apps/payroll/services.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` |
| PRL-008 | Statutory Deductions (PF/ESI/PT/TDS) | `backend/apps/payroll/models.py` | `frontend/src/features/notifications/CommunicationOverview.tsx` |
| PRL-009 | Payroll Maker-Checker Approval & Rejection | `backend/apps/payroll/views.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` |
| PRL-010 | Payslip PDF Generation & Self-Service | `backend/apps/payroll/views.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` |
| PRL-011 | Salary Disbursement & Payment Records | `backend/apps/payroll/models.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` |
| PRL-012 | Payroll Adjustments, Loans & Advances | `backend/apps/payroll/models.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` |
| PRL-013 | Payroll Register CSV & Reconciliation | `backend/apps/payroll/views.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` |
| PRL-014 | Payroll-to-Finance Accounting Batch | `backend/apps/payroll/views.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` |

## INS (16)

| ID | Requirement | Backend reference | Frontend reference |
|---|---|---|---|
| INS-001 | Insurance Provider (Insurer) Master | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceSetupWorkspace.tsx` |
| INS-002 | TPA Master Management | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceSetupWorkspace.tsx` |
| INS-003 | Patient Insurance Details | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |
| INS-004 | Policy & Coverage Validation | `backend/apps/iam/governance_views.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |
| INS-005 | Eligibility Verification | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |
| INS-006 | Preauthorization | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |
| INS-007 | Claim Preparation & Creation | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |
| INS-008 | Claim Submission & Status Tracking | `backend/apps/insurance/views.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |
| INS-009 | Query, Rejection & Resubmission | `backend/apps/insurance/views.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |
| INS-010 | Settlement Processing | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |
| INS-011 | Short-Payment & Deduction Handling | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |
| INS-012 | Patient / Insurer Liability Allocation | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |
| INS-013 | Insurance Reconciliation & Receivables | `backend/apps/insurance/views.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |
| INS-014 | Insurance Reporting | `backend/apps/insurance/views.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |
| INS-015 | External Payer / TPA Gateway | `backend/apps/insurance/adapters.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |
| INS-016 | External Document Binary Storage | `backend/apps/insurance/views.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` |

## GOV (40)

| ID | Requirement | Backend reference | Frontend reference |
|---|---|---|---|
| GOV-001 | Quality category & severity configuration | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityConfiguration.tsx` |
| GOV-002 | Quality incident & grievance registration | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityIncidents.tsx` |
| GOV-003 | **Quality status history and audit trail** | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityRecordActions.tsx` |
| GOV-004 | **Quality indicator analytics API and dashboard** | `backend/apps/quality/views.py` | `frontend/src/features/quality/QualityOverview.tsx` |
| GOV-015 | Medication & patient-safety incident documentation | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityIncidents.tsx` |
| GOV-016 | Incident assignment & investigation | `backend/apps/quality/views.py` | `frontend/src/features/quality/QualityRecordActions.tsx` |
| GOV-017 | Grievance assignment, resolution & closure | `backend/apps/quality/views.py` | `frontend/src/features/quality/QualityGrievances.tsx` |
| GOV-018 | Patient feedback registration & escalation | `backend/apps/quality/operations.py` | `frontend/src/features/quality/QualityFeedback.tsx` |
| GOV-019 | Infection-control event tracking | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityInfections.tsx` |
| GOV-020 | CAPA management & independent verification | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityActions.tsx` |
| GOV-021 | Quality audit checklist templates & runs | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityAudits.tsx` |
| GOV-022 | **Security/compliance evidence reporting and approved retention/disposal workflow** | `backend/apps/audit/models.py` | `frontend/src/features/administration/ComplianceEvidencePanel.tsx` |
| GOV-023 | **External government scheme eligibility/authorization interface, subject to hospital empanelment and approved scheme interface** | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` |
| GOV-024 | **Incident and grievance traceability through investigation, CAPA and authorized closure** | `backend/apps/quality/workflows.py` | `frontend/src/features/quality/QualityRecords.tsx` |
| GOV-025 | **Scheme financial transaction and settlement tracking** | `backend/apps/government_schemes/views.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` |
| GOV-005 | **Scheme master configuration** | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` |
| GOV-006 | **Beneficiary identification and enrollment** | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` |
| GOV-007 | **Eligibility documentation** | `backend/apps/government_schemes/views.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` |
| GOV-008 | Package and treatment configuration | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` |
| GOV-009 | **Authorization tracking** | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` |
| GOV-010 | **Scheme claim documentation** | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` |
| GOV-011 | **Scheme claim status tracking** | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` |
| GOV-012 | **Scheme settlement tracking** | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` |
| GOV-013 | **Patient contribution recording** | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` |
| GOV-014 | Scheme utilization reporting | `backend/apps/government_schemes/views.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` |
| GOV-026 | **System configuration** | `backend/apps/administration/models.py` | `frontend/src/features/administration/SystemOperationsPanel.tsx` |
| GOV-027 | **User activity monitoring** | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` |
| GOV-028 | **Login history** | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` |
| GOV-029 | Clinical record access audit | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` |
| GOV-030 | Financial transaction audit | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` |
| GOV-031 | Permission and role change audit | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` |
| GOV-032 | Data export audit | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` |
| GOV-033 | System error logging | `backend/apps/audit/operational_errors.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` |
| GOV-034 | Automated database backups | `backend/apps/audit/backup_views.py` | `frontend/src/features/administration/SystemBackupPanel.tsx` |
| GOV-035 | File storage backups | `backend/apps/audit/backup_serializers.py` | `frontend/src/features/administration/SystemBackupPanel.tsx` |
| GOV-036 | Backup verification | `backend/apps/audit/backup_views.py` | `frontend/src/features/administration/SystemBackupPanel.tsx` |
| GOV-037 | Controlled restoration | `backend/apps/audit/backup_views.py` | `frontend/src/features/administration/SystemBackupPanel.tsx` |
| GOV-038 | **System health monitoring** | `backend/apps/audit/health.py` | `frontend/src/features/administration/SystemOperationsPanel.tsx` |
| GOV-039 | **Authorized configuration history** | `backend/apps/audit/health.py` | `frontend/src/features/administration/SystemOperationsPanel.tsx` |
| GOV-040 | **Audit record retrieval by authorized users** | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` |

## RPT (47)

| ID | Requirement | Backend reference | Frontend reference | Source checks and outstanding validation |
|---|---|---|---|---|
| RPT-001 | Dashboard patient total aggregation | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Registrations and duplicates checked. All-time active census still needs an independent count. |
| RPT-002 | Daily patient visits | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Two OPD visits plus one emergency visit. Test a multi-day series. |
| RPT-003 | OPD visit volume | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Two OPD encounters checked. |
| RPT-004 | IPD volume | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | One admission and one discharge checked. |
| RPT-005 | Appointment status | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Two appointments and specific doctor and status filters checked. |
| RPT-006 | Bed occupancy | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | One occupied bed among three operational beds checked. |
| RPT-007 | Emergency volume dashboard metric | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | One emergency visit checked. |
| RPT-008 | Laboratory volume dashboard metric | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | One laboratory order and one release checked. |
| RPT-009 | Pharmacy sales dashboard metric | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Purchase and stock figures do not verify sales. Tie dispenses and returns to invoices. |
| RPT-010 | Daily collection dashboard metric | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Gross collections 200 and net 150 agreed with Payments. |
| RPT-011 | Revenue dashboard metric | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Three final invoices total 2100. Pending charges of 250 excluded. |
| RPT-012 | Expense dashboard metric | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Draft excluded and posted expense of 1200 included. GL coverage remains provisional. |
| RPT-013 | Outstanding receivables dashboard metric | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Insurer 800 and unclaimed patient balance 600 reconcile to 1400. |
| RPT-014 | Insurance-claim dashboard metric | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Claim receivables checked. Compare all dashboard statuses with the claim register. |
| RPT-015 | Employee attendance dashboard metric | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Attendance history checked upstream. Reconcile reporting totals with shifts and corrections. |
| RPT-016 | Inventory alert dashboard metric | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Stock receipt tested. Verify alert thresholds with low-stock and expiry fixtures. |
| RPT-017 | Equipment-maintenance alert dashboard metric | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Validate maintenance alerts against open and overdue work orders. |
| RPT-018 | Patient feedback dashboard metric | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Reconcile grievance and feedback counts with Quality including restricted cases. |
| RPT-019 | Reception report family | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Registrations and appointments sampled. Verify reception queue and cancellation totals. |
| RPT-020 | OPD report family | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Two encounters and one referral verified. |
| RPT-021 | IPD report family | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Admissions and length of stay checked. Verify ward transfers and readmissions. |
| RPT-022 | Nursing observations and medication administration reports | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Trace nursing observations and medication administration by shift. |
| RPT-023 | Emergency encounter and disposition reports | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Encounter and medico-legal counts sampled. Verify disposition breakdown. |
| RPT-024 | OT schedule and utilization reports | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Compare scheduled and cancelled procedures with actual theatre occupancy. |
| RPT-025 | Laboratory pending and turnaround reports | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Released lab report and 30 minute turnaround checked. Add pending backlog. |
| RPT-026 | Radiology status reports | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Verify radiology order, performed and signed statuses. |
| RPT-027 | Pharmacy expiry and movement reports | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Stock and dispensing counters checked. Verify movement, expiry and returns by lot. |
| RPT-028 | Billing discount and refund reports | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Completed refund 50 and pending refund 30 distinguished. Verify discount attribution. |
| RPT-029 | Finance ledger, trial-balance, profit/loss, receivables and payables reports | `backend/apps/reporting/views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | One balanced 1200 journal tested. Statements remain provisional. Reconcile AP and opening balances. |
| RPT-030 | Insurance settlement reports | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Insurance settlement 3800 checked upstream. Compare the management breakdown with settlement and TDS rows. |
| RPT-031 | HR employee, attendance, leave and payroll reports | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Payroll batch and monthly attendance tested upstream. Reconcile leave and payroll report totals. |
| RPT-032 | Inventory purchase and valuation reports | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Posted GRN tested. Reconcile valuation by supplier and inventory location. |
| RPT-033 | Asset maintenance and calibration reports | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Compare service and calibration deadlines with asset records. |
| RPT-034 | Quality incident and CAPA reports | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Quality indicators tested upstream. Check incident and CAPA counts in management reports. |
| RPT-035 | Consolidated management reports | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Role-specific dashboards exercised. Verify totals across all report families. |
| RPT-036 | Interactive date-range filters | `backend/apps/reporting/services.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | IST window and next-day exclusion tested. |
| RPT-037 | Department filters | `backend/apps/radiology/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Cross-department access and scoped queries tested. |
| RPT-038 | Doctor filters | `backend/apps/reporting/services.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Doctor and foreign department filters tested. |
| RPT-039 | Status filters | `backend/apps/reporting/services.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Valid and unknown statuses tested. |
| RPT-040 | Search | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Verify text search and combined filters against known rows. |
| RPT-041 | Sorting | `backend/apps/reporting/services.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Allowed ordering and rejected ORM traversal tested. |
| RPT-042 | Pagination | `backend/apps/common/queries.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Verify multi-page results for missing and repeated rows under stable ordering. |
| RPT-043 | PDF export | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | PDF generation and regional template checked. |
| RPT-044 | Excel export | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Excel generation, export security and formula escaping checked. |
| RPT-045 | Print-ready output | `backend/apps/reporting/exports.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | PDF generation tested. Physical print layout remains unverified. |
| RPT-046 | End-to-end report reconciliation with underlying source data | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | Financial, stock and clinical subsets reconciled. Full source coverage outstanding. |
| RPT-047 | Report export permission and hospital-isolation acceptance | `backend/apps/reporting/services.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | Permission, scope and ambiguous hospital rejection tested. Full role-by-export matrix outstanding. |
