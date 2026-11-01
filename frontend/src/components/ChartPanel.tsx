import type { ReactNode } from 'react'
import type { PanelProps } from './Panel'
import { Panel } from './Panel'
import { StatusState } from './StatusState'

export interface PanelState {
  kind: 'loading' | 'empty' | 'error' | 'stale'
  title: string
  description: string
  onRetry?: () => void
}

interface ChartPanelProps extends Omit<PanelProps, 'children'> {
  children: ReactNode
  state?: PanelState
}

export function ChartPanel({ children, state, ...panelProps }: ChartPanelProps) {
  const showChart = !state || state.kind === 'stale'

  return (
    <Panel {...panelProps}>
      {state && <StatusState kind={state.kind} title={state.title} {...(state.onRetry ? { action: state.onRetry } : {})}>
        {state.description}
      </StatusState>}
      {showChart && children}
    </Panel>
  )
}
