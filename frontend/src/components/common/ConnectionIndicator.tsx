/**
 * Compact backend connection indicator for the header.
 *
 * Shows reachability only. The detailed explanation of a failure lives on
 * the overview page, so the header stays quiet.
 *
 * When the backend answers but reports its database unreachable, that is
 * shown too, with its own dot colour. A missing `database` field (an older
 * backend) is treated as nothing to report.
 */

import type { HealthResponse } from '@/api'
import type { ConnectionState } from '@/hooks/useBackendHealth'

const LABELS: Record<ConnectionState, string> = {
  checking: 'Checking backend',
  online: 'Backend connected',
  offline: 'Backend unreachable',
}

interface ConnectionIndicatorProps {
  state: ConnectionState
  /** The backend's report on its database, from the last successful check. */
  database?: HealthResponse['database']
}

export function ConnectionIndicator({ state, database }: ConnectionIndicatorProps) {
  const databaseDown = state === 'online' && database === 'unreachable'
  const modifier = databaseDown
    ? ' conn__dot--degraded'
    : state === 'online'
      ? ' conn__dot--online'
      : state === 'offline'
        ? ' conn__dot--offline'
        : ''

  return (
    <span className="conn" role="status">
      <span className={`conn__dot${modifier}`} aria-hidden="true" />
      {databaseDown ? `${LABELS.online} · database unreachable` : LABELS[state]}
    </span>
  )
}
