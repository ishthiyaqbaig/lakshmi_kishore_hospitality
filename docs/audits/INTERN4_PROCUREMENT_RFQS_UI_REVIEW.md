# Procurement RFQs — UI review

## Changes

- Added a Quality-aligned RFQ register with status filtering, pagination, record details and responsive layouts.
- Added an issuance form with eligible requisitions, multiple supplier selection, response deadline and notes.
- Replaced manual UUID entry with a confirmation for closing an issued RFQ.
- Fixed the supplier payload to use `invited_supplier_ids` and added idempotency support to issuance.
- Added read-only requisition and supplier names to RFQ responses. RFQ access and supplier selection respect the active hospital.
- Supplier listings now exclude suppliers assigned to other hospitals while retaining legacy unassigned suppliers.

## Preview

[Open RFQs](http://127.0.0.1:5210/portal/supply-chain?tab=Purchase+orders&procurement_view=RFQs)

The isolated local acceptance database contains two synthetic RFQs, one issued and one closed. No supplier notification was sent. Screenshots are in `docs/audits/evidence/procurement-rfqs-ui/`.

## Verification

- Django system checks passed.
- TypeScript and production build passed, with the existing Vite large-chunk warning.
- Procurement frontend tests passed, 17 tests across 5 files. Targeted lint passed.
- Signed-in local API verification confirmed issuance, replay with the same idempotency key, and closure. The database was verified as `nextcare_acceptance` on `acceptance-postgres`.
- The focused backend regression result is recorded below.

- Focused backend regression passed, `test_rfq_issuance_is_scoped_and_idempotent` (1 passed).
