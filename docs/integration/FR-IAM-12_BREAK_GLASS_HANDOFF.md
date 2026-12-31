# FR-IAM-12 — Break-Glass API handoff

**Status: policy and grant controls implemented; administrative oversight is disabled pending governance approval.**
The policy routes below are operational. The Doctor/clinical-grant owner must
approve the grant routes and security tests before emergency patient-record
access is enabled.

## Shared namespace and ownership

All endpoints are under `/api/v1/iam/break-glass/` and use the NextCare success
envelope: `{ "data": ..., "meta": ..., "links": ... }`.

| Owner | Endpoints | Boundary |
| --- | --- | --- |
| Admin policy | `GET policies/active/`, `GET/POST policies/`, `PATCH policies/{id}/`, `POST policies/{id}/submit/`, `POST policies/{id}/approve/`, `POST policies/{id}/publish/` | Owns policy configuration and lifecycle only. |
| Doctor / clinical grants | `POST grants/`, `GET grants/mine/`, `POST grants/{id}/end/`, `GET grants/active/`, `POST grants/{id}/revoke/`, `GET grants/{id}/events/` | Owns patient-specific grants, monitoring, revocation and event projection. |

The published policy has: `id`, `hospital_id`, `version`, `status`, `enabled`,
`eligible_role_codes`, `duration_minutes`, `review_deadline_hours`,
`allowed_record_categories`, `allowed_actions`, `reauthentication_mode`,
`notification_recipient_groups`, `escalation_after_hours`, and
`cross_hospital_enabled`.

## Policy lifecycle and authorization

`POST policies/` always creates a hospital-scoped `draft`; the hospital is
derived from the administrator's active Administration workspace grant, never
from request input. `PATCH policies/{id}/` is permitted only while draft.
The lifecycle is `draft → submitted → approved → published`; a submitter cannot
approve their own policy. Publishing supersedes the previous published policy
for that hospital. All lifecycle transitions emit shared IAM audit events.

The policy routes require `FR-IAM:users:administer_access` in Administration.
Administrative oversight is separately gated by
`NEXTCARE_ENABLE_BREAK_GLASS_ADMIN_ACCESS` (default false). The proposed
hospital-wide permissions are `FR-IAM:break_glass_grant:view`,
`FR-IAM:break_glass_grant:cancel` and `FR-IAM:break_glass_event_history:view`.
The catalog migration registers definitions without granting them. An approved
hospital role binding and explicit activation are required. No cross-hospital
access is provided. Administrative revocation requires a reason and prohibits
self-revocation. The clinician may still end their own grant.

## Supported effective scope

The enforced record-category vocabulary is `demographics`, `encounters`,
`allergies`, `medications`, `diagnoses`, `observations`, `results`, and
`documents`. The only currently supported action is `read`. `reauthentication_mode`
is `password`; cross-hospital access is always false. Policy duration is 1–240
minutes, review deadline 1–720 hours, and escalation may not exceed the review
deadline. These are implementation safeguards, not a substitute for joint
governance approval.

## Non-negotiable enforcement

- Doctor identity, session, workspace grant, hospital and role are server-derived.
- Activation requires both the published role policy and an unrevoked
  individually approved role assignment. Revoking eligibility ends its active
  grants and prevents subsequent reads or activation.
- Missing/disabled/unpublished policy denies activation. Frontend policy reads are
  informational only.
- Grants are patient-specific, temporary, same-hospital and initially read-only.
  They snapshot the effective published policy and cannot expand after a policy
  change.
- Every covered clinical request checks grant expiry/revocation, patient, hospital,
  category and action. Activation, use, denial, expiry and revocation use shared
  audit infrastructure.
- Unsupported MFA and cross-hospital capabilities are denied; neither is simulated.

Notification groups and timed escalation have no execution mechanism. The
policy API rejects these settings, and the UI leaves them unavailable. The
proposed oversight permissions and activation require hospital governance
approval before production use.
