# OraPulse

OraPulse is a centralized Oracle database monitoring console. It registers multiple Oracle
targets, collects read-only performance data from them on a bounded schedule, persists samples in a
central Oracle application schema, and presents current and historical health, performance,
storage, session, SQL, and alert views in a React dashboard.

The application is implemented through Step 08 (quality, security, performance, and release
readiness), and Step 09 completed the layered documentation and handoff review. This is not a claim
of production readiness: review the security and limitation notes below, and complete the
deployment-specific checks listed in [the implementation plan](docs/implementation-plan.md) for your
environment.

- [Implementation plan and verified checks](docs/implementation-plan.md)
- [Architecture decisions](docs/architecture-decisions.md)
- [Documentation index](docs/README.md)
- [Architecture overview](docs/architecture/overview.md)
- [Oracle metrics and collection](docs/oracle/monitoring-metrics.md)
- [Oracle privileges and grants](docs/oracle/privileges.md)
- [Operations setup](docs/operations/setup.md) and [deployment](docs/operations/deployment.md)
- [API overview](docs/api/README.md)
- [Security](docs/security.md)
- [AI maintainer guide](ai-docs/README.md)

## Architecture

```text
Browser (React/Vite) --HTTP--> FastAPI API process --SQLAlchemy--> central Oracle schema
                                                            ^
                                                            |
                                     standalone collector process (lease-held)
                                                            |
                                           bounded read-only sessions
                                                            v
                                              monitored Oracle targets
```

- The API process serves authentication, configuration, dashboard/history, alert, and health
  endpoints. It never starts a collector. Dashboard, history, and diagnostics reads use persisted
  central-store data; the only API path that contacts a target is the explicit Admin connection-test
  action, which runs a fixed read-only identity query through the bounded target manager. Persisted
  history remains available when targets or the collector are offline.
- `orapulse-collector` is a separate process. It discovers enabled targets, runs fixed read-only
  metric groups through bounded per-target engines, persists samples to the central schema, and
  evaluates fixed alert rules. A database lease prevents duplicate active collectors.
- The central Oracle schema is the only OraPulse-owned persistence store. Monitored targets are
  read-only; OraPulse never issues target DDL/DML, grants, session kills, or arbitrary SQL.
- Persisted timestamps are plain Oracle `TIMESTAMP` (UTC-naive storage). Application booleans are
  constrained `INTEGER` columns for Oracle 19c compatibility.

## Prerequisites

- Python 3.12 managed by [uv](https://docs.astral.sh/uv/)
- Node.js 22.12+ and npm
- Network access to the central Oracle application schema and to monitored targets
- An Oracle application-schema account (use `orapulse`, never SYS) with migration/owner privileges
- A Fernet encryption key stored outside the database

## Local setup (Windows PowerShell)

From the repository root:

```powershell
Copy-Item backend/.env.example backend/.env
Copy-Item frontend/.env.example frontend/.env.local
```

Edit `backend/.env`:

- `ORAPULSE_DATABASE_URL`: central application-schema URL, never SYS. Percent-encode URL-special
  characters.
- `ORAPULSE_TARGET_ENCRYPTION_KEY`: generate once and back it up outside the database:
  `uv run --directory backend python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- `ORAPULSE_BOOTSTRAP_ADMIN_USERNAME` / `ORAPULSE_BOOTSTRAP_ADMIN_PASSWORD`: only while the user
  table is empty. Remove both after the first Admin exists.

`frontend/.env.local` only needs the public `VITE_API_BASE_URL`. Never put credentials in `VITE_*`
variables; they are compiled into the browser bundle.

Do not commit either local environment file. `backend/.secrets/targets.json` is an optional,
development-only seed source; see [Oracle connections and privileges](docs/oracle/privileges.md).

### Install and migrate

```powershell
Set-Location backend
uv sync --locked

# Review the generated Oracle DDL first. This command does not connect.
uv run alembic history
uv run alembic upgrade head --sql

# Back up the central schema, then apply pending migrations with the orapulse identity.
uv run alembic current
uv run alembic upgrade head
uv run alembic check
```

Migration safety: back up the central schema and the external encryption key before applying DDL.
Downgrades are reviewed case by case and are not guaranteed to be data-preserving. Do not run
migrations as SYS and do not grant privileges automatically to work around a deployment error.
See [deployment and operations](docs/operations/deployment.md).

### Run the processes separately

API (terminal 1):

```powershell
Set-Location backend
uv run orapulse-api
# Equivalent explicit form:
# uv run uvicorn orapulse.main:app --host 127.0.0.1 --port 8000
```

Collector (terminal 2):

```powershell
Set-Location backend
uv run orapulse-collector
```

The collector requires `ORAPULSE_DATABASE_URL` and `ORAPULSE_TARGET_ENCRYPTION_KEY`. It exits with a
clear message if either is absent. The API's readiness check does not apply migrations.

Frontend (terminal 3):

```powershell
Set-Location frontend
npm ci
npm run dev
```

Production-style local preview after a build:

```powershell
Set-Location frontend
npm run build
npm run preview
```

Serve the generated `frontend/dist/` directory from your HTTPS reverse proxy in a real deployment.
Configure `ORAPULSE_CORS_ORIGINS` with the exact browser origin and set
`ORAPULSE_SESSION_COOKIE_SECURE=true` behind HTTPS.

## Server deployment (Oracle Linux)

For the internal `oracle@172.29.32.39:/home/ek-bi/orapulse/` host (API on 8000, static frontend on
5173, separate collector), use the provided PowerShell deployment script and Linux run scripts:

```powershell
Copy-Item deploy/.env.server.example deploy/.env.server
# edit deploy/.env.server (central URL, Fernet key, exact CORS origin)
.\deploy.ps1 -Start none
ssh oracle@172.29.32.39 "bash /home/ek-bi/orapulse/scripts/server/migrate.sh --apply"
ssh oracle@172.29.32.39 "bash /home/ek-bi/orapulse/scripts/server/orapulse.sh restart all"
```

See [deploy/README.md](deploy/README.md) for prerequisites, later deploys, systemd, firewall, and
troubleshooting. The scripts do not bypass the backup, least-privilege, or migration rules in
[deployment and operations](docs/operations/deployment.md).

The deployment host is treated as offline: `deploy.ps1` builds the frontend on the workstation and
uploads only `frontend/dist` (HTML/CSS/JavaScript), and reuses the existing server `backend/.venv`
instead of running `uv` or `npm` there.

## Health and operations

- `GET /health/live`: process liveness, no external I/O.
- `GET /health/ready`: central-schema read-only check; returns `not_configured` or `unavailable`
  without driver diagnostics.
- OpenAPI UI is available at `/docs` outside `production`.
- Target passwords are encrypted at rest with the externally configured key. API responses expose
  only `has_credentials` and safe connection metadata.
- Retention cleanup is explicit and bounded: `DELETE /api/v1/databases/metrics/expired` and
  `DELETE /api/v1/alerts/expired`, both Admin-only and CSRF-protected. No retention scheduler is
  started automatically.
- Structured JSON logs include request IDs and safe error categories. Target passwords, connection
  URLs, bind values, encryption keys, session tokens, and SQL text are never logged.

## Verification commands

Backend (from `backend/`):

```powershell
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run ty check src tests
uv run pytest
uv run alembic history
uv run alembic upgrade head --sql
```

Frontend (from `frontend/`):

```powershell
npm ci
npm run typecheck
npm run lint
npm run test
npm run build
npm audit --omit=dev
```

Optional live Oracle connectivity test (read-only, skips unless configured):

```powershell
$env:ORAPULSE_LIVE_ORACLE_DSN = "host:port/service"
$env:ORAPULSE_LIVE_ORACLE_USER = "monitoring_user"
$env:ORAPULSE_LIVE_ORACLE_PASSWORD = "local secret"
uv run pytest tests/test_oracle_live.py -q
```

## Verified state (2026-11-09)

The following checks were actually executed in the project workspace on this date:

- Backend: `uv sync --locked`; Ruff lint/format; `ty`; full pytest **113 passed, 2 skipped**
  (the Windows symlink-safety test and the opt-in live-Oracle test, each with its skip reason).
- Frontend: `npm ci` (0 vulnerabilities), `npm run typecheck`, `npm run lint` (0 errors, 3 existing
  Fast Refresh warnings), Vitest **18 files / 81 tests**, production build. Route-level code
  splitting reduced the initial JavaScript bundle to **316 kB minified / 98 kB gzip**; the lazy
  database-dashboard chunk (ECharts) is **1.20 MB minified / 394 kB gzip**.
- Live central schema: `alembic current` reported `0005_top_sql_details (head)`; `alembic check`
  reported no metadata drift. All 21 timestamp columns in the live application schema are
  `TIMESTAMP(6)` with no time-zone variant. No migration was applied during this verification.
- Live read-only target checks succeeded for the supplied `dwn`, `developn`, and `payment` targets.
  A 75-second separate collector run collected 63 target/group results across 12 enabled targets
  with no failures. An isolated probe target that rejected connections produced 6 failed runs while
  `dwn`/`developn`/`payment` produced 5–6 successful runs each; the probe was removed and its rows
  cascaded. Persisted `sessions.active` and `host.cpu_percent` history (176 and 132 points)
  remained readable through the authenticated API with the collector stopped.
- Live authenticated API smoke: readiness ready, Admin login, overview, history, session snapshot,
  alert summary, CSRF rejection (403), and logout (204) all behaved as expected.
- Secret scans found no local credential values in 199 scanned sources/artifacts, including the
  production bundle; `npm audit` and `pip-audit` reported no known vulnerabilities.
- No grants were issued by any verification run. Exact least-privilege target grants remain
  deployment-specific; see [Oracle privileges and grants](docs/oracle/privileges.md).

Oracle connectivity and grant coverage remain environment-specific. See the implementation plan for
the complete pass/skip matrix and known limitations.

## Security summary

- Argon2id password hashing, revocable server-side sessions, HttpOnly `SameSite=Strict` cookies,
  CSRF + Origin checks on mutations, Admin/Viewer authorization, and a bounded per-client/username
  failed-login throttle.
- Fernet encryption for target passwords with startup key validation when credentials exist.
  Keep the key outside the database, back it up with the central schema, and never regenerate it while
  ciphertext exists. Rotating requires a controlled decrypt/re-encrypt with both keys; replacing the
  environment variable alone is not rotation. Losing the key makes stored target passwords
  unrecoverable.
- Read-only target access in explicit read-only transactions with connect/call timeouts, bounded
  pools, row limits, and per-target failure isolation.
- SYSDBA is permitted only in `development` with explicit opt-in and an exact `SYS` username; it is
  rejected in production and is not the recommended production monitoring identity.
- Request body limits, security headers, CORS allowlisting, bounded pagination/time windows, and no
  arbitrary SQL execution endpoint.
- TLS is required for remote production deployments. Do not disable certificate verification.

## Known limitations

- Single-instance targets only; RAC (`GV$`/`INST_ID`) is not implemented or claimed.
- No AWR, ASH, `DBA_HIST_*`, Diagnostics Pack, or Tuning Pack dependency. Top SQL is a sampled view
  of the current shared SQL area, not historical AWR analysis.
- SQL text is disabled by default and bounded when explicitly enabled; bind values are never
  collected.
- Alert evaluation runs only inside the collector. If the collector is stopped, alert state is
  frozen; after a pause, stale conditions can open in a burst as collection catches up.
- Retention requires explicit cleanup calls; there is no automatic retention scheduler.
- The failed-login throttle is process-local. Put fleet-wide rate limiting in the reverse proxy when
  running multiple API workers.
- The lazy ECharts dashboard chunk still exceeds Vite's 500 kB warning threshold; it is loaded only
  on database-dashboard navigation.
- Step 07's alerts/diagnostics UI has automated coverage but did not receive a new authenticated
  visual review in this pass.
- No secrets were found in tracked files or build output, but operators must still protect local
  environment files, shell history, logs, and backups.
