# FR-APT Code-Level Integration Inspection

**Review scope:** APT-owned backend and frontend implementation on `feature/patient-opd-integration`. No browser verification, no QUE implementation, and no changes to PAT/OPD/ATT/HR business logic were made in this phase. The repository does not contain the original BRD/FRD/SRS files or the revised Intern 5 allocation artifact; exact requirement wording below is therefore the wording supplied in the APT inspection prompt, not independently verified against those source documents.

## Git and ownership baseline

- Branch: `feature/patient-opd-integration`
- HEAD at inspection start: `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`
- Remote: `https://github.com/ishthiyaqbaig/lakshmi_kishore_hospitality.git`
- Existing PAT changes, `.vite-cache/`, and intentional deletion `docs/design/nextcare_v4_revised.html` were preserved.
- APT source changes are limited to `backend/apps/appointments/services.py`, `backend/apps/appointments/queue_services.py`, and `backend/apps/appointments/tests.py`.

## Requirement traceability

The prompt lists these requirement labels and names, but does not provide full normative prose, or indicate mandatory versus conditional status. Each label is assessed against that supplied name. “Implemented” indicates code-level behavior; end-to-end browser/UAT acceptance is still pending.

| Requirement | Prompt-supplied requirement wording | Frontend | Backend, API and persistence | Actual gap / origin | Integration effect |
|---|---|---|---|---|---|
| FR-APT-01 | Doctor schedule management | Schedule manager uses live `/appointments/doctors/`, `/doctors/{id}/schedules/` and `/schedules/{id}/` API operations. | `DoctorProfile`, `DoctorSchedule`; CRUD, validation, effective ranges, audit, overlap checks and PostgreSQL migration. | No gap for core schedule CRUD. Reception cross-hospital schedule/profile boundaries were missing and are now enforced in APT services. | Does not block Intern 5 completion after regression verification. |
| FR-APT-02 | Department-wise appointment booking | APT workspace selects patient, department, doctor, date, slot and visit type from API data. | `POST /appointments/`; doctor/department consistency, role scope, active schedule and appointment overlap validation. | No confirmed core gap. | No immediate blocker. |
| FR-APT-03 | Walk-in appointment creation | Reception booking flow supports walk-in source. | Appointment and check-in APIs; check-in hands off to existing QUE/OPD workflows. | No confirmed APT-owned gap; broader workflow acceptance needs browser/UAT. | No code blocker; runtime acceptance pending. |
| FR-APT-04 | Online appointment requests | Patient portal request flow is API-backed and presented to Reception for review. | Request submission, approval/rejection, own-patient cancellation and history; notification/outbox integration. | No confirmed APT-owned gap. | No immediate blocker. |
| FR-APT-05 | Appointment rescheduling | Workspace uses live reschedule API and refreshes appointment data. | Atomic slot reservation, versioning/idempotency, audit and notification. | No confirmed core gap. | No immediate blocker. |
| FR-APT-06 | Appointment cancellation | Workspace uses live cancel API and refreshes data. | Cancellable status rules; cancellation releases active slot and records reason/audit. | No confirmed core gap. | No immediate blocker. |
| FR-APT-07 | Follow-up appointment creation | Booking form exposes follow-up visit type. | `VisitType.FOLLOW_UP`; standard booking flow persists it. | No confirmed gap. | No immediate blocker. |
| FR-APT-08 | Doctor availability checking | Availability API drives open slot selection. | `GET /appointments/availability/` evaluates schedule windows, date, existing active reservations and doctor availability. PostgreSQL exclusion constraint is final concurrency guard. | No confirmed gap in the tested workflow. | No immediate blocker. |
| FR-APT-09 | Holiday and leave restrictions | Availability UI consumes available slots; it has no independent leave/holiday integration. | APT schedule/availability code does not read ATT holidays or approved HR leave. ATT has `HolidayCalendar`; HR owns leave records. No approved APT-facing employee-to-doctor/date-range read contract or mapping was found. | Missing cross-module contract and mapping, not an APT policy choice. Prompt itself directs reconciliation with Intern 3 using approved rules. | Blocks claiming the full leave/holiday portion of the FRD, but not the narrower Intern 5 criteria if no applicable assigned doctor unavailability rule was agreed. |
| FR-APT-10 | Appointment confirmation notifications | Appointment workspace displays persisted state; no delivery channel is asserted from frontend. | Durable notification/outbox producers exist for confirmation, rejection, rescheduling, cancellation and reminders. External SMS/email delivery is not established by APT tests. | Delivery depends on configured shared notification channels and their operational acceptance. | Does not block booking/schedule completion; delivery acceptance remains external. |
| FR-APT-11 | Waiting list management | APT does not expose a standalone waitlist management screen. | `AppointmentStatus.WAITING` is part of the appointment state model; queue ordering/promotion and token lifecycle are QUE-owned. No APT waitlist model/API was found. | Distinguish appointment state `waiting` from a waitlist/promotion feature. Implementation is a QUE phase dependency if the original requirement intends waitlist entry/promotion. | Blocks only that full-spec interpretation; do not implement QUE in this phase. |
| FR-APT-12 | Appointment history | Workspace loads per-appointment history. | `GET /appointments/{id}/history/` returns auditable appointment lifecycle events. | No confirmed gap. | No immediate blocker. |
| FR-APT-13 | No-show tracking | Workspace exposes no-show action for eligible confirmed appointments. | `POST /appointments/{id}/no-show/` enforces valid state, blocks active queue token, records audit and emits notification. | No confirmed APT-owned gap. | No immediate blocker. |

## Intern 5 immediate completion criteria

The allocation wording supplied in the prompt is: **“Live booking, calendar and doctor schedules.”** Required evidence supplied in the prompt: slot availability, approval, rescheduling, cancellations, check-in; reconcile attendance/leave with Intern 3 using approved rules; completion when **“Book/reschedule without overlapping slots; assigned doctor sees changes after refresh.”**

APT frontend calls the live backend API, and its API-connected workspace, persistence and refresh path are present. The backend enforces slot exclusivity through locked service transactions and a PostgreSQL exclusion constraint; regression tests exercise overlapping and concurrent bookings. Approval, reschedule, cancellation and check-in routes are implemented. Thus the code-level criteria are implemented. Runtime/browser acceptance remains pending. Leave/holiday reconciliation lacks the approved ATT/HR contract described under FR-APT-09.

## Data, API and concurrency review

- Core appointment fields persist: patient, department, doctor, date, start/end, visit type, booking source, status, remarks, service/service code, actor and transition timestamps. Doctor schedule includes weekday, hours, slot duration and effective dates.
- APIs are under `/api/v1/appointments/`; frontend methods in `frontend/src/features/appointments/api.ts` call the backend via `apiRequest`, not a mock APT implementation.
- Booking and reschedule use idempotency keys, row locking/transaction boundaries, audit events, and PostgreSQL GIST exclusion. Cancellation releases its active interval by moving to a non-active state.
- Supplied field list also includes `Consultation fee`. No fee is stored on the appointment. Consultation services and tariff masters exist outside APT; adding a booking fee requires the approved tariff selection/pricing snapshot contract and its owner, rather than an APT-invented value.
- Supplied status list is represented, with `rejected` additionally available. APT `waiting` status does not itself implement a waitlist.
- Reception cross-hospital read/write exposure was confirmed: list/detail, doctor availability/selection, booking and mutating routes could act across hospitals under broad Reception grants. The APT services now derive R-05 hospital scope from its authorized Reception department and enforce it on appointment and doctor/schedule operations; booking also rejects a patient and department from different hospitals. Added `test_reception_appointment_reads_and_writes_are_hospital_scoped` covers listing, doctor directory, availability, detail, cancellation, cross-hospital booking and mixed patient/department context.

## Verification results

The PostgreSQL container `nextcare-codex-integration-db-1` was confirmed healthy, on the dedicated Compose project and host port 5433. Backend pytest ran with `config.settings.test` against `test_nextcare_dev`; no production or shared database was targeted.

| Check | Result |
|---|---|
| Backend APT suite (`pytest apps/appointments`) | **17 passed** in 239.31 s. One teardown warning said a remaining DB session prevented dropping `test_nextcare_dev`; process exited 0 and test DB was retained for `--reuse-db`. After expanding hospital-isolation assertions to cover doctor schedule list and update, the focused APT test was rerun and **1 passed** in 8.52 s. |
| Frontend APT tests (`npm run test -- src/features/appointments`) | **1 file, 3 tests passed**. |
| Targeted APT ESLint | **Passed**, no output. |
| Frontend production build (`npm run build`) | **Passed**; Vite emitted the existing large-chunk advisory (1.44 MB JS minified). |
| Django system check (`config.settings.test`) | **Passed**, no issues (0 silenced). |
| PAT, OPD, POR and ATT regression suite (`pytest --reuse-db apps/patients apps/opd apps/attendance`) | **57 passed, 1 failed** in 613.89 s. Failure is `apps/opd/tests.py::test_b4_cd02_openapi_schema_and_walkin_queue_regression`: schema generation raises `SchemaGenerationError` because drf-spectacular cannot infer a serializer for external `apps/iam/views.py:133` `DemoPatientRegistrationView`. OPD owns the failing test and IAM owns the view; neither was changed. Other PAT, POR, OPD and ATT tests passed. |
| `git diff --check` | **Passed**, no whitespace errors. |
| Browser/UAT | Not run, per instruction. |

## Verdict

**Intern 5 immediate APT criteria: code-level integrated; the APT automated suite passed.** The full FR-APT list is not fully integrated: holiday/leave coordination depends on an approved ATT/HR contract, waitlist management is QUE-owned if that requirement means waiting-list/promotion, and consultation fee needs an approved tariff contract. Frontend/backend connectivity is code-level integrated; browser/UAT acceptance is pending. Cross-hospital scoping correction is included and covered by the APT suite. An earlier cross-module regression reported an unrelated IAM/OpenAPI schema failure; the final synchronized verification supplement below records its resolution on the current branch.

## Final synchronized verification supplement — 2026-12-18

On the current feature branch, the selected PAT/APT/QUE/OPD backend suite passed **59 tests** against isolated local PostgreSQL, and the previously failing OpenAPI/walk-in regression passed separately (**1 passed**). `manage.py spectacular --validate` also exited 0. The focused PAT/APT/QUE frontend suite passed **25 tests**. The full frontend run had **161 passed and 4 shared login/Administration render expectation failures**; APT tests were not among the failures. Current build/check results and Neon read-only health evidence are in `INTERN5_FINAL_VERIFICATION_HANDOFF.md`. APT holiday/leave, appointment waitlist, tariff and notification dependencies remain open; browser/UAT acceptance is pending.
