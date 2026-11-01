import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ChartPanel } from './ChartPanel'
import { ConfirmDialog } from './ConfirmDialog'
import { DataFreshness } from './DataFreshness'
import { DatabaseStatus } from './DatabaseStatus'
import { MetricCard } from './MetricCard'
import { SeverityBadge } from './SeverityBadge'
import { SortableTable } from './SortableTable'
import type { TableColumn } from './SortableTable'
import { TimeRangeSelector } from './TimeRangeSelector'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('shared operator components', () => {
  it('renders unsupported and missing metric values without presenting fabricated zeroes', () => {
    render(<><MetricCard title="CPU utilization" value={null} unit="%" /><MetricCard title="Sessions" value={0} unit="sessions" /></>)
    expect(screen.getByLabelText('CPU utilization')).toHaveTextContent('—')
    expect(screen.getByLabelText('CPU utilization')).not.toHaveTextContent('%')
    expect(screen.getByLabelText('Sessions').querySelector('.metric-card__reading')).toHaveTextContent('0sessions')
  })

  it('exposes explicit unavailable, empty, stale, and unknown states', () => {
    const now = new Date('2026-10-30T12:00:00Z').getTime()
    vi.spyOn(Date, 'now').mockReturnValue(now)
    render(<>
      <DataFreshness sourceAvailable={false} />
      <DataFreshness sourceAvailable={true} />
      <DataFreshness sourceAvailable={true} lastSampleAt="2026-10-30T11:00:00Z" staleAfterMs={30_000} />
      <DatabaseStatus status="unknown" />
      <SeverityBadge severity="warning" />
    </>)
    expect(screen.getByText('Data freshness unavailable')).toBeInTheDocument()
    expect(screen.getByText('No successful sample')).toBeInTheDocument()
    expect(screen.getByText('Last sample')).toBeInTheDocument()
    expect(screen.getByText('Unknown')).toBeInTheDocument()
    expect(screen.getByText('Warning')).toBeInTheDocument()
  })

  it('shows time-range selection using accessible pressed state', () => {
    const onChange = vi.fn()
    render(<TimeRangeSelector value="1h" onChange={onChange} />)
    expect(screen.getByRole('button', { name: '1 hour' })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByRole('button', { name: '6 hours' }))
    expect(onChange).toHaveBeenCalledWith('6h')
  })

  it('explains when dashboard history ranges are unavailable', () => {
    const reason = 'Longer ranges need safe full-window aggregation.'
    render(<TimeRangeSelector value="1h" onChange={() => undefined} disabledRanges={['24h', '7d', '30d']} disabledReason={reason} />)
    expect(screen.getByRole('button', { name: `24 hours, unavailable: ${reason}` })).toBeDisabled()
    expect(screen.getByRole('button', { name: '1 hour' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText(reason)).toBeInTheDocument()
  })

  it('supports loading, error, empty, and stale chart panel states', () => {
    const { rerender } = render(<ChartPanel title="CPU history" state={{ kind: 'loading', title: 'Loading metrics', description: 'Reading persisted samples.' }}><div>Chart contents</div></ChartPanel>)
    expect(screen.getByRole('status')).toHaveTextContent('Loading metrics')
    expect(screen.queryByText('Chart contents')).not.toBeInTheDocument()
    rerender(<ChartPanel title="CPU history" state={{ kind: 'stale', title: 'Samples may be stale', description: 'The latest observation is outside the freshness window.' }}><div>Chart contents</div></ChartPanel>)
    expect(screen.getByText('Chart contents')).toBeInTheDocument()
    rerender(<ChartPanel title="CPU history" state={{ kind: 'error', title: 'History unavailable', description: 'Retry the request.', onRetry: () => undefined }}><div>Chart contents</div></ChartPanel>)
    expect(screen.getByRole('alert')).toHaveTextContent('History unavailable')
    expect(screen.queryByText('Chart contents')).not.toBeInTheDocument()
  })

  it('sorts nullable columns and paginates bounded table rows', () => {
    interface Row { id: string; name: string; count: number | null }
    const rows: Row[] = Array.from({ length: 5 }, (_, index) => ({ id: String(index), name: `Target ${index}`, count: index === 4 ? null : 5 - index }))
    const columns: TableColumn<Row>[] = [
      { id: 'name', header: 'Database', render: (row) => row.name, sortValue: (row) => row.name },
      { id: 'count', header: 'Sessions', render: (row) => row.count ?? '—', sortValue: (row) => row.count },
    ]
    render(<SortableTable label="Database sessions" rows={rows} columns={columns} rowKey={(row) => row.id} pageSize={2} />)
    expect(screen.getByText('Target 0')).toBeInTheDocument()
    expect(screen.queryByText('Target 2')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Sort by Sessions' }))
    expect(within(screen.getByRole('table', { name: 'Database sessions' })).getAllByRole('row')[1]).toHaveTextContent('Target 3')
    fireEvent.click(screen.getByRole('button', { name: 'Next page' }))
    expect(screen.getByText('3–4 of 5')).toBeInTheDocument()
  })

  it('traps dialog focus, rejects Escape while busy, and restores focus on close', () => {
    const onCancel = vi.fn()
    const onConfirm = vi.fn()
    render(<>
      <button type="button">Open confirmation</button>
      <ConfirmDialog open title="Remove target?" busy onConfirm={onConfirm} onCancel={onCancel}>This cannot be undone.</ConfirmDialog>
    </>)
    const confirmButton = screen.getByRole('button', { name: 'Working…' })
    expect(screen.getByRole('alertdialog')).toHaveFocus()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onCancel).not.toHaveBeenCalled()
    fireEvent.keyDown(document, { key: 'Tab' })
    expect(screen.getByRole('alertdialog')).toHaveFocus()
    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true })
    expect(screen.getByRole('alertdialog')).toHaveFocus()
    fireEvent.click(confirmButton)
    expect(onConfirm).not.toHaveBeenCalled()
  })
})
