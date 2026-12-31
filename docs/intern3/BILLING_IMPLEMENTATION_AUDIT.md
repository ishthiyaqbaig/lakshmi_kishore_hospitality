# Billing (BIL) Implementation Audit

**Baseline:** Hospital SRS FR-BIL §28, FR-PAY §29 where applicable, BR-006, BRL-010–012/016–017, Workflow 7.7, TC-017/021/039, plus the supplied 25-item BIL checklist.  
**Branch:** `feature/finance-hrms-integration`, HEAD `395e800bf585f84a76cfbb2995de969d893c5dfb` before this work.  
**Safety:** shared Neon and production were not accessed for writes, migrated or seeded. Existing worktree changes were preserved.

## Findings by requirement

| ID | Requirement | Current status | Evidence and current behavior | Gap / dependency |
|---|---|---|---|---|
| BIL-001 | Charge intake and invoice itemization | PARTIALLY IMPLEMENTED | `BillingChargeRequest`, `InvoiceItem`; `consume_billing_charge_requested_event`, `create_manual_charge`, `create_draft_invoice`; charge and invoice APIs/UI. | Source-event and tariff checks exist, but the complete stream, payment and PostgreSQL workflow remains incomplete/unverified. |
| BIL-002 | Consolidated patient invoice generation | PARTIALLY IMPLEMENTED | `create_draft_invoice` assembles same-patient, same-hospital pending charges; derives and validates encounter/admission context from authoritative records; `add_charge_to_draft_invoice` preserves that context. | Cross-encounter/admission consolidation fails closed because no authorized consolidation policy is configured; payer allocation and runtime verification remain incomplete. |
| BIL-003 | Invoice finalization and immutable stored totals | PARTIALLY IMPLEMENTED | `finalize_invoice` locks invoice/lines and recomputes Decimal totals; lifecycle tests cover replay and mutation. | Full downstream tax, payment, adjustment and Finance reconciliation is incomplete. |
| BIL-004 | Invoice cancellation with controlled charge release | PARTIALLY IMPLEMENTED | `cancel_invoice` records reason/history and releases charges for cancelled drafts. | Finalized/paid invoice cancellation correctly fails closed; approved credit-note/reversal flow is absent. |
| BIL-005 | Invoice PDF generation and download | VERIFICATION PENDING | `backend/apps/billing/pdf.py`; hospital-scoped `BillingInvoicePdfView`; Billing UI. | Source and tests exist; current backend and browser PDF checks were unavailable. |
| BIL-006 | OPD billing stream | PARTIALLY IMPLEMENTED | `backend/apps/opd/services.py` emits canonical charge outbox; Billing consumes and validates tariff. | Full OPD invoice/payment reconciliation was not verified. |
| BIL-007 | IPD billing stream | PARTIALLY IMPLEMENTED | `backend/apps/ipd/services.py` emits charge events; Billing consumer exists. | Interim/final discharge, transfer and replay lifecycle needs isolated verification. |
| BIL-008 | Laboratory billing stream | PARTIALLY IMPLEMENTED | `backend/apps/laboratory/services.py` emits charge events; Billing consumer exists. | Cancellation, duplicate and source-to-invoice reconciliation needs testing. |
| BIL-009 | Radiology billing stream | PARTIALLY IMPLEMENTED | `backend/apps/radiology/services.py` emits canonical events. | Imaging order/report lineage and end-to-end invoice proof remain pending. |
| BIL-010 | Pharmacy billing stream | PARTIALLY IMPLEMENTED | Pharmacy producer evidence under `backend/apps/prescriptions/`; Billing charge consumer. | Completed dispensing identity, quantity and replay need DB-backed verification; Billing must not own stock. |
| BIL-011 | Procedure and surgery billing stream | PARTIALLY IMPLEMENTED | Operation-theatre outbox and tests exist under `backend/apps/operation_theatre/`. | Cancellation/correction and exact procedure lineage need end-to-end proof. |
| BIL-012 | Room and bed charges | PARTIALLY IMPLEMENTED | IPD/Beds sources and generic Billing consumer are present. | A complete occupancy-period producer and transfer overlap prevention were not established. |
| BIL-013 | Nursing and service charges | PARTIALLY IMPLEMENTED | Nursing and shared service/tariff code exists. | A complete nursing billable event producer and runtime path were not established. |
| BIL-014 | Package billing | NOT IMPLEMENTED | No package-specific Billing model, service, API or usable UI workflow found. | Package price, inclusions and eligibility must come from authorized configuration; none were invented. |
| BIL-015 | Emergency billing | PARTIALLY IMPLEMENTED | Emergency service emits Billing charge events; consumer exists. | Temporary-to-identified patient reconciliation and no-duplicate final invoice need DB tests. |
| BIL-016 | Advance payment adjustment | PARTIALLY IMPLEMENTED | Payments owns immutable invoice-bound payments; Billing UI includes collection. | No unallocated patient advance allocation/reversal workflow was identified. Do not create a parallel Payments ledger. |
| BIL-017 | Discount and concession application | BLOCKED — POLICY / AUTHORITY APPROVAL | Discount fields and Billing invoice update permission exist. | Authorized categories, limits and maker-checker role are undocumented. No discount policy was inferred. |
| BIL-018 | Applicable tax calculation | BLOCKED — POLICY / AUTHORITY APPROVAL | Finance has `tax_engine.py`, `tax_register.py` and immutable snapshots. Billing currently stores zero tax when creating charges. | Finance tax register accepts approved AP/AR source contracts, not this finalized invoice event. Missing configuration must not be presented as approved zero tax. Requires approved FR-BIL source/tax configuration. |
| BIL-019 | Credit and debit adjustments | NOT IMPLEMENTED | Payments refund is a distinct workflow; no Billing adjustment resource/API was identified. | Need immutable credit/debit records and authority-controlled approval/reversal; do not edit finalized totals. |
| BIL-020 | Outstanding balance tracking | PARTIALLY IMPLEMENTED | `Invoice.balance_due`; Payments service updates balances and payment snapshots; invoice outstanding filter. | Advance/payer/credit-note and concurrent reconciliation are incomplete. |
| BIL-021 | Required invoice fields and lineage | PARTIALLY IMPLEMENTED | Invoice, item and source charge retain patient/encounter/admission references, quantities, amounts, currency and source event; invoice context is inferred from selected charges only when unambiguous and checked against patient/hospital records. A persisted `billing_date` is included in API output and PDF. | Amount-level payer allocation remains absent; the new date migration has not been applied or runtime-verified. |
| BIL-022 | Gross/net/outstanding calculation rules | PARTIALLY IMPLEMENTED | Decimal fields, server-side gross/net arithmetic, checks and finalization recalculation exist. | Tax is currently stored as zero in charge creation; authoritative payer/adjustment allocations are incomplete. |
| BIL-023 | Duplicate billing prevention | PARTIALLY IMPLEMENTED | Conditional source uniqueness, inbox event/idempotency constraints, payload conflict handling and replay code/tests exist. | Concurrency/replay tests could not run against PostgreSQL in this environment. |
| BIL-024 | Standalone Billing-to-Finance GL posting contract | PARTIALLY IMPLEMENTED | This work adds `billing.invoice.finalized.v1` persisted in the shared transactional outbox and a hospital-scoped handoff status endpoint/UI. | No Finance consumer/acknowledgement is registered. Event remains pending; no GL journal is created. Approved recognition and mapping policy is required before a posting consumer can activate. |
| BIL-025 | Billing charge idempotency and reconciliation replay | VERIFICATION PENDING | Durable charge event idempotency, conflict rejection, inbox replay API and UI exist; backend tests are present. | Backend database and browser replay evidence could not be run. |

No requirement is marked FULLY IMPLEMENTED AND VERIFIED. Source presence is not runtime acceptance. BIL-024 now has a versioned durable **source handoff**, not GL posting or Finance acknowledgement.

## API surface

Existing routes are mounted below `/api/v1/billing/`: `charges/`, `reconciliation/rejected/`, `reconciliation/inbox/<id>/replay/`, `invoices/`, `invoices/<id>/`, `invoices/<id>/items/`, `invoices/<id>/history/`, `invoices/<id>/finalize/`, `invoices/<id>/cancel/`, and `invoices/<id>/pdf/`. This change adds read-only `GET invoices/<id>/finance-handoff/`. Existing outpatient payer selection remains at `encounters/<id>/payer-selection/`.

All new visibility uses the existing FR-BIL invoice VIEW authorization and hospital scoping. It does not add roles or posting permissions.

## Current verified counts

| Status | Count |
|---|---:|
| FULLY IMPLEMENTED AND VERIFIED | 0 |
| PARTIALLY IMPLEMENTED | 19 |
| NOT IMPLEMENTED | 2 |
| BLOCKED — POLICY / AUTHORITY APPROVAL | 2 |
| BLOCKED — EXTERNAL DEPENDENCY | 0 |
| VERIFICATION PENDING | 2 |
| **Total** | **25** |

The detailed matrix is in `INTERN_3_REQUIREMENT_TRACEABILITY_MATRIX.md`. Current check results are in `BILLING_TEST_REPORT.md`.

## Remaining work by dependency

1. **Core integrity:** resolve BIL-018 tax configuration so missing or ambiguous rules fail closed; finish persisted invoice-date and payer-allocation fields; preserve immutable adjustment history; verify cancellation only after payment/Finance reversal semantics exist.
2. **Core Billing workflows:** complete BIL-016 unallocated-advance allocation through the Payments-owned ledger and BIL-019 credit/debit adjustments without editing finalized totals.
3. **Source streams:** establish complete room/bed and nursing billable-event producers; verify every source stream's order/service lineage, cancelled-source rejection, transfer/replay behavior, and patient-identity reconciliation.
4. **Configured packages and discounts:** add usable workflows only after authorized package definitions and discount authority are configured. No values or approval limits are inferred.
5. **Finance handoff:** add a Finance-owned consumer, durable journal acknowledgement/reference, reconciliation and recovery only after approved source, tax, account mapping and posting policies exist. The current Billing event is a durable source contract only.
6. **Acceptance evidence:** run backend Billing tests on isolated PostgreSQL and authenticated browser workflows. The current Windows environment has no usable pytest environment and Docker Engine access was denied, so these items remain unverified.
