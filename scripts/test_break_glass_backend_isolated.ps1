$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$expectedBranch = 'feature/intern5-fr-iam12-break-glass-clinical'
$requiredBase = 'fd3c63551014aa579a55925ded33d40ab5ec82f0'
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
$headOutput = & git -C $repoRoot rev-parse HEAD
if ($LASTEXITCODE -ne 0) { throw 'Could not inspect the current Git HEAD.' }
$head = ($headOutput -join '').Trim()
$baseIsAncestor = & git -C $repoRoot merge-base --is-ancestor $requiredBase HEAD
if ($LASTEXITCODE -ne 0) {
    throw "Refusing to run: required verified baseline '$requiredBase' is not an ancestor of HEAD '$head'."
}
Write-Host "Verified branch baseline: $requiredBase; current HEAD: $head"

$suffix = [guid]::NewGuid().ToString('N').Substring(0, 12)
$networkName = "nextcare-break-glass-test-net-$suffix"
$dbContainer = "nextcare-break-glass-test-db-$suffix"
$runnerContainer = "nextcare-break-glass-test-runner-$suffix"
$imageTag = "nextcare-break-glass-test:$suffix"
$dbName = "break_glass_test_$suffix"
$dbUser = "break_glass_test_user_$suffix"
$dbPassword = [guid]::NewGuid().ToString('N')
$envFilePath = "/run/nextcare-break-glass-env-$suffix-does-not-exist"
$tempDir = Join-Path ([System.IO.Path]::GetTempPath()) "nextcare-break-glass-test-$suffix"
$verifierPath = Join-Path $tempDir 'verify_db.py'

$networkCreated = $false
$dbContainerCreated = $false
$runnerContainerCreated = $false
$imageBuilt = $false
$cleanupFailed = $false
$preserveResourcesForDiagnostics = $false
$exitCode = 1
$failedStage = 'preflight'

$verifierSource = @'
import importlib
import os
from pathlib import Path

assert os.environ.get("PYTHONPATH") == "/app/backend", "Unexpected PYTHONPATH"
assert os.environ.get("DJANGO_SETTINGS_MODULE") == "config.settings.test"
assert os.environ.get("DATABASE_URL", "") == "", "DATABASE_URL must be empty"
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
echo '[STAGE] Django migration model consistency'
python manage.py makemigrations --check --dry-run
echo '[STAGE] Applying migrations to disposable PostgreSQL only'
python manage.py migrate --noinput
echo '[STAGE] Verifying disposable database migration state'
python manage.py migrate --check
echo '[STAGE] Focused Reception emergency handoff, IAM Break-Glass and EMR authorization tests'
python -u -m pytest apps/iam/test_break_glass.py apps/emr/tests.py apps/emergency/tests.py::test_er_registration_triage_configurable_priority_nursing_emr_and_obs_bed apps/emergency/tests.py::test_er_rbac_department_isolation_referral_discharge_and_search apps/emergency/tests.py::test_er_concurrent_registration_and_seed_demo_idempotency -vv -s --setup-show --tb=short --durations=10
'@
$runnerScript = $runnerScript.Replace("`r`n", "`n")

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
    Write-Host '[DOCKER] List local image tags to check the generated tag.'
    $imageRows = @(& docker image ls --format '{{.Repository}}:{{.Tag}}' 2>&1)
    $imageListExitCode = $LASTEXITCODE
    if ($imageListExitCode -ne 0) {
        $imageRows | ForEach-Object { [Console]::Error.WriteLine($_) }
        throw "Docker image collision check failed with exit code $imageListExitCode."
    }
    if ($imageRows -contains $imageTag) {
        throw "Temporary Docker image tag already exists; refusing to overwrite it: $imageTag"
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

    Write-Host "Docker Engine available. Creating disposable resources with suffix $suffix."
    Write-Host 'Building a unique backend test image from this worktree.'
    $failedStage = 'Docker image build'
    Write-Host "[STAGE] Build temporary image $imageTag with the proven POR Dockerfile and repository-root context."
    & docker build --file (Join-Path $repoRoot 'infra/docker/backend.Dockerfile') --tag $imageTag $repoRoot
    $buildExitCode = $LASTEXITCODE
    if ($buildExitCode -ne 0) {
        throw "Disposable backend image build failed with Docker exit code $buildExitCode; Docker output is shown above."
    }

    # The empty-tag check above and successful build confirm this uniquely
    # generated image belongs to this invocation before cleanup can remove it.
    $imageBuilt = $true
    $failedStage = 'post-build image verification'
    Write-Host "Verifying that Docker created the expected image tag: $imageTag"
    $imageInspectOutput = @(& docker image inspect --format '{{.Id}}' $imageTag 2>&1)
    $imageInspectExitCode = $LASTEXITCODE
    if ($imageInspectExitCode -ne 0 -or $imageInspectOutput.Count -eq 0 -or [string]::IsNullOrWhiteSpace(($imageInspectOutput -join '').Trim())) {
        $imageInspectOutput | ForEach-Object { [Console]::Error.WriteLine($_) }
        throw "Docker build exited successfully, but generated image tag '$imageTag' could not be inspected. Stopping before PostgreSQL or pytest."
    }
    Write-Host "Verified disposable image ID: $(($imageInspectOutput -join '').Trim())"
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
        --mount $verifierMount `
        --env 'PYTHONPATH=/app/backend' `
        --env 'DJANGO_SETTINGS_MODULE=config.settings.test' `
        --env 'DATABASE_URL=' `
        --env "NEXTCARE_ENV_FILE=$envFilePath" `
        --env "POSTGRES_HOST=$dbContainer" `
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
        --env 'PYTHONPATH=/app/backend' `
        --env 'PYTHONUNBUFFERED=1' `
        --env 'DJANGO_SETTINGS_MODULE=config.settings.test' `
        --env 'DATABASE_URL=' `
        --env "NEXTCARE_ENV_FILE=$envFilePath" `
        --env "POSTGRES_HOST=$dbContainer" `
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
        $stateOutput = & docker inspect --format '{{json .State}}' $runnerContainer
        if ($LASTEXITCODE -ne 0) { throw 'Could not inspect disposable backend runner state.' }
        $state = ConvertFrom-Json -InputObject (($stateOutput -join '').Trim())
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
        if ($state.Status -in @('exited', 'dead')) {
            $runnerExitCode = [int]$state.ExitCode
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

    $finalStateOutput = & docker inspect --format '{{json .State}}' $runnerContainer
    $finalStateExitCode = $LASTEXITCODE
    if ($finalStateExitCode -eq 0) {
        $finalState = ConvertFrom-Json -InputObject (($finalStateOutput -join '').Trim())
        Write-Host "Runner final state: status=$($finalState.Status); exit_code=$($finalState.ExitCode); oom_killed=$($finalState.OOMKilled); started_at=$($finalState.StartedAt); finished_at=$($finalState.FinishedAt)"
        if (-not [string]::IsNullOrWhiteSpace([string]$finalState.Error)) {
            [Console]::Error.WriteLine("Docker runner state error: $($finalState.Error)")
        }
    }
    else {
        [Console]::Error.WriteLine("Could not retrieve final Docker runner state (exit code $finalStateExitCode).")
        $preserveResourcesForDiagnostics = $true
    }

    $finalLogsCaptured = $false
    for ($logAttempt = 1; $logAttempt -le 3; $logAttempt++) {
        Write-Host "[DOCKER] Capture complete final runner logs before cleanup (attempt $logAttempt of 3)."
        $finalLogResult = Get-DockerContainerLogsSafely -ContainerName $runnerContainer
        if ($finalLogResult.ExitCode -eq 0) {
            $finalLogs = @($finalLogResult.Lines)
            Write-Host '----- BEGIN COMPLETE DISPOSABLE RUNNER LOG -----'
            $finalLogs | ForEach-Object { Write-Host $_ }
            Write-Host '----- END COMPLETE DISPOSABLE RUNNER LOG -----'
            $finalLogsCaptured = $true
            break
        }
        [Console]::Error.WriteLine("Could not capture complete runner logs (Docker exit code $($finalLogResult.ExitCode)).")
        $finalLogResult.Lines | ForEach-Object { [Console]::Error.WriteLine($_) }
        if ($logAttempt -lt 3) { Start-Sleep -Seconds 1 }
    }
    if (-not $finalLogsCaptured) {
        $preserveResourcesForDiagnostics = $true
        [Console]::Error.WriteLine('Runner logs were not captured. Disposable runner, PostgreSQL, network and image will be preserved for manual inspection instead of being removed.')
        [Console]::Error.WriteLine("Runner container: $runnerContainer")
        [Console]::Error.WriteLine("Database container: $dbContainer")
        [Console]::Error.WriteLine("Internal network: $networkName")
        [Console]::Error.WriteLine("Temporary image: $imageTag")
        [Console]::Error.WriteLine("Inspect with: docker inspect $runnerContainer")
        [Console]::Error.WriteLine("Read logs with: docker logs $runnerContainer")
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
    if ($preserveResourcesForDiagnostics) {
        [Console]::Error.WriteLine('Disposable resources were intentionally retained because complete runner diagnostics are unavailable.')
    }
    elseif ($runnerContainerCreated) {
        Write-Host '[CLEANUP] Remove this invocation disposable backend runner.'
        & docker rm --force $runnerContainer *> $null
        if ($LASTEXITCODE -ne 0) { [Console]::Error.WriteLine('Could not remove this run’s disposable backend runner.'); $cleanupFailed = $true }
    }
    if (-not $preserveResourcesForDiagnostics -and $dbContainerCreated) {
        Write-Host '[CLEANUP] Remove this invocation disposable PostgreSQL container.'
        & docker rm --force $dbContainer *> $null
        if ($LASTEXITCODE -ne 0) { [Console]::Error.WriteLine('Could not remove this run’s disposable PostgreSQL container.'); $cleanupFailed = $true }
    }
    if (-not $preserveResourcesForDiagnostics -and $networkCreated) {
        Write-Host '[CLEANUP] Remove this invocation internal-only network.'
        & docker network rm $networkName *> $null
        if ($LASTEXITCODE -ne 0) { [Console]::Error.WriteLine('Could not remove this run’s disposable internal network.'); $cleanupFailed = $true }
    }
    if (-not $preserveResourcesForDiagnostics -and $imageBuilt) {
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
    if (-not $preserveResourcesForDiagnostics -and $imageBuilt) {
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
