# Finance Security Review

**Date:** 2026-12-18
**Review type:** Static source review plus focused Finance tests on isolated PostgreSQL.
**Result:** **PARTIAL — NOT SECURITY ACCEPTED**

## Controls observed in source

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
