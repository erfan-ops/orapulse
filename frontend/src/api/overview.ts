import { ApiError } from './errors'

export interface OverviewMetric {
  key: string
  value: string | null
  unit: string
  sampled_at: string
  quality: string
}

export type OverviewTargetStatus = 'healthy' | 'degraded' | 'unreachable' | 'no_recent_success' | 'stale' | 'unavailable'

export interface OverviewTarget {
  id: string
  display_name: string
  enabled: boolean
  status: OverviewTargetStatus
  database_name: string | null
  database_role: string | null
  open_mode: string | null
  oracle_version: string | null
  instance_name: string | null
  last_identity_at: string | null
  last_sample_at: string | null
  last_success_at: string | null
  latest_run_status: 'success' | 'partial' | 'failed' | null
  latest_run_error_category: string | null
  metrics: OverviewMetric[]
}

export interface OverviewCollectionFailure {
  database_id: string
  display_name: string
  group: string
  failed_at: string
  error_category: string | null
}

export interface OverviewResponse {
  generated_at: string
  stale_after_seconds: number
  total_targets: number
  included_targets: number
  has_more_targets: boolean
  healthy: number
  degraded: number
  unreachable: number
  no_recent_success: number
  stale: number
  unavailable: number
  targets: OverviewTarget[]
  recent_failures: OverviewCollectionFailure[]
  has_more_failures: boolean
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === 'string'
}

function isNonNegativeInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0
}

function isOverviewMetric(value: unknown): value is OverviewMetric {
  return isRecord(value)
    && typeof value.key === 'string'
    && isNullableString(value.value)
    && typeof value.unit === 'string'
    && typeof value.sampled_at === 'string'
    && typeof value.quality === 'string'
}

function isOverviewTarget(value: unknown): value is OverviewTarget {
  return isRecord(value)
    && typeof value.id === 'string'
    && typeof value.display_name === 'string'
    && typeof value.enabled === 'boolean'
    && ['healthy', 'degraded', 'unreachable', 'no_recent_success', 'stale', 'unavailable'].includes(String(value.status))
    && isNullableString(value.database_name)
    && isNullableString(value.database_role)
    && isNullableString(value.open_mode)
    && isNullableString(value.oracle_version)
    && isNullableString(value.instance_name)
    && isNullableString(value.last_identity_at)
    && isNullableString(value.last_sample_at)
    && isNullableString(value.last_success_at)
    && (value.latest_run_status === null || ['success', 'partial', 'failed'].includes(String(value.latest_run_status)))
    && (value.latest_run_error_category === null || (typeof value.latest_run_error_category === 'string' && /^[a-z_]{1,64}$/.test(value.latest_run_error_category)))
    && Array.isArray(value.metrics)
    && value.metrics.every(isOverviewMetric)
}

function isOverviewFailure(value: unknown): value is OverviewCollectionFailure {
  return isRecord(value)
    && typeof value.database_id === 'string'
    && typeof value.display_name === 'string'
    && typeof value.group === 'string'
    && typeof value.failed_at === 'string'
    && (value.error_category === null || (typeof value.error_category === 'string' && /^[a-z_]{1,64}$/.test(value.error_category)))
}

export function isOverviewResponse(value: unknown): value is OverviewResponse {
  return isRecord(value)
    && typeof value.generated_at === 'string'
    && isNonNegativeInteger(value.stale_after_seconds)
    && isNonNegativeInteger(value.total_targets)
    && isNonNegativeInteger(value.included_targets)
    && typeof value.has_more_targets === 'boolean'
    && isNonNegativeInteger(value.healthy)
    && isNonNegativeInteger(value.degraded)
    && isNonNegativeInteger(value.unreachable)
    && isNonNegativeInteger(value.no_recent_success)
    && isNonNegativeInteger(value.stale)
    && isNonNegativeInteger(value.unavailable)
    && Array.isArray(value.targets)
    && value.targets.every(isOverviewTarget)
    && Array.isArray(value.recent_failures)
    && value.recent_failures.every(isOverviewFailure)
    && typeof value.has_more_failures === 'boolean'
}

export function normalizeOverviewResponse(payload: unknown): OverviewResponse {
  if (!isOverviewResponse(payload)) {
    throw new ApiError('The OraPulse API returned an unexpected fleet-overview response.', 200)
  }
  return payload
}
