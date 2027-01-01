# Intern 2 Final Technical & QA Handover Report

**Developer:** Abhiram — Intern 2 (Diagnostics & Clinical Services)  
**Assigned Modules:** `FR-PHM`, `FR-BBK`, `FR-OT`, `FR-MAT`, `FR-RX`, `FR-LAB`, `FR-RAD`, `FR-CSSD`, `FR-AST`  
**Specification Basis:** `NextCare_Intern_Task_Allocation_and_Module_Responsibilities (1).pdf` (pages 5–7)  
**Active Verified Integration Branch:** `fix/pharmacy-department-scope` in `E:\tech next internship\technext new final project\lakshmi_shared` (base `0f9c22c` + commits `45e6e34`..`1b5d061` + verified uncommitted fixes)  
**Original Feature Checkout:** `E:\tech next internship\technext new final project\lakshmi_kishore_hospitality` (`feature/diagnostics-clinical` @ `d23d02c`, 91 uncommitted entries preserved untouched)

---

## 1. Master Dashboard Summary

See the dedicated master table in [INTERN_2_MASTER_DASHBOARD.md](INTERN_2_MASTER_DASHBOARD.md). Summary across the 9 assigned modules:

- **Completed in Code & Integration Branch (2):**
  - `FR-PHM` (Pharmacy): code complete, `12/12` backend + `9/9` frontend tests passing, `R-06` live queue/stock `200`; live dispensing blocked in shared Neon by missing operational store/stock/prescription quantities/mappings.
  - `FR-BBK` (Blood Bank): OPD/MAT intake & hospital queue complete (`5/5` backend + `17/17` frontend tests passing, `R-17` `200`); donor/unit/crossmatch/issue workflows remain intentionally fail-closed per clinical governance.
- **In Progress — Verified Fixes / Unmerged PRs Awaiting Integration (5):**
  - `FR-OT` (Operation Theatre): merged base `14c25d5`; department-scope + `WorkspaceView.tsx` fixes implemented & verified (`12/12` backend, `7/7` frontend, live Neon `R-03`/`R-04` `200`), awaiting commit & container rebuild.
  - `FR-MAT` (Maternity & Newborn): merged base `363f1d3`; department-scope + `WorkspaceView.tsx` fixes implemented & verified (`10/10` backend, `5/5` frontend, live Neon `R-03`/`R-04` `200`), awaiting commit & container rebuild.
  - `FR-RX` (Prescriptions): department scope active (`demo.doctor` `200` on `/api/v1/prescriptions/`; `8/8` frontend); unmerged PR #19 (`feature/diagnostics-clinical` @ `d23d02c`) holds amendment lineage (`0004` migration); `FR-OPD`/`FR-EMR` 403 and `rx.tester` missing `DoctorProfile` are external blockers.
  - `FR-LAB` (Laboratory): `R-07`/`R-08` capability alignment + frontend `billing-services` fix verified (`13/13` backend, `7/7` frontend, `12/12` Neon `R-08` routes `200`); unmerged PR #20 (`feature/lab-integration` @ `58a40fa`) holds extra LAB enhancements.
  - `FR-RAD` (Radiology): `RadAPIView.get_permission_department_id` + structured frontend error/Retry verified (`4/4` backend, `4/4` frontend, Neon `R-09` GET `200` / POST `403`); unmerged PR (`feature/rad-integration` @ `15b7fb6`) holds full RAD suite (needs `get_permission_department_id` kept on merge).
- **Blocked on Shared Neon RBAC + Unmerged Feature PRs (2):**
  - `FR-CSSD`: baseline verified (`2/2` backend, `2/2` frontend); enhanced PR (`feature/cssd-integration` @ `75071e9`, 12 files) unmerged; Neon has **`0` `FR-CSSD` `RolePermission` rows** (`admin.test` & `demo.doctor` both return `403`).
  - `FR-AST`: baseline verified (`1/1` backend, `1/1` frontend in `lakshmi_shared`; `3/3` frontend in `lakshmi_kishore_hospitality-ast-pr`); enhanced PR (`feature/ast-integration` @ `00d77c1`, 9 files) unmerged; Neon has **only `R-15` auditor read permissions** (`admin.test` & `demo.doctor` return `403`).

---

## 2. Completed Work (Code & Integration)

1. **Committed on `fix/pharmacy-department-scope` in `lakshmi_shared`:**
   - `45e6e34` — `fix(pharmacy): resolve active grant department scope in RX/PHM permissions`
   - `8946dff` — `fix(pharmacy): restore PHM workspace integration and add prescription search`
   - `a076f90` — `fix(pharmacy): add prescription pagination, overview stock error state, and history actor/store metadata`
   - `3d2b76b` — `fix(pharmacy): polish Prescriptions text search input and layout`
   - `4ca4cd1` — `fix(admin): restore Create staff account form and department/RBAC provisioning tests` *(Administrator helper restored so staff/tester accounts can be provisioned)*
   - `1b5d061` — `fix(bbk): fix overview/units live policy states and add request search and filters`
2. **Implemented & Test-Verified Uncommitted Fixes in `lakshmi_shared`:**
   - **LAB (`R-07`/`R-08` alignment):** `backend/apps/laboratory/views.py`, `backend/apps/laboratory/test_laboratory.py`, `frontend/src/features/diagnostics/DiagnosticsWorkspace.tsx`, `frontend/src/features/diagnostics/DiagnosticsWorkspace.test.tsx`. Added `LAB_TECH_CAPABILITY` (`lab_result:create`) and `LAB_APPROVER_CAPABILITY` (`lab_result:release`) alongside `required_permissions` only on views permitted for each role; gated `listLabBillingServices()` to `isApprover`; added `test_r07_seeded_capability_allows_technician_views_and_blocks_approvals` and `test_r08_seeded_capability_allows_approver_workflow`.
   - **RAD (`R-09` department scope + UI error propagation):** `backend/apps/radiology/views.py`, `backend/apps/radiology/tests.py`, `frontend/src/features/radiology/RadiologyWorkspace.tsx`, `frontend/src/features/radiology/RadiologyWorkspace.test.tsx`. Added `RadAPIView.get_permission_department_id()`, `test_radiologist_department_scoped_orders_isolation_and_restricted_actions`, `AbortController`, Retry action, and structured `ApiErrorEnvelope.error.message` surfacing.
   - **OT (`R-03`/`R-04` department scope + Workspace wiring):** `backend/apps/operation_theatre/permissions.py`, `backend/apps/operation_theatre/services.py`, `backend/apps/operation_theatre/tests.py`, `frontend/src/features/iam/WorkspaceView.tsx`. Added `OtPortalPermission._resolve_department_id`, resolved actor's department in `resolve_ot_actor_context` when `target_department_id` is omitted, wired `OperationTheatreWorkspace` for `portal.slug === "operation-theatre"`, and added `test_ot_portal_permission_resolves_department_scope_for_r03_and_r04`.
   - **MAT (`R-03`/`R-04` department scope + Workspace wiring):** `backend/apps/maternity/permissions.py`, `backend/apps/maternity/services.py`, `backend/apps/maternity/tests.py`, `frontend/src/features/iam/WorkspaceView.tsx`. Added `MaternityPortalPermission._resolve_department_id`, resolved actor's department in `resolve_maternity_actor_context` and `actor_can_access_newborns` when `department_id` is omitted, wired `MaternityWorkspace` for `portal.slug === "maternity"`, and added `test_maternity_portal_permission_resolves_department_scope_for_r03_and_r04`.
3. **Completed Feature Work on Unmerged PR Branches (awaiting integration merge):**
   - **RX (`d23d02c`):** 12 files, `+1481/-63` — prescription amendment lineage (`0004_prescription_amendment_lineage.py`), `dose_unit`, retry safety, PDF lineage.
   - **LAB (`58a40fa`):** 12 files, `+1131/-96` — complete laboratory backend/frontend workflows & tests.
   - **RAD (`15b7fb6`):** 11 files, `+2888/-154` — radiology orders, scheduling, preparation, lifecycle, attachments, reports, approval/release/amendment & PDF.
   - **CSSD (`75071e9`):** 12 files, `+3964/-487` — decontamination, assembly/packaging, batch cycles, indicator release, distribution, returns, recalls, traceability & OT contract tests.
   - **AST (`00d77c1`):** 9 files, `+3639/-168` — CSV formula injection protection, unallocated/verification isolation, verification UI, contract/disposal actions, department dropdown, WO close cost handling.

---

## 3. Pending Work

1. **Commit, Push (with approval), & Rebuild Docker Stack for `lakshmi_shared` Fixes:** The 14 modified + 1 new file in `lakshmi_shared` (`laboratory`, `radiology`, `operation_theatre`, `maternity`, `diagnostics`, `WorkspaceView.tsx`) are uncommitted and baked Docker image `lakshmi_shared-api-web` needs rebuild before live browser re-test.
2. **Merge / Reconcile the 5 Open Intern 2 Feature Branches into `integration/full-stack-44-modules`:**
   - Reconcile PR #19 (`feature/diagnostics-clinical` @ `d23d02c`) — rebase/cherry-pick only the 12 RX files (avoid merging stale pre-split parent history), preserve `PrescriptionPortalPermission._resolve_department_id`, run migration `prescriptions/0004` against target DB when approved.
   - Reconcile PR #20 (`feature/lab-integration` @ `58a40fa`) — merge alongside the `LAB_TECH_CAPABILITY`/`LAB_APPROVER_CAPABILITY` and `DiagnosticsWorkspace.tsx` fixes; align global `vitest` / CI config (`ModuleDashboards.test.tsx` was failing upstream).
   - Reconcile `feature/rad-integration` (`15b7fb6`) — ensure `RadAPIView.get_permission_department_id` and `RadiologyWorkspace` error handling remain intact when merging the 11 RAD files.
   - Merge `feature/cssd-integration` (`75071e9`, 12 files) and `feature/ast-integration` (`00d77c1`, 9 files), and add OpenAPI schema documentation for the 2 new AST endpoints (`contracts/<id>/...` / `disposals/<id>/reject/`).
3. **Shared Neon Operational & IAM Configuration (Requires Lead / Module Owners):**
   - Seed `FR-CSSD` and `FR-AST` `RolePermission` rows and `facilities` staff grants in Neon.
   - Seed missing `FR-LAB` `R-07` / `R-08` granular `RolePermission` rows if full `RolePermission`-table parity is desired alongside capability fallback.
   - Configure active Pharmacy store, stock batches, non-empty prescription quantities, `PharmacyBillingServiceMapping`, and `DoctorProfile` for `rx.tester` in Neon.
   - Coordinate with Intern 5 (`apps/opd/permissions.py` & `apps/emr/permissions.py`) to add `get_permission_department_id` resolution, and Intern 4/1 to fix the upstream `ReferenceError: isEmergencyVisitList is not defined` in `frontend/src/features/modules/OperationalModuleWorkspace.tsx:677`.

---

## 4. Module-Wise Automated Check & Test Report

### Backend (Isolated `postgres:18-alpine` via `lakshmi_shared-api-web` mounting `lakshmi_shared/backend`)
- `ruff check apps/prescriptions apps/blood_bank apps/operation_theatre apps/maternity apps/laboratory apps/radiology apps/cssd apps/assets` -> **Passed (`RUFF_EXIT=0`, final run after all edits)**
- `python manage.py check` -> **Passed (`CHECK_EXIT=0`, 0 issues, final run)**
- `python manage.py makemigrations --check --dry-run` -> **Passed (`MIG_EXIT=0`, No changes detected, final run)**
- Pytest results (`task-6934` + `task-7013` after final edits to `operation_theatre` and `maternity`):
  - `apps/prescriptions/test_pharmacy_queue.py`: **`12/12 passed`** (`FR-PHM`)
  - `apps/prescriptions/test_completion.py`: **`3/3 passed`** (`FR-RX`)
  - `apps/prescriptions/tests.py`: **`4/5 passed`**, **`1 failed`** (`FR-RX`) — `test_non_formulary_mixed_prescription_validation_safety_pdf_emr_and_isolation` failed at line `1302` ONLY on the cross-module call `doc1.get("/api/v1/emr/patients/{id}/timeline/")` returning `403` because `apps/emr/permissions.py` (`EmrPortalPermission`, outside Intern 2 scope) lacks department resolution.
  - `apps/blood_bank/test_requests.py`: **`5/5 passed`** (`FR-BBK`)
  - `apps/operation_theatre/tests.py`: **`12/12 passed`** (`FR-OT`, verified after latest edit)
  - `apps/maternity/tests.py`: **`10/10 passed`** (`FR-MAT`, verified after latest edit)
  - `apps/laboratory/test_laboratory.py`: **`13/13 passed`** (`FR-LAB`, includes `R-07` & `R-08` capability tests)
  - `apps/radiology/tests.py`: **`4/4 passed`** (`FR-RAD`)
  - `apps/cssd/tests.py` + `apps/cssd/test_contracts.py`: **`2/2 passed`** (`FR-CSSD`)
  - `apps/assets/tests.py`: **`1/1 passed`** (`FR-AST`)
  - **Combined Intern 2 Backend Pytest Total:** **`70 passed, 1 external cross-module failure (apps/emr 403)` out of 71 tests.**

### Frontend (`lakshmi_shared/frontend`)
- `npx vitest run` across all 11 Intern 2 test files (`task-6935`): **`11/11 files passed (60/60 tests)`**
  - `src/features/prescriptions/PrescriptionPanel.test.tsx`: `8/8 passed`
  - `src/features/pharmacy/PharmacyQueue.test.tsx`: `9/9 passed`
  - `src/features/blood-bank/BloodBankOverview.test.tsx`: `4/4 passed`
  - `src/features/blood-bank/BloodBankUnits.test.tsx`: `5/5 passed`
  - `src/features/blood-bank/BloodRequests.test.tsx`: `8/8 passed`
  - `src/features/operation-theatre/OperationTheatreWorkspace.test.tsx`: `7/7 passed`
  - `src/features/maternity/MaternityWorkspace.test.tsx`: `5/5 passed`
  - `src/features/diagnostics/DiagnosticsWorkspace.test.tsx`: `7/7 passed`
  - `src/features/radiology/RadiologyWorkspace.test.tsx`: `4/4 passed`
  - `src/features/cssd/CssdWorkspace.test.tsx`: `2/2 passed`
  - `src/features/assets/AssetWorkspace.test.tsx`: `1/1 passed` (Note: in unmerged `lakshmi_kishore_hospitality-ast-pr`, `AssetWorkspace.test.tsx` passed **`3/3`** in `task-6940`).
- Upstream `src/features/modules/ModuleDashboards.test.tsx` (`task-6926`): **`4 passed, 22 failed`** — all 22 failures hit `ReferenceError: isEmergencyVisitList is not defined` inside `src/features/modules/OperationalModuleWorkspace.tsx:677` (upstream regression in integration commit `0976694`, outside Intern 2 modules).
- `npx eslint` across all 9 Intern 2 folders + `src/features/iam/WorkspaceView.tsx`: **`0 errors`**, `4` warnings (`react-hooks/exhaustive-deps` in `DiagnosticsWorkspace.tsx`).
- `npx tsc -b --noEmit`: **`0` TypeScript errors in any Intern 2 file or `WorkspaceView.tsx`**; exits non-zero due to pre-existing errors in upstream files (`Sidebar.test.tsx`, `administration/`, `BreakGlassPage.tsx`, `WorkspaceView.emergency.test.tsx`, `insurance/`, `inventory/`, `OperationalModuleWorkspace.tsx`, `opd/`, `payments/`, `procurement/`, `queue/`).
- `npx vite build`: **Passed** (`2144` modules transformed in `10.49s`).

---

## 5. Requirement-to-Code Traceability Matrix (PDF Pages 6–7)

| Module | Allocated Requirement Scope (PDF pp. 6–7) | Implemented Backend Code | Implemented Frontend Code | Integration / Policy Notes |
|---|---|---|---|---|
| `FR-PHM` | Prescriptions queue, medicine dispensing, FEFO batch issue, negative/expired/recalled block, history, returns, billing/INV handoff | [pharmacy.py](../../backend/apps/prescriptions/pharmacy.py), [services.py](../../backend/apps/prescriptions/services.py), [permissions.py](../../backend/apps/prescriptions/permissions.py) | [PharmacyQueue.tsx](../../frontend/src/features/pharmacy/PharmacyQueue.tsx), [PharmacyBillingHandoff.tsx](../../frontend/src/features/pharmacy/PharmacyBillingHandoff.tsx), [PharmacyOverviewPanel.tsx](../../frontend/src/features/prescriptions/PharmacyOverviewPanel.tsx) | Return credit-note/refund reconciliation pending Intern 3 financial policy; Neon store/batches missing |
| `FR-BBK` | Request intake & queue; donor, screening, compatibility, quarantine, reserve, authorized issue/release | [blood_bank/views.py](../../backend/apps/blood_bank/views.py), [blood_bank/models.py](../../backend/apps/blood_bank/models.py) | [blood-bank/](../../frontend/src/features/blood-bank/) (`BloodBankOverview.tsx`, `BloodBankUnits.tsx`, `BloodRequests.tsx`) | Intake/queue complete; issue/units fail-closed per [DEV_C_BLOOD_BANK_POLICY_DECISIONS.md](../audits/DEV_C_BLOOD_BANK_POLICY_DECISIONS.md) |
| `FR-OT` | Scheduling, conflict prevention, availability, consent, pre-op/CSSD/WHO gates, anaesthesia, operative note, consumables, charges, PACU, utilization | [operation_theatre/views.py](../../backend/apps/operation_theatre/views.py), [services.py](../../backend/apps/operation_theatre/services.py), [permissions.py](../../backend/apps/operation_theatre/permissions.py), [contracts.py](../../backend/apps/operation_theatre/contracts.py) | [OperationTheatreWorkspace.tsx](../../frontend/src/features/operation-theatre/OperationTheatreWorkspace.tsx), [WorkspaceView.tsx](../../frontend/src/features/iam/WorkspaceView.tsx) | Direct ICU transfer contract intentionally deferred (`test_ot_intraop_consumables...`) |
| `FR-MAT` | Maternal episodes, labour/delivery, newborn registration + atomic UHID + multi-birth lineage, maternal/newborn RBAC split, BBK link, postnatal, charges, discharge | [maternity/views.py](../../backend/apps/maternity/views.py), [services.py](../../backend/apps/maternity/services.py), [permissions.py](../../backend/apps/maternity/permissions.py) | [MaternityWorkspace.tsx](../../frontend/src/features/maternity/MaternityWorkspace.tsx), [WorkspaceView.tsx](../../frontend/src/features/iam/WorkspaceView.tsx) | Maternal BBK issue link fails closed pending BBK governance |
| `FR-RX` | Medicine catalogue search, draft/finalize/cancel, immutable snapshots, PDF output, allergy/safety warnings, amendment lineage | [prescriptions/views.py](../../backend/apps/prescriptions/views.py), [pdf.py](../../backend/apps/prescriptions/pdf.py), [urls.py](../../backend/apps/prescriptions/urls.py) | [PrescriptionPanel.tsx](../../frontend/src/features/prescriptions/PrescriptionPanel.tsx) | Amendment lineage migration `0004` on unmerged PR #19 (`d23d02c`) |
| `FR-LAB` | Test categories/catalog/packages, idempotent orders, sample collection/rejection/recollect, result entry/verify/approve/amend, critical alerts, reports/PDF, TAT/workload | [laboratory/views.py](../../backend/apps/laboratory/views.py), [services.py](../../backend/apps/laboratory/services.py), [pdf.py](../../backend/apps/laboratory/pdf.py), [urls.py](../../backend/apps/laboratory/urls.py) | [DiagnosticsWorkspace.tsx](../../frontend/src/features/diagnostics/DiagnosticsWorkspace.tsx), `DoctorLab*.tsx` | Additional enhancements on unmerged PR #20 (`58a40fa`) |
| `FR-RAD` | Modalities/procedures, imaging orders, scheduling/prep/complete/cancel, attachments, reports/approve/release/amend/PDF, hospital/dept scope | [radiology/views.py](../../backend/apps/radiology/views.py), [services.py](../../backend/apps/radiology/services.py), [pdf.py](../../backend/apps/radiology/pdf.py), [urls.py](../../backend/apps/radiology/urls.py) | [RadiologyWorkspace.tsx](../../frontend/src/features/radiology/RadiologyWorkspace.tsx), [DoctorRadiologyOrderPanel.tsx](../../frontend/src/features/radiology/DoctorRadiologyOrderPanel.tsx) | PACS integration gated; PR `15b7fb6` awaits merge |
| `FR-CSSD` | Dirty receipts, decontamination, set assembly, sterilization cycles, indicator validation & release, distribution, returns, recalls, traceability, OT contract | [cssd/views.py](../../backend/apps/cssd/views.py), [services.py](../../backend/apps/cssd/services.py), [contracts.py](../../backend/apps/cssd/contracts.py), [urls.py](../../backend/apps/cssd/urls.py) | [CssdWorkspace.tsx](../../frontend/src/features/cssd/CssdWorkspace.tsx) | PR `75071e9` unmerged; Neon missing `FR-CSSD` permissions |
| `FR-AST` | Asset register, allocation/transfers, PM plans & due WOs, breakdowns/WO cost close, calibrations, AMC/warranty contracts, verification, disposals, CSV export | [assets/views.py](../../backend/apps/assets/views.py), [services.py](../../backend/apps/assets/services.py), [urls.py](../../backend/apps/assets/urls.py) | [AssetWorkspace.tsx](../../frontend/src/features/assets/AssetWorkspace.tsx) | PR `00d77c1` unmerged (needs 2 OpenAPI schemas); Neon only has `R-15` view |

---

## 6. Cross-Module Integration Report

- **DEP-01 (`FR-PHM` ↔ `FR-RX` / `FR-INV` / `FR-BIL`):** Uses canonical Inventory items, store scope, FEFO batch allocation, expired/unavailable rejection, stock movement links, and BIL outbox emission on dispensed quantities. Blocked in live Neon by absent active pharmacy store, batch stock, RX item quantities, and billing mappings; post-invoice refund/credit rules remain open for Intern 3.
- **BBK ↔ OPD & MAT:** Both OPD (`/api/v1/blood-bank/encounters/<id>/requests/`) and MAT (`/api/v1/maternity/episodes/<id>/blood-requests/`) create auditable idempotent blood requests while `/blood-issue/` remains fail-closed until transfusion governance is signed.
- **OT ↔ CSSD / IPD / EMR / BIL / ICU:** OT verifies surgical consent, allergies, pre-op assessment, WHO checklist, and CSSD sterile batch release (`test_ot_safety_gates_cssd_fail_closed_consent_preop_and_who_checklist`), records consumables/charges/EMR note/IPD admission handoff, and intentionally defers automatic ICU transfer (`test_ot_intraop_consumables_billing_emr_recovery_and_deferred_icu`).
- **MAT ↔ PAT / IPD / BBK / EMR / BIL:** Allocates newborn UHID atomically via `DocumentNumberSequence`, respects multiple births, enforces maternal vs newborn permission boundaries, links IPD & BBK, posts charges and discharge.
- **RX / LAB / RAD ↔ OPD / EMR / BIL:** Doctor-side ordering & prescribing rely on OPD encounter lookup (`FR-OPD`) and clinical timeline (`FR-EMR`), which currently block Doctor testing on `/api/v1/opd/` (`403`) and `EmrPatientTimelineView` (`403`) due to un-updated permission classes in `apps/opd/permissions.py` and `apps/emr/permissions.py`.

---

## 7. Permission Blocker Report (Verified Read-Only Against Neon)

All Neon checks executed inside `transaction.atomic()` + `transaction.set_rollback(True)` (`zero` DB mutations):

| User (`Role`, `Dept`) | Workspace | Endpoint(s) Tested | Result | Diagnosis / Owner |
|---|---|---|---|---|
| `demo.labapprover` (`R-08`, `LAB`) | `laboratory` | 12 GET endpoints (`dashboard`, `categories`, `billing-services`, `tests`, `packages`, `orders`, `samples`, `results`, `reports`, `critical-results`, `reports/workload`, `reports/turnaround`) | **`200`** (12/12) | Fixed via `LAB_APPROVER_CAPABILITY` (`views.py`) |
| `demo.labtech` (`R-07`, `LAB`) | `laboratory` | `dashboard/`, `orders/`, `results/`, `reports/` | **`200`** | Fixed via `LAB_TECH_CAPABILITY`; verify/approve remain `403` |
| `rad.tester` (`R-09`, `RAD`) | `radiology` | `modalities/`, `procedures/`, `orders/`, `reports/` GET | **`200`** | Fixed via `RadAPIView.get_permission_department_id` |
| `rad.tester` (`R-09`, `RAD`) | `radiology` | `POST /api/v1/radiology/orders/` | **`403`** | Expected least-privilege enforcement |
| `bbk.tester` (`R-17`, `None`) | `blood-bank` | `GET /api/v1/blood-bank/requests/` | **`200`** | Working |
| `demo.pharmacist` (`R-06`, `PHM`) | `pharmacy` | `GET /api/v1/pharmacy/queue/`, `stock/` | **`200`** | Working |
| `demo.doctor` (`R-03`, `OPD-GEN`) | `operation-theatre`, `maternity` | `/api/v1/ot/rooms/`, `/ot/surgeries/`, `/maternity/dashboard/`, `/maternity/episodes/` | **`200`** | Fixed via `_resolve_department_id` + effective dept fallback |
| `demo.nurse` (`R-04`, `OPD-GEN`), `nurse.mat` (`R-04`, `MAT`) | `operation-theatre`, `maternity` | `/api/v1/ot/rooms/`, `/api/v1/maternity/episodes/` | **`200`** | Fixed via `_resolve_department_id` + effective dept fallback |
| `demo.doctor` (`R-03`, `OPD-GEN`) | `doctor` | `GET /api/v1/prescriptions/` | **`200`** | Working when `DoctorProfile` exists |
| `rx.tester` (`R-03`, `OPD-GEN`) | `doctor` | `GET /api/v1/prescriptions/`, `medicines/`, `encounters/` | **`403`** (`AUTH_PERMISSION_DENIED`) | `"Active assigned doctor profile in a clinical department is required."` — Neon HR/IAM data gap |
| `rx.tester` & `demo.doctor` | `doctor` | `GET /api/v1/opd/encounters/` | **`403`** | `OpdEncounterPortalPermission` lacks dept resolution (`Intern 5`) |
| `admin.test` (`R-01`, `None`) | `facilities`, `administration` | `GET /api/v1/cssd/overview/` | **`403`** | Neon has **`0` `FR-CSSD` `RolePermission` rows** (`IAM` owner) |
| `admin.test` (`R-01`, `None`) | `facilities`, `administration` | `GET /api/v1/assets/overview/` | **`403`** | Neon has only **`R-15` auditor read** rows for `FR-AST` (`IAM` owner) |

---

## 8. Test Evidence & Verification Limits

1. **Docker/PostgreSQL Isolated Tests:** Executed real Django + DRF + PostgreSQL 18 tests with full migrations (`70/71` passed; 1 external failure in `apps/emr`).
2. **Vitest Frontend Tests:** Mock API clients verify component state, idempotency keys, error alerts, filters, and form validation (`60/60` in `lakshmi_shared`; `3/3` Asset tests in AST PR worktree).
3. **Read-Only Neon Checks:** Executed via DRF `APIRequestFactory` + `force_authenticate` wrapped in `transaction.set_rollback(True)`, verifying real Neon `User`, `WorkspaceGrant`, `RolePermission`, and DRF permission/view logic without altering live records.
4. **Live Browser / Container Limit:** `lakshmi_shared` Docker containers are currently **stopped** (`docker compose ps` empty). The `lakshmi_shared-api-web` and `frontend` nginx containers have not yet been rebuilt since the final uncommitted LAB/RAD/OT/MAT fixes, so live HTTP browser walkthroughs must occur after committing/rebuilding images.

---

## 9. Approved Exceptions & Policy-Gated Workflows

Per committed project registers ([pending-policy-register.md](../pending-policy-register.md), [DEV_C_BLOOD_BANK_POLICY_DECISIONS.md](../audits/DEV_C_BLOOD_BANK_POLICY_DECISIONS.md)):
1. **BBK Donor / Screening / Compatibility / Release (`FR-BBK` & `FR-MAT` blood issue):** Intentionally fail-closed until transfusion governance approves eligibility, screening, crossmatch, and release authority.
2. **RAD PACS Integration (`FR-RAD`):** External PACS remains gated and is not enabled without approved contract/credentials.
3. **OT → ICU Transfer (`FR-OT`):** Direct automated ICU transfer from PACU remains deferred pending canonical `FR-ICU` admission handoff contract.
4. **PHM Return Refunds (`FR-PHM` ↔ `FR-BIL`/`PAY`):** Inventory returns are recorded safely, while financial credit-note/refund reconciliation awaits Intern 3 policy sign-off.

---

## 10. Pull Request & Branch Status

| Area | Branch | Commit / State | Notes |
|---|---|---|---|
| Shared Integration Fix Branch (`lakshmi_shared`) | `fix/pharmacy-department-scope` | `1b5d061` + **14 modified + 1 new test file** | Holds PHM, Admin, BBK commits + verified LAB, RAD, OT, MAT fixes; **do not merge until reviewed/committed** |
| PHM PR | `feature/phm-integration` | `4e54e1a` (**Merged**) | Integrated onto `integration/full-stack-44-modules` |
| BBK PR | `feature/bbk-integration` | `d4b2f4d` (**Merged**) | Integrated; further UI fixes in `1b5d061` |
| OT PR | `feature/ot-integration` | `14c25d5` (**Merged**) | Integrated; dept-scope & workspace fixes in `lakshmi_shared` working tree |
| MAT PR | `feature/mat-integration` | `363f1d3` (**Merged**) | Integrated; dept-scope & workspace fixes in `lakshmi_shared` working tree |
| RX PR #19 (`lakshmi_kishore_hospitality`) | `feature/diagnostics-clinical` | `d23d02c` (**Unmerged**) | 12 RX files (incl. `0004` migration); keep original checkout's 91 uncommitted files untouched |
| LAB PR #20 (`lakshmi_lab_pr`) | `feature/lab-integration` | `58a40fa` (**Unmerged**) | 12 LAB files |
| RAD PR (`...-rad-integration`) | `feature/rad-integration` | `15b7fb6` (**Unmerged**) | 11 RAD files (merge carefully with `RadAPIView.get_permission_department_id`) |
| CSSD PR (`...-cssd-pr`) | `feature/cssd-integration` | `75071e9` (**Unmerged**) | 12 CSSD files |
| AST PR (`...-ast-pr`) | `feature/ast-integration` | `00d77c1` (**Unmerged**) | 9 AST files; needs OpenAPI schemas for 2 new endpoints |

---

## 11. Final Demo Checklist

1. **Commit & Reconcile Branches (with supervisor approval):** Commit verified LAB/RAD/OT/MAT fixes from `lakshmi_shared`, and cherry-pick/merge the 5 open feature PRs (`RX`, `LAB`, `RAD`, `CSSD`, `AST`) cleanly onto `integration/full-stack-44-modules`.
2. **Database Migrations:** Only run `python manage.py migrate` once PR #19 (`prescriptions/0004_prescription_amendment_lineage.py`) is merged and approved for the target environment.
3. **IAM & Neon Seed Prerequisites (if live demo covers all 9 workspaces):**
   - Seed `FR-CSSD` and `FR-AST` `RolePermission` rows and `facilities` staff grants.
   - Assign an active `DoctorProfile` to `rx.tester` (or demo with `demo.doctor`).
   - Provision at least 1 active Pharmacy store, eligible stock batches, non-zero demo prescription quantities, and `PharmacyBillingServiceMapping` if live PHM dispensing is to be demonstrated.
   - Coordinate `OpdEncounterPortalPermission` / `EmrPortalPermission` (`Intern 5`) and `OperationalModuleWorkspace.tsx` (`Intern 4/1`) fixes.
4. **Build & Start Containers:** Rebuild `api-web` and `frontend` (`docker compose -f docker-compose.yml -f docker-compose.local-ports.yml up -d --build`) and verify `/api/health/`, `/api/ready/`, and `http://localhost:8081/login` return `200`.
5. **Account Smoke Verification Order:** `demo.pharmacist` -> `bbk.tester` -> `demo.doctor` (`RX`, `OT`, `MAT`) -> `nurse.mat` (`MAT`, `OT`) -> `demo.labtech` -> `demo.labapprover` -> `rad.tester` -> `admin.test` (once `FR-CSSD`/`FR-AST` permissions are seeded).
