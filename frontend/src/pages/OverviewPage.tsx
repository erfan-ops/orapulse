import { Activity, ArrowUpRight, CircleCheck, Clock3, Database, Layers3, Network, Search, ShieldCheck } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../api/client'
import { OverviewTargetsTable } from '../features/overview/OverviewTargetsTable'
import { AlertSummaryCard } from '../features/alerts/AlertSummaryCard'
import { StatusState } from '../components/StatusState'
import { useApiLiveness, useApiReadiness } from '../features/overview/useHealth'
import { useFleetOverview } from '../features/overview/useOverview'
import type { OverviewTarget } from '../api/overview'

interface OverviewPageProps {
  onRefresh: () => void
  canManageDatabases?: boolean
}

function formatCheckedAt(value: number | null): string {
  if (value === null) return 'Waiting for first check'
  return new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit', second: '2-digit' }).format(value)
}

export function OverviewPage({ onRefresh, canManageDatabases = false }: OverviewPageProps) {
  const liveness = useApiLiveness()
  const readiness = useApiReadiness()
  const overview = useFleetOverview(canManageDatabases)
  const lastChecked = Math.max(liveness.dataUpdatedAt, readiness.dataUpdatedAt, overview.dataUpdatedAt) || null
  const isHealthy = liveness.data?.status === 'ok' && readiness.data?.status === 'ready'
  const isWorking = liveness.isLoading || readiness.isLoading
  const isOffline = (liveness.isError && !liveness.data) || (readiness.isError && !readiness.data)
  const healthError = liveness.error ?? readiness.error
  const databaseCheck = readiness.data?.checks?.central_database
  const [statusFilter, setStatusFilter] = useState<'all' | 'needs_attention' | OverviewTarget['status']>('all')
  const [targetFilter, setTargetFilter] = useState('')
  const filteredTargets = useMemo(() => {
    const targets = overview.data?.targets ?? []
    const filtered = targets.filter((target) => {
      const statusMatch = statusFilter === 'all'
        || (statusFilter === 'needs_attention'
          ? ['degraded', 'unreachable', 'no_recent_success', 'stale'].includes(target.status)
          : target.status === statusFilter)
      const targetMatch = targetFilter === '' || target.id === targetFilter
      return statusMatch && targetMatch
    })
    return filtered
  }, [overview.data?.targets, statusFilter, targetFilter])

  return (
    <div className="page-stack">
      <header className="page-heading">
        <div>
          <div className="eyebrow page-kicker"><span className="live-dot" /> ORACLE FLEET OVERVIEW</div>
          <h1>Overview<span className="page-heading__period">.</span></h1>
          <p className="page-heading__description">A clear view of your Oracle estate, from one place.</p>
        </div>
        <div className="page-heading__meta">
          <span className="timestamp-label"><Clock3 size={14} /> Last checked</span>
          <span className="timestamp-value" aria-live="polite">{formatCheckedAt(lastChecked)}</span>
        </div>
      </header>

      <AlertSummaryCard />

      {canManageDatabases ? overview.isLoading ? (
        <StatusState kind="loading" title="Loading fleet collection summary">Reading the last persisted observations from the OraPulse central store.</StatusState>
      ) : overview.isError ? (
        <StatusState kind="error" title="Fleet collection summary is unavailable" action={() => void overview.refetch()}>
          The API could not return the persisted overview. No target metrics are inferred from registry configuration.
        </StatusState>
      ) : overview.data ? <>
        <section className="overview-grid" aria-label="Fleet status summary">
          <article className="summary-card summary-card--primary">
            <div className="summary-card__top"><span className="summary-card__label">Registered databases</span><span className="summary-card__icon"><Database size={17} /></span></div>
            <div className="summary-card__value">{overview.data.registered_targets}</div>
            <div className="summary-card__foot"><Link className="summary-note summary-note--link" to="/databases">{overview.data.enabled_targets} enabled · {overview.data.included_targets} included in this snapshot</Link></div>
          </article>
          <article className="summary-card">
            <div className="summary-card__top"><span className="summary-card__label">Healthy</span><span className="summary-card__icon summary-card__icon--green"><CircleCheck size={17} /></span></div>
            <div className="summary-card__value">{overview.data.healthy}{overview.data.has_more_targets ? '+' : ''}</div>
            <div className="summary-card__foot"><span className="summary-note summary-note--wrap">{overview.data.has_more_targets ? `Healthy among the first ${overview.data.included_targets} included targets` : 'Targets whose collection groups all succeeded within cadence'}</span></div>
          </article>
          <article className="summary-card">
            <div className="summary-card__top"><span className="summary-card__label">Needs attention</span><span className="summary-card__icon summary-card__icon--amber"><Activity size={17} /></span></div>
            <div className="summary-card__value">{overview.data.degraded + overview.data.unreachable + overview.data.no_recent_success + overview.data.stale}{overview.data.has_more_targets ? '+' : ''}</div>
            <div className="summary-card__foot"><span className={`summary-note${overview.data.has_more_targets ? '' : ' summary-note--wrap'}`}>{overview.data.has_more_targets ? `Needs attention among the first ${overview.data.included_targets} included targets` : `${overview.data.degraded} degraded · ${overview.data.unreachable} unreachable · ${overview.data.no_recent_success} no success yet · ${overview.data.stale} stale · ${overview.data.unavailable} unavailable`}</span></div>
          </article>
          <article className="summary-card">
            <div className="summary-card__top"><span className="summary-card__label">Recent collection failures</span><span className="summary-card__icon summary-card__icon--amber"><ShieldCheck size={17} /></span></div>
            <div className="summary-card__value">{overview.data.recent_failures.length}{overview.data.has_more_failures ? '+' : ''}</div>
            <div className="summary-card__foot"><span className="summary-note">Latest failed group runs, not alerts</span></div>
          </article>
        </section>

        <section className="panel panel--fleet overview-fleet-panel" aria-label="Fleet status">
          <div className="panel__heading panel__heading--row">
            <div><p className="eyebrow">YOUR DATABASES</p><h2>Fleet collection status</h2><p className="panel__subtitle">Persisted central-store collection results; not a live connection test.</p></div>
            <span className="panel__tag"><Layers3 size={13} /> {overview.data.included_targets} OF {overview.data.enabled_targets} ENABLED TARGETS</span>
          </div>
          {overview.data.targets.length > 0 && <div className="overview-filters" role="group" aria-label="Filter fleet targets">
            <label><span>Status</span><select aria-label="Filter by status" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as typeof statusFilter)}>
              <option value="all">All statuses</option>
              <option value="needs_attention">Needs attention</option>
              <option value="healthy">Healthy</option>
              <option value="degraded">Degraded</option>
              <option value="unreachable">Unreachable</option>
              <option value="no_recent_success">No successful collection</option>
              <option value="stale">Stale collection</option>
              <option value="unavailable">Unavailable</option>
            </select></label>
            <label><span>Target</span><select aria-label="Filter by target" value={targetFilter} onChange={(event) => setTargetFilter(event.target.value)}>
              <option value="">All included targets</option>
              {overview.data.targets.map((target) => <option key={target.id} value={target.id}>{target.display_name}</option>)}
            </select></label>
            <span className="overview-filter-count">Showing {filteredTargets.length} of {overview.data.included_targets} included targets</span>
          </div>}
          {overview.data.targets.length === 0 ? <div className="empty-fleet">
            <div className="empty-fleet__mark"><Database size={24} strokeWidth={1.5} /></div>
            <p className="empty-fleet__eyebrow">{overview.data.registered_targets === 0 ? 'NO REGISTERED TARGETS' : 'NO ENABLED TARGETS'}</p>
            <h3>{overview.data.registered_targets === 0 ? 'Configure a database to begin collecting.' : 'Enable a registered target to begin collecting.'}</h3>
            <p className="empty-fleet__copy">{overview.data.registered_targets === 0
              ? 'Add an enabled target in the registry. The collector runs independently and will populate this view after its first successful collection.'
              : 'Registered targets that are disabled are not collected and are excluded from the fleet snapshot. Enable one in the registry to include it.'}</p>
            <Link className="secondary-button" to="/databases">Open database registry</Link>
          </div> : filteredTargets.length > 0 ? <OverviewTargetsTable targets={filteredTargets} /> : <div className="empty-filter-results"><Search size={19} aria-hidden="true" /><strong>No targets match these filters.</strong><button className="text-button" type="button" onClick={() => { setStatusFilter('all'); setTargetFilter('') }}>Clear filters</button></div>}
          {overview.data.has_more_targets && <p className="overview-limit-note">Showing {overview.data.included_targets} of {overview.data.enabled_targets} enabled targets; fleet details are capped for this response.</p>}
        </section>

        <section className="panel overview-failures" aria-label="Recent collection failures">
          <div className="panel__heading panel__heading--row"><div><p className="eyebrow">COLLECTION HISTORY</p><h2>Recent failures</h2><p className="panel__subtitle">Safe categories only; raw Oracle diagnostics are not exposed.</p></div><span className="panel__tag">{overview.data.recent_failures.length} RECENT</span></div>
          {overview.data.recent_failures.length === 0 ? <p className="empty-failures">No failed collection runs are recorded in the available history.</p> : <>
            <div className="overview-failure-head" aria-hidden="true"><span>Target</span><span>Group</span><span>Failed at</span><span>Category</span></div>
            <ul className="overview-failure-list">{overview.data.recent_failures.map((failure) => <li key={`${failure.database_id}:${failure.group}:${failure.failed_at}`}>
              <strong>{failure.display_name}</strong>
              <span><span className="sr-only">Group: </span>{failure.group}</span>
              <time dateTime={failure.failed_at}><span className="sr-only">Failed at: </span>{formatCheckedAt(Date.parse(failure.failed_at))}</time>
              <span className="database-status database-status--degraded">{failure.error_category ?? 'category unavailable'}</span>
            </li>)}</ul>
          </>}
        </section>
      </> : null : <section className="panel overview-viewer-panel" aria-label="Fleet collection summary">
        <div className="panel__heading"><div><p className="eyebrow">FLEET OVERVIEW</p><h2>Administrator summary</h2></div></div>
        <p>Target registry, identity, and collection history are restricted to administrators. The authenticated overview remains available without exposing those details.</p>
      </section>}

      <section className="overview-main-grid">
        <aside className="panel panel--connection">
          <div className="panel__heading"><div><p className="eyebrow">APPLICATION HEALTH</p><h2>Service status</h2></div></div>
          <div className="connection-list">
            <div className="connection-row">
              <span className="connection-row__icon"><Activity size={16} /></span>
              <div className="connection-row__text"><strong>API process</strong><span>OraPulse request handler</span></div>
              <span className={`check-pill ${isHealthy ? 'check-pill--good' : isOffline ? 'check-pill--bad' : isWorking ? 'check-pill--pending' : 'check-pill--warn'}`}><span className="status-indicator" />{liveness.isLoading ? 'Checking' : liveness.data?.status === 'ok' ? 'Online' : liveness.isError ? 'Offline' : 'Unknown'}</span>
            </div>
            <div className="connection-row">
              <span className="connection-row__icon connection-row__icon--violet"><Database size={16} /></span>
              <div className="connection-row__text"><strong>Central Oracle</strong><span>Application persistence</span></div>
              <span className={`check-pill ${databaseCheck === 'ok' ? 'check-pill--good' : databaseCheck === 'unavailable' || readiness.isError ? 'check-pill--bad' : isWorking ? 'check-pill--pending' : 'check-pill--warn'}`}><span className="status-indicator" />{readiness.isLoading ? 'Checking' : databaseCheck === 'ok' ? 'Connected' : databaseCheck === 'not_configured' ? 'Not set' : databaseCheck === 'unavailable' || readiness.isError ? 'Unreachable' : 'Unknown'}</span>
            </div>
            <div className="connection-row">
              <span className="connection-row__icon connection-row__icon--amber"><Network size={16} /></span>
              <div className="connection-row__text"><strong>Collector worker</strong><span>Independent process</span></div>
              <span className="check-pill check-pill--muted"><span className="status-indicator" />Status unavailable</span>
            </div>
          </div>
          {isWorking && <StatusState kind="loading" title="Checking services">Reading current health from the OraPulse API.</StatusState>}
          {isOffline && (
            <StatusState kind="error" title="API health check failed" action={onRefresh}>
              {healthError instanceof ApiError && healthError.status === 0
                ? healthError.message
                : 'Could not confirm service health. Try again shortly.'}
            </StatusState>
          )}
          {!isWorking && !isOffline && databaseCheck === 'not_configured' && (
            <StatusState kind="empty" title="Central application database is not configured">The live check confirms no application schema connection is configured. Use a local, authorized application-schema secret before starting storage work.</StatusState>
          )}
          {!isWorking && !isOffline && databaseCheck === 'unavailable' && (
            <StatusState kind="error" title="Central database is unreachable" action={onRefresh}>Health check failed. Driver details are intentionally hidden; verify network access and schema configuration.</StatusState>
          )}
          <button className="refresh-link" onClick={onRefresh}><span>Refresh health checks</span><ArrowUpRight size={14} /></button>
        </aside>
      </section>

      <section className="info-band" aria-label="Implementation status">
        <span className="info-band__icon"><ShieldCheck size={17} /></span>
        <div><strong>Health is separate from target telemetry.</strong><span>This page shows live API and central-schema checks separately from persisted target samples. The fleet status and recent-failure cards are a bounded snapshot from the central store, not a live Oracle connection or alert system.</span></div>
        <span className="info-band__phase">CENTRAL STORE · PERSISTED</span>
      </section>
    </div>
  )
}
