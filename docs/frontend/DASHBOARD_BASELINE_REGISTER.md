# NextCare Dashboard Baseline Register

This register records the selectively integrated frontend baseline. A dashboard is not marked runtime-approved until it is verified from the authoritative integration checkout.

| Role/module | Canonical route | Canonical component | Integrated reference | Status |
|---|---|---|---|---|
| Hospital Administrator | `/portal/administration` | `AdministrationWorkspace` | `6edc402` | Pending ADM-ENV-001 verification |
| Inventory Manager | `/portal/supply-chain` | `InventoryWorkspace` | `5bc3058` | Pending runtime verification |
| Procurement | `/portal/supply-chain` → Purchase orders | `ProcurementWorkspace` | `6edc402` | Pending runtime/API verification |
| Public website | `/` | `PublicCare` | `f52bc2f` | Frozen; preserve |
| Login | `/login/*` | `PortalLogin` | `488ffab` | Pending runtime verification |

The remaining role dashboards remain sourced from the authoritative integration branch and are not redesigned by this reconciliation.
