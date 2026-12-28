# FR-OPD Synchronization and Dependency Verification

**Inspection date:** 2026-12-18
**Verified branch:** `feature/intern5-opd`
**Verified base:** `e990960395fb5b67e53b7c9fde9438af82bee155` (`Merge pull request #8`)
**Scope:** Synchronization, runtime readiness, and code-backed PAT/APT/QUE/OPD and downstream dependencies. No application source changes were made.

## Git baseline and preservation

- GitHub PR #8 is merged into `integration/full-stack-44-modules` at `e990960395fb5b67e53b7c9fde9438af82bee155`.
- Before branch creation, local `feature/patient-opd-integration` was `710f76c2c6a1f21b08dc2394829e98e3d5b6cff7` and matched `origin/feature/patient-opd-integration`. Its source tree had no content diff from the integration merge tip; the integration tip adds the merge commit to history.
- `git fetch origin --prune` completed. The verified local branch `feature/intern5-opd` was created from the current `origin/integration/full-stack-44-modules` tip after the automated gates passed. No commit, push, merge, rebase, reset, or PR was made.
- The active checkout's pre-existing work remains: deleted `docs/design/nextcare_v4_revised.html` and untracked `.vite-cache/`. Neither was staged or included in any commit. The deletion is intentional and preserved.
- The remote repository is `https://github.com/ishthiyaqbaig/lakshmi_kishore_hospitality.git`.

## Incoming shared changes reviewed

The verified merge range from the previously inspected base `6a5d88c` to PR #8 includes the following material changes. The full range also includes PAT/APT/QUE implementation and reports already reviewed in the preceding phase; those implementations were not repeated or altered here.

| Commit | Owner area / files | Integration impact reviewed |
|---|---|---|
| `1462601` | IAM login/CSRF, `config.settings`, Compose, AuthContext, `.env.example` | Login CSRF bootstrap and development-origin configuration; live app health verified. |
| `5796843` | IAM views, Administration tests, OpenAPI expectations | Schema and role/access expectations. |
| `ffbded7` | IAM security tests and shared frontend tests | Current authorization assertions; full frontend suite now passes. |
| `d96b87a`, `d516750` | Shared frontend/backend CI expectations | Regression suite alignment; no current failure observed in checks run. |
| `0981de6` | Merge resolution | Shared integration content brought into the published feature history. |
| `710f76c` | Administration frontend test | Current remote feature head before PR merge. |
| `e990960` | PR #8 merge commit | Latest verified synchronized base. |

The merge tree was compared against the feature tree; there was no source-tree delta to reconcile. No unresolved merge conflict or observed security regression blocked the branch gate.

## Runtime and database readiness

Docker Desktop engine is running. Existing app containers were retained; no scheduled Celery worker was started.

| Component | Observed state |
|---|---|
| Frontend / Nginx | `http://127.0.0.1:8080/` returned HTTP 200. |
| Backend liveness | `http://127.0.0.1:8000/api/health/` returned HTTP 200. |
| Backend readiness | `http://127.0.0.1:8000/api/ready/` returned HTTP 200. |
| Redis | Existing app Redis was healthy. |
| Application database configuration | Sanitized container settings resolve to Neon PostgreSQL host `ep-aged-glitter-bimsnodm-pooler.c-5.ap-southeast-1.aws.neon.tech`, `sslmode=require`. No credential or complete URL was printed. This only inspects the already-running app configuration/readiness; automated tests did not connect to Neon. |
| Frontend API mode | `apiRequest` selects the mock provider only when `VITE_API_MODE === "mock"`; the frontend image build has no such build argument and the runtime container has no `VITE_API_MODE` override. Its default API base is `/api/v1`, served through Nginx. This is configured for live backend requests. |
| Local test database | `nextcare-codex-integration-db-1` on the isolated `nextcare-codex-integration_default` network. Test runner used `config.settings.test`, `POSTGRES_HOST=db`, and explicitly empty `DATABASE_URL`. The local DB service was stopped after tests; volume `nextcare-codex-integration_nextcare_pg_data` was retained. |

No migration, seed command, database reset, or test was run against Neon. The test database `test_nextcare_dev` remains in the retained local PostgreSQL volume; it was not dropped. No worker or recurring scheduler was started.

## Cross-module dependency matrix

| Source Module | Target Module | Workflow | Frontend File | API Endpoint | Backend Service | Database Relationship | Contract Status | Required Owner Action |
|---|---|---|---|---|---|---|---|---|
| PAT | APT | Search a newly registered synthetic patient for appointment booking | `frontend/src/features/appointments/AppointmentsWorkspace.tsx`, `frontend/src/features/patients/api.ts` | `GET /api/v1/patients/?search=...` | `apps.patients` list/search view | Appointment references the same Patient FK | **VERIFIED AT CODE LEVEL**; exact live APIClient test passed | None for tested flow |
| APT | QUE | Check in booked appointment and issue token | Appointment workspace and queue workspace | `POST /api/v1/appointments/{id}/check-in/`; `GET /api/v1/queue/tokens/` | Appointment check-in/queue services | QueueToken references patient, appointment and encounter | **VERIFIED AT CODE LEVEL**; invalid counter rejected without partial writes | None for tested flow |
| QUE | OPD | Assigned doctor opens checked-in encounter and starts/completes it | `DoctorWorkspace.tsx` | `GET /api/v1/opd/worklist/`; `POST /api/v1/queue/tokens/{id}/start/complete/` | `apps.opd.services` through QUE transition delegation | Encounter references same patient and appointment; queue token references encounter | **VERIFIED AT CODE LEVEL**; persisted links and terminal states asserted | None for tested flow |
| OPD | EMR | Read history and record clinical note/diagnosis/allergy data | `EmrClinicalPanel.tsx`, `EncounterHistoryPanel.tsx` | `/api/v1/emr/patients/{id}/timeline/`; `/allergies/`; `/api/v1/emr/encounters/{id}/notes/`; `/diagnoses/` | `apps.emr` services and assigned-doctor permission checks | ClinicalNote, ClinicalDiagnosis and allergy records retain patient/encounter links | **VERIFIED AT CODE LEVEL** by EMR regression suite; frontend uses live API client | No source change; browser UAT remains |
| OPD | Prescriptions / Pharmacy | Create and finalize prescriptions for consultation; pharmacy consumes finalized items | `ConsultationPrescriptionSection.tsx` | `/api/v1/prescriptions/` and related medicine/finalize routes | `apps.prescriptions` services | Prescription belongs to canonical encounter/patient and preserves snapshots | **PARTIALLY IMPLEMENTED**; UI integration and service tests pass, but no separate live UI/database browser test was run | Validate in manual UAT |
| OPD | Radiology | Submit encounter-linked imaging order | `DoctorRadiologyOrderPanel.tsx` | `GET /api/v1/radiology/procedures/`; `POST /api/v1/radiology/orders/` | `apps.radiology` order services | Order carries patient and encounter IDs | **PARTIALLY IMPLEMENTED**; UI contract exists and module tests pass; UI workflow not browser-tested | Validate in manual UAT |
| OPD | Laboratory | Submit diagnostic order and consume released result | No OPD laboratory-order panel/API call found in `frontend/src/features/opd` or its imported consultation panels | Laboratory backend exposes `/api/v1/laboratory/orders/` and result/report routes | Intern 2 `apps.laboratory` | LabOrder has patient/encounter context | **FRONTEND DISCONNECTED** from OPD workspace; Laboratory APIs/tests exist | Confirm original FR-OPD requirement and Intern 2 contract before assigning OPD UI integration |
| APT / Doctor schedule | ATT | Ensure doctor attendance/approved leave affects bookable availability and OPD assignment | Appointment scheduling components | `/api/v1/appointments/availability/` and schedule routes | APT availability service | DoctorSchedule and Appointment | **EXTERNAL DEPENDENCY BLOCKED / NOT VERIFIED**: no direct attendance/leave service or model use was found under `backend/apps/appointments` | Intern 3 / ATT owner and product allocation must provide/confirm the contract; do not invent policy |
| OPD | IPD | Admission recommendation handoff | No OPD workspace API call found | `POST /api/v1/opd/encounters/{id}/admission-recommendation/` | OPD recommendation service emits integration outbox | Recommendation references encounter/patient; outbox links handoff | **BACKEND INTEGRATION PRESENT; FRONTEND DISCONNECTED** | Confirm requirement/owner before implementing a UI |
| OPD | Internal referrals / certificates / follow-up plans | Create and manage ancillary consultation outcomes | No frontend API functions found for these OPD endpoints | `/api/v1/opd/referral-targets/`, `/referrals/`, encounter referrals, admission recommendation, certificates, follow-up plan | OPD views/services and PAT/doctor-scoped records | Records link to canonical encounter and patient | **BACKEND IMPLEMENTED; FRONTEND DISCONNECTED** for the inspected `DoctorWorkspace` | Confirm original requirements and priority before UI scope is approved |

## Automated integration evidence

The real synthetic patient journey test is `apps/appointments/test_queue_checkin.py::test_pat_registration_to_apt_queue_opd_live_api_integration`. It calls the live Django API views using authenticated API clients against isolated PostgreSQL; it does not mock responses. A fresh run with captured output passed. Synthetic record IDs from that run:

| Stage | Actual response | Persisted relationship evidence |
|---|---|---|
| PAT registration | HTTP 201; UHID `NC-2026-000001`; `phone: null`, `email: null` | Patient row persisted in the test transaction, hospital-scoped; exactly one row with that UHID. |
| APT patient search | HTTP 200; one row returned with the same Patient UUID and UHID | Search result count exactly one; Patient count for UHID exactly one. |
| APT booking | HTTP 201; appointment `99736050-f8bf-487c-b84d-2525134eb5b5`, status `confirmed` | Appointment FK points to patient `75f83610-5e6e-4a48-87dd-61603b633e9e`. |
| Invalid check-in | HTTP 400 for an unapproved counter | Appointment remained confirmed; no Encounter or QueueToken persisted. |
| Valid check-in | HTTP 200; encounter `e59a6967-24a9-4373-80d2-affae79fcbdc`, token `f26ad283-b2a8-4e4f-8d2b-b320f5a09132`, token status `waiting` | Encounter and QueueToken point to the original Patient and Appointment; one QueueToken and one Encounter for that appointment. |
| Assigned doctor queue | HTTP 200; exactly the expected token | Token patient, appointment and encounter IDs match prior stages; another doctor is denied (403). |
| OPD worklist | HTTP 200; one encounter returned | Encounter patient, appointment, queue token IDs and queue status match prior stages. |
| Consultation transitions | Reception call HTTP 200; doctor start and complete HTTP 200 | Encounter/appointment/token progressed to `in_progress` / `in_consultation` / `in_service`, then all to completed. |
| Hospital isolation | Other hospital patient search returned `[]`; direct patient lookup returned 404 | Cross-hospital check-in did not create or alter records. |

The same test also checks idempotent check-in and rollback properties. No duplicate Patient, appointment queue token or encounter was created. The synthetic IDs above exist only in the isolated test run and were not written to shared Neon.

## Regression and platform results

| Area | Exact command / test selection | Database target | Result |
|---|---|---|---|
| PAT/APT/QUE/OPD backend | `pytest --ds=config.settings.test apps/appointments/test_queue_checkin.py::test_pat_registration_to_apt_queue_opd_live_api_integration apps/patients/test_b_cp02_patient_management.py apps/opd/tests.py apps/opd/test_opd_consultation.py` | Isolated local PostgreSQL; `DATABASE_URL` empty | **26 passed, 0 failed** |
| Cross-module API detail | `pytest --ds=config.settings.test --reuse-db -s apps/appointments/test_queue_checkin.py::test_pat_registration_to_apt_queue_opd_live_api_integration` | Isolated local PostgreSQL | **1 passed** with response/persistence details above |
| EMR, prescriptions, laboratory, radiology, attendance | `pytest --ds=config.settings.test --reuse-db apps/emr apps/prescriptions apps/laboratory apps/radiology apps/attendance` | Isolated local PostgreSQL | **50 passed, 0 failed** |
| Focused frontend | `npm test -- --run src/features/opd/DoctorWorkspace.test.tsx src/features/emr/EmrClinicalPanel.test.tsx src/features/emr/EncounterHistoryPanel.test.tsx src/features/prescriptions/PrescriptionPanel.test.tsx src/features/appointments/AppointmentsWorkspace.test.tsx src/features/queue/QueueWorkspace.test.tsx` | Vitest/jsdom; no external services | **6 files, 27 passed, 0 failed** |
| Full frontend | `npm test -- --run` | Vitest/jsdom; no external services | **40 files, 165 passed, 0 failed**. The prior four shared Login/Administration failures are resolved on this baseline. Existing jsdom navigation notices were non-failing. |
| Frontend build / TypeScript | `npm run build` | Local | **Passed**; existing large-chunk warning remains (1,499.72 kB JS). |
| Targeted ESLint | `npx eslint` on OPD, EMR, prescription and radiology consultation files | Local | **Passed, 0 errors** |
| Django system check | `manage.py check --settings=config.settings.test` | Isolated local configuration | **Passed: no issues** |
| Migration consistency | `manage.py makemigrations --check --dry-run --settings=config.settings.test` | Isolated local configuration | **Passed: no changes detected** |
| OpenAPI validation | `manage.py spectacular --validate --file /tmp/opd-openapi-check.yaml --settings=config.settings.test` | Isolated local configuration | **Passed, exit 0** |
| Diff whitespace | `git diff --check` | Local checkout | **Passed** |

Browser automation and manual UI acceptance were not run. Frontend tests use mocked component-level API dependencies; the database-backed journey above supplies live API/database evidence for the backend pipeline.
