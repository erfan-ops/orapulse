import { ChevronDown, Database } from 'lucide-react'
import { useEffect, useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import { useAuth } from '../auth/useAuth'

export interface DatabaseScopeValue {
  selectedDatabaseId: string
  setSelectedDatabaseId: (databaseId: string) => void
}

interface DatabaseScopeProps extends DatabaseScopeValue {
  comparisonIds: string[]
  onComparisonChange: (databaseIds: string[]) => void
}

export function DatabaseScope({
  selectedDatabaseId,
  setSelectedDatabaseId,
  comparisonIds,
  onComparisonChange,
}: DatabaseScopeProps) {
  const { user } = useAuth()
  const targets = useQuery({
    queryKey: ['targets'],
    queryFn: api.listTargets,
    enabled: user?.role === 'admin',
    retry: false,
  })
  const comparableTargets = useMemo(
    () => (targets.data ?? []).filter((target) => target.enabled),
    [targets.data],
  )
  const availableIds = useMemo(
    () => new Set(comparableTargets.map((target) => target.id)),
    [comparableTargets],
  )
  const selectionExists = availableIds.has(selectedDatabaseId)
  const filteredComparisons = useMemo(
    () => comparisonIds.filter((id) => availableIds.has(id)).slice(0, 4),
    [availableIds, comparisonIds],
  )

  useEffect(() => {
    if (targets.isSuccess && selectedDatabaseId && !selectionExists) setSelectedDatabaseId('')
    if (targets.isSuccess && filteredComparisons.length !== comparisonIds.length) {
      onComparisonChange(filteredComparisons)
    }
  }, [comparisonIds.length, filteredComparisons, onComparisonChange, selectionExists, selectedDatabaseId, setSelectedDatabaseId, targets.isSuccess])

  if (user?.role !== 'admin') return null

  const comparisons = new Set(filteredComparisons)
  const toggleComparison = (databaseId: string) => {
    const next = new Set(filteredComparisons)
    if (next.has(databaseId)) next.delete(databaseId)
    else if (next.size < 4) next.add(databaseId)
    onComparisonChange([...next])
  }

  return (
    <div className="database-scope" aria-label="Database scope">
      <label className="database-scope__primary">
        <Database size={15} aria-hidden="true" />
        <span className="sr-only">Selected database</span>
        <select
          aria-label="Selected database"
          value={selectionExists ? selectedDatabaseId : ''}
          disabled={targets.isLoading || targets.isError || comparableTargets.length === 0}
          onChange={(event) => setSelectedDatabaseId(event.target.value)}
        >
          <option value="">Select database</option>
          {comparableTargets.map((target) => (
            <option value={target.id} key={target.id}>{target.display_name}</option>
          ))}
        </select>
        <ChevronDown size={14} aria-hidden="true" />
      </label>
      <details className="database-scope__compare">
        <summary aria-label="Compare databases">Compare <span>{filteredComparisons.length || '—'}</span></summary>
        <div className="database-scope__menu" role="group" aria-label="Databases to compare">
          <p>Select up to four registered databases.</p>
          {targets.isLoading && <span role="status">Loading databases…</span>}
          {targets.isError && <span role="alert">Database selection is unavailable.</span>}
          {!targets.isLoading && !targets.isError && comparableTargets.length === 0 && (
            <span>No enabled databases registered.</span>
          )}
          {comparableTargets.map((target) => (
            <label key={target.id}>
              <input
                type="checkbox"
                checked={comparisons.has(target.id)}
                disabled={!comparisons.has(target.id) && filteredComparisons.length >= 4}
                onChange={() => toggleComparison(target.id)}
              />
              <span>{target.display_name}</span>
            </label>
          ))}
        </div>
      </details>
      {targets.isError && <span className="database-scope__note" role="status">Registry unavailable</span>}
      {targets.isSuccess && comparableTargets.length === 0 && (
        <span className="database-scope__note">No enabled databases</span>
      )}
    </div>
  )
}
