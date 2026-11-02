/**
 * Shown while the backend works on an analysis.
 *
 * The backend answers in a single response and reports no progress, so
 * this does not pretend to know which stage is running. It states what the
 * backend does and how long the dashboard has been waiting.
 */

import { useEffect, useState } from 'react'

import { LLM_TIMEOUT_MS } from '@/api'
import { StateMessage } from '@/components/common/StateMessage'
import { formatElapsed } from '@/utils/rootCause'

interface AnalysisProgressProps {
  /** Epoch milliseconds when the request was sent. */
  startedAt: number
  onCancel: () => void
}

export function AnalysisProgress({ startedAt, onCancel }: AnalysisProgressProps) {
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])

  const elapsedSeconds = (now - startedAt) / 1000

  return (
    <StateMessage
      title="Running root-cause analysis"
      action={
        <button type="button" className="button" onClick={onCancel}>
          Cancel
        </button>
      }
    >
      <p>
        The backend is scoring the readings with the ML model, retrieving related passages from
        the knowledge base, and asking the language model to reason over them. The answer arrives
        as one response.
      </p>
      <p className="elapsed">
        Waiting for the backend{' '}
        <span className="elapsed__value">{formatElapsed(elapsedSeconds)}</span> of up to{' '}
        {formatElapsed(LLM_TIMEOUT_MS / 1000)}
      </p>
    </StateMessage>
  )
}
