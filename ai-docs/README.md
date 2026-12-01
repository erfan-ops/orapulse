# OraPulse AI Maintainer Guide

This tree is context for future coding agents. Operator and architecture documentation belongs in
[`../docs/README.md`](../docs/README.md). These notes are factual summaries of the current
repository; always inspect the code, tests, migrations, and current plan before editing.

## Mandatory reading order

1. [`../docs/implementation-plan.md`](../docs/implementation-plan.md) — baseline, phased scope, latest
   verified results, risks, and pass/skip status.
2. [`architecture-invariants.md`](architecture-invariants.md) — non-negotiable design rules.
3. [`project-map.md`](project-map.md) — repository layout and entrypoints.
4. [`security-boundaries.md`](security-boundaries.md) — secret/auth/read-only rules.
5. [`change-workflow.md`](change-workflow.md) — how to make a safe change.
6. The applicable phase file in [`../orapulse-agent-prompt/steps/`](../orapulse-agent-prompt/steps/),
   read in full immediately before that phase's work.
7. For the subsystem you are touching: [`database-and-migrations.md`](database-and-migrations.md),
   [`oracle-collector.md`](oracle-collector.md), or [`frontend-patterns.md`](frontend-patterns.md).
8. [`testing-and-commands.md`](testing-and-commands.md) — exact commands and the test map.

`../orapulse-agent-prompt/` is Git-ignored and contains supplied local-only material. Do not copy
its credential-bearing values anywhere.

## Context files

| File | Use |
|---|---|
| [`project-map.md`](project-map.md) | Repository layout, entrypoints, module/step maps. |
| [`architecture-invariants.md`](architecture-invariants.md) | Process separation, layering, data flow, bounds, timestamps. |
| [`coding-conventions.md`](coding-conventions.md) | Python/TypeScript style, naming, error handling, comments. |
| [`database-and-migrations.md`](database-and-migrations.md) | SQLAlchemy/Alembic workflow and plain-TIMESTAMP rule. |
| [`oracle-collector.md`](oracle-collector.md) | Connection manager, SYSDBA, query isolation, deltas, capabilities. |
| [`frontend-patterns.md`](frontend-patterns.md) | API client, TanStack Query, charts, components, tokens. |
| [`testing-and-commands.md`](testing-and-commands.md) | Exact setup/lint/test/build/migration/run commands. |
| [`security-boundaries.md`](security-boundaries.md) | Secrets, auth, roles, no arbitrary SQL, read-only. |
| [`known-limitations.md`](known-limitations.md) | Real limitations and unverified scope. |
| [`change-workflow.md`](change-workflow.md) | Safe-change checklist and reporting rules. |
| [`server-storage-monitoring-design.md`](server-storage-monitoring-design.md) | Server-side OS and ASM storage monitoring architecture proposal. Design only. |

## Current state (2026-11-09)

Steps 1–09 are complete. The backend is a synchronous FastAPI + SQLAlchemy application with a
separate lease-held collector. The frontend is React/TypeScript/Vite with TanStack Query, React
Router, and ECharts. The central Oracle schema is at revision `0005_top_sql_details` in the verified
environment, all 21 live timestamp columns are plain `TIMESTAMP(6)`, supplied targets passed
read-only checks, a 12-target collector smoke run succeeded, and a failing probe did not block
healthy targets. No migration was applied by that verification. Alerts/diagnostics visual review and
production TLS/restore drills remain open.

Recent commits in this repository may not include the current working-tree changes. Check
`git status`/`git diff` before assuming a feature is committed.

## Non-negotiable warnings

- Never expose or document real credentials, connection URLs, keys, tokens, binds, or raw Oracle
  errors. Secret scanning is expected before handoff.
- Never add an arbitrary-SQL endpoint, target DDL/DML, grants, or session kills.
- Do not apply a migration or connect to Oracle without explicit authorization and a reviewed plan.
- Do not claim a check passed if it was not run; record concrete skips.

## Related operator docs

[`../docs/architecture/overview.md`](../docs/architecture/overview.md),
[`../docs/operations/setup.md`](../docs/operations/setup.md),
[`../docs/oracle/privileges.md`](../docs/oracle/privileges.md),
[`../docs/api/README.md`](../docs/api/README.md),
[`../docs/security.md`](../docs/security.md).
