# Insurance Hospital Context — Owner Decision Brief

**Review date:** 2026-12-21  
**Repository:** `D:\lakshmi_kishore_hospitality`  
**Branch / HEAD:** `integration/full-stack-44-modules` / `ad5a9ed84fcc226d1e41e8fed6480a37539aec7b`  
**Review mode:** Source inspection and documentation only. No database, test, migration or application-code operation was performed.

## Decision requested

Insurance requires an owner decision for resolving the hospital belonging to an authenticated Insurance request when the selected workspace grant is not linked to an active department hospital. The current Insurance code silently chooses the earliest-created active hospital. This is confirmed source behavior. Whether a real user can exploit that behavior to cross a tenant boundary has **not** been runtime-verified.

## Current source behavior

### Grant-to-hospital resolution flow

1. Authentication/session middleware supplies the selected session and `active_grant_id`.
2. `InsurancePortalPermission.has_permission()` delegates to IAM `check_portal_permission()` (`backend/apps/insurance/permissions.py:34–57`; `backend/apps/iam/permissions.py:14–109`). IAM validates authenticated active user/session, finds the active grant belonging to that user, checks allowed workspace and role, and checks requested RBAC permissions. It assigns the validated grant to `request.active_grant` at `permissions.py:108`.
3. `WorkspaceGrant` belongs to a `UserRole` and workspace, but has no hospital field (`backend/apps/iam/models.py:275–295`). `UserRole.department` is nullable (`models.py:240–268`); a user may have multiple role assignments and workspace grants. The grant’s hospital is therefore inferable from its assigned department only when that department supplies an active hospital.
4. Insurance `resolve_ins_actor_context()` uses `request.active_grant` (or recovers it from the authenticated session), calls `resolve_hospital(request)`, checks FR-INS scoped permissions and returns the resolved hospital (`backend/apps/insurance/services.py:249–311`).
5. `resolve_hospital()` (`services.py:98–111`) returns `grant.user_role.department.hospital` only when a department exists, its `hospital_id` is non-null, and that hospital is active. Otherwise it selects `HospitalProfile.objects.filter(is_active=True).order_by("created_at").first()`. If no active hospital exists it raises `HOSPITAL_NOT_CONFIGURED` with the default 409 status.

### Exactly when the fallback is reached

The first-active-hospital fallback is used when:

- The request has no `active_grant` on the request object. In an ordinary API view, IAM sets this before Insurance service execution. `resolve_ins_actor_context()` has a secondary path that can recover a grant from `request.auth`, but it does not assign that recovered grant back to `request.active_grant` before calling `resolve_hospital(request)`. Therefore, a direct service call that uses this secondary path can fall back even when its locally recovered grant has a department. This is not the normal permission-class path, but it is a confirmed function interaction.
- The active grant’s `UserRole.department` is null.
- The department exists but has no `hospital_id`.
- The department’s hospital is inactive.

For the last three cases, if multiple hospitals are active, the first by `created_at` is selected without checking that the selected grant/user was assigned to it. If none is active, resolution fails with 409. Source inspection establishes that no ambiguity check is made in Insurance. It does not establish the deployment’s active-hospital count, account/grant data, or exploitability.

`resolve_ins_actor_context()` also computes `is_hospital_scoped` from the role’s FR-INS hospital-scoped permissions (`services.py:267–272`), but that value does not participate in hospital selection. IAM `has_scoped_permission()` returns true for `ScopeType.HOSPITAL` permissions independent of department (`backend/apps/iam/services.py:138–174`); this is an authorization scope check, not a hospital resolver.

## Operations depending on this resolution

Every service path below calls `resolve_ins_actor_context()` and then uses `actor.hospital` for filtering, related-object checks or record creation:

| Insurance capability | Service entry points |
|---|---|
| Insurer / TPA list and configuration | `list_insurers_queryset`, `upsert_insurer`, `list_tpas_queryset`, `upsert_tpa` (`services.py:443–620`) |
| Patient policies | list, create and update (`services.py:629–780`) |
| Eligibility | list, create and external verification (`services.py:826–951`) |
| Preauthorization | list, create, submit and decide (`services.py:960–1240`) |
| Claims and claim documents | list, detail, create, attach document, submit, review and resubmit (`services.py:1282–1870`) |
| Co-payment, settlement and reconciliation | collect co-pay, settle and reconcile (`services.py:1882–2283`) |
| Insurer receivables | report (`services.py:2286–…`) |

The endpoints all use `InsurancePortalPermission` in `backend/apps/insurance/views.py:74–729`; the service layer repeats permission checks and applies hospital filters. Examples include insurer masters (`services.py:443–474`), policy queries (`629–667`), claims/detail (`1282–1318`) and the receivables report (`2286–2300`). These filters are dependent on `actor.hospital` being the correct hospital.

Patient handling adds further safeguards: `_resolve_active_patient()` filters by `actor.hospital` (`services.py:319+`), and patient role `R-14` is further constrained through `resolve_portal_patient_context()` (`services.py:301–304`). These do not correct an incorrectly resolved `actor.hospital` for staff/hospital-scoped requests.

## Confirmed behavior and risk assessment

| Classification | Finding |
|---|---|
| **Confirmed from source** | A department-backed grant resolves to that department’s active hospital. The selected session grant is user-bound and validated by IAM before Insurance service use. |
| **Confirmed from source** | A department-free or otherwise unusable department grant falls back to the earliest-created active `HospitalProfile`; multiple active hospitals do not produce an Insurance ambiguity error. |
| **Confirmed from source** | Insurance filters most tenant data by the resolved `actor.hospital`, and related patient/policy/claim references are checked against that same context. |
| **Confirmed from source** | `UserRole.department` is optional; `WorkspaceGrant` has no direct hospital reference. Users can have multiple UserRole assignments and grants. A selected grant tied to a department can identify one hospital. A department-free grant does not itself identify one hospital. |
| **Not established** | Whether production or any current environment has multiple active hospitals, department-free Insurance grants, inactive department hospitals or cross-hospital role assignments. No database was accessed. |
| **Not established** | Whether a particular user can retrieve another hospital’s data at runtime by grant selection/ID manipulation. No cross-hospital Insurance test was found or run. A source-level fallback creates a tenant-selection risk, but exploitability depends on grant and hospital data and is not claimed. |

## Existing authorization controls

- IAM `check_portal_permission()` checks user authentication/active state, session, active grant, workspace, allowed role and required scoped permission (`backend/apps/iam/permissions.py:14–109`).
- `InsurancePortalPermission` configures method-specific FR-INS permission/workspace/role checks (`backend/apps/insurance/permissions.py:34–57`); each endpoint in `backend/apps/insurance/views.py` declares those controls.
- Service functions repeat the FR-INS checks and filter records using `actor.hospital`.
- IAM `has_scoped_permission()` prevents a null department from satisfying a *department-scoped* binding, but accepts `ScopeType.HOSPITAL` bindings. This does not map a hospital-scoped grant to a specific hospital.
- Role and workspace permission checks do not automatically scope querysets to a hospital.

## Existing tests and patterns

### Insurance tests

`backend/apps/insurance/tests.py::_setup_ins_env()` creates Insurance role/grant fixtures. Its `_mk_actor()` creates these user roles with `department=None` (around lines 178–310). The functional API tests (`test_ins_masters_policy_eligibility_and_preauth_ipd_sync`, `test_ins_claim_lifecycle_documents_copay_settlement_reconciliation_and_receivables`, and `test_ins_rbac_patient_isolation_expired_policy_and_patient_mismatch`) therefore exercise the fallback under the ordinary one-fixture-hospital setup. They do not explicitly assert which hospital was resolved when several are active. `test_ins_rbac_patient_isolation_expired_policy_and_patient_mismatch` covers a different patient being denied access to a claim and patient/invoice mismatch; it is not a cross-hospital isolation test. No Insurance-specific `resolve_hospital()` test or two-hospital Insurance API isolation test was found.

### IAM and Administration patterns

- `UserRole.department` may be null; IAM tests verify that null department does not satisfy department-scoped permission (`backend/apps/iam/test_security_integration.py:539+`). This tests permission scope, not hospital selection.
- Administration has a separate `active_hospital_for_grant()` helper (`backend/apps/administration/services.py:366–399`). For a grant with a department, it resolves that department’s hospital. For a department-free grant, it accepts a hospital only when exactly one active `HospitalProfile` exists; otherwise it raises `HOSPITAL_SCOPE_UNRESOLVED` (403).
- `backend/apps/administration/tests.py:174–234` creates a second active hospital, verifies a department-backed grant resolves to its own hospital, and verifies a department-free grant is rejected when multiple active hospital profiles exist.

This Administration behavior is a tested local precedent, not automatically approved Insurance policy. The owners must decide whether and how Insurance should reuse it, and whether its single-active-hospital inference is suitable for Insurance.

## Tests still needed after a decision

All tests below require an approved isolated test database and synthetic hospitals, users and records. They were not run for this brief.

1. Department-backed grant with active hospital: resolve that hospital even when another active hospital was created earlier; verify list/detail/create use the grant’s hospital.
2. Department-backed grant whose hospital is inactive: fail closed; prove it does not fall back to a different active hospital (unless owners explicitly choose otherwise).
3. Department-free grant with exactly one active hospital: assert the owner-approved result (explicitly inferred or rejected).
4. Department-free grant with multiple active hospitals: assert fail-closed/approved selection behavior; verify no data from another hospital is returned or mutated.
5. Department-free grant with no active hospital: assert the expected error and no write.
6. One user with multiple user roles/grants tied to different hospitals: after selecting each grant, verify each Insurance request is bound only to that grant’s approved hospital; test stale/revoked or wrong-user grant IDs are rejected by IAM.
7. Cross-hospital IDs for insurer, TPA, policy, eligibility, preauth, claim, document, settlement and receivables: verify list and mutation isolation for a valid user in a different hospital.
8. Department grant pointing at an inactive or absent department hospital and a department whose hospital FK cannot be resolved: verify explicit fail-closed behavior.

Existing Insurance service/unit coverage should add direct resolver assertions, while APIClient tests should verify real authentication, selected grant, permission and tenant behavior end to end. Do not mock the resolver/permission checks in those security tests.

## Owner decisions required

| Decision | Required owner(s) | Options to resolve; no option is approved here |
|---|---|---|
| What is the authoritative hospital association for an Insurance request? | IAM owner + Insurance owner | Use the selected grant’s department hospital; add an explicit hospital binding to grant/role; or rely on another existing, authoritative hospital membership. Specify how hospital-wide staff are represented. |
| What should a department-free grant mean for Insurance? | IAM owner + Insurance owner | Reject it; allow only under a documented single-hospital deployment rule; or resolve it from an approved explicit hospital association. |
| What happens if the department hospital is inactive or missing? | IAM owner + Insurance owner | Fail closed or follow a separately specified recovery path. It must not silently select another hospital unless that behavior is explicitly approved. |
| Is one-user/multiple-hospital access supported? | IAM owner + Security owner | Confirm whether separate role assignments/grants are the intended multi-hospital model, and define how session grant switching and revocation are enforced. |
| What error should be returned for unresolved context? | API/ IAM owner + Insurance owner | Confirm 403 vs 409 and stable error code/message, including whether an audit event is required. |
| May Insurance reuse Administration’s `active_hospital_for_grant()`? | IAM/Administration owner + Insurance owner | Decide whether behavior is semantically correct for Insurance; review cross-module dependency and future migration implications before reuse. |
| Is any grant/model/schema change needed? | IAM owner + Database/release owner | Confirm only after the authoritative association is selected; do not infer migration need before this decision. |

## Fail-closed options (proposals only)

**Proposal A — Reuse the existing Administration resolver behavior.** Resolve a department-backed grant to that department’s active hospital; for a department-free grant, accept only when exactly one active hospital exists; otherwise return an unresolved-scope error. This aligns with `active_hospital_for_grant()` and its test, but a single active hospital still represents global inference and must be explicitly accepted.

**Proposal B — Require explicit hospital association.** Reject grants that cannot identify a hospital, with no fallback based on current active-hospital count. This is clearest for tenant boundaries but could require an IAM model or grant-assignment change and migration/release planning, depending on existing ownership records.

**Proposal C — Keep a single-hospital compatibility path only by explicit policy.** If the project confirms a particular deployment is single-hospital, allow a department-free grant only when one active hospital is present, fail closed when zero/multiple exist, and document/test this invariant. This does not establish an association for multi-hospital use and should not be assumed as a universal rule.

## Acceptance criteria for future implementation

- Hospital selection derives only from the owner-approved authoritative context.
- Unresolved, inactive, missing or ambiguous hospital context fails closed and never silently falls through to a different hospital.
- Multiple grants for one user resolve according to the currently authenticated, active, user-owned grant; revoked, expired and foreign grants fail authorization.
- All Insurance list, detail, create and mutation services use the same verified hospital context; related objects are checked against it.
- Tests cover the scenarios listed above with multiple synthetic hospitals and real API permission checks in an approved isolated database.
- The agreed status code, error code and audit behavior are asserted.
- Existing one-hospital Insurance behavior and authorized department-backed access continue to pass.
- Any IAM/model migration is reviewed against deployment history and is not applied to shared/production databases without release approval.

## Evidence and current status

- **Verified:** branch/HEAD; source-level null-department fallback; relevant grant model shape; selected-grant IAM checks; Insurance service caller set; existing Administration fail-closed pattern and its two-hospital test; existing Insurance fixture setup and its current one-hospital scope.
- **Unknown:** deployed active hospitals, actual grant assignments, whether a real Insurance cross-tenant exposure is exploitable, and the policy owners want for department-free/hospital-wide Insurance access.
- **Decision owners:** IAM and Insurance first; Security and API owners for risk/error/audit; Administration owner for reuse; database/release owner if schema/history work is later proposed.
- **Implementation authorization:** not established by this read-only brief. Do not change hospital resolution until the owners record a decision.

## Files inspected

- `backend/apps/insurance/services.py`
- `backend/apps/insurance/permissions.py`
- `backend/apps/insurance/views.py`
- `backend/apps/insurance/models.py`
- `backend/apps/insurance/tests.py`
- `backend/apps/iam/permissions.py`
- `backend/apps/iam/models.py`
- `backend/apps/iam/services.py`
- `backend/apps/iam/serializers.py`
- `backend/apps/iam/test_security_integration.py`
- `backend/apps/administration/models.py`
- `backend/apps/administration/services.py`
- `backend/apps/administration/tests.py`
- `backend/apps/appointments/tests.py` (Insurance fixture hospital and department setup)

