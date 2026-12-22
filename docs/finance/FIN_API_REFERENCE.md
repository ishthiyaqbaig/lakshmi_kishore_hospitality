# FR-FIN API reference

All endpoints require an authenticated Finance workspace grant plus the listed FR-FIN permission. Hospital scope comes from the active grant. Standard responses use the NextCare `{data, meta, links}` envelope.

| Method and path | Permission | Behavior |
|---|---|---|
| `GET /api/v1/finance/dashboard/` | `report:view` | Posted-ledger overview; unsupported subledger values include reasons. |
| `GET, POST /api/v1/finance/accounts/` | `account:view`, `account:configure` | List/create accounts. GET supports `search`, `account_type`, `is_active`, `is_postable`, `parent_id`, `ordering`, and shared page parameters. |
| `GET, PATCH /api/v1/finance/accounts/{id}/` | `account:view`, `account:configure` | View; update permitted fields. |
| `GET, PUT /api/v1/finance/posting-mappings/` | `account:view`, `account:configure` | List/upsert explicit hospital account pairs. |
| `GET, POST /api/v1/finance/periods/` | `period:view`, `period:configure` | List/create non-overlapping periods. |
| `POST /api/v1/finance/periods/{id}/close/` | `period:configure` | Close an eligible period. |
| `GET, POST /api/v1/finance/journal-entries/` | `journal_entry:view`, `journal_entry:create` | List/create journal entries; GET supports `status`, `search`, `period_id`, `from_date`, `to_date`, `ordering`, and pagination. |
| `PATCH /api/v1/finance/journal-entries/{id}/` | `journal_entry:update` | Update draft only. |
| `POST /api/v1/finance/journal-entries/{id}/post/` | `journal_entry:approve` | Validate and post a balanced journal. |
| `POST /api/v1/finance/journal-entries/{id}/reverse/` | `journal_entry:approve` | Create and post one linked inverse journal in an explicitly selected open period; requires a reason. |
| `GET, POST /api/v1/finance/vouchers/` | `voucher:view`, `voucher:create` | List/filter by `voucher_type`, `status`, `search`, or create receipt, payment and contra drafts. |
| `POST /api/v1/finance/vouchers/{id}/submit/` | `voucher:submit` | Submit a configured generic receipt, payment, or contra voucher for independent Finance review. |
| `POST /api/v1/finance/vouchers/{id}/approve/` | `voucher_approval:approve` | Approve a submitted voucher. The preparer and submitter cannot approve it. |
| `POST /api/v1/finance/vouchers/{id}/reject/` | `voucher_approval:reject` | Reject a submitted voucher with a required reason. |
| `POST /api/v1/finance/vouchers/{id}/post/` | `voucher_post:approve` | Post a balanced linked journal for an approved voucher. This does not initiate a Payments transfer. |
| `POST /api/v1/finance/{receipt-vouchers,payment-vouchers,contra-vouchers}/{id}/submit/` | `voucher:submit` | Link a specialized draft to the controlled generic voucher lifecycle. Receipt/payment require explicit accounts and all types require an open period. |
| `GET, POST /api/v1/finance/petty-cash-movements/` | `petty_cash_movement:view`, `petty_cash_movement:create` | Record scoped opening, issue, settlement, return, replenishment, cash count, and variance records. Ledger-affecting movement posting requires configured mappings. |
| `POST /api/v1/finance/petty-cash-movements/{id}/submit/` | `petty_cash_movement:submit` | Submit a draft for Department review, then independent Finance approval. |
| `POST /api/v1/finance/petty-cash-movements/{id}/department-approve/` | `petty_cash_department_approval:approve` | Perform first-stage review, separated from preparer and assigned custodian. |
| `POST /api/v1/finance/petty-cash-movements/{id}/approve/`, `/reject/` | `petty_cash_finance_approval:approve`, `:reject` | Complete independent Finance decision. Rejection requires a reason. |
| `POST /api/v1/finance/petty-cash-movements/{id}/post/` | `petty_cash_post:approve` | Post a balanced journal after Finance approval. Poster must differ from preparer and both reviewers. |
| `GET, POST /api/v1/finance/financial-adjustments/` | `financial_adjustment:view`, `financial_adjustment:create` | Link balanced correction journals to immutable posted originals. A correction uses an open period even when the original period is closed. |
| `POST /api/v1/finance/financial-adjustments/{id}/submit/`, `/approve/`, `/reject/`, `/post/` | `financial_adjustment:submit`, `financial_adjustment_approval:approve|reject`, `financial_adjustment_post:approve` | Control adjustment preparation, independent approval, rejection, and separate posting. |
| `GET /api/v1/finance/ledger/{account_id}/` | `report:view` | Posted account activity; optional `period_id`, `from_date`, `to_date`, `page`, `page_size`; includes opening balance and running balance. |
| `GET /api/v1/finance/trial-balance/` | `report:view` | Posted debit/credit movement by account, totals and balanced indicator; optional `period_id`, `from_date`, `to_date`. |
| `GET /api/v1/finance/reports/profit-loss/` | `report:view` | Posted revenue/expense totals; optional `period_id`, `from_date`, `to_date`. |
| `GET /api/v1/finance/reports/balance-sheet/` | `report:view` | Posted asset/liability/equity totals at `as_of_date` (or `to_date`). |
| `POST /api/v1/finance/payroll-batches/{id}/post/` | `journal_entry:approve` | Consume one ready payroll accounting batch through configured mappings. |

Dates use `YYYY-MM-DD`. Invalid date strings or reversed date ranges return validation errors. Unknown/foreign-hospital account or period references are rejected.

The generic voucher API has an audited submit → independent Finance decision → separate journal-posting lifecycle. Specialized receipt, payment, and contra drafts now link into that lifecycle through their respective `/{id}/submit/` routes. Payment execution remains an external Payments dependency. New IAM permission catalog entries are introduced by migration. Production role grants, Finance account mappings, fund/custodian setup, and period configuration remain administrator-controlled deployment dependencies.
