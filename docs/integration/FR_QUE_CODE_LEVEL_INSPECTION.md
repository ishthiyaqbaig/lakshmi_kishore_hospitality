# FR-QUE Code-Level Integration Inspection and Verification

**Date:** 2026-12-17
**Branch / HEAD:** `feature/patient-opd-integration` / `b590c2bfbde77a569aab096e32b7b4afc2cdc9bf`
**Final verdict:** **PARTIALLY INTEGRATED**

## Scope and evidence basis

This report covers QUE implementation, authorized corrections, and the required PAT → APT → QUE → OPD integration path. The allocation and requirement text below is taken from the user-supplied FR-QUE prompt because the source BRD/FRD PDFs and DOCX were not present in the repository. The prompt itself says the FR-QUE suffixes are local traceability labels rather than original document numbering.

No browser, Playwright, Neon, remote database, production database, commit, push, or merge was used. Tests used the isolated local PostgreSQL Compose service. `DATABASE_URL` was explicitly blank for each backend container and the test runner used Django test database `test_nextcare_dev` as role `nextcare_dev`.

## Repository and environment checkpoint

- Branch: `feature/patient-opd-integration`
- HEAD: `b590c2bfbde77a569aab096e32b7b4afc2cdc9bf`
- The PAT and APT commits remain in the branch history; no history was rewritten.
- Existing worktree deletion `docs/design/nextcare_v4_revised.html` remains deleted.
- Existing untracked `.vite-cache/` remains present and was not used by the production build (build cache was directed to a temporary directory).
- No unrelated tracked files were changed.
- No database credentials were inspected or reported; Neon was not accessed.
- `git diff --check` passed.

## Architecture and source trace

| Stage | Existing implementation and contract |
|---|---|
| PAT registration and search | `backend/apps/patients/views.py:66` exposes `GET/POST /api/v1/patients/`; `backend/apps/patients/services.py:178,322,574,652` resolves the authenticated hospital grant, registers the patient and scopes search/detail. |
| APT patient selector | `frontend/src/features/appointments/AppointmentsWorkspace.tsx:17,226,332` imports `listPatientsApi`, loads the initial list, and searches with `{search, page_size: 20}`. The response `data` populates the patient select; booking sends `selectedPatientId` as `patient_id` at line 380. |
| APT booking/check-in | `backend/apps/appointments/urls.py` maps appointment routes; `backend/apps/appointments/queue_views.py:36` validates and invokes the existing `check_in_appointment()` service. `backend/apps/appointments/queue_services.py:332` locks the appointment and performs check-in, encounter ensure/link and queue allocation inside the existing transaction. The APT UI check-in client is `frontend/src/features/appointments/api.ts:228`. |
| QUE token allocation and storage | `backend/apps/appointments/queue_services.py:267` atomically allocates the per-department/per-IST-day sequence; `backend/apps/appointments/models.py:382,408` defines `QueueSequence` and persisted `QueueToken` with patient, appointment and encounter FKs. |
| Reception queue | `frontend/src/features/queue/QueueWorkspace.tsx:108,150,174,238,273,290,305,320,343` loads real API clients, searches PAT by name/UHID/phone for walk-in selection, issues walk-in tokens, and calls/recalls/skips/adjusts priority before REST refresh. Its WebSocket messages invalidate state and trigger an authoritative REST reload. |
| Queue API and authorization | `backend/config/urls.py:41` mounts `/api/v1/queue/`; `backend/apps/appointments/queue_views.py:70,179,196,213,266,285,303,399` implements list/create, call, recall, skip, priority, clinical start/complete and public display routes. Role/workspace and scoped permission classes remain in place. |
| OPD handoff | `backend/apps/opd/services.py:1696,1733` owns queue-to-encounter start and completion transitions. `GET /api/v1/opd/worklist/` returns the encounter with patient, appointment and queue-token references. |
| Display and announcements | Public data is produced by `backend/apps/appointments/queue_services.py:1887`; anonymous view is `queue_views.py:399`. New public route `/queue-display` is in `frontend/src/app/App.tsx:32,61`; new component/API contract are `frontend/src/features/queue/PublicQueueDisplay.tsx` and `api.ts:143`. |

### API contract matrix

| Workflow | Request | Backend contract | Persistence / response |
|---|---|---|---|
| Register / search | `POST /api/v1/patients/`; `GET /api/v1/patients/?search=&page_size=20` | `PatientCollectionView`; authenticated Reception create and Reception/Doctor/Emergency search as IAM grants allow. | Registration returns serialized patient/UHID; search returns `data[]` and pagination metadata. Both are hospital-scoped by the active grant. |
| Appointment booking | `POST /api/v1/appointments/` with `patient_id`, `doctor_id`, `department_id`, times, visit type and service code | Existing APT collection serializer/service validates patient and booking. | `Appointment.patient_id` is the exact returned PAT ID. |
| Appointment check-in | `POST /api/v1/appointments/{appointment_id}/check-in/`, `Idempotency-Key`, optional allowlisted counter | `AppointmentCheckInView` calls `check_in_appointment()`. Reception appointment-update permission plus hospital check. | Appointment, Encounter and QueueToken commit atomically; response includes appointment/encounter/token identifiers and queue projection. |
| Queue retrieval / walk-in creation | `GET /api/v1/queue/tokens/?department_id=&doctor_id=&patient_id=`; `POST /api/v1/queue/tokens/` with patient, department, doctor, optional appointment, priority and key | `QueueTokenCollectionView`; Reception creates; Reception/Doctor read under scope checks. | Persisted `QueueToken` FK references PAT, optional APT and OPD records. Doctor query is department constrained. |
| Queue transitions | `POST /api/v1/queue/tokens/{id}/{call,recall,skip,priority,start,complete}/` | View validates role/action permission; service validates current state and expected version. OPD owns clinical start/complete transaction. | Token version/state, appointment and encounter transition records persist; invalid changes return errors without partial writes. |
| Display | Authorized `GET /api/v1/queue/display/`; public `GET /api/v1/queue/public-display/?department_id=` | `QueueDisplayBoardView` or `PublicQueueDisplayView (AllowAny)`. Public service accepts active clinical/appointment departments only. | Public projection excludes patient and clinical identifiers; UI displays token and counter only. |
| OPD handoff | `GET /api/v1/opd/worklist/?patient_id=` and QUE start/complete operations | Existing OPD worklist and queue integration services. | Encounter response preserves patient, appointment, origin queue-token IDs and queue state. |

### Workflow matrix

| Stage | Actor | Success result | Failure/authorization check |
|---|---|---|---|
| PAT registration | Reception | Contact-free synthetic record persisted with one UHID. | Registration remains authenticated and hospital scoped. |
| APT search/selection | Reception UI | Patient search response contains the same record; APT selection submits its ID. | Other-hospital search returns no record; the UI-level test does not substitute for live API evidence. |
| APT booking/check-in | Reception | One appointment then one encounter and one queue token reference the same patient. | Invalid counter returns 400 and leaves confirmed appointment without encounter/token. |
| Doctor retrieval | Assigned doctor | Exact token is returned in department queue. | Other department doctor receives 403. |
| OPD handoff/completion | Assigned doctor | Worklist links same encounter/patient/appointment/token; completion synchronizes records. | Existing OPD scopes and transition checks remain authoritative. |
| Public display | Anonymous display | Only token/counter labels appear; refresh updates state. | API test checks public response keys/forbidden fields; manual monitor/audio check pending. |

The application API client can use its explicit mock provider only when `VITE_API_MODE=mock` (`frontend/src/services/mock/provider.ts:5`, `frontend/src/lib/api/client.ts:1,44`). The integration regression calls the real Django URL configuration and database through DRF `APIClient`, not that provider. The frontend component tests deliberately mock the API functions and are reported only as component-contract evidence, not as live end-to-end evidence.

## Mandatory live API and PostgreSQL integration evidence

Test: `backend/apps/appointments/test_queue_checkin.py::test_pat_registration_to_apt_queue_opd_live_api_integration`
Result: **1 passed in 29.31s** using a newly registered synthetic patient with no phone or email. The test output captured these real response references:

| Stage | Actual result |
|---|---|
| PAT registration | `201`; patient `31f09377-54b1-429f-b573-a033d9635859`, UHID `NC-2026-000001`, synthetic name `QUEE2EB5AEC46DB8 Integration`, `phone=null`, `email=null`. Patient row persisted in the fixture hospital. |
| APT patient search API used by UI | `200`; exactly one matching result, with the same patient ID and UHID. Database count for that UHID was exactly one. |
| Appointment booking | `201`; appointment `0e4e25d2-5387-4ae3-ae19-c55802a6217f`, patient ID matches the registration, doctor `4bdd7c0a-feec-4700-9439-25396e6f5e50`, department `eb0903f6-cf53-4bef-8275-1d3725127885`, initial status `confirmed`. The persisted FK points to the original patient. |
| Invalid check-in rollback | Invalid counter returned `400`; appointment remained `confirmed`; neither `Encounter` nor `QueueToken` existed for the appointment. |
| Appointment check-in | `200`; encounter `5514c4e0-8b88-4d71-b198-9afd6caae88a`, token `240e56ca-d996-4c94-991a-2a0fe51cc499`; response queue row references the same patient, appointment and encounter, display token `Q-OPD-GEN-001`, status `waiting`. Exactly one encounter and one queue token persisted. |
| Assigned doctor queue retrieval | `200`; exactly that token ID returned, with the same patient/appointment/encounter references and `waiting` state. A different department doctor received `403`. |
| OPD worklist handoff | `200`; worklist encounter `5514c4e0-8b88-4d71-b198-9afd6caae88a` references the same patient, appointment and token, with token state `waiting`. |
| OPD lifecycle completion | Reception call and doctor start/complete succeeded through the actual queue APIs; token, encounter and appointment persisted as completed and retained their original cross-record references. |
| Hospital isolation | A second-hospital receptionist search returned `200` with no patient rows; patient-detail lookup returned `404`; cross-hospital check-in was forbidden. |

This is live backend HTTP routing through Django/DRF and PostgreSQL; it is not an actual browser-driven HTTP session. The APT UI uses the same patient-list endpoint and correctly selects/posts the returned ID in the separately mocked component test below. Manual browser/UAT verification remains outstanding.

## Implemented corrections

### PAT tenant scope required by the integration

The end-to-end isolation case exposed that PAT used `_resolve_active_hospital()` with the globally earliest active hospital. That caused another hospital’s valid reception grant to search the first hospital’s patient list. Since PAT is in Intern 5’s authorized integration scope, the PAT-owned resolver now derives hospital scope from `request.active_grant.user_role.department.hospital`. A departmentless grant resolves only in a single-active-hospital setup; with multiple active hospitals it fails closed instead of choosing one arbitrarily. Registration, search, detail, duplicate candidates, updates, patient subresources and pending delegation lookup pass request context to this resolver. Registration idempotency replay also verifies the cached patient belongs to the currently authorized hospital, preventing the same multi-hospital staff identity from replaying another hospital’s cached response. Relevant changes are in `backend/apps/patients/services.py:178,316,322,574,652,783,922`, `backend/apps/patients/subresources.py:64,158,287,384,539`, and `backend/apps/patients/views.py:179,596`.

This closes a confirmed cross-hospital disclosure risk without changing IAM, global permissions, or another module’s business logic. The live integration test verifies search isolation, detail hiding, cross-hospital operation denial, and cross-tenant idempotency replay denial.

### QUE frontend gaps

- Added PAT patient name/UHID/phone search to the walk-in token form. The initial 20-patient list no longer limits staff to those first results; search uses the existing PAT list endpoint and updates the selected patient ID.
- Added a patient-row **Adjust priority** action wired to the existing `/queue/tokens/{id}/priority/` API contract, sending `priority` and `expected_version`. No new backend permissions or policy were introduced.
- Added a public `/queue-display` route that uses the existing unauthenticated zero-PHI `/api/v1/queue/public-display/` endpoint. It presents token/counter only and polls for updates. It offers opt-in browser speech announcements in English (`en-IN`) or Telugu (`te-IN`); it announces only new called/recalled token projections. Actual installed voice availability and audible output require manual browser/device verification.
- Added frontend API types and tests for public display and priority adjustment.
- Queue transfer remains deferred: no transfer service/API exists, and moving a token can affect its doctor, appointment, encounter, department and sequence. Exact required decisions are listed in the pending-task register.

## Database, concurrency, state and privacy findings

- `QueueSequence` is uniquely constrained on department/date and is row-locked while incremented. Token creation is transactional; token uniqueness is scoped by department/date/number. `QueueToken` also has partial active-token constraints for appointment and encounter. No new model or migration was needed.
- Appointment check-in uses appointment row locking and existing transaction boundaries. The automated invalid-counter case confirmed rollback leaves no encounter/token. Existing queue tests exercise concurrent appointment check-in and allocation; the suite passed.
- `QueueTokenStatus` includes `waiting`, `called`, `recalled`, `in_service`, `skipped`, `completed`, and `cancelled` (`backend/apps/appointments/models.py:363`). Existing service transition checks, optimistic `expected_version`, API role checks, audit events, and OPD transitions are retained. Priority is a mutable ordering attribute, not a new status.
- Doctor list/detail/transition access is department constrained; reception performs check-in and token creation. Tests covered wrong-department doctor denial, another-hospital denial, and unauthenticated/role scope via existing APT/PAT tests.
- The public API projection contains only token display label, operational status, and counter label for each token. It omits internal token number, triage priority, update timestamp, and all patient, appointment, encounter, and diagnosis fields. The backend test asserts the exact item keys and checks anonymous requests to private queue list/detail routes receive 401. Reception/doctor worklists remain authenticated and may show patient identity.
- No queue-transfer model, endpoint, or frontend operation exists. Existing APT and OPD services do not provide reassignment contracts for a checked-in appointment or linked encounter. No new transfer semantics were assumed; the exact implementation decisions are listed below and in the pending-task register.
- APT's `AppointmentStatus.WAITING` is an appointment state, and a generic status filter can query it. There is no APT waitlist workflow to enroll, review, remove, or promote patients awaiting an appointment slot. QUE `QueueTokenStatus.WAITING` means the patient has already checked in and is waiting for consultation; it does not satisfy appointment-slot waitlist management.

## Automated verification results

| Command / scope | Result |
|---|---|
| Isolated backend: `pytest --reuse-db -q apps/appointments/test_queue_checkin.py apps/patients/tests.py` | **14 passed in 39.22s.** Includes queue generation/transitions, the public privacy projection, PAT tenant isolation/idempotency replay, and the live synthetic registration-to-OPD integration regression. |
| Isolated backend: focused OPD queue scope, OPD start/complete, rollback, known OpenAPI regression, and walk-in ensure-encounter | **4 passed, 1 failed in 57.65s.** The sole failure was the existing `apps/opd/tests.py::test_b4_cd02_openapi_schema_and_walkin_queue_regression`; schema generation reports `backend/apps/iam/views.py:133` `DemoPatientRegistrationView` cannot infer a serializer (4 schema errors, 1 unique). The walk-in portion of that test does not run after schema generation fails. IAM was not modified. Separate walk-in, queue and e2e regressions passed. |
| Isolated backend: focused APT role/department isolation, hospital scope and booking | **3 passed in 19.33s.** |
| Frontend: QueueWorkspace, PublicQueueDisplay and AppointmentsWorkspace component tests | **3 files, 10 passed.** Tests use mocked API functions for component behavior only; public-display tests cover English/Telugu locale selection, unsupported speech, duplicate-update suppression, empty-board rendering and API error handling. |
| Targeted ESLint on modified frontend files | **Passed; no errors or warnings.** Rerun after the added empty/error regression. |
| Frontend TypeScript project build (`tsc -b --pretty false`) | **Passed.** Rerun after the added empty/error regression. |
| Frontend production build (`npm run build`, temporary Vite cache outside repository) | **Passed.** Vite reported the large main chunk (1,456.95 kB minified); build succeeded. The root `.vite-cache/` was preserved. |
| Django system check (`config.settings.test`) | **Passed: no issues (0 silenced).** |
| Django migration consistency (`makemigrations --check --dry-run`) | **Passed: no changes detected.** |
| Git whitespace check (`git diff --check`) | **Passed.** |

## Prioritized issue register

| Issue | Module / requirement | Severity | Behavior and root cause | Correction / owner | Evidence and status |
|---|---|---|---|---|---|
| QUE-I01 | PAT integration / hospital isolation | P0 | Patient search/detail and idempotent registration replay used a globally selected hospital rather than the current grant’s hospital, enabling cross-tenant disclosure. | Fixed in PAT-owned resolver and replay tenant check; PAT/QUE integration owner. | New two-hospital API regression verifies empty search, detail 404, check-in 403, and same-user cross-hospital replay 404. **Resolved.** |
| QUE-I02 | FR-QUE-08 | P2 | Backend priority adjustment endpoint existed but QUE frontend had no action to invoke it. | Added versioned priority UI using current endpoint; QUE. | Backend ordering/authorization regression and UI action test. **Resolved.** |
| QUE-I03 | FR-QUE-12 / FR-QUE-13 | P2 | Anonymous projection included internal token number, triage priority and update timestamp beyond what the public display needs. | Sanitized each public token to `display_token`, `status`, and `counter_label`; private list/detail routes stay authenticated. | Exact public item keys, forbidden identity/clinical fields, and anonymous private-route denials are asserted by the backend regression. **Resolved at API level.** |
| QUE-I04 | FR-QUE-11 | P2 | Speech support could be absent or throw at runtime; duplicate tracking previously relied on a timestamp no longer exposed by the minimized public API. | Speech capability/runtime errors now leave the text board available and disable voice with a notice; announcements are deduplicated by token and status. | English/Telugu and duplicate-update component tests pass. Browser screen and physical audio still need acceptance. **Code implemented; runtime pending.** |
| QUE-I05 | FR-QUE-09 | P2 | No transfer endpoint, service or UI exists; APT appointment and OPD encounter reassignments are unsupported, and changing only a queue row could split clinical accountability from the linked records. | Keep identity and clinical records unchanged until the transfer state matrix and APT/OPD reassignment contracts are approved. Exact decisions are below and in the pending register. | No safe implementation test exists before the contracts are decided. **Open; blocks full FRD completion.** |
| QUE-I06 | FR-APT-11 waiting list / APT | P2 | APT has a `waiting` appointment state but no dedicated appointment-slot waitlist management; QUE waiting tokens are post-check-in consultation queue records. | APT/product owner to settle waitlist eligibility, ordering, promotion/slot-hold, notification, and no-response behavior before implementing APT-owned workflow. | No appointment waitlist feature was added to QUE. **External cross-module requirement remains open.** |
| QUE-I07 | OPD schema regression / external IAM | P2 | `DemoPatientRegistrationView` cannot infer serializer during OpenAPI generation, causing `test_b4_cd02_openapi_schema_and_walkin_queue_regression` to stop before its walk-in assertions. | IAM owner action only; QUE did not change IAM. | Current isolated run: 1 known schema failure; the other four OPD regression cases passed; separate integrated API regressions pass. **Open external issue.** |

## FR-QUE traceability

The prompt gives requirement names/short phrases rather than full prose clauses. The requirement wording column below preserves those supplied phrases.

| ID | Supplied requirement wording | Frontend evidence | Backend/API/database evidence | Automated evidence | Status / remaining gap |
|---|---|---|---|---|---|
| FR-QUE-01 | Automatic token generation | APT check-in action and QUE walk-in issue use API clients. | Existing locked daily department sequence and queue-token model; APT check-in atomically allocates. | New synthetic flow; queue suite and concurrency regressions pass. | **VERIFIED AT CODE LEVEL** |
| FR-QUE-02 | Department-wise and doctor-wise queues | Queue workspace loads department doctors and filters token retrieval by selected department; doctor workspace reads assigned queue. | Queue query and department/doctor permission scopes. | Assigned doctor receives exactly the generated entry; wrong department doctor is denied. | **VERIFIED AT CODE LEVEL** |
| FR-QUE-03 | Patient check-in | APT appointment action invokes check-in API. | Existing appointment transaction ensures Encounter and QueueToken. | New patient appointment check-in and invalid-counter rollback passed. | **VERIFIED AT CODE LEVEL** |
| FR-QUE-04 | Current token display | Reception queue displays safe token/counter cards; public route displays now-serving. | Authenticated and anonymous display projections. | Existing public board regression and new public component test passed. | **VERIFIED AT CODE LEVEL; browser display check pending** |
| FR-QUE-05 | Waiting patient list | Reception queue status filter/table, PAT-backed search for walk-in patient selection, and public Waiting Next view. | Queue token GET supports status/active filtering and ordering; patient list GET supports search. | Queue listing, patient search/selection component, and integration DB references passed. | **VERIFIED AT CODE LEVEL** |
| FR-QUE-06 | Token calling | Reception actions use call API and refresh queue. | Transition service validates role, state, counter and version. | Queue transition, OPD and end-to-end tests passed. | **VERIFIED AT CODE LEVEL** |
| FR-QUE-07 | Token recall | Reception action uses recall API. | State transition service validates recalled states. | Queue suite exercised recall. | **VERIFIED AT CODE LEVEL** |
| FR-QUE-08 | Authorized priority adjustments | New QUE action posts the existing priority API with expected version. | Existing priority endpoint requires update permission and validates range/state/version. | Backend priority authorization/order test and frontend component test passed. | **VERIFIED AT CODE LEVEL** |
| FR-QUE-09 | Queue transfer | No UI operation is present. | No transfer endpoint/service/model contract is present. | Not applicable until transfer semantics are decided. | **NOT IMPLEMENTED; blocks full FRD completion** |
| FR-QUE-10 | Consultation completion | Doctor workspace offers the existing OPD lifecycle. | Queue complete delegates to OPD encounter completion and synchronizes appointment/token state. | OPD transition regression and new end-to-end lifecycle passed. | **VERIFIED AT CODE LEVEL** |
| FR-QUE-11 | Regional language token announcements | Public screen provides opt-in English/Telugu speech synthesis and displays localized UI; announces newly called/recalled token and approved counter label after initial snapshot. | Uses existing zero-PHI public data; REST polling refreshes every 10 seconds; speech unsupported/errors leave text visible and disable speech. | Component verifies locale, announcement content, unsupported handling and no repeat on unchanged token/status; browser/device audio not tested. | **IMPLEMENTED AT CODE LEVEL; manual audio verification pending** |
| FR-QUE-12 | Public display screen | New `/queue-display` route refreshes public board and displays token/counter. | Existing `AllowAny` zero-PHI endpoint and department selector contract. | Public screen component test passed; actual route not browser-tested. | **VERIFIED AT CODE LEVEL; browser verification pending** |
| FR-QUE-13 | Public displays shall avoid exposing patient diagnoses or unnecessary personal information | Public view renders only token and counter, with privacy text. | Anonymous token item keys are exactly `display_token`, `status`, and `counter_label`; no internal token number, triage priority, update timestamp, patient/appointment/encounter identifiers, names, contacts or clinical notes. Private queue list/detail APIs reject anonymous access. | Public backend exact-key/forbidden-value and private-route authorization assertions plus component non-identity test passed. | **VERIFIED AT CODE LEVEL** |
| Revised allocation: skip | Revised allocation additionally requires token skip verification. | Skip action requires a reason and refreshes after success. | Existing skip endpoint validates reason, permissions, state and version. | Queue transition regression passed. | **VERIFIED AT CODE LEVEL** |
| TC-005 | Generate consultation token. Expected result: Correct queue entry created. | APT check-in and queue workspace use connected APIs. | Patient/appointment/encounter FKs and token persisted. | New synthetic PAT→APT→QUE→OPD flow asserted exact relationships and no duplicate patient. | **VERIFIED AT CODE LEVEL** |

## Cross-module dependency matrix

| Assigned module | External dependency | Required contract | Existing problem | Impact | Owner action |
|---|---|---|---|---|---|
| PAT | IAM grant → hospital context | Patient operations must use the authenticated grant’s hospital. | A globally first active hospital was used for PAT endpoints. | Could reveal another hospital’s patient search/detail results. | Corrected in PAT-owned request-context resolver; tested with two active hospitals. |
| APT | PAT patient registration/search | APT select uses `GET /api/v1/patients/?search=...`; booking references returned `patient_id`. | No remaining disconnected contract found in this flow. | Newly registered synthetic patient booked without duplicate creation. | None. |
| QUE | APT check-in | Existing appointment check-in links/creates one Encounter and one active QueueToken. | No gap found. | New persisted flow passed. | None. |
| QUE | OPD encounter workflow | Queue start/completion call OPD contracts with patient/appointment/token identity preserved. | No gap found in tested path. | Queue, encounter, appointment status synchronization passed. | None. |
| QUE | IAM/OpenAPI schema | `DemoPatientRegistrationView` needs explicit serializer inference for schema generation. | Existing IAM warning/error remains. | One broad OPD schema test fails before its walk-in assertions; does not fail direct queue integration. | IAM owner to correct serializer annotation separately. QUE does not modify IAM. |

## Final assessment

**A. Revised Intern 5 completion:** satisfied by the automated live API evidence: token created for the newly registered patient, correct records persisted, assigned doctor retrieved it, and public projection contained no patient identity.

**B. Code-level integration:** PAT → APT → QUE → OPD passes through backend APIs and isolated PostgreSQL. APT and QUE frontend components are connected in source; the appointment selector’s API/response/ID handoff has component regression coverage. Browser-originated HTTP and UX remain unverified.

**C. Original FRD completion:** partial. FR-QUE-09 transfer remains unimplemented pending specific state, token, linked appointment/encounter and audit decisions. FR-QUE-11 speech works at code level but needs browser/device acceptance. FR-APT-11 remains a separate appointment-slot waitlist gap; QUE consultation waiting begins only after check-in.

**D. Cross-module integration:** verified for the required synthetic registration, search, booking, check-in, queue, doctor retrieval and OPD handoff lifecycle.

**E. Runtime/UAT:** browser display, actual audio/voice availability, and user acceptance remain pending. Neon was not connected.

**Final verdict — PARTIALLY INTEGRATED.** The revised allocation workflow and its code-level cross-module API/database path passed. Full FRD completion cannot be claimed while queue transfer is absent and browser-level regional speech has not been accepted. The separate APT appointment-slot waitlist remains incomplete, and the existing unrelated IAM OpenAPI schema error also remains.

## Changed files and preservation

Modified/added for this QUE work:

- Backend PAT hospital scoping: `backend/apps/patients/services.py`, `backend/apps/patients/subresources.py`, `backend/apps/patients/views.py`.
- Backend integrated regression: `backend/apps/appointments/test_queue_checkin.py`.
- Frontend priority/public display/walk-in search: `frontend/src/app/App.tsx`, `frontend/src/features/queue/QueueWorkspace.tsx`, `frontend/src/features/queue/api.ts`, `frontend/src/features/queue/types.ts`, new `frontend/src/features/queue/PublicQueueDisplay.tsx`.
- Frontend tests: `frontend/src/features/queue/QueueWorkspace.test.tsx`, new `frontend/src/features/queue/PublicQueueDisplay.test.tsx`, `frontend/src/features/appointments/AppointmentsWorkspace.test.tsx`.
- Documentation: this report and `docs/integration/FR_QUE_PENDING_TASKS.md`.

No migrations were added. No PAT/APT/other developer implementations were removed. `docs/design/nextcare_v4_revised.html` remains intentionally deleted and separate from implementation changes. `.vite-cache/` remains untracked and untouched. No credentials were exposed. No Neon connection, commit, push, or merge occurred.

## Final synchronized verification supplement — 2026-12-18

The selected PAT/APT/QUE/OPD backend regression set passed **59 tests** against isolated local PostgreSQL. The earlier OpenAPI/walk-in regression passed separately (**1 passed**) after the synchronized schema correction, and schema validation exited 0. The focused PAT/APT/QUE frontend suite passed **25 tests**; full frontend suite result was **161 passed and 4 shared login/Administration render expectation failures**. The current app's Neon connectivity was checked read-only with TLS; no tests or writes targeted Neon. Full verification, service status and remaining work are in `INTERN5_FINAL_VERIFICATION_HANDOFF.md`. Queue transfer and browser/device acceptance remain pending.
