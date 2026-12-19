# FR-FIN Assessment, Implementation and Verification Tracker

**Baseline:** `integration/full-stack-44-modules` / `146260185386461fb0d039c95f856ecb8ad63ed8` (2026-12-18). Branch was already two commits behind origin; no fetch or Git write was done.
**Scope:** FIN only, plus the narrow Finance workspace mount, IAM permission catalog and Finance OpenAPI entries.
**Overall:** **PARTIAL**. Core accounting lifecycle plus provisional statements, cost centres and CSV bank reconciliation are implemented in the worktree. The focused Finance suite verified 42 cases on disposable PostgreSQL; concurrency stress, complete API authorization and substantial operational/policy-bound workflows remain incomplete.

## Source limits

The official hospital SRS/FR-FIN DOCX and Intern 3 allocation PDF were unavailable. The user approved using supplied criteria and keeping policy-dependent items blocked. No accounting policy is invented here.

## Stage 1 — Assessment

| Area | Current assessment | Main files |
|---|---|---|
| Chart of accounts | Hospital-scoped hierarchy, duplicate-code checks, classification and normal-balance metadata, lifecycle controls. Runtime/DB checks blocked. | `backend/apps/finance/models.py`, `serializers.py`, `views.py` |
| Fiscal years and periods | FY lifecycle; legacy nullable period-FY relation; linked and unlinked overlap checks under hospital lock; period close guards. Migrations unapplied. | `services.py`, `views.py`, `migrations/0004`–`0007` |
| Journals and approval | Draft, submit, approve/reject, post, reversal; server permissions, maker-checker, audit and row locking. Runtime checks blocked. | Finance `models.py`, `services.py`, `views.py`, `tests.py` |
| Database integrity | Posted journal trigger protections, same-hospital line/account/cost-centre guards, bank import/match scope/history, configurable direction and attachment quarantine/immutability triggers in unapplied migrations. | `migrations/0004`–`0010` |
| GL and trial balance | Posted-line views, filters, balances and CSV export. | `views.py`, `FinanceAccountingWorkspace.tsx` |
| P&L and balance sheet | Provisional posted-movement reports with incomplete-opening-balance indicators. | `views.py`, Finance workspace |
| Cost centres | Hospital-scoped master, optional journal-line attribution and department FK scope guard. Department reporting/mandatory attribution not implemented. | `models.py`, `migrations/0006`, views/UI |
| Bank reconciliation | Bank reference configuration, exact-file replay idempotence, preservation of identical transaction rows, manual exact-date/amount/direction posted-line match, reasoned reconciliation and audit. Without a bank-provided stable transaction ID, partial-overlap row deduplication cannot be guaranteed. No direct bank connectivity or automatic matching. | `models.py`, `services.py`, `views.py`, `migrations/0008`-`0009`, Finance workspace |
| Journal attachments | Private append-only upload/download API and UI, random storage path, MIME/signature/size checks, checksum, quarantine, configurable scanner and immutable scan transition. Inactive for downloads until scanner is configured; DB/runtime tests and retention approval pending. | `models.py`, `attachment_services.py`, `tasks.py`, `views.py`, migration `0010`, Finance workspace |
| Vouchers, AR/AP, supplier invoices, expenses, petty cash | Not implemented as FIN workflows; source ownership/policies unavailable. | No FIN-owned implementation found |
| Cash flow, tax, department reports | Not implemented; classifications and legal/attribution policy unavailable. | No FIN report implementation found |
| Integration | INS/GOV settlement outboxes and PRL batch posting are implemented in source; database tests pending. BIL/PAY expose notifications only, and PRO has an AP handoff but no approved Finance consumer. | `services.py`, `FIN_INTEGRATION_CONTRACTS.md`, source modules |
| UI/API contract | Finance workspace and static OpenAPI entries include the current live FIN route set. Static only; runtime-generated schema not verified. | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx`, `contracts/openapi/nextcare-v1.yaml` |

## Stage 2 — Implementation plan

Priority is accounting integrity first (period/COA/journal validation; maker-checker; posting/reversal; DB triggers), then ledger/report visibility and operational extensions only where source contracts and policy are clear. Financial workflows that require approval limits, tax treatment, opening balances, allocation rules or upstream ownership remain blocked rather than guessed.

## Stage 3 — Work completed in this worktree

- Added account metadata and lifecycle validation, strict fiscal year boundaries, optional period fiscal-year linkage preserving legacy rows, and linked/unlinked overlap validation.
- Added journal approval and maker-checker actions, reversal linkage, posted immutability trigger protections, hospital-scope constraints and audit-backed critical services.
- Added GL, trial balance, CSV export, provisional P&L/balance sheet, and Finance audit history. The dashboard includes journal state counts, bank reconciliation counts, posted period/cost-centre movement summaries and scoped recent audit activity. Cash/bank balances and AR/AP/invoice measures remain unavailable with explicit reasons until source data/policy exists.
- Added bank reference and statement models, CSV import, file/row idempotence, manual matching to posted journal lines, reconciliation and migration-level scope/immutability protections. A configurable statement-debit-to-journal-side mapping now defaults blank and is enforced in service/UI/migration 0009. Hospital approval and PostgreSQL verification are still required before activation.
- Added Finance workspace panels, focused UI tests, Finance permission catalog entries, Finance OpenAPI route/schema documentation and reports/tracker docs.
- Expanded the Finance dashboard OpenAPI response schema to document available posted-ledger summaries and explicitly unavailable metrics.
- Journal attachments are implemented as private append-only uploads/downloads with quarantine-first scanning. The scanner adapter defaults blank, so files cannot be downloaded until configured. Migration 0010 and attachment database regressions passed in pytest's disposable PostgreSQL test database; retention and at-rest storage policy remain unresolved.
- Migrations `0004`–`0010` were exercised through pytest's generated disposable database only; no standalone migration was applied to the configured base database. Reverse guards protect populated lifecycle metadata, account metadata, cost-centre attribution, bank records, configured direction mappings and attachment history from destructive rollback. Production deployment still requires an approved release migration and review.
- Code review found and fixed data-integrity defects: repeated identical statement rows were previously collapsed by row-content hashing; now every source row is preserved while exact-file replay remains idempotent. The lifecycle trigger/model now reject hard deletion of submitted/approved journals as well as posted journals. Ledger reference search now preserves running and closing balances across all movements in the selected date range.
- Cost-centre code/name changes are now blocked after journal attribution in the model, serializer and PostgreSQL trigger, preserving historical grouping labels; deactivate instead.
- Account hierarchy same-hospital and cycle checks now exist in the model and a hospital-row-serialized PostgreSQL trigger. Journal model/database inserts now require the draft state, preventing direct insertion into submitted/approved/rejected/posted states.
- The PostgreSQL workflow/posting trigger now checks submitter/reviewer metadata, creator/submitter separation, manual approval or a journal-specific transaction-local trusted-service marker, balanced header/line amounts, active same-hospital accounts, period/date/year openness, and posting timestamp. Direct-SQL forged-source regression tests were added.
- Used COA account code/name/type/normal-balance are now protected from direct SQL reclassification, matching the existing model-level lifecycle rule.
- Bank direction mapping can now be changed after an import only while all imported rows remain unmatched; serializer and database trigger prevent changing it after a match/reconciliation. Mapping updates are captured in audit snapshots, and matching locks the bank-account mapping row to serialize configuration changes.

## Stage 4 — Verification

- Static Python lint/compile and frontend checks are recorded in `docs/finance/FIN_TEST_EXECUTION_REPORT.md`.
- Focused Finance Django tests passed (42/42) against pytest's generated test database on the isolated PostgreSQL 18 cluster. The test migrations and covered direct SQL trigger regressions ran there. Focused Finance UI tests passed (4/4); changed-file ESLint/Prettier, TypeScript/Vite production build, Ruff, Django checks and `git diff --check` passed. The full frontend suite has 156 passed / 4 failed in unrelated App/Administration tests.
- The all-project backend pytest run reached OPD and was interrupted after several minutes without progress while its Python process continued consuming CPU; it is incomplete. No project-wide backend result is claimed. A focused Finance run completed separately.
- An isolated disposable PostgreSQL 18 cluster was available at `127.0.0.1:55439`; Django verified the host/port/database and pytest used only its generated `test_nextcare_finance_test` database. No shared Neon or production DB was accessed.
- Critical posting authorization hardening: a source-system label alone no longer authorizes direct draft posting. The internal PRL/INS/GOV posting service sets a transaction-local journal-specific marker checked by migration 0004; the forged-source direct-SQL regression ran in the passing isolated Finance suite.
- The OpenAPI YAML includes the 34 live Finance URL patterns, including journal attachment list/upload/download. Static duplicate-key and route/method parity checks and `manage.py spectacular --validate` passed; runtime endpoint authorization/data behavior remains unverified.
- Regression tests for duplicate statement-row preservation/replay, direct SQL deletion of submitted/approved journals, draft-only journal insertion, account hierarchy/reclassification, cost-centre identity, direction-mapping lifecycle, filtered GL running balances, legacy unlinked-period overlap, reconciled bank-line immutability and attachment protection ran in the 42-pass isolated Finance suite. No stress test of concurrent period creation was run.
- Finance runtime tests exposed a bank-line trigger gap: its `UPDATE OF` list omitted reconciliation metadata fields. Migration `0008_bank_statement_import.py` now fires on all updates; the regression passed on PostgreSQL. Attachment test temp paths now use a workspace-local pytest base due to inaccessible user-level temp permissions. A Finance direction test expectation was corrected where it previously expected a valid configured match to fail.

## Stage 5 — Documentation and handover

- `docs/finance/FIN_REQUIREMENT_TRACEABILITY.md` — requirement mapping and evidence limits.
- `docs/finance/FIN_API_DOCUMENTATION.md` — current route/permission/body behavior.
- `docs/finance/FIN_TEST_EXECUTION_REPORT.md` — commands, outcomes and blockers.
- `docs/finance/FIN_API_VERIFICATION_REPORT.md` — route parity evidence and runtime schema blocker.
- `docs/finance/FIN_SECURITY_REVIEW.md` — static findings and security blockers.
- `docs/finance/FIN_DATABASE_VERIFICATION.md` — migration chain, environment isolation and PostgreSQL blockers.
- `docs/finance/FIN_ACCEPTANCE_CHECKLIST.md` — strict release gate; not all PASS.
- `docs/intern-3/FIN_COMPLETION_REPORT.md` — final handover; remains PARTIAL.

## Remaining work and policy blockers

### Hospital policy decisions — POLICY_PENDING

The hospital confirmed that requirements documents do not contain approved accounting values and that formal approvals are not yet available. No production defaults or sample values are assumed.

| Decision | Status | Dependent FIN functionality |
|---|---|---|
| Fiscal year start/end | POLICY_PENDING | Fiscal calendar setup, period creation, adjustment windows, period close, date-scoped reports. |
| COA taxonomy, codes and mappings | POLICY_PENDING | Production COA setup, source posting maps (including BIL/PAY/PRO), report grouping and account configuration. |
| Opening balances and effective date | POLICY_PENDING | Opening-balance journal, complete balance sheet, cash/bank dashboard balances and statement reconciliation baseline. |
| Bank CSV debit/credit meaning for each bank format | POLICY_PENDING | Per-bank direction mapping activation and statement matching/reconciliation. |
| Tax jurisdiction, rates, calculation basis and accounts | POLICY_PENDING | Tax calculation, tax reports, invoice/supplier tax posting. |
| Finance owner, preparer, approver and posting roles | POLICY_PENDING | Effective IAM grants, maker-checker roster and production authorization acceptance. |
| Cash-flow operating/investing/financing classifications | POLICY_PENDING | Cash-flow statement and classification totals. |

### Integration contracts — pending owner approval

Existing PRL payroll and INS/GOV settlement paths remain as implemented, but their behavior still requires PostgreSQL tests. BIL invoice and PAY payment/refund events currently serve realtime invalidation/notification; they are not durable accounting events. PRO has a durable AP handoff event but explicitly has no approved Finance consumer. New BIL/PAY/PRO Finance integrations need owner-approved source/consumer contracts for stable identifiers, amount semantics, lifecycle/replay, hospital/department identifiers, posting attribution and failure/retry ownership. See `FIN_INTEGRATION_CONTRACTS.md`; Finance will not infer ledger authority from notification events or handoffs alone.

1. At the final verification stage, point each database-writing command explicitly to the isolated loopback cluster, verify the target, then run migrations and backend regressions; verify trigger behavior and concurrent period creation/posting.
2. Obtain the decisions listed above and document the owner and approval date for each.
3. Agree BIL/PAY/PRO source ownership and stable accounting event/mapping contracts before adding those integrations or subledgers.
4. Add vouchers, AR/AP, supplier invoice, expense and petty cash workflows only after ownership, audit, approval and accounting mappings are approved.
5. Complete cash-flow/subledger/voucher/report features when owners approve policies and source contracts; obtain a private document storage/retention/scanning contract before journal attachments.
6. Runtime-verify dashboard, generated OpenAPI and security paths with approved isolated PostgreSQL; get hospital approval for bank CSV direction before enabling matching. Do not declare FIN complete until required database verification passes.

## Safety record

No migrations applied; no shared Neon or production database accessed; no dependencies installed; no environment/credential files changed; and no Git write operation performed. One read-only identity query verified the local loopback cluster. Pre-existing developer modifications and untracked files were preserved. No module outside FIN was started.
