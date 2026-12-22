# Finance Security Review

**Date:** 2026-12-19 (current source inspection supplement)
**Review type:** Static source review plus focused Finance tests on isolated PostgreSQL.
**Result:** **PARTIAL — NOT SECURITY ACCEPTED**

## Controls observed in source

### Current inspection supplement

At HEAD `ad5a9ed`, Finance views inherit authentication and Finance workspace permission enforcement from `FinanceScopedView`; individual actions declare more granular permissions, and query/service paths scope data to the active hospital. Journal submit/approve/reject/post/reversal services use row locks/transactions and record audit events. Database triggers cover journal state, account and cost-centre scope, bank history, and attachment immutability. Existing tests cover representative API permission, tenant-isolation, direct-SQL and lifecycle paths; complete role/grant and concurrent-operation matrices remain unverified. Attachments remain quarantined when no scanner is configured. The detailed current gap inventory is in [`FIN_CODE_LEVEL_INSPECTION_REPORT.md`](../intern-3/FIN_CODE_LEVEL_INSPECTION_REPORT.md).

| Control | Static evidence | Runtime status |
|---|---|---|
| Authentication / Finance workspace | `FinanceScopedView` uses `IsAuthenticated`, `PortalPermission`, and Finance workspace scope. | Not tested. |
| Action permissions | Finance views declare per-method view/configure/create/submit/approve/reject/release/reverse/export actions. | IAM role assignment/effective permission behavior not tested. |
| Hospital filtering | List/detail views and services filter through active-grant hospital ID; serializers validate parent/account/department hospital ownership. | Selected direct database scope regressions passed. Full cross-hospital API permission matrix not run. |
| Maker-checker | Services reject self-approval/self-rejection using creator/submitter checks; posting is action-permission gated. | Focused Finance service tests passed; complete live API permission matrix and configured role grants remain unverified. |
| Atomic lifecycle writes | Journal, fiscal period, bank import, match and reconcile services use transactions and row locks. | Focused workflow tests passed; concurrency stress and rollback-on-audit-failure remain untested. |
| Audit | Sensitive Finance actions call `record_audit_event`; audit history view filters Finance resources to the hospital. | Finance tests exercised audited workflows; full API scope and audit-failure matrix remain. |
| Monetary input | Decimal model fields and serializer/service validation are used; CSV parser rejects negative, non-finite and >2-decimal values and requires exactly one positive side. | Runtime validation not tested. |
| Upload handling | CSV input is size-limited to 5 MiB and 5,000 rows, UTF-8 decoded, header/date/amount checked; journal attachments validate signature, MIME, size and checksum. | Parser and attachment service/database tests passed; full authenticated multipart API and adversarial-file tests not run. |
| Posted journal integrity | Migration 0004 installs PostgreSQL row triggers for journal header/line lifecycle; later migrations add same-hospital references. | Covered direct-SQL and workflow trigger regressions passed in pytest's disposable PostgreSQL test DB; standalone rollback/concurrency tests remain. |
| Journal attachments | Random private storage paths, size/MIME/signature checks, SHA-256, quarantine state, configured scanner adapter, permission-gated hospital-scoped download, no public media route, append-only trigger. | Upload/quarantine/scan and DB append-only tests passed. Scanner is unconfigured by default, so files remain quarantined and downloads fail closed. Retention/storage policy remains pending. |
| Journal lifecycle | Model/trigger require draft insertion and protect submitted/approved/rejected/posted history from hard deletion. | Covered direct SQL/ORM tests passed; concurrency stress remains untested. |
| COA hierarchy/history | Model and migration trigger enforce same-hospital parent, cycle prevention, and used-account identity; hospital-row locking serializes hierarchy changes. | Covered Finance DB regression tests passed; full API permission matrix remains. |
| Cost-centre history | Model, serializer, and migration trigger freeze code/name after journal attribution. | Covered Finance DB regression tests passed; full API matrix remains. |
| Bank statement integrity | Migration 0008 adds DB scope, match, state, immutable reconciliation, and delete guards. | Covered Finance DB trigger tests passed, including reconciliation metadata immutability. |

## Findings

1. **Critical verification gap — PostgreSQL trigger protection is partially verified.** Covered Finance direct-SQL/ORM regressions passed on the disposable local PostgreSQL test database. Migration rollback guards, concurrency races and the full-project backend suite remain unverified.
2. **High verification/policy blocker — statement direction mapping is runtime tested but unapproved.** A configurable mapping defaults blank; service/UI/0009 trigger require the configured side and lock mapping after a line is matched or reconciled. It remains changeable after import while all lines are unmatched. The hospital CSV convention is still unknown. No production direction may be activated until owner approval.
3. **High verification gap — authorization and hospital isolation tests are not executed.** Source scoping is present, but there is no runtime evidence against foreign-hospital IDs or unauthorized API actions.
4. **High verification gap — IAM grants are not provisioned/verified.** New action keys are in the seed catalog, but `seed_demo` was not run, and production role grants are not verified. Hidden/disabled UI actions do not establish server-side authorization; runtime API permission checks remain required.
5. **Medium — CSV row-level deduplication is limited by the input contract.** Exact file replays are idempotent, and identical rows within one file are preserved. Without a guaranteed bank transaction ID, overlapping rows in different files cannot be safely deduplicated; operators may need to identify overlap before importing a different file.
6. **Medium — sensitive metadata handling needs production review.** Bank records store only masked references and no credentials/full account number; confirm API logging/audit snapshots do not capture uploaded file contents. Current audit calls record counts and IDs, not raw CSV contents.
7. **Medium — file upload limits and serialization need runtime verification.** The parser checks size after receiving the upload; upstream request-body limits, storage behavior and rejection paths have not been tested.

7. **Important boundary — privileged database operators can set transaction-local custom settings.** The system-posting and attachment-scan markers prevent client-supplied labels or ordinary SQL updates from authorizing those transitions; they do not defend against a person with arbitrary SQL access using the privileged application database role. Protect that role's credentials and do not expose direct DB access to application users.

## Not reviewed as runtime evidence

The 42-test Finance suite ran against pytest's generated disposable PostgreSQL database. The full backend run was interrupted in OPD before completion. No external security scan, full API authorization matrix, race/stress test, file-fuzz test, or production configuration inspection was executed. No credentials or database values were read or printed.

## Release status

Security review is **PARTIAL / NOT ACCEPTED**. Resolve the direction convention, complete isolated API authorization/concurrency tests, verify effective IAM grants, and review upload request limits before accepting FIN. Attachments remain inactive until an approved scanner adapter is configured; retention and at-rest storage policy remain open.
## Department report authorization continuation — 2026-12-19

- The new read-only route uses the existing `FinanceScopedView` permission enforcement and requires `FR-FIN:report:view`; it derives hospital scope from the active Finance grant and accepts no hospital identifier from the caller.
- Focused PostgreSQL API tests exercised an authenticated permitted user, an authenticated user without the required Finance permission, and cross-hospital data/department isolation through the real API. Both department-report tests passed. This does not replace a complete endpoint-by-endpoint permission matrix or concurrency/security acceptance.

## Payment and Contra Voucher Draft Capture (2026-12-19)

- Payment draft capture is implemented at `/api/v1/finance/payment-vouchers/` and `/api/v1/finance/payment-vouchers/{voucher_id}/`; Contra draft capture is implemented at `/api/v1/finance/contra-vouchers/` and `/api/v1/finance/contra-vouchers/{voucher_id}/`. List/create and detail/PATCH use existing Finance workspace grants, hospital scope, paginated listing, audit history, and create idempotency. OpenAPI paths and schemas are present.
- Both resources are DRAFT-only. Payment records capture payee, date, positive INR Decimal(18,2), optional active same-hospital Procurement Supplier and Finance cost centre, and an existing payroll-compatible mode descriptor. Contra records capture date, positive INR Decimal(18,2), and either both unassigned bank references or two distinct active same-hospital registered bank accounts. The latter do not create a cash account taxonomy or imply an executed bank transfer.
- Finance migration `0012_payment_contra_voucher_drafts.py` adds the tables, check constraints, indexes, protected foreign keys, and PostgreSQL guards against status/currency/lifecycle changes, deletion, and invalid cross-hospital references. It depends on Finance `0011_receipt_voucher_drafts` and Procurement `0003_purchasereturnline_inventory_batch_id_and_more`. Migration drift check found no model changes missing from migrations. The migration was exercised only through pytest migrations against the disposable loopback PostgreSQL test database; no shared database was accessed.
- Backend: `python -m pytest apps/finance/tests.py -k 'payment_voucher or contra_voucher or receipt_voucher' --basetemp 'C:\Users\black\AppData\Local\Temp\nextcare-finance-voucher-combined-20261219' --tb=short -q` from `backend`, using `..\.venv\Scripts\python.exe` and `config.settings.test` with `DATABASE_URL` targeting `127.0.0.1:55441`: **38 passed, 55 deselected in 545.46s**. Separate Contra run: **13 passed, 80 deselected in 302.62s**.
- Frontend: the four focused Payment, Contra, Receipt, and accounting workspace suites passed **19/19**. Scoped ESLint and Prettier passed. OpenAPI YAML parsed (754 paths). Django system check and `makemigrations finance --check --dry-run` passed; scoped Ruff passed using the repository `.venv`; `git diff --check` passed.
- No workflow for submit, approval, journal generation/posting, GL integration, payment execution, bank transfer, attachments, cash accounts, or policy-derived mappings was added. Finance remains PARTIAL and is not accepted/release-ready. Voucher numbering, approval/role matrix, payment policy, account taxonomy/mappings, period assignment, evidence/retention requirements, and eligible contra/payment classifications remain POLICY_PENDING.
- No dependencies were installed, no Git write operation was run, and no application runtime was started for this work. Preserve all existing user and developer changes.
