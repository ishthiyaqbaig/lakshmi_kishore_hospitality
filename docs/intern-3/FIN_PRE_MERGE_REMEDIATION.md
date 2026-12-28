# Finance Pre-Merge Remediation Review

**Date:** 2026-12-19  
**Local branch / HEAD:** `integration/full-stack-44-modules` / `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`  
**Fetched integration tip:** `29e19129cc2695bb82b40c61563f6d3ed16753d5`  
**Decision:** **Do not merge yet.** No merge, rebase, commit, push or branch switch was performed.

## Recommendation review

| Item | Finding | Action / status |
|---|---|---|
| Payroll multi-hospital restriction | `post_payroll_accounting_batch` previously rejected a deployment with more than one active hospital. The batch lacked hospital ownership while payroll runs aggregate employee records. | **Implementation added; runtime verification BLOCKED.** Payroll now creates per-hospital batches from approved employee records, validates totals against the payroll run, exposes the hospital key, and scopes the batch list. Finance filters by matching batch hospital and no longer rejects merely because another hospital is active. Migration `backend/apps/payroll/migrations/0002_payroll_accounting_batch_hospital.py` backfills only unambiguous legacy batches; ambiguous rows remain null and unpostable. |
| Voucher approval controls | Receipt, payment and contra are currently draft-only. Database checks enforce draft status. Policy register `FIN-VCH-006/007/008/009/011` leaves roles, separation, thresholds, lifecycle, reversal and period behavior `POLICY_PENDING`. | **Confirmed and policy-blocked.** Do not add approval/post transitions or infer that journal grants/thresholds are the approved voucher role matrix. Existing local draft work is preserved and not duplicated. |
| Account hierarchy and period overlap | Model validation and PostgreSQL trigger enforce same-hospital hierarchy and reject cycles. Create and PATCH period paths validate overlap against all same-hospital periods, including unlinked legacy periods; hospital-row locking serializes writes. | **Already implemented.** Added focused regression tests for direct-queryset cross-hospital hierarchy assignment and period PATCH overlap with a legacy unlinked period. Both require PostgreSQL execution. No business logic or migration change was justified by static inspection. |
| Migration dependencies vs latest integration | Fetch succeeded; upstream is `29e1912`. No Finance, Payroll, HR or Procurement migration files changed between local HEAD and fetched tip. Procurement migration `0003` required by local Finance `0012` exists at the fetched tip. Remote OpenAPI changes are six Maternity paths/methods; local Finance contract additions are separate. Local Finance `0011`/`0012` remain untracked changes and are not yet in branch history. | **Static dependency review passed; runtime migration graph check blocked** because configured Django settings target Neon. No migration was applied. |
| Backend and frontend tests on current branch | Finance frontend tests ran on the actual local branch: 23/23 passed. Backend tests cannot safely run under the current effective Django settings: host resolves to Neon, base DB `neondb`, derived test DB `test_neondb`. | **Frontend passed; backend BLOCKED.** Establish approved disposable loopback test settings before backend/constraint tests. Do not run a generic pytest command with the current settings. |
| HR/Payroll integration contract | PayrollRun remains global; the new batch boundary partitions by each approved employee record’s department hospital. | **Implementation present, owner/runtime review pending.** Confirm the per-hospital accounting-batch contract with Payroll owner; test multi-hospital runs, ambiguous legacy rows, replay, and scoped API access on isolated PostgreSQL. The shared hospital resolver still requires department-scoped grants in a multi-hospital deployment. |
| Existing local voucher work | Local Receipt, Payment and Contra draft models/API/UI/tests and migrations `0011`/`0012` are present. They are draft capture only and do not implement approval or posting. OpenAPI contains their routes. | **Preserved.** No duplicate voucher implementation was started; these local files must be reviewed alongside any future merge and not overwritten by upstream changes. |

## Validation evidence and blockers

- Fetch: `git fetch origin integration/full-stack-44-modules` succeeded. Fetched tip is `29e19129cc2695bb82b40c61563f6d3ed16753d5`; local branch remains ahead 1 / behind 14 from merge base `7e32f276ed4df2c9a075734f4b55b10d642bcc87`.
- Finance frontend suites on this branch before the Payroll changes: 5 files, 23 tests passed, 0 failed; two non-failing jsdom navigation warnings. Payroll frontend type changes are included; a post-change TypeScript/build rerun is pending.
- Static OpenAPI route parity: 41 source Finance routes and 41 contract paths; no missing/extra Finance paths. Latest upstream OpenAPI changes concern Maternity only.
- Account hierarchy, period create/PATCH, Payroll batch hospital-scope, and producer partitioning database regression tests are present but **not executed**. No isolated database was verified; effective Django DB configuration resolves to Neon. No DB tests or migrations were run.
- Full backend, authorization, payroll integration, migration/constraint and financial reconciliation verification remain blocked.
- Earlier pre-push checks also found Ruff format deviations in seven changed Python files and broad Prettier deviations in two unmodified Finance workspace files. Focused changed-file Prettier and Ruff lint passed.

## Exact local Finance voucher files to preserve

- `backend/apps/finance/migrations/0011_receipt_voucher_drafts.py`
- `backend/apps/finance/migrations/0012_payment_contra_voucher_drafts.py`
- `backend/apps/finance/models.py`, `serializers.py`, `services.py`, `views.py`, `urls.py`, `tests.py`
- `frontend/src/features/payments/FinanceReceiptVoucherDraftWorkspace.tsx` and `.test.tsx`
- `frontend/src/features/payments/FinancePaymentVoucherDraftWorkspace.tsx` and `.test.tsx`
- `frontend/src/features/payments/FinanceContraVoucherDraftWorkspace.tsx` and `.test.tsx`
- `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` and `.test.tsx`
- `contracts/openapi/nextcare-v1.yaml`

## Required next steps before merge

1. Approve a disposable loopback PostgreSQL target and isolated Django test settings; run the focused Finance suites and migration/trigger tests there.
2. Obtain HR/Payroll owner review of the implemented per-hospital accounting-batch contract and confirm handling of ambiguous legacy batches; preserve unscoped legacy batches without guessing their owner.
3. Obtain the signed Finance voucher role/threshold/lifecycle/period policy before adding submit, approve, reject or post actions.
4. Run the full Finance backend/frontend checks on the refreshed integration branch after safely integrating the 14 upstream commits; do not overwrite the local voucher work.
5. Reconcile journals and financial reports against synthetic, isolated, per-hospital data before release review.

## Revalidation after the Payroll scope change — 2026-12-19

- Current branch and HEAD remain `integration/full-stack-44-modules` / `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`; no branch, merge, rebase, commit, or push operation was performed.
- The full frontend suite was run on this branch with `VITE_CACHE_DIR` redirected to a temporary directory: **46 test files passed, 202 tests passed, 0 failed**. Existing non-failing jsdom navigation, duplicate-key, and React `act(...)` warnings were emitted in unrelated suites.
- Frontend TypeScript project build (`npm.cmd exec -- tsc -b --pretty false`) passed. Prettier check for `src/features/payroll/types.ts` passed. Static Python AST parsing passed for the changed Payroll and relevant Finance Python files.
- Backend tests, Django checks, Ruff, and migration graph/drift commands were not executable because the available Python environment has no Django installation and the repository has no local backend virtual environment. No database was accessed; no migrations were applied. Database-backed regression coverage remains unverified.
- Static migration review found Payroll `0002` follows Payroll `0001` (which depends on HR `0001`) and Administration `0001`. Finance `0012` depends on Finance `0011` and Procurement `0003`; Procurement `0003` exists at the fetched integration tip. This is not a runtime migration graph check.
- The multi-hospital payroll producer/consumer changes are code-complete for department-derived hospital scope but remain **runtime-unverified** and require Payroll owner review. Hospital-level grants without a department do not currently identify one hospital in a multi-hospital deployment; the shared resolver therefore still denies that ambiguous scope.
- Voucher submit/approval/rejection/post controls remain inactive pending signed approval roles, separation rules, thresholds, periods, and lifecycle policy. Account hierarchy and legacy period overlap validation already exist; their PostgreSQL regression tests remain unexecuted.

**Decision remains: do not merge yet.** Obtain a verified disposable loopback PostgreSQL test environment, execute backend/migration/API isolation coverage, resolve the hospital-grant scope contract, and obtain the written voucher policy before requesting merge review.
