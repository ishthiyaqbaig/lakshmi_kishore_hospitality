# FR-FIN accounting workflows

## Journal entry

1. Authorized staff creates a draft in an open hospital period with at least two lines.
2. Each line uses an active, postable account belonging to that hospital and has exactly one positive debit or credit.
3. The preparer submits; a different authorized reviewer approves or rejects; an authorized poster posts. The service locks the entry and period, confirms the date is inside the open period, verifies equal positive totals, records posted totals and audit events atomically.
4. Posted entries and lines are immutable. An authorized approver can create one linked reversing journal with a reason and explicit open period/date; reversing entries cannot themselves be reversed and a second reversal is rejected.

## Period

Create a non-overlapping date interval. Closing is permitted only after unresolved journal work is resolved. Closed periods reject posting. Reopening requires configuration permission, a reason, and an open parent fiscal year; the action is audited. Period close/reopen still has no separate close checklist or retained reason column beyond audit history.

## Ledger and statements

GL and TB use posted journal lines only. GL date/period filtering computes signed opening movement from earlier posted lines. Opening balances can be submitted as one balanced journal in an open period; the preparer must include an explicit equity/retained-earnings account, and the journal follows normal maker-checker. P&L groups revenue and expense account types; the Balance Sheet groups asset, liability and equity types. No retained-earnings close or year-end roll-forward is inferred. Reports are still not accepted as reconciled to source modules until the listed contracts and live database checks pass.

## Source integrations

Payroll batches and INS/GOV settlement events use explicit hospital mappings, stable source references, transaction boundaries and replay handling. Billing/Payments still lack durable finance-specific source events and approved posting contracts. Verified Procurement AP handoffs can be imported as Finance payable drafts, preserving gross, return-credit and net amounts and using supplier terms for due date. Finance posting calls Procurement's acknowledgment inside the same transaction; absent approved `procurement.approved_finance_contract` configuration causes the posting transaction to fail closed.

### Receipt, payment and contra voucher

Create a draft with date, amount and counterparty details. Before submit, select explicit same-hospital accounts; contra entries use two active bank accounts linked to distinct asset accounts. Submit, approve/reject and post use the journal maker-checker lifecycle and source-reference the voucher. The journal number is deterministic from voucher type and ID. Posting is accounting recognition; it does not execute an external payment or bank transfer, allocate Billing invoices, settle source-owned Payments, issue PDFs, or use configurable limits/approval stages.

Approved expenses can submit an explicit expense debit and cash/bank credit through journal maker-checker. Paid status is derived only from a posted payment journal. This does not execute an external payout.

Petty cash now has hospital-scoped movement drafts, submit/approve/reject/post, explicit account validation, no-negative-balance checks, append-only posted history and immutable physical count snapshots with independent review. Funding, expense, replenishment and return movements post balanced journals. Operating approvals and account mappings still depend on configured IAM grants and hospital data.

Bank statement import, duplicate detection, matching and reasoned reconciliation workflows already exist. Cost-centre attribution is supported on journal lines, but policy-driven allocations are not inferred. Cash flow remains a partial bank movement report; cash and petty-cash coverage, approved flow classifications, opening-cash treatment and statement reconciliation are incomplete. Tax reporting and tax treatment remain blocked on jurisdiction/account policy.
