# FR-ADM, FR-IAM and FR-SYS closure V5

Baseline `24f0b3b` on `feat/adm-iam-sys-gap-closure`. Changes are local and have not been deployed. No shared database or production configuration was changed.

## Eight outstanding requirements

| ID | Previous | Exact gap | Class | Correction and evidence | Final software status | Activation or acceptance |
| --- | --- | --- | --- | --- | --- | --- |
| ADM-08 | Partial | Actual document consumers and regional report template handling needed evidence | B/C | Corrected duplicate preview header; verified authorized Telugu invoice and Hindi prescription PDFs; verified regional report PDF and XLSX template header/footer. | Implemented for tested consumers | Clinical language review remains with the hospital; no clinical translation approval is asserted. |
| ADM-10 | Partial | No approved shared departmental approval contract specifies actions, transitions, authority or separation of duties | D | Existing Finance and Procurement approval services retained. No generic workflow or authority invented. | Partial | Domain owners must decide scope and authority. |
| IAM-06 | Partial | Direct department-scoped patient and EMR reads lacked the active department context | A/B/C | Corrected scoped permission context while retaining object checks. Focused appointment, patient, bed/clinical and EMR denial tests passed. | Implemented for verified paths | No new access policy activated by deployment. |
| IAM-07 | Partial | Private clinical document and export paths needed scoped execution evidence | B/C | Focused medical-record, prescription, patient portal and reporting tests passed. Patient receipt now rejects invoices with missing or mismatched hospital scope. | Implemented for verified paths | Unscoped legacy receipts require owner data correction; no data was changed. |
| IAM-12 | Partial | Grant-specific monitoring, revocation and history had no approved access contract; individual eligibility conflicts with the documented role-policy interface | A/D/E | Added default-off oversight gate, separate hospital-scoped permission definitions, API and UI, revocation audit and scoped tests. Local individual eligibility enforcement and administration controls are present. | Partial pending security decision | Individual eligibility conflict requires owner decision. Oversight and emergency access remain opt-in. |
| SYS-04 | Partial | Clinical PDF and private-document events missing from audit presets | B/C | Added canonical clinical and document events to scoped presets. Focused audit, EMR, medical-record, prescription and portal tests passed. | Implemented for inspected producers | No audit access broadened. |
| SYS-05 | Partial | Financial audit coverage needed actual billing and finance producer evidence | C | Focused invoice PDF, journal posting and hospital-scoped finance audit tests passed; existing financial preset includes canonical Finance, Billing, Payments and portal events. | Implemented for inspected producers | Existing hospital audit permissions retained. |
| SYS-07 | Partial | Export producer and scoped export evidence incomplete | C | Reporting PDF/XLSX, medical-record export and audit CSV tests passed. Preset test includes reporting, medical-record, inventory and quality export actions. | Implemented for inspected producers | Existing view/export permission checks retained. |

## Counts

- FR-ADM 9/10
- FR-IAM 11/12
- FR-SYS 14/14
- Total 34/36

Counts retain IAM-12 as partial until the security-policy conflict is resolved. Software checks are focused and do not constitute formal acceptance or a complete regression.

## Policy decisions

| ID | Decision and reason | Options and recommendation | Proposed values and implications |
| --- | --- | --- | --- |
| ADM-10 | Should departmental approvals remain domain-owned or become a shared workflow? No shared action/authority contract is approved. | Recommend retaining domain-owned approval until owners identify specific actions and independent approvers. A shared workflow requires an approved action matrix, transition rules, delegation, and audit ownership. | No generic permissions or thresholds configured. Delaying leaves existing workflows intact and shared approvals unavailable. |
| IAM-12 | Should emergency eligibility be role-policy-wide or require individual approval? The earlier handoff describes role-policy-wide access; the local implementation adds individual eligibility. | Recommend explicit individual approval for least privilege, subject to hospital security approval. Role-policy-only preserves the documented interface but grants a wider eligible population. | Local individual approval is revocable and audited; it can block urgent access until assigned. Confirm the policy before deploying this change. |
| IAM-12 | Who may monitor, revoke and inspect grant history? Existing broad user administration permission is insufficient. | Recommend separate hospital-wide view, cancel and event-history permissions with independent revocation. Alternatively leave administrative oversight disabled. | Proposed `break_glass_grant:view`, `break_glass_grant:cancel`, `break_glass_event_history:view`; no role bindings. Both activation flags default false. Recommend read-only patient scope, 30-minute duration and 24-hour review as proposals only; hospital approval is required. Notification groups and escalation remain unavailable until execution exists. |

The automated approval review rejected removal of individual eligibility enforcement, routing, tests and UI because it considered the change a persistent weakening of emergency access security. No bypass was attempted. The local implementation therefore remains subject to the owner decision above. No deployment is authorized.

## External dependencies

- ADM-10 requires domain-owner approval of covered actions, approver roles, separation of duties, transitions, delegation and audit behavior.
- IAM-12 requires hospital security approval of the eligibility model and hospital role bindings for oversight. Enablement also requires a published policy and reviewed deployment configuration. Notification and escalation execution are unsupported and rejected by validation.
- Legacy invoices without hospital scope cannot produce a patient receipt through the portal. The billing data owner must resolve such records through an approved process. No production data was inspected.

## Technical evidence

Focused isolated PostgreSQL tests included `iam/test_break_glass.py`, `administration/test_presentation_closures.py`, `audit/test_audit_presets.py`, `audit/test_scoped_export.py`, the regional invoice and prescription tests, the patient portal identity/PDF test, delegated patient access, scoped EMR and medical-record tests, financial audit and journal tests, and report PDF/XLSX authorization and template tests. The final focused run passed 15 tests. Other focused runs passed the named integration checks. An earlier portal test exposed an unscoped synthetic invoice; its fixture now supplies the hospital and an additional assertion verifies denial for unscoped receipts. An overlapping audit preset expectation was corrected and rerun.

The TypeScript comparison reports 160 diagnostics against 160 in the recorded baseline, with zero added or removed diagnostic lines. The production build is still blocked by those existing errors. `makemigrations --check --dry-run` reported no model changes before the new permission-only migration. IAM migration 0023 registers three unassigned permission definitions; it grants no roles and does not enable access. The focused test database applied the migration.

Changed areas include administration presentation, audit presets, billing and prescription tests, patient and EMR scoped views, IAM oversight and its UI, report export formatting and tests, and the default-off setting. The complete file list is available from `git diff --stat` and untracked migration status.

No new local commits have been made. Baseline SHA is `24f0b3b`; the working tree contains the scoped uncommitted changes. No push, merge, production migration, website restart or full regression was performed.

### Changed files at report time

```text
 M backend/apps/administration/presentation_views.py
 M backend/apps/audit/test_audit_presets.py
 M backend/apps/audit/views.py
 M backend/apps/billing/test_a2_invoice_lifecycle.py
 M backend/apps/emr/views.py
 M backend/apps/iam/serializers.py
 M backend/apps/iam/services.py
 M backend/apps/iam/test_break_glass.py
 M backend/apps/iam/urls_catalog.py
 M backend/apps/iam/views.py
 M backend/apps/patients/portal_views.py
 M backend/apps/patients/test_portal.py
 M backend/apps/patients/views.py
 M backend/apps/prescriptions/tests.py
 M backend/apps/reporting/exports.py
 M backend/apps/reporting/tests.py
 M backend/config/settings/base.py
 M docs/integration/FR-IAM-12_BREAK_GLASS_HANDOFF.md
 M frontend/src/features/administration/AccountAccessPage.tsx
 M frontend/src/features/administration/AdministrationWorkspace.tsx
 M frontend/src/features/administration/BreakGlassPolicyPanel.tsx
?? backend/apps/iam/migrations/0023_break_glass_oversight_permissions.py
?? docs/audits/FR_ADM_IAM_SYS_CLOSURE_V5.md
```

### Focused execution evidence

- Final run, 15 passed: `iam/test_break_glass.py`, `audit/test_audit_presets.py`, `reporting/tests.py::test_regional_report_export_uses_hospital_template_for_pdf_and_xlsx`, and `patients/test_portal.py::test_patient_portal_identity_isolation_release_gates_and_pdfs`.
- Additional passing checks included `audit/test_scoped_export.py`, `medical_records/tests.py::test_mrd_requests_consent_release_export_pdf_amendments_and_retention`, `finance/tests.py::test_journal_posting_balances_audits_and_preserves_posted_entry`, `finance/tests.py::test_finance_audit_history_excludes_other_hospital_resources`, and `reporting/tests.py::test_rpt_pdf_excel_export_security_rbac_parity_and_formula_neutralization`.
- Scoped access checks included `appointments/tests.py::test_rbac_department_isolation_and_unauthenticated_denials`, `patients/test_b_cp02_patient_management.py::test_r05_hospital_wide_patient_scope_and_cross_module_boundaries`, `medical_records/tests.py::test_mrd_rbac_department_isolation_and_mortuary_contract`, `emr/test_emr_extended.py` scoped doctor and nursing tests, and `prescriptions/tests.py::test_non_formulary_mixed_prescription_validation_safety_pdf_emr_and_isolation`.
- Regional invoice and prescription API tests exercised real PDF rendering and denied unauthorized access. Report PDF rendering used real regional rendering with a spy to inspect the resolved template.
