/**
 * Display formatting for telemetry values.
 *
 * Kept separate from components so the table, the summary cards, and
 * anything added later all render the same number the same way.
 */

const integerFormatter = new Intl.NumberFormat(undefined, {
  maximumFractionDigits: 0,
})

/** Percentages arrive as 0–100 floats. */
export function formatPercent(value: number): string {
  return `${value.toFixed(1)}%`
}

/** Whole counts: Kafka lag, retries, task failures. */
export function formatCount(value: number): string {
  return integerFormatter.format(value)
}

/**
 * Durations arrive in seconds. Values under a minute keep one decimal;
 * longer ones are shown in minutes so a four-figure second count does not
 * have to be read digit by digit.
 */
export function formatSeconds(value: number): string {
  if (value < 60) return `${value.toFixed(1)}s`

  const minutes = Math.floor(value / 60)
  const seconds = Math.round(value % 60)
  return `${minutes}m ${seconds}s`
}

function toDate(value: string): Date | null {
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? null : parsed
}

/** Full date and time, for the table. */
export function formatTimestamp(value: string): string {
  const date = toDate(value)
  if (date === null) return value

  return date.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

/** Clock time only, where the date is already established by context. */
export function formatClockTime(value: string): string {
  const date = toDate(value)
  if (date === null) return value

  return date.toLocaleTimeString(undefined, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

/**
 * Age of an observation relative to now, so staleness is obvious without
 * the reader doing arithmetic against the timestamp column.
 */
export function formatAge(value: string, now: Date = new Date()): string {
  const date = toDate(value)
  if (date === null) return 'unknown'

  const seconds = Math.round((now.getTime() - date.getTime()) / 1000)

  if (seconds < 0) return 'in the future'
  if (seconds < 60) return `${seconds}s ago`

  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m ago`

  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h ago`

  const days = Math.floor(hours / 24)
  return `${days}d ago`
}
