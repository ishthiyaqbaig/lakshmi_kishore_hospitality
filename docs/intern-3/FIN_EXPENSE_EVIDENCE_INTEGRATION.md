# Finance Expense Supporting Evidence

## Implemented contract

- `GET /api/v1/finance/expenses/{expense_id}/evidence/` lists hospital-scoped evidence and requires `FR-FIN:expense_evidence:view`.
- `POST` on that route accepts multipart `file`, required `document_reference`, and required `evidence_type`; it requires `FR-FIN:expense_evidence:create`.
- Evidence kinds are constrained by the expense type: vendor (supplier invoice/bill), employee (receipt or claim details), petty cash (receipt or exception justification), recurring (period invoice), advance (approved request or settlement), emergency (emergency evidence).
- This typed upload classification does not establish evidence sufficiency or submission requirements. New drafts require an expense type; existing legacy drafts remain readable and editable without an inferred type. A type is required before evidence upload.
- `GET /api/v1/finance/expense-evidence/{evidence_id}/download/` requires `expense_evidence:view` and serves only files marked safe after scanning.
- PDF, PNG, JPEG and DOCX files are accepted up to 10 MB. Extension, content type and file signature are checked; SHA-256, sanitized original filename, MIME type, byte count, reference, uploader and timestamps are retained.
- Files are stored under a private Finance expense path, created in quarantine, and queued for the configured Finance attachment scanner. Missing or failing scanners leave files quarantined and unavailable for download.
- Evidence is append-only. Corrections require another upload; prior files, references and audit events remain available. Downloads are audited and use `nosniff` and `private, no-store` response headers.
- Dedicated `expense_evidence:view` and `expense_evidence:create` IAM catalog entries are registered by IAM migration 0004 and the development seeder. Role grants remain explicit.

## Workflow boundary

Evidence is not validated against required evidence multiplicity at submission because no submit action exists. Approval, reimbursement, evidence replacement after approval, retention and deletion policies remain inactive.

## Migration and verification

- Finance migration `0016_finance_expense_evidence.py` creates protected evidence metadata and database guards; `0017_finance_expense_types.py` adds typed expense and evidence fields.
- Database-backed API, storage, scan and trigger tests require PostgreSQL. The current local Python environment lacks `celery`, so Django management commands and backend tests could not run here.
- Evidence remains quarantined until the configured scanner runs successfully. Runtime storage privacy and scanner deployment require environment verification before release.
