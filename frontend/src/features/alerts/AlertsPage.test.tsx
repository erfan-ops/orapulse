import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { AlertDetailResponse, AlertSummaryResponse, AlertView, TargetAlertRulesResponse } from '../../api/client'
import type { AuthenticatedUser } from '../../api/client'
import { AuthContext } from '../auth/auth-context'
import { AlertsPage } from './AlertsPage'

const admin: AuthenticatedUser = { authenticated: true, username: 'operator', role: 'admin', csrf_token: 'csrf-admin' }
const viewer: AuthenticatedUser = { authenticated: true, username: 'reader', role: 'viewer', csrf_token: null }

const activeAlert: AlertView = {
  id: 'alert-1',
  target_id: 'target-1',
  target_name: 'Primary database',
  rule_key: 'tablespace_usage',
  rule_title: 'Tablespace usage',
  dimension: 'USERS',
  severity: 'critical',
  status: 'active',
  observed_value: '95',
  threshold_value: '90',
  threshold_label: '90% used',
  detail_code: null,
  first_occurred_at: '2026-11-04T08:00:00Z',
  last_occurred_at: '2026-11-04T09:00:00Z',
  resolved_at: null,
  acknowledged_at: null,
  acknowledged_by: null,
}

const summary: AlertSummaryResponse = {
  active_critical: 1,
  active_warning: 0,
  active_total: 1,
  resolved_total: 3,
  active_by_rule: { tablespace_usage: 1 },
  targets: [{ target_id: 'target-1', display_name: 'Primary database', active_warning: 0, active_critical: 1 }],
}

const catalog = {
  rules: [
    { key: 'tablespace_usage', title: 'Tablespace usage', description: 'Used capacity percent.', unit: 'percent', supports_thresholds: true, supports_severity: true },
    { key: 'target_unreachable', title: 'Target unreachable', description: 'No successful connection.', unit: null, supports_thresholds: false, supports_severity: false },
  ],
}

const targetRules: TargetAlertRulesResponse = {
  target_id: 'target-1',
  rules: [
    {
      key: 'tablespace_usage',
      title: 'Tablespace usage',
      description: 'Used capacity percent for a tablespace.',
      unit: 'percent',
      supports_thresholds: true,
      supports_severity: true,
      enabled: true,
      overridden: false,
      warning_threshold: '80.00',
      critical_threshold: '90.00',
      default_warning_threshold: '80.00',
      default_critical_threshold: '90.00',
    },
  ],
}

function detail(overrides: Partial<AlertView> = {}): AlertDetailResponse {
  return {
    alert: { ...activeAlert, ...overrides },
    events: [{
      id: 'event-1',
      event_type: 'opened',
      severity: 'critical',
      occurred_at: '2026-11-04T08:00:00Z',
      actor: null,
      observed_value: '95',
      threshold_value: '90',
      detail_code: null,
    }],
  }
}

function renderPage(user: AuthenticatedUser, handler: (url: URL, init?: RequestInit) => Promise<Response>) {
  const requests: { url: URL; init: RequestInit | undefined }[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
    const url = new URL(String(input))
    requests.push({ url, init })
    return handler(url, init)
  }))
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/alerts']}>
        <AuthContext.Provider value={{
          user,
          csrfToken: user.csrf_token,
          loading: false,
          error: null,
          login: async () => undefined,
          logout: async () => undefined,
          refresh: async () => undefined,
        }}>
          <AlertsPage />
        </AuthContext.Provider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { ...view, requests }
}

function baseHandler(overrides: (url: URL, init?: RequestInit) => Promise<Response> | null) {
  return async (url: URL, init?: RequestInit): Promise<Response> => {
    const override = overrides(url, init)
    if (override) return override
    if (url.pathname === '/api/v1/alerts/summary') return Response.json(summary)
    if (url.pathname === '/api/v1/alert-rules') return Response.json(catalog)
    if (url.pathname === '/api/v1/alerts') return Response.json({ items: [activeAlert], total: 1, limit: 25, offset: 0 })
    if (url.pathname === '/api/v1/alerts/alert-1') return Response.json(detail())
    if (url.pathname === '/api/v1/databases') return Response.json([{ id: 'target-1', display_name: 'Primary database', host: 'db.invalid', port: 1521, service_name: 'svc', username: 'monitor', authentication_mode: 'password', enabled: true, has_credentials: true }])
    if (url.pathname === '/api/v1/databases/target-1/alert-rules') return Response.json(targetRules)
    throw new Error(`Unexpected API request: ${url.toString()}`)
  }
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('alerts page', () => {
  it('lists persisted alerts for a Viewer, shows history, and hides acknowledgement and rule editing', async () => {
    const { requests } = renderPage(viewer, baseHandler(() => null))
    expect(await screen.findByRole('heading', { name: 'Active and resolved alerts' })).toBeInTheDocument()
    expect(await screen.findByText('90% used')).toBeInTheDocument()
    expect(screen.getByText('Critical active').closest('.summary-card')).toHaveTextContent(/Critical active\s*1/)
    expect(screen.queryByText('RULE CONFIGURATION')).not.toBeInTheDocument()

    const listRequest = requests.find((request) => request.url.pathname === '/api/v1/alerts')
    expect(listRequest?.url.searchParams.get('status')).toBe('active')
    expect(listRequest?.url.searchParams.get('offset')).toBe('0')

    fireEvent.click(screen.getByRole('button', { name: 'View' }))
    expect(await screen.findByText('Transition history')).toBeInTheDocument()
    expect(screen.getByText('opened')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Acknowledge' })).not.toBeInTheDocument()
    expect(screen.getByText('Acknowledgement is an administrator action.')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Filter alert severity'), { target: { value: 'critical' } })
    await waitFor(() => expect(requests.some((request) => request.url.pathname === '/api/v1/alerts'
      && request.url.searchParams.get('severity') === 'critical'
      && request.url.searchParams.get('offset') === '0')).toBe(true))
  })

  it('lets an Admin acknowledge an active alert with a CSRF token', async () => {
    const { requests } = renderPage(admin, baseHandler((url, init) => {
      if (url.pathname === '/api/v1/alerts/alert-1/acknowledge' && init?.method === 'POST') {
        return Promise.resolve(Response.json(detail({ acknowledged_at: '2026-11-04T09:30:00Z', acknowledged_by: 'operator' })))
      }
      return null
    }))

    await screen.findByRole('heading', { name: 'Active and resolved alerts' })
    fireEvent.click(await screen.findByRole('button', { name: 'View' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Acknowledge' }))
    await screen.findByText(/Acknowledged by operator/)
    const acknowledgeRequest = requests.find((request) => request.url.pathname === '/api/v1/alerts/alert-1/acknowledge' && request.init?.method === 'POST')
    expect(acknowledgeRequest).toBeDefined()
    expect(new Headers(acknowledgeRequest?.init?.headers).get('X-CSRF-Token')).toBe('csrf-admin')
  })

  it('shows fixed-rule configuration to an Admin and saves per-target threshold overrides with CSRF', async () => {
    const { requests } = renderPage(admin, baseHandler((url, init) => {
      if (url.pathname === '/api/v1/databases/target-1/alert-rules/tablespace_usage' && init?.method === 'PATCH') {
        return Promise.resolve(Response.json({ rule: { ...targetRules.rules[0], warning_threshold: '75', overridden: true } }))
      }
      return null
    }))
    expect(await screen.findByRole('heading', { name: 'Per-target thresholds' })).toBeInTheDocument()
    expect(await screen.findByText('Fleet default · percent')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reset' })).toBeDisabled()

    fireEvent.change(screen.getByLabelText('Warning'), { target: { value: '75' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(requests.some((request) => request.init?.method === 'PATCH'
      && request.url.pathname === '/api/v1/databases/target-1/alert-rules/tablespace_usage')).toBe(true))
    const patch = requests.find((request) => request.init?.method === 'PATCH')
    expect(JSON.parse(String(patch?.init?.body))).toMatchObject({ warning_threshold: '75' })
    expect(new Headers(patch?.init?.headers).get('X-CSRF-Token')).toBe('csrf-admin')
  })
})
