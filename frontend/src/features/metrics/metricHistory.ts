import type { MetricHistoryPoint, MetricHistoryQuery, MetricHistoryResponse, MetricHistorySeries } from '../../api/client'
import { api } from '../../api/client'
import type { TimeRange } from '../../components/TimeRangeSelector'

export const HISTORY_PAGE_SIZE = 2_000
export const MAX_HISTORY_PAGES = 5

export const DASHBOARD_RANGES = ['15m', '1h', '6h'] as const satisfies readonly TimeRange[]
export type DashboardRange = (typeof DASHBOARD_RANGES)[number]

const RANGE_MILLISECONDS: Record<DashboardRange, number> = {
  '15m': 15 * 60_000,
  '1h': 60 * 60_000,
  '6h': 6 * 60 * 60_000,
}

export class HistoryPageLimitError extends Error {
  constructor() {
    super(`This range exceeds the dashboard's ${(MAX_HISTORY_PAGES * HISTORY_PAGE_SIZE).toLocaleString()}-sample safety limit. Choose a shorter time range.`)
    this.name = 'HistoryPageLimitError'
  }
}

export class HistoryPaginationError extends Error {
  constructor() {
    super('The history API returned an incomplete page cursor. Retry the request.')
    this.name = 'HistoryPaginationError'
  }
}

export function historyRangeBounds(range: DashboardRange, endAt: number): { from: string; to: string } {
  const end = Math.floor(endAt / 60_000) * 60_000
  return {
    from: new Date(end - RANGE_MILLISECONDS[range]).toISOString(),
    to: new Date(end).toISOString(),
  }
}

function seriesIdentity(series: Pick<MetricHistorySeries, 'key' | 'dimension' | 'unit' | 'kind'>): string {
  return JSON.stringify([series.key, series.dimension])
}

function sortPoints(points: MetricHistoryPoint[]): MetricHistoryPoint[] {
  return points
    .map((point, index) => ({ point, index }))
    .sort((left, right) => {
      const timeDifference = Date.parse(left.point.sampled_at) - Date.parse(right.point.sampled_at)
      return timeDifference || left.index - right.index
    })
    .map(({ point }) => point)
}

export function mergeHistoryPages(pages: readonly MetricHistoryResponse[]): MetricHistoryResponse {
  const firstPage = pages[0]
  if (!firstPage) throw new HistoryPaginationError()

  const combined = new Map<string, MetricHistorySeries>()
  for (const page of pages) {
    if (
      page.database_id !== firstPage.database_id
      || page.start !== firstPage.start
      || page.end !== firstPage.end
      || page.interval_seconds !== firstPage.interval_seconds
      || page.max_points_per_series !== firstPage.max_points_per_series
    ) {
      throw new HistoryPaginationError()
    }
    for (const series of page.series) {
      const identity = seriesIdentity(series)
      const existing = combined.get(identity)
      if (existing) {
        if (existing.key !== series.key || existing.unit !== series.unit || existing.kind !== series.kind) throw new HistoryPaginationError()
        existing.points.push(...series.points)
      } else combined.set(identity, { ...series, points: [...series.points] })
    }
  }

  const series = [...combined.values()]
    .map((item) => ({ ...item, points: sortPoints(item.points) }))
    .sort((left, right) => {
      const identityOrder = seriesIdentity(left).localeCompare(seriesIdentity(right))
      if (identityOrder !== 0) return identityOrder
      const unitOrder = left.unit.localeCompare(right.unit)
      return unitOrder || left.kind.localeCompare(right.kind)
    })
  return {
    ...firstPage,
    series,
    has_more: false,
    next_before: null,
    next_before_id: null,
  }
}

export async function fetchCompleteMetricHistory(
  databaseId: string,
  query: Omit<MetricHistoryQuery, 'limit' | 'interval' | 'before' | 'before_id'>,
  signal?: AbortSignal,
): Promise<MetricHistoryResponse> {
  const pages: MetricHistoryResponse[] = []
  const seenCursors = new Set<string>()
  let before: string | undefined
  let before_id: string | undefined

  for (let pageIndex = 0; pageIndex < MAX_HISTORY_PAGES; pageIndex += 1) {
    if (signal?.aborted) throw new DOMException('The history request was cancelled.', 'AbortError')
    const paginationCursor = before && before_id ? { before, before_id } : {}
    const page = await api.getMetricHistory(databaseId, {
      ...query,
      interval: 0,
      limit: HISTORY_PAGE_SIZE,
      ...paginationCursor,
    }, signal)
    if (signal?.aborted) throw new DOMException('The history request was cancelled.', 'AbortError')
    if (page.database_id !== databaseId) throw new HistoryPaginationError()
    pages.push(page)
    if (!page.has_more) return mergeHistoryPages(pages)

    if (!page.next_before || !page.next_before_id) throw new HistoryPaginationError()
    const cursor = `${page.next_before}|${page.next_before_id}`
    if (seenCursors.has(cursor)) throw new HistoryPaginationError()
    seenCursors.add(cursor)
    before = page.next_before
    before_id = page.next_before_id
  }

  throw new HistoryPageLimitError()
}

export function latestPoint(points: readonly MetricHistoryPoint[]): MetricHistoryPoint | null {
  let latest: MetricHistoryPoint | null = null
  for (const point of points) {
    if (!latest || Date.parse(point.sampled_at) > Date.parse(latest.sampled_at)) latest = point
  }
  return latest
}

export function latestSampleTime(responses: readonly MetricHistoryResponse[]): string | null {
  let latest: string | null = null
  for (const response of responses) {
    for (const series of response.series) {
      for (const point of series.points) {
        if (latest === null || Date.parse(point.sampled_at) > Date.parse(latest)) latest = point.sampled_at
      }
    }
  }
  return latest
}

export function createStableTargetColorMap(
  allTargetIds: readonly string[],
  palette: readonly string[],
): Map<string, string | null> {
  const stableIds = [...new Set(allTargetIds)].sort((left, right) => left.localeCompare(right))
  const activePalette = palette.slice(0, 12)
  return new Map(stableIds.map((id, index) => [id, activePalette[index] ?? null]))
}

export function createStableTargetColorLookup(
  targetIds: readonly string[],
  palette: readonly string[],
): (targetId: string) => string | null {
  const colors = createStableTargetColorMap(targetIds, palette)
  return (targetId) => colors.get(targetId) ?? null
}
