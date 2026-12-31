# FIN-005 Cross-Module Contract Audit

## Executive finding

The Procurement-to-Finance path has two distinct interfaces: a shared-database AP handoff that Finance can import through its API, and a Procurement outbox event named `procurement.ap_invoice_ready.v1`. The direct Finance import path exists in source. The outbox event has no registered dispatcher/Finance event consumer, no dedicated JSON schema, and does not carry hospital or currency fields. It should not be described as an operational event-driven Finance consumer.

The global configuration `procurement.approved_finance_contract` is read only by the Procurement acknowledgement function in current application source. No application API or approval workflow writes or approves it. `SystemConfiguration` is a global singleton by key and has no hospital FK or approval actor/state. Whether that is intended global governance or an incomplete hospital-specific contract design is an owner decision; no scope was added here.

One independent tenant isolation defect was corrected: Finance and the pending handoff helper previously treated `hospital_id IS NULL` as visible to every hospital. Those paths now require an exact hospital match, and the regression test has since passed against a disposable local PostgreSQL database.

## A. Contract ownership and configuration

### Current model and code paths

`SystemConfiguration` is defined in `backend/apps/administration/models.py`. It has a unique `config_key`, JSON `config_value`, description, active/effective dates, version and inherited `created_by_id`, `updated_by_id` and `is_active`. It has no hospital FK, `approved_by`, `approved_at`, approval state, or append-only approval history.

Repository-wide search found these application-code references to the exact key:

| Operation | Current path | Finding |
|---|---|---|
| Read and validate | `backend/apps/procurement/contracts.py`, `acknowledge_ap_posting_contract` | The only direct application reader found. It selects an active, currently effective row and requires a JSON object with truthy `contract_approved`. |
| Write/update | None found for this key | There is no dedicated API, serializer, view, admin workflow, service or seed operation for this key. Other application code and tests can write `SystemConfiguration` generally, but no contract-specific controlled writer exists. |
| Approve | None found for this key | No contract approval endpoint or approval model/state was found. `contract_approved` is a JSON boolean read by the gate, not an approval record with an approver identity. |
| Record usage | `backend/apps/procurement/contracts.py` | Successful acknowledgement records the handoff posting reference/audit after the gate; this does not audit who approved or changed the config value. |

The inherited attribution UUIDs can say who created/last updated the row if callers populate them. They do not establish Finance owner authorization, provide an approval trail, or enforce separation of duties. No active approved production configuration was inspected or inferred.

### Scope and implications

Because `config_key` is globally unique and the model has no hospital field, only one configuration value can exist for this key across the application database. If the key is intended to represent a platform-wide integration contract, activation has global effect: one boolean can authorize acknowledgements for handoffs from all hospitals. If hospitals need different approvals, the current schema and gate cannot represent or enforce that. There is no “configuration belongs to another hospital” row to test because hospital ownership is not represented.

This is a governance and isolation boundary, but the source alone does not establish whether global scope is incorrect. The current fail-closed behavior is retained.

### Technical options, pending owner decision

1. **Keep global scope:** define a versioned contract schema and a restricted approval workflow with named Procurement and Finance approvers, audit history, activation/effective dates and validation. Explicitly document that approval applies to all hospitals.
2. **Make approval hospital-specific:** introduce a hospital-scoped contract registry with an approved version, approver, approval timestamp and effective interval; enforce exact hospital match at acknowledgement. This requires owner approval of the scope and a migration/API design.
3. **Keep the contract inactive until a consumer is approved:** maintain fail-closed behavior and avoid writing an approval configuration through ad hoc DB changes.

These are alternatives, not a selected hospital policy.

## B. Procurement-to-Finance interface and event contract

### Handoff record and direct import

Procurement persists an `AccountsPayableHandoff` row and Finance exposes it through the Finance subledger API. `FinanceSubledgerView` lists pending rows by exact hospital ID. The import service locks the handoff, requires it to be pending and exact-match, validates supplier activity, positive net amount and due date, then creates a Finance payable with `source_system="FR-PRO"` and `source_reference=str(handoff.id)`. It writes an audit event. The AP lifecycle subsequently requires submit, separate approval and mapped posting. Posting and Procurement acknowledgement occur under the Finance view transaction boundary; a failed contract acknowledgement rolls the posting transaction back.

| Element | Current implementation |
|---|---|
| Source reference | Handoff UUID is the Finance payable `source_reference`; Procurement invoice and handoff also have direct FK links. |
| Duplicate handoff | Supplier invoice has a one-to-one handoff; creation locks the invoice/order and checks existing handoff; the handoff API requires an idempotency key. |
| Duplicate import | Finance locks the handoff and returns an existing payable found by `(hospital, source_system="FR-PRO", source_reference=handoff UUID)`. The payable table has a supplier/invoice uniqueness constraint, but no separate unique DB constraint on the source-reference tuple; serialization currently relies on the handoff row lock plus application lookup. |
| Duplicate post | Finance invoice/journal link and post path prevent another journal on replay; existing test source asserts a post replay leaves the journal count unchanged. |
| Import failure | Missing/non-pending or other-hospital handoff returns not found; mismatch/inactive supplier/invalid due date or amount validation blocks import; no GL journal is created by import. |
| Contract failure | Acknowledgement returns HTTP 424 `PROCUREMENT_FINANCE_CONTRACT_UNAVAILABLE` if no active effective approved config exists. A posted handoff replay returns 409. |

### Outbox event

Procurement creates `IntegrationOutbox` in the same transaction and schedules dispatch after commit. `event_type` is `procurement.ap_invoice_ready.v1`; `schema_version` is set to 1 in the outbox row. `aggregate_type` is `AccountsPayableHandoff`; `aggregate_id` is the handoff UUID.

The payload currently contains:

| Field | Payload representation |
|---|---|
| `event_id` | UUID string; also stored as unique outbox `event_id` |
| `handoff_id`, `handoff_number` | UUID string and string |
| `supplier_id`, `purchase_order_id`, `supplier_invoice_id` | UUID strings |
| `invoice_number` | String |
| `gross_invoice_amount`, `return_credit_amount`, `net_payable_amount` | Decimal strings |
| `status` | Handoff status string |
| `occurred_at` | ISO timestamp string |

### Contract mismatches and retry behavior

- No `contracts/events/procurement.ap_invoice_ready.v1.schema.json` exists. `schema_version=1` is stored, but payload type/required-field compatibility is not enforced by a schema validator.
- `hospital_id` is absent from the outbox payload, though it exists on the handoff row and is necessary to scope a separate consumer safely.
- Currency is absent from each handoff and outbox payload. `get_ap_pending_handoffs_contract()` returns a top-level `currency: "INR"`, and Finance import text labels amounts INR, but this value is not part of the event payload. This assumes INR in consumer presentation/handling rather than carrying currency with each amount.
- The Finance importer is not an event consumer. `SUPPORTED_OUTBOX_EVENT_TYPES` in `backend/apps/integration/services.py` has no `procurement.ap_invoice_ready.v1` registration. When Procurement schedules this row, dispatcher lookup logs “No outbox dispatcher registered” and returns false. The durable outbox row remains pending; no Finance inbox dedupe, event retry, rejection or acknowledgement path consumes it.
- Direct Finance import currently queries the handoff table, so direct API operation does not depend on event dispatch. This is a shared-database integration, not asynchronous event-driven delivery.
- The event row has a unique event UUID, while handoff one-to-one and locks prevent duplicate business handoffs. There is no Procurement AP consumer to test replayed event delivery. Finance direct import replay is protected by the handoff lock and source-reference lookup.
- If an event consumer is later approved, owner decisions are needed for payload schema/version governance, hospital and currency fields, inbox idempotency, retry/dead-letter behavior, acknowledgement semantics and compatibility. No event contract was changed here.

## C. Contract gate behavior

`acknowledge_ap_posting_contract()` filters by the unique config key, `is_active`, `effective_from <= now`, and `effective_to IS NULL OR effective_to > now`. It fails closed with HTTP 424 if the row is absent, inactive/ineffective, JSON is not an object, or `contract_approved` is missing/false. It then requires an active actor, a nonblank Finance reference and a handoff that is not already posted.

It does **not** validate a formal JSON schema or other required contract fields beyond `contract_approved`, because no such schema was found. It cannot test hospital ownership because `SystemConfiguration` has no hospital field. A true boolean with undocumented extra/missing contract details is accepted by current code; the owners must define those fields before validation can be expanded.

## D. Migration audit

### Graph and order

Both migrations are on separate branches rooted through the Finance migration history and merge later:

- `0021_financeexpenseapprovalattempt_and_more` depends on `0020_finance_system_posting_sources`.
- `0019_expense_submission_approval_foundation` depends on `0018_finance_petty_cash_funds` and IAM/Administration predecessors.
- The disk-only `MigrationLoader` plan to Finance migration `0026_normalize_petty_cash_account_constraint` orders **0021 before 0019**. The 0021 branch adds `settlement_method` and `ck_fin_exp_settlement_method`; the later 0019 branch attempted to add the same objects, matching the reported duplicate-column failure.

### Schema-aware behavior now in source

Both migration files wrap the duplicate AddField and AddConstraint operations in `make_compatible()`:

- `AddFieldIfMissing` checks whether the table/column exists. If present, it checks that the PostgreSQL introspected field type matches the expected field type; incompatible types raise instead of being ignored.
- `AddConstraintIfMissing` checks whether a constraint with the same name exists. If present, it currently skips without comparing the existing constraint definition to the expected check expression.
- On a fresh forward migration, whichever branch first runs creates the field and constraint; the later branch should skip them. On an existing compatible schema, the existing field/type and constraint name should be reused. This is source-level reasoning only.
- A same-named but semantically different check constraint would currently be accepted by name alone. That is a migration helper limitation and a remaining integrity risk; validating definitions needs a database-backed regression test before changing the shared helper.
- The custom operations inherit normal backwards behavior. Since both migration branches record the same schema object, reversing the graph may attempt to remove the same column/constraint twice. Reverse migration safety is not established and was not tested. Do not roll these migrations back as a remediation.

The first isolated PostgreSQL runs exposed two further parallel-branch collisions: a duplicate `uq_fin_exp_hospital_reference` constraint and a duplicate `cash_account_id` column on `fin_petty_cash_funds`. Migrations `0019`, `0021`, and `0020` were updated to reuse compatible existing schema objects; `0020` also avoids replacing the newer custodian guard installed by the other branch. After these corrections, the full forward migration graph completed on a fresh UTF-8 PostgreSQL 18 cluster as part of Django's test database setup. An already-compatible pre-existing schema and reverse migrations remain unverified.

## Source files inspected and changed

### Inspected

- `backend/apps/administration/models.py` — `SystemConfiguration` definition.
- `backend/apps/procurement/contracts.py` — pending handoff projection and approval-gated acknowledgement.
- `backend/apps/procurement/models.py` — supplier invoice/handoff constraints and hospital field.
- `backend/apps/procurement/services.py` — match, handoff, outbox creation and dispatch scheduling.
- `backend/apps/procurement/views.py`, `serializers.py`, `urls.py` — invoice and handoff API authorization/routing.
- `backend/apps/finance/services.py`, `views.py`, `models.py`, `urls.py` — AP import, route scope, mapping/post and payable constraints.
- `backend/apps/integration/models.py`, `services.py` — outbox schema and registered event dispatchers.
- `backend/apps/finance/migration_compat.py` and the two Finance migrations above.
- Existing Procurement and Finance tests, `contracts/events/`, and related Finance integration documents.

### Changed

- `backend/apps/finance/views.py` — pending handoff list now filters by exact hospital ID; no null-hospital handoff is exposed.
- `backend/apps/finance/services.py` — AP import now requires exact handoff hospital ID.
- `backend/apps/procurement/contracts.py` — hospital-scoped pending handoff projection now requires exact hospital ID.
- `backend/apps/finance/tests.py` — added `test_unscoped_procurement_ap_handoff_is_not_visible_or_importable` for API listing, contract projection and import denial.
- `docs/finance/FIN_005_CROSS_MODULE_CONTRACT_AUDIT.md` — this audit.

Existing uncommitted work was preserved. Shared Neon and production databases were not accessed or modified. Nothing was staged, committed or pushed.

## Checks and runtime limits

- Ruff on changed Python files: passed.
- Python `compileall` on changed files: passed.
- Django `manage.py check` under strict isolated test settings: passed.
- Disk-only Django migration plan inspection: passed; order recorded above.
- PostgreSQL-backed regression tests: 5 collected, 5 passed, 0 failed, 0 errors, 0 skipped on a fresh disposable PostgreSQL 18 cluster. This includes matching, GRN/AP handoff, concurrent quantity protection, AP posting/allocation, and null-hospital handoff isolation. Django migration setup completed before test execution.
- The test cluster was bound to loopback, used the dedicated `nextcare_test` database, then was stopped and its unique temporary directory removed. Shared Neon and production were not contacted.
- No shared Neon access, migration, synthetic DB write or production test was performed.

## Owner decisions required

1. Is the Finance consumer contract global to the platform, or hospital-specific?
2. Who are the authorized Procurement and Finance approvers, and what auditable approval/version data is required?
3. What is the approved event schema and compatibility/versioning process?
4. Must each event carry hospital ID and currency, and which owner defines their canonical values?
5. Is the event-driven consumer intended now, or should the direct shared-database import remain the accepted integration? If enabled, specify retry, inbox idempotency, dead-letter and acknowledgement behavior.
6. Confirm accounting recognition, mappings, tax/discount treatment and write/approval authorities before production posting.

## Recommended next engineering actions

1. Keep the global gate fail-closed; do not create or approve its configuration until owners decide scope and approval ownership.
2. Once isolated PostgreSQL is available, execute the new null-handoff isolation regression plus exact-match, duplicate, concurrent handoff/import, balanced posting, replay, missing mapping, closed period, unauthorized approval and contract-gate tests.
3. Add a PostgreSQL migration regression that exercises both branch orders on a fresh schema and a schema with the compatible column/constraint already present. Add a same-name/wrong-definition constraint case before changing `AddConstraintIfMissing` semantics.
4. Obtain the contract ownership decision. If hospital-specific, design a scoped registry and migration only after approval; if global, add an auditable, restricted contract approval workflow.
5. Treat the outbox event as durable-but-unconsumed until a versioned schema and approved consumer are registered. Do not advertise asynchronous delivery as active.

## Acceptance state

| Category | State |
|---|---|
| Source verified | **Yes, with the null-hospital isolation correction and regression test present** |
| Database verified | **Yes, fresh isolated PostgreSQL migration and five targeted database-backed tests** |
| Policy approved | **No evidence; scope, ownership and accounting decisions remain pending** |
| Production accepted | **No** |
