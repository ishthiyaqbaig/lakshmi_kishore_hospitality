# FIN Phase 3 final acceptance report

## Verdict

**PARTIALLY IMPLEMENTED.** Persisted over-allocation and cross-party allocation defects were corrected through audited reversals; the initializer now avoids recreating them. Acceptance remains blocked by unreconciled legacy GL entries requiring Finance owner approval, browser access unavailable, and verification limits recorded below.

## Security and accounting tests

The prior acceptance run against `test_nextcare_fin_phase3_security_20261217` passed **31 tests**. This correction adds three regression tests (34 total). The current rerun collected all 34 but errored at database setup because the checkout has no PostgreSQL password in its environment (`127.0.0.1:5432: fe_sendauth: no password supplied`). Docker access to inspect/reuse the isolated PostgreSQL instance was denied by the local Docker named pipe. Thus the new tests are present but have not been rerun successfully against PostgreSQL in this pass.

Coverage includes:

- Separate AP invoice creator self-approve, self-reject and self-post denial tests.
- Posted AP invoice financial-field immutability.
- Reuse of an allocation idempotency key with a different amount is rejected; exact replay creates no duplicate allocation.
- Concurrent allocation attempts cannot overdraw a posted receipt.
- Allocation reversal restores AR/AP open balances without adding journal entries and records reversal audit history.
- AR and AP ageing report pagination on first/last pages and rejection of an out-of-range page.
- The permission denial matrix for all relevant AP actions: invoice view/create/submit/approve/reject/release/cancel, supplier detail, payment allocation, allocation reversal and AP reports.
- Existing hospital isolation, journal posting, close-period and reconciliation tests.
- Invoice-wide outstanding cap across multiple vouchers, cross-party voucher allocation rejection, and demo seed allocation audit/idempotency/balance checks.
- Reconciliation assertions verify unallocated balances after reversal and separate advance account treatment.

Focused Finance frontend tests: **3 passed**. They cover invoice line totals at creation, statements, and the supplier detail request.

Full frontend suite: **160 passed, 4 failed (164 total)**. The failures are the two `App.test.tsx` assertions for a missing “Next Care” link and two `AdministrationWorkspace.test.tsx` expectations for Overview/IAM data. These are outside the Finance files changed here. JSDOM also logs its expected unsupported navigation message for the login tests.

## Demo initializer and account permissions

The initializer at `backend/apps/finance/management/commands/seed_finance_demo.py` requires `DEBUG=True`, explicit `NEXTCARE_ENABLE_FIN_DEMO=true`, a non-production environment, database name `nextcare_fin_demo`, loopback host and port `55434`. The PostgreSQL container was confirmed running with tmpfs storage and a `127.0.0.1:55434` port binding. A production-mode invocation was rejected with `FIN demo initialization is disabled in production.`

Before running it, the initializer was changed to preserve existing data: it no longer deletes the demo user's `R-11` assignment, no longer reverses historical receipt/allocation records, and uses `get_or_create` plus conflict validation for posting mappings rather than overwriting them. Existing invoice workflow state is preserved. The command ran twice successfully without password rotation. Aggregate Finance counts after the second run were unchanged from the first: 12 accounts, 3 periods, 32 journal entries, 11 vouchers, 5 debtors, 12 receivable invoices, 11 payable invoices, 9 allocations and 2 posting mappings. The command reported that the existing local password was retained; no password was displayed in the report.

Using the `R-FIN-LOCAL-DEMO` workspace grant with the real API permission layer, all eight tested AR/AP routes returned **200**: debtor list, AR invoice list, AR ageing, AR reconciliation, supplier list, AP invoice list, AP ageing and AP reconciliation. Payroll overview returned **403** under that grant. The account also has a retained active `R-11` Finance grant; the initializer did not change the shared role or remove that assignment. Browser login was not performed.

## Actual persisted demo reconciliation

Read-only ORM calculations from `nextcare_fin_demo`, as of **2026-12-17**, using posted invoices, active allocations, mapped control-account vouchers and posted journal lines:

| Balance | AR | AP |
| --- | ---: | ---: |
| Posted invoice gross | INR 8,400.00 | INR 3,850.00 |
| Active invoice allocations | INR 1,200.00 before → INR 900.00 after | INR 1,250.00 before → INR 1,000.00 after |
| Open posted invoice balance (per invoice) | INR 7,250.00 before → INR 7,500.00 after | INR 2,600.00 before → INR 2,850.00 after |
| Posted vouchers hitting mapped control account | INR 1,150.00 receipts | INR 1,250.00 payments |
| Allocations against those control vouchers | INR 1,200.00 before → INR 900.00 after | INR 1,250.00 before → INR 1,000.00 after |
| Unallocated mapped control vouchers | INR 0.00 before → INR 250.00 after | INR 0.00 before → INR 250.00 after |
| Mapped control-account GL balance | INR 82,250.00 Dr | INR 22,600.00 Cr |
| Subledger net balance | INR 7,250.00 | INR 2,600.00 |
| GL less subledger | **INR 75,000.00** | **INR 20,000.00** |

### Allocation defect and correction

`SYN-ALLOC-DIAG` (invoice id `227f6544-aaaa-4dfa-9b97-0f31eb3ab819`) is INR 50.00. Its first INR 50.00 allocation (`57cba205-1fec-4565-aea0-7ed8e91f142f`) to `SYN-ALLOC-DIAG-V` was valid and audited. A second INR 50.00 allocation (`5ba767e5-d026-4e03-acac-80db6ba1462f`) to `DEMO-AR-ALLOC-RECEIPT` was created directly by the old initializer ORM path, without idempotency or allocation audit, after the invoice was already fully settled. The old seed chose invoices alphabetically rather than by fixture identity, bypassing API balance and party checks. This was invalid seed data, not an API integrity defect or missing reversal.

The second allocation was reversed through the authorized Finance reversal API with a reason identifying the duplicate seed allocation. The reversal timestamp is `2026-12-17T11:17:56.423781Z`; audit event `finance.subledger.allocation_reversed` was recorded. No journal was changed or created. Two other legacy direct-seed cross-party allocations were also reversed through the API: INR 250.00 from `DEMO-AR-ALLOC-RECEIPT` to `SYN-AR-004` and INR 250.00 from `DEMO-AP-PAYMENT` to `SYN-AP-005`. Their counterparties do not match the vouchers. Reasons record that amounts remain unapplied pending remittance evidence. All original rows remain present as reversed history. The initializer now seeds only named same-party invoices, validates both balances, emits an audit event and idempotency key, and never resurrects reversed allocations.

After correction, AR posted invoices total INR 8,400.00; active allocations total INR 900.00; outstanding is INR 7,500.00. Mapped receipt vouchers total INR 1,150.00, with INR 900.00 allocated and INR 250.00 unallocated. AP posted invoices total INR 3,850.00; active allocations total INR 1,000.00; outstanding is INR 2,850.00. Mapped payment vouchers total INR 1,250.00, with INR 1,000.00 allocated and INR 250.00 unallocated. The customer advance voucher is INR 250.00 and posts to `DEMO-CUST-ADV` (credit balance INR 250.00); the supplier advance voucher is INR 400.00 and posts to `DEMO-SUP-ADV` (debit balance INR 400.00). These do not enter AR/AP control accounts. Reversal leaves original receipt/payment journals unchanged and restores unapplied voucher balances. Duplicate allocation prevention is tested through the API idempotency and balance controls.

The corrected reconciliation API and persisted lines show AR GL Dr INR 82,250.00 against net subledger INR 7,250.00 (open INR 7,500.00 less unallocated receipt INR 250.00), difference INR 75,000.00; AP GL Cr INR 22,600.00 against net subledger INR 2,600.00 (open INR 2,850.00 less unallocated payment INR 250.00), difference INR 20,000.00. These residuals are journal-level legacy exceptions, not timing differences:

| Journal ID / reference | Date / period | Control line | Source and classification |
| --- | --- | --- | --- |
| `4946adce-122b-4b9a-9516-bae8f6de25ad` / `DEMO-JE-0002`, `DEMO-SERVICE-001` | 2026-12-17 / `DEMO 2026 illustrative open period` | Dr `DEMO-AR` INR 125,000.00; Cr `DEMO-REV` INR 125,000.00 | “Illustrative service revenue – synthetic demo only”; no matching AR invoice. GL-only illustrative entry, not an opening balance. |
| `d99c40c9-df23-4737-9080-14c56ce2ab39` / `DEMO-JE-0003`, `DEMO-RECEIPT-001` | 2026-12-17 / same period | Cr `DEMO-AR` INR 50,000.00; Dr `DEMO-BANK` INR 50,000.00 | “Illustrative partial receipt – synthetic demo only”; no matching Finance receipt voucher/subledger record. GL-only illustrative entry, not an opening balance. |
| `496c19b0-a051-4212-9a68-a95c1246a9f2` / `DEMO-JE-0005`, `DEMO-PAYABLE-001` | 2026-12-17 / same period | Cr `DEMO-AP` INR 20,000.00; Dr `DEMO-SALARY` INR 20,000.00 | “Illustrative supplier payable – synthetic demo only”; no matching AP invoice. GL-only illustrative entry, not an opening balance. Persisted debit account also disagrees with the seed's `DEMO-ADMIN` mapping; do not alter posted journal. Finance owner approval is required to resolve/reclassify this mapping discrepancy. |

No matching invoices, receipts or payments were fabricated, and no posted journal was edited. The Finance owner must approve whether to create source subledger evidence, reclassify through a new approved journal, or formally accept these legacy differences. A separate prior receipt journal `95eec64e-12ad-4c1c-9f63-954e29382cb6` for INR 1,250.00 has a linked reversal `75268b11-1f55-4e8e-8379-c6530aa75931`; their net AR control effect is zero and both records remain. The customer/supplier advances remain in their separate mapped accounts as above.

## Browser and remaining work

Computer-use inventory found Chrome running but reported `Browsers: Error: The browser access host is unavailable` and exposed no controllable browser tabs. No browser login or AR/AP workflow is claimed. Therefore customer/supplier screens, statements, ageing, receipt/payment allocation and reversal, GL/Trial Balance, and reconciliation were not accepted in the browser.

The supplier detail API is displayed in the AP panel. Draft invoice line editing was not added because `SubledgerInvoiceLine.save()` explicitly rejects edits to line history even on unposted invoices, while deletion/recreation would remove that history. Safe support needs a versioned-line/audit design. Supporting-document upload remains blocked: Finance has no central secure DocumentFile service. The repository's HR file field uses a separate private HR path and authenticated HR download, while Insurance/Government Scheme contracts explicitly fail closed when the shared DocumentFile service is unavailable. Finance uploads were not introduced.

## Verification

- Django system check: passed, no issues.
- Migration drift: `makemigrations --check --dry-run --noinput` reported **No changes detected**; Django could not verify migration history because PostgreSQL authentication was unavailable in this checkout.
- Ruff on Finance implementation and tests: passed. Full backend Ruff reports two existing import-order issues in `apps/iam/urls.py` and `apps/iam/views.py`.
- ESLint on changed Finance frontend files: passed. Full frontend ESLint is blocked by an existing unused `error` in `src/features/iam/PortalLogin.tsx`; six warnings also remain in unrelated files.
- Prettier on changed Finance frontend files: passed. Full frontend Prettier check reports formatting issues in 145 files across the repository.
- Production frontend build: passed (1,707 modules); Vite reports the existing large-chunk warning for the 1,474.72 kB JS bundle.
- `git diff --check`: passed.
- Current PostgreSQL test rerun: blocked at connection setup; no assertions ran (34 setup errors).

## Changed files in this pass

- `backend/apps/finance/management/commands/seed_finance_demo.py`
- `backend/apps/finance/tests.py`
- `docs/finance/FIN_AR_AP_TEST_REPORT.md`
- `docs/fr-finance-demo.md`

The existing dirty work and untracked migrations through `0009_invoice_lines` remain preserved. No branch changes, commit, push, reset, clean, stash, or Phase 4 work was performed.
