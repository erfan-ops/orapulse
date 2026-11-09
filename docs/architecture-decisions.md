# Architecture Decisions

**Status:** Architecture decisions for the implemented foundation through Step 08. Live central-schema revision/DDL, read-only target connectivity, collection, failure isolation, and persisted history were verified on 2026-11-09; deployment-specific grants, restore behavior, and visual review of the alerts UI remain open. Revisit open questions only with authorized evidence; do not infer them from offline tests.

## ADR-001: Separate API and collector processes

**Decision:** Ship one codebase with independently launched FastAPI and scheduled collector processes. The API never starts a collector. Use a bounded worker pool, independent per-target failure handling, jitter/backoff, and a central-database lease/lock to prevent duplicate collector ownership.

**Reason:** Web-worker count must not multiply collection, and a slow/offline target must not block API responsiveness or healthy targets. This meets the required scale without introducing microservices or a broker.

**Consequences:** Both entrypoints share settings/services; collector lifecycle, lock expiry and graceful shutdown require explicit tests and commands.

## ADR-002: Central Oracle is the only application store

**Decision:** Store OraPulse configuration, encrypted target credentials, users/sessions, collection runs, metric history, and alert state in the supplied central Oracle schema through SQLAlchemy 2.x/Alembic. Treat monitored targets as read-only sources.

**Reason:** One durable source supports historical charts when targets are offline and honors the requested deployment constraints.

**Consequences:** Central Oracle networking/privileges are a bootstrap dependency. Never migrate as SYS, silently substitute another identity/store, or create application tables in targets. Verify schema privileges before a live migration.

## ADR-003: Explicit synchronous database access

**Decision:** Use synchronous SQLAlchemy/python-oracledb access and ordinary `def` FastAPI routes for blocking database operations. Keep Oracle dynamic-performance SQL in documented, parameter-bound collector/query modules.

**Reason:** The prompt requires a straightforward synchronous driver path and FastAPI-managed thread pool; async wrappers around blocking I/O would add misleading complexity.

**Consequences:** Configure connection/query timeouts and pool/concurrency bounds. Do not perform synchronous database work inside `async def` handlers.

## ADR-004: Read-only, capability-aware Oracle collectors

**Decision:** Step 3 collects from a fixed set of read-only real-time dynamic performance and data-dictionary query contracts. Each query reports an independent capability/error state; missing data is not turned into a successful zero. The implemented baseline targets single-instance sources. Do not require AWR/ASH or Diagnostic/Tuning Pack history, and do not offer target DDL/DML, kill-session, grants, or arbitrary SQL.

**Reason:** Oracle release, privilege, and licensing differ; explicit per-query degradation is safer and more truthful than fabricated values or all-or-nothing collection.

**Consequences:** Current source views, metrics, units, sampling defaults, bounds, and limitations are documented in [monitoring metrics](oracle/monitoring-metrics.md); least-privilege review belongs to the operator. Offline fake-adapter tests do not establish actual view/column/grant compatibility. RAC is not claimed until separately implemented and tested.

## ADR-005: UTC-naive persistence timestamps

**Decision:** Every persisted timestamp uses plain Oracle `TIMESTAMP`, represented by `sa.TIMESTAMP(timezone=False)`. Create aware UTC values, convert explicitly to naive UTC at persistence, and interpret stored values as UTC at API/display boundaries.

**Reason:** The timestamp requirement is strict and plain timestamps avoid implicit Oracle/local timezone conversion.

**Consequences:** Prohibit `datetime.utcnow()` and timezone-bearing DB column types; test helpers and inspect generated migration DDL, not just ORM declarations.

## ADR-006: Keep credentials external and encrypted at rest

**Decision:** Keep supplied development secrets only in a local ignored environment/secret source. Commit placeholder-only `.env.example`. Encrypt target passwords with an externally configured application key; validate it when stored ciphertext exists. Separate development SYSDBA target access from the `orapulse` central schema login. Never return decrypted credentials or expose credential-bearing URLs/logs.

**Reason:** Source, database, logs and frontend each have different compromise and backup boundaries. SYS is not a production monitoring-user recommendation and must never be the migration identity.

**Consequences:** Deployment and backups must preserve/rotate the encryption key safely. A lost key renders stored target passwords unusable; key recovery cannot be inferred from the database.

## ADR-007: Modern typed Python/React stack, one frontend data path

**Decision:** Use uv-managed Python with FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, python-oracledb, Ruff and pytest; React/TypeScript/Vite with TanStack Query, React Router, Apache ECharts, Vitest and React Testing Library. Use a small typed browser `fetch` client unless demonstrated requirements justify an alternative.

**Reason:** These are required, cohesive choices; they provide repeatable dependency management and real API-driven history without a second HTTP or metrics platform.

**Consequences:** Confirm Python, Oracle client/driver, and target server compatibility before selecting exact dependency versions. Do not pin arbitrary old versions; lock resolved dependencies.

## ADR-008: Persisted data only in production dashboards

**Decision:** UI cards, tables, comparisons and charts display real persisted API results and explicit loading/empty/stale/error/capability states. Any mock data is restricted to clearly identified isolated tests/stories.

**Reason:** Monitoring values affect operator decisions; fake “success” or zero-filled unsupported data is misleading.

**Consequences:** Backend collection → persistence → API must exist for a feature to be called implemented. Missing metrics remain missing/null with explanation, not a manufactured zero.

## ADR-009: Initial authentication and authorization baseline

**Decision:** Require authentication by default; bootstrap the first administrator only from local environment configuration; hash passwords with Argon2id or a currently recommended equivalent; provide Admin and Viewer roles; use revocable secure server-side sessions and CSRF protection for cookie-authenticated mutations.

**Reason:** The console exposes topology, diagnostic SQL and stored connection metadata; access control must precede production use.

**Consequences:** Bootstrap username/password are paired optional settings in all environments; startup inserts an Admin only when the user table is empty and fails closed in that case if values are absent. Remove them after initial setup. Test expiry, revocation, CSRF, authorization and secret-free DTOs. Require TLS for remote production deployments and strict CORS/request/page limits.

## ADR-010: Initial metrics/time-series storage in central Oracle

**Decision:** Step 3 persists bounded collection runs, schedules, latest identity/capabilities, and metric/session/tablespace/top-SQL samples in the central Oracle schema. Step 4 reads scalar history through bounded, authenticated target/metric/time queries with stable cursor pagination, preserves null gaps, and downsamples by fixed time buckets while retaining each non-null bucket's extrema. Retention uses an explicitly invoked, Admin/CSRF-protected cleanup route, one configured batch per sample table per call; no automatic scheduler is enabled. Do not add Redis, Kafka, Kubernetes, or a separate time-series store for the first release without measured scale evidence.

**Reason:** The central Oracle is the supplied application store and is sufficient for a first release until measured retention/write/query scale demonstrates a need to change.

**Consequences:** Retention defaults to 90 days and the operator must invoke bounded cleanup; monitor sample volume and include central history plus the external encryption key in backup planning before long-running production collection. History returns at most 2,000 scalar observations per page across up to 24 requested catalog keys and a maximum 30-day range. If interval downsampling is requested for a result exceeding one page, the API rejects it rather than returning partial-range extrema; raw pagination uses `interval=0`. Limit Step 3 sample counts and diagnostic row volume; collection data and offline SQL checks do not establish live Oracle compatibility or deployment acceptance.

## ADR-011: Release-hardening defaults at the process boundary

**Decision:** Enforce release-hardening at the API boundary: reject oversized or chunked request bodies before parsing; apply conservative security headers; throttle failed sign-ins per `(client, username)` with bounded in-process state; rehash outdated passwords and prune the user's expired sessions on successful login; configure finite central-store connect/call timeouts and pool bounds derived from collector concurrency; split heavy frontend routes so ECharts is not in the initial bundle; handle Windows `CTRL_BREAK` in the collector. Keep every setting in the environment template and assert that coverage in tests.

**Reason:** These are small, testable controls that close concrete review findings without adding a broker, cache, or deployment platform. In-process throttling is deliberately modest and honest about its limitation rather than pretending to be fleet-wide.

**Consequences:** Multiple API workers require reverse-proxy rate limiting. The collector's central pool size follows `ORAPULSE_COLLECTOR_CONCURRENCY`, so raising concurrency also raises central connections. The lazy ECharts chunk may still exceed Vite's warning threshold but no longer delays the overview page.

## Open compatibility questions

- Which dynamic performance view columns/statistics and grants will a dedicated least-privilege monitoring account have? A 2026-11-09 smoke run collected all attempted groups successfully across 12 enabled targets, but not every group was reached for every target in the short run and the exact grants remain operator-specific.
- What operational sample retention, target count, session/SQL volume, thresholds, and authentication deployment model are expected? These drive pool sizes, retention schedules, and reverse-proxy limits.
- What restore procedure and key-rotation runbook are available for the central schema and encryption key?
- Should the alerts/diagnostics UI receive a fresh authenticated visual review before release? Step 07 automated coverage exists, but the new visual review was not performed in Step 08.
- Is the local Oracle XE 11.2 installation relevant to production clients? The live central and target checks used the operator's Oracle 19c services.

Until verified, treat all as explicit assumptions/risks in `docs/implementation-plan.md`; do not probe around permission denials or claim connectivity.
