import { describe, expect, it } from 'vitest'
import { buildLineChartOption, buildRankedBarOption, CHART_PALETTES, IncompatibleChartUnitsError, metricSeriesFromHistory } from './chartOptions'
import type { LineChartSeries } from './chartOptions'
import type { MetricHistorySeries } from '../../api/client'

const cpu: LineChartSeries = {
  name: 'Host CPU',
  unit: 'percent',
  color: CHART_PALETTES.dark[0] ?? '#3987e5',
  points: [],
}

function option(series: LineChartSeries[] = [cpu]) {
  return buildLineChartOption({
    title: 'CPU utilization',
    description: 'Host CPU utilization over time.',
    unit: 'percent',
    series,
    theme: 'dark',
    durationMilliseconds: 60 * 60_000,
  })
}

describe('ECharts line option builder', () => {
  it('exposes twelve unique categorical slots per theme and preserves the active first three', () => {
    for (const theme of ['light', 'dark'] as const) {
      expect(CHART_PALETTES[theme]).toHaveLength(12)
      expect(new Set(CHART_PALETTES[theme]).size).toBe(12)
    }
    expect(CHART_PALETTES.light.slice(0, 3)).toEqual(['#2a78d6', '#eda100', '#e87ba4'])
    expect(CHART_PALETTES.dark.slice(0, 3)).toEqual(['#3987e5', '#c98500', '#d55181'])
  })

  it('uses the chosen database color for ranked bars and keeps the palette default otherwise', () => {
    const chosen = buildRankedBarOption({
      title: 'Wait time rate',
      description: 'Ranked wait classes.',
      unit: 'centiseconds_per_second',
      rows: [{ label: 'User I/O', value: 5 }],
      theme: 'dark',
      color: '#cf6b7a',
    })
    const fallback = buildRankedBarOption({
      title: 'Wait time rate',
      description: 'Ranked wait classes.',
      unit: 'centiseconds_per_second',
      rows: [{ label: 'User I/O', value: 5 }],
      theme: 'dark',
    })
    expect(chosen.series[0]?.itemStyle.color).toBe('#cf6b7a')
    expect(fallback.series[0]?.itemStyle.color).toBe(CHART_PALETTES.dark[0])
  })

  it('builds an empty safe option with a single axis and no redundant legend', () => {
    const built = option()
    expect(built.legend.show).toBe(false)
    expect(built.yAxis).toMatchObject({ type: 'value', min: 0, max: 100, name: '%' })
    expect(built.xAxis.type).toBe('time')
    expect(built.series).toHaveLength(1)
    expect(built.aria.enabled).toBe(true)
    expect(built.animation).toBe(false)
  })

  it('keeps null samples as line gaps and zero as an observed value', () => {
    const built = option([{
      ...cpu,
      points: [
        { sampledAt: '2026-10-30T12:00:00Z', value: 0 },
        { sampledAt: '2026-10-30T12:00:15Z', value: null },
        { sampledAt: '2026-10-30T12:00:30Z', value: 25 },
      ],
    }])
    expect(built.series[0]?.connectNulls).toBe(false)
    expect(built.series[0]?.data).toEqual([
      [Date.parse('2026-10-30T12:00:00Z'), 0],
      [Date.parse('2026-10-30T12:00:15Z'), null],
      [Date.parse('2026-10-30T12:00:30Z'), 25],
    ])
  })

  it('adds a legend and distinct line patterns for comparisons without creating a second y-axis', () => {
    const built = option([
      cpu,
      { ...cpu, name: 'Target B', color: CHART_PALETTES.dark[1] ?? '#d95926' },
      { ...cpu, name: 'Target C', color: CHART_PALETTES.dark[2] ?? '#d55181' },
    ])
    expect(built.legend.show).not.toBe(false)
    expect(built.legend.type).toBe('scroll')
    expect(built.series).toHaveLength(3)
    expect(built.series.map((series) => series.name)).toEqual(['Host CPU', 'Target B', 'Target C'])
    expect(built.series.map((series) => series.lineStyle.type)).toEqual(['solid', 'dashed', 'dotted'])
    expect(built.series.every((series) => series.endLabel?.show)).toBe(true)
    expect(Array.isArray(built.yAxis)).toBe(false)
  })

  it('rejects mixed units before plotting', () => {
    expect(() => option([cpu, { ...cpu, name: 'Memory', unit: 'bytes' }])).toThrow(IncompatibleChartUnitsError)
  })

  it('scales memory to GiB and preserves a single-point observation', () => {
    const bytes: MetricHistorySeries = {
      key: 'memory.sga_bytes', dimension: null, unit: 'bytes', kind: 'gauge', expected_interval_seconds: 60,
      points: [{ sampled_at: '2026-10-30T12:00:00Z', value: 2 ** 30, raw_value: 2 ** 30, unit: 'bytes', raw_unit: 'bytes', kind: 'gauge', quality: 'observed', dimension: null }],
    }
    const converted = metricSeriesFromHistory(bytes, 'SGA', CHART_PALETTES.light[0] ?? '#2a78d6')
    const built = buildLineChartOption({
      title: 'SGA', description: 'SGA allocation history.', unit: 'bytes', series: [converted],
      theme: 'light', durationMilliseconds: 15 * 60_000,
    })
    expect(built.yAxis.name).toBe('GiB')
    expect(built.series[0]?.data).toEqual([[Date.parse('2026-10-30T12:00:00Z'), 1]])
    // A lone observation needs a visible marker and a padded axis window to be readable.
    expect(built.series[0]?.showSymbol).toBe(true)
    expect(built.xAxis.min).toBe(Date.parse('2026-10-30T12:00:00Z') - 7.5 * 60_000)
    expect(built.xAxis.max).toBe(Date.parse('2026-10-30T12:00:00Z') + 7.5 * 60_000)
  })

  it('formats a scaled GiB value in the tooltip and builds safe DOM text', () => {
    const built = buildLineChartOption({
      title: 'SGA', description: 'SGA allocation history.', unit: 'bytes',
      series: [{
        name: '<img src=x onerror=alert(1)>', unit: 'bytes', color: '#3987e5',
        points: [{ sampledAt: '2026-10-30T12:00:00Z', value: 2 ** 30 }],
      }],
      theme: 'dark', durationMilliseconds: 60 * 60_000,
    })
    const tooltip = built.tooltip.formatter([{
      axisValue: Date.parse('2026-10-30T12:00:00Z'),
      seriesName: '<img src=x onerror=alert(1)>',
      value: [Date.parse('2026-10-30T12:00:00Z'), 1],
      color: '#3987e5',
    }]) as HTMLElement
    expect(tooltip.querySelector('img')).toBeNull()
    expect(tooltip.textContent).toContain('<img src=x onerror=alert(1)>')
    expect(tooltip.textContent).toContain('1 GiB')
  })
})
