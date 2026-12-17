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
