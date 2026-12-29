# Finance / Inventory handoff for Intern 3

**Purpose:** record the boundary for FIN-021 source reconciliation and the Inventory-to-Finance general-ledger gap. This note does not reopen the Inventory implementation task and does not approve accounting treatment.

## Ownership boundary

- **Inventory owns:** stock quantities, receipts/issues, consumption, disposal, adjustments, write-offs, shortage/loss records, valuation calculations and inventory audit history.
- **Finance owns:** approved account mappings, recognition policy, journal creation/validation, financial approvals, GL posting and reversals.
- **Integration layer owns:** versioned transaction event contract, hospital/source identity, idempotency, retries/failure acknowledgement, isolation and cross-system auditability.

## Current source evidence

The Finance workspace can view Inventory valuation and reconciliation paths under the existing R-11 access. That is read/report access and does not establish permission or a contract to create journals.

Previously inspected FR-INV sources include:

- `backend/apps/inventory/views.py` — valuation and reconciliation API views; current Finance-workspace visibility is not evidence of GL posting.
- `backend/apps/inventory/models.py`, `serializers.py`, `services.py` — Inventory stock and valuation domain behavior.
- `backend/apps/finance/models.py`, `serializers.py`, `services.py`, `views.py` — Finance journal, mapping and subledger behavior.
- `backend/apps/procurement/contracts.py` and Finance AP import code — existing FR-PRO AP contract path; do not duplicate it.
- Existing FR-PHM/settlement source handoff — inspect its established consumer before designing another event.

No approved FR-INV event-to-account contract was evidenced for the transactions below. No guessed debit/credit or valuation treatment is added here.

| Inventory event | Quantity/valuation source | Finance event/GL status | Current classification |
|---|---|---|---|
| Consumption | Inventory owns source movement and valuation. | No approved mapping/recognition contract evidenced. | BLOCKED — FINANCE POLICY APPROVAL |
| Disposal | Inventory owns disposal record and quantity/valuation effect. | No approved disposal account or recognition timing evidenced. | BLOCKED — FINANCE POLICY APPROVAL |
| Adjustment | Inventory owns adjustment and audit. | No approved adjustment-to-account contract evidenced. | BLOCKED — FINANCE POLICY APPROVAL |
| Write-off | Inventory owns write-off source record. | No approved account mapping or approval threshold evidenced. | BLOCKED — FINANCE POLICY APPROVAL |
| Shortage/loss | Inventory owns source shortage/loss record. | No approved loss classification or GL contract evidenced. | BLOCKED — FINANCE POLICY APPROVAL |
| Valuation change | Inventory owns valuation method/calculation. | No approved valuation event/recognition contract evidenced. | BLOCKED — FINANCE POLICY APPROVAL |

These statuses mean a financial posting must remain blocked; they do not mean Inventory’s operational record is absent.

## Policy inputs required before implementation can post

- Approved inventory asset and expense/write-off/loss account mappings.
- Approved accounting recognition timing and whether revaluation is posted.
- Approved valuation method, cost convention and treatment of rounding.
- Approved department/cost-centre attribution rules.
- Approved adjustment/disposal/write-off authority and approval limits.
- Approved versioned event schema, source IDs, idempotency key, retry/acknowledgement and reversal/correction rules.

## Safe technical work

Intern 3 may independently implement contract validation, inbox deduplication, hospital/source ownership validation, retry/failure audit, inactive mapping configuration and synthetic tests in an isolated database. The consumer must return a clear fail-closed outcome when approved mappings or policy are absent and must not create a partial journal. Synthetic test mappings must never be represented as hospital-approved configuration.

## Acceptance tests after owner decisions

1. Missing mapping for each event type rejects the Finance handoff without partial journal lines.
2. An isolated, explicitly synthetic approved configuration creates a balanced event exactly once.
3. Replayed source event and posting request do not create duplicate journals.
4. Cross-hospital source IDs are rejected and not queryable through another tenant.
5. Failed posting preserves an auditable retry state and creates no partial financial records.
6. Reversal/correction follows the owner-approved rule and preserves the original audit trail.

**Current conclusion:** valuation and reconciliation visibility does not complete FIN-021 for Inventory. Until the Finance owner approves the mappings and event policy, the Inventory-to-Finance GL handoff remains blocked and no Inventory transaction should post using inferred accounts.

## Verification follow-up

The isolated PostgreSQL test backend/apps/inventory/tests.py::test_inv_r11_finance_workspace_reads_are_read_only_and_hospital_scoped passed. It verifies the read boundary only. No FR-INV consumer, mapping, journal or Inventory change was introduced. Intern 4 retains source ownership and Intern 3 awaits the approved event and mapping contract.

## Latest isolated check

The combined 206-test run passed test_inv_r11_finance_workspace_reads_are_read_only_and_hospital_scoped and both Procurement cases listed in the Finance test report. These establish scoped report reads and selected AP controls. Invoice exception checks cover AR/AP only. No approved movement-to-journal mapping, Inventory accounting event replay or GL reversal was verified. Intern 4 should provide movement identity, correction references and valuation evidence. Intern 3 should validate approved mappings and atomic posting after the owners agree on a versioned contract.

## Source reconciliation scope

The Finance exception list now checks invoice identity against journal sources and line totals. These checks start at AR/AP. They do not convert Inventory movements into liabilities. Preserve the Procurement handoff for eligible supplier invoices. Direct consumption, disposal, adjustments, losses and valuation changes still need owner-approved recognition and source contracts.
