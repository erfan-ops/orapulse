import { BarChart3, Table2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import type { EChartsOption } from 'echarts-for-react'
import ReactECharts from 'echarts-for-react'
import { ChartPanel } from '../../components/ChartPanel'
import { DataFreshness } from '../../components/DataFreshness'
import { SortableTable } from '../../components/SortableTable'
import type { TableColumn } from '../../components/SortableTable'
import { formatLocalTimestamp, formatMetricValue } from './chartOptions'
import type { ChartTheme, LineChartSeries } from './chartOptions'

interface SampleRow {
  id: string
  series: string
  sampledAt: string
  value: number | null
  unit: string
}

interface MetricHistoryChartProps {
  title: string
  subtitle: string
  option: EChartsOption | null
  series: readonly LineChartSeries[]
  theme: ChartTheme
  loading: boolean
  refreshing: boolean
  error: { title: string; description: string } | null
  stale: boolean
  freshnessTime: string | null
  durationMilliseconds: number
  freshnessStaleAfterMs?: number
  onRetry: () => void
}

const TABLE_COLUMNS: TableColumn<SampleRow>[] = [
  { id: 'series', header: 'Series', render: (row) => row.series, sortValue: (row) => row.series },
  {
    id: 'sampledAt', header: 'Sample time', render: (row) => formatLocalTimestamp(row.sampledAt, 6 * 60 * 60_000),
    sortValue: (row) => Date.parse(row.sampledAt),
  },
  {
    id: 'value', header: 'Value', render: (row) => formatMetricValue(row.value, row.unit),
    sortValue: (row) => row.value,
  },
]

export function MetricHistoryChart({
  title,
  subtitle,
  option,
  series,
  loading,
  refreshing,
  error,
  stale,
  freshnessTime,
  durationMilliseconds,
  freshnessStaleAfterMs,
  onRetry,
}: MetricHistoryChartProps) {
  const [tableVisible, setTableVisible] = useState(false)
  const rows = useMemo(() => series.flatMap((item, seriesIndex) => item.points.map((point, pointIndex) => ({
    id: `${seriesIndex}:${pointIndex}:${point.sampledAt}`,
    series: item.name,
    sampledAt: point.sampledAt,
    value: point.value,
    unit: item.unit,
  }))), [series])
  const hasObservations = rows.length > 0
  const hasNumericObservations = rows.some((row) => row.value !== null && Number.isFinite(row.value))

  const state = loading
    ? { kind: 'loading' as const, title: 'Loading metric history', description: 'Reading persisted observations from the OraPulse API.' }
    : error && !hasObservations
      ? { kind: 'error' as const, title: error.title, description: error.description, onRetry }
      : !hasObservations
        ? { kind: 'empty' as const, title: 'No samples in this range', description: 'The selected target has no persisted samples for this metric and time window.' }
        : !hasNumericObservations
          ? { kind: 'empty' as const, title: 'No valid values in this range', description: 'Samples exist, but every value is unavailable or a counter baseline. Gaps are preserved; they are not shown as zero.' }
          : stale || refreshing || error
            ? {
              kind: 'stale' as const,
              title: error ? 'Refresh failed; showing prior samples' : refreshing ? 'Refreshing persisted samples' : 'Latest sample is stale',
              description: error?.description ?? (refreshing
                ? 'The previous chart remains visible while the requested time window updates.'
                : freshnessTime
                  ? `Latest observation: ${formatLocalTimestamp(freshnessTime, durationMilliseconds)} local time.`
                  : 'The newest persisted observation is outside the expected collection interval.'),
            }
            : undefined

  const action = (
    <div className="metric-chart__actions">
      {freshnessTime && <DataFreshness sourceAvailable lastSampleAt={freshnessTime} {...(freshnessStaleAfterMs !== undefined ? { staleAfterMs: freshnessStaleAfterMs } : {})} />}
      {hasObservations && (
        <>
          {!tableVisible && <button
            className="text-button metric-chart__table-link"
            type="button"
            onClick={() => setTableVisible(true)}
          >Show data table</button>}
          <button
            className="icon-button metric-chart__view-toggle"
            type="button"
            aria-pressed={tableVisible}
            aria-label={tableVisible ? `Show ${title} chart` : `Show ${title} data table`}
            title={tableVisible ? 'Show chart' : 'Show data table'}
            onClick={() => setTableVisible((visible) => !visible)}
          >
            {tableVisible ? <BarChart3 size={15} aria-hidden="true" /> : <Table2 size={15} aria-hidden="true" />}
          </button>
        </>
      )}
    </div>
  )

  return (
    <ChartPanel title={title} subtitle={subtitle} className="metric-chart-panel" action={action} {...(state ? { state } : {})}>
      {state?.kind === 'loading' || state?.kind === 'error' || state?.kind === 'empty' ? null : tableVisible ? (
        <div className="metric-chart__table-view" aria-label={`${title} accessible data table`}>
          <SortableTable label={`${title} data`} rows={rows} columns={TABLE_COLUMNS} rowKey={(row) => row.id} pageSize={20} emptyMessage="No sample rows are available." />
        </div>
      ) : option ? (
        <figure className="metric-chart__figure">
          <ReactECharts
            className="chart-panel__plot metric-chart__plot"
            option={option}
            notMerge
            lazyUpdate
            autoResize
            opts={{ renderer: 'canvas' }}
            role="img"
            aria-label={`${title}. ${subtitle}`}
          />
          <figcaption className="sr-only">
            {series.length === 1
              ? `${series[0]?.name ?? title}: ${rows.length} observations; values are also available in the data table.`
              : `${series.length} labeled series across ${rows.length} observations; select the table view for sortable values.`}
          </figcaption>
        </figure>
      ) : null}
    </ChartPanel>
  )
}
