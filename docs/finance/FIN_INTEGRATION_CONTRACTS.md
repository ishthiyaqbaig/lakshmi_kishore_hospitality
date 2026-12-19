# FR-FIN Integration Contract Inventory

**Date:** 2026-12-18
**Scope:** Static inspection of existing Finance integration producers/consumers. No upstream code changed.
**Status:** Existing PRL/INS/GOV contracts documented from code; proposed BIL/PAY/PRO contracts remain **OWNER_APPROVAL_PENDING**.

## Existing source contracts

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
