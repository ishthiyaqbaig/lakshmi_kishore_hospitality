# QLT-UI-002 verification checkpoint

State: ready for manual frontend verification; awaiting APPROVE or CHANGE.
QLT-UI-001 was approved. Do not advance automatically.

Actual preview: http://127.0.0.1:8088/portal/quality
Sign-in: http://127.0.0.1:8088/login/quality (credentials documented in README.md).

## Actions and expected values

1. Sign in as quality.preview. Choose All departments and Last 30 days, then Apply.
   The seed execution date is 2026-12-28; its 30-day range is 2026-11-29 to 2026-12-28.
   For later verification use that custom range to reproduce the frozen manifest.
2. Expect Incidents 15, Grievances 10, Infection reports 10, Corrective actions 12.
3. Open Incidents / View records: expected collection total 15.
4. Return to Overview and open major severity: expected collection total 3.
5. Return, switch Quality section tabs, return to Overview and reload. Applied dates and
   department should persist. This is a manual assertion pending user confirmation.

Expected API behavior: authenticated GET /api/v1/quality/indicators/ with
 date_from=2026-11-29&date_to=2026-12-28; no department_id for All departments.
Incident lists preserve the date range; the severity drill-down adds severity=major.
Closure trend drill-downs use closed_from/closed_to. Current priorities and CAPA ageing
omit reporting dates, retaining department scope. Measurement capability stays unavailable.

## Observed evidence

- Effective database identity verified before migrations and seeding: preview-db,
  nextcare_quality_preview, quality_preview. Separate persistent volume; no host DB port.
- API and database attached only to the isolated internal preview network. API external
  TCP egress blocked. Only nginx also joins the entry network for loopback port 8088.
- Actual React HTTP route reachable (200). Frontend real API mode and preview proxy checked.
- Normal host-side CSRF/password login returned 200 with the separate preview session cookie.
- Host-proxied real indicators returned 15 / 10 / 10 / 12 for the stated dates.
- Manifest reconciled 18 reporting scopes, department priorities and ageing, and 43
  chart/list comparisons against actual authenticated APIs and persisted data.
- Department account signed in normally; querying another department returned 403.
- Repeat seed retained existing data without duplication.
- Focused Quality TypeScript check passed. No full regression suite was run.
- Canonical Compose/nginx and historical regression logs have no changes.

## Defects and remaining verification

An internal-only nginx network initially prevented host access. Corrected by attaching
only preview nginx to its own entry network; host access and API isolation were rechecked.
No mismatch was found in the API comparisons. Visual rendering, clicks and reload persistence
are unverified because the in-app browser tool reports local browser access unavailable.
No static substitute was used. Preview services remain running; no publication occurred.

## Blank-page correction after user feedback

The user reported a footer-only page after sign-in. Preview nginx logs show successful
login, /auth/me/ and /auth/workspaces/ responses. PortalLogin redirected on identity plus
active workspace before grants finished loading; WorkspaceView redirects back when grants
are absent. The login redirect now waits for session loading to finish and a matching active
grant. Authentication and backend authorization remain unchanged.

Three focused component tests reproduced premature redirects before the correction and
passed afterward (pending grants, pending refresh, mismatched assignment). Focused Quality
TypeScript compilation passed. Only the isolated preview frontend was rebuilt/recreated;
the HTTP-served module was checked for the correction. Browser control remains unavailable,
so user visual confirmation is still required at QLT-UI-002. Reload the preview page.
