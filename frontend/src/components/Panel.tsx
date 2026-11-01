import type { ReactNode } from 'react'

export interface PanelProps {
  eyebrow?: string
  title: string
  subtitle?: string
  action?: ReactNode
  className?: string
  children: ReactNode
}

export function Panel({ eyebrow, title, subtitle, action, className = '', children }: PanelProps) {
  return (
    <section className={`panel ${className}`.trim()}>
      <div className="panel__heading">
        <div>
          {eyebrow && <p className="eyebrow">{eyebrow}</p>}
          <h2>{title}</h2>
          {subtitle && <p className="panel__subtitle">{subtitle}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  )
}
