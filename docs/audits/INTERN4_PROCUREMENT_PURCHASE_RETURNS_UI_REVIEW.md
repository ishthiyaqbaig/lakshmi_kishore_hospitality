# Procurement purchase returns UI review

## Implemented
- Quality-aligned return register with status filtering, pagination, responsive layout and record details.
- Guided draft creation from inspected receipts, with source-specific remaining quantities and line reasons.
- Explicit dispatch confirmation with optional reference. Accepted-stock reversals remain governed by the existing Inventory and Finance checks.
- Scoped receipt return options and hospital/department-scoped return reads and actions. Return labels include supplier, order and receipt references.

## Verification
- Procurement frontend suite: 30 tests across 9 files passed. Focused ESLint and production build passed, with the existing large-bundle warning.
- Focused isolated backend test `test_purchase_return_workspace_options_are_scoped_and_deduct_drafts` passed. Django checks passed.
- Neon preview opened at http://127.0.0.1:5217/portal/supply-chain?tab=Purchase+orders&procurement_view=Purchase+returns. The authorized register currently has no records. No Neon data was seeded or modified for this review.

Changes are local pending review. Use Create return to inspect the guided form. A return requires an inspected receipt with eligible quantities.
