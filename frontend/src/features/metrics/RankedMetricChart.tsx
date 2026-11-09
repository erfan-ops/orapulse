import { BarChart3, Table2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import type { EChartsOption } from 'echarts-for-react'
import ReactECharts from 'echarts-for-react'
import { ChartPanel } from '../../components/ChartPanel'
import { StatusState } from '../../components/StatusState'
import { SortableTable } from '../../components/SortableTable'
import type { TableColumn } from '../../components/SortableTable'
import { formatLocalTimestamp, formatMetricValue } from './chartOptions'
import type { ChartTheme } from './chartOptions'
import { buildRankedBarOption } from './chartOptions'

export interface MetricRankingRow {
  id: string
  label: string
  value: number | null
  unit: string
  sampledAt: string | null
  quality: string
  detail: string
}

interface MetricRankingChartProps {
  title: string
  subtitle: string
  rows: readonly MetricRankingRow[]
  unit: string
  theme: ChartTheme
  color?: string | undefined
  durationMilliseconds: number
  loading: boolean
  refreshing: boolean
  error: { title: string; description: string } | null
  stale: boolean
  freshnessTime: string | null
  freshnessStaleAfterMs?: number
  onRetry: () => void
}

const TABLE_COLUMNS: TableColumn<MetricRankingRow>[] = [
  { id: 'label', header: 'Dimension', render: (row) => row.label, sortValue: (row) => row.label },
  {
    id: 'value', header: 'Latest value', render: (row) => formatMetricValue(row.value, row.unit),
    sortValue: (row) => row.value,
  },
  {
    id: 'sampledAt', header: 'Sample time',
    render: (row) => row.sampledAt ? `${formatLocalTimestamp(row.sampledAt, 6 * 60 * 60_000)} local` : 'Unavailable',
    sortValue: (row) => row.sampledAt ? Date.parse(row.sampledAt) : null,
  },
  { id: 'quality', header: 'Quality', render: (row) => row.quality, sortValue: (row) => row.quality },
  { id: 'detail', header: 'Details', render: (row) => row.detail, sortValue: (row) => row.detail },
]

export function RankedMetricChart({
  title,
  subtitle,
  rows,
  unit,
  theme,
  color,
  durationMilliseconds,
  loading,
  refreshing,
  error,
  stale,
  freshnessTime,
  freshnessStaleAfterMs,
  onRetry,
}: MetricRankingChartProps) {
  const [tableVisible, setTableVisible] = useState(false)
  const orderedRows = useMemo(() => [...rows].sort((left, right) => {
    if (left.value === null) return right.value === null ? left.label.localeCompare(right.label) : 1
    if (right.value === null) return -1
    return right.value - left.value || left.label.localeCompare(right.label)
  }), [rows])
  const hasValues = orderedRows.some((row) => row.value !== null && Number.isFinite(row.value))
  const hasObservations = orderedRows.length > 0
  const chartRows = orderedRows.filter((row) => row.value !== null && Number.isFinite(row.value))
  const option: EChartsOption | null = chartRows.length > 0
    ? buildRankedBarOption({
      title,
      description: subtitle,
      unit,
      rows: chartRows.map((row) => ({ label: row.label, value: row.value ?? null })),
      theme,
      color,
    })
    : null
  const state = loading
    ? { kind: 'loading' as const, title: 'Loading persisted samples', description: 'Reading the requested metric history from the central store.' }
    : error && !hasObservations
      ? { kind: 'error' as const, title: error.title, description: error.description, onRetry }
      : stale || refreshing || error
        ? {
          kind: 'stale' as const,
          title: error ? 'Refresh failed; showing prior samples' : refreshing ? 'Refreshing persisted samples' : 'Latest sample is stale',
          description: error?.description ?? (freshnessTime
            ? `Latest observation: ${formatLocalTimestamp(freshnessTime, durationMilliseconds)} local time.`
            : 'The newest persisted observation is outside the expected collection interval.'),
        }
        : undefined
  const action = hasObservations ? <div className="metric-chart__actions">
    <button
      className="text-button metric-chart__table-link"
      type="button"
      onClick={() => setTableVisible((visible) => !visible)}
      aria-pressed={tableVisible}
    >{tableVisible ? 'Show ranked chart' : 'Show data table'}</button>
    <button
      className="icon-button metric-chart__view-toggle"
      type="button"
      aria-pressed={tableVisible}
      aria-label={tableVisible ? `Show ${title} chart` : `Show ${title} data table`}
      title={tableVisible ? 'Show chart' : 'Show data table'}
      onClick={() => setTableVisible((visible) => !visible)}
    >{tableVisible ? <BarChart3 size={15} aria-hidden="true" /> : <Table2 size={15} aria-hidden="true" />}</button>
  </div> : undefined

  return <ChartPanel title={title} subtitle={subtitle} className="metric-chart-panel" action={action} {...(state ? { state } : {})}>
    {tableVisible && hasObservations ? <div className="metric-chart__table-view" aria-label={`${title} accessible data table`}>
      <SortableTable label={`${title} data`} rows={orderedRows} columns={TABLE_COLUMNS} rowKey={(row) => row.id} pageSize={20} emptyMessage="No sample rows are available." />
    </div> : hasValues && option ? <figure className="metric-chart__figure">
      <ReactECharts
        className="chart-panel__plot metric-chart__plot metric-ranking-chart__plot"
        option={option}
        notMerge
        lazyUpdate
        autoResize
        opts={{ renderer: 'canvas' }}
        role="img"
        aria-label={`${title}. ${subtitle}`}
      />
      <figcaption className="sr-only">Ranked persisted observations; values, sample times, and quality are also available in the data table.</figcaption>
    </figure> : <StatusState kind="empty" title={hasObservations ? 'No valid values in this range' : 'No samples in this range'}>
      {hasObservations
        ? 'Samples exist, but the latest values are unavailable or counter baselines. They are not displayed as zero.'
        : 'The selected database has no persisted observations for this metric and time window.'}
    </StatusState>}
    {freshnessTime && <p className="metric-ranking-chart__freshness">Latest observation: {formatLocalTimestamp(freshnessTime, durationMilliseconds)} local time.{freshnessStaleAfterMs !== undefined ? ` Freshness threshold: ${Math.round(freshnessStaleAfterMs / 1000)} seconds.` : ''}</p>}
  </ChartPanel>
}
