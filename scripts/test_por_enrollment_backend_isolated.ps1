param(
    [switch]$PreflightOnly,
    [switch]$LintOnly,
    [switch]$UpgradePath,
    [string]$PytestExpression = ''
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$expectedBranch = 'codex/nextcare-reconcile-20261227-1929'
$expectedBase = '6f4bf3aee403431a94f415baf217cd15830cf083'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$gitRootOutput = & git -C $repoRoot rev-parse --show-toplevel
if ($LASTEXITCODE -ne 0) { throw 'Could not resolve the repository root.' }
$gitRoot = (Resolve-Path ($gitRootOutput -join '').Trim()).Path
if (-not [string]::Equals($repoRoot, $gitRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing to run outside the repository root: $gitRoot"
}

$branchOutput = & git -C $repoRoot branch --show-current
if ($LASTEXITCODE -ne 0) { throw 'Could not inspect the current Git branch.' }
$branch = ($branchOutput -join '').Trim()
if ($branch -ne $expectedBranch) {
    throw "Refusing to run on branch '$branch'; expected '$expectedBranch'."
}
$baseIsAncestor = & git -C $repoRoot merge-base --is-ancestor $expectedBase HEAD
$baseCheckExitCode = $LASTEXITCODE
if ($baseCheckExitCode -ne 0) {
    throw "Refusing to run: validated candidate base '$expectedBase' is not an ancestor of the current HEAD."
}

$suffix = [guid]::NewGuid().ToString('N').Substring(0, 12)
$networkName = "nextcare-break-glass-test-net-$suffix"
$dbContainer = "nextcare-break-glass-test-db-$suffix"
$runnerContainer = "nextcare-break-glass-test-runner-$suffix"
$imageTag = 'nextcare-backend-test:enrollment-reconciled-3eeeff7'
$expectedImageId = 'sha256:6df1aeb2ebff42ed6e886ff1e248031b065329d74c2282e7991c077ea8f868bd'
$dbName = 'nextcare_test'
$dbUser = 'nextcare_test_runner'
$dbPassword = [guid]::NewGuid().ToString('N')
$testDatabaseUrl = "postgresql://$dbUser`:$dbPassword@postgres-test:5432/$dbName"
$envFilePath = "/run/nextcare-break-glass-env-$suffix-does-not-exist"
$tempDir = Join-Path ([System.IO.Path]::GetTempPath()) "nextcare-break-glass-test-$suffix"
$verifierPath = Join-Path $tempDir 'verify_db.py'
$backendPath = (Resolve-Path (Join-Path $repoRoot 'backend')).Path
$backendMount = "type=bind,source=$backendPath,target=/app/backend,readonly"

$networkCreated = $false
$dbContainerCreated = $false
$runnerContainerCreated = $false
$imageBuilt = $false
$cleanupFailed = $false
$exitCode = 1
$failedStage = 'preflight'

$verifierSource = @'
import importlib
import os
from pathlib import Path

assert os.environ.get("PYTHONPATH") == "/app/backend", "Unexpected PYTHONPATH"
assert os.environ.get("DJANGO_SETTINGS_MODULE") == "config.settings.test"
assert os.environ.get("NEXTCARE_TEST_MODE") == "isolated", "Isolated test mode is required"
assert os.environ.get("DATABASE_URL", "") == "", "DATABASE_URL must be empty"
assert os.environ.get("TEST_DATABASE_URL", "").startswith("postgresql://"), "Explicit isolated test database URL is required"
env_file = os.environ.get("NEXTCARE_ENV_FILE", "")
assert env_file and not Path(env_file).exists(), "Unexpected environment file is present"

importlib.import_module("config.settings.test")
import django
django.setup()
from django.conf import settings
from django.db import connection

database = settings.DATABASES["default"]
assert database["ENGINE"] == "django.db.backends.postgresql", database["ENGINE"]
assert database["HOST"] == os.environ["POSTGRES_HOST"], database["HOST"]
assert database["NAME"] == os.environ["POSTGRES_DB"], database["NAME"]
assert database["USER"] == os.environ["POSTGRES_USER"], database["USER"]
assert str(database["PORT"]) == "5432", database["PORT"]
assert database["HOST"] == "postgres-test", database["HOST"]
assert database["NAME"] == "nextcare_test", database["NAME"]
assert settings.NEXTCARE_ENABLE_BREAK_GLASS is False, "Test runner must keep the deployment feature gate disabled"

connection.ensure_connection()
with connection.cursor() as cursor:
    cursor.execute("SELECT current_database(), version()")
    current_name, server_version = cursor.fetchone()
assert current_name == os.environ["POSTGRES_DB"], current_name
assert "PostgreSQL 16" in server_version, server_version
print("Isolation gate passed: test settings, PostgreSQL 16, disposable host/database/user, empty DATABASE_URL, absent env file, disabled deployment gate, and live isolated connection verified.")
'@

$runnerScript = @'
set -eu
echo '[STAGE] Django system check'
python manage.py check
echo '[STAGE] Inspecting the migration plan'
python manage.py migrate --plan
echo '[STAGE] Django migration model consistency'
python manage.py makemigrations --check --dry-run
echo '[STAGE] Applying migrations to disposable PostgreSQL only'
python manage.py migrate --noinput
echo '[STAGE] Verifying disposable database migration state'
python manage.py migrate --check
echo '[STAGE] Targeted IAM/PAT Enrollment Ruff checks'
python -m ruff check --no-cache apps/iam/services.py apps/iam/serializers.py apps/iam/views.py apps/iam/urls.py apps/iam/test_restricted_patient_access.py apps/patients/enrollment_serializers.py apps/patients/enrollment_views.py apps/patients/urls.py apps/patients/tests.py apps/patients/test_enrollment_acceptance.py apps/patients/test_patient_portal_provisioning.py apps/telemedicine/tests.py
echo '[STAGE] Focused IAM, Enrollment, PAT, appointment, TEL, and Break-Glass regressions'
python -u -m pytest apps/iam/test_restricted_patient_access.py apps/iam/test_patient_enrollment_http.py apps/iam/test_patient_username_allocation.py apps/iam/test_security_integration.py apps/iam/test_break_glass.py apps/patients/tests.py apps/patients/test_patient_enrollment_api.py apps/patients/test_patient_enrollment_foundation.py apps/patients/test_first_visit_verification.py apps/patients/test_first_visit_linkage.py apps/patients/test_enrollment_acceptance.py apps/patients/test_patient_portal_provisioning.py apps/patients/test_portal.py apps/appointments/test_preregistration_booking.py apps/appointments/test_concurrency.py apps/telemedicine/tests.py -vv -s --tb=short --durations=10
'@
$runnerScript = $runnerScript.Replace("`r`n", "`n")
if ($LintOnly) {
    if ($PreflightOnly -or $UpgradePath -or -not [string]::IsNullOrWhiteSpace($PytestExpression)) {
        throw 'LintOnly cannot be combined with another runner mode.'
    }
    $runnerScript = @'
set -eu
python -m ruff check --no-cache --diff apps/iam/services.py apps/iam/serializers.py apps/iam/views.py apps/iam/urls.py apps/iam/test_restricted_patient_access.py apps/patients/enrollment_serializers.py apps/patients/enrollment_views.py apps/patients/urls.py apps/patients/tests.py apps/patients/test_enrollment_acceptance.py apps/patients/test_patient_portal_provisioning.py apps/telemedicine/tests.py
'@
    $runnerScript = $runnerScript.Replace("`r`n", "`n")
}
elseif ($PreflightOnly) {
    $runnerScript = @'
set -eu
echo '[STAGE] Django system check'
python manage.py check
echo '[STAGE] Inspecting the migration plan without applying migrations'
python manage.py migrate --plan
echo '[STAGE] Checking for model-to-migration drift'
python manage.py makemigrations --check --dry-run
echo '[STAGE] Targeted IAM/PAT Enrollment Ruff checks'
python -m ruff check --no-cache --diff apps/iam/services.py apps/iam/serializers.py apps/iam/views.py apps/iam/urls.py apps/iam/test_restricted_patient_access.py apps/patients/enrollment_serializers.py apps/patients/enrollment_views.py apps/patients/urls.py apps/patients/test_enrollment_acceptance.py apps/patients/test_patient_portal_provisioning.py
'@
    $runnerScript = $runnerScript.Replace("`r`n", "`n")
}
elseif ($UpgradePath) {
    $runnerScript = @'
set -eu
echo '[STAGE] Django system check'
python manage.py check
echo '[STAGE] Django migration model consistency'
python manage.py makemigrations --check --dry-run
echo '[STAGE] Apply IAM migrations through the pre-access-class state'
python manage.py migrate iam 0010_enrollment_delivery_state --noinput
echo '[STAGE] Simulate an already-present access_class column and constraint in disposable PostgreSQL'
python - <<'PY'
import django
django.setup()
from django.db import connection
with connection.cursor() as cursor:
    cursor.execute('ALTER TABLE iam_workspace_grants ADD COLUMN access_class varchar(16) NOT NULL DEFAULT $$clinical$$')
    cursor.execute('ALTER TABLE iam_workspace_grants ADD CONSTRAINT ck_iam_grant_access_class CHECK (access_class IN ($$clinical$$, $$restricted$$))')
print('Disposable pre-existing access_class schema installed.')
PY
echo '[STAGE] Inspecting upgrade migration plan'
python manage.py migrate --plan
echo '[STAGE] Applying remaining migrations to disposable PostgreSQL only'
python manage.py migrate --noinput
echo '[STAGE] Verifying disposable database migration state'
python manage.py migrate --check
echo '[STAGE] Targeted IAM/PAT Enrollment Ruff checks'
python -m ruff check --no-cache --output-format concise apps/iam/services.py apps/iam/serializers.py apps/iam/views.py apps/iam/urls.py apps/iam/test_restricted_patient_access.py apps/patients/enrollment_serializers.py apps/patients/enrollment_views.py apps/patients/urls.py apps/patients/tests.py apps/patients/test_enrollment_acceptance.py apps/patients/test_patient_portal_provisioning.py apps/telemedicine/tests.py
echo '[STAGE] Focused IAM, Enrollment, PAT, appointment, TEL, and Break-Glass regressions'
python -u -m pytest apps/iam/test_restricted_patient_access.py apps/iam/test_patient_enrollment_http.py apps/iam/test_patient_username_allocation.py apps/iam/test_security_integration.py apps/iam/test_break_glass.py apps/patients/tests.py apps/patients/test_patient_enrollment_api.py apps/patients/test_patient_enrollment_foundation.py apps/patients/test_first_visit_verification.py apps/patients/test_first_visit_linkage.py apps/patients/test_enrollment_acceptance.py apps/patients/test_patient_portal_provisioning.py apps/patients/test_portal.py apps/appointments/test_preregistration_booking.py apps/appointments/test_concurrency.py apps/telemedicine/tests.py -vv -s --tb=short --durations=10
'@
    $runnerScript = $runnerScript.Replace("`r`n", "`n")
}

if (-not [string]::IsNullOrWhiteSpace($PytestExpression)) {
    if ($PreflightOnly) { throw 'A pytest expression cannot be combined with -PreflightOnly.' }
    if ($PytestExpression -notmatch '^[A-Za-z0-9_ -]+$') {
        throw 'Pytest expression may contain only test-name characters, spaces and the word "or".'
    }
    $runnerScript = $runnerScript.Replace('--tb=short', '--tb=long')
    $runnerScript = $runnerScript.Replace('--durations=10', "--durations=10 -k `"$PytestExpression`"")
}

function Get-DockerContainerLogsSafely {
    param(
        [Parameter(Mandatory = $true)][string]$ContainerName,
        [int]$Tail = 0
    )

    $previousPreference = $ErrorActionPreference
    try {
        # Docker forwards the container's stdout and stderr. In Windows
        # PowerShell, native stderr can otherwise become a terminating error
        # when the script-wide preference is Stop. Merge it for display only;
        # always use Docker's native exit code to determine log-command health.
        $ErrorActionPreference = 'Continue'
        $dockerArguments = @('logs')
        if ($Tail -gt 0) { $dockerArguments += @('--tail', [string]$Tail) }
        $dockerArguments += $ContainerName
        $lines = @(& docker @dockerArguments 2>&1)
        $nativeExitCode = $LASTEXITCODE
        return [pscustomobject]@{
            ExitCode = $nativeExitCode
            Lines = $lines
        }
    }
    catch {
        return [pscustomobject]@{
            ExitCode = 1
            Lines = @($_.Exception.Message)
        }
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
}

try {
    $null = New-Item -ItemType Directory -Path $tempDir
    Set-Content -LiteralPath $verifierPath -Value $verifierSource -Encoding utf8

    $failedStage = 'Docker Engine check'
    Write-Host '[STAGE] Check Docker Engine availability.'
    $dockerVersion = & docker version --format '{{.Server.Version}}'
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace(($dockerVersion -join '').Trim())) {
        throw 'Docker Engine is unavailable to this Windows PowerShell session.'
    }

    $failedStage = 'unique resource collision check'
    Write-Host '[STAGE] Confirm unique temporary image, container and network names are unused.'
    Write-Host "[DOCKER] Verify prepared locked-dependency image $imageTag."
    $imageInspectOutput = @(& docker image inspect --format '{{.Id}}' $imageTag 2>&1)
    $imageInspectExitCode = $LASTEXITCODE
    $actualImageId = ($imageInspectOutput -join '').Trim()
    if ($imageInspectExitCode -ne 0 -or $actualImageId -ne $expectedImageId) {
        $imageInspectOutput | ForEach-Object { [Console]::Error::WriteLine($_) }
        throw "Prepared candidate image is missing or has an unexpected ID. Expected $expectedImageId; got '$actualImageId'."
    }

    Write-Host '[DOCKER] List all containers to check the generated container names.'
    $containerRows = @(& docker container ls --all --format '{{.Names}}' 2>&1)
    $containerListExitCode = $LASTEXITCODE
    if ($containerListExitCode -ne 0) {
        $containerRows | ForEach-Object { [Console]::Error.WriteLine($_) }
        throw "Docker container collision check failed with exit code $containerListExitCode."
    }
    if (($containerRows -contains $dbContainer) -or ($containerRows -contains $runnerContainer)) {
        throw 'A generated disposable container name already exists; refusing to reuse it.'
    }

    Write-Host '[DOCKER] List networks to check the generated network name.'
    $networkRows = @(& docker network ls --format '{{.Name}}' 2>&1)
    $networkListExitCode = $LASTEXITCODE
    if ($networkListExitCode -ne 0) {
        $networkRows | ForEach-Object { [Console]::Error.WriteLine($_) }
        throw "Docker network collision check failed with exit code $networkListExitCode."
    }
    if ($networkRows -contains $networkName) {
        throw "Temporary Docker network already exists; refusing to reuse it: $networkName"
    }

    Write-Host "Docker Engine available. Using verified locked-dependency image $imageTag ($actualImageId)."
    Write-Host "Creating disposable PostgreSQL 16 and runner resources with suffix $suffix."

    $failedStage = 'internal network creation'
    Write-Host '[STAGE] Create the private internal-only test network.'
    Write-Host 'Creating an internal-only Docker network.'
    & docker network create --internal $networkName
    if ($LASTEXITCODE -ne 0) { throw 'Disposable internal Docker network creation failed.' }
    $networkCreated = $true

    $failedStage = 'disposable PostgreSQL creation'
    Write-Host '[STAGE] Start PostgreSQL 16 with temporary storage and no published port.'
    Write-Host 'Starting PostgreSQL 16 with temporary in-container storage and no published port.'
    & docker run --detach `
        --name $dbContainer `
        --network $networkName `
        --network-alias postgres-test `
        --tmpfs '/var/lib/postgresql/data:rw,size=768m' `
        --env "POSTGRES_DB=$dbName" `
        --env "POSTGRES_USER=$dbUser" `
        --env "POSTGRES_PASSWORD=$dbPassword" `
        --env 'PGDATA=/var/lib/postgresql/data/pgdata' `
        postgres:16-alpine
    if ($LASTEXITCODE -ne 0) { throw 'Disposable PostgreSQL container failed to start.' }
    $dbContainerCreated = $true

    $databaseReady = $false
    $failedStage = 'disposable PostgreSQL readiness'
    Write-Host '[STAGE] Wait for disposable PostgreSQL readiness.'
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        Write-Host "[DOCKER] PostgreSQL readiness attempt $($attempt + 1)."
        & docker exec $dbContainer pg_isready --username $dbUser --dbname $dbName *> $null
        if ($LASTEXITCODE -eq 0) { $databaseReady = $true; break }
        Start-Sleep -Seconds 2
    }
    if (-not $databaseReady) { throw 'Disposable PostgreSQL did not become ready within 120 seconds.' }

    $verifierMount = "type=bind,source=$verifierPath,target=/tmp/verify_db.py,readonly"
    $failedStage = 'database isolation gate'
    Write-Host '[STAGE] Verify disposable database settings and connection.'
    Write-Host 'Running the database-isolation gate before Django checks, migrations or pytest.'
    & docker run --rm `
        --network $networkName `
        --mount $backendMount `
        --mount $verifierMount `
        --env 'PYTHONPATH=/app/backend' `
        --env 'DJANGO_SETTINGS_MODULE=config.settings.test' `
        --env 'NEXTCARE_TEST_MODE=isolated' `
        --env "TEST_DATABASE_URL=$testDatabaseUrl" `
        --env 'DATABASE_URL=' `
        --env "NEXTCARE_ENV_FILE=$envFilePath" `
        --env 'POSTGRES_HOST=postgres-test' `
        --env 'POSTGRES_PORT=5432' `
        --env "POSTGRES_DB=$dbName" `
        --env "POSTGRES_USER=$dbUser" `
        --env "POSTGRES_PASSWORD=$dbPassword" `
        --env 'NEXTCARE_ENABLE_BREAK_GLASS=false' `
        $imageTag python /tmp/verify_db.py
    if ($LASTEXITCODE -ne 0) { throw 'Database isolation verification failed; no Django checks or pytest were run.' }

    Write-Host 'Starting Django checks, migration checks and focused backend tests in the disposable container.'
    $failedStage = 'disposable test-runner creation'
    Write-Host '[STAGE] Create the disposable backend test runner from the verified image.'
    & docker run --detach `
        --name $runnerContainer `
        --network $networkName `
        --mount $backendMount `
        --env 'PYTHONPATH=/app/backend' `
        --env 'PYTHONUNBUFFERED=1' `
        --env 'DJANGO_SETTINGS_MODULE=config.settings.test' `
        --env 'NEXTCARE_TEST_MODE=isolated' `
        --env "TEST_DATABASE_URL=$testDatabaseUrl" `
        --env 'DATABASE_URL=' `
        --env "NEXTCARE_ENV_FILE=$envFilePath" `
        --env 'POSTGRES_HOST=postgres-test' `
        --env 'POSTGRES_PORT=5432' `
        --env "POSTGRES_DB=$dbName" `
        --env "POSTGRES_USER=$dbUser" `
        --env "POSTGRES_PASSWORD=$dbPassword" `
        --env 'NEXTCARE_ENABLE_BREAK_GLASS=false' `
        $imageTag sh -lc $runnerScript
    if ($LASTEXITCODE -ne 0) { throw 'Could not start the disposable backend runner.' }
    $runnerContainerCreated = $true

    $timeoutMinutes = 35
    $startedAt = Get-Date
    $visibleLogCount = 0
    $runnerExitCode = $null
    $logAccessWarningShown = $false
    $failedStage = 'Django checks, migrations or pytest'
    Write-Host '[STAGE] Monitor Django checks, migration checks and focused pytest execution.'
    while ($null -eq $runnerExitCode) {
        Write-Host '[DOCKER] Inspect disposable runner state.'
        $stateOutput = & docker inspect --format '{{.State.Status}}|{{.State.ExitCode}}' $runnerContainer
        if ($LASTEXITCODE -ne 0) { throw 'Could not inspect disposable backend runner state.' }
        $state = ($stateOutput -join '').Trim().Split('|')
        Write-Host '[DOCKER] Read disposable runner progress logs.'
        $logResult = Get-DockerContainerLogsSafely -ContainerName $runnerContainer
        $logs = @($logResult.Lines)
        if ($logResult.ExitCode -ne 0) {
            if (-not $logAccessWarningShown) {
                [Console]::Error.WriteLine("Docker log retrieval returned exit code $($logResult.ExitCode); pytest container state remains authoritative.")
                $logs | ForEach-Object { [Console]::Error.WriteLine($_) }
                $logAccessWarningShown = $true
            }
        }
        elseif ($logs.Count -gt $visibleLogCount) {
            $logs | Select-Object -Skip $visibleLogCount | ForEach-Object { Write-Host $_ }
            $visibleLogCount = $logs.Count
            $logAccessWarningShown = $false
        }
        if ($state[0] -in @('exited', 'dead')) {
            $runnerExitCode = [int]$state[1]
            if ($runnerExitCode -ne 0) {
                $lastStage = ($logs | Where-Object { $_ -match '^\[STAGE\]' } | Select-Object -Last 1)
                if ($lastStage) { $failedStage = $lastStage.Trim() }
            }
            break
        }
        if (((Get-Date) - $startedAt).TotalMinutes -ge $timeoutMinutes) {
            $failedStage = 'backend runner timeout'
            [Console]::Error.WriteLine("Isolated backend verification timed out after $timeoutMinutes minutes.")
            $lastStage = ($logs | Where-Object { $_ -match '^\[STAGE\]' } | Select-Object -Last 1)
            if ($lastStage) { [Console]::Error.WriteLine("Last reported stage: $lastStage") }
            [Console]::Error.WriteLine('Disposable PostgreSQL log tail:')
            Write-Host '[DOCKER] Read disposable PostgreSQL logs.'
            $databaseLogResult = Get-DockerContainerLogsSafely -ContainerName $dbContainer -Tail 60
            $databaseLogResult.Lines | ForEach-Object { Write-Host $_ }
            if ($databaseLogResult.ExitCode -ne 0) {
                [Console]::Error.WriteLine("Could not retrieve disposable PostgreSQL logs; Docker exit code $($databaseLogResult.ExitCode).")
            }
            [Console]::Error.WriteLine('Sanitized session wait summary for this run database:')
            $activityQuery = "SELECT datname, state, wait_event_type, wait_event, count(*) FROM pg_stat_activity WHERE datname = '$dbName' OR datname = 'test_$dbName' GROUP BY datname, state, wait_event_type, wait_event ORDER BY datname, state;"
            Write-Host '[DOCKER] Read sanitized activity summary from disposable PostgreSQL.'
            & docker exec $dbContainer psql --no-psqlrc --username $dbUser --dbname postgres --command $activityQuery
            if ($LASTEXITCODE -ne 0) { [Console]::Error.WriteLine('Could not retrieve the disposable PostgreSQL wait summary.') }
            $runnerExitCode = 124
            break
        }
        Start-Sleep -Seconds 5
    }

    Write-Host "Isolated backend verification exit code: $runnerExitCode"
    if ($runnerExitCode -ne 0) {
        [Console]::Error.WriteLine("Disposable backend runner failed with actual container exit code $runnerExitCode.")
        [Console]::Error.WriteLine('The final runner log output is shown above when Docker log retrieval was available.')
    }
    $exitCode = $runnerExitCode
}
catch {
    [Console]::Error.WriteLine("Break-Glass isolated verification failed during '$failedStage': $($_.Exception.Message)")
    $exitCode = 1
}
finally {
    if ($runnerContainerCreated) {
        Write-Host '[CLEANUP] Remove this invocation disposable backend runner.'
        & docker rm --force $runnerContainer *> $null
        if ($LASTEXITCODE -ne 0) { [Console]::Error.WriteLine('Could not remove this run’s disposable backend runner.'); $cleanupFailed = $true }
    }
    if ($dbContainerCreated) {
        Write-Host '[CLEANUP] Remove this invocation disposable PostgreSQL container.'
        & docker rm --force $dbContainer *> $null
        if ($LASTEXITCODE -ne 0) { [Console]::Error.WriteLine('Could not remove this run’s disposable PostgreSQL container.'); $cleanupFailed = $true }
    }
    if ($networkCreated) {
        Write-Host '[CLEANUP] Remove this invocation internal-only network.'
        & docker network rm $networkName *> $null
        if ($LASTEXITCODE -ne 0) { [Console]::Error.WriteLine('Could not remove this run’s disposable internal network.'); $cleanupFailed = $true }
    }
    if ($imageBuilt) {
        Write-Host "[CLEANUP] Verify temporary image tag before removal: $imageTag"
        $cleanupImageOutput = @(& docker image inspect --format '{{.Id}}' $imageTag 2>&1)
        $cleanupImageInspectExitCode = $LASTEXITCODE
        $cleanupImageText = $cleanupImageOutput -join "`n"
        if ($cleanupImageInspectExitCode -ne 0) {
            if ($cleanupImageText -match 'No such image|image .* not found') {
                Write-Host '[CLEANUP] Temporary image is already absent; skipping image removal.'
                $imageBuilt = $false
            }
            else {
                $cleanupImageOutput | ForEach-Object { [Console]::Error.WriteLine($_) }
                [Console]::Error.WriteLine('Could not verify the temporary image; it was not removed.')
                $cleanupFailed = $true
                $imageBuilt = $false
            }
        }
    }
    if ($imageBuilt) {
        Write-Host "[CLEANUP] Remove verified temporary image $imageTag."
        & docker image rm $imageTag *> $null
        if ($LASTEXITCODE -ne 0) { [Console]::Error.WriteLine('Could not remove this run’s temporary image tag.'); $cleanupFailed = $true }
    }
    if (Test-Path -LiteralPath $verifierPath) {
        Remove-Item -LiteralPath $verifierPath -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $tempDir) {
        Remove-Item -LiteralPath $tempDir -Force -ErrorAction SilentlyContinue
    }
    Remove-Variable dbPassword -ErrorAction SilentlyContinue
}

if ($cleanupFailed) {
    [Console]::Error.WriteLine('Cleanup failed for at least one uniquely named disposable resource; inspect the printed name and remove only that resource.')
    if ($exitCode -eq 0) { $exitCode = 1; $failedStage = 'cleanup' }
}
if ($exitCode -ne 0) { [Console]::Error.WriteLine("Failed stage: $failedStage") }
Write-Host "Final isolated verification exit code: $exitCode"
exit $exitCode
