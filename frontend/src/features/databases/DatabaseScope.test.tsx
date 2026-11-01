import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DatabaseScope } from './DatabaseScope'
import { AuthProvider } from '../auth/AuthProvider'
import { ThemeProvider } from '../theme/ThemeProvider'

const admin = { authenticated: true as const, username: 'operator', role: 'admin' as const, csrf_token: 'csrf' }
const databases = Array.from({ length: 5 }, (_, index) => ({
  id: `db-${index}`,
  display_name: `Database ${index}`,
  host: `db-${index}.example.invalid`,
  port: 1521,
  service_name: `service${index}`,
  username: 'monitor',
  authentication_mode: 'password' as const,
  enabled: true,
  has_credentials: true,
}))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function ScopeHarness({
  onComparisonChange,
  onSelectionChange,
  initialSelectedDatabaseId = '',
  initialComparisonIds = [],
}: {
  onComparisonChange: (ids: string[]) => void
  onSelectionChange: (id: string) => void
  initialSelectedDatabaseId?: string
  initialComparisonIds?: string[]
}) {
  const [selectedDatabaseId, setSelectedDatabaseId] = useState(initialSelectedDatabaseId)
  const [comparisonIds, setComparisonIds] = useState<string[]>(initialComparisonIds)
  return <DatabaseScope
    selectedDatabaseId={selectedDatabaseId}
    setSelectedDatabaseId={(id) => { setSelectedDatabaseId(id); onSelectionChange(id) }}
    comparisonIds={comparisonIds}
    onComparisonChange={(ids) => { setComparisonIds(ids); onComparisonChange(ids) }}
  />
}

function renderScope(
  role: 'admin' | 'viewer' = 'admin',
  enabledIds = databases.map(({ id }) => id),
  initialSelectedDatabaseId = '',
  initialComparisonIds: string[] = [],
) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request) => {
    const url = String(input)
    if (url.endsWith('/api/v1/auth/me')) return Response.json({ ...admin, role })
    return Response.json(databases.map((target) => ({ ...target, enabled: enabledIds.includes(target.id) })))
  }))
  const onComparisonChange = vi.fn()
  const onSelectionChange = vi.fn()
  const view = render(<QueryClientProvider client={queryClient}><ThemeProvider><AuthProvider>
    <ScopeHarness
      onComparisonChange={onComparisonChange}
      onSelectionChange={onSelectionChange}
      initialSelectedDatabaseId={initialSelectedDatabaseId}
      initialComparisonIds={initialComparisonIds}
    />
  </AuthProvider></ThemeProvider></QueryClientProvider>)
  return { ...view, onComparisonChange, onSelectionChange }
}

describe('global database scope', () => {
  it('lets Admins select a primary target and compare only stable palette targets', async () => {
    const { onComparisonChange, onSelectionChange } = renderScope()
    const selector = await screen.findByRole('combobox', { name: 'Selected database' })
    await waitFor(() => expect(selector).not.toBeDisabled())
    expect(selector).toHaveDisplayValue('Select database')
    fireEvent.change(selector, { target: { value: 'db-0' } })
    expect(onSelectionChange).toHaveBeenCalledWith('db-0')
    expect(selector).toHaveDisplayValue('Database 0')

    fireEvent.click(screen.getByText('Compare'))
    const firstComparison = await screen.findByRole('checkbox', { name: 'Database 0' })
    expect(firstComparison).toBeDisabled()
    fireEvent.click(screen.getByRole('checkbox', { name: 'Database 1' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'Database 2' }))
    expect(screen.getByRole('checkbox', { name: /Database 3 · comparison unavailable/ })).toBeDisabled()
    expect(screen.getByRole('checkbox', { name: /Database 4 · comparison unavailable/ })).toBeDisabled()
    expect(onComparisonChange).toHaveBeenLastCalledWith(['db-1', 'db-2'])
  })

  it('filters disabled, duplicate, primary, and overflow comparison IDs', async () => {
    const { onComparisonChange } = renderScope(
      'admin',
      ['db-0', 'db-1', 'db-2', 'db-4'],
      'db-0',
      ['db-0', 'db-1', 'db-1', 'db-2', 'db-3'],
    )
    await screen.findByRole('combobox', { name: 'Selected database' })
    await waitFor(() => expect(onComparisonChange).toHaveBeenLastCalledWith(['db-1', 'db-2']))
  })

  it('does not show an Admin-only target registry selector to Viewers', async () => {
    renderScope('viewer')
    await waitFor(() => expect(screen.queryByRole('combobox', { name: 'Selected database' })).not.toBeInTheDocument())
  })
})
