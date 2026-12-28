# FR-FIN API Documentation

All routes are mounted under `/api/v1/finance/`. They require authentication and an active Finance workspace grant. Resource reads and writes resolve hospital scope from that grant; no client-supplied hospital identifier is accepted. Server authorization is enforced with `PortalPermission`.

**Current worktree update (based on HEAD `ad5a9ed`, 2026-12-19):** a department revenue/expense endpoint and matching OpenAPI path were added. This is a policy-limited report, not full departmental accounting. There are still no API routes for vouchers, AR/AP, supplier invoices, expenses/petty cash, cash flow or Finance tax reports because those workflows are not implemented. See [`FIN_CODE_LEVEL_INSPECTION_REPORT.md`](../intern-3/FIN_CODE_LEVEL_INSPECTION_REPORT.md) for the broader requirement status.

Responses use the NextCare API envelope. List endpoints use page-number pagination with `page` and `page_size` (maximum 100). Invalid filters and state transitions return validation errors; unauthorized requests return 401/403; cross-hospital or missing resources are returned as not found. Database exceptions are not exposed as API messages.

| Path | Methods | Required FR-FIN permission | Query/body notes |
|---|---|---|---|
| `/accounts/` | GET, POST | `account:view`, `account:configure` | GET: `search`, `account_type`, `is_active`, paging. POST: code, name, type, optional classification/description/normal balance/parent/postable. |
| `/accounts/{account_id}/` | GET, PATCH | `account:view`, `account:configure` | PATCH: name, description, classification, normal balance, active and postable lifecycle. Protected metadata cannot be changed after journal activity. |
| `/cost-centres/` | GET, POST | `cost_centre:view`, `cost_centre:configure` | GET: `search`, `is_active`, paging. POST: code, name, optional description and same-hospital department. |
| `/cost-centres/{cost_centre_id}/` | GET, PATCH | `cost_centre:view`, `cost_centre:configure` | Update is soft lifecycle/configuration only; delete is not supported. |
| `/posting-mappings/` | GET, PUT | `account:view`, `account:configure` | Configured source/component account pairs; hospital scoped and fail closed when mappings are missing. |
| `/fiscal-years/` | GET, POST | `period:view`, `period:configure` | GET paginated. POST requires unique name and `starts_on < ends_on`; overlap is rejected under hospital lock. |
| `/fiscal-years/{fiscal_year_id}/` | GET | `period:view` | Hospital scoped. |
| `/fiscal-years/{fiscal_year_id}/close/` | POST | `period:configure` | Refuses open overlapping periods and unresolved draft/submitted/approved journals; close is audited. |
| `/periods/` | GET, POST | `period:view`, `period:configure` | GET filters `fiscal_year_id`, `status`, `from`, `to`. POST requires an open same-hospital FY, in-range dates and no overlap (including legacy unlinked periods). |
| `/periods/{period_id}/` | GET, PATCH | `period:view`, `period:configure` | PATCH only for open periods without journal entries; requires open same-hospital FY and non-overlapping boundaries. Closed periods cannot be reopened through this API. |
| `/periods/{period_id}/close/` | POST | `period:configure` | Refuses unresolved journals; records close actor/time and audit. |
| `/journal-entries/` | GET, POST | `journal_entry:view`, `journal_entry:create` | GET: search, status, period/FY, date range and paging. POST creates a draft with at least two valid Decimal lines. |
| `/journal-entries/{entry_id}/` | GET, PATCH | `journal_entry:view`, `journal_entry:update` | PATCH replaces permitted draft header/line content only. Posted/submitted content is frozen. |
| `/journal-entries/{entry_id}/submit/` | POST | `journal_entry:submit` | Requires balanced lines, active postable same-hospital accounts and open period/FY. |
| `/journal-entries/{entry_id}/approve/` | POST | `journal_entry:approve` | Creator and submitter cannot approve. |
| `/journal-entries/{entry_id}/reject/` | POST | `journal_entry:reject` | Requires nonempty `reason`; maker-checker separation applies. Rejected journals cannot post. |
| `/journal-entries/{entry_id}/post/` | POST | `journal_entry:release` | Manual journals must be approved. System integrations use a separate internal path with validations and idempotency. |
| `/journal-entries/{entry_id}/reverse/` | POST | `journal_entry:reverse` | Requires `period_id`, `reversal_date`, and `reason`; creates a linked opposite draft in an open period. Approval/posting is still required. |
| `/journal-entries/{entry_id}/attachments/` | GET, POST | `journal_attachment:view`, `journal_attachment:create` | Multipart PDF/PNG/JPEG/DOCX upload, maximum 10 MiB. Files are private, append-only and quarantined. Metadata only is returned until a configured scanner marks a file safe. |
| `/journal-attachments/{attachment_id}/download/` | GET | `journal_attachment:view` | Hospital scoped; only scanner-cleared files download, with attachment disposition, `nosniff` and `private, no-store` headers. No direct media URL or delete endpoint exists. |
| `/ledger/{account_id}/` | GET | `report:view` | `period_id`, `fiscal_year_id`, `from`, `to`, `journal_reference`, paging. Posted lines only; returns opening, running and closing balances. |
| `/trial-balance/` | GET | `report:view` | `period_id`, `fiscal_year_id`, dates, account type. Reports totals and difference without adjustment. |
| `/trial-balance/export/` | GET | `report:export` | Same filters; CSV download. Export is separately permission gated. |
| `/dashboard/` | GET | `report:view` | Date, period and FY filters. Financial amounts derive from posted lines. Unsupported cash/AR/AP/invoice measures are `null` and listed unavailable. |
| `/reports/profit-and-loss/` | GET | `report:view` | Date, period and FY filters; posted revenue/expense movements only; response explicitly marks incomplete opening balances. |
| `/reports/balance-sheet/` | GET | `report:view` | `to`/as-of date, period and FY; posted asset/liability/equity movements; response marks incomplete opening balances. |
| `/reports/department-revenue-expense/` | GET | `report:view` | `from`, `to`, `period_id`, `fiscal_year_id`, optional same-hospital `department_id`. Posted revenue and expense movement grouped by explicit cost-centre department link; reports unlinked values as unattributed and remains incomplete pending allocation policy. |
| `/audit-history/` | GET | `report:view` | `action`, `resource_type`, paging. FR-FIN audit events are restricted to Finance records in the active hospital. |
| `/bank-accounts/` | GET, POST | `bank_account:view`, `bank_account:configure` | Hospital-scoped bank references linked to active postable Finance accounts; only masked references are accepted. `statement_debit_journal_side` remains blank until the hospital approves its CSV direction convention. |
| `/bank-accounts/{bank_account_id}/` | GET, PATCH | `bank_account:view`, `bank_account:configure` | Ledger mapping cannot change after statement history exists. Direction is `debit`, `credit`, or blank (unconfigured); it can change only before any statement line is matched or reconciled. |
| `/bank-accounts/{bank_account_id}/statement-imports/` | GET, POST | `bank_statement:view`, `bank_statement:create` | Multipart CSV upload (UTF-8, max 5 MiB/5,000 rows; `date,reference,description,debit,credit`). Exact file replays are idempotent. Identical rows in one file remain separate because the format has no guaranteed unique transaction ID. Import does not create journals. |
| `/bank-statement-lines/` | GET | `bank_statement:view` | Optional bank account/status/date filters; imported statement rows are hospital-scoped. |
| `/bank-statement-lines/{statement_line_id}/match/` | POST | `bank_statement:approve` | Requires `journal_line_id`; only exact date/amount posted lines for the configured ledger account and approved direction mapping are matchable. Blank mappings fail closed. |
| `/bank-statement-lines/{statement_line_id}/reconcile/` | POST | `bank_statement:release` | Requires a non-empty reason; only manually matched rows can be reconciled. Reconciled rows are immutable. |
| `/payroll-batches/{batch_id}/post/` | POST | `journal_entry:release` | Existing PRL accounting batch path; requires configured mappings and is idempotent. |

## Workflow and data rules

- Statement debit-to-journal-side mapping defaults blank. The hospital must approve its CSV convention and an authorized Finance configurator must set the mapping before matching. It may be changed after import while no rows have been matched; once a row is matched or reconciled, the direction is immutable.

- Manual journal state flow: `draft → submitted → approved → posted`; alternate `submitted → rejected`. State changes are permission-checked on the server and transactionally audited.
- Debits and credits use `DecimalField(18,2)`. Each line must have exactly one positive side. Posting requires a balanced journal, open period and open fiscal year.
- Posted headers and lines are protected by PostgreSQL triggers in migration 0004. Migration 0006 adds same-hospital database checks for journal accounts and optional cost-centre references. These migrations have not been applied in this worktree.
- Journal attachment bytes use a private random storage path, MIME/extension and magic-byte validation, a 10 MiB limit, SHA-256 metadata, append-only database trigger and authorized download view. Files are never exposed through `/media/`; Docker `api-web` and `celery-worker` share a persistent private media volume. `FINANCE_ATTACHMENT_SCANNER` defaults blank. Uploads stay quarantined and cannot be downloaded until an importable adapter, called with `(binary_file, attachment)`, returns `"clean"` or `"infected"`. No retention or deletion policy is assumed.
- Fiscal-year, account metadata and cost-centre schema changes are in migrations 0005–0007; none has been applied.
- The checked-in OpenAPI paths are a static contract snapshot. New/modified Finance paths and schemas have been added there; validate generated/runtime schemas only in an approved isolated application environment.

## Deliberately unavailable APIs

No voucher, AR/AP, supplier, expense, petty-cash, cash-flow, department-summary or tax endpoints are advertised as live. Bank statement CSV import and manual match/reconciliation are implemented; direct bank connectivity and automatic matching are not. Other workflows depend on source ownership, mappings and/or hospital policy. Finance will not create duplicate BIL/PAY/PRO transactions or claim tax compliance without those decisions.
## Receipt draft continuation � 2026-12-19

Finance now supports hospital-scoped receipt draft create/list/detail/edit with audit and idempotency. API paths: GET/POST `/api/v1/finance/receipt-vouchers/`, GET/PATCH `/api/v1/finance/receipt-vouchers/{voucher_id}/`. Create uses `journal_entry:create` plus `Idempotency-Key`; reads use `journal_entry:view`; edit uses `journal_entry:update`. Only DRAFT capture is available: no voucher numbering, source integration, accounts/period, attachments, submit, approval, cancellation, journal creation or posting. The UI clearly identifies this as non-posting draft capture.

## Payment and Contra Voucher Draft Capture (2026-12-19)

- Payment draft capture is implemented at `/api/v1/finance/payment-vouchers/` and `/api/v1/finance/payment-vouchers/{voucher_id}/`; Contra draft capture is implemented at `/api/v1/finance/contra-vouchers/` and `/api/v1/finance/contra-vouchers/{voucher_id}/`. List/create and detail/PATCH use existing Finance workspace grants, hospital scope, paginated listing, audit history, and create idempotency. OpenAPI paths and schemas are present.
- Both resources are DRAFT-only. Payment records capture payee, date, positive INR Decimal(18,2), optional active same-hospital Procurement Supplier and Finance cost centre, and an existing payroll-compatible mode descriptor. Contra records capture date, positive INR Decimal(18,2), and either both unassigned bank references or two distinct active same-hospital registered bank accounts. The latter do not create a cash account taxonomy or imply an executed bank transfer.
- Finance migration `0012_payment_contra_voucher_drafts.py` adds the tables, check constraints, indexes, protected foreign keys, and PostgreSQL guards against status/currency/lifecycle changes, deletion, and invalid cross-hospital references. It depends on Finance `0011_receipt_voucher_drafts` and Procurement `0003_purchasereturnline_inventory_batch_id_and_more`. Migration drift check found no model changes missing from migrations. The migration was exercised only through pytest migrations against the disposable loopback PostgreSQL test database; no shared database was accessed.
- Backend: `python -m pytest apps/finance/tests.py -k 'payment_voucher or contra_voucher or receipt_voucher' --basetemp 'C:\Users\black\AppData\Local\Temp\nextcare-finance-voucher-combined-20261219' --tb=short -q` from `backend`, using `..\.venv\Scripts\python.exe` and `config.settings.test` with `DATABASE_URL` targeting `127.0.0.1:55441`: **38 passed, 55 deselected in 545.46s**. Separate Contra run: **13 passed, 80 deselected in 302.62s**.
- Frontend: the four focused Payment, Contra, Receipt, and accounting workspace suites passed **19/19**. Scoped ESLint and Prettier passed. OpenAPI YAML parsed (754 paths). Django system check and `makemigrations finance --check --dry-run` passed; scoped Ruff passed using the repository `.venv`; `git diff --check` passed.
- No workflow for submit, approval, journal generation/posting, GL integration, payment execution, bank transfer, attachments, cash accounts, or policy-derived mappings was added. Finance remains PARTIAL and is not accepted/release-ready. Voucher numbering, approval/role matrix, payment policy, account taxonomy/mappings, period assignment, evidence/retention requirements, and eligible contra/payment classifications remain POLICY_PENDING.
- No dependencies were installed, no Git write operation was run, and no application runtime was started for this work. Preserve all existing user and developer changes.

## Current worktree addendum - expense draft capture

The dated historical statement above predates the current worktree changes and does not describe the current endpoint inventory. Finance now has draft-only expense capture at GET/POST /api/v1/finance/expenses/ and GET/PATCH /api/v1/finance/expenses/{expense_id}/. List/detail/update require journal_entry:view / journal_entry:update; create requires journal_entry:create and Idempotency-Key. Records are hospital-scoped, paginated, audited, positive INR amounts; an optional active same-hospital cost centre may be supplied. The API intentionally does not accept account, tax, period, approval, payment, or journal fields and does not classify, approve, pay, or post an expense. Migration 0013_finance_expense_drafts.py is untracked and unapplied. Database-backed verification remains blocked until an approved disposable PostgreSQL target is established. This addendum documents the worktree only; it is not a deployment or acceptance statement.
