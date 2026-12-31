# Intern 3 — Requirement Traceability Matrix (All 212 Requirements)

**Audit Date:** 2026-12-31  
**Current Branch / HEAD:** `integration/full-stack-44-modules` / `54b9d0ec631796d08009ec47ab6b84cb6680440e` (+ uncommitted P0 fixes)  
**Latest Finance/Billing Branch (Inspected):** `origin/feature/finance-hrms-integration` / `ac71863`  
**Note:** Declared backend/frontend test counts are source-level counts; at `54b9d0e` only `python -m py_compile` (217 files, exit 0) and `git diff --check` (exit 0) could execute because `.venv` and `node_modules` are absent. Full 12-field details for every requirement are in the module audit files linked in each section.

---

## Summary Counts (212 Total — Current Branch `54b9d0e` + P0 Fixes)
- **FULLY IMPLEMENTED:** 0 (0.0%)
- **VERIFICATION PENDING:** 151 (71.2%)
- **PARTIALLY IMPLEMENTED:** 43 (20.3%)
- **NOT IMPLEMENTED:** 8 (3.8%)
- **BLOCKED — POLICY / AUTHORITY APPROVAL:** 5 (2.4%)
- **BLOCKED — EXTERNAL DEPENDENCY:** 5 (2.4%)

---

## 1. FIN (`FIN-001` .. `FIN-024`) — [FIN_COMPLETE_AUDIT.md](FIN_COMPLETE_AUDIT.md)

| ID | SRS / Audit Requirement | Backend / API | Frontend UI | Tests (Declared) | Status | Remaining Gap | Priority |
|---|---|---|---|---|---|---|---|
| FIN-001 | Chart of Accounts | `apps/finance/models.py`, `/api/v1/finance/accounts/` | `FinanceAccountingWorkspace.tsx` | `finance/tests.py` | VERIFICATION PENDING | Runtime DB/SQL hierarchy tests; approved COA taxonomy | P1 |
| FIN-002 | General Ledger | `GeneralLedgerView`, `/ledger/<id>/` | `FinanceAccountingWorkspace.tsx` | `finance/tests.py` | VERIFICATION PENDING | Runtime pagination & opening-balance reconciliation | P1 |
| FIN-003 | Accounts Receivable | `DebtorAccount`, `ReceivableInvoice`, `subledger/ar/*` | `FinanceSubledgerPanel.tsx` | `finance/tests.py` | PARTIALLY IMPLEMENTED | No BIL→FIN AR handoff/consumer | P1 |
| FIN-004 | Accounts Payable & Supplier Invoices | `PayableInvoice`, `subledger/ap/*` | `FinanceSubledgerPanel.tsx` | `finance/tests.py` | PARTIALLY IMPLEMENTED | Procurement consumer gated; no 3-way match/tax | P1 |
| FIN-005 | Trial Balance & Export | `TrialBalanceView`, `/trial-balance/export/` | `FinanceAccountingWorkspace.tsx` | `finance/tests.py` | VERIFICATION PENDING | Runtime export auth & reconciliation | P1 |
| FIN-006 | Journal Entries & Balanced Posting | `JournalEntry`, `JournalLine`, `/journal-entries/` | `FinanceJournalPanel.tsx` | `finance/tests.py` | VERIFICATION PENDING | Runtime concurrency & closed-period DB tests | P0 |
| FIN-007 | Maker-Checker & Reversal | `submit/approve/reject/post/reverse` | `FinanceJournalPanel.tsx` | `finance/tests.py` | VERIFICATION PENDING | Direct SQL trigger & IAM matrix tests | P0 |
| FIN-008 | Receipt Vouchers | `FinanceVoucher` + `FinanceReceiptVoucher` | `FinanceReceiptVoucherDraftWorkspace.tsx` | `finance/tests.py` + 8 UI | PARTIALLY IMPLEMENTED | Parallel voucher lifecycles not unified; no BIL/PAY link | P1 |
| FIN-009 | Payment Vouchers | `FinanceVoucher` + `FinancePaymentVoucher` | `FinancePaymentVoucherDraftWorkspace.tsx` | `finance/tests.py` + 9 UI | PARTIALLY IMPLEMENTED | Parallel lifecycles; no AP settlement execution | P1 |
| FIN-010 | Contra Vouchers | `FinanceVoucher` + `FinanceContraVoucher` | `FinanceContraVoucherDraftWorkspace.tsx` | `finance/tests.py` + 11 UI | PARTIALLY IMPLEMENTED | Parallel lifecycles; eligible account policy pending | P1 |
| FIN-011 | Expense Management & Approvals | `FinanceExpenseDraft`, categories, policies | `FinanceExpenseDraftWorkspace.tsx` | `finance/tests.py` + 13 UI | PARTIALLY IMPLEMENTED | Payout/authority views unmounted; `scan_finance_expense_evidence_task` missing | P0 |
| FIN-012 | Petty Cash Management | `FinancePettyCashFund`, custodians, reconciliations | `FinancePettyCashFundWorkspace.tsx` | `finance/tests.py` + 3 UI | PARTIALLY IMPLEMENTED | `FinancePettyCashMovement*` views unmounted | P1 |
| FIN-013 | Cost Centres | `FinanceCostCentre`, `/cost-centres/` | `FinanceAccountingWorkspace.tsx` | `finance/tests.py` | VERIFICATION PENDING | Runtime DB trigger & dept-link tests | P2 |
| FIN-014 | Dept Revenue & Expenditure | `DepartmentRevenueExpenseView` | `FinanceAccountingWorkspace.tsx` | `finance/tests.py` | VERIFICATION PENDING | Attribution policy & reconciliation | P2 |
| FIN-015 | P&L and Balance Sheet | `ProfitLossView`, `BalanceSheetView` | `FinanceAccountingWorkspace.tsx` | `finance/tests.py` | PARTIALLY IMPLEMENTED | Provisional; opening balances & subtypes incomplete | P1 |
| FIN-016 | Cash Flow Statement | `CashFlowView` | `FinanceAccountingWorkspace.tsx` | `finance/tests.py` | PARTIALLY IMPLEMENTED | Provisional; cash-flow classification policy pending | P1 |
| FIN-017 | Financial Adjustments | `FinanceFinancialAdjustment*` mounted in `urls.py` | `FinanceAdjustmentWorkspace.tsx` | 1 UI + 1 BE | VERIFICATION PENDING | Runtime DB/API tests | P1 |
| FIN-018 | Tax Calculations & Statutory Reporting | None on `54b9d0e` (`tax_engine.py` on `ac71863`) | None | None | NOT IMPLEMENTED | Tax engine & statutory reports missing on `54b9d0e` | P1 |
| FIN-019 | Journal Attachments & Evidence | `FinanceJournalAttachment`, `scan_finance_journal_attachment_task` fixed | `FinanceJournalPanel.tsx` | `finance/tests.py` + 1 BE | VERIFICATION PENDING | Runtime Celery/scanner & retention policy | P1 |
| FIN-020 | Fiscal Years & Period Close | `FiscalYear`, `FinancialPeriod`, `close/`, `reopen/` | `FinanceAccountingWorkspace.tsx` | `finance/tests.py` | VERIFICATION PENDING | Runtime concurrency & fiscal calendar policy | P1 |
| FIN-021 | Finance Policy Governance | `opening-balances/submit/` | `FinanceControlsWorkspace.tsx` | `finance/tests.py` | BLOCKED — POLICY / AUTHORITY APPROVAL | Owner approval for COA, opening balances, limits | P1 |
| FIN-022 | BIL/PAY-to-FIN GL Integration | None | `FinanceWorkspace.tsx` | None | BLOCKED — POLICY / AUTHORITY APPROVAL | Owner approval & BIL/PAY contracts required | P1 |
| FIN-023 | INS/GOV/PRL GL Mapping Activation | `FinancePostingMapping`, `consume_settlement_outbox`, `post_payroll_accounting_batch` | `FinanceAccountingWorkspace.tsx` | `finance/tests.py` | BLOCKED — POLICY / AUTHORITY APPROVAL | Fails closed without owner-approved mappings | P1 |
| FIN-024 | Bank Reconciliation | `FinanceBankAccount`, `FinanceBankStatementImport`, `reconcile/` | `FinanceAccountingWorkspace.tsx` | `finance/tests.py` | PARTIALLY IMPLEMENTED | Bank CSV direction policy pending; no bank feed | P1 |

---

## 2. INS (`INS-001` .. `INS-016`) — [INS_COMPLETE_AUDIT.md](INS_COMPLETE_AUDIT.md)

| ID | SRS / Audit Requirement | Backend / API | Frontend UI | Tests (Declared) | Status | Remaining Gap | Priority |
|---|---|---|---|---|---|---|---|
| INS-001 | Insurer Master | `InsurerMaster`, `/api/v1/insurance/insurers/` | `InsuranceSetupWorkspace.tsx` | `insurance/tests.py` + 3 UI | VERIFICATION PENDING | Runtime DB & API tests | P1 |
| INS-002 | TPA Master | `TpaMaster`, `/tpas/` | `InsuranceSetupWorkspace.tsx` | `insurance/tests.py` | VERIFICATION PENDING | Runtime DB & API tests | P1 |
| INS-003 | Patient Insurance Policy | `PatientInsurancePolicy`, `/policies/` | `InsuranceWorkspace.tsx` | `insurance/tests.py` + 2 UI | VERIFICATION PENDING | Runtime DB & isolation tests | P1 |
| INS-004 | Local Policy Validation | `services.py` | `InsuranceWorkspace.tsx` | `insurance/tests.py` | VERIFICATION PENDING | Runtime validation tests | P1 |
| INS-005 | Eligibility Verification | `InsuranceEligibilityRecord`, `/eligibilities/` | `InsuranceWorkspace.tsx` | `insurance/tests.py` | PARTIALLY IMPLEMENTED | Local only; external verify fails closed (424) | P1 |
| INS-006 | Preauthorization Lifecycle | `InsurancePreAuthorization`, `/preauths/*` | `InsuranceWorkspace.tsx` | `insurance/tests.py` | PARTIALLY IMPLEMENTED | Local only; no external payer transmission | P1 |
| INS-007 | Claim Preparation | `InsuranceClaim`, `/claims/` | `InsuranceWorkspace.tsx` | `insurance/tests.py` | VERIFICATION PENDING | Runtime invoice-linkage tests | P1 |
| INS-008 | Claim Submission & Status | `ClaimSubmitView`, `InsuranceClaimStatusEvent` | `InsuranceWorkspace.tsx` | `insurance/tests.py` | VERIFICATION PENDING | Runtime transition & audit tests | P1 |
| INS-009 | Query, Rejection & Resubmission | `ClaimReviewView`, `ClaimResubmitView` | `InsuranceWorkspace.tsx` | `insurance/tests.py` | VERIFICATION PENDING | Runtime review/resubmit tests | P1 |
| INS-010 | Settlement Processing | `InsuranceSettlement`, `/settle/` | `InsuranceWorkspace.tsx` | `insurance/tests.py` | PARTIALLY IMPLEMENTED | Local advice only; bank/FIN posting pending | P1 |
| INS-011 | Short-Payment & Deductions | `InsuranceSettlement` disallowance fields | `InsuranceWorkspace.tsx` | `insurance/tests.py` | PARTIALLY IMPLEMENTED | Dispute/write-off workflow incomplete | P2 |
| INS-012 | Patient/Insurer Liability & Copay | `InsuranceCopayTrace`, `/collect-copay/` | `InsuranceWorkspace.tsx` | `insurance/tests.py` | VERIFICATION PENDING | Runtime copay-to-payment tests | P1 |
| INS-013 | Reconciliation & Receivables | `/reconcile/`, `/receivables/` | `InsuranceWorkspace.tsx` | `insurance/tests.py` | PARTIALLY IMPLEMENTED | FIN GL mapping pending | P1 |
| INS-014 | Insurance Reporting | **Missing** in `urls.py` | `api.ts` calls `/insurance/reports/claims/` | None | NOT IMPLEMENTED | Backend `/insurance/reports/claims/` missing (404) | P1 |
| INS-015 | External Payer Gateway | `FailClosedExternalPayerAdapter` (424) | `InsuranceWorkspace.tsx` | `insurance/tests.py` | BLOCKED — EXTERNAL DEPENDENCY | Payer contracts & credentials unavailable | P3 |
| INS-016 | External Document Binary Storage | `adapters.py` (424) | `InsuranceWorkspace.tsx` | `insurance/tests.py` | BLOCKED — EXTERNAL DEPENDENCY | `apps.documents` not installed | P3 |

---

## 3. GOV (`GOV-001` .. `GOV-040`) — [GOV_COMPLETE_AUDIT.md](GOV_COMPLETE_AUDIT.md)

| ID | SRS / Audit Requirement | Backend / API | Frontend UI | Tests (Declared) | Status | Remaining Gap | Priority |
|---|---|---|---|---|---|---|---|
| GOV-001 | Quality Category & Severity | `QualityCategoryConfig`, `/categories/` | `QualityConfiguration.tsx` | `quality/` (68 BE, 14 UI) | VERIFICATION PENDING | Runtime DB tests | P2 |
| GOV-002 | Quality Incident & Grievance Reg | `QualityIncident`, `QualityGrievance` | `QualityIncidents.tsx`, `QualityGrievances.tsx` | `test_canonical_fixture.py` | VERIFICATION PENDING | Runtime DB tests | P1 |
| GOV-003 | Quality Status History & Audit Trail | `QualityStatusHistory`, `QualityEntityHistoryView` | `QualityRecordActions.tsx` | `test_canonical_fixture.py` | VERIFICATION PENDING | Runtime history tests | P1 |
| GOV-004 | Quality Indicator Analytics & Dashboard | `QualityIndicatorReportView`, `QualityMeasurement*` | `QualityOverview.tsx`, `QualityMeasurements.tsx` | `test_completion.py` | VERIFICATION PENDING | Runtime accuracy tests | P2 |
| GOV-005 | Scheme Master Configuration | `GovSchemeRuleConfig`, `GovSchemeLifecycleView` | `OperationalModuleWorkspace.tsx` | `government_schemes/tests.py` | VERIFICATION PENDING | Runtime lifecycle tests | P1 |
| GOV-006 | Beneficiary Identification & Enrollment | `GovBeneficiaryEnrollment`, `GovBeneficiaryDetailView` | `OperationalModuleWorkspace.tsx` | `government_schemes/tests.py` | VERIFICATION PENDING | Runtime isolation tests | P1 |
| GOV-007 | Eligibility Documentation | `GovBeneficiaryReviewView` (external `424` separate) | `OperationalModuleWorkspace.tsx` | `government_schemes/tests.py` | VERIFICATION PENDING | Runtime review tests | P1 |
| GOV-008 | Package & Treatment Config | `GovTreatmentPackageVersion` (`0004`), `activate/retire`, `versions/` | `OperationalModuleWorkspace.tsx` | `government_schemes/tests.py` | VERIFICATION PENDING | Policy rates configured; runtime verification | P1 |
| GOV-009 | Authorization Tracking | `GovSchemeAuthorization`, `submit/decide/resubmit` | `OperationalModuleWorkspace.tsx` | `government_schemes/tests.py` | VERIFICATION PENDING | Runtime workflow tests | P1 |
| GOV-010 | Scheme Claim Documentation | `GovClaimDocument` (`0004`), `GovClaimDocumentVerifyView`, `424` binary guard | `OperationalModuleWorkspace.tsx` | `government_schemes/tests.py` | VERIFICATION PENDING | Binary `apps.documents` fails closed; runtime verification | P2 |
| GOV-011 | Scheme Claim Status Tracking | `GovSchemeClaim`, `submit/review/resubmit` | `OperationalModuleWorkspace.tsx` | `government_schemes/tests.py` | VERIFICATION PENDING | Runtime lifecycle tests | P1 |
| GOV-012 | Scheme Settlement Tracking | `GovSchemeSettlement` (`0004`), `settle/`, `settle/reverse/` | `OperationalModuleWorkspace.tsx` | `government_schemes/tests.py` | VERIFICATION PENDING | FIN GL mapping pending; runtime verification | P1 |
| GOV-013 | Patient Contribution Recording | `GovPatientContributionTrace`, `collect-contribution/` | `OperationalModuleWorkspace.tsx` | `government_schemes/tests.py` | VERIFICATION PENDING | Runtime PAY integration tests | P1 |
| GOV-014 | Scheme Utilization Reporting | `GovSchemeUtilizationView`, `ExportView` | `OperationalModuleWorkspace.tsx` | `government_schemes/tests.py` | VERIFICATION PENDING | Runtime export tests | P2 |
| GOV-015 | Medication & Patient-Safety Incidents | `QualityIncident` (`IncidentDomain`, `RX`/`NUR` links) | `QualityIncidents.tsx` | `test_canonical_fixture.py` | VERIFICATION PENDING | Runtime confidential tests | P1 |
| GOV-016 | Incident Assignment & Investigation | `assign/`, `investigate/`, `QualityWorkflowView` | `QualityRecordActions.tsx` | `test_canonical_fixture.py` | VERIFICATION PENDING | Runtime SoD tests | P1 |
| GOV-017 | Grievance Assign, Resolve & Close | `assign/`, `resolve/`, `close/` | `QualityGrievances.tsx` | `test_canonical_fixture.py` | VERIFICATION PENDING | Runtime approval tests | P1 |
| GOV-018 | Patient Feedback & Escalation | `QualityFeedbackView` (`GET`/`POST`), `linked_grievance_*` | `QualityFeedback.tsx` | `quality/tests.py` | VERIFICATION PENDING | Runtime E2E tests | P2 |
| GOV-019 | Infection-Control Tracking | `InfectionControlRecord`, `infections/` | `QualityInfections.tsx` | `test_canonical_fixture.py` | VERIFICATION PENDING | Runtime transition tests | P1 |
| GOV-020 | CAPA Management & Verification | `QualityCapaAction`, `capas/` (SoD) | `QualityActions.tsx` | `test_canonical_fixture.py` | VERIFICATION PENDING | Runtime SoD tests | P1 |
| GOV-021 | Quality Audit Checklists & Runs | `QualityAuditTemplate/Run`, `activate/retire` | `QualityAudits.tsx` | `quality/tests.py` + 1 BE | VERIFICATION PENDING | Runtime snapshot tests | P2 |
| GOV-022 | Security/Compliance Evidence & Retention | `ComplianceEvidenceRecord` (`0006`), `/compliance-evidence/*` | `ComplianceEvidencePanel.tsx` | `audit/tests.py` | VERIFICATION PENDING | Policy gates disposal; runtime verification | P2 |
| GOV-023 | External Scheme Eligibility/Auth Interface | `GovExternalRequestLog` (`0003`), fail-closed `424` | `OperationalModuleWorkspace.tsx` | `government_schemes/tests.py` | BLOCKED — EXTERNAL DEPENDENCY | Empanelment & external portal unavailable | P3 |
| GOV-024 | Incident & Grievance Traceability | `QualityWorkflowView`, `QualityEntityHistoryView` | `QualityRecords.tsx`, `QualityRecordActions.tsx` | `test_canonical_fixture.py` | VERIFICATION PENDING | Runtime E2E traceability | P1 |
| GOV-025 | Scheme Financial Transaction & Settlement Tracking | `GovFinancialTransactionListView` (`/financial-transactions/`) | `OperationalModuleWorkspace.tsx` | `government_schemes/tests.py` | VERIFICATION PENDING | FIN GL mapping pending; runtime verification | P1 |
| GOV-026 | System Configuration | `SystemConfigurationView` | `SystemOperationsPanel.tsx` | `audit/tests.py` | VERIFICATION PENDING | Runtime config tests | P2 |
| GOV-027 | User Activity Monitoring | `AuditEventListView` | `SystemAuditPanel.tsx` | `audit/tests.py` | VERIFICATION PENDING | Runtime query tests | P2 |
| GOV-028 | Login History | `AuditEventListView` (`preset=login`) | `SystemAuditPanel.tsx` | `test_audit_presets.py` | VERIFICATION PENDING | Runtime preset tests | P2 |
| GOV-029 | Clinical Record Access Audit | `AuditEventListView` (`preset=clinical`) | `SystemAuditPanel.tsx` | `test_audit_presets.py` | VERIFICATION PENDING | Runtime preset tests | P2 |
| GOV-030 | Financial Transaction Audit | `AuditEventListView` (`preset=financial`) | `SystemAuditPanel.tsx` | `test_audit_presets.py` | VERIFICATION PENDING | Runtime preset tests | P2 |
| GOV-031 | Permission & Role Change Audit | `AuditEventListView` (`preset=permissions`) | `SystemAuditPanel.tsx` | `test_audit_presets.py` | VERIFICATION PENDING | Runtime preset tests | P2 |
| GOV-032 | Data Export Audit | `AuditEventListView` (`preset=exports`), `ExportView` | `SystemAuditPanel.tsx` | `test_scoped_export.py` | VERIFICATION PENDING | Runtime export tests | P2 |
| GOV-033 | System Error Logging | `record_operational_error`, `OperationalErrorListView` | `SystemAuditPanel.tsx` | `test_operational_errors.py` + 1 BE | VERIFICATION PENDING | Runtime error log tests | P2 |
| GOV-034 | Automated Database Backups | `SystemBackupListCreateView`, `ScheduleView` | `SystemBackupPanel.tsx` | `test_system_backup.py` | VERIFICATION PENDING | Runtime backup tests | P2 |
| GOV-035 | File Storage Backups | `backup_services.py`, `file_storage_status`, `SystemBackupRetryView` | `SystemBackupPanel.tsx` | `test_system_backup.py` | VERIFICATION PENDING | Runtime storage backup verification | P2 |
| GOV-036 | Backup Verification | `SystemBackupVerifyView` | `SystemBackupPanel.tsx` | `test_system_backup.py` | VERIFICATION PENDING | Runtime verify tests | P2 |
| GOV-037 | Controlled Restoration | `SystemRestore*` (SoD) | `SystemBackupPanel.tsx` | `test_restore_lock.py` | VERIFICATION PENDING | Runtime isolated restore | P2 |
| GOV-038 | System Health Monitoring | `SystemHealthView`, `probe_health` | `SystemOperationsPanel.tsx` | `test_health_closure.py` | VERIFICATION PENDING | Runtime health probe | P2 |
| GOV-039 | Authorized Configuration History | `SystemConfigurationHistoryView`, `RollbackView` | `SystemOperationsPanel.tsx` | `audit/tests.py` | VERIFICATION PENDING | Runtime history/rollback | P2 |
| GOV-040 | Audit Record Retrieval | `AuditEventListView` (`sys.audit.viewed`), `ExportView` | `SystemAuditPanel.tsx` | `audit/tests.py` | VERIFICATION PENDING | Runtime retrieval audit | P1 |

---

## 4. RPT (`RPT-001` .. `RPT-047`) — [RPT_COMPLETE_AUDIT.md](RPT_COMPLETE_AUDIT.md)

| IDs | SRS / Audit Requirement | Backend / API | Frontend UI | Tests (Declared) | Status | Remaining Gap | Priority |
|---|---|---|---|---|---|---|---|
| RPT-001..011 | Core Dashboard Metrics (11) | `/api/v1/reports/dashboard/` | `ReportingDashboard.tsx` | `reporting/tests.py` + 1 UI | VERIFICATION PENDING | Live DB reconciliation & role matrix | P1 |
| RPT-012 | Expense Dashboard Metric | `/dashboard/`, `/finance-expenses/` (`build_finance_expenses_report`) | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `reporting/tests.py` (new regression, unexecuted) | PARTIALLY IMPLEMENTED | Draft/payout/GL lifecycle separated; full GL recognition pending FIN mappings | P1 |
| RPT-013..018 | Receivables, Claims, Attendance, Inventory, Asset & Feedback Metrics (6) | `/dashboard/`, `/asset-maintenance/`, `/attendance-summary/` | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `reporting/tests.py` | VERIFICATION PENDING | Runtime DB & UI E2E tests | P2 |
| RPT-019..028 | Reception, OPD, IPD, Nursing/MAR, ER, OT, Lab, Rad, Pharmacy & Billing Reports (10) | `/patient-volumes/`, `/clinical-volumes/`, `/nursing-mar/`, `/ot-utilization/`, `/lab-volumes/`, `/pharmacy-stock/`, `/financial-summary/` | `ReportingWorkspace.tsx` | `reporting/tests.py` | VERIFICATION PENDING | Runtime DB & UI E2E tests | P2 |
| RPT-029 | Finance GL, TB, P&L, AR & AP Reports | `apps.finance` + `/financial-summary/` (`finance_ledger`) | `FinanceAccountingWorkspace.tsx`, `ReportingWorkspace.tsx` | `reporting/tests.py` | PARTIALLY IMPLEMENTED | Posted TB & AR/AP subledgers surfaced; opening balances & period-close policies provisional | P1 |
| RPT-030..035 | Insurance, HR/ATT/PRL, Inventory, Asset, Quality & Consolidated Reports (6) | `/hr-summary/`, `/attendance-summary/`, `/payroll-summary/`, `/asset-maintenance/`, `/department-summaries/`, `/dashboard/` | `ReportingWorkspace.tsx` | `reporting/tests.py` | VERIFICATION PENDING | Runtime cross-module DB tests | P2 |
| RPT-036..042 | Interactive Date, Dept, Doctor, Status, Search, Sorting & Pagination Filters (7) | `resolve_ist_date_window`, `resolve_scoped_department`, `resolve_scoped_doctor`, `resolve_status_filter`, `resolve_ordering_param`, `paginate_queryset` | `ReportingWorkspace.tsx` | `reporting/tests.py` | VERIFICATION PENDING | Runtime filter, validation & sorting tests | P2 |
| RPT-043..047 | PDF/Excel Export, Print Output, Source Reconciliation & Export RBAC/Isolation (5) | `/export/`, `/exports/`, `/download/`, `/reconciliation/`, `resolve_reporting_actor_context` | `ReportingWorkspace.tsx` | `reporting/tests.py` | VERIFICATION PENDING | Runtime PDF/XLSX, reconciliation & RBAC tests | P1 |

---

## 5. BIL (`BIL-001` .. `BIL-025`) — [BIL_COMPLETE_AUDIT.md](BIL_COMPLETE_AUDIT.md)

| ID | SRS / Audit Requirement | Backend / API | Frontend UI | Tests (Declared) | Status | Remaining Gap | Priority |
|---|---|---|---|---|---|---|---|
| BIL-001 | Charge Intake & Itemization | `BillingChargeListCreateView` | `BillingWorkspace.tsx` | `billing/` (40 BE, 16 UI) | VERIFICATION PENDING | Runtime DB & API tests | P1 |
| BIL-002 | Consolidated Patient Invoices | `BillingInvoiceListCreateView`, `ItemListCreateView` | `BillingWorkspace.tsx` | `test_a2_invoice_lifecycle.py` | VERIFICATION PENDING | Runtime consolidation tests | P1 |
| BIL-003 | Invoice Finalization | `BillingInvoiceFinalizeView` | `BillingWorkspace.tsx` | `test_a2_invoice_lifecycle.py` | VERIFICATION PENDING | Runtime immutability tests | P0 |
| BIL-004 | Draft Invoice Cancellation | `BillingInvoiceCancelView` | `BillingWorkspace.tsx` | `test_a2_invoice_lifecycle.py` | VERIFICATION PENDING | Runtime cancellation tests | P1 |
| BIL-005 | Invoice PDF & Download | `BillingInvoicePdfView`, `pdf.py` | `BillingWorkspace.tsx` | `billing/tests.py` | VERIFICATION PENDING | Runtime PDF tests | P2 |
| BIL-006 | OPD Billing | `InvoiceType.OPD` | `BillingWorkspace.tsx` | `billing/tests.py` | VERIFICATION PENDING | Runtime OPD E2E tests | P1 |
| BIL-007 | IPD Billing | Uses `InvoiceType.OTHER` | `BillingWorkspace.tsx` | `billing/tests.py` | PARTIALLY IMPLEMENTED | Missing `InvoiceType.IPD` & interim bill | P1 |
| BIL-008 | Laboratory Billing | `consume_billing_charge_requested_event` | `BillingWorkspace.tsx` | `test_integration_idempotency.py` | VERIFICATION PENDING | Runtime outbox replay tests | P1 |
| BIL-009 | Radiology Billing | `consume_billing_charge_requested_event` | `BillingWorkspace.tsx` | `test_integration_idempotency.py` | VERIFICATION PENDING | Runtime outbox replay tests | P1 |
| BIL-010 | Pharmacy Billing | `consume_billing_charge_requested_event` | `BillingWorkspace.tsx` | `test_integration_idempotency.py` | VERIFICATION PENDING | Runtime outbox replay tests | P1 |
| BIL-011 | Procedure & OT Billing | `consume_billing_charge_requested_event` | `BillingWorkspace.tsx` | `test_integration_idempotency.py` | VERIFICATION PENDING | Runtime outbox replay tests | P1 |
| BIL-012 | Room & Bed Billing | Outbox consumer only | `BillingWorkspace.tsx` | None | PARTIALLY IMPLEMENTED | No automated daily bed-charge accrual | P1 |
| BIL-013 | Nursing & Service Billing | Manual/outbox only | `BillingWorkspace.tsx` | None | PARTIALLY IMPLEMENTED | No dedicated nursing-service workflow | P2 |
| BIL-014 | Package Billing | **Not Implemented** | **None** | None | NOT IMPLEMENTED | No package billing model or UI | P1 |
| BIL-015 | Emergency Billing | Uses `InvoiceType.OTHER` | `BillingWorkspace.tsx` | None | PARTIALLY IMPLEMENTED | Missing `InvoiceType.ER` | P2 |
| BIL-016 | Advance Payment Adjustment | **Not Implemented** | **None** | None | PARTIALLY IMPLEMENTED | Depends on PAY-008 advance wallet | P1 |
| BIL-017 | Discounts & Concessions | `discount_amount` field | `BillingWorkspace.tsx` | `billing/tests.py` | PARTIALLY IMPLEMENTED | No discount approval limits/workflow | P1 |
| BIL-018 | Tax Calculations | Hardcoded `Decimal("0.00")` | Displays `0.00` | None | NOT IMPLEMENTED | Tax calculation engine missing | P1 |
| BIL-019 | Credit & Debit Adjustments | 409 `REQUIRES_CREDIT_NOTE` | **None** | None | NOT IMPLEMENTED | Credit/debit note workflow missing | P1 |
| BIL-020 | Outstanding Balances & Payer Selection | `OutpatientPayerSelectionView` | `BillingWorkspace.tsx` (unwired) | `billing/tests.py` | PARTIALLY IMPLEMENTED | Frontend does not wire payer selection | P1 |
| BIL-021 | Required Invoice Fields & Traceability | `BillingInvoiceHistoryView` | `BillingWorkspace.tsx` | `billing/tests.py` | VERIFICATION PENDING | Runtime history tests | P1 |
| BIL-022 | Gross, Net & Outstanding | `services.py` recalculation | `BillingWorkspace.tsx` | `test_a2_invoice_lifecycle.py` | VERIFICATION PENDING | Runtime arithmetic & sync tests | P0 |
| BIL-023 | Duplicate Prevention & Idempotency | Partial unique constraints + `IntegrationInbox` | `BillingWorkspace.tsx` | `test_integration_idempotency.py` | VERIFICATION PENDING | Runtime concurrency & retry tests | P0 |
| BIL-024 | Billing-to-Finance GL Integration | None | None | None | BLOCKED — POLICY / AUTHORITY APPROVAL | Finance owner approval & BIL→FIN contract | P1 |
| BIL-025 | Charge Reconciliation Replay | `BillingReconciliationReplayView` | `BillingWorkspace.tsx` | `test_int02_missing_service.py` | PARTIALLY IMPLEMENTED | Runtime replay & DLQ E2E tests | P1 |

---

## 6. PAY (`PAY-001` .. `PAY-017`) — [PAY_COMPLETE_AUDIT.md](PAY_COMPLETE_AUDIT.md)

| ID | SRS / Audit Requirement | Backend / API | Frontend UI | Tests (Declared) | Status | Remaining Gap | Priority |
|---|---|---|---|---|---|---|---|
| PAY-001 | Payment Collection | `PaymentListCreateView`, `record_payment` | `BillingWorkspace.tsx`, `PaymentShared.tsx` | `payments/tests.py` | VERIFICATION PENDING | Runtime DB & idempotency tests | P0 |
| PAY-002 | Cash Payment Mode | `PaymentMethod.CASH` | `BillingWorkspace.tsx` | `payments/tests.py` | VERIFICATION PENDING | Runtime cash tests | P1 |
| PAY-003 | UPI & Card Modes | `PaymentMethod.UPI/CARD` | `BillingWorkspace.tsx` | `payments/tests.py` | VERIFICATION PENDING | Runtime non-cash ref tests | P1 |
| PAY-004 | Bank Transfer & Cheque | `PaymentMethod.BANK_TRANSFER/CHEQUE` | **Missing** in `api.ts` | `payments/tests.py` | PARTIALLY IMPLEMENTED | Frontend omits `bank_transfer` & `cheque` | P1 |
| PAY-005 | Insurance Settlement Linkage | Checks `settled_invoice_credit` | `BillingWorkspace.tsx` | `payments/tests.py` | PARTIALLY IMPLEMENTED | End-to-end remittance reconciliation unverified | P1 |
| PAY-006 | Partial & Full Payments | `record_payment` | `BillingWorkspace.tsx` | `payments/tests.py` | VERIFICATION PENDING | Runtime concurrency & lock tests | P0 |
| PAY-007 | Multiple Split Payment Methods | **Not Implemented** | **None** | None | NOT IMPLEMENTED | No multi-tender split-payment support | P2 |
| PAY-008 | Advance Receipts & Wallet | **Not Implemented** | **None** | None | NOT IMPLEMENTED | No patient deposit wallet | P1 |
| PAY-009 | Receipt PDF & Numbering | `PaymentReceiptPdfView`, `pdf.py` | `PaymentShared.tsx` | `payments/tests.py` | VERIFICATION PENDING | Runtime PDF & sequence tests | P2 |
| PAY-010 | Invoice Allocation & Balance | `_lock_invoice_payments_and_refunds` | `BillingWorkspace.tsx` | `payments/tests.py` | VERIFICATION PENDING | Runtime row-lock & parity tests | P0 |
| PAY-011 | Refund Request & Maker-Checker | `RefundApproveView`, `RefundRejectView` | `PaymentShared.tsx` | `test_a4_refunds.py` | VERIFICATION PENDING | Runtime SoD & role denial tests | P0 |
| PAY-012 | Refund Completion & PDF | `RefundCompleteView`, `RefundAcknowledgementPdfView` | `PaymentShared.tsx` | `test_a4_refunds.py` | VERIFICATION PENDING | Runtime completion & PDF tests | P1 |
| PAY-013 | Payment Reversals | **Not Implemented** | **None** | None | NOT IMPLEMENTED | No payment reversal service/endpoint/UI | P1 |
| PAY-014 | Cash Counter & Collections Summary | `CollectionsSummaryView` | `PaymentCollectionsSummaryGrid` | `payments/tests.py` | PARTIALLY IMPLEMENTED | No cashier drawer open/close workflow | P2 |
| PAY-015 | Multi-Hospital List Isolation | `PaymentListCreateView`, `RefundListCreateView` filtered by `request_hospital_id` | `PaymentShared.tsx` | 1 BE | VERIFICATION PENDING | Runtime cross-hospital DB tests (port to `ac71863`) | P1 |
| PAY-016 | Online Payment Gateway | **Not Implemented** | **None** | None | BLOCKED — EXTERNAL DEPENDENCY | Gateway vendor contract unavailable | P3 |
| PAY-017 | Payment-to-Finance GL | Realtime/notifications only | None | None | PARTIALLY IMPLEMENTED | No PAY→FIN outbox consumer or mapping | P1 |

---

## 7. HR (`HR-001` .. `HR-015`) — [HR_COMPLETE_AUDIT.md](HR_COMPLETE_AUDIT.md)

| ID | SRS / Audit Requirement | Backend / API | Frontend UI | Tests (Declared) | Status | Remaining Gap | Priority |
|---|---|---|---|---|---|---|---|
| HR-001 | Employee Master Records | `EmployeeListCreateView`, `DetailPatchView` | `HrWorkspace.tsx`, `EmployeeProfilePanel.tsx` | `hr/tests.py` + 3 UI | VERIFICATION PENDING | Runtime DB & API isolation tests | P1 |
| HR-002 | Employee Onboarding & Checklist | `OnboardingListView`, `DetailPatchView` | `RecruitmentOnboardingPanel.tsx` | `hr/tests.py` | VERIFICATION PENDING | Runtime onboarding tests | P1 |
| HR-003 | Employee Documents & Versioning | `EmployeeDocumentListUploadView`, `download/` | `EmployeeProfilePanel.tsx` | `hr/tests.py` | VERIFICATION PENDING | Runtime upload/download tests | P1 |
| HR-004 | Dept & Designation Master | `DesignationListCreateView` | `HrWorkspace.tsx` | `hr/tests.py` | VERIFICATION PENDING | Runtime CRUD tests | P2 |
| HR-005 | Employment Types & Lifecycle | `EmploymentType`, `EmployeeLifecycleEvent` | `EmployeeProfilePanel.tsx` | `hr/tests.py` | VERIFICATION PENDING | Runtime immutability tests | P1 |
| HR-006 | Transfers & Separation | `transition_employee_lifecycle` | `EmployeeProfilePanel.tsx` | `hr/tests.py` | VERIFICATION PENDING | Runtime transfer/separation tests | P1 |
| HR-007 | Leave Records & Approval | `EmployeeLeaveRecord`, `leave-records/` | `EmployeeProfilePanel.tsx` | `hr/tests.py` | PARTIALLY IMPLEMENTED | No dedicated approve/reject endpoint or SoD | P1 |
| HR-008 | Qualifications & Credentials | `EmployeeQualification`, `ProfessionalCredential`, `verify/` | `EmployeeProfilePanel.tsx` | `hr/tests.py` | VERIFICATION PENDING | Runtime credential tests | P1 |
| HR-009 | Training & Performance | `EmployeeTrainingRecord`, `PerformanceReview` | `EmployeeProfilePanel.tsx` | `hr/tests.py` | VERIFICATION PENDING | Runtime API tests | P2 |
| HR-010 | Emergency Contacts | `EmployeeEmergencyContact` | `EmployeeProfilePanel.tsx` | `hr/tests.py` | VERIFICATION PENDING | Runtime API tests | P3 |
| HR-011 | Recruitment & Hiring | `RecruitmentRecord`, `RecruitmentHireView` | `RecruitmentOnboardingPanel.tsx` | `HrWorkspace.test.tsx` | PARTIALLY IMPLEMENTED | `HrWorkspace.tsx` Attendance placeholder | P2 |
| HR-012 | Confidential Field Access | `_can_view_confidential` | `EmployeeProfilePanel.tsx` | `hr/tests.py` | VERIFICATION PENDING | Runtime denial & scope tests | P0 |
| HR-013 | IAM User & Doctor Linking | `_validate_user_link`, `_sync_doctor_profile_link` | `EmployeeProfilePanel.tsx` (UUID input) | `hr/tests.py` | PARTIALLY IMPLEMENTED | Raw UUID input instead of searchable picker | P2 |
| HR-014 | HR-to-ATT/PRL Integration | Exposes `Employee` & `EmployeeLeaveRecord` | N/A | None | PARTIALLY IMPLEMENTED | Cross-module E2E unverified; no leave gate | P1 |
| HR-015 | HR Reporting & Overview | `HrOverviewView` | `HrWorkspace.tsx` | `hr/tests.py` | PARTIALLY IMPLEMENTED | Overview only; no HR export/reports | P2 |

---

## 8. ATT (`ATT-001` .. `ATT-014`) — [ATT_COMPLETE_AUDIT.md](ATT_COMPLETE_AUDIT.md)

| ID | SRS / Audit Requirement | Backend / API | Frontend UI | Tests (Declared) | Status | Remaining Gap | Priority |
|---|---|---|---|---|---|---|---|
| ATT-001 | Attendance Capture & History | `AttendanceRecordListCreateView` | `AttendanceWorkspace.tsx` | `attendance/tests.py` + 2 UI | VERIFICATION PENDING | Runtime DB & API tests | P1 |
| ATT-002 | Check-In & Check-Out | `AttendanceCheckInView`, `CheckOutView` | **Missing** | `attendance/tests.py` | PARTIALLY IMPLEMENTED | Frontend does not expose check-in/out | P1 |
| ATT-003 | Geofenced Self Check-In | `_haversine_meters`, `SystemConfiguration` | **Missing** | `attendance/tests.py` | PARTIALLY IMPLEMENTED | `R-12` role lock blocks self-service; no UI | P1 |
| ATT-004 | Shift Definitions | `ShiftDefinitionListCreateView` | `AttendanceWorkspace.tsx` | `attendance/tests.py` | VERIFICATION PENDING | Runtime shift constraint tests | P1 |
| ATT-005 | Shift & Roster Assignments | `ShiftAssignmentListCreateView`, `cancel/` | `AttendanceWorkspace.tsx` | `attendance/tests.py` | VERIFICATION PENDING | Runtime overlap tests | P1 |
| ATT-006 | Holiday Calendar | `HolidayListCreateView` (`/holidays/`) | **Missing** | `attendance/tests.py` | PARTIALLY IMPLEMENTED | Global table lacks `hospital` FK; no UI | P1 |
| ATT-007 | Corrections & Maker-Checker | `AttendanceCorrectionReviewView` | `AttendanceWorkspace.tsx` | `attendance/tests.py` | VERIFICATION PENDING | Runtime maker-checker tests | P0 |
| ATT-008 | Late Arrival & Early Departure | `AttendanceStatus.LATE`, `grace_minutes` | `AttendanceWorkspace.tsx` | `attendance/tests.py` | PARTIALLY IMPLEMENTED | No auto-flagging on check-in/out | P2 |
| ATT-009 | Absence & Week-Off Tracking | `AttendanceStatus.ABSENT/WEEK_OFF` | `AttendanceWorkspace.tsx` | None | PARTIALLY IMPLEMENTED | Manual only; no auto-absence | P2 |
| ATT-010 | Overtime Calculation | `_compute_worked_and_overtime` | `AttendanceWorkspace.tsx` | `attendance/tests.py` | VERIFICATION PENDING | Runtime OT tests | P1 |
| ATT-011 | HR Leave Integration | `_approved_leave_exists` | `AttendanceWorkspace.tsx` | `attendance/tests.py` | VERIFICATION PENDING | Runtime HR→ATT tests | P1 |
| ATT-012 | Biometric Device Integration | `BIOMETRIC_ADAPTER` enum only | None | None | BLOCKED — EXTERNAL DEPENDENCY | Vendor contract & adapter unavailable | P3 |
| ATT-013 | Monthly Reports & CSV | `MonthlyAttendanceReportView` | `AttendanceWorkspace.tsx` | `attendance/tests.py` | VERIFICATION PENDING | Runtime CSV & filter tests | P2 |
| ATT-014 | ATT-to-PRL Integration | Read by `apps.payroll` | `HrWorkspace.tsx` placeholder | None | PARTIALLY IMPLEMENTED | `HrWorkspace` placeholder; E2E unverified | P1 |

---

## 9. PRL (`PRL-001` .. `PRL-014`) — [PRL_COMPLETE_AUDIT.md](PRL_COMPLETE_AUDIT.md)

| ID | SRS / Audit Requirement | Backend / API | Frontend UI | Tests (Declared) | Status | Remaining Gap | Priority |
|---|---|---|---|---|---|---|---|
| PRL-001 | Salary Components | `SalaryComponentListCreateView` | `PayrollWorkspace.tsx` | `payroll/tests.py` + 1 UI | VERIFICATION PENDING | Runtime API tests | P1 |
| PRL-002 | Salary Structures | `SalaryStructureListCreateView` | `PayrollWorkspace.tsx` | `payroll/tests.py` | VERIFICATION PENDING | Runtime mapping tests | P1 |
| PRL-003 | Payroll Profiles & Compensation | `EmployeePayrollProfile`, `EmployeeCompensation` | `PayrollWorkspace.tsx` | `payroll/tests.py` | PARTIALLY IMPLEMENTED | Hardcodes `is_payroll_eligible: false`; no PATCH | P1 |
| PRL-004 | Period & Run Calculation | `PayrollPeriod`, `PayrollRun`, `calculate_payroll_run` | `PayrollWorkspace.tsx` | `payroll/tests.py` | VERIFICATION PENDING | Runtime calculation tests | P1 |
| PRL-005 | Earnings & Proration | `calculate_payroll_run` | `PayrollWorkspace.tsx` | `payroll/tests.py` | VERIFICATION PENDING | Runtime proration tests | P1 |
| PRL-006 | ATT & Leave Snapshot | `collect_employee_attendance_and_leave_snapshot` | `PayrollWorkspace.tsx` | `payroll/tests.py` | PARTIALLY IMPLEMENTED | Missing `hospital_id` scoping on PRL views | P0 |
| PRL-007 | Overtime & Night Shift | `per_hour_overtime`, `per_shift_night` | `PayrollWorkspace.tsx` | `payroll/tests.py` | VERIFICATION PENDING | Runtime OT/night-shift tests | P1 |
| PRL-008 | Statutory Deductions | `StatutoryConfiguration` | Read-only in UI | `payroll/tests.py` | BLOCKED — POLICY / AUTHORITY APPROVAL | Legal rates unapproved; UI lacks create form | P1 |
| PRL-009 | Maker-Checker Approval/Reject | `PayrollRunActionView` | `PayrollWorkspace.tsx` (no Reject) | `payroll/tests.py` | PARTIALLY IMPLEMENTED | UI lacks Reject button; no `hospital_id` scoping | P1 |
| PRL-010 | Payslip PDF & Self-Service | `PayrollPayslipPdfView` hospital-scoped | `PayrollWorkspace.tsx` | `payroll/tests.py` + 1 BE | VERIFICATION PENDING | Runtime cross-hospital DB tests (port to `ac71863`) | P1 |
| PRL-011 | Salary Disbursement | `PayrollPaymentListCreateView` hospital-scoped | `PayrollWorkspace.tsx` | `payroll/tests.py` + 1 BE | VERIFICATION PENDING | Runtime cross-hospital DB tests (port to `ac71863`) | P1 |
| PRL-012 | Adjustments, Loans & Advances | `EmployeeDeductionAdvance`, `is_adjustment_run` | Read-only in UI | `payroll/tests.py` | PARTIALLY IMPLEMENTED | UI lacks create forms for advances & adjustments | P1 |
| PRL-013 | Payroll Register CSV | `PayrollRunRegisterExportView` hospital-scoped | `PayrollWorkspace.tsx` | `payroll/tests.py` + 1 BE | VERIFICATION PENDING | Runtime cross-hospital DB tests (port to `ac71863`) | P1 |
| PRL-014 | Payroll-to-FIN Accounting Batch | `PayrollAccountingBatchListView` | `PayrollWorkspace.tsx` (read-only) | `payroll/tests.py` | PARTIALLY IMPLEMENTED | UI lacks post trigger; FIN mapping policy-gated | P1 |
