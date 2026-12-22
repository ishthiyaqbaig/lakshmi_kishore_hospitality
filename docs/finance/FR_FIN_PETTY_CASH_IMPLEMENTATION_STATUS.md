# FR-FIN Petty Cash Implementation Status

## Implemented foundations

- Hospital-scoped fund configuration with optional association to a same-hospital, active, postable asset account and an active cost centre.
- Department permission scope follows the fund cost centre. Department-scoped users cannot create or access a fund whose cost centre is outside their assigned department; a missing department association does not widen access.
- Custodian assignments require an active staff account with an active Finance workspace grant in the same hospital.
- Assignment rows are retained. A custodian can be revoked once with a required reason; active duplicate assignments are prevented by a partial unique constraint.
- Fund configuration, custodian assignment and revocation are audited. IAM permission catalog entries are added for custodian view, create and update. No role grants are inferred by the migration.

## Deliberate placeholders

The following remain unimplemented pending approved Finance rules, accounting mappings and operational ownership: fund limits and opening balances; cash issues and advances; claims and cash returns; replenishment; cash movement ledger and balance calculation; physical cash counts; shortage or excess approval; accounting posting; and operational reports. No balance or accounting movement is implied by linking a fund to an asset account.

## Deployment note

Finance migration `0022_petty_cash_configuration_and_custodians` and IAM migration `0008_finance_petty_cash_custodian_permissions` have not been applied to shared Neon. Apply them only through the approved release process after migration review and verification in an approved isolated database.
