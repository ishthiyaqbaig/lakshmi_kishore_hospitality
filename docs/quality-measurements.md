# Quality measurements and configurable targets

Implemented as real React/Django/PostgreSQL functionality. No built-in clinical thresholds, target policies or approved clinical values are supplied.

## Configuration and evidence

- A definition belongs to a hospital and department and has a code, name, collection-method description, unit and target type: none, minimum, maximum or range. Bounds are decimal values (18 digits, 4 decimal places).
- Reconfiguration creates a new immutable version. Previous definitions and their evidence remain available. Measurements explicitly reference their definition version; revisions never rewrite historical values or bounds.
- Recording captures date, value, notes and actor. Future dates are rejected. Correction requires a reason and the same definition/date, creates a new row and excludes the superseded value from trends/counts while retaining both rows.
- A nonsynthetic target starts as draft and has no target assessment. An authorized, different reviewer may approve that exact version with a real approval-document reference and rationale. The software records the decision; it does not validate the external document or imply clinical suitability. No approval fixtures are created.
- Synthetic configuration is visibly labelled and can never be clinically approved through this API. Preview settings force every new definition to synthetic regardless of client input. Synthetic classification is retained across revisions. Its comparisons are labelled illustrative only.
- Mutations require a stable Idempotency-Key and create Quality status history plus canonical audit events. Models block ordinary updates and deletes. Database-level access remains an administrative boundary.

## API and access

GET /api/v1/quality/measurements/ accepts date_from, date_to, department_id. Default dates cover the last 30 days in the application timezone; maximum range is 367 days. It returns authorized definitions, target status, entry evidence, current counts and per-action capabilities. No aggregate is fabricated.

POST to the same endpoint uses operation configure, record or approve. Serializer fields are defined in backend/apps/quality/measurements.py. The existing IAM workspace/grant checks and FR-QLT measurement permissions apply: view, configure, create, approve. All object reads/writes enforce hospital/department scope. A separate migration registers these permissions but grants no new production access; existing IAM administration must explicitly assign the relevant scoped permissions. Only the isolated seed grants its synthetic accounts access.

The React Measurements section provides department/date filters retained in the URL, configuration/revision forms, entry/correction forms, approval-reference entry, numeric evidence tables and actual date-scaled trends. Overview now reports available/unconfigured/restricted rather than an unconditional unavailable placeholder.

## Isolated preview

Use docker-compose.quality-preview.yml only. Verify effective connection first with seed_quality_preview --verify-only. Apply quality migrations, then run seed_quality_measurements. That command rejects other settings/databases, creates five deterministic synthetic definitions and 40 observations relative to first execution, and retains existing evidence on repeat runs. Reruns refresh the persisted-derived manifest without shifting original dates. Permissions: quality.preview and quality.verifier have hospital measurement actions; quality.department has department view only.

Fixtures use arbitrary demo units, not patient information or clinical policies. Types cover minimum, maximum, range and no target. There are zero approvals. MEASUREMENTS.md and measurements-manifest.json under docs/quality-preview contain current date-window counts and exact persisted values.

Focused validation: Quality TypeScript compilation; Django system/migration checks; check_quality_measurements_preview authenticates through normal APIs and tests scope, invalid configuration, idempotency, versioning, corrections and synthetic approval refusal. The write diagnostics use normal-auth Django requests inside an explicit rollback on the isolated preview database; the live HTTP reads hit its running backend. No regression database, shared Neon or full regression suite is used. Positive real-target approval is deliberately not exercised with synthetic preview targets. Interactive acceptance remains pending.
