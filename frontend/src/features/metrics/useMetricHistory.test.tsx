import { cleanup, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../api/client'
import type { MetricHistoryResponse } from '../../api/client'
import { useMetricHistoryQueries } from './useMetricHistory'

const history: MetricHistoryResponse = {
  database_id: 'db-a', start: '2026-10-30T11:00:00Z', end: '2026-10-30T12:00:00Z',
  interval_seconds: 0, max_points_per_series: 2000, next_before: null, next_before_id: null, has_more: false,
  series: [{ key: 'host.cpu_percent', dimension: null, unit: 'percent', kind: 'gauge', expected_interval_seconds: 20, points: [] }],
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('metric history query hook', () => {
  it('keys requests by target, metric keys, and fixed bounds', async () => {
    vi.spyOn(api, 'getMetricHistory').mockResolvedValue(history)
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    const { result } = renderHook(() => useMetricHistoryQueries([{
      databaseId: 'db-a', keys: ['host.cpu_percent'], from: history.start, to: history.end,
    }]), { wrapper })
    await waitFor(() => expect(result.current[0]?.data?.database_id).toBe('db-a'))
    expect(api.getMetricHistory).toHaveBeenCalledWith('db-a', {
      keys: ['host.cpu_percent'], from: history.start, to: history.end, interval: 0, limit: 2000,
    }, expect.any(AbortSignal))
    expect(queryClient.getQueryCache().findAll({ queryKey: ['metric-history', 'db-a', ['host.cpu_percent'], history.start, history.end] })).toHaveLength(1)
  })

  it('does not carry placeholder samples between different targets', async () => {
    vi.spyOn(api, 'getMetricHistory')
      .mockResolvedValueOnce(history)
      .mockResolvedValueOnce({ ...history, database_id: 'db-b' })
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    const request = (databaseId: string) => [{ databaseId, keys: ['host.cpu_percent'], from: history.start, to: history.end }]
    const { result, rerender } = renderHook(({ databaseId }: { databaseId: string }) => useMetricHistoryQueries(request(databaseId)), {
      wrapper,
      initialProps: { databaseId: 'db-a' },
    })
    await waitFor(() => expect(result.current[0]?.data?.database_id).toBe('db-a'))
    rerender({ databaseId: 'db-b' })
    expect(result.current[0]?.data).toBeUndefined()
    await waitFor(() => expect(result.current[0]?.data?.database_id).toBe('db-b'))
  })
})
