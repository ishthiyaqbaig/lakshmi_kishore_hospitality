# Finance Policy Dependencies

**Status date:** 2026-12-18
**Repository baseline:** `integration/full-stack-44-modules` at `146260185386461fb0d039c95f856ecb8ad63ed8`
**Decision status:** All seven required accounting policy decisions are `POLICY_PENDING`. No production defaults are inferred.

| Decision | Why it is required | Dependent features | Expected configuration / implementation point | Approval and unblock evidence |
|---|---|---|---|---|
| Fiscal-year start/end | Defines year boundaries, period generation and year-end close | Fiscal year setup, period generation, reports grouped by fiscal year, closing | Hospital-scoped `FiscalYear` records through the Finance API; no global guessed default | Finance owner provides signed calendar dates and confirms first year; record approved schedule |
| COA taxonomy and mappings | Controls classification, journal accounts, bank/payment/payroll/settlement postings and statements | COA production setup, source integrations, statement classifications and report line mappings | Hospital-scoped `FinanceAccount` and explicit source mapping configuration | Finance owner approves account codes, names, types, parent structure, normal-balance and source mappings |
| Opening balances and effective date | Needed for accurate starting and ending balances and complete financial statements | Cash/bank, AR/AP, GL opening, Balance Sheet, Cash Flow, reconciliation and comparative reports | Controlled Finance opening-balance journal/import using approved effective date and accounts | Finance owner supplies signed, reconciled opening trial balance and effective date; verify balanced import |
| Bank CSV debit/credit semantics per bank/format | CSV columns have bank-specific meaning; wrong direction reverses matching and accounting | Statement import, automatic matching, reconciliation status and bank balances | Explicit statement direction configuration per bank/format; existing blank setting remains fail-closed | Finance owner plus bank-format owner approve sample files, column meaning and expected sign tests |
| Tax jurisdiction, rates, basis and account mappings | Determines tax calculation/reporting obligations and posting | Tax reporting, supplier invoice tax, patient invoice tax adjustments and statutory exports | Versioned, effective-dated tax configuration after jurisdiction/legal review | Finance and Legal approve jurisdiction, registrations, rates, inclusive/exclusive basis, rounding and accounts |
| Finance ownership and approval roles | Required to assign journal maker/checker/poster, adjustments, period close and bank reconciliation | Role-based API permissions, approval workflow, close, adjustments, reconciliation signoff | Existing permission/grant and Finance role enforcement; avoid defaulting to broad admin | Hospital appoints Finance owner and role matrix with separation-of-duties rules and authorized grants |
| Cash-flow classifications | Maps ledger accounts and movements to operating/investing/financing sections | Cash Flow statement and related exports | Configurable account classification mapping and report service | Finance owner approves classification rules, treatment of transfers and opening/closing cash reconciliation |

## Current fail-closed behavior

- Bank direction mapping is unset by default; importing ambiguous bank movements for accounting reconciliation remains blocked.
- Cash Flow and statutory tax reporting are not implemented as active reports.
- Statements that lack opening balances remain provisional and clearly incomplete; the dashboard does not substitute fake zero balances for unavailable AR/AP/cash/invoice metrics.
- Supplier/payroll/settlement source mappings must be explicit and tenant-scoped before posting.
- Finance approval configuration must preserve maker-checker separation; policy-dependent authority is not inferred from frontend visibility.

## Dependency evidence needed before activation

Store each approval in a versioned policy record or controlled configuration with approver, effective date, source document, and tests for both accepted and rejected inputs. Add synthetic examples and expected reconciliations. Do not activate production posting/reporting merely because a configuration field has a value; record the approving authority and retain an audit trail.
