# Billing Test and Verification Report

**Environment:** Windows local worktree; branch `feature/finance-hrms-integration`. Shared Neon and production were not written or migrated.

## Checks executed

| Command | Result | Notes |
|---|---|---|
| `npm test -- --run src/features/billing/BillingWorkspace.test.tsx` | **16 passed, 0 failed, 0 skipped** | Exit 0. jsdom printed expected navigation-not-implemented diagnostics from PDF link behavior; test suite passed. Includes new Finance handoff status UI assertion. |
| `npm run build` | **Passed** | TypeScript and Vite production build succeeded (2,149 modules). Existing large-chunk warning remains. |
| `.venv/Scripts/python.exe -m py_compile` on changed Billing Python files | **Passed** | Python 3.11.9 syntax validation. |
| `.venv/Scripts/python.exe -m ruff check` on changed Billing Python files | **Passed** | Ruff reports no issues after import ordering correction. |
| `manage.py check` with isolated-only test settings | **Passed** | Django system check identified no issues. The supplied test URL was constrained to `postgres-test/nextcare_test`; no database was accessed by this check. |
| `pytest --collect-only -q apps/billing` | **Passed: 40 collected** | Collection only; no Billing tests executed. |
| Billing finalized-event builder with synthetic in-memory fixture + Draft 2020-12 schema validation | **Passed** | Validates event-builder payload and schema without a database connection. This is not PostgreSQL integration evidence. |

## Checks unavailable

- Backend database tests were not executed: the project-local Python 3.11 environment and dependencies are available, but the required isolated PostgreSQL service is not reachable at `127.0.0.1:5432`.
- Docker PostgreSQL could not start or be queried: Docker API returned permission denied for `dockerDesktopLinuxEngine`.
- `manage.py makemigrations --check --dry-run billing` did not complete in the unavailable test-service environment and was stopped; it is not counted as passing. No migration was applied and no SQLite substitute was used.
- No authenticated browser E2E workflow was run.
- No Finance consumer acknowledgement or GL posting was verified; this event stays pending by design until a policy-safe consumer exists.

## Priority order for execution when isolated PostgreSQL is available

1. **P0 — BIL-001–005:** charge intake/itemization, invoice assembly, finalization immutability, cancellation, and PDF authorization. Existing backend cases cover these paths, including `test_invoice_finalization_idempotency_immutability_and_zero_tariff`, cancellation lifecycle, encounter/admission aggregation, and PDF generation. Collection succeeded; database execution is pending.
2. **P1 — BIL-006–016 and BIL-020–025:** source-stream lifecycle, payment/advance allocation, balance reconciliation, idempotency/replay, and the Billing-to-Finance handoff. Existing tests cover charge replay and isolation; the new handoff assertions are collected but require PostgreSQL to execute.
3. **Policy-gated — BIL-017–018:** run only after authorized discount and tax configurations exist. Tests must use synthetic isolated configuration and prove missing/ambiguous rules fail closed; production policy values remain inactive until approved.
4. **Configuration-dependent — BIL-014 and BIL-019:** add package and credit/debit adjustment workflow tests after the required authorized configuration and workflow are implemented.

The later encounter/admission context implementation is intentionally unverified: the user requested implementation only and no tests/checks were run after that code change.

## New regression coverage (added, not executed)

`backend/apps/billing/test_a2_invoice_lifecycle.py::test_invoice_finalization_idempotency_immutability_and_zero_tariff` now asserts that finalization writes one `billing.invoice.finalized.v1` outbox event with schema version, source lineage, Decimal totals, pending status and no false Finance acknowledgement, validates the persisted payload against `contracts/events/billing.invoice.finalized.v1.schema.json`, and confirms same-key replay does not duplicate the event. The same test requests the hospital-scoped handoff status endpoint. Existing cross-hospital invoice API coverage also asserts that this endpoint returns 404 for another hospital's invoice. These DB-backed assertions were collected but **not executed** because isolated PostgreSQL was unavailable.

## Environment isolation

`docker-compose.test.yml` defines an isolated `nextcare_test` PostgreSQL service on a dedicated network and tmpfs. Docker daemon access was denied before any service started. No database was modified. Shared Neon and production were not accessed for writes, seeds or migrations.


## Verification follow-up at ac71863

Branch `feature/finance-hrms-integration` at `ac718633afbbab35eab74af58a45e489e79d9ebe` plus unstaged fixes. This section supersedes earlier verification counts for the scoped workflows. Only synthetic data on loopback PostgreSQL 18 was used. Hospital policies POL-001 through POL-010 remain pending. No shared Neon or production access.

| Scope | Technical status | Verified | Remaining evidence |
| --- | --- | --- | --- |
| BIL-002 | IMPLEMENTED — VERIFICATION PENDING | Same-patient second encounter required an exact synthetic release and independent authority. New line doubled 900 to 1800. Release restored 900. Concurrent appends returned 201 and 409 with one active addition. API tests cover patient, hospital, episode, finalized invoice, missing tariff and audit rollback. | Multi-admission acceptance, browser negative cases, finalized correction and the broader Billing regression suite. |

### Reproducible evidence

Commands below assume the project's isolated test settings, dedicated loopback test role and separate test database names. Never use a deployed database. Python 3.11.9, Django 5.2.20, pytest 8.4.2. The two backend selections are disjoint. Counts exclude intermediate reruns.

| Selection | Collected | Executed | Passed | Failed | Skipped | Errors |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Finance and invoice items | 272 | 272 | 272 | 0 | 0 | 0 |
| Other Billing and Payments | 45 | 45 | 8 | 37 | 0 | 0 |
| Backend combined | 317 | 317 | 280 | 37 | 0 | 0 |
| Focused frontend, 12 suites | 95 | 95 | 95 | 0 | 0 | 0 |

From backend with isolated variables set and fresh temporary directories per run:

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate --plan
python manage.py migrate finance 0044 --noinput
python manage.py migrate finance 0045 --noinput
python -m pytest apps/finance apps/billing/test_invoice_items_api.py --reuse-db --tb=short --disable-warnings --basetemp="$t/tmpfinal272" --junitxml="$t/final272.xml"
python -m pytest apps/billing apps/payments --ignore=apps/billing/test_invoice_items_api.py --reuse-db --tb=short --disable-warnings --basetemp="$t/tmplegacy" --junitxml="$t/legacy.xml"
$env:FIN_POLICY_SMOKE="1"
python finance_chrome_smoke.py
```

From frontend run `npm.cmd test -- src/features/payments src/features/billing finance` and `npm.cmd run build`. TypeScript and Vite production build passed with bundle-size warning. Scoped ESLint reported zero errors and one existing hook dependency warning at OperationalModuleWorkspace.tsx line 671. Scoped Ruff passed on Python files from the target commit plus mixed receipts, invoice item tests, Payments 0008 and the Chrome runner.

Initial combined backend run recorded 209 passes, 58 failures and 29 setup errors out of 296 collected. Those are historical results. Final Finance passed 262/262, Billing 18/42 and Payments 0/13. Among the 37 failures, 20 explicitly report BILLING_TARIFF_APPROVAL_REQUIRED. The others involve rejected source events, replay and rollback expectations, invoice assembly, reconciliation and realtime delivery. Some scenarios fail at setup inside the test body before reaching the intended operation. Align synthetic contracts, approved test tariffs, episode evidence and payer prerequisites before diagnosing downstream regressions. Do not weaken production validation. No all-green release claim.

### Browser and database boundaries

Installed headless Chrome, served locally from the production bundle via backend/finance_chrome_smoke.py and frontend/e2e/finance-policy-isolated.mjs. Four Finance sessions and one Billing session. Draft add 201, release 200, server assertion of one remaining active line and 900 net. Missing AP posting shown. Mixed AR allocation 201, reversal 200 and persisted reversed allocation. Register initially 0/10 active. Proposal 201, five decisions 200, tax snapshot 201 then 200 on replay. Database asserted separate decision actors and one snapshot. Earlier attempts exposed stale labels, a missing test host, transaction scope, overlapping synthetic account codes and an ambiguous decision input. The final run passed after fixture isolation and proposal-specific selection. These results exclude unexercised browser actions listed in the audit.

Django checks clean. Finance 0045 depends on 0044_source_reversal_evidence, changes kind choices and replaces the policy guard function, with reverse SQL restoring the earlier guard. No additional policy tables. Clean test installation succeeded. Local downgrade to 0044 and forward migration to 0045 preserved a synthetic mapping proposal, its UUID, terms and four events. No claim about downgrading populated register-only states. Payments 0008 aligns UUID and self-reference migration metadata without table rewrites. Global dry run detected no changes afterward.

## Regression closure for 37 Billing and Payments failures

This follow-up supersedes the preceding open failure count on branch `feature/finance-hrms-integration` at `ac718633afbbab35eab74af58a45e489e79d9ebe` plus local changes. The 37 original JUnit class and test name pairs were compared with passing results. All 37 matched. This is regression evidence for isolated configurations only.

| Isolated test selection | Collected | Executed | Passed | Failed | Skipped | Errors |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| apps/billing | 42 | 42 | 42 | 0 | 0 | 0 |
| apps/payments | 13 | 13 | 13 | 0 | 0 | 0 |
| apps/finance | 262 | 262 | 262 | 0 | 0 | 0 |
| Two selected IAM checks, latest rerun | 2 selected of 34 | 2 | 2 | 0 | 0 | 0 |
| Focused frontend | 95 | 95 | 95 | 0 | 0 | 0 |

The first combined Finance and IAM run had 263 passes and one IAM failure. One test asserted both allowance and denial for the same null department. The current contract requires explicit hospital scope. The test retains the denial and matching-department success. Both IAM checks passed on rerun. Counts above deduplicate those checks.

### Reproduction and limits

Use Django isolated test settings with loopback PostgreSQL, separate test databases per invocation and separate temporary directories. The test suites invoke the existing synthetic seed only inside pytest databases. Do not run against deployed data.

- Backend command pattern was `python -m pytest <selection> --reuse-db --tb=short --disable-warnings --basetemp=<unique-directory> --junitxml=<report.xml>`.
- Selections were `apps/billing`, `apps/payments`, and `apps/finance` with the two IAM cases. The IAM rerun used `apps/iam/test_security_integration.py -k 'workspace_switching_cross_department or websocket_health'`.
- Frontend command was `npm.cmd test -- src/features/payments src/features/billing finance`. All 12 suites passed. jsdom logged a navigation warning.
- Django check, migration drift check, scoped Ruff, browser script syntax and scoped Git whitespace checks passed. No new schema migration was needed.
- Output files in the local verification directory are legacy.xml, billingfinal.xml, paymentsfinal.xml, financefinal.xml, iam9.xml and vitfinal. These are local artifacts outside the repository.

### What changed

A synthetic test contract helper supplies effective tariffs, tax evidence, patient encounters, payer selection and inpatient admission context. Invoice tests use pricing revisions, fresh authorization after cancellation, source-owned clinical events and explicit denial of direct discounts. A two-key idempotency test now uses a shared OPD encounter because a laboratory item can only reference one service. A separate draft assembly test uses a real synthetic lab order item. Cross-patient and invalid context checks enforce non-disclosing 404 responses.

Payments fixtures provide scoped permissions, open counters, tender balances and reviewer authority. Tests reject a cash-to-UPI refund without changing the invoice, verify the correct cash refund, reject an unfunded counter and check independent approval. The WebSocket check waits for the actual approval event with a timeout. Missing deployment grants are still a deployment dependency.

### Original failure ledger

Each row below passed on rerun. The names identify test cases, not unique product defects.

| Original JUnit case | Final result |
| --- | --- |
| `apps.billing.test_a2_invoice_lifecycle.ConcurrentInvoiceFinalizationPGTests::test_concurrent_finalize_with_distinct_keys_permits_only_one` | Passed |
| `apps.billing.test_a2_invoice_lifecycle::test_invoice_aggregates_patient_encounter_and_admission_charges` | Passed |
| `apps.billing.test_a2_invoice_lifecycle::test_invoice_cancellation_lifecycle_charge_release_and_rejections` | Passed |
| `apps.billing.test_a2_invoice_lifecycle::test_invoice_finalization_idempotency_immutability_and_zero_tariff` | Passed |
| `apps.billing.test_a2_invoice_lifecycle::test_invoice_pdf_generation_authorization_and_stored_values` | Passed |
| `apps.billing.test_a2_invoice_lifecycle::test_invoice_rejects_charges_linked_to_a_different_encounter_or_admission` | Passed |
| `apps.billing.test_int02_missing_service.ConcurrentInt02MissingServiceReplayPGTests::test_int02_t13_concurrent_and_repeated_replay_create_single_active_charge` | Passed |
| `apps.billing.test_int02_missing_service::test_int02_t01_to_t12_t14_t15_missing_service_validation_reconciliation_and_replay` | Passed |
| `apps.billing.test_integration_idempotency.ConcurrentBillingIdempotencyPGTests::test_concurrent_double_replay_permits_only_one_success` | Passed |
| `apps.billing.test_integration_idempotency.ConcurrentBillingIdempotencyPGTests::test_concurrent_same_event_id_acquires_single_inbox_and_charge` | Passed |
| `apps.billing.test_integration_idempotency.ConcurrentBillingIdempotencyPGTests::test_concurrent_same_idempotency_key_different_events_create_one_charge` | Passed |
| `apps.billing.test_integration_idempotency::test_charge_acceptance_audit_failure_rolls_back_charge_and_processed_inbox` | Passed |
| `apps.billing.test_integration_idempotency::test_charge_key_strict_acceptance_and_rejections` | Passed |
| `apps.billing.test_integration_idempotency::test_distinct_charge_keys_same_source_and_multi_consumer_isolation` | Passed |
| `apps.billing.test_integration_idempotency::test_free_zero_tariff_vs_missing_expired_invalid_and_replay_lineage` | Passed |
| `apps.billing.test_integration_idempotency::test_inbox_acquisition_bounded_retry_and_unrelated_integrity_failure` | Passed |
| `apps.billing.test_integration_idempotency::test_outbox_poll_and_single_task_consume_charge_events` | Passed |
| `apps.billing.test_integration_idempotency::test_transient_crash_rolls_back_charge_records_attempt_then_recovers` | Passed |
| `apps.billing.test_integration_idempotency::test_transport_dedup_event_id_and_idempotency_key_and_payload_conflict` | Passed |
| `apps.billing.tests::test_billing_realtime_events_on_commit_scope_zero_phi_and_no_duplicates` | Passed |
| `apps.billing.tests::test_draft_invoice_assembly_filters_and_already_invoiced_guard` | Passed |
| `apps.billing.tests::test_manual_charge_idempotency_canonical_charge_key_and_tariffs` | Passed |
| `apps.billing.tests::test_reconciliation_excludes_resolved_items_and_preserves_audit_lineage` | Passed |
| `apps.billing.tests::test_reconciliation_queue_and_api_replay_workflow` | Passed |
| `apps.payments.test_a4_refunds.ConcurrentRefundAndRealtimePGTests::test_ref_t06_concurrent_requests_enforce_refundable_limit` | Passed |
| `apps.payments.test_a4_refunds.ConcurrentRefundAndRealtimePGTests::test_ref_t17_concurrent_completions_allow_only_one` | Passed |
| `apps.payments.test_a4_refunds.ConcurrentRefundAndRealtimePGTests::test_ref_t25_realtime_refund_status_changed_zero_phi_and_scoped` | Passed |
| `apps.payments.test_a4_refunds::test_documented_bank_transfer_and_cheque_payments_require_references_and_reconcile` | Passed |
| `apps.payments.test_a4_refunds::test_ref_t01_full_refund_and_t10_multi_role_user_cannot_self_approve_or_reject` | Passed |
| `apps.payments.test_a4_refunds::test_ref_t01_to_t05_t07_t08_t12_to_t16_t18_to_t24_refund_lifecycle_and_reconciliation` | Passed |
| `apps.payments.tests.ConcurrentPaymentAndRealtimePGTests::test_pay_t12_concurrent_full_payments_prevent_overpayment` | Passed |
| `apps.payments.tests.ConcurrentPaymentAndRealtimePGTests::test_pay_t20_realtime_payment_recorded_zero_phi_and_scoped` | Passed |
| `apps.payments.tests::test_pay_rejects_collection_when_invoice_balance_drifts_from_payment_history[0.00]` | Passed |
| `apps.payments.tests::test_pay_rejects_collection_when_invoice_balance_drifts_from_payment_history[600.00]` | Passed |
| `apps.payments.tests::test_pay_t01_to_t04_t14_t16_full_partial_multi_and_immutability` | Passed |
| `apps.payments.tests::test_pay_t05_to_t11_t13_eligibility_validation_idempotency_and_rollback` | Passed |
| `apps.payments.tests::test_pay_t15_t17_t18_t19_rbac_receipt_pdf_history_and_collections_summary` | Passed |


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
