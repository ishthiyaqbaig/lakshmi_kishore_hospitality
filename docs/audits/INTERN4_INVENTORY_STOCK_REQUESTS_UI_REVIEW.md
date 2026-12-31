# Inventory Stock Requests — UI review

## Scope
Redesigned the Stock Requests workspace in the existing Inventory visual language. The screen uses live isolated Django APIs and synthetic preview records.

## Changes
- Responsive request list with status filtering, pagination, priority and contextual actions.
- Permission-aware creation and workflow controls, validated quantities and supported priorities.
- Independent lookup loading, direct section navigation and light/dark styling.
- Existing Inventory operations remain available.

## Review evidence
See [screenshots](evidence/inventory-stock-requests-ui/). The isolated preview contains two synthetic requests. Department names are restricted for the preview storekeeper role, so the list displays department references and the creation form accepts a department ID when directory access is unavailable.

## Verification
- Inventory focused tests: 10 passed across 3 files.
- TypeScript and production build passed. Vite reported its existing large-chunk warning.
- Focused ESLint passed.
- Live isolated preview verified with desktop and mobile captures in light and dark modes.

## Acceptance
Visual review is pending. Formal functional acceptance has not been recorded. No shared database, deployment, push or merge was used.
