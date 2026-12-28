# FR-PAT Pending Tasks and Closure Register

Date: 2026-12-17
Branch: `feature/patient-opd-integration`
Baseline: `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`
Implementation evidence: [FR_PAT_FEATURE_IMPLEMENTATION_REPORT.md](FR_PAT_FEATURE_IMPLEMENTATION_REPORT.md)
Automated verification evidence: [FR_PAT_AUTOMATED_VERIFICATION_REPORT.md](FR_PAT_AUTOMATED_VERIFICATION_REPORT.md)

## Final PAT verdict

### Intern 5 immediate PAT completion criteria

**SATISFIED based on automated evidence.** The recorded regressions cover registration without mobile/email, unique UHID allocation, persistence of the patient record, and rejection of unauthorized access.

**PAT frontend–backend connectivity: CODE-LEVEL INTEGRATED for verified workflows.** This describes source/API/database connections and automated regression evidence; browser and UAT acceptance remain pending.

### Full FR-PAT specification and acceptance

**PARTIALLY IMPLEMENTED.** This full-specification status is distinct from completion of Intern 5's immediate PAT criteria. FR-PAT-08 remains PAT-owned and optional for registration, but is deferred until the MRD integration phase supplies an approved patient-photo storage contract. FR-PAT-13 (authorized patient merging) remains pending in coordination with MRD. FR-PAT-14 (patient visit history) remains pending PAT–EMR integration. FR-PAT-16 ABHA identification is optional and subject to applicable requirements. Browser and UAT acceptance remain pending.

Additional field, format, security, clinical verification, consent-linkage and workflow suggestions from later prompts are not treated as mandatory original requirements. The pending-task entries are retained for tracking and do not change the immediate-criteria result.

This register closes the independent PAT inspection/implementation phase. It consolidates remaining decisions and cross-module work; it does not initiate another inspection phase. Completed PAT behavior and regression tests remain in the worktree. No commits, pushes, merges, or APT work were performed.

## Pending tasks

| Task | Requirement ID | Current implementation | Pending decision / dependency | Responsible owner | Proposed resolution | Acceptance criteria |
|---|---|---|---|---|---|---|
| PAT-OPEN-01 Patient card approval | FR-PAT-07 | Reception profile has a client-printable draft using the authorized patient detail API. It displays hospital name, patient name, UHID, DOB or approximate age, and registration date. It is visibly marked “Draft — not an issued identity card.” Detail API adds backward-compatible read-only `hospital_name`. No public URL or card storage exists. | Approve/revise fields, single-sided no-photo 3.5-inch-wide card on 4 × 2.7-inch page, wording, audience/roles, and whether printing requires a dedicated audit event. | Developer/product owner; Reception product owner | Approve the draft or return exact field/layout/access edits. Keep `FR-PAT:patient:view` and active hospital scope. Add server-side print audit only if required. | Written field/layout/audience decision; card renders only approved fields; unauthorized/cross-hospital reads fail; no public URL; required audit evidence exists; card and permission regression tests pass. |
| PAT-OPEN-02 Patient photograph storage dependency | FR-PAT-08 | No PAT photo field or upload/retrieval API exists. Photograph upload remains an optional PAT-owned feature; registration must continue without a photograph. The shared DocumentFile binary service and private retrieval API are absent; MRD documents file upload as unavailable/fail-closed. HR employee storage is HR-specific and is not reused as patient storage. | During MRD integration, approve/provide the shared private, durable patient-document storage contract PAT can consume. The contract must specify authenticated upload and retrieval, patient association/reference, replacement/removal lifecycle, persistence and retention semantics, and ensure no public photo URL or unauthenticated object access. Do not create a separate PAT storage architecture or expand another intern’s allocation. | PAT retains FR-PAT-08 ownership; revisit the dependency during the MRD integration phase. | PAT consumes the approved shared storage contract through PAT-owned patient association and API/UI integration. Keep upload optional on registration; support profile upload, preview, replacement and removal for authorized users. Do not select file formats, size limits or additional privacy policy here; follow approved shared technical/security contract and existing audit/retention rules. | Approved shared contract and environment with durable private storage; PAT upload/retrieval is authenticated and patient/hospital/role scoped; no public URL; actual image content and agreed types/size are validated; registration without an image succeeds; registration with an image and existing-patient upload, refresh, replacement, removal, invalid-file rejection and unauthorized-access tests pass; audit and retention follow approved contracts. |
| PAT-OPEN-03 Blood-group verification policy | FR-PAT-01 / FR-PAT-05 (blood-group demographic data) | Patient stores `blood_group` only. Existing records are not represented as verified. No approved Lab/clinical verification contract or evidence link was found. No verification action was added. | Clinical governance must decide acceptable evidence/source (including whether a specific lab result/specimen or repeat sample is required), verifier roles, mismatches, expiry/reverification, display and use restrictions. | Clinical governance and Laboratory owner; PAT implementer | Preserve current value as unverified; add `blood_group_provenance` (`patient_reported`/`staff_entered`) and append-only `PatientBloodGroupVerification` with patient, verified value, evidence/source reference, verifier, timestamp, hospital and audit. Proposed read/write routes are `GET/POST /api/v1/patients/{id}/blood-group-verifications/`. Proposed write grant: PAT-scoped `FR-PAT:blood_group_verification:verify`, assigned only after approved role mapping; never reuse Reception demographic update for clinical verification. Never use patient-reported data for transfusion decisions. | Approved clinical policy and verifier grant; old rows remain unverified; mismatches preserve both reported and verified values; provenance/evidence/audit persisted; unauthorized action denied; clinical owner signs off tests. |
| PAT-OPEN-04 ABHA consent linkage | FR-PAT-16 (and FR-PAT-12 consent ledger) | ABHA identifier number/address format checks and local identifier storage exist. Manual sighting is distinguished from external ABDM verification. Consent ledger is append-only, but identifier rows are not consent-linked. ABDM processing is not enabled. | Approve whether local ABHA recording requires consent; exact consent purpose/text, guardian authority/evidence, validity, withdrawal effect, and a separate policy/adapter for any external ABDM action. | Privacy/product owner; ABDM integration owner; PAT implementer | Proposed purpose `ABHA_IDENTIFIER_RECORDING`, distinct from `ABDM_EXTERNAL_VERIFICATION`. Proposed append-only `PatientIdentifierConsentLink` references identifier, consent, purpose, linked actor/time. Require approved active/granted/unexpired consent for the covered action; withdrawal blocks future processing without erasing history. Local action keeps existing hospital-scoped `FR-PAT:patient:update`; external verification remains disabled absent its own permission and service contract. | Written purpose/text/guardian/withdrawal decision; consent link is atomic and auditable; withdrawn/expired/denied consent blocks subsequent covered actions; local sighting cannot be mislabeled as ABDM; no outbound ABDM requests until adapter approval. |
| PAT-OPEN-05 PAT–EMR visit history | FR-PAT-14 | EMR provides paginated `GET /api/v1/emr/patients/{patient_id}/timeline/?page=&page_size=` with EMR-owned scope/audit. Current allow-list authorizes Doctor/Nurse; Reception is excluded. PAT does not mount the timeline. | EMR owner approval for Reception access and an explicitly limited projection/grant. No permission broadening in PAT. | EMR owner; Reception product owner; PAT implementer | Create an EMR-owned read-only contract/grant for Reception. Proposed minimum fields: encounter date, department, visit type, status and canonical encounter reference; exclude notes, diagnoses, prescriptions, allergies and reports unless separately authorized. PAT consumes only the approved API. | EMR documents the contract and explicit permission; R-05 Reception sees only approved fields for same-hospital patients; doctor/department and patient isolation remain enforced; reads are audited; denied/out-of-scope cases fail closed; PAT–EMR regression tests pass. |
| PAT-OPEN-06 Permanent patient merge | FR-PAT-13 | PAT duplicate candidate review is advisory and independent of merge. MRD owns the segregated Phase 6 merge workflow and lineage. No permanent-patient merge action exists in PAT. | MRD approval of request/review/execute/reverse lifecycle, eligibility, evidence/reason, transfer rules, idempotency, audit/outbox and reversal/compensation. | MRD owner; identity governance; PAT implementer | Defer execution to MRD. PAT may submit duplicate evidence and display canonical merge status only through the approved MRD API. Preserve distinct requester/approver; atomic identity/encounter/document/subresource integrity; immutable audit and canonical redirect. | MRD contract and policy approved; self-approval is impossible; transfer is atomic/idempotent; every action is audited; merged identities are immutable and resolve to canonical record; approved reversal tests pass; PAT has no direct merge writes. |
| PAT-OPEN-07 Guardian/dependent follow-up | FR-PAT-10; FR-POR delegation contract | Guardian CRUD is implemented. Phase 4 added a patient-scoped, hospital-filtered, audited pending delegation list using existing `FR-POR:delegation:approve`, plus staff verify/reject UI calling the existing verification API. Existing API enforces consent/relationship state, scopes, audit and revocation. Backend/frontend regressions pass. | No known blocker remains for the scoped staff workflow delivered in Phase 4. Any expanded dependent workflow must be specified without making guardian/contact linkage itself grant portal access. | PAT/POR owner; Reception product owner | Treat the current staff pending-request review as implemented. Handle new requests only when a concrete gap is reported; retain existing consent, active guardian relationship, role grant, scope, expiry, verification and revocation controls. | Existing regressions remain green: same-patient pending list, hospital scope, R-05 grant, portal-user denial, audit, verify/reject and consent lifecycle. Any requested expansion has explicit approved acceptance criteria before implementation. |
| PAT-OPEN-08 INS/GOV external eligibility adapters | FR-PAT-15 | PAT read-only profile sections use live patient-filtered INS/GOV GET APIs with existing Reception view grants. PAT does not write or claim eligibility approval. INS/GOV external verification remains fail-closed when payer/agency adapters are absent. | INS/GOV owners need official payer/agency adapters and credentials before external verification can be completed. Any new PAT projection fields/roles require owner approval. | INS owner; GOV owner; payer/agency integration owners | Keep state in INS/GOV. Continue to show source/status/date as returned by owner APIs, clearly distinguishing documented/manual records from external verification. Do not duplicate eligibility state or bypass owner permissions. | Owner adapters are approved and pass their own contract tests; PAT remains read-only and patient/hospital scoped; unavailable adapters remain explicit failures; no fabricated approval or coverage guarantee. |
| PAT-OPEN-09 Consent document attachment dependency | FR-PAT-12 | Consent capture and withdrawal work with actor/time/reason/audit; arbitrary `document_id` attachments fail closed because DocumentFile is absent. | Same DocumentFile owner dependency as photo; document classification, private retrieval, consent-document retention and access rules need owner approval. | DocumentFile/storage owner; MRD; privacy owner; PAT implementer | Keep consent ledger active without attachments. Once DocumentFile exists, link documents by opaque private object ID and authorized retrieval contract; do not accept unverified UUIDs as attachments. | DocumentFile approved; consent-to-document relationship validated against same patient; private authorized retrieval and audit; withdrawn consent retains historical attachment linkage; negative unauthorized/cross-patient tests pass. |
| PAT-OPEN-10 Regression/tooling follow-up | QA evidence for FR-PAT-01–16 | Latest approved run: PAT/POR/ER backend 37 passed; frontend PAT 22 passed; `manage.py check` reported no issues. Earlier host Python test collection lacked `asgiref`; Docker isolated runs passed. Earlier full frontend lint reported an existing unrelated unused `error` at `frontend/src/features/iam/PortalLogin.tsx:284:16` plus six warnings; targeted lint on prior changed PAT files passed. Phase 4 build/lint/type checks were not run. | Correct the unrelated IAM lint issue in its owning module and decide when broader build/type/lint verification is authorized; no current PAT regression failure is known. | Frontend IAM owner for PortalLogin; PAT owner for future approved verification | Keep this scoped issue separate from PAT implementation. Run targeted PAT type/build/lint verification after authorization or in the next integrated QA gate; keep browser verification out of scope unless separately authorized. | PAT regressions and Django check remain green; unrelated lint error is fixed by IAM owner or explicitly accepted; final integrated build/type/lint results are recorded. |

## Final Git status and intended PAT file changes

Final status is preserved as the working-tree record below. The deliberate design-file deletion remains a separate `D` entry; it is not part of PAT implementation and is not staged. `.vite-cache/` remains preserved.

Branch: `feature/patient-opd-integration`
HEAD: `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`
Origin fetch/push: `https://github.com/ishthiyaqbaig/lakshmi_kishore_hospitality.git`

```text
 M backend/apps/patients/serializers.py
 M backend/apps/patients/test_b_cp02_patient_management.py
 M backend/apps/patients/test_fr_por_extended.py
 M backend/apps/patients/urls.py
 M backend/apps/patients/views.py
 M contracts/openapi/nextcare-v1.yaml
 D docs/design/nextcare_v4_revised.html
 M frontend/src/features/patients/PatientDirectoryPanel.test.tsx
 M frontend/src/features/patients/PatientDirectoryPanel.tsx
 M frontend/src/features/patients/PatientRegistrationForm.test.tsx
 M frontend/src/features/patients/PatientRegistrationForm.tsx
 M frontend/src/features/patients/PatientSubResourcesSection.test.tsx
 M frontend/src/features/patients/api.ts
 M frontend/src/features/patients/types.ts
 M frontend/src/styles/tokens.css
?? .vite-cache/
?? docs/integration/FR_PAT_AUTOMATED_VERIFICATION_REPORT.md
?? docs/integration/FR_PAT_CODE_LEVEL_INSPECTION.md
?? docs/integration/FR_PAT_FEATURE_IMPLEMENTATION_REPORT.md
?? docs/integration/FR_PAT_PENDING_TASKS.md
?? docs/integration/FR_PAT_REMAINING_FEATURES_REPORT.md
?? frontend/src/features/patients/PatientCoverageReadOnlyPanel.test.tsx
?? frontend/src/features/patients/PatientCoverageReadOnlyPanel.tsx
?? frontend/src/features/patients/PatientDelegationReviewPanel.test.tsx
?? frontend/src/features/patients/PatientDelegationReviewPanel.tsx
?? frontend/src/features/patients/PatientIdCard.test.tsx
?? frontend/src/features/patients/PatientIdCard.tsx
```

### PAT implementation and regression changes

- `backend/apps/patients/serializers.py`
- `backend/apps/patients/views.py`
- `backend/apps/patients/urls.py`
- `backend/apps/patients/test_b_cp02_patient_management.py`
- `backend/apps/patients/test_fr_por_extended.py`
- `contracts/openapi/nextcare-v1.yaml` (PAT detail field and delegation-list contract)
- `frontend/src/features/patients/PatientDirectoryPanel.tsx`
- `frontend/src/features/patients/PatientDirectoryPanel.test.tsx`
- `frontend/src/features/patients/PatientRegistrationForm.tsx` (prior-phase duplicate review)
- `frontend/src/features/patients/PatientRegistrationForm.test.tsx` (prior-phase duplicate review)
- `frontend/src/features/patients/PatientSubResourcesSection.test.tsx` (prior-phase fixture)
- `frontend/src/features/patients/api.ts`
- `frontend/src/features/patients/types.ts`
- `frontend/src/features/patients/PatientIdCard.tsx`
- `frontend/src/features/patients/PatientIdCard.test.tsx`
- `frontend/src/features/patients/PatientDelegationReviewPanel.tsx`
- `frontend/src/features/patients/PatientDelegationReviewPanel.test.tsx`
- `frontend/src/features/patients/PatientCoverageReadOnlyPanel.tsx`
- `frontend/src/features/patients/PatientCoverageReadOnlyPanel.test.tsx`
- `frontend/src/styles/tokens.css`

Reports retained from preceding phases: `FR_PAT_CODE_LEVEL_INSPECTION.md`, `FR_PAT_AUTOMATED_VERIFICATION_REPORT.md`, and `FR_PAT_REMAINING_FEATURES_REPORT.md`. This register is the consolidated handoff for remaining work.

### Separate intentional deletion

- `D docs/design/nextcare_v4_revised.html` — intentionally deleted by user, preserved, unstaged, uncommitted, and not to be restored.

### Other preserved working-tree item

- `?? .vite-cache/` — pre-existing and preserved.

No source change outside PAT-owned frontend/backend code and the PAT API contract documentation was made during the PAT implementation. No Git history operation was performed.
