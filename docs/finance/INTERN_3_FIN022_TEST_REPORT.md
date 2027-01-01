# FIN-022 test report

| Check | Result |
| --- | --- |
| Django `manage.py check` | Passed, zero issues |
| `manage.py makemigrations --check --dry-run` | Passed, no changes detected |
| `pytest apps/finance/test_policy_tax.py --reuse-db -q --tb=short` | Isolated PostgreSQL upgrade and focused run. 20 passed, 1 failed. Clarification, revocation and stale approval regressions passed. |
| `npm exec -- vitest run Finance --reporter=dot` | 79 passed in 11 files |
| `npm run build` | TypeScript and Vite production build passed. Vite reported a chunk size warning. |
| ESLint on FinanceGovernance.tsx and Ruff on changed Python files | Passed |

The remaining focused failure is `test_procurement_tax_and_acknowledged_gl`. AP posting returns HTTP 400 on the Finance mapping check. It also failed before this change. The previous full backend baseline was 221 passed and 16 failed. The full suite was not rerun after migration 0039.

Fresh PostgreSQL installation with migration 0039 and authenticated browser verification are pending. All executed database tests used local synthetic data.

## Full regression rerun

`pytest apps/finance -q --reuse-db --tb=short` against the isolated PostgreSQL test database returned **224 passed, 15 failed**. The formerly failing Procurement tax, AP posting and acknowledgement case passed after the fixture released a matching synthetic policy through the normal API. The separate AP payment allocation and Procurement handoff schedule tests still fail, along with AR allocation, Payroll mapping, settlement processing, adjustment authority, petty cash authority and fiscal period tests.

The frontend Finance rerun passed **79 tests in 11 files**. Chrome loaded the local Finance sign-in page. Authenticated policy and AP workflows remain unverified in Chrome.

## Follow-up regression repair

The full Finance backend suite on isolated PostgreSQL passed **239 of 239**. Synthetic fixtures now supply released mapping and authority evidence where required. Receipt fixtures use actual voucher posting to produce the journal that allocation requires. The fiscal-year case verifies that pending reopen review blocks closure and that independent review can then reopen the period.

The Finance frontend suite passed **79 of 79** again. Scoped ESLint and Ruff passed. Authenticated Chrome verification remains pending.

## Review assignment and delegation

The full isolated PostgreSQL run passed **240 tests**, including reviewer assignment. The follow-up run passed all **3 selected tests** for reviewer assignment, delegation and Procurement-to-AP acknowledgement. The delegation test was added after the full run was collected. Migrations 0039 and 0040 applied successfully to the local preview database.

The Finance frontend suite passed **79 tests** and the production build passed. The sandbox login API returned HTTP 200 for the synthetic Finance account. Chrome timed out connecting to the loopback preview, so the authenticated browser workflow remains pending.
