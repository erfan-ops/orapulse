import { ArrowUpRight, Database } from 'lucide-react'
import { Link } from 'react-router-dom'
import { formatLocalTimestamp } from '../metrics/chartOptions'
import type { OverviewCollectionGroup, OverviewTarget } from '../../api/overview'

export interface TargetTableRow {
  target: OverviewTarget
  status: OverviewTarget['status']
}

const METRIC_LABELS = [
  ['host.cpu_percent', 'CPU'],
  ['sessions.active', 'Active sessions'],
  ['workload.logical_reads', 'Logical reads/s'],
  ['memory.sga_bytes', 'SGA'],
] as const

const GROUP_LABELS: Record<string, string> = {
  identity: 'Identity',
  sessions: 'Sessions',
  workload: 'Workload',
  waits: 'Waits',
  memory: 'Memory',
  storage: 'Storage',
  top_sql: 'Top SQL',
}

const STATUS_LABELS: Record<OverviewTarget['status'], string> = {
  healthy: 'Healthy',
  degraded: 'Degraded',
  unreachable: 'Unreachable',
  no_recent_success: 'No successful collection',
  stale: 'Collection stale',
  unavailable: 'Unavailable',
}

const QUALITY_LABELS: Record<string, string> = {
  valid: 'Valid',
  observed: 'Observed',
  valid_rate: 'Rate',
  baseline: 'Baseline',
  reset: 'Reset',
  stale: 'Stale',
}

function statusClass(status: OverviewTarget['status']): string {
  return status.replaceAll('_', '-')
}

function metricValue(target: OverviewTarget, key: string): string {
  const metric = target.metrics.find((item) => item.key === key)
  if (!metric || metric.value === null) return '—'
  const value = Number(metric.value)
  if (!Number.isFinite(value)) return '—'
  if (metric.unit === 'percent') return `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(value)}%`
  if (metric.unit === 'sessions') return new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 }).format(value)
  if (metric.unit === 'bytes') return `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(value / (1024 ** 3))} GiB`
  if (metric.unit === 'count_per_second') return `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(value)}/s`
  return '—'
}

function metricSampleNote(target: OverviewTarget, key: string): string | null {
  const metric = target.metrics.find((item) => item.key === key)
  if (!metric) return null
  const quality = QUALITY_LABELS[metric.quality] ?? metric.quality
  return `${quality} · ${formatLocalTimestamp(metric.sampled_at, 24 * 60 * 60_000)}`
}

function groupTitle(group: OverviewCollectionGroup): string {
  const cadence = group.interval_seconds === null ? 'Cadence not configured' : `Every ${group.interval_seconds}s`
  const lastSuccess = group.last_success_at
    ? `last success ${formatLocalTimestamp(group.last_success_at, 24 * 60 * 60_000)}`
    : 'no recorded success'
  return `${GROUP_LABELS[group.group] ?? group.group}: ${cadence}; ${lastSuccess}`
}

function failingGroups(target: OverviewTarget): OverviewCollectionGroup[] {
  return target.collection_groups.filter(
    (group) => group.latest_run_status === 'failed' || group.latest_run_status === 'partial',
  )
}

export function getOverviewRows(targets: readonly OverviewTarget[]): TargetTableRow[] {
  return targets.map((target) => ({ target, status: target.status }))
}

export function OverviewTargetsTable({ targets }: { targets: readonly OverviewTarget[] }) {
  const rows = getOverviewRows(targets)
  return <div className="overview-target-table-wrap" role="region" aria-label="Fleet database cards">
    <div className="overview-target-grid">{rows.map(({ target, status }) => {
      const failing = failingGroups(target)
      return <article className="overview-target-card" key={target.id}>
        <div className="overview-target-card__heading"><div><h3><Database size={15} aria-hidden="true" />{target.display_name}</h3><p>{[target.database_name, target.instance_name, target.oracle_version].filter(Boolean).join(' · ') || 'Identity unavailable'}</p></div><span className={`database-status database-status--${statusClass(status)}`}><span className="status-indicator" />{STATUS_LABELS[status]}</span></div>
        <dl className="overview-target-card__details">
          <div><dt>Role / mode</dt><dd>{[target.database_role, target.open_mode].filter(Boolean).join(' · ') || 'Unavailable'}</dd></div>
          <div><dt>Last successful collection</dt><dd>{target.last_success_at ? formatLocalTimestamp(target.last_success_at, 24 * 60 * 60_000) : 'No success recorded'}</dd></div>
          <div><dt>Latest persisted sample</dt><dd>{target.last_sample_at ? formatLocalTimestamp(target.last_sample_at, 24 * 60 * 60_000) : 'No metric sample'}</dd></div>
          <div><dt>Identity observed</dt><dd>{target.last_identity_at ? formatLocalTimestamp(target.last_identity_at, 24 * 60 * 60_000) : 'No identity recorded'}</dd></div>
        </dl>
        <div className="overview-target-card__groups" aria-label={`Collection groups for ${target.display_name}`}>
          {target.collection_groups.length === 0
            ? <span className="overview-group-chip overview-group-chip--unavailable">No collection groups recorded</span>
            : target.collection_groups.map((group) => <span key={group.group} className={`overview-group-chip overview-group-chip--${statusClass(group.status)}`} title={groupTitle(group)}>
              {GROUP_LABELS[group.group] ?? group.group}
              {group.interval_seconds !== null && <span className="overview-group-chip__meta">{group.interval_seconds}s</span>}
              {group.consecutive_failures > 0 && <span className="overview-group-chip__meta">{group.consecutive_failures} failed</span>}
            </span>)}
        </div>
        <div className="overview-target-card__metrics">{METRIC_LABELS.map(([key, label]) => {
          const note = metricSampleNote(target, key)
          return <div key={key}><span>{label}</span><strong>{metricValue(target, key)}</strong>{note && <small>{note}</small>}</div>
        })}</div>
        {failing.length > 0 && <p className="overview-target-card__warning">Latest recorded attempt failed: {failing.slice(0, 3).map((group) => `${GROUP_LABELS[group.group] ?? group.group} (${group.latest_run_error_category ?? 'category unavailable'})`).join(' · ')}{failing.length > 3 ? ` · +${failing.length - 3} more` : ''}.</p>}
        <Link className="overview-target-card__link" to={`/databases/${encodeURIComponent(target.id)}`}><span>Open persisted history</span><ArrowUpRight size={14} aria-hidden="true" /></Link>
      </article>
    })}</div>
  </div>
}
