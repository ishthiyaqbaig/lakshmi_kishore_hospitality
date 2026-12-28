# FR-FIN local synthetic demo

This is a separate local database workflow for the existing FR-FIN APIs. It creates one hospital (`LKSH-FIN-DEMO`), one non-superuser Finance account, and a Finance workspace grant using the dedicated `R-FIN-LOCAL-DEMO` role. The initializer grants FIN permissions only to that dedicated role and does not change the shared Accountant (`R-11`) role or remove existing user-role assignments. Existing Finance workspace grants for the demo account are retained, so an account with legacy grants can have more than one active Finance role.

The command adds missing synthetic accounts, two fictional periods, balanced journals, manually posted receipt/payment/contra vouchers, AR/AP debtors and invoices, and synthetic receipt/payment allocations. It does not delete or reset records. It does not overwrite existing posting mappings; if an existing mapping differs from the illustrative mapping, the transaction is rejected. Historical receipts and invoice workflow states are preserved. All synthetic chart labels, voucher purposes and journal descriptions say `DEMO` or `synthetic demo only`.

## Safety boundary

`seed_finance_demo` refuses to run unless Django `DEBUG` is true, `NEXTCARE_ENABLE_FIN_DEMO=true`, the environment is not production, and the selected database is exactly `nextcare_fin_demo` on loopback port `55434`. The local PostgreSQL container uses tmpfs and binds only to `127.0.0.1`. The production guard was verified to reject execution. Do not point this command at the normal development, shared, or production database.

## Start and initialize

Run from the repository root in PowerShell. Generate a fresh database password for each database container:

```powershell
$dbPassword = [Convert]::ToBase64String([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(24))
docker run --rm -d --name nextcare-fin-demo-db `
  -e POSTGRES_DB=nextcare_fin_demo `
  -e POSTGRES_USER=nextcare_fin_demo `
  -e POSTGRES_PASSWORD=$dbPassword `
  -p 127.0.0.1:55434:5432 `
  --tmpfs /var/lib/postgresql:rw,size=1g postgres:18-alpine
```

Set process-local configuration and apply the repository migrations to that disposable database:

```powershell
$env:DJANGO_SETTINGS_MODULE = "config.settings.local"
$env:DJANGO_DEBUG = "true"
$env:DJANGO_ALLOWED_HOSTS = "127.0.0.1,localhost"
$env:CSRF_TRUSTED_ORIGINS = "http://127.0.0.1:5174,http://localhost:5174"
$env:NEXTCARE_ENVIRONMENT = "local"
$env:NEXTCARE_ENABLE_FIN_DEMO = "true"
$env:POSTGRES_DB = "nextcare_fin_demo"
$env:POSTGRES_USER = "nextcare_fin_demo"
$env:POSTGRES_PASSWORD = $dbPassword
$env:POSTGRES_HOST = "127.0.0.1"
$env:POSTGRES_PORT = "55434"
Set-Location backend
..\.venv\Scripts\python.exe manage.py migrate --noinput
..\.venv\Scripts\python.exe manage.py seed_finance_demo
```

The seed command generates a random password only when creating the non-superuser `demo.finance.local` account, and prints it once. Save that output locally. Rerunning the seed command is idempotent and does not change an existing password. Use `--rotate-password` only when a replacement is needed. Browser verification also leaves clearly marked synthetic AR/AP invoices, a synthetic receipt voucher, and linked posted journals in the isolated demo DB.

## Start and stop the app

In a backend PowerShell window, with the database environment above set:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m uvicorn config.asgi:application --host 127.0.0.1 --port 18000
```

In a frontend PowerShell window:

```powershell
Set-Location frontend
$env:VITE_DEV_PROXY_TARGET = "http://127.0.0.1:18000"
npm.cmd run dev -- --host 127.0.0.1 --port 5174 --strictPort
```

Open `http://127.0.0.1:5174/login`, enter the generated username and password, then open the Finance workspace. The API is at `http://127.0.0.1:18000/api/`. Stop each app with Ctrl+C. Stop the disposable database with `docker stop nextcare-fin-demo-db`; because the container uses `--rm` and tmpfs, stopping it removes only this synthetic demo database. To reset the demo, start a new container and repeat migration and seed steps.

The frontend's finance and payment screens use the verified REST APIs. Workspace notification WebSockets additionally require a Redis service at `CHANNEL_LAYERS_URL` (default `redis://127.0.0.1:6379/3`); if Redis is not running locally, the browser may log a WebSocket connection warning while Finance REST workflows continue to work.

## Scope and policy limits

The seed values are fictional illustrations, not approved opening balances or account mappings. No report should be interpreted as Lakshmi Kishore hospital financial data. The isolated seed now creates 5 synthetic debtors, 10 receivable invoices, 5 Procurement supplier records, 10 payable invoices, posted AR/AP invoices, mapped receipt/payment journals, and customer/supplier advances. The seed rerun retained the existing local password. Billing AR and Procurement AP source handoffs remain unapproved/deferred; supplier invoice line matching, statements, control-account reconciliation, expense, petty-cash, and bank-reconciliation workflows are outside this phase.
