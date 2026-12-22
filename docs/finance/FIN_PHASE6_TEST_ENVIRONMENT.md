# FR-FIN isolated PostgreSQL test setup

This guide prepares the local environment for the Finance test suite. It does not provision databases, change credentials, modify authentication, or access financial records. A developer/DBA must authorize and provision the isolated test-only database and role before running the test command.

## Python environment

The repository CI workflows select Python 3.11 (`.github/workflows/ci.yml` and `.github/workflows/ci-owned-scope.yml`); the README documents Python 3.11.9, and `backend/pyproject.toml` sets Ruff's target to Python 3.11. No `requires-python` or other project metadata declares Python 3.14 as supported. The existing `.venv` is Python 3.14.4 and must be preserved. It works for static checks and test collection, but it is outside the version selected by CI. For final acceptance, the owner should approve installing Python 3.11.9 side by side and creating a separate environment, such as `.venv311`; do not recreate or replace `.venv` as part of this setup. After approval and installation of Python 3.11.9, the suggested commands are:

```powershell
py -3.11 -m venv .venv311
.\.venv311\Scripts\python.exe -m pip install -r backend\requirements.lock
```

These commands were not run during Phase 6.

## Database isolation requirements

`backend/config/settings/test.py` imports `config.settings.base`; `base.py` always selects PostgreSQL and reads these process environment variables:

| Variable | Required isolated value |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.test` (already selected by `backend/pytest.ini`) |
| `POSTGRES_DB` | Dedicated empty base database, e.g. `nextcare_fin_test_base`; never `nextcare_dev` |
| `POSTGRES_USER` | Locally provisioned test-only role |
| `POSTGRES_PASSWORD` | Supplied locally through a secret manager or hidden prompt; never put in source or chat |
| `POSTGRES_HOST` | `127.0.0.1` for the local PostgreSQL service |
| `POSTGRES_PORT` | `5432` only after confirming this is the local isolated test service |

The settings do not set `DATABASES["default"]["TEST"]["NAME"]`. Django/pytest-django therefore derives the temporary test database name as `test_` plus `POSTGRES_DB` (for the example: `test_nextcare_fin_test_base`). The test runner creates this database, applies project migrations to this temporary database, runs tests, and normally drops it during teardown. The base database is used only as the connection/template source and should be empty and isolated.

Before testing, the developer/DBA must confirm all of the following without granting access to production or ordinary development databases:

- The base database exists and is dedicated to FIN test setup.
- The role can connect to that base database and has `CREATEDB` for the one test run; it has no membership or ownership on `nextcare_dev`, production, or shared financial databases.
- The test database's migrations include `BtreeGistExtension` from the appointments app. Confirm the local PostgreSQL installation provides `btree_gist`; the temporary test database owner must be permitted to install this trusted extension, or the DBA must provision it for the isolated test database under the normal approved process.
- The generated `test_<base-name>` database does not already contain data that must be retained. Normal pytest teardown drops that temporary database.
- The configured host and port identify the authorized local PostgreSQL 18 service.

Do not run with `--create-db`, `--reuse-db`, `--keepdb`, `manage.py migrate`, or an override of `TEST.NAME` unless the database owner has explicitly approved the exact target and lifecycle. Do not run the suite with `POSTGRES_DB=nextcare_dev`.

## Test command after provisioning and authorization

Set the variables in the current PowerShell process only; do not write or echo the password. The secure prompt below does not print the entered value. It briefly places the password in the current process environment so psycopg can connect.

```powershell
$env:DJANGO_SETTINGS_MODULE = "config.settings.test"
$env:POSTGRES_DB = "nextcare_fin_test_base"
$env:POSTGRES_USER = "<locally-provisioned-test-role>"
$env:POSTGRES_HOST = "127.0.0.1"
$env:POSTGRES_PORT = "5432"
$securePassword = Read-Host "PostgreSQL test password" -AsSecureString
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
    Remove-Item Env:POSTGRES_DB, Env:POSTGRES_USER, Env:POSTGRES_HOST, Env:POSTGRES_PORT, Env:DJANGO_SETTINGS_MODULE -ErrorAction SilentlyContinue
}
if ($testExitCode -ne 0) { exit $testExitCode }
```

The command uses pytest-django as configured by `backend/pytest.ini`; it discovers the 37 tests in `apps/finance/tests.py` and targets `config.settings.test`. Collection alone does not create the database or execute assertions. Test execution creates the `test_...` database and applies migrations there. Do not add `--create-db`: ordinary pytest setup already creates a missing test database.

## Cleanup if a run is interrupted

On a normal completed run, pytest-django tears down its temporary test database. If the process is interrupted, do not blindly delete a database. First obtain owner authorization, verify the exact database name in the PostgreSQL catalog through the approved local account, and confirm it is exactly the temporary `test_<POSTGRES_DB>` database with no retained data. For the example, the read-only name check is:

```powershell
psql --host 127.0.0.1 --port 5432 --username $env:POSTGRES_USER --dbname nextcare_fin_test_base --tuples-only --command "SELECT datname FROM pg_database WHERE datname = 'test_nextcare_fin_test_base';"
```

Only after explicit owner authorization and confirming that the query returned exactly `test_nextcare_fin_test_base` may the database owner remove that exact temporary test database:

```powershell
dropdb --host 127.0.0.1 --port 5432 --username $env:POSTGRES_USER --if-exists test_nextcare_fin_test_base
```

Never drop the base database, `nextcare_dev`, an unrecognized database, or a database whose owner/data have not been verified. No cleanup command was run during Phase 6.

## Current readiness

At Phase 6 inspection, `.env` and the documented `D:\Nextcare\.env` files were absent, no PostgreSQL variables were set, and the test attempt remained blocked by `fe_sendauth: no password supplied`. The service was running and the loopback port was reachable, but service configuration inspection was denied by Windows permissions. No database was created, dropped, queried, or changed. Supply the approved local test configuration before running the command above.
