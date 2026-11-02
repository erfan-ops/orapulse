# OraPulse Implementation Plan

**Status:** Planning and Phases 1–4 implementation are complete for the locally verifiable/offline scope. Step 3 implements the standalone bounded collector, fixed read-only metric queries, capability/error outcomes, counter baselines, collection persistence, scheduler leases/backoff, and shutdown behavior. Step 4 adds indexed scalar-history reads, authenticated bounded paging/downsampling, and explicitly invoked bounded retention cleanup. Oracle 19c-compatible migrations `0002_metric_collection` and `0003_history_retention` are covered by offline DDL assertions. Live Oracle deployment acceptance—including current migration revision, grants, and target query behavior—remains unverified; no Oracle connection or migration was performed here.
**Baseline inspected:** 2026-11-01.

**Phase 2 local verification:** Backend Oracle-19c-compatible schema/auth/registry implementation passed offline tests; frontend sign-in, in-memory session hydration, Admin-only target registry UI, encrypted-credential metadata handling and bounded read-only connection-test flows passed local frontend tests/typecheck/build. The explicit local seed importer reads only the ignored `backend/.secrets/targets.json`, is development-only and writes registry entries to the central OraPulse store; it was not run in this session. The operator reports reviewing and applying the Phase 2 migration; this environment has not inspected or queried that schema. No supplied target was seeded or tested.

**Phase 3 local verification:** Added offline query contract/normalization/error/row-bound/counter tests, persistence/schedule/lease/backoff/failure-isolation/concurrency/shutdown tests, and migration assertions for the Step 3 schema tables, key indexes, version, and plain timestamp types. These tests use fake target adapters/SQLite and offline Alembic SQL; they do not connect to Oracle or apply `0002_metric_collection`. Live collector compatibility, grants, and the central schema's current revision remain unverified.

**Phase 2 completion gate:** Offline implementation and checks completed subject to the previously recorded frontend ESLint/tooling issue and Windows symlink-test skip. The operator reports central migration review/application, but that is not independently verified. Live central schema/current revision/connectivity/privileges and target connectivity must be verified by an authorized operator in the deployment environment before operational acceptance. No monitoring-target connectivity is claimed.

**Phase 3 completion gate:** Local/offline implementation, tests, DDL assertions, and docs are complete. Final backend Ruff lint/format, `ty`, dependency-lock checks, and full pytest results are recorded below. Deployment acceptance remains blocked on authorized verification of Oracle 19c view/column behavior and least-privilege grants. No target connection, grant, or migration application is part of this offline gate.

**Phase 4 completion gate:** Local/offline indexed history queries, authentication/role checks, stable composite-cursor pagination, null-preserving full-result extrema downsampling (rejecting overflow rather than returning page-local peaks), and bounded explicit cleanup are implemented and tested. Oracle DDL compiles offline for the migration chain, and the backend suite and quality checks pass as recorded below. Migrations `0002_metric_collection` and `0003_history_retention`, live schema privileges/revision, central connectivity, and target behavior remain unverified; no Oracle connection or migration application is part of this gate.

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
- `backend/tests/`: unit tests plus opt-in, read-only Oracle integration tests. Step 4 offline history/API/cleanup tests are in `backend/tests/test_metric_history.py`; migration/revision/index/timestamp SQL assertions are in `backend/tests/test_migrations.py`.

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

## Step 3 metric inventory and collection design

Step 3 implements a standalone, configurable collector with fixed query contracts and per-query capability outcomes. Default group intervals, catalog keys, source views, units, row limits, and counter semantics are documented in [Metrics and Collection](metrics.md). Each group refreshes identity and then executes only its fixed read-only query parts; a single optional privilege/view failure does not discard successful sibling observations. The worker persists runs, group schedules, capability state, latest identity, scalar samples, and bounded session, tablespace, and SQL-ID summaries in the central schema. It applies UTC-naive timestamps, valid-delta baselines, lease ownership, jitter, capped backoff, bounded concurrency, and per-target isolation. Step 4 separately implements bounded persisted history reads and explicit retention cleanup; dashboard integration remains future work.

Sources presently implemented include `V$DATABASE`, `V$INSTANCE`, `V$VERSION`, `V$SESSION`, `V$SYSSTAT`, `V$OSSTAT`, `V$SYSTEM_WAIT_CLASS`, `V$SGA`, `V$PGASTAT`, `DBA_TABLESPACE_USAGE_METRICS`, `DBA_TABLESPACES`, `V$TEMP_SPACE_HEADER`, and `V$SQLSTATS`. SQL contracts live in `backend/src/orapulse/oracle/metrics.py`; row and result normalization is in the adjacent collector; no SQL text/bind values or AWR/ASH/`DBA_HIST_*` data are read. Single-instance only; RAC is not implemented.

All target credentials remain encrypted at rest using the externally configured application key. Target engines are manager-controlled, bounded, and disposed safely. Never return password material or log raw connection URLs/Oracle diagnostics. Actual target view availability, grants, column compatibility, licensing, and performance remain deployment-specific and were not tested against live Oracle in this environment.

## Persistence model and query/index strategy

Initial entities: `User`, `Session` or equivalent revocable server-side auth record, `MonitoredDatabase` (encrypted password, auth mode, safe display metadata, config, enabled state), `CollectorLease`, `CollectionRun`, `DatabaseIdentitySample`, `MetricSample`/typed family tables, `SessionSnapshot`/bounded `TopSqlSample` as needed, `TablespaceSample`, and deduplicated `Alert`/`AlertEvent`. Finalize entity granularity against actual query patterns before migrations.

- All persisted timestamps are plain Oracle `TIMESTAMP`, SQLAlchemy `sa.TIMESTAMP(timezone=False)`, following UTC-naive storage: create timezone-aware UTC, convert explicitly to naive UTC at persistence, and reattach UTC on retrieval/API serialization. The history endpoint requires offset-aware input and normalizes it to UTC-naive for indexed filters before serializing response timestamps with `Z`.
- Use Alembic only; inspect generated migration source and Oracle DDL. Do not apply migrations as SYS. Central DB privilege gaps are reported precisely, not worked around by grants or identity switching.
- Index actual access paths, especially target + sample timestamp for history, status + next-attempt for collection scheduling, alert state/severity + occurrence for active lists, and normalized username/session lookup. Add uniqueness constraints for target/name or alert deduplication keys as appropriate.
- History reads use a catalog allowlist, offset-aware UTC-normalized boundaries, a maximum 30-day range, up to 24 keys, a 2,000-row page, and deterministic timestamp-plus-ID cursors. When interval downsampling is requested, the full raw result must fit the page; the API rejects overflow rather than returning page-local extrema. Revision `0003_history_retention` adds target/metric/time and cleanup access-path indexes.
- Retention is explicitly invoked by an Admin/CSRF-protected endpoint; it deletes at most one configured batch per sample table per call (default 90-day retention and 1,000 rows). It is not automatically scheduled; revisit defaults against observed storage volume and operational needs.
- Backup central config/history and the external encryption key together; test restore/key-rotation implications. Migrations require pre-change backup and forward/rollback review; do not promise lossy downgrade safety.

## API endpoint inventory and authorization

All non-health endpoints require authenticated sessions. Require CSRF protection for cookie-authenticated state changes and Admin-only actions that trigger outbound tests; use HttpOnly/SameSite cookies, Secure over HTTPS, expiry and logout/revocation. Admin can manage targets; Viewer is denied the target-management UI route and API. Never expose decrypted credentials.

- `GET /health/live`, `GET /health/ready`: liveness and dependency readiness without secret details.
- `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`: login, revocation, current role; bootstrap first Admin only from local environment.
- `GET/POST /api/v1/databases`, `GET/PATCH/DELETE /api/v1/databases/{id}`: safe metadata, Admin mutations; responses include `has_credentials`, not passwords.
- `POST /api/v1/databases/{id}/test`: bounded read-only connection test, Admin-only and CSRF-protected, with safe result.
- `GET /api/v1/overview`: aggregate target health, last success, identity, selected current metrics and recent failures/alerts.
- `GET /api/v1/databases/{id}/metrics?keys=&from=&to=&interval=&limit=&before=&before_id=`: implemented authenticated bounded persisted time-series; `keys` may be repeated, and cursor fields must be supplied together.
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

`docs/README.md` is the operator/developer index linking setup, configuration, API, schema, metrics/history, Oracle grants, scheduling, security, deployment, backup/retention, troubleshooting and limitations. `docs/metrics.md` documents the implemented Step 3 source catalog and Step 4 history/retention contract; `docs/data-model.md` documents the persistence/migration boundary. `ai-docs/README.md` is the future-agent map/invariants index, pointing to relevant source, steps, tests, migrations, commands and security pitfalls before edits. Keep operator guidance distinct from maintainer instructions; fake/redact all examples. Update both as implementation decisions evolve.

## Latest offline verification (2026-11-01)

- Step 4 focused history and migration tests: `uv run --no-sync pytest tests/test_metric_history.py tests/test_migrations.py` — **8 passed** on the final history/downsampling and migration changes.
- Backend full suite: `uv run --no-sync pytest` — **69 passed, 1 skipped** in 26.31 seconds. The skip is the Windows symlink-creation safety test: creating a symbolic link raised `OSError`, so the symlink-specific assertions were skipped; the test reports the concrete reason.
- Backend lint/format/type: `uv run --no-sync ruff check .` — passed. `uv run --no-sync ruff format --check .` — passed after formatting (61 files already formatted). `uv run --no-sync ty check src tests` — passed. `uv lock --offline --check` — passed (40 packages resolved). `git diff --check` — passed; Git emitted only line-ending conversion notices for modified files.
- Offline Oracle DDL/revision assertions are included in the passing migration test; timestamps compile as plain `TIMESTAMP`, the revision chain reaches `0003_history_retention`, and the duplicate `ix_op_metric_samples_run` index is not created again. No migration was applied.
- Frontend verification from the Phase 2/4 baseline: Vitest 4 files / 11 tests, `npm run typecheck`, and `npm run build` passed. Step 5 added 11 Vitest files / 28 tests, then verified `npm --prefix frontend run test` (11 files / 28 tests passed), `npm --prefix frontend run typecheck`, and `npm --prefix frontend run build`. `npm --prefix frontend run lint` exits 0 with two `react-refresh/only-export-components` warnings (`TimeRangeSelector.tsx` and `ThemeProvider.tsx`); no lint errors remain. The Step 06 dashboard now uses bounded persisted metric history with accessible charts, selector, comparison and null-gap semantics; palette/order, role-transition, page-limit and dashboard tests are recorded in `STEP_06_PROGRESS.md`. No production bundle/storage secrets were identified in the code reviewed; browser storage is limited to guarded theme preference persistence.
- Live Oracle collector behavior, central schema revisions `0002_metric_collection`/`0003_history_retention`, privileges, connectivity, and target query behavior remain unverified. No Oracle connection was attempted and no migration was applied.

## Phased tasks and acceptance checks

Follow the master prompt's prescribed sequence; read each step file in full immediately before that phase. A phase is complete only after its checks run and the plan is updated.

0. **Discovery and plan (complete):** inspected prompt/repository/tooling; documented baseline, blockers, architecture and trade-offs; reviewed security, isolation, timestamps, licensing, boundedness, migration, and test risks; planning documents created before application code.
1. **Foundation/tooling (complete):** created root/operator/AI-maintainer documentation foundations, uv/FastAPI/SQLAlchemy/Alembic scaffolding, independently failing collector entrypoint, request-ID/logging/health infrastructure, React/TypeScript/Vite shell, typed real health client, accessible overview/theme, tests/config, and placeholder-only env templates. `.gitignore` excludes local secrets/build artifacts. Backend `uv sync --python 3.12` succeeded (CPython 3.12.7; 41 locked packages); `uv run ruff check .`, `uv run ruff format --check .`, and `uv run ty check src tests` succeeded; `uv run pytest` passed 7 tests with 1 Starlette/httpx deprecation warning. Live API smoke: launched `uv run --no-sync uvicorn orapulse.main:app --host 127.0.0.1 --port 18765 --no-access-log` in an isolated process after confirming there was no `backend/.env` and removing `ORAPULSE_DATABASE_URL`; HTTP `GET /health/live` returned 200 `{"status":"ok","checks":null}` and `GET /health/ready` returned 503 `{"status":"not_ready","checks":{"central_database":"not_configured"}}`. No Oracle connection was attempted. After the user expressly authorized `https://registry.npmjs.org/` and package lifecycle scripts, `npm install` generated `package-lock.json`; subsequent `npm ci`, `npm run lint`, `npm run typecheck`, `npm run test` (2 passed), and `npm run build` all passed. Live Vite smoke returned HTTP 200 for `/` and `/src/main.tsx`, with the OraPulse HTML shell and React entry module verified. `npm audit` reported 12 moderate dev-tool dependency advisories, principally ESLint/minimatch; `npm audit --omit=dev` found 0 production/runtime advisories. This is recorded as a tooling hardening item; investigate non-breaking upgrades before release. Root and scoped placeholder templates verified; supplied real credentials were never copied, logged or used.
2. **Oracle connections/security (offline implementation complete; deployment acceptance pending):** central schema settings/session, target registry, Fernet encryption, bounded read-only connection manager, safe bootstrap/Admin-Viewer auth and CSRF, health API, operator grants/security guidance, Admin target UI, read-only identity test and explicit development-only local seed importer. Offline tests cover bootstrap, auth/session hashing and revocation, CSRF, role denial, duplicate target names, encrypted target lifecycle/password replacement, safe DTOs/validation, seed redaction/idempotence, migration DDL assertions and frontend auth/target contracts. The operator previously reported applying the reviewed Phase 2 migration (`0001_security_registry`); `0002_metric_collection`, current revision, central connectivity, collection-view privileges, and target connectivity were not independently verified here.
3. **Metric collection (offline implementation complete; live Oracle validation pending):** separate `orapulse-collector` command; fixed SELECT-only identity/session/workload/CPU/wait/memory/storage/top-SQL queries; per-query capability results; bounded row limits; persisted run/schedule/capability/identity/scalar/session/tablespace/top-SQL data; reset-aware counter baselines/rates; host CPU derivation; database lease, jitter, capped backoff, bounded worker concurrency, target/group isolation, and clean lease release on shutdown. Accept: offline query/error/bound/math, persistence/scheduler/isolation/concurrency/shutdown tests, collection-migration DDL assertions, docs, and final backend checks pass. No target writes, SQL text/binds, AWR/ASH, or RAC claim. Live Oracle grants/query behavior and the deployed `0002_metric_collection` revision remain unverified.
4. **Storage/API/history (offline implementation complete; live schema acceptance pending):** revision `0003_history_retention` adds history and retention indexes; the repository filters registered target, catalog keys, UTC-normalized time windows, and a stable timestamp-plus-ID cursor; authenticated Admin/Viewer reads return bounded pages with null-preserving bucket extrema. Admin/CSRF-protected explicit cleanup removes one configured batch per sample table and then old empty runs. Accept: offline Oracle DDL/UTC assertions, pagination/auth/cleanup/downsampling tests, Ruff, `ty`, lock check, and full pytest pass. The collection/history migrations and live Oracle state remain unapplied/unverified here.
5. **Frontend foundation (implementation complete; lint warnings recorded):** enhanced the typed client with bounded metric-history request/response contracts and centralized expiry notifications; preserved protected deep links through the sign-in redirect; added explicit dark/light theme behavior, Admin-only global database/comparison scope, auth expiry refresh, page-visibility-aware health polling, responsive navigation state, truthful freshness/status patterns, reusable metric/database/severity/time-range/chart/table/confirmation components, and component/theme/auth/navigation/database/API contract tests. The current app exposes overview, sign-in, and Admin database-registry routes; sessions, SQL insights, storage, alerts, and database-detail screens are deliberately deferred to Steps 6–7 rather than represented by fake pages. Target-health and collector freshness are not exposed by the current fleet API; the overview now says so and links Admins to the registry. Verified on 2026-11-01, including a regression assertion that collector status is shown as unavailable (the API does not expose it): `npm --prefix frontend run test` — 11 files / 28 tests passed; `npm --prefix frontend run typecheck` — passed; `npm --prefix frontend run lint` — passed with two `react-refresh/only-export-components` warnings in `TimeRangeSelector.tsx` and `ThemeProvider.tsx`; `npm --prefix frontend run build` — passed; `git diff --check` — passed with an LF-to-CRLF conversion notice for `frontend/src/app/App.tsx`. No dependencies or lockfiles changed. Credentials/tokens are not persisted in browser storage; guarded localStorage use is limited to the theme preference. No live Oracle access or migration was performed. Dashboard/history visualization integration remains Step 6.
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
- **SQL/diagnostic sensitivity:** Step 3 collects SQL IDs and bounded session metadata but no SQL text or bind values. Treat even SQL IDs, usernames, host/program values, and central samples as operationally sensitive; restrict access and backups. Any future SQL-text feature requires separate threat review, explicit opt-in/limits, redaction, authorization, and safe rendering.
- **Secret/key loss or rotation:** external encryption key, startup validation, protected backup/rotation procedure; never silently regenerate keys.
- **Oracle licensing:** default only to real-time dynamic performance views, explicitly exclude AWR/ASH and Diagnostic/Tuning Pack dependencies.
- **Unbounded target load/history/alert growth:** bounded concurrency, query/network deadlines, jitter/backoff, query pagination/time windows, indexes, explicit retention and deduplication.
- **Auth/CSRF deployment misconfiguration:** bootstrap from secrets only; secure cookie and TLS defaults; test roles, expiry/revocation and CSRF; no hardcoded development admin.
- **Timestamp dialect ambiguity:** use explicit naive SQLAlchemy type and inspect Oracle-generated DDL before rollout.
- **Existing uncommitted changes:** preserve unrelated work and report current verification accurately; do not commit unless asked.

## Review gate result

The local/offline implementation for Phases 1–4 uses read-only, bounded target access and fixed collector SQL; exposes no arbitrary SQL or target DDL/DML path; limits SYSDBA to explicitly opted-in development targets; and keeps stored target passwords encrypted and absent from responses. Step 3 persists collection state and samples centrally, records per-query capability state, derives rates only from valid counter snapshots, and excludes SQL text/binds and AWR/ASH. Step 4 provides authenticated bounded metric-history reads, stable pagination, null-preserving peak downsampling, and explicit batched retention cleanup. Migrations use UTC-naive plain timestamps and Oracle 19c-compatible constrained integer booleans. Offline tests do not verify actual Oracle query compatibility, grants, migration revision, or connectivity; the operator-reported Phase 2 migration application was not independently checked here. The local seed importer was not run and prompt values were not imported. Dashboards, alerts, and live operational validation remain future work.
