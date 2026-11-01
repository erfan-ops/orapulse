import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { LineChartSeries } from './chartOptions'
import { MetricHistoryChart } from './MetricHistoryChart'

vi.mock('echarts-for-react', () => ({ default: (props: { role?: string; 'aria-label'?: string; autoResize?: boolean }) => <div data-testid="echarts" role={props.role} aria-label={props['aria-label']} data-auto-resize={String(props.autoResize)} /> }))

const samples: LineChartSeries[] = [{
  name: 'CPU', unit: 'percent', color: '#3987e5',
  points: [{ sampledAt: '2026-10-30T11:59:00Z', value: 0 }],
}]

function renderChart(overrides: Partial<React.ComponentProps<typeof MetricHistoryChart>> = {}) {
  const queryClient = new QueryClient()
  return render(<QueryClientProvider client={queryClient}><MetricHistoryChart
    title="CPU utilization"
    subtitle="Host CPU utilization, percent."
    option={{ series: [] }}
    series={samples}
    theme="dark"
    loading={false}
    refreshing={false}
    error={null}
    stale={false}
    freshnessTime="2026-10-30T11:59:00Z"
    durationMilliseconds={60 * 60_000}
    onRetry={() => undefined}
    {...overrides}
  /></QueryClientProvider>)
}

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('metric history chart wrapper', () => {
  it('exposes a responsive chart and a sortable table twin', () => {
    renderChart()
    expect(screen.getByRole('img', { name: /CPU utilization/ })).toHaveAttribute('data-auto-resize', 'true')
    fireEvent.click(screen.getByRole('button', { name: 'Show CPU utilization data table' }))
    expect(screen.getByRole('table', { name: 'CPU utilization data' })).toBeInTheDocument()
    expect(screen.getByRole('table')).toHaveTextContent('0 %')
  })

  it('shows a visible table alternative for every multi-series comparison chart', () => {
    renderChart({ series: [
      ...samples,
      { name: 'Database B', unit: 'percent', color: '#d95926', points: [{ sampledAt: '2026-10-30T11:59:00Z', value: 25 }] },
    ] })
    expect(screen.getByRole('img', { name: /CPU utilization/ })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Show data table' }))
    expect(screen.getByRole('table', { name: 'CPU utilization data' })).toBeInTheDocument()
    expect(screen.getByRole('table')).toHaveTextContent('Database B')
  })

  it('distinguishes no samples from observed zero and null-only history', () => {
    const { rerender } = renderChart({ series: [] })
    expect(screen.getByText('No samples in this range')).toBeInTheDocument()
    rerender(<QueryClientProvider client={new QueryClient()}><MetricHistoryChart
      title="CPU utilization" subtitle="Host CPU utilization, percent." option={null}
      series={[{ ...samples[0]!, points: [{ sampledAt: '2026-10-30T11:59:00Z', value: null }] }]}
      theme="dark" loading={false} refreshing={false} error={null} stale={false} freshnessTime="2026-10-30T11:59:00Z"
      durationMilliseconds={60 * 60_000} onRetry={() => undefined}
    /></QueryClientProvider>)
    expect(screen.getByText('No valid values in this range')).toBeInTheDocument()
  })

  it('shows an actionable range-limit error and retry control', () => {
    renderChart({
      series: [],
      option: null,
      error: { title: 'History range is too dense', description: 'Choose a shorter time range.' },
    })
    expect(screen.getByRole('alert')).toHaveTextContent('History range is too dense')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('keeps prior charts visible while a refresh fails', () => {
    renderChart({ error: { title: 'Refresh failed', description: 'Request unavailable.' } })
    expect(screen.getByRole('img', { name: /CPU utilization/ })).toBeInTheDocument()
    expect(screen.getByText('Refresh failed; showing prior samples')).toBeInTheDocument()
  })
})
