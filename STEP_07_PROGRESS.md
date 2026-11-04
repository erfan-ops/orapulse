# Step 07 Progress — Alerts, Sessions, SQL Insights, Diagnostics

Status: **automated implementation and checks complete** (started 2026-11-04); live/visual
verification and commit pending. Step 06 gates were met before this step began.
Nothing is committed; Step 08 has not been started.

## Scope and decisions for this step

- **Alert evaluation runs in the standalone collector process**, after collection cycles and on
  its own bounded interval (`ORAPULSE_COLLECTOR_ALERT_INTERVAL_SECONDS`, default 30 s). It reads
  only persisted central-store state and never connects to a target. The API never starts an
  evaluator, so a stopped collector also stops alert evaluation — this limitation is documented.
- **One alert row per stable fingerprint** `(target, rule, dimension)` with an append-only,
  bounded event history. Active alerts update `last_occurred_at` without emitting events; events
  are written on open, escalation, resolution, reopening, and acknowledgement only.
- **Cooldown after resolution** (default 300 s) suppresses reopen flapping; **hysteresis**
  (default 5 percentage points) suppresses threshold chatter. The same percentage is applied to
  second-based thresholds as a fraction of the threshold (5% of 300 s = 15 s). Both are
  documented and configurable. Severity de-escalates when the value falls below the critical
  band; resolution happens below `warning - hysteresis`.
- **Rules are fixed in code**, thresholds are per-target with settings defaults. Rule sources:
  collection runs/schedules, persisted tablespace samples, persisted session samples, persisted
  metric samples (`host.cpu_percent`, session resource-limit gauges).
- **Session utilization** needs a reliable limit, so the sessions group adds one fixed read-only
  query over `V$RESOURCE_LIMIT` for `sessions`/`processes` utilization and limit values
  (`LIMIT_VALUE` is text and may be `UNLIMITED`; non-numeric limits are skipped, not fabricated).
- **Waits thresholds are not a rule.** Per-class wait-rate semantics vary by workload, so only
  CPU (a bounded percentage gauge) is used for the "CPU or wait metric" rule; this is stated in
  the docs rather than inventing a universal wait threshold.
- **Acknowledgement is Admin-only and CSRF-protected**; any authenticated role can read alerts
  and persisted diagnostics. Rule configuration is Admin-only.
- **No remediation**: no kill-session, ALTER SYSTEM, or SQL execution is added.
- **Retention** covers alert events and resolved alerts as well as the existing sample tables.

## Checkpoint 1 — backend alert engine and API

- [x] Settings: alert interval, thresholds, cooldown, blocking duration, retention.
- [x] `V$RESOURCE_LIMIT` session-limit query/metrics with capability isolation and docs.
- [x] Models `Alert`, `AlertEvent`, `TargetAlertRule` + migration `0004_alerts`.
- [x] Rule catalog and evaluation repository (persisted state only, per-target isolation).
- [x] Lifecycle: open, escalate, resolve, reopen, cooldown, hysteresis, acknowledgement.
- [x] Collector scheduler integration (bounded interval, lease-aware, failure isolated).
- [x] API: list/detail/acknowledge alerts, per-target rule read/update; role + CSRF checks.
- [x] Retention cleanup includes alert events and resolved alerts.
- [x] Backend tests: thresholds, hysteresis, cooldown, dedup, resolution, ack authorization,
      stale detection, blocker duration, Oracle-dialect compile of new writes.

## Checkpoint 2 — sessions, SQL insights, frontend

- [x] Bounded session list/blocking view with freshness and blocker relationships.
- [x] Top SQL plan hash (and optional bounded SQL text setting, default off).
- [x] Alerts page (filters, severity, ack, history) and rule configuration UI.
- [x] Overview alert summary and navigation entry.
- [x] Frontend tests for alert flows, role boundaries, and safe text rendering.

## Checkpoint 3 — verification and docs

- [x] Backend/frontend automated checks run and recorded (see results below and
      `docs/implementation-plan.md` § Step 07 verification).
- [x] Update `docs/` (metrics, privileges, data model, target SQL), `ai-docs/README.md`,
      implementation plan.
- [ ] Authorized live collector/target run and authenticated visual review of the alerts and
      diagnostic screens. Not performed for this step: migrations `0004_alerts` and
      `0005_top_sql_details` are unapplied, no target connection was made, and no browser review
      was run. These remain open until explicitly authorized.

### Verification results (2026-11-04)

- Backend from `backend`: `uv run --no-sync ruff check .` passed;
  `uv run --no-sync ruff format --check .` — 81 files already formatted;
  `uv run --no-sync ty check src tests` passed; `uv run --no-sync pytest -q` —
  **102 passed, 1 skipped** (Windows symlink-creation safety test, with its concrete reason).
- Frontend from `frontend`: `npm run typecheck` passed; `npx vitest run` — **18 files /
  81 tests passed** (`npm run test -- --run` was rejected by this npm version with
  `EUNKNOWNCONFIG`, so Vitest was invoked directly); `npm run lint` — 0 errors, 3 pre-existing
  `react-refresh/only-export-components` warnings; `npm run build` passed with the existing
  bundle-size warning (1,589.63 kB minified / 511.63 kB gzip).
- No migration was applied, no package was installed in the repository, no live Oracle
  connection was made, and nothing was committed.
