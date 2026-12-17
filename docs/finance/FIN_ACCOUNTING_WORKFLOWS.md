# FR-FIN accounting workflows

## Journal entry

1. Authorized staff creates a draft in an open hospital period with at least two lines.
2. Each line uses an active, postable account belonging to that hospital and has exactly one positive debit or credit.
3. A permitted approver posts. The service locks the entry and period, confirms the date is inside the open period, verifies equal positive totals, records the posted totals and audit event atomically.
4. Posted entries and lines are immutable. An authorized approver can create one linked reversing journal with a reason and explicit open period/date; reversing entries cannot themselves be reversed and a second reversal is rejected.

## Period

Create a non-overlapping date interval. Closing is permitted only after draft journals are resolved. Closed periods reject posting. There is no reopening endpoint, checklist or adjustment approval workflow.

## Ledger and statements

GL and TB use posted journal lines only. GL date/period filtering computes the signed opening amount from earlier posted lines and includes it in running balances; page metadata is returned by the shared paginator. P&L groups revenue and expense account types. Balance sheet groups asset, liability and equity types at the requested date. Missing classifications are returned as limitations; retained earnings are not inferred.

## Source integrations

Payroll batches and INS/GOV settlement events use explicit hospital mappings, stable source references, transaction boundaries and replay handling. Billing/Payments do not have an approved journal event contract. Procurement's AP handoff remains pending until an approved FR-FIN consumer contract is configured and implemented.

### Receipt, payment and contra voucher

Create a draft with an explicit voucher number, date, open period, amount and distinct same-hospital accounts. Receipt and payment drafts require payer/payee and payment mode. Contra entries are limited to two asset-type accounts. Posting requires the existing journal approver permission; Finance creates and posts a balanced source-referenced journal and links it to the voucher atomically. This manual voucher path does not allocate Billing invoices, settle source-owned Payments, issue PDFs, or use configurable limits/approval stages.

Expenses, petty cash, bank reconciliation and cost-centre allocation workflows remain unimplemented.
