import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import { usePageVisibility } from './usePageVisibility'

export function useFleetOverview(enabled: boolean) {
  const isVisible = usePageVisibility()
  return useQuery({
    queryKey: ['overview'],
    queryFn: api.getOverview,
    enabled: enabled && isVisible,
    refetchInterval: isVisible ? 30_000 : false,
    retry: false,
    staleTime: 10_000,
  })
}
