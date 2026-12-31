# GOV — Government Schemes, Quality & System Administration Complete Audit (SRS-Corrected)

**Audit Date:** 2026-12-31  
**Current Branch / HEAD:** `integration/full-stack-44-modules` / `54b9d0ec631796d08009ec47ab6b84cb6680440e` (+ uncommitted GOV & P0 implementations)  
**Total SRS Requirements:** 40 (`GOV-001` .. `GOV-040`)  
**Strict Verified Completion %:** **0.0% (0 / 40)** *(implementation-only phase; tests not yet executed)*  
**Implemented — Verification Pending:** **97.5% (39 / 40)**  

| Status | Count |
|---|---:|
| FULLY IMPLEMENTED AND VERIFIED | 0 |
| IMPLEMENTED — VERIFICATION PENDING | 39 |
| PARTIALLY IMPLEMENTED | 0 |
| NOT IMPLEMENTED | 0 |
| BLOCKED — POLICY/OWNER APPROVAL | 0 |
| BLOCKED — EXTERNAL INTERFACE/EMPANELMENT | 1 |

*(Note: External government scheme portal connectivity & binary `apps.documents` storage remain fail-closed `424` adapters separate from local `GOV-006`, `GOV-007`, `GOV-010`, and `GOV-011` workflows.)*

---

## Corrected SRS Requirement-by-Requirement Audit (40 Requirements)

### Part A: Quality & Incident Management (`FR-QLT §49`)

| ID | SRS Description | Previous Status | Final Source Status | Backend & DB Evidence | Frontend Evidence | IAM & Isolation | Remaining Gaps / Blockers |
|---|---|---|---|---|---|---|---|
| GOV-001 | Quality category & severity configuration | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `QualityCategoryConfig`, `QualityCategoryCollectionView` | `QualityConfiguration.tsx`, `QualitySettings.tsx` | `FR-QLT:category:*`, hospital-scoped | Runtime verification |
| GOV-002 | Quality incident & grievance registration | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `QualityIncident`, `QualityGrievance` | `QualityIncidents.tsx`, `QualityGrievances.tsx` | `FR-QLT:incident/grievance:create` | Runtime verification |
| GOV-003 | **Quality status history and audit trail** | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `QualityStatusHistory`, `QualityEntityHistoryView` (`/quality/history/<resource>/<id>/`) | `QualityRecordActions.tsx` live paginated history timeline | `FR-QLT:*:view`, hospital/dept-scoped | Runtime verification |
| GOV-004 | **Quality indicator analytics API and dashboard** | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `QualityIndicatorReportView`, `QualityMeasurement*` (`measurements.py`) | `QualityOverview.tsx`, `QualityMeasurements.tsx` | `FR-QLT:indicator/measurement:view` | Runtime verification |
| GOV-015 | Medication & patient-safety incident documentation | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `QualityIncident` (`IncidentDomain`, `prescription_id`, `nursing_assessment_id`) | `QualityIncidents.tsx`, `QualityMutation.tsx` | Confidential predicates | Runtime verification |
| GOV-016 | Incident assignment & investigation | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `QualityIncidentAssignView`, `InvestigateView`, `QualityWorkflowView` | `QualityRecordActions.tsx` | `FR-QLT:incident:update/approve` | Runtime verification |
| GOV-017 | Grievance assignment, resolution & closure | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `QualityGrievanceAssignView`, `ResolveView`, `CloseView` | `QualityGrievances.tsx`, `QualityRecordActions.tsx` | `FR-QLT:grievance:*` | Runtime verification |
| GOV-018 | Patient feedback registration & escalation | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `QualityFeedbackView` (`GET`/`POST` `/quality/feedback/`), `linked_grievance_*` | `QualityFeedback.tsx` | `FR-QLT:grievance:view/create` | Runtime verification |
| GOV-019 | Infection-control event tracking | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `InfectionControlRecord`, `infections/`, `status/` | `QualityInfections.tsx` | `FR-QLT:infection_control:*` | Runtime verification |
| GOV-020 | CAPA management & independent verification | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `QualityCapaAction`, `capas/`, `status/` (SoD enforced) | `QualityActions.tsx`, `QualityRecordActions.tsx` | `FR-QLT:capa:*` | Runtime verification |
| GOV-021 | Quality audit checklist templates & runs | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `QualityAuditTemplate/Run`, `QualityAuditTemplateLifecycleView` (`activate`/`retire`), `QualityWorkflowView` | `QualityAudits.tsx` | `FR-QLT:audit_checklist:*` | Runtime verification |
| GOV-022 | **Security/compliance evidence reporting and approved retention/disposal workflow** | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `ComplianceEvidenceRecord` (`audit` `0006`), `compliance_views.py` (`/compliance-evidence/*`) | `ComplianceEvidencePanel.tsx` | `FR-SYS:audit:view/configure/approve/export`, hospital-scoped | Retention durations/disposal activation remain policy-gated (`FR_SYS_RETENTION_POLICY_ENABLED=False`); runtime verification |
| GOV-023 | **External government scheme eligibility/authorization interface, subject to hospital empanelment and approved scheme interface** | BLOCKED — POLICY | **BLOCKED — EXTERNAL INTERFACE/EMPANELMENT** | `GovExternalRequestLog` (`government_schemes` `0003`), `external-requests/`, fail-closed `424` adapter | `OperationalModuleWorkspace.tsx` (`External portal request log`) | `FR-GOV:beneficiary:view/approve`, hospital-scoped | Live govt portal interface, empanelment & credentials unavailable (local tracking implemented) |
| GOV-024 | **Incident and grievance traceability through investigation, CAPA and authorized closure** | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `QualityWorkflowView`, `QualityEntityHistoryView`, CAPA closure guards | `QualityRecords.tsx`, `QualityRecordActions.tsx` | `FR-QLT:*:approve` | Runtime verification |
| GOV-025 | **Scheme financial transaction and settlement tracking** | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `GovFinancialTransactionListView` (`/financial-transactions/`), `GovSchemeSettlement`, `reconcile/` | `OperationalModuleWorkspace.tsx` (`Scheme financial transactions & settlements`) | `FR-GOV:claim:view`, hospital-scoped | FIN GL posting remains pending approved mappings; runtime verification |

### Part B: Government Healthcare Schemes (`FR-GOV §31`)

| ID | SRS Description | Previous Status | Final Source Status | Backend & DB Evidence | Frontend Evidence | IAM & Isolation | Remaining Gaps / Blockers |
|---|---|---|---|---|---|---|---|
| GOV-005 | **Scheme master configuration** | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `GovSchemeRuleConfig`, `GovSchemeCollectionView`, `GovSchemeLifecycleView` (`activate`/`suspend`/`retire`) | `OperationalModuleWorkspace.tsx` (`GOV` Schemes) | `FR-GOV:scheme_rule:*`, hospital-scoped | Runtime verification |
| GOV-006 | **Beneficiary identification and enrollment** | BLOCKED — EXTERNAL | **IMPLEMENTED — VERIFICATION PENDING** | `GovBeneficiaryEnrollment`, `GovBeneficiaryCollectionView`, `GovBeneficiaryDetailView` (`PATCH`) | `OperationalModuleWorkspace.tsx` (`Beneficiary registrations` + edit) | `FR-GOV:beneficiary:*`, hospital-scoped | Runtime verification |
| GOV-007 | **Eligibility documentation** | BLOCKED — EXTERNAL | **IMPLEMENTED — VERIFICATION PENDING** | `GovBeneficiaryReviewView` (local review; `is_eligibility_verified=false` invariant; external `424` adapter separate) | `OperationalModuleWorkspace.tsx` (`Record local eligibility evidence review`) | `FR-GOV:beneficiary:approve` | External portal `424` separate; runtime verification |
| GOV-008 | Package and treatment configuration | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `GovTreatmentPackage`, `GovTreatmentPackageVersion` (`0004`), `effective_from/to`, `activate`/`retire`, `versions/` | `OperationalModuleWorkspace.tsx` | `FR-GOV:package:*` | Package rates remain policy-configured; runtime verification |
| GOV-009 | **Authorization tracking** | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `GovSchemeAuthorization`, `authorizations/`, `submit/`, `decide/`, `resubmit/` | `OperationalModuleWorkspace.tsx` (`Authorization requests`) | `FR-GOV:authorization:*` | Runtime verification |
| GOV-010 | **Scheme claim documentation** | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `GovClaimDocument` (`0004` verification fields), `GovClaimDocumentVerifyView` (`/verify/`), `424` binary fail-closed | `OperationalModuleWorkspace.tsx` | `FR-GOV:claim_document:*` | Binary upload fails closed `424` until `apps.documents` exists; runtime verification |
| GOV-011 | **Scheme claim status tracking** | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `GovSchemeClaim`, `GovClaimStatusEvent`, `claims/`, `submit/`, `review/`, `resubmit/` | `OperationalModuleWorkspace.tsx` (`Claims, documents and local review`) | `FR-GOV:claim:*` | Runtime verification |
| GOV-012 | **Scheme settlement tracking** | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `GovSchemeSettlement` (`0004` reversal fields), `settle/`, `settle/reverse/`, `reconcile/` | `OperationalModuleWorkspace.tsx` | `FR-GOV:settlement:*` | FIN GL mapping for `gov.claim.settled.v1` policy-pending; runtime verification |
| GOV-013 | **Patient contribution recording** | BLOCKED — POLICY | **IMPLEMENTED — VERIFICATION PENDING** | `GovPatientContributionTrace`, `collect-contribution/` → `payments.record_payment` | `OperationalModuleWorkspace.tsx` (`Record patient contribution payment`) | `FR-GOV:contribution:create` | Runtime verification |
| GOV-014 | Scheme utilization reporting | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `GovSchemeUtilizationView`, `GovSchemeUtilizationExportView` (`/utilization/export/`) | `OperationalModuleWorkspace.tsx` (`Scheme utilization report`) | `FR-GOV:report:view` | Runtime verification |

### Part C: System Administration, Audit & Backup (`FR-SYS §52`)

| ID | SRS Description | Previous Status | Final Source Status | Backend & DB Evidence | Frontend Evidence | IAM & Isolation | Remaining Gaps / Blockers |
|---|---|---|---|---|---|---|---|
| GOV-026 | **System configuration** | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `SystemConfiguration`, `SystemConfigurationView` | `SystemOperationsPanel.tsx` | `FR-SYS:audit:view/configure` | Runtime verification |
| GOV-027 | **User activity monitoring** | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `AuditEventListView` (`/api/v1/audit/events/`) | `SystemAuditPanel.tsx` | `FR-SYS:audit:view`, hospital-scoped | Runtime verification |
| GOV-028 | **Login history** | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `AuditEventListView` (`preset=login`) | `SystemAuditPanel.tsx` (`Login history` tab) | `FR-SYS:audit:view` | Runtime verification |
| GOV-029 | Clinical record access audit | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `AuditEventListView` (`preset=clinical`) | `SystemAuditPanel.tsx` (`Clinical access` tab) | `FR-SYS:audit:view` | Runtime verification |
| GOV-030 | Financial transaction audit | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `AuditEventListView` (`preset=financial`) | `SystemAuditPanel.tsx` (`Financial` tab) | `FR-SYS:audit:view` | Runtime verification |
| GOV-031 | Permission and role change audit | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `AuditEventListView` (`preset=permissions`) | `SystemAuditPanel.tsx` (`Permissions` tab) | `FR-SYS:audit:view` | Runtime verification |
| GOV-032 | Data export audit | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `AuditEventListView` (`preset=exports`), `AuditEventExportView` | `SystemAuditPanel.tsx` (`Data exports` tab) | `FR-SYS:audit:view/export` | Runtime verification |
| GOV-033 | System error logging | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `record_operational_error`, `OperationalErrorListView` (`/audit/errors/`) | `SystemAuditPanel.tsx` (`System errors` tab) | `FR-SYS:audit:view` | Runtime verification |
| GOV-034 | Automated database backups | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `SystemBackupListCreateView`, `SystemBackupScheduleView` | `SystemBackupPanel.tsx` | `FR-SYS:backup:*` | Runtime isolated backup verification |
| GOV-035 | File storage backups | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `backup_services.py` (`FR_SYS_DOCUMENT_BACKUP_SOURCES`), `SystemBackupRunSerializer` (`file_storage_status`), `SystemBackupRetryView` | `SystemBackupPanel.tsx` (DB vs file storage + retry) | `FR-SYS:backup:*` | External storage sources fail closed until configured; runtime verification |
| GOV-036 | Backup verification | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `SystemBackupVerifyView`, `verify_system_backup` | `SystemBackupPanel.tsx` (`Verify artifact`) | `FR-SYS:backup:update` | Runtime verification |
| GOV-037 | Controlled restoration | VERIFICATION PENDING | **IMPLEMENTED — VERIFICATION PENDING** | `SystemRestoreRequestListCreateView`, `approve/`, `reject/` (SoD) | `SystemBackupPanel.tsx` (`Request restore`, `approve`/`reject`) | `FR-SYS:restore:*` | Runtime isolated restore verification |
| GOV-038 | **System health monitoring** | PARTIALLY IMPLEMENTED | **IMPLEMENTED — VERIFICATION PENDING** | `SystemHealthView`, `probe_health` (DB, cache, storage, worker, backup) | `SystemOperationsPanel.tsx` | `FR-SYS:audit:view` | Runtime verification |
| GOV-039 | **Authorized configuration history** | BLOCKED — POLICY | **IMPLEMENTED — VERIFICATION PENDING** | `SystemConfigurationHistoryView` (`actor_username`, `key`, `date_from/to`), `RollbackView` | `SystemOperationsPanel.tsx` | `FR-SYS:audit:view/configure` | Runtime verification |
| GOV-040 | **Audit record retrieval by authorized users** | BLOCKED — POLICY | **IMPLEMENTED — VERIFICATION PENDING** | `AuditEventListView` (logs `sys.audit.viewed`), `AuditEventExportView` | `SystemAuditPanel.tsx` | `FR-SYS:audit:view/export` | Runtime verification |
