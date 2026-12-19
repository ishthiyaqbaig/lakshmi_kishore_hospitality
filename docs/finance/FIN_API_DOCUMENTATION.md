# FR-FIN API Documentation

All routes are mounted under `/api/v1/finance/`. They require authentication and an active Finance workspace grant. Resource reads and writes resolve hospital scope from that grant; no client-supplied hospital identifier is accepted. Server authorization is enforced with `PortalPermission`.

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
