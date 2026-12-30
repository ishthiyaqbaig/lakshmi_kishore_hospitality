# Inventory Stock Alerts UI review

## Changes
- Quality-aligned responsive workspace with alert category counts, store and expiry-window filters, search, pagination, refresh, and clear empty/error/loading states.
- Reads the existing inventory alerts endpoint. Category counts come from its returned rows.
- Batch quarantine, release and disposal use existing lifecycle endpoints with idempotency keys and a reason. Disposal requires explicit confirmation. The backend remains responsible for authorization, store scope and lifecycle validation.
- No backend changes or shared database access.

## Preview and evidence
[Stock Alerts](http://127.0.0.1:5210/portal/supply-chain?tab=Stock&inventory_view=Stock+Alerts) runs against the isolated local acceptance environment.

Screenshots are in [inventory-stock-alerts-ui](evidence/inventory-stock-alerts-ui/). The preview contains one synthetic low-stock alert and no alerts in the other categories. Empty-state and theme views were captured without changing stock.

## Verification
- Stock Alerts, Stock Verification and Transfers & Returns focused tests: 6 passed.
- Stock Alerts tests rerun after final table adjustment: 2 passed.
- Targeted lint passed.
- Final TypeScript and production build passed. Vite reported the existing large bundle warning.
- Browser capture verified desktop, mobile, light/dark and empty state. No live batch mutations were performed.

## Review
Design approval pending. Batch actions were covered by focused frontend tests; the preview did not contain quarantined or expiring batches for interactive mutation verification.
