# Frontend Patterns

## App composition

`src/main.tsx` wraps the app in `StrictMode` → `QueryClientProvider` → `BrowserRouter` →
`ThemeProvider` → `AuthProvider` → `App`. The `QueryClient` defaults: `staleTime` 10 s, retry 1,
refetch on window focus. Do not bypass these providers or create a second client.

`src/app/App.tsx` owns the shell, sidebar/topbar, route table, auth redirects, Admin database scope,
selected/comparison state, and lazy route splitting. Keep route components as named exports and
update the lazy mappings if you rename them. `Suspense` falls back to the session-check panel.

## Auth patterns

- `features/auth/AuthProvider.tsx` keeps the principal and CSRF token in memory; it hydrates from
  `/auth/me` and exposes login/logout.
- `useAuthenticationExpiry` reacts to a centralized 401 notification from the API client and clears
  state.
- `RequireAuth`/`RequireRole` guard routes; `redirect.ts` restricts post-login redirects to internal
  paths.
- Sign-out/role changes clear selected target/comparison state and remove feature query caches.
- Never persist auth/CSRF tokens. Only the theme preference uses guarded `localStorage`.

## API client

Use `src/api/client.ts` (`api.*`) for all requests. It:

- validates `VITE_API_BASE_URL` as an origin with no credentials/path/query;
- sends `credentials: 'include'` and `X-CSRF-Token` when provided;
- maps errors to `ApiError(detail, status, requestId)` and redacts validation messages for
  secret-like fields;
- notifies auth expiry on 401 (except login/me);
- normalizes decimal history values (`value` numeric, `raw_value` lossless string) and validates
  overview/health shapes.

When adding an endpoint: add a typed method and DTOs here, a contract test in `src/api/*.test.ts`, and
consume it through a feature hook. Do not call `fetch` directly in components.

## Query patterns

Use feature hooks with explicit `queryKey`s from the established families: `health`, `overview`,
`targets`, `metric-history`, `diagnostics`, `alerts`, `alert-target-rules`. Add polling only with a
documented cadence and page-visibility awareness (`usePageVisibility`). Mutations invalidate the
affected families; do not hand-edit cached data unless you have a clear optimistic-update reason.

The history merge in `features/metrics/metricHistory.ts` caps at five pages / 10,000 samples and
refuses partial results. Preserve cursor pairing and the null/gap semantics.

## Charts

- Use `ChartPanel` for loading/empty/error/stale states.
- Use `MetricHistoryChart` for time series and `RankedMetricChart` for horizontal rankings.
- Put option construction in `chartOptions.ts`; preserve stable palette slots, units, local-time
  axes, threshold lines, accessible names, marker visibility for sparse data, and `autoResize`.
  `CHART_PALETTES` has 12 validated slots per theme; only the first three are active for the
  current three-target comparison, and the remaining slots must stay fixed-order and never cycled.
- Never fill missing values with zero. Keep nulls/gaps; a stale chart remains visible with a warning.
- SQL text and other user-controlled values render as text content only.

## Components and styling

- Reuse `components/` primitives rather than one-off panels/tables/status widgets. Keep ARIA labels,
  roles, keyboard behavior, and loading/empty/error/stale variants.
- Use CSS classes/tokens in `styles/global.css`. Dark is default (`:root`); light redefines tokens
  under `:root[data-theme='light']`. Do not add a parallel color system or heavy gradients/glass
  effects.
- Keep layout responsive at 390 px; the shell collapses the sidebar and must not overflow
  horizontally.
- `TimeRangeSelector`, `SortableTable`, and `ConfirmDialog` are shared patterns; extend them rather
  than duplicating behavior.

## Adding a page or feature

1. Add or extend API types/client methods and feature hooks.
2. Add the route and navigation/role guard in `App.tsx`; lazy-load if it pulls ECharts/Admin-only
   code.
3. Reuse components and tokens; implement loading/empty/error/stale states and accessible labels.
4. Add Vitest/RTL tests (mock ECharts and network) and update navigation/role tests.
5. Run `npm run typecheck`, `npm run lint`, `npm run test`, `npm run build`; record results.
6. Update [`../docs/architecture/frontend.md`](../docs/architecture/frontend.md) if the architecture
   or routes change.

## Testing patterns

- Tests live beside features as `*.test.ts(x)`; use `src/test/renderApp.tsx` helpers where applicable.
- Mock `echarts-for-react` as existing tests do, and assert accessible roles/labels rather than canvas
  details.
- Use `findBy*` for async/lazy content; avoid asserting implementation-specific DOM structure when a
  role/name works.
- Cover role boundaries, auth expiry, null/sparse series, error/empty/stale states, and safe SQL text
  rendering when touching those areas.
