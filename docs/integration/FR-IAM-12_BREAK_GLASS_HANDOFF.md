# FR-IAM-12 — Break-Glass API handoff

**Status: proposed interface contract — pending joint approval.** This is the
boundary between the Admin policy owner and the Doctor/clinical-grant owner. It
does not claim the routes below are already operational.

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

## Non-negotiable enforcement

- Doctor identity, session, workspace grant, hospital and role are server-derived.
- Every active Doctor workspace grant is eligible under the published role policy;
  individual-doctor eligibility lists are not part of this interface.
- Missing/disabled/unpublished policy denies activation. Frontend policy reads are
  informational only.
- Grants are patient-specific, temporary, same-hospital and initially read-only.
  They snapshot the effective published policy and cannot expand after a policy
  change.
- Every covered clinical request checks grant expiry/revocation, patient, hospital,
  category and action. Activation, use, denial, expiry and revocation use shared
  audit infrastructure.
- Unsupported MFA and cross-hospital capabilities are denied; neither is simulated.
