# Inventory overview design review

## Status

Design approval pending. INV-AC-001 remains in progress. No other module has been redesigned.

## Baseline and scope

The implementation baseline is 0171178 and the acceptance evidence checkpoint is bf6fe61. The local design branch is feat/intern4-professional-dashboard-ui.

The Inventory Overview now uses a compact heading, permission-aware request shortcut, reporting toolbar, applied-scope indicators, four actionable KPI cards, and theme-aware charts. The daily movement chart uses bars so isolated nonzero postings remain visible. Existing detail views, activity, priority queue and store valuation remain available. Store valuation scrolls horizontally on narrow screens.

DashboardMetric is a reusable shared component. The overview uses existing NextCare theme tokens and supports regional overview labels and RTL layout.

## Files

- frontend/src/features/inventory/InventoryWorkspace.tsx
- frontend/src/features/inventory/inventoryDashboard.css
- frontend/src/features/inventory/inventoryOverviewText.ts
- frontend/src/components/shared/DashboardMetric.tsx
- frontend/src/components/shared/dashboardMetric.css
- frontend/dev/inventory-preview/capture-integrated.mjs
- docs/audits/evidence/inventory-professional-ui/

## Live verification

The integrated preview is at http://127.0.0.1:5210/portal/supply-chain?tab=Overview. Django runs on port 5211. A Django database query confirmed nextcare_acceptance, user nextcare_test_runner, and configured host acceptance-postgres. The dataset is synthetic. No shared Neon connection was used.

The dashboard displayed INR 530.00 valuation, 2 active items, 1 low-stock item, 0 out-of-stock items and 2 recent opening-stock movements. Store and category filters and the low-stock detail were exercised against the live API.

## Checks

- Production build and TypeScript compilation passed.
- Inventory frontend tests passed, 9 of 9.
- Focused ESLint passed for changed TypeScript files.
- Live browser checks passed at desktop 1440, tablet 900 and mobile 390 widths in light and dark modes without page-level horizontal overflow.
- Regional overview headings, Urdu RTL direction and keyboard focus were checked in the live browser.
- Screenshots are in evidence/inventory-professional-ui, including desktop, tablet, mobile, dark mode, Urdu RTL and a drill-down.

## Review limitations

The isolated dataset has no expiring batches, so the expiry chart shows its genuine empty state. Reporting ranges use the existing API period presets. Translation review by native speakers and a full accessibility audit remain appropriate before a wider rollout. The production build still reports its existing large-bundle warning.

No functional acceptance approval is recorded by this design review. No push, merge, production migration or deployment was performed.
