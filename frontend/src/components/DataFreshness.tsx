import { useEffect, useState } from 'react'
import { CircleHelp, Clock3 } from 'lucide-react'

interface DataFreshnessProps {
  sourceAvailable: boolean
  lastSampleAt?: string | null
  staleAfterMs?: number
}

export function DataFreshness({
  sourceAvailable,
  lastSampleAt = null,
  staleAfterMs = 60_000,
}: DataFreshnessProps) {
  const [now, setNow] = useState<number | null>(null)

  useEffect(() => {
    const update = () => setNow(Date.now())
    update()
    const interval = window.setInterval(update, Math.min(staleAfterMs, 30_000))
    return () => window.clearInterval(interval)
  }, [staleAfterMs])

  if (!sourceAvailable) {
    return (
      <span
        className="data-freshness data-freshness--unavailable"
        role="status"
        title="The current API does not expose collector freshness."
      >
        <CircleHelp size={14} aria-hidden="true" />
        <span>Data freshness unavailable</span>
      </span>
    )
  }

  if (!lastSampleAt) {
    return (
      <span className="data-freshness data-freshness--empty" role="status">
        <Clock3 size={14} aria-hidden="true" />
        <span>No successful sample</span>
      </span>
    )
  }

  const sampleTime = Date.parse(lastSampleAt)
  if (!Number.isFinite(sampleTime)) {
    return (
      <span className="data-freshness data-freshness--unavailable" role="status">
        <CircleHelp size={14} aria-hidden="true" />
        <span>Sample time unavailable</span>
      </span>
    )
  }

  const isStale = now !== null && now - sampleTime > staleAfterMs
  const status = isStale ? 'stale' : 'fresh'
  const displayTime = new Intl.DateTimeFormat(undefined, {
    hour: 'numeric',
    minute: '2-digit',
    second: '2-digit',
  }).format(sampleTime)

  return (
    <span className={`data-freshness data-freshness--${status}`} role={isStale ? undefined : 'status'} aria-live={isStale ? 'polite' : undefined}>
      <span className="status-indicator" aria-hidden="true" />
      <span>{isStale ? 'Last sample' : 'Data current'}</span>
      <time dateTime={lastSampleAt}>{displayTime}</time>
    </span>
  )
}
