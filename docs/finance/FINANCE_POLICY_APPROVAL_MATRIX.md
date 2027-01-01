# Finance policy approval matrix

**All owner-dependent values below are pending.** This matrix records configuration fields and technical readiness; it is not a policy approval.

| Policy | Existing code support | Required owner input | Required approver(s) | Current state |
|---|---|---|---|---|
| FIN-022 accounting rules | Journal validation, maker-checker, posting, adjustment, period controls, and policy registers exist in source. | Canonical SRS revision; accounting basis; approved lifecycle and control rules; effective date. | Finance owner/controller; IAM/release owners for access and deployment portions. | Blocked; no explicit approval found. |
| Tax configuration | No approved Finance tax configuration/report contract is established. UI explicitly says tax jurisdiction, rates, basis, and account mappings need approval. | Jurisdiction; category; rate; applicability; calculation/rounding basis; exemptions; effective date; debit/credit treatment; filing responsibility; reference document. | Finance owner and Legal/tax owner. | Blocked; no values supplied or activated. |
| Cash-flow classifications | A cash-flow movement/report endpoint exists, but opening/closing cash and approved account classifications are not established. | Per-account/movement classification; transfer treatment; opening/closing cash basis; treatment of unclassified items; effective date. | Finance owner/controller. | Partially implemented; classifications pending. |
| Chart of accounts and mappings | Account hierarchy, mapping records, journal posting services, and source references exist. | Approved account IDs/codes and exact debit/credit components for every source event; correction, reversal, idempotency, and reconciliation rules. | Finance owner plus Billing, Payments, Procurement, Payroll, Insurance/Government owners for their sources. | Mapping records may exist in code; hospital-approved values not verified. |
| Approval limits | Expense authority and maker-checker code exists; values and active grants are not verified against Neon. | Limits by currency, stage, expense/source, delegation, aggregation, and effective date. | Finance owner/controller and IAM owner. | Pending; no limit invented or granted. |
| Role permissions | Permission catalog and scoped backend checks exist. The handoff reports `finance.test` is view-only; live grant state was not rechecked. | Named roles/users, view/create/edit/submit/approve/post/reverse grants, scope, dual-control and separation-of-duties rules. | Finance owner and IAM owner. | Pending live verification and approval; no write permission changed. |

## Role/action readiness worksheet

`Configured` below means permission mechanisms exist in source. It does not assert that a live role grant exists.

| Role/account | View | Create | Edit | Submit | Approve | Post | Reverse |
|---|---|---|---|---|---|---|---|
| `finance.test` (reported current test account) | Reported allowed; not reverified against Neon | Pending | Pending | Pending | Pending | Pending | Pending |
| Finance preparer role(s) | Permission catalog exists; live grant pending | Pending approval | Pending approval | Pending approval | Must be separated from own submission unless owner explicitly approves | Pending approval | Pending approval |
| Finance approver role(s) | Permission catalog exists; live grant pending | Pending | Pending | Pending | Pending named authority and limits | Pending | Pending |
| Finance poster/controller role(s) | Permission catalog exists; live grant pending | Pending | Pending | Pending | Pending | Pending named authority and limits | Pending |
| IAM administrator | Existing IAM controls only; Finance grant evidence not reviewed | No implicit Finance action | No implicit Finance action | No implicit Finance action | No implicit Finance action | No implicit Finance action | No implicit Finance action |

## Integration mapping worksheet

| Source | Event/source identity | Debit account | Credit account | Current code state | Approval needed |
|---|---|---|---|---|---|
| Billing | Finalized invoice/adjustment stable ID | Pending | Pending | No approved Billing-to-Finance posting contract identified. | Billing + Finance + IAM owners. |
| Payments | Completed collection/refund stable ID and allocation | Pending | Pending | No approved payment/refund posting contract identified. | Payments + Finance + IAM owners. |
| Procurement | AP handoff and supplier invoice ID | Pending | Pending | Finance AP handoff consumer exists in source; mapping/configuration and runtime verification are pending. | Procurement + Finance + IAM owners. |
| Payroll | Payroll batch reference and run ID | Pending | Pending | Finance posting consumer exists in source; approved component mappings and runtime reconciliation are pending. | Payroll/HR + Finance + IAM owners. |
| Insurance/Government | Settlement/outbox source ID | Pending | Pending | Source consumer/mapping paths exist; approved mapping and runtime replay/isolation tests are pending. | Insurance/Government + Finance + IAM owners. |
| Petty cash | Fund, movement, approval, and reconciliation IDs | Pending | Pending | Movement/journal lifecycle exists; approved fund mapping and live permissions/configuration are unverified. | Finance owner + IAM owner. |

Do not activate any mapping or assign permissions from this worksheet alone.
