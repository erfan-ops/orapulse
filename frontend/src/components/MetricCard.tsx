interface MetricCardProps {
  title: string
  value: number | null
  unit?: string
  detail?: string
  tone?: 'neutral' | 'good' | 'warning' | 'critical'
}

function displayValue(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return '—'
  return new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value)
}

export function MetricCard({ title, value, unit, detail, tone = 'neutral' }: MetricCardProps) {
  return (
    <article className={`metric-card metric-card--${tone}`} aria-label={title}>
      <span className="metric-card__label">{title}</span>
      <div className="metric-card__reading">
        <span className="metric-card__value">{displayValue(value)}</span>
        {value !== null && unit && <span className="metric-card__unit">{unit}</span>}
      </div>
      {detail && <span className="metric-card__detail">{detail}</span>}
    </article>
  )
}
