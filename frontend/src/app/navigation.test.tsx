import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter, useLocation } from 'react-router-dom'
import App from './App'

vi.mock('echarts-for-react', () => ({ default: (props: { role?: string; 'aria-label'?: string }) => <div role={props.role} aria-label={props['aria-label']} /> }))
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
    if (url.endsWith('/api/v1/alerts/summary')) return Response.json({ active_critical: 0, active_warning: 0, active_total: 0, resolved_total: 0, active_by_rule: {}, targets: [] })
    if (url.endsWith('/api/v1/auth/logout')) return new Response(null, { status: 204 })
    throw new Error(`Unexpected API request: ${url}`)
  })))
  const view = render(<QueryClientProvider client={queryClient}><MemoryRouter initialEntries={[path]}><LocationProbe /><ThemeProvider><AuthProvider><App /></AuthProvider></ThemeProvider></MemoryRouter></QueryClientProvider>)
  return { ...view, queryClient }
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

  it('clears protected caches and suppresses Admin comparisons after an Admin-to-Viewer transition', async () => {
    let currentUser: typeof admin | typeof viewer = admin
    let rejectNextComparison = false
    let viewerAuthCheckIndex = -1
    const calls: string[] = []
    const { queryClient } = renderAt('/databases/db-a', async (input) => {
      const url = String(input)
      calls.push(url)
      if (url.endsWith('/api/v1/auth/me')) {
        if (currentUser.role === 'viewer') viewerAuthCheckIndex = calls.length - 1
        return Response.json(currentUser)
      }
      if (url.endsWith('/health/live')) return Response.json({ status: 'ok', checks: null })
      if (url.endsWith('/health/ready')) return Response.json({ status: 'ready', checks: { central_database: 'ok' } })
      if (url.endsWith('/api/v1/overview')) return Response.json({
        generated_at: '2026-11-02T10:59:30Z', registered_targets: 0, enabled_targets: 0, included_targets: 0,
        has_more_targets: false, healthy: 0, degraded: 0, unreachable: 0, no_recent_success: 0, stale: 0, unavailable: 0,
        targets: [], recent_failures: [], has_more_failures: false,
      })
      if (url.endsWith('/api/v1/databases')) return Response.json([
        { id: 'db-a', display_name: 'Primary', host: 'db-a.invalid', port: 1521, service_name: 'svc-a', username: 'monitor', authentication_mode: 'password', enabled: true, has_credentials: true },
        { id: 'db-b', display_name: 'Secondary', host: 'db-b.invalid', port: 1521, service_name: 'svc-b', username: 'monitor', authentication_mode: 'password', enabled: true, has_credentials: true },
        { id: 'db-c', display_name: 'Third', host: 'db-c.invalid', port: 1521, service_name: 'svc-c', username: 'monitor', authentication_mode: 'password', enabled: true, has_credentials: true },
      ])
      const parsed = new URL(url)
      if (parsed.pathname === '/api/v1/databases/db-b/metrics' && rejectNextComparison) {
        rejectNextComparison = false
        currentUser = viewer
        return Response.json({ detail: 'session expired' }, { status: 401 })
      }
      if (['/api/v1/databases/db-a/metrics', '/api/v1/databases/db-b/metrics', '/api/v1/databases/db-c/metrics'].includes(parsed.pathname)) {
        return Response.json({
          database_id: parsed.pathname.split('/')[4], start: parsed.searchParams.get('from'), end: parsed.searchParams.get('to'),
          interval_seconds: 0, max_points_per_series: 2000, next_before: null, next_before_id: null, has_more: false,
          series: [{ key: 'host.cpu_percent', dimension: null, unit: 'percent', kind: 'gauge', expected_interval_seconds: 20, points: [{ sampled_at: '2026-11-02T10:59:00Z', value: 42, raw_value: 42, unit: 'percent', raw_unit: 'percent', kind: 'gauge', quality: 'observed', dimension: null }] }],
        })
      }
      throw new Error(`Unexpected API request: ${url}`)
    })
    await screen.findByRole('heading', { name: 'Primary.' })
    expect(await screen.findByRole('img', { name: /CPU utilization/ })).toBeInTheDocument()
    const selector = await screen.findByRole('combobox', { name: 'Selected database' })
    fireEvent.change(selector, { target: { value: 'db-a' } })
    fireEvent.click(screen.getByText('Compare'))
    fireEvent.click(screen.getByRole('checkbox', { name: 'Secondary' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'Third' }))
    await waitFor(() => expect(calls.some((url) => new URL(url).pathname === '/api/v1/databases/db-c/metrics')).toBe(true))
    expect(queryClient.getQueryCache().findAll({ queryKey: ['metric-history'] }).length).toBeGreaterThan(0)
    expect(queryClient.getQueryCache().findAll({ queryKey: ['targets'] }).length).toBeGreaterThan(0)

    rejectNextComparison = true
    fireEvent.click(screen.getByRole('button', { name: 'Refresh metric history' }))
    await waitFor(() => expect(screen.getByText('reader · viewer')).toBeInTheDocument())
    expect(await screen.findByRole('heading', { name: 'Database history.' })).toBeInTheDocument()
    expect(screen.queryByText('Primary')).not.toBeInTheDocument()
    expect(screen.queryByText('Secondary')).not.toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Selected database' })).not.toBeInTheDocument()
    await waitFor(() => expect(queryClient.getQueryCache().findAll({ queryKey: ['targets'] }).every((query) => query.state.data === undefined)).toBe(true))
    await waitFor(() => expect(queryClient.getQueryCache().findAll({ queryKey: ['metric-history'] }).every((query) => query.queryKey[1] === 'db-a')).toBe(true))
    await waitFor(() => expect(viewerAuthCheckIndex).toBeGreaterThan(-1))
    const requestsAfterViewerTransition = calls.slice(viewerAuthCheckIndex + 1).map((url) => new URL(url).pathname)
    expect(requestsAfterViewerTransition.some((path) => path.endsWith('/metrics') && path !== '/api/v1/databases/db-a/metrics')).toBe(false)
    expect(requestsAfterViewerTransition).not.toContain('/api/v1/databases')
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
    expect(screen.getByRole('link', { name: /Alerts/ })).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Active alerts' })).toBeInTheDocument()
    expect(screen.getByText('No active alerts are recorded for any target.')).toBeInTheDocument()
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
      if (url.endsWith('/api/v1/overview')) return Response.json({
        generated_at: new Date().toISOString(), registered_targets: 0, enabled_targets: 0, included_targets: 0,
        has_more_targets: false, healthy: 0, degraded: 0, unreachable: 0, no_recent_success: 0, stale: 0, unavailable: 0,
        targets: [], recent_failures: [], has_more_failures: false,
      })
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
