export const TIME_RANGES = [
  { id: '15m', label: '15 min' },
  { id: '1h', label: '1 hour' },
  { id: '6h', label: '6 hours' },
  { id: '24h', label: '24 hours' },
  { id: '7d', label: '7 days' },
  { id: '30d', label: '30 days' },
] as const

export type TimeRange = (typeof TIME_RANGES)[number]['id']

interface TimeRangeSelectorProps {
  value: TimeRange
  onChange: (range: TimeRange) => void
  disabled?: boolean
  disabledRanges?: readonly TimeRange[]
  disabledReason?: string
  label?: string
}

export function TimeRangeSelector({
  value,
  onChange,
  disabled = false,
  disabledRanges = [],
  disabledReason = 'This range is not currently supported.',
  label = 'Time range',
}: TimeRangeSelectorProps) {
  return (
    <div className="time-range-selector" role="group" aria-label={label}>
      {TIME_RANGES.map((range) => {
        const unavailable = disabledRanges.includes(range.id)
        return (
          <button
            className={`time-range-selector__option ${value === range.id ? 'time-range-selector__option--active' : ''}`}
            type="button"
            key={range.id}
            aria-label={`${range.label}${unavailable ? `, unavailable: ${disabledReason}` : ''}`}
            aria-pressed={value === range.id}
            aria-describedby={unavailable ? 'time-range-unavailable-reason' : undefined}
            disabled={disabled || unavailable}
            onClick={() => onChange(range.id)}
          >
            {range.label}
          </button>
        )
      })}
      {disabledRanges.length > 0 && <span className="sr-only" id="time-range-unavailable-reason">{disabledReason}</span>}
    </div>
  )
}
