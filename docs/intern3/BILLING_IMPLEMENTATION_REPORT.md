# Billing Implementation Report

## Work completed

The existing Billing implementation was inspected before changes. It already has source charge intake, tariff resolution, Decimal invoice assembly/finalization, draft cancellation, PDF generation, hospital-scoped APIs, charge inbox deduplication and reconciliation replay. OPD, IPD, laboratory, radiology, pharmacy/prescriptions, operation-theatre, emergency and telemedicine source code contains charge-event producer evidence. These paths were not rebuilt.

This change adds the missing Billing-owned finalization event contract using the existing `IntegrationOutbox` table:

- `finalize_invoice` writes `billing.invoice.finalized.v1` in the same transaction as invoice finalization.
- Event ID is deterministic for hospital, invoice and source version; repeating the finalize operation cannot create another event.
- Payload includes hospital, invoice and patient/encounter/admission references, event/schema version, correlation/idempotency references, currency, Decimal-string totals, item and source lineage, tax code/amount snapshot, payer category references and reversal reference field.
- The event is not marked published at Billing finalization. Finance posting is never claimed by Billing.
- Added a versioned JSON Schema for the event and a backend regression assertion that validates the persisted outbox payload against it.
- Added hospital-scoped read-only `GET /api/v1/billing/invoices/<invoice_id>/finance-handoff/` using existing FR-BIL invoice VIEW permission.
- Billing UI shows the outbox state and explicitly distinguishes a pending event from Finance acknowledgement.
- Added backend regression assertions to the existing invoice lifecycle test and a frontend expectation for the handoff state.
- Draft invoice assembly now validates encounter/admission references against patient and hospital records, infers an unambiguous context from selected charges, and rejects cross-encounter/admission consolidation when no authorized consolidation workflow exists. Adding a charge to a draft applies the same context checks and fills missing draft context from the first valid linked charge.
- Added persisted `Invoice.billing_date`, backfilled existing rows from their creation timestamp in the configured application timezone, returned the date in invoice APIs, displayed it in the Billing invoice list and rendered it in the invoice PDF. The Billing-to-Finance event's `effective_date` now uses this persisted invoice date.

## Finance boundary

The Finance consumer is not registered for this new event. The outbox therefore remains pending until an authorized Finance integration implementation is available. No revenue/receivable/tax account, debit/credit treatment, recognition date rule, approval or journal is inferred. Finance mappings and policies stay owner-controlled. A pending event is visible; no false success acknowledgement is returned.

## Remaining implementation gaps

- Package model/configuration and package billing workflow are absent. Package prices, inclusions and eligibility require authorized configuration.
- Credit/debit adjustment resource and workflow are absent. Final invoice mutation remains prohibited; finalized cancellation requires an approved credit-note/reversal flow.
- No general unallocated advance payment lifecycle was found; Payments remains authoritative.
- Billing charge creation currently persists `tax_amount=0.00`; the existing Finance tax register accepts AP/AR source contracts and does not yet consume this Billing event. BIL tax remains blocked until approved policy/source configuration is integrated.
- Discount/concession authority and limits are not established.
- Room/bed and nursing service producers are not fully evidenced.
- Amount-level payer allocation and an explicit billing-date field are incomplete.
- No end-to-end Finance acknowledgement, GL journal, or reversal consumer exists for the new event.

## Files changed

- `backend/apps/billing/services.py`
- `backend/apps/billing/views.py`
- `backend/apps/billing/urls.py`
- `backend/apps/billing/test_a2_invoice_lifecycle.py`
- `backend/apps/billing/test_invoice_items_api.py`
- `backend/apps/billing/models.py`
- `backend/apps/billing/serializers.py`
- `backend/apps/billing/pdf.py`
- `backend/apps/billing/migrations/0005_invoice_billing_date.py`
- `contracts/events/billing.invoice.finalized.v1.schema.json`
- `frontend/src/features/billing/api.ts`
- `frontend/src/features/billing/BillingWorkspace.tsx`
- `frontend/src/features/billing/BillingWorkspace.test.tsx`
- `docs/intern3/BILLING_IMPLEMENTATION_AUDIT.md`
- `docs/intern3/BILLING_IMPLEMENTATION_REPORT.md`
- `docs/intern3/BILLING_TEST_REPORT.md`
- `docs/intern3/BILLING_FINANCE_INTEGRATION_CONTRACT.md`
- `docs/intern3/INTERN_3_REQUIREMENT_TRACEABILITY_MATRIX.md`

The Finance event uses the existing `integration_outbox` schema and needs no outbox migration. Migration `0005_invoice_billing_date.py` adds and backfills the persisted Billing invoice date. It has not been applied. No unrelated app code was intentionally changed. Existing unrelated worktree modifications were preserved.

The encounter/admission context and billing-date implementations were added after the previously recorded checks. Per the user's instruction, no tests or checks were run for these implementation-only changes.

## Implementation-only follow-up

This section supersedes the earlier package, pricing and settlement gap notes. No tests, migrations or runtime acceptance were performed for these changes. Apply Billing 0005 and 0006 in order in an approved environment before using this code.

- BIL-002/021. Draft selection includes the single encounter and admission across all selected charges. The server enforces tariff and currency consistency on assembly and append.
- BIL-014/017/018/022. Draft detail exposes a pricing review. The client submits pricing_revision when confirming. Finalization recalculates under locks, checks the revision and saves line amounts and the pricing snapshot atomically with the existing source event. The source charge retains its original amounts. Existing final invoices have no retroactive classification.
- BIL-005/020. Invoice details and PDF include collections, completed refunds, net collected and combined settled Insurance/Government credits from Payments. Balance discrepancies require reconciliation. This does not allocate pending claims or advances.
- Additional files include backend/apps/billing/pricing.py, settlement.py and migrations/0006_invoice_pricing_snapshot.py under the same directory, and backend/config/settings/base.py.

### Deployment configuration

Both settings are JSON objects keyed by hospital UUID and default to empty. Only trusted deployment operators should supply reviewed records. These settings do not authenticate approvers or constitute an approval workflow.

BILLING_TAX_BINDINGS maps service code within each hospital to approved (boolean true), approval_reference, tax_code matching the charge, jurisdiction, category and contract. Exactly one active Finance AR policy must match those dimensions, currency and billing date. The current calculation supports exclusive pricing without withholding or reverse charge. Zero consideration with taxable components is blocked. Unconfigured invoices remain drafts. Draft totals exclude review changes until confirmation.

BILLING_APPROVED_ALLOCATIONS maps invoice UUID within each hospital to an array of approvals. Each requires kind (package or concession), reference, approved (boolean true), approved_by, reason, patient_id, currency, valid_from and valid_until (ISO dates), and charges keyed by charge UUID. Each charge requires service, quantity matching the three-place snapshot and discount as a two-place decimal string. Packages also require package_id, version (string), eligibility_reference and price matching the sum after discounts before tax. Only one allocation per charge per review is allowed. Additional services retain tariff pricing. No automatic eligibility, proration, entitlement ledger or cross-invoice authorization reuse check is implemented.

Remaining work includes configuration administration and independent approval validation, clinical stream coverage, payer responsibility splits, advances, credit/debit notes, additional tax treatments and Finance consumer acknowledgements. The earlier test counts predate these changes.

## Clinical sources, advances and notes

Implementation only. No tests, installations, migrations or database connections were performed for this increment. Payments 0004_invoice_balance_entry depends on Billing 0006_invoice_pricing_snapshot. Both must be deployed before invoking balance reads. Earlier verification counts do not apply.

Billing > Invoices > Load bed and nursing charges uses GET and POST /api/v1/billing/clinical-sources/. POST accepts reference only. Bed imports reuse the existing IPD outbox for a closed allocation, daily charge key and service. Nursing uses one deterministic event per completed task. Direct manual entry is limited to FR-BIL. The consumer and draft review check clinical source identity in source_validation.py. Existing rejected-event reconciliation remains the retry path. The code does not generate daily tariffs, create clinical tasks, merge emergency identities or authorize repeat billing of a task.

Invoice details > Advances and credit/debit notes loads GET invoices/{id}/entries/ under the Billing API. POST to this path proposes an entry. A second authorized user submits a reason and decision at invoices/{id}/entries/{entry}/decision/. A reversal references an approved entry and offsets its full amount. Rejected requests remain in history. The original invoice and payment records retain their amounts. Receipts are externally confirmed funds, never a new cash collection. Approved advance allocations reduce available funds across invoices within the hospital. Remaining balance equals original net plus debits less credits, advances, net collections and settled payer credits. Reversals remove the corresponding effect. Entries that would over-credit an invoice are blocked. These are balance adjustments only. Statutory tax notes, cash disbursements and GL journals require separate workflows.

Deployment settings default to empty objects. Keys at the top level are hospital UUIDs. No production authorization is supplied.
- BILLING_CLINICAL_SOURCES uses a reference key with approved boolean, kind (bed or nursing), source_id, admission_id, service and quantity. Nursing requires ordered_by_user_id. Bed requires the existing IPD charge_key and uses original event amounts and quantity.
- PAYMENT_ADVANCE_RECEIPTS uses stable receipt keys with confirmed boolean, patient_id, currency, amount and evidence. Use immutable references and original amounts from the external receipt authority. This implementation has no receipt issuance or external refund sync.
- BILLING_FINANCIAL_AUTHORITIES uses a user UUID key with approved boolean, reference, ISO dates from and until, currency, actions and limits. Each action combines submit_ or review_ with advance, credit, debit or reversal. Limits map actions to explicit decimal strings. R-10 invoice permissions remain required. No deployment values or account grants were created.
- Changes span Billing clinical.py, source_validation.py, services.py, pricing.py, entries.py, settlement.py, views.py, urls.py and pdf.py, Payments models.py, balance.py, services.py and migration 0004, Insurance contracts.py, Government Schemes services.py, settings/base.py and the Billing frontend BillingOperations.tsx, BillingWorkspace.tsx and api.ts.

Outstanding dependencies include governed configuration provisioning, independent receipt and approval evidence, correction of source cancellations after finalization, automatic Finance consumption and explicit acknowledgements. Historical source-audit classifications are not acceptance evidence.

## Final invoice corrections and review workflows

This source-only update supersedes earlier gap notes for the following functions. No runtime acceptance is implied. Billing 0007 depends on Payments 0004 and Billing 0006. Billing 0008 follows 0007. Neither migration has been applied.

| Requirement | Staff workflow | Boundary |
|---|---|---|
| BIL-004 | Invoice details → Cancellation, concessions and advance refunds → Cancel finalized invoice. A different authorized user decides. Original totals survive and released charges can be assembled again. Related invoices share charge references. | Requires a final invoice with no payments, refunds, claims, active balance entries or receivable and an untouched pending event. Other cases require adjustments and downstream reconciliation. |
| BIL-014 | Approved package allocations consume the configured eligibility reference atomically on finalization. Reviewed cancellation releases it. | Requires a unique eligibility reference per entitlement and hospital. Eligibility is supplied externally. |
| BIL-016 | The advance register displays confirmed funds, allocations, refunds and availability. Completed Payments refunds reserve availability before local review. | Receipt and refund evidence comes from deployment configuration. No external cash operation is initiated. |
| BIL-017 | Submit one concession against an eligible draft line. Independent approval enters pricing review. Pending decisions block finalization. | Existing authority settings require explicit submit and review actions, currency, limits and validity. |
| BIL-018 | Finance rules support inclusive and exclusive pricing. Reverse charge is shown separately. Approved per-line withholding is displayed separately from settlement. | No deduction without settlement evidence. Cumulative withholding and statutory acceptance remain external. |
| BIL-019 | Approved entries have PDF documents. Reviewed component allocations are stored with the event and limited against earlier credits. | Unallocated balance notes remain pending tax review. No tax filing or automatic statutory register entry. |
| BIL-024/025 | Finance → Receivables → Load pending Billing imports. Import or retry through existing approved debtor terms. A processed inbox receipt identifies the AR draft. | Existing wholly outstanding invoice restriction remains. The queue does not post journals or consume balance and cancellation events. |

Review routes use GET/POST invoices/{id}/reviews/ and POST invoices/{id}/reviews/{review}/decision/. Approved documents use GET invoices/{id}/entries/{entry}/pdf/. New action suffixes are cancel, concession and advance_refund under submit_ and review_. No authority bindings were supplied.

PAYMENT_ADVANCE_RECEIPTS can include refunds keyed by unique external refund reference with completed boolean, amount string and evidence. BILLING_NOTE_ALLOCATIONS maps hospital UUID and adjustment reference to approved, approval_reference, invoice_id, currency, kind, line_id, policy_id, base and components. A withholding binding requires withholding_scope per_line. No policy values are supplied.

Implementation spans Billing models, corrections, reviews, pricing, services, entries, note_tax, serializers, PDF, URLs, views and migrations 0007/0008; Finance source_controls and views; base settings; BillingOperations, BillingWorkspace, billing/api and FinanceSubledgerPanel.

## BIL-024, BIL-018, BIL-016 and BIL-014 follow-up

Source implementation only. Billing 0009_billing_release follows Billing 0008 and Payments 0004. No migration, test, database access or policy activation was performed. Earlier test results do not cover this update.

- BIL-024. Finance AR posting uses existing approval, open period, release and mapping checks. Posting records a scoped journal acknowledgement in IntegrationInbox. A posted reversal checks for active allocations, marks the linked Billing AR cancelled and records a separate reversal receipt. Patient invoices and cash balances are unchanged by a GL reversal. Hospital acceptance of this AR state transition is pending.
- BIL-018. Tax snapshots group components by rate and treatment. Invoices → Tax exceptions and invoice reconciliation shows period snapshots, open drafts, missing snapshots, mismatches and notes requiring review. A binding with withholding_scope cumulative requires cumulative.subject patient, group, from, until, opening_base and mode excess or current_when_reached. Opening base excludes local invoices included in the period. Only explicitly approved scopes are supported. Changes after earlier credits, cross-patient aggregation and statutory filings require separate review. Calculated withholding does not reduce collections without settlement evidence.
- BIL-016. Invoices → Invoice details → Advance receipts and packages. Submit a confirmed Payments reference for independent review and PDF issuance. BILLING_ADVANCE_PROVIDER optionally names a trusted Python callable accepting hospital_id and patient_id strings and returning a receipt mapping with hospital_id and the existing evidence fields. Provider mode restricts application to issued receipts. Existing configured evidence remains supported when no adapter is supplied. Completed refunds are read on demand. No external vendor connection, cash collection or payout was configured.
- BIL-014. Propose a package version from invoice lines, allocated prices, quantity, payer, dates and invoice type. After approval, enroll a draft with an independently reviewed eligibility reference. Exact service, payer and quantity matches use the approved allocated price. Additional lines keep tariff pricing. Ambiguous matches, overlapping reductions and duplicate entitlements block finalization. Prices above tariff and partial entitlement consumption are unsupported.

GET/POST invoices/{id}/releases/ and POST invoices/{id}/releases/{release}/decision/ require hospital scope and existing Billing permissions. The actions submit_ and review_ with suffix receipt, package or enrollment require explicit authority, validity dates and documented limits. No grants were added. GET invoices/{id}/releases/{release}/pdf/ serves approved receipts. GET tax-review/ accepts start, end and offset.

Source files include Billing models, releases, packages, provider, entries, reviews, pricing, tax_summary, services, corrections, urls, views, pdf and migration 0009. Finance changes cover billing_intake, services and views. Frontend changes cover BillingOperations, BillingWorkspace and api. The provider setting is in backend/config/settings/base.py.

## Proposed Billing policy implementation

Source changes only. No database, migration execution, checks or tests. No hospital policy approval recorded. FIN-022 remains BLOCKED — PENDING FINANCE OWNER APPROVAL.

### Rollout dependencies

Review payments/0005_counter_session and billing/0010_charge_tariff_snapshot together before deployment. The new service guards are mandatory when the code runs. Empty settings block affected operations. Existing finalized invoices retain their snapshots. Previously incurred charges without a snapshot require documented historical tariff verification before finalization. Never backfill from current prices. Old advances without a reviewed release and method are unavailable for allocation. Reconcile these before rollout.

All settings below are deployment-controlled JSON objects indexed by hospital UUID. No assignments, rates or thresholds are supplied. Monetary values use decimal strings.

- BILLING_POLICY.tariffs uses tariff UUID keys. Require approved, approval reference in approval, version, service, department UUID, payer, unit, price, tax_code and explicit free for a zero price. Version changes should use new effective-dated tariff records. Automatic and manual charge paths capture original pricing. This does not enforce immutability in Administration.
- BILLING_TAX_BINDINGS requires explicit hsn_sac_required and hsn_sac when applicable alongside existing approved Finance tax rules. BILLING_APPROVED_ALLOCATIONS is reserved for tariff discounts with requested_by, approved_by, approved_at, matching tariff approval reference and per-charge tariff UUID and version.
- BILLING_POLICY.concessions uses evidence references with approved, approval, category, invoice, charge, currency, amount, from, until and optional max_percent. Staff requires employee code in employee. Insurance requires preauthorization UUID in authorization. Government requires authorization number and scheme_package. Both require payer. Management requires senior_concession. Live HR and payer records supplement the approved evidence.
- BILLING_POLICY.enrollments uses eligibility references with approved, approval, eligible, government, episode, patient and package release reference. Government requires authorization number in authorization. package_extras uses charge IDs with approved, approval, enrollment and reason. Package releases take an explicit comma-separated exclusions list or a dash for none. Invoice pricing shows gross included service charges against fixed price.
- BILLING_FINANCIAL_AUTHORITIES binds user IDs to authorized actions and dated monetary limits. Assign counter with an uppercase counters list and currency for cashiers. Independent variance review uses review_counter. Refunds require review_refund plus its monetary limit, BILLING_POLICY.refund_limits by currency and senior_refund above threshold. Existing advance refund authority also requires senior_refund above threshold. Different advance allocation requires override_advance. Confirmed payment evidence must include method and any available encounter_id or admission_id. Cash advance refund evidence needs counter_reference.
- BILLING_NOTE_ALLOCATIONS requires cause, evidence, particulars and original line tax allocation. Use return_reference for returns and tax_review for tax corrections. This records references, without independently validating external documents or legal sufficiency.

### Operations and boundaries

Billing → Invoices exposes Payments counter opening, cash and noncash closing by method, independent variance review, and daily reconciliation. GET/POST /api/v1/payments/counters/ uses the existing Billing workspace and Payments permissions. GET /api/v1/billing/daybook/?date=YYYY-MM-DD compares the selected day's currently uncancelled finalized invoice cohort to its linked posted AR journals, and lists same-day receipt and refund amounts and missing Finance receipts. It is not a full payment-to-bank or payment-to-GL reconciliation.

Payments emits payments.receipt.completed.v1 and payments.refund.completed.v1 within the source transaction. Finance uses its existing changes queue with source verification, independent acknowledgement and rejection/retry. Acknowledgement is not journal approval. No gateway enabled or GL mapping supplied. Claim panels read Insurance and Government records and separate preauthorization, approved amounts, patient share, disallowance, settlement and receivables. Claims are not payments. No automatic claim repricing, dispute resolution, statutory filing or payment journal posting is introduced.

## Cross-module implementation follow-up

Implementation only. This section supersedes earlier scope notes for the paths below. No checks, migrations, installations or runtime workflows executed. No configuration or approvals supplied. FIN-022 remains BLOCKED — PENDING FINANCE OWNER APPROVAL.

### Payments and Finance dependencies

- BIL-016. Payments migration 0006_cash_advance depends on Payments 0005 and Billing 0010. Cash advances require a patient invoice, an open counter, Payments create permission and collect_advance authority with a monetary limit. The collection reference is a retry key. Submit the resulting CASH- identifier through the existing receipt release flow. Refund approval reserves funds. A cashier other than the reviewer records the payout using Payments refund update permission and pay_advance_refund authority. External providers retain their own evidence path. No bank or gateway transfer is initiated.
- BIL-024. FINANCE_BILLING_RECEIVABLES requires gross_with_separate_settlements explicitly true for changed balances. Import preserves invoice face value and reconciles current outstanding independently. No automatic voucher allocation. Acknowledgement and GL posting remain separate.
- Finance → Receivables displays event identifiers and payload digests. POST /api/v1/finance/journal-entries/ takes billing_event, period_id and entry_number. FINANCE_BILLING_JOURNALS is keyed by hospital UUID then event UUID and requires approved, approval_reference, digest, currency, kind, date and components keyed by approved mapping component with decimal string values. Existing mapping releases and normal journal permissions remain mandatory. Revalidate the source and mapping at posting. Use the original journal reversal action for reversed entries. Daybook compares events to journal amounts and flags discrepancies.
- BIL-020/021. Approved payer receivables are reserved. Unresolved claims prevent patient collection. A rejected claim can be released through version-bound BILLING_POLICY.claim_resolutions evidence keyed by claim UUID with claim number in claim, version, invoice UUID, reason, approval, approved, currency, amount and decision release_to_patient or cancel_invoice. Source claims remain unchanged. PDFs show patient and payer shares and correction history.
- BIL-004/019. Refund and adjustment offsets, Finance receipts, reversed AR and resolved claim evidence gate cancellation. Goods returns require a matching original pharmacy stock movement. Active settlements still require resolution by their owner. No inventory mutations.
- BIL-018. Finance tax reporting now includes a separate billing_sources register of invoice snapshots and signed note amounts. This avoids adding source invoices to AR totals twice. It does not constitute statutory filing.

### Clinical and package controls

- BIL-002/007/012/013. Admission drafts check remaining pending charges, IPD traces and recognized nursing tasks. The daily-beds action requires IPD charge permission and invokes the IPD idempotent service for up to 31 completed full days of current occupancy. BILLING_POLICY.daily_beds by service code requires approved, approval, basis completed_calendar_day, from, until and quantity. Transfer and partial days require separate IPD evidence. Existing bed charges can be imported from closed or active occupancy. Nursing mappings use exact task title under nursing_tasks with approved, approval, from, until, service, quantity and ordered_by_user_id. automatic must be true for scheduled outbox creation. Configure unambiguous titles only.
- BIL-014. An approved enrollment may carry entitlement plus slices keyed by invoice UUID. Each slice lists service, quantity and price as strings. Total quantities and prices must equal the package. Each invoice uses a distinct enrollment reference. Excess quantity requires package_extras keyed by charge UUID with explicit enrollment, reason, quantity, approved, approval and pricing original_tariff. Unsupported or conflicting terms block pricing.
- These changes are unverified. External provider execution, transfer-day policy decisions, and coordinated downstream settlement reversals are outside the new automated paths. Review historical records and release dependencies before activation.

## Billing dependency and recovery increment

Source changes only. No tests, builds, database access or migration execution. Hospital approval remains pending, including FIN-022. No grants, provider credentials, tax values, prices or live policies were created.

### Payments and receivables

- Payments 0007_advance_tender retains existing cash rows and adds method and confirmation fields. Non-cash advances use the existing confirmed-evidence adapter. Use the exact provider reference, currency, amount string, payment method, patient and episode. Retry the same reference after confirmation. An approved refund remains reserved until the cashier records payout evidence. For non-cash payouts, the original provider record must contain a completed refund keyed by the approved review reference and matching identifiers. These operations do not initiate bank transfers.
- Use the original Payments receipt number as Finance receipt voucher reference. Finance matches the acknowledged source to an exact posted receipt and its original imported AR invoice. The payment event UUID becomes the allocation retry key. A receipt represented by a posting voucher cannot also create a standalone event journal. Partial refunds and voucher reversals remain subject to Finance reconciliation.
- For a posted Billing AR cancellation, resolve claims and reverse live allocations first. Billing approval records the original journal and freezes new patient collections. A separate authorized Finance actor initiates the journal reversal. Posting rechecks clearances and completes the AR cancellation and charge release in the same transaction. The ordinary AP reversal prohibition remains. No active payer settlement is reversed by Billing.

### Hospital release workflow

Billing → Invoices → Billing configuration and payer disputes uses /billing/controls/. Submission and review require existing hospital-scoped submit_<group> and review_<group> authority respectively. A review cannot approve its own submission. BILLING_RELEASE_EVIDENCE is keyed by hospital UUID and proposal reference. The trusted release record must include approved, digest matching the displayed proposal, approval reference, from and until dates. Tax bindings and note allocations require tax_legal true. Registry access remains a deployment responsibility. An expired latest release blocks the configured key. Create a new version for correction. No release can grant IAM rights.

Tax exceptions expose the invoice identifier, signed note reconciliation and Finance acknowledgement gaps. Claim resolutions use the current rejected claim UUID and version. A release does not modify payer history. The episode summary groups invoices by hospital, patient and episode, identifies unbilled charges and shows the effect of eligible advances. Late charges can produce a separate draft. Clinical discharge remains IPD-owned.

### Occupancy and packages

- For a partial or transferred day use occupancy with key allocation-UUID/YYYY-MM-DD and the exact displayed start and end timestamps, approved quantity, allocation, service, day and reason. No time fraction or tariff is assumed. A date already containing a bed charge is skipped to prevent duplicate billing. Reconcile previously incomplete dates with IPD before reuse.
- The optional scheduled task examines yesterday only. It requires an explicit hospital bed_schedule approval and grant plus automatic and the same grant on each effective rule. The existing Billing and IPD permissions are checked per admission. No grants or automatic billing releases were installed.
- A draft package withdrawal requires submit_withdrawal and review_withdrawal with monetary limits. The previous enrollment remains visible. After withdrawal, a replacement requires a new independently reviewed enrollment. Finalized package differences use notes, invoice cancellation and the separate refund lifecycle.

Remaining boundaries include real provider transfer execution and callbacks, external authority provisioning, payer-owned settlement reversal, and manual reconciliation of historically conflicting records. Deployment and runtime acceptance remain unverified.

## Recovery, payer offsets and entitlement reuse

Implementation only on the feature worktree. No tests, builds, migration execution, database connections, provider calls or live approvals. FIN-022 remains BLOCKED — PENDING FINANCE OWNER APPROVAL. Reuses the existing integration inbox, outbox, Billing release and package use tables. No new migration for this increment. Prior unapplied migrations remain necessary.

### Payments and Finance

- BIL-016. Approved non-cash advance refunds create payments.advance.refund.requested.v1 with a stable per-review UUID. The Celery worker checks authority and original provider evidence. Configure PAYMENT_REFUND_PROVIDERS by hospital only after provider approval. Deployment must supply approved, approval, idempotent, execution_enabled, from, until and the import path of an adapter factory. The adapter must guarantee idempotency including indeterminate timeouts and reconcile with the existing advance evidence reader.
- The refund method receives hospital_id, invoice_id, reference, receipt, amount, currency, idempotency_key, original_confirmation and method. It returns the original command identifiers and amounts plus status pending, failed or completed and a confirmation for success. POST /api/v1/payments/provider/<hospital_id>/refund-callback/ delegates authentication and decoding to verify_callback(raw_body, headers). The provider implementation must authenticate signatures, enforce freshness, prevent replay and reject mismatched merchant identity. No provider implementation or credentials enabled. Confirmed delivery still requires independent Payments evidence and counter recording. Failed deliveries can be requeued with the original key. Never run an adapter without release review.
- BIL-024. Reverse the original receipt allocation before partial refund journal posting. After all refund journals are posted, allocate the original voucher for the exact net remainder. The allocation key incorporates the refund set. Existing Finance approval and reversal permissions remain required. Acknowledgement alone never means GL posting.

### Insurance, schemes and adjustments

- BIL-020/004. Use settlement_offsets keyed by settlement UUID. Include claim UUID, invoice UUID, posted source journal UUID, version, currency, amount, payer_evidence and a decision of disputed, release_to_patient or cancel_invoice. After governed release, an independent settlement approver records clearance in Insurance or Government Schemes. Finance creates and posts the compensating journal through its normal workflow. Only posting removes the original credit and recalculates the invoice. Settlement records stay historical. This is a local accounting offset, not an external payer refund or a replacement claim. A dispute remains protected from patient collection.
- BIL-019. A governed note allocation may include payer with source FR-INS or FR-GOV, claim UUID, version and authorization. The original claim must still be approved. The immutable note event adjusts collectible payer exposure, including reversals. Final payer settlement retains the original approval ceiling. Claim systems still own revised authorization and external remittance.
- BIL-014. For a finalized package use an independently reviewed note with package.reference, authorization and action amend or cancel_units. A cancellation credit needs exact units and approved refund equal to its component-reconciled amount. The amount is a credit, not a cash disbursement. After Finance acknowledgement the enrollment release for a replacement may specify restore_from set to the credit reference and replacement containing service, quantity and price. Only the original patient, package and exact released units qualify. Replacement finalization consumes a unique restoration key. Release that replacement before reversing the credit.

### Occupancy and reporting

- BIL-012. Use Recover missing bed charges for at most 31 elapsed dates. Recovery compares approved service, bed and quantity against existing IPD records and only creates missing units. Conflicts remain visible per day. Correct conflicting originals through the source owner. No inferred unit pricing, silent overwrite or automatic duplicate release.
- RPT financial summary includes billing_recovery at hospital scope only. The summary groups delivery and failure states, payer clearances and confirmed provider requests awaiting counter recording. Use the Billing daybook and episode detail for individual discrepancies.

Deployment boundaries include an authenticated provider implementation, approved release evidence, authorized IAM assignments, reconciliation of historical conflicts, live external payer actions and regression verification. No production acceptance or engineering percentage is implied.

## Follow-up implementation — occupancy recovery and payment evidence

Historical bed recovery now supplies the actual occupancy interval to tariff selection. With no tariff_at the entire interval needs one effective tariff. An explicitly released tariff_at must be within the occupied interval and resolve uniquely. The optional IPD performed_at argument keeps the charge event timestamp consistent with pricing. Other callers retain their previous timestamp behavior.

Advance confirmation requires matching hospital, patient, currency, amount, tender and provider confirmation. Existing refund references with incomplete or inconsistent evidence no longer cause resubmission. The worker waits for reconciliation. New commands keep their original idempotency key.

### Optional signed evidence feed

- Use apps.payments.evidence_feed.advances for BILLING_ADVANCE_PROVIDER or apps.payments.evidence_feed.PayoutReader for FINANCE_PAYOUT_READER. Both are read-only. No live payment gateway was enabled.
- PAYMENT_EVIDENCE_FEEDS is keyed by hospital UUID then advances or payouts. Each feed requires enabled, absolute path, dedicated secret key and positive max_age_seconds. Keep keys and feeds outside the repository. Use distinct keys per hospital and feed.
- The deployment publisher signs a version 1 object using Django TimestampSigner.sign_object with salt nextcare.evidence.v1.<hospital UUID>.<kind>. Include hospital_id, kind, timezone-aware issued_at and expires_at, version and records. Advance records are indexed by patient UUID then receipt reference. Payout records use the released lookup key. Existing transaction evidence checks still apply. Replace feed files atomically.
- Provider-specific transfer execution and callback verification require the actual contracted interface and credentials. No approval, transfer or verification was simulated. This implementation has not been run.


## Verification follow-up at ac71863

Branch `feature/finance-hrms-integration` at `ac718633afbbab35eab74af58a45e489e79d9ebe` plus unstaged fixes. This section supersedes earlier verification counts for the scoped workflows. Only synthetic data on loopback PostgreSQL 18 was used. Hospital policies POL-001 through POL-010 remain pending. No shared Neon or production access.

| Scope | Technical status | Verified | Remaining evidence |
| --- | --- | --- | --- |
| BIL-002 | IMPLEMENTED — VERIFICATION PENDING | Same-patient second encounter required an exact synthetic release and independent authority. New line doubled 900 to 1800. Release restored 900. Concurrent appends returned 201 and 409 with one active addition. API tests cover patient, hospital, episode, finalized invoice, missing tariff and audit rollback. | Multi-admission acceptance, browser negative cases, finalized correction and the broader Billing regression suite. |

### Billing evidence

`backend/apps/billing/services.py` checks duplicates and missing tariff data before general eligibility. `corrections.py` directs journal corrections to the invoice credit or cancellation workflow. `test_invoice_items_api.py` seeds scoped permissions, explicit payer and tariff evidence and exercises invoice item append and removal under concurrent requests. The endpoints are `/api/v1/billing/invoices/{id}/items/` and `/api/v1/billing/invoices/{id}/draft-charges/`. `frontend/src/features/billing/BillingWorkspace.test.tsx` uses current pricing and draft controls. Chrome verification uses the same synthetic consolidation fixture as the API suite.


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
