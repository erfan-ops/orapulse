import { AlertCircle, CircleDashed, Clock3, RefreshCw } from 'lucide-react'
import type { ReactNode } from 'react'

interface StatusStateProps {
  title: string
  children: ReactNode
  kind?: 'loading' | 'error' | 'empty' | 'stale'
  action?: () => void
}

export function StatusState({ title, children, kind = 'empty', action }: StatusStateProps) {
  const Icon = kind === 'error' ? AlertCircle : kind === 'stale' ? Clock3 : CircleDashed

  return (
    <div className={`status-state status-state--${kind}`} role={kind === 'error' ? 'alert' : kind === 'loading' ? 'status' : undefined} aria-live={kind === 'stale' || kind === 'empty' ? 'polite' : undefined}>
      <span className="status-state__icon" aria-hidden="true">
        <Icon size={20} strokeWidth={1.7} />
      </span>
      <div className="status-state__copy">
        <strong>{title}</strong>
        <span>{children}</span>
      </div>
      {action && (
        <button className="icon-button status-state__action" onClick={action} aria-label="Try again">
          <RefreshCw size={15} />
        </button>
      )}
    </div>
  )
}
