# Administration and public website integration audit

Baseline `d3fd1a9`, with V6 closure `c1ddc8b` preserved. Dedicated branch `feat/web-dynamic-admin-integration`. Existing Django CMS, IAM, audit, appointment scheduling, FR-ADM masters and React application were reused. Static hospital content and fallback doctor cards were replaced by published API data.

| Requirement | Initial | Correction |
|---|---|---|
| WEB-01 Hospital identity and branding | PARTIALLY IMPLEMENTED | Canonical identity and document branding reused; public copy and logo are published separately. |
| WEB-02 Contact information | PARTIALLY IMPLEMENTED | Header, footer and contact use canonical public contact and published ambulance/social values. |
| WEB-03 Departments and specialties | BACKEND ONLY | Public presentation selects active canonical department specialties; inactive masters are excluded. |
| WEB-04 Doctor directory | PARTIALLY IMPLEMENTED | Approved presentation links to active doctors and published departments; availability uses appointment services. |
| WEB-05 Services and facilities | BACKEND ONLY | Admin service highlights link to operational catalog and department; public list uses published records. |
| WEB-06 Homepage | PARTIALLY IMPLEMENTED | Published site controls hero, sections, calls to action, statistics and featured master presentation. |
| WEB-07 Announcements and notices | NOT IMPLEMENTED | Separate public notices have dates, priority, visibility and publication lifecycle; private COM messages remain private. |
| WEB-08 Website pages | BACKEND ONLY | CMS pages use structured plain text, image references, slug validation and isolated edits. |
| WEB-09 Public appointments | PARTIALLY IMPLEMENTED | Published routing, instructions, doctor selection and canonical availability support reviewed requests. |
| WEB-10 Public enquiries | BACKEND ONLY | Published categories and department routing connect validated rate-limited intake to authorized triage. |
| WEB-11 Navigation and footer | PARTIALLY IMPLEMENTED | Structured links validate schemes, duplicates and published page destinations; unpublished links are suppressed. |
| WEB-12 Media management | PARTIALLY IMPLEMENTED | Public-only images and static PDF uploads are validated, published explicitly and served separately from private files. |
| WEB-13 Content publishing | PARTIALLY IMPLEMENTED | Drafts are isolated, explicit transitions audited, presentation versions restorable to draft. |
| WEB-14 Role-based access | PARTIALLY IMPLEMENTED | Existing IAM grants and hospital scope enforced; distinct capabilities registered without role grants. |
| WEB-15 Dynamic public rendering | DISCONNECTED | React reads published APIs on navigation/refresh, shows loading/error states and removes static business fallbacks. |
| WEB-16 Audit and integrity | PARTIALLY IMPLEMENTED | Canonical audit events record scoped content transitions; public input is validated and publication is transactional. |

## Integration and security

Administration → Configuration → Website management writes validated drafts through authenticated APIs. Explicit publication copies validated content to the public projection. Public pages read the backend on navigation and refresh. Public requests do not read private documents. Images are normalized using existing branding validation; static PDFs are parsed, rejected if they contain active features, and served as attachments from a separate public-only store. Public APIs exclude inactive master records and unpublished content. Hospital scope fails closed when ambiguous. IAM capabilities are registered without granting roles. Audit events use the existing ledger.

Backend changes live in `backend/apps/website/`, its migrations and `backend/requirements.txt`. Frontend changes live in `frontend/src/app/PublicCare.tsx`, `public-care.css` and `frontend/src/features/administration/`. Tests and reports are listed in the closure report.

## Verification

See [closure](FR_WEB_IMPLEMENTATION_CLOSURE.md) for results, remaining limitations and pending migrations. Public content is never automatically seeded or published. Formal interactive acceptance remains deferred.

## Final verification

Django checks and website migration consistency passed. The isolated website suite passed 19 tests, the focused frontend suite passed 3 tests and the production build passed with a bundle-size warning. See the closure report for limitations and deployment boundaries.
