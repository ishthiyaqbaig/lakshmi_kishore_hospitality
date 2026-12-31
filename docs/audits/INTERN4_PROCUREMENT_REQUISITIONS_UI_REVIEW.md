# Procurement requisitions — UI review

## Implementation

- Added a Quality-aligned requisition register with department and status filters, pagination, details, and loading, empty and error states.
- Added a multi-item draft form, optional inventory catalog links, requested date, justification and estimated prices.
- Added permission-aware submission, approval, rejection and cancellation from the selected record. Approval uses the existing maker-checker workflow.
- Restored quotation comparison from requisition details for users with quotation viewing permission.
- Added a read-only department lookup scoped to the active hospital and requisition viewing permission. Requisition reads and creation now enforce the active hospital boundary.

## Preview

[Open requisitions](http://127.0.0.1:5210/portal/supply-chain?tab=Purchase+orders&procurement_view=Requisitions)

The isolated local preview contains two synthetic requests, one draft and one submitted. No approval was issued. The preview uses the real local API and the isolated acceptance PostgreSQL database.

Screenshots are in `docs/audits/evidence/procurement-requisitions-ui/`. Controls depend on the signed-in account's permissions.

## Verification

- Django system check passed.
- TypeScript and production build passed, with the existing Vite large-chunk warning.
- Procurement frontend tests passed, 13 tests across 4 files.
- Targeted frontend lint passed.
- Signed-in local API check returned the authorized department list and requisitions. The local database connection was verified as `nextcare_acceptance` on `acceptance-postgres`.
- Focused backend permission tests are recorded below.

- The three focused backend database tests exceeded the 90-second limit during setup and were stopped. Their results remain unverified. Department and hospital boundary regression tests were added for a subsequent run.
