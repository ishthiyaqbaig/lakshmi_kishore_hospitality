# FR-FIN Integration Contract Inventory

**Date:** 2026-12-19 (current source inspection supplement)
**Scope:** Static inspection of existing Finance integration producers/consumers. No upstream code changed.
**Status:** Existing PRL/INS/GOV contracts documented from code; proposed BIL/PAY/PRO contracts remain **OWNER_APPROVAL_PENDING**.

## Existing source contracts

### Current inspection supplement

The supplied SRS FR-FIN requirement explicitly includes Billing, Payments, Procurement and Payroll integration. Static source inspection reconfirms Finance consumers for PRL accounting batches and INS/GOV settlement outboxes. BIL/PAY events are not durable accounting contracts, and Procurement exposes an AP handoff without a registered Finance consumer. No upstream business code was modified. Full details and acceptance dependencies are in [`FIN_CODE_LEVEL_INSPECTION_REPORT.md`](../intern-3/FIN_CODE_LEVEL_INSPECTION_REPORT.md).

### Payroll (FR-PRL)

**Producer:** `backend/apps/payroll/services.py` creates a `PayrollAccountingBatch` after payroll run approval.
**Finance consumer:** `post_payroll_accounting_batch` in `backend/apps/finance/services.py`, exposed by the authorized Finance batch-post route.

Current producer payload is a durable `PayrollAccountingBatch` record:

- `batch_reference`: unique string, used as the Finance source reference and idempotency key.
- `payroll_run`: one-to-one reference; Finance uses the payroll period end date as the accounting date.
- `status`: `READY_FOR_POSTING` before consumption, `POSTED` after successful Finance posting.
- `journal_lines`: list of `{mapping_key, debit, credit}` rows. Current source mapping keys are `gross_expense`, `employer_contribution_expense`, `salary_payable`, and `statutory_payable`.
- `total_debit` / `total_credit`: two-decimal totals checked against translated lines.
- `external_finance_reference`, `posted_at`: populated on successful Finance posting.

Finance accepts mapping keys resolved through hospital-configured `FR-PRL` posting mappings. It also retains a legacy `account_code` row form in the consumer; the current payroll producer does not emit that form. Changing or removing this compatibility path requires confirming no other approved producer relies on it.

The Finance operation locks the batch, requires `READY_FOR_POSTING`, validates line sides/totals, requires an unambiguous open Finance period for the payroll period end date, creates the journal idempotently using `(hospital, FR-PRL, batch_reference)`, and updates the batch in one transaction. Trusted draft posting additionally requires the transaction-local journal UUID marker described in the database report.

### Insurance settlement (FR-INS)

**Producer:** `backend/apps/insurance/contracts.py` builds the schema-version-1 payload and `backend/apps/insurance/services.py` writes `ins.claim.settled.v1` to the transactional outbox.
**Finance consumer:** `consume_settlement_outbox` in `backend/apps/finance/services.py`.

Payload keys emitted by the current source:

`event_id`, `schema_version`, `source_module`, `settlement_id`, `settlement_number`, `claim_id`, `claim_number`, `invoice_id`, `patient_id`, `insurer_id`, `insurer_code`, `currency`, `approved_amount`, `settled_amount`, `tds_deducted_amount`, `disallowed_amount`, `patient_copay_amount`, `payment_reference`, `settlement_date`, `occurred_at`, `correlation_id`.

Finance validates event type, module, event ID and canonical settlement/outbox linkage, then reloads the settlement record as the source of truth. It maps the nonzero components `settled_amount`, `tds_deducted_amount`, and `disallowed_amount`; it does not trust payload amounts for posting. Finance requires one open period for the settlement date and active same-hospital account mappings. The inbox/outbox and unique source reference provide replay protection.

### Government scheme settlement (FR-GOV)

**Producer:** `backend/apps/government_schemes/contracts.py` builds the schema-version-1 payload and `backend/apps/government_schemes/services.py` writes `gov.claim.settled.v1` to the transactional outbox.
**Finance consumer:** `consume_settlement_outbox` in `backend/apps/finance/services.py`.

Payload keys emitted by the current source:

`event_id`, `schema_version`, `source_module`, `settlement_id`, `settlement_number`, `claim_id`, `claim_number`, `invoice_id`, `patient_id`, `scheme_info_id`, `scheme_code`, `currency`, `approved_amount`, `settled_amount`, `tds_or_deduction_amount`, `disallowed_amount`, `patient_contribution_amount`, `treasury_payment_reference`, `settlement_date`, `occurred_at`, `correlation_id`.

Finance validates event type, module, event ID and canonical settlement/outbox linkage, then reloads the settlement record as the source of truth. It maps nonzero `settled_amount`, `tds_or_deduction_amount`, and `disallowed_amount` components; it does not trust payload amounts for posting. Finance requires one open period for the settlement date and active same-hospital account mappings. The inbox/outbox and unique source reference provide replay protection.

## BIL / PAY / PRO source evidence and missing Finance contract

### Billing invoice finalization (FR-BIL)

Billing persists the canonical `Invoice` and emits a post-commit `billing.invoice.finalized` realtime invalidation event. The event contains generic resource identity/status/version/time/correlation data and optional department ID; it does not contain accounting lines or a durable Finance outbox event. Finance has no invoice-recognition consumer. The notification event is not an approved accounting posting contract.

### Payment and refund lifecycle (FR-PAY)

Payments persists canonical `Payment`/`Refund` records and emits post-commit realtime invalidation events such as `payment.recorded` and `refund.status_changed`; notifications such as `pay.payment_recorded`, `pay.refund_approved`, and `pay.refund_completed` are workspace notifications. These payloads identify resources and state changes but do not provide a durable Finance settlement contract, account mapping, invoice allocation policy, receivable-clearing rules, or ledger correction semantics. Finance has no payment/refund posting consumer.

### Supplier invoice handoff (FR-PRO)

Procurement has a durable source contract: `AccountsPayableHandoff` plus `procurement.ap_invoice_ready.v1`. Its payload currently includes event/handoff identity, supplier and purchase-order/invoice IDs, invoice number, gross amount, return credit, net payable, status and occurred-at time. `apps.procurement.contracts` explicitly reports that no approved Finance AP consumer contract is registered; records remain `pending_finance_integration`, and posting fails closed. Finance has no AP handoff consumer.

These source implementations exist, but their fields and lifecycle do not by themselves establish an approved FR-FIN accounting consumer contract. Invoice recognition, payment allocation/clearing/refund, and AP posting integrations/subledgers remain **NOT IMPLEMENTED / OWNER_APPROVAL_PENDING**. Their canonical IDs, amount semantics, correction/refund behavior, hospital/department scoping, retry/dead-letter ownership and accounting lifecycle must be agreed with the source owners before Finance consumes them.

Before adding them, the relevant owners must approve:

1. Event names and schema versioning, required/optional fields, stable source and line IDs, currency/precision, hospital and department IDs.
2. Authoritative source records and the event moment at which Finance may recognize a receivable, payable, payment or expense.
3. Correction, cancellation, refund, reversal and duplicate-delivery semantics; retry/dead-letter owner and reconciliation procedure.
4. Mapping ownership and configuration; account codes remain policy-dependent and must not be embedded as defaults.
5. Audit/correlation IDs, access scope, privacy classification and retention.

Finance policy is separately pending for fiscal boundaries, COA taxonomy/mappings, opening balances, bank CSV semantics, tax and cash-flow classifications, and approval roles. The focused Finance database suite passed on isolated PostgreSQL, but producer-consumer replay, ownership, authorization and concurrency behavior remain unverified until owners approve contracts and focused integration tests are added.
## Receipt draft integration boundary — 2026-12-19

Receipt draft capture is manual local data only. It consumes no Billing or Payments event/API and creates no journal or ledger movement. Source owners must agree stable IDs, lifecycle, refunds/reversals, idempotency and ownership before source-integrated workflows are built. Payment and contra have no cross-module runtime evidence.

## Payment and Contra Voucher Draft Capture (2026-12-19)

- Payment draft capture is implemented at `/api/v1/finance/payment-vouchers/` and `/api/v1/finance/payment-vouchers/{voucher_id}/`; Contra draft capture is implemented at `/api/v1/finance/contra-vouchers/` and `/api/v1/finance/contra-vouchers/{voucher_id}/`. List/create and detail/PATCH use existing Finance workspace grants, hospital scope, paginated listing, audit history, and create idempotency. OpenAPI paths and schemas are present.
- Both resources are DRAFT-only. Payment records capture payee, date, positive INR Decimal(18,2), optional active same-hospital Procurement Supplier and Finance cost centre, and an existing payroll-compatible mode descriptor. Contra records capture date, positive INR Decimal(18,2), and either both unassigned bank references or two distinct active same-hospital registered bank accounts. The latter do not create a cash account taxonomy or imply an executed bank transfer.
- Finance migration `0012_payment_contra_voucher_drafts.py` adds the tables, check constraints, indexes, protected foreign keys, and PostgreSQL guards against status/currency/lifecycle changes, deletion, and invalid cross-hospital references. It depends on Finance `0011_receipt_voucher_drafts` and Procurement `0003_purchasereturnline_inventory_batch_id_and_more`. Migration drift check found no model changes missing from migrations. The migration was exercised only through pytest migrations against the disposable loopback PostgreSQL test database; no shared database was accessed.
- Backend: `python -m pytest apps/finance/tests.py -k 'payment_voucher or contra_voucher or receipt_voucher' --basetemp 'C:\Users\black\AppData\Local\Temp\nextcare-finance-voucher-combined-20261219' --tb=short -q` from `backend`, using `..\.venv\Scripts\python.exe` and `config.settings.test` with `DATABASE_URL` targeting `127.0.0.1:55441`: **38 passed, 55 deselected in 545.46s**. Separate Contra run: **13 passed, 80 deselected in 302.62s**.
- Frontend: the four focused Payment, Contra, Receipt, and accounting workspace suites passed **19/19**. Scoped ESLint and Prettier passed. OpenAPI YAML parsed (754 paths). Django system check and `makemigrations finance --check --dry-run` passed; scoped Ruff passed using the repository `.venv`; `git diff --check` passed.
- No workflow for submit, approval, journal generation/posting, GL integration, payment execution, bank transfer, attachments, cash accounts, or policy-derived mappings was added. Finance remains PARTIAL and is not accepted/release-ready. Voucher numbering, approval/role matrix, payment policy, account taxonomy/mappings, period assignment, evidence/retention requirements, and eligible contra/payment classifications remain POLICY_PENDING.
- No dependencies were installed, no Git write operation was run, and no application runtime was started for this work. Preserve all existing user and developer changes.


## Payroll hospital-scope contract continuation â€” 2026-12-19

The old Finance consumer rejected all payroll posting whenever the deployment had more than one active hospital. Removing only that count check would be unsafe because `PayrollRun` and the old `PayrollAccountingBatch` did not identify a hospital and payroll totals aggregated records across employees.

The local implementation now partitions approved employee payroll records by `employee.department.hospital_id`, creates one batch per hospital, validates grouped amounts against the approved run totals, and omits zero-value accounting lines. `PayrollAccountingBatch` carries a nullable hospital FK and is unique by run and hospital. Finance only posts a batch for its matching hospital; the Payroll batch list is tenant-filtered and returns `hospital_id`.

Migration `backend/apps/payroll/migrations/0002_payroll_accounting_batch_hospital.py` backfills only legacy batches whose employee records identify exactly one hospital. Ambiguous/empty historical batches remain unassigned and unpostable. Reverse migration is guarded while any batches exist to prevent losing hospital ownership or collapsing multiple batches. This migration is created but not applied. Runtime migration, trigger and integration tests await an approved isolated loopback PostgreSQL database. The shared hospital resolver still requires department-scoped grants when multiple hospitals are active.

## Phase 1 cross-module developer placeholders - handoff only

These are assignment and evidence placeholders, not API definitions, mocks, permission grants, or implementation authorization. Do not invent endpoint paths, event names, accounting mappings, or payload fields here. Complete the linked owner-review contract first, then replace each placeholder with the approved versioned contract and evidence.

| Handoff | Source owner | Finance owner | Placeholder to complete before implementation | Acceptance evidence required | Current disposition |
|---|---|---|---|---|---|
| Billing invoice recognition / AR | Billing developer | Finance developer | `[BIL OWNER]` `[FIN OWNER]` `[APPROVED CONTRACT ID/VERSION]` `[CANONICAL INVOICE AND SOURCE-CHARGE REFERENCES]` `[FINALIZE/CORRECT/CANCEL TRIGGERS]` | Finalized invoice links to source charges and hospital; corrections/cancellations are traceable; Finance receivable and reports reconcile; duplicate and replay cases are safe. | **BLOCKED - contract and accounting treatment pending** |
| Payments and refunds / receipts and allocation | Payments developer | Finance developer | `[PAY OWNER]` `[FIN OWNER]` `[APPROVED CONTRACT ID/VERSION]` `[PAYMENT/REFUND REFERENCES]` `[ALLOCATION, COMPLETION AND CORRECTION RULES]` | Partial/multiple payments reconcile to invoice balance; duplicate delivery creates no duplicate posting; refund points to original payment; corrections/reversals reconcile. | **BLOCKED - contract and accounting treatment pending** |
| Procurement supplier invoice / AP | Procurement developer | Finance developer | `[PRO OWNER]` `[FIN OWNER]` `[APPROVED CONTRACT ID/VERSION]` `[HANDOFF/GRN/INVOICE REFERENCES]` `[AMOUNT, CREDIT, TAX AND ACCOUNTING-DATE RULES]` | Approved PO/GRN/invoice chain is traceable; accepted returns/credits reconcile; wrong-hospital and duplicate cases fail safely; Finance acknowledgement proves the matching posted journal. | **BLOCKED - AP consumer and owner contract pending** |
| Payroll accounting batch | Payroll developer | Finance developer | `[PRL OWNER]` `[FIN OWNER]` `[APPROVED MAPPING/CONTRACT VERSION]` `[NULL/AMBIGUOUS HOSPITAL DISPOSITION]` | Approved run reconciles to batch totals and one balanced hospital-scoped journal; replay is idempotent; ambiguous/null hospital batches remain held. | **SOURCE IMPLEMENTATION EXISTS - migration/runtime/mapping verification pending** |
| Insurance settlement | Insurance developer | Finance developer | `[INS OWNER]` `[FIN OWNER]` `[CONTRACT VERSION OR APPROVED CHANGE]` `[CORRECTION/REVERSAL CASES]` | Canonical settlement and outbox references match; mapped components reconcile; replay, failure and correction cases are evidenced without fabricated payer outcomes. | **SOURCE CONTRACT/CONSUMER EXISTS - current runtime evidence pending** |
| Government scheme settlement | Government Schemes developer | Finance developer | `[GOV OWNER]` `[FIN OWNER]` `[CONTRACT VERSION OR APPROVED CHANGE]` `[CORRECTION/REVERSAL CASES]` | Canonical settlement and outbox references match; mapped components reconcile; replay, failure and correction cases are evidenced without fabricated scheme outcomes. | **SOURCE CONTRACT/CONSUMER EXISTS - current runtime evidence pending** |

### Shared completion fields for each handoff

```text
Source module / Finance module:
Named source owner / named Finance owner:
Approved contract ID and version:
Canonical source record and stable source reference:
Hospital and department identity rules:
Trigger point and authoritative source of truth:
Amount, currency, date and mapping decisions:
Idempotency, duplicate and retry behavior:
Correction, cancellation, refund or reversal behavior:
Failure / hold / reconciliation owner:
API or event schema reference:
Migration dependency and application evidence:
Positive, denied, invalid, duplicate, replay, correction and reconciliation test evidence:
Reviewer and acceptance date:
```

Until completed and approved by the named owners, these placeholders must not be treated as active interfaces. Existing source implementations for Payroll, Insurance and Government Schemes should be preserved and verified against their current versioned contracts; they are not replaced by this handoff.
