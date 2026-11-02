/**
 * Active and recently resolved alerts, kept fresh for the dashboard.
 *
 * Polls with the same PollLoop as the pipeline monitor (Phase 6.4): the
 * next refresh is scheduled only after the previous one completes, failures
 * keep the last good data and back off, and polling pauses while the tab is
 * hidden. Each refresh reads the active alerts and the ten most recently
 * resolved ones in parallel, all or nothing.
 *
 * Acknowledge and resolve refresh immediately. A refresh that was already in
 * flight when an action completed started before it, so its result could
 * show the alert as it was; the alert returned by the action is laid over
 * such results until a refresh that started after the action arrives.
 */

import { useCallback, useEffect, useRef, useState } from 'react'

import { HttpError, acknowledgeAlert, listAlerts, resolveAlert } from '@/api'
import type { AlertResponse } from '@/api'
import { PollLoop } from '@/hooks/usePipelineMonitor'
import type { PollTimer } from '@/hooks/usePipelineMonitor'
import { pollDelayMs } from '@/utils/monitor'

/** Recently resolved alerts shown under the active ones. */
export const RESOLVED_LIMIT = 10

export interface AlertsSnapshot {
  /** Open and acknowledged alerts, newest first. */
  active: AlertResponse[]
  /** Most recently resolved first. */
  resolved: AlertResponse[]
}

export async function fetchAlertsSnapshot(signal: AbortSignal): Promise<AlertsSnapshot> {
  const [active, resolved] = await Promise.all([
    listAlerts({ status: 'active' }, signal),
    listAlerts({ status: 'resolved', limit: RESOLVED_LIMIT }, signal),
  ])
  return { active, resolved }
}

/**
 * Lay alerts returned by acknowledge/resolve over a snapshot that may
 * predate them. A resolved alert leaves the active list and heads the
 * resolved one; an acknowledged alert replaces its active entry in place,
 * but is never brought back if the snapshot no longer lists it as active.
 */
export function applyAlertUpdates(
  snapshot: AlertsSnapshot,
  updates: readonly AlertResponse[],
): AlertsSnapshot {
  let { active, resolved } = snapshot
  for (const update of updates) {
    if (update.status === 'resolved') {
      active = active.filter((alert) => alert.id !== update.id)
      resolved = [update, ...resolved.filter((alert) => alert.id !== update.id)].slice(
        0,
        RESOLVED_LIMIT,
      )
    } else if (active.some((alert) => alert.id === update.id)) {
      active = active.map((alert) => (alert.id === update.id ? update : alert))
    }
  }
  return { active, resolved }
}

export interface ActiveAlerts extends AlertsSnapshot {
  /** True until the first refresh succeeds or fails. */
  loading: boolean
  refreshing: boolean
  lastUpdated: Date | null
  /** Why the most recent refresh failed; cleared by the next success. */
  error: string | null
  /** Alerts are shown, but the most recent refresh failed. */
  stale: boolean
  nextRefreshMs: number
  /** The alert an acknowledge/resolve request is in flight for. */
  busyAlertId: number | null
  /** Why the last acknowledge/resolve failed, if it did. */
  actionError: string | null
  refresh: () => void
  acknowledge: (alertId: number) => Promise<void>
  resolve: (alertId: number) => Promise<void>
}

interface AlertsData extends AlertsSnapshot {
  lastUpdated: Date | null
  error: string | null
  refreshing: boolean
  failures: number
}

const EMPTY: AlertsData = {
  active: [],
  resolved: [],
  lastUpdated: null,
  error: null,
  refreshing: false,
  failures: 0,
}

const browserTimer: PollTimer = {
  set: (callback, delayMs) => window.setTimeout(callback, delayMs),
  clear: (handle) => window.clearTimeout(handle),
}

function describe(error: unknown): string {
  if (error instanceof HttpError) return error.detail
  return error instanceof Error ? error.message : String(error)
}

export function useActiveAlerts(): ActiveAlerts {
  const [data, setData] = useState<AlertsData>(EMPTY)
  const [busyAlertId, setBusyAlertId] = useState<number | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const loopRef = useRef<PollLoop<AlertsSnapshot> | null>(null)
  // Results of actions newer than the refresh in flight; see the module note.
  const updatesRef = useRef<AlertResponse[]>([])
  const actionCountRef = useRef(0)
  const refreshStartedAtCountRef = useRef(0)

  useEffect(() => {
    const loop = new PollLoop<AlertsSnapshot>(
      {
        fetch: fetchAlertsSnapshot,
        onStart: () => {
          refreshStartedAtCountRef.current = actionCountRef.current
          setData((current) => ({ ...current, refreshing: true }))
        },
        onSuccess: (snapshot, completedAt) => {
          if (refreshStartedAtCountRef.current === actionCountRef.current) {
            updatesRef.current = [] // this refresh already reflects every action
          }
          setData({
            ...applyAlertUpdates(snapshot, updatesRef.current),
            lastUpdated: completedAt,
            error: null,
            refreshing: false,
            failures: 0,
          })
        },
        onFailure: (error, failures) =>
          setData((current) => ({ ...current, error: describe(error), refreshing: false, failures })),
      },
      browserTimer,
      { hidden: document.visibilityState === 'hidden' },
    )
    loopRef.current = loop
    loop.start()

    const onVisibilityChange = () => loop.setHidden(document.visibilityState === 'hidden')
    document.addEventListener('visibilitychange', onVisibilityChange)

    return () => {
      document.removeEventListener('visibilitychange', onVisibilityChange)
      loop.stop()
      if (loopRef.current === loop) loopRef.current = null
    }
  }, [])

  const runAction = useCallback(
    async (alertId: number, action: (alertId: number) => Promise<AlertResponse>) => {
      setBusyAlertId(alertId)
      setActionError(null)
      try {
        const updated = await action(alertId)
        updatesRef.current = [...updatesRef.current, updated]
        actionCountRef.current += 1
        setData((current) => ({ ...current, ...applyAlertUpdates(current, [updated]) }))
      } catch (error) {
        setActionError(describe(error))
      } finally {
        setBusyAlertId(null)
        loopRef.current?.refreshNow()
      }
    },
    [],
  )

  const acknowledge = useCallback(
    (alertId: number) => runAction(alertId, acknowledgeAlert),
    [runAction],
  )
  const resolve = useCallback((alertId: number) => runAction(alertId, resolveAlert), [runAction])
  const refresh = useCallback(() => loopRef.current?.refreshNow(), [])

  return {
    active: data.active,
    resolved: data.resolved,
    loading: data.lastUpdated === null && data.error === null,
    refreshing: data.refreshing,
    lastUpdated: data.lastUpdated,
    error: data.error,
    stale: data.lastUpdated !== null && data.error !== null,
    nextRefreshMs: pollDelayMs(data.failures),
    busyAlertId,
    actionError,
    refresh,
    acknowledge,
    resolve,
  }
}
