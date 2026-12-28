# Shared integration database

The canonical shared integration database is the authorized Neon PostgreSQL project/production branch. Credentials are never committed.

## Configure locally

Obtain an authorized connection string through the project owner, then create an ignored `.env.local`:

```dotenv
NEXTCARE_DATABASE_ENV=shared-integration
DATABASE_URL=postgresql://<authorized-role>:<secret>@<authorized-neon-endpoint>/<database>?sslmode=require
```

Start the stack with the file explicitly selected:

```powershell
docker compose --env-file .env.local up --build -d
```

All database-connected services receive the same `DATABASE_URL` and `NEXTCARE_DATABASE_ENV` values. Shared mode fails closed when `DATABASE_URL` is absent; it never silently falls back to local PostgreSQL.

## Isolated local mode

Use `NEXTCARE_DATABASE_ENV=local` with explicit `POSTGRES_*` values and the preserved local volume. Do not use local mode for shared integration verification and do not copy local data into Neon.

## Read-only checks

```powershell
docker compose --env-file .env.local config
docker compose --env-file .env.local exec api-web python manage.py check
docker compose --env-file .env.local exec api-web python manage.py makemigrations --check --dry-run
docker compose --env-file .env.local exec api-web python manage.py showmigrations
docker compose --env-file .env.local exec api-web python manage.py migrate --plan
```

Do not apply migrations to shared Neon from individual developer startup scripts. Confirm the frontend uses the backend API (`VITE_API_BASE_URL=/api/v1`); it must never connect directly to Neon.
