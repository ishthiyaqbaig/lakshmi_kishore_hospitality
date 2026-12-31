# Procurement goods receipts UI review

## Implemented

- Quality-aligned receipt register with inspection filters, pagination, progress and detail views.
- Guided receipt entry against approved purchase orders, with outstanding quantities, target store, delivery reference, batch and expiry.
- Line-level inspection with partial acceptance, rejection and quarantine quantities. Inventory posting is a separate confirmed action and requires mapped inventory items and a target store.
- Existing permission and idempotency controls remain in force. Receipt reads and actions are scoped to the active hospital and authorized department.

## Verification

- Production TypeScript/Vite build passed; existing large-bundle warning remains.
- Procurement frontend suite passed: 27 tests across 8 files. Focused ESLint and Django system checks passed.
- Focused backend test `test_goods_receipt_workspace_scope_and_inspection` passed (1 test) against a separate test database on the isolated preview PostgreSQL server.
- Preview uses synthetic records in `nextcare_grn_preview`, with an internal Docker network and local API. No shared Neon connection was used.

## Review

Open http://127.0.0.1:5214/login/supply-chain and sign in with `admin.test`. Use the authorized local preview account. Navigate to Supply Chain → Purchase orders → Goods receipts. The register contains a synthetic pending receipt; an approved sample order is available for recording another receipt. Review inspection and posting separately. Changes remain local pending review.
