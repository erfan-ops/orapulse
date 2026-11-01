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
- Keep API and collector as separate entrypoints. The API must not start a collector per web worker. Bound target pools, concurrency, retries, query duration, pagination and history windows. An unavailable target must not block others.
- Monitored Oracle targets are read-only: no DDL/DML, grants, session kills, or arbitrary user SQL. Keep view-specific SQL parameter-bound in the Oracle adapter/collector layer. No default AWR/ASH or Diagnostics/Tuning Pack dependency. Do not claim RAC until implemented/tested.
- Report unsupported metrics/capabilities as unavailable, not fabricated zeroes or success. Derive cumulative counter rates from valid deltas and reset baselines on restart/decrease. Production dashboards use persisted API data.
- Persist only plain Oracle `TIMESTAMP` / SQLAlchemy `sa.TIMESTAMP(timezone=False)` for timestamps. Store explicit UTC-naive values and attach UTC at boundaries; never use `datetime.utcnow()`.
- Keep typed API DTOs separate from ORM models, thin routes, explicit authorization, structured redacted logs, bounded queries, and documented capability/metric semantics.
- Read the exact phase instructions before starting a phase. Update and check the plan only after real verification; record failed and skipped checks honestly.

## Current repository state

Initial inspection found only `orapulse-agent-prompt/` and no application source, existing tests/manifests or Git metadata. The foundation phase has since added backend/frontend scaffolding and tests; inspect the current files before changes. `backend/` uses uv, synchronous FastAPI/SQLAlchemy, a fail-closed standalone collector entrypoint, an authenticated Admin/Viewer baseline, encrypted target credential storage, an administrator-only target registry, and a bounded read-only target connection manager. The first Alembic migration creates central user, session, and target tables; it has only been compiled offline, not applied. `frontend/` uses React/TypeScript/Vite, a typed health-only client, TanStack Query, React Router, ECharts and an accessible status-first shell. Planning deliverables are [`../docs/implementation-plan.md`](../docs/implementation-plan.md) and [`../docs/architecture-decisions.md`](../docs/architecture-decisions.md). Frontend packages were not installed for this security phase; verify frontend commands only when required and authorized by the active task.
