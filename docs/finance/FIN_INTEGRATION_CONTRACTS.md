# FR-FIN integration contracts

| Source | Contract evidence | FIN behavior | Status / dependency |
|---|---|---|---|
| Payroll | `apps.payroll.models.PayrollAccountingBatch`, `apps/finance/services.py:post_payroll_accounting_batch` | Consumes ready batch, validates totals/date, translates approved mapping keys, posts one source-referenced journal and marks batch posted. | Implemented foundation; mappings and a single resolvable active hospital are required. |
| Insurance | `ins.claim.settled.v1`, persisted `InsuranceSettlement` and outbox | Validates event/source record identity, posts configured amount components, updates source status, marks event processed; missing configuration stays retryable. | Implemented foundation; mappings and open period required. |
| Government schemes | `gov.claim.settled.v1`, persisted `GovSchemeSettlement` and outbox | Same persisted-source/mapping/retry pattern as Insurance. | Implemented foundation; mappings and open period required. |
| Procurement | `AccountsPayableHandoff`, `procurement.ap_invoice_ready.v1`, `get_ap_pending_handoffs_contract`, `acknowledge_ap_posting_contract` | Producer provides verified PO/receipt/invoice handoff and INR gross/return/net figures. No FIN consumer is active in this implementation. | Deferred by source contract; explicit `SystemConfiguration` approval plus Finance mapping and tested acknowledgment lifecycle are required. |
| Billing | No approved FR-FIN accounting event/mapping contract found in inspected files. | No invoice or receivable posting. | External source-owner contract required. |
| Payments/refunds | No approved FR-FIN accounting event/mapping contract found in inspected files. | No collection/refund posting. | External source-owner contract required. |

Finance must not invent account treatment, taxes or event schemas. A missing required mapping or open period must leave an integration retryable and must never silently drop the source event.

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
