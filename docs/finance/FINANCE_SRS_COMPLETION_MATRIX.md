# Finance SRS completion matrix — current 24-item checklist

**Assessment date:** 2026-12-28\
**Baseline:** the current 24-item FIN checklist supplied for this task.\
**Important:** The repository also contains older Intern 3 matrices with a different 30-item numbering scheme. Those files are historical source-level assessments, not a one-to-one mapping for this 24-item list. The official SRS revision was not found in this checkout. FIN-022 below follows the supplied checklist and remains blocked.

Statuses distinguish source implementation from acceptance. No item is marked fully implemented because policy-dependent configuration and/or required runtime acceptance remains incomplete.

| ID | Functionality | Current status | Code evidence | Test evidence | Remaining work / dependency |
|---|---|---|---|---|---|
| FIN-001 | Chart of accounts | Partially Implemented | Finance account model, serializers, scoped CRUD, hierarchy checks, mapping UI. | Typecheck/build pass; PostgreSQL API/isolation acceptance not run. | Finance-approved taxonomy, codes, mappings, and full API/tenant tests. |
| FIN-002 | General ledger | Verification Pending | Posted journal lines drive ledger and balances. | Full Finance UI run not green; isolated PostgreSQL suite not run. | Reconcile approved opening balances, filters, permissions, and posted journals. |
| FIN-003 | Accounts receivable | Partially Implemented | Finance AR subledger invoice/allocation/ageing/reconciliation paths exist. | Finance Accounting test has a failing AR/AP navigation assertion; backend PostgreSQL tests not run. | Approved Billing event/account mapping and source-to-ledger reconciliation. |
| FIN-004 | Accounts payable | Partially Implemented | AP subledger and Procurement handoff consumer exist. | No current isolated PostgreSQL integration result. | Approve Procurement handoff, tax semantics, mappings, replay, and acknowledgement checks. |
| FIN-005 | Supplier invoices | Partially Implemented | Supplier invoice source is consumed through Finance AP handoff. | Not end-to-end verified in current environment. | Validate invoice/PO/GRN match, approvals, payable posting, payment linkage, and reconciliation with approved mappings. |
| FIN-006 | Department revenue/expenditure | Partially Implemented | Cost-centre/department attribution and report paths exist. | No current complete department reconciliation result. | Approve attribution and allocation policy; reconcile unallocated totals. |
| FIN-007 | Trial balance | Verification Pending | Trial balance is derived from posted journal lines. | No current isolated PostgreSQL runtime test. | Verify period filters, authorization, opening balance, and debit-credit equality with real test journals. |
| FIN-008 | Journal entries | Partially Implemented | Draft, submit, decision, post, reverse, and audit services/routes exist. | Django check passes; full workflow test run unavailable. | Verify maker-checker roles, account mapping, period behavior, concurrency, and audit trail on isolated PostgreSQL. |
| FIN-009 | Receipt vouchers | Partially Implemented | Draft capture links to generic voucher workflow routes. | Frontend compile passes; end-to-end posting not verified. | Approve numbering, lifecycle roles, source linkage, receipt account mapping, and payment evidence. |
| FIN-010 | Payment vouchers | Partially Implemented | Draft and approval/posting linkage code exists. | End-to-end payment execution is not verified. | Approve roles, payment provider/source contract, settlement account, and reversal rules. |
| FIN-011 | Contra entries | Partially Implemented | Contra draft and workflow code exists. | No verified bank transfer or posted journal acceptance. | Approve eligible accounts, roles, transfer evidence, and reconciliation behavior. |
| FIN-012 | Expense management | Partially Implemented | Expense category, evidence, maker-checker, adjustment/payout model paths exist. | Focused expense suite: 2 tests failed, 13 passed in the current focused run. | Resolve failing assertions; obtain authority limits, evidence matrix, role grants, payout provider and accounting mappings. |
| FIN-013 | Petty cash | Partially Implemented | Fund, custodian, movement, approval, journal posting and reconciliation code exists; API preserves `cash_account` while using the canonical ledger relation. | Focused petty-cash test passed in the 17-test selected run; DB-backed acceptance not run. | Approve mappings, custody/float policy, roles, reconciliation evidence and test against isolated PostgreSQL. |
| FIN-014 | Bank reconciliation | Partially Implemented | Statement import, matching and reconciliation paths exist. | No current database-backed test run. | Approve bank-specific debit/credit parsing and sign-off; verify duplicates, concurrency and role matrix. |
| FIN-015 | Cost centers | Partially Implemented | Cost-centre CRUD and journal-line attribution exist. | Frontend typecheck/build pass; no full runtime acceptance. | Approve structure, mandatory attribution and department mapping. |
| FIN-016 | Profit and loss | Partially Implemented | Report derives from journal data. | Not reconciled to approved hospital mappings/opening data. | Approve account-to-line mappings and reporting basis; reconcile. |
| FIN-017 | Balance sheet | Partially Implemented | Report derives from journal data. | Not reconciled to approved hospital mappings/opening data. | Approve account classifications, opening balances and statement rules; reconcile. |
| FIN-018 | Cash flow | Partially Implemented | Cash-flow movement report endpoint exists and reports incomplete coverage when opening data is absent. | Existing source test is not rerun in this session's full backend suite. | Approve account/movement classifications and opening/closing cash treatment; add reconciliation acceptance. |
| FIN-019 | Adjustment approval | Partially Implemented | Adjustment model, submit/approve/reject/post workflow code exists. | OpenAPI validation passes with warnings; DB-backed decision/post tests not run. | Approve adjustment authority/limits, role separation, period and audit policy. |
| FIN-020 | Tax reporting | Blocked | No approved Finance tax configuration/report implementation found; UI states required inputs. | Not tested; no tax values were configured. | Finance/Legal must approve jurisdiction, categories, rates, applicability, basis, effective dates and accounting treatment before implementation. |
| FIN-021 | Source reconciliation | Partially Implemented | AR/AP reconciliation and selected source integration paths exist. | Full source-to-ledger replay/isolation suite not run. | Approve and verify Billing, Payments, Procurement, Payroll, Insurance and Government source contracts, mappings, reversals and idempotency. |
| FIN-022 | Finance rules and approval policy | Blocked | Configurable controls exist; hospital policy and approved role/limit matrix are absent from verified evidence. | No owner approval evidence. | Authorized Finance owner must approve the policy package and canonical SRS mapping. |
| FIN-023 | Balanced journal posting | Verification Pending | Posting service validates balanced journals and records audit history. | No current PostgreSQL integration result. | Run balance, maker-checker, replay, reversal, isolation and audit tests on isolated PostgreSQL. |
| FIN-024 | Financial period closing | Partially Implemented | Close/reopen service and period guards exist. | No current concurrent close/post test result. | Approve close checklist/reopen criteria and verify concurrent posting/close and audit restrictions. |

## Totals

| Status | Count |
|---|---:|
| Fully Implemented | 0 |
| Partially Implemented | 19 |
| Not Implemented | 0 |
| Blocked | 2 |
| Verification Pending | 3 |
| **Total** | **24** |

Tax functionality is classified Blocked because required Finance/Legal policy is not supplied; it is not represented as implemented. FIN-022 remains blocked. The “Not Implemented” count is zero because policy-dependent absence is grouped as Blocked in this status scheme; the detailed rows state where source functionality is absent.
