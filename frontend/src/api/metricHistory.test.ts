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
