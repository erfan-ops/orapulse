import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AuthProvider } from './AuthProvider'
import { useAuth } from './useAuth'

function AuthState() {
  const auth = useAuth()
  return <div>
    <span data-testid="loading">{String(auth.loading)}</span>
    <span data-testid="user">{auth.user?.username ?? 'anonymous'}</span>
    <span data-testid="csrf">{auth.csrfToken ?? 'no-token'}</span>
    <span data-testid="error">{auth.error ?? 'no-error'}</span>
  </div>
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('AuthProvider', () => {
  it('hydrates principal and CSRF token in memory from the current-user API', async () => {
    const fetchMock = vi.fn(async () => Response.json({
      authenticated: true,
      username: 'admin',
      role: 'admin',
      csrf_token: 'csrf-memory-only',
    }))
    vi.stubGlobal('fetch', fetchMock)
    render(<AuthProvider><AuthState /></AuthProvider>)

    await waitFor(() => expect(screen.getByTestId('user')).toHaveTextContent('admin'))
    expect(screen.getByTestId('csrf')).toHaveTextContent('csrf-memory-only')
    expect(screen.getByTestId('loading')).toHaveTextContent('false')
    expect(localStorage.length).toBe(0)
    expect(sessionStorage.length).toBe(0)
  })

  it('clears principal and token on an expired session and surfaces a safe service error', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: 'no session' }, { status: 401 })))
    render(<AuthProvider><AuthState /></AuthProvider>)
    await waitFor(() => expect(screen.getByTestId('user')).toHaveTextContent('anonymous'))
    expect(screen.getByTestId('csrf')).toHaveTextContent('no-token')

    cleanup()
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('transport internals') }))
    render(<AuthProvider><AuthState /></AuthProvider>)
    await waitFor(() => expect(screen.getByTestId('error')).toHaveTextContent('Authentication service is unavailable. Try again shortly.'))
    expect(screen.queryByText(/transport internals/)).not.toBeInTheDocument()
  })
})
