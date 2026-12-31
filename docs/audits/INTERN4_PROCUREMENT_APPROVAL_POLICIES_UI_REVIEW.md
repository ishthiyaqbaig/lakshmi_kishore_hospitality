# Procurement approval policies — UI review

## Changes

- Added a Quality-aligned policy register, status and limit display, detail view, and permission-aware create, edit, approval request, approval and deactivation controls.
- Connected the workspace to the authenticated Procurement API. Creation and approval use idempotency keys. No approval limits are prefilled.
- Administration-managed policies link users to the governing Administration workflow instead of offering conflicting Procurement edits.
- Added a read-only API flag identifying Administration-managed policy versions. The register loads the relation with the policy query.
- Existing policies return to pending approval after editing. The configurator cannot approve their own policy in this interface. Server permissions and maker-checker enforcement remain authoritative.

## Preview

[Open approval policies](http://127.0.0.1:5210/portal/supply-chain?tab=Purchase+orders&procurement_view=Approval+policies)

The local acceptance database contains one explicitly synthetic pending policy with no limits configured. No approval or notification was issued. The preview uses the real local API and PostgreSQL database.

Screenshots are in `docs/audits/evidence/procurement-approval-policies-ui/`. The create view was captured with the authorized local administrator. Controls vary by permission.

## Verification

- Four focused frontend tests passed, covering access, creation, managed policies and independent approval.
- Targeted frontend lint passed.
- Django system check passed.
- Local API database connection verified as `nextcare_acceptance` on `acceptance-postgres`.
- Production frontend build and focused backend integration results are recorded below.

- Final TypeScript compilation and production build passed. Vite reported its existing large-chunk warning.
- The two focused database integration tests were interrupted during prolonged isolated setup after 318 seconds and did not produce a result. They remain unverified in this run.
- A read-only Django check confirmed the ownership indicator returns false for the persisted synthetic policy and true when the managed relation is attached in memory.
