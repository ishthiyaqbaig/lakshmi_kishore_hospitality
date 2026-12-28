# Finance Expense Submission and Approval

This worktree adds a Finance-owned expense approval lifecycle. Approval is separate from payment and journal posting; approval does not create a payment voucher or journal entry.

## Submission rules

Submission requires an active category and subcategory, an active same-hospital cost centre linked to a department, an active staff creator identity, a unique hospital source reference, payee and description, amount and transaction date. Bank transfer, cheque or cash must be selected as the requested settlement method except for petty cash expenses.

Finance configures one or more required evidence types per category. Evidence must be present and have passed scanning. A missing file may be excepted only through `expense_evidence_exception:approve` with a recorded reason. Missing evidence policy configuration always blocks submission.

## Approval rules

Each submission creates a new attempt and enters the Department stage. Department approval advances it to Finance; Finance approval sets the expense to `approved`. Named approvers and maximum amounts are configured per hospital. The expense amount must fit the caller's configured stage and department authority. If no configured approver has enough authority, submission fails until authority is configured. The creator cannot approve or reject their own expense.

Rejection requires a reason and sets the expense to `rejected`, which is not payment-eligible. Approve/reject requests include the current `stage` (`department` or `finance`) so a retried decision cannot advance the next stage. A rejected expense can be edited and resubmitted under the same expense ID. Each resubmission creates a new attempt; previous decisions remain append-only. Submitted, department-approved and approved expenses cannot be edited through draft capture.

## API

All paths below are under `/api/v1/finance/`. Calls require an authenticated Finance workspace grant and hospital scope from IAM.

| Path | Methods | Permission | Behavior |
|---|---|---|---|
| `/expense-evidence-policies/` | GET, POST | `expense_evidence_policy:view` / `configure` | List or add required evidence types per hospital category. |
| `/expense-evidence-policies/{policy_id}/` | PATCH | `expense_evidence_policy:configure` | Activate or deactivate a rule; no physical delete. |
| `/expense-approval-authorities/` | GET, POST | `expense_approval_authority:view` / `configure` | List or configure named department/Finance approvers and their amount limits. |
| `/expense-approval-authorities/{authority_id}/` | PATCH | `expense_approval_authority:configure` | Change authority limit or activation state. |
| `/expense-approvals/` | GET | `expense_approval:view` | Return items assigned to the caller within stage and amount limits. |
| `/expenses/{expense_id}/submit/` | POST | `expense_approval:submit` | Validate and start a new approval attempt. |
| `/expenses/{expense_id}/submit-with-evidence-exception/` | POST | `expense_approval:submit`, `expense_evidence_exception:approve` | Submit with an explicit evidence exception reason; policy configuration is still required. |
| `/expenses/{expense_id}/approve/` | POST | `expense_approval:approve` | Approve the current Department or Finance stage. |
| `/expenses/{expense_id}/reject/` | POST | `expense_approval:reject` | Reject the current stage with a required reason. |

## Database and release notes

Finance migration `0019_expense_submission_approval_foundation.py` adds lifecycle states, category evidence policy, named approval authority, immutable attempts and decisions, and PostgreSQL guards. Nonempty source references must be unique within each hospital; migration preflight stops when existing data violates this rule. IAM migration `0006_finance_expense_workflow_permissions.py` adds the permission catalog entries. Role grants still require IAM configuration.

This change does not apply migrations, configure IAM grants or scanner/storage integration, or implement payment and accounting posting. No monetary limits are seeded; a hospital must configure evidence policies and stage authorities before expenses can be submitted.
