# FIN Phase 3 AR/AP workflows

## Scope and integration boundary

Finance owns the debtor accounts, receivable invoices, payable invoices, approval state and voucher allocations described here. Procurement remains the supplier master owner. Billing does not expose an approved FIN AR handoff, and Procurement's AP handoff is deferred; the current workflow therefore accepts manual or synthetic Finance records only. Source references are retained as text and do not create cross-module ownership.

## AR

Create a hospital-scoped debtor in `POST /finance/subledger/ar/accounts/` (code and name required), then create a draft invoice in `POST /finance/subledger/ar/invoices/`. Approve with `ar/approve`, configure the explicit `FR-FIN/ar_invoice` mapping, and post with `ar/post`. Posting creates a balanced posted journal in the open period covering invoice date. Allocate a posted receipt voucher using `ar/allocate`; repeated allocations are capped at the invoice outstanding and voucher unallocated balances. One receipt can span multiple invoices for one debtor. `allocations/reverse` requires an audit reason and restores invoice balance without altering the posted receipt journal.

## AP and supplier invoices

Choose an active Procurement supplier belonging to the hospital (or an existing global supplier). Register a payable invoice in `ap/invoices`; this creates a submitted supplier invoice. A user with journal approval permission can approve or reject (reason required), configure the explicit `FR-FIN/ap_invoice` mapping, and post the approved invoice into a balanced journal. Allocate a posted payment voucher with `ap/allocate`; one payment can cover multiple invoices for one supplier. Reversing an allocation preserves the original voucher and journal.

## Reports and limitations

`GET /finance/subledger/reports/?side=receivable|payable&as_of_date=YYYY-MM-DD` calculates current outstanding invoice balances and due-date buckets (`not_due`, `1_30`, `31_60`, `61_90`, `over_90`). The Finance workspace exposes invoice lists, invoice actions, voucher-ID allocation and this ageing summary. This report is an invoice-balance listing; it is not a control-account reconciliation or a customer/supplier statement. Invoice lines, PO/GRN matching, tax, documents, aging bucket configuration, cancel workflow, allocation history UI and statement endpoints remain unimplemented.
