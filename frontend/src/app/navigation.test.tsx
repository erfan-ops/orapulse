import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter, useLocation } from 'react-router-dom'
import App from './App'
import { AuthProvider } from '../features/auth/AuthProvider'
import { ThemeProvider } from '../features/theme/ThemeProvider'

const admin = { authenticated: true, username: 'operator', role: 'admin', csrf_token: 'csrf' } as const
const viewer = { authenticated: true, username: 'reader', role: 'viewer', csrf_token: null } as const

function LocationProbe() {
  const location = useLocation()
  const state = location.state as { from?: unknown } | null
  return <output data-testid="current-location">{location.pathname}|{String(state?.from ?? '')}</output>
}

function renderAt(
  path: string,
  fetchHandler?: (input: string | URL | Request, init?: RequestInit) => Promise<Response>,
  authenticatedUser: typeof admin | typeof viewer = admin,
) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  vi.stubGlobal('fetch', vi.fn(fetchHandler ?? (async (input: string | URL | Request) => {
    const url = String(input)
    if (url.endsWith('/api/v1/auth/me')) return Response.json(authenticatedUser)
    if (url.endsWith('/health/live')) return Response.json({ status: 'ok', checks: null })
    if (url.endsWith('/health/ready')) return Response.json({ status: 'ready', checks: { central_database: 'ok' } })
    if (url.endsWith('/api/v1/databases')) return Response.json([])
    if (url.endsWith('/api/v1/auth/logout')) return new Response(null, { status: 204 })
    throw new Error(`Unexpected API request: ${url}`)
  })))
  return render(<QueryClientProvider client={queryClient}><MemoryRouter initialEntries={[path]}><LocationProbe /><ThemeProvider><AuthProvider><App /></AuthProvider></ThemeProvider></MemoryRouter></QueryClientProvider>)
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('application shell', () => {
  it('serves authenticated Viewer history routes without exposing database discovery', async () => {
    const calls: string[] = []
    renderAt('/databases/db-a', async (input) => {
      const url = String(input)
      calls.push(url)
      if (url.endsWith('/api/v1/auth/me')) return Response.json(viewer)
      if (url.endsWith('/health/live')) return Response.json({ status: 'ok', checks: null })
      if (url.endsWith('/health/ready')) return Response.json({ status: 'ready', checks: { central_database: 'ok' } })
      const parsedUrl = new URL(url)
      if (parsedUrl.pathname === '/api/v1/databases/db-a/metrics') {
        return Response.json({
          database_id: 'db-a',
          start: parsedUrl.searchParams.get('from'),
          end: parsedUrl.searchParams.get('to'),
          interval_seconds: 0,
          max_points_per_series: 2000,
          next_before: null,
          next_before_id: null,
          has_more: false,
          series: [],
        })
      }
      throw new Error(`Unexpected API request: ${url}`)
    }, viewer)
    await screen.findByRole('heading', { name: /Database history/ })
    expect(screen.getByTestId('current-location')).toHaveTextContent('/databases/db-a|')
    expect(calls.some((url) => new URL(url).pathname === '/api/v1/databases/db-a/metrics')).toBe(true)
    expect(calls.some((url) => new URL(url).pathname === '/api/v1/databases')).toBe(false)
  })

  it('redirects unauthenticated detail requests to sign in and preserves the route', async () => {
    renderAt('/databases/db-a', async (input) => {
      const url = String(input)
      if (url.endsWith('/api/v1/auth/me')) return Response.json({ detail: 'not signed in' }, { status: 401 })
      if (url.endsWith('/health/live')) return Response.json({ status: 'ok', checks: null })
      if (url.endsWith('/health/ready')) return Response.json({ status: 'ready', checks: { central_database: 'ok' } })
      throw new Error(`Unexpected API request: ${url}`)
    })
    await screen.findByLabelText('Username')
    expect(screen.getByTestId('current-location')).toHaveTextContent('/sign-in|/databases/db-a')
  })

  it('provides explicit theme controls, database scope, and truthful freshness state', async () => {
    renderAt('/')
    await screen.findByRole('heading', { name: 'Overview.' })
    expect(screen.getByRole('button', { name: 'Switch to light theme' })).toBeInTheDocument()
    expect(screen.getByText('Data freshness unavailable')).toBeInTheDocument()
    const collectorRow = screen.getByText('Collector worker').closest<HTMLElement>('.connection-row')
    if (!collectorRow) throw new Error('Collector worker status row not found')
    expect(within(collectorRow).getByText('Status unavailable')).toBeInTheDocument()
    expect(await screen.findByRole('combobox', { name: 'Selected database' })).toBeInTheDocument()
  })

  it('toggles the mobile navigation and reports its expanded state', async () => {
    renderAt('/')
    await screen.findByRole('heading', { name: 'Overview.' })
    const toggle = screen.getByRole('button', { name: 'Open navigation' })
    fireEvent.click(toggle)
    expect(screen.getByRole('button', { name: 'Close navigation' })).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByLabelText('Primary navigation')).toHaveAttribute('class', expect.stringContaining('sidebar--open'))
  })

  it('reuses the requested deep link after successful sign-in', async () => {
    const user = userEvent.setup()
    let authenticated = false
    renderAt('/databases', async (input, init) => {
      const url = String(input)
      if (url.endsWith('/api/v1/auth/me')) {
        return authenticated ? Response.json(admin) : Response.json({ detail: 'no session' }, { status: 401 })
      }
      if (url.endsWith('/api/v1/auth/logout')) {
        authenticated = false
        return new Response(null, { status: 204 })
      }
      if (url.endsWith('/api/v1/auth/login')) {
        authenticated = true
        return Response.json(admin)
      }
      if (url.endsWith('/health/live')) return Response.json({ status: 'ok', checks: null })
      if (url.endsWith('/health/ready')) return Response.json({ status: 'ready', checks: { central_database: 'ok' } })
      if (url.endsWith('/api/v1/databases')) return Response.json([])
      if (init?.method === 'POST' && url.endsWith('/api/v1/auth/logout')) return new Response(null, { status: 204 })
      throw new Error(`Unexpected API request: ${url}`)
    })
    await screen.findByLabelText('Username')
    expect(screen.getByTestId('current-location')).toHaveTextContent('/sign-in|/databases')
    const signInForm = screen.getByRole('heading', { name: 'Sign in' }).closest('section')
    if (!signInForm) throw new Error('Sign-in form not found')
    await user.type(within(signInForm).getByLabelText('Username'), 'operator')
    await user.type(within(signInForm).getByLabelText('Password'), 'test-login-password')
    await user.click(within(signInForm).getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('heading', { name: 'Registered databases' })).toBeInTheDocument()
    expect(screen.getByTestId('current-location')).toHaveTextContent('/databases|')
  })
})
