# OraPulse AI Maintainer Guide

This tree contains instructions for future coding agents; operator/setup documentation belongs in [`../docs/README.md`](../docs/README.md).

## Start here

1. Read [`../docs/implementation-plan.md`](../docs/implementation-plan.md) for the inspected baseline, phased plan, data/API/collector design, risks, and acceptance checks.
2. Read [`../docs/architecture-decisions.md`](../docs/architecture-decisions.md) for design decisions and open compatibility questions.
3. Read [`../orapulse-agent-prompt/MASTER_PROMPT.md`](../orapulse-agent-prompt/MASTER_PROMPT.md), then the applicable phase file immediately before work: `../orapulse-agent-prompt/steps/01-foundation-and-tooling.md` through `09-documentation-and-handoff.md`.
4. Inspect the actual source files, tests, config, migration history, and current plan checklist before editing. These notes are planning context, not a substitute for reading code that exists now.

## Non-negotiable invariants

- Do not commit or document supplied secrets. Keep real credentials in a local ignored secret source; `.env.example` has placeholders only. Never expose passwords, connection URLs, encryption keys, tokens, binds, raw secrets, or unsafe Oracle errors in responses/logs/frontend.
- Keep application-owned state in the central Oracle schema and use SQLAlchemy/Alembic. Migrate with the `orapulse` schema identity only, never SYS; do not silently grant privileges or fall back to another database.
- Keep API and collector as separate entrypoints (`orapulse-api`, `orapulse-collector`). The API must not start a collector per web worker. Bound target pools, concurrency, retries, query duration, row counts, pagination and history windows. The collector lease prevents duplicate active ownership; an unavailable target must not block others.
- Monitored Oracle targets are read-only: no DDL/DML, grants, session kills, or arbitrary user SQL. Keep view-specific SQL parameter-bound in the Oracle adapter/collector layer. No default AWR/ASH or Diagnostics/Tuning Pack dependency. Do not claim RAC until implemented/tested.
- Report unsupported metrics/capabilities as unavailable, not fabricated zeroes or success. Derive cumulative counter rates from valid deltas and reset baselines on restart/decrease. SQL/session diagnostics are row-limited and exclude SQL text/binds; top-SQL samples store SQL IDs and numeric counters only. Production dashboards must use persisted API data.
- Persist only plain Oracle `TIMESTAMP` / SQLAlchemy `sa.TIMESTAMP(timezone=False)` for timestamps. Store explicit UTC-naive values and attach UTC at boundaries; never use `datetime.utcnow()`.
- Keep typed API DTOs separate from ORM models, thin routes, explicit authorization, structured redacted logs, bounded queries, and documented capability/metric semantics.
- Read the exact phase instructions before starting a phase. Update and check the plan only after real verification; record failed and skipped checks honestly.

## Current repository state

Initial inspection found only `orapulse-agent-prompt/` and no application source, existing tests/manifests or Git metadata. The foundation and security phases added backend/frontend scaffolding and tests; inspect current files before changes. `backend/` uses uv, synchronous FastAPI/SQLAlchemy, a separate standalone collector entrypoint, authenticated Admin/Viewer sessions, encrypted target credentials, an Admin-only target registry, and a bounded read-only target connection manager. Step 3 adds fixed Oracle metric queries and normalization (`oracle/metrics.py`, `oracle/collector.py`), safe capability/error states, reset-aware rates (`oracle/deltas.py`), collection models/migration `0002_metric_collection`, persistence and scheduling (`worker/`), and the `orapulse-collector` CLI. Step 4 adds the scalar metric-history API and explicit bounded retention using `api/metrics.py`, `schemas/metrics.py`, `services/metrics.py`, `repositories/metrics.py`, and migration `0003_history_retention`; these paths are covered offline with SQLite and offline Oracle DDL compilation only. The operator previously reported applying the Phase 2 migration; this environment did not verify the live revision/schema, apply `0002_metric_collection` or `0003_history_retention`, or contact Oracle. Dashboard integration remains future work. `frontend/` uses React/TypeScript/Vite, a typed health-only client, TanStack Query, React Router, ECharts and an accessible status-first shell. Planning deliverables are [`../docs/implementation-plan.md`](../docs/implementation-plan.md) and [`../docs/architecture-decisions.md`](../docs/architecture-decisions.md).

## Step 3 maintainer map and checks

- Query/catalog and normalization: `backend/src/orapulse/oracle/metrics.py`; query execution/result boundaries: `oracle/collector.py`; safe categories: `oracle/errors.py`; delta validity: `oracle/deltas.py`; read-only engine enforcement: `oracle/connections.py`.
- Collection lifecycle and storage: `backend/src/orapulse/worker/service.py`, `worker/repository.py`, and `worker/scheduler.py`; persistence entities: `backend/src/orapulse/models/collection.py`; DDL: `backend/alembic/versions/0002_metric_collection.py`; separate entrypoint: `backend/src/orapulse/cli.py`.
- Offline behavior coverage: `backend/tests/test_oracle_collection.py`, `test_oracle_metrics.py`, `test_worker_collection.py`, and `test_migrations.py`. Tests use fake adapters, SQLite, or offline Oracle-dialect Alembic compilation; they must not attempt target or central Oracle network access.

## Step 4 history and retention maintainer map

- Public query/response contracts and fixed-catalog validation: `backend/src/orapulse/schemas/metrics.py`; API authentication, role and CSRF boundaries: `backend/src/orapulse/api/metrics.py`.
- UTC-naive persistence/API timestamp conversion: `backend/src/orapulse/core/time.py`; bounded timestamp/key/cursor repository filtering and ordered cleanup batches: `backend/src/orapulse/repositories/metrics.py`; page handling, null-preserving bucket extrema and retention coordination: `backend/src/orapulse/services/metrics.py`.
- Retention settings: `backend/src/orapulse/core/config.py`; index models: `backend/src/orapulse/models/collection.py`; DDL revision `backend/alembic/versions/0003_history_retention.py`. Revision `0002_metric_collection` already owns `ix_op_metric_samples_run`; do not create or drop it again in 0003.
- Offline history/API/cleanup coverage: `backend/tests/test_metric_history.py`; Oracle DDL, revision and type assertions: `backend/tests/test_migrations.py`. History pages select raw observations in stable reverse timestamp/ID order and serialize each page chronologically. Positive-interval extrema/null preservation apply to the complete matching result only when it fits one page. If more rows remain, the service rejects downsampling rather than returning misleading page-local extrema; callers may narrow the range, increase the limit within its maximum, or use `interval=0` cursor pagination.
- Do not apply `0002`/`0003`, connect to Oracle, or infer live migration state from offline tests. Re-run the Step 4 checks in `../docs/metrics.md` and update `../docs/implementation-plan.md` only with outcomes actually verified.
- From `backend`, verify with `uv run --no-sync ruff check .`, `uv run --no-sync ruff format --check .`, `uv run --no-sync ty check src tests`, and `uv run --no-sync pytest`; use `uv lock --offline --check` for the lock. Running Alembic with `--sql` compiles offline; omitting `--sql` applies a migration and requires explicit operational authorization and prior review.
- Read [`../docs/metrics.md`](../docs/metrics.md) and [`../docs/data-model.md`](../docs/data-model.md) before changing collector semantics or storage. Report live Oracle view/privilege behavior as unverified unless an authorized integration test was actually run.
