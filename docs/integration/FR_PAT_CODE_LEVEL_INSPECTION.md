# FR-PAT Code-Level Integration Inspection

Inspection date: 2026-12-17
Repository: `D:/Nextcare-lakshmi_kishore_hospitality`
Branch: `feature/patient-opd-integration`
Inspected commit: `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`

This document records the initial static-inspection baseline only. Subsequent corrections, automated test results, and reassessed requirement statuses are recorded in [FR_PAT_AUTOMATED_VERIFICATION_REPORT.md](FR_PAT_AUTOMATED_VERIFICATION_REPORT.md).

## A. Module identification and scope

Scope: static inspection of Patient Registration & Management (FR-PAT), with corrections permitted only for confirmed defects owned by PAT. The user brief prohibits browser verification and automated checks absent separate approval. No tests, builds, lint, type checks, migrations, servers, or browser workflows were run. No commit, push, or merge was made.

Git safety gate: repository root `D:/Nextcare-lakshmi_kishore_hospitality`; origin fetch/push `https://github.com/ishthiyaqbaig/lakshmi_kishore_hospitality.git`; expected and current branch `feature/patient-opd-integration`; HEAD `44ef87b1d395bd7c27d5eecf8bf9c67128c88187` (`44ef87b Repair nursing demo department grants`). At inspection start, there were no staged or tracked unstaged changes and `.vite-cache/` was untracked. It was preserved. Final status is recorded in section S.

## B. Requirements and source documents

Available: user-supplied FR-PAT inspection brief (the requirements transcribed below); `docs/frontend/MODULE_IMPLEMENTATION_MATRIX.md`; `docs/integration/FRONTEND_BACKEND_INTEGRATION_MATRIX.md`; `docs/integration/07_TEST_EXECUTION_REPORT.md`; `docs/integration/08_REMAINING_BLOCKERS.md`; `docs/integration/02_API_CONTRACT_RECONCILIATION.md`; `docs/integration/03_AUTHENTICATION_AND_RBAC_VERIFICATION.md`; `docs/integration/04_DATABASE_INTEGRITY_REPORT.md`; `docs/integration/05_CROSS_MODULE_WORKFLOW_VERIFICATION.md`; `docs/integration/06_DASHBOARD_INTEGRATION_REPORT.md`; `docs/integration/09_INTEGRATED_SYSTEM_SETUP.md`; `docs/pending-policy-register.md`; and `contracts/openapi/nextcare-v1.yaml`.

Not found in the repository file inventory: the named hospital BRD/FRD/SRS source document, FRD section 11 as a separate file, the revised intern allocation, and consolidated frontend UX/RBAC requirements. The pasted brief is therefore the only direct source for the 16 official FR-PAT requirements and Intern 5 allocation in this inspection. Historical matrices describe PAT as partially connected; their historical runtime claims were not treated as current evidence. OpenAPI and implementation were inspected for route/contract alignment, but a full generated-schema diff was not executed.

Policy/ownership constraints in available docs: blood-unit release remains blocked on clinical policy; patient merge execution is described as an MRD phase-6 operation and requires segregated approval; ABDM external verification is not performed by manual staff sighting; external payer/scheme connectivity and mappings are not approved; document-file consent attachment is disabled pending the authorized DocumentFile contract. These were not implemented or inferred.

Official requirements: FR-PAT-01 new registration; -02 automatic unique UHID; -03 existing-patient search; -04 duplicate identification; -05 demographic updates; -06 emergency/temporary registration; -07 patient card; -08 photograph upload where appropriate; -09 emergency contacts; -10 guardians/dependents; -11 referral; -12 consent; -13 authorized merge; -14 visit history; -15 insurance/scheme eligibility; -16 optional ABHA subject to requirements.

Intern 5 priorities: live directory, registration, identity records; verify duplicate review, guardian and contact management, consent, assisted registration, UHID uniqueness, optional contact information, scoped search. Completion conditions include contact-free registration, unique generated UHID, persisted patient, and rejection of unauthorized access.

## C. Source inventory

| File | Layer / responsibility | FR IDs | Inspection |
|---|---|---|---|
| `frontend/src/app/App.tsx` | Routes and app providers | all UI | Inspected |
| `frontend/src/features/iam/WorkspaceView.tsx` | Authorized portal/dashboard mounting and reception profile routes | 01–05, 09–12 | Inspected |
| `frontend/src/features/patients/PatientRegistrationForm.tsx` | Registration form, validation, submission, success/error | 01,02,04,06,09–12,16 | Inspected |
| `frontend/src/features/patients/PatientDirectoryPanel.tsx` | Search, profile, updates, duplicate candidate review | 03–05,09,10,12 | Inspected |
| `frontend/src/features/patients/PatientSubResourcesSection.tsx` | Guardian/contact/identifier/consent UI actions | 08–12,16 | Inspected |
| `frontend/src/features/patients/api.ts` | PAT HTTP methods and paths | 01–05,09–13,16 | Inspected |
| `frontend/src/features/patients/types.ts` | Frontend request/response contracts | 01–16 | Inspected |
| `backend/config/urls.py` | API root registration | 01–16 | Inspected |
| `backend/apps/patients/urls.py` | PAT URL routes | 01–13,16 | Inspected |
| `backend/apps/patients/views.py` | Endpoint methods, serializers, permissions | 01–05,09–13,16 | Inspected |
| `backend/apps/patients/serializers.py` | Input/output validation and API field mapping | 01–05,09–13,16 | Inspected |
| `backend/apps/patients/services.py` | Registration, UHID call, query scoping, update, duplicate candidates | 01–05,09–13 | Inspected |
| `backend/apps/patients/subresources.py` | Guardian, contact, identifier, consent persistence and audit | 09,10,12,16 | Inspected |
| `backend/apps/patients/models.py` | Patient identity and subresource database models/constraints | 01–16 | Inspected |
| `backend/apps/patients/dependencies.py` | Shared UHID/idempotency interfaces and audit/outbox dependencies | 01,02 | Inspected |
| `backend/apps/patients/permissions.py` and `backend/apps/iam/permissions.py` | Central portal permission enforcement | all protected operations | Inspected |
| `backend/apps/patients/migrations/0001_initial.py`–`0005_*.py` | PAT schema history and constraints | 01–16 | Inspected |
| `backend/apps/administration/services.py` | Shared sequence allocator called by PAT | 02 | Read-only ownership dependency |
| `backend/apps/emergency/*` | Temporary/unidentified emergency pathway owner | 06,13 | Read-only boundary check; not modified |
| `backend/apps/insurance/*`, `backend/apps/government_schemes/*` | Insurance/scheme data owners | 15 | Read-only boundary check; not modified |
| `backend/apps/appointments/*`, `backend/apps/opd/*` | Visit/encounter data owners | 14 | Read-only boundary check; not modified |
| `backend/apps/mrd/*` | Medical-record authorization and merge-related integration | 13 | Read-only boundary check; not modified |
| `contracts/openapi/nextcare-v1.yaml` | Canonical API schema | endpoints | Inspected for PAT schemas/routes |
| PAT frontend/backend test files | Existing regression coverage evidence only | 01–16 | Read, never executed |

Key source evidence (line numbers are repository source lines):

- Routes and mounted dashboard: `frontend/src/app/App.tsx:24-58`; `frontend/src/features/iam/WorkspaceView.tsx:71-100,221-228,367-380`.
- Registration payload, optional contact handling, validation and actual response handling: `frontend/src/features/patients/PatientRegistrationForm.tsx:135-189,192-221,262-311,313-380`; typed contract `frontend/src/features/patients/types.ts:45-86`.
- Directory/profile and duplicate workflow: `frontend/src/features/patients/PatientDirectoryPanel.tsx:213-260,396-415,1120-1211`; API paths `frontend/src/features/patients/api.ts:23-85`.
- API root, authentication credentials and explicit mock switch: `frontend/src/lib/api/client.ts:1-3,43-85`; mock mode declaration `frontend/src/services/mock/provider.ts:5`.
- API routing: `backend/config/urls.py:24-25`; PAT subroutes `backend/apps/patients/urls.py:1-74`.
- Endpoint permission maps and handlers: `backend/apps/patients/views.py:63-143,146-194,197-232,262-286,298-534`.
- Registration validation and payload field declarations: `backend/apps/patients/serializers.py:191-346`; patch allow-list and immutable checks `:463-645`; detail response mapping `:648-701`.
- Patient persistence and nested rows: `backend/apps/patients/services.py:178-182,254-485`; directory search/scope `:633-691`; updates/audit `:746-881`; duplicate candidates `:884-912`.
- Models and constraints: `backend/apps/patients/models.py:110-259,309-468`; schema constraints in `backend/apps/patients/migrations/0001_initial.py:175-195`.
- Subresource writes: `backend/apps/patients/subresources.py:167-338,545-684`; shared allocator adapter `backend/apps/patients/dependencies.py:48-49,105-110`; allocator contract `backend/apps/administration/services.py:178-193`.
- Authorization and hospital/dept scope: `backend/apps/patients/permissions.py:5-58`; doctor and hospital-scoped query/detail checks `backend/apps/patients/services.py:555-565,633-661`.
- Historical status references: `docs/frontend/MODULE_IMPLEMENTATION_MATRIX.md:9`; `docs/integration/FRONTEND_BACKEND_INTEGRATION_MATRIX.md:11`; blockers/policy `docs/integration/08_REMAINING_BLOCKERS.md:7-15`, `docs/pending-policy-register.md:1-40`.

## D. Frontend findings

`App.tsx` mounts the general `/portal/:slug/...` route into `WorkspaceView`. The reception workspace mounts `PatientRegistrationForm` and `PatientDirectoryPanel`; `/portal/:slug/patients/:patientProfileId` resolves to the reception profile panel. The PAT screens are not independently routed for every FRD screen.

Registration sends JSON through `registerPatientApi` to `POST /patients/` with an idempotency key. It validates first name and requires DOB or approximate age; phone, alternate phone, email, sex, blood group, address, guardian, emergency contact and consent remain optional. Submission prevents duplicate clicks; the backend response's `id` and `uhid` are displayed and the returned patient id is passed to profile navigation. Errors are surfaced without a success state. Reception increments a directory refresh key after success.

Directory supports name/UHID/primary phone search, identity-status filtering, ordering, page and page size. It fetches persisted summaries, profile details and sends PATCH updates. Profile contains advisory duplicate candidate search and “Inspect record” action. Registration also shows post-registration advisory duplicate candidates. Neither workflow confirms identity, rejects a registration, nor merges records; no automatic merge is performed. User brief acceptance requiring review before conflicting registration therefore remains only partially satisfied.

Guardian, emergency contact and consent screens are mounted as profile subresources. Their API handlers update local profile state after successful requests; errors stay visible. Identifier UI includes ABHA-number/address entry and labels staff sighting separately from external ABDM verification. No photo upload, PAT visit-history screen, or patient-card generation action was found. Insurance appears in patient portal coverage APIs but does not constitute a staff registration/eligibility workflow.

The generic API client has a configured mock-mode branch (`VITE_API_MODE === "mock"`). PAT calls use this client; when that explicit mode is configured, persistence is local mock behavior. The mode is not silently triggered by a failed live request. Production configuration was not executed or inspected at runtime; treat mock-mode use in deployment as a configuration risk, not evidence of a current production defect.

## E. Backend findings

`backend/config/urls.py` includes `apps.patients.urls` at `/api/v1/patients/`. PAT registers collection, detail, duplicate-candidates, guardian, emergency-contact, identifier, consent, consent-withdrawal and portal-related endpoints. Collection GET/POST and detail GET/PATCH have explicit permission maps. PAT API requires a centrally authorized portal session, action grant, workspace and role; doctor reads require department scope and patient-to-department association checks. Query and detail operations filter by the active hospital selected by `_resolve_active_hospital()`.

Registration serializer accepts optional contact values and maps API fields to Patient model fields. `register_patient` runs in `transaction.atomic()`, calls the shared administration sequence allocator, `full_clean()`s and persists Patient and nested guardian/contact/consent/identifier rows, then returns `PatientDetailSerializer` including the generated UUID and UHID. An `(hospital, uhid)` unique database constraint remains the final uniqueness guard. The shared allocator source describes an atomic sequence and `NC-YYYY-NNNNNN` format; concurrency behavior relies on that shared implementation and is not runtime-verified in this phase.

Duplicate matching is advisory, hospital-filtered, excludes merged identities, masks phone in results, and only returns candidates. PATCH has an explicit allow-list and rejects immutable/unknown fields; update and subresource operations use transactions, row locks, and audit events. Guardian/contact changes preserve distinct records and inactive state; consent is append-only and withdrawal records status, timestamp, reason and audit. Identifier active-value uniqueness is database constrained.

No PAT-owned endpoint/model/upload implementation was found for patient card, photograph, patient visit history, or insurance eligibility. Temporary identity is handled in Emergency, and encounter history in APT/OPD; PAT code does not provide their FRD screens. Merge lineage exists, but its model comment and integration docs place execution in segregated MRD workflow; no PAT merge action exists. No migration was applied or generated.

## F. Registration field synchronization matrix

“Serializer/model” are actual API and persistence names. **Present** means statically mapped end to end; **gap** means documented field is absent or only partial. Name requirement in this implementation is first name, relaxed for temporary emergency registration outside the regular PAT endpoint.

| Documented field | Frontend field | API field | Serializer field | Model field | Required / optional | Validation match | Status |
|---|---|---|---|---|---|---|---|
| UHID | Returned display only | response `uhid` | read-only | `uhid` | generated | shared allocator + unique hospital constraint | Present |
| Patient name | `firstName`, middle/last | `first_name`, `middle_name`, `last_name` | same | same | first name required | trimmed and nonblank | Present |
| DOB | `dateOfBirth` | `date_of_birth` | same | same | optional if age known | future DOB rejected | Present |
| Approximate age | `approximateAge` | `approximate_age` | maps to `age_years_estimate` | `age_years_estimate` | conditional if DOB unknown | integer 0–130; shared check constraint | Present |
| Sex/demographics | `sex`; no dedicated gender identity input found in registration | `sex`, `blood_group` | `sex`, `blood_group` | `sex_at_registration`, `blood_group` | optional | choices align | Partial: no blood-group verification status |
| Blood group verified status | Not exposed | Not present | Not present | Not present | requirement says status recorded | N/A | Gap |
| Mobile | `phone` | `phone` | `phone` | `mobile_primary` | optional | same 6–20 character phone pattern | Present |
| Alternate mobile | `mobileSecondary` | `mobile_secondary` | same | `mobile_secondary` | optional | same phone pattern | Present |
| Email | `email` | `email` | same | `email` | optional | email format, lowercased | Present |
| Address | `addressLine`, `addressLine2` | `address_line`, `address_line_2` | same | `address_line_1`, `address_line_2` | appropriate/optional | max lengths align | Present |
| Village | `village` | `village` | same | `village_or_locality` | optional | max 120 | Present |
| Taluk/Mandal | `mandal` | `mandal` | same | `mandal_or_taluk` | optional | max 120 | Present |
| District | `district` | same | same | same | optional | max 100 | Present |
| State | `state` | same | same | same | optional; frontend defaults Andhra Pradesh | max 100 | Present, default is UI convenience |
| PIN | `pinCode` | `pin_code` | same | same | optional | exactly six digits in UI/API/DB | Present |
| Preferred language | `preferredLanguage` | same | same | same | configurable, default en | choices currently en/te | Partial: only two configured languages |
| Guardian name | `guardianName` | nested `guardian.full_name` | nested `full_name` | `PatientGuardian.guardian_name` | when applicable | required only if included | Present |
| Emergency contact | `emergencyName` etc. | nested `emergency_contact.*` | same | `PatientEmergencyContact.*` | optional | name required if a contact is submitted; phone optional | Present |
| Referral source | `referralSourceType` and party fields | `referral_source_type`, `referring_*` | same | same | optional | choices/lengths align | Present |
| Insurance/scheme | Not in staff registration | none in PAT registration | none | none on Patient | when applicable | external module contracts | PAT gap / external integration |
| ABHA number | Identifier subresource form | `identifiers[]` or identifier endpoint | identifier fields | `PatientIdentifier` | optional | format validation; local sighting only | Partial: no explicit consent gate or ABDM verification |
| Registration date | Not user-entered | response `registered_at` | output only | `registered_at` default timezone.now | automatic | generated by backend | Present |
| Patient photograph | No input | none | none | none | where appropriate | no validation/storage path | Not implemented |

## G. Endpoint synchronization matrix

Base prefix `/api/v1` is configured in the frontend client unless overridden. Backend URL root is `backend/config/urls.py`.

| Frontend API function | HTTP path | Backend view | Serializer/service/model | Result |
|---|---|---|---|---|
| `registerPatientApi` | POST `/patients/` | `PatientCollectionView.post` | registration serializer → `register_patient` → Patient + nested rows | Aligned |
| `listPatientsApi` | GET `/patients/` | `PatientCollectionView.get` | `list_patients_queryset` → paginator → summary serializer | Aligned |
| `getPatientDetailApi` | GET `/patients/{id}/` | `PatientDetailView.get` | hospital-filtered detail + scoped permission | Aligned |
| `patchPatientApi` | PATCH `/patients/{id}/` | `PatientDetailView.patch` | allow-list serializer → `update_patient` | Aligned |
| `getDuplicateCandidatesApi` | GET `/patients/duplicate-candidates/` | `PatientDuplicateCandidatesView.get` | advisory matching → candidate serializer + pagination | Aligned |
| guardian APIs | GET/POST/PATCH `/patients/{id}/guardians[/<guardian_id>]` | guardian collection/detail views | guardian serializers + `subresources.py` + PatientGuardian | Aligned |
| contact APIs | GET/POST/PATCH `/patients/{id}/emergency-contacts[/<contact_id>]` | emergency contact views | contact serializers + `subresources.py` + PatientEmergencyContact | Aligned |
| identifier APIs | GET/POST/PATCH `/patients/{id}/identifiers[/<identifier_id>]` | identifier views | identifier serializers/services + PatientIdentifier | Aligned; ABHA policy incomplete |
| consent APIs | GET/POST `/patients/{id}/consents/`; POST `/.../{consent_id}/withdraw/` | consent collection/withdraw views | consent serializers + `subresources.py` + PatientConsent | Aligned; document attachment intentionally blocked |
| card/photo/visit-history/merge staff APIs | No frontend calls found | No matching PAT endpoint/action found | No complete PAT persistence flow | Missing or owned by external workflow |

## H. Workflow verification matrix

| Workflow | Static result | Evidence / limitation |
|---|---|---|
| Registration and persistence | Implemented at code level | Form → client → view → serializer → transaction/service → model → serialized response. Runtime not checked. |
| UHID uniqueness | Implemented at code level | Shared sequence allocator + DB uniqueness `(hospital, uhid)`; no concurrency execution. |
| Existing patient search | Implemented at code level | Directory search and hospital/doctor-scoped queryset; search criteria include UHID, first/last/normalized name, primary mobile. |
| Duplicate review | Partial | Separate advisory lookup and inspect-record action; no confirmation/resolution workflow or merge in PAT. |
| Demographic update/profile | Implemented at code level | Reception profile reads and PATCH allow-list; no runtime refresh evidence. |
| Emergency/temporary registration | External/partial | Patient model allows temporary identity, but ordinary PAT registration serializer creates regular records; emergency owns temporary flow. |
| Patient card | Not implemented in PAT | No card action or generation component found. |
| Photograph upload | Not implemented in PAT | No file input/upload endpoint/storage path found. |
| Emergency contacts | Implemented at code level | Optional nested or subresource management with persisted patient FK and audit. |
| Guardians/dependents | Partial | Guardian management is present; dependent/legal-access semantics are not implied or implemented by guardian linkage. |
| Referral information | Implemented at code level | Fields mapped through form, API serializer, Patient model and response. |
| Consent | Implemented at code level | Explicit records and withdrawal trail; document attachment blocked pending external contract. |
| Record merge | Policy/ownership blocked | No PAT merge operation; merge entity and MRD integration reflect segregated-duty workflow. |
| Visit history | Missing in PAT UI | Encounter data belongs to other modules; no PAT patient-history screen/API workflow found. |
| Insurance/scheme eligibility | External/partial | No staff PAT registration fields; INS/GOV own integration, external eligibility response not approved. |
| ABHA | Partial | Optional identifier format support exists; no external ABDM verification, and consent policy linkage is not evidenced. |

## I. Requirements traceability matrix

| ID | Requirement | Frontend | Backend/API/database | Authorization | Status |
|---|---|---|---|---|---|
| FR-PAT-01 | New patient registration | Reception form mounted | POST, serializer, atomic model writes, response | R-05 + FR-PAT CREATE | VERIFIED AT CODE LEVEL; runtime remains unverified |
| FR-PAT-02 | Automatic unique UHID | Uses returned value | Shared allocator + hospital/UHID unique constraint | Registration permission | VERIFIED AT CODE LEVEL; concurrency needs runtime test |
| FR-PAT-03 | Existing patient search | Directory search/paging/profile | GET collection/detail, scoped queryset | R-05/R-03; department/hospital checks | VERIFIED AT CODE LEVEL |
| FR-PAT-04 | Duplicate identification | Advisory search, inspect candidate; post-create warning | Hospital-filtered advisory match | Reception view permission | PARTIALLY IMPLEMENTED; no approved resolution/merge action |
| FR-PAT-05 | Demographic updates | Profile edit and refresh | PATCH allow-list, transaction, audit | Reception UPDATE | VERIFIED AT CODE LEVEL |
| FR-PAT-06 | Emergency/temporary registration | Not in PAT form | Temporary model option but regular PAT create; Emergency owns temp path | External ER permission | EXTERNAL DEPENDENCY BLOCKED / PARTIAL |
| FR-PAT-07 | Patient ID card | No screen/action | No PAT card endpoint | N/A | NOT IMPLEMENTED |
| FR-PAT-08 | Photograph upload | No file input | No PAT upload serializer/model path | N/A | NOT IMPLEMENTED |
| FR-PAT-09 | Emergency contact management | Optional form + profile subresource | Persisted related model and audit | Reception UPDATE | VERIFIED AT CODE LEVEL |
| FR-PAT-10 | Guardian/dependent management | Guardian profile subresource | Persisted guardian relation; portal delegation separate | Reception UPDATE; relationship does not grant portal access | PARTIALLY IMPLEMENTED (guardian); dependent workflow not evidenced |
| FR-PAT-11 | Referral information | Form fields | Serializer/model/response mapping | Reception CREATE/UPDATE | VERIFIED AT CODE LEVEL |
| FR-PAT-12 | Consent recording | Explicit capture/withdraw UI | Persisted ledger, actor/time, audit | Reception UPDATE | PARTIALLY IMPLEMENTED; attachment contract blocked |
| FR-PAT-13 | Authorized patient merge | No PAT merge action | Lineage model; execution assigned to segregated MRD flow | Policy-controlled | EXTERNAL DEPENDENCY BLOCKED / PARTIAL |
| FR-PAT-14 | Visit history | No PAT visit-history screen | Encounter/appointment data lives in APT/OPD | Cross-module scopes | NOT IMPLEMENTED in PAT workflow |
| FR-PAT-15 | Insurance/scheme eligibility | Not in staff PAT registration | INS/GOV endpoints; no PAT eligibility persistence | External mappings/response unapproved | EXTERNAL DEPENDENCY BLOCKED / PARTIAL |
| FR-PAT-16 | Optional ABHA | Identifier form and format checks | PatientIdentifier persistence | Reception UPDATE | PARTIALLY IMPLEMENTED; consent/ABDM integration not evidenced |

## J. Database integration

`Patient` has UUID PK, protected HospitalProfile FK, UHID, regular/temporary type, demographics, contact/address, referral and registration metadata, portal user relation, merge pointer and audit actor ids. Migrations 0001–0005 create patient and related tables/constraints. `(hospital, uhid)` is unique; regular patients require first name and DOB or age; age and PIN have checks; self-merge is prohibited. Guardian, emergency contact, consent, identifier and merge lineage use protected FKs. Identity and consent models use a non-deletable mixin; subresource mutation code uses transactions, row locks/idempotency and audit events.

Limitations: no PAT photograph field/storage; no insurance eligibility row; no blood-group verification metadata; no PAT visit-history table because visits are owned elsewhere. Migration/model consistency was statically compared, but migration state checks and database behavior were not run. Registration hospital resolution selects the first active HospitalProfile; whether the deployment is strictly single-hospital is not established by supplied authoritative requirements, so no tenancy change was made. This remains an architectural point for runtime/configuration confirmation, not a confirmed leakage finding.

## K. Authorization and security

Direct PAT API methods have permission maps and allowed workspace/role lists. Mutations require an authenticated centrally granted session. Doctor patient reads enforce department scope; patient queries and detail fetches filter by active hospital. PATCH rejects immutable and unknown fields; merged records are immutable; subresource updates bind child IDs to the selected patient; identity merge model requires distinct requester and approver. Contact values are optional and duplicate results mask phone.

Static code supports unauthorized access rejection, but no tests or runtime requests were executed. External access to patient photos cannot be assessed because no photo feature exists. Guardian association itself does not authorize patient portal delegation.

## L. Mock and placeholder findings

The common API client uses mock storage only when `VITE_API_MODE` is explicitly `mock`; it does not fall back after a failed live request. Existing matrix labels PAT API-backed, while describing earlier runtime verification historically. No production mock dependency was demonstrated from source alone. `PatientPortalDependencyPanel` contains synthetic preview labels for a patient-portal dependency, outside staff registration; it must not be interpreted as PAT persistence evidence.

## M. External dependency blockers

| Dependency | Actual boundary | Impact | Owner/blocker |
|---|---|---|---|
| Shared UHID sequence | PAT calls `apps.administration.services.allocate_uhid()` | Static contract exists; concurrency requires separate verification | Administration; no blocker in source |
| Emergency temporary identity | ER owns unidentified/temporary registration and reconciliation | PAT does not provide emergency workflow | Emergency module and approved reconciliation policy |
| Encounter/visit history | APT/OPD own encounter records | PAT history view absent | Cross-module read contract/scope |
| Patient merge | Model lineage and docs point to segregated MRD execution | No PAT merge button/action | MRD ownership and merge approval policy |
| Insurance/scheme eligibility | INS/GOV modules; external payer/scheme contracts not approved | Eligibility not verified during PAT registration | Insurance/Government schemes and policy owner |
| ABHA | Local identifier storage only | Consent gate/ABDM external check absent | ABDM contract and consent policy |
| Consent document attachment | Serializer rejects `document_id` until DocumentFile integration | Cannot attach source document | MRD/document owner |
| Patient photo | No storage/upload contract found | Upload cannot be safely completed | Storage/security policy and owner |

## N. Prioritized issue register

These are confirmed requirement gaps (not speculation). They remain distinct from runtime defects. No issue was modified because those requiring additional field policy, media contracts, external module ownership, or approved workflow decisions cannot be safely inferred from this brief alone.

| Issue | Severity | Requirement | Actual / expected | Impact and root cause | PAT ownership / verification | Status |
|---|---|---|---|---|---|---|
| PAT-ISSUE-001 | P2 | FR-PAT-04 | Advisory lookup exists; approved duplicate review/resolution action is not evidenced | Duplicate warning does not prevent or resolve identity conflict; no approved resolution behavior found | PAT UI/API, but resolution policy required; static workflow review then approved tests | Unresolved/policy-bound |
| PAT-ISSUE-002 | P2 | Registration field requirement | Blood group persists, but there is no verified status or verifier metadata | Requirement explicitly asks verification status; current schema cannot express it | PAT model/API/UI; need owner definition of what constitutes verification and actor/time semantics | Unresolved; policy detail needed |
| PAT-ISSUE-003 | P2 | FR-PAT-07 | No patient identification-card workflow found | Card format/action/export contract not present | PAT UI; approval needed for card content/format | Unresolved |
| PAT-ISSUE-004 | P2 | FR-PAT-08 | No photo upload path found | No validation/storage/retrieval authorization contract | PAT UI/API plus storage owner; upload policy needed | Unresolved |
| PAT-ISSUE-005 | P2 | FR-PAT-14 | No PAT visit-history workflow | Visit data is in APT/OPD and no PAT history view/contract found | Cross-module read-only contract required | Unresolved/external |
| PAT-ISSUE-006 | P2 | FR-PAT-15 | No PAT staff registration eligibility fields/read workflow | Eligibility owned by INS/GOV, with external scheme contracts unapproved | External module/policy boundary | Unresolved/external |
| PAT-ISSUE-007 | P2 | FR-PAT-16 | ABHA ID can be stored with local format checks, but consent association is not enforced/evidenced | Identifier storage and explicit consent ledger are separate; required consent linkage rules unavailable | PAT and ABDM contract; approval needed before enforcement | Unresolved/policy-bound |
| PAT-ISSUE-008 | P2 | FR-PAT-06 | PAT registration always creates regular type; temporary registration belongs to ER | No PAT temporary user flow; emergency path outside ownership | ER-owned; do not duplicate | Unresolved/external |
| PAT-ISSUE-009 | P2 | FR-PAT-13 | Merge lineage exists but PAT has no merge review/action | Execution placed in MRD segregated-duty workflow; no approved reconciliation policy | MRD/policy owner | Unresolved/external |

No confirmed P0/P1 security, UHID-collision, registration persistence, optional-contact or permission defect was found statically. The absence of runtime verification means this is not a security acceptance claim.

## O. Corrections performed

None. Static inspection found no minimal correction that could be safely completed from existing approved contracts. Potential additions (blood-group verification, card format, photo storage, ABHA consent linkage, merge resolution, external eligibility, emergency identity reconciliation) would require policy decisions, external contracts, or cross-module implementation. The branch's existing `.vite-cache/` was preserved.

## P. Post-correction static verification

Not applicable: no source correction was made. The observed execution chains are recorded in D–G. No modified code is claimed as runtime verified.

## Q. Automated verification status and proposed plan

**NOT EXECUTED — DEVELOPER APPROVAL REQUIRED.** Browser verification is prohibited for this phase and is not proposed. Use synthetic patients and an isolated PostgreSQL test database only; never use shared/development/production patient data. No schema apply, migrations, server startup or data-seed operation is included.

| Proposed command | Working directory | Purpose / requirements | Environment and effects |
|---|---|---|---|
| `pytest apps/patients/test_b_cp02_patient_management.py apps/patients/test_a_cp01_integration.py apps/patients/test_fr_pat_subresources.py` | `backend` | Registration, contact-free behavior, UHID, duplicate, subresources, scope and persistence (FR-PAT-01–05, 09–13) | `pytest.ini` selects `config.settings.test`; DB required; writes only isolated test DB; must confirm settings point to disposable test DB |
| `pytest apps/patients/tests.py` | `backend` | PAT legacy registration/idempotency/notification regression (FR-PAT-01/02/11) | Same test DB constraints |
| `pytest apps/patients/test_portal.py apps/patients/test_fr_por_extended.py` | `backend` | Patient identity isolation and patient-facing data contracts relevant to access boundary | Same test DB; POR adjacent scope |
| `npm run test -- src/features/patients/PatientRegistrationForm.test.tsx src/features/patients/PatientDirectoryPanel.test.tsx src/features/patients/PatientSubResourcesSection.test.tsx` | `frontend` | Form, directory/profile, duplicate lookup and subresource behaviors | Synthetic fixtures; may write test artifacts/cache |
| `npm run test -- src/features/patients` | `frontend` | Full PAT frontend regression including portal consumers | Synthetic fixtures; may write test artifacts/cache |
| `npm run build` | `frontend` | TypeScript project build and Vite production bundle | Writes build output under frontend; no database |
| `npm run lint` | `frontend` | ESLint static rules | May write caches depending config; no database |
| `python manage.py check` | `backend` | Django configuration/import/system checks | No DB expected in normal settings, but confirm configuration; do not run without approval |

Suggested sequence after separate approval: inspect `config.settings.test` database target and test tooling; run focused PAT backend tests against isolated test DB; run focused PAT frontend tests; optionally run relevant suite/build/lint only if approved. No automated run has occurred in this inspection.

## R. Remaining gaps and limitations

- Confirmed PAT requirement gaps: duplicate resolution; blood-group verification metadata; card; photo; staff visit-history view; staff insurance/scheme eligibility; explicit ABHA consent linkage; PAT-owned temporary registration; PAT merge action.
- External blockers: ER temporary identity, APT/OPD visit data, MRD merge/document contracts, INS/GOV payer/scheme integrations, photo storage contract, ABDM external verification.
- Policy blockers: ABHA consent semantics, merge decision/reversal rules, patient-card approved contents, blood-group verification standard, photo collection/storage, payer eligibility policy.
- Missing evidence: official BRD/FRD/SRS, intern allocation and UX docs; production mock-mode configuration; actual database engine/state; runtime results for all access and persistence paths.
- Runtime verification: registration, UHID concurrency, authorization, search scope, persistence, error handling and subresources.

## S. Git change summary

Initial commit: `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`; branch `feature/patient-opd-integration`. At the end of the static-only phase, `.vite-cache/` was the pre-existing untracked item and this baseline report was the only new file; no application source files had been changed. The later corrections and final Git status are documented in `FR_PAT_AUTOMATED_VERIFICATION_REPORT.md`. No commit, push or merge was performed.

## T. Final module verdict

**PARTIALLY INTEGRATED** — registration, identity persistence, generated unique UHID contract, directory search, profile updates, referral, guardian/contact and consent flows are connected in source with authorization and audit controls. Multiple explicit FR-PAT workflows remain missing, partial, external, or policy-gated. Static inspection is not runtime, UAT or production acceptance.

### Mandatory summary

| Metric | Result |
|---|---:|
| Official PAT requirements | 16 |
| Requirements inspected | 16 |
| Requirements verified at code level | 6 (01, 02, 03, 05, 09, 11) |
| Partially implemented requirements | 5 (04, 10, 12, 15, 16) |
| Missing requirements | 3 (07, 08, 14) |
| Disconnected requirements | 0 |
| External dependency blockers | 4 (06, 13, 14, 15; overlaps partial/missing statuses) |
| Requirements needing runtime verification | 16 |
| P0 issues | 0 |
| P1 issues | 0 |
| P2 issues | 9 |
| P3 issues | 0 |
| Confirmed defects corrected | 0 |
| Confirmed defects unresolved | 9 requirement gaps, not runtime defects |
| Automated tests executed | 0 during this phase |
| Final verdict | PARTIALLY INTEGRATED |

Counts are requirement classifications, not mutually exclusive: external blockers overlap partial/missing FR statuses; the verified-at-code-level count is limited to the six fully connected requirement rows (01, 02, 03, 05, 09, 11). Requirement 12 consent capture/withdraw is connected but document attachment is blocked, so it remains partial. No completion percentage is asserted.
