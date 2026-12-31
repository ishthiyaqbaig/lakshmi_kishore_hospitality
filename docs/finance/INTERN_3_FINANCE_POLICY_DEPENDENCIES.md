# Finance policy dependencies

This file separates software capability from decisions that only an authorized hospital owner can make. Technical work can continue with inactive configuration records and synthetic test values in an isolated database. None of the values below may be activated for hospital use based on this report.

## FIN-022 status

**`BLOCKED — PENDING FINANCE OWNER APPROVAL`**

Required owner artifact: documented approval of the canonical FR-FIN policy package, including its source revision, effective date, accountable approver, and the hospital’s accounting control rules. No owner approval was located or inferred.

## Decisions and impact

| Decision needed | Why software needs it | What is safe before approval | Owner input needed |
|---|---|---|---|
| Chart-of-account taxonomy and codes | Reports, source mappings and journals need stable account identity and type. | Build hierarchy/configuration validation; keep mappings unapproved/inactive; reject production posting that requires a missing mapping. | Approved code set, account types, hierarchy, effective dates, control-account treatment, and owner sign-off. |
| Debit/credit mapping by source | Procurement, Billing, Payments, Payroll, Insurance/Government and Inventory transactions must resolve to the right accounts. | Versioned mapping model/API, validation, audit, idempotency and synthetic isolated tests. | Exact per-event debit/credit lines, recognition timing, corrections, reversals, rounding and source owner. |
| Cash-flow classification | A cash-flow statement needs classification of accounts and movements. | Store optional mapping fields and report missing classifications explicitly; do not guess. | Approved operating/investing/financing classification and treatment of transfers, opening cash and unclassified items. |
| Tax rules | Tax amounts depend on jurisdiction and legal treatment. | Governed calculation framework, versioning, validation and tests with clearly synthetic policy fixtures, with inactive proposals. No active calculation or statutory report. | Jurisdiction, tax categories, rates, inclusive/exclusive basis, exemptions, rounding, effective dates, filing scope, and accounting treatment from Finance and tax/legal owners. |
| Approval roles and limits | Maker-checker and authority gates depend on who may approve each action and amount. | Permission resources, separation checks, immutable authority request records and fail-closed APIs. | Named roles, scope, currency, limits, delegation, stage rules, self-approval policy, effective dates and revocation. |
| Period close/reopen | Posting restrictions and reopen behavior affect financial statements and audit. | Technical period-state enforcement, immutable close/reopen audit and isolated race tests. | Close checklist, responsible roles, cut-off/time zone, adjustment treatment, reopen conditions and sign-off. |
| Expense categories and evidence | Expense submission and approval need evidence requirements. | Category/evidence configuration and rejection when required configuration is absent. | Approved categories, required documents by type, exception authority and effective dates. |
| Bank statement matching | Parsing and matching need statement-specific formats and direction conventions. | Import validation, exact duplicate controls, matching-state audit and synthetic format fixtures. | Bank file formats, debit/credit sign convention, date/amount tolerance, fees, reversal handling and reconciliation sign-off. |
| Petty cash | Custody, issue and settlement need authorization and accounting mappings. | Custodian history, hospital isolation, maker-checker, movement audit and missing-mapping fail-closed behavior. | Fund/float rules, custodian eligibility, limits, replenishment, settlement evidence, accounts and approval roles. |
| Procurement AP contract | Invoice intake needs stable identity and safe retry behavior. | Validate source identifiers and idempotency; preserve fail-closed global contract gate. | Contract owner, hospital scope, event version, PO/GRN matching semantics, invoice/tax amounts, mapping and acknowledgement SLA. |
| Billing and Payments contracts | AR, receipt, refund and reversal totals must reconcile. | Source reference storage, duplicate rejection, read-only reconciliation and synthetic isolated test paths. | Finalization/refund events, gross/net/currency semantics, allocations, account mapping, correction/reversal and retry rules. |
| Payroll integration | Payroll batches can create accounting entries only from approved components. | Batch receipt, validation, idempotency and missing-mapping rejection. | Approved salary component mappings, employer costs, deductions, accrual/payment timing and period rules. |
| Inventory integration | Stock movement does not itself authorize GL recognition. | Keep Inventory quantities/valuation separate; provide a fail-closed versioned contract boundary only after owners define it. | Recognition timing, valuation method, expense/disposal/shortage accounts, cost centre, approvals and reversal behavior. |

## Fail-closed requirements

- A missing or inactive mapping must prevent journal creation/posting. It must not fall back to an arbitrary account.
- Missing tax configuration must not result in an assumed zero rate or a fabricated statutory report.
- Missing cash-flow classification must be exposed as incomplete, not forced into a category.
- Approval requests must be immutable and independently reviewed; direct authority table updates remain guarded.
- Existing finance permission resources do not establish that a live role grant is approved.
- Synthetic configurations are test-only and must be clearly identified in isolated test data.

## Decision owners needed

1. Authorized hospital Finance owner/controller: FIN-022 package, chart of accounts, mappings, roles, limits and period policy.
2. Hospital tax/legal owner: jurisdiction-specific tax policy and statutory report requirements.
3. Finance plus each source-module owner (Procurement, Billing, Payments, Payroll, Insurance/Government, Inventory): versioned source contract and reconciliation acceptance.
4. IAM owner: approved role bindings, hospital scope, maker-checker separation and deployment access.

Until these decisions are recorded, policy-dependent production operations remain inactive while independent code, validation and isolated testing may proceed.

## Verification follow-up

Independent expense nomination, review and history now use the existing configure, view and expense_authority_review permissions. No role binding changed. The review timestamp is not a policy effective date. Before applying any approved decision, obtain the documented activation window, expiry, revocation timing and delegated authority. Review alone leaves live limits and access unchanged. Existing database guards restrict updates. Direct SQL insertion and deletion of authority rows still require separate protection and deployment review.

## Release and policy controls

FIN-022 remains BLOCKED — PENDING FINANCE OWNER APPROVAL. Migration 0029 defines permissions without assigning roles. The release endpoint expects FINANCE_AUTHORITY_RELEASES keyed by the reviewed request ID, with matching hospital, documented reference, effective start and optional expiry. Synthetic tests exercise release and expiry. No production configuration was supplied. The effective interval controls eligibility. An approved revocation still needs release.

Drafts alone authorize nothing. Generic approval and cash-flow terms cannot execute delegation, escalation or cash-flow classification. The legacy tax readiness response carries no amount. The separately permissioned register supports governed calculations. Finance and IAM must approve actual bindings and effective windows. Reopening a period requires independent review. Confirm the separate annual close procedure before rollout.

## Isolated workflow boundaries

Payment dates are planning metadata. They never initiate funds transfers. Imported CSV column names describe file layout only. The separately configured bank direction remains required. A correction replaces a match before reconciliation with a reason and prior line identity. No final reconciliation was reopened or silently altered.

The Chrome runner creates synthetic hospital-scoped users and test-only source mappings under config.settings.test. The assertions establish workflow behavior. They provide no evidence for production account choices, authority limits, statutory amounts or delegated roles. FIN-022 remains BLOCKED — PENDING FINANCE OWNER APPROVAL.

## Expense release boundary

FIN-022 remains BLOCKED — PENDING FINANCE OWNER APPROVAL. The isolated browser test overrides FINANCE_AUTHORITY_RELEASES only in its Django process. Release checks require a matching request and hospital, a nonblank authorization reference and timezone-aware effective timestamps. Reviewer and releaser were separate users in the test. The release service excludes the nominee and requester. It does not mandate that the releaser differ from the reviewer. A stricter matrix requires owner authorization.

A posted payment journal represents an accounting entry. It does not establish provider settlement. The synthetic scanner verifies application behavior only. Bank separators and date formats are explicit user choices. The balance sheet and bank movement diagnostics use posted data and leave tax, opening balances, cash-flow classifications and account mappings unchanged.

## Controlled release requirements

FIN-022 remains BLOCKED — PENDING FINANCE OWNER APPROVAL.

- IAM needs documented hospital appointments for policy_review/approve, policy_legal/approve, policy_owner/approve and policy_activation/release. Migration 0036 defines capabilities without assigning users. FINANCE_POLICY_AUTHORITIES is a server setting indexed by hospital UUID, actor UUID, kind and resource. Each entry requires reference, from and until. Missing settings deny access. Activation checks the prior signatories' current appointments and active accounts again.
- Tax and legal owners must provide jurisdiction, category, calculation_reference, pricing basis and a reviewed rules object. Supply a source side, contract version identifier, currency, treatment, GST component names and decimal percent strings, rounding mode and explicit withholding configuration. Null withholding means no withholding only when approved. Choose TDS or other with an explicit net or gross base, threshold and rate. The current calculation supports per-document thresholds, two-decimal amounts, component rounding, discount then signed adjustment, inclusive residual to net and separately assessed reverse charge on exclusive pricing. Confirm these conventions before use. Cumulative withholding, partial credits, multi-rate item splits and jurisdiction-specific filing formats need explicit source semantics and separate validation.
- FINANCE_TAX_SOURCES is an empty-by-default server input boundary indexed by hospital UUID, ap/ar/credit and source UUID. Approved invoice records require approved=true, contract, system, reference, invoice, jurisdiction, category, amount, discount and adjustment. Full credits require approved=true, contract, original snapshot UUID, date, currency and exact gross amount. Optional gl_components maps gst.<component> and withheld to explicit account UUID and side. Only the test configuration supplies bindings here. No real hospital configuration is included.
- Billing linkage requires a corresponding AR record with an FR-BIL invoice UUID. Procurement linkage uses the existing FR-PRO AP handoff. Both remain subject to an approved source envelope. This does not enable automatic upstream ingestion or alter source amounts. The module owners must agree on signed inputs, component GL bindings, correction semantics and historical coverage. No production source contract, fiscal rates, statutory filing or external validation has been established.

## Source-only follow-up after migration 0037

The following settings are server-side interfaces for approved evidence. No values or actual mandates were created. Existing automated fixtures predate these controls.

- Activate a mapping proposal only after an independent release for the exact hospital, source_system, component, debit_code and credit_code. Save the corresponding active mapping separately. Mapping-dependent posting and allocation now require released evidence, including for existing active pairs. Numbering proposals supply voucher_type, prefix, first and width. Until a series is released the existing technical voucher identifiers remain in use.
- Cash-flow proposals now classify posted bank-linked movements by exact source system/reference and effective date. Missing and ambiguous releases remain unclassified. Confirm which cash accounts belong in the statutory report.
- FINANCE_LIMIT_AUTHORITIES is indexed by hospital, actor and approved proposal UUID. Each binding requires approved=true, matching terms, from, until and maximum as a decimal string. The current stages are financial_adjustment and petty_cash_issue. No routing or delegation is inferred from a text reference.
- FINANCE_POLICY_AUTHORITIES also supports the approval kind with year_reopen and bank_correction resources for independent review. An approved bank annotation cannot unwind a reconciled match. Reopening a fiscal year leaves individual periods closed.
- FINANCE_BILLING_RECEIVABLES is indexed by hospital and Billing invoice UUID. Supply approved=true, contract, debtor_id, number, due_date, amount and currency. Only a fully outstanding finalized invoice can use this intake. A paid invoice or a part-paid invoice requires a separate settlement contract.
- FINANCE_PAYOUT_EVIDENCE is indexed by hospital and approved expense UUID. It requires independently verified server evidence including verified=true, provider_reference, contract, journal_id, amount, method, submitted_at, result and either paid_at or failure_reason. Optional statement_id binds an already reconciled statement. The interface records settlement evidence only. Provider authentication and transmission remain external.
- FINANCE_ATTACHMENT_SCANNER can point to apps.finance.attachment_services.scan_with_clamav with an operator-provided FINANCE_CLAMSCAN_PATH. An installed scanner, updated signatures and operational monitoring are prerequisites. Unknown scan responses leave evidence quarantined.
- The new credit path supersedes the previous single-credit restriction. A partial credit needs approved allocation values for net, gross, gst, components, withheld, payable and rounding_difference. Credit journals need an explicit credit_journal binding with id and system and the credit UUID as the source reference. No proportional treatment is inferred.
