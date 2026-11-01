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
  label?: string
}

export function TimeRangeSelector({
  value,
  onChange,
  disabled = false,
  label = 'Time range',
}: TimeRangeSelectorProps) {
  return (
    <div className="time-range-selector" role="group" aria-label={label}>
      {TIME_RANGES.map((range) => (
        <button
          className={`time-range-selector__option ${value === range.id ? 'time-range-selector__option--active' : ''}`}
          type="button"
          key={range.id}
          aria-pressed={value === range.id}
          disabled={disabled}
          onClick={() => onChange(range.id)}
        >
          {range.label}
        </button>
      ))}
    </div>
  )
}
