# FR-INV cross-module mapping

- Procurement submits canonical goods-receipt inputs; Inventory posts stock exactly once.
- Pharmacy, OT and CSSD consume Inventory through assigned-side contracts; Inventory remains owner of ledger and batches.
- Notifications consume Inventory alert events without modifying balances.
- Reporting consumes movement, valuation and reconciliation endpoints read-only.

External modules must not write Inventory balances directly.
