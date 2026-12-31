# FIN-022 implementation report

Added clarification and revocation to the existing policy decision endpoint. Migration 0039 extends the PostgreSQL insert guard and preserves existing policy history. The hospital row lock serializes decisions and the service checks for newer versions before approval or activation.

**Hospital status:** BLOCKED — PENDING FINANCE OWNER APPROVAL.

Finance Policies shows the current review, owner approval, or activation step and displays API validation errors. A replacement proposal copies the previous terms into a new version and requires a fresh approval reference.

Finance regression fixtures now include synthetic policy release evidence and use the voucher approval and posting services to create journal-backed receipts. These fixtures are local to the test suite. Review assignment, governed delegation and wider policy integration remain open.
