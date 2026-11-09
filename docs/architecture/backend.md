# Backend Architecture

## Layout

```text
backend/src/orapulse/
├── main.py                 FastAPI app factory, middleware, exception handlers, lifespan
├── cli.py                  orapulse-api / orapulse-collector / orapulse-seed-targets entrypoints
├── api/                    Thin routers + shared dependencies/auth
├── core/                   Settings, UTC/time, logging, passwords, encryption, login throttle
├── db/                     Central engine/session factory, Oracle boolean type, metadata base
├── models/                 SQLAlchemy persistence entities
├── schemas/                Pydantic v2 request/response DTOs
├── repositories/           Bounded central-store queries and writes
├── services/               Business logic, authorization context, DTO assembly
├── oracle/                 Fixed queries, capability/error classification, delta math, connection manager, collector
└── worker/                 Standalone collector scheduler, persistence repository, alert evaluation
```

The API and collector share settings, models, and services but have distinct entrypoints. There is no
collector import or scheduler startup in the API request path.

## API startup lifecycle

`orapulse.main:create_app` builds the application; module import creates a default app for uvicorn.

1. `Settings` is validated (production requires central URL, encryption key, and secure cookies).
2. Lifespan creates the central SQLAlchemy engine and session factory, and the target connection
   manager.
3. With a central engine, it bootstraps the first Admin only when the user table is empty, and
   fails closed if bootstrap values are absent. It also fails closed when registered targets exist
   but `ORAPULSE_TARGET_ENCRYPTION_KEY` is absent.
4. On shutdown it closes the target manager and disposes the central engine.

Middleware order (outermost first): request ID → CORS → request-body limit/security headers. The
request ID is a validated UUID or a generated one; invalid client input is replaced. All API responses
carry `X-Request-ID`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`,
`Permissions-Policy`, `frame-ancestors` CSP, and `Cache-Control: no-store`; HSTS is added when
secure cookies are enabled.

Request validation errors are normalized so fields whose names look secret-bearing never echo
submitted values. Unhandled exceptions return a generic 500 with the request ID; details stay in
redacted server logs. OpenAPI docs are enabled outside `production`.

## Layering rules

| Layer | Owns | Must not |
|---|---|---|
| `api/` | Routes, dependencies, role/CSRF composition, status mapping | Business logic, raw SQL, target collection. The Admin connection-test route may only delegate to the bounded manager's fixed read-only identity query. |
| `schemas/` | Bounded request validation, safe response DTOs | ORM models or secrets |
| `services/` | Domain rules, paging/downsampling, DTO assembly, lifecycle transitions | Raw Oracle `V$` SQL |
| `repositories/` | SQLAlchemy queries/writes with explicit bounds | HTTP concerns |
| `models/` | Persistence types, indexes, constraints, cascades | API DTOs |
| `oracle/` | Fixed target SQL, normalization, delta/capability logic, pool manager | User-supplied SQL |
| `worker/` | Scheduling, lease, persistence orchestration, alert evaluation | HTTP serving |

Synchronous SQLAlchemy is used throughout. Ordinary `def` route handlers run in FastAPI's managed
thread pool; no blocking database work runs inside `async def`.

## Routers and authorization

| Router | Prefix | Access |
|---|---|---|
| `api/health.py` | `/health` | Public liveness/readiness; no secret diagnostics |
| `api/auth.py` | `/api/v1/auth` | Login public; `/me` and `/logout` authenticated |
| `api/targets.py` | `/api/v1/databases` | Admin; writes require CSRF + trusted Origin |
| `api/metrics.py` | `/api/v1/databases` | History reads for Admin/Viewer; cleanup Admin + CSRF |
| `api/overview.py` | `/api/v1/overview` | Admin |
| `api/alerts.py` | `/api/v1` | Alert reads any authenticated role; ack/rule writes Admin + CSRF; cleanup Admin + CSRF |
| `api/diagnostics.py` | `/api/v1/databases` | Admin; persisted snapshots only, never target I/O |

Authentication resolves an opaque session cookie to a hashed server-side session, checks expiry and
user activity, and returns the current user/role. CSRF requires a session-bound token in both the
`X-CSRF-Token` header and the double-submit cookie, plus an `Origin` that exactly matches the CORS
allowlist. Neither branch reveals whether a username exists.

## Services and repositories

- `services/targets.py` validates target input, enforces SYSDBA policy, encrypts passwords, checks
  display-name conflicts, and builds credential-free DTOs.
- `services/metrics.py` validates history pages, applies null-preserving bucket downsampling,
  rejects partial-range downsampling, and coordinates bounded retention cleanup.
- `services/overview.py` computes per-group freshness from each group's cadence and aggregates
  target states without letting a healthy group hide a failing one.
- `services/diagnostics.py` reads run-pinned session/tablespace/top-SQL snapshots, derives
  blocker/waiter pairs inside the bounded sample, and exposes capability state.
- `services/alerts.py` evaluates fixed rules and owns deduplication, cooldown, hysteresis,
  resolution/reopen, acknowledgement, and rule overrides.
- `repositories/metrics.py` owns the stable `(sampled_at, sample_id)` cursor, index-friendly
  filters, and ordered delete batches.
- `repositories/alerts.py` owns bounded fleet-state loading, alert pages (offset ≤ 100,000),
  summaries, and retention batches.

## Collector architecture

`worker/scheduler.py` runs one loop until `SIGINT`, `SIGTERM`, or Windows `SIGBREAK`:

1. Acquire or renew the singleton central lease (`worker/repository.py`). A standby waits without
   collecting.
2. Discover enabled targets in stable order (max 64) and compute due groups from persisted
   schedules.
3. Dispatch at most one active group per target into a bounded thread pool with jitter; a target
   cannot have overlapping work in one process.
4. Persist the run, schedule, identity/capability state, scalar samples, and bounded diagnostic rows
   in one transaction. Failures use capped exponential backoff; a failed group does not block
   siblings.
5. Evaluate fixed alerts on their own cadence from persisted state only.
6. On shutdown, stop scheduling, drain the pool, release the lease, and dispose engines.

Target connections go through `oracle/connections.py`: one bounded engine per target, global and
per-target semaphores, finite TCP connect and call timeouts, explicit SYSDBA mode only for
development, `SET TRANSACTION READ ONLY` before queries, and `NullPool` disposal. Fixed SQL and
normalization live in `oracle/metrics.py` and `oracle/collector.py`; safe categories live in
`oracle/errors.py`; counter validity lives in `oracle/deltas.py`.

## Configuration and bounds

All settings are validated at startup by `core/config.py`. Key defaults: central connect timeout 15 s,
call timeout 30 s, request body 64 KiB, login throttle 10 failures / 15 min per client+username,
collector concurrency 12 (1–16), one connection per target, row limits 100/50 (hard 200/100),
collection jitter 3 s, backoff base 15 s / max 900 s, and lease 60 s. See
[Configuration](../operations/configuration.md) for the full catalog.

## Testing map

- `tests/test_auth_targets_api.py` — auth, CSRF, roles, target registry, safe DTOs.
- `tests/test_worker_collection.py` — scheduler, lease, isolation, persistence, shutdown.
- `tests/test_oracle_collection.py` / `test_oracle_metrics.py` — fixed queries, normalization, bounds.
- `tests/test_metric_history.py` — paging, cursors, downsampling, retention.
- `tests/test_overview_api.py`, `test_diagnostics_api.py`, `test_alerts.py` — read models and lifecycle.
- `tests/test_hardening.py` — throttle, request limits, headers, rehash, session pruning, engine args.
- `tests/test_connection_security.py` — encryption, URL/SYSDBA, manager bounds, DTO secrecy.
- `tests/test_oracle_live.py` — opt-in read-only live connectivity; skips by default.
- API tests use SQLite + fake adapters; they never reach Oracle.

See [`../../ai-docs/testing-and-commands.md`](../../ai-docs/testing-and-commands.md) for exact commands.
