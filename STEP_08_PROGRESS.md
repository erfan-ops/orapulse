# Step 08 Progress — Quality, Security, Performance, and Release Readiness

Status: **complete for the environment-supported scope** (2026-11-09). Steps 1–07 were already
implemented. Nothing in this step was committed. Step 09 has not been started.

## Scope and findings

Step 08 was a verification and hardening pass, not a feature phase. Review findings fixed in this
step:

1. **Failed-login protection was absent.** Added a bounded, thread-safe per-`(client, username)`
   throttle with `Retry-After`, password rehash on successful sign-in, and pruning of the user's
   expired server-side sessions during login. The API also fails closed at startup when registered
   targets exist and the encryption key is missing.
2. **Request bodies were unbounded.** Added content-length validation (413/400) and rejection of
   chunked bodies (411) before parsing; added `nosniff`, frame-deny, referrer, permissions,
   `no-store`, and conditional HSTS response headers.
3. **Central-schema I/O had no finite timeouts.** Added `tcp_connect_timeout` and `call_timeout` and
   sized the central pool from collector concurrency.
4. **Dead/duplicated code and a stale test.** Removed unused central `get_db`/`get_engine` helpers,
   moved the legacy security suite into `backend/tests/`, and corrected its stale timeout assertion.
5. **Windows collector shutdown.** Added a `SIGBREAK` handler; verified the process exits 0 on
   `CTRL_BREAK`.
6. **Initial frontend bundle included ECharts.** Split `TargetsPage`, `AlertsPage`, and
   `DatabaseDashboardPage` behind `React.lazy`/`Suspense`; the initial bundle fell from
   1,589.63 kB / 511.63 kB gzip to 316.25 kB / 97.81 kB gzip.
7. **Release artifacts were incomplete.** Rewrote the root README, added
   `docs/operations/deployment.md`, and expanded both environment templates; a test now asserts every settings
   field is documented.
8. **Opt-in Oracle integration test was missing.** Added `tests/test_oracle_live.py`, which skips
   with an explicit reason unless read-only connection variables are supplied.

## Checkpoints

- [x] Full backend check pass (`uv sync --locked`, Ruff, format, `ty`, pytest, lock check).
- [x] Alembic history/current/check and offline+live timestamp DDL verification.
- [x] Full frontend check pass (`npm ci`, typecheck, lint, Vitest, build).
- [x] Dependency audits (`npm audit`, `pip-audit`).
- [x] Security review: auth/session/CSRF/CORS, encryption/key handling, redaction, SQL bindings,
      SYSDBA restrictions, read-only target behavior, dependency vulnerabilities.
- [x] Performance/reliability review: concurrency/pools, finite timeouts, API bounds, indexes,
      non-overlapping collection, shutdown/disposal, retention, missing-vs-zero semantics.
- [x] Release artifacts: complete `.env.example` files, README commands, migration/backup warning,
      frontend build/serve, deployment/operations guide.
- [x] Live read-only target connectivity for the supplied targets.
- [x] Separate API and collector processes.
- [x] Live collector run across enabled targets.
- [x] Live failure-isolation probe with create/delete and cascade verification.
- [x] Persisted history access with the collector stopped.
- [x] Secret scan of sources and the production bundle.
- [x] Update `docs/` and `ai-docs/`; record pass/skip status in the implementation plan.
- [ ] Authenticated visual review of the alerts/diagnostics UI (not performed in this step).
- [ ] Production TLS/reverse-proxy, key-rotation, and restore drills (documented, not exercised).

## Verification results (2026-11-09)

- Backend: `uv sync --locked` passed; `uv run ruff check .` passed; `uv run ruff format --check .`
  — 84 files already formatted; `uv run ty check src tests` passed; `uv run --no-sync pytest -q` —
  **113 passed, 2 skipped** (Windows symlink safety test and the opt-in live-Oracle test, each with
  its concrete skip reason).
- Alembic: `history` linear `0001`–`0005`; `current` = `0005_top_sql_details (head)`;
  `check` = no new upgrade operations. Offline `upgrade head --sql`: 21 plain `TIMESTAMP`, 0
  time-zone variants. Live `USER_TAB_COLUMNS`: 21 × `TIMESTAMP(6)`, 0 time-zone variants.
- Frontend: `npm ci` with 0 vulnerabilities; `npm run typecheck` passed; `npm run lint` — 0 errors,
  3 pre-existing Fast Refresh warnings; `npx vitest run` — **18 files / 81 tests passed**;
  `npm run build` passed. Initial bundle 316.25 kB / 97.81 kB gzip; lazy dashboard chunk
  1,195.05 kB / 393.79 kB gzip.
- Audits: `npm audit` and `npm audit --omit=dev` — 0 vulnerabilities; `pip-audit` — no known
  vulnerabilities (local `orapulse` package skipped as not on PyPI).
- Secret scan: 199 files, including the production bundle and documentation, searched for 6 local
  credential values — **0 matches**. Collector and API logs contained no password/session/CSRF
  values.

## Live integration results

- API `/health/live` 200, `/health/ready` 200 `central_database: ok`, OpenAPI 200.
- Admin login, `/auth/me`, overview, metric history, session snapshot, alert summary, CSRF rejection
  (403 without token), and logout (204) all behaved as expected.
- Read-only target identity tests succeeded for `dwn`, `developn`, and `payment`.
- Collector smoke run (75 s, separate process, graceful `CTRL_BREAK` exit 0): 63 successful
  target/group runs across 12 enabled targets; no warning logs.
- Failure isolation: probe target at `127.0.0.1:1` produced 6 failed runs while the three supplied
  targets produced 5–6 successful runs each. The probe was deleted through the Admin API; all 11
  child tables had zero rows for its target ID afterwards.
- Historical data: with the collector stopped, authenticated history returned 176
  `sessions.active` points and 132 `host.cpu_percent` points for `dwn`; session snapshot returned
  2 rows with `capability_status: available`.
- Alert state after the collector stopped: 1 critical and 31 warning active alerts, dominated by
  per-group `collection_stale` conditions as freshness windows expired. This is documented
  behavior when collection pauses; the fixed fingerprints prevented duplicate alert rows.

## Disclosed side effects

Live collector runs wrote collection runs/samples, schedules, identity/capability state, and alert
transitions to the central application schema, and created then deleted one temporary probe target.
No monitored target was written to; no DDL/DML, grants, session kills, or migrations were performed
against targets or the central schema.
