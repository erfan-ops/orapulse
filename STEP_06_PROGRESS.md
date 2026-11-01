# Step 06 progress checkpoint

**Checkpoint date:** 2026-11-02  
**Status:** Corrective work in progress; do not treat Step 06 as complete.  
**Branch:** `main`  
**Working tree:** Contains pre-existing Step 06 changes and other modified files. Preserve all existing changes. No commits, PRs, Oracle connections, or migrations were made.

## Step 06 objective

Implement an authenticated database metric-history dashboard using persisted API data. Keep bounded pagination, supported ranges, null/counter-gap behavior, Admin-only registry discovery/comparisons, stable chart identity, and truthful messaging for API-dependent features that are not implemented.

## Progress already made

The dashboard slice and earlier initial tests exist in the working tree. During the corrective pass:

- `frontend/src/api/client.ts`
  - `MetricHistoryPoint.raw_value` accepts `number | string | null`.
  - Added a history response normalization boundary for finite Decimal JSON strings; display `value` strings convert to finite numbers, nulls remain null, malformed/non-finite values are rejected, and raw Decimal strings are preserved losslessly.
  - Last observed code (from the text supplied in the interrupted context) correctly preserves a raw decimal string without converting it to a JS number. Verify it remains this way.
- `frontend/src/api/metricHistory.test.ts`
  - Added test cases for Decimal strings, nulls, exact raw counter preservation, and rejecting `NaN` strings.
- `frontend/src/app/App.tsx`
  - Tracks authenticated principal and clears selected/comparison state and protected `targets` / `metric-history` query caches after principal or role transitions. This has not yet been covered by a shell-level transition test.
  - Shell selection path limits comparisons to two additional targets.
- `frontend/src/features/metrics/DatabaseDashboardPage.tsx`
  - Registry names are used only for Admins; Viewer comparisons are synchronously suppressed.
  - Uses stable palette mapping from all registered target IDs, with selected-only fallback if registry/colors cannot support a comparison.
  - Avoids chart option construction when units are incompatible and surfaces an error rather than throwing.
  - **Refresh was changed** to compute fresh range bounds on click; it updates `rangeEnd` if the minute bucket advances, and explicitly refetches current query results if the bucket remains the same.
  - Adds the palette limitation message in chart subtitles as well as a dashboard notice.
- `frontend/src/features/databases/DatabaseScope.tsx`
  - Comparison candidates are restricted to the first three stable registered IDs and two extra targets maximum.
  - Filters duplicate IDs, current primary, disabled IDs, and IDs outside the palette. An unsupported primary clears/disables comparisons with a status explanation. Toggle handler also enforces these rules.
- Chart / data-table code
  - Three-color chart palettes and three fixed identity slots (no cycling); line patterns, end labels, legend, and accessible table alternative are present.
  - Visible “Show data table” control available for charts with observations.
- Tests
  - Viewer direct-history route test exists and checks no Admin registry call.
  - Selector tests updated for a primary target exclusion, two comparison targets, disabled/unavailable slots, and filtering stale/duplicate/overflow state.
  - Dashboard tests added for Refresh bounds, decimal-normalized values reaching cards, incompatible units, cached Admin labels not appearing for Viewers, and unsupported-primary/palette behavior.

## Most recent verification

A focused test run was attempted with:

```powershell
npm --prefix frontend test -- src/api/metricHistory.test.ts src/features/databases/DatabaseScope.test.tsx src/features/metrics/DatabaseDashboardPage.test.tsx src/features/metrics/chartOptions.test.ts src/features/metrics/metricHistory.test.ts src/features/metrics/MetricHistoryChart.test.tsx src/app/navigation.test.tsx
```

Result at checkpoint: **6 test files passed; `DatabaseDashboardPage.test.tsx` had 2 failing tests; 41 of 43 tests passed.** The selector/API/chart/navigation focused tests were passing at that point.

Remaining failures:

1. **Refresh test fake clock setup.** The intended first bound was `2026-10-30T12:00:00.000Z`, but Vitest returned actual wall-clock time (`2026-11-01T22:23:00.000Z` at test run). The latest edit enabled `vi.useFakeTimers()` / `vi.setSystemTime(initialEnd)` inside that test, but that edit has not been rerun. Check if fake timers now freeze React Query/RTL timers; prefer a stable test setup that freezes only `Date` or use `vi.setSystemTime` consistently. Cleanup currently calls `vi.restoreAllMocks()` and `vi.unstubAllGlobals()`, but not explicitly `vi.useRealTimers()`; add safe timer cleanup if needed.
2. **Unsupported Admin primary test uses `db-d` for the unsupported primary** after an edit, while its registered targets are now `[db-d, db-a, db-b, db-c, db-d?]`? Read the actual current test: the primary was changed from `db-z` to `db-d` to try to place it outside the first three sorted IDs, but the existing “fifth” target also has `db-d`. That duplicates ID and is likely wrong. Use unique IDs and stable sorted order, e.g. registered IDs `db-a`, `db-b`, `db-c`, `db-d`, `db-z`; primary `db-z` then has no palette slot. Ensure viewer/request expectations align. Test currently has an unused `rerender` segment attempting overflow; turn this into assertions that the excess ID is not requested / that only a valid palette set is compared, or remove incomplete rerender code and add a separate clear case.
3. The same test used `getByText(/outside .../)` but the message appears both in the dashboard notice and chart subtitle; it was changed to `getAllByText`, but this wasn’t rerun after the latest test corrections.

No test command has completed successfully since the latest code/test edits. A frontend production build was then run and **passed** after three TypeScript-only test fixes: optional chaining in the chart test, typing the wire fixture as unknown-to-response in the dashboard test, and adding the missing optional `initialEnd` harness property. Build output: 2,732 modules transformed; JS bundle 1,511.53 kB minified / 494.10 kB gzip; Vite warns that a chunk exceeds 500 kB. This build pass does not verify tests or real browser rendering.

## Remaining work — next session

### A. Repair tests and finish correctness checks

1. Read the current state of:
   - `frontend/src/features/metrics/DatabaseDashboardPage.test.tsx`
   - `frontend/src/features/databases/DatabaseScope.test.tsx`
   - `frontend/src/features/metrics/DatabaseDashboardPage.tsx`
   - `frontend/src/features/databases/DatabaseScope.tsx`
   - `frontend/src/api/client.ts`
2. Repair the two dashboard test failures described above and remove any unnecessary test harness code.
3. Add a navigation/App test of Admin-to-Viewer or sign-out/session expiry with selected comparisons and warmed `targets`/history cache. Verify protected cache and comparison state are cleared and Viewer history issues only for the known primary target. App code currently uses a `useEffect` to clear the caches; verify transition ordering does not issue a Viewer comparison request before that effect.
4. Verify unit mismatch safely avoids building the chart and gives the expected per-chart error.
5. Test registry unavailable fallback, palette overflow (no color cycling or unbounded target requests), eligible comparison selection, current-primary behavior, and direct known-ID access.
6. Keep test fixtures semantically valid (unique IDs, compatible history metadata).
7. Check Refresh retains complete-range/error behavior when bounds advance and explicitly refetches when unchanged.

### B. Validate palette

Rerun the Data Visualization skill’s validator with `--pairs all` for these final palettes on their true chart surfaces, after verifying palettes have not changed:

- Light: `#2a78d6,#eda100,#e87ba4` on `#ffffff`
- Dark: `#3987e5,#c98500,#d55181` on `#12151d`

Preserve visible labels and the sortable table due to the known light-mode contrast WARNs. If the validator invocation needs file paths, consult the dataviz skill instructions already present earlier in session/context; do not replace it with a visual guess.

### C. Docs (only after code/check results are verified)

Update these files to match the verified behavior:

- `docs/metrics.md`
  - Comparison cap is **3 total targets**, selected target plus at most **2** comparisons.
  - Only first three stable sorted registered target IDs have palette slots; comparisons require enabled, palette-eligible IDs; no color cycling; unsupported primary displays alone.
  - Supported history ranges are **15m, 1h, 6h**; up to 5 pages of 2,000 raw observations per target/request; report incomplete pagination instead of partial history.
  - Viewer known-ID detail route allowed; Viewer cannot discover registry or compare; numeric Decimal values normalized for display and `raw_value` kept exact; Refresh advances relative window.
  - Keep all unimplemented API-dependent pages/features clearly marked.
- `docs/implementation-plan.md`
  - Replace Step 6 future-work statements where now implemented, but state Step 06 is **partial** and record actual verification outcomes, warnings, bundle size, and visual review limitation.
- `ai-docs/README.md`
  - Update maintainer map for dashboard route, API history normalizer, Admin comparison scope, relevant files, and verification only once tested.

### D. Full frontend verification

From repository root or equivalent:

```powershell
npm --prefix frontend test
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run build
 git diff --check
```

Run and report each result accurately. Earlier pre-corrective verification (not current-tree verification) reported 16 test files / 59 passed, typecheck passed, lint with two known `react-refresh/only-export-components` warnings (`TimeRangeSelector.tsx`, `ThemeProvider.tsx`), and build passed with Vite’s approximately 1.51 MB minified JS chunk warning. Re-run everything before citing it. `git diff --check` previously passed with LF/CRLF conversion notices.

### E. Visual review and boundaries

- Authenticated desktop/phone chart visual inspection has not been verified. Earlier browser attempt only reached sign-in because no authenticated API/session was available. Do not use a denied browser-debugging route or claim visual review.
- Do not connect to Oracle, apply migrations, commit, or create a PR.
- Preserve existing unrelated modified working-tree files, including the original Step 06 work.
- Step 06 remains explicitly partial; overview/fleet summary, longer windows, alerts/diagnostics, authenticated visual review, and deployment/live database validation remain outstanding.

## Files known modified at original checkpoint

Initial Git snapshot already had modified files:

- `docs/metrics.md`
- `frontend/src/api/client.ts`
- `frontend/src/api/metricHistory.test.ts`
- `frontend/src/app/App.tsx`
- `frontend/src/app/navigation.test.tsx`
- `frontend/src/components/TimeRangeSelector.tsx`
- `frontend/src/components/components.test.tsx`
- `frontend/src/features/databases/DatabaseScope.test.tsx`
- `frontend/src/features/databases/DatabaseScope.tsx`
- `frontend/src/styles/global.css`

Other Step 06 files may also be untracked/modified (including `DatabaseDashboardPage`, its tests, `metricHistory`, `chartOptions`, `MetricHistoryChart`, and the query hook). Confirm with `git status`; do not reset or discard anything.
