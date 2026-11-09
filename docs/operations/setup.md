# Operations Setup

This page gets a local or first deployment instance running. For the full settings catalog see
[Configuration](configuration.md); for TLS, process supervision, and backups see
[Deployment](deployment.md).

## Prerequisites

- Python 3.12 managed by [uv](https://docs.astral.sh/uv/)
- Node.js 22.12+ and npm
- Network access to the central Oracle application schema and monitored targets
- A central `orapulse` application-schema account (never SYS) with migration/owner privileges
- A Fernet encryption key stored outside the database

## 1. Create local environment files

From the repository root (Windows PowerShell):

```powershell
Copy-Item backend/.env.example backend/.env
Copy-Item frontend/.env.example frontend/.env.local
```

POSIX:

```sh
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env.local
```

Edit `backend/.env`:

- `ORAPULSE_DATABASE_URL` — central application-schema URL. Percent-encode URL-special characters.
  Never put SYS in this URL.
- `ORAPULSE_TARGET_ENCRYPTION_KEY` — generate once and back it up outside the database:
  `uv run --directory backend python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- `ORAPULSE_BOOTSTRAP_ADMIN_USERNAME` / `ORAPULSE_BOOTSTRAP_ADMIN_PASSWORD` — only while the user
  table is empty. Remove both after the first Admin exists.

Edit `frontend/.env.local` only if the API is not at the default `http://127.0.0.1:8000`. Never put
credentials in `VITE_*` values.

Both files are Git-ignored. `backend/.secrets/targets.json` is an optional development-only seed
source; see [Configuration](configuration.md#target-registration).

## 2. Install backend dependencies

```powershell
Set-Location backend
uv sync --locked
```

## 3. Review and apply migrations

Run from `backend/` with the central connection configured:

```powershell
uv run alembic history
uv run alembic upgrade head --sql   # compile-only review; no connection
uv run alembic current
uv run alembic upgrade head         # after backup/review
uv run alembic check
```

Back up the central schema and the external encryption key before applying DDL. The migration
identity must be `orapulse`, never SYS. If a privilege is missing, record the exact requirement and
stop; do not grant automatically or switch identities. Downgrades are not assumed data-preserving.
See [Deployment](deployment.md#migrations-backups-and-rollback).

On 2026-11-09 the verified environment was already at `0005_top_sql_details (head)` with no metadata
drift; that pass did not apply a migration.

## 4. Start the API

```powershell
Set-Location backend
uv run orapulse-api
```

Equivalent explicit form:

```powershell
uv run uvicorn orapulse.main:app --host 127.0.0.1 --port 8000
```

The API does not start the collector. If the user table is empty and bootstrap credentials are
absent, startup fails closed. If registered targets exist and the encryption key is absent, startup
fails closed.

## 5. Start the collector (separate process)

```powershell
Set-Location backend
uv run orapulse-collector
```

It requires `ORAPULSE_DATABASE_URL` and `ORAPULSE_TARGET_ENCRYPTION_KEY`, acquires the central lease,
discovers enabled targets, and runs bounded read-only collection. Stop it with `Ctrl+C`, `SIGTERM`,
or Windows `CTRL_BREAK`; it drains work and releases the lease.

## 6. Start or build the frontend

Development:

```powershell
Set-Location frontend
npm ci
npm run dev
```

Production-style local build:

```powershell
Set-Location frontend
$env:VITE_API_BASE_URL = "https://orapulse.example.com"
npm run build
npm run preview
```

Serve `frontend/dist/` from the HTTPS reverse proxy in a real deployment. The API and frontend must
be same-site because session cookies are `SameSite=Strict`.

## 7. Verify

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health/live
Invoke-RestMethod http://127.0.0.1:8000/health/ready
```

Expected: liveness `ok`; readiness `ready` with `central_database: ok` when the central schema is
reachable. OpenAPI is at `/docs` outside production.

## Optional: seed development targets

The explicit `orapulse-seed-targets --confirm-local-development` command imports the ignored
`backend/.secrets/targets.json` in `development` only. It requires an existing active Admin and the
encryption key, writes only to the central registry, and skips existing names. It is not a
production provisioning path. See [Configuration](configuration.md#target-registration).

## Next steps

- [Configuration](configuration.md) — settings, targets, thresholds, retention.
- [Deployment](deployment.md) — TLS/proxy, process supervision, backup/rollback.
- [Troubleshooting](troubleshooting.md) — readiness, connection, collection, and auth failures.
