# NextCare Hospital Management & ERP Platform

**Lakshmi Kishore Super Speciality Hospital (`LKSH`)** — Centralized Single-Hospital Modular Monolith<br>
**UI/UX Baseline:** NextCare V4 (`ADR-001` — [nextcare_v4_revised.html](docs/design/nextcare_v4_revised.html)) · **Currency:** `INR` · **Timezone:** `Asia/Kolkata` (`IST`) · **License:** [MIT](LICENSE) (`OD-10`)

> **Repository Status Summary (Synthetic Development Only — `dev complete != hospital production UAT`):**
> - **Accepted Sprint 1 Baseline:** `integration/sprint-01` (`37f48d9`) closed via PR `#31` (`12 / 44` core modules, `384` dual-environment test runs, owner acceptance `G7`/`G8`).
> - **`origin/main` (`1d633e7`, `315` OpenAPI paths):** Contains Sprint 1 + Clinical Refinements + Developer C (`FR-LAB`, `FR-RAD`, `FR-PHM`, `FR-BBK`, `FR-RX` — PR `#72`) + Developer D (`FR-HR`, `FR-ATT`, `FR-PRL`, `FR-CSSD`, `FR-HSK`, `FR-AST`, `FR-DIE`, `FR-AMB` — PR `#39`/`#48`/`#51`/`#52`/`#53`/`#54`/`#58`/`#60`/`#61`) + public homepage/patient preview refinements (PR `#43`/`#66`).
> - **`origin/next_implementations` (`bac53ca`, `309` OpenAPI paths):** Contains Developer B's CI-verified module implementations integrated via PR `#49` (`FR-PAT`), `#56` (`FR-APT`), `#62` (`FR-QUE`), `#63` (`FR-OPD`), `#64` (`FR-EMR`), `#65` (`FR-BED`), `#67` (`FR-IPD`), `#68` (`FR-NUR` inpatient), `#69` (`FR-ER`), `#70` (`FR-ICU`), `#71` (`FR-OT`), `#74` (`FR-MAT`), and `#75` (`FR-POR`), synchronized earlier with `main` via PR `#55`/`#59`.
> - **Current Feature Branch (`implement_hospital_website` @ `643650d`, `328` OpenAPI paths):** Adds `FR-WEB` (`apps.website` public CMS, discovery, enquiry & appointment request backend) on top of `next_implementations`, awaiting CI and PR merge before final cross-branch integration between `main` and `next_implementations`.

---

## 1. Project Overview, Hospital Scope & Principles

NextCare is a centralized, single-hospital **Hospital Management System (HMS)** and **Enterprise Resource Planning (ERP)** modular monolith designed for **Lakshmi Kishore Super Speciality Hospital (`LKSH`, Andhra Pradesh, India)**. The target specification spans **44 FRD modules** (`FRD §§9–52`) and **24 NextCare V4 portal experiences** (`0..23`) unified behind one Django IAM identity store and PostgreSQL database:

- **V4 Department-Specific Portals (`ADR-001`, `ADR-002`):** Staff portals authenticate through `/login/<slug>` against one `iam.User` ledger (`POST /api/v1/auth/login/`) with server-enforced role, department, workspace grant, action, and patient scope (`401`/`403`/`404`/`409`). Patient Portal (`FR-POR`, `/portal/patient`) and Public Website (`FR-WEB`, `/public` / `/`) remain strictly isolated from staff workspaces.
- **UI Baseline & Localization:** Follows [nextcare_v4_revised.html](docs/design/nextcare_v4_revised.html) design tokens (`#F8FAFC` / `#087F80` / `#102D43`), light/dark theme toggle, OS `prefers-reduced-motion` support, and English (`en`) / Telugu (`te`) interface support.
- **Safety & Governance Controls:** Unapproved hospital policies (`[POL]`/`[COND]`) and external vendor adapters (payment gateway, SMS/WhatsApp/Email, telemedicine video, PACS/analyzers, biometric devices) fail closed (`424` / explicit guards) rather than fabricating clinical or financial behavior.

---

## 2. Architecture & Technology Stack

- **Backend:** Python `3.11.9`, Django `5.2` LTS, Django REST Framework, `drf-spectacular` (OpenAPI 3.0.3), Django Channels + `channels-redis`, `uvicorn[standard]` ASGI, Celery + Celery Beat, PostgreSQL `18` (`psycopg[binary]`, `btree_gist` exclusion constraints), `reportlab` (PDFs), `openpyxl`, `pytest` / `pytest-django`, `ruff`.
- **Frontend:** Node `v24.12.0` (`npm 11.6.2`), React `19`, TypeScript `~5.7.2`, Vite `6`, React Router `7`, Tailwind CSS `3`, shadcn/ui utilities (`class-variance-authority`, `clsx`, `tailwind-merge`), `lucide-react`, `recharts`, Vitest + Testing Library, ESLint `9`, Prettier.
- **Async, Realtime & Audit Contracts:**
  - Dedicated Redis DBs: `/0` cache, `/1` Celery broker, `/2` Celery result backend, `/3` Django Channels.
  - Durable transactional `IntegrationOutbox` / `IntegrationInbox` (`CELERY_TASK_DEFAULT_QUEUE=celery`) with `on_commit` dispatch and Celery Beat recovery (`recover-pending-billing-charge-outbox`), `RequestIdempotency` two-phase lease fencing, append-only `AuditEvent`, and persistent scoped `Notification` producers + WebSocket delivery.
  - OpenAPI & event schemas: [nextcare-v1.yaml](contracts/openapi/nextcare-v1.yaml), [billing.charge_requested.v1.schema.json](contracts/events/billing.charge_requested.v1.schema.json), [realtime.envelope.v1.schema.json](contracts/events/realtime.envelope.v1.schema.json).

---

## 3. Sprint 1 Objectives, Milestones & Achievements

1. **Accepted Core Clinical & Revenue Spine (Sprint 1 PR `#31`):** Delivered centralized IAM (`16` roles, `24` V4 workspaces), Hospital Administration masters/tariffs/sequences, Patient Registration, Appointment scheduling with PostgreSQL overlap prevention, Queue & zero-PHI public token display, OPD consultations, EMR clinical notes/allergies/diagnoses, Prescriptions + Rx PDFs, Outpatient Nursing, Billing inbox reconciliation + Invoice PDFs, Payments/Receipts/Maker-Checker Refunds, and `20` shared notification producers.
2. **Developer C Diagnostics, Pharmacy & Blood Bank Expansion (Merged to `main`, PR `#42`–`#47`, `#72`):** Implemented `FR-LAB`, `FR-RAD`, `FR-PHM`, `FR-BBK` (request intake & traceability), and `FR-RX` completion, plus canonical routing restoration (`/`, `/public`, `/gateway`, `/login/:slug`, `/portal/:slug`) with `196` backend pytest and `100` frontend Vitest passing in Dev C verification.
3. **Developer D HR, Attendance, Payroll & Facility Operations (Merged to `main`, PR `#39`, `#48`, `#51`–`#54`, `#58`, `#60`, `#61`):** Implemented `FR-HR`, `FR-ATT`, `FR-PRL`, `FR-CSSD`, `FR-HSK`, `FR-AST`, `FR-DIE`, and `FR-AMB` backend apps and `WorkspaceView` UI tabs.
4. **Developer B Clinical, Acute Care & Patient Experience Completion (`next_implementations` PR `#49`–`#75` + `implement_hospital_website`):** Completed backend implementations and CI verification (reaching `242+` backend tests cleanly passing by `PR #75`) across `FR-PAT`, `FR-APT`, `FR-QUE`, `FR-OPD`, `FR-EMR`, `FR-BED`, `FR-IPD`, `FR-NUR` (inpatient MAR/care plans/handover), `FR-ER`, `FR-ICU`, `FR-OT`, `FR-MAT`, `FR-POR`, plus `FR-WEB` on branch `implement_hospital_website` (`6` tests collected, pending CI).

---

## 4. Complete 44-Module Status Matrix (By Developer)

Status definitions used strictly below:
- **Merged (`main`):** Integrated into `origin/main` and passed `main` CI checks.
- **CI-Verified (`next_implementations`):** Backend implementation & CI passed and merged into `origin/next_implementations`; awaiting final sync with `main`.
- **Implemented (Feature Branch):** Code and static/schema checks complete on unmerged feature branch; awaiting PR/CI/merge.
- **Partial / Pending:** Foundational slice only, missing external vendor/cross-module dependencies, or preview shell only (not implemented).

### A. Abhiram — Platform, Administration, Finance, Supply & Governance (`13` Modules)

| Module | Name | Target Status & Branch | Implementation, Merge, CI & Frontend Notes |
|---|---|---|---|
| `FR-ADM` | Hospital Administration | **Partial (Merged `main` & `next_implementations`)** | Hospital profile, departments, specializations, services, tariffs, sequences implemented with Admin UI; hospital holidays, approval workflows & extended bed/store config remain partial. |
| `FR-IAM` | User Management & Access Control | **Partial (Merged `main` & `next_implementations`)** | Centralized session auth, 17 roles (R-01–R-17), 24 workspace grants, scoped RBAC & Audit Explorer implemented; self-service account lifecycle, MFA & break-glass emergency override pending. |
| `FR-BIL` | Billing & Invoicing | **Partial (Merged `main` & `next_implementations`)** | `SCH-01` charge inbox consumer, reconciliation replay, draft/finalize/cancel invoices & PDFs with Billing UI; discount approval limits & credit/debit notes remain partial. |
| `FR-PAY` | Payments & Refunds | **Partial (Merged `main` & `next_implementations`)** | Multi-mode payment recording, receipts/PDFs & maker-checker refunds with Finance UI; online payment gateway adapter & advance/shift counter closures pending. |
| `FR-SYS` | System Audit & Backup Controls | **Backend implementation (CI pending)** | Redacted audit API with ORM/PostgreSQL immutability; encrypted configured PostgreSQL/document backups, integrity verification, scheduled execution, and two-person isolated restore APIs. Deployment storage/keys/allowlists must be configured; automatic retention deletion, production RPO/RTO policy, and UI are not implemented. |
| `FR-COM` | Communication & Notifications | **Partial (Merged `main` & `next_implementations`)** | Internal persistent `Notification` + WebSocket bell implemented; external SMS/WhatsApp/Email provider templates & delivery adapters pending (`D-05`). |
| `FR-INV` | Inventory Management | **Partial (Unmerged Branch `feat/abhiram-developer-a-next`)** | Store/item/batch master data committed on remote branch `904457d`; not merged to `main` or `next_implementations`; blocks `FR-PHM`/`FR-PRO` full stock ledger. |
| `FR-PRO` | Procurement Management | **Partial (Unmerged Branch `feat/abhiram-fr-pro`)** | Procurement workflow commit `6fe3e0c` on unmerged branch; blocked on `FR-INV` integration; preview UI only on `main`. |
| `FR-FIN` | Finance & Accounting | **Backend ledger foundation (feature branch)** | Hospital-scoped chart of accounts, financial periods, journal posting, general ledger, trial balance and fail-closed payroll batch consumer; Billing/payment, AP, asset mappings and owner accounting policies remain pending. See [FR-FIN backend notes](docs/fr-finance.md). |
| `FR-INS` | Insurance & TPA Management | **Pending** | Preview shell only; pre-authorization, claims & scheme settlement unimplemented. |
| `FR-GOV` | Government Healthcare Schemes | **Pending** | Preview shell only; scheme eligibility, package tariffs & claim workflows unimplemented. |
| `FR-QLT` | Quality & Incident Management | **Pending** | Preview shell only; incidents, RCA & CAPA workflows unimplemented. |
| `FR-RPT` | Management Dashboards & Reports | **Pending** | Preview shell only (`Management` workspace); cross-module aggregate KPI reporting unimplemented. |

### B. Ishthiyaq — Patient Access, Clinical Care, Acute Care & Public/Patient Experience (`17` Modules)

| Module | Name | Target Status & Branch | Implementation, Merge, CI & Frontend Notes |
|---|---|---|---|
| `FR-PAT` | Patient Registration & Management | **Merged Core (`main`) + CI-Verified Expansion (`next_implementations` PR `#49`)** | Core registration/search/UI on `main`; multiple guardians, prioritized emergency contacts, identifiers, consent capture/withdrawal, rural/assisted flags & referral controls CI-verified on `next_implementations` (with frontend coverage); identity-merge alias resolution across decoupled financial UUIDs remains documented (`D-08`). |
| `FR-APT` | Appointment Management | **Merged Core (`main`) + CI-Verified Expansion (`next_implementations` PR `#56`)** | Core booking & slot exclusion on `main` + UI; doctor profiles/schedules CRUD, availability engine, pending request approval & rescheduling CI-verified on `next_implementations`; holiday/leave auto-blockouts pending `FR-ATT` integration. |
| `FR-QUE` | Queue & Token Management | **Merged Core (`main`) + CI-Verified Expansion (`next_implementations` PR `#62`)** | Core check-in/call/skip/complete & zero-PHI public display on `main` + UI; priority handling & department-scoped token lifecycle CI-verified on `next_implementations`. |
| `FR-OPD` | Outpatient Department | **Merged Core (`main`) + CI-Verified Expansion (`next_implementations` PR `#63`)** | Core doctor workspace & encounters on `main` + UI; referrals, IPD admission recommendations, follow-up plans & consultation summary/medical certificate PDFs CI-verified on `next_implementations`. |
| `FR-EMR` | Electronic Medical Records | **Merged Core (`main`) + CI-Verified Expansion (`next_implementations` PR `#64`)** | Longitudinal EMR, allergies, diagnoses, finalized/amended clinical notes & Lab/Radiology result visibility on `main` + UI; finalized record aggregation & access audit refined on `next_implementations`. |
| `FR-NUR` | Nursing Management | **Merged Outpatient (`main`) + CI-Verified Inpatient (`next_implementations` PR `#68`)** | Outpatient triage/vitals & nursing UI on `main`; inpatient care plans, MAR safety/allergy checks, I/O fluid balance, shift handover & senior nurse approvals CI-verified on `next_implementations` (IPD nursing UI deferred). |
| `FR-BED` | Ward & Bed Management | **CI-Verified (`next_implementations` PR `#65`)** | Wards, rooms, beds, atomic allocation/transfer/isolation/cleaning restrictions & IPD/ER/MAT contracts CI-verified; `IpdBedsWorkspace` placeholder exists on frontend; full UI & `FR-HSK` handoff sync pending `main` merge. |
| `FR-IPD` | Inpatient Department | **CI-Verified (`next_implementations` PR `#67`)** | Admissions, bed transfers, progress notes, inpatient orders, daily bed charge posting & discharge summary PDFs CI-verified; frontend IPD workspace integration deferred. |
| `FR-ER` | Emergency & Casualty | **CI-Verified (`next_implementations` PR `#69`)** | Permanent/temporary patient ER registration, triage, STAT orders, billing exceptions, identity reconciliation & admission/discharge disposition CI-verified; frontend ER workspace integration deferred. |
| `FR-ICU` | Intensive Care Unit | **CI-Verified (`next_implementations` PR `#70`)** | ICU admission linked to IPD/ICU beds, flowsheets, configured escalations, manual device recording & step-down discharge CI-verified; hardware PACS/monitor adapter & frontend UI deferred. |
| `FR-OT` | Operation Theatre | **CI-Verified (`next_implementations` PR `#71`)** | OT rooms, conflict-free surgery scheduling, pre-op assessment, surgical safety checklists, anaesthesia/operative notes, consumables billing & fail-closed CSSD/ICU gates CI-verified; frontend UI deferred. |
| `FR-MAT` | Maternity & Newborn | **CI-Verified (`next_implementations` PR `#74`)** | Maternal admission, labour/delivery IPD/EMR sync, atomic newborn UHID creation & multiple births lineage, postnatal checks, rooming-in discharge & fail-closed `FR-BBK` fulfillment gate CI-verified; frontend UI deferred. |
| `FR-POR` | Patient Portal | **Partial (`main`) + CI-Verified (`next_implementations` PR `#75`)** | Core self-records/PDFs & `PatientPortalWorkspace` on `main`; consultations, IPD discharge summary PDFs, 15-day result inactivity expiry, verified guardian/dependent delegation, reschedule approvals, refund requests & fail-closed online payment CI-verified on `next_implementations` (new portal UI flows & payment gateway deferred). |
| `FR-WEB` | Public Hospital Website | **Implemented (`implement_hospital_website` @ `643650d`)** | `apps.website` backend CMS, publication controls, active-master projection, public doctor/availability discovery, public enquiry & callback intake (`WEQ-`/`WAR-`) implemented (`6` tests collected, static/OpenAPI checks green); pending CI/merge and frontend wiring of `PublicWebsitePage.tsx`. |
| `FR-RUR` | Rural Healthcare & Accessibility | **Partial (`main` & `next_implementations`)** | Assisted registration, shared phone indicator, rural address fields (`village`/`mandal`/`district`/`pin_code`) & EN/TE portal localization exist; outreach camp & offline sync workflows pending. |
| `FR-TEL` | Telemedicine | **Pending** | Not implemented (requires video session vendor adapter & teleconsult consent policy). |
| `FR-MRD` | Medical Records Department | **Pending** | Preview shell only; centralized record archival/disclosure/mortuary release clearance unimplemented. |

### C. Hasnain — Diagnostics, Pharmacy & Blood Bank (`5` Modules)

| Module | Name | Target Status & Branch | Implementation, Merge, CI & Frontend Notes |
|---|---|---|---|
| `FR-RX` | Prescription Management | **Merged (`main`, PR `#31`, `#42`)** | Medicine formulary + non-formulary items, signed/finalized prescriptions, Rx PDFs & doctor workspace UI; synchronized to `next_implementations`. |
| `FR-LAB` | Laboratory Information System | **Merged (`main`, PR `#47`, `#72`)** | Lab orders, specimen collection/barcodes, result entry/approval, report release/versioned PDFs, critical result notifications, Billing charge emission & `DiagnosticsWorkspace` UI; synchronized to `next_implementations` via PR `#55`. |
| `FR-RAD` | Radiology Management | **Merged (`main`, PR `#46`, `#72`)** | Modalities, procedures, imaging orders/scheduling, structured reporting/amendments/PDFs, attachment metadata & `RadiologyWorkspace` UI; external PACS/scanner integration pending; synchronized to `next_implementations` via PR `#59`. |
| `FR-PHM` | Pharmacy Management | **Merged (`main`, PR `#45`, `#72`)** | Pharmacy queue, dispensing workflows, billing charge emission & `PharmacyQueue` UI; full batch/FEFO stock decrement awaits `FR-INV` merge (`D-01`); synchronized to `next_implementations` via PR `#59`. |
| `FR-BBK` | Blood Bank Management | **Merged Intake Slice (`main`, PR `#44`, `#72`)** | Encounter-linked `BloodRequest` intake API (`POST /api/v1/blood-bank/encounters/<id>/requests/`), queue view & UI shell implemented; donor screening, blood bag stock, cross-match/issue fulfillment & specialized policy rules remain deferred (see [blood-bank-workflow.md](docs/blood-bank-workflow.md)). |

### D. Avinash — People Operations & Hospital Support Services (`9` Modules)

| Module | Name | Target Status & Branch | Implementation, Merge, CI & Frontend Notes |
|---|---|---|---|
| `FR-HR` | Human Resource Management | **Merged (`main`, PR `#39`, `#58`)** | Employee profiles, credentials & `HrWorkspace` on `main`; not yet merged into `next_implementations`. |
| `FR-ATT` | Attendance & Shift Management | **Merged (`main`, PR `#48`, `#58`)** | Shift definitions, attendance & leave tracking + `AttendanceWorkspace` on `main`; doctor-leave hook with `FR-APT` & geofence/biometric hardware pending. |
| `FR-PRL` | Payroll Management | **Merged (`main`, PR `#51`, `#58`)** | Payroll runs/payslip workflows on `main`; statutory policy sign-off (`D-07`) & automated `FR-FIN` GL posting pending merge. |
| `FR-CSSD` | Central Sterile Services Dept | **Merged (`main`, PR `#52`, `#58`)** | Sterile batch/tray workflows & `CssdWorkspace` on `main`; live validation link with `FR-OT` (`next_implementations`) pending combined integration. |
| `FR-HSK` | Housekeeping & Laundry | **Merged (`main`, PR `#53`, `#58`)** | Cleaning/linen tasks & `HousekeepingWorkspace` on `main`; end-to-end automated bed-release loop with `FR-BED`/`FR-IPD` (`next_implementations`) pending combined integration. |
| `FR-AST` | Asset & Equipment Management | **Merged (`main`, PR `#54`, `#58`)** | Equipment master/maintenance tracking & `AssetWorkspace` on `main`; calibration/OT/ICU asset links pending combined integration. |
| `FR-DIE` | Dietary & Kitchen Management | **Merged (`main`, PR `#60`)** | Dietary plans/meal workflows & `DietaryWorkspace` on `main`; live admission feed link with `FR-IPD` pending combined integration. |
| `FR-AMB` | Ambulance Management | **Merged (`main`, PR `#61`)** | Ambulance dispatch/trip tracking & `AmbulanceWorkspace` on `main`; ER arrival handoff with `FR-ER` pending combined integration. |
| `FR-MOR` | Mortuary Management | **Pending** | Preview shell only; body custody & MRD legal release clearance unimplemented. |

---

## 5. Implemented Clinical, Administrative, Financial & Operational Workflows

Across `main` and `next_implementations` (subject to uniting both branches):
- **Outpatient Clinical Spine:** Patient registration -> scheduled/walk-in booking -> reception approval & check-in -> atomic queue token + zero-PHI display -> nursing vitals handoff -> OPD consultation, diagnoses, allergies & clinical notes -> signed Rx / Lab / Radiology orders -> released diagnostic PDFs -> OPD summary & medical certificate PDFs.
- **Acute, Inpatient & Specialty Spine (`next_implementations`):** Ward/room/bed allocation with cleaning locks -> IPD admission -> inpatient MAR, care plans, I/O balance & shift handover -> ER temporary-to-permanent reconciliation & STAT orders -> ICU flowsheets & escalations -> OT scheduling & checklists -> Maternal delivery, atomic newborn UHID registration & rooming-in discharge.
- **Revenue & Self-Service Spine:** Transactional `IntegrationOutbox` billing charges -> draft/finalize/cancel invoices + ReportLab PDFs -> multi-mode payments & receipts -> maker-checker refunds -> Patient Portal consultation/report/discharge history, 15-day inactivity expiry, consented dependent delegation, reschedule requests & refund requests.
- **Support & Diagnostics (`main`):** Laboratory specimen/result lifecycle, Radiology study reporting, Pharmacy prescription queue, Blood Bank request intake, HRMS/Attendance/Payroll, and Facilities (`CSSD`, `HSK`, `AST`, `DIE`, `AMB`).

---

## 6. Frontend Contributions & Deferred Connectivity

- **Implemented UI Workspaces on `main` (`frontend/src/features/`):** `administration`, `reception` (`patients`, `appointments`, `queue`), `doctor` (`opd`, `emr`, `prescriptions`), `nursing`, `laboratory` (`diagnostics`), `radiology`, `pharmacy`, `blood-bank` (requests/units), `billing`, `payments`, `finance`, `patient` (`portal`), `hrms` (`hr`, `attendance`, `payroll`), `facilities` (`assets`, `housekeeping`, `dietary`, `cssd`, `ambulance`), `notifications`, and `public` website shell + bilingual `en`/`te` theme-aware gateway.
- **Explicitly Deferred Frontend–Backend Connectivity:**
  - `emergency`, `icu`, `operation-theatre`, and `maternity` currently have complete CI-verified backend APIs on `next_implementations`, while interactive frontend portals remain deferred behind the frontend freeze (only preview tiles appear in `WorkspaceView.tsx`).
  - `FR-BED`/`FR-IPD` backend APIs exist on `next_implementations` while `frontend/src/features/beds/IpdBedsWorkspace` remains a placeholder/unwired shell on `next_implementations`.
  - Newly added `FR-POR` flows (delegation, 15-day result renewal, reschedule requests, feedback, `My Refunds`) and `FR-WEB` dynamic CMS/enquiry/appointment-request endpoints have backend contracts verified and OpenAPI documented, awaiting authorized frontend wiring.
  - `insurance`, `management` (`FR-RPT`), `quality`, `supply-chain` (`FR-INV`/`FR-PRO`), `telemedicine`, `medical-records` (`FR-MRD`), and `mortuary` (`FR-MOR`) workspaces remain preview-only in `WorkspaceView.tsx`.

---

## 7. Repository Structure

```text
Nextcare/
├── .github/                  # CODEOWNERS, workflows/ci.yml (register-and-docs, backend, frontend)
├── backend/
│   ├── config/               # Django settings (base/local/docker/test), env.py, urls, asgi, wsgi, celery
│   └── apps/
│       ├── common, iam, administration, audit, integration, notifications
│       ├── billing, payments
│       ├── patients, appointments, opd, emr, nursing, prescriptions
│       ├── laboratory, radiology, blood_bank
│       ├── beds, ipd, emergency, icu, operation_theatre, maternity      # on next_implementations
│       ├── website                                                      # on implement_hospital_website
│       └── hr, attendance, payroll, cssd, housekeeping, assets, dietary, ambulance  # on main
├── frontend/
│   └── src/                  # app/, components/, features/ (domain workspaces), lib/, mocks/, styles/
├── contracts/
│   ├── events/               # billing.charge_requested.v1.schema.json, realtime.envelope.v1.schema.json
│   └── openapi/              # nextcare-v1.yaml (drf-spectacular OpenAPI schema)
├── docs/
│   ├── design/               # nextcare_v4_revised.html (V4 UI baseline), FRD/SRS reference DOCX
│   └── *.md                  # blood-bank-workflow.md, emr-radiology.md, pharmacy-workflow.md, prescription-workflow.md
├── infra/                    # Dockerfiles and Nginx configuration
├── scripts/                  # validate_repo.py, check_env.ps1
├── tests/                    # Cross-module / E2E placeholders
├── .env.example              # Safe environment variable template (secrets remain gitignored)
└── docker-compose.yml        # Full-stack + hybrid Celery/Beat profiles
```

---

## 8. Local Setup, Database Configuration & Application Startup

### Prerequisites & Workspaces
Install on Windows 10/11: **Git**, **Python `3.11.9`**, **Node.js `24.12.0`** (`npm 11.6.2`), **PostgreSQL `18`** (Windows service `postgresql-x64-18` on `127.0.0.1:5432`), and **Docker Desktop** (for Redis & Linux Celery hybrid workers).

NextCare uses a consolidated physical workspace (`D:\Nextcare`) with strictly isolated local vs integration databases and ports (`NEXTCARE_ENV_FILE` selects `.env` vs `.env.integration`):

| Environment | Env File | PostgreSQL DBs (`:5432`) | Redis (`docker`) | Celery Containers | ASGI | Vite |
|---|---|---|---|---|---|---|
| **Regular Dev** | `D:\Nextcare\.env` | `nextcare_dev`, `test_nextcare_dev` | `nextcare-redis` (`:6379`) | `nextcare-celery-hybrid-1`, `nextcare-celery-beat-hybrid-1` | `:8000` | `:5173` |
| **Isolated Integration** | `D:\Nextcare\.env.integration` | `nextcare_integration`, `test_nextcare_integration` | `nextcare-integration-redis` (`:6381`) | `nextcare-integration-celery` | `:8010` | `:5183` |

### Environment & Database Safety Checks
```powershell
cd D:\Nextcare
powershell -ExecutionPolicy Bypass -File scripts/check_env.ps1

cd D:\Nextcare\backend
$env:DJANGO_SETTINGS_MODULE = "config.settings.local"
..\.venv\Scripts\python.exe manage.py check --database default
..\.venv\Scripts\python.exe manage.py migrate --check
..\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```
> Always back up target PostgreSQL databases (`pg_dump -Fc`) into gitignored `D:\Nextcare\local-backups\` before applying migrations (`manage.py migrate`). Never commit `.env*`, `secrets/`, `.dump` files, or credentials. To reconcile synthetic demo permissions in `DEBUG=True` dev (`config.settings.local` only), run `manage.py seed_demo` (idempotent; passwords are configured locally via `NEXTCARE_DEMO_USER_PASSWORD` in `.env` and never stored in Git).

### Startup & Shutdown — Regular Dev (`D:\Nextcare`)
```powershell
# Terminal 1 (Infra + Backend ASGI :8000)
cd D:\Nextcare
Get-Service -Name "*postgres*" | Select-Object Name, Status
docker start nextcare-redis
docker compose --profile hybrid up -d celery-hybrid celery-beat-hybrid
cd D:\Nextcare\backend
..\.venv\Scripts\uvicorn.exe config.asgi:application --host 127.0.0.1 --port 8000

# Terminal 2 (Frontend Vite :5173)
cd D:\Nextcare\frontend
npm run dev
```
Open `http://127.0.0.1:5173/`. Verify backend liveness & readiness at `http://127.0.0.1:8000/api/health/`, `http://127.0.0.1:8000/api/ready/`, and Swagger UI at `http://127.0.0.1:8000/api/docs/`.

Safe shutdown: `Ctrl+C` both Vite and Uvicorn terminals, then `docker stop nextcare-celery-beat-hybrid-1 nextcare-celery-hybrid-1 nextcare-redis`. (For isolated integration mode, stop regular services first, set `$env:NEXTCARE_ENV_FILE = "D:\Nextcare\.env.integration"`, use integration Redis/Celery `:6381`, ASGI `:8010`, and `$env:VITE_DEV_PROXY_TARGET = "http://127.0.0.1:8010"` with `npx vite --host 127.0.0.1 --port 5183`.)

---

## 9. Branch Strategy, Testing Gates & Combined Integration Plan

### Branch Strategy & Governance
- `main`: Protected production-baseline branch (`3/3` CI checks required: `register-and-docs`, `backend`, `frontend`; PR-based merges only).
- `next_implementations`: Active staging integration branch for Developer B clinical/acute/portal modules before reconciliation into `main`.
- Feature branches (`feature/*`, `implement_*`): Scoped per module; OpenAPI (`contracts/openapi/nextcare-v1.yaml`), migrations, and shared config (`config/settings/base.py`, `config/urls.py`, `seed_demo.py`) must be reconciled cleanly on merge PRs without breaking cross-module contracts.

### CI & Local Verification Commands (`.github/workflows/ci.yml`)
```powershell
# 1. Docs & register integrity
D:\Nextcare\.venv\Scripts\python.exe scripts/validate_repo.py

# 2. Backend lint, Django check, migration drift, strict OpenAPI & PostgreSQL tests
cd D:\Nextcare\backend
..\.venv\Scripts\ruff.exe check .
..\.venv\Scripts\python.exe manage.py check --database default
..\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
..\.venv\Scripts\python.exe manage.py spectacular --validate --fail-on-warn
..\.venv\Scripts\pytest.exe --reuse-db -v

# 3. Frontend lint, TypeScript, Vitest & production build
cd D:\Nextcare\frontend
npm run lint
npx tsc -b --noEmit
npm test
npm run build
```

### Combined Integration Plan (Before Next Major Release)
1. Merge `implement_hospital_website` (`FR-WEB`) into `next_implementations` after GitHub CI passes.
2. Synchronize `origin/main` (`1d633e7`, including Dev C PR `#72` and Dev D PRs `#39`–`#61`) with `next_implementations` (`FR-BED`/`FR-IPD`/`FR-NUR`/`FR-ER`/`FR-ICU`/`FR-OT`/`FR-MAT`/`FR-POR`/`FR-WEB`), reconciling `contracts/openapi/nextcare-v1.yaml`, `config/settings/base.py`, `config/urls.py`, and `seed_demo.py`.
3. Evaluate and integrate Abhiram's unmerged `FR-INV` (`feat/abhiram-developer-a-next`) and `FR-PRO` (`feat/abhiram-fr-pro`) branches, then connect cross-module contracts (`FR-PHM`/`FR-CSSD`/`FR-AST`/`FR-DIE` -> `FR-INV`, `FR-BED` <-> `FR-HSK`, `FR-OT` <-> `FR-CSSD`, `FR-APT` <-> `FR-ATT`).
4. Implement deferred frontend workspaces for `FR-BED`/`FR-IPD`/`FR-ER`/`FR-ICU`/`FR-OT`/`FR-MAT`, new `FR-POR` workflows, and `FR-WEB` dynamic CMS/enquiry wiring.
5. Run full combined backend + frontend regression, backup/restore drills, and isolated PostgreSQL smoke testing before owner `G7` acceptance into `main`.

---

## 10. Known Limitations, External Dependencies & Final Acceptance Criteria

- **External Vendor & Hardware Dependencies (Fail Closed Today):** Payment gateway (`FR-PAY`/`FR-POR` returns `424 PAYMENT_GATEWAY_UNAVAILABLE`), SMS/WhatsApp/Email delivery (`FR-COM`), Telemedicine video (`FR-TEL`), PACS/analyzer/biometric/monitor feeds (`FR-RAD`/`FR-LAB`/`FR-ATT`/`FR-ICU`), and Blood Bank donor/unit fulfillment (`FR-BBK` cross-match returns `424 BBK_FULFILLMENT_UNAVAILABLE` for `FR-MAT`).
- **Pending Modules (`7` Unstarted + `2` Unmerged):** `FR-INS`, `FR-GOV`, `FR-QLT`, `FR-RPT`, `FR-TEL`, `FR-MRD`, `FR-MOR` remain unimplemented (`7` modules); `FR-INV` and `FR-PRO` remain unmerged (`2` modules); `FR-RUR` remains partial.
- **Branch Divergence & Deferred UI:** Acute/inpatient backend modules (`next_implementations`) and HR/Facilities modules (`main`) are not yet unified onto a single branch, and interactive UI for acute/website CMS modules is deferred.
- **Hospital Policy Sign-Offs Required:** Statutory payroll rules, discount limits, MFA/break-glass policy, blood bank operational SOPs, and UHID identity-merge financial alias rules remain pending hospital owner approval.
- **Final Acceptance Criteria:** A module or release milestone is complete only when: (1) all FRD requirements and cross-module contracts are unified without dual-branch drift, (2) interactive UI connects to real backend APIs without placeholder mocks, (3) `register-and-docs`, `backend` (PostgreSQL CI + Ruff + strict OpenAPI + migration drift), and `frontend` (`lint`, `tsc`, `vitest`, `build`) pass `100%`, (4) RBAC, audit, idempotency, concurrency, and rollback tests pass, (5) backups and clean migrations verify on isolated PostgreSQL, and (6) explicit Project Owner acceptance is recorded prior to production deployment (`synthetic dev != hospital UAT`).

---

## 11. Artifact & Documentation Links

- **V4 Design Baseline:** [nextcare_v4_revised.html](docs/design/nextcare_v4_revised.html)
- **OpenAPI & Event Contracts:** [nextcare-v1.yaml](contracts/openapi/nextcare-v1.yaml) · [billing.charge_requested.v1.schema.json](contracts/events/billing.charge_requested.v1.schema.json) · [realtime.envelope.v1.schema.json](contracts/events/realtime.envelope.v1.schema.json)
- **Module Workflow Notes:** [blood-bank-workflow.md](docs/blood-bank-workflow.md) · [emr-radiology.md](docs/emr-radiology.md) · [pharmacy-workflow.md](docs/pharmacy-workflow.md) · [prescription-workflow.md](docs/prescription-workflow.md)
- **Project Configuration:** [LICENSE](LICENSE) · [.env.example](.env.example) · [docker-compose.yml](docker-compose.yml)
