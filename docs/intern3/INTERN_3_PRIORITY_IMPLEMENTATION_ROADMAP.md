# Intern 3 — Priority Implementation Roadmap (Reconciled)

**Audit Date:** 2026-12-31  
**Current Branch:** `integration/full-stack-44-modules` (`54b9d0e` + P0 fixes)  
**Latest Finance/Billing Branch:** `origin/feature/finance-hrms-integration` (`ac71863`)

---

## Phase 0 — Environment & Verification Baseline (Immediate Next Step)

| Order | Scope | Action | Acceptance Criteria | Policy Needed |
|---|---|---|---|---|
| 0.1 | All 9 modules | Provision `backend/.venv` + isolated loopback PostgreSQL 18 + `frontend/node_modules`; run `pytest`, `vitest`, `tsc`, `vite build`, `ruff`, `eslint`, `manage.py check` | All 314 backend & 116 frontend tests executed & passing; 0 lint/type/migration-drift errors | No |

---

## Phase 1 — P0: Branch Reconciliation & Porting P0 Fixes

| Order | Req IDs | Module | Action | Status on `54b9d0e` | Status on `ac71863` |
|---|---|---|---|---|---|
| 1.1 | `PAY-015` | PAY | Port `request_hospital_id` filtering on `payments/views.py` to `feature/finance-hrms-integration` | **Fixed in source** (verif pending) | **Open P0** |
| 1.2 | `PRL-006, 010, 011, 013` | PRL | Port `request_hospital_id` filtering on `payroll/views.py` to `feature/finance-hrms-integration` | **Fixed in source** (verif pending) | **Open P0** |
| 1.3 | `FIN-011, FIN-019` | FIN | Attachment scan task imports (`scan_finance_journal_attachment_task`) | **Fixed in source** (verif pending) | **Already fixed** |
| 1.4 | `FIN-017` | FIN | Financial adjustment routes (`/financial-adjustments/*`) | **Fixed in source** (verif pending) | **Already fixed** |
| 1.5 | `GOV-035` | GOV | `ApprovalPolicyTransitionView` view-layer permission enforcement | **Fixed in source** (verif pending) | Not present on branch |

---

## Phase 2 — P1: Branch Merge & Core Missing SRS Functionality

1. **Merge/Reconcile `feature/finance-hrms-integration` (`ac71863`) with `integration/full-stack-44-modules` (`54b9d0e`)** to bring Finance migrations `0028`–`0045` (`FIN-003`, `FIN-018`, `FIN-021`, `FIN-022`, `BIL-002`, `BIL-018`, `BIL-019`) together with Quality/Administration (`GOV-015`–`040`) and the P0 fixes above.
2. **Owner Policy Approvals:** Obtain written Finance/HR/Legal sign-off for COA taxonomy, opening balances, bank CSV direction, tax/cash-flow rules, BIL/PAY/INS/GOV/PRL GL mappings (`FIN-021`–`023`, `BIL-024`), GOV empanelment/tariffs (`GOV-013`), and PRL statutory rates (`PRL-008`).
3. **BIL / PAY / INS / HR / ATT / PRL Remaining P1 Gaps:**
   - `INS-014`: Implement backend `/insurance/reports/claims/` endpoint.
   - `PAY-004, 008, 013`: Wire `bank_transfer`/`cheque` in frontend; implement advance deposit wallet (`PAY-008`/`BIL-016`) and payment reversal (`PAY-013`).
   - `BIL-007, 014, 020`: Add `IPD` `InvoiceType`, package billing (`BIL-014`), and wire `OutpatientPayerSelectionView` in `BillingWorkspace.tsx`.
   - `HR-007`, `ATT-002, 003, 006`, `PRL-003, 009, 012, 014`: HR leave approval endpoint, ATT holidays/check-in UI & `hospital` FK, PRL Reject/Adjustment/Statutory/FIN-post UI.

## Phase 3 — P2: Verification of RPT & GOV Completeness

- `RPT-001`–`RPT-047`: 45/47 RPT requirements (including `RPT-038` doctor filter, `RPT-039` status filter, and `RPT-041` allowlisted sorting) are implemented in source (`Verification Pending`); `RPT-012` (expense GL recognition) and `RPT-029` (Finance opening balances & period-close policies) remain `Partially Implemented` pending approved `FR-FIN` policy/mappings. Execute isolated PostgreSQL + Vitest + E2E verification.
- `GOV-001`–`GOV-040`: Execute isolated PostgreSQL + Vitest + E2E verification for all 39 source-complete GOV requirements.

- `RPT-002`–`RPT-047`: Build frontend UI for all 31 backend-only report/filter/drilldown/export views; add `bank_transfer`/`cheque` to `financial_summary`; implement HR/ATT/PRL/FIN-expense reports in `RPT`.
- `GOV-023`–`028`, `GOV-036`–`038`: Complete Quality checklists/measurements/exports UI and `SYS` backup/operations API connectivity.

## Phase 4 — P3: External Dependencies

- `INS-015, 016`, `GOV-006, 007`, `PAY-016`, `ATT-012`: Connect external payer/scheme portals, `apps.documents` binary storage, payment gateway, and biometric hardware adapters upon vendor/authority contract approval.
