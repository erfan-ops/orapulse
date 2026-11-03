import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from './client'

afterEach(() => vi.unstubAllGlobals())

describe('metric history API client', () => {
  it('encodes a repeated-key history request with offset-aware times and bounds', async () => {
    let requested = ''
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request) => {
      requested = String(input)
      return Response.json({
        database_id: 'target/one',
        start: '2026-10-30T11:00:00Z',
        end: '2026-10-30T12:00:00Z',
        interval_seconds: 60,
        max_points_per_series: 2000,
        next_before: null,
        next_before_id: null,
        has_more: false,
        series: [{
          key: 'host.cpu_percent',
          dimension: null,
          unit: 'percent',
          kind: 'gauge',
          expected_interval_seconds: 20,
          points: [{ sampled_at: '2026-10-30T11:30:00Z', value: 25.5, raw_value: 25.5, unit: 'percent', raw_unit: 'percent', kind: 'gauge', quality: 'valid', dimension: null }],
        }],
      })
    }))

    const response = await api.getMetricHistory('target/one', {
      keys: ['host.cpu_percent', 'sessions.active'],
      from: '2026-10-30T12:00:00+01:00',
      to: '2026-10-30T13:00:00+01:00',
      interval: 60,
      limit: 200,
    })

    const url = new URL(requested)
    expect(url.pathname).toBe('/api/v1/databases/target%2Fone/metrics')
    expect(url.searchParams.getAll('keys')).toEqual(['host.cpu_percent', 'sessions.active'])
    expect(url.searchParams.get('from')).toBe('2026-10-30T12:00:00+01:00')
    expect(url.searchParams.get('interval')).toBe('60')
    expect(response.series[0]?.points[0]?.value).toBe(25.5)
  })

  it('normalizes Decimal JSON strings while preserving raw counters and null samples', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({
      database_id: 'db-a', start: '2026-10-30T11:00:00Z', end: '2026-10-30T12:00:00Z',
      interval_seconds: 0, max_points_per_series: 2000, next_before: null, next_before_id: null, has_more: false,
      series: [{ key: 'host.cpu_percent', dimension: null, unit: 'percent', kind: 'gauge', expected_interval_seconds: 20, points: [
        { sampled_at: '2026-10-30T11:30:00Z', value: '25.50', raw_value: '25.50', unit: 'percent', raw_unit: 'percent', kind: 'gauge', quality: 'observed', dimension: null },
        { sampled_at: '2026-10-30T11:45:00Z', value: null, raw_value: '900719925474099312345', unit: 'percent', raw_unit: 'percent', kind: 'gauge', quality: 'baseline', dimension: null },
      ] }],
    })))

    const response = await api.getMetricHistory('db-a', {
      keys: ['host.cpu_percent'], from: '2026-10-30T11:00:00Z', to: '2026-10-30T12:00:00Z',
    })
    expect(response.series[0]?.points.map(({ value }) => value)).toEqual([25.5, null])
    expect(response.series[0]?.points[0]?.raw_value).toBe('25.50')
    expect(response.series[0]?.points[1]?.raw_value).toBe('900719925474099312345')
  })

  it('rejects malformed or non-finite Decimal strings from metric history', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({
      database_id: 'db-a', start: '2026-10-30T11:00:00Z', end: '2026-10-30T12:00:00Z',
      interval_seconds: 0, max_points_per_series: 2000, next_before: null, next_before_id: null, has_more: false,
      series: [{ key: 'host.cpu_percent', dimension: null, unit: 'percent', kind: 'gauge', expected_interval_seconds: 20, points: [
        { sampled_at: '2026-10-30T11:30:00Z', value: 'NaN', raw_value: 'NaN', unit: 'percent', raw_unit: 'percent', kind: 'gauge', quality: 'observed', dimension: null },
      ] }],
    })))
    await expect(api.getMetricHistory('db-a', {
      keys: ['host.cpu_percent'], from: '2026-10-30T11:00:00Z', to: '2026-10-30T12:00:00Z',
    })).rejects.toMatchObject({ status: 200 })
  })

  it('notifies registered listeners for protected-request session expiry, but not login failures', async () => {
    const listener = vi.fn()
    const unsubscribe = (await import('./client')).onAuthenticationExpired(listener)
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: 'expired' }, { status: 401 })))

    await expect(api.getCurrentUser()).rejects.toMatchObject({ status: 401 })
    await expect(api.listTargets()).rejects.toMatchObject({ status: 401 })
    await Promise.resolve()
    expect(listener).toHaveBeenCalledTimes(1)
    unsubscribe()
  })
})
