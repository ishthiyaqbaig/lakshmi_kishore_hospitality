# RPT — Reports and Analytics Complete Audit (SRS-Corrected)

**Audit Date:** 2026-12-31  
**Current Branch / HEAD:** `integration/full-stack-44-modules` / `54b9d0ec631796d08009ec47ab6b84cb6680440e` (+ uncommitted RPT implementations)  
**Total SRS Requirements:** 47 (`RPT-001` .. `RPT-047`)  
**Strict Verified Completion %:** **0.0% (0 / 47)** *(implementation-only phase; tests not yet executed)*  
**Implemented — Verification Pending:** **95.7% (45 / 47)**  
**Verification Pass Findings (2026-12-31):**
- **Defect Fixed:** Added `doctor_id`, `status`, and `ordering` to `ReportExportCreateSerializer` and `create_idempotent_report_export` so `POST /api/v1/reports/exports/` matches `GET /api/v1/reports/export/`.
- **Regression Tests Added:** `test_rpt_doctor_status_and_ordering_filters_and_validation` and `test_rpt_expense_lifecycle_and_finance_ledger_reporting` in `backend/apps/reporting/tests.py` (11 total backend test functions declared).
- **Syntax & Migration Inspection:** All 10 Python files (including migrations `0001`, `0002`, `0003`) passed `python -m py_compile` and `git diff --check`.
- **Runtime Blockers & Executed Checks (2026-12-31 Recovery):** `backend/.venv` (`Django 5.2.20`, `pytest 8.4.2`, `ruff 0.17.6`) and `frontend/node_modules` (`Vitest 4.1.12`, `ESLint 9.39.5`, `Vite 6.4.6`) were recovered. `manage.py check --settings=config.settings.test` (0 issues), `ruff check backend/apps/reporting/` (0 errors), `pytest --collect-only apps/reporting/tests.py` (11 collected), `vitest run src/features/reporting/` (1/1 passed), `eslint src/features/reporting/` (0 errors), and `tsc -b && vite build` (2216 modules built) all passed. However, `com.docker.service` is `Stopped (Manual)` and cannot be started without Windows Administrator elevation (`Cannot open com.docker.service service on computer '.'`), so `postgres-test:5432` (`docker-compose.test.yml`) is unreachable; DB `pytest` execution (0/11 executed) and Playwright E2E remain blocked. Therefore `0/47` are marked `FULLY IMPLEMENTED`.

| Status | Count |
|---|---:|
| FULLY IMPLEMENTED | 0 |
| VERIFICATION PENDING | 45 |
| PARTIALLY IMPLEMENTED | 2 |
| NOT IMPLEMENTED | 0 |
| BLOCKED — POLICY / AUTHORITY APPROVAL | 0 |
| BLOCKED — EXTERNAL DEPENDENCY | 0 |

---

## Authoritative 47-Requirement Audit (`RPT-001` .. `RPT-047`)

| ID | Original SRS Description | Backend Implementation | Frontend Implementation | Data Source & Permissions | Status | Remaining Gaps |
|---|---|---|---|---|---|---|
| RPT-001 | Dashboard patient total aggregation | `ReportingDashboardView` (`patient_volumes`) | `ReportingDashboard.tsx` | `patients.Patient`, `FR-RPT:dashboard:view` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-002 | Daily patient visits | `ReportingDashboardView`, `ReportingPatientVolumeView` | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `opd`, `emergency`, `appointments` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-003 | OPD visit volume | `ReportingClinicalVolumeView` | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `opd.Encounter` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-004 | IPD volume | `ReportingClinicalVolumeView` | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `ipd.Admission` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-005 | Appointment status | `ReportingAppointmentStatusView` | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `appointments.Appointment` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-006 | Bed occupancy | `ReportingBedOccupancyView` | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `beds.Bed`, `beds.BedAllocation` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-007 | Emergency volume dashboard metric | `ReportingDashboardView` (`clinical_volumes`) | `ReportingDashboard.tsx` | `emergency.EmergencyVisit` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-008 | Laboratory volume dashboard metric | `ReportingLabVolumeView` | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `laboratory.LabOrder` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-009 | Pharmacy sales dashboard metric | `ReportingPharmacyStockView` | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `pharmacy`, `prescriptions` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-010 | Daily collection dashboard metric | `ReportingFinancialSummaryView` (`collections`) | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `payments.Payment` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-011 | Revenue dashboard metric | `ReportingFinancialSummaryView` (`revenue`) | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `billing.Invoice` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-012 | Expense dashboard metric | `ReportingDashboardView` (`finance_expenses`), `/finance-expenses/` (`build_finance_expenses_report`) | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `finance.FinanceExpenseDraft`, `FinanceExpensePayout`, `JournalLine` | **PARTIALLY IMPLEMENTED** | Distinguishes draft/submitted, approved, released/paid payouts, and posted GL `EXPENSE` lines; full GL recognition still depends on approved `FR-FIN` account mappings |
| RPT-013 | Outstanding receivables dashboard metric | `ReportingFinancialSummaryView` (`receivables`) | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `billing`, `insurance`, `government_schemes` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-014 | Insurance-claim dashboard metric | `ReportingFinancialSummaryView` (`third_party_claim_settlements`) | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `insurance.InsuranceClaim/Settlement` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-015 | Employee attendance dashboard metric | `ReportingDashboardView` (`attendance_summary`), `/attendance-summary/` | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `attendance.AttendanceRecord` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-016 | Inventory alert dashboard metric | `ReportingPharmacyStockView` | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `inventory.StockBatch` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-017 | Equipment-maintenance alert dashboard metric | `ReportingDashboardView` (`asset_maintenance`), `/asset-maintenance/` | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `assets.MaintenancePlan/BreakdownRecord` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-018 | Patient feedback dashboard metric | `ReportingDepartmentSummaryView` (`portal_feedback_count`) | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `patients.PatientPortalFeedback` | **VERIFICATION PENDING** | Runtime DB verification |
| RPT-019 | Reception report family | `ReportingPatientVolumeView`, `ReportingAppointmentStatusView` | `ReportingWorkspace.tsx` | `patients`, `appointments` | **VERIFICATION PENDING** | Runtime verification |
| RPT-020 | OPD report family | `ReportingClinicalVolumeView`, `ReportingPatientVolumeView` | `ReportingWorkspace.tsx` | `opd` | **VERIFICATION PENDING** | Runtime verification |
| RPT-021 | IPD report family | `ReportingClinicalVolumeView`, `ReportingBedOccupancyView` | `ReportingWorkspace.tsx` | `ipd`, `beds` | **VERIFICATION PENDING** | Runtime verification |
| RPT-022 | Nursing observations and medication administration reports | `ReportingNursingMarView` (`/reports/nursing-mar/`) | `ReportingWorkspace.tsx` | `nursing.NursingAssessment`, `MedicationAdministrationRecord` | **VERIFICATION PENDING** | Runtime verification |
| RPT-023 | Emergency encounter and disposition reports | `ReportingClinicalVolumeView` (`emergency_visits`) | `ReportingWorkspace.tsx` | `emergency.EmergencyVisit` | **VERIFICATION PENDING** | Runtime verification |
| RPT-024 | OT schedule and utilization reports | `ReportingOtUtilizationView` (`/reports/ot-utilization/`) | `ReportingWorkspace.tsx` | `operation_theatre.OtSurgery`, `OtRoom` | **VERIFICATION PENDING** | Runtime verification |
| RPT-025 | Laboratory pending and turnaround reports | `ReportingLabVolumeView` (`/reports/lab-volumes/`) | `ReportingWorkspace.tsx` | `laboratory` | **VERIFICATION PENDING** | Runtime verification |
| RPT-026 | Radiology status reports | `ReportingLabVolumeView` (radiology supplemental) | `ReportingWorkspace.tsx` | `radiology` | **VERIFICATION PENDING** | Runtime verification |
| RPT-027 | Pharmacy expiry and movement reports | `ReportingPharmacyStockView` (`/reports/pharmacy-stock/`) | `ReportingWorkspace.tsx` | `pharmacy`, `inventory` | **VERIFICATION PENDING** | Runtime verification |
| RPT-028 | Billing discount and refund reports | `ReportingFinancialSummaryView` (`revenue`, `refunds`) | `ReportingWorkspace.tsx` | `billing.Invoice`, `payments.Refund` | **VERIFICATION PENDING** | Runtime verification |
| RPT-029 | Finance ledger, trial-balance, profit/loss, receivables and payables reports | `apps.finance` (`GL`, `TB`, `P&L`, `BS`, `AR/AP`) + `ReportingFinancialSummaryView` (`finance_ledger`) | `FinanceAccountingWorkspace.tsx`, `ReportingWorkspace.tsx` | `finance.JournalEntry`, `JournalLine`, `ReceivableInvoice`, `PayableInvoice` | **PARTIALLY IMPLEMENTED** | Trial balance from posted `JournalLine`s, AR/AP subledger counts/unposted exceptions, and provisional P&L/BS surfaced; opening balances & period-close policies remain provisional until Finance policy approval |
| RPT-030 | Insurance settlement reports | `ReportingFinancialSummaryView` (`third_party_claim_settlements`) | `ReportingWorkspace.tsx` | `insurance`, `government_schemes` | **VERIFICATION PENDING** | Runtime verification |
| RPT-031 | HR employee, attendance, leave and payroll reports | `ReportingHrSummaryView`, `ReportingAttendanceSummaryView`, `ReportingPayrollSummaryView` | `ReportingWorkspace.tsx` | `hr`, `attendance`, `payroll` | **VERIFICATION PENDING** | Runtime verification |
| RPT-032 | Inventory purchase and valuation reports | `ReportingPharmacyStockView` | `ReportingWorkspace.tsx` | `inventory`, `procurement` | **VERIFICATION PENDING** | Runtime verification |
| RPT-033 | Asset maintenance and calibration reports | `ReportingAssetMaintenanceView` (`/reports/asset-maintenance/`) | `ReportingWorkspace.tsx` | `assets.Asset`, `MaintenancePlan`, `CalibrationRecord` | **VERIFICATION PENDING** | Runtime verification |
| RPT-034 | Quality incident and CAPA reports | `ReportingDepartmentSummaryView` (QLT indicators) + `QualityExportView` | `ReportingWorkspace.tsx`, `QualityExports.tsx` | `quality` | **VERIFICATION PENDING** | Runtime verification |
| RPT-035 | Consolidated management reports | `ReportingDashboardView`, `ReportingDepartmentSummaryView` | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | Cross-module hospital aggregates | **VERIFICATION PENDING** | Runtime verification |
| RPT-036 | Interactive date-range filters | `date_from`, `date_to` (366-day IST window) | `ReportingWorkspace.tsx` | All RPT endpoints | **VERIFICATION PENDING** | Runtime boundary tests |
| RPT-037 | Department filters | `department_id` with hospital/dept RBAC | `ReportingWorkspace.tsx` | All RPT endpoints | **VERIFICATION PENDING** | Runtime dept-scope tests |
| RPT-038 | Doctor filters | `resolve_scoped_doctor` + `doctor_id` SQL filter on `patient-volumes`, `clinical-volumes`, `appointments`, `lab-volumes`, `ot-utilization`, `patient-drilldown`, `export` | `ReportingWorkspace.tsx` | `appointments.DoctorProfile`, `opd`, `ipd`, `emergency`, `laboratory`, `operation_theatre` | **VERIFICATION PENDING** | Runtime DB & cross-dept denial tests |
| RPT-039 | Status filters | `resolve_status_filter` + per-report model `TextChoices` validation & SQL filter before aggregation | `ReportingWorkspace.tsx` | `appointments`, `beds`, `laboratory`, `opd`, `operation_theatre`, `finance`, `patients` | **VERIFICATION PENDING** | Runtime DB & validation tests |
| RPT-040 | Search | `search` on `ReportingPatientDrilldownView` | `ReportingWorkspace.tsx` | `patients.Patient` | **VERIFICATION PENDING** | Runtime search tests |
| RPT-041 | Sorting | `resolve_ordering_param` with allowlists (`PATIENT_DRILLDOWN_ORDERING_ALLOWLIST`, `EXPORT_RECORD_ORDERING_ALLOWLIST`, `AGGREGATE_ORDERING_ALLOWLIST`) | `ReportingWorkspace.tsx` | `patient-drilldown`, `exports`, `financial-summary`, `finance-expenses` | **VERIFICATION PENDING** | Runtime DB & sorting tests |
| RPT-042 | Pagination | `paginate_queryset` on `patient-drilldown` & `exports` | `ReportingWorkspace.tsx` | `patient-drilldown`, `exports` | **VERIFICATION PENDING** | Runtime pagination tests |
| RPT-043 | PDF export | `ReportingDirectExportView`, `ReportingExportCollectionView`, `exports.py` | `ReportingWorkspace.tsx` | ReportLab PDF + SHA-256 audit | **VERIFICATION PENDING** | Runtime PDF tests |
| RPT-044 | Excel export | `ReportingDirectExportView`, `ReportingExportCollectionView`, `exports.py` | `ReportingWorkspace.tsx` | openpyxl XLSX + formula sanitization | **VERIFICATION PENDING** | Runtime XLSX tests |
| RPT-045 | Print-ready output | PDF inline + CSS print layout | `ReportingWorkspace.tsx` (`Print-ready view` + `Direct PDF`) | Browser print & PDF | **VERIFICATION PENDING** | Browser print verification |
| RPT-046 | End-to-end report reconciliation with underlying source data | `ReportingReconciliationView` (`/reports/reconciliation/`) | `ReportingWorkspace.tsx` (`Source-to-Report Reconciliation`) | `billing`, `payments`, `insurance`, `government_schemes`, `finance` | **VERIFICATION PENDING** | Runtime reconciliation tests |
| RPT-047 | Report export permission and hospital-isolation acceptance | `resolve_scoped_department`, `FR-RPT:report:export`, `ReportingExportDownloadView` | `ReportingDashboard.tsx`, `ReportingWorkspace.tsx` | `apps.iam`, `apps.audit` | **VERIFICATION PENDING** | Runtime multi-role & cross-hospital tests |
