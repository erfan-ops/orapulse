# Coding Conventions

## Python

- Python 3.12; use `from __future__ import annotations` in modules with type annotations.
- Ruff is authoritative: line length 100, target `py312`, lint rules `E,F,I,UP,B,SIM`, double quotes.
  Run `uv run ruff check .` and `uv run ruff format --check .`.
- `ty` type-checks `src tests`. Annotate function signatures and module-level constants. Avoid `Any`
  unless a boundary genuinely requires it (for example third-party mappings); prefer protocols,
  dataclasses, enums, and typed DTOs.
- Imports are grouped stdlib → third-party → first-party `orapulse`, alphabetized; Ruff fixes order.
- Naming: `snake_case` functions/variables, `PascalCase` classes, `UPPER_CASE` constants, leading `_`
  for module-private helpers.
- SQLAlchemy models use SQLAlchemy 2.x typed `Mapped[...]`/`mapped_column(...)`, explicit
  constraints/index names, and explicit timestamp types. Do not add untyped `declarative_base()`
  patterns.
- Pydantic v2 for settings and API contracts. Use `SecretStr`/`repr=False` for secrets, `extra="forbid"`
  for DTOs, and validators for bounds/normalization.
- Use dataclasses for internal value objects (`TargetInput`, capability results, repository page
  records) with redacted reprs where secrets could appear.
- Keep route handlers thin and synchronous. Compose dependencies (`get_db`, `require_admin`,
  `require_csrf`) instead of duplicating authorization logic.
- Comments explain non-obvious Oracle behavior or invariants (for example `IS 1` rejection, read-only
  transaction placement, rate reset rules). Do not narrate obvious code.

## Error handling

- Never swallow exceptions to make a response look successful. Classify expected Oracle failures into
  safe categories (`oracle/errors.py`) and persist/return those categories.
- Do not log raw exception text. Log `error_type`, reason categories, IDs, counts, and request IDs.
- Validation errors must not echo secret-bearing fields. Preserve the existing redaction in
  `main.py` and the frontend API client.
- Use `HTTPException` with safe details at the API boundary; keep unexpected errors as a generic 500
  with a request ID.
- Background collector failures are isolated per target/group and use capped backoff; an exception in
  one target must not halt the scheduler.

## Frontend

- TypeScript strict mode with `noUncheckedIndexedAccess` and `noImplicitOverride`; run
  `npm run typecheck`.
- Style: single quotes, no semicolons, 2-space indentation, trailing commas as in existing files.
  ESLint (flat config) is authoritative; keep the three known `react-refresh/only-export-components`
  warnings rather than scattering exports unnecessarily.
- Functional components only. Route page components are named exports (the lazy imports map them to
  default exports in `App.tsx`). Keep `App` and chart wrappers as they are unless deliberately
  changing the split.
- All server access goes through the typed `src/api/client.ts`; do not add ad-hoc `fetch` calls.
  TanStack Query owns caching/polling/query keys; page-visibility-aware polling uses
  `usePageVisibility`.
- Auth and CSRF tokens stay in memory. Never put credentials, session tokens, or CSRF tokens in
  `localStorage`/`sessionStorage`; the only allowed persistence is the non-sensitive theme
  preference, guarded with try/catch.
- Charts go through `ChartPanel`/`MetricHistoryChart`/`RankedMetricChart` and `chartOptions.ts`.
  Preserve nulls/gaps, stable palette slots, units, accessible names, and loading/empty/error/stale
  states. Never synthesize zeroes for missing metrics.
- Render user-controlled text (including SQL text) as text content. Never use
  `dangerouslySetInnerHTML`. Do not add console logging.
- Use existing CSS tokens/classes in `styles/global.css`; do not hardcode a parallel color system.
  Keep the dark-first token set and light overrides consistent.
- Add tests with Vitest + React Testing Library. Use the existing render helpers, mock ECharts in
  page/chart tests, and assert accessible roles/labels.

## Tests

- Backend tests live in `backend/tests/` (never `src/orapulse/tests`). Use pytest fixtures from
  `tests/conftest.py`; isolated tests must not load `.env` or reach Oracle.
- Name tests by behavior (`test_login_throttle_returns_retry_after`), not implementation detail.
- Use SQLite/fake adapters for API/worker tests. The only live Oracle test is opt-in
  `test_oracle_live.py`; it must skip with a concrete reason when unconfigured.
- Frontend tests live next to the feature (`*.test.ts(x)`); mock ECharts and network calls, and test
  loading/empty/error/stale/role boundaries.

## Dependencies and config

- Do not add a dependency without a concrete need. The lockfiles are committed; `uv sync --locked`,
  `npm ci`, and `uv lock --offline --check` must pass.
- Add every new setting to `Settings` and both `.env.example` files; the test suite enforces template
  coverage.
- No secrets in code, tests, fixtures, docs, logs, screenshots, or commit messages.
