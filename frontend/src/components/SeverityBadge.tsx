export type AlertSeverity = 'info' | 'warning' | 'critical'

const labels: Record<AlertSeverity, string> = {
  info: 'Info',
  warning: 'Warning',
  critical: 'Critical',
}

export function SeverityBadge({ severity }: { severity: AlertSeverity }) {
  return (
    <span className={`severity-badge severity-badge--${severity}`}>
      <span className="status-indicator" aria-hidden="true" />
      {labels[severity]}
    </span>
  )
}
