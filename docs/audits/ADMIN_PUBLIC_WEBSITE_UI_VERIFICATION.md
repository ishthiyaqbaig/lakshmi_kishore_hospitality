# Public website UI verification preparation

Formal stakeholder acceptance is NOT RUN. Use only an isolated synthetic environment with authorized Administration and separate unauthenticated browser sessions. Do not activate production.

Admin route `/portal/administration?tab=Configuration`, then Website management. Public route `/public`, with `?page=<slug>` or `?directory=departments|doctors|services|documents` as applicable.

## WEB-01 Hospital identity and branding

Open **Hospital info**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Canonical identity and document branding reused; public copy and logo are published separately. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-02 Contact information

Open **Navigation**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Header, footer and contact use canonical public contact and published ambulance/social values. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-03 Departments and specialties

Open **Departments**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public/?directory=departments, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Public presentation references active ADM departments; inactive masters are excluded. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-04 Doctor directory

Open **Doctors**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public/?directory=doctors, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Approved presentation links to active doctors and published departments; availability uses appointment services. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-05 Services and facilities

Open **Services**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public/?directory=services, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Admin service highlights link to operational catalog and department; public list uses published records. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-06 Homepage

Open **Homepage**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Published site controls hero, sections, calls to action, statistics and featured master presentation. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-07 Announcements and notices

Open **Announcements**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Separate public notices have dates, priority, visibility and publication lifecycle; private COM messages remain private. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-08 Website pages

Open **Pages**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public/?page=<slug>, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is CMS pages use structured plain text, image references, slug validation and isolated edits. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-09 Public appointments

Open **Intake routing / Requests**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Published routing, instructions, doctor selection and canonical availability support reviewed requests. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-10 Public enquiries

Open **Intake routing / Enquiries**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Published categories and department routing connect validated rate-limited intake to authorized triage. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-11 Navigation and footer

Open **Navigation**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Structured links validate schemes, duplicates and published page destinations; unpublished links are suppressed. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-12 Media management

Open **Media**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public/?directory=documents, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Public-only images and static PDF uploads are validated, published explicitly and served separately from private files. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-13 Content publishing

Open **Website management**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Drafts are isolated, explicit transitions audited, presentation versions restorable to draft. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-14 Role-based access

Open **Website management**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh All public routes, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Existing IAM grants and hospital scope enforced; distinct capabilities registered without role grants. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-15 Dynamic public rendering

Open **Website / Homepage**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh /public, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is React reads published APIs on navigation/refresh, shows loading/error states and removes static business fallbacks. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## WEB-16 Audit and integrity

Open **History**. Record the current public value, edit a synthetic value and save the draft. Confirm the unauthenticated public page remains unchanged. Publish with the appropriate permission, refresh All public routes, then unpublish and confirm removal or the expected prior value. Restore the isolated configuration. Expected result is Canonical audit events record scoped content transitions; public input is validated and publication is transactional. Capture before, draft, published and reverted states with timestamps and no personal data. Status NOT RUN.

## Cross-cutting checks

Verify denied edits and preview access with a restricted account; verify hospital isolation, navigation after unpublishing, image and PDF rejection, keyboard focus, responsive desktop/tablet/mobile layouts, light/dark themes and language/RTL controls. Record screenshots only when executed. No screenshots captured for formal acceptance.
