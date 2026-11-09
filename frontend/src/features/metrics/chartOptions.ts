import type { MetricHistorySeries } from '../../api/client'

export type ChartTheme = 'dark' | 'light'

// Categorical slots are assigned in fixed order and never cycled. The first three are the
// active comparison slots (the UI currently caps a comparison at three targets) and pass the
// dataviz all-pairs gate on both surfaces. The remaining nine extend the palette for future
// multi-series use and pass the adjacent-pair CVD/normal-vision gates in both themes.
// Validated 2026-11-09 against light #ffffff / dark #12151d: adjacent CVD ΔE 9.2 light and
// 9.4 dark; first-three all-pairs CVD ΔE 13.0 light and 13.2 dark. Light slots 2, 3, 5, 7,
// and 9 sit below 3:1 contrast and rely on the existing legend/direct-label/table relief.
export const CHART_PALETTES: Record<ChartTheme, readonly string[]> = {
  light: [
    '#2a78d6', '#eda100', '#e87ba4', '#008300', '#dd7878', '#6250d6',
    '#1baf7a', '#eb6834', '#04a5e5', '#e34948', '#209fb5', '#9d174d',
  ],
  dark: [
    '#3987e5', '#c98500', '#d55181', '#008300', '#cf6b7a', '#9085e9',
    '#199e70', '#d95926', '#0891b2', '#e66767', '#209fb5', '#b83a5e',
  ],
}

export interface ChartPoint {
  sampledAt: string
  value: number | null
}

export interface LineChartSeries {
  name: string
  unit: string
  color: string
  points: readonly ChartPoint[]
}

export interface LineChartOptionInput {
  title: string
  description: string
  unit: string
  series: readonly LineChartSeries[]
  theme: ChartTheme
  durationMilliseconds: number
  area?: boolean
}

export class IncompatibleChartUnitsError extends Error {
  constructor() {
    super('A time-series chart cannot combine metrics with different units.')
    this.name = 'IncompatibleChartUnitsError'
  }
}

export function axisUnit(unit: string): string {
  const known: Record<string, string> = {
    percent: '%',
    sessions: 'sessions',
    bytes: 'GiB',
    bytes_per_second: 'MiB/s',
    count_per_second: 'count/s',
    centiseconds_per_second: 'cs/s',
    microseconds_per_second: 'µs/s',
  }
  return known[unit] ?? unit.replaceAll('_', ' ')
}

export function scaleForChart(value: number, unit: string): number {
  if (unit === 'bytes') return value / (1024 ** 3)
  if (unit === 'bytes_per_second') return value / (1024 ** 2)
  return value
}

export function formatMetricValue(value: number | null, unit: string): string {
  if (value === null || !Number.isFinite(value)) return 'Unavailable'
  return formatChartValue(scaleForChart(value, unit), unit)
}

function formatChartValue(value: number | null, unit: string): string {
  if (value === null || !Number.isFinite(value)) return 'Unavailable'
  const number = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value)
  return `${number} ${axisUnit(unit)}`
}

export function formatLocalTimestamp(value: string | number, durationMilliseconds: number): string {
  const timestamp = typeof value === 'number' ? value : Date.parse(value)
  if (!Number.isFinite(timestamp)) return 'Unknown time'
  return new Intl.DateTimeFormat(undefined, durationMilliseconds <= 24 * 60 * 60_000
    ? { hour: '2-digit', minute: '2-digit', second: '2-digit' }
    : { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }).format(timestamp)
}

function asTooltipParams(value: unknown): TooltipParam[] {
  if (Array.isArray(value)) return value.filter(isTooltipParam)
  return isTooltipParam(value) ? [value] : []
}

interface TooltipParam {
  axisValue?: unknown
  value?: unknown
  seriesName?: unknown
  color?: unknown
}

function isTooltipParam(value: unknown): value is TooltipParam {
  return typeof value === 'object' && value !== null
}

function tooltipValue(param: TooltipParam): number | null {
  const value = param.value
  const candidate = Array.isArray(value) ? value[1] : value
  return typeof candidate === 'number' && Number.isFinite(candidate) ? candidate : null
}

function isScaledTooltipParam(param: TooltipParam): boolean {
  return Array.isArray(param.value)
    && typeof param.value[0] === 'number'
    && typeof param.value[1] === 'number'
}

function tooltipTimestamp(param: TooltipParam): string | number | null {
  if (typeof param.axisValue === 'string' || typeof param.axisValue === 'number') return param.axisValue
  if (Array.isArray(param.value) && (typeof param.value[0] === 'number' || typeof param.value[0] === 'string')) {
    return param.value[0]
  }
  return null
}

function buildSafeTooltip(params: unknown, unit: string, durationMilliseconds: number): HTMLElement {
  const root = document.createElement('div')
  root.className = 'metric-chart-tooltip'
  const entries = asTooltipParams(params)
  const timestamp = entries[0] ? tooltipTimestamp(entries[0]) : null
  const heading = document.createElement('strong')
  heading.textContent = timestamp === null ? 'Sample time unavailable' : formatLocalTimestamp(timestamp, durationMilliseconds)
  root.append(heading)

  for (const entry of entries) {
    const row = document.createElement('div')
    row.className = 'metric-chart-tooltip__row'
    const key = document.createElement('span')
    key.className = 'metric-chart-tooltip__key'
    const marker = document.createElement('span')
    marker.className = 'metric-chart-tooltip__marker'
    marker.style.borderColor = typeof entry.color === 'string' ? entry.color : 'currentColor'
    const label = document.createElement('span')
    label.textContent = typeof entry.seriesName === 'string' ? entry.seriesName : 'Series'
    key.append(marker, label)
    const value = document.createElement('b')
    const rawValue = tooltipValue(entry)
    value.textContent = formatChartValue(
      rawValue === null ? null : isScaledTooltipParam(entry) ? rawValue : scaleForChart(rawValue, unit),
      unit,
    )
    row.append(key, value)
    root.append(row)
  }
  return root
}

function validateSeries(series: readonly LineChartSeries[], unit: string): void {
  if (series.some((item) => item.unit !== unit)) throw new IncompatibleChartUnitsError()
}

export interface RankedBarOptionInput {
  title: string
  description: string
  unit: string
  rows: readonly { label: string; value: number | null }[]
  theme: ChartTheme
  color?: string | undefined
}

export function buildRankedBarOption(input: RankedBarOptionInput) {
  const dark = input.theme === 'dark'
  const text = dark ? '#c3c2b7' : '#52514e'
  const muted = dark ? '#898781' : '#898781'
  const gridLine = dark ? '#2c2c2a' : '#e1e0d9'
  const axis = dark ? '#383835' : '#c3c2b7'
  const surface = dark ? '#12151d' : '#ffffff'
  const color = input.color ?? CHART_PALETTES[input.theme][0] ?? '#3987e5'
  const maximumLabel = input.rows.reduce((maximum, row) => Math.max(maximum, row.label.length), 0)
  const left = Math.min(190, Math.max(92, maximumLabel * 7 + 18))

  return {
    animation: false,
    backgroundColor: 'transparent',
    aria: { enabled: true },
    grid: { left, right: 20, top: 12, bottom: 38, containLabel: true },
    tooltip: {
      trigger: 'item',
      renderMode: 'html',
      confine: true,
      backgroundColor: surface,
      borderColor: dark ? '#343a49' : '#d9dbe6',
      borderWidth: 1,
      formatter: (params: unknown) => {
        const item = Array.isArray(params) ? params[0] : params
        const record = typeof item === 'object' && item !== null ? item as Record<string, unknown> : {}
        const index = typeof record.dataIndex === 'number' ? record.dataIndex : -1
        const row = input.rows[index]
        const root = document.createElement('div')
        root.className = 'metric-chart-tooltip'
        const label = document.createElement('strong')
        label.textContent = row?.label ?? 'Dimension unavailable'
        root.append(label)
        const value = document.createElement('div')
        value.className = 'metric-chart-tooltip__row'
        const formatted = row?.value === null || row?.value === undefined
          ? 'Unavailable'
          : formatMetricValue(row.value, input.unit)
        value.textContent = formatted
        root.append(value)
        return root
      },
    },
    xAxis: {
      type: 'value',
      name: axisUnit(input.unit),
      nameLocation: 'end',
      nameGap: 10,
      nameTextStyle: { color: muted, fontSize: 10 },
      axisLine: { lineStyle: { color: axis, width: 1 } },
      axisTick: { show: false },
      axisLabel: {
        color: muted,
        formatter: (value: number) => new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(value),
      },
      splitLine: { show: true, lineStyle: { color: gridLine, width: 1 } },
    },
    yAxis: {
      type: 'category',
      inverse: true,
      data: input.rows.map((row) => row.label),
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: text, width: Math.max(72, left - 20), overflow: 'truncate', hideOverlap: true },
      splitLine: { show: false },
    },
    series: [{
      name: input.title,
      type: 'bar',
      barMaxWidth: 16,
      barCategoryGap: '38%',
      itemStyle: { color, borderRadius: [0, 4, 4, 0], borderColor: surface, borderWidth: 0 },
      emphasis: { focus: 'self', itemStyle: { borderColor: surface, borderWidth: 2 } },
      data: input.rows.map((row) => row.value === null ? null : scaleForChart(row.value, input.unit)),
    }],
    graphic: [{
      type: 'text',
      left: 8,
      top: 0,
      style: { text: input.description, fill: muted, fontSize: 10 },
    }],
  }
}

export function buildLineChartOption(input: LineChartOptionInput) {
  validateSeries(input.series, input.unit)
  const dark = input.theme === 'dark'
  const text = dark ? '#c3c2b7' : '#52514e'
  const muted = dark ? '#898781' : '#898781'
  const gridLine = dark ? '#2c2c2a' : '#e1e0d9'
  const axis = dark ? '#383835' : '#c3c2b7'
  const surface = dark ? '#12151d' : '#ffffff'
  const hasLegend = input.series.length > 1
  const timestamps = input.series
    .flatMap((series) => series.points.map((point) => Date.parse(point.sampledAt)))
    .filter((value) => Number.isFinite(value))
  const singleInstant = timestamps.length > 0 && Math.min(...timestamps) === Math.max(...timestamps)
  // A lone observation gives the time axis no span; centre it in a window scaled to the request.
  const axisPadding = Math.min(Math.max(input.durationMilliseconds / 2, 60_000), 30 * 60_000)

  return {
    animation: false,
    backgroundColor: 'transparent',
    color: input.series.map((series) => series.color),
    aria: { enabled: true },
    grid: { left: 52, right: hasLegend ? 118 : singleInstant ? 56 : 20, top: hasLegend ? 42 : 30, bottom: 42, containLabel: true },
    legend: hasLegend ? {
      type: 'scroll',
      top: 2,
      left: 8,
      right: 8,
      icon: 'roundRect',
      itemWidth: 18,
      itemHeight: 3,
      textStyle: { color: text, fontSize: 11 },
      pageTextStyle: { color: muted },
    } : { show: false },
    tooltip: {
      trigger: 'axis',
      renderMode: 'html',
      confine: true,
      axisPointer: { type: 'line', snap: true, lineStyle: { color: muted, width: 1 } },
      backgroundColor: surface,
      borderColor: dark ? '#343a49' : '#d9dbe6',
      borderWidth: 1,
      padding: 0,
      formatter: (params: unknown) => buildSafeTooltip(params, input.unit, input.durationMilliseconds),
    },
    xAxis: {
      type: 'time',
      boundaryGap: false,
      ...(singleInstant ? { min: Math.min(...timestamps) - axisPadding, max: Math.max(...timestamps) + axisPadding } : {}),
      axisLine: { lineStyle: { color: axis, width: 1 } },
      axisTick: { show: false },
      axisLabel: {
        color: muted,
        hideOverlap: true,
        formatter: (value: string | number) => formatLocalTimestamp(value, input.durationMilliseconds),
      },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
      name: axisUnit(input.unit),
      nameLocation: 'end',
      nameGap: 12,
      nameTextStyle: { color: muted, fontSize: 10 },
      scale: input.unit !== 'percent',
      min: input.unit === 'percent' ? 0 : undefined,
      max: input.unit === 'percent' ? 100 : undefined,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        color: muted,
        formatter: (value: number) => new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(value),
      },
      splitLine: { show: true, lineStyle: { color: gridLine, width: 1, type: 'solid' } },
    },
    series: input.series.map((series, seriesIndex) => ({
      name: series.name,
      type: 'line',
      smooth: input.area === true,
      // A lone observation has no line segment to draw; keep its marker visible.
      showSymbol: series.points.length <= 2,
      symbol: 'circle',
      symbolSize: 8,
      connectNulls: false,
      sampling: 'none',
      lineStyle: {
        color: series.color,
        width: 2,
        cap: 'round',
        ...(input.series.length > 1 ? {
        type: (['solid', 'dashed', 'dotted'] as const)[seriesIndex % 3] ?? 'solid',
      } : {}),
      },
      itemStyle: { color: series.color, borderColor: surface, borderWidth: 2 },
      ...(input.series.length > 1 ? {
        endLabel: {
          show: true,
          formatter: '{a}',
          color: text,
          fontSize: 10,
          backgroundColor: surface,
          padding: [2, 4],
          borderRadius: 3,
          textBorderColor: surface,
          textBorderWidth: 3,
          textShadowColor: surface,
          textShadowBlur: 2,
        },
        labelLayout: { moveOverlap: 'shiftY', hideOverlap: true },
      } : {}),
      emphasis: { focus: 'series', scale: true, itemStyle: { borderColor: surface, borderWidth: 2 } },
      ...(input.area ? { areaStyle: { color: series.color, opacity: 0.1 } } : {}),
      data: series.points.map((point) => [Date.parse(point.sampledAt), point.value === null ? null : scaleForChart(point.value, input.unit)]),
    })),
  }
}

export function metricSeriesFromHistory(
  history: MetricHistorySeries,
  name: string,
  color: string,
): LineChartSeries {
  return {
    name,
    unit: history.unit,
    color,
    points: history.points.map((point) => ({ sampledAt: point.sampled_at, value: point.value === null ? null : Number(point.value) })),
  }
}
