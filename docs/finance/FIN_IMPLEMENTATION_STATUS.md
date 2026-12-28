# Finance implementation status

Status is based on code currently present in the working tree. A checked implementation item means source workflows exist; it does not claim production runtime acceptance. Database migration, role-grant, policy and ledger reconciliation evidence must be completed before release.

## Current verification

- Backend: **165 Finance tests passed** against a disposable PostgreSQL database created from the current worktree migration graph. The disposable database was removed after the run; shared Neon was not changed.
- Frontend: **62 Finance workspace tests passed**. Scoped ESLint and Prettier checks passed, and no TypeScript diagnostics were reported for the changed Finance files.
- Docker: the current backend image was built. The running API container was not recreated because shared Neon is still missing the pending Finance and IAM migrations; applying them requires the approved release process.
- The full frontend TypeScript build still reports errors in unrelated shared, administration and queue files. Finance workspace tests and Finance-file diagnostics pass.

The Finance portal now exposes an **Accounting** tab wired to `FinanceAccountingWorkspace`, passing the signed-in user's effective permissions into the accounting screens. The Overview tab links directly to it. The tab reuses the existing `/api/v1/finance/` API routes for accounts, journals, periods, reports, bank reconciliation, vouchers, expenses, petty cash, adjustments and subledgers.

| Requested functionality | Implementation | Remaining dependency / acceptance |
|---|---|---|
| Petty cash transactions, disbursement, replenishment and reconciliation | [x] Fund-scoped funding, expense, replenishment and return movement lifecycle; submit/approve/reject/post; balance checks; physical count reconciliation. | [ ] Apply migration through release process and verify PostgreSQL constraints, IAM grants and accounting mappings. |
| Receipt voucher approval and posting | [x] Draft, submit, maker-checker approval/rejection and journal-backed posting. | [ ] Runtime permission and ledger tie-out. Posting does not send a receipt to an external payer. |
| Payment voucher approval and posting | [x] Draft, submit, maker-checker approval/rejection and journal-backed posting. | [ ] External payment settlement is not implemented; Payments/provider contract required. |
| Contra voucher approval and posting | [x] Draft, submit, maker-checker approval/rejection and journal-backed posting with distinct same-hospital accounts. | [ ] Runtime permission and bank-ledger tie-out. |
| Dedicated financial adjustment approval | [x] Adjustment-specific creation/reason validation using journal submit/approve/reject/post lifecycle. | [ ] Finance authority matrix and policy approval. |
| Expense settlement and accounting integration | [x] Staged approvals; approved expense can enter journal maker-checker; paid derives from posted payment journal. | [ ] Actual payout execution and provider/Payments handoff require approved contract. |
| Fiscal period closing and controlled reopening | [x] Close guard and permissioned, reasoned, audited reopen path. | [ ] Close checklist, fiscal calendar and role policy approval; DB/API acceptance. |
| Opening balances and account mappings | [x] Opening balances can be submitted as balanced journal entries; explicit mappings are used for supported source integrations. | [ ] Owner-approved COA, retained earnings/opening balances and source mappings. |
| GL, Trial Balance, P&L and Balance Sheet reconciliation | [x] Reports calculate from posted journal entries; trial balance exposes debit/credit difference. | [ ] [PLACEHOLDER — reconcile to approved opening balances and BIL/PAY/INS/GOV/PRL source totals in configured database]. |
| Cash-flow reporting and bank reconciliation | [x] Bank import, duplicate detection, matching and reasoned reconciliation exist; cash/bank movement data is available. | [ ] [PLACEHOLDER — approved cash-flow classifications, opening cash and bank statement direction policy; reconcile statement to ledger]. |
| Maker-checker permissions and approval limits | [x] Service-level separation checks and configurable expense approval authorities/limits exist. | [ ] [PLACEHOLDER — production IAM grants and approved role/amount matrix; runtime denial and escalation acceptance]. |

## Source integration placeholders

- [ ] **BIL → FIN:** no approved invoice/collection/refund accounting event, mappings, replay/reversal contract or owner sign-off.
- [ ] **PAY → FIN:** no approved payment/refund accounting event, mapping and settlement confirmation contract.
- [ ] **PRO → FIN:** supplier AP handoff is implemented behind `procurement.approved_finance_contract`; keep it closed until Procurement and Finance sign off.
- [ ] **INS/GOV/PRL → FIN:** consumers exist; confirm mappings, permissions, replay/reversal and source-to-ledger reconciliation with each owner.
- [ ] **Tax:** keep treatment and reporting disabled until jurisdiction, tax policy, account mappings and reviewer authority are supplied.

## Release gate

Implementation checkboxes above are not a release sign-off. The isolated tests do not validate shared-Neon reconciliation or production role grants. Apply migrations only in the approved environment and capture source-to-ledger reconciliation evidence before marking pending acceptance boxes complete.
