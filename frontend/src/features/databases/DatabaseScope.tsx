import { ChevronDown, Database } from 'lucide-react'
import { useEffect, useMemo, useRef } from 'react'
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
  onDatabaseSelect?: (databaseId: string) => void
}

export function DatabaseScope({
  selectedDatabaseId,
  setSelectedDatabaseId,
  comparisonIds,
  onComparisonChange,
  onDatabaseSelect,
}: DatabaseScopeProps) {
  const { user } = useAuth()
  const compareMenuRef = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    const closeOnOutsidePointer = (event: PointerEvent) => {
      const menu = compareMenuRef.current
      if (!menu?.open) return
      if (event.target instanceof Node && menu.contains(event.target)) return
      menu.open = false
    }
    const closeOnEscape = (event: KeyboardEvent) => {
      const menu = compareMenuRef.current
      if (event.key !== 'Escape' || !menu?.open) return
      menu.open = false
      menu.querySelector('summary')?.focus()
    }
    document.addEventListener('pointerdown', closeOnOutsidePointer)
    document.addEventListener('keydown', closeOnEscape)
    return () => {
      document.removeEventListener('pointerdown', closeOnOutsidePointer)
      document.removeEventListener('keydown', closeOnEscape)
    }
  }, [])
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
  const paletteEligibleIds = useMemo(
    () => new Set((targets.data ?? []).map((target) => target.id).sort((left, right) => left.localeCompare(right)).slice(0, 12)),
    [targets.data],
  )
  const availableIds = useMemo(
    () => new Set(comparableTargets.map((target) => target.id)),
    [comparableTargets],
  )
  const selectionExists = availableIds.has(selectedDatabaseId)
  const primaryCanCompare = !selectedDatabaseId || paletteEligibleIds.has(selectedDatabaseId)
  const filteredComparisons = useMemo(
    () => primaryCanCompare
      ? [...new Set(comparisonIds)]
        .filter((id) => id !== selectedDatabaseId && availableIds.has(id) && paletteEligibleIds.has(id))
        .slice(0, 2)
      : [],
    [availableIds, comparisonIds, paletteEligibleIds, primaryCanCompare, selectedDatabaseId],
  )
  const comparisonsChanged = filteredComparisons.length !== comparisonIds.length
    || filteredComparisons.some((id, index) => id !== comparisonIds[index])

  useEffect(() => {
    if (targets.isSuccess && selectedDatabaseId && !selectionExists) setSelectedDatabaseId('')
    if (targets.isSuccess && comparisonsChanged) onComparisonChange(filteredComparisons)
  }, [comparisonsChanged, filteredComparisons, onComparisonChange, selectionExists, selectedDatabaseId, setSelectedDatabaseId, targets.isSuccess])

  if (user?.role !== 'admin') return null

  const comparisons = new Set(filteredComparisons)
  const toggleComparison = (databaseId: string) => {
    if (databaseId === selectedDatabaseId || !availableIds.has(databaseId) || !paletteEligibleIds.has(databaseId) || !primaryCanCompare) return
    const next = new Set(filteredComparisons)
    if (next.has(databaseId)) next.delete(databaseId)
    else if (next.size < 2) next.add(databaseId)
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
          onChange={(event) => {
            setSelectedDatabaseId(event.target.value)
            onDatabaseSelect?.(event.target.value)
          }}
        >
          <option value="">Select database</option>
          {comparableTargets.map((target) => (
            <option value={target.id} key={target.id}>{target.display_name}</option>
          ))}
        </select>
        <ChevronDown size={14} aria-hidden="true" />
      </label>
      <details className="database-scope__compare" ref={compareMenuRef}>
        <summary aria-label="Compare databases">Compare <span>{filteredComparisons.length || '—'}</span></summary>
        <div className="database-scope__menu" role="group" aria-label="Databases to compare">
          <p>Select up to two additional databases from the stable comparison palette. The primary database may be any enabled target and will be shown alone if it has no palette slot.</p>
          {selectionExists && !primaryCanCompare && <span role="status">The selected database is outside the comparison palette; comparisons are unavailable.</span>}
          {targets.isLoading && <span role="status">Loading databases…</span>}
          {targets.isError && <span role="alert">Database selection is unavailable.</span>}
          {!targets.isLoading && !targets.isError && comparableTargets.length === 0 && (
            <span>No enabled databases registered.</span>
          )}
          {comparableTargets.map((target) => {
            const canCompare = paletteEligibleIds.has(target.id)
            const isPrimary = target.id === selectedDatabaseId
            return <label key={target.id} title={canCompare ? undefined : 'Outside the validated stable comparison palette'}>
              <input
                type="checkbox"
                checked={comparisons.has(target.id)}
                disabled={isPrimary || !canCompare || (!comparisons.has(target.id) && filteredComparisons.length >= 2)}
                onChange={() => toggleComparison(target.id)}
              />
              <span>{target.display_name}{canCompare ? '' : ' · comparison unavailable'}</span>
            </label>
          })}
        </div>
      </details>
      {targets.isError && <span className="database-scope__note" role="status">Registry unavailable</span>}
      {targets.isSuccess && comparableTargets.length === 0 && (
        <span className="database-scope__note">No enabled databases</span>
      )}
    </div>
  )
}
