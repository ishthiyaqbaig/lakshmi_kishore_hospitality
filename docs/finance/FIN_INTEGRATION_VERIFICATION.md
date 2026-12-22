# Finance Integration Verification

**Status date:** 2026-12-19
**Scope:** Read-only verification of FIN boundaries with BIL, PAY, INS, GOV, HR, ATT, PRL and RPT. No source-module code was changed.
**Repository baseline:** `integration/full-stack-44-modules` at `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`.

Statuses distinguish static contract inspection from runtime verification. No claim of full cross-module runtime acceptance is made.

Current inspection confirms the SRS requires BIL, PAY, Procurement and PRL accounting integration. PRL, INS and GOV code paths exist; only PRL/INS/GOV have Finance-side posting consumers. BIL/PAY/PRO integration is blocked by missing owner-approved accounting contracts. The current code evidence and exact integration paths are summarized in [`FIN_CODE_LEVEL_INSPECTION_REPORT.md`](../intern-3/FIN_CODE_LEVEL_INSPECTION_REPORT.md). Prior all-nine unit/integration test success does not establish end-to-end source-to-Finance reconciliation.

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
## Receipt draft integration status � 2026-12-19

Receipt draft capture has no source-module integration and creates no accounting entry. Payment and contra flows are not implemented. Billing, Payments and Procurement ownership/mapping decisions remain outstanding; no cross-module voucher test is claimed.

## Payment and Contra Voucher Draft Capture (2026-12-19)

- Payment draft capture is implemented at `/api/v1/finance/payment-vouchers/` and `/api/v1/finance/payment-vouchers/{voucher_id}/`; Contra draft capture is implemented at `/api/v1/finance/contra-vouchers/` and `/api/v1/finance/contra-vouchers/{voucher_id}/`. List/create and detail/PATCH use existing Finance workspace grants, hospital scope, paginated listing, audit history, and create idempotency. OpenAPI paths and schemas are present.
- Both resources are DRAFT-only. Payment records capture payee, date, positive INR Decimal(18,2), optional active same-hospital Procurement Supplier and Finance cost centre, and an existing payroll-compatible mode descriptor. Contra records capture date, positive INR Decimal(18,2), and either both unassigned bank references or two distinct active same-hospital registered bank accounts. The latter do not create a cash account taxonomy or imply an executed bank transfer.
- Finance migration `0012_payment_contra_voucher_drafts.py` adds the tables, check constraints, indexes, protected foreign keys, and PostgreSQL guards against status/currency/lifecycle changes, deletion, and invalid cross-hospital references. It depends on Finance `0011_receipt_voucher_drafts` and Procurement `0003_purchasereturnline_inventory_batch_id_and_more`. Migration drift check found no model changes missing from migrations. The migration was exercised only through pytest migrations against the disposable loopback PostgreSQL test database; no shared database was accessed.
- Backend: `python -m pytest apps/finance/tests.py -k 'payment_voucher or contra_voucher or receipt_voucher' --basetemp 'C:\Users\black\AppData\Local\Temp\nextcare-finance-voucher-combined-20261219' --tb=short -q` from `backend`, using `..\.venv\Scripts\python.exe` and `config.settings.test` with `DATABASE_URL` targeting `127.0.0.1:55441`: **38 passed, 55 deselected in 545.46s**. Separate Contra run: **13 passed, 80 deselected in 302.62s**.
- Frontend: the four focused Payment, Contra, Receipt, and accounting workspace suites passed **19/19**. Scoped ESLint and Prettier passed. OpenAPI YAML parsed (754 paths). Django system check and `makemigrations finance --check --dry-run` passed; scoped Ruff passed using the repository `.venv`; `git diff --check` passed.
- No workflow for submit, approval, journal generation/posting, GL integration, payment execution, bank transfer, attachments, cash accounts, or policy-derived mappings was added. Finance remains PARTIAL and is not accepted/release-ready. Voucher numbering, approval/role matrix, payment policy, account taxonomy/mappings, period assignment, evidence/retention requirements, and eligible contra/payment classifications remain POLICY_PENDING.
- No dependencies were installed, no Git write operation was run, and no application runtime was started for this work. Preserve all existing user and developer changes.


## Payroll hospital-scope implementation — 2026-12-19

Static code now scopes accounting batches per hospital at production, list, serialization and Finance posting boundaries. Regression tests cover pure per-hospital aggregation, producer batch creation across two hospitals, and Finance rejecting a batch under another hospital scope. The tests and migration have not been run/applied because the effective Django database configuration resolves to Neon; use an approved disposable PostgreSQL target before release. The hospital-scope access resolver continues to require a department-scoped grant in multi-hospital deployments.