# Phase 1 Finance Policy Decisions

**Approval recorded:** 2026-12-22, at the user's explicit instruction to approve all policies and proceed.

This records the Phase 1 control decisions authorized for source implementation. It does not create staff identities, hospital role grants, account mappings, periods, opening balances, or external provider credentials.

| Area | Approved control decision | Runtime approver or dependency |
|---|---|---|
| Expense | Department review followed by independent Finance approval. The creator cannot approve. Approval does not initiate payment. Approved expenses may be explicitly sent to the payout workflow. | A department-scoped approver and an independent Finance approver, configured through Finance authority records. IAM must grant the corresponding permissions. |
| Petty cash | Custodian prepares cash requests and settlements. Department review and independent Finance approval are required before any ledger-affecting cash movement. Cash counts require a person independent of the custodian. | Custodian, department reviewer, Finance reviewer, and independent counter. IAM grants and actual people remain environment configuration. |
| Receipt, payment, and contra vouchers | Drafts may be created and updated. Submitted records require an independent Finance approver. Posting is a separate Finance permission and creates a balanced journal. Payment execution is a separate Payments action. | Voucher preparer, Finance approver, and Finance poster must be separately permissioned. Payments owns actual transfer execution. |
| Record removal | Posted, submitted, approved, and historical finance records are retained. Draft corrections use audited updates. Cancellation or reversal must preserve the original record and reason. | Cancellation and reversal actions require their dedicated permissions and audit events. |
| Period closing | Period close is a Finance approval action. Unresolved journals block close. Closed periods cannot be reopened through the application. | `period_close:approve`, granted by IAM to the hospital's approved Finance role. |
| Financial adjustments | Posted journals remain unchanged. A correction references the original and is represented by an independently approved, balanced adjustment or reversal in an open period. Closed-period history is corrected through the current open period. | Separate adjustment preparer, approver, and poster permissions. No numerical approval limit was supplied, so limits remain configurable and unset until Finance enters them. |
| Monetary and account values | Amounts must be positive and balanced where journals are created. No account, period, opening balance, or approval limit is inferred from this approval. | Finance must configure hospital-specific values before posting or operational use. |

## Implementation boundary

This approval resolves the control pattern for source implementation. It does not constitute a production role grant or permission to mutate shared Neon. Cross-module identities, payout provider execution, approved accounting mappings, fiscal calendar values, and environment-specific staff assignments remain placeholders until the owning system supplies them.
