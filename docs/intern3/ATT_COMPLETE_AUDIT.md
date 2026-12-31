# ATT — Attendance Complete Audit

**Audit Date:** 2026-12-31  
**Current Branch / HEAD:** `integration/full-stack-44-modules` / `54b9d0ec631796d08009ec47ab6b84cb6680440e`  
**Latest Finance/Billing Branch (Inspected):** `origin/feature/finance-hrms-integration` / `ac71863`  
**Total SRS Requirements:** 14 (`ATT-001` .. `ATT-014`)  
**Strict Completion %:** **0.0% (0 / 14)**  
**Source-Complete (Verification Pending):** **92.9% (13 / 14)**

| Status | Count |
|---|---:|
| FULLY IMPLEMENTED | 0 |
| VERIFICATION PENDING | 13 |
| PARTIALLY IMPLEMENTED | 0 |
| NOT IMPLEMENTED | 0 |
| BLOCKED — POLICY / AUTHORITY APPROVAL | 0 |
| BLOCKED — EXTERNAL DEPENDENCY | 1 |

---

## Module Architecture Summary
- **Backend (`backend/apps/attendance/`):** 5 models (`ShiftDefinition`, `ShiftAssignment`, `HolidayCalendar`, `AttendanceRecord`, `AttendanceCorrection`), 2 migrations (`0001`, `0002`), 12 endpoints under `/api/v1/attendance/`. `AttendancePortalView` restricts to `allowed_workspaces = ("hrms",)` and `allowed_role_codes = ("R-12",)`.
- **Frontend (`frontend/src/features/attendance/`):** `AttendanceWorkspace.tsx` (Attendance, Shifts, Corrections, Reports tabs), `api.ts`, `types.ts`. (Does **not** expose holidays, check-in, or check-out endpoints.)
- **Tests (Declared, Not Executed at `54b9d0e`):** Backend 4 (`attendance/tests.py`); Frontend 2 (`AttendanceWorkspace.test.tsx`). `py_compile` passed.

---

## Requirement-by-Requirement Audit (14 Requirements)

| Requirement ID | SRS Functionality | Expected Functionality | Backend Implementation | Frontend Implementation | Database Support | Integration | Authorization | Implementation Status | Test Evidence | Remaining Gaps | Priority |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ATT-001 | Attendance Capture & History | Record, search, filter & paginate daily employee attendance | `AttendanceRecord`, `AttendanceRecordListCreateView` (`/records/`) | `AttendanceWorkspace.tsx` Attendance tab | `att_attendance_records` (`0001`, `0002`), unique `(employee, attendance_date)` | `hr.Employee` | `FR-ATT:attendance:view/create` (`R-12`) | **VERIFICATION PENDING** | `tests.py` (declared), 2 UI tests (declared) | Runtime DB & API tests | P1 |
| ATT-002 | Check-In & Check-Out Workflow | Timestamped check-in & check-out with worked-minutes calculation | `AttendanceCheckInView`, `AttendanceCheckOutView` | `AttendanceWorkspace.tsx` (Quick check-in & Check out buttons) | `att_attendance_records` | `hr.Employee` | `FR-ATT:attendance:create/update` | **VERIFICATION PENDING** | `tests.py` (declared), `AttendanceWorkspace.test.tsx` (2/2 passed) | Runtime DB check-in/out tests | P1 |
| ATT-003 | Geofenced Self Check-In | Staff self-service check-in validated against Haversine radius | `_haversine_meters`, `staff_self_service` self-check on check-in/out | `AttendanceWorkspace.tsx` | `check_in_latitude/longitude/distance_meters` | `administration.SystemConfiguration` | `staff_self_service` + `emp.user_id == actor.id` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime geofence DB tests | P1 |
| ATT-004 | Shift Definitions | Create/edit named shifts with overnight, grace & break rules | `ShiftDefinition`, `ShiftDefinitionListCreateView`, `DetailPatchView` | `AttendanceWorkspace.tsx` Shifts tab | `att_shift_definitions`, `ck_att_shift_time_order` | `administration.Department` | `FR-ATT:shift:view/configure` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime shift constraint tests | P1 |
| ATT-005 | Effective-Date Shift & Roster Assignments | Assign employees to shifts with overlap/reassignment & cancel | `ShiftAssignment`, `ShiftAssignmentListCreateView`, `cancel/` | `AttendanceWorkspace.tsx` Shifts tab | `att_shift_assignments` (non-deletable) | `hr.Employee` | `FR-ATT:shift_assignment:*` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime overlap & concurrency tests | P1 |
| ATT-006 | Holiday Calendar | Hospital-scoped holiday calendar management | `HolidayCalendar` (`hospital` FK), `HolidayListCreateView` | `AttendanceWorkspace.tsx` (Holiday calendar form & list) | `att_holidays` (`0003_holiday_calendar_hospital`) | None | `FR-ATT:shift:configure` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime DB holiday tests | P1 |
| ATT-007 | Attendance Corrections & Maker-Checker | Request corrections & approve/reject with self-approval block | `AttendanceCorrection`, `request-correction/`, `corrections/<id>/review/` | `AttendanceWorkspace.tsx` Corrections tab | `att_attendance_corrections`, `uq_att_corr_pending_record` | Recomputes worked/OT minutes | `FR-ATT:attendance:approve` (blocks self-review) | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime maker-checker & lock tests | P0 |
| ATT-008 | Late Arrival & Early Departure Tracking | Track late arrivals & early departures against shift grace | `AttendanceStatus.LATE`, `ShiftDefinition.grace_minutes` | `AttendanceWorkspace.tsx` | `att_attendance_records` | Auto-flagged on check-in vs grace | `FR-ATT:attendance:*` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime grace-cutoff tests | P2 |
| ATT-009 | Absence & Week-Off Tracking | Track absences & week-offs | `AttendanceStatus.ABSENT/WEEK_OFF` | `AttendanceWorkspace.tsx` | `att_attendance_records` | Manual & leave-synced | `FR-ATT:attendance:*` | **VERIFICATION PENDING** | None dedicated | Runtime DB tests | P2 |
| ATT-010 | Overtime Calculation | Compute net worked & overtime minutes beyond standard hours | `_compute_worked_and_overtime` (`services.py`) | Displayed in `AttendanceWorkspace.tsx` | `worked_minutes`, `overtime_minutes` | Consumed by `FR-PRL` | `FR-ATT:attendance:*` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime OT calculation & policy verification | P1 |
| ATT-011 | HR Leave Integration | Enforce consistency with approved HR leave & show in reports | `_approved_leave_exists`, `_validate_attendance_leave_status` | Displayed in reports | Reads `hr.EmployeeLeaveRecord` | `apps.hr` | `FR-ATT:attendance:*` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime cross-module HR→ATT tests | P1 |
| ATT-012 | Biometric Device Integration | Ingest attendance punches from biometric hardware | `AttendanceSource.BIOMETRIC_ADAPTER` enum only | None | `source` field | External biometric devices | N/A | **BLOCKED — EXTERNAL DEPENDENCY** | None | No biometric vendor contract, device adapter, or sync endpoint | P3 |
| ATT-013 | Employee & Department Monthly Reports | Monthly/date-range attendance report with JSON & CSV export | `MonthlyAttendanceReportView` (`/reports/monthly/`, `?format=csv`) | `AttendanceWorkspace.tsx` Reports tab | Aggregates `att_attendance_records` + `hr` leaves | `apps.hr` | `FR-ATT:report:view` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime CSV export & filter tests | P2 |
| ATT-014 | Attendance-to-Payroll Integration | Provide attendance, OT & night-shift snapshots to PRL | Read by `payroll.collect_employee_attendance_and_leave_snapshot` | `HrWorkspace.tsx` renders live `AttendanceWorkspace` | `att_attendance_records`, `att_shift_assignments` | `apps.payroll` | Scoped queries | **VERIFICATION PENDING** | None cross-module | Runtime cross-module ATT→PRL DB tests | P1 |
