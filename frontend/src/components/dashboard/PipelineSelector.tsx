/**
 * Choose the pipeline to watch, and see and control the live refresh.
 *
 * The chosen ID lives in the page URL (?pipeline=…), owned by the page;
 * this component only edits a draft and reports the choice. Suggestions are
 * hints from a native datalist and never restrict what can be entered: the
 * backend has no pipeline registry, so any ID is valid to ask about.
 */

import { useId, useState } from 'react'
import type { FormEvent } from 'react'

import { formatClockTime } from '@/utils/format'
import { POLL_INTERVAL_MS, SUGGESTED_PIPELINE_IDS } from '@/utils/monitor'

interface PipelineSelectorProps {
  pipelineId: string
  onSelect: (pipelineId: string) => void
  paused: boolean
  refreshing: boolean
  lastUpdated: Date | null
  stale: boolean
  error: string | null
  nextRefreshMs: number
  onTogglePause: () => void
  onRefresh: () => void
}

function seconds(ms: number): string {
  return `${Math.round(ms / 1000)} s`
}

export function PipelineSelector({
  pipelineId,
  onSelect,
  paused,
  refreshing,
  lastUpdated,
  stale,
  error,
  nextRefreshMs,
  onTogglePause,
  onRefresh,
}: PipelineSelectorProps) {
  const inputId = useId()
  const listId = useId()
  const [draft, setDraft] = useState(pipelineId)
  const [invalid, setInvalid] = useState(false)

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const next = draft.trim()
    if (next === '') {
      setInvalid(true)
      return
    }
    setInvalid(false)
    if (next !== pipelineId) onSelect(next)
  }

  const updatedAt = lastUpdated === null ? null : formatClockTime(lastUpdated.toISOString())

  let tone: 'live' | 'paused' | 'stale' | 'waiting'
  let label: string
  let detail: string
  if (paused) {
    tone = 'paused'
    label = 'Paused'
    detail = updatedAt === null ? 'No data loaded yet.' : `Showing data from ${updatedAt}.`
  } else if (error !== null) {
    tone = 'stale'
    label = stale ? 'Update failed' : 'Not loaded'
    detail =
      (stale ? `Showing data from ${updatedAt}. ` : '') +
      `Retrying in ${seconds(nextRefreshMs)}. ${error}`
  } else if (updatedAt === null) {
    tone = 'waiting'
    label = 'Loading'
    detail = 'Fetching the first update.'
  } else {
    tone = 'live'
    label = 'Live'
    detail = `Updated ${updatedAt} · refreshes every ${seconds(POLL_INTERVAL_MS)}.`
  }

  return (
    <div className="monitor-bar">
      <form className="monitor-bar__form" onSubmit={handleSubmit} noValidate>
        <label className="query__label" htmlFor={inputId}>
          Pipeline ID
        </label>
        <div className="monitor-bar__input-row">
          <input
            id={inputId}
            className="input"
            type="text"
            list={listId}
            value={draft}
            autoComplete="off"
            spellCheck={false}
            aria-invalid={invalid}
            aria-describedby={invalid ? `${inputId}-error` : undefined}
            onChange={(event) => setDraft(event.target.value)}
          />
          <datalist id={listId}>
            {SUGGESTED_PIPELINE_IDS.map((id) => (
              <option key={id} value={id} />
            ))}
          </datalist>
          <button type="submit" className="button button--primary">
            Watch
          </button>
        </div>
        {invalid && (
          <p className="query__error" id={`${inputId}-error`}>
            Enter a pipeline ID.
          </p>
        )}
      </form>

      <div className={`monitor-status monitor-status--${tone}`}>
        <span
          className={refreshing ? 'monitor-status__dot monitor-status__dot--busy' : 'monitor-status__dot'}
          aria-hidden="true"
        />
        <div>
          <p className="monitor-status__label">{label}</p>
          <p className="monitor-status__detail">{detail}</p>
        </div>
      </div>

      <div className="monitor-bar__actions">
        <button type="button" className="button" aria-pressed={paused} onClick={onTogglePause}>
          {paused ? 'Resume' : 'Pause'}
        </button>
        <button type="button" className="button" onClick={onRefresh} disabled={refreshing}>
          Refresh now
        </button>
      </div>
    </div>
  )
}
