# FR-PAT Phase 3 — Remaining Features and Blockers

Date: 2026-12-17
Repository: `D:/Nextcare-lakshmi_kishore_hospitality`
Branch: `feature/patient-opd-integration`
Base commit: `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`
Prior verification: [FR_PAT_AUTOMATED_VERIFICATION_REPORT.md](FR_PAT_AUTOMATED_VERIFICATION_REPORT.md)

## Scope and execution boundary

Phase 3 reassessed the previously open PAT features against current source, API contracts, role grants, and existing regression coverage. No APT work, external-module source edits, browser checks, migrations, production/shared database operations, commits, pushes, or merges were performed. The intentional deletion of `docs/design/nextcare_v4_revised.html` is preserved and tracked separately from PAT changes. The existing `.vite-cache/` was preserved.

PAT source was unchanged in this phase: existing contracts do not provide a safe approved binary service, general ID-card design, blood-group clinical verification rule, ABHA consent purpose, staff delegation inbox, or Reception EMR grant. The report sets out the exact decisions/contracts required to complete those parts.

## Requirement status summary

The categories below distinguish already implemented/tested behavior from features that need decisions or another module’s contract. “Implemented and tested” means automated regression evidence exists; it is not production/UAT acceptance.

| Requirement | Phase 3 classification | Current state / evidence |
|---|---|---|
| FR-PAT-01 Registration | Implemented and tested | Contact-free registration, persistence, API response and idempotency regressions pass. |
| FR-PAT-02 UHID | Implemented and tested | PostgreSQL concurrency and rollback safety tests pass; database uniqueness remains the final guard. |
| FR-PAT-03 Search | Implemented and tested | Search, paging, hospital scoping and detail isolation regressions pass. |
| FR-PAT-04 Duplicate identification | Implemented and tested | Existing candidate endpoint now runs before registration; user must review candidate and explicitly continue. Independent of merge. |
| FR-PAT-05 Demographic update | Implemented and tested | Scoped allow-list PATCH and audit regressions pass. |
| FR-PAT-06 Temporary/emergency identity | Deferred to another Intern 5 module (ER) | ER owns temporary identity, visit linkage and reconciliation. Existing focused ER test rerun; result below. No duplicate PAT flow. |
| FR-PAT-07 Patient ID card | Awaiting specific developer approval | Existing Rural Assist Card PDF is limited to assisted-care/referral context and FR-RUR permissions. Exact proposed general-card fields/access appear below. |
| FR-PAT-08 Photograph | Blocked by another module owner (DocumentFile/storage) | HR private employee file code is not a patient-photo contract. Central DocumentFile binary service is absent; MRD fails closed. Secure integration requirements appear below. |
| FR-PAT-09 Emergency contacts | Implemented and tested | Separate prioritized contact CRUD and audit tests pass. |
| FR-PAT-10 Guardians/dependents | Implementable using existing approved contracts, with a specific PAT–POR listing gap | Guardian CRUD is tested. Portal delegation has explicit consent, scope, staff verification/rejection, audit and revocation, but PAT UI has no delegation inbox and there is no staff pending-list endpoint. Exact gap below. |
| FR-PAT-11 Referral | Implemented and tested | Assisted registration/referral regressions pass. |
| FR-PAT-12 Consent ledger | Implemented and tested | Explicit capture, withdrawal, actor/time, reason, audit and no arbitrary document attachment are tested. |
| FR-PAT-13 Permanent patient merge | Blocked by another module owner (MRD) | Generic identity merge is segregated MRD Phase 6; no PAT merge action added. Required contract below. |
| FR-PAT-14 Visit history | Blocked by another module owner (EMR) | EMR timeline exists; Reception is not in its workspace/role allow-list. Exact read contract below; no permission broadened. |
| FR-PAT-15 Insurance/scheme | Implementable using existing approved INS/GOV contracts | Patient-linked APIs exist. PAT still lacks an authorized read-only profile integration; live external verification remains fail-closed in INS/GOV. Details below. |
| FR-PAT-16 ABHA | Awaiting specific policy approval | Local identifier format/storage and distinction from external ABDM checks are implemented/tested; ABHA-specific consent linkage rule is not defined. Proposal below. |

Blood-group verification is an additional registration-data gap: **awaiting clinical policy approval**. The current Patient stores only a `blood_group` value, with no reported/verified state or evidence linkage.

## Implemented feature details

### FR-PAT-04 duplicate identification, separate from merge

Duplicate identification is independently useful without merging. The existing `GET /api/v1/patients/duplicate-candidates/` accepts registration name, phone and DOB, filters within the active hospital, excludes merged identities and masks phone results. PAT registration calls it before `POST /api/v1/patients/`. When candidates are returned, the form shows advisory matches and requires explicit review/continue; editing the form clears that review. A failed lookup fails closed. No candidate is automatically rejected, confirmed as the same person, or merged. Regression coverage in `PatientRegistrationForm.test.tsx` verifies that registration is not posted until the user confirms the candidate review. Backend candidate filtering/masking/validation is included in the passing PAT suite.

This closes the pre-registration warning defect. It does not assert a clinically or legally authoritative duplicate-resolution decision. If the hospital wants a mandatory registration hold or a recorded “same/different person” resolution, that is a separate workflow decision and would require evidence, actor, reason, override, and audit semantics.

### FR-PAT-10 guardian and dependent handling

The staff profile already supports guardian create/list/update/deactivation, relationship, legal-guardian and primary flags. Tests cover multiple guardians, primary switching, inactive-state rules and concurrent primary selection. Guardian records do not themselves grant portal access.

FR-POR separately provides patient/guardian delegation initiation and consent, granular clinical/appointment/billing scopes, expiration, staff verify/reject by `POST /api/v1/patients/delegations/{delegation_id}/verify/`, and revocation that withdraws linked consent. Delegation regression tests pass. The staff endpoint requires `FR-POR:delegation:approve` and is restricted to Reception/Administration roles. However, PAT has no staff page/API to list pending requests. A complete staff queue needs a PAT/POR owner to approve a read contract and response shape for a hospital-scoped pending list, its pagination/order, and whether the queue returns patient/guardian identifiers or masked summaries. Existing verify/reject and consent rules must remain unchanged. No delegation is inferred from being a guardian or emergency contact.

## Decisions and contracts needed to complete remaining features

### FR-PAT-07 general patient identification card

Existing PDF utilities use `build_hospital_pdf_document`; `RuralAssistCardPdfView` generates a private, no-store assisted-care/referral PDF under FR-RUR. It includes outreach-specific referral, camp, scheme and assisted-care content, so it is not a general patient ID card and must not be relabeled or reused as one. No authoritative general card specification was found in the repository.

**Proposed minimum fields for approval:** hospital name; UHID; patient full name; date of birth (or age estimate only where DOB is absent); sex at registration only if the hospital wants it printed; issue/generated date; and a short “identity document; not proof of coverage or clinical eligibility” label. Exclude blood group, phone, address, ABHA, scheme/insurance, emergency contacts, clinical data and photograph by default. A QR/barcode is excluded until its payload and disclosure policy are approved.

**Proposed access rules for approval:** authenticated staff only; require existing `FR-PAT:patient:view` grant for the active hospital and apply the same patient scope as detail reads; do not create a public/guessable URL; return PDF inline/download with `Cache-Control: private, no-store`; audit each generation with actor, role, patient, timestamp and outcome. Patient-portal self-service is excluded until separately approved. Confirm whether Reception, clinical staff and/or the patient portal may generate/view this card and whether status/expiry/reprint rules are required.

**Classification:** awaiting developer approval of fields, audience, and card lifecycle. No card was implemented without this approval.

### FR-PAT-08 patient photograph and secure storage

No patient image field, patient upload API, private patient-media storage, or authorized patient image retrieval route exists. `apps.hr` demonstrates private non-guessable employee-document paths, validation and audit, but its model, scope, retention and access policy apply only to HR records. `apps.medical_records` explicitly states that the central `apps.documents`/DocumentFile binary service and signed-download service are absent; its upload path validates and fails closed with `DOCUMENT_SERVICE_UNAVAILABLE`. This is a concrete owner dependency, not a generic policy placeholder.

**Minimum proposed integration (approval and DocumentFile owner contract required):** PAT metadata row with protected patient FK, opaque DocumentFile ID, media type, size, checksum, status, uploader and timestamps; no local `MEDIA_URL`, public object ACL, or serialized storage key. Upload must enforce an approved image allow-list (recommend JPEG/PNG only; reject SVG and animated formats), byte-size and decoded-dimension limits, MIME plus magic-byte validation, safe image re-encoding, malware/quarantine scan, and checksum. DocumentFile must store privately under an opaque non-guessable key. Reads must stream through an authenticated, hospital/patient-scope-checked endpoint or short-lived signed URL issued only after authorization, with `private, no-store`; no public photograph URLs. Log upload, replacement, denial, download and removal/retention actions with actor and patient. Define consent/notice, retention/deletion, replacements, content policy, allowed roles, max size/dimensions, and incident handling before activation.

**Classification:** blocked by the missing DocumentFile/storage owner service and awaiting developer/security decisions on image limits, consent/notice, role access and retention. No photo field/upload was added.

### Blood-group verification

Static searches of PAT, laboratory and clinical source found no approved verification contract that links a patient’s blood group to a laboratory result, specimen, transfusion compatibility workflow, or clinician attestation. Lab results and blood-bank unit blood-group values are not evidence of patient identity blood group by themselves. The Patient field currently does not distinguish patient-reported from clinically verified data.

**Safe model proposal (requires clinical approval):** preserve `blood_group` as a reported value with provenance `patient_reported`/`staff_entered`; add a separate append-only verification record referencing the patient, observed ABO/Rh value, source type, source result/specimen ID where applicable, verifying clinician, verified timestamp, hospital, and audit event. Never overwrite the reported value. Expose verified status only when an approved source and authorized reviewer have completed the defined workflow; mismatches should retain both records and be visibly flagged for clinical reconciliation. Do not use a registration value for transfusion decisions. Clinical owner must decide accepted evidence (e.g. two independently collected specimens vs a named lab result), eligible verifier roles, mismatch handling, expiry/reverification, and which value may appear on card/UI. No clinical rule was inferred or implemented.

**Classification:** awaiting clinical policy approval, with a concrete safe data-model proposal above.

### FR-PAT-16 ABHA and consent ledger

PatientIdentifier accepts ABHA number/address with format checks and records verification source as unverified, manual staff sighting, or external ABDM. Existing `PatientConsent` is an append-only ledger with type, status, actor, time, witness, validity and withdrawal. `document_id` attachment remains disabled because DocumentFile is unavailable. The ledger currently allows arbitrary `consent_type`; it contains no canonical ABHA purpose and identifier rows do not reference a consent row. Existing code makes no ABDM call.

**Proposed linkage for approval:** define an explicit consent purpose (recommend `abha_identifier_recording` distinct from `abdm_external_verification` and any future data-sharing purpose); require the relevant active grant before adding/updating ABHA identifiers or initiating that separately authorized action; link each ABHA identifier action to the consent record UUID; preserve capture actor/time, scope/purpose, validity and withdrawal. Withdrawal should prevent future ABHA/ABDM processing and should not erase the historic identifier/consent audit trail. Local staff sighting must remain explicitly different from ABDM verification. Do not initiate ABDM processing until official adapter, credentials, data fields, purpose, role, and consent text are approved. Confirm whether simply recording an ABHA identifier requires consent and whether guardians may provide it, including evidence requirements.

**Classification:** awaiting specific consent-policy/developer approval; current format/local verification behavior is implemented and tested.

### FR-PAT-14 PAT–EMR visit-history task

EMR exposes paginated, scoped read API `GET /api/v1/emr/patients/{patient_id}/timeline/` with `page` and `page_size`, backed by canonical OPD encounters and permitted clinical integrations. It uses `FR-EMR:patient_timeline:view`, department and encounter scope, and audits timeline reads. Current EMR endpoint allow-list covers Doctor (`R-03`, workspace `doctor`) and Nurse (`R-04`, workspace `nursing`); Reception (`R-05`) is not authorized. PAT’s directory does not mount `EncounterHistoryPanel`.

**Pending PAT–EMR integration:** request EMR owner approval for a read-only Reception integration contract; specify which timeline entries Reception may see (recommended: encounter date/department/visit type/status only; omit notes, diagnoses, prescriptions, allergies and reports unless separately granted), pagination, patient/hospital scope, audit action, and denial behavior. EMR owner must define a distinct permission/resource or explicit existing grant; PAT must not add or broaden EMR permission seeds. PAT UI then consumes the approved API and does not query encounter tables directly.

**Classification:** blocked by another module owner (EMR) until a constrained Reception read contract/grant is approved.

### FR-PAT-13 PAT–MRD permanent-identity merge task

The model has non-destructive merge lineage and segregated requester/approver identity; integration notes assign execution to MRD Phase 6. PAT currently presents candidates for inspection, not merge.

**Pending PAT–MRD integration:** MRD owner to define request/review/execute/reverse API; source/target eligibility and same-hospital rules; evidence summary and reason; requester/approver separation; atomic transfer rules for encounters, documents, guardians, identifiers and consents; immutable audit/outbox events; idempotency; merged-record redirects; and reversal/compensation rules. PAT’s role is to submit/inspect duplicate evidence and display canonical merge status only through approved APIs. Do not merge identities or reassign records in PAT.

**Classification:** blocked by another module owner (MRD) pending the specified merge contract and workflow acceptance.

### FR-PAT-15 INS/GOV insurance and scheme eligibility

Existing contracts are concrete and patient-linked:

- INS documents policy records and eligibility checks through `GET/POST /api/v1/insurance/eligibilities/` (optional `patient_id`) and external verification through `/eligibilities/{eligibility_id}/verify-external/`. Manual sighting is a documented check, not insurer approval. External payer calls fail closed with HTTP 424 when no authorized gateway exists.
- GOV maintains beneficiary enrollment and authorization records through `/api/v1/government-schemes/beneficiaries/` and linked authorization endpoints. External government portal verification fails closed with HTTP 424 without official portal adapters.
- These APIs have separate FR-INS/FR-GOV permissions and role/scope rules. PAT currently has no staff profile tab that reads these contracts; coverage shown in the patient portal is not an eligibility determination.

**Remaining PAT integration:** approved read-only INS/GOV response projections keyed by patient ID; fields to display (payer/scheme, identifier masked, status, verified/manual source, effective dates, checked-at, source module); role mapping and permission grants; hospital/patient isolation; stale-result behavior; clear “documented/manual” vs “externally verified” labels; and navigation to owning module for authorized create/update. No PAT copy of eligibility state and no external verification initiated from PAT. Since owner contracts already exist, this is implementable once the two modules approve the projection and grants.

**Classification:** implementable using existing approved contracts, with read projection/grant details requiring INS/GOV owner agreement; external verification remains blocked within INS/GOV until their adapter exists.

## Automated verification

Database safety was checked before execution. Backend uses `config.settings.test`, PostgreSQL only, and the existing isolated Compose project `nextcare-codex-integration` on port 5433. Pytest created temporary `test_nextcare_dev`; after the backend test runners completed, a read-only database inventory showed only the pre-existing isolated `nextcare_dev` and `postgres` databases. No patient data or production/shared database was used. The `nextcare_dev` connection is used by Django solely as the test runner’s administrative connection to create/drop the test database; test queries run on `test_nextcare_dev`.

| Command / verification | Result |
|---|---|
| `pytest apps/patients/test_b_cp02_patient_management.py apps/patients/test_a_cp01_integration.py apps/patients/test_fr_pat_subresources.py apps/patients/tests.py apps/patients/test_portal.py apps/patients/test_fr_por_extended.py` | **36 passed in 284.65s**. Includes registration without contact, UHID concurrency/rollback, duplicate candidate filtering, unauthorized/scope/hospital isolation, guardian/contact CRUD, consent lifecycle, ABHA format/source distinction, portal delegation consent/verification/revocation. |
| `npm run test -- src/features/patients` | **4 files / 19 tests passed**. |
| `python manage.py check` using `config.settings.test` in the isolated backend dependency image | **System check identified no issues (0 silenced).** |
| `pytest apps/emergency/tests.py::test_er_temp_identity_billing_exception_stat_orders_and_reconciliation_merge` | **1 passed in 253.82s**. Confirms the ER-owned temporary patient identity and reconciliation/merge workflow. |
| Browser tests, builds, lint, type checks | Not run in Phase 3; not needed for this contract reassessment. |

The isolated PostgreSQL service is stopped after tests; its existing data volume is retained. No migration was run.

## Remaining blockers and approval queue

| Owner | Exact decision/contract needed | PAT action after approval |
|---|---|---|
| Developer / product owner | Approve card fields, audience/roles, generation lifecycle and QR exclusion/inclusion. | Implement card endpoint/component using existing PDF utility, scoped permission and private no-store audited response. |
| DocumentFile/storage owner + security | Provide private binary storage, scan/quarantine and authenticated retrieval API; approve patient-photo consent, formats/limits, role access and retention. | Add PAT metadata association and upload/read integration; never public URLs. |
| Clinical governance / Laboratory owner | Define acceptable blood-group evidence, verifier roles, mismatch and re-verification behavior, and use restrictions. | Add separate provenance/verification record and tests; keep patient-reported and verified values distinct. |
| PAT/POR owner | Approve hospital-scoped pending-delegation list contract, ordering/pagination, summary fields and audit semantics. | Add staff inbox using current verify/reject endpoint and preserve consent boundaries. |
| EMR owner | Define read-only Reception timeline fields and explicit EMR grant/scope/audit contract. | Add PAT timeline panel consuming only approved EMR API. |
| MRD owner | Define segregated permanent-identity merge lifecycle, data transfer, reversal, audit/outbox and idempotency contract. | Add PAT duplicate-review handoff/status display only. |
| INS and GOV owners | Approve patient-linked read projections, field sets, role grants, freshness and navigation. | Add PAT read-only eligibility/coverage panels using owner APIs; do not duplicate or claim verification. |
| ABDM/product/privacy owner | Define ABHA-specific consent purpose/scope, guardian authority, withdrawal and allowed actions; provide adapter/credentials before any external processing. | Link identifier actions to consent record; preserve local-only behavior until external contract is separately implemented. |

No issue is left as a generic “policy blocker”: each open item above names the decision, role, or missing service/API.

## Git and scope record

Current branch remains `feature/patient-opd-integration`; no commit, push or merge was made. The intentional deleted path `docs/design/nextcare_v4_revised.html` remains deleted and is tracked separately from PAT implementation. No file under APT, EMR, MRD, INS, GOV, ER, Laboratory, HR, or DocumentFile was modified. Existing PAT implementation edits and tests from the preceding approved phase remain in the worktree; this Phase 3 created this report only. `.vite-cache/` remains preserved.

## Final PAT verdict

**PARTIALLY INTEGRATED.** FR-PAT-01–05, 09, 11 and 12 have tested connected workflows; FR-PAT-06 is implemented by the tested ER owner workflow. FR-PAT-04 candidate review is now independent of merge and occurs before creation. FR-PAT-10 guardian CRUD and portal delegation foundations exist, but no staff inbox lists pending delegation requests. FR-PAT-15 can be integrated through existing INS/GOV APIs once owners approve the PAT read projection/grants. General card design, patient photo storage, verified blood-group policy, ABHA consent linkage, Reception EMR timeline access, and permanent identity merge remain unimplemented for the precise decisions/contracts above. No APT work was started.
