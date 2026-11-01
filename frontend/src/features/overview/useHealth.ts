import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'

export function useApiLiveness() {
  return useQuery({
    queryKey: ['health', 'live'],
    queryFn: api.getLiveness,
    refetchInterval: 30_000,
    retry: false,
    staleTime: 10_000,
  })
}

export function useApiReadiness() {
  return useQuery({
    queryKey: ['health', 'ready'],
    queryFn: api.getReadiness,
    refetchInterval: 30_000,
    retry: false,
    staleTime: 10_000,
  })
}
