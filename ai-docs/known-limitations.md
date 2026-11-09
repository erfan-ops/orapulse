# Known Limitations

These are current, intentional boundaries. Do not document them as implemented features or silently
work around them.

## Oracle scope

- **Single instance only.** No RAC/`GV$` collection, no `INST_ID` dimensions, no RAC support claim.
- **No AWR/ASH/`DBA_HIST_*`.** No Diagnostics or Tuning Pack dependency. Historical SQL is the
  persisted `V$SQLSTATS` sample, not AWR analysis.
- **SQL text off by default.** The opt-in reads a bounded `SUBSTR` and never collects bind values.
- **Version coverage is environment-specific.** Verified in Oracle 19c with the python-oracledb thin
  driver. Other releases/grants may surface `view_unavailable`/`unsupported_version`; capability
  state explains missing data.
- **Storage/waits/memory coverage depends on grants and view behavior.** The collector does not
  reconstruct unsupported values from unrelated views.
- The central `orapulse` schema does not need target performance views. In the verified environment
  it could not query `V$INSTANCE`; that is expected.

## Collection and alerts

- **Alerts run only in the collector.** If the collector is stopped, alert state is frozen and
  freshness becomes stale. The API never starts an evaluator.
- **Startup/pause alert bursts.** Expired freshness windows can open a batch of `collection_stale`
  warnings after a pause; they resolve as collection catches up.
- **No automatic retention.** Cleanup is an explicit Admin/CSRF endpoint, one bounded batch per call;
  operators must schedule/monitor it.
- **No email/webhook delivery.** Alerts are in-app only.
- **No remediation.** No session kill, SQL cancellation, target write, or automatic action.
- **Collector process health is not exposed by the API.** The overview reports persisted collection
  state only; monitor the process externally.
- **No target-connecting diagnostic pages.** Session/SQL/tablespace views are persisted snapshots.
- **One active group per target per collector process.** Horizontal scaling requires additional
  collector processes only as lease-holding standbys, not parallel collectors for the same lease.
- **In-process login throttle.** Multiple API workers need reverse-proxy rate limiting.

## API and UI

- **Roles are coarse:** Admin and Viewer only. No per-target authorization, MFA/SSO, user-management
  UI, password reset, or audit export. Acknowledgement records an actor but there is no broad audit
  log.
- **Admin-only surfaces:** fleet overview, target registry/test, persisted diagnostics, alert
  acknowledgement/rules, and retention cleanup. Viewer can read history and alerts.
- **History window:** backend permits up to 30 days, but the database dashboard UI currently offers
  15-minute, 1-hour, and 6-hour windows. Longer ranges wait for safe complete-window aggregation.
- **Dashboard caps:** five pages / 10,000 samples per target/request; over-cap results report an error
  rather than partial history.
- **Comparison cap:** one selected database plus two comparisons; only the first three stable sorted
  target IDs have palette slots. Colors do not cycle.
- **No placeholder pages.** Unimplemented features stay absent rather than showing fake data.
- **Bundle:** the lazy ECharts dashboard chunk (~1.2 MB minified) still exceeds Vite's 500 kB warning
  threshold; the initial bundle is split and much smaller.

## Verification and deployment

- **No fresh visual review of alerts/diagnostics in Step 08.** Step 06 reviewed overview/dashboard at
  desktop/phone widths; Step 07/08 added automated coverage but no new visual pass.
- **Production TLS/reverse proxy, key rotation, and restore drills were not exercised** in the
  verified environment. They are documented, not proven.
- **No Docker/Kubernetes deployment artifacts.** The verified path is separate processes behind a
  TLS proxy.
- **Live checks do not guarantee another deployment.** Exact grants, Oracle patch level, network,
  target count, and data volume remain deployment-specific.
- **Migrations are forward-reviewed, not data-preserving on downgrade.** Back up before applying;
  downgrade safety is not promised.
- **SQLite-based tests do not prove Oracle behavior.** Oracle-dialect DDL assertions and the opt-in
  live test cover only their exercised paths.
- The alerts state in the verified central schema reflects test/smoke activity, including stale
  warnings opened when the collector was stopped; it is not a curated production baseline.

## Security/deployment responsibilities

The reverse proxy, TLS termination, host hardening, Oracle network policy, backup encryption, key
custody, and fleet-wide rate limiting are operator responsibilities. The application does not include
a distributed rate limiter, secret manager integration, or automatic key rotation.
