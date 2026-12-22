# FIN Petty-Cash Workflow — Proposed Specification

**Status: Proposal only.** No petty-cash account, balance, custodian, record or endpoint was created. A general cash account or a voucher does not prove that a petty-cash fund exists.

## Current source and reusable boundary

Finance has generic hospital-scoped `FinanceAccount` and `FinanceVoucher` records. A voucher requires explicit accounts and can be posted through `post_finance_voucher`; journals use the standard balanced, open-period and audited posting/reversal services. No petty-cash float, custodian, issue ledger, cash count, reconciliation endpoint or UI exists. Account classification does not identify a petty-cash float. Finance must not assume an account or opening float.

## Proposed workflow

1. Finance configures an approved, hospital-owned petty-cash fund linked to an approved postable cash account, assigned custodian and permitted status. Keep configuration distinct from account master and require approved custodian assignment/reassignment.
2. Fund establishment and cash issue are separate events with amount, source account, date, authorizer, recipient/custodian and unique source reference. Record them as approved transactions and post through the normal journal/voucher service only after mappings and treatment are approved.
3. Custodian records each expenditure with category, payee, date, amount, purpose and secure evidence-service reference. It is not considered approved, paid or posted merely because it was recorded.
4. Independent reviewer approves/rejects each claim; maker cannot approve own claim. Rejection and resubmission preserve earlier versions and audit.
5. Replenishment is a separately approved disbursement based on approved expenses and a documented target float; it must not create a second expense. Link replenishment to the fund, approved expense batch and source voucher/payment.
6. Reconciliation records physical cash count, approved float, recorded issues/expenses/replenishments, expected cash, counted cash, variance and reviewer. Variance is not forced to zero; disposition requires a separately approved adjustment and audit.
7. Posted journal history stays immutable. Corrections use linked reversal/adjustment; duplicate issue, expense, reimbursement and replenishment requests are idempotently rejected/deduplicated.

## State separation and proposed permissions

Keep fund status, expense approval, cash disbursement, journal posting and reconciliation review as separate state machines. Candidate hospital-scoped capabilities are petty-cash fund `view/configure`, expense `create/submit/approve/reject`, issue/replenishment `create/approve/pay`, reconciliation `submit/review/approve`, and audit-history `view`. These are conceptual capabilities, not existing permission codes or role grants. IAM owner must approve distinct least-privilege resources, action names and role bindings; separate preparer, custodian, reviewer and approver where Finance policy requires.

All state changes require actor, timestamp, reason/reference and immutable audit snapshots. Writes and journal/voucher post must be atomic. The workflow may reuse `FinanceVoucher` and journal services only after Finance decides which fund transaction debits/credits which accounts; no account mapping or expense treatment is inferred here.

## Decisions and tests needed

Finance must define fund ownership and number per hospital, account classification, custodian eligibility/liability, allowed categories, evidence and retention, advance vs reimbursement, issue/replenishment limits, minimum balance/target float, cash count frequency, variance threshold/disposition, approval roles, closure, currency and period treatment. No limits or thresholds are proposed.

Acceptance tests should cover fund/custodian hospital scope; maker-checker; duplicate issue and replenishment; expense approval and evidence authorization; expected-vs-counted reconciliation including nonzero variance; no synthetic balancing; mapped balanced postings; audit rollback; closed period; reversal history; and report tie-out. No petty-cash test currently exists; execution needs isolated PostgreSQL.
