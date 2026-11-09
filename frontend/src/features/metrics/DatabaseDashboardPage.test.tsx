import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../api/client'
import type { MetricHistoryQuery, MetricHistoryResponse, SessionBlockingPair, SessionDiagnostic, Target, TopSqlObservation } from '../../api/client'
import { AuthContext } from '../auth/auth-context'
import { ThemeProvider } from '../theme/ThemeProvider'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { DatabaseDashboardPage } from './DatabaseDashboardPage'
import { CHART_PALETTES } from './chartOptions'

vi.mock('echarts-for-react', () => ({
  default: (props: {
    role?: string
    'aria-label'?: string
    option?: { color?: string[]; series?: { itemStyle?: { color?: string } }[] }
  }) => (
    <div
      role={props.role}
      aria-label={props['aria-label']}
      data-chart-color={props.option?.series?.[0]?.itemStyle?.color ?? props.option?.color?.[0]}
    />
  ),
}))

const target: Target = {
  id: 'db-a', display_name: 'Main database', host: 'localhost', port: 1521, service_name: 'test', username: 'monitor',
  authentication_mode: 'password', enabled: true, has_credentials: true,
}
const viewer = { authenticated: true as const, username: 'reader', role: 'viewer' as const, csrf_token: null }
const admin = { authenticated: true as const, username: 'operator', role: 'admin' as const, csrf_token: 'csrf' }

function metric(key: string, unit: string, value: number | null, sampledAt = '2026-10-30T11:59:00Z') {
  const kind = unit === 'percent' || unit === 'sessions' || unit === 'bytes' ? 'gauge' as const : 'counter' as const
  return {
    key, dimension: null, unit, kind, expected_interval_seconds: 20,
    points: [{ sampled_at: sampledAt, value, raw_value: value, unit, raw_unit: unit, kind, quality: value === null ? 'baseline' : 'observed', dimension: null }],
  }
}

function history(databaseId: string, overrides: Partial<MetricHistoryResponse> = {}): MetricHistoryResponse {
  return {
    database_id: databaseId, start: '2026-10-30T11:00:00Z', end: '2026-10-30T12:00:00Z', interval_seconds: 0,
    max_points_per_series: 2000, next_before: null, next_before_id: null, has_more: false,
    series: [
      metric('host.cpu_percent', 'percent', 25),
      metric('sessions.active', 'sessions', 3),
      metric('memory.sga_bytes', 'bytes', 2 ** 30),
      metric('memory.pga_allocated_bytes', 'bytes', 2 ** 29),
      metric('memory.pga_inuse_bytes', 'bytes', 2 ** 28),
      metric('workload.logical_reads', 'count_per_second', 12),
    ],
    ...overrides,
  }
}

function renderDashboard({
  role = 'viewer',
  comparisonIds = [],
  responseFor = (id: string) => history(id),
  targets = [target],
  preloadedTargets,
  onDatabaseSelect = () => undefined,
  databaseId = 'db-a',
  topSqlRows = [],
  sessionRows = [],
  blockingPairs = [],
  capabilityStatus = 'available',
  capabilityError = null,
}: {
  role?: 'viewer' | 'admin'
  comparisonIds?: readonly string[]
  responseFor?: (id: string, query: MetricHistoryQuery) => MetricHistoryResponse | Promise<MetricHistoryResponse>
  targets?: Target[]
  preloadedTargets?: Target[]
  onDatabaseSelect?: (databaseId: string) => void
  databaseId?: string
  topSqlRows?: TopSqlObservation[]
  sessionRows?: SessionDiagnostic[]
  blockingPairs?: SessionBlockingPair[]
  capabilityStatus?: string
  capabilityError?: string | null
} = {}) {
  vi.spyOn(api, 'getMetricHistory').mockImplementation(async (id, query) => responseFor(id, query))
  vi.spyOn(api, 'getSessions').mockImplementation(async (id) => ({
    database_id: id,
    sampled_at: null,
    run_id: null,
    snapshot_count: null,
    expected_interval_seconds: 15,
    rows: sessionRows,
    blocking_pairs: blockingPairs,
    capability_status: capabilityStatus,
    capability_error: capabilityError,
    offset: 0,
    next_offset: null,
    has_more: false,
    row_count: sessionRows.length,
  }))
  vi.spyOn(api, 'listTargets').mockResolvedValue(targets)
  vi.spyOn(api, 'getTopSql').mockImplementation(async (id, sortBy) => ({
    database_id: id,
    sampled_at: null,
    run_id: null,
    snapshot_count: null,
    sort_by: sortBy,
    ranking_note: 'Bounded test ranking.',
    capability_status: capabilityStatus,
    capability_error: capabilityError,
    rows: topSqlRows,
    offset: 0,
    next_offset: null,
    next_sort_token: null,
    has_more: false,
    row_count: 0,
  }))
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  if (preloadedTargets) queryClient.setQueryData(['targets'], preloadedTargets)
  const user = role === 'admin' ? admin : viewer
  return render(<QueryClientProvider client={queryClient}><MemoryRouter initialEntries={[`/databases/${encodeURIComponent(databaseId)}`]}><ThemeProvider>
    <AuthContext.Provider value={{ user, csrfToken: user.csrf_token, loading: false, error: null, login: async () => undefined, logout: async () => undefined, refresh: async () => undefined }}>
      <Routes><Route path="/databases/:databaseId" element={<DatabaseDashboardPage comparisonIds={comparisonIds} onDatabaseSelect={onDatabaseSelect} />} /></Routes>
    </AuthContext.Provider>
  </ThemeProvider></MemoryRouter></QueryClientProvider>)
}

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  window.localStorage.clear()
})

describe('database metric dashboard', () => {
  it('requests persisted metric history for a Viewer and renders real values', async () => {
    renderDashboard()
    await screen.findByRole('img', { name: /CPU utilization/ })
    const summary = screen.getByRole('region', { name: 'Latest persisted observations' })
    expect(within(summary).getByLabelText('Host CPU')).toHaveTextContent('25%')
    expect(within(summary).getByLabelText('SGA')).toHaveTextContent('1GiB')
    expect(api.getMetricHistory).toHaveBeenCalledWith('db-a', expect.objectContaining({ keys: expect.arrayContaining(['host.cpu_percent', 'memory.sga_bytes']), interval: 0, limit: 2000 }), expect.any(AbortSignal))
    expect(api.listTargets).not.toHaveBeenCalled()
  })

  it('requests waits, storage, and SQL rates while rendering their distinct units and scope notes', async () => {
    const responseFor = (id: string, query: MetricHistoryQuery): MetricHistoryResponse => {
      if (query.keys.includes('waits.time_waited')) return history(id, { series: [{
        key: 'waits.time_waited', dimension: 'User I/O', unit: 'centiseconds_per_second', kind: 'counter', expected_interval_seconds: 45,
        points: [{ sampled_at: query.to, value: 5, raw_value: '1200', unit: 'centiseconds_per_second', raw_unit: 'centiseconds', kind: 'counter', quality: 'valid', dimension: 'User I/O' }],
      }] })
      if (query.keys.includes('storage.tablespace_used_bytes')) return history(id, { series: [
        { key: 'storage.tablespace_used_bytes', dimension: 'USERS', unit: 'bytes', kind: 'gauge', expected_interval_seconds: 300, points: [{ sampled_at: query.to, value: 50 * 1024 ** 3, raw_value: '53687091200', unit: 'bytes', raw_unit: 'bytes', kind: 'gauge', quality: 'observed', dimension: 'USERS' }] },
        { key: 'storage.tablespace_capacity_bytes', dimension: 'USERS', unit: 'bytes', kind: 'gauge', expected_interval_seconds: 300, points: [{ sampled_at: query.to, value: 100 * 1024 ** 3, raw_value: '107374182400', unit: 'bytes', raw_unit: 'bytes', kind: 'gauge', quality: 'observed', dimension: 'USERS' }] },
      ] })
      if (query.keys.includes('storage.temp_used_bytes')) return history(id, { series: [{
        key: 'storage.temp_used_bytes', dimension: 'TEMP', unit: 'bytes', kind: 'gauge', expected_interval_seconds: 300,
        points: [{ sampled_at: query.to, value: 10 * 1024 ** 3, raw_value: '10737418240', unit: 'bytes', raw_unit: 'bytes', kind: 'gauge', quality: 'observed', dimension: 'TEMP' }],
      }] })
      if (query.keys.includes('top_sql.elapsed_time_us')) return history(id, { series: [{
        key: 'top_sql.elapsed_time_us', dimension: 'abc123', unit: 'microseconds_per_second', kind: 'counter', expected_interval_seconds: 60,
        points: [{ sampled_at: query.to, value: 12_000, raw_value: '1200000', unit: 'microseconds_per_second', raw_unit: 'microseconds', kind: 'counter', quality: 'valid', dimension: 'abc123' }],
      }] })
      return history(id)
    }
    renderDashboard({
      role: 'admin',
      responseFor,
      targets: [{ ...target, id: 'db-0', display_name: 'Earlier palette target' }, target],
    })
    await screen.findByRole('heading', { name: 'Wait pressure' })
    expect(await screen.findByRole('heading', { name: 'Tablespace capacity and temporary use' })).toBeInTheDocument()
    expect(screen.getByText(/Temporary used bytes only/)).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Observed SQL workload' })).toBeInTheDocument()
    expect(screen.getByText(/not a global ranking/)).toBeInTheDocument()
    const chosenColor = CHART_PALETTES.dark[1]
    for (const name of [
      /Latest wait-time rates/,
      /Selected wait-class trend/,
      /Used space/,
      /Utilization history/,
      /SQL IDs/,
    ]) {
      expect(await screen.findByRole('img', { name })).toHaveAttribute('data-chart-color', chosenColor)
    }
    const requests = vi.mocked(api.getMetricHistory).mock.calls.map((call) => call[1].keys)
    expect(requests.some((keys) => keys.includes('waits.time_waited'))).toBe(true)
    expect(requests.some((keys) => keys.includes('storage.tablespace_used_bytes') && keys.includes('storage.tablespace_capacity_bytes'))).toBe(true)
    expect(requests.some((keys) => keys.includes('storage.temp_used_bytes'))).toBe(true)
    expect(requests.some((keys) => keys.includes('top_sql.elapsed_time_us'))).toBe(true)
  })

  it('keeps null latest observations unavailable instead of carrying the prior number forward', async () => {
    const response = history('db-a', { series: [
      metric('host.cpu_percent', 'percent', 70),
      { ...metric('sessions.active', 'sessions', 3), points: [
        { ...metric('sessions.active', 'sessions', 3).points[0]!, sampled_at: '2026-10-30T11:58:00Z' },
        { ...metric('sessions.active', 'sessions', null).points[0]!, sampled_at: '2026-10-30T11:59:00Z' },
      ] },
    ] })
    renderDashboard({ responseFor: () => response })
    const summary = screen.getByRole('region', { name: 'Latest persisted observations' })
    await screen.findByRole('img', { name: /CPU utilization/ })
    const sessions = within(summary).getByLabelText('Active sessions')
    expect(sessions.querySelector('.metric-card__value')).toHaveTextContent('—')
    expect(sessions).not.toHaveTextContent('3 sessions')
  })

  it('advances the fixed UTC window on refresh and refetches within the same minute', async () => {
    let currentTime = Date.parse('2026-10-30T12:00:10Z')
    vi.spyOn(Date, 'now').mockImplementation(() => currentTime)
    const requestedBounds: Array<{ from: string; to: string }> = []
    const responseFor = (id: string, query: MetricHistoryQuery) => {
      if (query.keys.includes('host.cpu_percent')) requestedBounds.push({ from: query.from, to: query.to })
      return history(id)
    }
    renderDashboard({ responseFor })
    await screen.findByRole('img', { name: /CPU utilization/ })
    expect(requestedBounds[0]?.to).toBe('2026-10-30T12:00:00.000Z')

    await act(async () => {
      currentTime = Date.parse('2026-10-30T12:01:05Z')
      fireEvent.click(screen.getByRole('button', { name: 'Refresh metric history' }))
    })
    await waitFor(() => expect(requestedBounds.some(({ to }) => to === '2026-10-30T12:01:00.000Z')).toBe(true))

    await act(async () => {
      currentTime = Date.parse('2026-10-30T12:01:20Z')
      fireEvent.click(screen.getByRole('button', { name: 'Refresh metric history' }))
    })
    await waitFor(() => expect(requestedBounds.filter(({ to }) => to === '2026-10-30T12:01:00.000Z')).toHaveLength(2))
  })

  it('disables dense unsupported ranges with a readable explanation', async () => {
    renderDashboard()
    await screen.findByRole('img', { name: /CPU utilization/ })
    expect(screen.getByRole('button', { name: /24 hours, unavailable/ })).toBeDisabled()
    expect(screen.getByText(/Longer ranges need safe full-window aggregation/)).toBeInTheDocument()
  })

  it('does not show partial comparison history when one target fails', async () => {
    const second = { ...target, id: 'db-b', display_name: 'Secondary database' }
    renderDashboard({ role: 'admin', comparisonIds: ['db-b'], targets: [target, second], responseFor: async (id) => {
      if (id === 'db-b') throw new Error('offline')
      return history(id)
    } })
    const alerts = await screen.findAllByRole('alert')
    expect(alerts.length).toBeGreaterThan(0)
    expect((await screen.findAllByText('Metric history is unavailable')).length).toBeGreaterThan(0)
    expect(screen.queryByRole('img', { name: /CPU utilization/ })).not.toBeInTheDocument()
    const summary = screen.getByRole('region', { name: 'Latest persisted observations' })
    expect(within(summary).getByLabelText('Host CPU')).toHaveTextContent('—')
  })

  it('keeps a cached complete chart visible after a failed refresh', async () => {
    let rejectRefresh: ((error: Error) => void) | undefined
    let baseQueryCall = 0
    renderDashboard({ responseFor: async (id, query) => {
      if (!query.keys.includes('host.cpu_percent')) return history(id)
      baseQueryCall += 1
      if (baseQueryCall === 1) return history(id)
      return new Promise<MetricHistoryResponse>((_resolve, reject) => { rejectRefresh = reject })
    } })
    expect(await screen.findByRole('img', { name: /CPU utilization/ })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Refresh metric history' }))
    await waitFor(() => expect(rejectRefresh).toBeDefined())
    rejectRefresh?.(new Error('temporary network failure'))
    const staleStates = await screen.findAllByText('Refresh failed; showing prior samples')
    expect(staleStates.length).toBeGreaterThan(0)
    expect(screen.getByRole('img', { name: /CPU utilization/ })).toBeInTheDocument()
  })

  it('normalizes numeric Decimal strings for cards and charts at the API boundary', async () => {
    const value = (series: ReturnType<typeof metric>) => ({
      ...series,
      points: series.points.map((point) => ({ ...point, value: point.value === null ? null : String(point.value), raw_value: point.raw_value === null ? null : String(point.raw_value) })),
    })
    const normalize = (response: MetricHistoryResponse): MetricHistoryResponse => ({
      ...response,
      series: response.series.map((item) => ({
        ...item,
        points: item.points.map((point) => ({ ...point, value: point.value === null ? null : Number(point.value) })),
      })),
    })
    const wireResponse = {
      ...history('db-a'),
      series: [
        value(metric('host.cpu_percent', 'percent', 42.5)),
        value(metric('sessions.active', 'sessions', 7)),
        value(metric('memory.sga_bytes', 'bytes', 2 ** 30)),
        value(metric('memory.pga_allocated_bytes', 'bytes', 2 ** 29)),
        value(metric('memory.pga_inuse_bytes', 'bytes', 2 ** 28)),
        value(metric('workload.logical_reads', 'count_per_second', 12)),
      ],
    } as unknown as MetricHistoryResponse
    const getMetricHistory = vi.spyOn(api, 'getMetricHistory').mockImplementation(async () => normalize(wireResponse))
    vi.spyOn(api, 'listTargets').mockResolvedValue([target])
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={queryClient}><MemoryRouter initialEntries={['/databases/db-a']}><ThemeProvider>
      <AuthContext.Provider value={{ user: viewer, csrfToken: null, loading: false, error: null, login: async () => undefined, logout: async () => undefined, refresh: async () => undefined }}>
        <Routes><Route path="/databases/:databaseId" element={<DatabaseDashboardPage />} /></Routes>
      </AuthContext.Provider>
    </ThemeProvider></MemoryRouter></QueryClientProvider>)
    await screen.findByRole('img', { name: /CPU utilization/ })
    expect(screen.getByLabelText('Host CPU')).toHaveTextContent('42.5%')
    expect(screen.getByLabelText('SGA')).toHaveTextContent('1GiB')
    expect(getMetricHistory).toHaveBeenCalled()
  })

  it('shows an incompatible-unit error without building an invalid chart', async () => {
    const invalid = history('db-a', { series: [
      metric('host.cpu_percent', 'bytes', 25),
      metric('sessions.active', 'sessions', 3),
      metric('memory.sga_bytes', 'bytes', 2 ** 30),
      metric('memory.pga_allocated_bytes', 'bytes', 2 ** 29),
      metric('memory.pga_inuse_bytes', 'bytes', 2 ** 28),
      metric('workload.logical_reads', 'count_per_second', 12),
    ] })
    renderDashboard({ responseFor: () => invalid })
    const errors = await screen.findAllByRole('alert')
    expect(errors.some((element) => element.textContent?.includes('Metric units did not match'))).toBe(true)
    expect(screen.queryByRole('img', { name: /CPU utilization/ })).not.toBeInTheDocument()
  })

  it('hides cached Admin registry labels from a Viewer on a known detail route', async () => {
    renderDashboard({
      role: 'viewer',
      comparisonIds: ['db-b'],
      preloadedTargets: [target, { ...target, id: 'db-b', display_name: 'Secret Admin label' }],
    })
    await screen.findByRole('img', { name: /CPU utilization/ })
    expect(screen.queryByText('Secret Admin label')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Database history.' })).toBeInTheDocument()
    const dashboardCalls = vi.mocked(api.getMetricHistory).mock.calls.filter(([, query]) => query.keys.includes('host.cpu_percent'))
    expect(dashboardCalls).toHaveLength(1)
    expect(dashboardCalls[0]?.[0]).toBe('db-a')
    expect(api.listTargets).not.toHaveBeenCalled()
  })

  it('shows an unsupported Admin primary alone and does not cycle comparison colors', async () => {
    const paletteTargets = Array.from({ length: 12 }, (_, index) => ({
      ...target,
      id: `db-${String(index).padStart(2, '0')}`,
      display_name: `Palette slot ${index + 1}`,
    }))
    const unsupported = { ...target, id: 'db-z', display_name: 'Unsupported primary' }
    vi.spyOn(api, 'getMetricHistory').mockImplementation(async (id) => history(id))
    vi.spyOn(api, 'listTargets').mockResolvedValue([unsupported, ...paletteTargets])
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={queryClient}><MemoryRouter initialEntries={['/databases/db-z']}><ThemeProvider>
      <AuthContext.Provider value={{ user: admin, csrfToken: admin.csrf_token, loading: false, error: null, login: async () => undefined, logout: async () => undefined, refresh: async () => undefined }}>
        <Routes><Route path="/databases/:databaseId" element={<DatabaseDashboardPage comparisonIds={paletteTargets.slice(0, 4).map((item) => item.id)} />} /></Routes>
      </AuthContext.Provider>
    </ThemeProvider></MemoryRouter></QueryClientProvider>)
    await screen.findByRole('img', { name: /CPU utilization/ })
    expect(screen.getAllByText(/outside the validated comparison palette/).length).toBeGreaterThan(0)
    const dashboardCalls = vi.mocked(api.getMetricHistory).mock.calls.filter(([, query]) => query.keys.includes('host.cpu_percent'))
    expect(dashboardCalls).toHaveLength(1)
    expect(dashboardCalls[0]?.[0]).toBe('db-z')
    expect(screen.getAllByText(/Persisted observations for Unsupported primary/).length).toBeGreaterThan(0)
  })

  it('compares only two additional palette targets even if shell state is oversized', async () => {
    const registered = ['db-a', 'db-b', 'db-c', 'db-d', 'db-e'].map((id) => ({ ...target, id, display_name: `Target ${id}` }))
    renderDashboard({ role: 'admin', comparisonIds: ['db-b', 'db-c', 'db-d', 'db-e'], targets: registered })
    await screen.findByRole('img', { name: /CPU utilization/ })
    const dashboardCalls = vi.mocked(api.getMetricHistory).mock.calls.filter(([, query]) => query.keys.includes('host.cpu_percent'))
    expect(dashboardCalls.map(([id]) => id).sort()).toEqual(['db-a', 'db-b', 'db-c'])
  })

  it('updates the scope callback for a directly loaded database route', async () => {
    const onDatabaseSelect = vi.fn()
    renderDashboard({ onDatabaseSelect })
    await screen.findByRole('img', { name: /CPU utilization/ })
    expect(onDatabaseSelect).toHaveBeenCalledWith('db-a')
  })

  it('renders bounded SQL text as escaped plain text and shows blocker relationships', async () => {
    const unsafeText = '<img src=x onerror="window.__orapulseXss=1"> SELECT 1 FROM dual'
    const session: SessionDiagnostic = {
      sid: 21, username: 'APP', status: 'ACTIVE', program: 'app.exe', machine: 'app-host', sql_id: 'abc123',
      event: 'enq: TX - row lock contention', wait_class: 'Application', blocking_session: 10, seconds_in_wait: 42,
      sampled_at: '2026-10-30T11:59:00Z',
    }
    const blocker: SessionDiagnostic = {
      sid: 10, username: 'BATCH', status: 'INACTIVE', program: 'batch.exe', machine: 'batch-host', sql_id: null,
      event: 'SQL*Net message from client', wait_class: 'Idle', blocking_session: null, seconds_in_wait: 0,
      sampled_at: '2026-10-30T11:59:00Z',
    }
    const pair: SessionBlockingPair = {
      waiter_sid: 21, waiter_username: 'APP', waiter_sql_id: 'abc123', waiter_seconds_in_wait: 42,
      blocker_sid: 10, blocker_username: 'BATCH', blocker_status: 'INACTIVE', blocker_program: 'batch.exe',
      blocker_in_sample: true, root_blocker_sid: 10,
    }
    const row: TopSqlObservation = {
      sql_id: 'abc123', plan_hash_value: '987654321', elapsed_time_us: '1200000', cpu_time_us: '800000',
      buffer_gets: '1500', executions: '12', sql_text: unsafeText, sampled_at: '2026-10-30T11:59:00Z',
    }
    const { container } = renderDashboard({
      role: 'admin',
      topSqlRows: [row],
      sessionRows: [session, blocker],
      blockingPairs: [pair],
    })
    await screen.findByRole('img', { name: /CPU utilization/ })
    expect(await screen.findByText('SQL text (bounded)')).toBeInTheDocument()
    expect(screen.getByText(unsafeText)).toBeInTheDocument()
    expect(container.querySelector('img')).toBeNull()
    expect(screen.getByText('987654321')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Blockers and waiters in this snapshot' })).toBeInTheDocument()
    const blockingTable = screen.getByRole('table', { name: 'Blocker to waiter relationships' })
    expect(within(blockingTable).getByText('42')).toBeInTheDocument()
    expect(within(blockingTable).getAllByText('10').length).toBeGreaterThan(0)
  })

  it('reports the collector capability status when a diagnostic source is unavailable', async () => {
    renderDashboard({
      role: 'admin',
      capabilityStatus: 'insufficient_privileges',
      capabilityError: 'insufficient_privileges',
    })
    await screen.findByRole('img', { name: /CPU utilization/ })
    const notices = await screen.findAllByText('Collector capability: insufficient privileges')
    expect(notices.length).toBeGreaterThan(0)
    expect(screen.getAllByText(/was denied a privilege required by this fixed source/).length).toBeGreaterThan(0)
    expect(screen.queryByText('No sampled active or blocked sessions')).toBeNull()
  })
})
