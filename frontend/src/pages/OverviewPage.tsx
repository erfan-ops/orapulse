import { Activity, ArrowUpRight, CircleCheck, Clock3, Database, Layers3, Network, ShieldCheck } from 'lucide-react'
import { Link } from 'react-router-dom'
import { ApiError } from '../api/client'
import { StatusState } from '../components/StatusState'
import { useApiLiveness, useApiReadiness } from '../features/overview/useHealth'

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
  const lastChecked = Math.max(liveness.dataUpdatedAt, readiness.dataUpdatedAt) || null
  const isHealthy = liveness.data?.status === 'ok' && readiness.data?.status === 'ready'
  const isWorking = liveness.isLoading || readiness.isLoading
  const isOffline = (liveness.isError && !liveness.data) || (readiness.isError && !readiness.data)
  const healthError = liveness.error ?? readiness.error
  const databaseCheck = readiness.data?.checks?.central_database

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

      <section className="overview-grid" aria-label="Fleet status summary">
        <article className="summary-card summary-card--primary">
          <div className="summary-card__top"><span className="summary-card__label">Registered databases</span><span className="summary-card__icon"><Database size={17} /></span></div>
          <div className="summary-card__value">—</div>
          <div className="summary-card__foot">{canManageDatabases ? <Link className="summary-note summary-note--link" to="/databases">Manage registered targets</Link> : <span className="summary-note">Registry access restricted</span>}</div>
        </article>
        <article className="summary-card">
          <div className="summary-card__top"><span className="summary-card__label">Healthy</span><span className="summary-card__icon summary-card__icon--green"><CircleCheck size={17} /></span></div>
          <div className="summary-card__value">—</div>
          <div className="summary-card__foot"><span className="summary-note">Target health summary unavailable</span></div>
        </article>
        <article className="summary-card">
          <div className="summary-card__top"><span className="summary-card__label">Collector</span><span className="summary-card__icon summary-card__icon--violet"><Activity size={17} /></span></div>
          <div className="summary-card__value summary-card__value--word">Status unavailable</div>
          <div className="summary-card__foot"><span className="status-indicator status-indicator--muted" /> <span className="summary-note">Collector status is not exposed by the API</span></div>
        </article>
        <article className="summary-card">
          <div className="summary-card__top"><span className="summary-card__label">Active alerts</span><span className="summary-card__icon summary-card__icon--amber"><ShieldCheck size={17} /></span></div>
          <div className="summary-card__value">—</div>
          <div className="summary-card__foot"><span className="summary-note">Alert summary is not exposed by the API</span></div>
        </article>
      </section>

      <section className="overview-main-grid">
        <article className="panel panel--fleet">
          <div className="panel__heading panel__heading--row">
            <div><p className="eyebrow">YOUR DATABASES</p><h2>Fleet status</h2><p className="panel__subtitle">Connection health and recent collection activity.</p></div>
            <span className="panel__tag"><Layers3 size={13} /> METRICS NOT AVAILABLE</span>
          </div>
          <div className="empty-fleet">
            <div className="empty-fleet__mark"><Database size={24} strokeWidth={1.5} /></div>
            <p className="empty-fleet__eyebrow">COLLECTION SUMMARY UNAVAILABLE</p>
            <h3>Target telemetry is not available here.</h3>
            <p className="empty-fleet__copy">The API does not yet provide fleet health or collection summaries. Registered target configuration is available to administrators.</p>
            <div className="empty-fleet__status"><span className="status-indicator status-indicator--muted" /> <span>No target health or freshness data is shown</span></div>
            {canManageDatabases && <Link className="secondary-button" to="/databases">Open database registry</Link>}
          </div>
        </article>

        <aside className="panel panel--connection">
          <div className="panel__heading"><p className="eyebrow">APPLICATION HEALTH</p><h2>Service status</h2></div>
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
        <div><strong>Health is separate from target telemetry.</strong><span>This page shows live API and central-schema checks. Target metrics and collector freshness are persisted by the backend but are not yet exposed through a fleet overview API.</span></div>
        <span className="info-band__phase">API HEALTH · LIVE</span>
      </section>
    </div>
  )
}
