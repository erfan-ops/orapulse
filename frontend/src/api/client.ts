export type HealthStatus = 'ok' | 'ready' | 'not_ready'
export type HealthCheck = 'ok' | 'not_configured' | 'unavailable'

export interface HealthResponse {
  status: HealthStatus
  checks: Record<string, HealthCheck> | null
}

export type UserRole = 'admin' | 'viewer'

export interface AuthenticatedUser {
  authenticated: true
  username: string
  role: UserRole
  csrf_token: string | null
}

export type AuthenticationMode = 'password' | 'sysdba'

export interface Target {
  id: string
  display_name: string
  host: string
  port: number
  service_name: string
  username: string
  authentication_mode: AuthenticationMode
  enabled: boolean
  has_credentials: boolean
}

export interface TargetInput {
  display_name: string
  host: string
  port: number
  service_name: string
  username: string
  password?: string
  authentication_mode: AuthenticationMode
  enabled: boolean
}

export interface TargetConnectionTest {
  success: boolean
  latency_ms: number | null
  database_name: string | null
  service_name: string | null
  instance_name: string | null
  error_category: string | null
}

export interface MetricHistoryPoint {
  sampled_at: string
  value: number | null
  raw_value: number | string | null
  unit: string
  raw_unit: string
  kind: 'gauge' | 'counter'
  quality: string
  dimension: string | null
}

export interface MetricHistorySeries {
  key: string
  dimension: string | null
  unit: string
  kind: 'gauge' | 'counter'
  expected_interval_seconds: number
  points: MetricHistoryPoint[]
}

export interface MetricHistoryResponse {
  database_id: string
  start: string
  end: string
  interval_seconds: number
  max_points_per_series: number
  next_before: string | null
  next_before_id: string | null
  has_more: boolean
  series: MetricHistorySeries[]
}

export interface MetricHistoryQuery {
  keys: string[]
  from: string
  to: string
  interval?: number
  limit?: number
  before?: string
  before_id?: string
}

export interface DiagnosticSnapshotQuery {
  sampled_at?: string
  run_id?: string
  snapshot_count?: number
  limit?: number
  offset?: number
  sort_token?: string
}

export type TopSqlSort = 'elapsed_time_us' | 'cpu_time_us' | 'buffer_gets' | 'executions'

export interface SessionDiagnostic {
  sid: number
  username: string | null
  status: string | null
  program: string | null
  machine: string | null
  sql_id: string | null
  event: string | null
  wait_class: string | null
  blocking_session: number | null
  seconds_in_wait: number | null
  sampled_at: string
}

export interface SessionBlockingPair {
  waiter_sid: number
  waiter_username: string | null
  waiter_sql_id: string | null
  waiter_seconds_in_wait: number | null
  blocker_sid: number
  blocker_username: string | null
  blocker_status: string | null
  blocker_program: string | null
  blocker_in_sample: boolean
  root_blocker_sid: number
}

export interface SessionSnapshotResponse {
  database_id: string
  sampled_at: string | null
  run_id: string | null
  snapshot_count: number | null
  expected_interval_seconds: number
  rows: SessionDiagnostic[]
  blocking_pairs: SessionBlockingPair[]
  capability_status: string | null
  capability_error: string | null
  offset: number
  next_offset: number | null
  has_more: boolean
  row_count: number
}

export interface TablespaceObservation {
  tablespace_name: string
  used_bytes: string
  capacity_bytes: string
  temp_used_bytes: string | null
  used_percent: number | null
  sampled_at: string
}

export interface TablespaceSnapshotResponse {
  database_id: string
  sampled_at: string | null
  run_id: string | null
  snapshot_count: number | null
  tablespaces: TablespaceObservation[]
  offset: number
  next_offset: number | null
  has_more: boolean
  row_count: number
}

export interface TopSqlObservation {
  sql_id: string
  plan_hash_value: string | null
  elapsed_time_us: string | null
  cpu_time_us: string | null
  buffer_gets: string | null
  executions: string | null
  sql_text: string | null
  sampled_at: string
}

export interface TopSqlSnapshotResponse {
  database_id: string
  sampled_at: string | null
  run_id: string | null
  snapshot_count: number | null
  sort_by: TopSqlSort
  ranking_note: string
  capability_status: string | null
  capability_error: string | null
  rows: TopSqlObservation[]
  offset: number
  next_offset: number | null
  next_sort_token: string | null
  has_more: boolean
  row_count: number
}

export type AlertSeverity = 'warning' | 'critical'
export type AlertStatus = 'active' | 'resolved'
export type AlertEventType = 'opened' | 'escalated' | 'resolved' | 'reopened' | 'acknowledged'

export interface AlertView {
  id: string
  target_id: string
  target_name: string
  rule_key: string
  rule_title: string
  dimension: string | null
  severity: AlertSeverity
  status: AlertStatus
  observed_value: string | null
  threshold_value: string | null
  threshold_label: string | null
  detail_code: string | null
  first_occurred_at: string
  last_occurred_at: string
  resolved_at: string | null
  acknowledged_at: string | null
  acknowledged_by: string | null
}

export interface AlertEventView {
  id: string
  event_type: AlertEventType
  severity: AlertSeverity
  occurred_at: string
  actor: string | null
  observed_value: string | null
  threshold_value: string | null
  detail_code: string | null
}

export interface AlertListResponse {
  items: AlertView[]
  total: number
  limit: number
  offset: number
}

export interface AlertDetailResponse {
  alert: AlertView
  events: AlertEventView[]
}

export interface AlertTargetSummary {
  target_id: string
  display_name: string
  active_warning: number
  active_critical: number
}

export interface AlertSummaryResponse {
  active_critical: number
  active_warning: number
  active_total: number
  resolved_total: number
  active_by_rule: Record<string, number>
  targets: AlertTargetSummary[]
}

export interface AlertRuleCatalogItem {
  key: string
  title: string
  description: string
  unit: string | null
  supports_thresholds: boolean
  supports_severity: boolean
}

export interface AlertRuleCatalogResponse {
  rules: AlertRuleCatalogItem[]
}

export interface AlertRuleView {
  key: string
  title: string
  description: string
  unit: string | null
  supports_thresholds: boolean
  supports_severity: boolean
  enabled: boolean
  overridden: boolean
  warning_threshold: string | null
  critical_threshold: string | null
  default_warning_threshold: string | null
  default_critical_threshold: string | null
}

export interface TargetAlertRulesResponse {
  target_id: string
  rules: AlertRuleView[]
}

export interface AlertRuleUpdateInput {
  enabled?: boolean
  warning_threshold?: string | null
  critical_threshold?: string | null
}

export interface AlertQuery {
  status?: AlertStatus
  severity?: AlertSeverity
  target_id?: string
  rule_key?: string
  limit?: number
  offset?: number
}

export interface AlertRuleUpdateResponse {
  rule: AlertRuleView
}

import { ApiError } from './errors'
import { normalizeOverviewResponse } from './overview'
import type { OverviewResponse } from './overview'

const authenticationExpiryListeners = new Set<() => void>()
let authenticationExpiryNotificationPending = false

export function onAuthenticationExpired(listener: () => void): () => void {
  authenticationExpiryListeners.add(listener)
  return () => {
    authenticationExpiryListeners.delete(listener)
  }
}

function notifyAuthenticationExpired(): void {
  if (authenticationExpiryNotificationPending) return
  authenticationExpiryNotificationPending = true
  queueMicrotask(() => {
    authenticationExpiryNotificationPending = false
    for (const listener of authenticationExpiryListeners) listener()
  })
}

const configuredBase = import.meta.env.VITE_API_BASE_URL
const baseUrl = (configuredBase ?? 'http://127.0.0.1:8000').replace(/\/+$/, '')

if (configuredBase) {
  let parsed: URL
  try {
    parsed = new URL(configuredBase)
  } catch {
    throw new Error('VITE_API_BASE_URL must be a valid HTTP(S) origin without credentials.')
  }
  if (
    !['http:', 'https:'].includes(parsed.protocol)
    || parsed.username
    || parsed.password
    || parsed.pathname !== '/'
    || parsed.search
    || parsed.hash
  ) {
    throw new Error('VITE_API_BASE_URL must be an HTTP(S) origin without credentials.')
  }
}

export { ApiError } from './errors'

function isHealthResponse(body: unknown): body is HealthResponse {
  if (typeof body !== 'object' || body === null || !('status' in body) || !('checks' in body)) {
    return false
  }

  const value = body as Record<string, unknown>
  if (!['ok', 'ready', 'not_ready'].includes(String(value.status))) return false
  if (value.checks === null) return true
  if (typeof value.checks !== 'object' || Array.isArray(value.checks)) return false

  return Object.values(value.checks as Record<string, unknown>).every((check) =>
    ['ok', 'not_configured', 'unavailable'].includes(String(check)),
  )
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  csrfToken?: string | null,
): Promise<T> {
  let response: Response
  try {
    const headers = new Headers(init.headers)
    headers.set('Accept', 'application/json')
    if (init.body !== undefined && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json')
    }
    if (csrfToken) headers.set('X-CSRF-Token', csrfToken)
    response = await fetch(`${baseUrl}${path}`, {
      ...init,
      headers,
      credentials: 'include',
    })
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') throw error
    throw new ApiError('Cannot reach the OraPulse API.', 0)
  }

  if (response.status === 204) return undefined as T
  let payload: unknown
  try {
    payload = await response.json()
  } catch {
    throw new ApiError('The OraPulse API returned an invalid response.', response.status)
  }
  if (!response.ok) {
    if (response.status === 401 && path !== '/api/v1/auth/login' && path !== '/api/v1/auth/me') {
      notifyAuthenticationExpired()
    }
    const rawDetail = typeof payload === 'object' && payload !== null && 'detail' in payload
      ? (payload as { detail: unknown }).detail
      : null
    const detail = typeof rawDetail === 'string'
      ? rawDetail
      : Array.isArray(rawDetail)
        ? rawDetail.map((issue) => {
          if (typeof issue !== 'object' || issue === null) return 'Invalid value'
          const field = 'loc' in issue && Array.isArray(issue.loc)
            ? issue.loc.filter((part: unknown): part is string => typeof part === 'string').join('.')
            : ''
          if (/(password|token|secret|credential|key)/i.test(field)) return 'Invalid value'
          if (!('msg' in issue)) return 'Invalid value'
          return typeof issue.msg === 'string' ? issue.msg : 'Invalid value'
        }).join('; ')
        : 'The OraPulse API request failed.'
    throw new ApiError(detail, response.status, response.headers.get('X-Request-ID') ?? undefined)
  }
  return payload as T
}

const DECIMAL_WIRE_VALUE = /^[+-]?(?:(?:\d+(?:\.\d*)?)|(?:\.\d+))(?:[eE][+-]?\d+)?$/

function normalizeHistoryNumber(value: unknown, preserveDecimalString = false): number | string | null {
  if (value === null) return null
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && DECIMAL_WIRE_VALUE.test(value.trim())) {
    if (preserveDecimalString) return value
    const number = Number(value)
    if (Number.isFinite(number)) return number
  }
  throw new ApiError('The OraPulse API returned an invalid response.', 200)
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function normalizeMetricHistoryResponse(payload: unknown): MetricHistoryResponse {
  if (!isRecord(payload) || !Array.isArray(payload.series)) {
    throw new ApiError('The OraPulse API returned an unexpected metric-history response.', 200)
  }
  const series = payload.series.map((item) => {
    if (!isRecord(item) || !Array.isArray(item.points)) {
      throw new ApiError('The OraPulse API returned an unexpected metric-history response.', 200)
    }
    const points = item.points.map((point) => {
      if (!isRecord(point)) {
        throw new ApiError('The OraPulse API returned an unexpected metric-history response.', 200)
      }
      return {
        ...point,
        value: normalizeHistoryNumber(point.value),
        raw_value: normalizeHistoryNumber(point.raw_value, true),
      }
    })
    if (
      typeof item.expected_interval_seconds !== 'number'
      || !Number.isInteger(item.expected_interval_seconds)
      || item.expected_interval_seconds < 1
    ) {
      throw new ApiError('The OraPulse API returned an unexpected metric-history response.', 200)
    }
    return { ...item, points }
  })
  return { ...payload, series } as unknown as MetricHistoryResponse
}

async function getHealth(path: '/health/live' | '/health/ready'): Promise<HealthResponse> {
  let response: Response
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method: 'GET',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })
  } catch {
    throw new ApiError('Cannot reach the OraPulse API.', 0)
  }

  let payload: unknown
  try {
    payload = await response.json()
  } catch {
    throw new ApiError('The OraPulse API returned an invalid response.', response.status)
  }

  if (!isHealthResponse(payload)) {
    throw new ApiError('The OraPulse API returned an unexpected health response.', response.status)
  }

  if (!response.ok && !(response.status === 503 && payload.status === 'not_ready')) {
    throw new ApiError('The OraPulse API request failed.', response.status)
  }

  return payload
}

export const api = {
  getLiveness: (): Promise<HealthResponse> => getHealth('/health/live'),
  getOverview: (): Promise<OverviewResponse> =>
    request<unknown>('/api/v1/overview').then(normalizeOverviewResponse),
  getReadiness: (): Promise<HealthResponse> => getHealth('/health/ready'),
  getCurrentUser: (): Promise<AuthenticatedUser> => request('/api/v1/auth/me'),
  login: (username: string, password: string): Promise<AuthenticatedUser> =>
    request('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  logout: (csrfToken: string): Promise<void> =>
    request('/api/v1/auth/logout', { method: 'POST' }, csrfToken),
  listTargets: (): Promise<Target[]> => request('/api/v1/databases'),
  getMetricHistory: (databaseId: string, query: MetricHistoryQuery, signal?: AbortSignal): Promise<MetricHistoryResponse> => {
    const params = new URLSearchParams()
    for (const key of query.keys) params.append('keys', key)
    params.set('from', query.from)
    params.set('to', query.to)
    if (query.interval !== undefined) params.set('interval', String(query.interval))
    if (query.limit !== undefined) params.set('limit', String(query.limit))
    if (query.before !== undefined) params.set('before', query.before)
    if (query.before_id !== undefined) params.set('before_id', query.before_id)
    return request<unknown>(
      `/api/v1/databases/${encodeURIComponent(databaseId)}/metrics?${params.toString()}`,
      signal ? { signal } : {},
    ).then(normalizeMetricHistoryResponse)
  },
  getSessions: (databaseId: string, query: DiagnosticSnapshotQuery = {}, signal?: AbortSignal): Promise<SessionSnapshotResponse> => {
    const params = new URLSearchParams()
    if (query.sampled_at !== undefined) params.set('sampled_at', query.sampled_at)
    if (query.run_id !== undefined) params.set('run_id', query.run_id)
    if (query.snapshot_count !== undefined) params.set('snapshot_count', String(query.snapshot_count))
    if (query.limit !== undefined) params.set('limit', String(query.limit))
    if (query.offset !== undefined) params.set('offset', String(query.offset))
    return request(`/api/v1/databases/${encodeURIComponent(databaseId)}/sessions?${params}`, signal ? { signal } : {})
  },
  getTablespaces: (databaseId: string, query: DiagnosticSnapshotQuery = {}, signal?: AbortSignal): Promise<TablespaceSnapshotResponse> => {
    const params = new URLSearchParams()
    if (query.sampled_at !== undefined) params.set('sampled_at', query.sampled_at)
    if (query.run_id !== undefined) params.set('run_id', query.run_id)
    if (query.snapshot_count !== undefined) params.set('snapshot_count', String(query.snapshot_count))
    if (query.limit !== undefined) params.set('limit', String(query.limit))
    if (query.offset !== undefined) params.set('offset', String(query.offset))
    return request(`/api/v1/databases/${encodeURIComponent(databaseId)}/tablespaces?${params}`, signal ? { signal } : {})
  },
  getTopSql: (databaseId: string, sortBy: TopSqlSort, query: DiagnosticSnapshotQuery = {}, signal?: AbortSignal): Promise<TopSqlSnapshotResponse> => {
    const params = new URLSearchParams({ sort_by: sortBy })
    if (query.sampled_at !== undefined) params.set('sampled_at', query.sampled_at)
    if (query.run_id !== undefined) params.set('run_id', query.run_id)
    if (query.snapshot_count !== undefined) params.set('snapshot_count', String(query.snapshot_count))
    if (query.limit !== undefined) params.set('limit', String(query.limit))
    if (query.offset !== undefined) params.set('offset', String(query.offset))
    if (query.sort_token !== undefined) params.set('sort_token', query.sort_token)
    return request(`/api/v1/databases/${encodeURIComponent(databaseId)}/top-sql?${params}`, signal ? { signal } : {})
  },
  getTablespaceHistory: (
    databaseId: string,
    query: { tablespace_name: string; from: string; to: string; limit?: number; after?: string; after_id?: string },
    signal?: AbortSignal,
  ): Promise<{
    database_id: string
    tablespace_name: string
    start: string
    end: string
    points: TablespaceObservation[]
    next_after: string | null
    next_after_id: string | null
    row_count: number
    has_more: boolean
  }> => {
    const params = new URLSearchParams({ tablespace_name: query.tablespace_name, from: query.from, to: query.to })
    if (query.limit !== undefined) params.set('limit', String(query.limit))
    if (query.after !== undefined) params.set('after', query.after)
    if (query.after_id !== undefined) params.set('after_id', query.after_id)
    return request(`/api/v1/databases/${encodeURIComponent(databaseId)}/tablespaces/history?${params}`, signal ? { signal } : {})
  },
  createTarget: (target: TargetInput, csrfToken: string): Promise<Target> =>
    request('/api/v1/databases', {
      method: 'POST',
      body: JSON.stringify(target),
    }, csrfToken),
  updateTarget: (id: string, target: TargetInput, csrfToken: string): Promise<Target> =>
    request(`/api/v1/databases/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(target),
    }, csrfToken),
  deleteTarget: (id: string, csrfToken: string): Promise<void> =>
    request(`/api/v1/databases/${encodeURIComponent(id)}`, { method: 'DELETE' }, csrfToken),
  testTarget: (id: string, csrfToken: string): Promise<TargetConnectionTest> =>
    request(`/api/v1/databases/${encodeURIComponent(id)}/test`, {
      method: 'POST',
    }, csrfToken),
  listAlerts: (query: AlertQuery = {}, signal?: AbortSignal): Promise<AlertListResponse> => {
    const params = new URLSearchParams()
    if (query.status !== undefined) params.set('status', query.status)
    if (query.severity !== undefined) params.set('severity', query.severity)
    if (query.target_id !== undefined) params.set('target_id', query.target_id)
    if (query.rule_key !== undefined) params.set('rule_key', query.rule_key)
    if (query.limit !== undefined) params.set('limit', String(query.limit))
    if (query.offset !== undefined) params.set('offset', String(query.offset))
    return request(`/api/v1/alerts?${params.toString()}`, signal ? { signal } : {})
  },
  getAlertSummary: (signal?: AbortSignal): Promise<AlertSummaryResponse> =>
    request('/api/v1/alerts/summary', signal ? { signal } : {}),
  getAlert: (alertId: string, signal?: AbortSignal): Promise<AlertDetailResponse> =>
    request(`/api/v1/alerts/${encodeURIComponent(alertId)}`, signal ? { signal } : {}),
  acknowledgeAlert: (alertId: string, csrfToken: string): Promise<AlertDetailResponse> =>
    request(`/api/v1/alerts/${encodeURIComponent(alertId)}/acknowledge`, { method: 'POST' }, csrfToken),
  getAlertRuleCatalog: (): Promise<AlertRuleCatalogResponse> => request('/api/v1/alert-rules'),
  getTargetAlertRules: (targetId: string, signal?: AbortSignal): Promise<TargetAlertRulesResponse> =>
    request(`/api/v1/databases/${encodeURIComponent(targetId)}/alert-rules`, signal ? { signal } : {}),
  updateTargetAlertRule: (
    targetId: string,
    ruleKey: string,
    input: AlertRuleUpdateInput,
    csrfToken: string,
  ): Promise<AlertRuleUpdateResponse> =>
    request(`/api/v1/databases/${encodeURIComponent(targetId)}/alert-rules/${encodeURIComponent(ruleKey)}`, {
      method: 'PATCH',
      body: JSON.stringify(input),
    }, csrfToken),
  resetTargetAlertRule: (
    targetId: string,
    ruleKey: string,
    csrfToken: string,
  ): Promise<AlertRuleUpdateResponse> =>
    request(`/api/v1/databases/${encodeURIComponent(targetId)}/alert-rules/${encodeURIComponent(ruleKey)}`, {
      method: 'DELETE',
    }, csrfToken),
}
