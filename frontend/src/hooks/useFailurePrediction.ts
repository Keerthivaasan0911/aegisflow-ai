/**
 * Sends one set of readings to the prediction endpoint and tracks the
 * request's lifecycle.
 *
 * Follows the same shape as useTelemetryQuery: a superseded or abandoned
 * request is aborted, and a late response from it is ignored, so a slow
 * earlier answer can never overwrite a newer one.
 */

import { useCallback, useEffect, useRef, useState } from 'react'

import { createPrediction } from '@/api'
import type { PredictionRequest, PredictionResponse } from '@/api'
import { describePredictionFailure } from '@/utils/predictionForm'
import type { PredictionFailure } from '@/utils/predictionForm'

export type PredictionStatus = 'idle' | 'loading' | 'success' | 'error'

export interface FailurePrediction {
  status: PredictionStatus
  /** The model's answer, unchanged. Set only when status is 'success'. */
  result: PredictionResponse | null
  /** The readings behind the current result or failure. */
  request: PredictionRequest | null
  /** Set only when status is 'error'. */
  failure: PredictionFailure | null
  /** When the last successful prediction arrived. */
  completedAt: Date | null
  submit: (request: PredictionRequest) => void
  /** Abandon any request in flight and return to the initial state. */
  reset: () => void
}

export function useFailurePrediction(): FailurePrediction {
  const [status, setStatus] = useState<PredictionStatus>('idle')
  const [result, setResult] = useState<PredictionResponse | null>(null)
  const [request, setRequest] = useState<PredictionRequest | null>(null)
  const [failure, setFailure] = useState<PredictionFailure | null>(null)
  const [completedAt, setCompletedAt] = useState<Date | null>(null)

  const inFlight = useRef<AbortController | null>(null)

  useEffect(() => {
    return () => inFlight.current?.abort()
  }, [])

  const submit = useCallback((next: PredictionRequest) => {
    inFlight.current?.abort()

    const controller = new AbortController()
    inFlight.current = controller

    setRequest(next)
    setFailure(null)
    setStatus('loading')

    createPrediction(next, controller.signal)
      .then((response) => {
        if (controller.signal.aborted) return
        setResult(response)
        setCompletedAt(new Date())
        setStatus('success')
      })
      .catch((caught: unknown) => {
        if (controller.signal.aborted) return
        setResult(null)
        setFailure(describePredictionFailure(caught))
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
    setCompletedAt(null)
  }, [])

  return { status, result, request, failure, completedAt, submit, reset }
}
