# Finance Integration Verification

**Status date:** 2026-12-18
**Scope:** Read-only verification of FIN boundaries with BIL, PAY, INS, GOV, HR, ATT, PRL and RPT. No source-module code was changed.
**Repository baseline:** `integration/full-stack-44-modules` at `146260185386461fb0d039c95f856ecb8ad63ed8`.

Statuses distinguish static contract inspection from runtime verification. No claim of full cross-module runtime acceptance is made.

| Boundary | Current evidence | Status | Missing contract or test before acceptance |
|---|---|---|---|
| BIL → FIN | Billing finalization currently emits invalidation/notification behavior; no durable Finance accounting event consumer is registered. See `backend/apps/billing/` and `docs/finance/FIN_INTEGRATION_CONTRACTS.md`. | BLOCKED_BY_DEPENDENCY | Stable invoice IDs, discount/credit-note/adjustment lifecycle, recognition point, retry semantics, account mappings and reconciliation ownership. Avoid duplicating invoices. |
| PAY → FIN | Payments/refunds notify downstream but do not provide a durable Finance posting consumer contract. See `backend/apps/payments/` and `docs/finance/FIN_INTEGRATION_CONTRACTS.md`. | BLOCKED_BY_DEPENDENCY | Payment/refund/advance identifiers, settlement and allocation semantics, duplicate delivery behavior, reversals, mapping and source-to-ledger reconciliation. |
| PRO → FIN | Procurement exposes a durable AP handoff; no Finance consumer is registered. | BLOCKED_BY_DEPENDENCY | Consumer ownership, supplier invoice/tax/credit-note states, idempotency, account and cost-centre mapping, failure/replay and reconciliation rules. Do not modify Procurement here. |
| INS → FIN | Finance settlement-outbox consumer exists and requires explicit hospital account mappings. Focused tests cover mapped posting and idempotent replay (`test_settlement_outbox_uses_explicit_mapping_and_replay_posts_once`). | PARTIAL | End-to-end producer-to-consumer run, unmapped retry, tenant boundary, corrections/reversals and reconciliation. Mapping remains policy controlled. |
| GOV → FIN | Finance settlement-outbox consumer exists and requires explicit hospital account mappings. | PARTIAL | End-to-end producer-to-consumer run, unmapped retry, tenant boundary, corrections/reversals and reconciliation. Mapping remains policy controlled. |
| PRL → FIN | `PayrollAccountingBatch` consumer posts with explicit hospital mappings and idempotency. Focused coverage includes `test_payroll_batch_requires_explicit_account_mapping_and_is_idempotent` and `test_payroll_batch_uses_hospital_configured_mapping_and_replay_is_single_post`. | PARTIAL | Full source payroll approval through Finance posting, tenant/permission matrix, correction/reversal and control-total reconciliation. Salary/account mappings require Finance approval. |
| HR → FIN | No direct Finance event consumer; employee data is a payroll/source dependency. | BLOCKED_BY_DEPENDENCY | Confirm minimum employee reference contract through Payroll; avoid copying HR employee records into Finance. |
| ATT → FIN | No direct Finance event consumer; approved attendance may feed Payroll calculations. | BLOCKED_BY_DEPENDENCY | Confirm attendance approval/finalization provenance through Payroll. Finance consumes approved payroll batches only. |
| FIN → RPT | Reporting financial summary derives operational billed/collected/refunded/settlement values from source modules; it is not reconciled to posted FIN GL and expenses are unavailable. See `backend/apps/reporting/services.py`. | PARTIAL | Reporting owner defines whether Finance GL is authoritative; reconcile report dimensions and control totals against posted journal lines. Do not change RPT within FIN scope. |

## Verification performed

- Static source/contract inspection only for cross-module integrations.
- Finance focused test suite has historical evidence of 42/42 passing on a generated disposable PostgreSQL test database; this does not prove all cross-module producers and consumers work end-to-end.
- No shared Neon, staging or production database was accessed.
- No other intern module was modified.

## Required next steps

1. Agree and version each source-to-Finance contract with its owning team before enabling BIL/PAY/PRO consumers.
2. Keep INS/GOV/PRL mappings explicit and fail closed when missing; obtain approved mappings and roles.
3. Add isolated integration tests that create synthetic source events, consume/replay them, inspect posted entries, and reconcile source totals to GL.
4. Require tenant-isolation, duplicate delivery, correction/reversal, unavailable mapping, audit and rollback cases for each consumer.
5. Reconcile RPT to Finance only after RPT ownership approves the authoritative source and report contract.
