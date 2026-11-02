/**
 * Copilot (Phase 7): ask questions about one pipeline and get answers
 * grounded in its stored evidence.
 *
 * The pipeline comes from the URL (?pipeline=…), as on the Overview page;
 * ?q=… pre-fills a question without asking it. The conversation is held in
 * memory only. Risk is always the stored ML prediction, shown as the server
 * reports it; suggested actions are advice and are never executed.
 */

import { useEffect, useId, useState } from 'react'
import type { FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'

import { CopilotConversation } from '@/components/copilot/CopilotConversation'
import { CopilotEvidencePanel } from '@/components/copilot/CopilotEvidencePanel'
import { useCopilot } from '@/hooks/useCopilot'
import { resolvePipelineId, SUGGESTED_PIPELINE_IDS } from '@/utils/monitor'

export function CopilotPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const pipelineId = resolvePipelineId(searchParams.get('pipeline'))
  const initialQuestion = searchParams.get('q') ?? ''
  const copilot = useCopilot(pipelineId)

  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [highlightedId, setHighlightedId] = useState<string | null>(null)
  const inputId = useId()
  const listId = useId()
  const [draftPipeline, setDraftPipeline] = useState(pipelineId)
  useEffect(() => setDraftPipeline(pipelineId), [pipelineId])

  // Follow the newest answer unless the operator picked another one.
  const answered = copilot.messages.filter((m) => m.status === 'answered')
  const latestAnsweredId = answered.length > 0 ? answered[answered.length - 1].id : null
  useEffect(() => {
    setSelectedId(latestAnsweredId)
    setHighlightedId(null)
  }, [latestAnsweredId])

  const selected = copilot.messages.find((m) => m.id === selectedId)?.response ?? null

  function switchPipeline(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const next = draftPipeline.trim()
    if (next !== '' && next !== pipelineId) setSearchParams({ pipeline: next })
  }

  return (
    <div className="page page--wide">
      <h1 className="page__title">Copilot</h1>
      <p className="page__lede">
        Ask about one pipeline. Answers are built from its stored telemetry, ML predictions,
        alerts and root-cause analyses, with every claim checked against that evidence. Risk
        always comes from the stored ML prediction. Suggested actions are advice for you to
        review: the Copilot cannot run anything.
      </p>

      <form className="copilot-pipeline" onSubmit={switchPipeline}>
        <label className="query__label" htmlFor={inputId}>
          Pipeline ID
        </label>
        <div className="monitor-bar__input-row">
          <input
            id={inputId}
            className="input"
            list={listId}
            value={draftPipeline}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => setDraftPipeline(event.target.value)}
          />
          <datalist id={listId}>
            {SUGGESTED_PIPELINE_IDS.map((id) => (
              <option key={id} value={id} />
            ))}
          </datalist>
          <button type="submit" className="button">
            Switch
          </button>
        </div>
        <p className="copilot-pipeline__note">
          Switching pipelines starts a new conversation. Nothing is stored after you leave.
        </p>
      </form>

      <div className="copilot-layout">
        <CopilotConversation
          key={pipelineId}
          pipelineId={pipelineId}
          messages={copilot.messages}
          busy={copilot.busy}
          selectedId={selectedId}
          initialQuestion={initialQuestion}
          onAsk={copilot.ask}
          onCancel={copilot.cancel}
          onReset={copilot.reset}
          onSelect={(id) => {
            setSelectedId(id)
            setHighlightedId(null)
          }}
          onCitation={(messageId, evidenceId) => {
            setSelectedId(messageId)
            setHighlightedId(evidenceId)
          }}
        />
        <CopilotEvidencePanel response={selected} highlightedId={highlightedId} />
      </div>
    </div>
  )
}
