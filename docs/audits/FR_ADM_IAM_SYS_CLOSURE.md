# FR-ADM, FR-IAM and FR-SYS verification and gap closure

## Outcome

The 36 requirements were reviewed in the existing implementation. The work closes specific defects and connects several existing workflows. **The three modules are not fully complete.** The [36-row register](FR_ADM_IAM_SYS_GAP_REGISTER.md) records evidence, corrections, remaining gaps and focused test coverage.

The verified integration baseline was 9d0d6d5745c737e9190708fac9cd75d50e89b9ad. The latest default branch was fetched at 809e0acb051cae81248c3cc1f370bc467dc4c820 and was already an ancestor of that baseline. Work was kept on feat/adm-iam-sys-gap-closure.

## Initial assessment

| Module | Initial classification | Current result |
|---|---|---|
| FR-ADM | 6 partial, 2 defective, 2 not implemented | 8 partial, 2 not implemented |
| FR-IAM | 9 partial, 1 defective, 1 disconnected, 1 not implemented | 12 partial |
| FR-SYS | 9 partial, 3 backend only, 2 not implemented | 14 partial |

These are conservative requirement-level classifications. A passing focused test does not establish all the cross-module, authorization or production-policy conditions in a requirement. No requirement is marked complete without that evidence.

## Corrections

### Administration
- Added timezone read/update, IANA validation and profile audit snapshots.
- Scoped departments and service catalog operations to the active hospital. Department deactivation rejects active wards, doctor schedules and role assignments.
- Protected effective tariff versions from edits and rejected overlapping periods under a service lock. Revisions remain the supported way to change effective prices.
- Corrected the seven Administration TypeScript diagnostics using the actual contracts. Corrected the one unused Procurement import.

### Identity and access
- Connected the existing Break Glass policy panel and corrected its API contract and defaults.
- Added encrypted TOTP enrollment, bounded verification, replay prevention, single-use recovery codes, login challenges and a separately authorized, recently MFA-authenticated administrator reset.
- Added possession verification for recovery channels, bounded requests and attempts, single-use reset and session revocation. Password-change notifications use configured delivery only.
- Added source throttling, bounded account lockout, an audited administrator unlock, and hospital-scoped user and role-department access.
- Existing sessions continue to use the canonical authentication and grant checks. A revoked grant now fails authentication with 401.

### System administration
- Connected the existing backup, verification, schedule and controlled-restore controls. Independent approval and isolated target restrictions remain in the canonical services.
- Added authorized health probes and explicit unknown/unconfigured states.
- Added an allowlisted, non-secret operational notice with versioned changes, audit history and rollback. The authenticated application shell consumes the notice.
- Added sanitized operational failure records for API exceptions and Celery task failures. The audit ledger does not store exception messages or request bodies for these events.

## Remaining software gaps

- ADM-03: department closure rules and existing appointment handling need a defined, integrated scheduling workflow. Attendance holidays alone do not establish clinical closures.
- ADM-04 and ADM-09: active ward protection is in place. Verify occupied room/bed deactivation and other master-specific dependencies in the canonical bed workflows.
- ADM-06: the existing atomic numbering service remains. Full document-consumer coverage and reset restrictions were not established in this focused run.
- ADM-07 and ADM-08: managed branding assets and versioned prescription, invoice and report templates with finalized-document snapshots remain unimplemented.
- ADM-10: existing Finance and Procurement approval mechanisms remain canonical. Department-wide policy consumption was not established; no competing engine was introduced.
- IAM-02 and IAM-05: role delegation policy and invitation-based enrollment need further verification. IAM-06 and IAM-07 require domain-by-domain department, patient and export isolation verification.
- IAM-11 and SYS-02 through SYS-07: existing audit events and filters remain in use. Complete producer coverage, hospital-scoped audit visibility, secure exports and before/after records remain to be verified.
- SYS-08 and SYS-13: worker and integration coverage is incomplete. Health does not claim a worker is healthy without a response. Notification provider and scheduled-task health need further integration.
- SYS-10 through SYS-12: deployment-specific file coverage, retention and isolated restore exercises still require environment verification.

## Production configuration and governance

- Configure a protected Fernet key in NEXTCARE_MFA_ENCRYPTION_KEY. Define secure key rotation and recovery procedures before enrolling users.
- Privileged MFA enforcement is disabled by default. Establish approved enrollment and supervised recovery procedures before enabling NEXTCARE_MFA_ENFORCE_PRIVILEGED. Enabling it for accounts without enrolled factors prevents login.
- Recovery email and SMS require approved delivery adapters and verified user channels. Configure the security notification sender for mobile-only recovery.
- Source limits require a reliable shared Redis cache and a trusted proxy configuration that supplies the actual client address in REMOTE_ADDR.
- Assign the new FR-SYS audit configure permission through authorized IAM administration. The migration creates the permission without granting it to existing roles.
- Backup execution requires the existing encrypted storage, database allowlists, document sources and worker configuration. No shared backup or restore was executed.
- Clinical governance approval remains necessary for Break Glass activation. Policy settings in this work do not establish clinical approval.

## Verification

- Django system check passed.
- Migration model consistency passed. Migrations were tested against the dedicated PostgreSQL environment only.
- Final focused suite passed 28 tests. It covered five new IAM tests, the existing password-reset test, nine Break Glass tests, one new Administration scope/tariff test, the hospital-profile test, one new configuration test and ten existing backup tests.
- TypeScript diagnostics decreased from 168 to 160. The seven Administration and one Procurement errors were corrected. Comparing normalized diagnostics with the baseline found no new errors.
- The remaining diagnostics are Finance 38, Insurance 34, OPD 58, Pharmacy 12 and Queue 18. See [exact diagnostics](FR_ADM_IAM_SYS_TYPESCRIPT_DIAGNOSTICS.txt). Production build remains blocked by these existing external errors.
- No formal visual acceptance or consolidated regression was run. No shared Neon access, push or merge occurred.

## Local commits

- 899b1f2 Correct hospital master scope and tariff safeguards
- 94514ed Add scoped IAM recovery MFA and login protections
- ceb79b9 Connect system operations health configuration and backup controls
- The documentation commit contains this report, the register and the exact diagnostics.

Review the remaining gaps before marking any module complete.
