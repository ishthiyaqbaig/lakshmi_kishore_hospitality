# FR-IAM-12 Clinical Grant Preparation

Status: preparation only. The supplied break-glass handoff remains a proposed
interface contract pending joint IAM and clinical-owner approval. No break-glass
grant is operational, and normal clinical authorization remains unchanged.

## Source and branch checkpoint

- Feature branch: `feature/intern5-fr-iam12-break-glass-clinical`
- Source commit after fetching: `902f0605f00ccf09202080bd73473f58961864f9`
- `origin/integration/full-stack-44-modules` resolves to the same commit.
- Existing user changes were present before this note: a one-line edit in
  `backend/apps/patients/apps.py`, the intentional deletion of
  `docs/design/nextcare_v4_revised.html`, and untracked cache/worktree content.
  This note does not include or alter those changes.

## Existing integration points

- `backend/config/urls.py` mounts the IAM catalogue at
  `/api/v1/iam/`; `backend/apps/iam/urls_catalog.py` contains no break-glass
  policy or clinical-grant routes at this checkpoint.
- `PortalPermission` and `check_portal_permission` resolve the authenticated
  active account and session, active workspace grant, role, and configured RBAC
  permission. They attach the resolved grant to `request.active_grant` and use
  shared audit events for authorization denials.
- `record_audit_event` is the existing shared audit path. Clinical modules own
  their protected record endpoints and must retain their normal authorization.
- `backend/apps/iam/models.py` already contains `BreakGlassEvent`, created by
  `backend/apps/iam/migrations/0001_initial.py`. Its model docstring explicitly
  says it is a schema reservation and is not active. It is event-shaped and does
  not represent the proposed policy lifecycle or complete immutable clinical
  grant snapshot. Do not treat its presence as evidence of an operational API,
  and do not duplicate or repurpose it until the IAM owner reviews the schema.

## Ownership boundary

| Owner | Proposed responsibility |
| --- | --- |
| Intern 4 / IAM policy owner | Policy list/read, authoring, submit, approve and publish endpoints; policy schema and lifecycle; canonical administrative permissions. |
| Intern 5 / clinical-grant owner | Grant request and lifecycle endpoints, policy snapshot binding, grant-owner list, active-grant monitor/revoke/event projection once permissions are named. |
| Clinical module owners | Invoke an approved shared clinical-grant authorization service on applicable patient-record routes while preserving normal permissions and ownership. |

No local Intern 4 branch or matching pull request was found using the current
local references and repository pull-request search. This does not prove that an
unpublished or differently named owner branch does not exist.

## Proposed clinical-grant API boundary

All proposed paths are relative to `/api/v1/iam/break-glass/`:

- `POST grants/` — request a patient-specific grant with only `patient_id`,
  `emergency_reason`, and `justification` supplied by the client. Server-side
  code must derive the clinician, session, active workspace grant, and hospital.
- `GET grants/mine/` — list only the authenticated doctor's grants.
- `POST grants/{id}/end/` — doctor ends their own grant.
- `GET grants/active/`, `POST grants/{id}/revoke/`, and
  `GET grants/{id}/events/` — administrative monitoring, revocation, and event
  access, gated by approved canonical permissions.
- `GET policies/active/` — policy-owner endpoint consumed by the doctor flow;
  this is not owned by the clinical-grant implementation.

These are proposals, not implemented routes. A grant must remain patient-specific,
temporary, same-hospital, and read-only. A missing, unpublished, disabled, or
wrong-hospital policy must fail closed. Every covered clinical request must
validate the active grant, exact patient and hospital, category, action, expiry,
revocation, and normal module authorization. Unsupported reauthentication must
be denied rather than simulated. No cross-hospital access, individual-doctor
allowlist, permanent access, or clinical authorization bypass is proposed.

## Decisions required before operational implementation

1. Confirm that `R-03` must appear in `eligible_role_codes` for activation.
2. Name existing/approved permissions for administrative monitoring, revocation,
   and event reads; do not invent permission resources.
3. Approve vocabularies for clinical record categories, actions, emergency
   reasons, and reauthentication modes, and map categories/actions to clinical
   routes.
4. Approve pagination, status vocabulary, HTTP status codes, terminal behavior,
   and idempotency/conflict handling for concurrent or duplicate active grants.
5. Decide whether review deadlines, notifications, and escalation are snapshots
   only or require a delivery/queue owner before release.
6. Obtain hospital approval for duration, review deadlines, allowed clinical
   categories, MFA/reauthentication requirements, and notification recipients.
7. Have IAM review whether the legacy `BreakGlassEvent` reservation should be
   extended, replaced, or kept as a separate audit projection before any
   migration is proposed.

## Next implementation step after approval

First align the IAM policy API/schema and the clinical-grant contract in a joint
review. Then implement the grant service and endpoints on this feature branch,
using a reviewed migration only if the approved data model requires it. Add
isolated backend tests for active doctor/grant eligibility, missing policy,
hospital and patient isolation, expiry, end/revocation, immutable policy scope,
audit emission, and unsupported reauthentication. Only after that contract is
stable should clinical owners wire protected record reads and the Doctor UI
expose an operational Emergency Access flow.

## Preparation completed

This file records the owner boundary, current schema/API gap, and decisions
blocking implementation. No grant endpoint, authorization rule, migration,
serializer, UI control, or feature flag has been added.
