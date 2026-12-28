# FR-PAT Phase 4 — Isolated Feature Implementation

Date: 2026-12-17
Repository: `D:/Nextcare-lakshmi_kishore_hospitality`
Branch: `feature/patient-opd-integration`
Base commit: `44ef87b1d395bd7c27d5eecf8bf9c67128c88187`
Previous phase: [FR_PAT_REMAINING_FEATURES_REPORT.md](FR_PAT_REMAINING_FEATURES_REPORT.md)

## Implementation summary

Phase 4 implemented PAT-owned features that can use existing authorized contracts and prepared a consolidated approval request for work that depends on product/clinical/security approval or another module owner. No APT work, external-module business logic, global IAM permissions, database migrations, browser checks, production/shared database operations, commits, pushes, or merges were performed. Existing worktree changes and `.vite-cache/` were preserved. The intentional `docs/design/nextcare_v4_revised.html` deletion remains untouched and is recorded separately from PAT implementation.

### Implemented

1. **Draft patient card:** Added a print-preview component in the reception patient profile using the existing authorized patient detail response. The detail serializer now includes `hospital_name` as a backward-compatible read-only field. The draft shows hospital name, patient name, UHID, DOB or approximate age, and registration date. It is visibly marked “Draft — not an issued identity card”; approval of wording/print format is still required before treating it as final. Print is client-side and creates no public URL or stored file.
2. **Guardian/dependent staff workflow:** Added a hospital-scoped pending delegation list to the existing `GET /api/v1/patients/delegations/?patient_id=<uuid>` endpoint, sharing the current `FR-POR:delegation:approve` grant and Reception/Administration allow-list already required by the verify endpoint. Reads are patient/hospital filtered, pagination uses the standard API paginator, and list access is audited without storing names in the audit snapshot. The profile panel now lists pending requests and offers verify/approve or reject through the existing verification endpoint. It displays requested scopes and expiry, allows selecting an active guardian record, and keeps the consent and verification action in the existing server workflow. Guardian linkage alone does not create access. Rejection requires a reason in the UI.
3. **Read-only INS/GOV records:** Added an on-demand profile panel using only `GET /api/v1/insurance/eligibilities/?patient_id=...` and `GET /api/v1/government-schemes/beneficiaries/?patient_id=...`. These endpoints already authorize R-05 Reception with the corresponding `FR-INS:eligibility:view` and `FR-GOV:beneficiary:view` grants, apply hospital and patient scope, and audit reads. The PAT panel uses `apiRequestLive` (not mock data), does not create/update/verify records, and labels values as recorded information rather than a guarantee. Each endpoint’s authorization/error is surfaced independently. Profile panels reset when the selected patient changes.

## Changed files

| File | Change |
|---|---|
| `backend/apps/patients/serializers.py` | Added read-only `hospital_name` to Patient detail output. |
| `backend/apps/patients/views.py` | Added patient-scoped pending delegation listing under existing FR-POR approval authorization and audit. |
| `backend/apps/patients/urls.py` | Registered additive `GET /patients/delegations/` route before the existing verify route. |
| `backend/apps/patients/test_b_cp02_patient_management.py` | Asserted the detail response includes the correct hospital name. |
| `backend/apps/patients/test_fr_por_extended.py` | Added tests for scoped pending list, required patient ID, Reception authorization, portal-user denial and audit. |
| `contracts/openapi/nextcare-v1.yaml` | Documented the additive pending-list route and hospital-name detail field. |
| `frontend/src/features/patients/PatientIdCard.tsx` | Added the draft printable card. |
| `frontend/src/features/patients/PatientCoverageReadOnlyPanel.tsx` | Added read-only INS/GOV profile reads. |
| `frontend/src/features/patients/PatientDelegationReviewPanel.tsx` | Added staff pending-request review actions. |
| `frontend/src/features/patients/PatientDirectoryPanel.tsx` | Mounted card, delegation review and coverage panels in the patient profile. |
| `frontend/src/features/patients/api.ts`, `types.ts` | Added live delegation API methods/types and hospital detail field. |
| `frontend/src/styles/tokens.css` | Added card-only print rules. |
| `frontend/src/features/patients/PatientIdCard.test.tsx` | Added draft card field/print regression. |
| `frontend/src/features/patients/PatientCoverageReadOnlyPanel.test.tsx` | Added patient-scoped INS/GOV read-only regression. |
| `frontend/src/features/patients/PatientDelegationReviewPanel.test.tsx` | Added staff list/approval regression. |
| `frontend/src/features/patients/PatientDirectoryPanel.test.tsx` | Added hospital-name detail fixture. |

Existing prior-phase PAT changes remain in the worktree: pre-registration duplicate review UI, its tests, and hospital-isolation test. This phase did not modify or remove those changes.

## Consolidated approval request

No clinical or privacy-sensitive policy was inferred. Please approve or revise the following concrete proposals before these features are finalized/enabled.

### A. Patient card field set and format — required to finalize FR-PAT-07

The draft currently contains exactly:

- Hospital name
- Patient full name
- UHID
- Date of birth, or approximate age when DOB is absent
- Registration date

Draft format is a single-sided, text-only, no-photo card in a 3.5-inch-wide layout printed on a 4 × 2.7-inch page. The card omits sex, phone, address, blood group, ABHA, insurance/scheme, contacts, clinical data and QR/barcode. The preview is marked “Draft — not an issued identity card.”

Access currently inherits the patient detail API’s authenticated role and hospital scope through the Reception profile; there is no public URL. Printing occurs client-side and is not separately audited. To finalize, approve the field set and format, confirm whether issue/print must be audited (and through which authorized endpoint), and confirm whether patient-portal or clinical-role printing is out of scope. A card is not considered officially issued until this approval is recorded.

**Contract/data impact:** current `GET /api/v1/patients/{patient_id}/` with existing `FR-PAT:patient:view` supplies the patient fields; `hospital_name` is an additive read-only detail field sourced from the patient’s protected hospital relation. No card table or new endpoint is proposed for this print-only card. A print audit endpoint is a separate decision if the hospital requires print-level audit beyond the already authorized patient-detail read. Changed files for the draft: `backend/apps/patients/serializers.py`, `frontend/src/features/patients/types.ts`, `PatientIdCard.tsx`, `PatientDirectoryPanel.tsx`, `styles/tokens.css`, `contracts/openapi/nextcare-v1.yaml` and card tests.

### B. Patient photograph — FR-PAT-08 retained by PAT; deferred to MRD integration

No patient photo upload was enabled. The feature remains optional during registration and owned by PAT. Existing HR employee private storage is not a patient-media contract; MRD documents that the shared DocumentFile binary service/private retrieval capability is absent and file upload fails closed. FR-PAT-08 is deferred until the MRD integration phase provides an approved patient-photo storage contract. The pending-task register records the exact dependency and approval needed. No independent PAT storage architecture is authorized.

The following design notes from the prior prompt are proposals only, not original requirements or approved implementation decisions:

- **PAT metadata row:** UUID; protected Patient FK; opaque DocumentFile ID; MIME type; byte size; SHA-256; upload status; uploader UUID; created/replaced timestamps; soft-retirement state. Never store a public URL or expose a storage key.
- **Upload:** authenticated staff with existing hospital-scoped `FR-PAT:patient:update`; same-hospital active patient only; multipart upload to the authorized private DocumentFile quarantine API; proposed JPEG/PNG only, reject SVG/animated images, max 5 MiB and decoded dimensions ≤ 4096 × 4096; check extension, declared MIME and magic bytes; decode/re-encode to strip metadata; virus scan/quarantine; enforce checksum and size before activation. Size/type limits and image processing are proposals pending owner approval.
- **Read:** an authenticated streaming endpoint (or short-lived signed URL minted only after server authorization) requiring the same active-hospital/patient scope and approved role grant; private/no-store response; no public ACL, direct object URL, or guessable key.
- **Audit/lifecycle:** audit accepted/rejected upload, scan outcome, replacement, view/download, retirement and denial with actor, role, patient and file ID; define consent/notice, retention, replacement/revocation and deletion semantics with privacy/security owner.
- **Dependency:** DocumentFile owner must provide upload/quarantine, malware scan, private storage, authorized retrieval and lifecycle contract. HR storage cannot substitute.
- **Proposed API/permission boundary:** `POST /api/v1/patients/{patient_id}/photo/` with multipart `file`, and `GET /api/v1/patients/{patient_id}/photo/` streaming only; create requires existing hospital-scoped `FR-PAT:patient:update`, read requires existing hospital/patient-scoped `FR-PAT:patient:view`. Both also require the DocumentFile service’s authenticated private-object flow. No storage URL is returned. Proposed database work is a `PatientPhoto` metadata model/table with the fields above and protected Patient/DocumentFile references. Affected PAT files would be `models.py`, migration, serializers, views, URLs, patient service/subresource logic, frontend patient API/profile component, OpenAPI and PAT upload/access tests. None are created until the DocumentFile contract and policy decisions are approved.

### C. Blood-group provenance and clinical verification — clinical approval required

Backward-compatible model/UI proposal: leave `Patient.blood_group` as the currently captured value and treat existing/new values as **unverified**; add nullable `blood_group_provenance` (`patient_reported` or `staff_entered`) and a separate append-only `PatientBloodGroupVerification` with patient FK, verified ABO/Rh value, source type and lab-result/specimen reference where relevant, verifier UUID/role, verified timestamp, hospital and audit reference. Never auto-verify or overwrite the patient-reported value. Proposed API: `GET /api/v1/patients/{id}/blood-group-verifications/` and `POST` to add an evidence-backed verification record; response exposes reported and verified values separately. Proposed write permission is a new PAT-scoped `FR-PAT:blood_group_verification:verify` grant, assigned only after clinical governance names eligible Laboratory/clinical roles; do not reuse Reception demographic-update permission for a clinical decision. Do not use it for transfusion decisions. Do not add a verification action until clinical governance approves acceptable evidence, verifier roles, mismatch/reconciliation, expiry/reverification, display behavior and access rules. Affected files would be PAT model/migration, serializer/view/service/URL, UI and API tests plus OpenAPI. No migration or UI action has been added.

### D. ABHA consent linkage — privacy/product approval required

Proposed explicit consent purpose: `ABHA_IDENTIFIER_RECORDING`, distinct from any future `ABDM_EXTERNAL_VERIFICATION` or data-sharing purpose. Proposed behavior: ABHA identifier creation/update requires an active, unexpired `PatientConsent` of the approved purpose and `granted` status; withdrawal blocks future processing while preserving the identifier and append-only audit. Link actions to consent UUID. For a stable relational history, add append-only `PatientIdentifierConsentLink` with identifier FK, consent FK, purpose, linked actor and timestamp. Use the current authenticated hospital-scoped `FR-PAT:patient:update` grant for local identifier/consent capture; any external ABDM verification would need its own approved permission and service contract and remains disabled. Keep manual staff sighting distinct from ABDM status. Confirm whether recording alone requires consent, guardian authority/evidence, withdrawal effect and approved consent text. Affected files would be PAT model/migration, serializers, identifier/consent services and views, UI, OpenAPI and regression tests. No schema or enforcement change was made.

## Features requiring another phase or owner contract

- **FR-PAT-08 photo:** blocked by DocumentFile/storage owner contract, as above.
- **FR-PAT-14 visit history:** EMR already has `GET /api/v1/emr/patients/{patient_id}/timeline/?page=&page_size=` with EMR-owned scope/audit. Reception is not in the EMR endpoint’s current Doctor/Nurse workspace and role allow-list. Pending PAT–EMR task: EMR owner to approve an explicit read-only Reception grant and exact timeline projection. Proposed Reception minimum is encounter date, department, visit type and status only; clinical notes, diagnoses, prescriptions, allergies and reports stay excluded until separately approved. Do not broaden EMR permissions in PAT.
- **FR-PAT-13 permanent merge:** deferred to MRD. Preserve separate requester/approver, audit/outbox, transaction integrity, duplicate evidence, canonical redirect, idempotency, transfer and reversal rules. PAT continues advisory candidate inspection and does not merge.
- **FR-PAT-15 insurance/scheme:** profile integration is implemented using existing patient-filtered INS/GOV GET APIs and existing Reception view grants. INS/GOV remain owners of policy/beneficiary state and external checks. Their live external verification still fails closed when their payer/agency adapter is unavailable. PAT neither claims approval nor changes owner behavior.
- **FR-PAT-06 temporary registration:** remains owned by ER; prior ER regression covered it. No duplicate PAT path.

## Regression results

Backend execution uses `config.settings.test` in the existing isolated Compose project `nextcare-codex-integration`; PostgreSQL is on port 5433. Test data is synthetic; pytest creates/removes `test_nextcare_dev`. The isolated database service is stopped after the test run, with the existing volume retained.

| Command | Result |
|---|---|
| `npm run test -- src/features/patients` | **7 files / 22 tests passed** (includes card, coverage and delegation panel regressions). |
| `pytest apps/patients/test_b_cp02_patient_management.py apps/patients/test_a_cp01_integration.py apps/patients/test_fr_pat_subresources.py apps/patients/tests.py apps/patients/test_portal.py apps/patients/test_fr_por_extended.py apps/emergency/tests.py::test_er_temp_identity_billing_exception_stat_orders_and_reconciliation_merge` | **37 passed in 275.33s**. Includes new serializer field and staff delegation list authorization/scope/audit checks. |
| `python manage.py check` using `config.settings.test` | **System check identified no issues (0 silenced).** |
| Browser checks, builds, lint, type checks | Not run. No browser verification was authorized. |

## Updated FR-PAT traceability

| FR-PAT | Status after Phase 4 |
|---|---|
| 01 registration | Implemented and regression tested. |
| 02 unique UHID | Implemented; concurrency/rollback regression retained. |
| 03 patient search | Implemented; scope/isolation regression retained. |
| 04 duplicate identification | Implemented independent of merge; pre-registration candidate review blocks POST until explicit user review. |
| 05 demographic update | Implemented; allow-list/audit regression retained. |
| 06 emergency/temporary registration | Implemented in ER owner module; no PAT duplicate. |
| 07 patient card | Draft print preview implemented; pending approval of fields/format and print audit/audience. |
| 08 photograph | Optional PAT-owned feature; deferred to MRD integration pending an approved shared private, durable patient-photo storage/retrieval/lifecycle contract. No separate PAT storage architecture is authorized. |
| 09 emergency contacts | Implemented and regression tested. |
| 10 guardian/dependent management | Guardian CRUD and staff pending delegation list/verify/reject UI implemented using FR-POR grants; consent/relationship controls remain in existing APIs. |
| 11 referral | Implemented and regression tested. |
| 12 consent | Explicit ledger capture/withdraw implemented and tested; DocumentFile attachment remains unavailable. |
| 13 permanent merge | Deferred to MRD; no PAT merge behavior. |
| 14 visit history | Pending PAT–EMR Reception read contract; existing Doctor/Nurse timeline permissions unchanged. |
| 15 insurance/scheme | Read-only patient profile views implemented via existing INS/GOV APIs and Reception view grants; external verification remains owner-owned. |
| 16 ABHA | Local format/source handling implemented and tested; consent linkage proposal awaits approval; ABDM processing remains disabled. |

## Worktree and boundary record

Branch remains `feature/patient-opd-integration`; no commit, push or merge was made. The intended HTML deletion remains `D docs/design/nextcare_v4_revised.html`, separate from PAT code changes and not staged. Existing `.vite-cache/` is preserved. No other module source was changed. No APT work was started.

## Verdict

**PARTIALLY INTEGRATED — APPROVALS AND CROSS-MODULE INTEGRATION PENDING.** The supported patient card preview, guardian delegation staff review and read-only INS/GOV profile sections are implemented. Remaining approvals and owner tasks are consolidated in [FR_PAT_PENDING_TASKS.md](FR_PAT_PENDING_TASKS.md). Permanent-patient merge remains assigned to MRD.
