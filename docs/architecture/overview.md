# Architecture Overview

## System context

OraPulse monitors multiple independent Oracle databases from one console. It owns no objects on the
monitored targets. All OraPulse state — users, sessions, target registry, encrypted credentials,
collection history, diagnostics, and alert state — lives in a central Oracle application schema
accessed through the dedicated `orapulse` identity.

```mermaid
flowchart LR
    B[Browser: React/Vite dashboard]
    API[FastAPI API process]
    DB[(Central Oracle schema<br/>orapulse)]
    C[Standalone collector process]
    T1[(Monitored Oracle target A)]
    T2[(Monitored Oracle target B)]
    Tn[(Monitored Oracle target N)]

    B -->|HTTPS JSON + session cookies| API
    API -->|SQLAlchemy reads/writes| DB
    C -->|lease, schedules, samples, alerts| DB
    C -->|bounded read-only sessions| T1
    C -->|bounded read-only sessions| T2
    C -->|bounded read-only sessions| Tn
```

The API never starts a collector. Dashboard, history, overview, and diagnostics requests read only
persisted central state; the single API path that contacts a monitored target is the explicit Admin
connection-test action, which executes a fixed read-only identity query through the bounded target
manager. The collector never serves HTTP. This separation keeps dashboard latency independent of slow
or unreachable targets, prevents web-worker count from multiplying collection, and lets persisted
history stay available when targets or the collector are offline.

## Process boundaries

| Process | Entrypoint | Responsibilities |
|---|---|---|
| API | `uv run orapulse-api` (`orapulse.cli:run_api` → uvicorn) | Authentication, sessions/CSRF, target registry/reviewed read-only connection test, dashboard/history reads, fleet overview, alert reads/ack/rules, persisted diagnostics, health. |
| Collector | `uv run orapulse-collector` (`orapulse.cli:run_collector`) | Lease acquisition, target discovery, bounded read-only collection, persistence, fixed alert evaluation, capped backoff, graceful shutdown. |
| Frontend | Vite dev server or static `frontend/dist/` | Authenticated dashboard; talks only to the API. |

Both Python processes read the same validated settings (`orapulse.core.config.Settings`). Production
startup fails closed if the central database URL, target encryption key, or secure-cookie setting is
missing. See [Deployment](../operations/deployment.md).

## Collection data flow

```mermaid
sequenceDiagram
    participant C as Collector scheduler
    participant L as Central lease
    participant M as TargetConnectionManager
    participant T as Oracle target
    participant S as Central schema
    participant A as Alert evaluator

    C->>L: acquire/renew lease
    C->>S: discover enabled targets + due groups
    C->>M: collect_read_only(target, group)
    M->>M: bounded pool/global slots, timeouts
    M->>T: connect (explicit auth mode)
    M->>T: SET TRANSACTION READ ONLY
    M->>T: fixed SELECT group parts
    T-->>M: bounded rows
    M-->>C: normalized observations + capability states
    C->>S: run, schedule, scalars, samples, capabilities, identity
    C->>A: evaluate fixed rules over persisted state
    A->>S: deduplicated alert state + transition events
```

Per-query failures are isolated: a missing view or privilege becomes a capability/error state
without discarding successful sibling observations. Cumulative counters are stored raw and derived
as per-second rates only from valid deltas; restarts, resets, or identity changes invalidate rates
rather than fabricating zero. See [Monitoring metrics](../oracle/monitoring-metrics.md).

## Read data flow

```mermaid
flowchart LR
    UI[React route] -->|typed fetch, cookies, CSRF on writes| API[FastAPI route]
    API --> DEP[Dependencies: settings, DB session, auth/role]
    DEP --> SVC[Service layer]
    SVC --> REPO[Repository layer]
    REPO --> DB[(Central schema)]
    API -->|JSON DTOs| UI
```

All dashboard data originates in the central store. Route handlers are thin and synchronous; blocking
SQLAlchemy work runs in FastAPI's thread pool. Services own authorization-relevant decisions,
pagination/downsampling, and DTO construction; repositories own bounded SQLAlchemy queries. See
[Backend architecture](backend.md).

## Deployment topology

The simplest verified topology is:

- one API process behind a TLS reverse proxy,
- exactly one active collector process (standby collectors wait on the database lease),
- the central Oracle schema reached by both processes,
- static `frontend/dist/` served by the same proxy/site as the API,
- monitored targets reached read-only from the collector host.

No broker, cache, message queue, container orchestrator, or separate time-series database is
required. The central Oracle schema is the initial metrics store. See
[Deployment](../operations/deployment.md).

## Trust and failure boundaries

- Browser → API: session cookie (`HttpOnly`, `SameSite=Strict`), CSRF + Origin checks on writes,
  CORS allowlist, request-body limits, security headers.
- API → central schema: dedicated `orapulse` identity, finite connect/call timeouts, bounded pool.
- Collector → targets: encrypted credentials decrypted in memory, explicit SYSDBA only in
  development, read-only transactions, fixed SQL, per-target pools and row limits.
- Targets are untrusted inputs: every returned string is bounded/normalized; raw driver diagnostics
  are classified into safe categories and never returned to clients.

## Related pages

- [Backend architecture](backend.md)
- [Frontend architecture](frontend.md)
- [Data model](data-model.md)
- [Architecture decisions](../architecture-decisions.md)
- [Security](../security.md)
