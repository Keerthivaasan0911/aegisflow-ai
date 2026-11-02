/**
 * Top bar: which backend this dashboard is pointed at, and whether it is
 * answering. Both matter constantly during development, so they are
 * permanently visible rather than hidden behind a settings screen.
 */

import { API_TARGET_LABEL } from '@/api'
import type { HealthResponse } from '@/api'
import { ConnectionIndicator } from '@/components/common/ConnectionIndicator'
import type { ConnectionState } from '@/hooks/useBackendHealth'

interface HeaderProps {
  connectionState: ConnectionState
  database?: HealthResponse['database']
}

export function Header({ connectionState, database }: HeaderProps) {
  return (
    <div className="header">
      <span className="header__target" title={`API requests go to ${API_TARGET_LABEL}`}>
        {API_TARGET_LABEL}
      </span>
      <ConnectionIndicator state={connectionState} database={database} />
    </div>
  )
}
