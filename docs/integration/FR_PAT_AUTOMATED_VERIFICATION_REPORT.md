# FR-PAT Automated Verification and Correction Report

Date: 2026-12-17
Repository: `D:/Nextcare-lakshmi_kishore_hospitality`
Branch: `feature/patient-opd-integration`
Inspected commit: `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`
Baseline report: [FR_PAT_CODE_LEVEL_INSPECTION.md](FR_PAT_CODE_LEVEL_INSPECTION.md)

## 1. Scope and execution safety

Completed PAT inspection, safe PAT-owned corrections, and the approved verification plan. No browser verification, production or shared database operation, migration application, external module source change, commit, push, or merge occurred. Work stopped at PAT; no APT implementation work was undertaken.

Backend tests ran in the existing isolated Compose project `nextcare-codex-integration`, via the backend dependency image, with the current backend source mounted at `/app/backend` and the isolated PostgreSQL network. The database service was at `127.0.0.1:5433`; pytest created `test_nextcare_dev`. A read-only database inventory after test completion showed only `nextcare_dev` and `postgres`, confirming the temporary test database was removed. The normal application `nextcare_dev` was used only by Django's test runner as the administrative connection for creating/dropping `test_nextcare_dev`; test queries ran on the temporary test DB. No patient information was used; fixtures are synthetic.

The host Python attempt did not collect tests because the host environment lacks `asgiref`; no test ran in that attempt. Tests then ran in the already-built backend dependency image against the mounted current source.

## 2. Corrections performed

### PAT-ISSUE-001 — duplicate review was only post-registration

The existing `GET /api/v1/patients/duplicate-candidates/` endpoint accepted name, phone and DOB before registration, but the registration form never called it. The form now checks candidates before `POST /patients/`. If matches exist, it presents the advisory candidates and requires an explicit “Continue registration after review” or “Cancel registration” action. It does not auto-merge or prevent a user from proceeding after review. If the lookup fails, registration is stopped with an error; no silent bypass is allowed. Editing any field clears the previous review; the continue action also verifies that the reviewed payload has not changed.

Files changed: `frontend/src/features/patients/PatientRegistrationForm.tsx`; regression coverage in `frontend/src/features/patients/PatientRegistrationForm.test.tsx`. The rural-registration component test fixture was updated to include the new duplicate-check response in `frontend/src/features/patients/PatientSubResourcesSection.test.tsx`.

### PAT-ISSUE-010 — hospital filter lacked a regression case

Added `test_patient_directory_and_direct_lookup_exclude_other_hospital_records` to `backend/apps/patients/test_b_cp02_patient_management.py`. It creates a synthetic patient at an inactive second hospital and verifies collection search excludes it and direct detail lookup returns 404. This confirms the configured active-hospital scope. This does not claim multi-active-hospital tenant routing; the app configuration states single-hospital operation.

## 3. Test results

| Verification | Command / scope | Result |
|---|---|---|
| PAT + patient portal backend regression | `pytest apps/patients/test_b_cp02_patient_management.py apps/patients/test_a_cp01_integration.py apps/patients/test_fr_pat_subresources.py apps/patients/tests.py apps/patients/test_portal.py apps/patients/test_fr_por_extended.py` | **36 passed** in 284.27s |
| Existing Emergency temporary identity/reconciliation regression | `pytest apps/emergency/tests.py::test_er_temp_identity_billing_exception_stat_orders_and_reconciliation_merge` | **1 passed** in 253.54s |
| PAT frontend regression | `npm run test -- src/features/patients` | **4 files, 19 tests passed** |
| Frontend build and TypeScript build | `npm run build` | **Passed**; Vite reported the existing large-chunk warning (main JS 1,430.71 kB) |
| Targeted lint on changed frontend files | `npx eslint src/features/patients/PatientRegistrationForm.tsx src/features/patients/PatientRegistrationForm.test.tsx src/features/patients/PatientSubResourcesSection.test.tsx` | **Passed** |
| Full frontend lint | `npm run lint` | **Failed on unrelated existing issue:** `src/features/iam/PortalLogin.tsx:284` unused `error`; six warnings in `PublicCare.tsx`, `DiagnosticsWorkspace.tsx`, and `ThemeProvider.tsx`. No unrelated files were changed. |

Coverage verified by the run:

- Contact-free registration (mobile and email omitted), persisted response and registration validation.
- UHID generation and real PostgreSQL concurrent same-key and distinct-key registration tests; distinct UHIDs and rollback fencing passed.
- Unauthorized access, role/action checks, doctor department scope, and hospital scoping.
- Search, pagination, directory detail, duplicate candidate endpoint and demographic patch.
- Assisted registration and referral metadata; guardian and prioritized emergency-contact CRUD; explicit consent capture/withdrawal and audit; ABHA number/address format and manual-vs-external verification semantics.
- Portal dependent delegation consent, verification, scope and revocation.
- Pre-registration duplicate warning UI now waits for review before registration POST.
- Emergency temporary registration and segregated reconciliation/merge path.

No browser/UAT/production acceptance is claimed. The single-hospital isolation regression uses a second inactive hospital because authenticated staff context is configured for one active hospital; it is not evidence for multiple concurrent active tenants.

## 4. Reassessment of earlier nine issues

| Earlier issue | Reassessment | Disposition |
|---|---|---|
| PAT-ISSUE-001 duplicate pre-registration review | Endpoint supported preflight but form did not call it. The form now checks and displays candidates before create and requires explicit continue/cancel. | **Corrected**; frontend regression passes. |
| PAT-ISSUE-002 blood-group verification status | No status, verifier, timestamp, or source field exists. A status field without an approved definition of what evidence counts as verified could misstate a safety-critical datum. | **Open P2**; source/policy semantics needed before safe implementation. |
| PAT-ISSUE-003 patient identification card | Existing FR-RUR `RuralAssistCardPdfView` generates a private, audited Rural Assisted Care & Referral Card for the assisted workflow. It is not a general patient ID card and is guarded by FR-RUR permission, so it cannot be represented as the general FR-PAT card. | **Partially covered; open P2** for general PAT card format and authorized route. |
| PAT-ISSUE-004 patient photograph upload | No PAT photo field, endpoint, serializer, file validation, private storage or retrieval path exists. Existing MRD/document paths do not define a patient portrait contract. | **Open P2**; no approved photo storage/API contract found. |
| PAT-ISSUE-005 visit history | Existing EMR `EncounterHistoryPanel` and `GET /emr/patients/{id}/timeline/` provide a scoped timeline, but EMR only authorizes doctor/nursing roles (R-03/R-04), not Reception R-05; PatientDirectory does not mount it. | **Partially covered; open P2** for PAT staff profile access contract. No EMR permission was broadened. |
| PAT-ISSUE-006 insurance/scheme eligibility | Existing INS patient policy and eligibility collection APIs accept `patient_id`; GOV has patient-linked beneficiary/authorization records; the patient portal has a coverage read. These workflows are owned by INS/GOV, with external insurer verification fail-closed. | **Closed as a PAT defect**; information has dedicated linked workflows. External payer response remains separately unavailable, not a missing PAT implementation. |
| PAT-ISSUE-007 ABHA consent linkage | Optional ABHA identifiers have local format validation and distinguish manual sighting from external ABDM verification. There is no server-side relationship requiring a granted ABHA-specific consent, and no approved consent-type/linkage rule was found. | **Open P2**; consent linkage semantics and ABDM contract needed. |
| PAT-ISSUE-008 emergency/temporary registration | ER has a temporary Patient identity path, generated TMP identifier, emergency visit linkage, and authorized reconciliation workflow. Focused ER test passed. It is an existing ER-owned workflow, not a PAT registration form. | **Closed as a system-level requirement gap**; PAT does not duplicate ER behavior. |
| PAT-ISSUE-009 patient merge | ER reconciliation supports segregated merge of a temporary ER identity into an existing regular identity. No general duplicate-review merge endpoint/action for ordinary permanent patients is exposed by PAT. | **Partially covered; open P2** for general patient merge policy/workflow. |

## 5. Revised requirement traceability

| ID | Requirement | Evidence-based result after verification | Status |
|---|---|---|---|
| FR-PAT-01 | New patient registration | Authorized reception form, preflight duplicate lookup, API POST, atomic Patient/subresource persistence, returned patient UUID/UHID; optional-contact test passed. | VERIFIED AT CODE LEVEL |
| FR-PAT-02 | Automatic unique UHID | Shared sequence allocator and `(hospital, uhid)` unique constraint; PostgreSQL concurrent registration tests passed. | VERIFIED AT CODE LEVEL |
| FR-PAT-03 | Existing patient search | Directory search, pagination, summary/detail; hospital and doctor department filters; direct cross-hospital detail denied. | VERIFIED AT CODE LEVEL |
| FR-PAT-04 | Duplicate identification | Pre-registration candidate lookup and warning now occur before POST; no auto-merge. General merge/resolution remains separate. | PARTIALLY IMPLEMENTED |
| FR-PAT-05 | Demographic updates | PATCH allow-list, persistence/audit and retrieval verified by backend regression. | VERIFIED AT CODE LEVEL |
| FR-PAT-06 | Emergency/temporary registration | ER-owned temporary identity, generated TMP ID, linked visit and reconciliation verified by the focused ER test. | VERIFIED AT CODE LEVEL (ER workflow) |
| FR-PAT-07 | Patient identification card | Rural assisted-care card PDF exists, but no general ID card workflow/route. | PARTIALLY IMPLEMENTED |
| FR-PAT-08 | Patient photograph upload | No approved PAT photo upload/storage/retrieval path found. | NOT IMPLEMENTED |
| FR-PAT-09 | Emergency contact management | Optional contact creation, retrieval/update/deactivation, patient binding and audit passed PAT regressions. | VERIFIED AT CODE LEVEL |
| FR-PAT-10 | Guardian and dependent management | Guardian CRUD and separately consented/verified portal-delegation APIs pass tests; no unified PAT dependent workflow in staff UI. | PARTIALLY IMPLEMENTED |
| FR-PAT-11 | Patient referral information | Assisted/rural referral fields persist and can be updated; regression passed. | VERIFIED AT CODE LEVEL |
| FR-PAT-12 | Patient consent recording | Explicit consent capture and withdrawal ledger/audit passed. Document attachment is intentionally blocked but is not required to record the consent itself. | VERIFIED AT CODE LEVEL |
| FR-PAT-13 | Authorized patient record merging | ER temporary-identity merge path exists; generic permanent duplicate merge is not exposed in PAT. | PARTIALLY IMPLEMENTED |
| FR-PAT-14 | Patient visit history | EMR timeline exists, but R-05 reception is outside its approved R-03/R-04 access policy and PAT profile does not mount it. | PARTIALLY IMPLEMENTED |
| FR-PAT-15 | Insurance and scheme eligibility | Patient-linked INS policy/eligibility and GOV beneficiary workflows exist; no unified PAT profile panel. External payer verification remains fail-closed. | PARTIALLY IMPLEMENTED |
| FR-PAT-16 | Optional ABHA identification | Optional identifiers, format tests and manual/ABDM verification distinction exist; ABHA-specific consent linkage is not enforced. | PARTIALLY IMPLEMENTED |

Summary classification: **8 verified at code level, 7 partially implemented, 1 not implemented, 0 disconnected**. Statuses describe feature completeness, not production acceptance.

## 6. Remaining issues and blockers

Confirmed unresolved PAT-owned or PAT-facing gaps:

1. Blood-group verification state and evidence semantics are undefined in the current patient model.
2. General patient ID card contract is absent; the rural assisted card is narrower.
3. Patient photo upload lacks a private media/API contract.
4. Reception patient profile cannot use the existing EMR timeline without an approved FR-EMR permission/scope change or purpose-built scoped contract.
5. ABHA consent linkage is absent and cannot be safely inferred from generic consent rows.
6. Generic permanent-patient merge workflow/policy is absent; only temporary ER identity reconciliation is covered.

Not classified as PAT defects: INS/GOV-linked policy and eligibility workflows; Emergency temporary identity; isolated test dependency/runtime configuration. Payer external verification remains a separate external service blocker. The initial static report's nine-issue count is superseded by this reassessment.

## 7. Git and workspace summary

Application source/test files changed:

- `frontend/src/features/patients/PatientRegistrationForm.tsx`
- `frontend/src/features/patients/PatientRegistrationForm.test.tsx`
- `frontend/src/features/patients/PatientSubResourcesSection.test.tsx`
- `backend/apps/patients/test_b_cp02_patient_management.py`

Reports:

- `docs/integration/FR_PAT_CODE_LEVEL_INSPECTION.md` (baseline static report)
- `docs/integration/FR_PAT_AUTOMATED_VERIFICATION_REPORT.md` (this report)

`.vite-cache/` was preserved. An unrelated tracked deletion of `docs/design/nextcare_v4_revised.html` appeared in the working tree during this execution; it was not changed or restored. No external module source was modified. No commit, push, or merge was performed.

The isolated PostgreSQL service used for testing was stopped after verification; its existing volume was retained. No database migration or production data operation was run.

## 8. Final PAT verdict

**PARTIALLY INTEGRATED.** Registration, unique UHID generation, search, updates, emergency contacts, referral, consent recording, and emergency temporary identity are connected and covered by automated tests. Duplicate registration now receives a pre-create advisory review. General ID card, photo, reception-accessible visit history, verified blood-group status, ABHA-specific consent linkage, dependent staff workflow, and generic permanent-patient merge remain incomplete or partial. Full runtime/UAT/production acceptance remains outstanding.

| Metric | Result |
|---|---:|
| Official PAT requirements | 16 |
| Requirements inspected | 16 |
| Requirements verified at code level | 8 |
| Partially implemented requirements | 7 |
| Missing requirements | 1 |
| Disconnected requirements | 0 |
| External/policy blockers remaining | 4 (photo contract, EMR reception scope, ABHA consent semantics, generic merge policy; overlapping requirements) |
| Requirements still needing broader runtime/UAT | 16 |
| P0 issues | 0 |
| P1 issues | 0 |
| P2 unresolved issues | 6 |
| P3 issues | 0 |
| Confirmed PAT defects corrected | 1 |
| Confirmed PAT defects unresolved | 6 requirement gaps |
| PAT backend tests | 36 passed |
| Related ER reconciliation test | 1 passed |
| PAT frontend tests | 19 passed |
| Build | Passed (chunk-size warning) |
| Full lint | Failed on unrelated IAM unused variable; changed PAT files lint clean |
| Browser tests | 0 |
| Commits/pushes/merges | 0 |
| Final verdict | PARTIALLY INTEGRATED |

External/policy blockers overlap the seven partial and one missing requirement statuses. “Requirements still needing broader runtime/UAT” means production role-switched behavior was not tested; isolated automated tests provide only the coverage listed in section 3. No completion percentage is asserted.

## Final synchronized verification supplement — 2026-12-18

The current feature branch selected PAT/APT/QUE/OPD backend regression set passed **59 tests** against isolated local PostgreSQL with `DATABASE_URL` explicitly empty. The OpenAPI/walk-in test that failed in an earlier synchronized run passed separately (**1 passed**) against that local test database. The focused PAT/APT/QUE frontend suite passed **25 tests**. The full frontend suite reported **161 passed and 4 failures in shared login/Administration render expectations**; none were in PAT test files. Django system check, migration consistency, OpenAPI validation, targeted ESLint, TypeScript/build and `git diff --check` passed. Full evidence and failure descriptions are recorded in `INTERN5_FINAL_VERIFICATION_HANDOFF.md`.

The application remains connected to approved Neon; a sanitized read-only connection check showed the Neon pooler and TLS. No tests, migrations or seed operations targeted Neon. The user reports manual PAT/APT/QUE verification; no individual manual results are inferred. PAT's full FR specification remains partial, with photograph storage, generic permanent merge, EMR visit history and optional ABHA linkage tracked in `FR_PAT_PENDING_TASKS.md`.
