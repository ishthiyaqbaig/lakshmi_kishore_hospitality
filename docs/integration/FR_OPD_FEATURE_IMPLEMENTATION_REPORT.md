# FR-OPD Remaining Feature Implementation and Verification

**Branch:** `feature/intern5-opd`
**Baseline:** `e990960395fb5b67e53b7c9fde9438af82bee155`
**Verdict:** **OPD-owned supported features implemented and regression-tested at code level; full FR-OPD remains partially implemented pending an approved procedure contract, cross-module acceptance and browser/UAT.**

## Scope and source

This phase implemented missing Doctor Dashboard integrations using existing OPD contracts and the existing Intern 2 Laboratory order panel. The source FR-OPD contains 17 functional statements, but no individual FR-OPD-01 through FR-OPD-17 IDs; row numbers below are traceability indexes. No IAM, Administration, Nursing, Laboratory, IPD or shared storage business logic was changed. No migration, shared Neon operation, commit, push or merge was performed.

The full requirement wording and prior evidence remain in [FR_OPD_CODE_LEVEL_INSPECTION.md](FR_OPD_CODE_LEVEL_INSPECTION.md). The pending task register has a current implementation addendum in [FR_OPD_PENDING_TASKS.md](FR_OPD_PENDING_TASKS.md).

## Implemented features

- Added `DoctorOpdActionsPanel` to the selected encounter workspace with referral target discovery; encounter referrals; incoming referral acknowledgement/completion; referral cancellation; admission recommendation create/list/cancel; structured follow-up plan load/save; certificate create/list/cancel/private PDF download; and authorized consultation-summary PDF download.
- Reused the existing `DoctorLabOrderPanel` with the selected canonical encounter and patient identifiers. New OPD actions call live APIs; LAB order actions are disabled in mock mode.
- Preserved existing consultation worklist, Upcoming Appointments, clinical panels, nursing handoff and Radiology order UI.
- Improved OPD referral target filtering so only active targets in the caller's hospital are offered. Cross-hospital referral, admission recommendation and follow-up department targets are denied and audited.
- Preserved legacy free-text follow-up while connecting the structured plan. Updating the plan no longer duplicates its summary in the free-text encounter field.
- The admission recommendation UI explicitly explains that it sends the approved IPD handoff and does not itself create an admission.
- No procedure-recording API/model/catalog is present in the approved OPD contracts found in scope. No invented procedure persistence was introduced.

## Verification results

| Check | Result |
|---|---|
| PAT/APT/QUE/OPD/Nursing isolated backend regression | **83 passed, 0 failed** in 743.50 seconds. Command: `python -m pytest --reuse-db apps/patients apps/appointments apps/opd apps/nursing -q`. |
| Backend database isolation | Approved test image; `config.settings.test`; `DATABASE_URL` explicitly empty; PostgreSQL service `db`; pytest DB `test_nextcare_dev`; runner on internal-only `nextcare-intern5-opd-test` network. Neon was not reachable from the runner. |
| Focused frontend regression | **5 files, 27 tests passed**. Command: `npm run test -- --run src/features/opd/DoctorWorkspace.test.tsx src/features/opd/DoctorOpdActionsPanel.test.tsx src/features/appointments/AppointmentsWorkspace.test.tsx src/features/queue/QueueWorkspace.test.tsx src/features/patients/PatientRegistrationForm.test.tsx`. |
| Targeted ESLint | Passed for `DoctorWorkspace.tsx`, its test, `DoctorOpdActionsPanel.tsx`, its test, `api.ts` and `types.ts`. |
| Django system check | `python manage.py check` — passed, no issues. |
| Migration consistency | `python manage.py makemigrations --check --dry-run` — passed, no changes detected. No migration was created. |
| OpenAPI validation | `python manage.py spectacular --validate --fail-on-warn --file /tmp/opd-openapi.yaml` — exit code 0. The generated schema was confined to the disposable runner. |
| Frontend production build | `npm run build` — passed, including TypeScript. Vite emitted a large-chunk advisory for the 1,537.59 kB minified JS bundle. |
| Diff hygiene | `git diff --check` — passed before documentation updates; will be rechecked with final status. |

The 83 backend cases include the doctor appointment authorization correction, PAT registration, APT booking/rescheduling/cancellation, QUE check-in/token behavior, OPD encounter persistence and Nursing handoff. The OPD referral, admission recommendation, follow-up, certificate and summary PDF regressions are included in the run. The new frontend component tests cover referral create/acknowledgement, admission recommendation creation, follow-up plan save, error/empty behavior, and canonical patient/encounter IDs passed to the existing LAB panel.

After testing, local PostgreSQL was stopped and its persistent Compose volume was retained. The temporary internal test network was removed. No patient data or credentials were included in reports.

## Current traceability for the 17 original statements

| # | Original requirement wording | Current implementation and status | Remaining gap |
|---:|---|---|---|
| 1 | Doctor consultation dashboard. | Existing worklist plus separate upcoming appointments and encounter action panel; **implemented and tested at code level**. | Manual browser acceptance; `doctor.ish` still needs the separate authorized department assignment correction. |
| 2 | Patient visit history. | Existing Encounter History panel reads EMR history; **integrated at code level**. | Manual acceptance and EMR integration runtime confirmation. |
| 3 | Chief complaint recording. | Encounter reason/chief complaint remains editable through the allowlisted OPD encounter API; **implemented and backend-regression-tested**. | Manual acceptance. |
| 4 | Medical history. | Existing EMR history panel; **integrated at code level**. | Scope and visual acceptance in browser. |
| 5 | Allergy information. | Existing EMR allergy panel and API; **integrated at code level**. | Manual acceptance. |
| 6 | Vital signs. | Existing encounter-scoped Nursing assessments shown to assigned doctor; **integration regression-tested**. | Manual acceptance. |
| 7 | Clinical examination findings. | Existing EMR Objective/Examination note flow; **integrated at code level**. | Manual acceptance. |
| 8 | Provisional and final diagnosis. | Existing EMR ClinicalDiagnosis workflow; **integrated at code level**. | Manual acceptance. |
| 9 | Clinical notes. | Existing structured note save/finalize/amend flow; **integrated at code level**. | Manual acceptance. |
| 10 | Investigation ordering. | Existing Radiology panel plus reused live Intern 2 Laboratory panel; **frontend integrated and OPD component-tested**. | Dedicated LAB owner/backend workflow acceptance remains outstanding. |
| 11 | Digital prescription. | Existing encounter-linked prescription UI/API; **integrated at code level**. | Manual acceptance. |
| 12 | Procedure recording. | No approved OPD procedure model, endpoint, or catalog found; **not implemented**. | Requires an owner-approved procedure contract, data fields, permissions, patient/encounter linkage, audit and downstream implications. |
| 13 | Referral to another specialist. | Create/list/cancel and incoming acknowledge/complete connected to existing audited/idempotent OPD APIs; cross-hospital access guarded; **backend and frontend regression-tested**. | Manual receiving-doctor workflow acceptance. |
| 14 | Admission recommendation. | Create/list/cancel connected to existing OPD recommendation/outbox; **backend and frontend regression-tested**. | Intern 1 must accept/verify the existing IPD receiving handoff. This does not itself admit the patient. |
| 15 | Follow-up instructions. | Existing free text preserved; structured plan read/save connected with hospital-scoped validation; **backend and frontend regression-tested**. | Manual clinical acceptance. |
| 16 | Medical certificate generation. | Create/list/cancel/private PDF download connected to existing authorized API; **backend and frontend regression-tested**. | Manual authorized/unauthorized PDF acceptance. |
| 17 | Consultation summary printing. | Existing authorized summary PDF connected to download action; **backend and frontend code-level tested**. | Print layout and browser acceptance. |

## Remaining blockers and acceptance

1. **Procedure recording (FR-OPD row 12):** blocked by the absence of a canonical approved service/API and the associated clinical data, permission, audit and downstream ownership contract. This is the only original functional bullet not safely implementable from existing OPD contracts.
2. **Laboratory:** OPD now calls the existing Intern 2 panel/API. Dedicated LAB-side regression and owner acceptance of an order launched from OPD remain pending; LAB code was not modified.
3. **Admission handoff:** OPD persists the recommendation and emits its existing outbox event. Intern 1/IPD must confirm receiver-side acceptance and identity continuity.
4. **Browser/UAT:** no browser automation or manual acceptance was performed.
5. **doctor.ish:** own-doctor authorization is intentionally department-scoped; the existing account's department mismatch still requires the authorized Administration/IAM owner action documented in `FR_OPD_IAM_OWNER_HANDOFF.md`. No live account was changed.

## Changed files

Application and tests:

- `backend/apps/opd/consultation_services.py`
- `backend/apps/opd/test_opd_consultation.py`
- `frontend/src/features/opd/DoctorOpdActionsPanel.tsx` (new)
- `frontend/src/features/opd/DoctorOpdActionsPanel.test.tsx` (new)
- `frontend/src/features/opd/DoctorWorkspace.tsx`
- `frontend/src/features/opd/api.ts`
- `frontend/src/features/opd/types.ts`

Documentation:

- `docs/integration/FR_OPD_CODE_LEVEL_INSPECTION.md`
- `docs/integration/FR_OPD_PENDING_TASKS.md`
- `docs/integration/FR_OPD_FEATURE_IMPLEMENTATION_REPORT.md` (this report)

Pre-existing changes from the earlier appointment visibility correction remain in `backend/apps/appointments/services.py`, `backend/apps/appointments/views.py`, `backend/apps/appointments/tests.py`, `backend/apps/opd/tests.py`, and `frontend/src/features/opd/DoctorWorkspace.test.tsx`. They were preserved and included in verification; they are not new changes from this feature phase.

The intentional deletion `docs/design/nextcare_v4_revised.html` and untracked `.vite-cache/` are preserved. No commit, push, merge, Neon operation, IAM/Administration/Nursing/LAB/IPD implementation, or OPD browser test was performed.
