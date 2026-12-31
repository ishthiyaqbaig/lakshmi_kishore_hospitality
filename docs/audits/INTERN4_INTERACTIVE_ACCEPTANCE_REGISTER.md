# Intern 4 interactive acceptance register

Baseline 0171178 on feat/intern4-final-implementation. FR-WEB remains frozen.
Environment is the local React application at http://127.0.0.1:5210 with Django
ASGI on 5211, dedicated Redis and PostgreSQL database nextcare_acceptance.
Django connection identity was verified before seeding. No shared Neon access,
production migration, external communication or existing website restart.

## Inventory requirement scenarios

The identifiers below are acceptance scenario IDs. They map to implemented
FR-INV contracts and the requirements in the Inventory implementation report,
API handoff and current source. Only one scenario may be in progress at a time.

| ID | Requirement | Route / contract | Status |
| --- | --- | --- | --- |
| INV-AC-001 | Dashboard overview, filters and scoped KPIs | Supply Chain Overview / inventory/overview | IN PROGRESS |
| INV-AC-002 | Item and category masters | Stock Requests / items, categories | NOT RUN |
| INV-AC-003 | Store management and assignments | Stock Requests / stores, assignments | NOT RUN |
| INV-AC-004 | Opening stock | Stock Requests / opening-stock | NOT RUN |
| INV-AC-005 | Stock receipts | Stock Requests / receipts | NOT RUN |
| INV-AC-006 | Department requests and stock issues | Stock Requests / requests, issues | NOT RUN |
| INV-AC-007 | Stock returns and disposition | Transfers & Returns / returns | NOT RUN |
| INV-AC-008 | Transfer dispatch | Transfers & Returns / transfers | NOT RUN |
| INV-AC-009 | Transfer receipt and discrepancy resolution | Transfers & Returns / receive, transfer-discrepancies | NOT RUN |
| INV-AC-010 | Batch and expiry management | Stock Alerts / batches and FEFO contracts | NOT RUN |
| INV-AC-011 | Physical verification and recount | Stock Verification / verifications | NOT RUN |
| INV-AC-012 | Stock adjustments | Stock Verification / adjustments | NOT RUN |
| INV-AC-013 | Independent approval controls | Requests and adjustments / approve and reject | NOT RUN |
| INV-AC-014 | Immutable stock ledger | Reports / movements | NOT RUN |
| INV-AC-015 | Valuation | Reports / valuation | NOT RUN |
| INV-AC-016 | Departmental consumption | Stock Requests / consumptions | NOT RUN |
| INV-AC-017 | Alerts and scoped drill-downs | Stock Alerts / alerts and overview details | NOT RUN |
| INV-AC-018 | Reports and exports | Reports / report export | NOT RUN |
| INV-AC-019 | Procurement goods receipt integration | Procurement receipt contract / Inventory posting | NOT RUN |
| INV-AC-020 | Finance valuation integration | Valuation and reconciliation read contracts | NOT RUN |

## INV-AC-001 — Dashboard overview

Status IN PROGRESS. Owner decision pending. No scenario is approved yet.

Route http://127.0.0.1:5210/portal/supply-chain (Overview).
Sign in as the isolated synthetic demo.inventory account. Select Central
Medical Store (Demo), SYN-INV — Synthetic supplies, and Last 30 days. Select
Apply, inspect KPI cards, category and store valuation, availability,
priority attention and recent stock activity. Select Refresh to check persistence.
The browser currently shows the applied filter scope.

Synthetic prerequisites were created through the authenticated API:
SYN-GLOVE, 20 each at INR 25.00, reorder level 5; SYN-MASK, 3 each at
INR 10.00, reorder level 5. Both are non-expiry-tracked. Opening balances
were recorded in CENTRAL-01. Expected valuation INR 530.00, two active
items, one low-stock item, zero out-of-stock items and zero expiring or
expired batches. Two opening movements should appear. No expiry chart
activity is expected for these items.

Observed the populated dashboard and the applied scope. The browser's
filtered overview and movements requests returned HTTP 200. The database
contains two opening_stock ledger rows, the two expected balances, one
category-created event, two item-created events and two stock-opened audit
events. Dashboard reads do not post inventory movements. The browser
screenshot was inspected in the in-app browser; no screenshot file was
saved. No application defect identified in this initial view.

Negative check for later owner inspection: an unassigned store must be
denied, and invalid period values must return validation errors. The scoped
backend tests passed in the preceding technical reconciliation. Interactive
negative checks have not been performed in this scenario.

Corrections None. The isolated runtime needed a dedicated Redis service
and a trusted local CSRF origin for normal login. The acceptance backend
uses ASGI for realtime connections. No product security settings changed.

Decision Pending APPROVE, CHANGE or HOLD.

## Remaining modules

Procurement, Communications, Administration, Identity and Access, System
Administration and Quality regression verification remain NOT RUN. Complete
Inventory and obtain explicit owner decisions before advancing in order.
Clinical governance approval and production activation remain outside this
local acceptance session.
