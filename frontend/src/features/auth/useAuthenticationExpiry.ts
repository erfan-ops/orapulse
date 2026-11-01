import { useEffect } from 'react'
import { onAuthenticationExpired } from '../../api/client'
import { useAuth } from './useAuth'

export function useAuthenticationExpiry(): void {
  const { refresh } = useAuth()

  useEffect(() => onAuthenticationExpired(() => {
    void refresh()
  }), [refresh])
}
