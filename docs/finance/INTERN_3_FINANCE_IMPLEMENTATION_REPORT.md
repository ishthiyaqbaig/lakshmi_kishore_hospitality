# Intern 3 Finance implementation report

**Date:** 2026-12-29\
**Branch:** `feature/finance-hrms-integration`\


## Follow-up changes

- FIN-002/007/008/023 now have isolated ledger, balance, concurrent posting and audit evidence.
- FIN-003/004/005/021 have isolated AR/AP, Procurement and replay checks. Billing and Payments contracts remain outstanding.
- FIN-009/010/011/013/019 now expose separate voucher, movement and adjustment queues in FinanceAccountingWorkspace. Reviewers enter actual rejection reasons. A submitted voucher remains separate from posting. Petty cash locks the movement and period without locking the nullable counterpart join. Migration 0027 corrects state after 0022 and the parallel 0020.
- FIN-012 POST expense-approval-authorities/ submits a nomination. PATCH expense-approval-authorities/{id}/ submits one limit, revocation or reactivation request. Both return 201 pending and replace direct edits. GET expense-authority-requests/ lists hospital history. POST expense-authority-requests/{id}/approve/ or reject/ records a separate immutable decision and audit in one transaction. Paths are under /api/v1/finance/. The requester and nominee cannot review. Approval alone leaves authority unchanged. The release operation below is separate.
- FIN-006/014/015/016/024 have isolated report, bank replay, attribution and closed-period checks. Concurrent period close remains open.
- FIN-017 now respects as_of_date and rejects invalid or conflicting cutoffs. FIN-018 returns unclassified net movement, incomplete classification and an unknown reconciliation amount. No cash-flow assignment was inferred.
- FIN-020 now supports governed calculation and a read-only register after calculation. Statutory output and FIN-022 approval remain blocked. See the dependency register.

## Files in this follow-up

Backend under backend/apps/finance — views.py, urls.py, serializers.py, services.py, tests.py, migrations/0027_restore_custodian_hospital_state.py.
Frontend under frontend/src/features/payments — FinanceAccountingWorkspace.tsx, FinanceControlsWorkspace.tsx, FinanceAccountingWorkspace.test.tsx.
Documentation under docs/finance — the five INTERN_3_FINANCE files ending IMPLEMENTATION_AUDIT, IMPLEMENTATION_REPORT, TEST_REPORT, POLICY_DEPENDENCIES and INVENTORY_HANDOFF (.md).

The previous model fix is retained. No unrelated source edits, staging or Git history operations. No shared database operations.

## Latest isolated implementation and verification

Ledger and trial reports include opening and period balances, with source links where present. Displayed ledger exports cover the selected page. The new streamed export covers all matching lines. Voucher printing uses text content for posted linked records. Expenses routes to drafts. Finance avoids requesting Payments data without the relevant permission.

Under /api/v1/finance/ the new endpoints are

- GET and POST policy-proposals/ store hospital-specific inactive versions with an owner reference. GET reports/tax/ remains the compatibility response with unavailable totals. Authorized register users load tax-register/ instead. An inactive proposal cannot authorize posting.
- POST periods/{id}/reopen/ returns 201 for a pending request. GET reopen-requests/ lists reviews. POST reopen-requests/{id}/approve/ or reject/ checks independent authority and the original closure. Clients must wait for a successful approval before treating a period as open.
- POST expense-authority-requests/{id}/apply/ requires a reviewed request, a separate release permission, matching hospital, documented authorization and effective dates. Only synthetic tests supplied a release.
- GET reports/reconciliation-exceptions/ checks report, AR and AP read permissions individually. It lists selected invoice exceptions and does not retry accounting events.

Backend changes in backend/apps/finance include models.py, reviews.py, serializers.py, services.py, views.py, urls.py, tests.py, migrations/0028_controlled_reviews.py and migrations/0029_review_permissions.py. FinanceReopenRequest, FinanceAuthorityApplication and FinancePolicyProposal persist review state, applied authority evidence and proposals. Catalog additions are period_reopen approve/reject, expense_authority release and finance_policy view/configure. No production grants.

Frontend changes in frontend/src/features/payments include FinanceReviewWorkspace.tsx, FinanceAccountingWorkspace.tsx, FinanceControlsWorkspace.tsx, FinanceWorkspace.tsx, FinanceAccountingWorkspace.test.tsx and FinanceWorkspace.test.tsx.

Operational acceptance is pending. The implementation audit details each requirement. The detailed matrix tracks remaining engineering and acceptance.

## Subsequent isolated workflow work

- FIN-002/007. GET /api/v1/finance/ledger/{account_id}/?export=csv requires both report view and export, streams the full ordered filter result, escapes formula-like text and records an export request. Drill-through opens the selected account. Period opening and running balances stay in the report scope.
- FIN-003–005. The client consumes paginated ageing arrays and meta.summary. Invoice total calculation uses integer scaling and per-line rounding. AP draft creation accepts a document reference and optional planned payment date. A plan does not execute a payment. Only submitted invoices can be rejected. Payment and receipt actions now use the API permission names. Full allocation retries return the original record. Overdue invoices remain selectable.
- FIN-006/008/015. Journal input accepts cost centre IDs per line. Reversals preserve original attribution. Historical journal departments cannot be silently reassigned. Department selection requires an explicit reference.
- FIN-014. Multipart column_date, column_reference, column_description, column_debit and column_credit override default headers. Reimporting identical bytes with conflicting mapping fails. Correcting an unsettled match requires previous_line_id, a different eligible journal line and reason. The UI passes expected_line_id on reconciliation. Prior clients omitting that optional field lack the stale-selection check.
- FIN-016–018. Stale report responses are ignored when switching statements. Balance sheet uses a cutoff. Reports remain provisional.
- FIN-021/024. Checks now compare posted line totals, invoice source identity, reversals and mapping availability. Reopening checks overlapping fiscal years even for legacy unlinked periods.

Additional files touched in this iteration are backend/apps/finance/{models,serializers,services,views,reviews,tests}.py, migrations/0030_payment_plan_bank_columns.py and migrations/0031_preserve_journal_department.py under that app, backend/finance_chrome_smoke.py, frontend/e2e/finance-isolated.mjs and frontend/src/features/payments/{FinanceAccountingWorkspace,FinanceAccountingWorkspace.test,FinanceSubledgerPanel,FinanceSubledgerPanel.test,FinanceReviewWorkspace}.tsx. No role bindings were added to the application.

Remaining technical work includes operational scanner verification and external Procurement schedule testing, broader bank formats, large-volume browser coverage, statutory calculation and drill-down, classified cash flows, delegation and escalation execution, and cross-source resolution and retry controls. See the implementation audit for the per-item breakdown.

The ledger detail control loads the existing journal detail endpoint only with journal_entry/view. A separate voucher/view request to vouchers/?journal_entry_id={id} is scoped to the hospital and posted journal. The client checks the voucher identity against the line source reference. The final two-role Chrome test covered both the permitted and restricted views.

## Supplier evidence, controlled vouchers and reconciliation

- FIN-004/005 uses hospital-scoped payables/{invoice_id}/documents/ and plans/ under /api/v1/finance/. The initial schedule is retained. Revisions require the current version and a reason. An empty date clears a plan. Scheduling does not issue a payment. Uploads are limited to drafts and remain unavailable until a scanner returns clean. Journal and expense scan dispatch now reference defined tasks.
- FIN-009/010/011 uses one submission form with an explicit open period. Previously the journal form called the same URL without a period and the other form could leave the controlled record in draft. Submission now links and submits atomically, preserving the preparer, enforcing separation and preventing parallel journal workflows. Existing linked drafts can be submitted in Voucher Approvals. The contra path agrees with the existing draft transfer service. No account codes were introduced.
- FIN-013/019 adds structured adjustment lines and reference choices for authorized users. Omitted journal line sides default to decimal zero. The petty cash form skips blank optional references.
- FIN-021 adds GET /api/v1/finance/reports/voucher-reconciliation/. It reports discrepancies without changing a ledger. It does not verify external bank or supplier records.

Additional backend files under backend/apps/finance include payable_support.py, tasks.py, attachment_services.py, migrations/0032_payable_support.py, migrations/0033_payable_support_controls.py, models.py, services.py, serializers.py, urls.py, views.py, reviews.py and tests.py. Frontend files under frontend/src/features/payments include FinancePayableSupport.tsx and its test, FinanceAccountingWorkspace.tsx, FinanceSubledgerPanel.tsx, FinanceControlsWorkspace.tsx, FinanceReviewWorkspace.tsx and the receipt, payment and contra draft workspaces. The isolated runner uses backend/finance_chrome_smoke.py and frontend/e2e/finance-isolated.mjs.
The FR-PRO queue and import now use scoped_ap_handoffs. The handoff, supplier and invoice must belong to the requesting hospital. The supplier, invoice and order links must agree. Gross amount must agree with the submitted invoice, and net must agree with gross less credits for a positive payable. A different hospital's posted handoff no longer returns an acknowledgement-specific error. Unscoped legacy data stays excluded. Existing Procurement records are unchanged. An isolated test imported a scoped handoff, added a schedule, replayed the import and confirmed one AP record, one preserved schedule and no posting on import.

## Expense approval and release verification

FIN-012 now supports correcting rejected expenses and submitting another approval attempt with the prior decision preserved. The Chrome runner starts with one synthetic nomination and a separate synthetic Finance authority. A reviewer approves the nomination and another user applies it during a test-only release window. PostgreSQL migration 0034 requires a reviewed nomination for new authority inserts, requires a linked release before transaction commit and prevents deleting authorities or rewriting release history. It does not retroactively validate existing rows. Existing operator roles and production configuration were unchanged.

The expense payment journal retains the cost centre. Replayed changes to settlement accounts fail. The journal queue reloads on entry so an approver with an older session sees new submissions. Manual create and update requests cannot claim the expense journal source. The settlement view distinguishes journal posting from bank payment. The API retains the existing paid status for compatibility with posted accounting journals and reports reversed after a posted reversal. No external payout was submitted.

The new GET /api/v1/finance/reports/expense-reconciliation/ endpoint compares approvals and posted expense lines. FIN-014 accepts explicit comma, tab or semicolon separators and ISO, DD/MM/YYYY, MM/DD/YYYY or DD-MM-YYYY dates. Duplicate file identity includes a check for conflicting format choices. FIN-016 through FIN-018 compare the cumulative posted result with the balance sheet and verify net movement across configured bank ledgers. No classification, opening amount or equity adjustment is created. FIN-019 audit history provides filtered, paginated access by action and record type.

Changes in this pass are under backend/apps/finance in services.py, views.py, serializers.py, reviews.py, urls.py, tests.py and migrations/0034_expense_authority_release_integrity.py. Other code paths are backend/finance_chrome_smoke.py, frontend/e2e/finance-expense-isolated.mjs, frontend/e2e/finance-isolated.mjs and frontend/src/features/payments/{FinanceAccountingWorkspace,FinanceAccountingWorkspace.test,FinanceExpenseDraftWorkspace,FinanceReviewWorkspace}.tsx. The implementation audit, test report, policy dependencies and this report document the changes.

## FIN-020 and FIN-022 technical follow-up

The Procurement posting flow in backend/apps/finance/services.py and views.py locks the handoff, supplier and invoice again before posting. It checks tenant, amount after credits, exact match, invoice identity, date, active supplier, pending handoff and currency. backend/apps/procurement/contracts.py requires a single current configuration with a literal boolean true. The existing global setting remains global. The callback and journal commit together. Retry returns the posted invoice. No Inventory posting path was added.

### Finance workspace

1. Under Accounting → Finance Policies create a named proposal. Use the same name and kind for a correction. Drafts remain immutable. A proposal's is_active field is always false. The lifecycle field and the append-only decision stream determine whether terms are released.
2. Use Pending review and release to compare current and proposed versions. Each decision requires a reason. The maker submits or withdraws. A reviewer starts review or rejects. A separate legal signatory is required for tax. The owner approves. A release actor distinct from maker and owner activates during the effective window. The reviewer can release only with a separate appointment. A newer release supersedes the prior active version. End dates are inclusive. Expiry takes effect on reads even before the expiry event is recorded.
3. Under Tax Reporting select an authorized source and enter its UUID. The browser sends identity only. A storage key of hospital, side and UUID prevents repeated registration. The server resolves the active policy for the invoice date. The original result survives supersession. A later full credit uses that exact snapshot. Missing or ambiguous coverage fails closed. Exceptions record failed calculation attempts, including previously resolved failures. Date filters apply to source dates.
4. Review source comparison and posted journal gross totals. A gross match alone cannot establish tax coding. Component checks need explicit account and side evidence. A missing journal, reversal, incomplete binding or mismatched source is surfaced separately. External statutory validation remains UNVERIFIED.

### Interfaces

Under /api/v1/finance/ use GET and POST policy-proposals/, POST policy-proposals/{id}/decisions/ with action and reason, POST tax-register/ with source_type and source_id, and GET tax-register/?from=YYYY-MM-DD&to=YYYY-MM-DD. The register returns currency totals, source references, classification, jurisdiction, calculation reference, component amounts, withholding, exceptions and reconciliation. Register view and report view are both required for this hospital-wide report. Calculation also requires register create and view plus invoice view on the side used.

### Changed paths in this follow-up

- backend/apps/finance/ includes models.py, reviews.py, governance.py, tax_engine.py, tax_register.py, urls.py, views.py, services.py, tests.py and test_policy_tax.py.
- backend/apps/finance/migrations/ includes 0035_policy_and_tax.py, 0036_policy_history.py and 0037_guard_policy_release.py. The database enforces history immutability, workflow insertion guards and unique source identities. The transaction-local insertion markers guard accidental direct writes. Database administrators must still control SQL access.
- backend/apps/procurement/contracts.py and backend/finance_chrome_smoke.py.
- frontend/src/features/payments/ includes FinanceReviewWorkspace.tsx, FinanceGovernance.tsx and FinanceGovernance.test.tsx. Browser coverage is in frontend/e2e/finance-policy-isolated.mjs.
- docs/finance/ includes INTERN_3_FINANCE_SRS_AUDIT.md, INTERN_3_FINANCE_IMPLEMENTATION_AUDIT.md, INTERN_3_FINANCE_IMPLEMENTATION_REPORT.md, INTERN_3_FINANCE_POLICY_DEPENDENCIES.md and INTERN_3_FINANCE_TEST_REPORT.md.

The original checklist and implementation audit retain different historical classifications for FIN-023 and FIN-024. This follow-up updates FIN-020 and FIN-022 only. No production acceptance is inferred from isolated tests.

## Source changes after the 318-case baseline

The current worktree has newer code than the last recorded test run. No tests, builds, lint checks or migrations were executed for this revision. All items below await runtime verification. FIN-022 remains BLOCKED — PENDING FINANCE OWNER APPROVAL.

| Checklist | Changes in this revision | Still required |
|---|---|---|
| FIN-001, 008, 023 | Released account-pair checks, reserved source identities, opening replay comparison, reversal balance and line checks | Authorized account codes, source-specific mappings and operator acceptance |
| FIN-002, 006, 007, 015, 016, 017 | Account Reconciliation displays prior, opening, movement and closing amounts, header differences, trial balance, cumulative income, balance sheet and department exceptions | Opening evidence, attribution policy, actual volume and data verification |
| FIN-003, 004, 005, 021 | Billing import for fully outstanding final invoices, draft replay checks, supplier scope and scan guards, Procurement discrepancies, settlement replay and Payroll acknowledgement checks | Authoritative Billing bindings, upstream contracts and live scanner |
| FIN-009, 010, 011 | Released voucher series, reversal status and draft controls, payment allocation checks | Approved sequences, external receipt and transfer reconciliation |
| FIN-012, 013 | Provider evidence ingestion with existing payout lifecycle and bank linkage, custodian and period rechecks, dated cash counts and issue limits | Verified provider input, custody limits and sign-off. No transfer execution |
| FIN-014 | Independent correction notes on reconciled lines with immutable statement evidence | Bank formats, authorization for any ledger or match replacement |
| FIN-018 | Released classifications for configured bank ledger movements, unclassified count and amount | Approved movement bindings and cash scope |
| FIN-019, 022 | Actor-specific approval limits, mapping and numbering proposals under existing policy lifecycle | Hospital appointments, escalation and delegation decisions |
| FIN-020 | Allocated partial credits, remaining component bounds and optional credit journal comparison | Approved tax-specific source documents, cumulative withholding semantics and statutory validation |
| FIN-024 | Coverage and integrity checks, independent fiscal year reopening, existing period reviews stay separate | Approved closure checklist and release authorities |

### Source locations

Backend changes under backend/apps/finance include close_controls.py, corrections.py, policy_bindings.py, source_controls.py, payouts.py, models.py, serializers.py, services.py, views.py, urls.py, reviews.py, governance.py, attachment_services.py, tax_engine.py, tax_register.py and migrations/0038_correction_history.py. backend/config/settings/base.py adds an opt-in local scanner path.

Frontend changes under frontend/src/features/payments include FinanceAccountingWorkspace.tsx, FinanceSubledgerPanel.tsx, FinanceReviewWorkspace.tsx, FinanceControlsWorkspace.tsx and FinanceGovernance.tsx.

Migration 0038 is authored only. It adds correction history and permission definitions without assigning roles, extends proposal kinds and permits multiple credit snapshots per invoice. Once multiple credits exist, reverting to a single-credit constraint would require a separate data review. No rollback has been attempted.

New or extended Finance endpoints under /api/v1/finance/ include subledger/ar/import-billing/, reports/account-reconciliation/, year-reviews/, bank-corrections/, expense-settlements/, policy-proposals/, posting-mappings/ and tax-register/. The bank workflow records reviewed annotations only. Corrections cannot overwrite bank history. The existing journal reversal workflow retains separate approval and posting.

## Finance and Billing follow-up — implementation only

This update supersedes the earlier annotation-only description. No runtime verification, schema deployment or hospital authorization is implied. FIN-022 remains BLOCKED — PENDING FINANCE OWNER APPROVAL.

### Deployment and review

- After 0040, the authored migrations are 0041_bank_match_evidence, 0042_configuration_release and 0043_petty_advance. They add original match evidence, a configuration proposal type with a tax/legal transition guard, and a nullable advance link. No historical relationships were inferred. Review historical returns before using linked clearances.
- FINANCE_RELEASE_FILE is an absolute deployment-managed JSON file. The hierarchy is hospital UUID, category, revision, then an object with approved, reference and values. Duplicate keys are rejected. Keep evidence and credentials out of the repository. External appointments use the external revision and cannot be proposed through Finance.
- Finance Policies → Configuration release → Load available revisions reads metadata from GET /api/v1/finance/release-catalog/. Use the category as name, reference as owner reference and copy category, revision and digest. Submit for independent review, legal sign-off for tax_inputs, owner approval and separate activation. Changes to the reviewed object invalidate its digest. Existing deployments must resolve competing settings first.
- Categories include billing, limits, settlements, tax_inputs, reporting and routing. The first four consume the hospital-level objects previously read from deployment settings. For routing, financial_adjustment carries a reference matching the policy escalation field and ordered steps with after_seconds and principals (user UUID strings). Start at zero. Elapsed time selects a step. Separate limits, delegation and IAM checks still apply. Posting evaluates the step at approval time and rechecks current authority.
- Optional FINANCE_PAYOUT_READER names a trusted adapter class. Its fetch_verified method accepts hospital_id, expense_id, contract, lookup and timeout as keyword arguments. The adapter must enforce the timeout and verify provider evidence. Released instructions bind lookup, contract, provider_reference and journal_id. Provider failure leaves local state unchanged. Only a confirmed failed attempt allows a later attempt.

### Operational changes

- Bank Corrections supports note or release. The reviewer confirms the requested operation against the recorded match. A linked payout prevents release. Releasing removes only the match and reconciliation metadata, preserving evidence and the GL. Match and reconcile again through existing controls.
- A petty cash return requires an advance ID. A settlement with an advance ID clears against the approved FR-FIN-PETTY advance_settlement mapping. Direct cash expenses leave that field blank. The posting lock serializes outstanding and cash checks. A linked journal cannot be reversed independently.
- Reporting values may contain cash_codes, cash_scope_verified, department_allocations keyed by unassigned journal line UUID with cost-centre UUID values, and statements keyed by displayed control digest. Reviewed statements require reference, reconciled and classification_verified. Cash flow and balance sheet also require opening_verified. Only a verified source reconciliation should be released. A digest identifies a statement and does not establish correctness by itself. Attribution changes are reporting-only.
- Tax inputs support lines identified by id, category, jurisdiction, amount, discount and adjustment. Line withholding needs explicit per_line scope. Credit lines are keyed by original line ID and each supplies amount and any required partial allocation. Single-rule cumulative scope requires party, from, until, strategy, previous_base and previous_withheld inside cumulative. Supported explicit strategies are excess and full_on_threshold. Combined multi-line cumulative instructions are rejected. No statutory validation or filing is claimed.
- Billing AR events can be filtered by receipt_state pending, rejected or processed. A receipt does not authorize a GL entry. Reporting excludes processed insurance and scheme offsets from settlement totals. Unresolved disputes do not automatically become patient debt.

### Outstanding engineering and evidence

Coordinated corrections for already settled payouts and posted petty cash, historical advance attribution, combined multi-line cumulative withholding, provider-specific implementation and live integration acceptance remain open. Review report performance and historical period restatement semantics before deployment. No new test results or completion percentages are assigned.

## Follow-up implementation — source corrections and cumulative calculations

This section updates the previous outstanding list. No tests, provider calls, migration execution or production changes were performed. FIN-022 remains BLOCKED — PENDING FINANCE OWNER APPROVAL.

- FIN-020. Multi-rate invoices may use cumulative withholding. Supply cumulative.line_order as the exact list of withholding-bearing line IDs in calculation order. Each line resolves its own effective policy. The group must share withholding terms and rounding. Prior snapshots and signed credits contribute only their eligible lines. Incompatible rules, inconsistent prior amounts, ambiguous policies or missing evidence fail closed. This is a technical calculation path only.
- FIN-012 and FIN-013. Use Finance Policies → Configuration release with the corrections category. For a journal reversal, key the instruction by original journal UUID. Require approved, source (payout or movement UUID), reference, exact amount string, ISO date and reason. Payouts additionally require provider_reference, return_verified, return_reference and the original statement UUID when reconciled. This records evidence of a return. It does not send money or change the original bank match.
- Prepare the reversal through the existing journal reversal action. A new immutable reservation in 0044_source_reversal_evidence binds the instruction digest to the compensating journal and enforces uniqueness of the provider return per hospital. Review, approve and post through existing controls. Posting rechecks the source, instruction and actor. Reversed movements cease to affect current fund and advance balances. Resolve dependent fund movements newest first. Opening balances remain protected. A changed instruction or rejected draft requires review, never automatic reservation reuse.
- For an unlinked historical posted return, release an instruction keyed by return movement UUID with approved, reference, advance and amount. In Petty cash enter the original advance ID and select Link reviewed return. POST /api/v1/finance/petty-cash-movements/link-return/ only links an unassigned return once under the fund lock. Direct historical cash expenses cannot be retroactively relabeled as advance offsets. Use a reviewed compensating journal where applicable.
- The signed payout reader is optional. See the Billing report for the evidence format. Actual provider interfaces, historical source evidence, hospital mandates and operational acceptance remain external dependencies.

Migration 0044 follows 0043 and is authored only. No source-level estimate represents runtime acceptance.


## Verification follow-up at ac71863

Branch `feature/finance-hrms-integration` at `ac718633afbbab35eab74af58a45e489e79d9ebe` plus unstaged fixes. This section supersedes earlier verification counts for the scoped workflows. Only synthetic data on loopback PostgreSQL 18 was used. Hospital policies POL-001 through POL-010 remain pending. No shared Neon or production access.

| Scope | Technical status | Verified | Remaining evidence |
| --- | --- | --- | --- |
| FIN-003 | IMPLEMENTED — VERIFICATION PENDING | Invoice 100 with direct receipt 40 and voucher 30 leaves 30 due. Duplicate recognition rejected. Replay returns 200. Reversing the allocation retains history and restores 60 due. Concurrent receipt allocations cannot overdraw. | Partial and failed refund scenarios, duplicate recognition in Chrome, live source acceptance |
| FIN-021 | IMPLEMENTED — VERIFICATION PENDING | Missing AP posting visible. Unresolved evidence prevents a matched classification. A synthetic insurance settlement without a mapping stays pending with no posted journal or processed acknowledgement. Providing the synthetic mapping allows recovery and a replay leaves one journal. | Settlement test substitutes the insurance lookup. Verify real source records, authorized dead-letter recovery and orphan review through Chrome. |
| FIN-022 | IMPLEMENTED — VERIFICATION PENDING | Each of ten register codes exercised on PostgreSQL. Separation, legal gate for POL-009, activation, suspension, retirement, replacement and rejection covered. Browser verified four-user tax proposal and snapshot replay. | Browser denial paths, multi-version history and external sign-off remain separate. |

### Defect closure and evidence locations

- `backend/apps/finance/source_register.py::classify` checks outstanding acknowledgements, delivery, differences and historical errors before returning matched. `reconcile_accounts.py` checks the existing settlement currency contract. `sync.py` checks for acknowledged reversal evidence. `services.py` checks independent petty cash posting before mandate evaluation.
- `backend/apps/finance/test_mixed_receipts.py`, `test_policy_tax.py` and `tests.py` contain the receipt, policy, review, settlement retry and petty cash cases. `backend/apps/payments/migrations/0008_finance_payment_state.py` resolves migration-state drift. Finance 0045 is unchanged.
- `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` clarifies missing cash-flow scope. The existing Billing payer-clearance branch in `frontend/src/features/modules/OperationalModuleWorkspace.tsx` uses the correct GOV identifier.

**FIN-022 = BLOCKED — PENDING FINANCE OWNER APPROVAL** for hospital activation. A synthetic register decision does not release operational mappings, limits or tax rules. The synthetic owner, legal reviewer, release grants and pricing permissions exist only in isolated fixtures. No production authority, tax classification or mapping was assigned.

### Review inventory

The 23-file baseline already contained Billing draft_charges.py, Finance source_register.py and Finance migration 0045. This follow-up adds `backend/apps/finance/test_mixed_receipts.py` and `backend/apps/payments/migrations/0008_finance_payment_state.py`. The pre-existing untracked `docs/intern3/INTERN_3_REQUIREMENT_TRACEABILITY_MATRIX.md` was appended. Tracked paths touched below include import-only cleanup. Only the payer-clearance identifier change belongs to this review in the shared OperationalModuleWorkspace file.

- `backend/apps/billing/consolidation.py`
- `backend/apps/billing/controls.py`
- `backend/apps/billing/corrections.py`
- `backend/apps/billing/note_tax.py`
- `backend/apps/billing/services.py`
- `backend/apps/billing/test_invoice_items_api.py`
- `backend/apps/billing/urls.py`
- `backend/apps/finance/billing_intake.py`
- `backend/apps/finance/governance.py`
- `backend/apps/finance/reconcile_accounts.py`
- `backend/apps/finance/services.py`
- `backend/apps/finance/source_register.py`
- `backend/apps/finance/sync.py`
- `backend/apps/finance/test_policy_tax.py`
- `backend/apps/finance/tests.py`
- `backend/apps/finance/urls.py`
- `backend/finance_chrome_smoke.py`
- `docs/finance/INTERN_3_FINANCE_IMPLEMENTATION_AUDIT.md`
- `docs/finance/INTERN_3_FINANCE_IMPLEMENTATION_REPORT.md`
- `docs/finance/INTERN_3_FINANCE_POLICY_DEPENDENCIES.md`
- `docs/finance/INTERN_3_FINANCE_TEST_REPORT.md`
- `docs/intern3/BILLING_IMPLEMENTATION_AUDIT.md`
- `docs/intern3/BILLING_IMPLEMENTATION_REPORT.md`
- `docs/intern3/BILLING_TEST_REPORT.md`
- `frontend/e2e/finance-policy-isolated.mjs`
- `frontend/src/features/billing/BillingWorkspace.test.tsx`
- `frontend/src/features/modules/OperationalModuleWorkspace.tsx`
- `frontend/src/features/payments/FinanceAccountingWorkspace.tsx`


## Isolated regression and Chrome closure

This supersedes earlier open regression and browser findings for FIN-003, FIN-021, FIN-022 and BIL-002 on `feature/finance-hrms-integration` at `ac718633afbbab35eab74af58a45e489e79d9ebe` plus local changes. See [the 37-case ledger](../intern3/BILLING_TEST_REPORT.md) for the selections and fixture changes. All 37 previously failing names passed. Unique passing results include 42 Billing, 13 Payments, 262 Finance, two selected IAM and 95 frontend tests. Other IAM and application suites are outside this count.

| Requirement | Final isolated verification |
| --- | --- |
| BIL-002 | Chrome added and released a second encounter charge. Same-session API calls checked 1800 then 900 net, denied the wrong workspace (403), duplicate insertion (409) and post-finalization editing (409). Final status and one active item were checked directly on PostgreSQL. |
| FIN-003 | Chrome allocated 30 beside a direct payment of 40, replayed the same allocation identity without changing the 30 outstanding, rejected a conflicting 29 and reversed the allocation. The reconciliation history displayed a rejected refund and the reversal. Partial and full cash refund processing, failed attempts and concurrency passed in backend tests. |
| FIN-021 | Chrome found a missing AP posting and orphan journal. A persisted insurance claim settlement initially stayed pending without its mapping. After synthetic configuration, the UI retry processed it (200). A repeated session request was refused (404) and the database contained exactly one posted settlement journal. |
| FIN-022 | The register began at 0 of 10 active. Four synthetic Finance sessions exercised submission, independent review, tax/legal review, owner decision and activation. The maker's approval attempt returned 403. Chrome showed decision history, compared active version 1 with draft version 2 and replayed the tax calculation with one stored snapshot. |

Chrome used the installed browser in headless mode, local production bundle and synthetic PostgreSQL records via `FIN_POLICY_SMOKE=1` and `python finance_chrome_smoke.py`. Negative requests and revision creation used the authenticated browser context API. The remaining UI transitions were exercised via Playwright. Earlier attempts exposed an ambiguous history locator, an incorrect duplicate-response expectation and misplaced revision evidence. Final local log chrome15 passed. This verifies the listed scenarios only. No production acceptance, external integration certification or deployment permissions are implied.

**FIN-022 = BLOCKED — PENDING FINANCE OWNER APPROVAL**. POL-001 through POL-010 remain pending for the hospital. No shared Neon or production data was accessed.

### Follow-up changes

- Billing duplicate validation in `backend/apps/billing/services.py` now runs before the general eligibility check. Test setup and coverage changed in `backend/apps/billing/synthetic_contracts.py` (new), `tests.py`, `test_int02_missing_service.py`, `test_integration_idempotency.py` and `test_a2_invoice_lifecycle.py`.
- Test-only Payments changes are in `backend/apps/payments/tests.py` and `test_a4_refunds.py`. Explicit counter and approval settings are synthetic.
- `backend/apps/iam/services.py` checks the requested department against the grant hospital before granting cross-department WebSocket access. `backend/apps/iam/test_security_integration.py` resolves contradictory null-scope expectations.
- Browser setup and assertions are in `backend/finance_chrome_smoke.py` and `frontend/e2e/finance-policy-isolated.mjs`. No new migration in this follow-up.
