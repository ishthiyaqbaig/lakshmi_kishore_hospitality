# Finance Expense Category Integration

## Implemented contract

- `GET /api/v1/finance/expense-categories/` requires `FR-FIN:expense_category:view`.
- `POST /api/v1/finance/expense-categories/` and `PATCH /api/v1/finance/expense-categories/{category_id}/` require `FR-FIN:expense_category:configure`.
- Category master operations are hospital scoped, support a root category and one subcategory level, are audited, and use activate/deactivate instead of deletion.
- Expense draft create requires an active same-hospital root category and one of its active subcategories. A category pair can be changed on an existing draft only to another active same-hospital pair.
- Existing expense drafts without a category remain readable and editable without forced backfill. New category columns are nullable for this compatibility path; the database enforces pair consistency and same-hospital parentage when assigned.
- The expense form requires category view permission. Category configuration appears in Finance when the caller has category view; create/edit controls require category configure.

## IAM integration

IAM catalog entries `expense_category:view` and `expense_category:configure` are registered by IAM migration `0003_finance_expense_category_permissions.py` and the development permission seeder. Existing role grants are not changed by migration. Hospital IAM administrators must grant `view` to roles that select categories on expenses and grant `configure` only to authorized Finance administrators. A configure-only grant does not imply view.

The previous cost-centre permission reuse is removed from category endpoints. Role assignments and deployment acceptance still require IAM owner review; no role or hospital grant was inferred in this change.

## Migration and verification

- Finance `0014_finance_expense_categories.py` creates the category master and database guards.
- Finance `0015_expense_draft_categories.py` adds nullable protected category references and pair/tenant guards.
- Backend: Django system check, scoped Ruff, migration state check, and 27 database-free serializer tests passed. Database-backed API, migration, direct-SQL, and trigger tests were not run because the configured database is remote and no disposable PostgreSQL test target was available.
- Frontend: Finance workspace regression tests passed (2 files, 10 tests); TypeScript, scoped ESLint, and Prettier passed.

## Deliberate boundary

This integration does not implement expense-type validation, submission, approval authority or limits, account mapping, payout, ledger posting, budgets, cancellation, or payment/journal reversals. Expense evidence upload and scanning are described in [FIN_EXPENSE_EVIDENCE_INTEGRATION.md](FIN_EXPENSE_EVIDENCE_INTEGRATION.md).
