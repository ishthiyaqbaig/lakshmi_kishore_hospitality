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


## Verification follow-up at ac71863

Branch `feature/finance-hrms-integration` at `ac718633afbbab35eab74af58a45e489e79d9ebe` plus unstaged fixes. This section supersedes earlier verification counts for the scoped workflows. Only synthetic data on loopback PostgreSQL 18 was used. Hospital policies POL-001 through POL-010 remain pending. No shared Neon or production access.

| Scope | Technical status | Verified | Remaining evidence |
| --- | --- | --- | --- |
| BIL-002 | IMPLEMENTED — VERIFICATION PENDING | Same-patient second encounter required an exact synthetic release and independent authority. New line doubled 900 to 1800. Release restored 900. Concurrent appends returned 201 and 409 with one active addition. API tests cover patient, hospital, episode, finalized invoice, missing tariff and audit rollback. | Multi-admission acceptance, browser negative cases, finalized correction and the broader Billing regression suite. |

### Billing evidence

`backend/apps/billing/services.py` checks duplicates and missing tariff data before general eligibility. `corrections.py` directs journal corrections to the invoice credit or cancellation workflow. `test_invoice_items_api.py` seeds scoped permissions, explicit payer and tariff evidence and exercises invoice item append and removal under concurrent requests. The endpoints are `/api/v1/billing/invoices/{id}/items/` and `/api/v1/billing/invoices/{id}/draft-charges/`. `frontend/src/features/billing/BillingWorkspace.test.tsx` uses current pricing and draft controls. Chrome verification uses the same synthetic consolidation fixture as the API suite.


## Isolated regression and Chrome closure

This supersedes earlier open regression and browser findings for FIN-003, FIN-021, FIN-022 and BIL-002 on `feature/finance-hrms-integration` at `ac718633afbbab35eab74af58a45e489e79d9ebe` plus local changes. See [the 37-case ledger](../intern3/BILLING_TEST_REPORT.md) for the selections and fixture changes. All 37 previously failing names passed. Unique passing results include 42 Billing, 13 Payments, 262 Finance, two selected IAM and 95 frontend tests. Other IAM and application suites are outside this count.

| Requirement | Final isolated verification |
| --- | --- |
| BIL-002 | Chrome added and released a second encounter charge. Same-session API calls checked 1800 then 900 net, denied the wrong workspace (403), duplicate insertion (409) and post-finalization editing (409). Final status and one active item were checked directly on PostgreSQL. |
| FIN-003 | Chrome allocated 30 beside a direct payment of 40, replayed the same allocation identity without changing the 30 outstanding, rejected a conflicting 29 and reversed the allocation. The reconciliation history displayed a rejected refund and the reversal. Partial and full cash refund processing, failed attempts and concurrency passed in backend tests. |
| FIN-021 | Chrome found a missing AP posting and orphan journal. A persisted insurance claim settlement initially stayed pending without its mapping. After synthetic configuration, the UI retry processed it (200). A repeated session request was refused (404) and the database contained exactly one posted settlement journal. |
| FIN-022 | The register began at 0 of 10 active. Four synthetic Finance sessions exercised submission, independent review, tax/legal review, owner decision and activation. The maker's approval attempt returned 403. Chrome showed decision history, compared active version 1 with draft version 2 and replayed the tax calculation with one stored snapshot. |

Chrome used the installed browser in headless mode, local production bundle and synthetic PostgreSQL records via `FIN_POLICY_SMOKE=1` and `python finance_chrome_smoke.py`. Negative requests and revision creation used the authenticated browser context API. The remaining UI transitions were exercised via Playwright. Earlier attempts exposed an ambiguous history locator, an incorrect duplicate-response expectation and misplaced revision evidence. Final local log chrome15 passed. This verifies the listed scenarios only. No production acceptance, external integration certification or deployment permissions are implied.

**FIN-022 = BLOCKED — PENDING FINANCE OWNER APPROVAL**. POL-001 through POL-010 remain pending for the hospital. No shared Neon or production data was accessed.
