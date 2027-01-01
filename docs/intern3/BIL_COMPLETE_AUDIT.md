# BIL — Billing Complete Audit

**Audit Date:** 2026-12-31  
**Current Branch / HEAD:** `integration/full-stack-44-modules` / `54b9d0ec631796d08009ec47ab6b84cb6680440e`  
**Latest Finance/Billing Branch (Inspected):** `origin/feature/finance-hrms-integration` / `ac71863` (adds `consolidation.py`, `draft_charges.py`, `note_tax.py`, `corrections.py`, `billing.invoice.finalized.v1` outbox)  
**Total SRS Requirements:** 25 (`BIL-001` .. `BIL-025`)  
**Strict Completion %:** **0.0% (0 / 25)**  
**Source-Complete (Verification Pending):** **80.0% (20 / 25)**  

| Status | Count |
|---|---:|
| FULLY IMPLEMENTED | 0 |
| VERIFICATION PENDING | 20 |
| PARTIALLY IMPLEMENTED | 4 |
| NOT IMPLEMENTED | 0 |
| BLOCKED — POLICY / AUTHORITY APPROVAL | 1 |
| BLOCKED — EXTERNAL DEPENDENCY | 0 |

---

## Module Architecture Summary
- **Backend (`backend/apps/billing/`):** 4 models (`BillingChargeRequest`, `Invoice`, `InvoiceItem`, `OutpatientPayerSelection`), 4 migrations (`0001`–`0004`), 11 endpoints under `/api/v1/billing/`, ReportLab PDF (`pdf.py`), Celery outbox consumer (`tasks.py`), `IntegrationInbox` + `Idempotency-Key` controls.
- **Frontend (`frontend/src/features/billing/`):** `BillingWorkspace.tsx`, `api.ts`. (`OutpatientPayerSelectionView` is not wired in `api.ts`/`BillingWorkspace.tsx`.)
- **Tests (Declared, Not Executed at `54b9d0e`):** Backend 40 across 5 files; Frontend 16 (`BillingWorkspace.test.tsx`). `py_compile` passed.

---

## Requirement-by-Requirement Audit (25 Requirements)

| Requirement ID | SRS Functionality | Expected Functionality | Backend Implementation | Frontend Implementation | Database Support | Integration | Authorization | Implementation Status | Test Evidence | Remaining Gaps | Priority |
|---|---|---|---|---|---|---|---|---|---|---|---|
| BIL-001 | Charge Intake & Itemization | Capture manual & event-driven billable charges | `BillingChargeRequest`, `BillingChargeListCreateView` (`/charges/`) | `BillingWorkspace.tsx` Charge Queue | `billing_charge_requests` (`0001`–`0003`) | `IntegrationInbox`, `ServiceCatalog`, `Tariff` | `FR-BIL:charge:view/create` (`R-10`) | **VERIFICATION PENDING** | `tests.py`, `test_invoice_items_api.py` (declared) | Runtime DB & API tests | P1 |
| BIL-002 | Consolidated Patient Invoices | Assemble multiple charges into patient invoices | `Invoice`, `InvoiceItem`, `BillingInvoiceListCreateView`, `BillingInvoiceItemListCreateView` | `BillingWorkspace.tsx` | `invoices`, `invoice_items` (`0001`–`0003`) | Dept-scoped via `billing_permission_department` | `FR-BIL:invoice:view/create/update` | **VERIFICATION PENDING** | `test_a2_invoice_lifecycle.py` (declared) | Runtime consolidation & isolation tests | P1 |
| BIL-003 | Invoice Finalization & Immutable Totals | Finalize draft invoice & lock line items/totals | `BillingInvoiceFinalizeView` (`/invoices/<id>/finalize/`) | `BillingWorkspace.tsx` Finalize action | `invoices.status = final` | Blocks further line edits | `FR-BIL:invoice:update` (`R-10`) | **VERIFICATION PENDING** | `test_a2_invoice_lifecycle.py` (declared) | Runtime immutability & concurrency tests | P0 |
| BIL-004 | Draft Invoice Cancellation | Cancel draft invoices & release charges to `pending` | `BillingInvoiceCancelView` (`/invoices/<id>/cancel/`) | `BillingWorkspace.tsx` Cancel action | `invoices.status = cancelled` | Releases `BillingChargeRequest` | `FR-BIL:invoice:update` (`R-10`) | **VERIFICATION PENDING** | `test_a2_invoice_lifecycle.py` (declared) | Runtime cancellation tests (finalized requires credit note -> BIL-019) | P1 |
| BIL-005 | Invoice PDF & Download | Render A4 branded PDF with DRAFT/CANCELLED watermarks | `BillingInvoicePdfView` (`/invoices/<id>/pdf/`), `pdf.py` | `BillingWorkspace.tsx` PDF button | Reads `Invoice` & `InvoiceItem` | `administration.resolve_presentation` | `FR-BIL:invoice:view` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime PDF rendering & language tests | P2 |
| BIL-006 | OPD Billing | Outpatient encounter billing & charge capture | `InvoiceType.OPD`, `OutpatientPayerSelection` | `BillingWorkspace.tsx` | `invoices`, `billing_outpatient_payer_selections` | `apps.opd` | `FR-BIL:*` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime OPD end-to-end tests | P1 |
| BIL-007 | IPD Billing | Inpatient admission billing & interim/final bills | Uses `InvoiceType.OTHER` + `admission_id` (no `IPD` enum) | `BillingWorkspace.tsx` | `invoices.admission_id` | `apps.ipd` | `FR-BIL:*` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | Missing `InvoiceType.IPD` enum & dedicated IPD interim-bill workflow | P1 |
| BIL-008 | Laboratory Billing | Consume lab charge events into billing | `consume_billing_charge_requested_event` (`services.py`) | `BillingWorkspace.tsx` | `billing_charge_requests` | `apps.laboratory` via `IntegrationOutbox` | `FR-BIL:charge:*` | **VERIFICATION PENDING** | `test_integration_idempotency.py` (declared) | Runtime outbox replay tests | P1 |
| BIL-009 | Radiology Billing | Consume radiology charge events into billing | `consume_billing_charge_requested_event` | `BillingWorkspace.tsx` | `billing_charge_requests` | `apps.radiology` via `IntegrationOutbox` | `FR-BIL:charge:*` | **VERIFICATION PENDING** | `test_integration_idempotency.py` (declared) | Runtime outbox replay tests | P1 |
| BIL-010 | Pharmacy Billing | Consume pharmacy issue charge events into billing | `consume_billing_charge_requested_event` | `BillingWorkspace.tsx` | `billing_charge_requests` | `apps.pharmacy` via `IntegrationOutbox` | `FR-BIL:charge:*` | **VERIFICATION PENDING** | `test_integration_idempotency.py` (declared) | Runtime outbox replay tests (returns/credit notes in BIL-019) | P1 |
| BIL-011 | Procedure & Surgery (OT) Billing | Consume OT/procedure charge events into billing | `consume_billing_charge_requested_event` | `BillingWorkspace.tsx` | `billing_charge_requests` | `apps.operation_theatre` via `IntegrationOutbox` | `FR-BIL:charge:*` | **VERIFICATION PENDING** | `test_integration_idempotency.py` (declared) | Runtime outbox replay tests | P1 |
| BIL-012 | Room & Bed Billing | Automated daily bed/room charge accrual | Charge outbox consumer only; no bed-day scheduler | `BillingWorkspace.tsx` | `billing_charge_requests` | `apps.beds` | `FR-BIL:charge:*` | **PARTIALLY IMPLEMENTED** | None dedicated | No automated daily bed-charge accrual job | P1 |
| BIL-013 | Nursing & Service Billing | Nursing/ward service charge capture | Manual/outbox charge creation | `BillingWorkspace.tsx` | `billing_charge_requests` | `apps.nursing` | `FR-BIL:charge:*` | **PARTIALLY IMPLEMENTED** | None dedicated | No dedicated nursing-service billing workflow | P2 |
| BIL-014 | Package Billing | Bundled clinical/surgical package pricing & inclusions | **Not Implemented** | **None** | None | N/A | N/A | **NOT IMPLEMENTED** | None | No package billing model, tariff bundle, or UI | P1 |
| BIL-015 | Emergency Billing | Dedicated ER billing & fast-track settlement | Uses `InvoiceType.OTHER` (no `ER` enum) | `BillingWorkspace.tsx` | `invoices` | `apps.emergency` | `FR-BIL:*` | **PARTIALLY IMPLEMENTED** | None dedicated | Missing `InvoiceType.ER` & ER fast-track UI | P2 |
| BIL-016 | Advance Payment Adjustment | Apply patient advance deposits against invoices | **Not Implemented** (`apps.payments` has no deposit wallet) | **None** | None | `apps.payments` | N/A | **PARTIALLY IMPLEMENTED** | None | Depends on PAY-008 patient advance wallet | P1 |
| BIL-017 | Discounts & Concessions | Role-limited discounts with approval workflow | `discount_amount` field exists | `BillingWorkspace.tsx` | `billing_charge_requests`, `invoices` | None | `FR-BIL:invoice:create/update` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | No discount approval limits or maker-checker workflow | P1 |
| BIL-018 | Tax Calculations | Configurable GST/tax calculation per service/tariff | **Hardcoded `tax_amount = Decimal("0.00")`** in `services.py` | Displays `0.00` | `tax_code`, `tax_amount` columns exist | None | N/A | **NOT IMPLEMENTED** | None | Tax calculation engine not wired; policy pending | P1 |
| BIL-019 | Credit & Debit Adjustments | Credit/debit notes for finalized/paid invoices | `cancel_invoice` returns `409 INVOICE_CANCELLATION_REQUIRES_CREDIT_NOTE` | **None** | `InvoiceStatus.ADJUSTED` enum only | `apps.payments` | N/A | **NOT IMPLEMENTED** | None | Credit/debit note models, APIs & UI not implemented | P1 |
| BIL-020 | Outstanding Balances & Payer Selection | Track `balance_due` & select OPD self-pay vs insurance policy | `OutpatientPayerSelectionView` (`/encounters/<id>/payer-selection/`), `outstanding_only` filter | `BillingWorkspace.tsx` (lacks payer-selection UI) | `billing_outpatient_payer_selections` (`0004`) | `apps.insurance`, `apps.payments` | `FR-BIL:payer_selection:configure` | **PARTIALLY IMPLEMENTED** | `tests.py` (declared) | Frontend `api.ts`/`BillingWorkspace.tsx` does not wire `OutpatientPayerSelectionView` | P1 |
| BIL-021 | Required Invoice Fields & Traceability | Unique invoice number, hospital, patient, audit history | `BillingInvoiceHistoryView` (`/invoices/<id>/history/`) | `BillingWorkspace.tsx` | `invoices` | `apps.audit` (`FR-BIL` + `FR-PAY`) | `FR-BIL:invoice:view` | **VERIFICATION PENDING** | `tests.py` (declared) | Runtime history & field completeness tests | P1 |
| BIL-022 | Gross, Net & Outstanding Calculations | Accurate `Decimal(18,2)` gross, discount, tax, net & `balance_due` | `services.py` recalculation | `BillingWorkspace.tsx` | `invoices` | Synchronized with `apps.payments` | `FR-BIL:*` | **VERIFICATION PENDING** | `test_a2_invoice_lifecycle.py` (declared) | Runtime arithmetic & payment-sync tests | P0 |
| BIL-023 | Duplicate Billing Prevention & Idempotency | Prevent duplicate source charges & HTTP replay duplicates | `uq_billing_active_source_charge`, `uq_invoice_item_charge_request`, `IntegrationInbox` | `BillingWorkspace.tsx` | Partial unique constraints (`0001`, `0002`) | `apps.integration` | `FR-BIL:*` | **VERIFICATION PENDING** | `test_integration_idempotency.py` (14, declared) | Runtime concurrency & `40001`/`40P01` retry tests | P0 |
| BIL-024 | Billing-to-Finance GL Integration | Emit durable accounting events on invoice finalization | None (no BIL→FIN outbox consumer) | None | None | `apps.finance` | N/A | **BLOCKED — POLICY / AUTHORITY APPROVAL** | None | Finance owner approval & BIL→FIN contract required | P1 |
| BIL-025 | Charge Idempotency & Reconciliation Replay | View rejected charge inbox events & replay safely | `BillingReconciliationRejectedListView`, `BillingReconciliationReplayView` | `BillingWorkspace.tsx` reconciliation tab | `IntegrationInbox` | `apps.integration` | `FR-BIL:reconciliation:view/update` | **PARTIALLY IMPLEMENTED** | `test_int02_missing_service.py` (declared) | Runtime replay & dead-letter notification E2E tests | P1 |
