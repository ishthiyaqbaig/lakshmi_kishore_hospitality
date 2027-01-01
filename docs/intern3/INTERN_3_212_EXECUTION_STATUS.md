# Intern 3 execution record

Working tree on feature/finance-hrms-integration at 4ff6ddf plus local edits. The 212 identifiers and source leads come from [the supplied checklist trace](INTERN_3_REBASED_212_AUDIT.md). Finance also uses the supplied Section 32 excerpt. The full original DOCX was not independently revalidated here. See [transaction review](FIN_BIL_PAY_INS_POLICY_TRACEABILITY.md) for the first four modules.

## Evidence standard

Core means a central scenario has implementation and supporting checks. Partial includes incomplete evidence and technical gaps. Blocked identifies the primary external dependency, even where local controls exist. Linked counts rows with a related passing pytest case by name in the listed runs. It overlaps the first three columns. Cases can cover multiple rows, and a passing case may exercise only a guard. File paths are investigation leads inherited from the checklist. They do not prove an entire workflow.

No requirement is signed off across every requested browser, role, database, failure and deployment criterion. Fully accepted 0, individually verified across all criteria 0, conclusively absent 0. Unconfirmed coverage remains in Partial. This is an evidence inventory, not an estimate of development effort.

| Module | Core | Partial | Blocked | Linked | Total |
|---|---:|---:|---:|---:|---:|
| FIN | 12 | 11 | 1 | 24 | 24 |
| BIL | 12 | 13 | 0 | 25 | 25 |
| PAY | 9 | 7 | 1 | 17 | 17 |
| HR | 6 | 9 | 0 | 15 | 15 |
| ATT | 7 | 6 | 1 | 14 | 14 |
| PRL | 8 | 6 | 0 | 14 | 14 |
| INS | 7 | 7 | 2 | 16 | 16 |
| GOV | 12 | 27 | 1 | 40 | 40 |
| RPT | 11 | 36 | 0 | 47 | 47 |
| All | 84 | 122 | 6 | 212 | 212 |

## Implementation and next work

- Finance now handles receipt reversal acknowledgements, latest payout evidence retry and statement input improvements. An acknowledgement cannot authorize GL compensation. Verify outstanding provider reconciliation, actual bank formats and permitted postings.
- Billing links reviewed deposits, patient and invoice balances, supports reversal, and extends emergency and inpatient source selection. Reconcile each clinical producer and cancellation against the final ledger.
- Payments adds split tender replay and rollback, counter reconciliation and reversal events. Verify closed counters and declined, late and duplicate provider callbacks with an approved provider.
- Insurance adds payer dispatch controls, shortfall disputes and independent closure. Certify payer transport, document storage and malware scanning. Do not convert a shortfall into patient debt automatically.
- HR separates leave entry from decisions. The service locks the record and denies the maker, editor and employee. The profile uses server decision flags. Verify assignment and rejection visibility for all authorized scopes.
- Attendance denies review of one's own correction and protects monthly CSV text. The integration test rejects direct approved entry and self-approval, then exercises independent approval and attendance. Biometric acceptance remains open.
- Payroll scopes periods, runs, records, payments, deductions, compensation and exports. A mixed register is denied. Review shared salary and statutory masters, historical transfers and all multi-hospital data before release.
- Government and Quality exercise claim and settlement controls, isolation, incident and CAPA scenarios. Utilization CSV protects text and prevents caching. External scheme transport remains unavailable. Verify retention, backup and restore separately with operations.
- Reporting now counts only approved and later payroll runs for the register and ties payment, employee, period and run to one hospital. Payment dates govern disbursement. Validate every metric against independent source totals and every output format, including restricted departments.

## Database and permission changes

Only isolated loopback PostgreSQL with synthetic records was used. No shared database changes or role assignments. The test databases were reused. No fresh production-scale upgrade or rollback rehearsal is claimed.

- backend/apps/hr/migrations/0002_leave_decision_permissions.py declares approve and reject on FR-HR leave_record without granting them. Existing update permission alone cannot decide leave. Authorized administrators must review scoped grants.
- backend/apps/payroll/migrations/0004_scope_payroll_period.py adds a nullable hospital FK and hospital-specific code and month uniqueness. Backfill uses employee and accounting batch evidence only when one hospital is identified. Review historical department moves before deployment. Unresolved periods require ownership reconciliation. Before rollback check for duplicate codes or months across hospitals. Restoring global uniqueness can fail.

FIN-022 = BLOCKED — PENDING FINANCE OWNER APPROVAL. No real tax, account mapping, delegated authority, payout, discount, payroll or statutory policy was approved. No live gateway, treasury, insurer, statutory or backup acceptance.


## Previous checks

The 7545c24 handoff included edits from a different checkout. Its status counts and alternate Finance numbering are not combined here. This branch follows FIN-014 bank reconciliation, FIN-020 tax, FIN-022 governance and FIN-024 period closing. FIN-022 remains BLOCKED — PENDING FINANCE OWNER APPROVAL.

Isolated PostgreSQL 18 on loopback, synthetic records only. Local JUnit evidence under ../nc-verify-ac71863, deduplicated by class and test name across successive runs, not a single full-suite run.

| Run | Passed | Coverage |
|---|---:|---|
| p0finance | 345 | Finance, Billing, Payments, Insurance |
| p0hr | 165 | Staff and related modules including browser checks |
| p0contract | 9 | Clinical contracts |
| p0check | 39 | Reversal, claims, schemes, browser checks |
| p0sys | 35 | Audit, reporting, Insurance |
| safetygrant4 | 15 | Selected clinical billing, isolation and access checks, 50 deselected |
| endbrowser | 20 | Reporting and eight Chrome checks |
| drillverify | 1 | Revised patient search and two-page ordering assertions |
| attfinal | 5 | Attendance including calendar bounds, monthly totals and overtime |

549 distinct passing cases including eight Chrome scenarios. Zero failed, errored or skipped in these selected results. No generalization to unselected cases or to the other checkout. Chrome checked employees, attendance, payroll, Insurance, Quality, schemes, management reports and Billing including collections and refunds. The separate four-user Finance log auditfinp0 covers AP reversal and reallocation, journal adjustments, vouchers, matching and period reopening. Smoke navigation does not prove every write or role. Backup tests used simulated database tooling. A live restore drill remains open.

Vitest vitdone passed 130 of 130 across 27 files. jsdom emitted navigation warnings. TypeScript and Vite production build passed with a bundle size warning. Django check and makemigrations --check --dry-run were clean. Ruff on changed tracked backend files plus clinical policy tests and git diff --check passed. No shared database or deployment verification.

### Earlier priorities

1. Exercise full inpatient package, discount, tax, credit and debit adjustments through cancellation and replay. Finish nursing invoice replay and supplier and provider acknowledgements. Preserve policy gates.
2. Check department transfer history, staff identity linking, early departure, roster and payroll boundaries. Calendar checks cover year filtering and monthly statuses. Overtime arithmetic is tested separately from payroll release.
3. Reconcile pharmacy sales against returns, expiry and movement against lots, and year-end opening balances against approved sources. A stock check alone cannot verify sales. Exercise all report filters and exports with scoped users.
4. Complete negative role and browser workflows per row. Obtain separate authorized policy validation and external integration acceptance. No production approval is inferred.


## P0 follow-up

The 212 links include source-side assertions, partial workflows and deliberate denials. They do not represent 212 independent successful end-to-end demonstrations. The earlier results overlap these runs.

- Package application validates the existing release, patient enrollment, catalogue, validity, components and pricing revision. No extra unlinked invoice line is generated. Finalization consumes the approved revision. Synthetic charges of 900.00 were priced at 800.00. The credit reduced outstanding to 780.00, the debit restored 800.00, and reversing the debit returned it to 780.00. Original invoice net stayed 800.00.
- Legacy approval can only acknowledge an already reviewed, matched balance event. It cannot change the invoice by itself. Use the balance register for review. Tax proposals require an explicit category, valid dates and hospital-scoped postable accounts when supplied. The charge calculator rejects withholding, missing approval evidence and overlapping rules.
- HR checks staff links and doctor ownership, locks profile rows and scopes reporting managers. Attendance reports include early departures across midnight without a deduction rule. Manual entry cannot claim a device event.
- The financial dashboard separates finalized INR pharmacy line sales, movement-linked amounts, unmatched counts and physical returns. It never infers the monetary credit from a stock return.
- Quality fixtures now use explicit reporting dates for activity and creation, relative days for overdue records and a local helper import to avoid collecting the canonical suite twice. All six distinct failures were rerun. Production Quality date filters were unchanged.

| Local JUnit result | Passed | Notes |
|---|---:|---|
| pkgregr | 149 | Reporting, Billing, Payments and focused Finance suites |
| stafffixed | 103 | HR, Attendance, Payroll, Insurance, schemes, Quality and synthetic backup retirement |
| taxfinal | 76 | Tax, governance, serializer and adjustment regression after proposal controls |
| edgefinal | 8 | Attendance source rejection, unsupported payment and legacy approval checks |
| chromefixed | 9 | Authenticated Chrome on loopback using the rebuilt UI |

262 distinct pytest cases across these overlapping runs, including nine browser cases. Zero failures, errors or skips in the selected results. Chrome checked package pricing and approved credit/debit rows plus two download links after API setup. It did not author the approvals or validate the downloaded PDF contents. The separate backend test performed the reversal. Vitest passed 130/130 in 27 files. Production build passed with a bundle-size warning. Django system and migration consistency checks, Ruff and git diff whitespace checks passed. No new migration was needed for this pass.

## Split package, correction and return regression

This pass used synthetic data in two isolated loopback PostgreSQL test databases. Results overlap earlier runs. The 212-row checklist remains a traceability inventory, with some rows linked only to denial or service-level tests.

| JUnit log | Passed | Scope |
|---|---:|---|
| splitreg | 170 | Selected suites across all nine modules |
| splitbrowser | 12 | Ten authenticated Chrome cases plus the two separately selected Payments cases |
| splitfinal | 5 | Split tampering, mixed tax, return duplicate, expanded Payroll and split browser checks |
| transferfinal | 26 | HR, Payroll, Attendance and all ten browser cases |
| claimfiles | 2 | Insurance and Government attachment replay |

Across these logs, 182 distinct pytest cases passed including ten Chrome cases. No failures, skips or errors in selected cases. The production frontend build passed with the existing bundle warning, 130 Vitest cases passed in 27 files, and focused lint, Django system checks and migration drift checks were clean. No new schema migrations in this pass.

- **Billing and Finance**. The two-invoice package test used approved synthetic shares of 700 and 800. It rejects an unknown invoice, an unbalanced total and a changed plan after the first use. Invoice retries consume each share once. Chrome displayed both shares from API-created records. The component test used an in-memory tax snapshot with persisted adjustment evidence. It rejected excessive credits and reversal of a debit that a later credit relied on. It did not submit a statutory filing.
- **Reporting and Payments**. The financial summary matched the returned stock movement to the original billed line, distinguished the physical return from a 100.00 approved credit, rejected duplicate credit and restored pending reconciliation on reversal. The test used the Inventory return service and synthetic balance events. The monetary credit was supplied separately from inventory cost. The concurrent collection and realtime tests passed.
- **HR, Attendance and Payroll**. Cross-hospital moves were rejected in both employee mutation paths with no added history. Chrome checked all ten Payroll reads and the payroll run, profile, statutory and finance batch tabs. These checks do not exercise every mutation.
- **Insurance and Government**. Replaying an existing document key with altered metadata now conflicts. The original digest remains compatible. External binaries remain unavailable without a verified patient-scoped contract. Quality regression tests also passed.

## Replacement, payer corrections and payroll history

On 4ff6ddf plus working changes, isolated loopback PostgreSQL with synthetic fixtures only. The selected regression run passed 173 tests. Eleven authenticated headless Chrome smoke cases passed across HR, Attendance, Payroll, Insurance, Quality, management reporting, Government schemes and four Billing cases. The frontend run passed 130 tests in 27 files. TypeScript, build, scoped ESLint, Ruff, Django checks and migration consistency passed. The build reported a chunk size warning.

- BIL-014 requires a matched processed Finance receipt for a cancellation credit. The synthetic service fixture checks denial before acknowledgement, single replacement consumption, replay and reversal protection. Chrome verified the rendered replacement. External delivery and replacement cancellation remain unverified.
- BIL-019 checks payer authorization, claim version, approved amount and hospital. Insurance and Government scheme tests exercise component corrections, both reversals, unchanged patient liability and corrected summaries. A validator refactor initially failed two tests with an undefined claim. Returning the validated claim fixed both. Five focused cases passed on rerun. This used synthetic evidence and service calls. Browser approval of payer notes remains unverified.
- Payroll captures the calculation department in the attendance snapshot. The register and record API keep that department after a simulated transfer. Older snapshots without department evidence display an empty department. Five payroll cases and the Payroll Chrome case passed on rerun.

Focused reruns overlap the suite. These results do not certify all 212 rows. Remaining work includes broader browser roles and denied writes, source-by-source report totals, historical evidence reconciliation and independent external acceptance. FIN-022 remains BLOCKED — PENDING FINANCE OWNER APPROVAL.

## Requirement matrix



| ID | Scope | State | Backend lead | UI lead | Related passing evidence | Follow-up |
|---|---|---|---|---|---|---|
| FIN-001 | Chart of accounts | Partial | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | test_finance_account_hierarchy_rejects_cross_hospital_parent_and_cycles | Verify chart of accounts against Master-data records |
| FIN-002 | General ledger | Core | `backend/apps/finance/views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | test_general_ledger_opening_running_and_trial_balance_reconcile | Verify general ledger against Journals records |
| FIN-003 | Accounts receivable | Partial | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceSubledgerPanel.tsx` | test_invoice_creator_cannot_approve_own_receivable | Verify accounts receivable against Billing records |
| FIN-004 | Accounts payable | Core | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceSubledgerPanel.tsx` | test_ap_payment_plan_reference_and_line_rounding | Verify accounts payable against Procurement records |
| FIN-005 | Supplier invoices | Partial | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceSubledgerPanel.tsx` | test_procurement_tax_and_acknowledged_gl | Live supplier evidence and scanning |
| FIN-006 | Department revenue and expenditure | Core | `backend/apps/finance/views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | test_department_revenue_expense_report_reconciles_attributed_and_unattributed | Verify department revenue and expenditure against Departments records |
| FIN-007 | Trial balance | Core | `backend/apps/finance/views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | test_general_ledger_opening_running_and_trial_balance_reconcile | Verify trial balance against Journals records |
| FIN-008 | Journals | Core | `backend/apps/inventory/contracts.py` | `frontend/src/features/payments/FinanceJournalPanel.tsx` | test_journal_posting_balances_audits_and_preserves_posted_entry | Verify journals against Journals records |
| FIN-009 | Receipt vouchers | Core | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceDraftVoucherWorkflow.tsx` | test_receipt_voucher_draft_is_idempotent_audited_and_listable | Verify receipt vouchers against Collections records |
| FIN-010 | Payment vouchers | Core | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceDraftVoucherWorkflow.tsx` | test_payment_voucher_draft_create_replay_audit_list_and_edit | Verify payment vouchers against Supplier records |
| FIN-011 | Contra vouchers | Core | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceDraftVoucherWorkflow.tsx` | test_contra_voucher_draft_is_idempotent_audited_filterable_and_editable | Verify contra vouchers against Bank records |
| FIN-012 | Expenses | Partial | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceExpenseDraftWorkspace.tsx` | test_enqueue_expense_evidence_scan_invokes_task | Verify expenses against Payout records |
| FIN-013 | Petty cash | Partial | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinancePettyCashFundWorkspace.tsx` | test_petty_cash_fund_register_is_scoped_permissioned_and_audited | Verify petty cash against Cashier records |
| FIN-014 | Bank reconciliation | Partial | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | test_bank_custom_columns_replay_and_correction | Verify bank reconciliation against Bank records |
| FIN-015 | Cost centres | Core | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | test_cost_centre_identity_cannot_change_after_journal_attribution | Verify cost centres against Departments records |
| FIN-016 | Profit and loss | Partial | `backend/apps/finance/views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | test_finance_dashboard_and_statements_are_derived_from_posted_lines | Verify profit and loss against Journals records |
| FIN-017 | Balance sheet | Partial | `backend/apps/finance/views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | test_finance_dashboard_and_statements_are_derived_from_posted_lines | Verify balance sheet against Journals records |
| FIN-018 | Cash flow | Partial | `backend/apps/patients/radiology_portal_views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | test_finance_dashboard_and_statements_are_derived_from_posted_lines | Verify cash flow against Bank records |
| FIN-019 | Adjustments | Core | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceAdjustmentWorkspace.tsx` | test_financial_adjustment_requires_distinct_preparer_approver_and_poster | Verify adjustments against IAM records |
| FIN-020 | Tax reporting | Partial | `backend/apps/finance/tax_register.py` | `frontend/src/features/payments/FinanceGovernance.tsx` | test_treatment[taxable] | Validate statutory treatment |
| FIN-021 | Source reconciliation | Partial | `backend/apps/finance/source_controls.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | test_component_reconciliation | Producer acknowledgements and failure replay |
| FIN-022 | Policy governance | BLOCKED — PENDING FINANCE OWNER APPROVAL | `backend/apps/finance/governance.py` | `frontend/src/features/payments/FinanceGovernance.tsx` | test_lifecycle | PENDING FINANCE OWNER APPROVAL |
| FIN-023 | Balanced posting | Core | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceJournalPanel.tsx` | test_database_posting_trigger_enforces_approval_balance_and_open_period | Verify balanced posting against Journals records |
| FIN-024 | Period close | Core | `backend/apps/finance/models.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | test_fiscal_year_rejects_overlap_and_closes_only_after_periods | Verify period close against Fiscal-calendar records |
| BIL-001 | Charge Intake & Itemization | Core | `backend/apps/billing/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_charge_key_strict_acceptance_and_rejections | Verify charge intake & itemization against Catalog records |
| BIL-002 | Consolidated Patient Invoices | Core | `backend/apps/billing/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_invoice_aggregates_patient_encounter_and_admission_charges[OTHER] | Verify consolidated patient invoices against Patient records |
| BIL-003 | Invoice Finalization & Immutable Totals | Core | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_concurrent_finalize_with_distinct_keys_permits_only_one | Verify invoice finalization & immutable totals against Billing records |
| BIL-004 | Draft Invoice Cancellation | Core | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_invoice_cancellation_lifecycle_charge_release_and_rejections | Verify draft invoice cancellation against Billing records |
| BIL-005 | Invoice PDF & Download | Core | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_invoice_pdf_generation_authorization_and_stored_values | Verify invoice pdf & download against PDF records |
| BIL-006 | OPD Billing | Partial | `backend/apps/billing/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_schema_validation_allows_opd_null_and_rejects_invalid_variants | Verify opd billing against OPD records |
| BIL-007 | IPD Billing | Partial | `backend/apps/billing/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_invoice_aggregates_patient_encounter_and_admission_charges[IPD] | Verify ipd billing against IPD records |
| BIL-008 | Laboratory Billing | Partial | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_end_to_end_opd_and_ipd_lab_api_lifecycle_emr_billing_and_tat | Verify laboratory billing against Lab records |
| BIL-009 | Radiology Billing | Partial | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_released_study_reaches_emr_and_billing_once | Verify radiology billing against RIS records |
| BIL-010 | Pharmacy Billing | Partial | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_pharmacy_partial_dispense_emits_persisted_tariff_backed_billing_event_once | Verify pharmacy billing against Pharmacy records |
| BIL-011 | Procedure & Surgery (OT) Billing | Partial | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_ot_intraop_consumables_billing_emr_recovery_and_deferred_icu | Verify procedure & surgery (ot) billing against OT records |
| BIL-012 | Room & Bed Billing | Core | `backend/apps/billing/clinical.py` | `frontend/src/features/billing/BillingOperations.tsx` | test_daily_bed_charges_idempotency_and_billing_consumer_integration | Verify room & bed billing against Bed records |
| BIL-013 | Nursing & Service Billing | Partial | `backend/apps/billing/clinical.py` | `frontend/src/features/billing/BillingOperations.tsx` | test_nursing_binding_requires_documented_effective_window | Date and approval validation tested. Full nursing import and invoice replay remain open. |
| BIL-014 | Package Billing | Core | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_split_package_consumes_only_approved_invoice_slices | Split and replacement pricing, Finance receipt and replay checks passed. Verify cancellation of a replacement. |
| BIL-015 | Emergency Billing | Partial | `backend/apps/billing/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_er_temp_identity_billing_exception_stat_orders_and_reconciliation_merge | Verify emergency billing against Emergency records |
| BIL-016 | Advance Payment Adjustment | Core | `backend/apps/payments/advances.py` | `frontend/src/features/billing/BillingOperations.tsx` | test_released_deposit_approval_and_reversal | Legacy deposit linkage and replay |
| BIL-017 | Discounts & Concessions | Partial | `backend/apps/billing/policy.py` | `frontend/src/features/billing/BillingOperations.tsx` | test_draft_invoice_assembly_filters_and_already_invoiced_guard | Verify discounts & concessions against IAM records |
| BIL-018 | Tax Calculations | Core | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingOperations.tsx` | test_multi_component_credit_and_debit_reversal_limits | Mixed component limits and dependent reversal checked. Verify payer and statutory acceptance. |
| BIL-019 | Credit & Debit Adjustments | Core | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingOperations.tsx` | test_package_replay_and_adjustments | Two synthetic Billing users, separate review, missing allocations, debit reversal, duplicate prevention and legacy denial passed. Payer corrections and reversals checked in both claim modules. Verify browser role workflow. |
| BIL-020 | Outstanding Balances & Payer Selection | Partial | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_invoice_list_outstanding_only_filters_to_payable_positive_balances | Verify outstanding balances & payer selection against Insurance records |
| BIL-021 | Required Invoice Fields & Traceability | Partial | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_invoice_item_preserves_charge_event_traceability | Verify required invoice fields & traceability against Patient records |
| BIL-022 | Gross, Net & Outstanding Calculations | Partial | `backend/apps/billing/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_invoice_item_list_and_create_authorization_and_totals | Verify gross, net & outstanding calculations against Tariff records |
| BIL-023 | Duplicate Billing Prevention & Idempotency | Core | `backend/apps/integration/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_draft_invoice_assembly_filters_and_already_invoiced_guard | Verify duplicate billing prevention & idempotency against Producers records |
| BIL-024 | Billing-to-Finance GL Integration | Partial | `backend/apps/finance/source_controls.py` | `frontend/src/features/billing/BillingOperations.tsx` | test_reverse_collection_reconciles_counter_and_prevents_replay | Verify billing-to-finance gl integration against Finance records |
| BIL-025 | Charge Idempotency & Reconciliation Replay | Core | `backend/apps/billing/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_reconciliation_queue_and_api_replay_workflow | Verify charge idempotency & reconciliation replay against Producers records |
| PAY-001 | Payment Collection | Core | `backend/apps/payments/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_pay_t01_to_t04_t14_t16_full_partial_multi_and_immutability | Verify payment collection against Billing records |
| PAY-002 | Cash Payment Mode | Partial | `backend/apps/payments/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_pay_t01_to_t04_t14_t16_full_partial_multi_and_immutability | Verify cash payment mode against Counter records |
| PAY-003 | UPI & Card Payment Modes | Partial | `backend/apps/payments/models.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_pay_t01_to_t04_t14_t16_full_partial_multi_and_immutability | Verify upi & card payment modes against PSP records |
| PAY-004 | Bank Transfer & Cheque Modes | Core | `backend/apps/payments/models.py` | `frontend/src/features/payments/paymentUtils.ts` | test_documented_bank_transfer_and_cheque_payments_require_references_and_reconcile | Verify bank transfer & cheque modes against Bank records |
| PAY-005 | Insurance Settlement Payments | Partial | `backend/apps/payments/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_concurrent_full_settlement_and_patient_collection | Verify insurance settlement payments against Insurance records |
| PAY-006 | Partial & Full Payments | Core | `backend/apps/payments/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_pay_t01_to_t04_t14_t16_full_partial_multi_and_immutability | Verify partial & full payments against Billing records |
| PAY-007 | Multiple Split Payment Methods | Core | `backend/apps/payments/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_split_atomic_replay_and_failed_second_tender | Verify multiple split payment methods against Counter records |
| PAY-008 | Advance Receipts & Deposit Wallet | Core | `backend/apps/payments/views.py` | `frontend/src/features/billing/BillingOperations.tsx` | test_released_deposit_approval_and_reversal | Legacy deposit application versus reviewed advance path |
| PAY-009 | Payment References & Receipt PDF | Partial | `backend/apps/payments/views.py` | `frontend/src/features/payments/PaymentShared.tsx` | test_pay_t15_t17_t18_t19_rbac_receipt_pdf_history_and_collections_summary | Verify payment references & receipt pdf against PDF records |
| PAY-010 | Invoice Allocation & Balance Updates | Core | `backend/apps/payments/services.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_pay_rejects_collection_when_invoice_balance_drifts_from_payment_history[0.00] | Verify invoice allocation & balance updates against Billing records |
| PAY-011 | Refund Request & Maker-Checker Approval | Core | `backend/apps/payments/views.py` | `frontend/src/features/payments/PaymentShared.tsx` | test_ref_t01_to_t05_t07_t08_t12_to_t16_t18_to_t24_refund_lifecycle_and_reconciliation | Verify refund request & maker-checker approval against IAM records |
| PAY-012 | Refund Completion & Acknowledgement PDF | Partial | `backend/apps/payments/views.py` | `frontend/src/features/payments/PaymentShared.tsx` | test_ref_t01_to_t05_t07_t08_t12_to_t16_t18_to_t24_refund_lifecycle_and_reconciliation | Verify refund completion & acknowledgement pdf against Bank records |
| PAY-013 | Payment Reversals | Core | `backend/apps/payments/views.py` | `frontend/src/features/billing/BillingWorkspace.tsx` | test_reverse_collection_reconciles_counter_and_prevents_replay | GL compensation and counter close race |
| PAY-014 | Cash Counter & Daily Collections Summary | Partial | `backend/apps/payments/views.py` | `frontend/src/features/payments/PaymentShared.tsx` | test_reverse_collection_reconciles_counter_and_prevents_replay | Verify cash counter & daily collections summary against Counter records |
| PAY-015 | Multi-Hospital Isolation on Payment Lists | Core | `backend/apps/payments/views.py` | `frontend/src/features/payments/PaymentShared.tsx` | test_payment_and_refund_lists_are_scoped_to_active_hospital | Verify multi-hospital isolation on payment lists against IAM records |
| PAY-016 | Online Payment Gateway Integration | Blocked | `backend/apps/payments/serializers.py` | Trace pending | test_pay_t01_to_t04_t14_t16_full_partial_multi_and_immutability | Unsupported gateway payment rejected without collection. Provider contract and certification still required. |
| PAY-017 | Payment-to-Finance GL Integration | Partial | `backend/apps/finance/reconcile_accounts.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | test_reverse_collection_reconciles_counter_and_prevents_replay | Verify payment-to-finance gl integration against Finance records |
| HR-001 | Employee Master Records | Core | `backend/apps/hr/models.py` | `frontend/src/features/hr/HrWorkspace.tsx` | test_hr_employee_lifecycle_search_confidential_and_audit | Verify scoped UI, denied access and history for Employee Master Records |
| HR-002 | Employee Onboarding & Checklist | Partial | `backend/apps/hr/models.py` | `frontend/src/features/hr/RecruitmentOnboardingPanel.tsx` | test_hr_credentials_expiry_recruitment_leave_training_performance_contacts | Verify scoped UI, denied access and history for Employee Onboarding & Checklist |
| HR-003 | Employee Documents & Versioning | Core | `backend/apps/hr/models.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` | test_hr_documents_validation_versioning_and_confidential_access | Verify scoped UI, denied access and history for Employee Documents & Versioning |
| HR-004 | Department & Designation Master | Partial | `backend/apps/hr/models.py` | `frontend/src/features/hr/HrWorkspace.tsx` | test_hr_designation_and_iam_profile_scope | Department filters verified. Check update and retirement history. |
| HR-005 | Employment Types & Lifecycle Events | Partial | `backend/apps/hr/models.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` | test_hr_employee_lifecycle_search_confidential_and_audit | Verify scoped UI, denied access and history for Employment Types & Lifecycle Events |
| HR-006 | Employee Transfers & Separation | Core | `backend/apps/hr/services.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` | test_hr_employee_lifecycle_search_confidential_and_audit | Verify scoped UI, denied access and history for Employee Transfers & Separation |
| HR-007 | Leave Records & Approval Workflow | Core | `backend/apps/hr/models.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` | test_attendance_respects_hr_leave_and_reports_approved_records | Verify scoped UI, denied access and history for Leave Records & Approval Workflow |
| HR-008 | Qualifications & Professional Credentials | Partial | `backend/apps/hr/models.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` | test_hr_credentials_expiry_recruitment_leave_training_performance_contacts | Verify scoped UI, denied access and history for Qualifications & Professional Credentials |
| HR-009 | Training & Performance Reviews | Partial | `backend/apps/hr/models.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` | test_hr_credentials_expiry_recruitment_leave_training_performance_contacts | Verify scoped UI, denied access and history for Training & Performance Reviews |
| HR-010 | Emergency Contacts | Partial | `backend/apps/hr/models.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` | test_hr_credentials_expiry_recruitment_leave_training_performance_contacts | Verify scoped UI, denied access and history for Emergency Contacts |
| HR-011 | Recruitment & Hiring Workflow | Partial | `backend/apps/hr/models.py` | `frontend/src/features/hr/RecruitmentOnboardingPanel.tsx` | test_hr_credentials_expiry_recruitment_leave_training_performance_contacts | Verify scoped UI, denied access and history for Recruitment & Hiring Workflow |
| HR-012 | Role-Based & Confidential Field Access | Core | `backend/apps/hr/views.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` | test_hr_employee_lifecycle_search_confidential_and_audit | Verify scoped UI, denied access and history for Role-Based & Confidential Field Access |
| HR-013 | IAM User & Doctor Profile Linking | Core | `backend/apps/hr/services.py` | `frontend/src/features/hr/EmployeeProfilePanel.tsx` | test_hr_designation_and_iam_profile_scope | Link, unlink, wrong user rollback and foreign hospital denial passed. Check cross-site transfer history. |
| HR-014 | HR-to-ATT / PRL Integration | Partial | `backend/apps/hr/models.py` | `frontend/src/features/hr/HrWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for HR-to-ATT / PRL Integration |
| HR-015 | HR Reporting & Overview | Partial | `backend/apps/hr/views.py` | `frontend/src/features/hr/HrWorkspace.tsx` | test_hr_credentials_expiry_recruitment_leave_training_performance_contacts | Verify scoped UI, denied access and history for HR Reporting & Overview |
| ATT-001 | Attendance Capture & History | Partial | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` | test_att_geofence_checkin_checkout_duplicate_and_corrections | Verify scoped UI, denied access and history for Attendance Capture & History |
| ATT-002 | Check-In & Check-Out Workflow | Core | `backend/apps/attendance/views.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` | test_att_geofence_checkin_checkout_duplicate_and_corrections | Verify scoped UI, denied access and history for Check-In & Check-Out Workflow |
| ATT-003 | Geofenced Self Check-In | Core | `backend/apps/attendance/services.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` | test_att_geofence_checkin_checkout_duplicate_and_corrections | Verify scoped UI, denied access and history for Geofenced Self Check-In |
| ATT-004 | Shift Definitions | Core | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` | test_att_shift_lifecycle_conflict_and_permissions | Verify scoped UI, denied access and history for Shift Definitions |
| ATT-005 | Effective-Date Shift & Roster Assignments | Partial | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` | test_att_shift_lifecycle_conflict_and_permissions | Verify scoped UI, denied access and history for Effective-Date Shift & Roster Assignments |
| ATT-006 | Holiday Calendar | Partial | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` | test_att_calendar_and_monthly_totals | Verify scoped UI, denied access and history for Holiday Calendar |
| ATT-007 | Attendance Corrections & Maker-Checker | Core | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` | test_att_geofence_checkin_checkout_duplicate_and_corrections | Verify scoped UI, denied access and history for Attendance Corrections & Maker-Checker |
| ATT-008 | Late Arrival & Early Departure Tracking | Core | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` | test_early_departures_compare_overnight_end_and_skip_open_shift | Overnight end boundary, open shift and export column verified. No payroll penalty inferred. |
| ATT-009 | Absence & Week-Off Tracking | Partial | `backend/apps/attendance/models.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` | test_att_calendar_and_monthly_totals | Verify scoped UI, denied access and history for Absence & Week-Off Tracking |
| ATT-010 | Overtime Calculation | Partial | `backend/apps/attendance/services.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` | test_att_calendar_and_monthly_totals | Verify scoped UI, denied access and history for Overtime Calculation |
| ATT-011 | HR Leave Integration | Core | `backend/apps/attendance/services.py` | `frontend/src/features/inventory/InventoryReportsWorkspace.tsx` | test_attendance_respects_hr_leave_and_reports_approved_records | Verify scoped UI, denied access and history for HR Leave Integration |
| ATT-012 | Biometric Device Integration | Blocked | `backend/apps/attendance/services.py` | Trace pending | test_att_calendar_and_monthly_totals | Manual source spoofing denied. Device protocol and authorized hardware still required. |
| ATT-013 | Employee & Department Monthly Reports | Core | `backend/apps/attendance/views.py` | `frontend/src/features/attendance/AttendanceWorkspace.tsx` | test_attendance_hospital_scope_filters_lists_reports_and_object_actions | Verify scoped UI, denied access and history for Employee & Department Monthly Reports |
| ATT-014 | Attendance-to-Payroll Integration | Partial | `backend/apps/payroll/services.py` | `frontend/src/features/hr/HrWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for Attendance-to-Payroll Integration |
| PRL-001 | Salary Components | Partial | `backend/apps/payroll/models.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for Salary Components |
| PRL-002 | Salary Structures & Mapping | Partial | `backend/apps/payroll/models.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for Salary Structures & Mapping |
| PRL-003 | Employee Payroll Profiles & Compensation | Partial | `backend/apps/payroll/views.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for Employee Payroll Profiles & Compensation |
| PRL-004 | Payroll Period & Run Calculation | Core | `backend/apps/payroll/models.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for Payroll Period & Run Calculation |
| PRL-005 | Earnings & Proration | Core | `backend/apps/payroll/services.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for Earnings & Proration |
| PRL-006 | Attendance & Leave Snapshot Integration | Core | `backend/apps/payroll/services.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for Attendance & Leave Snapshot Integration |
| PRL-007 | Overtime & Night Shift Allowance | Partial | `backend/apps/payroll/services.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for Overtime & Night Shift Allowance |
| PRL-008 | Statutory Deductions (PF/ESI/PT/TDS) | Partial | `backend/apps/payroll/models.py` | `frontend/src/features/notifications/CommunicationOverview.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for Statutory Deductions (PF/ESI/PT/TDS) |
| PRL-009 | Payroll Maker-Checker Approval & Rejection | Core | `backend/apps/payroll/views.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for Payroll Maker-Checker Approval & Rejection |
| PRL-010 | Payslip PDF Generation & Self-Service | Core | `backend/apps/payroll/views.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for Payslip PDF Generation & Self-Service |
| PRL-011 | Salary Disbursement & Payment Records | Core | `backend/apps/payroll/models.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for Salary Disbursement & Payment Records |
| PRL-012 | Payroll Adjustments, Loans & Advances | Partial | `backend/apps/payroll/models.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Verify scoped UI, denied access and history for Payroll Adjustments, Loans & Advances |
| PRL-013 | Payroll Register CSV & Reconciliation | Core | `backend/apps/payroll/views.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` | test_payroll_records_payslip_payments_and_register_are_hospital_scoped | Verify scoped UI, denied access and history for Payroll Register CSV & Reconciliation |
| PRL-014 | Payroll-to-Finance Accounting Batch | Core | `backend/apps/payroll/views.py` | `frontend/src/features/payroll/PayrollWorkspace.tsx` | test_payroll_batch_uses_hospital_configured_mapping_and_replay_is_single_post | Verify scoped UI, denied access and history for Payroll-to-Finance Accounting Batch |
| INS-001 | Insurance Provider (Insurer) Master | Partial | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceSetupWorkspace.tsx` | test_ins_masters_policy_eligibility_and_preauth_ipd_sync | Verify insurance provider (insurer) master against Insurer records |
| INS-002 | TPA Master Management | Partial | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceSetupWorkspace.tsx` | test_ins_masters_policy_eligibility_and_preauth_ipd_sync | Verify tpa master management against TPA records |
| INS-003 | Patient Insurance Details | Partial | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_masters_policy_eligibility_and_preauth_ipd_sync | Verify patient insurance details against Patient records |
| INS-004 | Policy & Coverage Validation | Core | `backend/apps/iam/governance_views.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_rbac_patient_isolation_expired_policy_and_patient_mismatch | Verify policy & coverage validation against Insurer records |
| INS-005 | Eligibility Verification | Partial | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_masters_policy_eligibility_and_preauth_ipd_sync | Verify eligibility verification against Payer records |
| INS-006 | Preauthorization | Core | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_masters_policy_eligibility_and_preauth_ipd_sync | Verify preauthorization against Payer records |
| INS-007 | Claim Preparation & Creation | Core | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_claim_lifecycle_documents_copay_settlement_reconciliation_and_receivables | Earlier treatment-date coverage and amendments |
| INS-008 | Claim Submission & Status Tracking | Partial | `backend/apps/insurance/views.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_claim_lifecycle_documents_copay_settlement_reconciliation_and_receivables | Verify claim submission & status tracking against Payer records |
| INS-009 | Query, Rejection & Resubmission | Partial | `backend/apps/insurance/views.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_claim_lifecycle_documents_copay_settlement_reconciliation_and_receivables | Verify query, rejection & resubmission against Payer records |
| INS-010 | Settlement Processing | Core | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_atomic_settlement_rollback_and_same_key_retry | Verify settlement processing against Bank records |
| INS-011 | Short-Payment & Deduction Handling | Core | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_atomic_settlement_rollback_and_same_key_retry | Opened and independently closed with replay and conflict checks. Verify payer settlement evidence. |
| INS-012 | Patient / Insurer Liability Allocation | Core | `backend/apps/insurance/models.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_claim_lifecycle_documents_copay_settlement_reconciliation_and_receivables | Verify patient / insurer liability allocation against Billing records |
| INS-013 | Insurance Reconciliation & Receivables | Core | `backend/apps/insurance/views.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_claim_lifecycle_documents_copay_settlement_reconciliation_and_receivables | Verify insurance reconciliation & receivables against Finance records |
| INS-014 | Insurance Reporting | Partial | `backend/apps/insurance/views.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_claim_lifecycle_documents_copay_settlement_reconciliation_and_receivables | Verify insurance reporting against Payer records |
| INS-015 | External Payer / TPA Gateway | Blocked | `backend/apps/insurance/adapters.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_masters_policy_eligibility_and_preauth_ipd_sync | Payer certification and approved transport |
| INS-016 | External Document Binary Storage | Blocked | `backend/apps/insurance/views.py` | `frontend/src/features/insurance/InsuranceWorkspace.tsx` | test_ins_claim_lifecycle_documents_copay_settlement_reconciliation_and_receivables | Approved binary store and scanner |
| GOV-001 | Quality category & severity configuration | Partial | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityConfiguration.tsx` | test_qlt_incidents_med_safety_severity_investigation_capa_and_closure | Verify scoped UI, denied access and history for Quality category & severity configuration |
| GOV-002 | Quality incident & grievance registration | Partial | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityIncidents.tsx` | test_qlt_incidents_med_safety_severity_investigation_capa_and_closure | Verify scoped UI, denied access and history for Quality incident & grievance registration |
| GOV-003 | **Quality status history and audit trail** | Partial | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityRecordActions.tsx` | test_qlt_confidential_incident_isolation_rbac_and_merged_patient | Verify scoped UI, denied access and history for Quality status history and audit trail |
| GOV-004 | **Quality indicator analytics API and dashboard** | Core | `backend/apps/quality/views.py` | `frontend/src/features/quality/QualityOverview.tsx` | test_indicator_api_authorized_actor_returns_complete_scope | Verify scoped UI, denied access and history for Quality indicator analytics API and dashboard |
| GOV-015 | Medication & patient-safety incident documentation | Core | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityIncidents.tsx` | test_qlt_incidents_med_safety_severity_investigation_capa_and_closure | Verify scoped UI, denied access and history for Medication & patient-safety incident documentation |
| GOV-016 | Incident assignment & investigation | Core | `backend/apps/quality/views.py` | `frontend/src/features/quality/QualityRecordActions.tsx` | test_qlt_incidents_med_safety_severity_investigation_capa_and_closure | Verify scoped UI, denied access and history for Incident assignment & investigation |
| GOV-017 | Grievance assignment, resolution & closure | Core | `backend/apps/quality/views.py` | `frontend/src/features/quality/QualityGrievances.tsx` | test_qlt_grievance_portal_feedback_assignment_resolution_and_closure | Verify scoped UI, denied access and history for Grievance assignment, resolution & closure |
| GOV-018 | Patient feedback registration & escalation | Partial | `backend/apps/quality/operations.py` | `frontend/src/features/quality/QualityFeedback.tsx` | test_qlt_grievance_portal_feedback_assignment_resolution_and_closure | Verify scoped UI, denied access and history for Patient feedback registration & escalation |
| GOV-019 | Infection-control event tracking | Core | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityInfections.tsx` | test_qlt_infection_control_checklists_and_indicator_reports | Verify scoped UI, denied access and history for Infection-control event tracking |
| GOV-020 | CAPA management & independent verification | Core | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityActions.tsx` | test_qlt_incidents_med_safety_severity_investigation_capa_and_closure | Verify scoped UI, denied access and history for CAPA management & independent verification |
| GOV-021 | Quality audit checklist templates & runs | Core | `backend/apps/quality/models.py` | `frontend/src/features/quality/QualityAudits.tsx` | test_qlt_infection_control_checklists_and_indicator_reports | Verify scoped UI, denied access and history for Quality audit checklist templates & runs |
| GOV-022 | **Security/compliance evidence reporting and approved retention/disposal workflow** | Partial | `backend/apps/audit/models.py` | `frontend/src/features/administration/ComplianceEvidencePanel.tsx` | test_retirement_requires_opt_in_mfa_and_preserves_verified_copy | Backup retirement guards and synthetic file disposal only. Verify wider evidence retention lifecycle. |
| GOV-023 | **External government scheme eligibility/authorization interface, subject to hospital empanelment and approved scheme interface** | Blocked | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` | test_gov_scheme_reuse_package_limits_beneficiary_verification_and_ipd_sync | Unconfigured external verification denied. Await authorized scheme interface. |
| GOV-024 | **Incident and grievance traceability through investigation, CAPA and authorized closure** | Partial | `backend/apps/quality/workflows.py` | `frontend/src/features/quality/QualityRecords.tsx` | test_qlt_incidents_med_safety_severity_investigation_capa_and_closure | Verify scoped UI, denied access and history for Incident and grievance traceability through investigation, CAPA and authorized closure |
| GOV-025 | **Scheme financial transaction and settlement tracking** | Core | `backend/apps/government_schemes/views.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` | test_gov_settlement_finance_mapping_missing_config_and_replay_are_safe | Verify scoped UI, denied access and history for Scheme financial transaction and settlement tracking |
| GOV-005 | **Scheme master configuration** | Partial | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` | test_gov_scheme_lifecycle_package_beneficiary_auth_resubmit_and_utilization_export | Verify scoped UI, denied access and history for Scheme master configuration |
| GOV-006 | **Beneficiary identification and enrollment** | Partial | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` | test_gov_scheme_lifecycle_package_beneficiary_auth_resubmit_and_utilization_export | Verify scoped UI, denied access and history for Beneficiary identification and enrollment |
| GOV-007 | **Eligibility documentation** | Partial | `backend/apps/government_schemes/views.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` | test_gov_scheme_lifecycle_package_beneficiary_auth_resubmit_and_utilization_export | Verify scoped UI, denied access and history for Eligibility documentation |
| GOV-008 | Package and treatment configuration | Partial | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` | test_gov_scheme_lifecycle_package_beneficiary_auth_resubmit_and_utilization_export | Verify scoped UI, denied access and history for Package and treatment configuration |
| GOV-009 | **Authorization tracking** | Core | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` | test_gov_scheme_lifecycle_package_beneficiary_auth_resubmit_and_utilization_export | Verify scoped UI, denied access and history for Authorization tracking |
| GOV-010 | **Scheme claim documentation** | Partial | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` | test_gov_claim_lifecycle_documents_contribution_settlement_reconcile_and_utilization | Verify scoped UI, denied access and history for Scheme claim documentation |
| GOV-011 | **Scheme claim status tracking** | Core | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` | test_gov_claim_lifecycle_documents_contribution_settlement_reconcile_and_utilization | Verify scoped UI, denied access and history for Scheme claim status tracking |
| GOV-012 | **Scheme settlement tracking** | Core | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` | test_gov_claim_lifecycle_documents_contribution_settlement_reconcile_and_utilization | Verify scoped UI, denied access and history for Scheme settlement tracking |
| GOV-013 | **Patient contribution recording** | Partial | `backend/apps/government_schemes/models.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` | test_gov_claim_lifecycle_documents_contribution_settlement_reconcile_and_utilization | Verify scoped UI, denied access and history for Patient contribution recording |
| GOV-014 | Scheme utilization reporting | Core | `backend/apps/government_schemes/views.py` | `frontend/src/features/modules/OperationalModuleWorkspace.tsx` | test_gov_scheme_lifecycle_package_beneficiary_auth_resubmit_and_utilization_export | Verify scoped UI, denied access and history for Scheme utilization reporting |
| GOV-026 | **System configuration** | Partial | `backend/apps/administration/models.py` | `frontend/src/features/administration/SystemOperationsPanel.tsx` | test_configuration_history_rollback_is_a_new_audited_version | Verify scoped UI, denied access and history for System configuration |
| GOV-027 | **User activity monitoring** | Partial | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` | test_audit_presets_are_scoped_and_export_matches | Verify scoped UI, denied access and history for User activity monitoring |
| GOV-028 | **Login history** | Partial | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` | test_audit_presets_are_scoped_and_export_matches | Verify scoped UI, denied access and history for Login history |
| GOV-029 | Clinical record access audit | Partial | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` | test_operational_presets_include_domain_producers | Verify scoped UI, denied access and history for Clinical record access audit |
| GOV-030 | Financial transaction audit | Partial | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` | test_operational_presets_include_domain_producers | Verify scoped UI, denied access and history for Financial transaction audit |
| GOV-031 | Permission and role change audit | Partial | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` | test_operational_presets_include_domain_producers | Verify scoped UI, denied access and history for Permission and role change audit |
| GOV-032 | Data export audit | Partial | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` | test_operational_presets_include_domain_producers | Verify scoped UI, denied access and history for Data export audit |
| GOV-033 | System error logging | Partial | `backend/apps/audit/operational_errors.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` | test_operational_failure_is_scoped_and_does_not_store_exception_message | Verify scoped UI, denied access and history for System error logging |
| GOV-034 | Automated database backups | Partial | `backend/apps/audit/backup_views.py` | `frontend/src/features/administration/SystemBackupPanel.tsx` | test_configurable_schedule_records_retention_without_deletion_policy | Verify scoped UI, denied access and history for Automated database backups |
| GOV-035 | File storage backups | Partial | `backend/apps/audit/backup_serializers.py` | `frontend/src/features/administration/SystemBackupPanel.tsx` | test_synthetic_postgres_and_document_backup_encrypts_and_verifies | Verify scoped UI, denied access and history for File storage backups |
| GOV-036 | Backup verification | Partial | `backend/apps/audit/backup_views.py` | `frontend/src/features/administration/SystemBackupPanel.tsx` | test_changed_encrypted_artifact_fails_checksum_and_hmac_before_restore | Verify scoped UI, denied access and history for Backup verification |
| GOV-037 | Controlled restoration | Partial | `backend/apps/audit/backup_views.py` | `frontend/src/features/administration/SystemBackupPanel.tsx` | test_restore_requires_separate_approval_and_records_evidence | Verify scoped UI, denied access and history for Controlled restoration |
| GOV-038 | **System health monitoring** | Partial | `backend/apps/audit/health.py` | `frontend/src/features/administration/SystemOperationsPanel.tsx` | test_health_distinguishes_success_from_verified_backup | Verify scoped UI, denied access and history for System health monitoring |
| GOV-039 | **Authorized configuration history** | Partial | `backend/apps/audit/health.py` | `frontend/src/features/administration/SystemOperationsPanel.tsx` | test_configuration_history_rollback_is_a_new_audited_version | Verify scoped UI, denied access and history for Authorized configuration history |
| GOV-040 | **Audit record retrieval by authorized users** | Partial | `backend/apps/audit/views.py` | `frontend/src/features/administration/SystemAuditPanel.tsx` | test_authorized_admin_and_auditor_list_and_redact_sensitive_fields | Verify scoped UI, denied access and history for Audit record retrieval by authorized users |
| RPT-001 | Dashboard patient total aggregation | Core | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | Census and two IST days including a zero day checked. Check production volume and latency. |
| RPT-002 | Daily patient visits | Core | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | Census and two IST days including a zero day checked. Check production volume and latency. |
| RPT-003 | OPD visit volume | Core | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | Two OPD encounters checked. |
| RPT-004 | IPD volume | Core | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | One admission and one discharge checked. |
| RPT-005 | Appointment status | Core | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | Two appointments and specific doctor and status filters checked. |
| RPT-006 | Bed occupancy | Core | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | One occupied bed among three operational beds checked. |
| RPT-007 | Emergency volume dashboard metric | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | One emergency visit checked. |
| RPT-008 | Laboratory volume dashboard metric | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | One laboratory order and one release checked. |
| RPT-009 | Pharmacy sales dashboard metric | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_financial_reconciliation_and_double_counting_prevention | Matched movement, return, active credit, reversal and unmatched billing checked. Verify dashboard and export parity. |
| RPT-010 | Daily collection dashboard metric | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_financial_reconciliation_and_double_counting_prevention | Gross collections 200 and net 150 agreed with Payments. |
| RPT-011 | Revenue dashboard metric | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_financial_reconciliation_and_double_counting_prevention | Three final invoices total 2100. Pending charges of 250 excluded. |
| RPT-012 | Expense dashboard metric | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_expense_lifecycle_and_finance_ledger_reporting | Separate GL and draft values checked. Complete coverage depends on source mappings. |
| RPT-013 | Outstanding receivables dashboard metric | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_financial_reconciliation_and_double_counting_prevention | Insurer 800 and unclaimed patient balance 600 reconcile to 1400. |
| RPT-014 | Insurance-claim dashboard metric | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_financial_reconciliation_and_double_counting_prevention | Claim receivables checked. Compare all dashboard statuses with the claim register. |
| RPT-015 | Employee attendance dashboard metric | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Attendance history checked upstream. Reconcile reporting totals with shifts and corrections. |
| RPT-016 | Inventory alert dashboard metric | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_stock_report_reconciles_posted_grn_without_pharmacy | Stock receipt tested. Verify alert thresholds with low-stock and expiry fixtures. |
| RPT-017 | Equipment-maintenance alert dashboard metric | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_scoped_maintenance_room_and_medication_sources | Validate maintenance alerts against open and overdue work orders. |
| RPT-018 | Patient feedback dashboard metric | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | Reconcile grievance and feedback counts with Quality including restricted cases. |
| RPT-019 | Reception report family | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | Registrations and appointments sampled. Verify reception queue and cancellation totals. |
| RPT-020 | OPD report family | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | Two encounters and one referral verified. |
| RPT-021 | IPD report family | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | Admissions and length of stay checked. Verify ward transfers and readmissions. |
| RPT-022 | Nursing observations and medication administration reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_scoped_maintenance_room_and_medication_sources | Trace nursing observations and medication administration by shift. |
| RPT-023 | Emergency encounter and disposition reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | Encounter and medico-legal counts sampled. Verify disposition breakdown. |
| RPT-024 | OT schedule and utilization reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_ot_intraop_consumables_billing_emr_recovery_and_deferred_icu | Producer evidence only. Reconcile the report output with the underlying source. |
| RPT-025 | Laboratory pending and turnaround reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | Released lab report and 30 minute turnaround checked. Add pending backlog. |
| RPT-026 | Radiology status reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_end_to_end_radiology_api_lifecycle_attachments_scheduling_billing_and_emr | Producer evidence only. Reconcile the report output with the underlying source. |
| RPT-027 | Pharmacy expiry and movement reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_stock_report_reconciles_posted_grn_without_pharmacy | Stock and dispensing counters checked. Verify movement, expiry and returns by lot. |
| RPT-028 | Billing discount and refund reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_financial_reconciliation_and_double_counting_prevention | Completed refund 50 and pending refund 30 distinguished. Verify discount attribution. |
| RPT-029 | Finance ledger, trial-balance, profit/loss, receivables and payables reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx` | test_rpt_expense_lifecycle_and_finance_ledger_reporting | Posted opening, movement, closing and export totals checked. Validate imported openings and year-end carry-forward independently. |
| RPT-030 | Insurance settlement reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_financial_reconciliation_and_double_counting_prevention | Insurance settlement 3800 checked upstream. Compare the management breakdown with settlement and TDS rows. |
| RPT-031 | HR employee, attendance, leave and payroll reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_prl_end_to_end_calculation_maker_checker_payment_and_pdf | Payroll batch and monthly attendance tested upstream. Reconcile leave and payroll report totals. |
| RPT-032 | Inventory purchase and valuation reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_stock_report_reconciles_posted_grn_without_pharmacy | Posted GRN tested. Reconcile valuation by supplier and inventory location. |
| RPT-033 | Asset maintenance and calibration reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_scoped_maintenance_room_and_medication_sources | Compare service and calibration deadlines with asset records. |
| RPT-034 | Quality incident and CAPA reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_qlt_incidents_med_safety_severity_investigation_capa_and_closure | Producer evidence only. Reconcile the report output with the underlying source. |
| RPT-035 | Consolidated management reports | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_role_scoped_dashboards_dept_isolation_and_patient_drilldown | Role-specific dashboards exercised. Verify totals across all report families. |
| RPT-036 | Interactive date-range filters | Partial | `backend/apps/reporting/services.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_source_reconciliation_ist_filters_and_clinical_modules | IST window and next-day exclusion tested. |
| RPT-037 | Department filters | Partial | `backend/apps/radiology/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_role_scoped_dashboards_dept_isolation_and_patient_drilldown | Cross-department access and scoped queries tested. |
| RPT-038 | Doctor filters | Core | `backend/apps/reporting/services.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_doctor_status_and_ordering_filters_and_validation | Doctor and foreign department filters tested. |
| RPT-039 | Status filters | Core | `backend/apps/reporting/services.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_doctor_status_and_ordering_filters_and_validation | Valid and unknown statuses tested. |
| RPT-040 | Search | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_role_scoped_dashboards_dept_isolation_and_patient_drilldown | Case-insensitive UHID lookup and department exclusion passed. Check combined UI filters. |
| RPT-041 | Sorting | Partial | `backend/apps/reporting/services.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_doctor_status_and_ordering_filters_and_validation | Allowed ordering and rejected ORM traversal tested. |
| RPT-042 | Pagination | Partial | `backend/apps/common/queries.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_role_scoped_dashboards_dept_isolation_and_patient_drilldown | Two single-row pages matched default ordering. Check larger lists and browser navigation. |
| RPT-043 | PDF export | Core | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_pdf_excel_export_security_rbac_parity_and_formula_neutralization | PDF generation and regional template checked. |
| RPT-044 | Excel export | Core | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_pdf_excel_export_security_rbac_parity_and_formula_neutralization | Excel generation, export security and formula escaping checked. |
| RPT-045 | Print-ready output | Partial | `backend/apps/reporting/exports.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_regional_report_export_uses_hospital_template_for_pdf_and_xlsx | PDF generation tested. Physical print layout remains unverified. |
| RPT-046 | End-to-end report reconciliation with underlying source data | Partial | `backend/apps/reporting/views.py` | `frontend/src/features/reporting/ReportingWorkspace.tsx` | test_rpt_financial_reconciliation_and_double_counting_prevention | Financial, stock and clinical subsets reconciled. Full source coverage outstanding. |
| RPT-047 | Report export permission and hospital-isolation acceptance | Core | `backend/apps/reporting/services.py` | `frontend/src/features/reporting/ReportingDashboard.tsx` | test_rpt_pdf_excel_export_security_rbac_parity_and_formula_neutralization | Permission, scope and ambiguous hospital rejection tested. Full role-by-export matrix outstanding. |

## Local change inventory including pre-existing edits

- backend/apps/attendance/serializers.py
- backend/apps/attendance/services.py
- backend/apps/attendance/tests.py
- backend/apps/attendance/views.py
- backend/apps/audit/test_system_backup.py
- backend/apps/audit/tests.py
- backend/apps/billing/clinical.py
- backend/apps/billing/daybook.py
- backend/apps/billing/entries.py
- backend/apps/billing/episode.py
- backend/apps/billing/note_tax.py
- backend/apps/billing/packages.py
- backend/apps/billing/pricing.py
- backend/apps/billing/releases.py
- backend/apps/billing/reviews.py
- backend/apps/billing/services.py
- backend/apps/billing/test_a2_invoice_lifecycle.py
- backend/apps/billing/test_clinical_policy.py
- backend/apps/billing/test_governed_adjustments.py
- backend/apps/emergency/services.py
- backend/apps/emergency/tests.py
- backend/apps/emergency/views.py
- backend/apps/finance/billing_intake.py
- backend/apps/finance/payouts.py
- backend/apps/finance/serializers.py
- backend/apps/finance/services.py
- backend/apps/finance/tax_engine.py
- backend/apps/finance/tests.py
- backend/apps/finance/views.py
- backend/apps/government_schemes/adapters.py
- backend/apps/government_schemes/services.py
- backend/apps/government_schemes/tests.py
- backend/apps/government_schemes/views.py
- backend/apps/hr/migrations/0002_leave_decision_permissions.py
- backend/apps/hr/serializers.py
- backend/apps/hr/services.py
- backend/apps/hr/tests.py
- backend/apps/hr/views.py
- backend/apps/iam/permissions.py
- backend/apps/insurance/adapters.py
- backend/apps/insurance/contracts.py
- backend/apps/insurance/services.py
- backend/apps/insurance/tests.py
- backend/apps/insurance/urls.py
- backend/apps/insurance/views.py
- backend/apps/integration/test_clinical_handoffs.py
- backend/apps/ipd/services.py
- backend/apps/ipd/tests.py
- backend/apps/ipd/views.py
- backend/apps/operation_theatre/services.py
- backend/apps/operation_theatre/tests.py
- backend/apps/operation_theatre/views.py
- backend/apps/payments/balance.py
- backend/apps/payments/counters.py
- backend/apps/payments/services.py
- backend/apps/payments/tests.py
- backend/apps/payments/views.py
- backend/apps/payroll/migrations/0004_scope_payroll_period.py
- backend/apps/payroll/models.py
- backend/apps/payroll/serializers.py
- backend/apps/payroll/services.py
- backend/apps/payroll/tests.py
- backend/apps/payroll/views.py
- backend/apps/prescriptions/pharmacy.py
- backend/apps/prescriptions/test_pharmacy_queue.py
- backend/apps/quality/test_canonical_fixture.py
- backend/apps/quality/test_completion.py
- backend/apps/radiology/tests.py
- backend/apps/radiology/views.py
- backend/apps/reporting/services.py
- backend/apps/reporting/tests.py
- backend/intern3_chrome_smoke.py
- docs/intern3/FIN_BIL_PAY_INS_POLICY_TRACEABILITY.md
- docs/intern3/INTERN_3_212_EXECUTION_STATUS.md
- frontend/e2e/intern3-isolated.mjs
- frontend/src/features/attendance/AttendanceWorkspace.tsx
- frontend/src/features/attendance/types.ts
- frontend/src/features/billing/BillingOperations.tsx
- frontend/src/features/billing/BillingWorkspace.tsx
- frontend/src/features/billing/CashDesk.test.tsx
- frontend/src/features/billing/api.ts
- frontend/src/features/hr/EmployeeProfilePanel.tsx
- frontend/src/features/hr/types.ts
- frontend/src/features/insurance/InsuranceWorkspace.tsx
- frontend/src/features/insurance/types.ts
- frontend/src/features/payments/FinanceAccountingWorkspace.tsx
- frontend/src/features/payments/FinanceReviewWorkspace.tsx
- frontend/src/features/payments/FinanceWorkspace.tsx
- frontend/src/features/payments/api.ts
- frontend/src/features/payments/paymentUtils.ts
