import { Clock3, RefreshCw } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { ApiError, api } from '../../api/client'
import type { MetricHistoryPoint, MetricHistoryResponse, MetricHistorySeries } from '../../api/client'
import { MetricCard } from '../../components/MetricCard'
import { StatusState } from '../../components/StatusState'
import { TimeRangeSelector } from '../../components/TimeRangeSelector'
import type { TimeRange } from '../../components/TimeRangeSelector'
import { useAuth } from '../auth/useAuth'
import { useTheme } from '../theme/ThemeProvider'
import { CHART_PALETTES, buildLineChartOption, formatLocalTimestamp, metricSeriesFromHistory, scaleForChart } from './chartOptions'
import type { ChartTheme, LineChartSeries } from './chartOptions'
import { createStableTargetColorMap, DASHBOARD_RANGES, HistoryPageLimitError, HistoryPaginationError, historyRangeBounds, latestPoint } from './metricHistory'
import type { DashboardRange } from './metricHistory'
import { MetricHistoryChart } from './MetricHistoryChart'
import { OperationalInsights } from './OperationalInsights'
import { useMetricHistoryQueries } from './useMetricHistory'

const BASE_METRIC_KEYS = [
  'host.cpu_percent',
  'sessions.active',
  'sessions.inactive',
  'sessions.other',
  'memory.sga_bytes',
  'memory.pga_allocated_bytes',
  'memory.pga_inuse_bytes',
  'workload.logical_reads',
  'workload.physical_reads',
  'workload.redo_bytes',
  'workload.user_commits',
  'workload.user_rollbacks',
] as const

const METRIC_UNITS: Record<(typeof BASE_METRIC_KEYS)[number], string> = {
  'host.cpu_percent': 'percent',
  'sessions.active': 'sessions',
  'sessions.inactive': 'sessions',
  'sessions.other': 'sessions',
  'memory.sga_bytes': 'bytes',
  'memory.pga_allocated_bytes': 'bytes',
  'memory.pga_inuse_bytes': 'bytes',
  'workload.logical_reads': 'count_per_second',
  'workload.physical_reads': 'count_per_second',
  'workload.redo_bytes': 'bytes_per_second',
  'workload.user_commits': 'count_per_second',
  'workload.user_rollbacks': 'count_per_second',
}

const WORKLOAD_OPTIONS: { key: (typeof BASE_METRIC_KEYS)[number]; label: string }[] = [
  { key: 'workload.logical_reads', label: 'Logical reads / second' },
  { key: 'workload.physical_reads', label: 'Physical reads / second' },
  { key: 'workload.redo_bytes', label: 'Redo bytes / second' },
  { key: 'workload.user_commits', label: 'User commits / second' },
  { key: 'workload.user_rollbacks', label: 'User rollbacks / second' },
]

const STALE_INTERVAL_MULTIPLIER = 2
// Matches the scheduler margin: two missed cycles plus jitter and a small processing allowance.
const STALE_MARGIN_SECONDS = 10
const FALLBACK_STALE_AFTER_MS = 60_000

const RANGE_UNAVAILABLE_REASON = 'Longer ranges need safe full-window aggregation from the API. Only 15 minutes, 1 hour, and 6 hours are currently available.'

interface MetricSeriesModel {
  series: LineChartSeries[]
  noSampleTargets: string[]
  incompatibleUnit: boolean
}

function isDashboardRange(range: TimeRange): range is DashboardRange {
  return DASHBOARD_RANGES.some((supported) => supported === range)
}

function latestMetricSample(
  response: MetricHistoryResponse | undefined,
  key: string,
): MetricHistoryPoint | null {
  const candidates = response?.series.filter((series) => series.key === key) ?? []
  let newest: MetricHistoryPoint | null = null
  for (const series of candidates) {
    const point = latestPoint(series.points)
    if (point && (newest === null || Date.parse(point.sampled_at) > Date.parse(newest.sampled_at))) newest = point
  }
  return newest
}

function newestSampleTime(series: readonly MetricHistorySeries[]): string | null {
  let newest: string | null = null
  for (const metric of series) {
    const point = latestPoint(metric.points)
    if (point && (newest === null || Date.parse(point.sampled_at) > Date.parse(newest))) newest = point.sampled_at
  }
  return newest
}

function staleAfterMilliseconds(expectedIntervalSeconds: number): number {
  return (STALE_INTERVAL_MULTIPLIER * expectedIntervalSeconds + STALE_MARGIN_SECONDS) * 1_000
}

interface ChartFreshness {
  time: string | null
  staleAfterMs: number
  stale: boolean
}

function chartFreshness(
  responses: ReadonlyMap<string, MetricHistoryResponse | undefined>,
  targetIds: readonly string[],
  key: string,
  now: number,
): ChartFreshness {
  let oldest: string | null = null
  let staleAfterMs: number | null = null
  let missingTarget = false
  for (const targetId of targetIds) {
    const matching = responses.get(targetId)?.series.filter((series) => series.key === key) ?? []
    if (matching.length === 0) {
      missingTarget = true
      continue
    }
    for (const series of matching) {
      const threshold = staleAfterMilliseconds(series.expected_interval_seconds)
      staleAfterMs = staleAfterMs === null ? threshold : Math.min(staleAfterMs, threshold)
    }
    const sampleTime = newestSampleTime(matching)
    if (!sampleTime) {
      missingTarget = true
      continue
    }
    if (oldest === null || Date.parse(sampleTime) < Date.parse(oldest)) oldest = sampleTime
  }
  const threshold = staleAfterMs ?? FALLBACK_STALE_AFTER_MS
  return {
    time: oldest,
    staleAfterMs: threshold,
    stale: missingTarget || (oldest !== null && now - Date.parse(oldest) > threshold),
  }
}

function historyError(error: unknown): { title: string; description: string } {
  if (error instanceof HistoryPageLimitError) {
    return { title: 'History range is too dense', description: error.message }
  }
  if (error instanceof HistoryPaginationError) {
    return { title: 'History pages could not be completed', description: error.message }
  }
  if (error instanceof ApiError && error.status === 403) {
    return { title: 'History access is unavailable', description: 'This session cannot read history for the selected database.' }
  }
  if (error instanceof ApiError && error.status === 404) {
    return { title: 'Database history was not found', description: 'The selected database is not available to this session.' }
  }
  if (error instanceof ApiError && error.status === 422) {
    return { title: 'History request was rejected', description: 'The API could not accept this metric-history request. Choose a shorter range or retry.' }
  }
  return { title: 'Metric history is unavailable', description: 'Could not read complete persisted samples from the OraPulse API. Retry the request.' }
}

function metricSeriesForTarget(
  history: MetricHistoryResponse | undefined,
  targetName: string,
  key: (typeof BASE_METRIC_KEYS)[number],
  color: string,
): { series: LineChartSeries[]; hasSamples: boolean; incompatibleUnit: boolean } {
  const metricSeries = history?.series.filter((series) => series.key === key) ?? []
  const incompatibleUnit = metricSeries.some((series) => series.unit !== METRIC_UNITS[key])
  const hasSamples = metricSeries.some((series) => series.points.length > 0)
  if (metricSeries.length === 0) {
    return {
      series: [{ name: targetName, unit: METRIC_UNITS[key], color, points: [] }],
      hasSamples: false,
      incompatibleUnit: false,
    }
  }
  return {
    series: metricSeries.map((series) => metricSeriesFromHistory(
      series,
      metricSeries.length > 1 && series.dimension ? `${targetName} · ${series.dimension}` : targetName,
      color,
    )),
    hasSamples,
    incompatibleUnit,
  }
}

function MetricValueCard({
  title,
  point,
  unit,
  durationMilliseconds,
}: {
  title: string
  point: MetricHistoryPoint | null
  unit: string
  durationMilliseconds: number
}) {
  const value = point?.value ?? null
  const displayedValue = value === null || unit !== 'bytes' ? value : scaleForChart(value, unit)
  const displayedUnit = unit === 'bytes' ? 'GiB' : unit === 'percent' ? '%' : unit
  const detail = point
    ? `Observed ${formatLocalTimestamp(point.sampled_at, durationMilliseconds)} local time`
    : 'No persisted sample in this range'
  return <MetricCard title={title} value={displayedValue} unit={displayedUnit} detail={detail} />
}

export interface DatabaseDashboardPageProps {
  comparisonIds?: readonly string[]
  onDatabaseSelect?: (databaseId: string) => void
}

export function DatabaseDashboardPage({ comparisonIds = [], onDatabaseSelect }: DatabaseDashboardPageProps) {
  const { databaseId = '' } = useParams<{ databaseId: string }>()
  const { user } = useAuth()
  const { theme } = useTheme()
  const [range, setRange] = useState<DashboardRange>('1h')
  const [rangeEnd, setRangeEnd] = useState(() => Date.now())
  const [selectedWorkload, setSelectedWorkload] = useState<(typeof WORKLOAD_OPTIONS)[number]['key']>('workload.logical_reads')
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (databaseId) onDatabaseSelect?.(databaseId)
  }, [databaseId, onDatabaseSelect])

  useEffect(() => {
    const interval = window.setInterval(() => setNow(Date.now()), 30_000)
    return () => window.clearInterval(interval)
  }, [])

  const targetsQuery = useQuery({
    queryKey: ['targets'],
    queryFn: api.listTargets,
    enabled: user?.role === 'admin',
    retry: false,
    staleTime: 30_000,
  })
  const targetNames = useMemo(
    () => new Map((user?.role === 'admin' ? targetsQuery.data ?? [] : []).map((target) => [target.id, target.display_name])),
    [targetsQuery.data, user?.role],
  )
  const targetLabel = (targetId: string, index: number) => targetNames.get(targetId)
    ?? (index === 0 ? 'Selected database' : `Compared database ${index}`)

  const registryIds = useMemo(() => (targetsQuery.data ?? []).map((target) => target.id), [targetsQuery.data])
  const palette = CHART_PALETTES[theme as ChartTheme]
  const colorMap = useMemo(() => createStableTargetColorMap(registryIds, palette), [palette, registryIds])
  const comparisonPaletteReady = user?.role === 'admin' && targetsQuery.isSuccess
  const requestedTargetIds = useMemo(() => [
    ...new Set([
      databaseId,
      ...(user?.role === 'admin'
        ? comparisonIds.filter((id) => id && id !== databaseId).slice(0, 2)
        : []),
    ]),
  ].filter(Boolean), [comparisonIds, databaseId, user?.role])
  const primaryHasPaletteColor = comparisonPaletteReady && colorMap.get(databaseId) != null
  const paletteOverflow = requestedTargetIds.length > 1 && (
    !comparisonPaletteReady
    || !primaryHasPaletteColor
    || requestedTargetIds.some((id) => colorMap.get(id) === null)
  )
  const chartTargetIds = paletteOverflow ? requestedTargetIds.slice(0, 1) : requestedTargetIds
  const paletteWarning = paletteOverflow
    ? !comparisonPaletteReady
      ? 'The Admin registry is unavailable, so database comparisons cannot be identified safely. Showing only the selected database.'
      : !primaryHasPaletteColor
        ? 'The selected database is outside the validated comparison palette. Its history remains available without comparison.'
        : 'The selected comparison exceeds the validated color palette. Showing only the selected database; choose no more than two comparison targets.'
    : null
  const bounds = useMemo(() => historyRangeBounds(range, rangeEnd), [range, rangeEnd])
  const requests = useMemo(() => chartTargetIds.map((id) => ({
    databaseId: id,
    keys: BASE_METRIC_KEYS,
    from: bounds.from,
    to: bounds.to,
  })), [bounds.from, bounds.to, chartTargetIds])
  const historyResults = useMetricHistoryQueries(requests)
  const responses = useMemo(() => new Map(historyResults.map((result) => [result.databaseId, result.data])), [historyResults])
  const incompleteFailure = historyResults.find((result) => result.isError && !result.data)?.error
  const displayError = incompleteFailure ?? historyResults.find((result) => result.isError)?.error
  const hasIncompleteTarget = incompleteFailure !== undefined
  const displayedResponses = hasIncompleteTarget ? new Map<string, MetricHistoryResponse | undefined>() : responses
  const loading = historyResults.some((result) => result.isLoading || result.isPlaceholderData)
  const refreshing = historyResults.some((result) => result.isFetching)
  const refreshHistory = () => {
    const nextRangeEnd = Date.now()
    const nextBounds = historyRangeBounds(range, nextRangeEnd)
    if (nextBounds.to === bounds.to) {
      for (const result of historyResults) void result.refetch()
      return
    }
    setRangeEnd(nextRangeEnd)
  }
  const retryHistory = () => {
    for (const result of historyResults) void result.refetch()
  }
  const error = displayError === undefined ? null : historyError(displayError)
  const durationMilliseconds = range === '15m' ? 15 * 60_000 : range === '1h' ? 60 * 60_000 : 6 * 60 * 60_000
  const primaryHistory = responses.get(databaseId)
  const primaryName = targetNames.get(databaseId) ?? 'Database history'
  const firstPaletteColor = palette[0] ?? '#3987e5'
  const targetColor = (id: string) => colorMap.get(id) ?? firstPaletteColor

  const buildMetricModel = (key: (typeof BASE_METRIC_KEYS)[number]): MetricSeriesModel => {
    const series: LineChartSeries[] = []
    const noSampleTargets: string[] = []
    let incompatibleUnit = false
    for (const [index, targetId] of chartTargetIds.entries()) {
      const model = metricSeriesForTarget(
        displayedResponses.get(targetId),
        targetLabel(targetId, index),
        key,
        targetColor(targetId),
      )
      series.push(...model.series)
      if (!model.hasSamples) noSampleTargets.push(targetLabel(targetId, index))
      incompatibleUnit ||= model.incompatibleUnit
    }
    return { series, noSampleTargets, incompatibleUnit }
  }

  const latestForCard = (key: (typeof BASE_METRIC_KEYS)[number]) => latestMetricSample(primaryHistory, key)
  const makeChart = (
    key: (typeof BASE_METRIC_KEYS)[number],
    title: string,
    baseSubtitle: string,
    area = false,
  ) => {
    const model = buildMetricModel(key)
    const unit = METRIC_UNITS[key]
    const incompatibleError = model.incompatibleUnit
      ? { title: 'Metric units did not match', description: 'The API returned incompatible units for this metric. No values were plotted.' }
      : null
    const chartError = error ?? incompatibleError
    const chartSeries = chartError && (hasIncompleteTarget || incompatibleError !== null) ? [] : model.series
    const allValuesUnavailable = chartSeries.length > 0
      && chartSeries.every((item) => item.points.length > 0 && item.points.every((point) => point.value === null))
    const noSamples = model.noSampleTargets.length === chartTargetIds.length
      || chartSeries.length === 0
    const chartOption = loading || incompatibleError || noSamples || allValuesUnavailable
      ? null
      : buildLineChartOption({
        title,
        description: `${baseSubtitle} Persisted samples use local-time labels; unavailable counter observations remain gaps.`,
        unit,
        series: chartSeries,
        theme,
        durationMilliseconds,
        area,
      })
    const option = chartOption
    const freshness = chartFreshness(displayedResponses, chartTargetIds, key, now)
    const missingText = model.noSampleTargets.length > 0 && model.noSampleTargets.length < chartTargetIds.length
      ? ` No samples in this range for: ${model.noSampleTargets.join(', ')}.`
      : ''
    const comparisonText = chartTargetIds.length > 1
      ? `Comparing ${chartTargetIds.map((id, index) => targetLabel(id, index)).join(', ')}; each target keeps a stable color.`
      : `Persisted observations for ${primaryName}.`
    return <MetricHistoryChart
      key={key}
      title={title}
      subtitle={`${baseSubtitle} ${comparisonText}${missingText}${paletteWarning && chartTargetIds.length === 1 ? ` ${paletteWarning}` : ''}`}
      option={option}
      series={chartSeries}
      theme={theme}
      loading={loading}
      refreshing={refreshing}
      error={chartError}
      stale={freshness.stale}
      freshnessTime={freshness.time}
      freshnessStaleAfterMs={freshness.staleAfterMs}
      durationMilliseconds={durationMilliseconds}
      onRetry={retryHistory}
    />
  }

  if (!databaseId) {
    return <StatusState title="No database selected" kind="empty">Choose an enabled database from the Admin selector to open persisted metric history.</StatusState>
  }

  return (
    <div className="page-stack metric-dashboard">
      <header className="page-heading">
        <div>
          <p className="eyebrow page-kicker"><span className="live-dot" /> PERSISTED METRIC HISTORY</p>
          <h1>{primaryName}<span className="page-heading__period">.</span></h1>
          <p className="page-heading__description">Historical observations from the OraPulse API; this is not a live target-health check.</p>
        </div>
        <div className="page-heading__meta metric-dashboard__range-meta">
          <span className="timestamp-label"><Clock3 size={14} /> Requested window</span>
          <span className="timestamp-value">{formatLocalTimestamp(bounds.from, durationMilliseconds)} – {formatLocalTimestamp(bounds.to, durationMilliseconds)} local</span>
        </div>
      </header>

      <div className="metric-dashboard__toolbar">
        <TimeRangeSelector
          value={range}
          onChange={(nextRange) => {
            if (isDashboardRange(nextRange)) {
              setRange(nextRange)
              setRangeEnd(Date.now())
            }
          }}
          disabledRanges={['24h', '7d', '30d']}
          disabledReason={RANGE_UNAVAILABLE_REASON}
        />
        <button className="secondary-button metric-dashboard__refresh" type="button" onClick={refreshHistory} aria-label="Refresh metric history">
          <RefreshCw size={14} aria-hidden="true" /> Refresh history
        </button>
      </div>

      {paletteWarning && <div className="metric-dashboard__notice" role="status">{paletteWarning}</div>}
      <p className="metric-dashboard__scope-note">Every panel reads persisted observations for <strong>{chartTargetIds.length} selected database{chartTargetIds.length === 1 ? '' : 's'}</strong>. Status and target filtering are not applied on this detail page.</p>
      {user?.role === 'admin' && targetsQuery.isError && comparisonIds.length > 0 && (
        <div className="metric-dashboard__notice" role="status">The target registry could not confirm comparison labels. History remains identified by the selected database scope.</div>
      )}

      <section aria-label="Latest persisted observations" className="metric-dashboard__summary">
        {loading || hasIncompleteTarget
          ? ['Host CPU', 'Active sessions', 'SGA', 'PGA allocated', 'PGA in use'].map((title) => (
            <MetricCard key={title} title={title} value={null} detail={hasIncompleteTarget ? 'Complete history is unavailable' : 'Loading persisted observations'} />
          ))
          : <>
            <MetricValueCard title="Host CPU" point={latestForCard('host.cpu_percent')} unit="percent" durationMilliseconds={durationMilliseconds} />
            <MetricValueCard title="Active sessions" point={latestForCard('sessions.active')} unit="sessions" durationMilliseconds={durationMilliseconds} />
            <MetricValueCard title="SGA" point={latestForCard('memory.sga_bytes')} unit="bytes" durationMilliseconds={durationMilliseconds} />
            <MetricValueCard title="PGA allocated" point={latestForCard('memory.pga_allocated_bytes')} unit="bytes" durationMilliseconds={durationMilliseconds} />
            <MetricValueCard title="PGA in use" point={latestForCard('memory.pga_inuse_bytes')} unit="bytes" durationMilliseconds={durationMilliseconds} />
          </>}
      </section>

      <section className="metric-dashboard__section" aria-labelledby="metric-dashboard-workload-title">
        <header className="metric-dashboard__section-heading">
          <div><p className="eyebrow">HEALTH &amp; WORKLOAD</p><h2 id="metric-dashboard-workload-title">Performance history</h2><p>CPU, active sessions, and selected workload rates from persisted samples.</p></div>
          <label className="metric-dashboard__workload-select">
            <span>Workload metric</span>
            <select aria-label="Workload metric" value={selectedWorkload} onChange={(event) => setSelectedWorkload(event.target.value as typeof selectedWorkload)}>
              {WORKLOAD_OPTIONS.map((option) => <option key={option.key} value={option.key}>{option.label}</option>)}
            </select>
          </label>
        </header>
        <div className="metric-dashboard__charts metric-dashboard__charts--two">
          {makeChart('host.cpu_percent', 'CPU utilization', 'Host CPU utilization over time, percent.', true)}
          {makeChart('sessions.active', 'Active sessions', 'Observed active database sessions.')}
        </div>
        <div className="metric-dashboard__charts metric-dashboard__charts--one">
          {makeChart(selectedWorkload, WORKLOAD_OPTIONS.find((option) => option.key === selectedWorkload)?.label ?? 'Workload rate', 'Derived per-second workload rate; counter baselines and resets are shown as gaps.')}
        </div>
      </section>

      <section className="metric-dashboard__section" aria-labelledby="metric-dashboard-sessions-title">
        <header className="metric-dashboard__section-heading">
          <div><p className="eyebrow">SESSIONS</p><h2 id="metric-dashboard-sessions-title">Session state counts</h2><p>Active, inactive, and other user-session counts are sampled independently and are not a session limit.</p></div>
        </header>
        <div className="metric-dashboard__charts metric-dashboard__charts--three">
          {makeChart('sessions.active', 'Active sessions', 'Active user-session count at each collection time.')}
          {makeChart('sessions.inactive', 'Inactive sessions', 'Inactive user-session count at each collection time.')}
          {makeChart('sessions.other', 'Other session states', 'Other user-session count at each collection time.')}
        </div>
      </section>

      <section className="metric-dashboard__section" aria-labelledby="metric-dashboard-memory-title">
        <header className="metric-dashboard__section-heading">
          <div><p className="eyebrow">MEMORY</p><h2 id="metric-dashboard-memory-title">Memory history</h2><p>SGA and PGA measurements remain separate; allocated and in-use PGA are not summed.</p></div>
        </header>
        <div className="metric-dashboard__charts metric-dashboard__charts--three">
          {makeChart('memory.sga_bytes', 'SGA', 'System global area allocation, displayed in GiB.')}
          {makeChart('memory.pga_allocated_bytes', 'PGA allocated', 'Program global area allocated memory, displayed in GiB.')}
          {makeChart('memory.pga_inuse_bytes', 'PGA in use', 'Program global area in-use memory, displayed in GiB.')}
        </div>
      </section>

      <OperationalInsights
        databaseId={databaseId}
        primaryName={primaryName}
        from={bounds.from}
        to={bounds.to}
        durationMilliseconds={durationMilliseconds}
        theme={theme}
        color={targetColor(databaseId)}
      />

      <aside className="metric-dashboard__footnote" aria-label="Metric history limitations">
        <strong>History coverage</strong>
        <span>Only persisted central-store observations are shown. Fleet health and collection failures appear on the Admin overview; live target connectivity, collector-process status, and an alert lifecycle are not exposed. Wait classes, tablespace/temporary use, bounded SQL-ID rates, and Admin-only sampled sessions are included where persisted data is available. Longer history ranges remain disabled until the API can aggregate the complete window without returning partial data.</span>
      </aside>
    </div>
  )
}
