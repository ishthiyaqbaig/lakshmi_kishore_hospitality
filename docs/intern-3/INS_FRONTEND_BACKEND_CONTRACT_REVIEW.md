# Insurance Frontend and Backend Contract Review

**Review date:** 2026-12-21  
**Repository:** `D:\lakshmi_kishore_hospitality`  
**Branch / HEAD:** `integration/full-stack-44-modules` / `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`

## Scope and evidence

This is a source review of the Insurance frontend, Insurance and Billing APIs, backend permissions/services/serializers, IAM navigation, and document references. It did not connect to a database or run backend tests. The worktree was already dirty at review start (Finance, Payroll, Insurance frontend, IAM navigation, documentation, and untracked files); all existing changes were preserved. The only newly created file is this report.

Focused test command actually executed:

```powershell
cd frontend
npm.cmd test -- src/features/insurance/InsuranceWorkspace.test.tsx
```

Result: **1 test file passed; 9 tests passed; 0 failed**. The test spies/mock-resolves Insurance and Billing API functions, so this was a frontend component test with no backend/database call. Docker-backed verification was unavailable: `docker compose ps frontend` failed because access to the Docker engine pipe was denied. No full frontend suite or backend tests were run.

## Insurance API contract matrix

The route prefix is `/api/v1/insurance/`. “Response” refers to the backend serializer or response builder; the TypeScript interfaces are not always complete representations of those responses.

| Frontend operation | Backend endpoint / method | Contract review |
|---|---|---|
| List insurers / create or update insurer | `GET/POST insurers/` | GET query supports `page`, `page_size`; POST uses `InsurerUpsertSerializer`, server upserts by hospital + `insurer_code`; returns insurer serializer. **Defect:** backend requires `Idempotency-Key`; frontend `createInsurer` sends none. |
| List TPAs / create or update TPA | `GET/POST tpas/` | POST uses `TpaUpsertSerializer`; `insurer_id` is checked against actor hospital; response is TPA serializer. **Defect:** required idempotency header omitted by frontend. |
| List/create patient policy | `GET/POST policies/` | GET supports patient/status/page filters; POST validates date order and decimal bounds, then returns policy serializer. **Defect:** frontend omits required idempotency header. Frontend sends the serializer’s field names and UUID references. |
| Update policy | `PATCH policies/{policy_id}/` | `PatientInsurancePolicyUpdateSerializer`; frontend setup workspace does not expose this operation. |
| List/document eligibility | `GET/POST eligibilities/` | POST records staff-documented evidence; it does not claim verified coverage. **Defect:** frontend omits required idempotency header. |
| External eligibility verification | `POST eligibilities/{eligibility_id}/verify-external/` | Backend deliberately fails closed with 424 when payer adapter is unavailable. Frontend avoids simulated success; route is not presented as a live external verification. |
| List/create preauthorization | `GET/POST preauths/` | POST validates hospital/patient/policy, validity, cashless eligibility and optional linked records. Frontend sends `Idempotency-Key`; request fields match serializer. |
| Submit/decide preauthorization | `POST preauths/{id}/submit/`, `POST preauths/{id}/decide/` | Backend request for submit is empty; decide uses decision, amount, reference and notes. Frontend funnels calls through `runInsuranceAction(path,payload)`; no idempotency header is sent. Decision is a staff-recorded payer value, not an external insurer call. |
| List/create claim | `GET/POST claims/` | POST requires patient, policy, invoice, optional admission/encounter/preauth, cashless flag and amount; frontend sends an idempotency key and uses a Billing invoice. Backend returns claim serializer. |
| Claim detail | `GET claims/{id}/` | Returns claim serializer with documents, history, copay traces and optional settlement. Frontend uses encoded claim ID correctly. |
| Attach document metadata/reference | `POST claims/{id}/documents/` | Serializer accepts category/title/name/MIME and EMR/MRD or external DocumentFile IDs. No binary upload is implemented; external file reference fails closed if DocumentFile app is unavailable. Frontend does not provide document upload. |
| Submit claim | `POST claims/{id}/submit/` | Payload supports payer claim reference and notes. Frontend sends through generic action helper without idempotency header; backend submission is a state transition. |
| Review claim | `POST claims/{id}/review/` | Payload uses backend decision enum and approved amount/co-pay/disallowed/rejection fields. Frontend action payload is untyped and no idempotency key is sent. |
| Resubmit claim | `POST claims/{id}/resubmit/` | Backend serializer defines exact correction fields; frontend calls generic action helper without idempotency header. Verify UI payload against `InsuranceClaimResubmitSerializer` before relying on resubmission. |
| Collect co-pay | `POST claims/{id}/collect-copay/` | Backend invokes canonical Payments `record_payment`; frontend generic action helper sends payload but no idempotency header. |
| Settle claim | `POST claims/{id}/settle/` | Backend creates settlement and attempts Finance posting through an explicitly fail-closed adapter (424 until consumer/account mapping exists). Frontend generic action helper does not send idempotency header and types response as `unknown`. |
| Reconcile claim | `GET claims/{id}/reconcile/` | Backend returns a reconciliation dictionary; frontend reconciliation type covers displayed amounts/status but omits IDs present in backend result. |
| Insurer receivables | `GET receivables/` | Backend returns insurer-wise summaries; frontend type matches visible aggregate fields. |
| Billing invoice lookup | Billing `GET` invoices endpoint via `listBillingInvoices({patient_id})` | Frontend filters returned invoices to `final`, `part_paid`, or `paid`. Billing helper fetches a page of 50 and has no caller page parameter; result set can therefore omit later matching invoices. This is a pagination completeness risk, not a wrong endpoint. |

Backend route evidence: `backend/apps/insurance/urls.py`. Endpoint serializers and permissions: `backend/apps/insurance/views.py`, `backend/apps/insurance/serializers.py`. Frontend API methods: `frontend/src/features/insurance/api.ts`; setup calls: `InsuranceSetupWorkspace.tsx`; workflow calls: `InsuranceWorkspace.tsx`.

## Defect and risk register

| Severity / status | Finding and evidence | Impact / next evidence |
|---|---|---|
| **High — DEFECT** | Setup creates for insurers, TPAs, policies and eligibility omit `Idempotency-Key` (`api.ts` create helpers and `InsuranceSetupWorkspace.tsx` calls). Their backend services call `_execute_serialized_idempotent`, which invokes `validate_idempotency_key`; missing header raises `IDEMPOTENCY_KEY_REQUIRED` 400 (`backend/apps/common/idempotency.py:68`, `backend/apps/insurance/services.py:138`, plus service call sites). | Those setup submissions are rejected by the live backend. Add client key generation/retention on retries and test each create only after owner authorization. |
| **High — DEFECT** | `resolve_hospital()` uses active grant department hospital only when available, otherwise selects the first active `HospitalProfile` (`services.py:98–110`). `resolve_ins_actor_context()` calls it before all scoped operations (`services.py:249–265`). | An absent/ambiguous grant department can bind a request to a default tenant. Source confirms fallback behavior, but exploitability and intended hospital-wide grant semantics are **not established**. IAM/Insurance owners must define authoritative hospital source and fail-closed behavior; test cross-hospital access under grants with null/missing department. |
| **Medium — DEFECT / contract weakness** | `runInsuranceAction(path, payload)` accepts arbitrary path and `Record<string, unknown>`, returns `unknown`, and never sends an idempotency key (`api.ts:161–169`). Several mutating lifecycle endpoints are routed through it. | Weaker compile-time contract and retry safety; backend operations that call idempotency validation can reject requests. Confirm each action’s service behavior and add typed endpoint wrappers with stable retry keys. |
| **Medium — PARTIALLY VERIFIED** | Billing invoice lookup requests only one 50-record page (Billing API helper) while the Insurance workspace uses it to select claim invoices. | A matching finalized invoice beyond the first page is unavailable to claim creation. Requires paging/filters and a regression test with >50 invoices. |
| **Medium — PARTIALLY VERIFIED** | `InsuranceClaim`/document/settlement TypeScript types omit backend response fields (`hospital`, `copay_traces`, document relation/uploader and external reference fields, settlement identifiers/relations/outbox fields). | Current visible UI fields are represented; response types do not describe the full serializer contract, allowing future consumers to miss fields. Align types to serializers. |
| **High — BLOCKED BY APPROVAL** | Insurance document model stores metadata and EMR/MRD references, not a file field; `assert_document_file_available_for_external_attachment()` returns 424 if `apps.documents` is absent (`models.py:650+`, `adapters.py:45–58`). | Private binary storage, MIME/content and magic-byte checks, size limits, malware scanning, retention/deletion, download authorization and download audit are not established for Insurance. A document-storage contract and owning module integration are required before upload implementation. |
| **High — PARTIALLY VERIFIED** | Settlement service is described as Finance/Billing outbox handoff, but `assert_finance_posting_available()` always raises 424 (`adapters.py:62–70`). | Settlement-to-ledger posting is intentionally unavailable, so the UI cannot claim Finance posting completion. Requires approved Finance mapping/consumer and integration-owner contract. |
| **Medium — NOT VERIFIED** | Tests cover happy-path rendering/create actions and are fully mocked. They do not establish actual permission enforcement, tenant isolation, server error presentation, duplicate replay, policy date rejection, or all failure lifecycle paths. | Add API-level tests only in an approved isolated environment; the user explicitly prohibited DB/backend testing in this review. |

## Authorization and tenant isolation

All Insurance views use `InsurancePortalPermission` (`backend/apps/insurance/permissions.py:34–57`), and each view declares method-specific FR-INS permissions, allowed workspace slugs and role codes in `views.py`. IAM `check_portal_permission()` checks authenticated active user/session, active grant, workspace, role and effective permission (`backend/apps/iam/permissions.py:14+`). This is authorization enforcement, not automatic queryset scoping.

Service-level hospital filtering is present for insurer masters, TPAs, patient policies, eligibility, preauths, claims, claim detail, documents, settlement and receivables; patient portal role R-14 receives additional patient scope. Related objects in policy/claim/preauth/document paths are checked against the actor hospital and, where relevant, the same patient/policy. Cross-hospital identifier lookup for claims returns 404 after filtering. Source review therefore verifies broad tenant filters **conditional on the resolved `actor.hospital` being correct**. The fallback in `resolve_hospital()` above prevents a complete isolation PASS. No runtime cross-hospital API test was run.

Review, preauth decisions and settlements require APPROVE permissions and restricted staff role/workspace allowlists. Copay has its own CREATE permission and role allowlist. Frontend visibility does not secure these endpoints. `InsuranceWorkspace` tests do not exercise the real permission class.

## Shared navigation

`frontend/src/features/iam/portals.ts` adds Insurance tabs: Overview, Insurers, TPAs, Policies, Eligibility, Authorizations, Claims and Receivables. This follows the existing portal registry convention. `WorkspaceView.tsx` checks route authorization with `moduleRouteIsAuthorized`, validates the requested tab against `portal.tabs`, and mounts `InsuranceWorkspace`; backend endpoint permissions remain authoritative. The Insurance entry does not change other portal definitions in the inspected block. Since `portals.ts` is shared IAM navigation and already has an existing worktree modification, IAM/navigation owner review is required before changing it. A module-dashboard embedding uses Claims with a no-op tab callback (`frontend/src/features/modules/ModuleDashboards.tsx`), so embedded navigation does not provide the same tab switching behavior as the portal route.

## Document storage readiness

| Capability | Evidence-based status |
|---|---|
| Private binary storage | Not established for Insurance; no Insurance file field or upload route found. |
| MIME and magic-byte validation | Not established; metadata fields alone are accepted. |
| File-size restriction | Not established for Insurance binary uploads. |
| Malware scanning | Not established. |
| Retention/deletion policy | Not established in Insurance document model/service. |
| Hospital/patient authorization | Verified for metadata attachment references: claim is hospital-filtered; EMR note and MRD record must match hospital and claim patient. |
| Download audit | Not established; no Insurance download endpoint found. |
| External DocumentFile linkage | Fail-closed 424 when document app is unavailable; no binary handling in this module. |

## Test coverage gaps

Existing focused UI suite has 9 mocked tests for claim/preauth display, insurer create, eligibility documentation, preauth/claim create, reconciliation and receivables. Missing or incomplete coverage includes:

- Missing idempotency header on each setup create; conflict/replay behavior and double-click/retry.
- API 400/403/404/409/424 presentation and retry behavior.
- Wrong-hospital IDs for list/detail/mutations, null-department and ambiguous grant cases.
- Invalid or inverted policy dates at the actual API boundary.
- Unverified eligibility must not create a claim as if approved; server-side behavior and UI error display.
- Claim rejection/correction/resubmission payload and lifecycle; duplicate submissions.
- Preauth decision failures and invalid amounts/state transitions.
- Missing settlement fields, duplicate settlement, Finance-posting 424 handling.
- Failed reconciliation, zero/empty receivables and pagination beyond the Billing first page.
- Document reference mismatch and fail-closed storage behavior.
- Real authorization checks and audit outcomes via API tests.

## Recommended next implementation task

Fix and test the **Insurance setup idempotency contract** first: create a stable key per user submission for insurer, TPA, policy and eligibility, retain it across retry of the same payload, and clear it only after success or payload change. Use typed request/response helpers and focused tests that assert the `Idempotency-Key` header is sent. Separately, obtain IAM/Insurance owner direction on hospital resolution before any tenant-scope code change. Do not build binary attachments until the shared private document-storage contract is approved.

## Exact files inspected

- `frontend/src/features/insurance/InsuranceSetupWorkspace.tsx`
- `frontend/src/features/insurance/InsuranceWorkspace.tsx`
- `frontend/src/features/insurance/api.ts`
- `frontend/src/features/insurance/types.ts`
- `frontend/src/features/insurance/InsuranceWorkspace.test.tsx`
- `frontend/src/features/iam/portals.ts`
- `frontend/src/features/iam/WorkspaceView.tsx`
- `frontend/src/features/modules/ModuleDashboards.tsx`
- `frontend/src/features/billing/api.ts`
- `backend/apps/insurance/urls.py`
- `backend/apps/insurance/views.py`
- `backend/apps/insurance/serializers.py`
- `backend/apps/insurance/permissions.py`
- `backend/apps/insurance/services.py`
- `backend/apps/insurance/models.py`
- `backend/apps/insurance/adapters.py`
- `backend/apps/iam/permissions.py`
- `backend/apps/iam/services.py`
- `backend/apps/common/idempotency.py`
- `frontend/package.json`

