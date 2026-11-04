import { useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Database, HardDrive, Hourglass, ListOrdered, ShieldAlert } from 'lucide-react'
import { ApiError, api } from '../../api/client'
import type { MetricHistoryPoint, MetricHistoryResponse, MetricHistorySeries, SessionDiagnostic, TopSqlObservation, TopSqlSort } from '../../api/client'
import { StatusState } from '../../components/StatusState'
import { SortableTable } from '../../components/SortableTable'
import type { TableColumn } from '../../components/SortableTable'
import { useAuth } from '../auth/useAuth'
import type { ChartTheme, ChartPoint, LineChartSeries } from './chartOptions'
import { buildLineChartOption, formatLocalTimestamp, formatMetricValue, metricSeriesFromHistory, CHART_PALETTES } from './chartOptions'
import { HistoryPageLimitError, HistoryPaginationError, latestPoint } from './metricHistory'
import { MetricHistoryChart } from './MetricHistoryChart'
import { RankedMetricChart } from './RankedMetricChart'
import { useMetricHistoryQueries } from './useMetricHistory'

const STALE_INTERVAL_MULTIPLIER = 2
const STALE_MARGIN_SECONDS = 10
const SESSION_PAGE_SIZE = 25
const TOP_SQL_PAGE_SIZE = 25

const TOP_SQL_OPTIONS: { key: TopSqlSort; label: string; unit: string }[] = [
  { key: 'elapsed_time_us', label: 'Elapsed time rate', unit: 'microseconds_per_second' },
  { key: 'cpu_time_us', label: 'CPU time rate', unit: 'microseconds_per_second' },
  { key: 'buffer_gets', label: 'Buffer-get rate', unit: 'count_per_second' },
  { key: 'executions', label: 'Execution rate', unit: 'count_per_second' },
]

interface InsightProps {
  databaseId: string
  primaryName: string
  from: string
  to: string
  durationMilliseconds: number
  theme: ChartTheme
}

interface SnapshotRow {
  id: string
  label: string
  value: number | null
  unit: string
  sampledAt: string | null
  quality: string
  detail: string
}

interface TablespaceCurrentRow {
  id: string
  tablespace: string
  usedBytes: number | null
  capacityBytes: number | null
  usedPercent: number | null
  sampledAt: string | null
  quality: string
}

interface TemporaryCurrentRow {
  id: string
  tablespace: string
  usedBytes: number | null
  sampledAt: string | null
  quality: string
}

const TABLESPACE_COLUMNS: TableColumn<TablespaceCurrentRow>[] = [
  { id: 'tablespace', header: 'Tablespace', render: (row) => row.tablespace, sortValue: (row) => row.tablespace },
  { id: 'usedPercent', header: 'Used', render: (row) => row.usedPercent === null ? 'Unavailable' : `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(row.usedPercent)}%`, sortValue: (row) => row.usedPercent },
  { id: 'usedBytes', header: 'Used space', render: (row) => formatMetricValue(row.usedBytes, 'bytes'), sortValue: (row) => row.usedBytes },
  { id: 'capacityBytes', header: 'Capacity', render: (row) => formatMetricValue(row.capacityBytes, 'bytes'), sortValue: (row) => row.capacityBytes },
  { id: 'sampledAt', header: 'Sample time', render: (row) => row.sampledAt ? `${formatLocalTimestamp(row.sampledAt, 6 * 60 * 60_000)} local` : 'Unavailable', sortValue: (row) => row.sampledAt ? Date.parse(row.sampledAt) : null },
  { id: 'quality', header: 'Quality', render: (row) => row.quality, sortValue: (row) => row.quality },
]

const TEMPORARY_COLUMNS: TableColumn<TemporaryCurrentRow>[] = [
  { id: 'tablespace', header: 'Temporary tablespace', render: (row) => row.tablespace, sortValue: (row) => row.tablespace },
  { id: 'usedBytes', header: 'Observed used space', render: (row) => formatMetricValue(row.usedBytes, 'bytes'), sortValue: (row) => row.usedBytes },
  { id: 'sampledAt', header: 'Sample time', render: (row) => row.sampledAt ? `${formatLocalTimestamp(row.sampledAt, 6 * 60 * 60_000)} local` : 'Unavailable', sortValue: (row) => row.sampledAt ? Date.parse(row.sampledAt) : null },
  { id: 'quality', header: 'Quality', render: (row) => row.quality, sortValue: (row) => row.quality },
]

const SESSION_COLUMNS: TableColumn<SessionDiagnostic>[] = [
  { id: 'sid', header: 'SID', render: (row) => row.sid, sortValue: (row) => row.sid },
  { id: 'username', header: 'Username', render: (row) => row.username ?? 'Unavailable', sortValue: (row) => row.username },
  { id: 'status', header: 'Status', render: (row) => row.status ?? 'Unavailable', sortValue: (row) => row.status },
  { id: 'event', header: 'Wait event', render: (row) => row.event ?? 'Unavailable', sortValue: (row) => row.event },
  { id: 'waitClass', header: 'Wait class', render: (row) => row.wait_class ?? 'Unavailable', sortValue: (row) => row.wait_class },
  { id: 'secondsInWait', header: 'Seconds waiting', render: (row) => row.seconds_in_wait ?? 'Unavailable', sortValue: (row) => row.seconds_in_wait },
  { id: 'blocker', header: 'Blocking SID', render: (row) => row.blocking_session ?? '—', sortValue: (row) => row.blocking_session },
  { id: 'sqlId', header: 'SQL ID', render: (row) => row.sql_id ?? 'Unavailable', sortValue: (row) => row.sql_id },
]

function latestTime(series: readonly MetricHistorySeries[]): string | null {
  let newest: string | null = null
  for (const item of series) {
    for (const point of item.points) {
      if (newest === null || Date.parse(point.sampled_at) > Date.parse(newest)) newest = point.sampled_at
    }
  }
  return newest
}

interface SeriesFreshness {
  time: string | null
  staleAfterMs: number | null
  stale: boolean
}

function staleAfterMilliseconds(expectedIntervalSeconds: number): number {
  return (STALE_INTERVAL_MULTIPLIER * expectedIntervalSeconds + STALE_MARGIN_SECONDS) * 1_000
}

function seriesFreshness(series: readonly MetricHistorySeries[], now: number): SeriesFreshness {
  let staleAfterMs: number | null = null
  for (const item of series) {
    const threshold = staleAfterMilliseconds(item.expected_interval_seconds)
    staleAfterMs = staleAfterMs === null ? threshold : Math.min(staleAfterMs, threshold)
  }
  const time = latestTime(series)
  return {
    time,
    staleAfterMs,
    stale: time !== null && staleAfterMs !== null && now - Date.parse(time) > staleAfterMs,
  }
}

function pointAt(series: MetricHistorySeries | undefined, sampledAt: string): MetricHistoryPoint | null {
  if (!series) return null
  let selected: MetricHistoryPoint | null = null
  for (const point of series.points) {
    if (point.sampled_at === sampledAt && (!selected || Date.parse(point.sampled_at) >= Date.parse(selected.sampled_at))) {
      selected = point
    }
  }
  return selected
}

function metricSeries(response: MetricHistoryResponse | undefined, key: string): MetricHistorySeries[] {
  return response?.series.filter((series) => series.key === key && series.dimension !== null) ?? []
}

function statusForError(error: unknown): { title: string; description: string } {
  if (error instanceof HistoryPageLimitError || error instanceof HistoryPaginationError) {
    return { title: 'Complete history is unavailable', description: error.message }
  }
  if (error instanceof ApiError && error.status === 403) {
    return { title: 'This view is not authorized', description: 'The current role cannot read this persisted diagnostic snapshot.' }
  }
  if (error instanceof ApiError && error.status === 404) {
    return { title: 'Database data was not found', description: 'The selected database is not available to this session.' }
  }
  if (error instanceof ApiError && error.status === 422) {
    return { title: 'History request was rejected', description: 'The API rejected this bounded history request. Choose a shorter range or retry.' }
  }
  return { title: 'Persisted data is unavailable', description: 'Could not read this complete persisted view from the OraPulse API. Retry the request.' }
}

const CAPABILITY_STATUS_DESCRIPTIONS: Record<string, string> = {
  insufficient_privileges: 'The monitoring identity was denied a privilege required by this fixed source.',
  unsupported_version: 'The monitored Oracle version does not support this fixed source statement.',
  view_unavailable: 'The fixed source view or one of its required columns is unavailable on the target.',
  connection_failed: 'The collector could not reach this target while running this collection group.',
  unavailable: 'The collector reported this fixed source as unavailable.',
}

function capabilityNotice(
  status: string | null | undefined,
  errorCategory: string | null | undefined,
): { title: string; description: string } | null {
  if (!status || status === 'available') return null
  const description = CAPABILITY_STATUS_DESCRIPTIONS[status] ?? 'The collector reported this fixed source as unavailable.'
  return {
    title: `Collector capability: ${status.replaceAll('_', ' ')}`,
    description: `${description}${errorCategory && errorCategory !== status ? ` Recorded category: ${errorCategory.replaceAll('_', ' ')}.` : ''} Any rows shown are from an earlier successful capture.`,
  }
}

function withCollectionGapMarkers(series: LineChartSeries, intervalSeconds: number | null | undefined): LineChartSeries {
  const ordered = [...series.points].sort((left, right) => Date.parse(left.sampledAt) - Date.parse(right.sampledAt))
  if (ordered.length < 2 || intervalSeconds === null || intervalSeconds === undefined) return { ...series, points: ordered }
  const points: ChartPoint[] = []
  const gapThresholdMs = intervalSeconds * 2.5 * 1_000
  for (const [index, point] of ordered.entries()) {
    const previous = ordered[index - 1]
    if (previous && Date.parse(point.sampledAt) - Date.parse(previous.sampledAt) > gapThresholdMs) {
      const breakAt = Date.parse(previous.sampledAt) + intervalSeconds * 1_000
      if (breakAt < Date.parse(point.sampledAt)) points.push({ sampledAt: new Date(breakAt).toISOString(), value: null })
    }
    points.push(point)
  }
  return { ...series, points }
}

function currentMetricRows(
  history: MetricHistoryResponse | undefined,
  usedKey: string,
  capacityKey: string,
): TablespaceCurrentRow[] {
  const used = metricSeries(history, usedKey)
  const capacity = metricSeries(history, capacityKey)
  const dimensions = [...new Set([...used, ...capacity].map((item) => item.dimension).filter((item): item is string => item !== null))].sort()
  return dimensions.map((tablespace) => {
    const usedSeries = used.find((item) => item.dimension === tablespace)
    const capacitySeries = capacity.find((item) => item.dimension === tablespace)
    const usedPoint = usedSeries ? latestPoint(usedSeries.points) : null
    const capacityPoint = capacitySeries ? latestPoint(capacitySeries.points) : null
    const usedValue = usedPoint?.value ?? null
    const capacityValue = capacityPoint?.value ?? null
    const pairedAtSameTime = usedPoint !== null && capacityPoint !== null
      && usedPoint.sampled_at === capacityPoint.sampled_at
    const paired = pairedAtSameTime && usedValue !== null && capacityValue !== null
      && capacityValue > 0 && usedValue >= 0
    return {
      id: tablespace,
      tablespace,
      usedBytes: usedValue,
      capacityBytes: capacityValue,
      usedPercent: paired ? (usedValue / capacityValue) * 100 : null,
      sampledAt: usedPoint?.sampled_at ?? capacityPoint?.sampled_at ?? null,
      quality: !usedPoint || !capacityPoint
        ? 'incomplete sample'
        : !pairedAtSameTime
          ? 'samples not at same time'
          : !paired
            ? 'invalid or non-positive capacity'
            : usedPoint.quality === capacityPoint.quality
              ? usedPoint.quality
              : `${usedPoint.quality} / ${capacityPoint.quality}`,
    }
  })
}

function temporaryCurrentRows(history: MetricHistoryResponse | undefined): TemporaryCurrentRow[] {
  const series = metricSeries(history, 'storage.temp_used_bytes')
  const sampledAt = latestTime(series)
  if (!sampledAt) return []
  return series.flatMap((item) => {
    if (item.dimension === null) return []
    const point = pointAt(item, sampledAt)
    return point ? [{ id: item.dimension, tablespace: item.dimension, usedBytes: point.value, sampledAt: point.sampled_at, quality: point.quality }] : []
  }).sort((left, right) => left.tablespace.localeCompare(right.tablespace))
}

function pairedTablespaceHistory(
  used: MetricHistorySeries | undefined,
  capacity: MetricHistorySeries | undefined,
  unit: 'percent' | 'bytes',
  color: string,
): LineChartSeries {
  const usedPoints = used?.points ?? []
  const capacityPoints = capacity?.points ?? []
  const pointMap = new Map<string, MetricHistoryPoint>()
  const capacityMap = new Map<string, MetricHistoryPoint>()
  for (const point of usedPoints) pointMap.set(point.sampled_at, point)
  for (const point of capacityPoints) capacityMap.set(point.sampled_at, point)
  const timestamps = [...new Set([...pointMap.keys(), ...capacityMap.keys()])].sort((left, right) => Date.parse(left) - Date.parse(right))
  const points: ChartPoint[] = timestamps.map((sampledAt) => {
    const usedPoint = pointMap.get(sampledAt)
    const capacityPoint = capacityMap.get(sampledAt)
    const value = usedPoint?.value
    const capacityValue = capacityPoint?.value
    const validPair = usedPoint !== undefined && capacityPoint !== undefined
      && value !== null && value !== undefined && capacityValue !== null && capacityValue !== undefined
      && value >= 0 && capacityValue > 0
    return {
      sampledAt,
      value: !validPair ? null : unit === 'percent' ? (value / capacityValue) * 100 : value,
    }
  })
  return { name: unit === 'percent' ? 'Used capacity' : 'Used space', unit, color, points }
}

function waitRankingRows(history: MetricHistoryResponse | undefined): SnapshotRow[] {
  const series = metricSeries(history, 'waits.time_waited')
  const sampledAt = latestTime(series)
  if (!sampledAt) return []
  return series.flatMap((item) => {
    if (item.dimension === null) return []
    const point = pointAt(item, sampledAt)
    return point ? [{
      id: item.dimension,
      label: item.dimension,
      value: point.quality === 'valid' ? point.value : null,
      unit: item.unit,
      sampledAt: point.sampled_at,
      quality: point.quality,
      detail: point.quality === 'valid' ? 'Rate per second since the prior valid sample' : 'No valid rate for this sample',
    }] : []
  })
}

function sqlRankingRows(history: MetricHistoryResponse | undefined, key: string): SnapshotRow[] {
  const series = metricSeries(history, key)
  const sampledAt = latestTime(series)
  if (!sampledAt) return []
  return series.flatMap((item) => {
    if (item.dimension === null) return []
    const point = pointAt(item, sampledAt)
    return point ? [{
      id: item.dimension,
      label: item.dimension,
      value: point.quality === 'valid' ? point.value : null,
      unit: item.unit,
      sampledAt: point.sampled_at,
      quality: point.quality,
      detail: point.quality === 'valid' ? 'Per-second rate since the prior valid sample' : 'No valid rate for this sample',
    }] : []
  })
}

interface SessionIdentity {
  sampledAt: string
  runId: string | null
  snapshotCount: number | null
}

function sessionIdentity(data: { sampled_at: string | null; run_id: string | null; snapshot_count: number | null } | undefined): SessionIdentity | null {
  return data?.sampled_at ? { sampledAt: data.sampled_at, runId: data.run_id, snapshotCount: data.snapshot_count } : null
}

function SessionDiagnostics({ databaseId }: { databaseId: string }) {
  const [page, setPage] = useState<{ offset: number; identity: SessionIdentity | null }>({ offset: 0, identity: null })
  const snapshot = useQuery({
    queryKey: ['diagnostics', databaseId, 'sessions', page],
    queryFn: ({ signal }) => api.getSessions(databaseId, {
      limit: SESSION_PAGE_SIZE,
      offset: page.offset,
      ...(page.identity ? {
        sampled_at: page.identity.sampledAt,
        ...(page.identity.runId ? { run_id: page.identity.runId } : {}),
        ...(page.identity.snapshotCount !== null ? { snapshot_count: page.identity.snapshotCount } : {}),
      } : {}),
    }, signal),
    enabled: databaseId.length > 0,
    staleTime: 10_000,
    refetchInterval: page.identity ? false : 15_000,
    retry: false,
  })
  const sampleTime = snapshot.data?.sampled_at ?? null
  const expectedIntervalSeconds = snapshot.data?.expected_interval_seconds ?? null
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 15_000)
    return () => window.clearInterval(timer)
  }, [])
  // A pinned page keeps reading the snapshot the pagination started from.
  const stale = sampleTime !== null
    && expectedIntervalSeconds !== null
    && now - Date.parse(sampleTime) > staleAfterMilliseconds(expectedIntervalSeconds)
  const snapshotRows = snapshot.data?.rows ?? []
  const blockingPairs = snapshot.data?.blocking_pairs ?? []
  const loading = snapshot.isLoading || snapshot.isPlaceholderData
  const issue = snapshot.error ? statusForError(snapshot.error) : null
  const capability = capabilityNotice(snapshot.data?.capability_status, snapshot.data?.capability_error)
  const total = snapshot.data?.row_count ?? 0
  const nextOffset = snapshot.data?.next_offset ?? null
  const goNext = () => {
    if (nextOffset === null) return
    setPage({ offset: nextOffset, identity: page.identity ?? sessionIdentity(snapshot.data) })
  }
  const goPrevious = () => {
    const previousOffset = Math.max(0, page.offset - SESSION_PAGE_SIZE)
    setPage(previousOffset === 0
      ? { offset: 0, identity: null }
      : { offset: previousOffset, identity: page.identity ?? sessionIdentity(snapshot.data) })
  }
  return <section className="metric-dashboard__section" aria-labelledby="metric-dashboard-session-detail-title">
    <header className="metric-dashboard__section-heading">
      <div><p className="eyebrow">ADMIN DIAGNOSTICS</p><h2 id="metric-dashboard-session-detail-title">Sampled sessions and blockers</h2><p>Persisted Admin-only rows for active or blocked user sessions; this bounded sample is not a complete session inventory. Serial numbers are not collected.</p></div>
      {sampleTime && <span className={`insight-freshness ${stale ? 'insight-freshness--stale' : ''}`}><span className="status-indicator" />{page.identity ? 'Pinned sample' : stale ? 'Stale sample' : 'Latest sample'} · {formatLocalTimestamp(sampleTime, 6 * 60 * 60_000)} local</span>}
    </header>
    <section className="panel metric-diagnostics-panel" aria-label="Sampled sessions and blocking details">
      {loading ? <StatusState kind="loading" title="Loading persisted session sample">Reading SQL-text-free diagnostic rows from the central store.</StatusState>
        : issue && snapshotRows.length === 0 ? <StatusState kind="error" title={issue.title} action={() => void snapshot.refetch()}>{issue.description}</StatusState>
          : snapshotRows.length === 0 ? (capability
            ? <StatusState kind="error" title={capability.title}>{capability.description}</StatusState>
            : <StatusState kind="empty" title="No sampled active or blocked sessions">The latest persisted diagnostic run contains no rows in its bounded active-or-blocked session selection.</StatusState>)
            : <>
              {capability && <StatusState kind="stale" title={capability.title}>{capability.description}</StatusState>}
              {stale && <StatusState kind="stale" title={page.identity ? 'Pinned session sample is older than the collection cadence' : 'Latest session sample is stale'}>Prior rows remain visible; the collector's session group is expected every {expectedIntervalSeconds ?? '?'} seconds on its configured cadence.</StatusState>}
              {issue && <StatusState kind="stale" title="Refresh failed; showing prior session rows">{issue.description}</StatusState>}
              <SortableTable label="Sampled session diagnostics" rows={snapshotRows} columns={SESSION_COLUMNS} rowKey={(row) => String(row.sid)} pagination="none" emptyMessage="No session rows were recorded." />
              <div className="diagnostics-pager">
                <span>{total === 0 ? 'No rows' : `${page.offset + 1}–${Math.min(page.offset + SESSION_PAGE_SIZE, total)} of ${total} rows in this snapshot`}</span>
                <div>
                  <button type="button" className="secondary-button secondary-button--small" onClick={goPrevious} disabled={page.offset === 0 || snapshot.isFetching}>Previous</button>
                  <button type="button" className="secondary-button secondary-button--small" onClick={goNext} disabled={nextOffset === null || snapshot.isFetching}>Next</button>
                  {page.identity ? <button type="button" className="text-button" onClick={() => setPage({ offset: 0, identity: null })}>Return to latest</button> : null}
                </div>
              </div>
              <p className="metric-insight__note">{snapshotRows.length} rows on this page; {total} rows in the bounded persisted snapshot. SQL text and bind values are not returned. Sorting applies to the current page only.</p>
            </>}
    </section>
    {!loading && blockingPairs.length > 0 && <section className="panel metric-diagnostics-panel" aria-label="Blocker to waiter relationships">
      <div className="panel__heading"><div><p className="eyebrow">BLOCKING RELATIONSHIPS</p><h2>Blockers and waiters in this snapshot</h2><p className="panel__subtitle">Each row is one waiter with a recorded blocking SID. Root is found by following the recorded chain within the same bounded snapshot; it is not a live lock-tree query.</p></div></div>
      <div className="target-table-wrap">
        <table className="target-table" aria-label="Blocker to waiter relationships">
          <thead><tr><th scope="col">Waiter SID</th><th scope="col">Waiter user</th><th scope="col">Waiter SQL ID</th><th scope="col">Wait (s)</th><th scope="col">Blocker SID</th><th scope="col">Blocker user</th><th scope="col">Blocker status</th><th scope="col">Root SID</th></tr></thead>
          <tbody>
            {blockingPairs.map((pair) => <tr key={`${pair.waiter_sid}:${pair.blocker_sid}`}>
              <td>{pair.waiter_sid}</td>
              <td>{pair.waiter_username ?? 'Unavailable'}</td>
              <td>{pair.waiter_sql_id ?? '—'}</td>
              <td>{pair.waiter_seconds_in_wait ?? '—'}</td>
              <td>{pair.blocker_sid}{pair.blocker_in_sample ? null : <span className="diagnostics-pair__flag"> not in sample</span>}</td>
              <td>{pair.blocker_username ?? 'Unavailable'}</td>
              <td>{pair.blocker_status ?? 'Unavailable'}</td>
              <td>{pair.root_blocker_sid}{pair.root_blocker_sid !== pair.blocker_sid ? ' (chain)' : null}</td>
            </tr>)}
          </tbody>
        </table>
      </div>
      <p className="metric-insight__note">Blocker relationships describe the recorded sample only. OraPulse does not kill sessions or resolve locks; no remediation commands are provided.</p>
    </section>}
  </section>
}

const integerFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 })

function formatSqlInteger(value: string | null): string {
  if (value === null) return 'Unavailable'
  const parsed = Number(value)
  return Number.isFinite(parsed) ? integerFormat.format(parsed) : value
}

function formatMicroseconds(value: string | null): string {
  if (value === null) return 'Unavailable'
  const parsed = Number(value)
  return Number.isFinite(parsed) ? `${integerFormat.format(parsed)} µs` : value
}

/**
 * Bounded and paginated current shared-pool statistics for one ranking.
 * The API is Admin-only; SQL text appears only when the collector was configured
 * to capture it, and is rendered as plain React text (escaped, never executed).
 */
function TopSqlDetails({ databaseId, sortBy, label }: { databaseId: string; sortBy: TopSqlSort; label: string }) {
  const [page, setPage] = useState<{ offset: number; sortToken: string | null }>({ offset: 0, sortToken: null })
  const snapshot = useQuery({
    queryKey: ['diagnostics', databaseId, 'top-sql', sortBy, page],
    queryFn: ({ signal }) => api.getTopSql(databaseId, sortBy, {
      limit: TOP_SQL_PAGE_SIZE,
      offset: page.offset,
      ...(page.sortToken ? { sort_token: page.sortToken } : {}),
    }, signal),
    enabled: databaseId.length > 0,
    staleTime: 10_000,
    refetchInterval: page.offset === 0 ? 30_000 : false,
    retry: false,
  })
  const rows = snapshot.data?.rows ?? []
  const captureEnabled = rows.some((row) => row.sql_text !== null)
  const columns: TableColumn<TopSqlObservation>[] = [
    { id: 'sqlId', header: 'SQL ID', render: (row) => <code>{row.sql_id}</code>, sortValue: (row) => row.sql_id },
    { id: 'planHash', header: 'Plan hash', render: (row) => row.plan_hash_value ? <code>{row.plan_hash_value}</code> : 'Unavailable', sortValue: (row) => row.plan_hash_value },
    { id: 'executions', header: 'Executions', render: (row) => formatSqlInteger(row.executions), sortValue: (row) => row.executions === null ? null : Number(row.executions) },
    { id: 'elapsed', header: 'Elapsed', render: (row) => formatMicroseconds(row.elapsed_time_us), sortValue: (row) => row.elapsed_time_us === null ? null : Number(row.elapsed_time_us) },
    { id: 'cpu', header: 'CPU', render: (row) => formatMicroseconds(row.cpu_time_us), sortValue: (row) => row.cpu_time_us === null ? null : Number(row.cpu_time_us) },
    { id: 'bufferGets', header: 'Buffer gets', render: (row) => formatSqlInteger(row.buffer_gets), sortValue: (row) => row.buffer_gets === null ? null : Number(row.buffer_gets) },
    ...(captureEnabled ? [{ id: 'sqlText', header: 'SQL text (bounded)', render: (row: TopSqlObservation) => row.sql_text ? <code className="top-sql__text">{row.sql_text}</code> : 'Unavailable', sortValue: (row: TopSqlObservation) => row.sql_text }] : []),
  ]
  const total = snapshot.data?.row_count ?? 0
  const nextOffset = snapshot.data?.next_offset ?? null
  const issue = snapshot.error ? statusForError(snapshot.error) : null
  const capability = capabilityNotice(snapshot.data?.capability_status, snapshot.data?.capability_error)
  return <div className="metric-insight-panel panel top-sql-details" aria-label="Top SQL snapshot details">
    <div className="panel__heading"><div><p className="eyebrow">CURRENT SHARED-POOL STATISTICS</p><h2>SQL detail · {label.toLowerCase()}</h2><p className="panel__subtitle">Periodically sampled current V$SQLSTATS counters, not AWR history. Rankings and detail rows come from the same bounded capture.</p></div></div>
    {snapshot.isLoading || snapshot.isPlaceholderData ? <StatusState kind="loading" title="Loading SQL detail">Reading the bounded persisted top-SQL rows.</StatusState>
      : issue && rows.length === 0 ? <StatusState kind="error" title={issue.title} action={() => void snapshot.refetch()}>{issue.description}</StatusState>
        : rows.length === 0 ? (capability
          ? <StatusState kind="error" title={capability.title}>{capability.description}</StatusState>
          : <StatusState kind="empty" title="No SQL rows in this sample">The latest top-SQL capture contains no eligible statements for this ranking.</StatusState>)
          : <>
            {capability && <StatusState kind="stale" title={capability.title}>{capability.description}</StatusState>}
            {issue && <StatusState kind="stale" title="Refresh failed; showing prior SQL rows">{issue.description}</StatusState>}
            <SortableTable label={`Top SQL detail by ${label}`} rows={rows} columns={columns} rowKey={(row) => row.sql_id} pagination="none" emptyMessage="No SQL rows were recorded." />
            <div className="diagnostics-pager">
              <span>{total === 0 ? 'No rows' : `${page.offset + 1}–${Math.min(page.offset + TOP_SQL_PAGE_SIZE, total)} of ${total} rows`}</span>
              <div>
                <button type="button" className="secondary-button secondary-button--small" onClick={() => setPage({ offset: Math.max(0, page.offset - TOP_SQL_PAGE_SIZE), sortToken: null })} disabled={page.offset === 0 || snapshot.isFetching}>Previous</button>
                <button type="button" className="secondary-button secondary-button--small" onClick={() => setPage({ offset: nextOffset ?? page.offset, sortToken: snapshot.data?.next_sort_token ?? null })} disabled={nextOffset === null || snapshot.isFetching}>Next</button>
              </div>
            </div>
          </>}
    <p className="metric-insight__note">
      <ListOrdered size={14} aria-hidden="true" />
      {snapshot.data?.ranking_note ?? 'Rankings are derived from the persisted capture; the candidate set is bounded.'}
      {snapshot.isSuccess && !captureEnabled ? ' SQL text and bind values are not captured; enable the collector opt-in and grant the required target privilege to show bounded text.' : ' Bounded SQL text is shown as escaped plain text when the collector captures it; bind values are never collected.'}
    </p>
  </div>
}

export function OperationalInsights({ databaseId, primaryName, from, to, durationMilliseconds, theme }: InsightProps) {
  const { user } = useAuth()
  const [selectedSqlKey, setSelectedSqlKey] = useState<TopSqlSort>('elapsed_time_us')
  const [selectedWaitClass, setSelectedWaitClass] = useState('')
  const [selectedTablespace, setSelectedTablespace] = useState('')
  const palette = CHART_PALETTES[theme]
  const selectedSqlOption = TOP_SQL_OPTIONS.find((option) => option.key === selectedSqlKey) ?? TOP_SQL_OPTIONS[0]!
  const requests = useMemo(() => [
    { databaseId, keys: ['waits.time_waited'], from, to },
    { databaseId, keys: ['storage.tablespace_used_bytes', 'storage.tablespace_capacity_bytes'], from, to },
    { databaseId, keys: ['storage.temp_used_bytes'], from, to },
    { databaseId, keys: [`top_sql.${selectedSqlKey}`], from, to },
  ], [databaseId, from, selectedSqlKey, to])
  const [waitResult, storageResult, temporaryResult, sqlResult] = useMetricHistoryQueries(requests)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000)
    return () => window.clearInterval(timer)
  }, [])

  const waitSeries = metricSeries(waitResult?.data, 'waits.time_waited')
  const waitRows = waitRankingRows(waitResult?.data)
  const waitClasses = waitSeries.map((series) => series.dimension).filter((dimension): dimension is string => dimension !== null).sort()
  const defaultWaitClass = waitRows.filter((row) => row.value !== null).sort((left, right) => (right.value ?? 0) - (left.value ?? 0))[0]?.label ?? waitClasses[0] ?? ''
  const activeWaitClass = waitClasses.includes(selectedWaitClass) ? selectedWaitClass : defaultWaitClass
  const selectedWaitSeries = waitSeries.find((series) => series.dimension === activeWaitClass)
  const waitFreshness = seriesFreshness(selectedWaitSeries ? [selectedWaitSeries] : waitSeries, now)
  const waitTrendBase = selectedWaitSeries
    ? metricSeriesFromHistory(selectedWaitSeries, activeWaitClass, palette[0] ?? '#3987e5')
    : { name: activeWaitClass || 'Wait class', unit: 'centiseconds_per_second', color: palette[0] ?? '#3987e5', points: [] }
  const waitTrend = withCollectionGapMarkers(waitTrendBase, selectedWaitSeries?.expected_interval_seconds)
  const waitOption = waitTrend.points.some((point) => point.value !== null)
    ? buildLineChartOption({ title: 'Wait time rate', description: 'One selected non-idle wait class; valid per-second rates only.', unit: 'centiseconds_per_second', series: [waitTrend], theme, durationMilliseconds })
    : null
  const waitError = waitResult?.isError ? statusForError(waitResult.error) : null

  const storageHistory = storageResult?.data
  const usedSeries = metricSeries(storageHistory, 'storage.tablespace_used_bytes')
  const capacitySeries = metricSeries(storageHistory, 'storage.tablespace_capacity_bytes')
  const tablespaceNames = [...new Set([...usedSeries, ...capacitySeries].map((series) => series.dimension).filter((dimension): dimension is string => dimension !== null))].sort()
  const activeTablespace = tablespaceNames.includes(selectedTablespace) ? selectedTablespace : tablespaceNames[0] ?? ''
  const selectedUsed = usedSeries.find((series) => series.dimension === activeTablespace)
  const selectedCapacity = capacitySeries.find((series) => series.dimension === activeTablespace)
  const storageColor = palette[0] ?? '#3987e5'
  const storageIntervalSeconds = (selectedUsed ?? selectedCapacity)?.expected_interval_seconds
  const utilizationSeries = withCollectionGapMarkers(pairedTablespaceHistory(selectedUsed, selectedCapacity, 'percent', storageColor), storageIntervalSeconds)
  const usedHistorySeries = withCollectionGapMarkers(pairedTablespaceHistory(selectedUsed, selectedCapacity, 'bytes', storageColor), storageIntervalSeconds)
  const storageFreshness = seriesFreshness(
    [selectedUsed, selectedCapacity].filter((series): series is MetricHistorySeries => series !== undefined),
    now,
  )
  const storageError = storageResult?.isError ? statusForError(storageResult.error) : null
  const tablespaceRows = currentMetricRows(storageHistory, 'storage.tablespace_used_bytes', 'storage.tablespace_capacity_bytes')

  const temporaryHistory = temporaryResult?.data
  const temporarySeries = metricSeries(temporaryHistory, 'storage.temp_used_bytes')
  const temporaryFreshness = seriesFreshness(temporarySeries, now)
  const temporaryError = temporaryResult?.isError ? statusForError(temporaryResult.error) : null
  const temporaryRows = temporaryCurrentRows(temporaryHistory)

  const sqlHistory = sqlResult?.data
  const selectedSqlMetricKey = `top_sql.${selectedSqlKey}`
  const sqlSeries = metricSeries(sqlHistory, selectedSqlMetricKey)
  const sqlFreshness = seriesFreshness(sqlSeries, now)
  const sqlError = sqlResult?.isError ? statusForError(sqlResult.error) : null
  const sqlRows = sqlRankingRows(sqlHistory, selectedSqlMetricKey)

  const retry = (result: typeof waitResult) => () => { if (result) void result.refetch() }
  const selectedSqlUnit = selectedSqlOption.unit
  const tableCaption = `Latest same-timestamp used/capacity observations for ${primaryName}; percentages are computed only when both gauges are present and capacity is positive.`

  return <>
    <section className="metric-dashboard__section" aria-labelledby="metric-dashboard-waits-title">
      <header className="metric-dashboard__section-heading">
        <div><p className="eyebrow">WAIT CLASSES</p><h2 id="metric-dashboard-waits-title">Wait pressure</h2><p>Non-idle wait classes, not individual wait events. The collector captures at most 20 classes ordered by cumulative wait time; rankings are only within that captured set.</p></div>
        {waitClasses.length > 0 && <label className="metric-dashboard__workload-select"><span>Trend wait class</span><select aria-label="Trend wait class" value={activeWaitClass} onChange={(event) => setSelectedWaitClass(event.target.value)}>{waitClasses.map((waitClass) => <option key={waitClass} value={waitClass}>{waitClass}</option>)}</select></label>}
      </header>
      <div className="metric-dashboard__charts metric-dashboard__charts--two">
        <RankedMetricChart
          title="Latest wait-time rates by class"
          subtitle="Centiseconds per second, derived from valid counter deltas since the preceding successful sample. Missing or invalid rates remain unavailable."
          rows={waitRows}
          unit="centiseconds_per_second"
          theme={theme}
          durationMilliseconds={durationMilliseconds}
          loading={waitResult?.isLoading === true || waitResult?.isPlaceholderData === true}
          refreshing={waitResult?.isFetching === true}
          error={waitError}
          stale={waitFreshness.stale}
          freshnessTime={waitFreshness.time}
          {...(waitFreshness.staleAfterMs !== null ? { freshnessStaleAfterMs: waitFreshness.staleAfterMs } : {})}
          onRetry={retry(waitResult)}
        />
        <MetricHistoryChart
          title="Selected wait-class trend"
          subtitle={`Persisted wait-time rate for ${activeWaitClass || 'the selected class'}; collection gaps over about two configured intervals are marked as breaks.`}
          option={waitOption}
          series={waitTrend.points.length > 0 ? [waitTrend] : []}
          theme={theme}
          loading={waitResult?.isLoading === true || waitResult?.isPlaceholderData === true}
          refreshing={waitResult?.isFetching === true}
          error={waitError}
          stale={waitFreshness.stale}
          freshnessTime={waitFreshness.time}
          {...(waitFreshness.staleAfterMs !== null ? { freshnessStaleAfterMs: waitFreshness.staleAfterMs } : {})}
          durationMilliseconds={durationMilliseconds}
          onRetry={retry(waitResult)}
        />
      </div>
      <p className="metric-insight__note"><Hourglass size={14} aria-hidden="true" /> Rates are derived counters, not raw totals; the first sample, resets, invalid intervals, and unavailable observations are not plotted as zero. Configured wait collection interval: {waitSeries[0]?.expected_interval_seconds ?? "unknown"} seconds.</p>
    </section>

    <section className="metric-dashboard__section" aria-labelledby="metric-dashboard-storage-title">
      <header className="metric-dashboard__section-heading">
        <div><p className="eyebrow">STORAGE</p><h2 id="metric-dashboard-storage-title">Tablespace capacity and temporary use</h2><p>Percentages pair used and capacity gauges at the same sample time; byte history is a separate chart with no dual axis.</p></div>
        {tablespaceNames.length > 0 && <label className="metric-dashboard__workload-select"><span>Tablespace history</span><select aria-label="Tablespace history" value={activeTablespace} onChange={(event) => setSelectedTablespace(event.target.value)}>{tablespaceNames.map((tablespace) => <option key={tablespace} value={tablespace}>{tablespace}</option>)}</select></label>}
      </header>
      <div className="metric-dashboard__charts metric-dashboard__charts--two">
        <section className="panel metric-insight-panel" aria-label="Latest tablespace usage">
          <div className="panel__heading"><div><p className="eyebrow">CURRENT OBSERVATIONS</p><h2>Tablespace utilization</h2><p className="panel__subtitle">{tableCaption}</p></div><HardDrive size={16} aria-hidden="true" /></div>
          {storageResult?.isLoading || storageResult?.isPlaceholderData ? <StatusState kind="loading" title="Loading tablespace history">Reading persisted used and capacity gauges.</StatusState>
            : storageError && tablespaceRows.length === 0 ? <StatusState kind="error" title={storageError.title} action={retry(storageResult)}>{storageError.description}</StatusState>
              : tablespaceRows.length === 0 ? <StatusState kind="empty" title="No tablespace samples in this range">No paired used/capacity observations are available for the selected time window.</StatusState>
                : <>
                  {storageFreshness.stale && <StatusState kind="stale" title="Latest tablespace observation is stale">Prior values remain visible; the storage group is expected every {storageIntervalSeconds ?? "unknown"} seconds on its configured cadence.</StatusState>}
                  {storageError && <StatusState kind="stale" title="Refresh failed; showing prior tablespace samples">{storageError.description}</StatusState>}
                  <SortableTable label="Tablespace utilization data" rows={tablespaceRows} columns={TABLESPACE_COLUMNS} rowKey={(row) => row.id} pageSize={10} emptyMessage="No tablespace samples are available." />
                </>}
          <p className="metric-insight__note"><Database size={14} aria-hidden="true" /> Storage collection is bounded by the collector's configured row limit. Missing gauges or non-positive capacity are unavailable, not zero.</p>
        </section>
        <MetricHistoryChart
          title={`Used space · ${activeTablespace || 'tablespace'}`}
          subtitle="Persisted tablespace used-byte observations, displayed in GiB. A rising line is not a forecast."
          option={usedHistorySeries.points.some((point) => point.value !== null) ? buildLineChartOption({ title: 'Tablespace used space', description: 'Used bytes for one selected tablespace.', unit: 'bytes', series: [usedHistorySeries], theme, durationMilliseconds }) : null}
          series={usedHistorySeries.points.length > 0 ? [usedHistorySeries] : []}
          theme={theme}
          loading={storageResult?.isLoading === true || storageResult?.isPlaceholderData === true}
          refreshing={storageResult?.isFetching === true}
          error={storageError}
          stale={storageFreshness.stale}
          freshnessTime={storageFreshness.time}
          {...(storageFreshness.staleAfterMs !== null ? { freshnessStaleAfterMs: storageFreshness.staleAfterMs } : {})}
          durationMilliseconds={durationMilliseconds}
          onRetry={retry(storageResult)}
        />
      </div>
      <div className="metric-dashboard__charts metric-dashboard__charts--two">
        <MetricHistoryChart
          title={`Utilization history · ${activeTablespace || 'tablespace'}`}
          subtitle="Used bytes divided by same-time capacity bytes; capacity at or below zero is unavailable."
          option={utilizationSeries.points.some((point) => point.value !== null) ? buildLineChartOption({ title: 'Tablespace utilization', description: 'Utilization from paired used/capacity samples.', unit: 'percent', series: [utilizationSeries], theme, durationMilliseconds }) : null}
          series={utilizationSeries.points.length > 0 ? [utilizationSeries] : []}
          theme={theme}
          loading={storageResult?.isLoading === true || storageResult?.isPlaceholderData === true}
          refreshing={storageResult?.isFetching === true}
          error={storageError}
          stale={storageFreshness.stale}
          freshnessTime={storageFreshness.time}
          {...(storageFreshness.staleAfterMs !== null ? { freshnessStaleAfterMs: storageFreshness.staleAfterMs } : {})}
          durationMilliseconds={durationMilliseconds}
          onRetry={retry(storageResult)}
        />
        <section className="panel metric-insight-panel" aria-label="Temporary tablespace usage">
          <div className="panel__heading"><div><p className="eyebrow">TEMPORARY SPACE</p><h2>Observed temporary use</h2><p className="panel__subtitle">Temporary used bytes only. No matching temporary capacity metric exists, so utilization cannot be computed.</p></div><HardDrive size={16} aria-hidden="true" /></div>
          {temporaryResult?.isLoading || temporaryResult?.isPlaceholderData ? <StatusState kind="loading" title="Loading temporary-space observations">Reading persisted temporary used-byte samples.</StatusState>
            : temporaryError && temporaryRows.length === 0 ? <StatusState kind="error" title={temporaryError.title} action={retry(temporaryResult)}>{temporaryError.description}</StatusState>
              : temporaryRows.length === 0 ? <StatusState kind="empty" title="No temporary-space samples in this range">The source did not provide a persisted temporary used-space observation for this time window.</StatusState>
                : <>
                  {temporaryFreshness.stale && <StatusState kind="stale" title="Latest temporary-space observation is stale">Prior observations remain visible; the storage group is expected every {temporarySeries[0]?.expected_interval_seconds ?? "unknown"} seconds on its configured cadence.</StatusState>}
                  {temporaryError && <StatusState kind="stale" title="Refresh failed; showing prior temporary-space samples">{temporaryError.description}</StatusState>}
                  <SortableTable label="Temporary-space usage data" rows={temporaryRows} columns={TEMPORARY_COLUMNS} rowKey={(row) => row.id} pageSize={10} emptyMessage="No temporary-space samples are available." />
                </>}
          <p className="metric-insight__note"><ShieldAlert size={14} aria-hidden="true" /> This is bounded observed usage, not a complete temporary-space inventory or a utilization percentage.</p>
        </section>
      </div>
    </section>

    <section className="metric-dashboard__section" aria-labelledby="metric-dashboard-sql-title">
      <header className="metric-dashboard__section-heading">
        <div><p className="eyebrow">TOP SQL IDS</p><h2 id="metric-dashboard-sql-title">Observed SQL workload</h2><p>Periodically sampled current shared-pool statistics, not AWR history. Rates require valid counter deltas; SQL text and bind values are excluded unless bounded text capture is explicitly enabled.</p></div>
        <label className="metric-dashboard__workload-select"><span>Rank by rate</span><select aria-label="Top SQL metric" value={selectedSqlKey} onChange={(event) => setSelectedSqlKey(event.target.value as TopSqlSort)}>{TOP_SQL_OPTIONS.map((option) => <option key={option.key} value={option.key}>{option.label} · {option.unit === 'microseconds_per_second' ? 'µs/s' : 'count/s'}</option>)}</select></label>
      </header>
      <RankedMetricChart
        title={`SQL IDs · ${selectedSqlOption.label.toLowerCase()}`}
        subtitle={`Current valid ${selectedSqlOption.unit === 'microseconds_per_second' ? 'microseconds per second' : 'counts per second'} among SQL IDs with a sample in the newest persisted capture. The candidate set is bounded and collected by elapsed-time ranking; this is not a global ranking for alternate measures.`}
        rows={sqlRows}
        unit={selectedSqlUnit}
        theme={theme}
        durationMilliseconds={durationMilliseconds}
        loading={sqlResult?.isLoading === true || sqlResult?.isPlaceholderData === true}
        refreshing={sqlResult?.isFetching === true}
        error={sqlError}
        stale={sqlFreshness.stale}
        freshnessTime={sqlFreshness.time}
        {...(sqlFreshness.staleAfterMs !== null ? { freshnessStaleAfterMs: sqlFreshness.staleAfterMs } : {})}
        onRetry={retry(sqlResult)}
      />
      <p className="metric-insight__note"><ListOrdered size={14} aria-hidden="true" /> Rates are measured per second from successive cumulative V$SQLSTATS values. Only latest-snapshot SQL IDs are included; baseline/reset/unavailable rates are shown as unavailable. Configured top-SQL collection interval: {sqlSeries[0]?.expected_interval_seconds ?? "unknown"} seconds.</p>
      {user?.role === 'admin' && <TopSqlDetails key={`${databaseId}:${selectedSqlKey}`} databaseId={databaseId} sortBy={selectedSqlKey} label={selectedSqlOption.label} />}
    </section>

    {user?.role === 'admin' && <SessionDiagnostics key={databaseId} databaseId={databaseId} />}
  </>
}
