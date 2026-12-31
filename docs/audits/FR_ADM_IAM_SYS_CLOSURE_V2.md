# FR-ADM, FR-IAM and FR-SYS software closure evidence

Baseline `75709fb`, branch `feat/adm-iam-sys-gap-closure`. The prior register's final classifications are used as the previous status. The original register remains available in [the baseline register](FR_ADM_IAM_SYS_GAP_REGISTER.md).

## Classification matrix

API connectivity denotes code wiring unless an executed test is listed below. Partial includes unverified end-to-end coverage. A connected interface alone does not establish completion.

| Requirement ID | Previous status | Documented gap | Correction implemented | Backend status | Frontend status | API connectivity | Security status | Final classification |
|---|---|---|---|---|---|---|---|---|
| ADM-01 | Partial | Profile timezone and history | Existing profile form and audited patch (administration/HospitalProfilePage.tsx; administration/serializers.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Existing hospital scope | Partial — Profile workflow coverage remains focused |
| ADM-02 | Partial | Hospital isolation and dependencies | Retained scoped catalog services; guarded room deactivation (administration/services.py; beds/services.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Hospital scope and dependency guards | Partial — Bed allocation concurrency requires verification |
| ADM-03 | Partial | Hospital closures do not block scheduling | Versioned closure calendar with booking checks and UI (administration/closure_views.py; appointments/services.py; ClosurePanel.tsx) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Hospital lock and authorized API | Partial — Existing appointment rescheduling paths require coverage |
| ADM-04 | Partial | Occupied room safeguards | Added room deactivation guard (beds/services.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Existing bed permissions and active-resource guard | Partial — Allocation/deactivation concurrency remains unverified |
| ADM-05 | Partial | Historical overlap protection | Preserved tariff revision locking and history (administration/services.py#create_tariff_revision) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Existing authorized revision service | Partial — Broader tariff boundary tests pending |
| ADM-06 | Partial | Sequence UI disconnected | Connected authorized sequence creation and bounded patch UI (administration/views.py#DocumentSequenceListCreateView; NumberingPanel.tsx) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Counter immutable on patch | Partial — New panel not independently API-tested |
| ADM-07 | Missing | Managed branding and consumers absent | Versioned branding, validated image upload, shell and document consumers (administration/presentation.py; AppShell.tsx; common/pdf.py; reporting/exports.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Hospital-specific authorized updates | Partial — Regional rendering and finalized-document preservation need wider verification |
| ADM-08 | Missing | Versioned templates and rendering absent | Safe placeholders, preview, activation and hospital-specific document resolution (administration/presentation_models.py; presentation_views.py; prescriptions/pdf.py; billing/pdf.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Restricted placeholders and scoped selection | Partial — Report language selection and script shaping remain incomplete |
| ADM-09 | Partial | Dependency guards vary | Added room guard; retained department guards (beds/services.py; administration/services.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Historical references preserved | Partial — Other master-specific safeguards remain unverified |
| ADM-10 | Partial | Department-wide policy integration unverified | Preserved canonical module approval workflows (procurement/services.py; finance/services.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Existing maker-checker rules retained | Partial — No shared department policy contract established |
| IAM-01 | Partial | MFA and source limits | Retained challenge, source limits and session checks (iam/mfa.py; iam/services.py) | Connected; scoped checks | Existing IAM UI / scoped controls | Wired to canonical API | Server-side checks | Partial — Full login path coverage remains limited |
| IAM-02 | Partial | Delegation and enrollment | Retained scoped provisioning and initial password workflow (iam/views.py; iam/services.py; AdministrationWorkspace.tsx) | Connected; scoped checks | Existing IAM UI / scoped controls | Wired to canonical API | Bounded role assignments | Partial — Invitation enrollment and delegation coverage unverified |
| IAM-03 | Partial | Session revocation | Retained audited state changes and revocation (iam/services.py#admin_save_user_state) | Connected; scoped checks | Existing IAM UI / scoped controls | Wired to canonical API | Revoked sessions rejected | Partial — Concurrent revocation coverage pending |
| IAM-04 | Partial | Recovery proof and attempt persistence | Retained verified-channel recovery; added authenticated password change (iam/password_change.py; iam/contact_views.py; AccountSecurityPage.tsx) | Connected; scoped checks | Existing IAM UI / scoped controls | Wired to canonical API | Current password, MFA where enabled, session revocation | Partial — Recovery channels depend on configured providers |
| IAM-05 | Partial | Role management lacked safe delegation | Hospital role policies with separate step-up and restricted managed modules (iam/role_policy.py; role_policy_models.py; RolePolicyPanel.tsx) | Connected; scoped checks | Existing IAM UI / scoped controls | Wired to canonical API | Recent MFA and bounded overrides | Partial — Cross-module role overrides remain restricted |
| IAM-06 | Partial | Direct endpoint scope inconsistent | Corrected prescription list/detail scope and retained canonical scope helpers (prescriptions/views.py; iam/services.py) | Connected; scoped checks | Existing IAM UI / scoped controls | Wired to canonical API | Hospital and department checks | Partial — Cross-module endpoint and background coverage remains incomplete |
| IAM-07 | Partial | Patient and export scope coverage incomplete | Scoped patient dependency checks and retained emergency access controls (patients/dependencies.py; iam/permissions.py) | Connected; scoped checks | Existing IAM UI / scoped controls | Wired to canonical API | Domain-specific scope retained | Partial — Clinical exports and websocket coverage not fully verified |
| IAM-08 | Partial | Expiry and revocation feedback | Retained server expiry, MFA strength and revocation; password change revokes sessions (iam/mfa.py; iam/password_change.py; iam/authentication.py) | Connected; scoped checks | Existing IAM UI / scoped controls | Wired to canonical API | Server-side invalidation | Partial — Frontend expiry warning and privileged idle behavior need verification |
| IAM-09 | Partial | Throttle and lockout controls | Retained source throttling and bounded account lockout (iam/services.py; iam/unlock_views.py) | Connected; scoped checks | Existing IAM UI / scoped controls | Wired to canonical API | No bypass of lockout | Partial — Unlock interface coverage remains unverified |
| IAM-10 | Partial | Enrollment and enforcement | Retained TOTP, recovery codes and step-up; used for role policy and retirement (iam/mfa.py; iam/mfa_views.py; iam/mfa_admin.py) | Connected; scoped checks | Existing IAM UI / scoped controls | Wired to canonical API | Opt-in privileged enforcement | Partial — Enrollment rollout and enforcement policy require approval |
| IAM-11 | Partial | Actor scope and export | Scoped audit viewer and CSV export with dual permission checks (audit/views.py; audit/views.py; AuditExportButton.tsx) | Connected; scoped checks | Existing IAM UI / scoped controls | Wired to canonical API | Hospital scope, redaction, formula neutralization | Partial — Complete actor event coverage remains unverified |
| IAM-12 | Partial | Policy panel disconnected | Retained canonical emergency policy and review workflow (iam/services.py#activate_break_glass; BreakGlassPolicyPanel.tsx) | Connected; scoped checks | Existing IAM UI / scoped controls | Wired to canonical API | Patient-specific, auditable grant | Partial — Governance approval and full review-path verification remain |
| SYS-01 | Partial | Configuration consumer and status coverage | Retained typed allowlist, rollback and actual provider status integration (audit/health.py; SystemOperationsPanel.tsx; ProviderControls.tsx) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Authorized configuration, secrets excluded | Partial — Provider credentials and deployment checks pending |
| SYS-02 | Partial | Scoped export missing | Added scoped filtered export with audit (audit/views.py; common/audit.py; AuditExportButton.tsx) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Redacted and permission checked | Partial — Producer completeness unverified |
| SYS-03 | Partial | Filtered history | Actor, module and date filtering on audit explorer (AdministrationWorkspace.tsx; audit/views.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Restricted audit permission | Partial — Dedicated login preset coverage pending |
| SYS-04 | Partial | Producer scope incomplete | Added audit scope fields and patient dependency integration (audit/models.py; common/audit.py; patients/dependencies.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Sensitive data excluded from scoped export | Partial — Clinical producer coverage remains incomplete |
| SYS-05 | Partial | Filter and scope coverage | Retained financial producers and scoped viewer (audit/views.py; finance/services.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Restricted audit access | Partial — Financial producer coverage requires owner verification |
| SYS-06 | Partial | Permission change history | Audit hospital role policy changes and retain IAM audit events (iam/role_policy.py; audit/views.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Step-up required for policy changes | Partial — Full permission mutation coverage unverified |
| SYS-07 | Partial | Export authorization and history | Added audited scoped CSV export (audit/views.py; common/audit.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Dual permissions and redaction | Partial — Other domain export producers remain unverified |
| SYS-08 | Partial | Sanitized operational errors | Retained canonical operational error recording and audit filtering (audit/operational_errors.py; audit/views.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | No request bodies or exception messages | Partial — All producer paths not verified |
| SYS-09 | Partial | Execution and scheduling proof | Verified real encrypted PostgreSQL backup and restore on isolated infrastructure (audit/backup_services.py; SystemBackupPanel.tsx) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Explicit storage and target configuration | Partial — Production binaries, storage and worker setup required |
| SYS-10 | Partial | Manifest and isolated restoration | Verified synthetic document backup and restore with checksum manifest (audit/backup_services.py#_add_documents; _restore_documents) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Separate storage aliases and safe paths | Partial — Production document sources require configuration |
| SYS-11 | Partial | Verification action and integrity | Verified actual encrypted artifact and manifest (audit/backup_services.py#verify_backup; SystemBackupPanel.tsx) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Authenticated artifact checks | Partial — Operational storage failure coverage pending |
| SYS-12 | Partial | Real execution and locking | Fixed PostgreSQL nullable-join lock; verified separate approval and isolated restore (audit/backup_services.py#run_restore; test_restore_lock.py) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Target allowlist, independent approval | Partial — Production recovery policy remains unapproved |
| SYS-13 | Partial | Actual provider state | Connected provider configuration state to health UI (audit/health.py; SystemOperationsPanel.tsx; ProviderControls.tsx) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Authorized probes; no fabricated health | Partial — Worker and provider deployment checks pending |
| SYS-14 | Partial | Versioned rollback and retention | Retained audited rollback; added opt-in verified-copy retirement (audit/health.py; audit/retention.py; SystemBackupPanel.tsx) | Connected; scoped checks | Existing workspace / connected controls | Wired to canonical API | Recent MFA, retention opt-in and surviving copy | Partial — Retention policy approval and deployment configuration pending |

## Counts and closure gate

Previous complete 0, partial 34, missing 2. Final classifications remain conservative pending the evidence below. FR-ADM, FR-IAM and FR-SYS are **not marked owned implementation complete**. Twelve correction areas were addressed (presentation, branding, document consumers, closures, room guard, numbering UI, role policies, prescription scope, password change, audit export, retirement and provider status). This is a count of correction areas, not closed requirements. Corrections span document presentation, branding, calendar enforcement, room guards, numbering, role policy, prescription scope, password changes, audit scope/export, backup retirement, provider controls and restore locking.

## Remaining dependencies and gaps

- **A — owned software and verification:** complete regional translations and verify PDF shaping/RTL, report language selection and finalized document preservation; verify scheduling rescheduling and bed allocation concurrency; complete master activation and numbering integration tests. Verify session warnings, privileged idle policy and unlock UI. Complete producer-level audit and clinical/export/WebSocket authorization coverage with focused tests. These are not production configuration substitutes.
- **B — cross-module contracts:** department-wide approval policy requires canonical Procurement/Finance owner contracts; do not introduce a competing approval engine. Cross-module authorization needs endpoint-by-endpoint domain review. Automatic approval review rejected a broad direct-permission rewrite due to security and workflow risk. Overrides are limited to FR-IAM/ADM/SYS; other modules retain canonical permissions. Patient, clinical, financial and export producers require their owners' contract review.
- **C — deployment:** provide PostgreSQL client and OpenSSL binaries, isolated restore target credentials, separate storage aliases, encryption key, source document enumeration, worker/beat and provider credentials. Local real backup/restore succeeded with isolated infrastructure; production settings were not activated.
- **D — governance:** approve privileged MFA rollout, retention and backup retirement, emergency access/review and recovery target policies. Retirement is disabled by default. No unapproved clinical or retention policy was enabled.

## Verification

- Django system check passed. Migration consistency check reported no changes. Fresh isolated source `nextcare_recovery_source_20261229b` migrated successfully.
- Real service diagnostic used isolated PostgreSQL and local filesystem storage. Encrypted backup, verification, separate approval and restore succeeded into `nextcare_restore_diag_20261229b`. Post-restore verification found 382 tables and one synthetic document. PostgreSQL exposed a nullable outer-join lock error in `run_restore`, corrected with `select_for_update(of=("self",))`.
- Focused backend checks previously passed 10 tests covering presentation/closures (3), scoped export (1), role policy (1), password change (1), retirement (1), prescription lifecycle (1), reporting PDF/XLSX (1), IAM revoked isolation (1). Additional payments receipt and reporting export tests passed (2). `apps/audit/test_restore_lock.py::test_restore_worker_locks_only_request_with_nullable_approver_join` passed (1).
- Exact new backend tests passed: `test_presentation_versions_safe_render_and_hospital_isolation`, `test_presentation_api_requires_configuration_permission_and_preview_validates`, `test_operational_closure_blocks_booking_and_is_scoped`, `test_scoped_audit_export_requires_both_permissions`, `test_hospital_role_policy_requires_mfa_and_changes_effective_binding`, `test_password_change_revokes_sessions`, `test_retirement_requires_opt_in_mfa_and_preserves_verified_copy`, and `test_restore_worker_locks_only_request_with_nullable_approver_join`.
- Additional passing tests include `apps/payments/tests.py::test_pay_t15_t17_t18_t19_rbac_receipt_pdf_history_and_collections_summary` and `apps/reporting/tests.py::test_rpt_pdf_excel_export_security_rbac_parity_and_formula_neutralization`.
- Frontend `AdministrationWorkspace.test.tsx` and `ClosurePanel.test.tsx`: 7 passed. TypeScript diagnostics compared against `FR_ADM_IAM_SYS_TYPESCRIPT_DIAGNOSTICS.txt`: 160 baseline, 160 current, 0 added, 0 removed. Production build remains blocked by baseline errors.
- Pre-existing `test_workspace_switching_cross_department_and_nullable_department_scope` failed separately. Its assertions require both true and false for the same null-department permission query. The stricter denial was retained.
- New focused tests are in `administration/test_presentation_closures.py`, `audit/test_scoped_export.py`, `audit/test_retirement.py`, `audit/test_restore_lock.py`, `iam/test_role_policy.py`, `iam/test_password_change.py`, and `ClosurePanel.test.tsx`. Tests use isolated settings. No consolidated regression or formal visual acceptance was run.
- Shared Neon was not accessed. No push or merge. Local commit history preserves the baseline.

## Modified files

- `backend/apps/administration/models.py`
- `backend/apps/administration/urls.py`
- `backend/apps/administration/views.py`
- `backend/apps/appointments/services.py`
- `backend/apps/audit/backup_serializers.py`
- `backend/apps/audit/backup_services.py`
- `backend/apps/audit/backup_views.py`
- `backend/apps/audit/health.py`
- `backend/apps/audit/models.py`
- `backend/apps/audit/urls.py`
- `backend/apps/audit/views.py`
- `backend/apps/beds/services.py`
- `backend/apps/billing/pdf.py`
- `backend/apps/billing/views.py`
- `backend/apps/common/audit.py`
- `backend/apps/common/pdf.py`
- `backend/apps/iam/mfa.py`
- `backend/apps/iam/models.py`
- `backend/apps/iam/services.py`
- `backend/apps/iam/urls.py`
- `backend/apps/iam/views.py`
- `backend/apps/patients/dependencies.py`
- `backend/apps/payments/pdf.py`
- `backend/apps/prescriptions/pdf.py`
- `backend/apps/prescriptions/views.py`
- `backend/apps/reporting/exports.py`
- `backend/apps/reporting/services.py`
- `backend/config/settings/base.py`
- `backend/requirements.txt`
- `frontend/src/components/shared/AppShell.tsx`
- `frontend/src/features/administration/AdministrationWorkspace.test.tsx`
- `frontend/src/features/administration/AdministrationWorkspace.tsx`
- `frontend/src/features/administration/SystemBackupPanel.tsx`
- `frontend/src/features/administration/SystemOperationsPanel.tsx`
- `frontend/src/features/administration/api.ts`
- `frontend/src/features/iam/AccountSecurityPage.tsx`
- `backend/apps/administration/closure_models.py`
- `backend/apps/administration/closure_views.py`
- `backend/apps/administration/migrations/0003_document_presentation.py`
- `backend/apps/administration/migrations/0004_operational_closure.py`
- `backend/apps/administration/presentation.py`
- `backend/apps/administration/presentation_models.py`
- `backend/apps/administration/presentation_views.py`
- `backend/apps/administration/test_presentation_closures.py`
- `backend/apps/audit/migrations/0005_audit_scope.py`
- `backend/apps/audit/retention.py`
- `backend/apps/audit/test_restore_lock.py`
- `backend/apps/audit/test_retirement.py`
- `backend/apps/audit/test_scoped_export.py`
- `backend/apps/iam/migrations/0021_audit_export_permission.py`
- `backend/apps/iam/migrations/0022_hospital_role_policy.py`
- `backend/apps/iam/password_change.py`
- `backend/apps/iam/role_policy.py`
- `backend/apps/iam/role_policy_models.py`
- `backend/apps/iam/test_password_change.py`
- `backend/apps/iam/test_role_policy.py`
- `docs/audits/FR_ADM_IAM_SYS_CLOSURE_V2.md`
- `frontend/src/features/administration/AuditExportButton.tsx`
- `frontend/src/features/administration/ClosurePanel.test.tsx`
- `frontend/src/features/administration/ClosurePanel.tsx`
- `frontend/src/features/administration/NumberingPanel.tsx`
- `frontend/src/features/administration/PermissionCatalogPanel.tsx`
- `frontend/src/features/administration/PresentationPanel.tsx`
- `frontend/src/features/administration/ProviderControls.tsx`
- `frontend/src/features/administration/RolePolicyPanel.tsx`
