import { ArrowUpRight, Database } from 'lucide-react'
import { Link } from 'react-router-dom'
import { formatLocalTimestamp } from '../metrics/chartOptions'
import type { OverviewTarget } from '../../api/overview'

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

export function getOverviewRows(targets: readonly OverviewTarget[]): TargetTableRow[] {
  return targets.map((target) => ({ target, status: target.status }))
}

export function OverviewTargetsTable({ targets }: { targets: readonly OverviewTarget[] }) {
  const rows = getOverviewRows(targets)
  return <div className="overview-target-table-wrap" role="region" aria-label="Fleet database cards">
    <div className="overview-target-grid">{rows.map(({ target, status }) => <article className="overview-target-card" key={target.id}>
      <div className="overview-target-card__heading"><div><h3><Database size={15} aria-hidden="true" />{target.display_name}</h3><p>{[target.database_name, target.instance_name, target.oracle_version].filter(Boolean).join(' · ') || 'Identity unavailable'}</p></div><span className={`database-status database-status--${status.replaceAll('_', '-')}`}><span className="status-indicator" />{{ healthy: 'Healthy', degraded: 'Degraded', unreachable: 'Unreachable', no_recent_success: 'No successful collection', stale: 'Collection stale', unavailable: 'Unavailable' }[status]}</span></div>
      <dl className="overview-target-card__details"><div><dt>Role / mode</dt><dd>{[target.database_role, target.open_mode].filter(Boolean).join(' · ') || 'Unavailable'}</dd></div><div><dt>Last successful collection</dt><dd>{target.last_success_at ? formatLocalTimestamp(target.last_success_at, 24 * 60 * 60_000) : 'No success recorded'}</dd></div><div><dt>Latest persisted sample</dt><dd>{target.last_sample_at ? formatLocalTimestamp(target.last_sample_at, 24 * 60 * 60_000) : 'No metric sample'}</dd></div></dl>
      <div className="overview-target-card__metrics">{METRIC_LABELS.map(([key, label]) => <div key={key}><span>{label}</span><strong>{metricValue(target, key)}</strong></div>)}</div>
      {target.latest_run_status === 'failed' && <p className="overview-target-card__warning">Last recorded attempt failed: {target.latest_run_error_category ?? 'category unavailable'}.</p>}
      <Link className="overview-target-card__link" to={`/databases/${encodeURIComponent(target.id)}`}><span>Open persisted history</span><ArrowUpRight size={14} aria-hidden="true" /></Link>
    </article>)}</div>
  </div>
}
