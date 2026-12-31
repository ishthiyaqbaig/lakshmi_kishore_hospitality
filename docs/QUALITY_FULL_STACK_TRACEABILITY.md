# FR-QLT implementation traceability — work in progress

Acceptance QLT-UI-002 and consolidated regression are suspended by the latest assignment.
This is an implementation register, not an acceptance or completion claim.

## Sources inspected

- Downloads/LAKSHMI KISHORE SUPER SPECIALITY HOSPITAL.docx: Section 49 FR-QLT,
  Section 50 FR-RPT, Section 52 audit and Part C architecture/security.
- Downloads/NextCare_Intern_Task_Allocation_and_Module_Responsibilities.pdf:
  revision 2, 17 December 2026, page 10, QLT ownership and completion conditions.
- Downloads/NextCare_Frontend_UX_and_Role_Dashboards.md: sections 7.9, 10 and reporting table.
- Repository quality models, initial migration, serializers, services, permissions, URLs,
  analytics contract, frontend Quality components and Patient Portal feedback contracts.
- Existing shared reporting exports are reusable without changing FR-RPT ownership.

IDs below are local traceability IDs for Section 49 bullets, not invented source IDs.

| ID/source | Backend/persistence | API | Frontend at audit | Authorization/audit | Status and missing work |
|---|---|---|---|---|---|
| Q49-01 Patient feedback | PatientPortalFeedback, canonical Patient Portal service | /patient/feedback/ | PatientPortalClinicalSections | Existing patient identity scope | PARTIALLY IMPLEMENTED: preserve intake; Quality retrieval/escalation integration |
| Q49-02 Complaint registration | QualityGrievance, canonical sequence/idempotency | /quality/grievances/ | Read-only QualityRecords | grievance create/view, hospital/department, creation history | PARTIALLY IMPLEMENTED: intake form |
| Q49-03 Assignment | assign_grievance, persisted owner/department | grievances/{id}/assign/ | Missing control | update plus lead restrictions; history/audit | PARTIALLY IMPLEMENTED: assignment UI |
| Q49-04 Incident reporting | QualityIncident, report_incident | /quality/incidents/ | Read-only list/detail | incident create/view, confidential predicates; history/audit | PARTIALLY IMPLEMENTED: registration |
| Q49-05 Medication documentation | IncidentDomain, prescription/MAR/context links | incidents/ | Missing form | canonical related-record validation | PARTIALLY IMPLEMENTED: form integration |
| Q49-06 Patient safety | IncidentDomain, patient/encounter links | incidents/ | Missing form | scoped context validation | PARTIALLY IMPLEMENTED: form integration |
| Q49-07 Infection control | InfectionControlRecord, canonical transitions | infections/, {id}/status/ | Read-only list/detail | infection_control permissions; history/audit | PARTIALLY IMPLEMENTED: registration/actions/history |
| Q49-08 Severity | QualitySeverity, approved category configuration | categories/, incidents/{id}/investigate/ | Chart present, editing missing | permission checks, severity history | PARTIALLY IMPLEMENTED: configuration/action UI |
| Q49-09 Investigation/review | incident findings/reviewer and grievance resolution | investigate/, resolve/ | Missing workflow | assigned actor/approver; append-only history | PARTIALLY IMPLEMENTED: initiation/review separation, findings retention, UI |
| Q49-10 CAPA | QualityCapaAction, parent links, status/verification | capas/, {id}/status/ | Read-only list/detail | owner/approver, independent verification, history | PARTIALLY IMPLEMENTED: registration/actions/history |
| Q49-11 Checklists | QualityAuditTemplate, QualityAuditRun | checklists/templates/, checklists/runs/ | Missing | configure/create/view, audit events | PARTIALLY IMPLEMENTED: approved execution guard, snapshot, completion and frontend |
| Q49-12 Resolution | incident/grievance/infection closure services | close/, resolve/, status/ | Missing controls | approval and CAPA guards | PARTIALLY IMPLEMENTED: action UI and scoped mutation checks |
| Q49-13 Indicators | scoped operational aggregation; no measurement model | indicators/ | Existing overview charts/filters | resource visibility before aggregation | IMPLEMENTED: preserve; configurable clinical targets not explicitly required by source |
| Q50 Quality reports | underlying incident/grievance/CAPA collections; reusable FR-RPT renderers | Missing Quality exports | Missing report controls | export permissions/audit required | PARTIALLY IMPLEMENTED: search/sort, PDF/XLSX/print |
| Q52 Audit | canonical record_audit_event + QualityStatusHistory | incident/grievance history | Missing history UI | confidential domain history separate from general audit | PARTIALLY IMPLEMENTED: remaining entity history and findings snapshots |
| Allocation p10 escalations | existing notification/outbox producers | workflow events | some links invalid | existing COM isolation | PARTIALLY IMPLEMENTED: valid links/event coverage; deadlines and recipients BLOCKED BY POLICY where not approved |

## Confirmed corrections in progress

Department-scoped grievance reads must not become hospital-wide because of role code.
Mutations must use the same scoped record predicates as reads. Audit runs must retain the
executed checklist snapshot; historical pre-snapshot runs must not be backfilled with a
possibly changed template. Investigation revisions must retain findings in protected history.

## Preserved baseline and restrictions

Historical regression: 58 unique, 53 passed, 5 failed, 0 skipped, exit 1. Both original
quality-e1 logs remain untouched. Earlier fixes do not discharge the five verification
obligations. No shared Neon writes or shared migrations; implementation migrations apply
only to the isolated preview after review. No clinical targets, deadlines or accreditation
standards are inferred from illustrative templates. Existing local commits remain intact.
