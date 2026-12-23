# Petty Cash Fund Setup Implementation

## Scope completed

- Fund records can be associated with an active, postable asset account and an active cost centre in the same hospital.
- A fund's account/cost-centre association is returned by the API and included in the Finance workspace.
- Custodian assignment requires an active staff identity with an active Finance workspace grant resolving to the same hospital.
- Only one current custodian may be assigned to a fund. Reassignment requires revoking the current assignment first.
- Assignment history is retained. Revocation requires a reason and records its actor and timestamp.
- Dedicated IAM catalog entries control custodian history view and assignment/revocation. Role bindings remain an explicit IAM owner task.
- API changes and the Finance workspace are covered by the OpenAPI contract and frontend tests.

## API

- `POST /api/v1/finance/petty-cash-funds/` accepts optional `cash_account` and `cost_centre` identifiers.
- `PATCH /api/v1/finance/petty-cash-funds/{fund_id}/` updates those associations.
- `GET /api/v1/finance/petty-cash-funds/{fund_id}/custodians/` returns current and revoked assignment history.
- `POST /api/v1/finance/petty-cash-funds/{fund_id}/custodians/` accepts `custodian_id`.
- `POST /api/v1/finance/petty-cash-funds/{fund_id}/custodians/{assignment_id}/revoke/` accepts a required `reason`.

## Safety and deployment

- Tenant checks are enforced in serializers and API querysets. The database migration adds integrity triggers for fund/account/cost-centre hospital ownership and protects assignment history from deletion or identity edits.
- Migration `finance.0020_petty_cash_account_cost_centre_custodian` depends on Finance `0019` and IAM `0007`.
- Migration `iam.0007_finance_petty_cash_custodian_permissions` adds catalog entries only. It does not grant them to roles.
- No migration has been applied to Neon or another shared database.
- Cash issue, settlement, return, replenishment, cash count, variance approvals, balances, and journal posting remain separate operational workflows. They are not enabled by these setup changes.
- Operational cash postings remain blocked until approved Finance posting mappings and the transaction lifecycle are available.

## Verification

- Frontend component regression tests cover fund/account/cost-centre submission and custodian assignment/revocation request payloads.
- Backend regression coverage exercises account/cost-centre association, hospital-scoped assignment, duplicate active custodian rejection, revocation reason and retained history.
- The full frontend suite was run. It had 297 passing tests and four failures in existing ER, IPD, and Administration tests. Focused Intern 3 suites, including the petty cash setup tests, passed.
- Django system checks, offline migration graph validation, Python compilation and OpenAPI YAML parsing passed.
- Backend migration-backed test execution was attempted with a temporary loopback PostgreSQL instance, but the isolated command session did not return pytest output and was stopped. Backend runtime behavior remains unverified.
