# Initial FR-WEB integration inspection

Baseline d3fd1a9 on feat/adm-iam-sys-gap-closure. V6 closure c1ddc8b is in history. Dedicated branch feat/web-dynamic-admin-integration.

Existing Django CMS models, public APIs, IAM permission checks and audit services are reused. The public React page contains static hospital details, service cards and fallback doctor profiles. Administration has no CMS workspace.

## Initial findings

- WEB-01 Identity and branding — PARTIALLY IMPLEMENTED. Canonical HospitalProfile and document branding exist; public presentation disconnected.
- WEB-02 Contact information — PARTIALLY IMPLEMENTED. Hospital contact API exists; public page contains hardcoded contact.
- WEB-03 Departments and specialties — BACKEND ONLY. Active department summaries exist; no public presentation controls.
- WEB-04 Doctor directory — PARTIALLY IMPLEMENTED. Doctor API exists; public directory falls back to hardcoded profiles and lacks publication control.
- WEB-05 Services and facilities — BACKEND ONLY. Service highlights have publication endpoints; public UI hardcodes services.
- WEB-06 Homepage — PARTIALLY IMPLEMENTED. Landing page fields exist; public homepage hardcoded.
- WEB-07 Announcements — NOT IMPLEMENTED. No public notices contract identified; staff communications must remain private.
- WEB-08 Pages — BACKEND ONLY. Page CMS endpoints exist; admin and public routes disconnected.
- WEB-09 Appointments — PARTIALLY IMPLEMENTED. Request intake and availability services exist; settings UI absent.
- WEB-10 Enquiries — BACKEND ONLY. Validated intake and triage endpoints exist; admin UI absent.
- WEB-11 Navigation and footer — PARTIALLY IMPLEMENTED. Published page navigation metadata exists; public links hardcoded.
- WEB-12 Media — PARTIALLY IMPLEMENTED. Canonical private document storage and document branding exist; public media boundary missing.
- WEB-13 Publishing workflow — PARTIALLY IMPLEMENTED. Status and audit exist; edits to published rows previously visible immediately.
- WEB-14 Permissions — PARTIALLY IMPLEMENTED. Backend IAM permission checks exist; separate settings publication permission needs verification.
- WEB-15 Dynamic rendering — DISCONNECTED. Public website largely uses static values and doctor fallback.
- WEB-16 Audit and integrity — PARTIALLY IMPLEMENTED. Canonical audit events exist; snapshots and content validation need focused checks.
