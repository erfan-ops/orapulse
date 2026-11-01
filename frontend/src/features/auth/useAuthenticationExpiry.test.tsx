import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../api/client'
import { ThemeProvider } from '../theme/ThemeProvider'
import { AuthProvider } from './AuthProvider'
import { useAuthenticationExpiry } from './useAuthenticationExpiry'
import { useAuth } from './useAuth'

function Probe() {
  const auth = useAuth()
  useAuthenticationExpiry()
  return <span>{auth.user?.username ?? 'signed out'}</span>
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('authentication expiry handling', () => {
  it('clears the in-memory principal after a protected API request reports 401', async () => {
    let expired = false
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request) => {
      const url = String(input)
      if (url.endsWith('/api/v1/auth/me')) {
        return expired
          ? Response.json({ detail: 'expired' }, { status: 401 })
          : Response.json({ authenticated: true, username: 'operator', role: 'viewer', csrf_token: null })
      }
      expired = true
      return Response.json({ detail: 'expired' }, { status: 401 })
    }))
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={queryClient}><ThemeProvider><AuthProvider><Probe /></AuthProvider></ThemeProvider></QueryClientProvider>)
    await screen.findByText('operator')

    await expect(api.listTargets()).rejects.toMatchObject({ status: 401 })
    await waitFor(() => expect(screen.getByText('signed out')).toBeInTheDocument())
  })
})
