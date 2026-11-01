# Architecture Decisions

**Status:** Initial decisions, made before application implementation. Update this record when a later phase verifies or changes an assumption.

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

**Decision:** Collect only version-aware, supported real-time dynamic performance views, aggregate efficiently, record per-feature capability errors, and default to single-instance support. Do not require AWR/ASH or Diagnostic/Tuning Pack features, and do not offer DDL/DML, kill-session, grants, or arbitrary SQL.

**Reason:** Oracle version, privilege and licensing differ; degradable capabilities are safer and more truthful than fabricated values or all-or-nothing collection.

**Consequences:** Source view/columns/grants and metric semantics must be documented and integration-tested when access is available. RAC is not claimed until separately implemented and tested.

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

**Decision:** Persist sampled metric/history and alert state in the central Oracle schema, with queries keyed by target and sample time, bounded time windows/pages, targeted indexes, and an explicitly documented retention policy. Do not add Redis, Kafka, Kubernetes, or a separate time-series store for the first release.

**Reason:** The central Oracle is supplied and is sufficient for a first release until measured retention/write/query scale demonstrates a need to change.

**Consequences:** Estimate sample volume and document backup/retention and cleanup operations; bound collection cadence and API query windows. Avoid speculative indexes or unbounded SQL/session snapshots.

## Open compatibility questions

- Is the local Oracle XE 11.2 installation relevant to the target services, and does the selected current python-oracledb mode support the available client/server versions?
- Can the current environment reach the central/target Oracle network, and which `orapulse` schema grants exist? A network probe was denied by environment policy; neither reachability nor login/migration privileges are verified.
- Which dynamic performance view columns/statistics are exposed under a future least-privilege monitoring account?
- What operational sample retention, target count, session/SQL volume, thresholds, and authentication deployment model are expected?

Until verified, treat all as explicit assumptions/risks in `docs/implementation-plan.md`; do not probe around permission denials or claim connectivity.
