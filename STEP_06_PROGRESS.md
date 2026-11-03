# Step 06 progress checkpoint

**Last updated:** 2026-11-03
**Status:** Implementation, automated verification, and the authenticated desktop/phone visual review are complete. Step 06 gates are met; nothing is committed or pushed, and Step 07 has not been started.
**Branch:** `main`
**Working tree:** Contains uncommitted Step 06 edits (tracked modifications only; no untracked files). Preserve them; do not reset, clean, or overwrite unrelated work.
**Operations:** An operator-authorized read-only collector run, central-store writes from that collector, and browser-driven verification were performed. No target DDL/DML, grants, session kills, migrations, package installations in the repository, commits, or pushes were performed.

## Objective and scope

Step 06 is the authenticated metric-history/dashboard work, including truthful handling of ranges, samples, missing data, comparisons, and chart accessibility. The same uncommitted effort also carries the persisted Admin fleet overview and bounded persisted diagnostic snapshot APIs. Alert lifecycle work belongs to Step 07.

## Completed work in the working tree

### Metric history and dashboard

- Bounded, cursor-paged metric-history reads (2,000 rows/page, hard five pages/10,000 samples per target/request) with lossless `raw_value` strings and normalized Decimal display values. Null baselines/resets remain gaps and are never drawn as zero.
- Supported ranges are 15 minutes, 1 hour, and 6 hours. Longer ranges stay disabled until safe complete-window backend aggregation exists.
- Viewer can read history by known database ID; target discovery/comparisons are Admin-only. Comparison is capped at three total targets with stable, non-cycling palette slots. Registry or comparison failures suppress partial comparison charts rather than showing a misleading set.
- Refresh recalculates the range end when the minute bucket advances and explicitly refetches when it does not.
- Freshness is cadence-derived end to end: `MetricHistorySeries` (and the session snapshot) carry `expected_interval_seconds` from the configured collector cadence. Charts use `2 × interval + 10 s`, taking the slowest cadence among the targets/dimensions actually selected; a selected target with no sample counts as stale. No hardcoded 180 s/freshness constants remain in the charts.
- Per-dimension freshness: a fresh wait class or tablespace does not make a different selected dimension look fresh. Inferred gap markers are derived from the selected series cadence and are documented as visual aids, not persisted failure events.
- Sparse series keep visible markers (two points or fewer), and a lone observation is centred in a padded time window so it cannot render as an empty chart with a degenerate axis.
- Auth/role transitions clear protected target/history caches and comparison state; covered by the existing role-transition tests.

### Strict timestamps and diagnostic snapshots (Admin-only routes)

- Strict ISO-8601 parsing requires `Z` or an explicit numeric offset; aware values are normalized to UTC-naive persistence instants. Naive and invalid inputs are rejected at schema and HTTP boundaries, including the numeric `before`/`from`/`to` cases.
- Session, tablespace, and Top-SQL snapshots are read from persisted samples only; routes never connect to Oracle. Continuations are pinned to the original `sampled_at`/`run_id`/`snapshot_count`, so a newer snapshot cannot be spliced in and partial retention is detected.
- Top-SQL continuation now carries an opaque `next_sort_token` (base64url, length-bounded) binding the original `sort_by` to the snapshot identity. Missing token, changed sort, swapped run, malformed token, or an initial page carrying a token all return `422`; SQL text and bind values are never returned.

### Overview contract (reconciled end to end)

- One count contract in schema, service, API, frontend, and tests:
  - `registered_targets` — all registry rows, including disabled ones;
  - `enabled_targets` — rows with collection enabled;
  - `included_targets` — enabled targets present in the response, capped at the 64-target collector cohort;
  - `has_more_targets` — more enabled targets exist beyond the cohort.
- Status counts (healthy/degraded/unreachable/no_recent_success/stale/unavailable) sum to `included_targets` and never assign status to targets outside the cohort. The disabled-target and 65-enabled/64-included cases are covered.
- Each target reports `collection_groups` independently with latest run status, safe error category, last success, next attempt, configured interval, and consecutive failures. Group staleness uses that group's own cadence: `2 × interval + ceil(jitter) + 5` seconds.
- Target status aggregates groups without masking: any healthy/non-healthy mix is `degraded`; only all-healthy groups yield `healthy`.
- The UI renders group chips with cadence/failure counts, per-metric sample time and quality, cohort labels, and distinct empty states for an empty registry versus disabled-only targets. The recent-failures list has column labels and screen-reader field labels. Collector-process health remains explicitly unavailable (not inferred from database collection).

## Fixes found during the visual review

- **Oracle 19c predicate bug:** `WHERE op_targets.enabled IS :enabled_1` raised `ORA-00908`, breaking the overview endpoint (surfacing in the browser as a misleading CORS error) and collector target discovery. A shared `ENABLED_TARGET = MonitoredTarget.enabled == True` predicate is now used by both, with a regression test that compiles it with the Oracle dialect.
- Phone-width overflow from the top bar, database scope, and fleet filter selects whose width followed a long option label; 390 px now reports `scrollWidth === clientWidth`.
- Overview panel headings ("Administrator summary", "Service status") were pushed to the right by the heading flex layout; both now group the eyebrow and heading.
- Recent failures lacked column headers; added a labelled header row plus `sr-only` field labels.
- Summary-card status breakdowns truncated with an ellipsis on desktop and phone; the breakdowns now wrap.
- The chart "Show data table" link wrapped to three lines; the y-axis unit name was clipped at the chart canvas top; filter selects rendered as unstyled native controls. All three were corrected.
- Single-observation series rendered no marker and a degenerate time axis; markers now show and the axis is padded to a readable window.

## Verification (current tree, 2026-11-03)

- `uv run ruff check src tests` — passed.
- `uv run ruff format --check src tests` — 66 files already formatted.
- `uv run ty check` — All checks passed.
- `uv run pytest -q` — **84 passed, 1 skipped** (the Windows symlink-creation safety test skips with its concrete reason).
- `npm --prefix frontend run typecheck` — passed.
- `npm --prefix frontend test` — **17 test files, 76 tests passed**.
- `npm --prefix frontend run lint` — 0 errors, 3 `react-refresh/only-export-components` warnings (`TimeRangeSelector.tsx`, `OverviewTargetsTable.tsx`, `ThemeProvider.tsx`); all pre-existing export-shape warnings, no new warnings.
- `npm --prefix frontend run build` — passed; Vite warns the JS bundle is 1,555.74 kB (504.07 kB gzip), over the 500 kB warning limit, as before.
- `git diff --check` — exit 0; Git only printed LF→CRLF conversion notices for modified files.
- Dataviz palette validator, `--pairs all`:
  - Light `#2a78d6,#eda100,#e87ba4` on `#ffffff`: all checks PASS; contrast WARN for `#eda100` (2.17) and `#e87ba4` (2.69) vs surface — relieved by the visible chart legend/direct labels and the accessible data-table toggle present on every chart.
  - Dark `#3987e5,#c98500,#d55181` on `#12151d`: all checks PASS; contrast ≥ 3:1 for all three.

## Visual review — completed

The operator supplied local Admin and Viewer accounts plus central/target connection details in a git-ignored `AI-credentials.txt`. A review harness (Playwright-core driving installed Edge headless, installed under the OS temp directory, never in the repository) read the credentials at runtime and printed none. It drove the real app on `127.0.0.1:5173` against the local API on `127.0.0.1:8000`, with a read-only collector populating the central store for three registered targets.

Reviewed:

- **Roles/layouts/themes:** Admin and Viewer overview pages and database dashboards at 1440×900 and 390×844, in dark and light themes.
- **Overview states:** loaded fleet cards with group chips and recent failures; loading; API error; empty registry; disabled-only targets; stale target with per-group status; very long target name; null metric values.
- **Dashboard states:** charts with data, single-point series, null gaps, no-sample panels, stale banners; loading and all-reads-failed error panels; tablespace table and session table with horizontal scroll containers; chart data-table toggle.
- **Health parity:** the overview's service status keeps reporting API/central-store health independently of target telemetry, and Viewer sees only the restricted "Administrator summary".
- **Network/console:** no 5xx responses and no unexpected console errors; the only 401s were the expected unauthenticated `/auth/me` probes before sign-in, and no horizontal page overflow remained at 390 px.

Live environment observations recorded without claiming more than was seen: the central schema accepted collector writes and all read endpoints returned 200, while the `memory` and `waits` collection groups report safe `view_unavailable`/`connection_failed` categories on these targets. Those dashboard panels were therefore reviewed in their empty/stale states; required grants/views remain partially unverified, and the current Alembic revision was not separately queried.

## Documentation updated

- `docs/metrics.md` — Step 6 scope, `expected_interval_seconds`, cadence-derived dashboard freshness/gap semantics, fleet overview count/status/group contract, and persisted diagnostic snapshot/continuation contract.
- `docs/implementation-plan.md` — Step 06 task, the 2026-11-03 verification/visual-review record, risk note, and review-gate result.
- `docs/README.md` — current status, authorized live-run scope, and visual-review outcome.
- `ai-docs/README.md` — repository state, routes, live-run authorization note, sparse-series chart behavior, and a Step 6 maintainer map.
- `.gitignore` — `AI-credentials.txt` is ignored so local credentials cannot be committed.

## Remaining work / next session

1. Step 07 (alert lifecycle) has not been started and requires an explicit instruction to begin.
2. Step 06 is ready to be committed when the operator asks; do not commit or push unprompted.
3. Full target capability coverage (grants/views behind `view_unavailable`/`connection_failed`), the live Alembic revision, and deployment validation remain unverified. Do not apply migrations or grant privileges to close them.
