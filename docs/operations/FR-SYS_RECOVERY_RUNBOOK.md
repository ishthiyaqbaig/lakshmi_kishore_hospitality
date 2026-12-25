# FR-SYS Isolated Recovery Runbook

**Status: proposed; never run against the shared Neon database.**

1. Record the incident, requester, data-owner and Security approvals, target environment, backup identifier, recovery point, expected loss/downtime, rollback plan, and evidence owner.
2. Select only a verified backup and an allowlisted target marked `isolated`, `sandbox`, `test`, or `ci`. Confirm the target database and document storage cannot resolve to production or the shared database.
3. Prepare isolated credentials, network restrictions, private storage, application configuration, and disabled external communication/integration dispatch.
4. Restore PostgreSQL and private documents into the isolated target. Assess migration compatibility before applying migrations.
5. Validate authentication, referential integrity, audit append-only history, clinical records, Inventory/Procurement reconciliation, financial consistency, notification safety, and file checksums.
6. Measure recovery time and record all commands/results without secrets or patient payloads. Obtain owner sign-off or record the failure and rollback.
7. Securely dispose of temporary recovery resources and retain the recovery report according to the approved retention policy.

No step authorizes overwriting production or sending real SMS, WhatsApp, email, or domain integrations.
