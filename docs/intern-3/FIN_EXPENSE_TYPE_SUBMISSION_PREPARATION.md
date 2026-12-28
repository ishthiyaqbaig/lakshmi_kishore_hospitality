# Finance Expense Types and Submission Preparation

## Implemented capture boundary

Expense drafts now capture an explicit type for new records while preserving null type on existing legacy records. Employee reimbursement requires claim details; emergency operational expense requires an emergency justification. Typed evidence uploads accept only evidence kinds mapped to the selected expense type and stay append-only, private and quarantined until a clean scan. No submission, review, approval, payment or posting transition is implemented.

| Expense type | Accepted evidence kinds |
|---|---|
| Vendor expense | Supplier invoice or bill |
| Employee reimbursement | Employee receipt; employee claim details |
| Petty cash expense | Petty cash receipt; petty cash exception justification |
| Recurring expense | Recurring period invoice |
| Advance expense | Approved advance request; advance settlement evidence |
| Emergency operational expense | Emergency expense evidence |

The acceptance of an evidence kind is an upload classification only. It does not mean required evidence is present, sufficient, safe, or accepted by an approver. New submission logic must count same-expense evidence only after a clean scan and apply approved multiplicity rules.

## Open dependencies

- **FIN-DEP-23 â€” Type source identity contract:** supplier, employee, petty-cash fund and advance-request IDs, hospital scope, active status and lifecycle owners.
- **FIN-DEP-24 â€” Evidence-kind and settlement semantics:** exact evidence-kind enum, minimum multiplicity, advance submit-versus-final-settlement gates, and how an approved petty-cash exception is represented.
- **FIN-DEP-25 â€” Duplicate resolution contract:** exact invoice/employee duplicate keys, whether matching is warning or hard block, reviewer permission, resolution reason and retained override audit.
- **FIN-DEP-26 â€” Submit/review authority:** submit permissions, reviewer roles, return/reject transitions, required reasons, maker-checker separation, and authority/limits for subsequent approval.
- **FIN-DEP-27 â€” Budget and attribution gate:** authoritative budget source, period, available-balance calculation, over-budget escalation and override authority.

## Next change boundary

Implement identity references and their hospital/active checks after owners approve their source contracts. Then make submission a dedicated audited transition. Keep review, approval, payout, budget override, GL posting, cancellation and reversal separate until policy and role contracts are accepted.

## Petty cash fund register (capture increment)

The Finance dashboard now has a hospital-scoped fund register with unique codes, names, and audited activation/deactivation. Access uses `petty_cash_fund:view` and `petty_cash_fund:configure`; migration 0005 adds the permissions to the IAM catalog, while hospital role grants remain subject to IAM review. The register does not hold or imply a cash balance.

A petty-cash ledger, custodian assignment, opening balance, limit, cash payout, replenishment, cash count, expense linkage, approval, reconciliation or GL posting remains inactive pending FIN-DEP-28. Expense drafts tagged `petty_cash_expense` are still ordinary expense drafts and do not draw down a fund.
