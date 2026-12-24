# Intern 3 Cross-Module Accounting — Owner Review Pack

**Status:** READY FOR OWNER REVIEW — NOT APPROVED  
**Prepared:** 2026-12-21  
**Baseline:** `integration/full-stack-44-modules`, `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`  
**Related proposal:** [`FIN_CROSS_MODULE_ACCOUNTING_CONTRACT_PROPOSAL.md`](FIN_CROSS_MODULE_ACCOUNTING_CONTRACT_PROPOSAL.md)

This pack records what source inspection shows and presents decisions for owner approval. Proposed contracts and status names are not active. No owner names, approval dates, policy values or decisions have been supplied. No implementation or migration is authorized by this document.

## 1. Approval register

Complete the approver and date fields only after written owner approval. A status remains `PENDING` until the evidence listed below is attached or linked and the owners approve it.

| ID | Decision | Required approving owners | Status | Evidence required | Approval date | Approver identity | Dependencies / implementation restrictions |
|---|---|---|---|---|---|---|---|
| IAC-01 | Approve the common event envelope, event names/schema versions, stable source IDs, hospital scope, payload fields and source-of-truth rules for BIL/PAY/PRO/INS/GOV/PRL handoffs. | Finance, Billing, Payments, Procurement, Insurance, Government Schemes, Payroll; security for identity/scope fields | PENDING | Signed versioned contract; sample accepted/rejected payloads; source ID and tenant-scope definition; compatibility/versioning decision |  |  | No proposed event name or payload becomes live before approval. Keep existing INS/GOV/PRL contracts unchanged pending a versioned decision. |
| IAC-02 | Decide invoice recognition point, accounts-receivable behavior, partial/multiple payment allocation, refund accounting, and invoice cancellation/adjustment reversal semantics. | Finance, Billing, Payments | PENDING | Approved accounting treatment with balanced examples for final invoice, partial/full payment, refund, cancellation and adjustment |  |  | No BIL/PAY Finance consumer or inferred accounting mapping before Finance approval. |
| IAC-03 | Approve supplier AP recognition, account/tax treatment, accepted return-credit treatment and accounting date/period selection. | Finance, Procurement; Legal/Tax owner where tax rules are affected | PENDING | Approved AP mapping and date rules; three-way-match examples; return-credit and tax examples; reconciliation expectations |  |  | PRO remains pending Finance integration; no AP posting behavior or tax default before approval. |
| IAC-04 | Approve the Finance-to-Procurement acknowledgement protocol and authentication. A handoff may become posted only after Finance posting evidence is verified. | Finance, Procurement, Database/Security | PENDING | Protocol identifying authenticated caller, source/handoff reference, hospital, posted status, balanced totals and idempotent replay behavior; negative-case examples |  |  | Do not treat a supplied journal reference alone as proof of posting. Do not change PRO behavior before approval. |
| IAC-05 | Decide disposition for PayrollAccountingBatch rows whose hospital remains null or ambiguous after the proposed backfill. | Payroll, HR, Finance, Release owner | PENDING | Synthetic row cases and approved hold/manual-resolution/rejection disposition; data evidence needed for any manual assignment; migration acceptance criteria |  |  | Never infer a hospital. Do not apply Payroll migration 0002 until disposition and migration history are approved. |
| IAC-06 | Approve the database trust boundary for Finance system posting, including whether the transaction-local setting can be forged by the application database role. | Finance, Database/Security, Release owner | PENDING | Database-role privilege review; threat model; PostgreSQL regression evidence for trusted service path and direct SQL attempts; approved control design |  |  | Do not weaken manual approval or expand system-generated posting sources before review. No runtime claim without isolated PostgreSQL evidence. |
| IAC-07 | Approve or reject the proposed shared accounting-event lifecycle and define transitions, retries, terminal failures and ON_HOLD release authority. | Finance, Billing, Payments, Procurement, Insurance, Government Schemes, Payroll, Database/Security | PENDING | Signed per-module status mapping and transition table; retry/dead-letter ownership; idempotent retry examples; compatibility decision |  |  | Existing source statuses differ. Do not rename or unify persisted states before approval. |
| IAC-08 | Confirm target branch, migration graph compatibility and applied-migration history for relevant environments. | Project lead, Release/Database owner, Finance and Payroll owners | PENDING | Approved branch/base; migration graph comparison; deployment `django_migrations` evidence or release records for each environment; reviewed dependency order and rollback constraints |  |  | Do not infer deployment state from local files; do not apply, reorder or reconcile migrations before release-owner approval. |

## 2. Owner-by-owner review checklist

### Finance

- **Current source behavior:** Finance owns journal creation/posting, posting mappings and ledger references. Current durable consumers handle INS/GOV settlements and PRL batches; ordinary PAY and PRO AP consumers are not present. See `backend/apps/finance/services.py` (`consume_settlement_outbox`, `post_payroll_accounting_batch`) and `backend/apps/finance/urls.py` (`PayrollBatchPostView` route).
- **Proposal:** Finance remains the only module that creates/posts accounting journals; proposed PAY and PRO consumers would use approved mappings and stable source references.
- **Approve:** invoice recognition/AR, payment allocation, refund/cancellation treatment, AP mappings/tax/returns/date, system-posting boundary, lifecycle and reversal responsibility.
- **Provide:** signed examples, mapping/period rules, account and role decisions, direct-SQL security evidence and reconciliation acceptance criteria.

### Billing

- **Current source behavior:** Billing finalizes canonical invoices and emits realtime/notification signals. Payment records have an FK to canonical Invoice. No durable Finance invoice accounting event was established in the inspected finalization path (`backend/apps/billing/services.py`, `backend/apps/payments/models.py`).
- **Proposal:** If invoice finalization should enter Finance, BIL would own a durable event and canonical invoice identity; otherwise the approved contract may make PAY completion the first accounting event.
- **Approve:** finalization eligibility, invoice correction/cancellation events, payer allocation identifiers, amount/currency data and whether an event is required at finalization.
- **Provide:** versioned payload sample, source-of-truth rules and accepted/negative lifecycle examples.

### Payments

- **Current source behavior:** `record_payment` validates a finalized invoice and records payment; refund request/approval/completion lifecycle exists. Finance workspace notifications are not accounting outbox messages (`backend/apps/payments/services.py`).
- **Proposal:** PAY would emit durable events after the approved accounting trigger (candidate: payment completion and refund completion), with Finance reloading canonical records.
- **Approve:** event trigger, partial/multiple payment allocation, refund/cancellation/reversal behavior, stable IDs, currency and retry ownership.
- **Provide:** synthetic payment/refund payloads, original-payment link examples, duplicate/replay and failure cases.

### Procurement

- **Current source behavior:** `handoff_supplier_invoice_to_ap` creates a pending AP handoff and emits `procurement.ap_invoice_ready.v1`; Procurement documents that no Finance AP consumer is registered (`backend/apps/procurement/services.py`, `backend/apps/procurement/contracts.py`).
- **Proposal:** Finance consumes a durable AP handoff and Procurement marks it posted only after verified Finance acknowledgement.
- **Approve:** handoff eligibility, source identity, tenant field, return-credit/tax semantics, acknowledgement transport/authentication and who handles retry/review.
- **Provide:** handoff cases and corresponding posted-journal reference evidence; rejection cases for unmatched invoice, wrong hospital and duplicate acknowledgement.

### Insurance

- **Current source behavior:** INS emits `ins.claim.settled.v1`; Finance reloads canonical settlement data and posts through configured mapping (`backend/apps/insurance/services.py`, `backend/apps/finance/services.py`).
- **Proposal:** Preserve the current handoff unless a versioned change is approved; no external payer response is assumed.
- **Approve:** source lifecycle and settlement data contract, correction/reversal events, provider boundary and failure/retry expectations.
- **Provide:** synthetic settlement examples, mapping cases, duplicate and missing-map outcomes; distinguish local decisions from external payer evidence.

### Government Schemes

- **Current source behavior:** GOV emits `gov.claim.settled.v1`; Finance consumes the canonical settlement with configured mappings.
- **Proposal:** Preserve the existing versioned settlement handoff unless owners approve a change; do not fabricate external scheme decisions.
- **Approve:** settlement/correction semantics, scheme-owner requirements, provider boundary and status mapping.
- **Provide:** synthetic authorization/settlement payloads and duplicate, missing-map, rejected and on-hold cases.

### Payroll / HR

- **Current source behavior:** Payroll approval creates hospital-partitioned accounting batches; Finance posts those batches. Proposed Payroll migration 0002 backfills only unambiguous hospital references and can leave nulls (`backend/apps/payroll/services.py`, `backend/apps/finance/services.py`, `backend/apps/payroll/migrations/0002_payroll_accounting_batch_hospital.py`).
- **Proposal:** Keep payroll as batch producer and Finance as journal poster; unresolved/null hospital batches require an approved disposition.
- **Approve:** historical attribution evidence, null-batch handling, batch correction/reversal and period mapping. HR must confirm department/hospital history needed to support attribution.
- **Provide:** synthetic single-hospital, multi-hospital and missing-department batch cases; approved manual-review evidence rules.

### Database / Security

- **Current source behavior:** Finance migration 0004’s forward trigger checks line INSERT/UPDATE/DELETE and posting controls; `post_journal_entry` sets a transaction-local custom setting for the system-posting path. Reachability from ordinary API users is not established.
- **Proposal:** Keep system posting restricted to an approved trusted service boundary and verify it at the PostgreSQL layer.
- **Approve:** database role privilege model, custom-setting forgery threat, system source allowlist and required audit identity.
- **Provide:** role/privilege review, threat model and isolated PostgreSQL evidence. No shared database is needed or authorized for this review.

### QA / Release

- **Current source behavior:** Tests exist for Finance journal posting, settlement and Payroll integration; migration files are present in the worktree, including untracked Finance 0011/0012 and Payroll 0002. Their deployment status is unknown.
- **Proposal:** Acceptance uses synthetic source records, isolated PostgreSQL, replay/failure/isolation/reconciliation tests and reviewed migration history.
- **Approve:** test environment, migration compatibility gate, evidence retention and release acceptance criteria.
- **Provide:** approved disposable database identity/loopback evidence, target branch/migration graph, test commands/results and deployment history. Do not infer that historical documentation claims establish current test results.

## 3. Unresolved-decision register

| ID | Question requiring decision | Source evidence / current stop point | Required owners | Status |
|---|---|---|---|---|
| U-01 | Does invoice finalization create an AR entry, or does accounting begin at collection/another point? | BIL persists and finalizes invoices; no durable Finance invoice-recognition consumer is established. | Finance, Billing | PENDING |
| U-02 | How are partial payments and multiple payment methods allocated across patient/payer balances and accounts? | PAY stores canonical payments against invoices; no ordinary PAY→FIN consumer exists. | Finance, Billing, Payments | PENDING |
| U-03 | What accounting entries/reversals follow refunds, invoice cancellation, adjustment and corrections? | PAY refund lifecycle and BIL invoice lifecycle exist; accounting treatment and consumers are not established. | Finance, Billing, Payments | PENDING |
| U-04 | What evidence proves Procurement’s Finance reference is a real posted, balanced, same-hospital journal for this handoff? | Current PRO acknowledgement accepts a reference after configuration approval; source does not itself verify matching posted journal. | Finance, Procurement, Security | PENDING |
| U-05 | Which hospital ID is authoritative in each event, and how are mismatches/null tenant references rejected? | INS/GOV and PRL have hospital context; PRO event payload does not currently include hospital ID; PAY event proposal is not implemented. | All module owners, Security | PENDING |
| U-06 | What happens to Payroll batches whose migration backfill leaves hospital null? | Payroll 0002 only updates unambiguous non-null hospital cases. | HR, Payroll, Finance, Release | PENDING |
| U-07 | Can the application DB role forge `nextcare.finance.system_posting` and bypass the manual approval part of the trigger? | Trigger checks this transaction-local setting; service sets it in the trusted posting path. Actual DB-role exploitability is unverified. | Finance, DB/Security, Release | PENDING |
| U-08 | Are Finance 0011/0012 and Payroll 0002 compatible with target branch history and already-applied migrations? | Local files declare dependencies (Finance 0012 → Finance 0011 + Procurement 0003; Payroll 0002 → Payroll 0001 + Administration 0001). Deployment history and target branch graph are not established. | Release/DB, Finance, Payroll, Procurement | PENDING |
| U-09 | Should statuses be unified, and who owns retries, failed-event review and ON_HOLD release? | Existing PRO, INS/GOV and PRL states differ; common lifecycle in proposal is only proposed. | FIN, BIL, PAY, PRO, INS, GOV, PRL | PENDING |
| U-10 | Which accounting date and open period apply to AP, payments, refunds and corrections? | Existing Finance period checks are present for current consumers; new event consumers and source timing are not approved. | Finance, source owners | PENDING |
| U-11 | Which exact source key is unique for AP and payment/refund accounting, and how are changed payload replays treated? | Existing PRL/INS/GOV consumers have source/idempotency patterns; BIL/PAY/PRO Finance consumer contracts are not established. | Finance, source owners | PENDING |

## 4. Implementation-readiness report

### Source-code evidence

- Finance has current source consumers for INS/GOV settlement outboxes and PRL accounting batches.
- PAY payments/refunds are canonical source records with lifecycle handling, but the inspected Finance code has no ordinary payment/refund consumer.
- PRO publishes a durable AP handoff; the source contract explicitly reports no registered Finance consumer.
- Finance migrations 0011/0012 and Payroll migration 0002 are present as untracked files in this worktree. Static dependency declarations are visible, but no migration graph or deployment database was checked.
- Finance posting uses a transaction-local database setting for trusted system-generated posting. The security trust boundary is unresolved.

### Proposed decisions

The event envelope, PAY payloads, AP consumer/acknowledgement requirements and common lifecycle in the proposal are proposals only. They have no owner approval and must not be deployed or treated as live API contracts.

### Owner-approved decisions

**None evidenced.** Approval identities, dates and policy values remain blank/PENDING. Repository source and documentation are not substitutes for signed owner approval.

### Readiness decision

**READY FOR OWNER REVIEW; NOT READY FOR IMPLEMENTATION.** Owners can review the listed questions and provide evidence. Implementation remains blocked until the required contracts, accounting treatments, DB security boundary, Payroll row disposition and migration/release history are approved. Existing INS/GOV/PRL integrations may be preserved and verified independently, but no proposed behavior should be added before approval. Runtime acceptance still requires approved isolated PostgreSQL and test evidence.

## 5. Required owner response record

For each `IAC-*` item, the owner response should record:

```text
Decision ID:
Decision: APPROVE / REJECT / RETURN FOR REVISION
Conditions or approved values:
Evidence/document reference:
Approver name and role:
Approver organization/module:
Approval date and timezone:
Effective date, if applicable:
Related decisions/dependencies:
```

No response is implied by this draft. Keep all decisions pending until recorded through the project’s approved governance process.
