# FR-OPD Root Cause â€” `doctor.ish` Appointment Visibility

**Branch:** `feature/intern5-opd`
**Code baseline:** `e990960395fb5b67e53b7c9fde9438af82bee155`
**Inspection date:** 2026-12-18
**Scope:** Read-only source and sanitized read-only Neon inspection. No patient fields, credentials, account mutations or permission changes were used.

## Finding

There are **two confirmed causes** for the reported experience, plus an authorization-scope issue that should be addressed before adding a doctor appointment view:

1. **The Doctor portal does not render a future-appointments workspace.** `WorkspaceView` mounts `DoctorWorkspace` for Doctor Overview, Consultations and Patients. It mounts `AppointmentsWorkspace` only under Reception. `DoctorWorkspace` calls `/opd/worklist/` or `/opd/encounters/`; those endpoints return encounters, not pre-check-in appointments. Its manual refresh and websocket invalidation reload the OPD worklist, not appointments.
2. **The live doctor account has no department on its active R-03 assignment.** The linked DoctorProfile and booked Appointment are in `OPD-GEN` at `LKSH`, but the active R-03 role assignment has `department_id = NULL`. Appointment and OPD grants are department-scoped. A read-only permission-source check confirms nullable department assignments do not confer department-wide access. OPD's service-level resolver additionally requires the active Doctor workspace grant's department to equal the DoctorProfile department. The role therefore cannot access the matching appointment department and cannot resolve the doctor-scoped OPD context.
3. **A future appointment list must be doctor-bound on the backend.** `GET /api/v1/appointments/` accepts a client-supplied optional `doctor_id`, but its queryset scopes an R-03 caller to the grant's department and then trusts the optional filter; it does not bind the ID to the authenticated caller's DoctorProfile. With a correctly scoped department grant, omitting the filter can return appointments for every doctor in that department, and a caller can request another doctor ID in that department. This is a code-backed scope gap if the intended permission is doctor-specific. Do not expose a new view until the API enforces the intended caller-profile boundary.

## Read-only Neon evidence

Read queries were executed in a `SET TRANSACTION READ ONLY` transaction using the existing Neon-connected backend container. Only account/role/profile/department status and aggregate appointment/encounter/queue data were selected; no patient fields, passwords, tokens, or full connection strings were queried or printed.

| Check | Observed result |
|---|---|
| IAM account | `doctor.ish` exists; `is_active=true`; `account_state=active`. |
| Active role | R-03. The active role assignment has no department (`department_id=NULL`). |
| Workspace access | Active Doctor workspace grant exists; other active grants are not relevant to this workflow. |
| Role permissions | R-03 has Department-scoped `FR-APT:appointment:view` and `FR-OPD:encounter:view/create/update` bindings. Those bindings do not supply a missing department assignment. |
| DoctorProfile | One linked profile exists, `is_available_for_booking=true`, department `OPD-GEN`, hospital `LKSH`. |
| Appointment | One appointment exists for the linked profile, status `confirmed`, date 2026-12-18, 09:45â€“10:00 IST. Both `Appointment.doctor_id` and appointment department match the linked DoctorProfile. At observation time (16:57 IST), this slot had elapsed. No patient details were selected. |
| Consultation handoff | No OPD Encounter or QueueToken existed for the profile at observation time. |

This verifies the persisted booking's doctor/profile/dept linkage, but does not prove it is the exact booking described in the user's earlier manual session. No browser/API login as `doctor.ish` was attempted; no access was available or necessary for the read-only row/count check.

## API and state distinction

| State | Existing contract/UI | Expected visibility |
|---|---|---|
| Confirmed, before check-in | APT `GET /api/v1/appointments/` can list appointments for Reception; endpoint permits Doctor role but requires department-scoped permission. No Doctor frontend component calls it. | The assigned doctor should have a separate future-appointment list if this is an approved workflow. This is currently missing. |
| Checked in | APT check-in creates/links a QueueToken and canonical OPD Encounter. | Reception sees operational queue state; the assigned doctor sees the consultation after the active doctor scope is valid. |
| OPD-ready encounter | `GET /api/v1/opd/worklist/` returns draft/in-progress assigned-doctor encounters. | `doctor.ish` currently cannot resolve the assigned-department context because its grant department is NULL while the profile/appointment department is `OPD-GEN`. |

The observed appointment had not been checked in: it remained `confirmed`, with no linked encounter or queue token. Therefore its absence from the OPD worklist is expected. Its absence from a Doctor future-appointments panel is not expected product behavior if that capability is required, because such a panel is not implemented.

## Source paths checked against the correction

- `frontend/src/features/iam/WorkspaceView.tsx`: Doctor Overview/Consultations/Patients render `DoctorWorkspace`; Reception's Appointments workspace is unchanged.
- `frontend/src/features/opd/DoctorWorkspace.tsx`: the Doctor Overview now fetches upcoming appointments through `listAppointmentsApi`, displays confirmed future bookings separately, and retains the OPD consultation worklist. Appointment changes trigger refresh when events are delivered; a manual refresh and 30-second fallback are also available.
- `frontend/src/features/appointments/api.ts`: `listAppointmentsApi` calls the live `/appointments/` API; the new panel uses `status=confirmed`, `ordering=start_at`.
- `backend/apps/appointments/views.py::AppointmentCollectionView.get_permission_department_id`: for an R-03 active session, permission department is derived from the authenticated user's DoctorProfile, not caller-supplied department.
- `backend/apps/appointments/services.py::list_appointments_queryset`: R-03 access requires the active Doctor workspace grant, active user/session (central IAM), existing profile, exact active clinical department match and active hospital. List results filter on the caller's DoctorProfile and department. A different requested doctor ID and a same-department appointment detail belonging to a peer are denied and audited. Reception remains hospital-scoped.
- `backend/apps/appointments/tests.py::test_rbac_department_isolation_and_unauthenticated_denials`: new regression assertions cover same-department colleague list exclusion/detail denial, explicit different doctor ID denial/audit, NULL and mismatched department denial, and inactive account denial. The test has not yet run in this environment.
- `backend/apps/iam/services.py::active_grants_for_user` and `has_scoped_permission`: central checks continue to enforce active user, role, grant, workspace and effective permission; no IAM permission was changed.

## Nursing path

The APT check-in â†’ Nursing worklist â†’ vital recording â†’ Doctor encounter visibility contract exists:

1. Appointment check-in links a canonical Encounter and QueueToken.
2. `apps.nursing.services.list_nursing_worklist` reads draft/in-progress encounters for the authorized R-04 department and presents linked appointment/queue/assigned-doctor/assessment context.
3. Nursing assessment creation binds the assessment to `encounter_id`, derives patient and department from Encounter, and rejects supplied mismatched patient context. Completed handoff is explicit.
4. `GET /api/v1/nursing/assessments/?encounter_id=...` is available for authorized assigned R-03 doctors and exposes completed assessments, not drafts.
5. `DoctorWorkspace` loads by the selected encounter ID, filters the returned items to that ID and refreshes on `nursing.assessment.completed`.

Focused verification performed for this addendum:

- Backend `test_nursing_worklist_rbac_isolation_and_context_validation` and `test_nursing_draft_vitals_nulls_validation_completion_immutability_and_handoff`: **2 passed** against isolated local PostgreSQL. The first attempt errored during setup because PostgreSQL was still starting; after `pg_isready` reported healthy, the same command passed. No application or database data outside the test database was touched.
- Frontend `DoctorWorkspace.test.tsx -t "nursing.assessment.completed"`: **1 passed, 5 skipped**, verifying the completion event refreshes selected encounter vitals and EMR history.

These tests verify the Nursing handoff using test fixtures, not the live `doctor.ish` account. The current IAM department mismatch still blocks that particular doctor from the doctor-scoped integration until the account owner corrects its approved scope.

## Remaining blockers after local correction

| Item | Current state | Owner / next step |
|---|---|---|
| `doctor.ish` department assignment | Account has NULL department; unchanged. Administration UI can inspect but not edit an existing assignment. | Authorized administrator to create department-scoped R-03 assignment for approved `OPD-GEN`, grant Doctor workspace, verify, then revoke NULL assignment; use manual procedure below. |
| IAM future provisioning mismatch | Department is optional at staff creation and IAM permits NULL R-03; DoctorProfile creation accepts this NULL assignment. | Intern 4 to add R-03 department requirement and ensure IAM role department matches DoctorProfile department. No IAM code changed here. |
| Backend integration tests, Django checks, OpenAPI | Regression test was added but test execution is blocked by missing backend dependencies and unavailable Docker engine access. | Run on a provisioned isolated backend environment with local PostgreSQL; never Neon. |
| Manual acceptance | Browser/UAT not run. | User/product owner to follow procedure below in an approved non-production environment. |
| Other original FR-OPD gaps | Referral, admission recommendation, certificates, structured follow-up, lab order UI, procedure recording and summary printing remain as classified in `FR_OPD_CODE_LEVEL_INSPECTION.md` / `FR_OPD_PENDING_TASKS.md`. | Intern 5 plus the identified Intern 1/2 owners for supported integrations; preserve module boundaries. |

## Source-document allocation context

The hospital BRD/FRD/SRS section 14 lists a â€œDoctor consultation dashboardâ€ and requires an authorized doctor to complete a consultation, prescription, investigations and a consultation summary. It does not expressly define a separate pre-check-in appointment-list requirement. The revised Intern 5 allocation (revision 2, page 13) separately says APT is connected and its verification includes slot availability, approval, rescheduling, cancellations and check-in; its â€œDone whenâ€ criterion is â€œBook/reschedule without overlapping slots; assigned doctor sees changes after refresh.â€ The cross-intern assignment (page 14) says to check PAT â†’ APT â†’ QUE â†’ OPD and the refreshed doctor workspace. Therefore, pre-check-in appointment visibility is a revised allocation acceptance gap (APT / cross-module), not an invented FR-OPD functional bullet. The user's current task additionally directs investigation of that report; it does not authorize changing accounts or permissions. The account department mismatch remains an administrator-owned configuration issue.

## Administration/IAM provisioning verification

The existing Administration UI path is **Administration â†’ Accounts â†’ expand account list â†’ find `doctor.ish` â†’ Manage access**. It displays account state, active roles and department name; a NULL assignment appears as â€œHospital-wide access.â€ The account detail UI allows profile edits, account activation/deactivation, role grants without a department selector, and workspace grant/revocation. It has no edit action for an existing role assignment's department. Therefore there is no complete UI-only correction path for this existing account.

The supported IAM contracts can correct this without broadening permissions: read `GET /api/v1/iam/users/{user_id}/roles/`; create a new R-03 assignment with `POST /api/v1/iam/users/{user_id}/roles/` and the approved active `OPD-GEN` `department_id`; grant the existing Doctor workspace using `POST /api/v1/iam/users/{user_id}/roles/{new_user_role_id}/workspaces/`; verify the new assignment and grant; then revoke the old NULL-department assignment using `DELETE /api/v1/iam/users/{user_id}/roles/{old_user_role_id}/`. This is an authorized administrator action and was **not performed**. The doctor should sign in again/select the active Doctor grant after the change. Use the IAM role and workspace catalog APIs to resolve IDs; do not infer them from names in a client request.

Future provisioning can produce the same mismatch. `AdministrationWorkspace` offers optional department selection and submits a role with `department_id: null` when none is selected; `UserCreateSerializer` accepts omitted/null `department_id`. Separately, DoctorProfile creation currently permits an active R-03 assignment whose department is NULL (`_user_has_active_r03_role` allows `department__isnull=True`), so a user can end up with a DoctorProfile in `OPD-GEN` and a hospital-wide R-03 assignment. The role/department selection does not cross-validate against the later DoctorProfile department. This is an **Intern 4-owned IAM provisioning/UI validation defect**, with an APT-side profile eligibility gap; no IAM or DoctorProfile provisioning code was modified in this correction. Proposed owner action: require a clinical department for an R-03 staff account and validate exact equality with its DoctorProfile department before the profile becomes usable. Existing API correction now denies list reads unless the authenticated profile department equals the active grant department.

## Local correction implemented

`GET /api/v1/appointments/` and appointment detail reads now resolve an R-03 caller's own DoctorProfile and requires the active Doctor workspace grant and active matching clinical department/hospital. Results are constrained by `doctor_id=DoctorProfile.id`; supplying another doctor ID, including a colleague in the same department, is denied and audited. A missing profile, NULL/mismatched department assignment, or inactive department/hospital is denied. Reception's hospital-scoped access and appointment write flows are unchanged.

Doctor Overview now contains a separate **Upcoming Appointments** panel using the live Appointment API with `status=confirmed`; it renders patient name/UHID, appointment date/time, department and an explicit â€œconfirmed Â· awaiting check-inâ€ label. It has loading, empty and error/retry states, manual refresh, event-driven refresh, and a 30-second refresh fallback. The existing OPD worklist remains unchanged and is labeled as checked-in/walk-in consultations; check-in continues to link the canonical appointment, patient, queue token and OPD encounter.


## Verification outcome

Frontend: 9 DoctorWorkspace tests passed; the selected PAT/APT/QUE/OPD frontend regression set passed 19 tests. Targeted ESLint, TypeScript/Vite production build and Python syntax compilation passed. Backend tests and Django/OpenAPI checks could not run: host Python has no pytest/Django/Celery dependencies and Docker engine access was denied. The local PostgreSQL listener was confirmed on loopback; `DATABASE_URL` was unset, so no remote database was configured for tests. No shared Neon operation occurred. Backend API authorization tests were added but remain unexecuted.



## Manual verification procedure after administrator correction

Use an approved non-production environment and synthetic records:

1. In **Administration → Accounts → Manage access**, verify `doctor.ish` is active, R-03 shows the approved `OPD-GEN` department, and Doctor workspace access is active. The previously observed booking has passed, so use a future synthetic appointment for display verification.
2. Sign out and back in as `doctor.ish`, select Doctor workspace, then open **Doctor → Overview**. Confirm the booking appears under **Upcoming Appointments** with patient name/UHID, date/time, department and “Confirmed · awaiting check-in.” Refresh after a Reception booking change and confirm it updates.
3. In the test environment, check in that same appointment from Reception. Verify it disappears from Upcoming Appointments and appears in the OPD Consultation Worklist with the same patient and appointment; verify only one queue token and one canonical encounter exist.
4. Complete a Nursing assessment for that encounter. Return to the selected Doctor encounter and verify the completed vitals appear in **Nursing Vitals & Handoff** for that encounter only.
5. Use a second synthetic doctor in the same department to verify the booking is absent. Request the first doctor's profile ID explicitly and confirm API denial; also verify cross-department/hospital denial and audit events.

Do not create or modify shared Neon appointments or patient records to perform these write scenarios. The live account correction itself has not been performed by this implementation.

## Backend verification addendum — 2026-12-18

This addendum supersedes earlier statements that Docker/backend checks were unavailable. Docker Engine 29.10.1 was available through the approved elevated Docker execution path; the managed shell identity alone lacked named-pipe/config access. Backend verification used `nextcare-intern5-rebase-test`, read-only checkout mounts, `config.settings.test`, empty `DATABASE_URL`, and an internal-only Docker network attached only to local Compose PostgreSQL (`db` / pytest database `test_nextcare_dev`). No Neon connection was possible from that runner.

- New appointment authorization regression: **1 passed**. It covers DoctorProfile and active Doctor grant resolution, department/hospital matching, NULL/mismatched department and inactive-account denial, colleague list/detail isolation in the same department, alternate requested doctor ID denial/audit, and own-profile reads.
- Combined PAT/APT/QUE/OPD/Nursing regression: **82 passed, 1 failed**. The lone failure was an older OPD test expecting a same-department doctor to read another doctor's appointment. The test expectation was updated to the required owner-only appointment access; operational queue department visibility remains allowed. The corrected affected test then passed (**1 passed**). A complete combined rerun after this assertion-only test update was not performed.
- Django system check, migration consistency dry-run, and OpenAPI validation passed. Focused frontend tests passed (**4 files / 19 tests**); targeted ESLint passed; production build and its `tsc -b` step passed with the existing Vite large-chunk warning.

For exact invocation, the safe database boundary and detailed results, see `FR_OPD_CODE_LEVEL_INSPECTION.md`. For the account owner action and validation/rollback criteria, see [`FR_OPD_IAM_OWNER_HANDOFF.md`](FR_OPD_IAM_OWNER_HANDOFF.md). The doctor account remains unchanged; browser and manual UAT remain outstanding.

## Final full backend regression result — 2026-12-18

The complete PAT/APT/QUE/OPD/Nursing backend suite passed after correction: **83 passed, 0 failed in 608.09s** using the approved image and isolated local PostgreSQL. `DATABASE_URL` was explicitly empty; Django resolved to PostgreSQL host `db` and pytest database `test_nextcare_dev` on an internal-only network. Neon was not reachable. The test assertion keeps department-scoped operational queue visibility and requires doctor-specific appointment lists/details, including same-department peer isolation. The local PostgreSQL service was stopped afterward; the persistent project volume remains. No live account or database row was changed.
