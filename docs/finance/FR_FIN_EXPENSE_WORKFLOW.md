# FR-FIN Expense Workflow

This document describes the controlled expense lifecycle implemented by the Finance API.

## Lifecycle

1. An expense maker creates or updates a draft with `expense_draft:create` or `expense_draft:update` and reads the register with `expense_draft:view`.
2. The maker submits through `POST /api/v1/finance/expenses/{id}/submit/`. Submission validates the hospital category and subcategory, department-linked cost centre, source reference, settlement method, required evidence policy and clean evidence. An evidence exception uses the separate `expense_evidence_exception:approve` permission and requires a reason; the exception route rejects a reason when all required evidence is already clean.
3. An assigned Department authority approves or rejects through the expense decision routes with `expense_department_approval:approve|reject`.
4. An independently assigned Finance authority completes the second decision with `expense_finance_approval:approve|reject`. The Department decision maker cannot make the Finance decision for the same attempt. The creator cannot decide either stage.
5. Finance approval does not mean paid or posted. `POST /api/v1/finance/expenses/{id}/accounting-entry/` creates a balanced draft journal from an active `FR-FIN-EXPENSE / expense_accrual` mapping. The normal journal review and posting workflow remains responsible for posting it.
6. After the accrual journal is posted, `POST /api/v1/finance/expenses/{id}/payouts/` creates an idempotent payout request and a durable `finance.expense.payout.requested.v1` outbox event. A configured payment-provider integration must consume that event and report submitted, paid or failed status through the payout status endpoint. A paid status creates a balanced payout journal draft from an active `expense_payout` mapping.
7. Reconciliation completes only after the payout journal is posted and a same-hospital reconciled bank statement line matches that journal's asset credit line, amount and provider reference.

## Authority lifecycle

Authority nominations and changes are requests. `POST /api/v1/finance/expense-approval-authorities/` nominates an authority; `PATCH /api/v1/finance/expense-approval-authorities/{id}/` requests a limit change, revocation or reactivation. A different reviewer with `expense_authority_review:approve|reject` decides each request. The request terms are immutable, reviewers cannot be the requester or nominated approver, and reviews are append-only. No role grants are provisioned by the migration; existing Finance/IAM owners must bind these permissions to approved roles and scopes.

## Permission families

| Use | Permission |
| --- | --- |
| Expense draft register and edits | `expense_draft:view`, `create`, `update` |
| Category and evidence capture | `expense_category:view`, `expense_evidence:view|create` |
| Submission and exception | `expense_approval:submit`, `expense_evidence_exception:approve` |
| Department decision | `expense_department_approval:approve|reject` |
| Finance decision | `expense_finance_approval:approve|reject` |
| Authority nominations and changes | `expense_approval_authority:view|configure` |
| Independent authority review | `expense_authority_review:approve|reject` |
| Evidence policy configuration | `expense_evidence_policy:view|configure` |
| Expense accounting | `expense_accounting:view|create` |
| Payout status | `expense_payment:view|create|update` |
| Payout reconciliation | `expense_payment_reconcile:approve` |

Department-scoped users receive rows tied to their department cost centres. Hospital-level users can view hospital-wide register rows according to their configured grants. The IAM migration creates permission catalog entries only and deliberately creates no role binding.

## Operational dependencies

- Finance must configure evidence policies, active approver authorities, account mappings and open periods before the corresponding actions can succeed.
- Deployment owners must bind the permission catalog entries to approved IAM roles and scopes.
- A payment provider adapter is required to consume `finance.expense.payout.requested.v1` and authenticate status callbacks. This repository provides the durable event, status API, accounting and reconciliation controls; it does not provide provider credentials or execute a real transfer by itself.
- Migration `0021` checks existing hospital/source-reference duplicates before installing uniqueness and lifecycle guards. Resolve duplicate nonempty references before deployment; the migration fails with their hospital identifier rather than changing existing data.
