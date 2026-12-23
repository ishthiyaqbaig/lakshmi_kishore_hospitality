# Intern 3 Master Baseline

**Inspection date:** 2026-12-19  
**Repository:** `D:\lakshmi_kishore_hospitality`  
**Branch / HEAD:** `integration/full-stack-44-modules` / `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`  
**Scope:** FIN, INS, GOV, RPT, BIL, PAY, HR, ATT and PRL

## Repository state

- Branch tracks `origin/integration/full-stack-44-modules` and is one local commit ahead.
- The local commit is `ad5a9ed chore(docker): configure local dev services`; its parent is `7e32f276ed4df2c9a075734f4b55b10d642bcc87`.
- Existing worktree changes at inspection: modified `backend/apps/finance/tests.py`; untracked `.vite-cache/`, `docs/intern-3/INTERN_3_COMPLETE_BASELINE_AUDIT.md`, and `docs/intern-3/INTERN_3_COMPLETE_VERIFICATION_REPORT.md`.
- No staged changes were present. These paths were preserved. This baseline and the related matrix/tracker are new documentation files.
- `.env.local` is present but was not opened. No credential values were read.
- No `AGENTS.md` was found in the checkout.

## Requirement sources and authority

The user assigned all nine modules listed above to Intern 3. That direct scope controls this work.

The provided `NextCare Hospital Management & ERP.docx` is titled **Four-Developer Implementation Plan and Technical Handover**, dated 2026-12-10, and records an old audited `main` commit (`2cbc3e83b521c78fc84d5a4f74e6f3179417f12f`). It is not the original BRD/FRD/SRS. It describes a proposed four-developer allocation, explicitly calls some allocations proposed, references separate `Implementation.txt`, `ux.txt`, and other documents, and says it does not authorize rewriting existing working code. Those referenced source documents and a standalone Intern 3 allocation were not found in this checkout. The DOCX therefore provides functional guidance, technical guardrails, integration acceptance scenarios and historical baseline context; its old feature status is not current implementation evidence.

The user’s pasted master instruction supplies the nine-module scope and completion gates. Existing current-code reports (`INTERN_3_COMPLETE_VERIFICATION_REPORT.md`, `FIN_COMPLETION_REPORT.md`, Finance/integration docs) provide additional static evidence, but historical test results tied to other commits are not treated as current runtime proof.

## Architecture inventory

- Backend: Django/DRF domain apps in `backend/apps/`; shared routing and settings in `backend/config/`.
- Frontend: React/TypeScript feature workspaces in `frontend/src/features/`; shared route selection in `features/iam/WorkspaceView.tsx`, registry in `features/modules/moduleRegistry.ts`, and generic operational pages in `features/modules/OperationalModuleWorkspace.tsx`.
- Database: PostgreSQL-only test settings. `config.settings.test` inherits `DATABASE_URL` or PostgreSQL variables from `base.py`; it does not force an isolated target.
- API documentation: `contracts/openapi/nextcare-v1.yaml` and event schemas.
- Local environment: `.env.local` exists and is ignored. Docker’s normal application configuration uses it; according to the handoff it points to shared Neon. It must not be used for test writes.

## Existing evidence from this inspection

- Static source, routes, migrations, tests and integration documentation exist for all nine modules.
- Finance migration graph loads offline with 10 Finance migrations. Other inspected chains: INS 1, GOV 1, RPT 1, BIL 4, PAY 3, HR 1, ATT 2, PRL 1.
- Full frontend test suite: 43 files, 187 tests passed. These are unit/component tests and do not establish live persistence.
- Frontend ESLint: exit 0, seven warnings. Prettier check: failed for 168 files; no formatting changes were applied.
- Backend Ruff across all nine apps: passed. `manage.py check --tag models --settings=config.settings.test`: passed. Offline Finance migration graph load: passed. `git diff --check`: passed.
- PostgreSQL port 55439 and application ports 8000, 8010, 5173, 8080 and 8081 had no listeners. No database tests, migrations, API runtime walkthrough or browser inspection were performed in this baseline.
- Database environment names were unset in the current process. No values from `.env.local` were read.

## Nine-module baseline

All statuses concern whole workflows. Source presence or mocked component tests do not prove runtime completion.

| Module | Baseline status | Implemented source areas | Main known gaps / dependencies |
|---|---|---|---|
| FIN | PARTIALLY_IMPLEMENTED | COA, fiscal years/periods, journal workflow and PostgreSQL lifecycle triggers, ledger/trial balance, provisional P&L/balance sheet, cost centres, bank statement import/reconciliation, private journal attachment metadata, audit and settlement/payroll posting paths. | Runtime acceptance; vouchers, AR/AP, supplier invoices, expenses/petty cash, complete statements, tax; approval-role policy, fiscal calendar, mappings, opening balances, bank direction, cash-flow classifications; scanner and retention policy. |
| INS | PARTIALLY_IMPLEMENTED | Insurer/TPA and patient policy records, local eligibility/preauth, claim lifecycle, documents, copay, settlement, receivables, idempotency/audit and outbox. | No approved live payer adapter/contracts or verified external response/remittance flow; E2E UI/API and settlement reconciliation. |
| GOV | PARTIALLY_IMPLEMENTED | Scheme/package, beneficiary, authorization, claim/settlement data and local state actions with scoped services. | Verified eligibility and external scheme response, approved package/tariff mapping, full claim lifecycle UI and persisted cross-module reconciliation. |
| RPT | PARTIALLY_IMPLEMENTED | Role-scoped dashboards, operational/financial summaries, department summaries, drilldown and exports. | Live role/export tests, source reconciliation and full Finance reports dependent on approved mappings/opening balances/subledgers. |
| BIL | PARTIALLY_IMPLEMENTED | Charges, payer selection, invoice lifecycle, invoice items and PDF/API paths with hospital scope. | Full accepted tariff/discount/credit-debit-note flows and live invoice-to-payment-to-finance reconciliation. |
| PAY | PARTIALLY_IMPLEMENTED | Payment modes, partial collection, receipt and refund lifecycle/idempotency paths. | Cash counter/advance completeness, live duplicate/callback/refund verification, approved Finance posting event/mapping. |
| HR | PARTIALLY_IMPLEMENTED | Employee records and profile, recruitment/onboarding, leave and workforce records. | Full credential/role lifecycle evidence, authorization/privacy testing and HR→ATT→PRL persisted workflow. |
| ATT | PARTIALLY_IMPLEMENTED | Shift/assignment, holiday, attendance, check-in/out, corrections and monthly report; HR leave integration. | Live device/geofence, approvals, payroll snapshots and cross-role persistence. |
| PRL | PARTIALLY_IMPLEMENTED | Components/structures, compensation, periods/runs, statutory configuration, approval, payment/payslip and Finance batch paths. | Approved statutory values, full attendance/leave and calculation verification, authorized Finance mapping and reconciled posting. |

## Safety and preservation plan

1. Preserve every pre-existing modified and untracked path; do not reset, clean, stash, amend, rebase, merge, commit or push.
2. Keep application changes within the nine assigned modules. Treat shared routing, IAM, settings, common APIs, OpenAPI, lockfiles and CI as coordination-sensitive; make only necessary compatible edits and inspect diffs.
3. Do not connect automated tests to shared Neon. The shared application’s `DATABASE_URL` is not an approved disposable test target.
4. Database-writing tests require a verified, disposable, loopback-only PostgreSQL test environment. Never run seeds or migrations against shared Neon. Do not apply shared migrations absent a specific release approval.
5. Do not invent Finance, statutory payroll, provider, bank or scheme policies or external responses. Keep unsupported workflows fail-closed.
6. Run non-database checks and mocked frontend tests when installed dependencies permit; label static, unit and runtime evidence separately.

## Required owner inputs still pending

Finance policy remains pending for fiscal-year start/end; COA taxonomy and mappings; opening balances/effective date; debit/credit interpretation for each bank CSV; tax jurisdiction/rates/basis/account mappings; Finance owner and maker-checker/posting roles; and cash-flow classifications. INS/GOV require provider-approved integration contracts and verified response semantics. HR/Finance/Legal must approve statutory payroll configuration. These are recorded as blockers in the completion matrix; no guessed defaults are active.

## Current disposition

The nine-module assignment is **PARTIAL / NOT ACCEPTANCE-READY**. The source includes substantial functionality; current frontend unit evidence is positive, but database-backed tests and live API/browser persistence are not verified. Continue with policy-independent, module-owned work while preserving external and policy-dependent gates.
