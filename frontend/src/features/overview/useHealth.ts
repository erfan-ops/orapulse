import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import { usePageVisibility } from './usePageVisibility'

export function useApiLiveness() {
  const isVisible = usePageVisibility()
  return useQuery({
    queryKey: ['health', 'live'],
    queryFn: api.getLiveness,
    enabled: isVisible,
    refetchInterval: isVisible ? 30_000 : false,
    retry: false,
    staleTime: 10_000,
  })
}

export function useApiReadiness() {
  const isVisible = usePageVisibility()
  return useQuery({
    queryKey: ['health', 'ready'],
    queryFn: api.getReadiness,
    enabled: isVisible,
    refetchInterval: isVisible ? 30_000 : false,
    retry: false,
    staleTime: 10_000,
  })
}
