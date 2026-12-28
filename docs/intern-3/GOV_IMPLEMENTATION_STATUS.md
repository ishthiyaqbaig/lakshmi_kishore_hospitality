# GOV implementation status and SRS traceability

**Scope:** FR-GOV Government Healthcare Schemes and necessary GOV → Patient/Insurance/Billing/Payments/Finance integration boundaries.

**Repository baseline:** branch `integration/full-stack-44-modules`, HEAD `b023d0ff4073a84bcb2250d2fa0b82b50cea2f16`.

**Validation boundary:** source review and static checks only. Regression tests were written but not executed. No migrations, database writes, Neon, Docker or browser runtime were used. No commit or push was made. Existing unrelated and prior-task changes were preserved.

## Requirements reviewed

- `NextCare Hospital Management & ERP.docx`, FR-GOV: scheme master/rules; beneficiary identification and eligibility documentation; package/treatment information; authorization and claim documentation; claim status and settlement tracking; patient contribution where applicable; utilization reporting. Dependencies: Patient, Insurance, Billing and approved scheme policies/interfaces. Acceptance: cases can be tracked without marking unverified eligibility or authorization as approved.
- `LAKSHMI KISHORE SUPER SPECIALITY HOSPITAL.docx`, section 31, FR-GOV: applicable government schemes subject to empanelment and approved interfaces; the same functional families; acceptance requires authorized tracking without representing unverified eligibility as approved coverage.
- The supplied Intern 3 allocation PDF is present and its page count was confirmed (17 pages), but no PDF text extraction utility/library is installed in this environment. Allocation-specific claims below are limited to the user-provided task brief, which identifies beneficiary eligibility review, package mapping, authorization and claim lifecycles, disabled external transmission, local audit, and no fabricated responses. The PDF was not independently text-verified.
- Existing GOV backend, tests, routes, IAM guards, frontend resource workspace and OpenAPI contract were inspected.

## Requirement-to-code matrix

| Requirement | Backend/API evidence | Frontend evidence | Classification and exact remaining gap |
|---|---|---|---|
| Scheme master and configurable rules | `GovSchemeRuleConfig`, `GovernmentSchemeInfo`, `GovSchemeCollectionView`, `upsert_scheme_rule`, hospital-scoped list/upsert, effective dates and active flag | Scheme configuration form and listing use `/government-schemes/schemes/` | **Partially implemented; configuration dependent.** Local configuration works in source. It does not prove official empanelment. Approved policy/rules, identifiers and role grants are not configured or runtime verified. No hard deletion; records are non-deletable. |
| Beneficiary identification and eligibility documentation | `GovBeneficiaryEnrollment`, patient/scheme linkage, scoped create/list, idempotency, unverified create invariant; new reviewer endpoint requires `FR-GOV beneficiary:approve`, records reviewer/time/notes, keeps `is_eligibility_verified=false`; external verification fails closed | Registration form is unverified by default; reviewer action is permission-gated and labeled local; status and reviewer fields display | **Local source implemented; official eligibility external-contract blocked.** External verification cannot run without approved gateway, credentials and contract. Local status cannot set government-confirmed flag. No reviewer role grants were changed. |
| Package/treatment information | `GovTreatmentPackage`, hospital/scheme/service scope checks, active package lookup, configured approved rate and effective scheme rule | Package configuration/list includes scheme, service and rate; note requires approved tariff input and supplies no default price | **Partially implemented; approved configuration dependent.** No official package tariff, package effective-date range, package history, clinical equivalence or treatment inclusion policy is supplied. The current model has only package active/inactive state and scheme-level effective dates; updates do not create a historical version ledger. |
| Authorization request and tracking | Create/submit/decide services and routes; package and limit validation; local decision audit/outbox; decision response now identifies local origin; missing official reference no longer blocks local decision | Create, local submit and local decision actions; local origin column and confirmation text | **Local lifecycle implemented; external authorization blocked.** A local decision no longer changes the generic IPD Insurance preauthorization to approved/rejected. External portal response/validity cannot be represented until an approved adapter exists. Decision records still use existing status enum values; clients must use `decision_origin`. |
| Claim documentation and status | Claim create, document-reference attach, submit, review, resubmit, contribution and settle routes; history, idempotency and hospital scope; external document binary upload and external claim submission fail closed; response identifies local submission/review origins | Claim create, document metadata/EMR/MRD reference, local submit/review/resubmit, actual contribution collection through existing PAY API, settlement advice entry | **Local workflow implemented in source; external/provider and binary storage blocked.** No electronic portal transmission, acknowledgement or binary upload is simulated. Claim lifecycle does not supply correction/cancellation or multi-submission external tracking. |
| Settlement tracking | `GovSchemeSettlement`, persisted advice/reference/date and amounts, claim reconciliation, durable outbox; requested Finance posting remains fail-closed absent mappings/consumer readiness | Settlement advice and invoice reconciliation workspaces distinguish recorded advice and local reconciliation | **Operational record implemented; Finance accounting and bank receipt not established.** A settlement advice is not bank evidence. Finance mapping/consumer acceptance and runtime reconciliation remain pending. |
| Patient contribution where applicable | `GovPatientContributionTrace` linked to canonical Payment; collection calls existing `record_payment`; claim amount/collected totals persist | Permission-gated actual contribution action against existing invoice payment contract | **Source integration present; runtime verification pending.** No contribution percentage is invented. Payment collection permissions/configuration and reconciliation remain unverified. |
| Scheme utilization reporting | Hospital-scoped `report:view`; report includes locally configured schemes, beneficiary and authorization status counts, package and claim counts/status counts, persisted claim/approved/settled/receivable amounts, assessed and collected contribution, scheme/date filters | Report resource with scheme/date filters, page navigation and status/amount columns; semantics label settlement advice and local activity | **Implemented in source; regression and runtime verification pending.** “Settled” is persisted scheme settlement advice, not verified bank receipt. Status counts do not determine eligibility. Date filters use record creation dates. |
| Security, audit and isolation | GOV actor context, active hospital grants, scoped permissions, object validation, append-only/non-deletable records, audit and idempotency; new review endpoint requires approve permission | Actions are gated by effective module/resource/action permissions | **Source controls present; runtime verification and owner role grants pending.** No IAM grants changed. Cross-hospital, department, concurrent action and attachment tests remain unwitnessed. |

## Source changes completed

- Added a dedicated beneficiary local evidence review endpoint; beneficiary registration cannot self-assign manual/rejected status, and local review never sets government eligibility verified.
- Relaxed the authorization database constraint so an approved local decision does not require a fabricated government reference. A migration removes the reference requirement while retaining the positive approved-amount invariant; it has not been applied.
- Kept local GOV authorization decisions from upgrading or rejecting the generic IPD Insurance preauthorization state. The decision audit/outbox identifies local origin.
- Expanded utilization reporting to include all claim statuses, beneficiary and authorization statuses, package counts, assessed versus collected patient contribution, hospital scope, optional scheme filter and creation-date range. Existing summary keys are retained where practical.
- Expanded the GOV frontend to expose existing scheme/package configuration, beneficiary registration/review, authorization create/local decision, claim document reference and local lifecycle, contribution, settlement advice, claim/invoice reconciliation, and utilization report endpoints.
- Added explicit local-only source labels and text. No permission catalog or role grants were changed.
- Updated the OpenAPI contract for the review action, local-origin fields, and report filters.
- Added backend and frontend regression assertions. These were not run.

## APIs and boundaries

- New: `POST /api/v1/government-schemes/beneficiaries/{beneficiary_id}/review/` (`beneficiary:approve`).
- Existing GOV APIs are surfaced in the workspace: schemes, packages, beneficiaries, authorizations, claims, claim documents, local submission/review/resubmission, contribution collection, settlement advice, reconciliation and utilization.
- External beneficiary verification and claim submission remain fail-closed. Protected binary document service remains unavailable without its approved dependency.
- Finance settlement event consumers and account mapping remain configuration/integration dependencies. No Finance journal or bank receipt is fabricated.
- Local authorization review is not copied into the generic IPD insurance preauthorization approval/rejection status.

## Migration and IAM

- Authored `backend/apps/government_schemes/migrations/0002_local_authorization_decisions.py`, dependent on `0001_initial`. It replaces the approved-reference constraint with a positive approved-amount constraint.
- Migration was not applied; deployment requires normal release review and schema compatibility checks.
- No IAM catalog/role grant migration was needed or added. Existing endpoint permissions are used. Approved reviewer/configuration role assignments remain an IAM owner action.

## Tests and verification

- Added regression coverage for prohibited beneficiary self-review, local reviewer status with eligibility remaining unverified, rejected beneficiary review, local authorization approval without an external reference, no IPD approved status from a local decision, local claim origin, and utilization status/contribution/settlement semantics.
- Added a frontend regression for permission-gated local beneficiary review and updated authorization decision interaction.
- Backend and frontend tests were not executed by instruction.
- Static review only; no live API, database, migration, Docker or browser verification. Runtime/security acceptance remains pending.

## Remaining decisions and blockers

1. Finance/Administration must supply the authoritative local scheme and package configuration and reviewer/configuration IAM role grants.
2. Hospital owner must confirm applicable empanelment records, policy sources, package tariffs, patient contribution rules and effective dates. This work contains no invented policy values.
3. Government authority/provider must approve the external interface, credentials, status/reference semantics, retries and acknowledgement contract before transmission/verification.
4. Document service owner must provide the authorized binary storage/scan contract.
5. Finance owner must approve GOV settlement accounting mappings, event-consumer acknowledgement and reconciliation rules.
6. Tests, migrations and runtime tenant/role/attachment checks remain unverified and must run only in an approved isolated environment after release approval.

## Verdict

**PARTIALLY IMPLEMENTED — source workflows and UI are materially connected, but GOV is not fully operationally accepted.** External verification/transmission, official empanelment, approved configuration, IAM role grants, Finance posting, protected binary storage and runtime/regression verification remain open.
