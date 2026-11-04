import { useMemo, useState } from 'react'
import type { ReactNode } from 'react'

export interface TableColumn<Row> {
  id: string
  header: string
  render: (row: Row) => ReactNode
  sortValue?: (row: Row) => string | number | null | undefined
}

interface SortState {
  columnId: string
  direction: 'ascending' | 'descending'
}

interface SortableTableProps<Row> {
  label: string
  rows: Row[]
  columns: TableColumn<Row>[]
  rowKey: (row: Row) => string
  pageSize?: number
  /** 'none' hides the local pager when the caller pages on the server. */
  pagination?: 'local' | 'none'
  emptyMessage?: string
}

function compareValues(left: string | number | null | undefined, right: string | number | null | undefined): number {
  if (left == null) return right == null ? 0 : 1
  if (right == null) return -1
  if (typeof left === 'number' && typeof right === 'number') return left - right
  return String(left).localeCompare(String(right), undefined, { numeric: true, sensitivity: 'base' })
}

export function SortableTable<Row>({
  label,
  rows,
  columns,
  rowKey,
  pageSize = 25,
  pagination = 'local',
  emptyMessage = 'No records available.',
}: SortableTableProps<Row>) {
  const [sort, setSort] = useState<SortState | null>(null)
  const [page, setPage] = useState(0)
  const sortedRows = useMemo(() => {
    if (!sort) return rows
    const column = columns.find((candidate) => candidate.id === sort.columnId)
    if (!column?.sortValue) return rows
    const multiplier = sort.direction === 'ascending' ? 1 : -1
    return [...rows].sort((left, right) => multiplier * compareValues(column.sortValue?.(left), column.sortValue?.(right)))
  }, [columns, rows, sort])
  const pageCount = Math.max(1, Math.ceil(sortedRows.length / pageSize))
  const currentPage = Math.min(page, pageCount - 1)
  const visibleRows = sortedRows.slice(currentPage * pageSize, (currentPage + 1) * pageSize)
  const firstRow = sortedRows.length === 0 ? 0 : currentPage * pageSize + 1
  const lastRow = Math.min(sortedRows.length, (currentPage + 1) * pageSize)

  function changeSort(column: TableColumn<Row>) {
    if (!column.sortValue) return
    setPage(0)
    setSort((current) => ({
      columnId: column.id,
      direction: current?.columnId === column.id && current.direction === 'ascending'
        ? 'descending'
        : 'ascending',
    }))
  }

  return (
    <div className="sortable-table">
      {sortedRows.length === 0 ? (
        <div className="sortable-table__empty" role="status">{emptyMessage}</div>
      ) : (
        <div className="target-table-wrap">
          <table className="target-table sortable-table__table" aria-label={label}>
            <thead>
              <tr>
                {columns.map((column) => {
                  const direction = sort?.columnId === column.id ? sort.direction : 'none'
                  return (
                    <th key={column.id} scope="col" aria-sort={direction}>
                      {column.sortValue ? (
                        <button
                          className="sortable-table__sort"
                          type="button"
                          aria-label={`Sort by ${column.header}${direction === 'none' ? '' : `, ${direction}`}`}
                          onClick={() => changeSort(column)}
                        >
                          {column.header}<span aria-hidden="true">{direction === 'ascending' ? ' ↑' : direction === 'descending' ? ' ↓' : ''}</span>
                        </button>
                      ) : column.header}
                    </th>
                  )
                })}
              </tr>
            </thead>
            <tbody>
              {visibleRows.map((row) => (
                <tr key={rowKey(row)}>
                  {columns.map((column) => <td key={column.id}>{column.render(row)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {pagination === 'local' && (
        <div className="sortable-table__pagination" aria-label={`${label} pagination`}>
          <span aria-live="polite">{firstRow}–{lastRow} of {sortedRows.length}</span>
          <div>
            <button type="button" className="secondary-button secondary-button--small" onClick={() => setPage(Math.max(0, currentPage - 1))} disabled={currentPage === 0} aria-label="Previous page">Previous</button>
            <button type="button" className="secondary-button secondary-button--small" onClick={() => setPage(Math.min(pageCount - 1, currentPage + 1))} disabled={currentPage >= pageCount - 1} aria-label="Next page">Next</button>
          </div>
        </div>
      )}
    </div>
  )
}
