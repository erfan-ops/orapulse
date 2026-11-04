import { BellRing, ChevronRight } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import { SeverityBadge } from '../../components/SeverityBadge'

/**
 * Fleet alert summary shown to every authenticated user.
 * It reads persisted alert state only; the collector is responsible for evaluation.
 */
export function AlertSummaryCard() {
  const summary = useQuery({
    queryKey: ['alerts', 'summary'],
    queryFn: ({ signal }) => api.getAlertSummary(signal),
    staleTime: 15_000,
    refetchInterval: 30_000,
    retry: false,
  })

  return (
    <section className="panel overview-alerts" aria-label="Active alerts">
      <div className="panel__heading panel__heading--row">
        <div>
          <p className="eyebrow">PERSISTED ALERT STATE</p>
          <h2>Active alerts</h2>
          <p className="panel__subtitle">Evaluated by the collector from stored samples. If the collector is not running, alert state does not advance.</p>
        </div>
        <Link className="secondary-button secondary-button--small" to="/alerts">Open alerts <ChevronRight size={14} aria-hidden="true" /></Link>
      </div>
      {summary.isLoading ? (
        <p className="empty-failures" role="status">Loading persisted alert state…</p>
      ) : summary.isError || !summary.data ? (
        <p className="empty-failures" role="status">Alert state is unavailable. <Link className="text-button" to="/alerts">Open the alerts page</Link> or retry after the API reconnects.</p>
      ) : (
        <>
          <div className="overview-alerts__counts">
            <article className="summary-card overview-alerts__card">
              <div className="summary-card__top"><span className="summary-card__label">Critical</span><SeverityBadge severity="critical" /></div>
              <div className="summary-card__value">{summary.data.active_critical}</div>
            </article>
            <article className="summary-card overview-alerts__card">
              <div className="summary-card__top"><span className="summary-card__label">Warning</span><SeverityBadge severity="warning" /></div>
              <div className="summary-card__value">{summary.data.active_warning}</div>
            </article>
            <article className="summary-card overview-alerts__card">
              <div className="summary-card__top"><span className="summary-card__label">Resolved history</span><BellRing size={16} aria-hidden="true" /></div>
              <div className="summary-card__value">{summary.data.resolved_total}</div>
            </article>
          </div>
          {summary.data.targets.length === 0 ? (
            <p className="empty-failures">No active alerts are recorded for any target.</p>
          ) : (
            <ul className="overview-alerts__targets">
              {summary.data.targets.slice(0, 5).map((target) => (
                <li key={target.target_id}>
                  <Link to={`/alerts?target_id=${encodeURIComponent(target.target_id)}`}>{target.display_name}</Link>
                  <span>{target.active_critical} critical · {target.active_warning} warning</span>
                </li>
              ))}
            </ul>
          )}
          {summary.data.targets.length > 5 ? <p className="overview-limit-note">Showing 5 of {summary.data.targets.length} targets with active alerts; the alerts page lists all of them.</p> : null}
          {summary.data.active_total === 0 ? <p className="metric-insight__note">No active alert currently matches any rule. This reflects persisted evaluations, not a live target check.</p> : null}
        </>
      )}
    </section>
  )
}
