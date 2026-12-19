# Finance API Verification Report

**Date:** 2026-12-18
**Branch / HEAD:** `integration/full-stack-44-modules` / `146260185386461fb0d039c95f856ecb8ad63ed8`
**Result:** ROUTE/SCHEMA STATIC AND GENERATION PASS / ENDPOINT RUNTIME PARTIAL

## Static inventory

Finance routes are mounted under `/api/v1/finance/` in `backend/apps/finance/urls.py`. AST comparison against view HTTP methods and `contracts/openapi/nextcare-v1.yaml` found:

- 34 live URL patterns.
- 34 Finance OpenAPI paths.
- No documented route/method gaps.
- The two attachment paths are included: journal-scoped list/upload and hospital-scoped safe-file download.
- OpenAPI YAML parsed without duplicate keys; response `$ref` targets checked by static script resolved.
- Finance routes use authentication and `FinanceScopedView`/`PortalPermission`; operation-level permission maps or required permissions are declared in the views.

Route/method parity is a static check. `manage.py spectacular --validate` also successfully generated and validated the Django schema, but this does not prove endpoint data behavior or authorization.

## Current endpoint groups

- COA and posting mappings.
- Fiscal years, periods, and close actions.
- Journal list/detail and submit, approve, reject, post, reverse actions.
- General ledger, trial balance, CSV trial-balance export.
- Finance dashboard, provisional P&L/balance sheet, audit history.
- Cost-centre CRUD.
- Bank reference CRUD, statement-import list/upload, statement-line list, match and reconcile.
- Existing payroll accounting batch posting.
- Journal attachment list/upload and gated download.

See `FIN_API_DOCUMENTATION.md` for route, method, permission, query, and request-body notes.

## Limits / blockers

1. `manage.py spectacular --validate` passed after the OpenAPI contract update. This validates generated schema shape, not endpoint response behavior or authorization.
2. Response schemas were statically updated for bank and journal-attachment flows and references resolve, but the full OpenAPI file has not been validated against live serializer output.
3. API integration tests, 401/403/404 checks, cross-hospital endpoint tests, pagination/filter validation, and upload endpoint error behavior remain incomplete. The passing Finance suite covers selected services/database paths.
4. A configurable statement-debit-to-journal-side mapping was added in migration 0009. It defaults blank; the service, UI candidate filter and a PostgreSQL trigger fail closed without configuration and enforce the selected direction. Its database behavior was exercised by isolated PostgreSQL tests. The hospital convention and approval are still absent, so production matching must remain disabled until policy is approved and the schema is deployed.
5. Journal attachment uploads remain quarantined until the blank-by-default `FINANCE_ATTACHMENT_SCANNER` adapter is configured. Downloads reject any non-safe status; service/database attachment tests passed, but authenticated upload/download endpoint behavior remains untested.

The dashboard response schema in `contracts/openapi/nextcare-v1.yaml` now documents posted income/expenses, nullable unavailable cash/bank/AR/AP/invoice metrics, availability reasons, journal counts, current period/year, bank statement status, period and cost-centre summaries, and recent audit activity. Duplicate-key static parsing, URL parity and generated Django schema validation passed. Endpoint field behavior and authorization remain runtime-unverified.

## Acceptance decision

Route/method parity and generated schema validation: **PASS**. Direction mapping is **IMPLEMENTED / TESTED / POLICY_PENDING** and inactive by default. Endpoint behavior/authorization: **PARTIAL**. The API acceptance gate is not passed.
