# Step 06 progress checkpoint

**Last updated:** 2026-11-02  
**Status:** In progress — not ready to commit as finished Step 06 and do not start Step 07.  
**Branch:** `main`  
**Working tree:** Contains existing Step 06 edits, including tracked modifications and untracked implementation files. Preserve them; do not reset, clean, or overwrite unrelated work.  
**Operations:** No monitored Oracle targets or central schema were contacted in this continuation; no migrations, package installations, commits, or pushes were performed.

## Objective and scope

Step 06 is the authenticated metric-history/dashboard work, including truthful handling of ranges, samples, missing data, comparisons, and chart accessibility. The current working tree also contains persisted overview and diagnostics work being carried as part of this Step 06 effort. Finish and validate the coherent current scope before moving to Step 07. Alert lifecycle work belongs to Step 07.

## Progress already present in the working tree

### Metric history and dashboard

- History API/client work includes bounded, paged metric history and normalization of numeric Decimal JSON strings for display. Preserve lossless `raw_value` strings; nulls remain null and malformed/non-finite values must not be accepted as observations.
- Supported ranges are 15 minutes, 1 hour, and 6 hours. Longer ranges remain unavailable until safe full-window aggregation exists.
- Metric history is available by known database ID to an authenticated Viewer; database discovery and comparisons are Admin-only.
- Comparison design is limited to three total targets: the selected target plus at most two comparisons. Stable target identity/palette slots are used; colors must not cycle. Unsupported or overflow targets must not result in unbounded requests.
- Refresh behavior recalculates the range end when the minute bucket advances and explicitly refetches when it does not.
- Charts have visible labels/units, a legend and accessible data-table alternative. Do not compare incompatible units on one axis or turn missing observations into zeroes.
- Authentication/role transitions clear protected target/history caches and comparison state. The Admin-to-Viewer transition behavior still needs current-tree test coverage and race review.

### Strict timestamps and diagnostic snapshots

- `backend/src/orapulse/core/time.py` contains a strict ISO-8601 parser requiring `Z` or an explicit numeric offset for timestamp strings; aware timestamps are normalized to UTC-naive persistence instants. Naive and invalid timestamps are rejected.
- Metric-history route timestamp inputs are strings so FastAPI cannot first coerce numeric-looking values into Unix timestamps. Schema validation returns controlled validation errors.
- Diagnostic session, tablespace, and Top-SQL continuation requests carry the original `snapshot_count`. Continuations are pinned to the original run/timestamp and detect missing or partially retained rows.
- Frontend diagnostic client types and query serialization include the snapshot count.
- Top-SQL remains a bounded candidate set. Do not return SQL text or bind values. Continuation pages require an explicit `sort_by`, but that does **not** currently bind it to the first page’s sort; see pending work.

### Overview and diagnostics — incomplete refactor

- New backend overview and diagnostics API/repository/service/schema files and frontend overview files are present in the working tree.
- `backend/src/orapulse/repositories/overview.py` counts registered and enabled targets separately. It selects up to 64 enabled target IDs in ID order (the collector cohort), then orders those cards for display by name. Its current `has_more_targets` means more enabled targets exist beyond the cohort, while `total_targets` means all registered targets, including disabled ones. Rename/define these semantics in one consistent API contract.
- The repository currently also returns latest run per target and maximum last-success across groups. Those target-wide summaries can conceal failure in one collection group when another group succeeds.
- `backend/src/orapulse/schemas/overview.py` now requires `collection_groups` on each target and defines per-group run/schedule fields, but `OverviewResponse` still has the old `stale_after_seconds`, `total_targets`, `included_targets`, and `has_more_targets` as well as overlapping enabled-count fields.
- The overview service/API and frontend DTO/UI have not yet been reconciled with that schema/repository change. The service still uses fixed 180-second target-wide freshness and constructs the former response shape. The frontend and tests also still contain old target-level latest-run fields. Current working-tree overview behavior may fail response construction or type/tests; fix this before validation.
- A recent exact-string edit attempt in `backend/src/orapulse/repositories/overview.py` was rejected because the target text did not match; it made no source change. Read current file contents before editing.

## Most recent known verification

These checks completed **before the latest partial overview refactor** and are historical evidence only; they do not validate the present working tree:

- Focused backend metric-history/diagnostics tests: **16 passed**.
- Full backend suite: **81 passed, 1 skipped**.
- Backend Ruff lint/format checks and `ty check`: passed.
- Frontend API client continuation tests: **4 passed**.
- Full frontend suite: **17 test files, 75 tests passed**.
- Frontend typecheck: passed.
- Frontend lint: passed with three `react-refresh/only-export-components` warnings in `TimeRangeSelector.tsx`, `OverviewTargetsTable.tsx`, and `ThemeProvider.tsx`.
- Frontend production build: passed; Vite warned that the JavaScript bundle exceeded 500 kB (1,551.81 kB minified / 502.98 kB gzip).
- No backend or frontend checks have been run since the current partial overview schema/repository edits. Re-run all checks after the code is reconciled.

## Next-session work plan

### 1. Establish current state and preserve the working tree

- Run `git status --short` and inspect the latest diffs. Do not discard or reset anything.
- Read the current overview repository, schema, service, API, frontend DTO/components, and tests before making changes. Check current collection models/scheduler configuration to understand persisted per-group cadence and run state.
- Do not connect to the central schema or monitored Oracle targets. Do not run migrations, install packages, commit, or push.

### 2. Reconcile the overview contract end to end

- Pick one explicit count contract and use it consistently in schema, service, API, frontend and tests. Distinguish at least: all registered targets, enabled targets, and targets included in the bounded 64-target collector cohort. Define the `has_more` flag against the matching count. Avoid duplicative/conflicting legacy and new fields.
- Ensure status totals describe only the population actually examined. Do not append `+` to cohort status counts in a way that implies unknown targets have that status; label the cohort/cap clearly.
- Return and render collection-group outcomes independently. A success in one group must not mask a failure in another. Use persisted schedule interval/state for freshness where possible; do not assume a universal 180-second threshold. Account for scheduler jitter and collection duration, and avoid treating `interval=0` on a history query as collector cadence.
- Keep collector-worker health unavailable unless persisted worker-health data exists; do not infer it from database collection results.
- Render each overview metric’s sample time and quality. Explain partial group collection and distinguish unavailable/baseline/reset/invalid values from observed zero.
- Update backend overview tests for group-specific success/failure, partial runs, configured cadence/freshness, enabled/disabled targets, the 64-target cap, and correct count semantics. Update frontend fixtures/tests to the new contract.

### 3. Finish metric-history freshness and pagination semantics

- A fresh sample in a different wait class/tablespace must not make the selected dimension appear fresh. Calculate freshness for the selected series/dimension.
- Comparison freshness must account for every selected target, including targets with no observations; do not silently drop them from freshness calculations.
- Remove or qualify hardcoded freshness/gap thresholds if they are not based on configured collection metadata.
- Keep synthetic null/gap markers out of persisted-sample tables. Describe them as inferred visual gaps, not as persisted failed collection events or proof of outage.
- Add the missing HTTP-boundary numeric `before` timestamp rejection test if it is still absent. Confirm valid `Z` and numeric-offset inputs and strict rejection at schema and HTTP boundaries across metric history, snapshots, and tablespace history.
- Decide and enforce Top-SQL continuation sort stability. Current validation only requires an explicit continuation `sort_by`; a test currently permits changing sort between pages. Either bind the continuation to the original sort or explicitly define/test safe behavior that does not claim stable pagination across sort changes.

### 4. Update documentation after behavior is verified

Reconcile the implementation and docs with the actual completed behavior:

- `STEP_06_PROGRESS.md` — update this checkpoint and mark complete only after every gate below is met.
- `docs/metrics.md` — ranges, page limits, incomplete pagination, raw Decimal handling, Viewer/Admin access, comparison cap/palette eligibility, gap and freshness semantics, and overview/diagnostics behavior.
- `docs/implementation-plan.md` — replace completed work accurately; retain Step 06 as partial until all remaining checks and visual review are done.
- `ai-docs/README.md` — update the maintainer map only after the final file/API ownership is verified.

### 5. Run checks on the final current tree

Do not install frontend packages. Run the existing project checks from the appropriate directories, including:

```powershell
Set-Location backend
uv run pytest
uv run ruff check src tests
uv run ruff format --check src tests
uv run ty check

Set-Location ..
 npm --prefix frontend test
 npm --prefix frontend run typecheck
 npm --prefix frontend run lint
 npm --prefix frontend run build
 git diff --check
```

Capture and report actual results, including skipped tests, lint warnings, and build warnings. Fix regressions and rerun affected checks; the historical results above are not substitutes.

### 6. Complete visual-review gates

- Run the dataviz skill’s prescribed palette validator with `--pairs all` on the actual chart surfaces, after confirming the palette has not changed:
  - Light: `#2a78d6,#eda100,#e87ba4` on `#ffffff`
  - Dark: `#3987e5,#c98500,#d55181` on `#12151d`
- Perform authenticated desktop and phone-width visual inspection of the rendered dashboard/charts if the approved environment makes that possible. Earlier browser review only reached sign-in without an authenticated API/session. Do not claim visual inspection unless it actually happens. Record any access blocker and leave the gate open if inspection cannot be performed.

## Step 06 completion gate

Do not mark Step 06 complete or proceed to Step 07 until the overview contract is coherent, relevant chart/freshness and pagination issues are fixed, docs match verified behavior, full current-tree checks pass, palette validation is recorded, and authenticated desktop/phone visual review is complete or its blocker is explicitly escalated to the user. Live database/deployment validation remains out of scope without explicit authorization.

## Working-tree snapshot at the start of this continuation

The following snapshot was supplied at session start; it may be stale when this file is next read. Preserve changes and re-check with `git status --short`.

**Modified:** `backend/pyproject.toml`; `backend/src/orapulse/api/metrics.py`; `backend/src/orapulse/core/time.py`; `backend/src/orapulse/main.py`; `backend/src/orapulse/schemas/metrics.py`; `backend/tests/test_metric_history.py`; `docs/implementation-plan.md`; `docs/metrics.md`; `frontend/src/api/client.test.ts`; `frontend/src/api/client.ts`; `frontend/src/app/App.tsx`; `frontend/src/app/navigation.test.tsx`; `frontend/src/features/metrics/DatabaseDashboardPage.test.tsx`; `frontend/src/features/metrics/DatabaseDashboardPage.tsx`; `frontend/src/features/metrics/chartOptions.ts`; `frontend/src/features/overview/useHealth.test.tsx`; `frontend/src/pages/OverviewPage.tsx`; `frontend/src/styles/global.css`.

**Untracked:** `backend/src/orapulse/api/diagnostics.py`; `backend/src/orapulse/api/overview.py`; `backend/src/orapulse/repositories/diagnostics.py`; `backend/src/orapulse/repositories/overview.py`; `backend/src/orapulse/schemas/diagnostics.py`; `backend/src/orapulse/schemas/overview.py`; `backend/src/orapulse/services/diagnostics.py`; `backend/src/orapulse/services/overview.py`; `backend/tests/test_diagnostics_api.py`; `backend/tests/test_overview_api.py`; `frontend/src/api/errors.ts`; `frontend/src/api/overview.ts`; `frontend/src/features/metrics/OperationalInsights.tsx`; `frontend/src/features/metrics/RankedMetricChart.tsx`; `frontend/src/features/overview/OverviewTargetsTable.tsx`; `frontend/src/features/overview/useOverview.ts`; `frontend/src/pages/OverviewPage.test.tsx`.
