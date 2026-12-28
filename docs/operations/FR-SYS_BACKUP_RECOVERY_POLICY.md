# FR-SYS Backup and Recovery Policy (Proposed)

**Status: proposed; owner and security approval required.** This document does not authorize a backup, restore, provider change, or production data operation.

## Scope and ownership

The proposed scope covers the PostgreSQL database, private clinical documents, uploaded files, reports/attachments, recovery configuration, deployment metadata, and schema/migration state needed to rebuild the application. The backup owner schedules and verifies backups; the recovery owner executes an approved isolated recovery; the data owner approves recovery points; Security approves access, encryption, and evidence retention.

The existing FR-SYS service fails closed unless an explicit storage alias, protected encryption key, document sources, PostgreSQL tools, and database configuration are provided. Encryption in transit and at rest, restricted storage access, key ownership, credential protection, access logging, and retention/deletion rules must be approved by the owner. Neon-managed recovery may supplement but does not automatically satisfy file backup, independent-copy, verification, or hospital retention requirements.

## Preliminary objectives (not approved)

| Service | Proposed RPO | Proposed RTO | Dependencies |
| --- | --- | --- | --- |
| Critical clinical/transactional database | 15 minutes | 2 hours | Managed PITR, staffed recovery operator, isolated target |
| Private clinical files/documents | 1 hour | 4 hours | Complete object inventory, independent storage, restore validation |
| Application configuration | 24 hours | 4 hours | Versioned deployment/configuration without secrets |
| Noncritical reports/derived data | 24 hours | 8 hours | Rebuildable reports and scheduled verification |

Targets require owner approval and may have cost, staffing, and platform limitations.

## Verification

Operators must separately record artifact existence, checksum/HMAC and archive integrity, schema/migration compatibility, file completeness, encryption/retention checks, and an isolated restore result. A created artifact is not evidence of a successful restore.
