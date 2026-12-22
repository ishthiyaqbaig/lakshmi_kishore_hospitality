# FR-FIN Expense Implementation Status

**Review date:** 2026-12-22

**Implementation commit:** `61c02b9` plus the provider-placeholder UI clarification in this review.

This status supersedes expense-specific findings in the older 2026-12-18 acceptance checklist and 2026-12-19 gap analysis. It does not supersede their findings for other Finance capabilities.

## Implemented Finance-owned work

| Work item | Status and evidence |
|---|---|
| Dedicated draft permissions | Implemented with separate view/create/update permissions; does not reuse journal permissions. Catalog migration exists. |
| Two-person approval | Department and Finance stages are separate; the same person cannot decide both stages and the creator cannot approve. Finance tests cover the lifecycle. |
| Evidence exception controls | Separate exception permission, required reason, clean-evidence rejection, evidence policy validation, and fail-closed evidence handling are implemented. |
| Historical register | All statuses, filters, pagination and hospital/department scope are implemented. Finance tests cover register filtering and scoping. |
| Authority lifecycle | Nomination, independent review, activation, limit change, revocation and reactivation are implemented with audit history. |
| Expense policy configuration | Finance evidence requirements and expense-type compatibility checks are configurable. Hospital-specific policy values still need Finance setup. |
| Payout lifecycle | Finance creates an idempotent outbox request, tracks provider status, creates mapped payout accounting and reconciles against a matching bank line. The provider adapter is not implemented. |
| Accounting integration | Finance-approved expenses create balanced mapped accrual journals with cost-centre, department and source references. Existing journal controls handle posting. |
| Security verification | A prior broader Finance run passed 170 tests in an isolated PostgreSQL test database. The current Expense-focused run is recorded below. Neither verifies production IAM grants or the full repository suite. |
| Migration verification | Finance migrations passed the isolated test suite and migration drift checks. Shared Neon has not received Finance migration 0021 or later Finance migrations. |

## Explicit placeholders and owner dependencies

| Placeholder | Owner | Work still needed |
|---|---|---|
| External payout provider adapter and authenticated status callback | Payments/Integration developer | Consume `finance.expense.payout.requested.v1`, execute a real transfer through the approved provider, and report submitted/paid/failed status. The expense workspace now marks this dependency visibly and does not claim that approval means payment. |
| Expense permission role bindings and scopes | IAM owner | Bind the permission catalog entries to approved roles and department/hospital scopes. No grants were inferred or seeded. |
| Finance operational setup | Finance owner | Configure evidence policies, approver authorities/limits, chart-of-account mappings and open periods. |
| Shared Neon schema rollout | Release owner | Approve and apply the migration release, including migration 0021, before using these new expense APIs against shared Neon. No shared-Neon migration was run for this review. |
| Evidence scanning service | Document/security owner | Configure an approved scanner adapter and retention policy before evidence can be treated as clean and available for download. |

## Shared Neon verification and handoff blockers — 2026-12-22

The shared Neon connection was used only for metadata and aggregate `SELECT` checks in a session set to read-only. No schema or records were changed.

| Check | Observed state | Required next step / owner |
|---|---|---|
| Applied Finance migrations | Latest applied migration is `0018_finance_petty_cash_funds`; `0019`–`0021` are absent. | Release/Database owner: test and approve the migration chain on an isolated branch, then schedule the shared rollout. Do not run these migrations directly from this worktree. |
| Applied IAM migrations | Latest applied migration is `0006_break_glass_grant_snapshot`; `0007` expense permissions are absent. | IAM owner: review the permission catalog and assign approved hospital/department role scopes. No role bindings are inferred here. |
| Expense configuration schema | Evidence-policy and approval-authority tables are absent because Finance `0021` is unapplied. | Finance and Release owners: approve policies/authorities and the migration release before configuration. |
| Existing Finance setup | Aggregate counts were zero for expense drafts, categories, posting mappings, periods and fiscal years. | Finance owner: supply approved category/evidence requirements, account taxonomy and mappings, fiscal calendar, and open-period setup. No synthetic setup was inserted. |
| Expense migration preflight | Zero duplicate nonempty expense-reference groups were found in the current expense table. | Recheck on the approved migration target immediately before release; this read-only result is not a migration rehearsal. |
| Payout execution | Finance payout/outbox status APIs exist; no external transfer adapter is connected. | Payments/Integration owner: implement the approved provider adapter and authenticated status callback. The UI placeholder remains visible on approved expenses. |
| Source identities and validation | Supplier, employee, petty-cash-fund and advance-request identifiers/lifecycle rules remain unapproved. | Procurement, HR, Finance and Payments owners: agree stable IDs, hospital scope, lifecycle, and corrections before adding selectors or cross-module calls. |
| Evidence semantics and duplicate handling | Evidence multiplicity/advance-settlement rules and duplicate invoice/claim resolution remain pending. | Finance, Procurement and HR owners: approve evidence kinds, settlement gates, duplicate warning/block policy, overrides and audit rules. |
| Budget and attribution | Budget source, period, available-balance calculation, cost-centre mapping and over-budget authority remain pending. | Finance, Budget and Administration owners: define the source contract and approval path before adding budget enforcement. |
| Evidence scanning and retention | Uploads remain quarantined until an approved scanner reports clean; retention and deletion policy are not configured. | Document/Security and Finance owners: approve scanner, private storage access, retention and recovery checks. |

The current database is missing the migrations needed to configure these records, and the project approval/dependency registers do not contain signed policy values. Configuration and final reconciliation acceptance therefore remain blocked. Do not treat migration preflight counts, source-level tests, or a read-only database connection as production acceptance.

## Period close and financial adjustments handoff — 2026-12-22

| Area | Source status | Approval or verification still required |
|---|---|---|
| Period closing | Existing service closes only when no draft, submitted, or approved journals remain; period locks are checked when journals are created and posted. The close endpoint and fiscal-year close endpoint require the dedicated `period_close:approve` catalog permission. Regression tests cover denial without that permission, audit creation, unresolved-journal rejection, and blocked journal creation after close. The user approved the close controls recorded in `FIN_PHASE1_POLICY_APPROVAL_DECISIONS.md`. | IAM owner must bind `period_close:approve` to the approved hospital Finance role. Release owner must apply Finance migrations `0019`–`0022` and IAM migrations `0007`–`0009` in an approved test environment, then run the database-backed suite. |
| Financial adjustments | **Not implemented as an independently approved workflow.** The approved source policy keeps posted journals immutable and requires linked, independently approved corrections in an open period. It does not reopen closed periods. | Implement distinct adjustment prepare, approve, and post permissions and workflow. IAM must bind them to approved Finance roles. Approval limits remain unset and configurable because no numeric amount was supplied. |
| Expense approval and payout separation | The source regression test now asserts that completing Department and Finance approval creates no payment voucher, payout request, payout outbox event, or journal. Payout remains an explicit separate Finance/Payments workflow. | Execute this and the submit/reject/accounting-path tests on the approved test database after the migration release. Payments/Integration owner still supplies the external provider adapter and authenticated status callback. |
| Petty Cash Phase 2A | Source and migration guards now reject inactive cost-centre assignment and prevent invalidating an active fund's linked asset account, cost centre, or department scope. No cash movement workflow was added. | Apply the migration only after release approval; run PostgreSQL trigger and API tests in the approved test environment. Finance policy approval remains required before Phase 2B cash movements. |

No approved test database was available for this pass. Django's system check and model/migration drift check ran locally; the latter could not check applied migration history because the configured loopback database was unavailable. These results do not verify migration execution, IAM grants, API runtime, or business acceptance.

## Expense module verification — 2026-12-22

The focused command `pytest apps/finance/tests.py -k expense` completed with **43 passed and 132 deselected**. It ran against a uniquely named database on the repository's local Docker PostgreSQL profile. That database applied the complete project migration graph through Finance `0022_petty_cash_configuration_and_custodians` and IAM `0009_finance_period_close_permission`. The run verified source behavior on local PostgreSQL and did not migrate, seed, or write to shared Neon.

Finance-owned Expense source workflows are covered by this run, including draft create/read/update, department and Finance approval separation, authority management, evidence controls, register filtering and scoping, accounting journal creation, and approval-to-payout separation. Production completion still depends on approved IAM role grants, hospital Finance configuration, the external payout adapter, and evidence scanner/storage deployment. Those integration tasks remain visible placeholders.

## Acceptance decision

Expense management is **implemented in source for Finance-owned workflows**, but it is **not fully end-to-end accepted** until the listed owner dependencies are resolved and verified. Do not report a completion percentage; no approved weighting model exists.
