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
| Security verification | The Finance module passed 170 tests in the isolated PostgreSQL test database. This does not verify production IAM grants or the full repository suite. |
| Migration verification | Finance migrations passed the isolated test suite and migration drift checks. Migration 0021 has not been applied to shared Neon; deployment needs release approval. |

## Explicit placeholders and owner dependencies

| Placeholder | Owner | Work still needed |
|---|---|---|
| External payout provider adapter and authenticated status callback | Payments/Integration developer | Consume `finance.expense.payout.requested.v1`, execute a real transfer through the approved provider, and report submitted/paid/failed status. The expense workspace now marks this dependency visibly and does not claim that approval means payment. |
| Expense permission role bindings and scopes | IAM owner | Bind the permission catalog entries to approved roles and department/hospital scopes. No grants were inferred or seeded. |
| Finance operational setup | Finance owner | Configure evidence policies, approver authorities/limits, chart-of-account mappings and open periods. |
| Shared Neon schema rollout | Release owner | Approve and apply the migration release, including migration 0021, before using these new expense APIs against shared Neon. No shared-Neon migration was run for this review. |
| Evidence scanning service | Document/security owner | Configure an approved scanner adapter and retention policy before evidence can be treated as clean and available for download. |

## Acceptance decision

Expense management is **implemented in source for Finance-owned workflows**, but it is **not fully end-to-end accepted** until the listed owner dependencies are resolved and verified. Do not report a completion percentage; no approved weighting model exists.
