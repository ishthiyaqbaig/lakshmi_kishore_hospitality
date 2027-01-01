# INS — Insurance Complete Audit

**Audit Date:** 2026-12-31  
**Current Branch / HEAD:** `integration/full-stack-44-modules` / `54b9d0ec631796d08009ec47ab6b84cb6680440e`  
**Latest Finance/Billing Branch (Inspected):** `origin/feature/finance-hrms-integration` / `ac71863`  
**Total SRS Requirements:** 16 (`INS-001` .. `INS-016`)  
**Strict Completion %:** **0.0% (0 / 16)**  
**Source-Complete (Verification Pending):** **56.3% (9 / 16)**  

| Status | Count |
|---|---:|
| FULLY IMPLEMENTED | 0 |
| VERIFICATION PENDING | 9 |
| PARTIALLY IMPLEMENTED | 5 |
| NOT IMPLEMENTED | 0 |
| BLOCKED — POLICY / AUTHORITY APPROVAL | 0 |
| BLOCKED — EXTERNAL DEPENDENCY | 2 |

---

## Module Architecture Summary
- **Backend (`backend/apps/insurance/`):** 10 `BaseUUIDModel` models, `0001_initial.py`, `InsurancePortalPermission`, fail-closed `adapters.py`, `FR_INS_OUTBOX_EVENTS` (`contracts.py`), mounted at `/api/v1/insurance/`. (`InsuranceSchemaMetaView` in `views.py` L720 is unmounted.)
- **Frontend (`frontend/src/features/insurance/`):** `InsuranceWorkspace.tsx`, `InsuranceSetupWorkspace.tsx`, `api.ts`, `types.ts`. (`api.ts` calls `/insurance/reports/claims/` which does not exist in backend `urls.py`.)
- **Tests (Declared, Not Executed at `54b9d0e`):** Backend 9 (`tests.py`); Frontend 5 (`InsuranceSetupWorkspace.test.tsx`: 3, `InsuranceWorkspace.test.tsx`: 2). `py_compile` passed.

---

## Requirement-by-Requirement Audit (16 Requirements)

| Requirement ID | SRS Functionality | Expected Functionality | Backend Implementation | Frontend Implementation | Database Support | Integration | Authorization | Implementation Status | Test Evidence | Remaining Gaps | Priority |
|---|---|---|---|---|---|---|---|---|---|---|---|
| INS-001 | Insurance Provider (Insurer) Master | Create/list/manage hospital-scoped insurers | `InsurerMaster`, `InsurerCollectionView` (`/api/v1/insurance/insurers/`) | `InsuranceSetupWorkspace.tsx` | `ins_insurer_masters` (`0001_initial.py`) | Referenced by policies & claims | `FR-INS:insurer_master:view/configure` | **VERIFICATION PENDING** | `tests.py` (declared), 3 UI tests (declared) | Runtime DB & API CRUD/isolation tests | P1 |
| INS-002 | TPA Master Management | Create/list/manage Third Party Administrators | `TpaMaster`, `TpaCollectionView` (`/api/v1/insurance/tpas/`) | `InsuranceSetupWorkspace.tsx` | `ins_tpa_masters` (`0001_initial.py`) | Referenced by policies & claims | `FR-INS:tpa_master:view/configure` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime DB & API CRUD/isolation tests | P1 |
| INS-003 | Patient Insurance Details | Manage patient policy numbers, validity dates, insurer/TPA links | `PatientInsurancePolicy`, `PatientPolicyCollectionView`, `PatientPolicyDetailView` (`/policies/`) | `InsuranceWorkspace.tsx` | `ins_patient_policies` (`0001_initial.py`) | Links to `patients.Patient` & `billing.OutpatientPayerSelection` | `FR-INS:policy:*` | **VERIFICATION PENDING** | `tests.py` (declared), 2 UI tests (declared) | Runtime DB & cross-hospital tests | P1 |
| INS-004 | Policy & Coverage Validation | Validate active/in-date policy & sum-insured constraints locally | `services.py` policy validation | `InsuranceWorkspace.tsx` | `ins_patient_policies` | Consumed by `billing` (`_event_payer_category`) | `FR-INS:policy:view` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime validation tests | P1 |
| INS-005 | Eligibility Verification | Verify patient eligibility locally & via external payer | `InsuranceEligibilityRecord`, `EligibilityCollectionView` (`/eligibilities/`) | `InsuranceWorkspace.tsx` | `ins_eligibility_records` | External verify fails closed (424) | `FR-INS:eligibility:*` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | Local eligibility only; external payer verification blocked | P1 |
| INS-006 | Preauthorization | Submit & decide preauthorization requests | `InsurancePreAuthorization`, `PreAuthCollectionView`, `PreAuthSubmitView`, `PreAuthDecideView` | `InsuranceWorkspace.tsx` | `ins_preauthorizations` | Emits `ins.preauth.decided.v1` | `FR-INS:preauth:*` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | Local workflow only; no external payer transmission | P1 |
| INS-007 | Claim Preparation & Creation | Create claims linked to patient, policy & invoice | `InsuranceClaim`, `ClaimCollectionView` (`/claims/`) | `InsuranceWorkspace.tsx` | `ins_claims` | Links to `billing.Invoice` | `FR-INS:claim:create` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime invoice-linkage & idempotency tests | P1 |
| INS-008 | Claim Submission & Status Tracking | Submit claims & track immutable status history | `ClaimSubmitView`, `InsuranceClaimStatusEvent` | `InsuranceWorkspace.tsx` | `ins_claim_status_events` | Emits `ins.claim.submitted.v1` | `FR-INS:claim:update` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime status transition & audit tests | P1 |
| INS-009 | Query, Rejection & Resubmission | Record insurer queries/rejections & resubmit claims | `ClaimReviewView`, `ClaimResubmitView` (`/review/`, `/resubmit/`) | `InsuranceWorkspace.tsx` | `ins_claims`, `ins_claim_status_events` | Audit trail | `FR-INS:claim:approve/update` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime review/resubmit tests | P1 |
| INS-010 | Settlement Processing | Record claim settlements & remittance advice | `InsuranceSettlement`, `ClaimSettleView` (`/settle/`) | `InsuranceWorkspace.tsx` | `ins_settlements` | Emits `ins.claim.settled.v1` to FIN | `FR-INS:settlement:create` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | Local advice only; bank receipt & FIN GL posting mapping pending | P1 |
| INS-011 | Short-Payment & Deduction Handling | Track disallowed/deducted amounts & short-payment reasons | `InsuranceSettlement` disallowance fields | `InsuranceWorkspace.tsx` | `ins_settlements` | Outbox component for disallowance | `FR-INS:settlement:create` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | Full short-payment dispute/write-off workflow incomplete | P2 |
| INS-012 | Patient / Insurer Liability Allocation | Collect patient copay & apply `settled_invoice_credit` | `InsuranceCopayTrace`, `ClaimCollectCopayView` (`/collect-copay/`) | `InsuranceWorkspace.tsx` | `ins_copay_traces` | Calls `payments.record_payment` | `FR-INS:copay:create` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime copay-to-payment reconciliation tests | P1 |
| INS-013 | Insurance Reconciliation & Receivables | Reconcile settled claims to invoices & track insurer receivables | `ClaimReconcileView` (`/reconcile/`), `InsurerReceivablesView` (`/receivables/`) | `InsuranceWorkspace.tsx` | `ins_claims`, `ins_settlements` | `ins.receivable.recognized.v1`, `ins.invoice_reconciliation_requested.v1` | `FR-INS:settlement:*`, `report:view` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | FIN GL mapping pending; end-to-end remittance reconciliation unverified | P1 |
| INS-014 | Insurance Reporting | Claim status & ageing analytics report | **Missing** in `backend/apps/insurance/urls.py` | `api.ts` calls `/insurance/reports/claims/` (404) | N/A | N/A | `FR-INS:report:view` | **NOT IMPLEMENTED** | None | Backend `/insurance/reports/claims/` endpoint missing | P1 |
| INS-015 | External Payer / TPA Gateway | Live electronic eligibility & claim transmission | `FailClosedExternalPayerAdapter` (`adapters.py`, raises 424) | `InsuranceWorkspace.tsx` | N/A | External payer APIs | `FR-INS:eligibility/claim` | **BLOCKED — EXTERNAL DEPENDENCY** | `tests.py` fail-closed check (declared) | External payer contracts, credentials & connectivity unavailable | P3 |
| INS-016 | External Document Binary Storage | Upload/download binary claim documents | `assert_document_file_available_for_external_attachment` (raises 424) | `InsuranceWorkspace.tsx` | `ins_claim_documents` (metadata only) | `apps.documents` not installed | `FR-INS:claim_document:*` | **BLOCKED — EXTERNAL DEPENDENCY** | `tests.py` (declared) | `apps.documents` binary storage/scanner dependency unavailable | P3 |
