# Finance API Verification Report

**Date:** 2026-12-19
**Branch / HEAD:** `integration/full-stack-44-modules` / `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`
**Result:** ROUTE/SCHEMA STATIC AND GENERATION PASS / ENDPOINT RUNTIME PARTIAL

## Static inventory

### Current inspection supplement

At the inspected HEAD, `backend/apps/finance/urls.py` contains 34 route patterns and `contracts/openapi/nextcare-v1.yaml` contains 34 Finance path entries. The current view layer enforces authentication, Finance workspace permission, action permission maps and active-hospital scoping. This is a static inventory only; schema generation and live API behavior were not rerun during the 2026-12-19 inspection. No routes exist for vouchers, AR/AP, supplier invoice accounting, expenses/petty cash, cash flow or Finance tax reporting because those product workflows are not implemented.

Finance routes are mounted under `/api/v1/finance/` in `backend/apps/finance/urls.py`. AST comparison against view HTTP methods and `contracts/openapi/nextcare-v1.yaml` found:

- 34 live URL patterns.
- 34 Finance OpenAPI paths.
- No documented route/method gaps.
- The two attachment paths are included: journal-scoped list/upload and hospital-scoped safe-file download.
- OpenAPI YAML parsed without duplicate keys; response `$ref` targets checked by static script resolved.
- Finance routes use authentication and `FinanceScopedView`/`PortalPermission`; operation-level permission maps or required permissions are declared in the views.

Route/method parity is a static check. `manage.py spectacular --validate` also successfully generated and validated the Django schema, but this does not prove endpoint data behavior or authorization.

## Current endpoint groups

- COA and posting mappings.
- Fiscal years, periods, and close actions.
- Journal list/detail and submit, approve, reject, post, reverse actions.
- General ledger, trial balance, CSV trial-balance export.
- Finance dashboard, provisional P&L/balance sheet, audit history.
- Cost-centre CRUD.
- Department revenue/expense movement report (added in the continuation below).
- Bank reference CRUD, statement-import list/upload, statement-line list, match and reconcile.
- Existing payroll accounting batch posting.
- Journal attachment list/upload and gated download.

See `FIN_API_DOCUMENTATION.md` for route, method, permission, query, and request-body notes.

## Limits / blockers

1. `manage.py spectacular --validate` passed after the OpenAPI contract update. This validates generated schema shape, not endpoint response behavior or authorization.
2. Response schemas were statically updated for bank and journal-attachment flows and references resolve, but the full OpenAPI file has not been validated against live serializer output.
3. API integration tests, 401/403/404 checks, cross-hospital endpoint tests, pagination/filter validation, and upload endpoint error behavior remain incomplete. The passing Finance suite covers selected services/database paths.
4. A configurable statement-debit-to-journal-side mapping was added in migration 0009. It defaults blank; the service, UI candidate filter and a PostgreSQL trigger fail closed without configuration and enforce the selected direction. Its database behavior was exercised by isolated PostgreSQL tests. The hospital convention and approval are still absent, so production matching must remain disabled until policy is approved and the schema is deployed.
5. Journal attachment uploads remain quarantined until the blank-by-default `FINANCE_ATTACHMENT_SCANNER` adapter is configured. Downloads reject any non-safe status; service/database attachment tests passed, but authenticated upload/download endpoint behavior remains untested.

The dashboard response schema in `contracts/openapi/nextcare-v1.yaml` now documents posted income/expenses, nullable unavailable cash/bank/AR/AP/invoice metrics, availability reasons, journal counts, current period/year, bank statement status, period and cost-centre summaries, and recent audit activity. Duplicate-key static parsing, URL parity and generated Django schema validation passed. Endpoint field behavior and authorization remain runtime-unverified.

## Acceptance decision

Route/method parity and generated schema validation: **PASS**. Direction mapping is **IMPLEMENTED / TESTED / POLICY_PENDING** and inactive by default. Endpoint behavior/authorization: **PARTIAL**. The API acceptance gate is not passed.

## Department report continuation â€” 2026-12-19

- Added `GET /api/v1/finance/reports/department-revenue-expense/` with the `FR-FIN:report:view` permission and the shared hospital/date/period/fiscal-year scoping helper. An optional `department_id` is constrained to the active hospital; a cross-hospital or missing department returns not found.
- Added the matching OpenAPI path, query parameters, response envelope, and 400/403/404 responses. The YAML parsed successfully. Full regenerated schema and complete route/method parity were not rerun in this continuation.
- Runtime API tests passed **2/2** on the disposable loopback PostgreSQL test database. They verify attributed/unattributed debit-credit calculations, date/period/FY filters, selected department filtering, hospital isolation and permission denial.
- The report intentionally returns `complete: false`; it does not allocate unattributed lines or establish accounting policy. API acceptance remains partial.
## Receipt draft API continuation — 2026-12-19

- Added hospital-scoped receipt list/create and detail/update routes; create is idempotent and draft-only.
- API regressions cover authentication, missing Finance grants, cross-hospital isolation, replay/conflict, list filters, detail/edit, invalid and forbidden fields, and audit visibility.
- YAML parsing and static route/schema presence passed. Generated schema parity is not asserted here. Runtime result is to be recorded from the focused PostgreSQL command below.

### Final result addendum (2026-12-19)

The PostgreSQL-backed API and database regression run completed **13/13 selected tests passed** against the task-created disposable loopback cluster at `127.0.0.1:55440`. This supersedes the preceding pending-result note. It is scoped coverage, not complete Finance acceptance.

## Payment and Contra Voucher Draft Capture (2026-12-19)

- Payment draft capture is implemented at `/api/v1/finance/payment-vouchers/` and `/api/v1/finance/payment-vouchers/{voucher_id}/`; Contra draft capture is implemented at `/api/v1/finance/contra-vouchers/` and `/api/v1/finance/contra-vouchers/{voucher_id}/`. List/create and detail/PATCH use existing Finance workspace grants, hospital scope, paginated listing, audit history, and create idempotency. OpenAPI paths and schemas are present.
- Both resources are DRAFT-only. Payment records capture payee, date, positive INR Decimal(18,2), optional active same-hospital Procurement Supplier and Finance cost centre, and an existing payroll-compatible mode descriptor. Contra records capture date, positive INR Decimal(18,2), and either both unassigned bank references or two distinct active same-hospital registered bank accounts. The latter do not create a cash account taxonomy or imply an executed bank transfer.
- Finance migration `0012_payment_contra_voucher_drafts.py` adds the tables, check constraints, indexes, protected foreign keys, and PostgreSQL guards against status/currency/lifecycle changes, deletion, and invalid cross-hospital references. It depends on Finance `0011_receipt_voucher_drafts` and Procurement `0003_purchasereturnline_inventory_batch_id_and_more`. Migration drift check found no model changes missing from migrations. The migration was exercised only through pytest migrations against the disposable loopback PostgreSQL test database; no shared database was accessed.
- Backend: `python -m pytest apps/finance/tests.py -k 'payment_voucher or contra_voucher or receipt_voucher' --basetemp 'C:\Users\black\AppData\Local\Temp\nextcare-finance-voucher-combined-20261219' --tb=short -q` from `backend`, using `..\.venv\Scripts\python.exe` and `config.settings.test` with `DATABASE_URL` targeting `127.0.0.1:55441`: **38 passed, 55 deselected in 545.46s**. Separate Contra run: **13 passed, 80 deselected in 302.62s**.
- Frontend: the four focused Payment, Contra, Receipt, and accounting workspace suites passed **19/19**. Scoped ESLint and Prettier passed. OpenAPI YAML parsed (754 paths). Django system check and `makemigrations finance --check --dry-run` passed; scoped Ruff passed using the repository `.venv`; `git diff --check` passed.
- No workflow for submit, approval, journal generation/posting, GL integration, payment execution, bank transfer, attachments, cash accounts, or policy-derived mappings was added. Finance remains PARTIAL and is not accepted/release-ready. Voucher numbering, approval/role matrix, payment policy, account taxonomy/mappings, period assignment, evidence/retention requirements, and eligible contra/payment classifications remain POLICY_PENDING.
- No dependencies were installed, no Git write operation was run, and no application runtime was started for this work. Preserve all existing user and developer changes.
