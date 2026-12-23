# Cross-Developer Accounting Integration Contract Proposal

**Status:** PROPOSED — OWNER APPROVAL PENDING  
**Prepared:** 2026-12-21  
**Repository evidence inspected:** `integration/full-stack-44-modules` at `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`  
**Scope:** FIN, BIL, PAY, PRO, INS, GOV and PRL accounting handoffs.

This document is an approval-ready proposal, not an approved technical contract. It does not authorize implementation, migration, posting-policy changes or external transmission. Proposed event names and fields below are not live API definitions. Existing source behavior is called out separately from proposed behavior.

## 1. Ownership and current position

| Flow | Producer owner | Consumer owner | Current source position |
|---|---|---|---|
| BIL → PAY | Billing | Payments | Connected by canonical `Payment.invoice` FK. Billing finalization emits realtime/notification signals; no durable Finance invoice event was established. |
| PAY → FIN | Payments | Finance | Ordinary payment/refund Finance consumer is missing. Payment/refund notifications are not an accounting outbox contract. |
| PRO → FIN | Procurement | Finance | PRO emits a durable AP handoff, but no approved Finance AP consumer is registered. |
| INS → FIN | Insurance | Finance | Existing durable settlement outbox and Finance consumer. Runtime not verified in this review. |
| GOV → FIN | Government Schemes | Finance | Existing durable settlement outbox and Finance consumer. Runtime not verified in this review. |
| PRL → FIN | Payroll | Finance | Existing hospital-batch pull/post flow. Migration and runtime state are not verified in this review. |

**Ownership principle:** Source modules own their canonical business transactions and lifecycle. Finance owns accounting recognition, approved account mappings, journal creation/posting, ledger references and accounting reconciliation. Source modules must not create Finance journal rows directly.

## 2. Proposed common event envelope

For new durable events, owners should approve a common envelope. It may be implemented in each producer’s existing outbox; this proposal does not require a shared event platform.

```json
{
  "event_id": "UUID",
  "event_type": "module.resource.action.v1",
  "schema_version": 1,
  "source_module": "FR-PAY",
  "aggregate_type": "Payment",
  "aggregate_id": "UUID",
  "hospital_id": "UUID",
  "occurred_at": "UTC timestamp",
  "correlation_id": "UUID or null",
  "payload": {}
}
```

Proposed envelope rules:

- `event_id` uniquely identifies one event delivery; the outbox must preserve it across retries.
- `aggregate_id` identifies the canonical source record. The Finance consumer also records a stable source reference so a replay cannot create a second journal.
- `hospital_id` is explicit for routing and checked against the canonical source record and every Finance account/period.
- Amounts are decimal strings with currency and the source record remains authoritative. Finance should reload the canonical record when available rather than trust an unverified amount in an event.
- No patient or employee personal data is required in accounting events unless a specific approved reconciliation need is documented.
- Consumer success is acknowledged only after the Finance journal transaction and audit record commit.

## 3. Proposed PAY → FIN contract

### Payment completion

**Proposed event:** `pay.payment.completed.v1`  
**Producer:** Payments, after the canonical payment is durably completed. Current source path is `record_payment` in `backend/apps/payments/services.py`; current `pay.payment_recorded` notification is not this event.  
**Consumer:** Finance outbox consumer, not the source Payment API.

Proposed payload:

```json
{
  "payment_id": "UUID",
  "invoice_id": "UUID",
  "hospital_id": "UUID",
  "amount": "decimal string",
  "currency": "ISO currency code",
  "completed_at": "UTC timestamp",
  "payment_method": "source enum value",
  "correlation_id": "UUID or null"
}
```

`payment_id` is the proposed stable source reference. Finance must verify the canonical Payment and Invoice relationship, hospital and amount before posting. Whether invoice finalization first creates an AR balance, whether payment clears AR or is recognized directly, and how payer/self-pay components map are Finance decisions.

### Refund completion

**Proposed event:** `pay.refund.completed.v1`  
**Producer:** Payments, only after refund completion; request, approval or rejection alone should not imply cash movement. Current `complete_refund` emits a workspace notification, not a Finance accounting event.  
**Consumer:** Finance.

Proposed payload:

```json
{
  "refund_id": "UUID",
  "payment_id": "original payment UUID",
  "invoice_id": "UUID",
  "hospital_id": "UUID",
  "amount": "decimal string",
  "currency": "ISO currency code",
  "completed_at": "UTC timestamp",
  "correlation_id": "UUID or null"
}
```

`refund_id` is the proposed stable source reference; `payment_id` links to the original completed payment. Finance and Payments must approve the accounts and accounting treatment, including whether to reverse revenue, reduce receivable, book a refund liability or use another approved treatment. No treatment is assumed here.

### Required PAY decisions

- Does Finance post an invoice receivable at invoice finalization, at collection, or by another approved recognition point?
- How are partial payments and multiple tenders represented and allocated?
- Which completed payment/refund statuses trigger accounting events?
- How do invoice cancellation, adjustment and completed refund corrections reverse or amend earlier accounting?
- Which module owns retry/dead-letter visibility and operator replay authority?

## 4. Proposed PRO → FIN AP contract

**Existing event:** `procurement.ap_invoice_ready.v1`, emitted by `handoff_supplier_invoice_to_ap` after exact three-way match. Current payload contains event/handoff IDs, supplier/PO/supplier-invoice IDs, invoice number, gross amount, return credit, net payable, status and occurrence timestamp. It currently does not include `hospital_id` in the event payload; the canonical handoff has a hospital link.  
**Proposed consumer:** Finance, using the outbox event as a notification and the canonical Procurement handoff/invoice as source of truth.

The Finance consumer should validate:

1. Event ID and handoff ID match the persisted PRO outbox/handoff.
2. Supplier invoice and handoff are in the same hospital as the requested Finance context.
3. Handoff status is eligible and its three-way match is still valid under the approved contract.
4. Gross amount, accepted return credit and net payable reconcile to canonical PRO values.
5. The approved supplier/AP/expense/tax account mappings exist and belong to the same hospital.
6. One open Finance period covers the approved accounting date.
7. The resulting journal is balanced and records the agreed source reference.

The exact journal date, expense/inventory recognition, tax treatment, payable account, return-credit accounting and whether to post one AP-recognition journal or separate accounting components require Finance/Procurement approval.

### Verified acknowledgement requirement

The current PRO acknowledgement accepts a finance reference after checking approved configuration, then marks the handoff posted. It does not itself establish that the reference resolves to a posted, balanced Finance journal for the same hospital and source handoff. The approved callback/acknowledgement must verify:

- Journal exists and `status=posted`.
- Journal hospital equals handoff hospital.
- Journal source system/reference match the agreed supplier invoice or AP handoff identity.
- Journal is balanced; its lines use active, same-hospital accounts.
- The same handoff has not already been acknowledged with a conflicting journal.

Finance should own the posting result. Procurement should only update its handoff status after an authenticated, idempotent acknowledgement of the verified Finance result. Owners must choose the transport and authentication method; no callback design is assumed.

## 5. Existing INS/GOV and PRL contracts

### INS/GOV settlement

Current producer event types are `ins.claim.settled.v1` and `gov.claim.settled.v1`, each produced from a canonical settlement and durable outbox. Finance `consume_settlement_outbox` accepts these types, validates event/source linkage, reloads the settlement, applies configured mappings, posts a journal and records inbox/source status. Finance owns posting; INS/GOV own their settlement records.

Keep these existing contracts unless owners approve a versioned change. Acceptance must verify missing-map retry behavior, duplicate replay, cross-hospital rejection, posting-period selection, source status update and reconciliation. External insurer/government responses must not be fabricated.

### PRL batch

PRL creates hospital-partitioned `PayrollAccountingBatch` records after payroll-run approval. Current batch fields include hospital, payroll run, status, journal lines, debit/credit totals, Finance reference and posted timestamp. Finance’s `/finance/payroll-batches/{batch_id}/post/` operation validates the batch, mappings and open period, then writes the journal and batch posting reference.

Migration `0002_payroll_accounting_batch_hospital.py` backfills only batches resolving to one non-null hospital and leaves ambiguous records null. Proposed treatment for null-hospital rows is **ON_HOLD/manual resolution unless HR/Payroll owners approve another disposition**. Never infer and assign another hospital. Owners must decide whether a database constraint or an explicit unresolved state is appropriate before migration application.

## 6. Proposed integration status lifecycle

The following is a proposal only. Do not implement these names as shared statuses until owners approve each module’s mapping and transitions.

```text
SOURCE_CREATED → PENDING_ACCOUNTING → PROCESSING → POSTED
                                            ├──→ FAILED → RETRY/REVIEW → PROCESSING
                                            └──→ ON_HOLD → REVIEW → PROCESSING
```

Proposed semantics:

- `SOURCE_CREATED`: source business record exists but is not eligible for Finance handoff.
- `PENDING_ACCOUNTING`: durable handoff exists and awaits Finance.
- `PROCESSING`: a consumer owns a retry-safe processing attempt.
- `POSTED`: one verified Finance journal exists and is linked to the source.
- `FAILED`: a recorded processing attempt failed; retryability and operator action must be explicit.
- `ON_HOLD`: no automated retry until a missing approval, mapping or attribution is resolved.

Owners must define allowed transitions, retry/backoff, maximum attempts, who can release ON_HOLD, terminal failures, and whether existing source states map to these names. Existing states are not uniform: PRO has pending/posting states, INS/GOV have Finance posting status, and PRL batches have ready/exported/posted statuses.

## 7. Idempotency, reversals and audit

- Use both the durable `event_id` and stable source identity; event replay must resolve to the original Finance journal.
- Reject or quarantine a duplicate source identity with a changed financial payload; do not silently overwrite a posted journal.
- Lock the source handoff/batch and relevant Finance period/mapping during posting. Persist Finance journal, inbox result and source acknowledgement atomically where modules share the database transaction; otherwise define a retry-safe acknowledgement protocol.
- Finance owns journal reversal creation. Source owners emit correction/refund/return events with source IDs and links to originals; they do not directly edit posted journals.
- Every successful, rejected, held and replayed action needs an auditable actor/system identity, source reference, event ID and reason without unnecessary personal data.

## 8. Acceptance tests before owner sign-off

1. Payment event posts one balanced, mapped, same-hospital journal; replay returns the same journal.
2. Partial/multiple payment cases reconcile to canonical invoice and approved AR treatment.
3. Refund completion links to the original payment; replay creates no duplicate; approved reversal/adjustment treatment reconciles.
4. Invoice cancellation/adjustment cannot leave duplicate or orphan accounting balances.
5. PRO handoff requires exact three-way match and uses canonical values; duplicate event is idempotent.
6. PRO acknowledgement rejects missing, draft, unbalanced, wrong-hospital or wrong-source-reference Finance journals; only a matching posted journal marks handoff posted.
7. Missing mappings/open periods produce an auditable retryable or ON_HOLD outcome without falsely marking the source posted.
8. INS/GOV duplicate settlement events post once; invalid event/source links and cross-hospital data are rejected.
9. PRL null/ambiguous hospital batches are held/rejected as approved and cannot be consumed under a different hospital.
10. Direct SQL tests prove journal line protection and test whether the database posting marker can be forged by the application DB role.
11. All integration scenarios include synthetic IDs, permissions, failure/retry and audit assertions on an explicitly approved disposable loopback PostgreSQL database.

## 9. Migration/release gates

- Confirm target branch and compare migration graphs before any integration operation.
- Review Finance 0011 → 0012 and 0012’s Procurement 0003 dependency, including the `procurement_suppliers` table referenced by trigger SQL.
- Review Payroll 0002’s nullable hospital field, ambiguous-row backfill and uniqueness behavior with HR/Payroll/release owners.
- Obtain deployment-history evidence for every environment; source files alone do not establish applied migrations.
- Do not apply these migrations to shared, staging or production databases under this proposal.

## 10. Owner approval register

| Decision | Required approvers | Status | Approval evidence needed |
|---|---|---|---|
| Event names, schemas, source IDs and hospital scope | BIL, PAY, PRO, FIN owners | PENDING | Versioned contract sign-off and sample payloads |
| Invoice recognition, payment allocation and refund/cancellation accounting | Finance owner, Billing, Payments | PENDING | Approved accounting treatment and reconciled examples |
| Supplier AP mapping, tax/return treatment and posting date | Finance, Procurement | PENDING | Approved AP mapping/three-way-match examples |
| Verified posting acknowledgement and authentication | Finance, Procurement, security | PENDING | Approved protocol and failure/replay tests |
| Payroll ambiguous hospital disposition | HR, Payroll, Finance, release owner | PENDING | Row disposition rules and approved migration evidence |
| System-posting trust boundary | Finance, DB/security, release owner | PENDING | DB-role review and PostgreSQL regression evidence |
| Shared event lifecycle names/transitions | All producer/consumer owners | PENDING | Agreed transition matrix and compatibility decision |

No owner agreement was evidenced by this source review. Until approvals are recorded, proposed contracts and statuses remain inactive and must not be described as implemented or accepted.
