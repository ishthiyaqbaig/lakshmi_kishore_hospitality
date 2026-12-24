# FR-FIN IAM & Finance Owner Decisions

**Status:** Decision defaults authorized by the user on 2026-12-22; implementation and release remain unauthorized. This disposition records conservative workflow and IAM decisions. It does not configure grants, approval authorities, financial amounts, statutory rules, mappings, or database state.

## Authorized decision disposition — 2026-12-22

The user authorized completion of the pending Finance and IAM owner decisions. The following decisions resolve the control design where a safe default can be selected without inventing financial or statutory values. They do not imply that any code, grant, seed, authority record, or policy configuration has been changed.

### IAM decisions

- **IAM-1 — Submitters:** Permit department submission only where the expense cost-centre department matches the submitter's effective department grant. Permit centralized Finance submission only through an explicitly hospital-scoped Finance permission. Do not treat a null department as hospital-wide authorization.
- **IAM-2/3 — Approvers:** Require both a stage-specific permission and an active named authority. Department authority must match the expense cost-centre department; Finance authority is hospital-wide. The creator may not approve their own expense. Department and Finance approvals must be performed by different people. No role-code allowlist is invented because the repository does not contain an approved role mapping.
- **IAM-4/5 — Stage and null scope:** Split Department and Finance approval permissions. A department-scoped permission cannot satisfy a hospital-scoped Finance check. A null requested department is hospital scope and must reject department-only grants. Missing or ambiguous scope fails closed.
- **IAM-6 — Draft access:** Use dedicated expense draft read/create/update permissions. Do not reuse journal-entry permissions for expense draft or history access. Keep read/history permission separate from mutation permission.
- **IAM-7 — Scope matrix:** Derive hospital from the active Finance workspace grant. Department submit/read/decision scope is limited to explicitly matching cost-centre departments. Finance approval and Finance historical-read scope require an explicit hospital-scoped permission. Department-unlinked expenses are not visible to department-scoped users. Policy and authority administration are hospital-scoped and separately permissioned.
- **IAM-8/9 — Grant lifecycle:** Finance nominates approvers; IAM authorizes and executes grant changes. Finance-stage approver grants and authority changes require independent Finance and IAM approval recorded before activation. Emergency revocation is immediate and audited. Review active Finance approver grants and authorities quarterly and on role/department change. Retain append-only change evidence under the hospital records-retention schedule; this decision does not invent a retention duration.

### Finance decisions

- **FIN-1/2 — Eligibility and independence:** Require stage-specific permission plus named authority; require separation from the creator and between Department and Finance approvers. Eligibility is not restricted to invented role codes. IAM and Finance must provision each named authority through the lifecycle above.
- **FIN-3/4 — Limits and aggregation:** Use per-expense limits only. No aggregate threshold is introduced. Authority records must have a positive maximum amount and an explicitly supplied currency/amount before activation. Since no approved values were supplied, no authority limits are seeded or activated; submissions requiring an unavailable approver/limit fail closed.
- **FIN-5 — Authority lifecycle:** Finance nominates; IAM authorizes and executes; a second independent approver from the other function reviews activation, limit changes and reactivation. Deactivation/revocation is immediate and audited. Quarterly review applies. The application currently lacks a complete dual-approval lifecycle, so authority administration must remain restricted until that control exists or an approved external process is evidenced.
- **FIN-6 — Evidence:** Keep the existing one-policy-per-hospital/category/evidence-type model for now; do not invent multiplicity or sufficiency rules. Submission requires an active applicable policy and evidence that passes configured validation/scanning. Missing policy, unknown compatibility or unsafe/unscanned evidence blocks submission. No category/subcategory precedence or type-specific evidence matrix is invented; those remain configuration inputs requiring Finance sign-off before affected expense types are enabled.
- **FIN-7/8/9 — Exceptions:** Reject unnecessary exceptions when evidence is already clean. Missing/unsafe evidence cannot be overridden through the current permission-only endpoint. Evidence exceptions are disabled until reason codes, a distinct named exception authority, independent approval, immutable decision history and review reporting are implemented and approved. A submitter cannot approve their own exception.
- **FIN-10/API-1 — Historical register:** Keep the actionable approval queue separate from read-only history. Provide a separate history route after authorization: hospital-wide all-status visibility only to an explicit hospital Finance history permission; department-scoped users see only records linked to their granted department; department-unlinked records are Finance-only. Use pagination (default 20, max 100) and filters for status, department, cost centre, creator, date range and search. Return only the proposed summary fields in the preceding API proposal and link to existing detail/history. Do not infer payment or posting state. This contract is approved as the target design; it is not implemented by this decision.

### Decisions that remain blocked on authoritative inputs

The design decisions above do not supply business values. These items remain **BLOCKED — INPUT REQUIRED**, and dependent configuration/reporting stays disabled or fail-closed:

- Finance must supply the per-expense authority limit schedule, currency, effective dates and escalation contacts before any approver authority can be activated.
- Finance must approve required evidence types and compatibility for each category/subcategory and expense type before enabling those submission paths.
- Finance must approve account taxonomy, source-to-ledger mappings, fiscal calendar, opening balances, bank statement debit/credit meaning, cash-flow classification, adjustment accounts/rules and reporting reconciliation basis.
- Finance and authorized legal/statutory representatives must provide jurisdiction, tax rates, basis, effective dates and mappings before tax reporting is enabled.
- Billing, Payments and Procurement owners must approve their source identifiers, event/API contracts, accounting treatment, correction/reversal and retry/idempotency semantics before Finance consumers or AP/AR posting are accepted.
- Records owner must provide the applicable retention schedule; this document does not set a statutory or records-retention duration.

No actual IAM grants, role bindings, departments, approver authorities, limits, evidence policies, mappings, migration state, or database records were inspected or changed. The document's earlier option lists and **PENDING OWNER APPROVAL** table below are superseded only for the design choices resolved above; the blocked values and implementation/configuration work remain outstanding.

## Requirements baseline and evidence boundary

Available repository references: `docs/finance/FIN_EXPENSE_SUBMISSION_APPROVAL.md`, `docs/finance/FIN_POLICY_DEPENDENCIES.md`, `docs/intern-3/FIN_EXPENSE_TYPE_SUBMISSION_PREPARATION.md`, `docs/intern-3/FIN_EXPENSE_EVIDENCE_INTEGRATION.md`, and `docs/intern-3/FIN_REQUIREMENT_TRACEABILITY.md`. Authoritative supplied files inspected on 2026-12-22: `C:\Users\black\Downloads\LAKSHMI KISHORE SUPER SPECIALITY HOSPITAL.docx` (§32), `C:\Users\black\Desktop\technext\NextCare Hospital Management & ERP.docx` (§4.3(G)), and `C:\Users\black\Downloads\NextCare_Intern_Task_Allocation_and_Module_Responsibilities (1).pdf` (Intern 3 and cross-module sections). `docs/fr-finance.md` contains an older statement that expense approval is unavailable, which conflicts with current source.

Permission catalog entries and seed definitions do not prove role grants. No database was accessed; no actual role bindings, active workspace grants, department assignments, approval-authority assignments or owner approvals are claimed.

## Current source-backed implementation

- IAM migration 0006 defines expense approval, authority, evidence-policy and evidence-exception permissions. Demo seed definitions include these permission keys; role bindings are a distinct configuration.
- Active workspace grants require valid active user-role, role and workspace state and a non-revoked, currently effective grant. PortalPermission resolves the session grant and checks RolePermission scope.
- Department decisions use the expense cost-centre department and a named Department authority with a maximum amount. Finance decisions follow Department approval and use a named hospital-wide Finance authority and maximum amount.
- Draft list/detail/create/edit reuse `journal_entry:view/create/update`. Approval/submit/reject have dedicated actions. Evidence and policy routes have dedicated permissions.
- Evidence policy is category-based. Submission requires configured policies and safe evidence unless a reasoned exception is used. The exception endpoint requires submit plus exception-approve permission; source test confirms an exception reason is accepted and retained even when required evidence is already clean.
- Approval history is on expense detail. Approved and rejected expense collection browsing is not available. Approval does not create a payment voucher or journal entry.

## IAM owner decisions

### IAM-1 — Submitter roles and scope
**Current:** Finance workspace grant + `expense_approval:submit`; no approved role list.  
**Risk:** Department versus hospital-wide submit scope is unresolved.  
**Options:** Department roles; hospital Finance roles; both by distinct bindings.  
**Trade-off:** Department scope narrows access; hospital scope supports central submission; both need explicit mapping.  
**Approval required:** Role codes, department/hospital scope, and whether cost-centre department must match the user’s grant. Finance confirms submitter classes.

### IAM-2 — Department approver eligibility
**Current:** Generic `expense_approval:approve` permission plus named active Department authority, matching department and amount limit. Authority assignment accepts active staff identities without role-class validation.  
**Risk:** Role eligibility and maker-checker criteria are not defined.  
**Options:** Role binding only; named authority only; require both.  
**Trade-off:** Requiring both gives dual controls but requires coordinated grant and authority administration.  
**Approval required:** Eligible roles, department scope, independence from creator, and whether both controls are mandatory.

### IAM-3 — Finance approver eligibility
**Current:** Generic approve permission plus named active Finance authority; Finance authority is hospital-wide.  
**Risk:** No Finance role class or independence policy is defined.  
**Options:** Designated Finance roles; named appointees; require both.  
**Trade-off:** Role constraints improve organizational consistency; named appointees are flexible but require regular review.  
**Approval required:** Eligible roles/persons, hospital scope, and maker-checker rules.

### IAM-4 — Hospital-level permission for Finance approval
**Current:** Finance authority checks are hospital-scoped. Permission check is shared across stages. A department-scoped permission can satisfy a permission check with `department_id=None` if the user’s role assignment has a department.  
**Risk:** IAM scope and named Finance authority scope can disagree.  
**Options:** Require hospital-scoped permission; allow department permission only alongside named Finance authority; split Department and Finance permissions.  
**Trade-off:** Hospital scope is clear; paired authority is flexible but harder to reason about; split permissions add catalog/UI/API work.  
**Approval required:** Finance stage permission model and whether separate resources/actions are required.

### IAM-5 — Null-department semantics
**Current:** `has_scoped_permission()` treats a non-null assigned department plus a null requested department as a successful department-scoped check.  
**Risk:** Null can mean hospital-wide action or missing context.  
**Options:** Deny department scope on null; preserve only for explicit allowlisted permissions; require an explicit scope mode.  
**Trade-off:** Deny-by-default is safer but may affect existing permissions; allowlisting preserves compatibility; explicit mode is clearer but broader IAM change.  
**Approval required:** Meaning of null and migration/compatibility policy.

### IAM-6 — Draft/detail permission reuse
**Current:** Draft list/detail uses `journal_entry:view`; create uses `journal_entry:create`; edit uses `journal_entry:update`.  
**Risk:** Journal grants may unintentionally expose expense drafts and approval history.  
**Options:** Keep/document reuse; add dedicated expense draft permissions; split history/read from edit/create.  
**Trade-off:** Reuse avoids catalog work but couples access; dedicated permissions improve least privilege but need migration, grant and UI changes.  
**Approval required:** IAM and Finance jointly accept reuse or choose dedicated permissions.

### IAM-7 — Scope matrix
**Current:** Hospital is resolved from the active Finance grant; department decisions use cost-centre department; Finance authority is hospital-wide; policy and authority configuration are hospital-scoped.  
**Risk:** Scope for creators, list/detail/history, policy configuration and authority administration is not approved as a complete matrix.  
**Options:** Approve per-operation hospital/department/self/named-authority matrix; or define role-specific matrices.  
**Trade-off:** Per-operation matrix is testable; role variants increase configuration combinations.  
**Approval required:** IAM approves each permission scope; Finance approves cross-department visibility.

### IAM-8/9 — Grant lifecycle and audit
**Current:** RolePermission has `created_by`; WorkspaceGrant has `approved_by`, effective dates and revocation. No Finance-specific grant owner/retention process is established.  
**Risk:** It is unclear who approves, executes, revokes, reviews or retains evidence of changes.  
**Options:** IAM-only; hospital IAM admin; dual IAM/Finance approval for Finance approver roles.  
**Trade-off:** Central control is simpler; dual approval adds segregation but requires process and evidence.  
**Approval required:** Approver/executor, emergency revocation, review cadence, required reason/before-after/scope evidence and retention reference.

## Finance owner decisions

### FIN-1/2 — Department and Finance approver eligibility
**Current:** Authority endpoint accepts any active staff identity; Finance stage is hospital-wide. No role class is enforced.  
**Options:** Approved role class; named appointees; role plus named assignment.  
**Trade-off:** Named appointees are flexible but need periodic access review; role constraints need authoritative role mapping.  
**Approval required:** Eligible roles/persons and separation-of-duties rules for each stage.

### FIN-3/4 — Limits and aggregation
**Current:** Positive `maximum_amount` per named stage authority. Submission requires sufficient active authority at both stages; decision checks the actor’s limit. Amount comparison is per expense; there is no aggregation. No limits are seeded.  
**Options:** Owner-supplied per-expense limits; aggregate by approved key/window; or per-expense authority plus separate aggregate control.  
**Trade-off:** Per-expense is current behavior. Aggregate controls need grouping, time window, duplicate relationship and concurrency definitions.  
**Approval required:** Currency, threshold schedule, escalation, effective dates, per-expense versus aggregate basis. No amounts are proposed here.

### FIN-5 — Authority assignment and revocation
**Current:** `expense_approval_authority:configure` can create, deactivate/reactivate and change limits; changes are audited. Actual records are unknown.  
**Options:** Finance admin; Finance nomination plus IAM authorization; dual approval; documented owner process outside app.  
**Trade-off:** Direct admin is simple but concentrates control; dual approval adds control and operational work.  
**Approval required:** Nomination, approval, executor, review cadence, revocation SLA and evidence.

### FIN-6 — Evidence requirements
**Current:** Active evidence types are configured by hospital/category; submission checks configured types and safe status and checks expense-type compatibility. Policy rows have no multiplicity setting.  
**Risk:** Multiple copies, sufficiency, reuse and category-versus-subcategory precedence are not fully represented.  
**Options:** Approve a category/subcategory × expense-type matrix and multiplicity; keep current one-policy-per-type model; extend only if multiplicity is required.  
**Trade-off:** Current model is simple but cannot express multiplicity or documentary sufficiency.  
**Approval required:** Required types, counts, category scope, compatibility, sufficiency, and any exceptionable requirements.

### FIN-7/8/9 — Evidence exceptions
**Current:** Exception endpoint requires a reason plus `expense_approval:submit` and `expense_evidence_exception:approve`. Service accepts a reason even if evidence is clean; attempt retains it. No separate exception authority/limit or exception decision history exists.  
**Options:** Reject unnecessary exceptions; retain as supplemental note; allow only reason-coded cases. For eligibility, use designated roles, named exception authorities, or same Finance authority. For review, use normal approval review, separate approval, or periodic exception reporting.  
**Trade-off:** Current permission-only behavior is simple but does not establish independent approval or distinct review.  
**Approval required:** Clean-evidence behavior, allowed exception reasons, approver eligibility/self-exception rule, independence, review, audit fields and retention.

### FIN-10 — Historical register visibility
**Current:** Draft list is status-limited to drafts; approval queue shows currently eligible submitted/department-approved rows for the current named authority. No approved/rejected historical list or general status/creator filters.  
**Options:** Finance-wide all-status register; Department register plus broader Finance register; separate actionable queue and read-only history.  
**Trade-off:** Broad register is simplest but has widest visibility; split views align scopes but require explicit permissions.  
**Approval required:** Statuses, roles, visibility, summary fields, filters and audit/retention requirements.

## Historical expense register API proposal

**Proposal requiring IAM and Finance approval; not implemented.**

- **Endpoint:** `GET /api/v1/finance/expenses/`. Existing endpoint is draft-only. Approve whether it becomes all-status or remains draft-only with a separate history route.
- **Pagination:** Existing success envelope; `page`, `page_size`, default 20/max 100.
- **Filters:** `status` (draft, submitted, department_approved, approved, rejected), `department_id`, `cost_centre_id`, `creator_id`, `from`, `to` (ISO date), and `search` over payee, description and reference.
- **Isolation:** Derive hospital from active Finance workspace grant; never trust client hospital ID. Cross-hospital records excluded.
- **Department visibility:** Return only records linked to the approved department scope. Department-unlinked rows must not become department-visible through null semantics.
- **Finance visibility:** Require explicit approved hospital-level permission or separately approved Finance history permission. Named approval authority should govern actionable queue membership; historical visibility should be separately decided.
- **Summary:** Approved subset of `id,status,expense_date,payee_name,description,expense_type,amount,currency_code,reference_number,category_id,subcategory_id,cost_centre_id,created_by_id,created_at,updated_at`.
- **Navigation:** Row opens existing `GET /expenses/{expense_id}/` detail, which returns approval attempts and decisions. No payment/posting state should be inferred.

## Decision register

| Decision ID | Owner | Decision required | Current behavior | Options | Recommended option | Approval status |
|---|---|---|---|---|---|---|
| IAM-1 | IAM + Finance | Submitter roles/scope | Submit permission + Finance grant | Department submit only with matching department grant; centralized Finance requires hospital permission | Matching department or explicit hospital scope; fail closed otherwise | DECIDED — implementation/configuration pending |
| IAM-2 | IAM + Finance | Department approver eligibility | Permission + named authority | Both; match cost-centre department; no self-approval | Stage-specific permission plus named authority; creator excluded | DECIDED — implementation/configuration pending |
| IAM-3 | IAM + Finance | Finance approver eligibility | Permission + hospital authority | Both; hospital scope; independent from creator and Department approver | Stage-specific hospital permission plus named authority | DECIDED — implementation/configuration pending |
| IAM-4 | IAM | Finance permission scope | Department scope may pass null check | Split Department and Finance permissions; hospital check requires hospital scope | Null requested department means hospital scope | DECIDED — IAM code change pending |
| IAM-5 | IAM | Null-department semantics | Department binding may satisfy null check | Deny department-only grants for null/hospital request | Explicit, fail-closed semantics | DECIDED — IAM code change pending |
| IAM-6 | IAM + Finance | Draft permission reuse | journal_entry permissions | Dedicated expense read/create/update; read separated from mutation | Least-privilege dedicated permissions | DECIDED — IAM/API/UI changes pending |
| IAM-7 | IAM + Finance | Operation scope matrix | Mixed hospital/department/authority checks | Department actions by matching cost-centre; Finance history/approval hospital-scoped; unlinked records Finance-only | Per-operation scope matrix in Authorized Decision Disposition | DECIDED — implementation/test pending |
| IAM-8/9 | IAM + Records | Grant lifecycle and audit | Model provenance exists; owner/retention unclear | Finance nominates; IAM authorizes/executes; dual approval for Finance approvers; immediate revocation; quarterly review | Append-only evidence; retention per Records schedule | DECIDED — workflow/configuration pending; retention duration not supplied |
| FIN-1/2 | Finance | Approver eligibility | Any active staff may be assigned | Permission plus named authority; creator and stage approvers independent; no invented role code | Role-plus-named assignment; maker-checker | DECIDED — implementation/configuration pending |
| FIN-3/4 | Finance | Limits and aggregation | Per-expense limit only; no values seeded | Per-expense only; no aggregation; require supplied positive amount and currency | No values invented; no authority active until populated | DESIGN DECIDED — amount schedule INPUT REQUIRED |
| FIN-5 | Finance + IAM | Authority lifecycle | Configure permission and audited state | Finance nominates; IAM authorizes/executes; dual review; immediate deactivation; quarterly review | Dual control and audit | DECIDED — app workflow/external evidence pending |
| FIN-6 | Finance | Evidence matrix | Category policies; no multiplicity field | Keep current one-policy-per-type model; missing/unknown/unsafe evidence blocks | No invented evidence mapping or multiplicity | DESIGN DECIDED — evidence requirements INPUT REQUIRED |
| FIN-7/8/9 | Finance + IAM | Exception rules and oversight | Clean-evidence exception accepted; permission-only | Reject clean-evidence exception; disable overrides until independent named approval, history and review exist | Fail closed; submitter cannot self-approve | DECIDED — implementation pending |
| FIN-10 | Finance + IAM | Historical visibility | Draft list + actionable queue only | Separate read-only history; department-linked only; Finance hospital-wide with explicit permission | Separate history from action authority | DECIDED — API/UI/IAM implementation pending |
| API-1 | Finance + IAM | Register contract | No all-status historical collection | Separate history endpoint, approved filters/summary, page 20/max 100, existing detail link | Contract decision recorded above | DECIDED — API implementation pending |

## Implementation blockers

1. Implement and test the decided IAM scope, stage-specific permissions, dedicated draft permissions and maker-checker controls.
2. Keep authority activation blocked until Finance supplies amount/currency limits and evidence requirements; implement dual-control authority lifecycle before enabling administration.
3. Disable exception overrides until independent authority, append-only decision history and review reporting exist.
4. Implement the separate historical register contract with the decided scopes.
5. Obtain source-system accounting contracts/mappings and statutory/Finance policy inputs listed above.
6. Inspect actual non-production role grants, active workspace/department assignments, policies and approval authorities only in an authorized environment. Source definitions are not configuration evidence.

## Implementation sequence for the recorded decisions

1. Record IAM/Finance decisions and reconcile the authoritative requirements baseline.
2. Review actual non-production configuration read-only against the approved matrix.
3. Implement approved IAM null-scope and permission changes with compatibility review.
4. Implement approved authority, evidence and exception rules; retain immutable history.
5. Implement the approved historical register API and scope/filters.
6. Update UI only against the stable approved contract.
7. Run focused backend tests on approved disposable PostgreSQL, including isolation, audit and concurrency; then frontend/type/lint/format checks.
8. Review scanner/storage, migrations, IAM grants, audit/retention and end-to-end evidence. Release approval remains separate.

## Source references

| Finding | Source |
|---|---|
| Permission catalog | `backend/apps/iam/migrations/0006_finance_expense_workflow_permissions.py:4-13` |
| Seed keys and separate role-binding matrix | `backend/apps/iam/management/commands/seed_demo.py:817-829,937,6529-6534` |
| Permission/RolePermission, UserRole, WorkspaceGrant models | `backend/apps/iam/models.py:167-211,240-310` |
| Active grant and scope resolution | `backend/apps/iam/services.py:282-339` |
| PortalPermission lifecycle | `backend/apps/iam/permissions.py:14-88,112-153` |
| Finance hospital resolution | `backend/apps/finance/views.py:125-143` |
| Approval authority model/serializer | `backend/apps/finance/models.py:1248-1290`; `backend/apps/finance/serializers.py:545-565` |
| Policy/authority/queue endpoints | `backend/apps/finance/views.py:1393-1568` |
| Submission and decision services | `backend/apps/finance/services.py:737-970` |
| Draft list/detail permissions and history | `backend/apps/finance/views.py:1252-1391` |
| Exception and decision endpoints | `backend/apps/finance/views.py:1582-1653`; `backend/apps/finance/serializers.py:578-588` |
| Attempt/decision response fields | `backend/apps/finance/serializers.py:600-616` |
| Clean-evidence exception test | `backend/apps/finance/tests.py:5326-5352` |
| Frontend permission handling | `frontend/src/features/payments/FinanceAccountingWorkspace.tsx:2090-2110`; `FinanceExpenseDraftWorkspace.tsx:158-183,323-345,1195-1267` |
| Implementation contract, not owner approval | `docs/finance/FIN_EXPENSE_SUBMISSION_APPROVAL.md:1-37` |
| Older evidence/type dependencies | `docs/intern-3/FIN_EXPENSE_TYPE_SUBMISSION_PREPARATION.md:1-27`; `FIN_EXPENSE_EVIDENCE_INTEGRATION.md:1-27` |
| Stale Finance summary and traceability limits | `docs/fr-finance.md:20-24`; `docs/intern-3/FIN_REQUIREMENT_TRACEABILITY.md:1-5,21-55` |

**Disposition:** Conservative design defaults were recorded under the user's authorization on 2026-12-22. This is not hospital Finance/IAM sign-off or release approval. No grant, seed, authority, policy record, code change, migration, or database action was made.
