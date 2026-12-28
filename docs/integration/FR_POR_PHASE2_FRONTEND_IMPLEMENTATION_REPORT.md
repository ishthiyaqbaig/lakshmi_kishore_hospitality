# FR-POR Phase 2 — Existing Patient Portal API Integration

## Scope and Git state

- Branch: `feature/intern5-fr-por-phase2`
- Starting baseline / current HEAD: `1932cb65974945c6436ebeaebcf0ef9822cf8721`
- Changes are limited to patient portal frontend code, its tests and this report.
- No backend, IAM, PAT model, other module, Docker, database or deployment changes were made.
- No commit, push or merge was performed.
- The earlier inspection report remains untouched and untracked in `.worktrees/integration-validation-03394ae`.

## Implemented patient-facing sections

Added an in-portal secondary navigation for **Clinical History**, **Discharge Summaries**, **Follow-up Reminders** and **Feedback**. It is contained in the existing patient workspace and does not change shared IAM portal routing. Section labels and the new section copy support English, Telugu, Hindi and Urdu; Urdu sections use RTL direction.

### Clinical History

- Reads `/api/v1/patient/clinical-records/` and `/api/v1/patient/consultations/` through the shared API client.
- Displays active allergies, completed OPD encounters, returned diagnoses, returned finalized/amended note content, non-cancelled follow-up plans, issued patient certificates and IPD admission summaries.
- Does not render the certificate rows returned as `cancelled`.
- Uses only fields returned by these patient-safe projections. It does not query or render drafts or add local clinical records.
- Adds protected View/Download actions for completed encounter summaries and issued certificates. Requests use the existing cookie-authenticated private PDF fetch; View displays the returned blob in an in-portal viewer and revokes its object URL when the viewer closes or the component unmounts. Download uses the existing blob download helper.
- The current backend projections are not paginated: clinical-records caps completed encounters and related lists; consultations caps OPD/IPD history. The UI displays the returned result and does not invent another pagination contract.

### Discharge Summaries

- Reads `/api/v1/patient/discharge-summaries/` using the existing pagination envelope (`page`, `page_size=25`, `meta.pagination.count`).
- Displays only summaries returned by the backend list, which filters to finalized summaries for discharged admissions.
- Implements previous/next page controls when the backend count exceeds one page.
- Adds cookie-authenticated private View/Download actions at `/api/v1/patient/discharge-summaries/{summary_id}/pdf/`.
- OPD completed encounter summary PDFs are linked from Clinical History through the existing `/api/v1/patient/encounters/{encounter_id}/discharge-summary-pdf/` contract.

### Follow-up Reminders

- Reads `/api/v1/patient/follow-up-reminders/` and displays the returned reference, due date, department, doctor, status, instructions and source.
- Does not claim SMS, email, push or other reminder delivery.
- The existing endpoint returns a bounded list without a pagination contract; no client-side fabricated continuation is added.

### Patient Feedback

- Reads `/api/v1/patient/feedback/` and displays returned feedback history with backend pagination.
- Posts only the serializer-supported fields: `rating` (1–5), `category` (consultation, nursing, diagnostics, billing, facility or general), and `comments` (maximum 2000 characters). Optional encounter/doctor IDs are omitted because this form does not have an approved linked-selection contract.
- Sends the required `Idempotency-Key`; the same key is retained for a retry of unchanged form content and replaced when content changes.
- Shows success only after the POST returns successfully. Failed requests display an error and no success notice.

## API contract and known limitations

| Contract | Frontend use | Result / limitation |
|---|---|---|
| `GET /patient/clinical-records/` | Clinical History | Non-paginated response with patient ID/UHID, active allergies, completed encounters, finalized note data, follow-up history, referrals and certificates. UI renders only relevant returned fields and filters cancelled certificates. |
| `GET /patient/consultations/` | Clinical History | Non-paginated OPD/IPD history; UI uses the returned IPD admission summary because OPD encounters are already displayed with richer clinical-record fields. |
| `GET /patient/discharge-summaries/` | Discharge Summaries | Paginated finalized/discharged IPD rows; no mismatch found. |
| `GET /patient/discharge-summaries/{id}/pdf/` | View/Download | Existing private PDF route, fetched with session credentials and no public URL. |
| `GET /patient/encounters/{id}/discharge-summary-pdf/` | Clinical History | Existing completed-encounter guard; private PDF fetched with session credentials. |
| `GET /patient/certificates/{id}/pdf/` | Issued certificates | Existing endpoint checks patient ownership but does not itself filter certificate status. The UI only exposes rows whose clinical-record response says `issued`; this is a UI filter, not a backend security change. A direct-ID status guard remains a backend contract limitation for the owner to review. |
| `GET /patient/follow-up-reminders/` | Follow-up Reminders | Returns patient-scoped reminder rows; no delivery state beyond API-provided status is claimed. |
| `GET /patient/feedback/` | Feedback history | Paginated list; client handles standard shared envelope. |
| `POST /patient/feedback/` | Feedback form | Uses rating/category/comments and required idempotency header; no API mismatch found. |

The backend-level registration/account-link gap and IAM authenticated-session `settings` issue documented in the inspection report remain untouched. This frontend work does not make an unlinked patient account usable and does not fix or bypass IAM.

## Files changed

- `frontend/src/features/patients/PatientPortalWorkspace.tsx`
- `frontend/src/features/patients/PatientPortalWorkspace.test.tsx`
- `frontend/src/features/patients/PatientPortalClinicalSections.tsx` (new)
- `frontend/src/features/patients/PatientPortalClinicalSections.test.tsx` (new)
- `frontend/src/features/patients/patientPortalApi.ts`
- `frontend/src/features/patients/patientPortalApi.test.ts` (new)
- `docs/integration/FR_POR_PHASE2_FRONTEND_IMPLEMENTATION_REPORT.md` (new)

`npm ci --prefer-offline` installed 387 locked packages in this isolated worktree. `package-lock.json` was not changed. The test runner created an untracked `.vite-cache/` in this new worktree; it has been preserved.

## Verification results

- Focused Vitest command:

  ```text
  npx vitest run src/features/patients/PatientPortalClinicalSections.test.tsx src/features/patients/patientPortalApi.test.ts src/features/patients/PatientPortalWorkspace.test.tsx
  ```

  **3 test files passed, 29 tests passed.** Coverage includes clinical history and loading/empty/error/permission-denied states, finalized discharge summaries and pagination, private PDF request credentials and actions plus object-URL cleanup, reminder rendering and failure behavior, feedback validation/history/submission/failure, existing workspace navigation and four-language navigation/RTL.
- TypeScript: `npx tsc -b --pretty false` — passed.
- Targeted ESLint on the six changed/new patient portal code/test files — passed with no warnings.
- Production build: `npm run build` — passed. Vite emitted a large JavaScript chunk warning (>500 kB minified).
- `git diff --check` — passed.
- Backend tests: not run. No backend files or contracts were changed; the backend was reused as-is. No database was accessed.
- Browser/manual verification: not performed.

## Remaining dependencies and readiness

- **IAM owner:** production patient activation/account-to-UHID linking and the existing authentication import defect remain unresolved. No IAM change was made.
- **Backend certificate contract owner:** consider requiring an issued certificate status in the PDF endpoint itself; current UI filters to issued rows, while direct PDF lookup is patient-ownership guarded only.
- **API pagination contract:** clinical records, consultations and reminders have bounded non-paginated results; frontend cannot request older pages until backend contract owners provide pagination.
- Runtime authentication, API persistence, patient/hospital isolation and actual downstream discharge/reminder data were not exercised. Browser acceptance remains pending.

**PR readiness:** implementation and focused frontend checks are complete for review, but this branch has not been committed or published. Runtime acceptance remains outstanding, and the independent IAM/account-link dependency still prevents full FR-POR completion.

## Pre-commit code review update

- Replaced the previous `window.open(..., "noopener,noreferrer")` PDF viewer path. The return value can be `null` when `noopener` is applied, which caused a false fallback to download. The new in-portal protected PDF viewer displays the authenticated response blob and revokes its object URL on close or component unmount.
- Reviewed all seven Phase 2 files (six Patient Portal frontend code/test files plus this report). Secondary navigation remains inside the existing workspace. The section labels are covered for English, Telugu, Hindi and Urdu; Urdu uses RTL direction. No patient information is logged. These sections call their API clients and do not substitute local records after an API failure.
- **Confirmed certificate PDF status defect:** `backend/apps/patients/portal_views.py:1106–1118` rejects only when the certificate's patient differs from the resolved patient; PDF rendering continues at `:1120` without checking certificate status. `CertificateStatus` defines `issued` and `cancelled` (`backend/apps/opd/models.py:443–445`). The frontend filters the clinical-record response to issued rows, but this does not protect direct authenticated API requests for a cancelled certificate ID. Treat direct certificate PDF access as **not release-ready** until the issued-only rule is enforced at the API boundary.
- **Backend owner:** PAT/FR-POR owner for the `PatientPortalCertificatePdfView` handler (Intern 5), coordinating with the OPD certificate lifecycle owner if status transitions are shared. No backend code was changed.
- **Recommended backend tests:** (1) own issued certificate returns PDF; (2) own cancelled certificate is denied and PDF rendering is not called; (3) another patient's issued certificate remains denied; and (4) verified guardian access requires active, granted clinical delegation scope. Confirm the intended denial status and audit event with the owner.
- Final focused suite after correction: **3 files passed, 29 tests passed**. TypeScript, targeted ESLint, production build and `git diff --check` passed. The production build still reports a >500 kB JavaScript chunk warning.

**Commit-readiness:** the seven Phase 2 frontend/report files are safe to stage as one FR-POR frontend change. Exclude `.vite-cache/` and ignored dependency/build output. This does not clear the backend certificate-status issue or the IAM/account-link dependencies; certificate PDF access remains blocked from release acceptance until the backend rule is reviewed and enforced.
