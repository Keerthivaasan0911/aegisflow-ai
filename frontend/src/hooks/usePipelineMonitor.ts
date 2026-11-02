/**
 * Live view of one pipeline: polls the backend's stored results.
 *
 * Each refresh reads two existing endpoints in parallel — the recent
 * telemetry (every record carries its stored prediction) and the latest
 * stored automatic root-cause analysis. Nothing is computed here: the
 * backend remains the only source of predictions, risk, and analyses.
 *
 * Polling rules:
 * - the next refresh is scheduled only after the previous one completes
 *   (setTimeout, never setInterval), so refreshes cannot overlap;
 * - in-flight requests are aborted when the pipeline changes or the page
 *   unmounts;
 * - a failed refresh keeps the last good data and backs off 5 → 10 → 20 →
 *   30 s; a success resets to 5 s;
 * - polling pauses while the tab is hidden and refreshes on return;
 * - the user can pause, resume, and refresh on demand.
 */

import { useCallback, useEffect, useRef, useState } from 'react'

import { getLatestRootCauseAnalysis, getRecentTelemetry } from '@/api'
import type {
  AutomaticRootCauseAnalysisResponse,
  PredictionResponse,
  TelemetryResponse,
} from '@/api'
import { pollDelayMs } from '@/utils/monitor'

/** Records requested per refresh. */
export const RECENT_LIMIT = 20

export interface PipelineSnapshot {
  /** Newest first, as the backend returns them. */
  recent: TelemetryResponse[]
  latestAnalysis: AutomaticRootCauseAnalysisResponse | null
}

/**
 * Both reads for one refresh, in parallel. All or nothing: if either fails
 * the refresh fails, so telemetry and analysis shown together always come
 * from the same refresh.
 */
export async function fetchPipelineSnapshot(
  pipelineId: string,
  signal: AbortSignal,
): Promise<PipelineSnapshot> {
  const [recent, latestAnalysis] = await Promise.all([
    getRecentTelemetry(pipelineId, { limit: RECENT_LIMIT }, signal),
    getLatestRootCauseAnalysis(pipelineId, signal),
  ])
  return { recent, latestAnalysis }
}

/* ------------------------------------------------------------------ */
/* Polling engine — no React, so it can be exercised on its own        */
/* ------------------------------------------------------------------ */

export interface PollTimer {
  set: (callback: () => void, delayMs: number) => number
  clear: (handle: number) => void
}

export interface PollHandlers<T> {
  fetch: (signal: AbortSignal) => Promise<T>
  onStart: () => void
  onSuccess: (value: T, completedAt: Date) => void
  onFailure: (error: unknown, consecutiveFailures: number) => void
}

export interface PollOptions {
  paused?: boolean
  hidden?: boolean
}

/**
 * Fetch, wait, fetch again. At most one fetch is ever in flight, and after
 * `stop()` no handler is called again.
 */
export class PollLoop<T> {
  private readonly handlers: PollHandlers<T>
  private readonly timer: PollTimer
  private scheduled: number | null = null
  private inFlight: AbortController | null = null
  private failures = 0
  private stopped = false
  private paused: boolean
  private hidden: boolean
  private awaitingFirstFetch = true

  constructor(handlers: PollHandlers<T>, timer: PollTimer, options: PollOptions = {}) {
    this.handlers = handlers
    this.timer = timer
    this.paused = options.paused ?? false
    this.hidden = options.hidden ?? false
  }

  /** Fetch now, or as soon as the page becomes visible. Always loads once, even if paused. */
  start(): void {
    if (this.stopped || this.hidden) return
    void this.run()
  }

  /** Abort any in-flight fetch and cancel the next one, for good. */
  stop(): void {
    this.stopped = true
    this.clearScheduled()
    this.inFlight?.abort()
    this.inFlight = null
  }

  /** Fetch now unless a fetch is already in flight. Does not resume a paused loop. */
  refreshNow(): void {
    if (this.stopped || this.inFlight !== null) return
    this.clearScheduled()
    void this.run()
  }

  setPaused(paused: boolean): void {
    if (this.stopped || paused === this.paused) return
    this.paused = paused
    if (paused) this.clearScheduled()
    else this.refreshNow()
  }

  /** Hidden: stop scheduling. Visible again: refresh at once, unless paused. */
  setHidden(hidden: boolean): void {
    if (this.stopped || hidden === this.hidden) return
    this.hidden = hidden
    if (hidden) {
      this.clearScheduled()
      return
    }
    if (!this.paused || this.awaitingFirstFetch) this.refreshNow()
  }

  private async run(): Promise<void> {
    this.awaitingFirstFetch = false
    const controller = new AbortController()
    this.inFlight = controller
    this.handlers.onStart()

    try {
      const value = await this.handlers.fetch(controller.signal)
      if (this.stopped || controller.signal.aborted) return
      this.failures = 0
      this.handlers.onSuccess(value, new Date())
    } catch (error) {
      if (this.stopped || controller.signal.aborted) return
      this.failures += 1
      this.handlers.onFailure(error, this.failures)
    } finally {
      if (this.inFlight === controller) this.inFlight = null
    }

    this.scheduleNext()
  }

  private scheduleNext(): void {
    if (this.stopped || this.paused || this.hidden) return
    this.clearScheduled()
    this.scheduled = this.timer.set(() => {
      this.scheduled = null
      void this.run()
    }, pollDelayMs(this.failures))
  }

  private clearScheduled(): void {
    if (this.scheduled !== null) {
      this.timer.clear(this.scheduled)
      this.scheduled = null
    }
  }
}

/* ------------------------------------------------------------------ */
/* React hook                                                          */
/* ------------------------------------------------------------------ */

export interface PipelineMonitor {
  /** Recent observations, newest first. Empty until the first load. */
  recent: TelemetryResponse[]
  /** The newest observation, or null when there is none. */
  latest: TelemetryResponse | null
  /** The latest observation's stored prediction, exactly as returned. */
  prediction: PredictionResponse | null
  /** The newest stored automatic analysis for the pipeline, if any. */
  analysis: AutomaticRootCauseAnalysisResponse | null
  /** True until the first refresh for this pipeline succeeds or fails. */
  loading: boolean
  /** True while any refresh is in flight. */
  refreshing: boolean
  /** When the shown data was fetched; null until the first success. */
  lastUpdated: Date | null
  /** Why the most recent refresh failed; cleared by the next success. */
  error: string | null
  /** Data is shown, but the most recent refresh failed. */
  stale: boolean
  consecutiveFailures: number
  /** Delay before the next automatic refresh. */
  nextRefreshMs: number
  paused: boolean
  refresh: () => void
  setPaused: (paused: boolean) => void
}

interface MonitorData {
  pipelineId: string
  recent: TelemetryResponse[]
  analysis: AutomaticRootCauseAnalysisResponse | null
  lastUpdated: Date | null
  error: string | null
  refreshing: boolean
  failures: number
}

function emptyFor(pipelineId: string): MonitorData {
  return {
    pipelineId,
    recent: [],
    analysis: null,
    lastUpdated: null,
    error: null,
    refreshing: false,
    failures: 0,
  }
}

const browserTimer: PollTimer = {
  set: (callback, delayMs) => window.setTimeout(callback, delayMs),
  clear: (handle) => window.clearTimeout(handle),
}

function describe(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export function usePipelineMonitor(pipelineId: string): PipelineMonitor {
  const [data, setData] = useState<MonitorData>(() => emptyFor(pipelineId))
  const [paused, setPausedState] = useState(false)
  const pausedRef = useRef(false)
  const loopRef = useRef<PollLoop<PipelineSnapshot> | null>(null)

  useEffect(() => {
    // State left by another pipeline's loop is never shown for this one.
    const own = (current: MonitorData) =>
      current.pipelineId === pipelineId ? current : emptyFor(pipelineId)

    const loop = new PollLoop<PipelineSnapshot>(
      {
        fetch: (signal) => fetchPipelineSnapshot(pipelineId, signal),
        onStart: () => setData((current) => ({ ...own(current), refreshing: true })),
        onSuccess: (snapshot, completedAt) =>
          setData({
            pipelineId,
            recent: snapshot.recent,
            analysis: snapshot.latestAnalysis,
            lastUpdated: completedAt,
            error: null,
            refreshing: false,
            failures: 0,
          }),
        onFailure: (error, failures) =>
          // Keep the last good data; only record why this refresh failed.
          setData((current) => ({
            ...own(current),
            error: describe(error),
            refreshing: false,
            failures,
          })),
      },
      browserTimer,
      { paused: pausedRef.current, hidden: document.visibilityState === 'hidden' },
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
  }, [pipelineId])

  const refresh = useCallback(() => loopRef.current?.refreshNow(), [])

  const setPaused = useCallback((next: boolean) => {
    pausedRef.current = next
    setPausedState(next)
    loopRef.current?.setPaused(next)
  }, [])

  const current = data.pipelineId === pipelineId ? data : emptyFor(pipelineId)
  const latest = current.recent.length > 0 ? current.recent[0] : null

  return {
    recent: current.recent,
    latest,
    prediction: latest?.prediction ?? null,
    analysis: current.analysis,
    loading: current.lastUpdated === null && current.error === null,
    refreshing: current.refreshing,
    lastUpdated: current.lastUpdated,
    error: current.error,
    stale: current.lastUpdated !== null && current.error !== null,
    consecutiveFailures: current.failures,
    nextRefreshMs: pollDelayMs(current.failures),
    paused,
    refresh,
    setPaused,
  }
}
