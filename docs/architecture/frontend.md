# Frontend Architecture

## Tooling and layout

React 19 + TypeScript 5.9 + Vite 8. TypeScript runs with `strict`, `noUncheckedIndexedAccess`, and
`noImplicitOverride`. Apache ECharts is rendered through `echarts-for-react`. TanStack Query owns
server state; React Router owns navigation; the browser `fetch` client is the only HTTP transport.

```text
frontend/src/
├── app/            App shell, routes, navigation, auth redirects
├── api/            Typed fetch client, response normalization, API DTOs
├── components/     Reusable accessible panels, charts, tables, status/freshness, dialogs
├── features/
│   ├── auth/       In-memory auth context, expiry handling, role guards, redirect safety
│   ├── theme/      Dark/light theme provider (guarded localStorage preference only)
│   ├── databases/  Admin database scope/selector
│   ├── overview/   Fleet overview, health hooks, page visibility
│   ├── metrics/    Database dashboard, history hook, charts, operational insights
│   ├── alerts/     Alerts page, summary card, rule editor
│   └── targets/    Admin target registry UI
├── pages/          Overview and sign-in pages
├── styles/         Global CSS, design tokens, responsive shell
└── test/           RTL render helpers and setup
```

## Routes and shell

| Route | Access | Content |
|---|---|---|
| `/` | Authenticated | Fleet overview (Admins additionally get global database scope). |
| `/sign-in` | Public | Login; redirects back to a validated internal path. |
| `/alerts` | Authenticated | Alert filters, list/detail/history, Admin acknowledgement and per-target rule editor. |
| `/databases` | Admin | Target registry and read-only connection test. |
| `/databases/:databaseId` | Authenticated | Persisted history dashboard, diagnostics, tablespace/SQL insights. |
| `*` | Public | Not-found page. |

`App.tsx` lazy-loads the database dashboard, alerts, and Admin target pages behind `Suspense` so
ECharts and Admin forms stay out of the initial overview bundle. Route components are named exports;
the split imports map them to defaults. The shell clears selected target/comparison state and removes
cached queries whenever the principal or role changes.

## Auth and session state

`AuthProvider` keeps the authenticated user and CSRF token in memory only; nothing sensitive is
written to localStorage. On mount it calls `/api/v1/auth/me` to hydrate the session. A 401 from any
non-login/non-`me` request triggers a centralized expiry notification, which clears state and routes
the user to sign-in. `RequireAuth`/`RequireRole` guard routes; `redirect.ts` only accepts internal
paths to prevent open redirects. Logout requires the in-memory CSRF token.

The only browser storage use is the non-sensitive theme preference, guarded with try/catch because
storage can be unavailable or cleared.

## API client

`src/api/client.ts`:

- Validates `VITE_API_BASE_URL` as an HTTP(S) origin with no credentials, path, query, or fragment.
- Sends `credentials: 'include'`, `Accept: application/json`, and `X-CSRF-Token` for mutations.
- Normalizes API errors into `ApiError` with the server detail and `X-Request-ID`; validation
  messages for secret-bearing fields are replaced with `Invalid value`.
- Normalizes metric decimals at the boundary: chart values become numbers, raw counter strings stay
  strings so they are not rounded.
- Validates health and overview payload shapes before use.

For live development, the default API origin is `http://127.0.0.1:8000`; the Vite dev server runs on
`127.0.0.1:5173`. Cookies are `SameSite=Strict`, so frontend and API must be same-site (same scheme +
registrable domain; ports may differ).

## Server state and polling

`QueryClient` defaults: `staleTime` 10 s, one retry, refetch on window focus. Feature hooks add
explicit cadences:

- Health: 30 s, disabled while the page is hidden (`usePageVisibility`).
- Fleet overview: 30 s while visible.
- Alerts list/summary: 30 s; alert detail/rules have shorter stale windows.
- Metric history: paged cursor queries; the frontend caps merges at five pages / 10,000 samples and
  refuses to present partial history when the cap is exceeded.
- Registry: fetched by Admin views and the Alerts rule editor with longer stale windows.

Query keys are feature-scoped (`health`, `overview`, `targets`, `metric-history`, `diagnostics`,
`alerts`, `alert-target-rules`) so sign-out and role changes can cancel/remove them consistently.

## Charts

`MetricHistoryChart` (time series) and `RankedMetricChart` (horizontal ranking) wrap ECharts through
`ChartPanel`, which renders loading/empty/error states and keeps a stale chart visible with a warning.
Chart options live in `chartOptions.ts` and enforce:

- stable per-target palette slots that never cycle. `CHART_PALETTES` provides 12 unique slots per
  theme; the comparison UI currently uses the first three, which are validated for all-pairs CVD
  separation (the remaining nine pass adjacent-pair gates for future multi-series use and must not
  be cycled);
- local-time time axes and explicit units;
- null gaps preserved (no interpolation or zero fill);
- the selected database's stable color is reused by single-target diagnostic charts (wait trend and
  ranked waits, workload-ranked SQL, tablespace used/utilization); comparison charts use each
  target's own stable color;
- visible markers for sparse series and a padded window for a single observation;
- threshold mark lines where configured;
- responsive `autoResize` and accessible chart names.

`OperationalInsights` adds cadence-derived freshness, inferred gap markers, pinned session pages,
blocker relationships, escaped top-SQL text, and capability notices. Missing or denied capabilities
are shown as unavailable, never as empty success. SQL text is rendered as text content, never with
`dangerouslySetInnerHTML`.

## Components and design tokens

Shared components include `Panel`, `ChartPanel`, `MetricCard`, `DataFreshness`, `DatabaseStatus`,
`SeverityBadge`, `SortableTable`, `StatusState`, `TimeRangeSelector`, and `ConfirmDialog`. They are
keyboard-accessible and have explicit loading/empty/error/stale behavior.

Design tokens are CSS custom properties on `:root` and `:root[data-theme='light']` in
`styles/global.css`: background/surface/border/text scales, a restrained violet accent, semantic
green/amber/red/blue status colors, and spacing/typography tokens. Dark is the default; the light
theme redefines the same tokens. The layout is responsive down to 390 px with a collapsible sidebar
and no horizontal page scroll.

## Testing

Vitest + React Testing Library with jsdom. Tests cover auth flows/redirects, route roles, API
contract normalization, overview and dashboard states, null/sparse series, chart-safe SQL rendering,
alerts filters/ack/rules, component accessibility, and theme persistence. ECharts is mocked in tests.
See [`../../ai-docs/testing-and-commands.md`](../../ai-docs/testing-and-commands.md) for commands.
