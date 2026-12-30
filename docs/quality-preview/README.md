# Isolated Quality dashboard preview

This preview serves the actual React application and Django APIs at
http://127.0.0.1:8088/portal/quality. It is separate from the canonical runtime
on localhost:8080 and from the disposable regression database.

## Isolation

- Compose file: `docker-compose.quality-preview.yml`; project: `nextcare-quality-preview`.
- PostgreSQL service `preview-db`, database `nextcare_quality_preview`, user `quality_preview`.
- Persistent volume `nextcare-quality-preview_quality_preview_data`; PostgreSQL has no host port.
- API, PostgreSQL and React containers have only the dedicated `internal: true` network.
  Only nginx also joins the preview-entry network to publish loopback port 8088; it proxies only
  fixed preview upstreams. No canonical network attachment or API/database outbound connectivity.
- No shared environment files are loaded. Preview settings reject DATABASE_URL/TEST_DATABASE_URL,
  pin the database endpoint and read random credentials from Docker-mounted secret files.
- No Celery workers/beat. Memory-only broker, local-memory email backend, SMS/recovery disabled.
  WebSocket delivery is unavailable in this preview; Refresh still reads the real APIs.
- Separate Django session cookie name. Use 127.0.0.1 for this preview and localhost for canonical
  so CSRF cookies and browser preferences remain on separate hosts.
- Both logins use normal IAM passwords, CSRF protection and workspace grants. No superuser,
  auth bypass, fixed OTP, mock mode or hardcoded analytics is enabled.

## Local sign-in

Open http://127.0.0.1:8088/login/quality.

| Username | Scope | Password file (local, ignored by Git) |
| --- | --- | --- |
| quality.preview | Hospital-wide Quality VIEW | private_data/quality-preview/admin_password.txt |
| quality.department | Department A Quality VIEW, R-15 | private_data/quality-preview/department_password.txt |

The synthetic verifier account has an unusable password; it attributes historical verification
separately from record ownership. No real patient or staff identity is imported.
Secret files have restricted host ACLs and are excluded from Docker build contexts. Do not
paste passwords into chat or commit the private_data directory.

## Repeatable startup (from canonical checkout)

```powershell
docker compose -f docker-compose.quality-preview.yml build
docker compose -f docker-compose.quality-preview.yml up -d preview-db
docker compose -f docker-compose.quality-preview.yml run --rm api-web python manage.py seed_quality_preview --verify-only
# Continue only after the effective identity is preview-db / nextcare_quality_preview / quality_preview.
docker compose -f docker-compose.quality-preview.yml run --rm api-web python manage.py migrate --noinput
docker compose -f docker-compose.quality-preview.yml up -d
docker compose -f docker-compose.quality-preview.yml exec -T api-web python manage.py seed_quality_preview
docker compose -f docker-compose.quality-preview.yml exec -T api-web python manage.py quality_preview_manifest
```

Credentials must already exist locally; startup fails if missing. The seed command checks settings
and the effective PostgreSQL identity before writes and takes a transaction lock. First execution
anchors all dates to its current IST date. Later executions retain the same IDs, timestamps and
immutable history without duplicating or resetting data. Refresh the manifest to recalculate
current expectations as time passes. A future date rebase requires a separately approved fresh
preview database; the command does not rewrite immutable history or delete records.

## Data and validation boundaries

The seed is a historical fixture import using canonical models, model validation, canonical
sequence allocation and existing baseline Quality category templates. Approval of those templates
is confined to this synthetic hospital. It does not invent category policy or alter shared grants.
Closed parent records have independently verified linked CAPA. No measurement capability is seeded.

These fixtures demonstrate persisted chart/filter/navigation behavior; they do not verify the
creation/transition/concurrency workflows. Consolidated regression remains deferred. The frontend
runs Vite development mode from a built dependency image, not a passing whole-application production
TypeScript build. Existing unrelated build failures remain outside this task.

`MANIFEST.md` is the concise persisted-data summary. `manifest.json` includes every department and
7/30/90-day scope, live API responses, expected collection totals and drill-down identifiers.
QLT-UI-001 was user-approved. QLT-UI-002 remains pending populated-dashboard verification.
Do not advance until APPROVE. Keep the preview running throughout interactive verification.
