/**
 * Controls for choosing what telemetry to load.
 *
 * The two endpoints differ, so the mode toggle is not cosmetic: "Recent"
 * calls /recent, which caps `limit` at 100 and takes no offset; "History"
 * calls the paged endpoint, which allows up to 500 and supports an offset.
 * The limit is clamped to the selected endpoint's bound before the request
 * is sent, so the backend is never asked for something it would reject.
 */

import { useId, useState } from 'react'
import type { FormEvent } from 'react'

import { TELEMETRY_LIMITS } from '@/api'
import type { TelemetryMode } from '@/hooks/useTelemetryQuery'

export interface PipelineQuerySubmission {
  pipelineId: string
  mode: TelemetryMode
  limit: number
}

interface PipelineQueryFormProps {
  onSubmit: (submission: PipelineQuerySubmission) => void
  onRefresh: () => void
  /** True while a request is in flight. */
  busy: boolean
  /** True once a query has been run at least once. */
  canRefresh: boolean
}

function boundsFor(mode: TelemetryMode) {
  return mode === 'recent' ? TELEMETRY_LIMITS.recent : TELEMETRY_LIMITS.history
}

export function PipelineQueryForm({
  onSubmit,
  onRefresh,
  busy,
  canRefresh,
}: PipelineQueryFormProps) {
  const pipelineInputId = useId()
  const limitInputId = useId()

  const [pipelineId, setPipelineId] = useState('')
  const [mode, setMode] = useState<TelemetryMode>('recent')
  const [limit, setLimit] = useState<string>(String(TELEMETRY_LIMITS.recent.default))
  const [validationError, setValidationError] = useState<string | null>(null)

  const bounds = boundsFor(mode)

  function handleModeChange(next: TelemetryMode) {
    setMode(next)
    setValidationError(null)

    // Keep the limit inside the new endpoint's range.
    const nextBounds = boundsFor(next)
    const current = Number(limit)
    if (!Number.isFinite(current) || current > nextBounds.max || current < nextBounds.min) {
      setLimit(String(nextBounds.default))
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    const trimmed = pipelineId.trim()
    if (trimmed === '') {
      setValidationError('Enter a pipeline ID to load telemetry.')
      return
    }

    const parsedLimit = Number(limit)
    if (!Number.isInteger(parsedLimit)) {
      setValidationError('Record limit must be a whole number.')
      return
    }
    if (parsedLimit < bounds.min || parsedLimit > bounds.max) {
      setValidationError(
        `Record limit must be between ${bounds.min} and ${bounds.max} for this view.`,
      )
      return
    }

    setValidationError(null)
    onSubmit({ pipelineId: trimmed, mode, limit: parsedLimit })
  }

  return (
    <form className="query" onSubmit={handleSubmit} noValidate>
      <div className="query__row">
        <div className="query__field query__field--grow">
          <label className="query__label" htmlFor={pipelineInputId}>
            Pipeline ID
          </label>
          <input
            id={pipelineInputId}
            className="input"
            type="text"
            value={pipelineId}
            placeholder="orders_pipeline"
            autoComplete="off"
            spellCheck={false}
            aria-invalid={validationError !== null}
            onChange={(event) => setPipelineId(event.target.value)}
          />
        </div>

        <div className="query__field">
          <span className="query__label" id={`${pipelineInputId}-view`}>
            View
          </span>
          <div
            className="toggle"
            role="group"
            aria-labelledby={`${pipelineInputId}-view`}
          >
            <button
              type="button"
              className={mode === 'recent' ? 'toggle__option toggle__option--on' : 'toggle__option'}
              aria-pressed={mode === 'recent'}
              onClick={() => handleModeChange('recent')}
            >
              Recent
            </button>
            <button
              type="button"
              className={
                mode === 'history' ? 'toggle__option toggle__option--on' : 'toggle__option'
              }
              aria-pressed={mode === 'history'}
              onClick={() => handleModeChange('history')}
            >
              History
            </button>
          </div>
        </div>

        <div className="query__field query__field--narrow">
          <label className="query__label" htmlFor={limitInputId}>
            Records
          </label>
          <input
            id={limitInputId}
            className="input"
            type="number"
            inputMode="numeric"
            value={limit}
            min={bounds.min}
            max={bounds.max}
            onChange={(event) => setLimit(event.target.value)}
          />
        </div>

        <div className="query__actions">
          <button type="submit" className="button button--primary" disabled={busy}>
            {busy ? 'Loading' : 'Load telemetry'}
          </button>
          <button
            type="button"
            className="button"
            onClick={onRefresh}
            disabled={!canRefresh || busy}
          >
            Refresh
          </button>
        </div>
      </div>

      <p className="query__hint">
        {mode === 'recent'
          ? `Latest observations only, up to ${TELEMETRY_LIMITS.recent.max}.`
          : `Paged history, up to ${TELEMETRY_LIMITS.history.max} records per page.`}
      </p>

      {validationError !== null && (
        <p className="query__error" role="alert">
          {validationError}
        </p>
      )}
    </form>
  )
}
