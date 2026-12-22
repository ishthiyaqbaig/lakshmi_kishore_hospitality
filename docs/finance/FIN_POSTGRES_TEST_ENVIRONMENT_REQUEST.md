# FIN Isolated PostgreSQL Test Environment — Provisioning Request

**Purpose:** unblock the existing 37 Finance pytest cases without access to `nextcare_dev`, hospital demo data, shared, staging or production databases. This is a request/specification only. No credentials, database, role or PostgreSQL setting was changed in Phase 9.

## Required runtime

- CI workflows `.github/workflows/ci.yml` and `ci-owned-scope.yml` select Python **3.11**; README specifies 3.11.9. Use approved Python 3.11.x, preferably the documented 3.11.9.
- Preserve current root `.venv` (Python 3.14.4). Create a separate root `.venv311` only after the developer approves/provisions Python 3.11:

```powershell
py -3.11 -m venv .venv311
.\.venv311\Scripts\python.exe -m pip install -r backend\requirements.lock
```

Do not install packages during this provisioning request. `backend/pytest.ini` selects `config.settings.test`; test settings import the PostgreSQL config from `backend/config/settings/base.py`.

## Database and role requirements

`base.py` reads `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, and `POSTGRES_PORT`; test settings do not override the database engine. `DJANGO_SETTINGS_MODULE=config.settings.test` is already selected by pytest.ini.

Provision an **isolated disposable PostgreSQL test cluster/service** with no route, role membership, credentials, or grants to any shared/demo/production database. This isolation is important: PostgreSQL `CREATEDB` is a cluster-level role attribute and does not restrict a role to creating only one database. Do not give the test role `CREATEDB` on a cluster containing shared or production databases.

| Item | Required value / permission |
|---|---|
| Host / port | Local loopback on the isolated service, e.g. `127.0.0.1:5432`; DBA confirms which service owns the port before use. |
| Base database | Dedicated empty `nextcare_fin_test_base`; never default `nextcare_dev`. |
| Role | Dedicated local test-only role, not a shared application/production role. |
| Role permissions | `CONNECT` to the dedicated base database; `CREATEDB` on the disposable isolated cluster because pytest-django creates a temporary DB. No superuser, no other memberships, no access grants to non-test DBs. |
| Test database name | Django derives `test_nextcare_fin_test_base` from base name because `TEST.NAME` is unset. Pytest creates it, applies migrations, then normally drops it. Explicit DBA authorization must cover this create/use/drop lifecycle. |
| Extensions | Verify isolated service supports the project's migration dependencies, including trusted `btree_gist`; provision only within the isolated test database under DBA policy. |
| Data | Base DB and generated test DB must contain no retained hospital/demo data. Tests create synthetic test data. |

## Target verification before tests

The DBA/developer must confirm the server/port is the dedicated test cluster out of band. Then connect only to the approved base database (password prompt, never command-line value) and check the identity:

```powershell
psql --host $env:POSTGRES_HOST --port $env:POSTGRES_PORT --username $env:POSTGRES_USER --dbname nextcare_fin_test_base --password --command "SELECT current_database() AS database_name, current_user AS role_name;"
```

Proceed only if the returned DB and role match the approved test request and the DBA confirms the cluster has no production/shared reach. Do not probe other databases or connect using guessed/default credentials. Never run with `POSTGRES_DB=nextcare_dev`.

## Test command and ephemeral database lifecycle

After separate Python and DB provisioning/approval, set variables in the current PowerShell process only. `Read-Host -AsSecureString` prevents the password from echoing; do not store it in a file or paste it into chat. From repo root:

```powershell
$env:DJANGO_SETTINGS_MODULE = "config.settings.test"
$env:POSTGRES_DB = "nextcare_fin_test_base"
$env:POSTGRES_USER = "<approved-local-test-role>"
$env:POSTGRES_HOST = "127.0.0.1"
$env:POSTGRES_PORT = "5432"
$securePassword = Read-Host "Isolated PostgreSQL test password" -AsSecureString
$passwordPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
try {
    $env:POSTGRES_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPointer)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPointer)
    $securePassword.Dispose()
}

Push-Location backend
try {
    ..\.venv311\Scripts\python.exe -m pytest apps/finance/tests.py -q
    $testExitCode = $LASTEXITCODE
} finally {
    Pop-Location
    Remove-Item Env:POSTGRES_PASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:DJANGO_SETTINGS_MODULE, Env:POSTGRES_DB, Env:POSTGRES_USER, Env:POSTGRES_HOST, Env:POSTGRES_PORT -ErrorAction SilentlyContinue
}
if ($testExitCode -ne 0) { exit $testExitCode }
```

Do not use `--reuse-db`, `--keepdb`, `--create-db`, or manual `manage.py migrate`. Normal pytest-django setup owns creation, migration and teardown of the test-prefixed DB. If interrupted, stop and ask the DBA to verify and clean up **only** the exact approved `test_nextcare_fin_test_base`; do not drop a database based only on its name.

## Evidence required from the run

Capture non-secret evidence: Python and Django/pytest versions; approved host/port and DB/role names (no password); command; collected/executed/passed/failed counts; test names/failure traces; migration creation/teardown confirmation; Django check and migration drift/history result; git status/diff check. Expected collection is 37, but the expected pass count must be reported from actual execution. Do not label collection as passed test execution. Persisted demo AR/AP reconciliation needs a separately authorized demo DB read and is not covered by this test suite.

**Current state:** no authorized isolated database configuration is available in this checkout. The Phase 6 guide recorded `fe_sendauth: no password supplied`; Phase 9 did not retry authentication, connect to a DB or execute the Finance tests.
