# FR-INV API handoff

Inventory is canonical for stock balances, movement history, batch availability, verification and adjustment posting.

## Operational endpoints

- `GET /api/v1/inventory/overview/` — authorized overview and action queue.
- `POST /api/v1/inventory/requests/` — departmental request; creates no stock movement.
- `POST /api/v1/inventory/requests/{id}/approve/` and `/reject/` — independent request decisions.
- `POST /api/v1/inventory/issues/` — approved-request issuance only.
- `POST /api/v1/inventory/transfers/`, `/receive/`, and discrepancy resolution — two-stage transfers.
- `POST /api/v1/inventory/verifications/` and lifecycle subresources — scheduled/ad-hoc count, recount and review.
- `POST /api/v1/inventory/adjustments/{id}/approve|reject/` — independent adjustment decisions.

Mutating calls accept `Idempotency-Key`. Store, hospital, permission and lifecycle checks are enforced server-side.
