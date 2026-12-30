# PAT–IAM–POR patient enrollment contract proposal

**Status:** Proposed integration contract. The patient-side foundation is
fail-closed and does not provision IAM users, issue credentials, create a
workspace grant, or populate `Patient.portal_user`. No hospital identity
evidence types or verifier roles are approved by this document.

## Existing interfaces

- `POST /api/v1/patients/` is the Reception PAT registration operation. It
  requires an `Idempotency-Key`, assigns the existing hospital-scoped UHID,
  audits registration, and creates the patient as `UNVERIFIED`.
- PAT patient updates do not accept `identity_status`, `portal_user`, or
  `portal_user_id` from the request body. There is no production identity
  verification or patient-account-link endpoint in the inspected source.
- IAM `POST /api/v1/auth/unified-login/` accepts an identifier and password.
  Its existing resolver can match a linked patient's UHID, then requires one
  unambiguous account and an existing active workspace grant. It does not
  provision or link the account.
- IAM password recovery has request, verify, and confirm endpoints. That flow
  is account recovery, not first-time patient enrollment or proof of PAT
  identity.
- IAM `POST /api/v1/auth/demo-patient-registration/` is explicitly
  demo-feature-gated and uses a fixed demo OTP. It is not part of this contract.
- POR resolves the authenticated user's linked patient and fails closed for
  missing, merged, or unverified identity. Existing patient delegation and
  consent checks remain authoritative.

## Proposed state and service contract

The patient app now has state records for an identity-verification request and
a Portal enrollment request. Their idempotency keys are stored as hashes;
verification evidence is stored only as opaque references. These records are
not public API endpoints. `apps.patients.enrollment_services` requires a
configured `PATIENT_ENROLLMENT_POLICY_PROVIDER` adapter before accepting
requests or decisions. With no adapter configured, operations raise a
configuration/authorization failure, audit the denial, and do not create or
advance records.

The transport-only classes are `PatientIdentityVerificationRequestSerializer`,
`PatientIdentityVerificationDecisionSerializer`,
`PatientPortalEnrollmentRequestSerializer`, and their response serializers in
`apps.patients.enrollment_serializers`. They define request shape only; they do
not authorize actors or choose evidence types.

### Identity verification

Proposed request:

```http
POST /api/v1/patients/{patient_id}/identity-verifications/
Idempotency-Key: <client-generated opaque key>
```

```json
{
  "evidence_references": ["<opaque hospital evidence reference>"]
}
```

The request and decision views are wired at these PAT URLs. They require an
active IAM staff session and the existing scoped FR-PAT patient update
permission as a coarse HTTP gate. The policy adapter must still authorize the
specific verification operation; the view does not grant verification
authority to a role. With no configured policy adapter, the API returns
`503 PATIENT_ENROLLMENT_POLICY_UNAVAILABLE`. Request creation returns `201`;
an exact request retry returns `200`.

The proposed response is a request identifier, patient/hospital identifiers
visible to the authorized staff actor, state `requested`, and request time. It
must not return submitted identity evidence or reveal whether an unrelated
patient/account exists.

The proposed success response uses the existing `api_success` envelope:
`data` contains `id`, `patient_id`, `hospital_id`, `state`, `created`, and
`requested_at`; `meta` and `links` retain the existing standard envelope.

Proposed effective permission tuples are `FR-PAT / patient_identity_verification
/ CREATE` for a request, `FR-PAT / patient_identity_verification / APPROVE`
for a decision, and `FR-PAT / patient_portal_enrollment / CREATE` for an
enrollment request. These tuples are not registered or mapped to roles. The
role mapping, active workspace requirement, hospital scope, and any
separation-of-duties rule require approval. Existing patient create/update
permission does not imply verification or linking access.

Proposed decision operation:

```http
POST /api/v1/patients/{patient_id}/identity-verifications/{request_id}/decision/
Idempotency-Key: <client-generated opaque key>
```

```json
{"outcome": "verified | rejected", "decision_code": "<approved code>"}
```

Only an approved policy adapter may authorize the actor, evidence references,
hospital context, outcome and policy version. An approved decision is atomic
with the PAT `identity_status` change. Requests and decisions are audited
without logging evidence contents, activation secrets, passwords, or contact
data. Corrections, revocation, appeal, and re-verification require a policy
decision; the state model does not grant those permissions by itself.
An exact retry by the same authorized decision-maker with the same key and
payload returns the stored decision; a changed key/payload or competing
decision conflicts.

### Enrollment and account activation

Proposed request after a verified PAT identity, wired at
`POST /api/v1/patients/enrollments/`:

```http
POST /api/v1/patient-enrollments/
Idempotency-Key: <client-generated opaque key>
```

```json
{"patient_id": "<patient id>"}
```

The response is a non-secret enrollment request ID and state. Repeating the
same key and payload returns the same request. Reusing a key for a different
patient/payload, an open conflicting request, an unverified/merged patient, or
an already-linked patient is rejected. The current foundation records only an
authorized request; it does not create an IAM user.

The view uses the same active-staff and scoped-PAT HTTP gate, plus service-level
policy authorization. A new request returns `201`; an exact retry returns
`200`. It records state `requested` only. It does not provision or activate an
account.

The proposed success response uses `api_success`; `data` contains `id`,
`patient_id`, `hospital_id`, `state`, `created`, and `requested_at`. It exposes
no account-existence details or credential material.

IAM activation is proposed as a separate operation after PAT/IAM owners approve
provisioning and a secure handoff:

```http
POST /api/v1/auth/patient-enrollment/activate/
```

```json
{"activation_secret": "<one-time secret>", "new_password": "<patient chosen>"}
```

The secret must be cryptographically random, single-use, expiring, rate
limited, and stored only as a verifier/hash. The delivery channel is deliberately
unspecified: paid SMS is out of scope, and the hospital must approve a secure
no-cost handoff before this operation exists. Activation must set a
patient-chosen password and enforce the approved first-login setup/change
requirement. It must not use UHID, phone, email, or a shared default as a
password.

Activation request/response serializers and routes are IAM-owned and are not
implemented here. A successful response should be a non-secret state
confirmation only. The existing IAM unified-login route remains the login
entry after activation; first-login password setup enforcement still requires
an IAM-owned account/session state change.

### Atomic PAT–IAM linking

Linking is proposed as an internal service boundary invoked only after PAT
verification and IAM account ownership/eligibility are independently proven.
The service must, in one transaction with row locks:

1. Recheck verified, unmerged PAT identity and hospital scope.
2. Recheck active eligible patient-only IAM account and approved account
   ownership proof.
3. Reject an account already linked elsewhere, a patient linked to a different
   account, an ambiguous UHID/account match, or a cross-hospital request.
4. Set `Patient.portal_user` once and ensure only the approved patient role and
   workspace grant exist.
5. Audit the outcome without recording credentials or raw identity evidence.

No patient-facing API may set `portal_user`. The existing one-to-one constraint
is retained. Safe retries return the already completed same link; reassignment
requires a separately approved recovery/relink procedure and must never happen
implicitly.

No public link serializer is proposed. If owners approve a staff-facing link
operation, its request should carry only an enrollment request ID and an
idempotency key, never a patient-supplied `portal_user_id`. Its response should
expose link state and opaque IDs only to an authorized staff actor. The actor
allowed to finalize the link remains an approval decision.

## UHID namespace

PAT enforces UHID uniqueness per hospital. IAM's username is globally unique,
and unified login can resolve a UHID only when it identifies exactly one linked
account; ambiguous matches fail closed. Owners must decide whether enrollment
will require globally unique UHIDs or whether login must become explicitly
hospital-qualified. The implementation must not silently choose one hospital
or rewrite existing usernames.

## Proposed error behavior

- `400`: malformed request, idempotency key, or unsupported state value.
- `401`: unauthenticated staff or patient request.
- `403`: authenticated actor lacks the approved operation permission, or the
  identity/link is not authorized.
- `404`: patient or request is not visible in the actor's hospital scope;
  response must not disclose another hospital's record.
- `409`: idempotency payload mismatch, duplicate/open request, already-linked
  account, merged patient, account conflict, or invalid state transition.
- `429`: rate limit for activation, login, and recovery operations.
- `503`: approved policy adapter or activation delivery/configuration is
  unavailable. No enrollment state may be advanced in this case.

Specific codes and envelope names must follow the repository API error
conventions when the API contract is approved.

## Audit events

Proposed append-only event names:

- `patient.identity_verification.requested`
- `patient.identity_verification.request_denied`
- `patient.identity_verification.verified`
- `patient.identity_verification.rejected`
- `patient.portal_enrollment.requested`
- `patient.portal_enrollment.request_denied`
- `patient.portal_enrollment.activation_issued`
- `patient.portal_enrollment.activated`
- `patient.portal_link.created`
- `patient.portal_link.conflict_denied`
- `patient.portal_link.relink_denied`

Events should include actor, hospital, patient/request reference, outcome,
reason code, policy version, and request/correlation ID. They must exclude
passwords, activation secrets, OTPs, and raw identity evidence.

## Decisions requiring explicit owner approval

1. Which hospital roles may request verification, decide it, request
   enrollment, provision accounts, and approve exceptional recovery.
2. Accepted identity evidence and proof strength, evidence-reference source,
   retention, correction, rejection, appeal, and revocation rules.
3. UHID login namespace when two hospitals issue the same UHID.
4. Secure no-paid-SMS activation handoff, expiry, retry limits, and what happens
   when a patient has no phone or email.
5. Initial password setup, password policy, session issuance, and forced change
   behavior.
6. Duplicate identity, shared family contact, merged patient, duplicate IAM
   account, account unlink/relink, and recovery handling.
7. Minor/guardian enrollment, consent evidence, guardian account ownership,
   delegation scope, expiration, and revocation.
8. Whether a staff enrollment actor may complete the link or must request a
   separate approver decision.

Until those decisions are approved, the policy adapter remains unconfigured,
the new service calls fail closed, and no production enrollment or account
linking occurs.

### Reception-initiated and historical Patient account provisioning proposal

**Pending IAM and hospital-owner approval.** This proposal is separate from
the working online-first OTP enrollment flow. It does not authorize an endpoint
or credential policy by itself.

Proposed internal IAM service boundary:

```text
provision_existing_patient_portal_account(
    *, patient_id, verified_identity_decision_id, actor, idempotency_key
)
```

The service must load the canonical Patient and hospital from the trusted PAT
record; it must not accept a client-selected `hospital_id`, username owner,
`portal_user_id`, or account-to-Patient mapping. It must create or safely reuse
at most one patient-only IAM account and restricted Patient workspace grant,
without creating another Patient, UHID, appointment, or clinical record. It
must be atomic, hospital-scoped, concurrency-safe, auditable, and return a
non-secret result. A repeated request for the same approved Patient must be
idempotent; conflicting existing account or Patient links must fail closed.

The service should support both a newly Reception-registered Patient and an
existing historical Patient by the same canonical `patient_id` contract. A
historical account request must never create a replacement Patient or alter an
existing UHID. A pending restricted account must not receive clinical access;
the final clinical link and grant transition remain subject to the separate
ENR-07A verifier decision and default-off policy gates.

The IAM owner must approve the username collision rule for name-based
usernames, the exact provisioning permission and allowed staff actor, and the
activation policy. A secure candidate is a cryptographically random,
single-use, expiring temporary credential, stored only as a verifier and
handed to the patient in person by an approved actor; first login must require
password replacement. A patient mobile number must not be used as a password.
The candidate does not require paid SMS, but the owner must approve the
in-person handoff, expiry, retry, lockout, and lost-credential rules before
implementation. No activation secret may be returned in a generic API response
or written to audit logs.

Required owner decisions before implementation:

1. Approve or amend the service signature, service owner, and idempotency
   semantics above.
2. Name the existing IAM permission and staff roles for initiating and
   approving provisioning; confirm whether separate identity-verifier approval
   is required before restricted account creation or only before clinical
   linkage.
3. Approve the deterministic name-based username collision algorithm and
   handling of an existing IAM account or shared family contact.
4. Approve the one-time in-person credential handoff, first-login password
   replacement, expiration, retry, lockout, and recovery policy.
5. Confirm hospital scope, required audit events, and how already-linked and
   merged Patients are handled for historical provisioning.

Until approved, Reception continues using the existing PAT registration and
the online-first Enrollment workflow; no staff-provisioning API or parallel
login system is introduced.

## Current restricted enrollment HTTP addendum

The restricted, pre-clinical IAM account flow is separate from PAT identity
verification and from the demo registration endpoint. It creates an IAM Patient
identity and restricted Patient workspace grant only; it does not create a
clinical PAT record, UHID, or link `Patient.portal_user`.

Before anonymous enrollment POSTs, the frontend obtains the existing CSRF
bootstrap cookie with `GET /api/v1/auth/csrf/`. The hospital is resolved by the
server from the active `NEXTCARE_HOSPITAL_CODE`; no request accepts a
`hospital_id`.

| Operation | Route | Request | Success |
| --- | --- | --- | --- |
| Request OTP | `POST /api/v1/auth/patient/enrollment/otp/request/` | `{"phone":"<10 digits>"}` | `202`, `data: {challenge_id, accepted, message}` |
| Resend OTP | `POST /api/v1/auth/patient/enrollment/otp/resend/` | `{"challenge_id":"<uuid>","phone":"<10 digits>"}` | `202`, same response shape; `accepted` may be false |
| Verify OTP | `POST /api/v1/auth/patient/enrollment/otp/verify/` | `{"challenge_id":"<uuid>","phone":"<10 digits>","otp":"<6 digits>"}` | `200`, `data: {challenge_id, verified:true}` |
| Complete account | `POST /api/v1/auth/patient/enrollment/complete/` | `{"challenge_id":"<uuid>","phone":"<10 digits>","otp":"<6 digits>","first_name":"...","last_name":"...","password":"<patient chosen>"}` | `201`, `data: {user_id, username, enrollment_status:"restricted", workspace_slug:"patient"}` |
| Own enrollment status | `GET /api/v1/auth/patient/enrollment-status/` | authenticated session | `200`, current account's `status`, `access_class`, `clinical_linked`, `verified`, and `grant_active` |

OTP request and resend use the existing configured IAM SMS sender setting. With
no sender configured, the request remains non-enumerating and no usable
challenge is left. The current limiter reuses IAM's existing five-send-per-hour
limit per phone identifier; each challenge also permits five verification
attempts. Resend replaces the prior code, extends the five-minute expiry, and
counts against that same hourly budget. OTP values are never returned or logged.
The frontend must display the generic request message and then rely on the
verification result; a `202` does not assert that an SMS was delivered.

Invalid/expired/replayed codes return `400 PATIENT_ENROLLMENT_INVALID`.
Missing configured hospital or authorized IAM provisioning actor returns
`503 PATIENT_ENROLLMENT_UNAVAILABLE`. Other malformed request bodies use the
standard validation envelope. A successful completion consumes the challenge
and atomically provisions the restricted grant through the configured IAM
service actor. Completion requires the OTP again, so the verification screen
does not create a reusable bearer proof.

## Restricted account-scoped appointment HTTP contract

All routes below require an authenticated Patient workspace session with active
R-14 restricted grant and a valid, consumed enrollment challenge. Hospital and
account ownership are resolved from that server-side session/grant. The IAM
restricted-operation allowlist is checked independently of frontend visibility.

| Operation | Route | Request / response contract |
| --- | --- | --- |
| Departments | `GET /api/v1/appointments/patient/departments/` | Paginated `data` rows: `{id, code, name}` |
| Doctors | `GET /api/v1/appointments/patient/doctors/?department_id=<uuid>` | Paginated `data` rows: `{id, display_name, department_id, department_name, specialization_name}`; `department_id` is optional |
| Availability | `GET /api/v1/appointments/patient/availability/?doctor_id=<uuid>&date=YYYY-MM-DD&department_id=<uuid>` | `data` is the canonical availability response: Doctor/department, IST date/time zone, and slots with UTC and IST times, status, and remaining capacity; department is optional |
| Submit request | `POST /api/v1/appointments/patient/requests/` | Requires `Idempotency-Key`. Body: `{doctor_id, department_id, start_at, end_at?, visit_type?, remarks?, service_code?}`. Returns `201` on creation or `200` for an exact idempotent replay; owner is server-derived, `patient` remains null, and status is `requested` |
| Own request status | `GET /api/v1/appointments/patient/requests/status/` | Paginated rows contain only the session account's pre-registration requests: `{id, appointment_number, doctor_name, department_name, appointment_date, start_at, end_at, status, remarks, created_at, approved_at}` |

Supplying `patient_id`, `portal_user`, `portal_user_id`, or `hospital_id` in a
request body is rejected. Cross-hospital or unavailable resources return the
non-enumerating `404 RESOURCE_NOT_FOUND`; invalid restricted account state
returns `403 PATIENT_ENROLLMENT_REQUIRED`; linked patients are directed to the
existing clinical appointment path with `403 CLINICAL_BOOKING_REQUIRED`.
Existing slot capacity, OPD overlap, idempotency, Reception approval, audit and
notification safeguards remain in the canonical appointment service.

## ENR-07A first-visit verification preparation

### Draft policy boundary: NC-PAT-IDENTITY-001 v1.0

This policy version is a proposal only and is not active. Reception R-05 may
initiate a first-visit request and select a same-hospital clinical Patient
through the existing authorized search. Review must be performed by a
different, explicitly hospital-scoped verifier authorized by the IAM policy
adapter. An R-01 administrator does not receive verification authority by
role code; verifier assignment needs its own approved permission and workflow.

No evidence type is accepted by default. Request and review payloads retain
opaque references only. The approved adapter must validate evidence type and
reference, in-person verification, account ownership, patient consistency,
decision code, hospital scope, verifier authorization, and policy version.
Complete identity-document numbers and copies are not stored by this
foundation. Contact details, OTP, name, email, and self-entered UHID are not
identity proof. Minor/guardian, shared-contact, duplicate, merged-record, and
conflict outcomes remain blocked until an approved exception and canonical
resolution contract exists.

The backend settings default to no policy provider, policy approval false, and
final linkage false. Supplying a provider path alone cannot activate a review.
There is no final-link endpoint or state-changing final-link service. The
internal contract remains: lock and revalidate the request, patient, account,
appointment, hospital, and grants; require an approved independent decision and
authorized linkage actor; apply the IAM-owned clinical-grant transition; link
only the canonical PAT record; attach it to the existing eligible appointment
without changing appointment ID, original `portal_user`, status, booking
provenance, or event history; record audit outcomes; and commit atomically.
Implementation is blocked until PAT/IAM owners approve the exact actor,
account-ownership, grant-transition, audit, conflict, and retry contracts.

Reception may open an audited first-visit verification request only for an
approved pre-registration appointment, its original restricted Portal account,
and an explicitly selected same-hospital clinical Patient record. The request
stores actor/timestamp provenance and later opaque evidence references; it does
not change appointment fields, create an account link, or infer identity from
demographic/contact equality. A candidate may be a canonical newly registered
PAT record (which remains unverified) or an existing non-merged record.

The separate review endpoint requires a configured enrollment policy adapter
that authorizes the verifier, validates evidence references and decision codes,
proves Portal-account ownership under the approved identity-proofing process,
and supplies a policy version. Initiator and reviewer must differ. Without
that adapter, review returns `PATIENT_ENROLLMENT_POLICY_UNAVAILABLE`; no Patient
verification state is advanced. Final PAT-to-IAM linkage has no enabled
operation and is reported as `FINAL_LINK_POLICY_REQUIRED` until its actor,
account-ownership, and grant-transition contract is explicitly approved.

Endpoints in this preparation:

- `POST /api/v1/patients/first-visit-appointments/{appointment_id}/verification/`
  creates/replays the Reception request; body is `{candidate_patient_id}` and
  `Idempotency-Key` is required.
- `GET` on the same URL returns only that appointment's hospital-scoped
  verification state.
- `POST /api/v1/patients/first-visit-verifications/{verification_id}/review/`
  accepts `{outcome, decision_code, evidence_references}` plus
  `Idempotency-Key`; it remains disabled until the policy adapter is approved
  and configured.

All current appointment ID, `portal_user`, status, and history values are
preserved by these request/review operations. The link itself remains blocked.
