# FR-OPD Manual Acceptance Checklist

**Checkout:** `feature/intern5-opd` at `e990960395fb5b67e53b7c9fde9438af82bee155` plus uncommitted OPD changes.
**Preview URL:** `http://127.0.0.1:8080`
**Doctor login route:** `http://127.0.0.1:8080/login/doctor`
**Backend health:** `http://127.0.0.1:8080/api/health/` — HTTP 200.
**Backend readiness:** `http://127.0.0.1:8080/api/ready/` — HTTP 200 (`database: ok`, `redis: ok`).

## Preview preparation and actual result

The Compose frontend and API images were rebuilt from the current checkout and only the `frontend` and `api-web` services were recreated. The running backend's SHA-256 for `apps/opd/consultation_services.py` matches the checkout; the served `index-DUiHd9LY.js` SHA-256 matches `frontend/dist`. The backend reports PostgreSQL and its configured provider is Neon. No migration, seed, clinical API mutation, test or other database write was run against Neon. Redis, Nginx, realtime ASGI, all database volumes and unrelated services were left in place.

The browser-control host returned `The browser access host is unavailable` for both inventory and tab creation. Therefore an authenticated visual preview could not be captured in this session. No account login was attempted, no clinical actions were submitted, and no patient data was created. The application is available for the user at the URL above.

Use only a synthetic patient and appointment explicitly designated for manual testing. Do not use a real patient record. If no authorized synthetic encounter is available in the shared staging data, stop and request a safe synthetic fixture rather than entering clinical information. The previously inspected `doctor.ish` account had an R-03 assignment with a NULL department while its DoctorProfile is assigned to `OPD-GEN`; the API intentionally denies this mismatch. Use a Doctor account whose active R-03 assignment department matches its active DoctorProfile, or have the authorized Administration owner resolve the mismatch before testing.

## Navigation

1. Open `http://127.0.0.1:8080/login/doctor` and sign in with an authorized Doctor account. Enter credentials only in the browser.
2. Confirm the active workspace is **Doctor** and select **Overview** for Upcoming Appointments, **Consultations** for the worklist, or **Patients** for the broader authorized list.
3. Open a confirmed appointment or checked-in encounter. The consultation route is `/portal/doctor/consultation/{encounter-id}`.
4. Inspect patient/encounter detail and the nursing handoff, then the encounter's consultation actions. New OPD actions are mounted in `DoctorOpdActionsPanel`; laboratory ordering reuses `DoctorLabOrderPanel`.

## Acceptance record

Current actual result for every workflow below: **BLOCKED — browser host unavailable; no authenticated UI interaction or clinical API request was made.** API responses, persisted record references and updated dashboard states are intentionally unreported because none were observed. Fill those fields during manual testing; do not treat code-level tests as runtime acceptance.

| Feature | User action | Expected result | Actual result / API response / persisted reference / dashboard state | Authorization check | Status |
|---|---|---|---|---|---|
| Upcoming Appointments | Sign in as correctly department-scoped Doctor; open Overview; refresh. | Confirmed future appointments assigned to that Doctor appear with patient identity, time, department and status, separate from checked-in worklist items. | Not run; no request sent. Record list response IDs and visible state during UAT. | Assigned Doctor sees own hospital/profile appointments; peer Doctor cannot see them. | BLOCKED — browser unavailable |
| Consultation Worklist | Open Consultations and select an assigned checked-in encounter. | Correct patient, appointment and encounter details open; identity is consistent with queue token. | Not run; no request sent. Record encounter/appointment/queue IDs during UAT. | Unassigned doctor and another hospital receive no access. | BLOCKED — browser unavailable |
| Patient/encounter details | Inspect selected encounter and existing history/clinical panels. | Correct patient history, chief complaint, examination, diagnoses and notes display using current authorized contracts. | Not run; no patient details read. Record relevant GET response status and encounter reference during UAT. | Only authorized patient/encounter scope is readable. | BLOCKED — browser unavailable |
| Nursing vital signs | Inspect completed nursing assessment for selected encounter. | Assessment is associated with the selected encounter and displayed once with captured vital signs. | Not run; no Nursing API request made. Record assessment/encounter reference during UAT. | Assigned doctor can read completed assessment only within authorized encounter/hospital scope. | BLOCKED — browser unavailable |
| Specialist referral | In Consultation actions, select an allowed target, enter clinically approved reason/urgency and create. On the receiving Doctor account, acknowledge/complete; exercise cancel only where state permits. | Referral response and list show one encounter-linked referral; receiving side sees the same referral; UI refreshes. | Not run; no referral created. Record POST/GET status, referral ID, audit reference if visible and refreshed state. | Reject inactive/foreign-hospital targets, unauthorized encounter and unrelated Doctor access. | BLOCKED — browser unavailable |
| Admission recommendation | Enter recommendation fields for the synthetic encounter and submit. | One recommendation is persisted and listed; handoff event is queued; UI states that this is not an inpatient admission. | Not run; no recommendation created. Record POST/GET status, recommendation ID and handoff correlation/outbox ID if available. | Only authorized assigned Doctor can create; cross-hospital target denied. | BLOCKED — browser unavailable |
| Structured follow-up | Load the plan, enter date/department/instructions/warning signs and save; refresh. | GET/PUT round-trips the plan; legacy free-text follow-up remains; repeated updates do not duplicate its summary. | Not run; no plan saved. Record GET/PUT responses and plan/encounter ID. | Assigned Doctor only; foreign-hospital department denied. | BLOCKED — browser unavailable |
| Laboratory order | Select a catalog investigation/package in the existing panel and submit against the selected encounter. | One order appears with the selected patient and encounter references; panel reports its order number and clears submitted selections. | Not run; no order created. Record POST `/api/v1/lab/orders/` status, order ID/number and visible state. | Doctor's authorized department and hospital; wrong patient/encounter linkage rejected. | BLOCKED — browser unavailable; Intern 2 acceptance pending |
| Medical certificate | Create a certificate using the approved existing fields; list, download private PDF, and cancel only if appropriate. | Certificate persists and is listed; authorized PDF downloads; cancellation follows existing contract and refreshes list. | Not run; no certificate created/downloaded. Record POST/GET/PDF/cancel results and certificate ID. | Unauthorized user cannot retrieve PDF; hospital/encounter permissions enforced. | BLOCKED — browser unavailable |
| Consultation summary | Use Download consultation summary PDF. | Authorized PDF is returned for selected encounter and opens/downloads with the correct encounter summary. | Not run; no PDF requested. Record GET response status and encounter reference. | Unauthorized encounter access denied and audited. | BLOCKED — browser unavailable |
| Doctor/patient isolation | Compare two authorized Doctors in the same department and, if available, an out-of-scope hospital account using synthetic fixtures. | Each Doctor sees only their own appointment and assigned encounters; no other patient's detail leaks. | Not run; no patient data accessed. Record own-list success and peer/cross-hospital denial status without recording patient details. | Peer appointment/detail denied; invalid or mismatched role grant/department denied; receptionist's separately authorized appointment access remains intact. | BLOCKED — requires authenticated role accounts and synthetic fixtures |

For each executed row, record the exact HTTP status and response identifiers in a secure test record. Do not paste credentials, tokens, patient names, UHIDs, clinical notes, or sensitive response bodies into this repository report.

## External module acceptance

### Intern 1 — IPD recommendation handoff

1. OPD Doctor creates the recommendation through `POST /api/v1/opd/encounters/{encounter_id}/admission-recommendation/` using the synthetic encounter. Confirm one OPD recommendation record and the existing handoff/outbox event are created.
2. An authorized IPD user lists/opens that exact recommendation, then calls `POST /api/v1/ipd/recommendations/{recommendation_id}/acknowledge/` with an idempotency key. Existing IPD regression expects HTTP 200 and status `ipd_acknowledged`.
3. The IPD owner verifies correct patient/recommendation identity, role/hospital scope and no duplicate admission. If continuing through admission, use an authorized IPD clinician and a clean test bed through `POST /api/v1/ipd/admissions/`; do not treat OPD recommendation creation as admission. Existing IPD tests expect missing bed and unclean bed to fail without creating an Admission.
4. Record the IPD acknowledgement and any admission response/record references. Until this receiver workflow is exercised by Intern 1, IPD acceptance remains **pending**.

### Intern 2 — Laboratory order handoff

1. From the selected synthetic OPD encounter, submit one investigation/package via the existing LAB endpoint `POST /api/v1/lab/orders/` with the canonical `patient_id`, `encounter_id`, `ordering_department_id`, selected test/package IDs, priority, clinical notes and `Idempotency-Key`.
2. Intern 2 verifies the resulting LabOrder references that patient and encounter, appears once in the Laboratory worklist, and respects hospital/department authorization and idempotency.
3. Record the response status and order ID/number, with sensitive patient fields omitted. LAB owner acceptance remains **pending** until this workflow is run.

### Procedure recording

FR-OPD row 12 remains blocked. No approved canonical OPD procedure model/API/catalog is available. Do not create a generic procedure record or infer clinical, billing, OT or IPD ownership. Resume only after the responsible owner approves the canonical contract, fields, permissions, patient/encounter relation and audit behavior.

## Preview and service inventory

| Service | URL / state |
|---|---|
| Frontend / Nginx | `http://127.0.0.1:8080` — HTTP 200; serves current bundle `index-DUiHd9LY.js` |
| Backend | `http://127.0.0.1:8080/api/health/` — HTTP 200, status `ok` |
| Backend readiness | `http://127.0.0.1:8080/api/ready/` — HTTP 200, database and Redis `ok` |
| API docs | `http://127.0.0.1:8080/api/docs/` — not opened in this session |
| Redis / realtime | Existing containers retained; no worker or scheduler was started |

No source, permission, account, shared database, unrelated project or external module changes were made in this preparation phase. No migration, seed, browser-host automation, clinical action, test, commit, push or merge was performed.
