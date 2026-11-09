import { afterEach, describe, expect, it, vi } from 'vitest'
import type { MetricHistoryResponse } from '../../api/client'
import { api } from '../../api/client'
import { createStableTargetColorMap, fetchCompleteMetricHistory, HistoryPageLimitError, HistoryPaginationError, historyRangeBounds, latestPoint, mergeHistoryPages } from './metricHistory'

function response(overrides: Partial<MetricHistoryResponse> = {}): MetricHistoryResponse {
  return {
    database_id: 'database-1',
    start: '2026-10-30T11:00:00Z',
    end: '2026-10-30T12:00:00Z',
    interval_seconds: 0,
    max_points_per_series: 2000,
    next_before: null,
    next_before_id: null,
    has_more: false,
    series: [{
      key: 'host.cpu_percent', dimension: null, unit: 'percent', kind: 'gauge',
      expected_interval_seconds: 20, points: [],
    }],
    ...overrides,
  }
}

describe('metric history page assembly', () => {
  afterEach(() => vi.restoreAllMocks())

  it('uses stable UTC boundaries for supported ranges', () => {
    const range = historyRangeBounds('15m', Date.parse('2026-10-30T12:00:34Z'))
    expect(range).toEqual({ from: '2026-10-30T11:45:00.000Z', to: '2026-10-30T12:00:00.000Z' })
  })

  it('fetches cursor pages in order and merges points chronologically', async () => {
    const firstPoint = { sampled_at: '2026-10-30T11:59:00Z', value: 10, raw_value: 10, unit: 'percent', raw_unit: 'percent', kind: 'gauge' as const, quality: 'observed', dimension: null }
    const oldPoint = { ...firstPoint, sampled_at: '2026-10-30T11:30:00Z', value: 2 }
    const spy = vi.spyOn(api, 'getMetricHistory')
      .mockResolvedValueOnce(response({
        has_more: true,
        next_before: '2026-10-30T11:00:00Z',
        next_before_id: 'a'.repeat(32),
        series: [{ ...response().series[0]!, points: [firstPoint] }],
      }))
      .mockResolvedValueOnce(response({ series: [{ ...response().series[0]!, points: [oldPoint] }] }))

    const result = await fetchCompleteMetricHistory('database-1', {
      keys: ['host.cpu_percent'], from: '2026-10-30T11:00:00Z', to: '2026-10-30T12:00:00Z',
    })
    expect(spy).toHaveBeenCalledTimes(2)
    expect(spy.mock.calls[1]?.[1]).toMatchObject({ before: '2026-10-30T11:00:00Z', before_id: 'a'.repeat(32), limit: 2000, interval: 0 })
    expect(result.series[0]?.points.map((point) => point.sampled_at)).toEqual(['2026-10-30T11:30:00Z', '2026-10-30T11:59:00Z'])
  })

  it('rejects page overflow instead of returning a partial range', async () => {
    let pageIndex = 0
    vi.spyOn(api, 'getMetricHistory').mockImplementation(async () => {
      const currentPage = pageIndex++
      return response({
        has_more: true,
        next_before: '2026-10-30T11:00:00Z',
        next_before_id: currentPage.toString(16).padStart(32, '0'),
      })
    })
    await expect(fetchCompleteMetricHistory('database-1', {
      keys: ['host.cpu_percent'], from: '2026-10-30T11:00:00Z', to: '2026-10-30T12:00:00Z',
    })).rejects.toBeInstanceOf(HistoryPageLimitError)
    expect(api.getMetricHistory).toHaveBeenCalledTimes(5)
  })

  it('rejects a repeated cursor and a response for a different target', async () => {
    vi.spyOn(api, 'getMetricHistory').mockResolvedValue(response({
      has_more: true, next_before: '2026-10-30T11:00:00Z', next_before_id: 'a'.repeat(32),
    }))
    await expect(fetchCompleteMetricHistory('database-1', {
      keys: ['host.cpu_percent'], from: '2026-10-30T11:00:00Z', to: '2026-10-30T12:00:00Z',
    })).rejects.toBeInstanceOf(HistoryPaginationError)

    vi.spyOn(api, 'getMetricHistory').mockResolvedValue(response({ database_id: 'database-2' }))
    await expect(fetchCompleteMetricHistory('database-1', {
      keys: ['host.cpu_percent'], from: '2026-10-30T11:00:00Z', to: '2026-10-30T12:00:00Z',
    })).rejects.toBeInstanceOf(HistoryPaginationError)
  })

  it('merges mixed dimensions as separate series and does not replace a null latest sample', () => {
    const first = response({ series: [
      { key: 'waits.time_waited', dimension: 'User I/O', unit: 'centiseconds_per_second', kind: 'counter', expected_interval_seconds: 45, points: [
        { sampled_at: '2026-10-30T11:59:00Z', value: 5, raw_value: 6, unit: 'centiseconds_per_second', raw_unit: 'centiseconds', kind: 'counter', quality: 'valid_rate', dimension: 'User I/O' },
      ] },
    ] })
    const second = response({ series: [
      { key: 'waits.time_waited', dimension: 'System I/O', unit: 'centiseconds_per_second', kind: 'counter', expected_interval_seconds: 45, points: [] },
      { key: 'waits.time_waited', dimension: 'User I/O', unit: 'centiseconds_per_second', kind: 'counter', expected_interval_seconds: 45, points: [
        { sampled_at: '2026-10-30T12:00:00Z', value: null, raw_value: 7, unit: 'centiseconds_per_second', raw_unit: 'centiseconds', kind: 'counter', quality: 'baseline', dimension: 'User I/O' },
      ] },
    ] })
    const merged = mergeHistoryPages([first, second])
    const userIo = merged.series.find((series) => series.dimension === 'User I/O')
    expect(merged.series).toHaveLength(2)
    expect(latestPoint(userIo?.points ?? [])?.value).toBeNull()
  })

  it('rejects inconsistent series metadata rather than merging incompatible values', () => {
    const percent = response({ series: [{ ...response().series[0]!, points: [{ sampled_at: '2026-10-30T11:30:00Z', value: 1, raw_value: 1, unit: 'percent', raw_unit: 'percent', kind: 'gauge', quality: 'observed', dimension: null }] }] })
    const bytes = response({ series: [{ ...response().series[0]!, unit: 'bytes', points: [{ sampled_at: '2026-10-30T11:45:00Z', value: 100, raw_value: 100, unit: 'bytes', raw_unit: 'bytes', kind: 'gauge', quality: 'observed', dimension: null }] }] })
    expect(() => mergeHistoryPages([percent, bytes])).toThrow(HistoryPaginationError)
  })

  it('stops pagination when the query abort signal fires', async () => {
    const controller = new AbortController()
    const spy = vi.spyOn(api, 'getMetricHistory').mockImplementation(async () => {
      controller.abort()
      return response({ has_more: true, next_before: '2026-10-30T11:30:00Z', next_before_id: 'b'.repeat(32) })
    })
    await expect(fetchCompleteMetricHistory('database-1', {
      keys: ['host.cpu_percent'], from: '2026-10-30T11:00:00Z', to: '2026-10-30T12:00:00Z',
    }, controller.signal)).rejects.toHaveProperty('name', 'AbortError')
    expect(spy).toHaveBeenCalledTimes(1)
  })

  it('keeps target colors stable across selected subsets and facets targets beyond palette capacity', () => {
    const colors = ['blue', 'orange', 'aqua']
    const allIds = ['target-c', 'target-a', 'target-b', 'target-d']
    const map = createStableTargetColorMap(allIds, colors)
    const subset = ['target-c', 'target-a']
    expect(map.get('target-c')).toBe('aqua')
    expect(subset.map((id) => map.get(id))).toEqual(['aqua', 'blue'])
    expect(map.get('target-d')).toBeNull()
  })

  it('assigns stable colors from the full palette and facets targets beyond palette capacity', () => {
    const palette = ['one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight']
    const map = createStableTargetColorMap(['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i'], palette)
    expect([...map.values()]).toEqual(['one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', null])
  })
})
