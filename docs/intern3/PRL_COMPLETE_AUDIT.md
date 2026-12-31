# PRL — Payroll Complete Audit

**Audit Date:** 2026-12-31  
**Current Branch / HEAD:** `integration/full-stack-44-modules` / `54b9d0ec631796d08009ec47ab6b84cb6680440e` (+ uncommitted P0 fixes for PRL-006/010/011/013)  
**Latest Finance Branch (Inspected):** `origin/feature/finance-hrms-integration` / `ac71863` (PRL hospital filters still unfixed on `ac71863`)  
**Total SRS Requirements:** 14 (`PRL-001` .. `PRL-014`)  
**Strict Completion %:** **0.0% (0 / 14)**  
**Source-Complete (Verification Pending):** **57.1% (8 / 14)**  

| Status | Count |
|---|---:|
| FULLY IMPLEMENTED | 0 |
| VERIFICATION PENDING | 8 |
| PARTIALLY IMPLEMENTED | 5 |
| NOT IMPLEMENTED | 0 |
| BLOCKED — POLICY / AUTHORITY APPROVAL | 1 |
| BLOCKED — EXTERNAL DEPENDENCY | 0 |

---

## Module Architecture Summary
- **Backend (`backend/apps/payroll/`):** 10 models, 4 migrations (`0001`–`0003` merge), 14 URL patterns under `/api/v1/payroll/`, ReportLab payslip PDF (`pdf.py`), `PayrollAccountingBatch` (`ready_for_posting`). **Critical gap:** Only `PayrollAccountingBatchListView` is filtered by `hospital_id`; all other PRL views lack `hospital_id` scoping.
- **Frontend (`frontend/src/features/payroll/`):** `PayrollWorkspace.tsx` (5 tabs: `overview`, `runs`, `compensation`, `structures`, `finance`), `api.ts`, `types.ts`.
- **Tests (Declared, Not Executed at `54b9d0e`):** Backend 4 (`payroll/tests.py`); Frontend 1 (`PayrollWorkspace.test.tsx`). `py_compile` passed.

---

## Requirement-by-Requirement Audit (14 Requirements)

| Requirement ID | SRS Functionality | Expected Functionality | Backend Implementation | Frontend Implementation | Database Support | Integration | Authorization | Implementation Status | Test Evidence | Remaining Gaps | Priority |
|---|---|---|---|---|---|---|---|---|---|---|---|
| PRL-001 | Salary Components | Configure earning & deduction components & calculation methods | `SalaryComponent`, `SalaryComponentListCreateView` (`/components/`) | `PayrollWorkspace.tsx` Structures tab | `prl_salary_components` (`0001`–`0003`) | Used by structures | `FR-PRL:component:*` | **VERIFICATION PENDING** | `tests.py` (declared), 1 UI test (declared) | Runtime API & validation tests | P1 |
| PRL-002 | Salary Structures & Mapping | Build salary structures & map components | `SalaryStructure`, `SalaryStructureComponent`, `structures/` | `PayrollWorkspace.tsx` Structures tab | `prl_salary_structures`, `prl_salary_structure_components` | Used by compensation | `FR-PRL:structure:*` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime structure-mapping tests | P1 |
| PRL-003 | Employee Payroll Profiles & Compensation | Manage employee eligibility, bank/UAN/ESI, tax regime & pay | `EmployeePayrollProfile`, `EmployeeCompensation` (`profiles/`, `compensations/`) | `PayrollWorkspace.tsx` (hardcodes `is_payroll_eligible: false`, no PATCH) | `prl_employee_profiles`, `prl_employee_compensations` | `hr.Employee` | `FR-PRL:profile/compensation:*` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | UI hardcodes `is_payroll_eligible: false`; no `PATCH /profiles/<id>/` | P1 |
| PRL-004 | Payroll Period & Run Calculation | Create periods & calculate monthly payroll runs | `PayrollPeriod`, `PayrollRun`, `calculate_payroll_run` | `PayrollWorkspace.tsx` Runs tab | `prl_payroll_periods`, `prl_payroll_runs` (`uq_prl_active_regular_run_per_period`) | `HR`, `ATT` | `FR-PRL:payroll_run:*` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime calculation & concurrency tests | P1 |
| PRL-005 | Earnings & Proration | Prorate basic/fixed earnings & compute % of basic/gross | `calculate_payroll_run` (`Decimal ROUND_HALF_UP`) | `PayrollWorkspace.tsx` | `prl_payroll_employee_records` | `HR`, `ATT` | `FR-PRL:payroll_run:*` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime proration arithmetic tests | P1 |
| PRL-006 | Attendance & Leave Snapshot Integration | Snapshot ATT records, pending corrections & HR leaves | `collect_employee_attendance_and_leave_snapshot` | `PayrollWorkspace.tsx` | `attendance_snapshot`, `leave_snapshot`, `validation_flags` | `apps.attendance`, `apps.hr` | Missing `hospital_id` filter on PRL run/record views | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | PRL run/record views lack `hospital_id` scoping; cross-module E2E unverified | P0 |
| PRL-007 | Overtime & Night Shift Allowance | Calculate OT hourly & night-shift allowances from ATT | `calculate_payroll_run` (`per_hour_overtime`, `per_shift_night`) | `PayrollWorkspace.tsx` | `prl_payroll_employee_records` | `apps.attendance` | `FR-PRL:payroll_run:*` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime OT/night-shift calculation tests | P1 |
| PRL-008 | Statutory Deductions (PF/ESI/PT/TDS) | Configure & compute statutory deductions | `StatutoryConfiguration`, `_evaluate_statutory_configs` | Read-only display in `PayrollWorkspace.tsx` (no create form) | `prl_statutory_configs` | None | `FR-PRL:statutory:*` | **BLOCKED — POLICY / AUTHORITY APPROVAL** | `tests.py` (declared) | Production legal rates/rules require HR/Finance/Legal sign-off; UI lacks create form | P1 |
| PRL-009 | Payroll Maker-Checker Approval & Rejection | Submit, approve (SoD) & reject payroll runs | `submit/approve/reject` (`PayrollRunActionView`) | `PayrollWorkspace.tsx` (lacks Reject button) | `prl_payroll_runs` (non-deletable) | `apps.audit` | `FR-PRL:payroll_run:approve` (blocks preparer/submitter) | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | UI lacks Reject button; no `hospital_id` scoping | P1 |
| PRL-010 | Payslip PDF Generation & Self-Service | Generate A4 ReportLab payslip PDF with self-service access | `PayrollPayslipPdfView` (`/records/<id>/payslip.pdf`), `pdf.py`, filtered by `request_hospital_id` | `PayrollWorkspace.tsx` | `prl_payroll_employee_records` | `administration` presentation | `payroll_run:view` or `self` + hospital scope | **VERIFICATION PENDING** | `test_payroll_records_payslip_payments_and_register_are_hospital_scoped` (declared) | Runtime cross-hospital DB tests (must port to `ac71863`) | P1 |
| PRL-011 | Salary Disbursement & Payment Records | Record salary payments & prevent duplicate payouts | `PayrollPayment`, `PayrollPaymentListCreateView` filtered by `request_hospital_id` | `PayrollWorkspace.tsx` | `prl_payroll_payments` (1:1 with record, non-deletable) | None | `FR-PRL:payment:*` + hospital scope | **VERIFICATION PENDING** | `test_payroll_records_payslip_payments_and_register_are_hospital_scoped` (declared) | Runtime cross-hospital DB tests (must port to `ac71863`) | P1 |
| PRL-012 | Payroll Adjustments, Loans & Advances | Track staff loans/advances & run adjustment payrolls | `EmployeeDeductionAdvance`, `PayrollRun.is_adjustment_run` | Read-only advances; no adjustment-run create UI | `prl_employee_deductions` | Updates `recovered_amount` on approve | `FR-PRL:*` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | UI lacks create forms for `EmployeeDeductionAdvance` & `is_adjustment_run` | P1 |
| PRL-013 | Payroll Register CSV & Reconciliation | Export payroll register CSV per run | `PayrollRunRegisterExportView` (`/runs/<id>/register.csv`), hospital-scoped | `PayrollWorkspace.tsx` | `prl_payroll_employee_records` | None | `FR-PRL:payroll_run:view` + hospital scope | **VERIFICATION PENDING** | `test_payroll_records_payslip_payments_and_register_are_hospital_scoped` (declared) | Runtime cross-hospital DB tests (must port to `ac71863`) | P1 |
| PRL-014 | Payroll-to-Finance Accounting Batch | Generate balanced `PayrollAccountingBatch` & post to `FR-FIN` | `PayrollAccountingBatchListView` (`hospital` scoped), `apps.finance.post_payroll_accounting_batch` | `PayrollWorkspace.tsx` Finance tab (read-only) | `prl_accounting_batches` (`0002`, `0003`) | `apps.finance` | `FR-PRL:accounting:view` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | UI lacks export/post action trigger; FIN GL mappings blocked by policy | P1 |
