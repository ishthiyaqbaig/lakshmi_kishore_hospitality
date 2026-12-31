# Procurement Suppliers UI review

## Changes
- Quality-aligned supplier directory with server-side search, active status filter, pagination and refresh.
- Read-only details and permission-controlled creation and editing.
- Forms cover supported contact, tax, address and payment terms fields. Supplier code remains read-only after creation. Deactivation requires confirmation.
- Existing procurement API performs authorization and validation. No backend changes.
- Supplier navigation is linkable and preserves the selected procurement section.

## Preview
[Suppliers preview](http://127.0.0.1:5210/portal/supply-chain?tab=Purchase+orders&procurement_view=Suppliers)

The effective database connection was verified as PostgreSQL host acceptance-postgres, database nextcare_acceptance. Three explicitly synthetic suppliers were created through the local API for review. No shared database was used.

[Desktop, mobile, light and dark evidence](evidence/procurement-suppliers-ui/) includes directory, details and creation views.

## Verification
- Procurement frontend tests 5 passed across 2 files.
- Targeted lint, TypeScript and production build passed. Vite reported the existing large bundle warning.
- Live local preview verified directory loading and synthetic creation. Editing and permission restrictions were tested with focused frontend tests.
- Design approval pending. No remote changes or deployment.
