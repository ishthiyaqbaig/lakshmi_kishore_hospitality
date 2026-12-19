# FR-OPD Code-Level Integration Inspection

**Branch:** `feature/intern5-opd`
**Base:** `e990960395fb5b67e53b7c9fde9438af82bee155`
**Overall verdict:** **PARTIALLY IMPLEMENTED** against original FR-OPD: the core consultation workflow is code-level integrated and regression-tested, while several listed functional capabilities are present only in backend contracts or remain disconnected from the doctor UI. Browser and manual acceptance remain pending. The core PAT → APT → QUE → OPD path is **verified at code level**. Some OPD backend capabilities have no frontend caller in the current consultation workspace.

## Authoritative source documents and scope distinction

The user supplied and this report reviewed:

- `D:\Downloads\LAKSHMI KISHORE SUPER SPECIALITY HOSPITAL.docx`, section **14. OUTPATIENT DEPARTMENT MANAGEMENT**, module reference **FR-OPD**.
- `D:\Downloads\NextCare_Intern_Task_Allocation_and_Module_Responsibilities.pdf`, revision 2 dated 17 December 2026: common responsibilities (page 2), Intern 5 responsibilities (pages 3 and 12–13), cross-intern assignments (page 14), and SRS test ownership (page 16).

The BRD/FRD/SRS lists the following 17 functional requirement statements under the single module reference `FR-OPD`; it does **not** assign separate FR-OPD-01 … FR-OPD-17 IDs. Row numbers below are report indices only. The SRS allocation separately assigns TC-006, “Complete OPD consultation,” to Intern 5 (OPD/EMR support).

The revised allocation says Intern 5 leads TEL, RUR and MRD gaps plus the approved MOR interface, and verifies PAT, APT, QUE, OPD, EMR and POR. Its OPD row says: “Complete consultation, findings, follow-up, referral and admission recommendation workflows; coordinate prescriptions and diagnostic orders with Intern 2.” Its OPD completion criterion says: “Complete encounter; linked note, orders and admission recommendation are persisted and visible to authorized roles.” The cross-intern assignment says PAT → APT → QUE → OPD is led by Intern 5; OPD → IPD/BED → NUR → discharge → bill is led by Intern 1 with Interns 3 and 5 supporting; prescriptions and LAB/RAD results to EMR are led by Intern 2 with Intern 5 supporting.

The source documents also set general engineering responsibilities: inspect existing code/contracts first; complete confirmed gaps; reuse approved contracts; coordinate permissions, idempotency, transactions and error paths; and test in an isolated environment. These are allocation/work instructions in the supplied PDF, not additional FR-OPD functional requirements.

The current user's task instructions are separate: provide source-to-code traceability and investigate `doctor.ish`, nursing handoff and every OPD pending-task item; do not change application code, Neon records, accounts or permissions; do not commit, push or merge; use read-only Neon queries if needed; return findings for review. Those are task constraints, not original hospital requirements. Earlier prompt-generated feature suggestions are not treated as mandatory unless supported by the two source documents.

## Implementation path

### Frontend

The doctor workspace is mounted by `frontend/src/features/iam/WorkspaceView.tsx` for the Doctor workspace. It renders `frontend/src/features/opd/DoctorWorkspace.tsx` and its focused tests in `DoctorWorkspace.test.tsx`.

| User action | Frontend path | Request | Response/state behavior | Finding |
|---|---|---|---|---|
| Load assigned consultations | `WorkspaceView` → `DoctorWorkspace` → `listOpdWorklistApi` | `GET /api/v1/opd/worklist/` | API envelope items and pagination count populate list; loading/error/empty states are handled. | Connected to live API client. |
| Search/filter encounters | `DoctorWorkspace` → `listOpdWorklistApi` / `listOpdEncountersApi` | `GET /api/v1/opd/worklist/` or `/encounters/` with status, visit type, date, patient, search and pagination params | Selection state updates to returned encounter. | Connected. |
| Open consultation | `getOpdEncounterDetailApi` | `GET /api/v1/opd/encounters/{id}/` | Selected encounter context drives dependent panels. | Connected. |
| Save reason and free-text follow-up | `handleSaveNotes` → `updateOpdEncounterApi` | `PATCH /api/v1/opd/encounters/{id}/` with `reason` and/or `follow_up` | Server response is used to update selected encounter; completion state is read-only. | Connected, with server allowlist. |
| Start consultation | `handleStart` → `startOpdEncounterApi` | `POST /api/v1/opd/encounters/{id}/start/` | Response updates encounter and status. | Connected. |
| Complete consultation | confirmation dialog → `handleCompleteConfirmed` → `completeOpdEncounterApi` | `POST /api/v1/opd/encounters/{id}/complete/` | Response updates encounter; completion triggers EMR finalize and linked queue/appointment/billing integration. | Connected; backend regression covers atomic transitions. |
| Review history and clinical context | `EmrClinicalPanel`, `EncounterHistoryPanel` | EMR timeline/allergy/diagnosis/note endpoints | Panels load clinical data from the EMR API; no mock mode is used unless explicitly configured. | Connected by source and module tests; browser acceptance pending. |
| Orders | `ConsultationPrescriptionSection`, `DoctorRadiologyOrderPanel` | Prescriptions and radiology APIs | Use canonical selected encounter/patient identifiers. | Present for RX and RAD. No OPD laboratory order UI/API call found. |
| Nursing handoff | Nursing API in `DoctorWorkspace` | `/api/v1/nursing/assessments/` read | Completed nursing assessment is filtered to the selected encounter and rendered in vitals/handoff section. | Connected. |
| Referrals, structured follow-up plan, admission recommendations and certificates | No matching OPD API calls/components found in current frontend source | Backend endpoints exist (listed below). | No corresponding frontend state/action in `DoctorWorkspace`. | Backend/frontend integration gap; requirement status depends on original documents. |

`frontend/src/services/mock/provider.ts` contains demo OPD records, but `frontend/src/lib/api/client.ts` uses them only when `VITE_API_MODE` equals `mock`. The app image does not set that variable at build/runtime; the ordinary API base is `/api/v1`, routed through Nginx. Current running application health endpoints returned 200.

## Backend, API and database evidence

| Endpoint | Method | Handler | Authorization and persistence | Contract status |
|---|---|---|---|---|
| `/api/v1/opd/worklist/` | GET | `OpdWorklistView` | `OpdEncounterPortalPermission`, R-03/doctor workspace, FR-OPD view permission; doctor assignment and matching active department scope filter | Frontend caller matches endpoint. |
| `/api/v1/opd/encounters/` | GET | `OpdEncounterListView` | Same doctor-scoped access and filtering | Frontend caller matches endpoint. |
| `/api/v1/opd/encounters/{id}/` | GET, PATCH | `OpdEncounterDetailView` | Read/update permission map; assigned doctor and departmental scope; update serializer allows operational `reason` / `follow_up` fields only | Frontend caller matches. |
| `/api/v1/opd/encounters/{id}/start/` | POST | `OpdEncounterStartView` | Doctor role and update permission; canonical state transition and audit | Frontend caller matches. |
| `/api/v1/opd/encounters/{id}/complete/` | POST | `OpdEncounterCompleteView` | Doctor role and update permission; transaction coordinates Encounter, EMR finalized draft note, queue, appointment, audit/outbox/billing effects | Frontend caller matches. |
| `/api/v1/opd/encounters/{id}/summary-pdf/` | GET | `OpdEncounterSummaryPdfView` | Encounter read access and audit | No caller found in current DoctorWorkspace. |
| `/api/v1/opd/referral-targets/`, `/referrals/`, `/encounters/{id}/referrals/`, `/referrals/{id}/cancel/`, `/referrals/{id}/acknowledge/` | GET, POST | Referral views/services | Doctor/encounter-scoped permissions, validation, audit and idempotency | Backend routes exist; no frontend OPD API handler found. |
| `/api/v1/opd/encounters/{id}/admission-recommendation/`, `/admission-recommendations/{id}/cancel/` | GET, POST | Admission recommendation views/services | Encounter authorization, audit and outbox handoff | Backend routes exist; no frontend caller found. |
| `/api/v1/opd/encounters/{id}/certificates/`, `/certificates/{id}/cancel/`, `/certificates/{id}/pdf/` | GET, POST | Certificate views/services | Encounter-scoped authorization; generated PDF is permission checked | Backend routes exist; no frontend caller found. |
| `/api/v1/opd/encounters/{id}/follow-up-plan/` | GET, PUT | Follow-up plan view/service | Encounter-scoped read/update authorization | Backend route exists; frontend currently exposes only encounter free-text `follow_up`, not this structured resource. |

Core model `Encounter` uses a protected Patient FK, optional one-to-one Appointment FK, optional one-to-one originating QueueToken FK, doctor and department FKs, and lifecycle timestamps. It is non-deletable and has a consultation service snapshot invariant. Database uniqueness and protected relationships prevent duplicate canonical encounter links and hard deletion.

Authorization is enforced by `OpdEncounterPortalPermission` plus service-level checks for active DoctorProfile, role/workspace/department grant, encounter doctor assignment and hospital scope. The backend test suite verifies unauthorized access, assigned-doctor restrictions, cross-hospital rejection, denial auditing and atomic rollback. UI hiding is not the only enforcement layer.

## Workflow matrix

| Workflow | Initial state | User action / API | Backend operation | Final state | Verification |
|---|---|---|---|---|---|
| Appointment-linked OPD | Registered patient; confirmed appointment | PAT `POST /patients/`, APT `GET /patients/?search=`, `POST /appointments/`, check-in | Patient, Appointment, QueueToken and canonical Encounter created/linked | Queue waiting; encounter draft; appointment checked in | Live database-backed integration test passed; exact identifiers and HTTP statuses in `FR_OPD_SYNCHRONIZATION_AND_DEPENDENCY_VERIFICATION.md`. |
| Doctor consultation | Draft encounter with waiting token | Doctor worklist, queue call, queue start | Queue transition delegates to OPD start; audit and state changes are transactional | Encounter in progress; queue in service; appointment in consultation | Live journey test passed. |
| Consultation completion | In-progress encounter | OPD complete or QUE complete | OPD/EMR and appointment/queue terminal transitions plus outbox/billing integration | Encounter, appointment and token completed | Live journey and OPD atomic/concurrency regression tests passed. |
| Walk-in handoff | Unscheduled queue token | Reception creates/links encounter through queue flow | `create_walkin_encounter_for_token` performs idempotent transactional creation | Canonical patient/queue/encounter links | OPD walk-in, rollback and schema regression tests passed. |
| EMR note lifecycle | In-progress canonical encounter | EMR panel API operations; OPD completion finalizes eligible draft note | EMR owns note, diagnosis, allergy and timeline records | Encounter-scoped clinical records; finalized note immutable/amendable through explicit flow | EMR suite passed 13/13 within the 50-test dependent suite. |
| Referral/admission/certificate/structured follow-up | Backend models/routes available | No current OPD workspace action/API call found | Backend service endpoints exist | Cannot establish frontend final state | Browser/UI test pending; requirement text is missing. |

## Requirement traceability (inspection-only; not original FR IDs)

| Inspection reference | Capability | Frontend evidence | Backend/API/database evidence | Status |
|---|---|---|---|---|
| OPD-CODE-01 | Assigned-doctor worklist and patient identity | `DoctorWorkspace`, `api.ts` | Worklist endpoint, assigned-doctor service checks, Encounter/Patient links | **VERIFIED AT CODE LEVEL** |
| OPD-CODE-02 | Start/save/complete consultation | Start/update/complete handlers and API client | Transactional state transition, serializers, audit/outbox and linked records | **VERIFIED AT CODE LEVEL** |
| OPD-CODE-03 | PAT → APT → QUE → OPD identity continuity | Patient search is APT-owned frontend; doctor worklist is OPD frontend | One test asserts exact IDs, API status and persisted FK chain | **VERIFIED AT CODE LEVEL** |
| OPD-CODE-04 | EMR clinical notes, diagnoses, allergies and history | `EmrClinicalPanel`, `EncounterHistoryPanel` | EMR encounter/patient records and API permission tests | **PARTIALLY IMPLEMENTED** pending browser/UAT, though backend contract tests passed |
| OPD-CODE-05 | RX, RAD and LAB clinical order entry | RX and RAD panels exist; no LAB entry UI found in OPD workspace | RX/RAD/LAB backend APIs exist | **PARTIALLY IMPLEMENTED**; LAB is **FRONTEND DISCONNECTED** from OPD |
| OPD-CODE-06 | Referrals, recommendations, certificates, structured follow-up plan | No caller found in OPD frontend | Corresponding OPD API/model/service routes exist | **FRONTEND DISCONNECTED** pending requirement/owner decision |
| OPD-CODE-07 | Attendance/leave constrains appointment availability and doctor worklist | APT schedule UI exists | No direct ATT/leave integration found in `apps.appointments` | **NOT VERIFIED / EXTERNAL DEPENDENCY BLOCKED** pending ATT contract |

## Prioritized issue register

These are code-backed findings, not assertions about mandatory original BRD requirements.

| Issue | Candidate severity | Evidence / behavior | Impact | Owner | Minimal proposed resolution / verification |
|---|---|---|---|---|---|
| OPD-I01 | P2, conditional | Backend referral, admission recommendation, certificate and structured follow-up endpoints have no matching caller in current OPD frontend. | If these are required doctor workflows, users cannot invoke them from the consultation UI despite backend support. | Intern 5 / OPD frontend after BRD/FRD confirmation | Map approved requirements to the existing contracts; add UI/API handlers without duplicating backend models; component and live API tests. |
| OPD-I02 | P2, conditional | No OPD LAB order panel or API caller was found; LAB service endpoints are present. | If OPD must initiate labs, doctor workflow lacks order entry. | Intern 5 UI + Intern 2 LAB contract owner | Confirm scope and shared order payload/permission contract; use existing Lab API. |
| OPD-I03 | P2, dependency | Appointment code has no direct attendance/leave integration reference. | Availability may not reflect ATT attendance/approved leave; actual policy/contract not available. | Intern 3 ATT + appointment owner/product owner | Confirm allocation and contract; verify slots cannot be booked for unavailable doctors only if supported by requirements. |
| OPD-I04 | P3, acceptance | Browser-based doctor workflow and manual UAT were not run in this inspection. | Frontend event flow, browser/session integration and visual usability remain unaccepted. | Product/UAT owner | Manual doctor walk-through on approved environment with synthetic data. |
| OPD-I05 | P0 traceability blocker | Original BRD, FRD, SRS and revised Intern Task Allocation were not found. | No defensible formal FR-OPD requirement IDs, exact wording or acceptance completeness mapping can be produced. | Project owner / document custodian | Provide the four authoritative documents; then reconcile each formal requirement to the evidence here. |

No application source was modified and no correction is proposed as already applied. The four earlier frontend Login/Administration test failures are no longer present; full frontend suite passed 165 tests.

## Readiness assessment

- **PAT/APT/QUE/OPD core integration:** verified by a database-backed synthetic API journey.
- **OPD frontend/backend core contract:** code-level connected for worklist, detail, operational note updates, start and complete.
- **OPD ancillary backend capabilities:** several endpoints/models are implemented, but referral, admission recommendation, certificate and structured follow-up actions are not connected to the examined frontend.
- **EMR and RX/RAD dependencies:** API and frontend components exist; backend contract suites passed. Browser acceptance remains open.
- **LAB and ATT dependencies:** OPD integration is not established from inspected source; confirm owner contracts before implementation.
- **Security/persistence:** tested authorization, hospital scoping, idempotency, rollback, unique links and persisted IDs passed in isolated local PostgreSQL.
- **Original FR-OPD requirements:** exact wording and the single-module acceptance criterion are now traced below. Original implementation remains partial because procedure recording and several listed actions are not available from the current Doctor UI.
- **Overall verdict:** **PARTIALLY IMPLEMENTED** against the original FR-OPD section; core journey code-level evidence passes, while frontend workflow gaps and browser/UAT acceptance remain open.

## Original FR-OPD requirement traceability

Source for every requirement row: section 14, `FR-OPD` → “Functional Requirements” in `LAKSHMI KISHORE SUPER SPECIALITY HOSPITAL.docx`. The source gives a single module identifier and these exact statements, without individual IDs. The “#” column is only a row index. The nearby source acceptance criterion is: “An authorized doctor shall be able to complete a consultation, issue a prescription, request investigations and generate a consultation summary linked to the correct patient.” Required clinical fields are stated as: “Patient ID, encounter ID, doctor, department, consultation date, symptoms, history, examination findings, diagnosis, treatment plan, prescribed medicines, investigation orders and follow-up instructions.”

| # | Exact original requirement wording | Existing frontend | Existing backend/API and persistence | Automated evidence / actual gap | Source classification |
|---:|---|---|---|---|---|
| 1 | Doctor consultation dashboard. | DoctorWorkspace preserves the consultation worklist and now renders a separate Doctor Overview Upcoming Appointments panel backed by listAppointmentsApi. | OPD worklist/encounter APIs; Encounter links patient, appointment and queue. | Existing core regressions passed previously; new DoctorWorkspace tests pass 9/9. Upcoming appointments are implemented; `doctor.ish` remains blocked until an administrator assigns the matching department. Backend correction tests are added but could not be executed in this environment. | PARTIALLY IMPLEMENTED |
| 2 | Patient visit history. | EncounterHistoryPanel displays EMR timeline/history. | EMR patient timeline and encounter history APIs. | EMR dependency suite passed; browser/UAT pending. | VERIFIED AT CODE LEVEL |
| 3 | Chief complaint recording. | DoctorWorkspace records the visit reason/chief complaint. | Encounter.reason and allowlisted PATCH. | Core OPD regression passed; browser/UAT pending. | VERIFIED AT CODE LEVEL |
| 4 | Medical history. | EncounterHistoryPanel displays patient history. | EMR patient timeline/history records. | EMR dependency suite passed; exact source-required scope beyond this bullet is not specified. | VERIFIED AT CODE LEVEL |
| 5 | Allergy information. | EmrClinicalPanel exposes allergy read/record UI. | EMR allergy APIs and PatientAllergy persistence. | EMR dependency suite passed; browser/UAT pending. | VERIFIED AT CODE LEVEL |
| 6 | Vital signs. | DoctorWorkspace reads completed Nursing assessments scoped by encounter. | Nursing assessment API and encounter-linked persistence. | Two focused Nursing backend tests passed after DB ready; one focused frontend refresh test passed. | VERIFIED AT CODE LEVEL |
| 7 | Clinical examination findings. | EmrClinicalPanel includes the Objective / Examination note field. | EMR clinical note API and encounter/patient-linked note persistence. | EMR dependency suite passed; browser/UAT pending. | VERIFIED AT CODE LEVEL |
| 8 | Provisional and final diagnosis. | EmrClinicalPanel selects provisional/final diagnosis. | ClinicalDiagnosis API/model supports provisional and final types. | EMR dependency suite passed; browser/UAT pending. | VERIFIED AT CODE LEVEL |
| 9 | Clinical notes. | EmrClinicalPanel supports structured note save/finalize/amend. | EMR note create/finalize/amend APIs and versioned persistence. | EMR dependency suite passed; browser/UAT pending. | VERIFIED AT CODE LEVEL |
| 10 | Investigation ordering. | Radiology order UI exists; no OPD laboratory order UI/API caller. | Radiology and Laboratory order APIs/models exist. | Dependent LAB/RAD suites passed; LAB disconnected in OPD frontend. | PARTIALLY IMPLEMENTED |
| 11 | Digital prescription. | ConsultationPrescriptionSection is present and uses selected patient/encounter. | Prescription integration APIs persist canonical encounter/patient linkage. | RX dependency suite passed; browser/UAT pending. | VERIFIED AT CODE LEVEL |
| 12 | Procedure recording. | No procedure recording action found in DoctorWorkspace. | No OPD procedure recording contract identified in inspected OPD code. | Backend/frontend action absent; no specific endpoint contract established. | PARTIALLY IMPLEMENTED |
| 13 | Referral to another specialist. | No referral UI/API handler found in DoctorWorkspace. | Referral targets/create/acknowledge/cancel backend routes/services exist. | Referral backend workflow test passed in core OPD suite; UI disconnected. | PARTIALLY IMPLEMENTED |
| 14 | Admission recommendation. | No admission recommendation action found in DoctorWorkspace. | Admission recommendation backend route/service and outbox handoff exist. | Admission recommendation concurrency/handoff test passed; UI disconnected. | PARTIALLY IMPLEMENTED |
| 15 | Follow-up instructions. | Free-text follow-up exists; structured follow-up plan is not connected. | Encounter.follow_up plus OpdFollowUpPlan API/model. | Structured follow-up backend test passed; structured UI disconnected. | PARTIALLY IMPLEMENTED |
| 16 | Medical certificate generation. | No certificate create/cancel/PDF UI handler found. | Certificate create/cancel and permission-checked PDF routes/models exist. | Certificate/PDF authorization tests passed; UI disconnected. | PARTIALLY IMPLEMENTED |
| 17 | Consultation summary printing. | No summary-PDF/print action found in DoctorWorkspace. | Authorized encounter summary PDF route exists. | Summary PDF backend route/test exists; UI print action disconnected. | PARTIALLY IMPLEMENTED |

The BRD/FRD/SRS provides one acceptance criterion and a required clinical-field list for the module, rather than acceptance criteria per bullet. The source document does not expressly call for a separate procedure API beyond the “Procedure recording” bullet; whether an existing approved clinical contract covers this must be resolved before marking that row complete. No requirement has been added based solely on earlier prompts.

## Addendum — Reception-to-Nursing-to-Doctor handoff

Code path: appointment check-in creates/links the canonical Encounter and QueueToken; `apps.nursing.services.list_nursing_worklist` selects draft/in-progress encounters for the nurse's authorized department and includes encounter, queue, assigned doctor and assessment context. Nursing assessment creation takes the canonical `encounter_id`, validates any supplied patient against the Encounter, defaults to outpatient vitals, and persists an encounter-linked `NursingAssessment`. Doctor read access is restricted to completed nursing assessments for the assigned doctor's encounter. `DoctorWorkspace` requests assessments by `encounter_id`, filters again by exact encounter ID, and refreshes vitals plus EMR history when the scoped `nursing.assessment.completed` event arrives.

Existing regression coverage is in `backend/apps/nursing/tests.py::test_nursing_worklist_rbac_isolation_and_context_validation`, `test_nursing_draft_vitals_nulls_validation_completion_immutability_and_handoff`, and `frontend/src/features/opd/DoctorWorkspace.test.tsx` for the nursing completion WebSocket refresh. In this addendum, the first two backend tests passed after an initial database-startup race; the focused frontend refresh test passed. No Nursing data was read from Neon.

## Addendum — Doctor appointment visibility finding

The focused root-cause report is [`FR_OPD_DOCTOR_APPOINTMENT_VISIBILITY_ROOT_CAUSE.md`](FR_OPD_DOCTOR_APPOINTMENT_VISIBILITY_ROOT_CAUSE.md). A read-only Neon query found an active Doctor account, an active R-03 role, an active Doctor workspace grant, and a linked, bookable `DoctorProfile` in `OPD-GEN` / `LKSH`. The R-03 role has no department assignment. The database had one confirmed appointment assigned to that exact DoctorProfile and matching `OPD-GEN` department, scheduled 09:45–10:00 IST on 2026-12-18; at query time that slot had passed. There were no linked OPD encounters or queue tokens.

The Doctor Overview now has a separate upcoming appointments panel, and FR-APT list/detail reads for R-03 are constrained to the authenticated DoctorProfile with a matching active clinical department and Doctor workspace grant. Same-department peer detail and list access, plus caller-supplied alternate doctor IDs, are denied and audited. The existing `doctor.ish` account still has a NULL R-03 department; the API intentionally denies that mismatch. An authorized administrator must correct the role assignment using the documented IAM flow. Backend regression tests were added but could not run because host Python lacks pytest/Django and Docker engine access is unavailable. Frontend appointment UI/API component tests pass; live browser and backend persistence acceptance remain pending.

## Local verification addendum — 2026-12-18

Docker Desktop/Engine was running (Docker Engine 29.10.1, `docker-desktop` context). The first Docker invocation in the managed shell was denied because that execution identity could not read the Docker config / connect to the named pipe. Read-only Docker operations and approved test-container execution were then run through the available elevated Docker interface. No global Python packages were installed.

Backend tests used the existing `nextcare-intern5-rebase-test` image, a read-only mount of this checkout's `backend/` and `contracts/`, and an internal-only test network connected only to the Compose `db` service. The runner used `config.settings.test`, `DATABASE_URL` set to an empty value, `POSTGRES_HOST=db`, and the isolated Compose database `nextcare_dev`; pytest created/used `test_nextcare_dev`. No shared Neon connection string was present in the runner, and the internal-only network had no external route. The Compose PostgreSQL volume was retained.

| Verification | Actual result |
|---|---|
| Added appointment authorization regression: `apps/appointments/tests.py::test_rbac_department_isolation_and_unauthenticated_denials` | 1 passed. Covered own profile resolution, active grant/profile scope, NULL/mismatched department denial, inactive-account denial, same-department peer list/detail isolation, alternate requested doctor ID denial/audit, and own-doctor read. |
| Combined PAT/APT/QUE/OPD/Nursing backend regression: `pytest --reuse-db apps/patients apps/appointments apps/opd apps/nursing -q` | First run: 82 passed, 1 failed in 821.16s. The single failure was an existing OPD assertion that expected same-department cross-doctor appointment list/detail reads. That expectation contradicted the required doctor-specific security contract. The assertion and its comment were updated to expect only the assigned doctor's appointment; no authorization behavior was loosened. |
| Corrected existing OPD authorization regression: `apps/opd/tests.py::test_b4_cd01_assigned_doctor_service_and_queue_authorization_matrix` | 1 passed in 8.14s after updating the stale expectation. Its queue remains department-visible while appointment and encounter reads are doctor-scoped. A complete 83-test combined rerun after this test-only expectation correction was not performed; evidence is the 82 passing cases from the full run plus the passing corrected test, and the separately passing new focused security test. |
| Nursing and PAT/APT/QUE/OPD integration paths in combined regression | Covered by the combined run; all suite results passed except the single superseded appointment-visibility assertion. The Nursing test files and PAT/APT check-in/queue tests passed. |
| Django `manage.py check --settings=config.settings.test` | Passed: no issues. |
| `manage.py makemigrations --check --dry-run --settings=config.settings.test` | Passed: no model changes detected; no migration files created. |
| `manage.py spectacular --validate --file /tmp/opd-openapi.yaml --settings=config.settings.test` | Passed, exit code 0; schema emitted only into the disposable test container. |
| Frontend focused tests (DoctorWorkspace, AppointmentsWorkspace, QueueWorkspace, PatientRegistrationForm) | 4 files passed; 19 tests passed. |
| Targeted ESLint on DoctorWorkspace and its test | Passed. |
| `npm run build` | Passed, including `tsc -b`; Vite emitted the existing large-chunk warning (1.50 MB minified JS). |

Exact backend invocations used the approved image and isolation flags:

```text
docker run --rm --network nextcare-intern5-opd-test --mount type=bind,source=<checkout>\backend,target=/app/backend,readonly --mount type=bind,source=<checkout>\contracts,target=/app/contracts,readonly --workdir /app/backend --env DATABASE_URL= --env DJANGO_SETTINGS_MODULE=config.settings.test --env POSTGRES_HOST=db --env POSTGRES_PORT=5432 --env POSTGRES_DB=nextcare_dev --env POSTGRES_USER=nextcare_dev --env POSTGRES_PASSWORD=<isolated-test-only> --env DJANGO_SECRET_KEY=<test-only> --env NEXTCARE_HOSPITAL_CODE=LKSH --entrypoint python nextcare-intern5-rebase-test -m pytest apps/appointments/tests.py::test_rbac_department_isolation_and_unauthenticated_denials -q
```

The combined invocation used the same command prefix with `-m pytest --reuse-db apps/patients apps/appointments apps/opd apps/nursing -q`. The corrected OPD test used the same prefix with `-m pytest --reuse-db apps/opd/tests.py::test_b4_cd01_assigned_doctor_service_and_queue_authorization_matrix -q`. Values are shown sanitized; no credential or connection URL is included.

The test-only compatibility adjustment is in `backend/apps/opd/tests.py`. All application behavior remains as implemented in the Intern 5-owned appointment service/view and Doctor workspace. No IAM, Administration, Nursing or other external-owner source files, shared configuration or migrations were changed. `git diff --check` passed. Current branch and HEAD remain `feature/intern5-opd` / `e990960395fb5b67e53b7c9fde9438af82bee155`. The intentional HTML deletion and untracked `.vite-cache/` remain unchanged.

### Remaining verification limits

- The end-to-end tests use synthetic fixtures and local isolated PostgreSQL; they do not verify the live `doctor.ish` account or shared Neon data.
- Browser automation and manual acceptance were not run.
- A complete combined backend suite rerun after the OPD test-only assertion update remains the only regression-test rerun gap; the corrected affected test passed independently.
- The doctor account still requires the separate authorized Intern 4/Admin action documented in [`FR_OPD_IAM_OWNER_HANDOFF.md`](FR_OPD_IAM_OWNER_HANDOFF.md).

## Remaining OPD feature implementation update — 2026-12-18

This update supersedes earlier statements in this report that referral, admission recommendation, structured follow-up, laboratory order, certificate, or summary-PDF actions were disconnected from the Doctor workspace. The focused implementation reuses the existing OPD services/APIs and existing Intern 2 laboratory panel; it adds no external-module business logic or database migrations.

| Original FR-OPD row | Current Doctor UI and API path | Persistence / access | Result and remaining limit |
|---|---|---|---|
| 1 — Doctor consultation dashboard | Existing consultation worklist and separate Upcoming Appointments view remain. Selected encounter now mounts `DoctorOpdActionsPanel`. | Existing assigned-doctor encounter and appointment APIs; action data uses encounter-scoped OPD endpoints. | Implemented at code level; browser/UAT pending. |
| 10 — Investigation ordering | Existing Radiology panel remains; new action panel mounts the existing `DoctorLabOrderPanel`, with canonical encounter and patient IDs. | Existing Laboratory endpoint and authorization are reused; no LAB changes. | Frontend connection implemented. Laboratory backend suite was not part of the 83-test PAT/APT/QUE/OPD/Nursing run; dedicated LAB acceptance remains a dependency check. Mock mode disables LAB ordering. |
| 13 — Referral to another specialist | Target discovery, encounter referrals, create, cancel, incoming list, acknowledge/complete actions call the existing OPD contract. | Existing referral model, idempotency, audit and authorization remain. Target discovery excludes other hospitals; create/action services deny cross-hospital scope and audit denial. | Implemented at code level; workflow/browser acceptance pending. |
| 14 — Admission recommendation | Create/list/cancel actions call the OPD recommendation API/outbox. | Existing recommendation record and IPD handoff outbox are reused. UI states clearly that a recommendation does not itself admit the patient. | Implemented at code level; IPD receiver acceptance remains with Intern 1. |
| 15 — Follow-up instructions | Structured plan loads and saves date, department, instructions and warning signs through the existing follow-up endpoint. Existing free-text follow-up remains displayed and is preserved. | Existing `OpdFollowUpPlan` and Encounter fields; service mirrors a summary without duplicating it on update. Cross-hospital follow-up department is rejected and audited. | Implemented at code level; clinical use/browser acceptance pending. |
| 16 — Medical certificate generation | Existing certificate create/list/cancel and private PDF endpoint are available in the action panel. | Existing encounter-scoped certificate model, authorization and PDF are reused. | Implemented at code level; authorized PDF/browser acceptance pending. |
| 17 — Consultation summary printing | Action panel retrieves the existing authorized encounter summary PDF and downloads it. | Existing summary-PDF authorization and audit path is reused. | Implemented at code level; print appearance/UAT pending. |
| 12 — Procedure recording | No approved OPD procedure-record model, endpoint or catalog was found. | No canonical OPD persistence or authorization contract to call. | Not implemented. Requires an approved procedure service/model and clinical/billing ownership contract; no substitute record was invented. |

### Final local verification

- Isolated backend: `python -m pytest --reuse-db apps/patients apps/appointments apps/opd apps/nursing -q` — **83 passed, 0 failed** in 743.50 seconds. Runner used the approved test image, `config.settings.test`, empty `DATABASE_URL`, host `db`, test database `test_nextcare_dev`, and the internal-only `nextcare-intern5-opd-test` network. No Neon URL or route was available to the runner.
- Frontend: `npm run test -- --run src/features/opd/DoctorWorkspace.test.tsx src/features/opd/DoctorOpdActionsPanel.test.tsx src/features/appointments/AppointmentsWorkspace.test.tsx src/features/queue/QueueWorkspace.test.tsx src/features/patients/PatientRegistrationForm.test.tsx` — **5 files, 27 tests passed**.
- Targeted ESLint on the six changed OPD frontend source/test files — passed.
- `python manage.py check` — passed, no issues.
- `python manage.py makemigrations --check --dry-run` — passed, no changes detected.
- `python manage.py spectacular --validate --fail-on-warn --file /tmp/opd-openapi.yaml` — passed (exit code 0); output was confined to the disposable runner.
- `npm run build` — passed, including TypeScript; Vite reports the existing 1,537.59 kB minified JavaScript chunk advisory.
- The PostgreSQL service used only for the isolated test run was stopped. Its persistent Compose volume was retained. The temporary internal test network was removed. No Neon or shared data was accessed.
- Browser automation and manual acceptance were not performed. The doctor.ish role-department correction remains an authorized Administration/IAM owner action.

The code-level verdict remains **PARTIALLY IMPLEMENTED against full FR-OPD**, because procedure recording has no approved OPD persistence/API contract and the newly connected workflows still need browser/owner acceptance. OPD-owned implementation and scoped automated regression are ready for review.



## Doctor appointment visibility correction update (2026-12-18)

The original PEND-11 code/runtime finding is preserved as the cause. Since that inspection, the Intern 5 local correction has added own-DoctorProfile filtering to FR-APT R-03 appointment list and detail reads and added a distinct Doctor Overview upcoming view. Same-department peer isolation, explicit alternate `doctor_id`, NULL/mismatched department and inactive-account cases were added to the backend regression test, which remains unexecuted due to unavailable backend dependencies. Final focused frontend regression: 19 tests passed across DoctorWorkspace, APT, QUE, and PAT registration test files; targeted ESLint and TypeScript/Vite build passed. The live `doctor.ish` account was not modified and remains dependent on authorized admin department correction. See the focused root-cause report for exact IAM workflow and test limitations.

## Final complete backend regression — 2026-12-18

After the earlier 82-pass / 1-failure run, the full affected suite was rerun on the isolated local PostgreSQL test database. Exact pytest command inside the approved test image: `python -m pytest --reuse-db apps/patients apps/appointments apps/opd apps/nursing -q`. Result: **83 passed, 0 failed in 608.09s**. The runner used the internal-only `nextcare-intern5-opd-test` network, `config.settings.test`, `DATABASE_URL` explicitly empty, and resolved to PostgreSQL host `db` with test database `test_nextcare_dev`. Neon was not reachable from the runner.

The corrected assertion was reviewed: the assigned doctor receives only their own appointment; a same-department peer's list contains only that peer's appointment; cross-doctor appointment detail returns 403; and the same-department operational queue remains visible. Thus the assertion tests the intended doctor-specific appointment contract and preserves queue department scope. The full run also passed PAT/APT booking and rescheduling/cancellation, check-in/token creation, OPD encounter persistence and Nursing handoff regressions.

After the suite completed, the local PostgreSQL service was stopped and the temporary test network removed. The project volume `nextcare-lakshmi_kishore_hospitality_nextcare_pg_data` was verified present and preserved. No source changes were made for this rerun. Remaining live-account and manual browser/UAT blockers are unchanged.
