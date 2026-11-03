import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { OverviewPage } from './OverviewPage'
import { AuthContext } from '../features/auth/auth-context'
import { ThemeProvider } from '../features/theme/ThemeProvider'
import { api } from '../api/client'
import type { OverviewResponse } from '../api/overview'

const admin = { authenticated: true as const, username: 'operator', role: 'admin' as const, csrf_token: 'csrf' }
const viewer = { authenticated: true as const, username: 'reader', role: 'viewer' as const, csrf_token: null }

const overview: OverviewResponse = {
  generated_at: '2026-11-02T11:00:00Z',
  registered_targets: 2, enabled_targets: 2, included_targets: 2, has_more_targets: false,
  healthy: 1, degraded: 1, unreachable: 0, no_recent_success: 0, stale: 0, unavailable: 0,
  targets: [
    {
      id: 'db-a', display_name: 'Primary database', enabled: true, status: 'healthy', database_name: 'APPDB',
      database_role: 'PRIMARY', open_mode: 'READ WRITE', oracle_version: '19c', instance_name: 'APP1',
      last_identity_at: '2026-11-02T10:59:50Z', last_sample_at: '2026-11-02T10:59:40Z',
      last_success_at: '2026-11-02T10:59:40Z',
      collection_groups: [
        { group: 'identity', status: 'healthy', latest_run_status: 'success', latest_run_error_category: null, latest_run_at: '2026-11-02T10:59:50Z', interval_seconds: 30, last_success_at: '2026-11-02T10:59:50Z', next_attempt_at: '2026-11-02T11:00:20Z', consecutive_failures: 0 },
        { group: 'workload', status: 'healthy', latest_run_status: 'success', latest_run_error_category: null, latest_run_at: '2026-11-02T10:59:40Z', interval_seconds: 20, last_success_at: '2026-11-02T10:59:40Z', next_attempt_at: '2026-11-02T11:00:00Z', consecutive_failures: 0 },
      ],
      metrics: [
        { key: 'host.cpu_percent', value: '25.5', unit: 'percent', sampled_at: '2026-11-02T10:59:40Z', quality: 'valid' },
        { key: 'sessions.active', value: '3', unit: 'sessions', sampled_at: '2026-11-02T10:59:35Z', quality: 'observed' },
        { key: 'workload.logical_reads', value: null, unit: 'count_per_second', sampled_at: '2026-11-02T10:59:30Z', quality: 'baseline' },
        { key: 'memory.sga_bytes', value: '1073741824', unit: 'bytes', sampled_at: '2026-11-02T10:59:20Z', quality: 'observed' },
      ],
    },
    {
      id: 'db-b', display_name: 'Secondary database', enabled: true, status: 'degraded', database_name: null,
      database_role: null, open_mode: null, oracle_version: null, instance_name: null,
      last_identity_at: null, last_sample_at: null, last_success_at: '2026-11-02T10:59:10Z',
      collection_groups: [
        { group: 'identity', status: 'healthy', latest_run_status: 'success', latest_run_error_category: null, latest_run_at: '2026-11-02T10:59:10Z', interval_seconds: 30, last_success_at: '2026-11-02T10:59:10Z', next_attempt_at: '2026-11-02T10:59:40Z', consecutive_failures: 0 },
        { group: 'sessions', status: 'unreachable', latest_run_status: 'failed', latest_run_error_category: 'network', latest_run_at: '2026-11-02T10:59:45Z', interval_seconds: 15, last_success_at: null, next_attempt_at: '2026-11-02T11:00:15Z', consecutive_failures: 4 },
      ],
      metrics: [],
    },
  ],
  recent_failures: [{ database_id: 'db-b', display_name: 'Secondary database', group: 'sessions', failed_at: '2026-11-02T10:59:45Z', error_category: 'network' }],
  has_more_failures: false,
}

function renderOverview({ role = 'admin' as const, response = overview }: { role?: 'admin' | 'viewer'; response?: OverviewResponse } = {}) {
  vi.spyOn(api, 'getOverview').mockResolvedValue(response)
  vi.spyOn(api, 'getLiveness').mockResolvedValue({ status: 'ok', checks: null })
  vi.spyOn(api, 'getReadiness').mockResolvedValue({ status: 'ready', checks: { central_database: 'ok' } })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const user = role === 'admin' ? admin : viewer
  return render(<QueryClientProvider client={queryClient}><MemoryRouter><ThemeProvider>
    <AuthContext.Provider value={{ user, csrfToken: user.csrf_token, loading: false, error: null, login: async () => undefined, logout: async () => undefined, refresh: async () => undefined }}>
      <OverviewPage onRefresh={() => undefined} canManageDatabases={role === 'admin'} />
    </AuthContext.Provider>
  </ThemeProvider></MemoryRouter></QueryClientProvider>)
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  window.localStorage.clear()
})

describe('persisted fleet overview', () => {
  it('renders persisted counts, identity, metric values, freshness, and recent failures', async () => {
    renderOverview()
    expect(await screen.findByRole('heading', { name: 'Fleet collection status' })).toBeInTheDocument()
    const targetCards = screen.getByRole('region', { name: 'Fleet database cards' })
    expect(within(targetCards).getByRole('heading', { name: 'Primary database' })).toBeInTheDocument()
    expect(screen.getByText('APPDB · APP1 · 19c')).toBeInTheDocument()
    expect(screen.getByText('25.5%')).toBeInTheDocument()
    expect(screen.getByText('3')).toBeInTheDocument()
    expect(screen.getByText('1 GiB')).toBeInTheDocument()
    expect(screen.getAllByText('—').length).toBeGreaterThan(0)
    expect(within(targetCards).getByText('Healthy')).toBeInTheDocument()
    expect(within(targetCards).getByText('Degraded')).toBeInTheDocument()
    const primaryCard = within(targetCards).getByRole('heading', { name: 'Primary database' }).closest('article')
    expect(primaryCard).not.toBeNull()
    expect(within(primaryCard as HTMLElement).getByText('Identity')).toBeInTheDocument()
    expect(within(primaryCard as HTMLElement).getByText('30s')).toBeInTheDocument()
    expect(within(primaryCard as HTMLElement).getByText('Baseline', { exact: false })).toBeInTheDocument()
    const secondaryCard = within(targetCards).getByRole('heading', { name: 'Secondary database' }).closest('article')
    expect(secondaryCard).not.toBeNull()
    expect(within(secondaryCard as HTMLElement).getByText('4 failed')).toBeInTheDocument()
    expect(within(secondaryCard as HTMLElement).getByText(/Sessions \(network\)/)).toBeInTheDocument()
    const failures = screen.getByRole('region', { name: 'Recent collection failures' })
    expect(within(failures).getByText('Secondary database')).toBeInTheDocument()
    expect(within(failures).getByText('network')).toBeInTheDocument()
    const historyLinks = screen.getAllByRole('link', { name: /Open persisted history/ })
    expect(historyLinks).toHaveLength(2)
    expect(historyLinks.map((link) => link.getAttribute('href'))).toContain('/databases/db-a')
    expect(screen.getByText(/not a live connection test/)).toBeInTheDocument()
  })

  it('does not reveal registered targets or persisted data to Viewers', async () => {
    renderOverview({ role: 'viewer' })
    expect(await screen.findByRole('heading', { name: 'Administrator summary' })).toBeInTheDocument()
    expect(screen.queryByText('Primary database')).not.toBeInTheDocument()
    expect(screen.queryByText('APPDB')).not.toBeInTheDocument()
    expect(api.getOverview).not.toHaveBeenCalled()
  })

  it('filters the included fleet by status and selected target without mutating totals', async () => {
    renderOverview()
    await screen.findByRole('heading', { name: 'Fleet collection status' })
    expect(screen.getByText('Showing 2 of 2 included targets')).toBeInTheDocument()
    fireEvent.change(screen.getByRole('combobox', { name: 'Filter by status' }), { target: { value: 'healthy' } })
    expect(screen.getByText('Showing 1 of 2 included targets')).toBeInTheDocument()
    const targetCards = screen.getByRole('region', { name: 'Fleet database cards' })
    expect(within(targetCards).getByRole('heading', { name: 'Primary database' })).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Fleet database cards' })).queryByRole('heading', { name: 'Secondary database' })).not.toBeInTheDocument()
    fireEvent.change(screen.getByRole('combobox', { name: 'Filter by target' }), { target: { value: 'db-b' } })
    expect(screen.getByText('No targets match these filters.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    const clearedTargetCards = screen.getByRole('region', { name: 'Fleet database cards' })
    expect(within(clearedTargetCards).getByRole('heading', { name: 'Primary database' })).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Fleet database cards' })).getByRole('heading', { name: 'Secondary database' })).toBeInTheDocument()
    expect(screen.getByText('Registered databases')).toBeInTheDocument()
  })

  it('guides administrators to register a target when the registry is empty', async () => {
    renderOverview({ response: { ...overview, registered_targets: 0, enabled_targets: 0, included_targets: 0, healthy: 0, degraded: 0, targets: [], recent_failures: [] } })
    expect(await screen.findByText('Configure a database to begin collecting.')).toBeInTheDocument()
  })

  it('explains that disabled targets are excluded when none are enabled', async () => {
    renderOverview({ response: { ...overview, registered_targets: 2, enabled_targets: 0, included_targets: 0, healthy: 0, degraded: 0, targets: [], recent_failures: [] } })
    expect(await screen.findByText('Enable a registered target to begin collecting.')).toBeInTheDocument()
    expect(screen.getByText(/excluded from the fleet snapshot/)).toBeInTheDocument()
  })
})
