# FR-BBK blood request intake

Assigned doctors (`R-03`) can submit component requests from an in-progress OPD consultation via `/api/v1/blood-bank/encounters/{id}/requests/`. Patient and hospital are derived from the canonical encounter. A submission UUID is scoped to the clinician and encounter. A replay with the same payload returns the existing request (`200`), and reuse with a changed payload returns `409 IDEMPOTENCY_CONFLICT`. The encounter is locked (`SELECT ... FOR UPDATE`) during creation and the `bbk.request.created` audit event is committed with the request.

The Blood Bank queue (`/api/v1/blood-bank/requests/`) is read-only and supports `search`, `priority` (`routine` | `urgent`), and standard pagination (`page`, `page_size`). Access requires an active `blood-bank` workspace grant, an authorized role (`R-01` or `R-17`), and a hospital-scoped `FR-BBK:blood_request:view` binding. Grants with a linked department filter strictly to that department's active hospital; hospital-wide seeded grants (`department=None`) resolve the active hospital only when exactly one active hospital exists and fail closed (`403`) in multi-hospital deployments. Every intake record is shown as `pending_review`.

| Requirement | Current coverage |
|---|---|
| Clinical requests and history | OPD submission and encounter history, hospital-scoped Blood Bank queue (`search`, `priority`, pagination) |
| IPD and ER | Canonical modules and integration contracts are required (`FR-IPD`, `FR-ER`) |
| Donor registration, eligibility, collection and components | Donor identity and privacy policy, approved eligibility roles, collection and component data definitions are required (Transfusion governance / Blood bank lead) |
| Screening, compatibility, quarantine and release | Validated clinical rules and approved `FR-LAB` verification and result-reference contracts are required (Lab and transfusion governance) |
| Reservation, issue, return, discard and transfusion traceability | Approved component ledger, custody and storage policy, release authority and transfusion incident workflow are required (Transfusion & quality governance; `FR-MAT` fulfillment gate fails closed `424 BBK_FULFILLMENT_UNAVAILABLE`) |
| Billing | Approved source event and charge mapping are required (`FR-BIL`, Intern 3) |

Apply the Blood Bank migration (`0001_initial`) to an authorized development database with the normal Django migration command. Fulfillment workflows remain fail-closed pending the requirements above and PostgreSQL acceptance testing.
