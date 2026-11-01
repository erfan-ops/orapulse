import { useQueries } from '@tanstack/react-query'
import type { MetricHistoryResponse } from '../../api/client'
import { usePageVisibility } from '../overview/usePageVisibility'
import { fetchCompleteMetricHistory } from './metricHistory'

export interface MetricHistoryRequest {
  databaseId: string
  keys: readonly string[]
  from: string
  to: string
  enabled?: boolean
}

export interface MetricHistoryResult {
  databaseId: string
  keys: readonly string[]
  data: MetricHistoryResponse | undefined
  isLoading: boolean
  isFetching: boolean
  isPlaceholderData: boolean
  isError: boolean
  error: unknown
  refetch: () => Promise<unknown>
}

export function useMetricHistoryQueries(requests: readonly MetricHistoryRequest[]): MetricHistoryResult[] {
  const isVisible = usePageVisibility()
  const results = useQueries({
    queries: requests.map((request) => ({
      queryKey: ['metric-history', request.databaseId, request.keys, request.from, request.to] as const,
      queryFn: ({ signal }: { signal: AbortSignal }) => fetchCompleteMetricHistory(
        request.databaseId,
        { keys: [...request.keys], from: request.from, to: request.to },
        signal,
      ),
      enabled: isVisible && request.databaseId.length > 0 && request.enabled !== false,
      placeholderData: (
        previousData: MetricHistoryResponse | undefined,
        previousQuery: { queryKey: readonly unknown[] } | undefined,
      ) => previousQuery?.queryKey[1] === request.databaseId
        && JSON.stringify(previousQuery.queryKey[2]) === JSON.stringify(request.keys)
        ? previousData
        : undefined,
      staleTime: 15_000,
      retry: false,
    })),
  })
  return results.map((result, index) => {
    const request = requests[index]
    if (!request) throw new Error('Metric history query alignment failed.')
    return {
      databaseId: request.databaseId,
      keys: request.keys,
      data: result.data,
      isLoading: result.isLoading,
      isFetching: result.isFetching,
      isPlaceholderData: result.isPlaceholderData,
      isError: result.isError,
      error: result.error,
      refetch: result.refetch,
    }
  })
}

export const metricHistoryQueryKeys = {
  all: ['metric-history'] as const,
  byDatabase: (databaseId: string) => ['metric-history', databaseId] as const,
}

