# Procurement purchase orders UI review

## Implemented
- Quality-aligned purchase order register with status filtering, pagination and responsive layout.
- Draft creation with optional requisition and selected quotation, editable direct-order lines and calculated line totals.
- Order details, receipt status and explicit confirmation for permitted submit, approve, reject and cancel actions.
- Existing approval policy and maker-checker controls remain authoritative.
- Scope order reads and lifecycle actions to the active hospital and authorized department. Validate supplier and linked references on creation.

## Verification
- Procurement frontend tests passed, 24 tests across 7 files.
- Targeted purchase order API scope, idempotency and submission test passed.
- Django checks, focused ESLint, TypeScript and production build passed.
- Production build retains the existing large bundle warning.
- One synthetic draft was created via the authenticated preview against isolated nextcare_acceptance on acceptance-postgres. No shared Neon access.
- Preview is available at http://127.0.0.1:5210/portal/supply-chain?tab=Purchase+orders&procurement_view=Purchase+orders

## Review
Open Details to inspect the linked order and its permitted actions. Creating a draft does not approve or transmit an order. Approval remains subject to the configured policy and maker-checker rules.
