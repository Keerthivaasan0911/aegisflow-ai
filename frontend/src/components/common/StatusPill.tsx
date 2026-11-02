/**
 * Pipeline status badge.
 *
 * The backend returns `pipeline_status` as a plain string, so an unknown
 * value is rendered neutrally rather than dropped or mislabelled.
 */

const KNOWN_STATUSES = new Set(['running', 'warning', 'failed', 'completed'])

interface StatusPillProps {
  status: string
}

export function StatusPill({ status }: StatusPillProps) {
  const normalised = status.toLowerCase()
  const modifier = KNOWN_STATUSES.has(normalised) ? normalised : 'unknown'

  return <span className={`pill pill--${modifier}`}>{status}</span>
}
