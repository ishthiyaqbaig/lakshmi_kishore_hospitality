# FR-FIN policy approval register

No production accounting choices are embedded as defaults. The following approvals/configuration remain necessary:

| Policy | Why needed | Current safe behavior |
|---|---|---|
| Production chart, account subtypes, current/noncurrent/control and cash/bank classifications | Required to classify statement, control and cash accounts. | Operators configure basic account types only; specialized statements disclose gaps. |
| Opening balances, financial year/cadence and accounting basis | Needed for complete comparative and opening/closing reporting. | No opening balances or fiscal year generated automatically. |
| Billing, collection, refund, procurement AP and payroll mappings | Determines debit/credit treatment by source component. | No source posting without explicit mappings; Procurement consumer is additionally contract-gated. |
| AR/AP posting accounts and control-account reconciliation | Determines the approved receivable/revenue and expense-or-asset/payable treatment. | Phase 3 invoice posting requires explicit `FR-FIN/ar_invoice` and `FR-FIN/ap_invoice` mappings with validated account types; no defaults or automatic control account are selected. |
| Billing AR handoff and Procurement AP consumer contract | Authorizes source record, idempotency, acknowledgment and ownership boundaries. | Manual Finance invoices only. No Billing or Procurement business logic is changed, and no deferred Procurement handoff is consumed. |
| Tax treatment, supplier invoice PO/GRN matching and attachments | Requires approved tax configuration, Procurement source contract, and document retention policy. | Finance captures manual invoice lines and validates their total; no tax is calculated, no Procurement matching is claimed, and no document upload is available. |
| Supplier invoice approval reason and maker-checker separation | Defines acceptable approval evidence and separation of submitter/approver duties. | Approval/rejection reasons are audited; identity separation is not enforced by the current Finance permissions. |
| Voucher numbering, maker-checker, limits and payment modes | Defines approval and payment control. | User approved retained audit history, independent Finance approval, separate posting, and separate Payments execution. No monetary limit was supplied. Voucher-specific approval/posting implementation and IAM grants remain incomplete. |
| Journal reversal and closed-period adjustments | Controls corrections to posted history. | User approved immutable posted journals and linked, independently approved corrections posted into an open period. Closed periods are not reopened. Adjustment workflow and IAM grants remain incomplete. |
| Tax categories/rates/statutory treatment | Depends on authorized tax advice and jurisdiction. | No tax report/posting configuration. |
| Bank reconciliation tolerance and approved bank connectivity/import format | Defines matching and reconciliation acceptance. | No bank connection or auto-generated journal. |
| Period close checklist, reopen policy and authorization | Defines legal/operational close control. | User approved blocking close on unresolved journals and prohibiting application reopen. `period_close:approve` is the source permission. IAM role bindings and approved-environment verification remain incomplete. |

Demo data remains synthetic and clearly labeled. Demo mappings do not constitute production policy.
