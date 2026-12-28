# Finance Implementation Dependency Register

**Baseline:** `integration/full-stack-44-modules` at `5a6f97406a32ab153fccfeaa9912400912c36c83`.
**Status rule:** No owner names or approvals are inferred. A dependency remains pending until the named owner role supplies the evidence listed below.

| ID | Dependency | Required evidence or decision | Owner role | Status | Impact |
|---|---|---|---|---|---|
| FIN-DEP-01 | Chart of Accounts | Signed account taxonomy, code/name rules, account types, normal balances, hierarchy and source mappings | Finance owner | PENDING | Production COA, journal mapping and authoritative statements |
| FIN-DEP-02 | Fiscal year and periods | Approved fiscal start/end, period cadence, effective year and close dates | Finance owner | PENDING | Fiscal-year setup, period generation and fiscal reports |
| FIN-DEP-03 | Opening balances | Verified opening-balance source, effective date and reconciliation/sign-off | Finance owner | PENDING | Complete ledger balances, Balance Sheet and cash/bank dashboard totals |
| FIN-DEP-04 | Cost-centre/department policy | Approved department/cost-centre structure and rules for required attribution | Finance owner | PENDING | Department reports and transaction attribution |
| FIN-DEP-05 | Bank statement convention | Per-bank/per-file debit and credit meanings, date/amount/reference columns and sample approved synthetic file | Finance owner / bank operations owner | PENDING | Safe import matching and reconciliation |
| FIN-DEP-06 | Tax rules | Jurisdiction, categories, rates, basis, effective dates, exemptions, accounts and reporting periods | Finance and Legal owners | PENDING | Tax calculation and reports; tax-related invoice/AP postings |
| FIN-DEP-07 | Finance permissions | Approved preparer, submitter, approver, poster, reverser, expense and bank-reconciliation permission grants; maker-checker separation | IAM and Finance owners | PENDING | All write/action endpoints and frontend actions. Dedicated expense-category and expense-evidence catalog permissions exist; hospital role grants remain unreviewed. |
| FIN-DEP-08 | System-posting trust boundary | Threat model and approved database-role, application and trigger authorization design | Security and Database owners | PENDING | Payroll and settlement system-generated journals |
| FIN-DEP-09 | Billing accounting event | Stable invoice/adjustment IDs, hospital, lifecycle, amounts, dates, cancellation/credit/debit semantics, idempotency and acknowledgement | Billing and Finance owners | VERIFY | AR recognition, revenue accounting and reconciliation |
| FIN-DEP-10 | Payments accounting event | Payment/refund identity, allocation, partial/multiple payment, status, timestamps, currency, reversal, retries and acknowledgement | Payments and Finance owners | VERIFY | Collections, AR allocation and refund accounting |
| FIN-DEP-11 | Procurement AP handoff | Supplier invoice/PO/GRN identity, tax/return treatment, posting date, duplicate rules and acknowledgement only after posted journal verification | Procurement and Finance owners | VERIFY | AP and supplier-invoice accounting |
| FIN-DEP-12 | Payroll accounting batch | Hospital attribution for legacy/null batches, batch identity, mapped components, effective date, retries and final acknowledgement | Payroll/HR and Finance owners | VERIFY | Salary payable and payroll journal posting |
| FIN-DEP-13 | Financial statement rules | Approved account-to-line mapping, statement basis, cash-flow categories, opening balance use and reconciliation sign-off | Finance owner | PENDING | P&L, Balance Sheet, Cash Flow and official report designation |
| FIN-DEP-14 | Period close and adjustments | Close checklist, pending-draft handling, adjustment approval, authorized roles and explicit reopen rules | Finance owner | PENDING | Closing controls, adjustment approval and reopening |
| FIN-DEP-15 | Expense workflow | Approved category/source, GL account mapping, cost-centre rule, approval authority, reimbursement/payout linkage and cancellation | Finance owner | PENDING | Classification, approval, payout, posting and reporting. Category master and category assignment on new drafts exist; role grants and downstream workflow decisions remain pending. |
| FIN-DEP-16 | Petty cash | Custodian roles, approved opening balances, transaction evidence, replenishment, count/reconciliation and approval rules | Finance owner | PENDING | Petty-cash configuration, balances and movements |
| FIN-DEP-17 | Voucher lifecycle | Numbering, fields, submit/approve/reject/post/cancel transitions, evidence and role matrix for receipt/payment/contra | Finance owner | PENDING | Draft vouchers remain capture-only; no journal or payment execution |
| FIN-DEP-18 | Private financial documents | Deployed private storage access/isolation, scanner configuration and runtime evidence, backup/restore, retention/deletion policy, download authorization and audit review | Security, Database, Finance and Release owners | PENDING | Journal/expense/supplier supporting documents remain release-blocked pending storage and retention verification; upload fails closed while scanner is unavailable. |
| FIN-DEP-19 | Migration/deployment history | Per-environment applied migration evidence, branch target, ownership and approved release sequence for Finance 0011/0012 and Payroll 0002 | Database and Release owners | PENDING | Any migration reconciliation, deployment or database-backed acceptance |
| FIN-DEP-20 | Monetary precision convention | Resolve project handover `NUMERIC(14,2)` convention versus existing Finance `DecimalField(18,2)` and confirm allowable maximum amounts and migration compatibility | Finance and Database/Release owners | PENDING | Money-field schema, request validation and migration safety; no precision change should be inferred |
| FIN-DEP-21 | Module ownership and integration authority | Project lead confirmation of current FR-FIN owner/RACI, target branch and shared-contract integration owner; the Intern allocation and ERP implementation handover assign Finance differently | Project lead / Release owner | PENDING | Shared OpenAPI, IAM, migrations and cross-module changes; current Intern 3 instruction authorizes scoped work in this checkout but does not resolve team-wide ownership |
| FIN-DEP-22 | Inventory and Asset accounting events | Approved inventory/asset source event with stable source identity, hospital, valuation/amount, effective and posting dates, cost-centre dimensions, correction/reversal behavior, idempotency, retry and verified journal acknowledgement | Inventory/Asset and Finance owners | PENDING | Inventory consumption, asset acquisition/disposal/depreciation accounting and related financial reports; no values or journal mappings may be fabricated |
| FIN-DEP-23 | Expense type source identities | Stable same-hospital supplier, employee, petty-cash-fund and advance-request identifiers, lifecycle/active rules and correction semantics | Procurement, HR, Finance and Payments owners | PENDING | Type-specific validation; no source ID may be inferred from payee text |
| FIN-DEP-24 | Expense evidence-kind and advance settlement semantics | Controlled evidence-kind list, multiplicity, whether advance submission precedes settlement or only final close requires settlement evidence, and approved petty-cash exception representation | Finance owner | PENDING | Per-type evidence gate and expense submission |
| FIN-DEP-25 | Expense duplicate resolution | Normalize supplier invoice and employee claim keys; decide warning versus hard block, reviewer permission, override reason and audit retention | Finance, Procurement and HR owners | PENDING | Duplicate prevention without blocking legitimate corrected/reissued documents |
| FIN-DEP-26 | Expense submit/review authority | Submitter/reviewer roles, maker-checker separation, return/reject reason requirements, escalation roles and delegated approval limits; no thresholds supplied | Finance and IAM owners | PENDING | Submit, review, return, reject and approval authorization |
| FIN-DEP-27 | Expense budget and attribution gate | Authoritative budget source/period, available-balance formula, department/cost-centre mapping, over-budget escalation and override authority | Finance, Budget and Administration owners | PENDING | Budget checks, department reporting and controlled overrides |

## Safe behavior while dependencies are pending

- Preserve the existing COA, journals, ledger, period, bank, report and voucher-draft implementations.
- Keep unapproved account mapping, tax, cash-flow, adjustment, expense approval and voucher posting behavior inactive.
- Keep existing UI unavailable states explicit; do not manufacture totals or records.
- Do not consume Billing notifications as authoritative accounting events.
- Do not acknowledge Procurement or Payroll posting without verifying the resulting same-hospital balanced posted journal.
- Run database-writing tests only against a separately approved disposable PostgreSQL database whose host, port and database name are verified as loopback and disposable for that run.

## Unavailable evidence

The original source files named by the implementation handover are not in this checkout. This register uses the available hospital implementation handover and current repository sources. The allocation PDF provides ownership context but not accounting-policy values. No dependency above is approved by this register.

### Petty cash fund register increment

- Added hospital-scoped fund identifiers (`code`, `name`, `is_active`) with unique same-hospital codes, dedicated view/configure permissions, audited create/update, and deactivate/reactivate controls.
- Added the Finance dashboard workspace and API contract. No balance, custodian, payout, replenishment, count, approval or accounting effect is represented.
- Migrations: Finance `0018_finance_petty_cash_funds.py`; IAM `0005_finance_petty_cash_fund_permissions.py`. Role grants require IAM owner review.
- **FIN-DEP-28 â€” Petty-cash operating policy:** approved custodian identity/role and delegation, fund opening-balance source, float/limits, replenishment and cash-count procedures, exception authority, account mapping and close/reconciliation controls. Pending Finance/IAM owners. The fund register is configuration only until this is approved.
