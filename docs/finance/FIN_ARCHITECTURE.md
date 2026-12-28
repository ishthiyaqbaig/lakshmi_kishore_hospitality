# FR-FIN architecture

FR-FIN is a Django application at `backend/apps/finance`; its API is registered under `/api/v1/finance/`. It uses the existing NextCare IAM finance workspace, `PortalPermission`, hospital scope resolution, audit event service, and standard success envelope/pagination. Its React workspace is the Finance accounting panel in `frontend/src/features/payments/FinanceJournalPanel.tsx`, mounted by `FinanceWorkspace.tsx`.

## Ledger data

`FinanceAccount` and `FinancialPeriod` are hospital scoped. `JournalEntry` owns posted/draft status and source identity. `JournalLine` stores debit and credit as fixed precision decimals. Posting locks records, verifies open-period membership, active postable same-hospital accounts, and equal positive totals, then records audit history. Model guards and database protections preserve posted records. Reports select only posted lines.

`FinancePostingMapping` is a hospital-configured source/component debit-credit pair. It contains no global account defaults. Payroll and INS/GOV consumers require explicit active mappings and preserve stable source references for replay safety.

`FinanceVoucher` stores manually entered receipt/payment/contra records with a hospital-unique voucher number. Posting requires selected same-hospital active accounts and an open period, creates one source-referenced journal, and persists the link in one transaction. It does not allocate Billing invoices or alter collection/payment source records.

## Phase 3 subledgers

`DebtorAccount`, `ReceivableInvoice`, `PayableInvoice`, `SubledgerInvoiceLine`, and `SubledgerAllocation` are Finance-owned records scoped through the hospital invoice parent. Supplier invoices refer to the existing `procurement.Supplier` record; Finance does not create a second supplier master. Manual invoices carry `source_system=manual_demo` unless an explicit source reference is recorded. Line totals are rounded to INR paise and must match the invoice total; tax and PO/GRN matching are not inferred. AR/AP posting requires active `FR-FIN/ar_invoice` or `FR-FIN/ap_invoice` mappings and an open period; journals are posted through the existing service. Allocations require a posted receipt/payment voucher using the mapped control account, lock voucher then invoice rows, cap both balances, and require a hospital-unique idempotency key. Reversal locks the same records, keeps the voucher journal immutable, stores a reason, and exposes the resultant unapplied control-account balance in reconciliation.

The endpoints are `/api/v1/finance/subledger/{resource}/`; each resource/action is checked by the backend against a distinct FR-FIN IAM permission after the Finance workspace grant. Invoice creators are blocked from approving or posting their own invoice; approval/rejection reasons are audited. The Finance panel includes invoice lines, filtering/pagination, detail/history, party statements, allocation history, unallocated vouchers, ageing and mapped-control-account reconciliation. Ageing is calculated by due date at the requested date. Billing has no approved AR contract and Procurement's AP consumer contract remains explicitly deferred, so no source-side data is consumed or acknowledged.

## Boundaries

Billing, Payments, Procurement, Payroll, Insurance and Government Schemes remain source owners. Finance does not create their invoices, claims, settlements, orders or payroll runs. Integration code belongs in Finance and only consumes persisted contracts. Procurement currently advertises a pending AP event but explicitly defers the authorized Finance consumer; a future consumer must require the approved contract configuration, mappings, period, idempotency, and source acknowledgment contract.

## Data limitations

There are no expense, petty-cash, cost-centre, bank-reconciliation, tax, or cash-flow models. Supplier document uploads, draft invoice editing, configurable line-level tax, posted invoice cancellation, and integration consumers are not implemented. Account records lack specialized approved current/noncurrent, cash/bank, direct/operating, and control-account classifications; reconciliation therefore uses the explicit AR/AP posting mappings and discloses the selected account. Reports do not infer account classifications.
