import { ApiError } from './errors'

export interface OverviewMetric {
  key: string
  value: string | null
  unit: string
  sampled_at: string
  quality: string
}

export type OverviewTargetStatus = 'healthy' | 'degraded' | 'unreachable' | 'no_recent_success' | 'stale' | 'unavailable'
export type OverviewRunStatus = 'success' | 'partial' | 'failed'

export interface OverviewCollectionGroup {
  group: string
  status: OverviewTargetStatus
  latest_run_status: OverviewRunStatus | null
  latest_run_error_category: string | null
  latest_run_at: string | null
  interval_seconds: number | null
  last_success_at: string | null
  next_attempt_at: string | null
  consecutive_failures: number
}

export interface OverviewTarget {
  id: string
  display_name: string
  enabled: boolean
  status: OverviewTargetStatus
  collection_groups: OverviewCollectionGroup[]
  database_name: string | null
  database_role: string | null
  open_mode: string | null
  oracle_version: string | null
  instance_name: string | null
  last_identity_at: string | null
  last_sample_at: string | null
  last_success_at: string | null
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
  registered_targets: number
  enabled_targets: number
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

const TARGET_STATUSES: readonly OverviewTargetStatus[] = [
  'healthy',
  'degraded',
  'unreachable',
  'no_recent_success',
  'stale',
  'unavailable',
]
const RUN_STATUSES: readonly OverviewRunStatus[] = ['success', 'partial', 'failed']
const SAFE_CATEGORY = /^[a-z_]{1,64}$/

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === 'string'
}

function isNonNegativeInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0
}

function isTargetStatus(value: unknown): value is OverviewTargetStatus {
  return TARGET_STATUSES.includes(value as OverviewTargetStatus)
}

function isOverviewMetric(value: unknown): value is OverviewMetric {
  return isRecord(value)
    && typeof value.key === 'string'
    && isNullableString(value.value)
    && typeof value.unit === 'string'
    && typeof value.sampled_at === 'string'
    && typeof value.quality === 'string'
}

function isOverviewGroup(value: unknown): value is OverviewCollectionGroup {
  return isRecord(value)
    && typeof value.group === 'string'
    && isTargetStatus(value.status)
    && (value.latest_run_status === null || RUN_STATUSES.includes(value.latest_run_status as OverviewRunStatus))
    && (value.latest_run_error_category === null
      || (typeof value.latest_run_error_category === 'string' && SAFE_CATEGORY.test(value.latest_run_error_category)))
    && isNullableString(value.latest_run_at)
    && (value.interval_seconds === null || isNonNegativeInteger(value.interval_seconds))
    && isNullableString(value.last_success_at)
    && isNullableString(value.next_attempt_at)
    && isNonNegativeInteger(value.consecutive_failures)
}

function isOverviewTarget(value: unknown): value is OverviewTarget {
  return isRecord(value)
    && typeof value.id === 'string'
    && typeof value.display_name === 'string'
    && typeof value.enabled === 'boolean'
    && isTargetStatus(value.status)
    && Array.isArray(value.collection_groups)
    && value.collection_groups.every(isOverviewGroup)
    && isNullableString(value.database_name)
    && isNullableString(value.database_role)
    && isNullableString(value.open_mode)
    && isNullableString(value.oracle_version)
    && isNullableString(value.instance_name)
    && isNullableString(value.last_identity_at)
    && isNullableString(value.last_sample_at)
    && isNullableString(value.last_success_at)
    && Array.isArray(value.metrics)
    && value.metrics.every(isOverviewMetric)
}

function isOverviewFailure(value: unknown): value is OverviewCollectionFailure {
  return isRecord(value)
    && typeof value.database_id === 'string'
    && typeof value.display_name === 'string'
    && typeof value.group === 'string'
    && typeof value.failed_at === 'string'
    && (value.error_category === null || (typeof value.error_category === 'string' && SAFE_CATEGORY.test(value.error_category)))
}

export function isOverviewResponse(value: unknown): value is OverviewResponse {
  return isRecord(value)
    && typeof value.generated_at === 'string'
    && isNonNegativeInteger(value.registered_targets)
    && isNonNegativeInteger(value.enabled_targets)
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
