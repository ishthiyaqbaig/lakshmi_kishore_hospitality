# FR-INV gap register

Status date: 2026-12-21. This is a code-audit baseline, not an acceptance claim.

| Requirement area | Existing backend | Existing frontend | Tests/evidence | Status | Verified gap / next action |
| --- | --- | --- | --- | --- | --- |
| Canonical ledger and batch balances | `StockBatch`, append-only `StockMovement`, transactional services | Generic supply-chain tables | `backend/apps/inventory/tests.py` (11 test classes) | IMPLEMENTED_NOT_VERIFIED | Run the complete inventory test suite and PostgreSQL concurrency tests before acceptance. |
| Masters, stores and assignments | Categories, items, stores and store assignments API | Generic supply-chain operational forms | Inventory tests present | IMPLEMENTED_NOT_VERIFIED | Verify UI coverage and store deactivation obligations. |
| Requests, issues, reservations, returns | Requests, FEFO issue/consumption, reservations and returns endpoints | Generic operational request table/actions | Inventory tests present | IMPLEMENTED_NOT_VERIFIED | Verify full/partial issue browser workflow and cross-module handoffs. |
| Transfers | `POST /inventory/transfers/` exists | No dedicated receiving workflow found | `transfer_stock_op` inspected | PARTIALLY_IMPLEMENTED | Verified non-compliance: the service immediately posts both `TRANSFER_OUT` and `TRANSFER_IN`, increases the destination batch, and has no in-transit/receive/partial-receive lifecycle. Extend this canonical model/service; do not add a parallel transfer ledger. |
| Verification and adjustments | Verification, adjustment create/approve/reject APIs | No dedicated workflow found | Services inspected | PARTIALLY_IMPLEMENTED | Adjustments already require reason, pending independent decision, requester self-decision denial, idempotency and locked posting. Risk thresholds are not configured (do not invent them). Verification captures batch baselines and variance without overwriting stock, but lacks explicit scheduled/ad-hoc type, recount, closure and adjustment-handoff lifecycle. |
| Batch expiry/quarantine/disposal | Batch lifecycle endpoints and FEFO services | Generic batch list only | Inventory tests present | PARTIALLY_IMPLEMENTED | Add purpose-built actions/tests if current UI does not expose authorized workflow. |
| Valuation, alerts, reconciliation | `/valuation/`, `/alerts/`, `/reconciliation/` | No purpose-built analytics dashboard found | Service implementations inspected | PARTIALLY_IMPLEMENTED | Reuse these canonical sources for the overview, not frontend calculations. |
| Overview analytics | No `/inventory/overview/` route found | No `InventoryWorkspace`/overview component found | No overview tests found | MISSING | Implement read-only authorized aggregation, filter semantics, KPI/chart/queue UI and tests. |
| Real API resilience | Existing shared client/operational workspace | Generic module shell; mock provider exists | Not verified | PARTIALLY_IMPLEMENTED | Ensure new inventory screens show explicit error states and never fall back to fabricated data in API mode. |
| Cross-module contracts | `backend/apps/inventory/contracts.py` includes Pharmacy contract functions | N/A | Contract source inspected | PARTIALLY_IMPLEMENTED | Publish complete API handoff; Pharmacy linkage is explicitly deferred in source. |
| Documentation and acceptance evidence | General inventory contracts only | N/A | No FR-INV report set found | MISSING | Produce required implementation, workflow, analytics, handoff and acceptance reports after verified work. |

## Dependencies and guardrails

- The inventory module already owns the canonical ledger; no parallel balance model will be introduced.
- `FR-PHM` mutation wiring is explicitly deferred in the existing contract source.
- No destructive database operation, shared Neon reset, or integration-branch merge is authorized.
- The assigned branch was rebased onto `integration/full-stack-44-modules`; an unrelated stale Nginx change was intentionally omitted in favour of the current verified Compose configuration.
- Pytest uses `config.settings.test` and PostgreSQL. Baseline execution is blocked safely: `test_neondb` already exists and has an active connection, so Django cannot recreate it. The test command exited with an error before the first test; no shared database was dropped or altered. An isolated database/branch or a permitted dedicated test database is required for live regression and concurrency evidence.
