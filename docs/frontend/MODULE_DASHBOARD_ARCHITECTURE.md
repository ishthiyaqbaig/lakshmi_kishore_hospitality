# Frontend module dashboards

## Scope and source

This branch implements the 44 FR module entries in the supplied NextCare frontend specification. The frontend route registry and module dashboard entries are the in-repository references for screen ownership. The user supplied `LAKSHMI KISHORE SUPER SPECIALITY HOSPITAL.docx` with the BRD/FRD/SRS and a consolidated role-dashboard UX document. Screen and workflow coverage must be traced to those sources; clinical, financial, regulatory, and operational rules are not inferred where no approved backend contract exists.

The branch starts at the approved frontend baseline `52ec501` (`origin/approved_frontend_baseline`). The named `feature/frontend-complete-mock-workspaces` branch was not available. The unmerged development branch was not used as a base.

## Navigation

- A signed-in user sees a **Modules** tab inside each workspace for which `/auth/workspaces/` returned a grant.
- The directory is `/portal/{workspace_slug}/modules`; module workspaces are `/portal/{workspace_slug}/modules/{MODULE_CODE}`.
- A deep link requires both a registered module owner workspace and a matching workspace grant. A different active grant is selected through the existing `/auth/workspaces/select/` flow before the screen opens.
- The public website remains public at `/portal/public-website/modules/WEB`; all other module routes require an authenticated grant.
- Existing feature screens are mounted for API-backed modules. The module router does not silently fall back to sample data when an API call fails.

## Integration modes

`api` mounts a feature screen that calls the existing API client. The backend continues to decide whether reads and mutations are allowed. `partial` mounts the available live screen and labels the portion that has no contract. `demo` uses synthetic records in browser storage, scoped by module and workspace grant, and never calls an API. `public` mounts the public hospital site.

The V4 backend currently exposes workspace grants and role codes, but no self-service effective permission list for each module and action. The route checks workspace grant membership. Mock screens add a documented role allowlist as a preview aid. Neither layer replaces backend enforcement for live API actions.

## Shared shell

The application mounts the public site, authentication, phone booking, legacy workspace redirects, and protected workspace routes through one router. Language selection is shared across login and public pages for English, Telugu, Hindi, and Urdu; Urdu sets right-to-left document direction. Existing feature screens currently provide English and Telugu copy, so Hindi and Urdu selections use English copy in those screens.

See [the module implementation matrix](MODULE_IMPLEMENTATION_MATRIX.md), [route register](MODULE_ROUTE_REGISTER.md), and [permission matrix](FRONTEND_PERMISSION_MATRIX.md).
