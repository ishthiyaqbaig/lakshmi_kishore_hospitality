# Finance Phase 1A — Foundation Readiness Review

**Date:** 2026-12-21  
**Repository:** `D:\lakshmi_kishore_hospitality`  
**Review type:** Static source and documentation inspection, plus Phase 1B plan. No tests, Django checks, migrations, database commands or connections were performed.

## 1. Executive Summary

The Finance foundation is substantial but is not production-configured or fully accepted. The current source implements hospital-scoped accounts, periods, double-entry journal workflow, close/post protections, cost centres and provisional journal-based reports. Finance APIs use explicit authentication and permission checks plus separate hospital scoping. The current tracked changes also include Finance voucher draft services and endpoints; the corresponding Finance `0011`/`0012` and Payroll `0002` migration files remain untracked.

Two important technical findings shape Phase 1B:

1. Period and fiscal-year overlap checks lock the hospital row inside `transaction.atomic()`. Period update also locks its row. This serializes the normal API paths for one hospital in source. It is not a database exclusion constraint and has not been exercised concurrently against PostgreSQL in this review.
2. Finance system posting happens inside the atomic `post_journal_entry` service. The service sets transaction-local `nextcare.finance.system_posting` to the journal UUID only for internal PRL/INS/GOV posting. The DB trigger checks this marker. Ordinary HTTP request data does not set the marker, but PostgreSQL custom settings are not an authentication mechanism: a caller able to execute arbitrary SQL as the application DB role may be able to set it. Whether such access is available to an untrusted caller is not established. Security/DB owner review is required before treating this boundary as accepted.

The policy register has seven major accounting decisions pending; the 12 foundation decisions below are all unapproved, with the system-posting trust model specifically UNKNOWN. Applied migration history remains **UNKNOWN**. The immediate path is owner and security/release review plus focused technical tests, not guessed configuration or activation of accounting integrations.

**Readiness: READY FOR PHASE 1B WITH BLOCKERS.** Seven of the 11 candidate foundation tasks can proceed after focused technical review; four remain blocked by Finance or Security approval. No policy-pending configuration should be activated from assumptions.

## 2. Current Git and Worktree Status

- Branch: `integration/full-stack-44-modules`
- HEAD: `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`
- Cached upstream status: ahead 1 / behind 29. No fetch was performed.
- Index: clean; existing tracked changes are unstaged.
- This report did not exist before the task and is the only file created here.
- No branch operation or Git mutation was performed.

The worktree already has substantial edits in Finance models, serializers, services, views, URLs and tests; Payroll models/services/views/tests; OpenAPI; Finance docs; IAM portal navigation; Insurance frontend; Payments-hosted Finance UI; and Payroll frontend types. Untracked files include Finance migrations `0011`/`0012`, Payroll migration `0002`, Finance voucher workspaces/tests and numerous Intern 3 reports. All were preserved. The current tracked diff across the scoped paths showed 26 paths and roughly 4,087 insertions / 107 deletions. These are active changes, not disposable noise. Any integration must reconcile file-level diffs and ownership before copying/replacing files.

## 3. COA Foundation Review

### Confirmed source behavior

- `backend/apps/finance/models.py:76–144` defines `FinanceAccount`: hospital FK, code/name, controlled `account_type`, free-text `classification`, description, optional normal balance, parent, postable and active flags. There is a unique `(hospital, code)` constraint and normal-balance check.
- Model `save()` checks parent hospital and cycles and prevents identity/type/normal-balance changes once journal lines reference an account (`models.py:106–143`).
- `backend/apps/finance/serializers.py:251–309` validates account code uniqueness in the request hospital and parent tenant/cycle rules. `FinanceAccountPatchSerializer` supports metadata/active/postable updates (`serializers.py:311–346`).
- `backend/apps/finance/migrations/0005_finance_account_metadata.py:4–51` adds a PostgreSQL hierarchy trigger that locks the hospital row and validates same-hospital parent plus cycles; it also protects used-account identity in SQL.
- `backend/apps/finance/views.py:1270–1390` provides list/create and detail/get/patch operations. Queries and writes are hospital scoped, have account view/configure permission actions, and mutation audit calls.
- `backend/apps/finance/services.py:228–252,652–693` validates journal-line account scope and, on posting, requires active, postable same-hospital accounts.
- Tests include duplicate/hierarchy/cross-hospital/use-after-journal cases (`backend/apps/finance/tests.py` around tests at lines 489, 528, 559 and 2411). They were not run here.

### Gaps

**Technical:** The code is a configurable foundation, but `classification` remains free text and no authoritative catalogue is enforced. API/model/DB controls have different responsibilities; bulk/direct SQL and concurrent hierarchy mutation behavior need explicit PostgreSQL test evidence. Source has no approved account catalogue.

**Configuration:** No verified hospital COA or production posting mappings were supplied. Field availability does not establish valid hospital values.

**Finance decisions:** Codes, names, hierarchy, account types/classification, normal balances, postability, cash/bank/AR/AP/tax accounts and source mappings require written Finance approval. Do not seed or enforce inferred defaults.

**Runtime:** Exercise authenticated API create/edit/deactivate, tenant isolation, duplicate/hierarchy cases, and used-account protection against an approved local PostgreSQL test database.

**Assessment:** Technically a maintainable configurable base; not a complete operational COA until approved configuration and runtime/role evidence exist.

## 4. Fiscal Year and Accounting Period Review

### Confirmed source behavior

- `FiscalYear` and `FinancialPeriod` fields/constraints are in `backend/apps/finance/models.py:356–417`. A period may have null FY for legacy records; current create API requires an open same-hospital fiscal year.
- `create_fiscal_year` checks date order, locks the hospital row and checks overlap (`backend/apps/finance/services.py:816–841`). Model constraint checks `ends_on > starts_on`; overlap is service-level, not a DB exclusion constraint.
- `FinancialPeriodListCreateView.post` locks the hospital, requires an open same-hospital FY, bounds period dates within it, checks duplicate names and overlap (`backend/apps/finance/views.py:1403–1508`). The overlap queryset includes legacy rows whether or not they link to an FY.
- `FinancialPeriodDetailView.patch` locks hospital and period rows, rejects closed or journal-used periods, checks an open same-hospital FY and rejects overlaps (`views.py:1572–1682`). There is no FY detail PATCH route in `urls.py`; editing a fiscal year is not an available API workflow.
- Close operations reject unresolved journals (`services.py:843–905`; views/routes at `views.py:1544–1558,2731–2743`). Posting locks the period, checks open status/date and fiscal year; the database trigger also checks the open period/FY (`services.py:652–710`, `migrations/0004_finance_lifecycle.py:70–140`).
- Tests exist for FY overlap/close, linked/unlinked period overlap and closed-period posting. Test presence is not a Phase 1A execution.

### Protection assessment

| Concern | Source result | Runtime qualification |
|---|---|---|
| Invalid dates | API/service validation plus DB date check constraints. | Not executed here. |
| Overlapping fiscal years | Service checks overlap while locking hospital row. | Normal API requests serialize in source; no concurrent PostgreSQL test here. Direct SQL/imports have no date exclusion constraint. |
| Overlapping periods | API create/update lock hospital row and check overlap; update also locks target period. | Normal API path has a serialization mechanism, but no DB exclusion constraint and no current concurrency run. |
| Cross-hospital FY/period | Serializer/view/service filters by hospital; posting trigger validates period hospital. | No cross-tenant API request made in this review. |
| Closed-period post | Service and DB trigger reject it. | Runtime trigger behavior not executed here. |
| Close/post race | Close and posting lock the period row in their transaction paths. | Lock ordering, rollback and competing-request behavior need a focused concurrent test. |
| Reopening | Period PATCH rejects closed periods; no reopen endpoint found. | Reopen authority is undefined; do not add without approval. |

**Finance decisions:** FY dates/cadence, period calendar, adjustments/backdating, close and reopening rules. Existing code supports configured dates; it does not define hospital accounting calendar policy.

**Assessment:** API overlap and closed-period protections are materially implemented. DB-enforced overlap and concurrent runtime verification are not established; adjustment/reopen policy remains pending.

## 5. Cost Centre and Department Attribution Review

### Confirmed source behavior

- `FinanceCostCentre` is hospital scoped, has optional Department FK, unique `(hospital, code)`, and protects code/name identity after journal use (`models.py:176–217`).
- `FinanceCostCentreSerializer` validates duplicate code and department hospital (`serializers.py:389–434`). Migration `0006_finance_cost_centres.py` includes DB scope triggers for cost-centre/department and journal-line account/cost-centre relationships.
- Cost-centre list/create/detail/PATCH use Finance permission actions, hospital filters, transactional locks on writes and audit (`views.py:2224–2366`).
- Journal-line creation rejects inactive or wrong-hospital selected cost centres (`services.py:228–252`). Department reporting preserves and discloses unattributed movements rather than assigning them (`views.py:626–751`).
- Tests cover department report reconciliation/isolation and cross-hospital/immutability scenarios (`tests.py` around lines 1953, 2132, 2411 and 2451). Not run here.

### Gaps and decisions

- Department is optional in schema and serializer; no source evidence establishes which journal types require attribution.
- Reporting unattributed amounts is useful, but does not define how historical records should be allocated.
- Finance/Administration must decide whether a centre may span departments, which transactions require attribution, and who configures it.
- Re-run API/DB cross-hospital and inactive-centre checks only in approved disposable PostgreSQL.

**Assessment:** Cost-centre CRUD and linkage are a sound technical base. Complete department attribution/reporting depends on approved rules and source mappings.

## 6. Authorization and Journal Posting Security Review

### Confirmed controls

- `FinanceScopedView` uses `IsAuthenticated` and `PortalPermission`, limits workspace to Finance and resolves hospital through `request_hospital_id` (`backend/apps/finance/views.py:98–104`). Each view declares action-level `permission_map` entries. IAM permission code is in `backend/apps/iam/permissions.py:112–149`; it checks permission/workspace/role but does not itself scope querysets.
- Hospital scope is separate: `backend/apps/billing/access.py:11–39` derives hospital from `request.active_grant` and fails closed if scope cannot be resolved. Finance views/services filter by explicit hospital id.
- Journal API uses distinct create, submit, approve, reject, release/post and reverse permissions (`views.py:1684–1969`). Service/database checks enforce transitions, balance, period and account scope; maker-checker separation appears in service and trigger.
- `post_journal_entry` is `@transaction.atomic` (`services.py:652`), and locks journal, period, lines/accounts, validates manual-approved vs internal-draft path and records audit.
- `system_generated=True` call sites are settlement outbox consumption (`services.py:157`) and Payroll batch consumption (`services.py:800`). Manual `JournalEntryPostView` omits the flag (`views.py:1844–1856`). Journal create accepts `source_system`, but a label alone does not meet the trigger’s marker requirement.
- The service sets `set_config('nextcare.finance.system_posting', str(entry.id), true)` only in the internal path (`services.py:703–708`). The third argument is transaction-local. The setting is reverted at transaction end; there is no explicit reset.
- `0004_finance_lifecycle.py:70–140` permits draft-to-posted bypass of manual approval only for `FR-PRL`, `FR-INS`, `FR-GOV` and when the setting equals the journal id. It validates open period/FY, balanced totals and active same-hospital accounts. Its line trigger at `146–184` blocks insert/update/delete outside draft. Migration `0002` alone is narrower; `0004` replaces the trigger.

### Conditional trust-boundary risk

The trigger treats a transaction-local custom setting plus an allowed source label as proof of trusted posting. The marker is only set in two internal service paths in source, and no HTTP request field directly sets it. However, a SQL-capable caller using the application DB role may be able to set a custom GUC and attempt a balanced draft-to-posted transition for a PRL/INS/GOV-labeled journal. This is a **conditional design risk**, not proof that an ordinary authenticated user can exploit it. Source does not establish DB role grants, SQL injection, arbitrary SQL exposure or external connection access.

### Questions for DB/Security owner

1. Which DB roles can connect, execute SQL, update Finance tables or set custom GUCs in each environment?
2. Is direct app-role SQL restricted to trusted code, and how are admin shells, support tools, backup/maintenance jobs and compromised app processes handled?
3. Does the threat model require the database to distinguish a trusted service call from arbitrary SQL under the same role? If so, what reviewed authorization mechanism is valid for the deployment model?
4. Are journal creation, posting, source acknowledgement and audit atomic in every integration path? What happens under rollback/retry?
5. Which owner accepts the remaining risk after review?

Options for review, not decisions: dedicated narrowly privileged trusted-posting DB role/connection; a DB-owned authorization boundary unavailable to ordinary app SQL; or a changed posting architecture that removes this exception. Each option affects deployment and must be reviewed and tested. Do not implement one before approval.

**Assessment:** Application/API controls and posting invariants are explicit in source. The system-posting trust boundary still needs Security/DB approval. No runtime authorization or trigger test was performed here.

## 7. Finance Policy Decision Register

“PENDING” means the reviewed docs describe the item as pending and no approval evidence was found. “UNKNOWN” means the source shows the mechanism/question but no approved threat model or owner decision was found. No item is marked approved.

| ID | Decision and current evidence | Status | Authority | Importance / blocked work | Evidence to close |
|---|---|---|---|---|---|
| FIN-DEC-01 | FY start/end. `FIN_POLICY_DEPENDENCIES.md` says dates are not set. | PENDING | Hospital Finance owner | FY setup, reporting and close. | Signed calendar dates and first effective FY. |
| FIN-DEC-02 | Period calendar, partial-period/name rules. API permits configured periods within FY. | PENDING | Hospital Finance owner | Period setup, reporting and source posting dates. | Approved calendar spec with boundary examples. |
| FIN-DEC-03 | COA taxonomy and hierarchy. Configurable model exists; no approved catalogue found. | PENDING | Hospital Finance owner | Ledger, statements and mappings. | Signed catalogue and hierarchy. |
| FIN-DEC-04 | Account codes/types/normal balances. Fields exist; values are not approved by code. | PENDING | Hospital Finance owner | Posting mappings and financial statement classification. | Approved versioned code/name/type/normal-balance list. |
| FIN-DEC-05 | Opening-balance date/source. No signed import evidence found. | PENDING | Hospital Finance owner | GL, TB, BS, Cash Flow, AR/AP and reconciliation. | Source ledger snapshot and effective date. |
| FIN-DEC-06 | Opening-balance approval/reconciliation. | PENDING | Finance controller/owner | Complete statements and go-live acceptance. | Signed balanced opening TB and independent reconciliation. |
| FIN-DEC-07 | Maker/checker/approver/poster roles. Actions/separation checks exist; no hospital role matrix found. | PENDING | Hospital management + Finance | Journal, voucher, bank and close permissions. | Role matrix, SoD rules and grant evidence. |
| FIN-DEC-08 | Period close and adjustment approvals. Close exists; adjustment governance is incomplete. | PENDING | Finance owner | Backdating, adjusting entries and close sign-off. | Close checklist and adjustment approval rules. |
| FIN-DEC-09 | Reopen authority. Closed periods cannot be edited; no reopen route. | PENDING | Finance owner | Correction and reopened-period operations. | Authorized role, reason, scope and audit rules. |
| FIN-DEC-10 | Cost-centre/department attribution. Department link is optional; mandatory allocation is undefined. | PENDING | Finance + Administration | Department report completeness. | Mapping/required-attribution matrix and unattributed treatment. |
| FIN-DEC-11 | Bank debit/credit meaning per format. Config exists and may remain unset. | PENDING | Finance + bank-format owner | Import and match direction. | Approved sample files and expected signed test results. |
| FIN-DEC-12 | System-posting DB trust boundary. Transaction-local GUC is checked; no approved role/threat model found. | UNKNOWN | Database + Security owner | Internal posting exception and trigger security. | Role/grant inventory, threat model, architecture decision and sign-off. |

Other documented pending items include tax jurisdiction/rates/basis, cash-flow classes, voucher numbering/thresholds/lifecycle, payment allocation/refund semantics, source mappings and evidence retention. This register does not approve any of them.

## 8. Migration and Release Readiness Review

### Tracking and dependencies

- Finance `0001–0010` are tracked. `backend/apps/finance/migrations/0011_receipt_voucher_drafts.py` and `0012_payment_contra_voucher_drafts.py` are untracked.
- Payroll `0001` is tracked. `backend/apps/payroll/migrations/0002_payroll_accounting_batch_hospital.py` is untracked.
- Procurement `0001–0003` and Administration `0001` are present/tracked in source.
- Finance `0011` depends on Finance `0010` (`0011` line 42).
- Finance `0012` depends on Finance `0011` and Procurement `0003_purchasereturnline_inventory_batch_id_and_more` (`0012` lines 117–119) because its supplier FK references Procurement.
- Payroll `0002` depends on Administration `0001` and Payroll `0001` (`payroll/0002` lines 34–37).

### Operation and release risks

- Payroll `0002` adds nullable batch hospital attribution, changes batch/run relationship behavior, backfills only where all relevant employee records resolve to exactly one non-null hospital, and adds `(payroll_run, hospital)` uniqueness. Ambiguous/empty history stays null. `prevent_loss_on_reverse` raises when batches exist (`0002` lines 5–31). HR/Payroll must evidence and decide disposition before deployment.
- Finance `0011`/`0012` include data-preservation reverse guards (`prevent_receipt_history_loss`, `prevent_voucher_history_loss`). Rollback may intentionally stop after records exist; release rollback must account for this.
- Finance `0004` replaces the initial journal triggers with lifecycle checks; `0005` adds account hierarchy/identity triggers. Trigger SQL is PostgreSQL-specific.
- Finance `0012` adds payment/contra **draft** tables, constraints/indexes/triggers, not journal posting.
- Exact deployment order must include Procurement `0003` before Finance `0012`; current source dependency declares this.
- No duplicate Finance migration number was found in the inspected migration folders. No database-free Django migration graph command was run as forbidden.
- Applied migration history in development/staging/production is **UNKNOWN**. No database or migration-history source was queried. Past test DB migration use does not establish application DB state.

Before release: compare current and target branch migration files, obtain approved read-only applied migration evidence for each environment, confirm package contains all parents, inspect SQL/reverse guards and schema compatibility, and agree backup/rollback/data disposition. Do not apply or reverse migrations based on this report.

## 9. Phase 1B Implementation Readiness Matrix

“READY AFTER TECHNICAL REVIEW” counts as ready for planning/implementation after the focused source/design review stated below. “BLOCKED” requires an owner decision first. This is not a functionality score.

| Candidate task | Readiness | Existing/missing implementation and likely files | Outcome and acceptance criteria | Dependency/risk | Required tests |
|---|---|---|---|---|---|
| COA technical validation | READY AFTER TECHNICAL REVIEW | Existing model/serializer/API/DB guard in `models.py`, `serializers.py`, `views.py`, `0005`; verify all write paths/classification rules. | No taxonomy defaults; close only confirmed defects. Reject cross-hospital/cyclic parents and duplicate codes; used identity remains protected. | Finance technical review; medium integrity risk. | Authenticated API create/edit/deactivate; PostgreSQL duplicate/hierarchy/direct SQL; tenant and used-account tests. |
| COA configuration | BLOCKED BY FINANCE APPROVAL | No approved catalogue; FinanceAccount APIs/mappings exist. | Load signed configuration and prove parent/type/normal balance/mappings against approved fixture. | Finance approval; high misstatement risk. | Import validation and balanced posting/report reconciliation using approved values. |
| Fiscal-year validation | READY AFTER TECHNICAL REVIEW | `services.py:816–841`; model check; no FY edit route. Review boundaries, errors and permission/audit cases. | Preserve calendar-agnostic configurable behavior; reject invalid, overlap and tenant-invalid requests. | Technical unless semantics change; medium risk. | Service/API boundary, duplicate/overlap, audit and isolation. |
| Period overlap protection | READY AFTER TECHNICAL REVIEW | Create/update lock hospital row and check overlap (`views.py:1403–1682`); no DB exclusion constraint. | Competing supported API operations cannot commit overlap; adjacent intervals remain accepted. No calendar policy change. | Disposable PostgreSQL; schema/release approval if adding DB constraint. | Separate-connection concurrent create/create and create/update; direct DB limitation documented. |
| Closed-period posting | READY AFTER TECHNICAL REVIEW | Service locks period; `0004` trigger checks open period/FY. | Manual and integration post to closed period fail, journal/batch/outbox state rolls back or stays pending. | PostgreSQL integration fixtures. | Direct SQL trigger, API/service and close/post race tests. |
| Cost-centre validation | READY AFTER TECHNICAL REVIEW | Model/serializer/views and `0006` enforce scope/identity. | Reject inactive or other-hospital centres on new journal lines; enforce existing DB scope rules. Do not introduce mandatory attribution. | Confirm unchanged requirements. | API/model/DB inactive and cross-hospital cases plus audit. |
| Department attribution | BLOCKED BY FINANCE APPROVAL | Optional Department and posted movement report in `models.py`, serializers, `views.py:626`. | Implement only an approved attribution rule; preserve and disclose unattributed history. | Finance + Administration; risk of false department financial results. | Attribution, missing attribution, isolation and reconciliation after approval. |
| Finance permissions | BLOCKED BY FINANCE APPROVAL | `permission_map`/`PortalPermission` in views/IAM; no approved hospital role matrix. | Verify each action against signed role matrix; no grant expansion from UI visibility. | Finance/management approval; unauthorized action risk. | Authenticated API tests for every action, SoD, hospital isolation. |
| Journal posting security | BLOCKED BY SECURITY APPROVAL | `services.py:652–710`, `0004` trigger. | Written decision identifies trusted DB/application roles, bypass conditions and accepted residual risk before changing or releasing the exception. | DB/Security; critical conditional risk. | Role-aware PostgreSQL tests, API denial, trusted integration success and direct SQL threat tests. |
| Audit history | READY AFTER TECHNICAL REVIEW | Audit calls and `FinanceAuditHistoryView` (`views.py:854` and write services). | Confirm every sensitive foundation action records actor/action/resource and failed writes do not leave partial state. | Records owner if retention is changed. | API audit assertions, rollback-on-audit-failure, pagination and tenant scope. |
| Finance frontend foundation | READY AFTER TECHNICAL REVIEW | Real API calls and permission filtering in `frontend/src/features/payments/FinanceAccountingWorkspace.tsx`. | Foundation UI accurately shows server errors/loading/empty/denied states; does not present unbuilt lifecycle as available. | Shared UI ownership coordination. | Focused mocked UI tests; no DB. |

**Count: 7 ready after technical review; 4 blocked** (COA configuration, department attribution, Finance permission-role matrix and posting security). “Ready” does not mean code changes are already authorized for a given task; preserve scope and get technical evidence first.

## 10. Prioritized Technical Findings

| ID | Severity | Finding | Action |
|---|---|---|---|
| F1A-CRIT-01 | CRITICAL | DB trigger trusts transaction-local custom GUC for PRL/INS/GOV posting. Conditional SQL-role risk; ordinary API exploitability not established. | Security/DB owner reviews role grants, SQL reachability and an approved trust architecture before release/change. |
| F1A-CRIT-02 | CRITICAL | Three relevant migration files are untracked and applied state is unknown. | Obtain per-environment applied migration evidence and reconcile exact release branch/artifacts. |
| F1A-HIGH-01 | HIGH | Period/FY overlap depends on locking API/service paths, not a DB exclusion constraint. | Prove API concurrency with two PostgreSQL connections before claiming race safety; assess direct SQL separately. |
| F1A-HIGH-02 | HIGH | No approved COA/opening balance; statement output remains provisional. | Finance owner supplies signed configuration and opening ledger/reconciliation evidence before final statements. |
| F1A-HIGH-03 | HIGH | Permission actions exist but no hospital role matrix is documented as approved. | Obtain management/Finance SoD matrix then run API tests with real grants. |
| F1A-MED-01 | MEDIUM | Cost-centre/department attribution is optional and historical unallocated records remain. | Do not auto-allocate; get Finance/Admin rules, retain unattributed visibility. |
| F1A-MED-02 | MEDIUM | Close/adjustment/reopen governance is incomplete; no reopen route exists. | Approve close, adjustment and reopening policy before adding transitions. |
| F1A-MED-03 | MEDIUM | Historical test reports do not constitute current runtime evidence. | Run focused API/trigger/migration/concurrency tests in approved disposable PostgreSQL. |

## 11. Recommended Phase 1B Execution Sequence

No Phase 1B implementation was started.

### Task 1 — Posting security architecture decision (first prerequisite)

- **Scope:** Review GUC trust boundary, DB role capabilities and internal posting call sites.
- **Likely files if remediation is approved:** `backend/apps/finance/services.py`, Finance migration only if DB schema changes are approved, `backend/apps/finance/tests.py`, security docs.
- **Out of scope:** voucher lifecycle, mapping defaults, other modules, unapproved role policy.
- **Acceptance:** written decision names trusted roles/call paths, bypass prevention, failure behavior, release/rollback and test evidence; manual API cannot invoke system-post exception; internal integrations retain idempotent behavior.
- **Tests:** real grants, PostgreSQL trigger/API tests and direct SQL attempts under intended role; no shared database.
- **Data safety:** migration change only after deployment-history evidence and release approval.

### Task 2 — FY/period concurrency and close/post verification

- **Scope:** Prove existing API lock paths in supported PostgreSQL; change only a confirmed Finance defect.
- **Likely files:** `backend/apps/finance/tests.py`; `views.py`/`services.py` only if defects demonstrated; Finance workspace test only if server error presentation fails.
- **Out of scope:** FY dates, calendar generation, reopen or adjustment policy.
- **Acceptance:** concurrent API create/create and create/update cannot commit overlaps; adjacent boundaries pass; closed period blocks post; close/post race leaves valid state; tenant scope remains.
- **Tests:** separate DB connections and real API permissions in approved disposable loopback PostgreSQL.
- **Rollback:** no migration unless a DB constraint is approved from evidence.

### Task 3 — COA and cost-centre contract test completion

- **Scope:** Close API/DB test gaps only, without production accounts or a new department rule.
- **Likely files:** Finance tests; serializers/views/migration only on confirmed defect; FinanceAccountingWorkspace tests for server validation display.
- **Out of scope:** taxonomy, normal-balance decisions, mappings, historical allocation.
- **Acceptance:** authenticated create/edit/deactivate/duplicate/hierarchy/use protections and same-hospital inactive/cost-centre rules proven through API; no cross-hospital data access.
- **Tests:** API plus PostgreSQL constraint/trigger tests with synthetic tenants.
- **Data safety:** no history rewrite or bulk production import.

### Task 4 — Audit/permission/frontend foundation acceptance

- **Scope:** verify existing action permissions and foundation UI status/error paths.
- **Likely files:** Finance tests and `frontend/src/features/payments/FinanceAccountingWorkspace{,.test}.tsx`; Finance views only for confirmed defect.
- **Out of scope:** changing grant policy or implementing other workflows.
- **Acceptance:** signed permissions map to endpoint actions; checker separation holds; UI represents server-denied/errors/empty data and does not substitute for backend enforcement.
- **Tests:** real API grants, focused frontend mocks; never mock API permission checks.
- **Data safety:** no shared grants/records changed.

### Task 5 — Approved COA, periods, openings and bank setup

- **Prerequisites:** signed COA, fiscal calendar, opening balances/effective date, bank CSV semantics, mappings and role matrix.
- **Likely files:** Finance-only configuration/import/test code; migration only when a schema change is demonstrated and approved.
- **Acceptance:** versioned configuration with approver/effective date/audit; balanced opening TB and independently reconciled reports; approved sample-bank matching.
- **Tests/safety:** synthetic first; production setup requires separate release authorization.

### Task 6 — Approved source integrations and full accounting workflow

- **Prerequisites:** BIL/PAY/PRO/PRL owners approve IDs, durable event lifecycle, mapping ownership, retries, refunds/corrections and journal acknowledgement; migration history reconciled.
- **Likely files:** Finance consumer/tests and OpenAPI/docs; other-module changes only under their owners’ agreed scope.
- **Acceptance:** idempotent hospital-scoped posting, verified acknowledgement only after a correct posted journal, retries/reversals and end-to-end reconciliation.
- **Safety:** no source event or mapping contract is activated by assumption.

## 12. Outstanding Owner Approvals

- **Finance:** FY/period calendar; COA and mappings; opening balances and effective date/reconciliation; close/adjustments/reopening; department attribution; bank CSV conventions; voucher numbering/recognition/approval/threshold/reversal; cash-flow classification; tax jurisdiction/rates/basis/accounts.
- **Hospital management + Finance:** maker/checker/approver/poster role matrix and separation-of-duties grants.
- **Administration + Finance:** department/cost-centre structure and mandatory attribution behavior.
- **Database + Security:** DB role inventory, custom GUC trust boundary, direct SQL threat model and approved system-posting architecture.
- **Payroll + HR:** ambiguous/null-hospital batch records, backfill evidence and manual disposition.
- **Release/DB owner:** migration history by environment, exact deployed schema/artifacts, migration graph compatibility and backup/rollback/data disposition.
- **Billing, Payments, Procurement, Insurance and Government owners:** event IDs/lifecycle, mappings, retries, corrections/reversals, acknowledgement and cross-hospital acceptance.

## 13. Final Readiness Decision

### Verified from source

- Actual branch, HEAD, worktree status and current change scope.
- COA/cost-centre model, serializer, API and DB-guard structure.
- Finance view authentication, permission declarations and separate hospital scoping.
- FY/period overlap lock-and-check API paths and closed-period posting guards.
- System-posting call sites, transaction-local marker and trigger condition.
- Migration dependency declarations, tracked/untracked status and source reverse/backfill guards.

### Historical documentation only

Prior reports record isolated PostgreSQL and frontend runs. They are historical evidence, not a test run or release certification for the current dirty worktree in Phase 1A.

### Unverified / unknown

- Runtime API, trigger and concurrency behavior during this review.
- DB role privileges or arbitrary SQL reachability.
- Applied migration history in every environment.
- Approved policies, production COA/opening balances and real grants.
- Owner acceptance of integrations and final financial reconciliation.

**Final status: READY FOR PHASE 1B WITH BLOCKERS.** Technical test/audit tasks can proceed after focused technical review and disposable PostgreSQL approval. COA configuration, department attribution rules, permission-role matrix, posting authorization design and policy-dependent accounting remain blocked until written owner decisions. No Phase 1B code was implemented.

### Files inspected

```text
backend/apps/finance/models.py
backend/apps/finance/serializers.py
backend/apps/finance/services.py
backend/apps/finance/views.py
backend/apps/finance/urls.py
backend/apps/finance/tests.py
backend/apps/finance/attachment_services.py
backend/apps/finance/migrations/0001_initial.py
backend/apps/finance/migrations/0002_immutable_posted_journals.py
backend/apps/finance/migrations/0003_financepostingmapping.py
backend/apps/finance/migrations/0004_finance_lifecycle.py
backend/apps/finance/migrations/0005_finance_account_metadata.py
backend/apps/finance/migrations/0006_finance_cost_centres.py
backend/apps/finance/migrations/0007_strict_fiscal_year_range.py
backend/apps/finance/migrations/0008_bank_statement_import.py
backend/apps/finance/migrations/0009_bank_statement_direction.py
backend/apps/finance/migrations/0010_secure_journal_attachments.py
backend/apps/finance/migrations/0011_receipt_voucher_drafts.py
backend/apps/finance/migrations/0012_payment_contra_voucher_drafts.py
backend/apps/payroll/models.py
backend/apps/payroll/services.py
backend/apps/payroll/views.py
backend/apps/payroll/migrations/0001_initial.py
backend/apps/payroll/migrations/0002_payroll_accounting_batch_hospital.py
backend/apps/procurement/contracts.py
backend/apps/procurement/models.py
backend/apps/procurement/services.py
backend/apps/procurement/views.py
backend/apps/procurement/urls.py
backend/apps/procurement/migrations/0001_initial.py
backend/apps/procurement/migrations/0002_accountspayablehandoff_procurementapprovalpolicy_and_more.py
backend/apps/procurement/migrations/0003_purchasereturnline_inventory_batch_id_and_more.py
backend/apps/billing/access.py
backend/apps/billing/models.py
backend/apps/billing/services.py
backend/apps/billing/views.py
backend/apps/billing/migrations/0001_initial.py
backend/apps/billing/migrations/0002_remove_invoiceitem_uq_invoice_item_charge_request_and_more.py
backend/apps/billing/migrations/0003_billing_hospital_scope.py
backend/apps/billing/migrations/0004_outpatientpayerselection.py
backend/apps/payments/models.py
backend/apps/payments/views.py
backend/apps/payments/migrations/0001_initial.py
backend/apps/payments/migrations/0002_refund.py
backend/apps/payments/migrations/0003_alter_payment_payment_method_and_more.py
backend/apps/insurance/contracts.py
backend/apps/insurance/services.py
backend/apps/insurance/models.py
backend/apps/government_schemes/services.py
backend/apps/government_schemes/models.py
backend/apps/iam/permissions.py
frontend/src/features/payments/api.ts
frontend/src/features/payments/FinanceAccountingWorkspace.tsx
frontend/src/features/payments/FinanceAccountingWorkspace.test.tsx
frontend/src/features/payments/FinanceWorkspace.tsx
frontend/src/features/payments/FinanceWorkspace.test.tsx
frontend/src/features/payments/FinanceJournalPanel.tsx
frontend/src/features/payments/FinanceReceiptVoucherDraftWorkspace.tsx
frontend/src/features/payments/FinanceReceiptVoucherDraftWorkspace.test.tsx
frontend/src/features/payments/FinancePaymentVoucherDraftWorkspace.tsx
frontend/src/features/payments/FinancePaymentVoucherDraftWorkspace.test.tsx
frontend/src/features/payments/FinanceContraVoucherDraftWorkspace.tsx
frontend/src/features/payments/FinanceContraVoucherDraftWorkspace.test.tsx
frontend/src/features/iam/WorkspaceView.tsx
frontend/src/features/iam/portals.ts
contracts/openapi/nextcare-v1.yaml
docs/finance/FIN_POLICY_DEPENDENCIES.md
docs/finance/FIN_REMAINING_GAPS.md
docs/finance/FIN_REQUIREMENT_TRACEABILITY.md
docs/finance/FIN_INTEGRATION_CONTRACTS.md
docs/finance/FIN_SECURITY_REVIEW.md
docs/finance/FIN_DATABASE_VERIFICATION.md
docs/finance/FIN_TEST_EXECUTION_REPORT.md
docs/intern-3/FINANCE_PHASE_0_REVIEW.md
docs/intern-3/FINANCE_CURRENT_STATE_REASSESSMENT.md
docs/intern-3/FIN_CODE_LEVEL_INSPECTION_REPORT.md
```

No application code, frontend code, migration, database or pre-existing developer change was modified. Only this new report was created. No tests, checks, migrations, database operations, dependency installations or Git mutations were performed.
