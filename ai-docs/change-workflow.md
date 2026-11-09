# Change Workflow

## 1. Orient

1. Read [`../docs/implementation-plan.md`](../docs/implementation-plan.md), especially the latest
   verification section and open risks.
2. Read [`architecture-invariants.md`](architecture-invariants.md) and
   [`security-boundaries.md`](security-boundaries.md).
3. Read the applicable phase file in `../orapulse-agent-prompt/steps/` in full. Do not skip a phase
   silently; if it does not apply, explain why in the plan.
4. Inspect `git status`, `git diff`, recent commits, the actual source, tests, migrations, and current
   docs. These notes can lag the code.

## 2. Plan before editing

- Identify the behavior, the layer that owns it, the data/migration impact, authorization, bounds, and
  tests.
- For cross-cutting changes, update the implementation plan/architecture decision first.
- Prefer the smallest coherent change. Do not introduce a dependency, service, or abstraction without
  a concrete need.
- Record non-blocking assumptions instead of asking questions already answered by the prompt/docs.

## 3. Implement in layer order

Backend:

1. Model/migration (if schema changes) with UTC-naive plain timestamps and explicit constraints.
2. Repository/bounded SQL.
3. Service/domain rules.
4. Schema/DTO and thin route with authorization.
5. Collector/worker changes with isolation, bounds, and shutdown.
6. Tests, docs, and both `.env.example` files for any new setting.

Frontend:

1. API client/DTOs and contract tests.
2. Feature hook/query key.
3. Components/page with accessible loading/empty/error/stale states.
4. Route/role/lazy split updates.
5. Tests and docs.

Never add target SQL outside `oracle/`, arbitrary SQL endpoints, target writes, secret logging, or
fabricated metric values.

## 4. Verify honestly

Run the commands in [`testing-and-commands.md`](testing-and-commands.md). At minimum:

- Backend: `uv sync --locked`, Ruff lint/format, `ty`, full pytest, lock check.
- Frontend: `npm ci`, typecheck, lint, Vitest, build.
- Schema changes: Alembic history/current/check, offline `--sql` inspection, migration tests.
- `git diff --check` and a secret scan of changed files/bundle/logs.
- Optional dependency audits.

Record pass/fail/skip with concrete reasons. Distinguish offline tests from live Oracle checks and
from visual review. Never claim a check that did not run.

## 5. Update documentation

- Operator behavior: `docs/operations/`, `docs/oracle/`, `docs/api/`, `docs/security.md`.
- Architecture: `docs/architecture/`.
- Maintainer context: this tree.
- Tracking: `docs/implementation-plan.md` and, for a phase, the corresponding
  `STEP_XX_PROGRESS.md`.
- Keep both `.env.example` files complete; the hardening test enforces coverage.

Use fake/redacted values. Do not copy local credentials or private connection details into docs.

## 6. Live operations and authorization

- Do not apply migrations, retarget the central schema, create/delete real targets, or run live
  collection without explicit authorization.
- Live target access must be read-only through the application's manager; never run ad-hoc DDL/DML or
  kill sessions.
- If a live check fails, report the exact safe category/status and leave the system in a clean state
  (release leases, dispose engines, remove temporary targets you created).
- If credentials ever appear in a shared artifact/transcript, recommend rotation and do not pretend
  the exposure did not occur.

## 7. Handoff

Report:

1. What changed and what remains.
2. Exact commands and actual results, including skips/failures.
3. Which Oracle targets/checks were exercised and when; mark unreachable/unverified items.
4. Required grants/privileges or blockers.
5. Security/key/backup implications.
6. Links to the implementation plan, `docs/README.md`, and `ai-docs/README.md`.

Do not commit unless the user asks. Never commit local env files, secrets, logs, or generated keys.
