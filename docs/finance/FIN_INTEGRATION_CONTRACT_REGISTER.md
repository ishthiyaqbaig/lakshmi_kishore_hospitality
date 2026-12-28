# FR-FIN Integration Contract Register

**Status date:** 2026-12-17. This register records source evidence and open contract fields. “Proposed” acceptance content is not an approved contract. Finance must not directly write another module's tables or invent accounting mappings.

## Billing → Finance

| Field | Current evidence / decision needed |
|---|---|
| Producer / consumer | Billing owns invoice and charge lifecycle; Finance would consume financial posting. No active Finance consumer found. |
| Owning developer | Billing owner and FIN owner; individual names/assignment not supplied. |
| Contract version | None approved. `billing.charge_requested.v1` exists for Billing→Payments processing; it is not an approved Billing→Finance accounting contract. |
| Source identifier | Billing invoice UUID and item/charge identity need owner agreement. |
| Event/API | No FIN posting endpoint/consumer contract. Do not reuse charge-request event for GL posting without approval. |
| Idempotency | Not defined for FIN; propose hospital + source invoice + immutable posting component/version only after ownership approval. |
| Event time / timezone | Source occurrence timestamp and timezone contract not defined; hospital timezone must be explicit. |
| Amount / currency | Billing invoice/line gross, discounts, tax and payer portions require approved amount semantics; currency contract not approved. Do not infer from UI totals. |
| Account mapping | No FR-FIN Billing mappings approved. |
| Allowed source states | Finalized/posted/cancelled/credited states and correction lifecycle not specified for FIN. |
| Retry / duplicates | No FIN consumer or retry status. Contract must define replay, conflict detection and exactly-once effect through inbox/source identity. |
| Failure handling | Not defined. Required mapping/period failure should remain retryable and visible; no silent drop. |
| Audit / correlation | Source event ID, correlation ID, actor, invoice ID and Finance journal reference should be retained; exact schema pending. |
| Permissions | Billing owns source operations; Finance permissions must not grant write access to Billing. No FIN consumer permission contract. |
| Acceptance tests | Pending: final invoice creates expected balanced mapped journal once; replay no duplicate; correction/refund/credit/reversal; missing mapping/closed period retry; audit and hospital isolation. |
| Missing approval | Billing, Finance, IAM/API owners. |

## Payments / Refunds → Finance

| Field | Current evidence / decision needed |
|---|---|
| Producer / consumer | Payments owns collection/refund workflow. Finance may consume settlement events; no approved FIN accounting consumer found. |
| Owning developer | Payments owner and FIN owner; individual names/assignment not supplied. |
| Contract version | None approved for Finance. Existing Billing↔Payments refund lifecycle does not establish Finance posting. |
| Source identifier | Payment UUID, receipt/reference and refund UUID are available in Payments domain; which one constitutes accounting source identity is unapproved. |
| Event/API | No approved `PAY→FIN` event/API. |
| Idempotency | Undefined for FIN. Candidate: source payment/refund immutable ID plus component and version; refund must reverse/adjust prior source idempotently. |
| Event time / timezone | Paid/refund-completed timestamps exist in Payments records; accounting date, occurred-at semantics and timezone require agreement. |
| Amount / currency | Payment/refund amount and currency fields exist in source domain; allocation among cash/card/UPI, settlement net/gross and FX/account treatment are not approved for Finance. |
| Account mapping | No PAY→FIN mapping contract approved. |
| Allowed source states | Only completed/settled payments and completed refunds may be considered, subject to Payments/Finance approval; exact enum/state gate is not approved here. |
| Retry / duplicates | No Finance consumer. Must define outbox/inbox, replay, conflict and refund-before-payment ordering. |
| Failure handling | No Finance retry path. Proposed missing mapping/closed-period condition remains retryable and observable. |
| Audit / correlation | Need payment/refund ID, event ID, correlation ID, actor/terminal identity where approved, and Finance journal/voucher reference. |
| Permissions | Payments owns capture/refund actions; separate Finance posting/approval grants; no cross-table direct writes. |
| Acceptance tests | Pending: paid amount posts once; duplicate replay; failed/pending excluded; completed refund posts approved reversal; partial/multiple settlement, mapping/period failure, audit and hospital scope. |
| Missing approval | Payments, Finance, IAM/API and Finance controller. |

## Procurement / Goods Receipt → Accounts Payable

| Field | Current evidence / decision needed |
|---|---|
| Producer / consumer | Procurement publishes `AccountsPayableHandoff`; Finance consumer is inactive/deferred. |
| Owning developer | Procurement owner and FIN owner; individual names not supplied. |
| Contract version | Outbox event `procurement.ap_invoice_ready.v1`, `schema_version` field in shared outbox; exact payload schema/version governance needs owner confirmation. |
| Source identifier | `handoff_id`, `handoff_number`, `supplier_id`, `purchase_order_id`, `supplier_invoice_id`, invoice number. |
| Event/API | `get_ap_pending_handoffs_contract()` publishes pending handoffs; `acknowledge_ap_posting_contract()` records Finance reference. Producer deliberately fails closed absent `SystemConfiguration` approval. |
| Idempotency | No explicit consumer key approved. Use handoff/event identity only after agreement; acknowledgement locks handoff and rejects already-posted state. Finance must prevent duplicate journal by source reference. |
| Event time / timezone | Handoff `created_at`; outbox also has `occurred_at`, `available_at`, `event_id`, `correlation_id`. Finance accounting date must be separately approved. |
| Amount / currency | Gross invoice, return credit and net payable amounts; contract returns currency `INR`. FIN must validate gross − returns = net; tax and rounding policy unapproved. |
| Account mapping | No active Finance consumer mapping; explicit hospital AP/expense/asset mappings required. |
| Allowed source states | `pending_finance_integration` handoff; only verified PO/receipt/invoice records according to Procurement producer contract. Exact approval/return eligibility needs joint approval. |
| Retry / duplicates | Outbox producer is present; FIN consumer not active. Retry/backoff/dead-letter and duplicate replay lifecycle must be approved before activation. Acknowledging posted twice returns conflict. |
| Failure handling | Missing approved contract returns 424 `PROCUREMENT_FINANCE_CONTRACT_UNAVAILABLE`; no false posted state. Missing mapping/period stays retryable by proposed FIN rule. |
| Audit / correlation | Outbox event/correlation IDs; source handoff and invoice IDs; Finance journal ID/reference; callback actor; Procurement acknowledgement records audit. Consumer audit/inbox behavior pending. |
| Permissions | Procurement controls its handoff; Finance posting permission (likely approval action) and scoped hospital grant required. Exact contract/permission approval pending. |
| Acceptance tests | Pending: pending handoff only; 3-way PO/GRN/invoice tie-out; net amount and returns; mapping; duplicate delivery; missing map/period retry; approval/callback exactly once; source/Finance audit; isolation. |
| Missing approval | Procurement, Finance, IAM/API, Finance controller; `SystemConfiguration` gate must remain closed until signed contract. |

## Payroll → Finance

| Field | Current evidence / decision needed |
|---|---|
| Producer / consumer | Payroll owns `PayrollAccountingBatch`; Finance exposes `post_payroll_accounting_batch` and `/api/v1/finance/payroll-batches/{batch_id}/post/`. This is an implemented foundation, not live runtime acceptance. |
| Owning developer | Payroll owner and FIN owner; HR/ATT source ownership for snapshots remains within HR/ATT/Payroll owners. |
| Contract version | No versioned event envelope found; current boundary is a shared model/API contract. Versioning/compatibility needs Payroll/Finance agreement. |
| Source identifier | Unique `batch_reference`; one-to-one `payroll_run`; Finance source system `FR-PRL`, source reference `batch_reference`. |
| Event/API | Direct Finance batch-post endpoint; no outbox event required by current code. |
| Idempotency | Service locks batch; if already posted, returns matching journal by hospital + `FR-PRL` + `batch_reference`; otherwise rejects inconsistent posted state. Existing tests cover replay once. |
| Event time / timezone | `PayrollPeriod` end date determines journal date; batch carries `exported_at`/`posted_at` and inherited timestamps. No event `occurred_at`/timezone contract. |
| Amount / currency | Decimal total debit/credit plus JSON journal lines. Service validates totals and line totals. Batch has no explicit currency field; owner must confirm currency instead of assuming it. |
| Account mapping | Explicit active `FR-PRL` `mapping_key` and hospital accounts required; no default accounts. |
| Allowed source states | `READY_FOR_POSTING`; Finance rejects other states, requires resolved hospital and exactly one open Finance period covering payroll period end. |
| Retry / duplicates | Database row lock, source-reference replay, batch status update after post. Missing mapping/period fails closed. Confirm retry semantics for transient errors and batch corrections with Payroll. |
| Failure handling | Validation error; no post with unbalanced totals, ambiguous hospital or missing mapping/period. Batch/journal atomicity and audit should be verified in PostgreSQL. |
| Audit / correlation | Finance audit includes batch reference and journal; source journal records source ref. Correlation ID not part of current batch model/API. |
| Permissions | Finance endpoint requires Finance journal approval permission and portal/hospital checks; Payroll owns batch creation. |
| Acceptance tests | Existing named Finance tests cover mapping requirement, replay and mapping selection; runtime blocked. Add tests for batch source revisions/corrections, currency agreement, hospital isolation, atomic audit rollback and permission denial. |
| Missing approval | Payroll and Finance must sign off batch schema/version, source totals, HR/ATT snapshot ownership, currency, correction and retry contract; IAM confirms permission. |

## Inventory → Finance

| Field | Current evidence / decision needed |
|---|---|
| Producer / consumer | Inventory creates operational events/outbox (e.g. low-stock alert); no Inventory accounting event/Finance consumer contract found. |
| Owning developer | Inventory owner and FIN owner; individual names not supplied. |
| Contract version | No approved finance event/version. Existing inventory operational outbox events are not accounting contracts. |
| Source identifier | Inventory movement/receipt/issue/return IDs must be agreed; no approved source record identity for Finance. |
| Event/API | No approved Inventory→Finance posting API/consumer. |
| Idempotency | Undefined for accounting. Must use immutable source movement ID plus event/version; replay/conflict handling pending. |
| Event time / timezone | Operational outbox has event timestamp/correlation metadata; accounting effective date/timezone and cutoff not approved. |
| Amount / currency | No valuation basis/cost/currency accounting event contract. Do not infer financial value from quantities or stock alerts. |
| Account mapping | No approved inventory valuation/expense/COGS mapping in FIN. |
| Allowed source states | Receipt, issue, return, write-off and transfer eligibility must be decided by Inventory/Finance; current operational events cannot be assumed eligible. |
| Retry / duplicates | No Finance consumer. Proposed outbox/inbox and idempotent source identity require approval. |
| Failure handling | No current FIN failure path. Missing valuation/mapping must fail closed and remain observable if contract is approved. |
| Audit / correlation | Require source movement, store/item/hospital, actor, event/correlation, valuation basis and journal reference; not defined for finance. |
| Permissions | Inventory owns inventory actions; Finance posting permission for consumer; no direct cross-module writes. |
| Acceptance tests | Pending: valuation and movement type; replay; mapping/date failure; reversal/return; balancing; inventory/GL tie-out; audit and hospital/store scope. |
| Missing approval | Inventory, Finance, IAM/API, Finance controller and valuation policy owner. |

## Register rule

No contract may be activated until producer/consumer owners sign the data schema, effective-date/state rules, amount and currency basis, mappings, idempotency/retry, correction/reversal, permissions, audit, versioning and acceptance tests. Keep producer-owned rows and outbox events authoritative; consume via a reviewed API/event and record Finance reference. Never write directly into the producer's tables.
