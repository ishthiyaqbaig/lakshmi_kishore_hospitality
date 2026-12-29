# FIN-005 Procurement to Finance AP Integration Verification

**Result: Source verified and five focused database-backed tests passed; broader integration acceptance remains pending.** The current source contains the supplier invoice, matching, handoff, AP import, approval, mapping and journal posting paths. Django loaded the application and resolved the requested routes. The targeted tests and fresh migration graph ran on an isolated disposable PostgreSQL 18 cluster. No shared Neon connection or write was made.

## Requirement matrix

| Requirement | Source implementation | Automated test | Runtime verified | Status | Evidence |
|---|---|---|---|---|---|
| Supplier invoice creation and management | Procurement list/create API, serializer validation, invoice and line models; department-scoped query and authorization | `test_supplier_invoice_routes_are_department_scoped`; comprehensive Procurement workflow test | No | Implemented at source; runtime pending | `backend/apps/procurement/views.py` (`SupplierInvoiceListCreateView`); `serializers.py` (`SupplierInvoiceCreateSerializer`); `models.py` (`SupplierInvoice`, `SupplierInvoiceLine`) |
| PO, GRN and invoice matching | Compares PO lines and price, accepted GRN quantities, invoice lines and total; reports quantity, price, missing-line and total variances; no tolerance | `test_invoice_matching_reports_exact_variances_without_tolerance_or_posting` | No | Implemented at source; runtime pending | `backend/apps/procurement/services.py` (`compare_supplier_invoice`); match view in `views.py` |
| Duplicate supplier invoice prevention | Database unique constraint on `(supplier, invoice_number)`; line uniqueness on `(invoice, purchase_order_line)` | No dedicated same-number duplicate API test located in the inspected tests | No | Database guard implemented; regression coverage incomplete | `backend/apps/procurement/models.py` (`uq_pro_supplier_invoice_number`, `uq_pro_invoice_po_line`) |
| Quantity and price mismatch handling | Match returns explicit variance codes; AP handoff rejects non-exact match | Matching test above; handoff flow test exists | No | Implemented at source; runtime pending | `compare_supplier_invoice` and `handoff_supplier_invoice_to_ap` in `backend/apps/procurement/services.py` |
| Handoff uniqueness and concurrency | Handoff is one-to-one per invoice; row lock and existing-handoff check; creates outbox event | `test_grn_inventory_rejection_and_single_ap_liability`; `test_concurrent_ap_invoices_share_accepted_quantity` | No | Implemented at source; runtime pending | `AccountsPayableHandoff` in `models.py`; `handoff_supplier_invoice_to_ap` and outbox event creation in `services.py` |
| Finance AP import and duplicate-import prevention | Locks handoff, checks existing payable by hospital/source reference, requires exact match and valid positive amount, then records payable and audit event | No dedicated AP import replay/concurrent-import test located | No | Implemented at source; integration verification pending | `backend/apps/finance/services.py` (`import_procurement_ap_handoff`); `backend/apps/finance/models.py` (`PayableInvoice` uniqueness) |
| Mapping and GL posting | Requires active same-hospital AP mapping with permitted account types and open period; creates journal and links it to payable | `test_ap_posting_and_payment_allocation_preserve_accounting_and_balances`; replay assertion included | No | Implemented at source; synthetic mapping required for tests; runtime pending | `backend/apps/finance/views.py` AP post branch; `backend/apps/finance/services.py`; `FinancePostingMapping` and `PayableInvoice` in `models.py` |
| Approval separation and posting replay | Submit/approve/reject/post actions use route permissions; creator cannot approve/post; an existing journal makes repeated post return the existing invoice | Finance AP maker-checker tests and posting replay assertion | No | Implemented at source; runtime pending | `FinanceSubledgerView` in `backend/apps/finance/views.py`; Finance tests listed below |
| Finance contract approval gate | Acknowledgement fails with HTTP 424 `PROCUREMENT_FINANCE_CONTRACT_UNAVAILABLE` if the global config is absent, inactive/ineffective, or lacks `contract_approved: true` | Comprehensive Procurement test calls acknowledgement without approved config and asserts 424 | No | Fail-closed source behavior; policy acceptance pending | `backend/apps/procurement/contracts.py` (`acknowledge_ap_posting_contract`); `SystemConfiguration` in `backend/apps/administration/models.py` |

## Routes resolved from current URL configuration

The route resolution check used Django's `resolve()` with the isolated test settings. Procurement class views expose these methods:

| Route | Methods |
|---|---|
| `/api/v1/procurement/supplier-invoices/` | GET, POST |
| `/api/v1/procurement/supplier-invoices/<uuid>/match/` | GET |
| `/api/v1/procurement/supplier-invoices/<uuid>/handoff-ap/` | POST |

Finance uses the registered catch-all `/api/v1/finance/subledger/<path:resource>/`; the dispatcher checks each resource and method:

| Resource | Method |
|---|---|
| `ap/procurement-handoffs` | GET |
| `ap/import-procurement` | POST |
| `ap/submit`, `ap/approve`, `ap/reject`, `ap/post`, `ap/cancel` | POST |

Although the generic view class has GET and POST methods, unsupported resource/method combinations are rejected by its route permission/dispatch logic.

## Migration finding and correction

The Finance migration graph has two branches that both define `FinanceExpenseDraft.settlement_method` and `ck_fin_exp_settlement_method`: `0019_expense_submission_approval_foundation` and `0021_financeexpenseapprovalattempt_and_more`. Their parent branches converge later. Django's disk-only migration plan orders `0021_financeexpenseapprovalattempt_and_more` before `0019_expense_submission_approval_foundation`, so the former creates the column before the latter reaches its AddField. This directly explains the reported duplicate-column error; the unavailable database prevents inspection of the exact failed run's `django_migrations` table and physical schema.

Both migrations now use the repository's `make_compatible()` operations for the column and its check constraint. The existing helper verifies the column type before reusing it and preserves Django migration state. The correction does not remove columns or data. `0019` already had a local schema-aware AddField change; this verification also guards its duplicate constraint and the corresponding operations in `0021`.

Migration verification: Django successfully created its test database and applied the full forward migration graph on a fresh disposable PostgreSQL 18 cluster. Migration against an already-compatible pre-existing schema and reverse migration behavior remain unverified.

The same fresh-database run then revealed a second parallel-branch conflict: `0022_petty_cash_configuration_and_custodians` already supplied the `cash_account_id` column and custodian table/guard before `0020_petty_cash_account_cost_centre_custodian` attempted to create them. `0020` now uses `make_compatible()` for its overlapping fields, model and constraints, and installs the legacy guard only when the other branch has not already installed one. No columns or rows are dropped.

## Test and check results

### Database-backed tests

Exact focused test command (run from `backend` with `DJANGO_SETTINGS_MODULE=config.settings.test`, `NEXTCARE_TEST_MODE=isolated`, and `TEST_DATABASE_URL` targeting only `postgres-test/nextcare_test`; local execution also set the loopback-only `NEXTCARE_TEST_DB_HOSTADDR=127.0.0.1`):

```text
python -m pytest apps/procurement/tests.py::test_invoice_matching_reports_exact_variances_without_tolerance_or_posting apps/procurement/tests.py::test_grn_inventory_rejection_and_single_ap_liability apps/procurement/tests.py::test_concurrent_ap_invoices_share_accepted_quantity apps/finance/tests.py::test_ap_posting_and_payment_allocation_preserve_accounting_and_balances apps/finance/tests.py::test_unscoped_procurement_ap_handoff_is_not_visible_or_importable
```

The first attempt against a disposable database failed during migration setup with `DuplicateTable: relation "uq_fin_exp_hospital_reference" already exists`. After making `0019`/`0021` schema-aware, the next run exposed `DuplicateColumn: cash_account_id` from the parallel petty-cash migration branch. After correcting `0020`, the final run completed migrations and reported **5 collected, 5 passed, 0 failed, 0 errors, 0 skipped** in 369.24 seconds. The five passing tests are listed in the updated command below.

Docker Engine remains unavailable. Testing proceeded with an isolated local PostgreSQL 18 cluster in a uniquely named temporary directory, bound to `127.0.0.1`, using the dedicated `nextcare_test` database and the strict test settings' loopback-only host-address override. The test server was stopped and its temporary directory removed after the run. No Neon or production connection was used.

### Non-database checks

| Command/check | Result |
|---|---|
| Ruff on the two changed migrations and `migration_compat.py` | Passed after import formatting correction |
| Python `compileall` on the two changed migrations and compatibility helper | Passed |
| `git diff --check` | Passed |
| `manage.py check` under isolated test settings | Passed: no issues |
| `manage.py makemigrations --check --dry-run` | `No changes detected`; Django warned that it could not connect to `postgres-test` to check migration history |
| Django route resolution for all requested endpoints | Passed; routes and methods listed above |

These checks do not substitute for PostgreSQL migration or workflow verification.

## Policy and contract blockers

- The AP posting mapping must be explicitly configured for the hospital; this implementation does not choose account codes or debit/credit treatment.
- The Finance approval/posting authority and the Procurement-to-Finance consumer contract require documented owner approval before production use.
- Recognition timing (accepted receipt, invoice, or both), duplicate invoice handling beyond database uniqueness, taxes, discounts/return-credit treatment, and applicable account mappings remain policy decisions.
- `SystemConfiguration` is a globally keyed singleton and has no hospital foreign key. The current contract gate therefore cannot detect or reject a configuration “belonging to another hospital”; that scenario is not representable in the current schema. Finance/Procurement owners must confirm whether this contract is intentionally global or needs a hospital-scoped design before expanding the gate. No scope or policy was invented here.
- The code checks the required `contract_approved` boolean and effective active window. No formal versioned contract schema is validated. Required contract fields beyond that boolean need owner-defined specification before implementation/testing.

## Defects fixed and files changed

- `backend/apps/finance/migrations/0019_expense_submission_approval_foundation.py` — retained the local schema-aware field operation and made its duplicate check constraint schema-aware; normalized imports.
- `backend/apps/finance/migrations/0021_financeexpenseapprovalattempt_and_more.py` — made the parallel branch's duplicate field and check constraint schema-aware.
- `docs/finance/FIN_005_PROCUREMENT_AP_INTEGRATION_VERIFICATION.md` — this evidence report.

No Procurement, AP business logic, policy gate, shared database, or unrelated module code was changed. Existing worktree changes were preserved; no stage, commit, push, merge or deploy operation was performed.

## Remaining work

1. Restore/start Docker Engine, then run fresh-schema and already-compatible-schema migration tests against the disposable `postgres-test` service.
2. Re-run the four focused tests above; then run the relevant Procurement and Finance AP suites, including department/hospital isolation, duplicate invoice, contract-gate, missing mapping, closed period, unauthorized action, import replay/concurrency, and rollback scenarios.
3. Add focused regression coverage for same supplier/invoice-number creation and concurrent/replayed Finance import if the full suite does not already cover these cases.
4. Confirm contract scope and required schema fields with Finance/Procurement owners; obtain approved mapping and authority configuration before production activation.

## Acceptance recommendation

| Acceptance category | Recommendation |
|---|---|
| Implemented at source level | **Yes**, for core invoice matching, handoff, AP import and mapped journal posting |
| Runtime verified | **No** |
| End-to-end verified | **No** |
| Finance-policy accepted | **No; pending authorized owner decisions** |
| Production accepted | **No** |
