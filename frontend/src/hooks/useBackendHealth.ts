/**
 * Tracks whether the backend is reachable.
 *
 * Used by the header indicator and the overview page. Kept as a hook rather
 * than page-local state so later Phase 5 steps can reuse it without
 * duplicating the polling logic.
 */

import { useCallback, useEffect, useState } from 'react'

import { getHealth } from '@/api'
import type { HealthResponse } from '@/api'

export type ConnectionState = 'checking' | 'online' | 'offline'

export interface BackendHealth {
  state: ConnectionState
  /** Body returned by /health, once a check has succeeded. */
  health: HealthResponse | null
  /** Why the last check failed, in words a developer can act on. */
  error: string | null
  /** When the last completed check finished. */
  lastCheckedAt: Date | null
  /** Re-run the check immediately. */
  refresh: () => void
}

/**
 * @param pollIntervalMs How often to re-check. Pass 0 to check only once.
 */
export function useBackendHealth(pollIntervalMs = 30_000): BackendHealth {
  const [state, setState] = useState<ConnectionState>('checking')
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [lastCheckedAt, setLastCheckedAt] = useState<Date | null>(null)
  const [nonce, setNonce] = useState(0)

  const refresh = useCallback(() => setNonce((n) => n + 1), [])

  useEffect(() => {
    const controller = new AbortController()
    let cancelled = false

    async function check() {
      try {
        const result = await getHealth(controller.signal)
        if (cancelled) return
        setHealth(result)
        setError(null)
        setState('online')
      } catch (caught) {
        if (cancelled) return
        setError(caught instanceof Error ? caught.message : String(caught))
        setState('offline')
      } finally {
        if (!cancelled) setLastCheckedAt(new Date())
      }
    }

    void check()

    const timer =
      pollIntervalMs > 0 ? window.setInterval(() => void check(), pollIntervalMs) : undefined

    return () => {
      cancelled = true
      controller.abort()
      if (timer !== undefined) window.clearInterval(timer)
    }
  }, [pollIntervalMs, nonce])

  return { state, health, error, lastCheckedAt, refresh }
}
