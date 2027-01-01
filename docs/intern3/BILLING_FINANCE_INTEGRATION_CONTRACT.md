# Billing → Finance Finalized Invoice Contract

## Status

Contract name: `billing.invoice.finalized.v1` (schema version 1). Billing emits a durable transactional source event. No Finance consumer is registered yet, so the event remains pending. This is not a GL posting, Finance acknowledgement, or hospital-approved accounting policy.

## Ownership

- **Billing owns:** invoice/charge records, line snapshots, source lineage, finalization and cancellation state.
- **Finance owns:** account mappings, debit/credit treatment, revenue/receivable/tax recognition, journal authorization, posting, financial reversal and period rules.
- **Integration layer owns:** durable delivery identity, version, correlation, idempotency, hospital scope, replay safety and status.

## Event envelope

Persisted in the existing `integration_outbox` table in the same database transaction that changes a draft invoice to final:

```json
{
  "schema_version": 1,
  "event_id": "deterministic UUID for hospital + invoice + version",
  "event_type": "billing.invoice.finalized.v1",
  "idempotency_key": "same stable event UUID",
  "correlation_id": "request correlation UUID or stable event UUID",
  "hospital_id": "UUID",
  "source_system": "FR-BIL",
  "source_record": {
    "invoice_id": "UUID",
    "invoice_number": "persisted number",
    "invoice_version": 1,
    "finalized_by_user_id": "UUID or null",
    "patient_id": "UUID",
    "encounter_id": "UUID or null",
    "admission_id": "UUID or null",
    "effective_date": "persisted invoice billing date"
  },
  "currency": "invoice currency",
  "totals": {
    "gross_amount": "Decimal string",
    "discount_amount": "Decimal string",
    "tax_amount": "Decimal string",
    "net_amount": "Decimal string"
  },
  "payer_references": ["payer categories only; not an accounting allocation"],
  "lines": [
    {
      "invoice_item_id": "UUID",
      "line_number": 1,
      "charge_id": "UUID or null",
      "source_module": "module code",
      "source_record_id": "UUID or null",
      "source_event_id": "UUID or null",
      "charge_key": "canonical source key or null",
      "service_code": "configured code",
      "description": "persisted description",
      "quantity": "Decimal string",
      "unit_price": "Decimal string",
      "gross_amount": "Decimal string",
      "discount_amount": "Decimal string",
      "tax_code": "configured code or empty source value",
      "tax_amount": "Decimal string",
      "net_amount": "Decimal string",
      "currency": "invoice currency",
      "payer_category": "source category or null"
    }
  ],
  "reversal_of_event_id": null
}
```

All money and quantity values are serialized as decimal strings. Event identity is deterministic for a finalized invoice version; finalization is non-repeatable and the existing invoice idempotency operation prevents duplicate source transition. The outbox row is written atomically with invoice finalization. If the deterministic event exists with a conflicting payload, Billing fails the transaction with `BILLING_FINANCE_EVENT_CONFLICT`.

## Delivery and acknowledgement semantics

- Outbox starts `pending`; Billing does not mark it `published`.
- The read-only endpoint `GET /api/v1/billing/invoices/<invoice_id>/finance-handoff/` is scoped to the active hospital and existing FR-BIL invoice VIEW permission.
- The endpoint reports source outbox status. It currently always returns `finance_acknowledged: false`, because the event schema has no durable Finance journal acknowledgement field.
- Even `published` records source event delivery/processing only; it is not proof of GL posting without a Finance journal reference and explicit acknowledgement contract.
- No manual replay is exposed yet because there is no Finance consumer to safely retry.
- Consumer-side validation, Finance inbox idempotency, posted journal reference, acknowledgement callback, reconciliation and reversal event are not yet implemented.

## Fail-closed Finance requirements

Before a consumer can post, it must validate hospital, event/schema, invoice version, source references, Decimal arithmetic, currency, allowed status and uniqueness; then resolve explicit, active, hospital-owned approved mappings and policy. Missing or ambiguous mapping, closed period or unapproved policy must return recoverable configuration failure without creating partial journal lines or false success. Finance must own the journal and its audit/reversal lifecycle. No symbolic account mapping, account code, payer allocation, recognition timing or debit/credit side is implied by this event.

## Verification state

Source-level outbox creation, read-only status API/UI and a backend regression assertion are present. Frontend focused tests passed 16/16 and the production build passed. Backend integration assertion, migration/database behavior, consumer/acknowledgement and Chrome workflow remain unverified because pytest/Docker PostgreSQL were unavailable. No shared database write occurred.

## Balance approval handoff

billing.balance.approved.v1 uses aggregate billing_balance_entry and deterministic UUID5 identity derived from the entry UUID. Approval commits the decision, balance and outbox together. The payload includes tenant, original invoice, entry, reference, kind, currency, decimal amount, optional receipt, before and after balances, reviewer, maker, approval time and optional reversal_of_event_id. Delivery status is separate from accounting recognition. No consumer or GL posting is enabled by this change. The invoice status endpoint separately reports scoped receivable and journal matches and flags approved balance movements for Finance review. No acknowledgement is inferred from amount matching.

## Current import semantics

This update supersedes the initial pending-only invoice contract. The existing authorized Finance AR import consumes billing.invoice.finalized.v1. The consumer finance.billing.receivable.v1 verifies persisted source identity, current lines and event payload, and stores a processed IntegrationInbox receipt with the event digest, hospital, invoice and receivable IDs in the import transaction. Failure rolls back draft creation. Retry uses the same import route and existing AR contract gates. Acknowledgement identifies AR intake only. Journal posting and reversals have separate status.

A cancellation before delivery retires the original event with CANCELLED_BEFORE_DELIVERY and emits billing.invoice.cancelled.v1 with original_delivered false. This event cannot authorize a reversal journal. Balance events may include a tax_allocation snapshot. Downstream consumption of cancellation and balance events remains pending.

## Billing changes intake

Finance → Receivables → Review Billing corrections lists unprocessed balance and cancellation events through GET ar/invoices/?changes=1. POST ar/billing-changes/ uses existing receivable view and approval permissions. The reviewer supplies an event UUID, payload digest, decision and reason. Finance verifies the hospital, original record, amount and reversal lineage before accepting. Original entries must be received before reversals. Rejection stays in the queue for retry. The existing IntegrationInbox consumer finance.billing.changes.v1 preserves one receipt per event, and the audit log records decisions. This supersedes the prior pending-consumer note for these changes. Receipt does not alter the receivable, tax register or GL. No hospital approval or live execution is asserted.
