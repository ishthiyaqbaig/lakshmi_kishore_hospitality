# FIN Bank-Reconciliation Specification — Proposed

**Status: Proposal only.** No bank account was configured, no statement imported, and no bank was contacted.

## Current source

Finance has generic `FinanceAccount` and receipt/payment/contra `FinanceVoucher`, plus General Ledger and Trial Balance. `FinanceAccount` has no approved bank-account classification or bank identity fields. There is no statement/header/line model, import API, matching workflow, reconciliation approval or bank reconciliation UI. Dashboard explicitly reports cash/bank balances unavailable without approved classification. Do not treat a general asset account as a bank account.

## Proposed workflow and data boundary

1. **Approved bank master:** Finance registers a hospital-specific bank ledger account and non-secret account metadata/reference. Store no online-banking password, token, full account number or provider credential in Finance. Mask identifiers. Bank/provider ownership and secure secret management remain external.
2. **Statement intake:** initially support only an owner-approved file/API format or controlled manual input. Preserve original source-file reference/hash, statement identity, account, period, currency, opening/closing balances, import actor/time and parser version. Secure file storage must supply an opaque protected reference; no local/public file storage.
3. **Statement lines:** stable line identity or deterministic content hash; external reference; transaction/effective date; debit/credit amount; currency; bank narrative; running balance if supplied; and duplicate-detection outcome. Do not infer values or change source statement content.
4. **Matching:** candidate match against posted Finance voucher/journal bank-account lines by approved exact fields and tolerance. A match is reviewable and many-to-one/one-to-many only if Finance explicitly defines grouping. Persist match actor, timestamp, criteria and source references. Do not silently create or edit ledger entries from a statement.
5. **Duplicates/unmatched:** duplicate statement/file/line is quarantined and idempotent by approved statement identity and line key; conflicting duplicate content is rejected for review. Unmatched debit/credit stays visible with reason and ownership. Unknown credits are not revenue; unmatched withdrawals are not expenses.
6. **Bank charges/adjustments:** represent as proposed adjustments requiring an approved category, mapping, journal date/period and independent approval. Post through existing balanced journal service, never by changing an imported bank line or posted journal. Missing mapping or closed period fails closed.
7. **Review and approval:** preparer imports/matches; independent reviewer confirms statement balance and unmatched-item disposition; approver finalizes a reconciliation snapshot. Reopen/correction policy must be approved. Store opening balance + statement movement = closing balance and tie ledger matched/unmatched amounts to the same bank account and cutoff.
8. **Audit/history:** retain immutable statement source metadata, line identity, match/reject/unmatch/adjustment/approval actions, actor/time/reason, correlation, journal/voucher IDs and reconciliation versions. Reversal or amendment creates linked history; no destructive replacement.

## Decisions required before implementation

Finance/Treasury must approve eligible bank account master and masked identifiers; source formats and secure storage; file/API ownership; duplicate key and conflict rules; matching fields/date window/tolerance; grouping; FX/currency; pending/cleared treatment; charges/interest/unknown receipts; cut-off and opening/closing balance; adjustment mapping; review/approval roles; period reopening and retention. Bank/provider owner must approve any external connectivity and credentials must remain in an approved secret system. No credentials or bank formats are invented here.

Candidate permission families (not existing codes): account `view/configure`; statement `import/view`; match `create/update`; adjustment `submit/approve`; reconciliation `submit/review/approve/reopen`; audit `view`. IAM owner approves role bindings and separation of duties. Secure document/storage owner approves encrypted, access-controlled, scanned and retained source statements.

## Reuse and acceptance tests

Reuse the Finance journal posting, mapped account, period, transaction and audit services for approved adjustments only. Existing generic vouchers can be match candidates but are not statement lines. Tests must cover statement isolation, duplicate file/line exact replay and changed-payload conflict, matching uniqueness, unmatched debit/credit, duplicate prevention, bank balance arithmetic, ledger tie-out, approval separation, idempotent adjustment and reversal audit, invalid/cross-hospital bank account, and no mutation of posted history. No bank reconciliation tests or implementation currently exist; persisted acceptance needs an authorized isolated PostgreSQL database and synthetic statements.
