import { AlertTriangle, BellRing, Check, RefreshCw, RotateCcw, Save } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { ApiError, api } from '../../api/client'
import type {
  AlertQuery,
  AlertRuleView,
  AlertSeverity,
  AlertStatus,
  AlertView,
} from '../../api/client'
import { SeverityBadge } from '../../components/SeverityBadge'
import { SortableTable } from '../../components/SortableTable'
import type { TableColumn } from '../../components/SortableTable'
import { StatusState } from '../../components/StatusState'
import { useAuth } from '../auth/useAuth'

const PAGE_SIZE = 25
const timestampFormatter = new Intl.DateTimeFormat(undefined, {
  dateStyle: 'medium',
  timeStyle: 'medium',
})

function formatTimestamp(value: string | null): string {
  if (!value) return '—'
  const parsed = Date.parse(value)
  return Number.isFinite(parsed) ? timestampFormatter.format(parsed) : '—'
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError && [403, 404, 409, 422].includes(error.status)) return error.message
  if (error instanceof ApiError && error.status === 0) return error.message
  return 'The request could not be completed. Retry after checking the API connection.'
}

function filterStatus(value: string): AlertStatus | undefined {
  return value === 'active' || value === 'resolved' ? value : undefined
}

function filterSeverity(value: string): AlertSeverity | undefined {
  return value === 'warning' || value === 'critical' ? value : undefined
}

const ALERT_COLUMNS = (
  selectedId: string | null,
  onSelect: (alertId: string) => void,
): TableColumn<AlertView>[] => [
  {
    id: 'severity',
    header: 'Severity',
    render: (row) => <SeverityBadge severity={row.severity} />,
    sortValue: (row) => row.severity,
  },
  {
    id: 'status',
    header: 'State',
    render: (row) => row.status === 'active' ? 'Active' : 'Resolved',
    sortValue: (row) => row.status,
  },
  {
    id: 'target',
    header: 'Database',
    render: (row) => row.target_name,
    sortValue: (row) => row.target_name,
  },
  {
    id: 'rule',
    header: 'Alert',
    render: (row) => <span>{row.rule_title}{row.dimension ? <span className="alert-dimension"> · {row.dimension}</span> : null}</span>,
    sortValue: (row) => `${row.rule_title} ${row.dimension ?? ''}`,
  },
  {
    id: 'observed',
    header: 'Threshold',
    render: (row) => row.threshold_label ?? '—',
    sortValue: (row) => row.threshold_value,
  },
  {
    id: 'last',
    header: 'Last occurred',
    render: (row) => formatTimestamp(row.last_occurred_at),
    sortValue: (row) => row.last_occurred_at,
  },
  {
    id: 'acknowledged',
    header: 'Acknowledged',
    render: (row) => row.acknowledged_by ?? '—',
    sortValue: (row) => row.acknowledged_by,
  },
  {
    id: 'view',
    header: '',
    render: (row) => (
      <button
        type="button"
        className="text-button"
        aria-pressed={selectedId === row.id}
        onClick={() => onSelect(row.id)}
      >
        View
      </button>
    ),
  },
]

function AlertDetailPanel({
  alertId,
  canAcknowledge,
  onAcknowledge,
  acknowledging,
  acknowledgeError,
}: {
  alertId: string | null
  canAcknowledge: boolean
  onAcknowledge: (alertId: string) => void
  acknowledging: boolean
  acknowledgeError: string | null
}) {
  const detail = useQuery({
    queryKey: ['alerts', 'detail', alertId],
    queryFn: ({ signal }) => api.getAlert(alertId ?? '', signal),
    enabled: alertId !== null,
    retry: false,
    staleTime: 10_000,
  })

  if (!alertId) {
    return (
      <section className="panel alert-detail" aria-label="Alert details">
        <div className="panel__heading"><div><p className="eyebrow">ALERT DETAIL</p><h2>Select an alert</h2></div></div>
        <p className="alert-detail__hint">Choose <strong>View</strong> in the list to read its state and transition history.</p>
      </section>
    )
  }
  if (detail.isLoading || detail.isPlaceholderData) {
    return <section className="panel alert-detail" aria-label="Alert details"><StatusState kind="loading" title="Loading alert detail">Reading the bounded alert and event history from the central store.</StatusState></section>
  }
  if (detail.isError || !detail.data) {
    return (
      <section className="panel alert-detail" aria-label="Alert details">
        <StatusState kind="error" title="Alert detail is unavailable" action={() => void detail.refetch()}>
          {errorMessage(detail.error)}
        </StatusState>
      </section>
    )
  }
  const { alert, events } = detail.data
  const canAck = canAcknowledge && alert.status === 'active' && !alert.acknowledged_at
  return (
    <section className="panel alert-detail" aria-label="Alert details">
      <div className="panel__heading">
        <div>
          <p className="eyebrow">ALERT DETAIL</p>
          <h2>{alert.rule_title}{alert.dimension ? ` · ${alert.dimension}` : ''}</h2>
          <p className="panel__subtitle">{alert.target_name} · {alert.status === 'active' ? 'Active' : 'Resolved'} · {formatTimestamp(alert.last_occurred_at)}</p>
        </div>
        <SeverityBadge severity={alert.severity} />
      </div>
      <dl className="alert-facts">
        <div><dt>Observed</dt><dd>{alert.observed_value ?? 'Unavailable'}</dd></div>
        <div><dt>Threshold</dt><dd>{alert.threshold_label ?? 'Not threshold based'}</dd></div>
        <div><dt>First occurred</dt><dd>{formatTimestamp(alert.first_occurred_at)}</dd></div>
        <div><dt>Last occurred</dt><dd>{formatTimestamp(alert.last_occurred_at)}</dd></div>
        <div><dt>Resolved</dt><dd>{formatTimestamp(alert.resolved_at)}</dd></div>
        <div><dt>Acknowledged</dt><dd>{alert.acknowledged_by ? `${alert.acknowledged_by} · ${formatTimestamp(alert.acknowledged_at)}` : 'Not acknowledged'}</dd></div>
      </dl>
      {alert.detail_code ? <p className="alert-detail__hint">Safe detail code: <code>{alert.detail_code}</code></p> : null}
      {canAcknowledge && alert.status === 'active' ? (
        <div className="alert-detail__actions">
          {alert.acknowledged_at
            ? <span className="alert-detail__acknowledged"><Check size={14} aria-hidden="true" /> Acknowledged by {alert.acknowledged_by}</span>
            : <button
              type="button"
              className="secondary-button"
              onClick={() => onAcknowledge(alert.id)}
              disabled={!canAck || acknowledging}
            >
              <Check size={14} aria-hidden="true" /> {acknowledging ? 'Acknowledging…' : 'Acknowledge'}
            </button>}
          {acknowledgeError ? <span className="form-error" role="alert">{acknowledgeError}</span> : null}
        </div>
      ) : (
        <p className="alert-detail__hint">{alert.status === 'resolved' ? 'Resolved alerts cannot be acknowledged.' : 'Acknowledgement is an administrator action.'}</p>
      )}
      <div className="alert-events">
        <h3>Transition history</h3>
        {events.length === 0 ? <p>No transition events are recorded.</p> : (
          <ol>
            {events.map((event) => (
              <li key={event.id}>
                <span className={`alert-event__type alert-event__type--${event.event_type}`}>{event.event_type}</span>
                <span>{formatTimestamp(event.occurred_at)}</span>
                <span>{event.severity}</span>
                {event.actor ? <span>by {event.actor}</span> : null}
                {event.observed_value ? <span>observed {event.observed_value}</span> : null}
              </li>
            ))}
          </ol>
        )}
      </div>
    </section>
  )
}

function RuleRow({ targetId, rule }: { targetId: string; rule: AlertRuleView }) {
  const { csrfToken } = useAuth()
  const queryClient = useQueryClient()
  const [enabled, setEnabled] = useState(rule.enabled)
  const [warning, setWarning] = useState(rule.warning_threshold ?? '')
  const [critical, setCritical] = useState(rule.critical_threshold ?? '')
  const [notice, setNotice] = useState<string | null>(null)

  const save = useMutation({
    mutationFn: async () => {
      if (!csrfToken) throw new Error('Your session needs to be refreshed before saving.')
      return api.updateTargetAlertRule(targetId, rule.key, {
        enabled,
        ...(rule.supports_thresholds
          ? { warning_threshold: warning.trim() || null, critical_threshold: critical.trim() || null }
          : {}),
      }, csrfToken)
    },
    onSuccess: async () => {
      setNotice('Rule saved.')
      await queryClient.invalidateQueries({ queryKey: ['alert-target-rules', targetId] })
    },
    onError: () => setNotice(null),
  })

  const reset = useMutation({
    mutationFn: async () => {
      if (!csrfToken) throw new Error('Your session needs to be refreshed before saving.')
      return api.resetTargetAlertRule(targetId, rule.key, csrfToken)
    },
    onSuccess: async () => {
      setNotice('Rule reset to fleet defaults.')
      await queryClient.invalidateQueries({ queryKey: ['alert-target-rules', targetId] })
    },
    onError: () => setNotice(null),
  })

  const error = save.error ?? reset.error
  const busy = save.isPending || reset.isPending
  return (
    <li className="alert-rule-row">
      <div className="alert-rule-row__copy">
        <strong>{rule.title}</strong>
        <span>{rule.description}</span>
        <span className="alert-rule-row__state">{rule.overridden ? 'Target override' : 'Fleet default'}{rule.unit ? ` · ${rule.unit}` : ''}</span>
      </div>
      <div className="alert-rule-row__controls">
        <label className="alert-rule-row__toggle">
          <input type="checkbox" checked={enabled} onChange={(event) => setEnabled(event.target.checked)} disabled={busy} />
          Enabled
        </label>
        {rule.supports_thresholds ? (
          <>
            <label><span>Warning</span><input type="number" min="0" step="any" value={warning} onChange={(event) => setWarning(event.target.value)} disabled={busy} /></label>
            <label><span>Critical</span><input type="number" min="0" step="any" value={critical} onChange={(event) => setCritical(event.target.value)} disabled={busy} /></label>
          </>
        ) : null}
        <button type="button" className="secondary-button secondary-button--small" onClick={() => save.mutate()} disabled={busy}>
          <Save size={13} aria-hidden="true" /> Save
        </button>
        <button type="button" className="secondary-button secondary-button--small" onClick={() => reset.mutate()} disabled={busy || !rule.overridden}>
          <RotateCcw size={13} aria-hidden="true" /> Reset
        </button>
      </div>
      {notice ? <span className="alert-rule-row__notice" role="status">{notice}</span> : null}
      {error ? <span className="form-error" role="alert">{errorMessage(error)}</span> : null}
    </li>
  )
}

function AlertRulesSection() {
  const targets = useQuery({
    queryKey: ['targets'],
    queryFn: api.listTargets,
    retry: false,
    staleTime: 30_000,
  })
  const [selectedTargetId, setSelectedTargetId] = useState('')
  const activeTargetId = selectedTargetId || (targets.data?.[0]?.id ?? '')
  const rules = useQuery({
    queryKey: ['alert-target-rules', activeTargetId],
    queryFn: ({ signal }) => api.getTargetAlertRules(activeTargetId, signal),
    enabled: activeTargetId.length > 0,
    retry: false,
    staleTime: 15_000,
  })
  const activeTarget = targets.data?.find((target) => target.id === activeTargetId)

  return (
    <section className="panel alert-rules" aria-labelledby="alert-rules-title">
      <div className="panel__heading panel__heading--row">
        <div>
          <p className="eyebrow">RULE CONFIGURATION</p>
          <h2 id="alert-rules-title">Per-target thresholds</h2>
          <p className="panel__subtitle">Rules are fixed in code. Only enablement and thresholds can be overridden; resetting returns the target to fleet defaults.</p>
        </div>
        {targets.data && targets.data.length > 0 ? (
          <label className="metric-dashboard__workload-select">
            <span>Database</span>
            <select aria-label="Alert rule database" value={activeTargetId} onChange={(event) => setSelectedTargetId(event.target.value)}>
              {targets.data.map((target) => <option key={target.id} value={target.id}>{target.display_name}</option>)}
            </select>
          </label>
        ) : null}
      </div>
      {targets.isLoading ? <StatusState kind="loading" title="Loading databases">Reading the target registry.</StatusState>
        : targets.isError ? <StatusState kind="error" title="Databases are unavailable" action={() => void targets.refetch()}>{errorMessage(targets.error)}</StatusState>
          : (targets.data?.length ?? 0) === 0 ? <StatusState kind="empty" title="No databases are registered">Add a database before configuring alert rules.</StatusState>
            : rules.isLoading ? <StatusState kind="loading" title="Loading alert rules">Reading effective thresholds for {activeTarget?.display_name ?? 'the selected database'}.</StatusState>
              : rules.isError || !rules.data ? <StatusState kind="error" title="Alert rules are unavailable" action={() => void rules.refetch()}>{errorMessage(rules.error)}</StatusState>
                : <ul className="alert-rule-list">{rules.data.rules.map((rule) => <RuleRow key={`${rule.key}:${rule.enabled}:${rule.warning_threshold}:${rule.critical_threshold}`} targetId={activeTargetId} rule={rule} />)}</ul>}
    </section>
  )
}

export function AlertsPage() {
  const { user, csrfToken } = useAuth()
  const queryClient = useQueryClient()
  const [searchParams] = useSearchParams()
  const [status, setStatus] = useState('active')
  const [severity, setSeverity] = useState('')
  const [targetId, setTargetId] = useState(() => searchParams.get('target_id') ?? '')
  const [ruleKey, setRuleKey] = useState('')
  const [offset, setOffset] = useState(0)
  const [selectedAlertId, setSelectedAlertId] = useState<string | null>(null)
  const [acknowledgeError, setAcknowledgeError] = useState<string | null>(null)

  const query = useMemo<AlertQuery>(() => {
    const built: AlertQuery = { limit: PAGE_SIZE, offset }
    const resolvedStatus = filterStatus(status)
    const resolvedSeverity = filterSeverity(severity)
    if (resolvedStatus) built.status = resolvedStatus
    if (resolvedSeverity) built.severity = resolvedSeverity
    if (targetId) built.target_id = targetId
    if (ruleKey) built.rule_key = ruleKey
    return built
  }, [offset, ruleKey, severity, status, targetId])

  const alerts = useQuery({
    queryKey: ['alerts', 'list', query],
    queryFn: ({ signal }) => api.listAlerts(query, signal),
    staleTime: 15_000,
    refetchInterval: 30_000,
    retry: false,
  })
  const summary = useQuery({
    queryKey: ['alerts', 'summary'],
    queryFn: ({ signal }) => api.getAlertSummary(signal),
    staleTime: 15_000,
    refetchInterval: 30_000,
    retry: false,
  })
  const catalog = useQuery({
    queryKey: ['alerts', 'catalog'],
    queryFn: api.getAlertRuleCatalog,
    staleTime: 5 * 60_000,
    retry: false,
  })

  const acknowledge = useMutation({
    mutationFn: async (alertId: string) => {
      if (!csrfToken) throw new Error('Your session needs to be refreshed before acknowledging.')
      return api.acknowledgeAlert(alertId, csrfToken)
    },
    onSuccess: async (detail) => {
      setAcknowledgeError(null)
      queryClient.setQueryData(['alerts', 'detail', detail.alert.id], detail)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['alerts', 'list'] }),
        queryClient.invalidateQueries({ queryKey: ['alerts', 'summary'] }),
      ])
    },
    onError: (error) => setAcknowledgeError(errorMessage(error)),
  })

  const targetOptions = useMemo(() => {
    const options = new Map<string, string>()
    for (const target of summary.data?.targets ?? []) options.set(target.target_id, target.display_name)
    for (const alert of alerts.data?.items ?? []) options.set(alert.target_id, alert.target_name)
    return [...options.entries()].sort((left, right) => left[1].localeCompare(right[1]))
  }, [alerts.data?.items, summary.data?.targets])
  const ruleOptions = catalog.data?.rules ?? []
  const total = alerts.data?.total ?? 0
  const pageEnd = Math.min(offset + PAGE_SIZE, total)
  const resetFilters = () => {
    setStatus('active')
    setSeverity('')
    setTargetId('')
    setRuleKey('')
    setOffset(0)
  }

  return (
    <div className="page-stack alerts-page">
      <header className="page-heading">
        <div>
          <p className="eyebrow page-kicker"><BellRing size={14} aria-hidden="true" /> PERSISTED ALERT STATE</p>
          <h1>Alerts<span className="page-heading__period">.</span></h1>
          <p className="page-heading__description">Alert state is evaluated by the collector from persisted samples. Evaluation stops if the collector is not running; no email or webhook delivery is implemented.</p>
        </div>
        <div className="page-heading__meta">
          <span className="timestamp-label"><AlertTriangle size={14} /> Active now</span>
          <span className="timestamp-value" aria-live="polite">
            {summary.isSuccess ? `${summary.data.active_critical} critical · ${summary.data.active_warning} warning` : 'Unavailable'}
          </span>
        </div>
      </header>

      <section className="overview-grid alerts-summary" aria-label="Alert summary">
        <article className="summary-card">
          <div className="summary-card__top"><span className="summary-card__label">Critical active</span></div>
          <div className="summary-card__value">{summary.data?.active_critical ?? '—'}</div>
        </article>
        <article className="summary-card">
          <div className="summary-card__top"><span className="summary-card__label">Warning active</span></div>
          <div className="summary-card__value">{summary.data?.active_warning ?? '—'}</div>
        </article>
        <article className="summary-card">
          <div className="summary-card__top"><span className="summary-card__label">Resolved history</span></div>
          <div className="summary-card__value">{summary.data?.resolved_total ?? '—'}</div>
        </article>
      </section>

      <div className="alert-layout">
        <section className="panel alert-list-panel" aria-labelledby="alert-list-title">
          <div className="panel__heading panel__heading--row">
            <div><p className="eyebrow">ALERT STATE</p><h2 id="alert-list-title">Active and resolved alerts</h2><p className="panel__subtitle">Deduplicated by target, rule, and affected object. Newest occurrence first.</p></div>
            <button className="secondary-button secondary-button--small" type="button" onClick={() => { void alerts.refetch(); void summary.refetch() }} disabled={alerts.isFetching}>
              <RefreshCw size={13} aria-hidden="true" /> Refresh
            </button>
          </div>
          <div className="overview-filters alert-filters" role="group" aria-label="Filter alerts">
            <label><span>State</span><select aria-label="Filter alert state" value={status} onChange={(event) => { setStatus(event.target.value); setOffset(0) }}>
              <option value="active">Active</option>
              <option value="resolved">Resolved</option>
              <option value="">All states</option>
            </select></label>
            <label><span>Severity</span><select aria-label="Filter alert severity" value={severity} onChange={(event) => { setSeverity(event.target.value); setOffset(0) }}>
              <option value="">All severities</option>
              <option value="critical">Critical</option>
              <option value="warning">Warning</option>
            </select></label>
            <label><span>Database</span><select aria-label="Filter alert database" value={targetId} onChange={(event) => { setTargetId(event.target.value); setOffset(0) }}>
              <option value="">All databases</option>
              {targetOptions.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </select></label>
            <label><span>Rule</span><select aria-label="Filter alert rule" value={ruleKey} onChange={(event) => { setRuleKey(event.target.value); setOffset(0) }}>
              <option value="">All rules</option>
              {ruleOptions.map((rule) => <option key={rule.key} value={rule.key}>{rule.title}</option>)}
            </select></label>
          </div>

          {alerts.isLoading ? <StatusState kind="loading" title="Loading alerts">Reading persisted alert state from the central store.</StatusState>
            : alerts.isError && !alerts.data ? <StatusState kind="error" title="Alerts are unavailable" action={() => void alerts.refetch()}>{errorMessage(alerts.error)}</StatusState>
              : (alerts.data?.items.length ?? 0) === 0 ? <StatusState kind="empty" title="No alerts match these filters">
                {status === 'active' ? 'No active alert currently matches the selected filters.' : 'No alert in the retained history matches the selected filters.'}
                {(severity || targetId || ruleKey) ? <button className="text-button" type="button" onClick={resetFilters}>Clear filters</button> : null}
              </StatusState>
                : <>
                  {alerts.isError ? <StatusState kind="stale" title="Refresh failed; showing prior alert state">{errorMessage(alerts.error)}</StatusState> : null}
                  <SortableTable
                    label="Alerts"
                    rows={alerts.data?.items ?? []}
                    columns={ALERT_COLUMNS(selectedAlertId, setSelectedAlertId)}
                    rowKey={(row) => row.id}
                    pagination="none"
                    emptyMessage="No alerts match these filters."
                  />
                </>}
          <div className="alert-list-panel__footer">
            <span>{total === 0 ? 'No alerts' : `${offset + 1}–${pageEnd} of ${total}`}</span>
            <div>
              <button type="button" className="secondary-button secondary-button--small" onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))} disabled={offset === 0 || alerts.isFetching}>Previous</button>
              <button type="button" className="secondary-button secondary-button--small" onClick={() => setOffset(offset + PAGE_SIZE)} disabled={pageEnd >= total || alerts.isFetching}>Next</button>
            </div>
          </div>
        </section>

        <AlertDetailPanel
          alertId={selectedAlertId}
          canAcknowledge={user?.role === 'admin'}
          onAcknowledge={(alertId) => acknowledge.mutate(alertId)}
          acknowledging={acknowledge.isPending}
          acknowledgeError={acknowledgeError}
        />
      </div>

      {user?.role === 'admin' ? <AlertRulesSection /> : null}

      <aside className="metric-dashboard__footnote" aria-label="Alert limitations">
        <strong>Alert scope</strong>
        <span>Alerts are derived only from persisted central-store samples. Acknowledgement is recorded for audit; it does not suppress the condition. OraPulse never kills sessions, cancels SQL, or changes target configuration.</span>
      </aside>
    </div>
  )
}
