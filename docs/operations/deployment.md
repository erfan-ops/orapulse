# Deployment and Operations

This guide covers a first-release deployment of the implemented OraPulse API, collector, and static
frontend. It deliberately avoids unverified container orchestration: deploy the three artifacts with
a process supervisor and an HTTPS reverse proxy you have tested.

## Topology

| Component | Process | Responsibility |
|---|---|---|
| API | `orapulse-api` (uvicorn/FastAPI) | Authentication, configuration, dashboard/history reads, alert acknowledgement/rules, health. Never starts a collector. Reads use persisted state; the only target contact is the explicit Admin read-only connection test. |
| Collector | `orapulse-collector` | Lease-held scheduling, read-only target collection, persistence, and fixed alert evaluation. |
| Frontend | Static `frontend/dist/` | Browser application; calls the API origin configured at build time. |
| Central store | Oracle schema owned by the `orapulse` identity | All OraPulse-owned tables and Alembic history. |

Exactly one collector should be active. Additional collector processes are safe to run as standbys:
a database lease prevents duplicate active collection, and a standby waits until the lease expires.

Do not place the collector behind a web server and do not start it from API workers.

## Configuration checklist

Start from `backend/.env.example` or the root `.env.example`. Required in every deployment:

- `ORAPULSE_ENVIRONMENT=production`
- `ORAPULSE_DATABASE_URL` — central `orapulse` schema URL; never SYS
- `ORAPULSE_TARGET_ENCRYPTION_KEY` — Fernet key held outside the database
- `ORAPULSE_SESSION_COOKIE_SECURE=true`
- `ORAPULSE_CORS_ORIGINS` — exact HTTPS browser origin(s), no paths
- A reverse proxy route for the frontend origin and the API origin

Production settings validation fails closed when the database URL, encryption key, or secure cookies
are missing. Bootstrap administrator values are only needed while the user table is empty; remove
them afterwards.

Useful operational bounds:

| Variable | Default | Purpose |
|---|---:|---|
| `ORAPULSE_DATABASE_CONNECT_TIMEOUT_SECONDS` | 15 | TCP connect bound for the central schema |
| `ORAPULSE_DATABASE_CALL_TIMEOUT_MS` | 30000 | Driver call bound for central queries |
| `ORAPULSE_MAX_REQUEST_BODY_BYTES` | 65536 | Maximum accepted JSON request body |
| `ORAPULSE_LOGIN_MAX_FAILURES` / `ORAPULSE_LOGIN_FAILURE_WINDOW_SECONDS` | 10 / 900 | Process-local failed-login throttle per client/username |
| `ORAPULSE_COLLECTOR_CONCURRENCY` | 12 | Bounded collector worker pool; central pool sizing follows it |
| `ORAPULSE_COLLECTOR_LEASE_SECONDS` | 60 | Lease renewal/expiry bound |
| `ORAPULSE_METRICS_RETENTION_DAYS` / `ORAPULSE_METRICS_RETENTION_BATCH_SIZE` | 90 / 1000 | Explicit metric retention |
| `ORAPULSE_ALERTS_RETENTION_DAYS` | 180 | Explicit alert retention |

The full list is in the environment template. The backend test suite asserts that every settings
field is documented in `.env.example`, so keep the template current when adding settings.

## Reverse proxy and TLS

Terminate TLS at a tested reverse proxy (IIS, nginx, Apache, or a managed ingress). Requirements:

- Serve the frontend and API over HTTPS; never disable certificate verification.
- Preserve the browser `Origin` header. Mutations require an Origin that exactly matches
  `ORAPULSE_CORS_ORIGINS`, in addition to a session-bound CSRF token.
- Serve the frontend and API from the same registrable domain. Session cookies are
  `SameSite=Strict`; cross-site embedding or a frontend on a different site will not send them.
- Forward `X-Forwarded-For`/`X-Forwarded-Proto` only from trusted proxies. Uvicorn's default
  `--proxy-headers` behavior should be scoped with `--forwarded-allow-ips` to your proxy address.
- Add fleet-wide rate limiting and request-size limits at the proxy. The application's login
  throttle is process-local and intentionally modest.
- Serve `/api/v1/*` and `/health/*` from the API origin; serve everything else from `dist/`.
- Cache static hashed assets, but do not cache API responses (`Cache-Control: no-store` is already
  set by the API).

Set `ORAPULSE_SESSION_COOKIE_SECURE=true`; HSTS is emitted when that setting is enabled.

## Start and stop

Example commands (`backend/` working directory):

```powershell
uv run orapulse-api
uv run orapulse-collector
```

POSIX equivalents:

```sh
uv run orapulse-api
uv run orapulse-collector
```

On an offline host, invoke the existing virtual environment directly (for example
`backend/.venv/bin/orapulse-api` and `backend/.venv/bin/orapulse-collector`) or use
`scripts/server/orapulse.sh`; `uv run` may attempt to resolve packages.

Both processes read the same environment file. A supervisor should restart the API on failure and
restart the collector with a small delay; the collector's lease and capped backoff prevent duplicate
or unbounded retry storms.

Graceful shutdown:

- API: `SIGINT`/`SIGTERM` (uvicorn closes the listener and runs application shutdown).
- Collector: `SIGINT`, `SIGTERM`, or Windows `CTRL_BREAK`. It stops scheduling, drains active
  collections, releases its lease, and disposes target engines. Thread-pool shutdown is bounded by
  driver call timeouts.

Health checks:

- Liveness: `GET /health/live`
- Readiness: `GET /health/ready` (central schema only; it does not test targets or the collector)

Alert evaluation stops when the collector stops. Monitor the collector process separately; the API
does not report collector-process liveness.

## Migrations, backups, and rollback

Run these from `backend/` with the deployment environment configured:

1. Back up the central schema and the external encryption key together.
2. Review `uv run alembic history` and generate offline DDL with `uv run alembic upgrade head --sql`.
3. Confirm the migration identity is `orapulse`, not SYS, and that it has schema-owner DDL privileges.
4. Inspect generated timestamp columns for plain `TIMESTAMP` (no time zone).
5. Apply with `uv run alembic upgrade head`.
6. Verify with `uv run alembic current` and `uv run alembic check`.

On an offline host, avoid `uv run` and use the existing environment directly, for example
`backend/.venv/bin/alembic history`, or the provided `scripts/server/migrate.sh` wrapper.

Never run migrations as SYS. If a privilege is missing, record the exact requirement and stop; do not
grant privileges automatically or switch identities. Downgrades are not guaranteed to preserve data;
take a backup before any downgrade and test it outside production.

The encryption key is not stored in the database. Losing it makes stored target passwords
unrecoverable. Rotating it requires a controlled decrypt/re-encrypt operation with both keys
available; changing the environment variable alone is not sufficient.

## Retention

Retention is explicit, Admin-only, and CSRF-protected:

- `DELETE /api/v1/databases/metrics/expired` deletes at most one configured batch per sample table
  and then old empty collection runs.
- `DELETE /api/v1/alerts/expired` deletes at most one configured batch of alert events and resolved
  alerts.

Schedule these calls from a trusted admin client or runbook, monitor table growth, and tune the
retention settings against observed volume. There is no automatic retention scheduler in this
release.

## Frontend build and serve

```powershell
Set-Location frontend
npm ci
$env:VITE_API_BASE_URL = "https://orapulse.example.com"
npm run build
```

Upload only `dist/` to the web server; the React/TypeScript sources and `node_modules` stay on the
build workstation. The server does not need npm or internet access. `VITE_API_BASE_URL` is compiled
into the bundle; rebuild when the public API origin changes. Never put credentials, tokens, or keys
in `VITE_*` variables.

## Security operations checklist

- [ ] HTTPS only; certificate verification enabled
- [ ] Secure, HttpOnly, SameSite=Strict session cookies
- [ ] Exact CORS origin allowlist
- [ ] Reverse-proxy rate limiting and body-size limits
- [ ] Central `orapulse` schema least privilege; SYS used only for explicitly opted-in development
- [ ] Dedicated least-privilege monitoring accounts on targets; no grants issued by OraPulse
- [ ] `ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED=false` unless explicitly required and reviewed
- [ ] Encryption key backed up separately from the database and access-restricted
- [ ] Local `.env`, `.secrets/`, logs, and backups excluded from source control and broad access
- [ ] Retention runbook scheduled and monitored
- [ ] Collector process liveness monitored outside the API

## Oracle Linux 9 server helper scripts

This repository ships an optional deployment workflow for
`oracle@172.29.32.39:/home/ek-bi/orapulse/`: the API on port 8000, the built frontend served on
port 5173, and the collector as a separate process. It consists of:

- `deploy.ps1` (repository root) — builds the frontend on Windows, uploads the backend sources plus
  only the built `frontend/dist` over SSH/SCP, verifies the pre-provisioned `backend/.venv`, and
  restarts components. It does not run `uv`, `npm`, or package installs on the server.
- `deploy/.env.server.example` — server environment template (copy to Git-ignored
  `deploy/.env.server`); uploaded separately to `backend/.env` with mode 600.
- `scripts/server/` — `setup.sh`, `migrate.sh`, `orapulse.sh` (start/stop/status), foreground
  `run-*.sh` wrappers, a shared `lib.sh` Node-discovery helper, a dependency-free static server for
  `frontend/dist`, and optional `systemd --user` units.

The server is treated as offline: `backend/.venv` must already exist with dependencies installed for
its OS, Node.js is used only to serve the uploaded static bundle, and `setup.sh` performs verification
instead of installation or building. The scripts find Node from `PATH`, common install locations, or
the login/interactive shell. Use `deploy.ps1 -NodeBin <absolute-path>` or set `ORAPULSE_NODE_BIN`
when systemd or non-interactive SSH cannot find it.

See [`../../deploy/README.md`](../../deploy/README.md) for the full procedure. These helpers do not
relax the rules on this page: TLS/secure cookies, backups before migrations, least-privilege
identities, and explicit migration authorization still apply. A plain-HTTP deployment necessarily
runs the app with `ORAPULSE_ENVIRONMENT=development` because production mode requires Secure
cookies; put HTTPS in front before switching to `production`.

## Related pages

- [Setup](setup.md) — prerequisites, environment, migrations, startup.
- [Configuration](configuration.md) — settings, targets, thresholds, retention, key operations.
- [Troubleshooting](troubleshooting.md) — readiness, connection, collection, migration, auth issues.
- [Oracle privileges](../oracle/privileges.md) — least-privilege grants and SYSDBA policy.
- [Security](../security.md) — threat boundaries and hardening.
