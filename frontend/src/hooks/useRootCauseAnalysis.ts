/**
 * Sends one set of readings to the root-cause endpoint and tracks the
 * request's lifecycle.
 *
 * Same shape as useFailurePrediction, plus the time the request started:
 * a language-model analysis can take many seconds, and the page shows how
 * long it has been waiting rather than an open-ended spinner.
 */

import { useCallback, useEffect, useRef, useState } from 'react'

import { createRootCauseAnalysis } from '@/api'
import type { RootCauseAnalysisRequest, RootCauseAnalysisResponse } from '@/api'
import { describeRootCauseFailure } from '@/utils/rootCause'
import type { RootCauseFailure } from '@/utils/rootCause'

export type AnalysisStatus = 'idle' | 'loading' | 'success' | 'error'

export interface RootCauseAnalysis {
  status: AnalysisStatus
  /** The backend's answer, unchanged. Set only when status is 'success'. */
  result: RootCauseAnalysisResponse | null
  /** The readings behind the current result or failure. */
  request: RootCauseAnalysisRequest | null
  /** Set only when status is 'error'. */
  failure: RootCauseFailure | null
  /** Epoch milliseconds when the current or last request was sent. */
  startedAt: number | null
  /** When the last successful analysis arrived. */
  completedAt: Date | null
  submit: (request: RootCauseAnalysisRequest) => void
  /**
   * Stop waiting and return to the initial state. The backend is not told
   * and may still finish the request; its answer is then discarded.
   */
  reset: () => void
}

export function useRootCauseAnalysis(): RootCauseAnalysis {
  const [status, setStatus] = useState<AnalysisStatus>('idle')
  const [result, setResult] = useState<RootCauseAnalysisResponse | null>(null)
  const [request, setRequest] = useState<RootCauseAnalysisRequest | null>(null)
  const [failure, setFailure] = useState<RootCauseFailure | null>(null)
  const [startedAt, setStartedAt] = useState<number | null>(null)
  const [completedAt, setCompletedAt] = useState<Date | null>(null)

  const inFlight = useRef<AbortController | null>(null)

  useEffect(() => {
    return () => inFlight.current?.abort()
  }, [])

  const submit = useCallback((next: RootCauseAnalysisRequest) => {
    inFlight.current?.abort()

    const controller = new AbortController()
    inFlight.current = controller

    setRequest(next)
    setFailure(null)
    setStartedAt(Date.now())
    setStatus('loading')

    createRootCauseAnalysis(next, controller.signal)
      .then((response) => {
        if (controller.signal.aborted) return
        setResult(response)
        setCompletedAt(new Date())
        setStatus('success')
      })
      .catch((caught: unknown) => {
        if (controller.signal.aborted) return
        setResult(null)
        setFailure(describeRootCauseFailure(caught))
        setStatus('error')
      })
  }, [])

  const reset = useCallback(() => {
    inFlight.current?.abort()
    inFlight.current = null

    setStatus('idle')
    setResult(null)
    setRequest(null)
    setFailure(null)
    setStartedAt(null)
    setCompletedAt(null)
  }, [])

  return { status, result, request, failure, startedAt, completedAt, submit, reset }
}
