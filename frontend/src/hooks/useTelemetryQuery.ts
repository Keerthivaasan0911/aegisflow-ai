/**
 * Fetches telemetry for one pipeline and tracks the states the UI needs.
 *
 * "Empty" is deliberately not an error state. The backend returns HTTP 200
 * with an empty array both for a pipeline that has no telemetry yet and for
 * one that does not exist, because this phase has no pipeline registry to
 * tell them apart.
 */

import { useCallback, useEffect, useRef, useState } from 'react'

import { HttpError, NetworkError, getRecentTelemetry, getTelemetryHistory } from '@/api'
import type { TelemetryResponse } from '@/api'

export type TelemetryMode = 'recent' | 'history'

export interface TelemetryRequest {
  pipelineId: string
  mode: TelemetryMode
  limit: number
  /** History mode only; the recent endpoint takes no offset. */
  offset: number
}

export type TelemetryStatus = 'idle' | 'loading' | 'success' | 'error'

export interface TelemetryQuery {
  status: TelemetryStatus
  records: TelemetryResponse[]
  /** Human-readable failure reason, set only when status is 'error'. */
  error: string | null
  /** The request these records came from, for pagination and refresh. */
  activeRequest: TelemetryRequest | null
  /** When the last successful fetch completed. */
  fetchedAt: Date | null
  run: (request: TelemetryRequest) => void
  refresh: () => void
}

function describeError(caught: unknown): string {
  if (caught instanceof HttpError) {
    if (caught.isValidationError) {
      return `The backend rejected the request: ${caught.detail}`
    }
    return `Backend responded with ${caught.status}: ${caught.detail}`
  }

  if (caught instanceof NetworkError) return caught.message
  if (caught instanceof Error) return caught.message
  return String(caught)
}

export function useTelemetryQuery(): TelemetryQuery {
  const [status, setStatus] = useState<TelemetryStatus>('idle')
  const [records, setRecords] = useState<TelemetryResponse[]>([])
  const [error, setError] = useState<string | null>(null)
  const [activeRequest, setActiveRequest] = useState<TelemetryRequest | null>(null)
  const [fetchedAt, setFetchedAt] = useState<Date | null>(null)

  /** Aborts the previous request when a new one starts or on unmount. */
  const inFlight = useRef<AbortController | null>(null)

  useEffect(() => {
    return () => inFlight.current?.abort()
  }, [])

  const run = useCallback((request: TelemetryRequest) => {
    inFlight.current?.abort()

    const controller = new AbortController()
    inFlight.current = controller

    setActiveRequest(request)
    setStatus('loading')
    setError(null)

    const pipelineId = request.pipelineId.trim()

    const promise =
      request.mode === 'recent'
        ? getRecentTelemetry(pipelineId, { limit: request.limit }, controller.signal)
        : getTelemetryHistory(
            pipelineId,
            { limit: request.limit, offset: request.offset },
            controller.signal,
          )

    promise
      .then((result) => {
        if (controller.signal.aborted) return
        setRecords(result)
        setFetchedAt(new Date())
        setStatus('success')
      })
      .catch((caught: unknown) => {
        if (controller.signal.aborted) return
        setRecords([])
        setError(describeError(caught))
        setStatus('error')
      })
  }, [])

  const refresh = useCallback(() => {
    if (activeRequest !== null) run(activeRequest)
  }, [activeRequest, run])

  return { status, records, error, activeRequest, fetchedAt, run, refresh }
}
