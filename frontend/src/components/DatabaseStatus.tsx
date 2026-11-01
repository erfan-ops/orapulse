export type DatabaseStatusValue = 'healthy' | 'degraded' | 'unreachable' | 'unknown'

const labels: Record<DatabaseStatusValue, string> = {
  healthy: 'Healthy',
  degraded: 'Degraded',
  unreachable: 'Unreachable',
  unknown: 'Unknown',
}

export function DatabaseStatus({ status }: { status: DatabaseStatusValue }) {
  return (
    <span className={`database-status database-status--${status}`} role="status">
      <span className="status-indicator" aria-hidden="true" />
      {labels[status]}
    </span>
  )
}
