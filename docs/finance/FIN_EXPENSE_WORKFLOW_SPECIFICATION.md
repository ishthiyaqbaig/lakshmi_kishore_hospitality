# FIN Expense Workflow — Proposed Specification

**Status: Proposal only.** No expense workflow, model, endpoint or posting rule was added.

## Existing source to reuse

Finance has `FinanceAccount`, `FinancePostingMapping`, `FinancialPeriod`, `JournalEntry`, `JournalLine`, and `FinanceVoucher`. Journal creation, update, post and reversal are implemented through Finance services (`backend/apps/finance/services.py`); posting enforces balancing, mapped active accounts/open periods, transaction boundaries and audit. Voucher services create/post balanced cash/bank-side vouchers. `backend/apps/finance/urls.py` has no expense route. Finance has no Expense/ExpenseCategory model or history/report UI. The current Finance workspace displays an inactive “Expenses API unavailable” notice. Secure Finance document upload is not implemented; do not add raw local uploads.

## Proposed lifecycle (each stage is independent)

1. **Recording:** a permitted preparer creates a draft with hospital, category, payee/vendor reference, invoice/receipt date, description, currency and amount components only as approved by Finance; add optional cost-centre reference only after cost-centre approval. Draft may be edited with audit; it is not a payment or a journal.
2. **Submission:** preparer submits draft; required data and secure document reference are checked. Store the document service's opaque reference and metadata only; the document service must define access, scan, retention and deletion controls. Do not accept a local path or public URL as secure evidence.
3. **Approval/rejection:** independent authorized reviewer approves or rejects with reason and actor/time. Creator self-approval is denied. Rejected record may be revised/resubmitted only under the approved transition policy; retain full history.
4. **Payment:** separate payment status and payment event; approved but unpaid expenses remain payable. A payment record references an approved expense and one uniquely identified payment. Only after the account treatment is approved may payment use a Finance voucher or an approved payment-source contract. Partial/multiple payments and failed/reversed payments need a Finance decision.
5. **Journal posting:** a distinct action posts through the existing journal creation/posting service and approved `FinancePostingMapping`. The journal records source system/reference and the expense reference; missing mapping/open period fails closed. Journal totals must balance, posting is atomic with audit, replay is idempotent, and posted history is immutable. Payment posting must not duplicate the expense debit; Finance must choose accrual vs cash-basis and mapping workflow before implementation.
6. **Reversal:** preserve original expense, payment and journal history. Correct an unposted draft by audited draft revision. Correct posted journal only with approved linked reversal/adjustment in an open period and approved payment reversal/refund handling. No direct edits or deletion.
7. **History/reporting:** list/detail and status/history include submit, review, reject, approve, payment and journal references with hospital scope. Reports derive from persisted records and posted ledger, distinguish approved/unpaid from posted expenses, and never treat mock totals as persisted balances.

Suggested state dimensions (pending approval): expense `draft → submitted → approved | rejected`; payment `unpaid → partially_paid | paid` with separate reversal/failure states; journal `unposted → posted`, corrected only through linked reversal. Do not collapse approval, disbursement and GL posting into one status.

## Reusable service boundary

- Reuse `create_journal_entry`, `post_journal_entry`, and `reverse_journal_entry` after Finance approves the posting/refund policy and account mappings.
- Reuse `FinancePostingMapping` only for explicitly approved expense components; do not add default expense accounts.
- Reuse `create_finance_voucher` / `post_finance_voucher` for a payment leg only when voucher semantics, payee reference and idempotency are sufficient and the mapped debit/credit treatment is approved.
- Reuse Finance audit helpers and transaction pattern; do not write directly to Billing, Payments, Procurement or Payroll tables.

## Decisions required before build

Finance must specify categories, eligible source evidence, currency/rounding, tax treatment, accrual/cash basis, payment timing, partial payment, approval roles and separation-of-duties, period dating, account mapping components, corrections/cancellations, and report definitions. No expense limits or approval thresholds are proposed. IAM must approve hospital-scoped view/create/update/submit/approve/reject/pay/post/reverse permissions and role bindings. Document service owner must approve secure evidence reference/scan/retention. Cost-centre attribution is conditional on the separate approval request.

## Acceptance test outline

Test draft validation and edit audit; submission requirements; self-approval denial; reviewer separation; reject/resubmit history; missing mapping and closed period fail-closed; balanced posting and audit rollback; payment independent from approval/expense posting; duplicate payment/post request; partial payment and reversal policy; hospital isolation; secure document authorization; immutable posted journal; and expense report totals tied to GL. Tests require isolated PostgreSQL; UI tests alone are not persistence evidence.
