# OraPulse Implementation Plan

**Status:** Planning complete; Phase 1 foundation complete; Phase 2 implementation complete for the local/offline acceptance scope, with Oracle deployment acceptance pending. The Oracle 19c schema migration was reviewed and reportedly applied by the operator; this environment has not independently checked the applied revision, schema, privileges, or connectivity. Backend/frontend tests, formatting, type checks and build pass; frontend lint remains blocked by the installed tooling incompatibility. Metrics, collection/history, alerts, production monitoring dashboards and authorized Oracle validation remain future work.
**Baseline inspected:** 2026-11-01.

**Phase 2 local verification:** Backend Oracle-19c-compatible schema/auth/registry implementation passed offline tests; frontend sign-in, in-memory session hydration, Admin-only target registry UI, encrypted-credential metadata handling and bounded read-only connection-test flows passed local frontend tests/typecheck/build. The explicit local seed importer reads only the ignored `backend/.secrets/targets.json`, is development-only and writes registry entries to the central OraPulse store; it was not run in this session. The operator reports reviewing and applying the central migration; this environment has not inspected or queried that schema. No supplied target was seeded or tested. Exact current check results and remaining tooling issue are recorded below; Oracle deployment acceptance remains unverified.

**Phase 2 completion gate:** Offline implementation and checks are complete subject to the recorded ESLint tooling failure and Windows symlink-test skip. The operator reports central Oracle migration review/application, but that is not independently verified. Live central schema/current revision/connectivity/privileges and target connectivity must be verified by an authorized operator in the deployment environment before operational acceptance. No monitoring-target connectivity is claimed.

## Initial repository findings (before implementation)

- At the start of this work, the repository root contained the prompt package and phase instructions; the application, operator documentation, tests, manifests, ignore rules and runtime entrypoints were subsequently created as described below.
- Git review was initially unavailable from the working directory; the active tree now contains the Phase 1/2 implementation and uncommitted changes from this work. Preserve unrelated existing changes and do not commit unless requested. The implementation repository root is a Git worktree.
- Available tools: uv 0.12.17; Node.js v24.16.0; npm 12.2.0; SQL*Plus at a local Oracle XE 11.2 installation; uv-managed CPython interpreters including 3.12.7 and newer. `python`/`python3` are not on `PATH`; use `uv run` or an explicitly selected uv interpreter. No application Oracle-driver prerequisite has been verified.
- A read-only target port check was attempted and denied by environment policy. Central database network reachability, schema login/access, Oracle version, and migration privileges are therefore unknown. No database command or migration was run.
- There is no concrete existing-code compatibility constraint. Preserve the prompt package and do not place supplied credentials in tracked files.

## Assumptions and blockers

- Use the prompt's required stack and a single codebase with separately launched API and collector processes. Prefer Python 3.12 for initial compatibility pending dependency verification.
- Default to single-instance targets. Treat unsupported Oracle views/privileges as capability states; do not claim RAC support.
- Treat all supplied connection values as local-only secrets. `.env.example` contains placeholders. Target registration is available through the authenticated Admin UI/API; an additional explicit local-development importer reads only `backend/.secrets/targets.json`, which is ignored and was not populated or run in this session.
- **External acceptance boundary:** the operator reports applying the reviewed central migration, but live migration revision/login/connectivity and privilege acceptance are not independently verified here. Continue with offline implementation and checks; do not query or retest Oracle from this environment or claim target connectivity.
- No further user decision is required to begin implementation. The network probe denial is an environment authorization boundary, not a reason to probe via other means.

## Proposed architecture and process boundaries

```text
React/Vite browser ── typed HTTP API ── FastAPI process ── central Oracle schema
                                                ▲                    ▲
                                                │                    │
                                      history/config reads    SQLAlchemy ORM
                                                                     ▲
Oracle target services ── bounded target engines ── collector process┘
```

The central Oracle schema is the only OraPulse-owned persistence store. Monitored databases are independent, read-only targets. The API never starts collector scheduling. One collector process schedules bounded, independently isolated target work; database-backed locking/leases prevent duplicate collectors as deployment scales. API handlers use synchronous SQLAlchemy in FastAPI-managed worker threads, not blocking calls inside `async def`.

## Backend module map

- `backend/src/orapulse/core/`: validated settings, UTC-naive timestamp helpers, logging/redaction, encryption and authentication primitives.
- `backend/src/orapulse/db/`: central SQLAlchemy engine/session lifecycle and metadata.
- `backend/src/orapulse/models/`: persistence entities and explicit plain `TIMESTAMP(timezone=False)` columns.
- `backend/src/orapulse/schemas/`: Pydantic v2 request/response DTOs.
- `backend/src/orapulse/repositories/`: bounded/paginated central database queries.
- `backend/src/orapulse/services/`: target, dashboard, auth, metric-history, and alert business logic.
- `backend/src/orapulse/api/`: thin routers, dependencies, authorization, liveness/readiness, OpenAPI.
- `backend/src/orapulse/oracle/`: per-target connection manager, identity/capability handling, and documented read-only SQL collector modules.
- `backend/src/orapulse/worker/`: bounded scheduler, collection lifecycle, jitter/backoff, and shutdown.
- `backend/alembic/`: all schema changes and verified Oracle DDL.
- `backend/tests/`: unit tests plus opt-in, read-only Oracle integration tests.

Use uv for dependency resolution, lockfile, environment and all Python commands. Keep secrets out of URLs in logs; use python-oracledb explicit SYSDBA authentication only for development SYS targets. Recommend a dedicated least-privilege monitoring account for deployment; migrations always use the separate `orapulse` application-schema identity, never SYS.

## Frontend feature/page map

- `frontend/src/app/`: app shell, providers, routes, auth/session state.
- `frontend/src/api/`: typed `fetch` client and API DTOs.
- `frontend/src/components/`: accessible layout, status, stale/error/empty/loading states, tables, and reusable ECharts wrappers.
- `frontend/src/features/overview/`: global target cards, health counts, recent alerts/failures, target selector/comparison.
- `frontend/src/features/databases/`: target list/detail and configuration UI (Admin-only).
- `frontend/src/features/metrics/`: time-window selection, historical CPU/session/memory/workload/wait/storage charts.
- `frontend/src/features/diagnostics/`: sessions, blockers, sampled top SQL with safe truncation.
- `frontend/src/features/alerts/`: severity/state filters, acknowledgement, history.
- `frontend/src/pages/`: overview, database details, alerts, and sign-in pages.
- TanStack Query owns server state/polling; React Router owns navigation; ECharts renders charts. All production metric views use persisted API data, never fabricated values.

## Metric inventory and collection design

Collection starts at a conservative configurable cadence (assumption: 60 seconds for lightweight snapshots; less frequent or opt-in diagnostic queries) and stores one timestamped collection run/sample per target. Tune only with observed target load. Use bind variables, Oracle connection/query timeouts, version-aware projections, bounded per-target engine pools, independent transactions, and bounded worker concurrency. A target failure updates that target's run/capability/alert state without cancelling healthy targets. Apply capped exponential backoff and jitter.

| Feature / stored family | Read-only Oracle source (candidate) | Derivation / notes | Capability and privilege assumptions |
|---|---|---|---|
| Identity, version, role, open mode, startup | `V$DATABASE`, `V$INSTANCE`, `V$VERSION` | Capture DBID/name/instance/host/version/startup at success; respect single-instance scope. | SELECT on relevant dynamic performance views; version-specific columns guarded. |
| CPU | `V$SYSSTAT` CPU counters and/or supported `V$SYSMETRIC` interval metrics | Prefer real interval metrics; calculate counter deltas/rates only for stable instance identity and positive elapsed time; reset baseline on restart/decrease. CPU percent semantics documented per source. | View/metric support and privileges vary; missing is unavailable, never zero. |
| Sessions, status, limits | `V$SESSION`, `V$RESOURCE_LIMIT` | Aggregate active/inactive/other and bounded session diagnostics in a small number of queries; limit is nullable if unreliable. | Dynamic performance view grants; exclude sensitive fields. |
| SGA/PGA | `V$SGA`, `V$PGASTAT` | Bytes/MB; preserve metric semantics rather than add overlapping values. | Capability state per view/statistic. |
| Workload counters | `V$SYSSTAT` | Deltas per elapsed sample interval for logical/physical reads, redo bytes, transactions; restart/decrease resets. | Explicit statistic-name allowlist, no user-controlled SQL. |
| Wait classes/events | `V$SYSTEM_WAIT_CLASS`, `V$EVENT_NAME` / supported views | Interval deltas when counters are valid; top events aggregated and bounded. | Document counter semantics; no AWR/ASH or Diagnostics/Tuning Pack. |
| Tablespace capacity/use | `DBA_TABLESPACE_USAGE_METRICS` or compatible `DBA_DATA_FILES`, `DBA_FREE_SPACE`, `DBA_TABLESPACES` query | Normalize units; nullable capability state; persist capacity/used for growth history and threshold rules. | DBA view grants/version support may require a dedicated monitoring account and explicit review. |
| Temporary space | `V$TEMP_SPACE_HEADER` or supported temp usage view | Report unavailable when unsupported; do not substitute a fabricated value. | View/privilege/version dependent. |
| Blocking sessions | `V$SESSION` blocker identifiers/wait data | Read-only blocker/waiter relationships; duration threshold only if reliable timing is available. | No kill-session functionality. |
| Current shared-pool top SQL | `V$SQLSTATS` | Periodically sampled current shared SQL area; rank by elapsed/CPU/buffer gets/executions using validated counter deltas where meaningful. Truncate and sanitize SQL text; never collect bind values. | Optional/configurable SQL text exposure, safe default truncation, privilege and version aware; not historical AWR analysis. |
| Alerts and target collection status | Persisted OraPulse run/metric state | Deduplicated active/resolved conditions with cooldown and first/last occurrence. | Stored centrally; collector has no target write path. |

All target credentials are encrypted at rest using a validated application encryption key external to the database. Use independent target engines and dispose/recreate safely on target changes/deletion. Never return password material, store secrets in browser storage, or log raw connection URLs/Oracle diagnostics.

## Persistence model and query/index strategy

Initial entities: `User`, `Session` or equivalent revocable server-side auth record, `MonitoredDatabase` (encrypted password, auth mode, safe display metadata, config, enabled state), `CollectorLease`, `CollectionRun`, `DatabaseIdentitySample`, `MetricSample`/typed family tables, `SessionSnapshot`/bounded `TopSqlSample` as needed, `TablespaceSample`, and deduplicated `Alert`/`AlertEvent`. Finalize entity granularity against actual query patterns before migrations.

- All persisted timestamps are plain Oracle `TIMESTAMP`, SQLAlchemy `sa.TIMESTAMP(timezone=False)`, following UTC-naive storage: create timezone-aware UTC, convert explicitly to naive UTC at persistence, and reattach UTC on retrieval/API serialization.
- Use Alembic only; inspect generated migration source and Oracle DDL. Do not apply migrations as SYS. Central DB privilege gaps are reported precisely, not worked around by grants or identity switching.
- Index actual access paths, especially target + sample timestamp for history, status + next-attempt for collection scheduling, alert state/severity + occurrence for active lists, and normalized username/session lookup. Add uniqueness constraints for target/name or alert deduplication keys as appropriate.
- History and diagnostic APIs require validated time windows, bounded page size, deterministic ordering, retention-aware queries, and per-target/time indexes. Define retention policy and batched cleanup only after storage estimates and operator requirements are documented.
- Backup central config/history and the external encryption key together; test restore/key-rotation implications. Migrations require pre-change backup and forward/rollback review; do not promise lossy downgrade safety.

## API endpoint inventory and authorization

All non-health endpoints require authenticated sessions. Require CSRF protection for cookie-authenticated state changes and Admin-only actions that trigger outbound tests; use HttpOnly/SameSite cookies, Secure over HTTPS, expiry and logout/revocation. Admin can manage targets; Viewer is denied the target-management UI route and API. Never expose decrypted credentials.

- `GET /health/live`, `GET /health/ready`: liveness and dependency readiness without secret details.
- `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`: login, revocation, current role; bootstrap first Admin only from local environment.
- `GET/POST /api/v1/databases`, `GET/PATCH/DELETE /api/v1/databases/{id}`: safe metadata, Admin mutations; responses include `has_credentials`, not passwords.
- `POST /api/v1/databases/{id}/test`: bounded read-only connection test, Admin-only and CSRF-protected, with safe result.
- `GET /api/v1/overview`: aggregate target health, last success, identity, selected current metrics and recent failures/alerts.
- `GET /api/v1/databases/{id}/metrics?from=&to=&metrics=`: bounded persisted time-series.
- `GET /api/v1/compare?database_ids=&from=&to=&metrics=`: compatible persisted metrics only; reject excessive targets/window.
- `GET /api/v1/databases/{id}/tablespaces`, `GET /api/v1/databases/{id}/sessions`, `GET /api/v1/databases/{id}/blocking`, `GET /api/v1/databases/{id}/top-sql?sort=`: paginated/bounded reads with role checks and safe truncation.
- `GET /api/v1/alerts`, `POST /api/v1/alerts/{id}/acknowledge`: filtered history and authorized acknowledgement.
- No arbitrary-SQL, DDL, DML, target write, or kill-session endpoint.

Apply request size/rate limits, CORS allowlist, pagination/time-range limits and safe error mapping; preserve redacted diagnostic context in structured server logs.

## UI page/component/chart inventory

- Overview: total/healthy/degraded/unreachable counts; one card per target; last success/identity/version; real key metrics; recent collection failures and alerts.
- Database detail: identity/capability panel, timestamp range (15m, 1h, 6h, 24h, 7d, 30d constrained by retention), persisted history and diagnostic tabs.
- ECharts: CPU line/area; active sessions/nullable limit; session state stack; SGA/PGA separate or semantically additive series; selectable workload rates; wait ranks/trends; tablespace capacity/progress plus history; selectable top-SQL ranking paired with table; session distribution only when proportions help; alert event view paired with accessible list.
- Comparison: compatible units/metrics, aligned time boundaries, visible missing/stale data and cadence; never combine incompatible units.
- Every chart/list has loading, empty, stale and error states, accessible names/tooltips, units/time labels and responsive resizing. Dark-first technical interface, restrained violet accent, clear semantic colors, keyboard support and practical small-screen layout.

## Migration and timestamp handling

Establish backend project and Alembic base before adding data features. Use Oracle-tested SQLAlchemy types, explicit naive timestamps, named constraints/indexes, and reversible migrations where data semantics permit. Review generated migration DDL for `TIMESTAMP` without time zone. First validate connectivity/login and exact `orapulse` schema migration privileges only when network permission is explicitly available; use a read-only login/schema check first and get approval before applying schema changes to any shared database. Provide offline migration generation/tests if central DB cannot be reached. Back up before deployment and document schema/restore/key compatibility.

## Testing strategy

- Unit: pydantic settings validation; encryption/auth hashing; safe Oracle connect arguments incl. SYSDBA; secret redaction; UTC-naive conversion; counter delta/reset/restart and rate math; target isolation, bounded scheduling, backoff, pool lifecycle; capability errors; thresholds, alert dedup/cooldown/resolution; authorization/CSRF; pagination and response secrecy.
- Backend integration: API/repository tests with isolated test database adapter or controlled SQLAlchemy fixtures; migration metadata/Oracle dialect DDL assertions. Oracle integration tests are explicitly opt-in, read-only, use separately supplied local secrets and skip with a concrete reason when unavailable. No integration test auto-creates target objects or runs grants.
- Frontend: Vitest/RTL for routing, roles, data states, API contracts, accessible interactions, nullable/missing metrics and charts; mock data only isolated to clearly named test/story files.
- Acceptance: `uv sync --locked`, Ruff lint/format, type check if configured, `uv run pytest`; `npm ci`, TypeScript check, lint, Vitest and production build; launch API and collector separately; end-to-end validation against an authorized Oracle environment when available. Report every failed/skipped check honestly.

## Documentation plan

`docs/README.md` will be the operator/developer index linking setup, configuration, API, schema, metrics/sources, Oracle grants, scheduling, security, deployment, backup/retention, troubleshooting and limitations. `ai-docs/README.md` is the future-agent map/invariants index, pointing to relevant source, steps, tests, migrations, commands and security pitfalls before edits. Keep operator guidance distinct from maintainer instructions; fake/redact all examples. Update both as implementation decisions evolve.

## Latest offline verification (2026-11-01)

- Backend full suite: `uv run --no-sync pytest` — 38 passed, 1 skipped (Windows symlink creation unavailable for the seed-file safety test), 1 Starlette/httpx deprecation warning (`httpx` with `starlette.testclient` is deprecated; the environment recommends `httpx2`). No Oracle network operation was made. The latest seed-only run also passed 6 tests with that same Windows symlink skip after exercising permission checks compatibly on POSIX.
- Backend checks: `uv run --no-sync ruff check .`, `uv run --no-sync ruff format --check .`, `uv run --no-sync ty check src tests`, and `uv lock --offline --check` pass after formatting. `uv.lock` has not been rewritten as part of this verification.
- Frontend: Vitest 4 files / 11 tests passed; `npm run typecheck` and `npm run build` passed after the latest session-hydration test and API validation typing fix.
- Frontend lint: `npm run lint` remains blocked by installed ESLint 10.14.0, which crashes with `TypeError: scopeManager.addGlobals is not a function` while the installed `typescript-eslint` 8.14.0 depends on ESLint 9.39.5. Frontend project manifests and lockfiles were not changed; resolving this requires an authorized compatible toolchain adjustment.
- Seed CLI was not run. Central Oracle migration state/privileges/connectivity and monitored-target connectivity remain unverified in this environment; migration application is only the operator's report.

## Phased tasks and acceptance checks

Follow the master prompt's prescribed sequence; read each step file in full immediately before that phase. A phase is complete only after its checks run and the plan is updated.

0. **Discovery and plan (complete):** inspected prompt/repository/tooling; documented baseline, blockers, architecture and trade-offs; reviewed security, isolation, timestamps, licensing, boundedness, migration, and test risks; planning documents created before application code.
1. **Foundation/tooling (complete):** created root/operator/AI-maintainer documentation foundations, uv/FastAPI/SQLAlchemy/Alembic scaffolding, independently failing collector entrypoint, request-ID/logging/health infrastructure, React/TypeScript/Vite shell, typed real health client, accessible overview/theme, tests/config, and placeholder-only env templates. `.gitignore` excludes local secrets/build artifacts. Backend `uv sync --python 3.12` succeeded (CPython 3.12.7; 41 locked packages); `uv run ruff check .`, `uv run ruff format --check .`, and `uv run ty check src tests` succeeded; `uv run pytest` passed 7 tests with 1 Starlette/httpx deprecation warning. Live API smoke: launched `uv run --no-sync uvicorn orapulse.main:app --host 127.0.0.1 --port 18765 --no-access-log` in an isolated process after confirming there was no `backend/.env` and removing `ORAPULSE_DATABASE_URL`; HTTP `GET /health/live` returned 200 `{"status":"ok","checks":null}` and `GET /health/ready` returned 503 `{"status":"not_ready","checks":{"central_database":"not_configured"}}`. No Oracle connection was attempted. After the user expressly authorized `https://registry.npmjs.org/` and package lifecycle scripts, `npm install` generated `package-lock.json`; subsequent `npm ci`, `npm run lint`, `npm run typecheck`, `npm run test` (2 passed), and `npm run build` all passed. Live Vite smoke returned HTTP 200 for `/` and `/src/main.tsx`, with the OraPulse HTML shell and React entry module verified. `npm audit` reported 12 moderate dev-tool dependency advisories, principally ESLint/minimatch; `npm audit --omit=dev` found 0 production/runtime advisories. This is recorded as a tooling hardening item; investigate non-breaking upgrades before release. Root and scoped placeholder templates verified; supplied real credentials were never copied, logged or used.
2. **Oracle connections/security (offline implementation complete; deployment acceptance pending):** central schema settings/session, target registry, Fernet encryption, bounded read-only connection manager, safe bootstrap/Admin-Viewer auth and CSRF, health API, operator grants/security guidance, Admin target UI, read-only identity test and explicit development-only local seed importer. Offline tests cover bootstrap, auth/session hashing and revocation, CSRF, role denial, duplicate target names, encrypted target lifecycle/password replacement, safe DTOs/validation, seed redaction/idempotence, migration DDL assertions and frontend auth/target contracts. The operator reports applying the reviewed migration, but current revision, central connectivity, privileges and target connectivity are not independently verified here.
3. **Metric collection:** read-only identity/performance/storage/session/SQL collectors with capability-aware bounded schedules, baselines, isolation, run state, leases and shutdown. Accept: unit delta/reset, query contract, failure isolation and scheduling tests pass; no target writes or AWR/ASH.
4. **Storage/API/history:** Alembic persistence, indexed samples, run/history repositories/services and bounded/authenticated API. Accept: migration and UTC/DDL assertions pass; API pagination/auth tests pass.
5. **Frontend foundation:** typed client, router, auth shell, accessible design tokens/components, data-state patterns. Accept: install, TS/lint/tests/build pass; no credentials in bundle/storage.
6. **Dashboards/ECharts:** overview/detail/compare and real persisted API-backed charts with time controls and all states. Accept: component tests/build pass; missing data not displayed as zero; no production fabricated metrics.
7. **Alerts/diagnostics:** configurable rules, dedup/ack/history, sessions/blocking/top SQL safe sampling/views. Accept: alert lifecycle and role/CSRF tests pass; diagnostics bounded/redacted; no kill/SQL-execution paths.
8. **Quality/security/release:** hardening, operational limits, performance/security tests, full check suite and deployment review. Accept: all environment-supported checks pass or have recorded concrete blockers/skips; threat/migration review complete.
9. **Docs/handoff:** accurate docs and agent-maintainer guidance, verified exact commands/results, support/privilege/limitation/security summary. Accept: docs trace to implemented behavior; no credentials; report unverified Oracle connections honestly.

## Risks, compatibility and mitigations

- **Oracle access/network/privileges unknown:** environment denied a TCP reachability check; no credentials attempted. Keep live acceptance blocked, build offline, request authorized access explicitly, never claim success.
- **Oracle compatibility:** deployment target is confirmed by the operator as Oracle 19c; initial migration avoids native SQL BOOLEAN and uses Oracle-compatible integer boolean storage and 32-character UUID text. Driver connectivity and privileges remain unverified; avoid assuming Thick mode or client compatibility.
- **Dynamic performance view columns/grants differ:** small version-aware queries, explicit per-feature capability/error state, test SQL variants, least-privilege grant docs; never hide errors as zero.
- **Central `orapulse` schema may lack migration privileges:** inspect exact errors and document requirements; never fall back to SYS or auto-grant.
- **Counter resets, restarts and irregular cadence:** persist baselines with instance identity/time, discard invalid deltas, calculate elapsed-time rates only for positive valid intervals.
- **SQL text contains sensitive literals:** make collection configurable, default safe truncation, escape UI, never collect binds, apply authorization and redaction.
- **Secret/key loss or rotation:** external encryption key, startup validation, protected backup/rotation procedure; never silently regenerate keys.
- **Oracle licensing:** default only to real-time dynamic performance views, explicitly exclude AWR/ASH and Diagnostic/Tuning Pack dependencies.
- **Unbounded target load/history/alert growth:** bounded concurrency, query/network deadlines, jitter/backoff, query pagination/time windows, indexes, explicit retention and deduplication.
- **Auth/CSRF deployment misconfiguration:** bootstrap from secrets only; secure cookie and TLS defaults; test roles, expiry/revocation and CSRF; no hardcoded development admin.
- **Timestamp dialect ambiguity:** use explicit naive SQLAlchemy type and inspect Oracle-generated DDL before rollout.
- **Existing uncommitted changes:** preserve unrelated work and report current verification accurately; do not commit unless asked.

## Review gate result

The Phase 2 implementation keeps target access read-only and bounded, exposes no arbitrary SQL or target DDL/DML path, limits SYSDBA to explicitly opted-in development targets, keeps target passwords encrypted and absent from responses, and uses OAuth-free server-side sessions with CSRF-protected Admin writes. The schema uses UTC-naive plain timestamps and Oracle 19c-compatible constrained integer booleans. Offline backend and frontend checks validate the implemented baseline; frontend ESLint remains blocked by the installed ESLint/tooling incompatibility, and symlink creation was skipped on Windows. The operator reports that the migration was applied, but this environment did not verify Oracle revision/privileges or connect to any monitored target. The local seed importer was not run and prompt values were not imported. Metrics, collectors, history, alerts and operational Oracle validation remain future phases.
