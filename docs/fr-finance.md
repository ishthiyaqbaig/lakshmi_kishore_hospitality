# FR-FIN — Finance and Accounting backend

FR-FIN adds a hospital-scoped chart of accounts, explicit financial periods, draft and posted journal entries, the general ledger and trial balance. Monetary values use `DecimalField(18, 2)`. Account codes and financial-period dates are configured by authorized staff; no chart, opening balances, tariff mappings, or accounting defaults are seeded.

## APIs

All routes require an authenticated finance workspace grant and the listed FR-FIN IAM permission. Hospital scope is resolved from the active grant and every queried ledger record is constrained to that hospital.

| Route | Methods | Permission |
|---|---|---|
| `/api/v1/finance/accounts/` | GET, POST | `account:view`, `account:configure` |
| `/api/v1/finance/posting-mappings/` | GET, PUT | `account:view`, `account:configure` |
| `/api/v1/finance/periods/` | GET, POST | `period:view`, `period:configure` |
| `/api/v1/finance/periods/{period_id}/close/` | POST | `period:configure` |
| `/api/v1/finance/journal-entries/` | GET, POST | `journal_entry:view`, `journal_entry:create` |
| `/api/v1/finance/journal-entries/{entry_id}/` | PATCH | `journal_entry:update` (drafts only) |
| `/api/v1/finance/journal-entries/{entry_id}/post/` | POST | `journal_entry:approve` |
| `/api/v1/finance/journal-entries/{entry_id}/reverse/` | POST | `journal_entry:approve` |
| `/api/v1/finance/ledger/{account_id}/` | GET | `report:view` |
| `/api/v1/finance/trial-balance/` | GET | `report:view` |
| `/api/v1/finance/dashboard/` | GET | `report:view` |
| `/api/v1/finance/vouchers/` | GET, POST | `voucher:view`, `voucher:create` |
| `/api/v1/finance/vouchers/{voucher_id}/post/` | POST | `journal_entry:approve` |
| `/api/v1/finance/reports/profit-loss/` | GET | `report:view` |
| `/api/v1/finance/reports/balance-sheet/` | GET | `report:view` |
| `/api/v1/finance/payroll-batches/{batch_id}/post/` | POST | `journal_entry:approve` |

Draft journal entries can be corrected before posting. Journal posting is atomic, requires at least two lines with exactly one positive debit or credit per line, validates active postable same-hospital accounts, and requires equal positive debit and credit totals in an open period. Posted entries and lines are immutable through model protections and PostgreSQL triggers. Audit events are written in the same transaction. Source-system/reference uniqueness and row locks protect retry and duplicate posting.

Receipt, payment and contra vouchers are manually recorded with hospital-unique voucher numbers and explicit account pairs. Posting creates and links a balanced journal. Contra requires two asset accounts; receipt debits an asset account; payment credits an asset account. Source-owned Billing invoices or Payments are not allocated or changed by these manual vouchers.

The dashboard derives posted revenue, posted expenses, net income, recent journals, and financial periods from the hospital's persisted Finance ledger. Outstanding receivables and payables are calculated from posted Finance invoices less active allocations; unallocated vouchers are excluded from these invoice-balance figures and appear in reconciliation reports. Cash/bank totals remain unavailable until approved cash/bank account classifications exist. A local synthetic demo hospital is identified explicitly in the dashboard response.

The general ledger accepts `period_id`, `from_date`, `to_date`, and standard page parameters. It returns a signed opening balance from earlier posted entries and a running balance for each page. Trial balance accepts the same period/date filters and reports period movement totals plus a debit/credit balanced flag. The P&L groups posted revenue and expense account types; the balance sheet groups posted asset, liability and equity types as of `as_of_date`. Neither statement invents missing subtypes, opening balances, current/non-current categories or retained earnings.

## Integration boundaries and pending configuration

- **Payroll:** consumes the documented immutable `PayrollAccountingBatch` emitted by FR-PRL. New payroll batches contain mapping keys, not embedded account codes. FR-FIN operators configure hospital-scoped debit/credit account pairs at `/posting-mappings/` for each payroll component. Posting requires active, postable accounts and exactly one open FR-FIN period to contain the batch date. It fails closed otherwise. Payroll has no hospital foreign key; the consumer therefore refuses posting unless exactly one active hospital exists.
- **INS/GOV settlements:** `ins.claim.settled.v1` and `gov.claim.settled.v1` have durable FR-FIN consumers. Each nonzero settlement, withholding, and disallowance component requires a hospital-scoped mapping; missing configuration leaves the outbox event pending and retryable. FR-FIN mappings explicitly select debit and credit accounts; no codes or default accounting entries are seeded.
- **Billing and payments/refunds:** no approved accounting event/ledger mapping for invoice finalization, collections, refunds, or reversals was found in the committed contracts. These are not auto-posted. An owner-approved source contract and account mapping are required.
- **Assets:** the committed asset workflow exposes a `finance_posting_reference` but no approved journal amount/line contract. No asset journal is fabricated.
- **Procurement/AP:** Procurement exposes a verified `AccountsPayableHandoff` and `procurement.ap_invoice_ready.v1`, but its contract documents no approved FR-FIN AP consumer and gates acknowledgment on `SystemConfiguration` approval. FIN does not consume or post it until that owner-approved contract and configured account treatment are available.
- No opening balances, numbering convention, period cadence, close/reopen policy, reporting basis, account mapping, or approval-role assignment is supplied by this implementation. API permissions are registered in the IAM permission catalog; demo role grants are read-only for the existing Accountant role. Write/post grants must be explicitly assigned through IAM governance.

## Local synthetic demo

See [`fr-finance-demo.md`](fr-finance-demo.md) for the explicit local-only database and seed procedure. The demo uses fictional records and a dedicated non-superuser Finance login; it does not configure production chart mappings or create missing subledger workflows.

The original ERP DOCX and a detailed FR-FIN specification were not present in the inspected checkout. This document describes implemented backend behavior and dependencies found in committed `README.md`, `docs/fr-payroll.md`, `docs/fr-assets.md`, and OpenAPI contracts; it does not claim complete ERP acceptance.

See [`finance/FIN_REQUIREMENT_TRACEABILITY.md`](finance/FIN_REQUIREMENT_TRACEABILITY.md), [`finance/FIN_API_REFERENCE.md`](finance/FIN_API_REFERENCE.md), and the related architecture, workflows, integration, policy, and test report documents for the full current status.
