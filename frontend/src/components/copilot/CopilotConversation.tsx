/**
 * The conversation: starter questions, each question with its answer (or
 * its progress or failure), and the question box.
 */

import { useId, useState } from 'react'
import type { FormEvent } from 'react'

import { StateMessage } from '@/components/common/StateMessage'
import { CopilotActions } from '@/components/copilot/CopilotActions'
import { AnalysisProgress } from '@/components/rootCause/AnalysisProgress'
import type { CopilotMessage } from '@/hooks/useCopilot'
import { COPILOT_LIMITS, STARTER_QUESTIONS } from '@/utils/copilot'
import { describeLlmProvider } from '@/utils/rootCause'

interface CopilotConversationProps {
  pipelineId: string
  messages: CopilotMessage[]
  busy: boolean
  selectedId: number | null
  initialQuestion: string
  onAsk: (question: string) => void
  onCancel: () => void
  onReset: () => void
  onSelect: (messageId: number) => void
  onCitation: (messageId: number, evidenceId: string) => void
}

function Answer({ message, selected, onSelect, onCitation }: {
  message: CopilotMessage
  selected: boolean
  onSelect: () => void
  onCitation: (evidenceId: string) => void
}) {
  const response = message.response
  if (response === null) return null
  const provider = describeLlmProvider(response.llm_provider)
  const evidenceOnly = response.answer_source === 'evidence_only'

  return (
    <div className={selected ? 'copilot-answer copilot-answer--selected' : 'copilot-answer'}>
      <div className="copilot-answer__badges">
        {evidenceOnly ? (
          <span className="source-badge source-badge--evidence">Evidence-only answer</span>
        ) : (
          <span className="source-badge">
            {provider.isMock ? 'Mock provider (not a language model)' : 'AI-generated answer'}
          </span>
        )}
      </div>

      <p className="copilot-answer__text">{response.answer}</p>

      {response.cited_evidence_ids.length > 0 && (
        <div className="copilot-answer__citations">
          <span className="copilot-answer__label">Cites:</span>
          {response.cited_evidence_ids.map((id) => (
            <button key={id} type="button" className="citation" onClick={() => onCitation(id)}>
              {id}
            </button>
          ))}
        </div>
      )}

      {response.limitations.length > 0 && (
        <div className="copilot-notes copilot-notes--limits">
          <p className="copilot-notes__title">What the evidence cannot tell you</p>
          <ul>
            {response.limitations.map((note, index) => (
              <li key={index}>{note}</li>
            ))}
          </ul>
        </div>
      )}

      {response.warnings.length > 0 && (
        <div className="copilot-notes copilot-notes--warnings" role="note">
          <p className="copilot-notes__title">Checks on this answer</p>
          <ul>
            {response.warnings.map((note, index) => (
              <li key={index}>{note}</li>
            ))}
          </ul>
        </div>
      )}

      <CopilotActions actions={response.suggested_actions} onCitation={onCitation} />

      {!selected && (
        <button type="button" className="button copilot-answer__show" onClick={onSelect}>
          Show this answer&apos;s evidence
        </button>
      )}
    </div>
  )
}

export function CopilotConversation({
  pipelineId,
  messages,
  busy,
  selectedId,
  initialQuestion,
  onAsk,
  onCancel,
  onReset,
  onSelect,
  onCitation,
}: CopilotConversationProps) {
  const inputId = useId()
  const [draft, setDraft] = useState(initialQuestion)

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (draft.trim() === '' || busy) return
    onAsk(draft)
    setDraft('')
  }

  return (
    <section className="copilot-conversation" aria-label="Conversation">
      {messages.length === 0 ? (
        <StateMessage title={`Ask about ${pipelineId}`}>
          <p>
            Answers come from this pipeline&apos;s stored telemetry, ML predictions, alerts and
            root-cause analyses, plus the troubleshooting knowledge base.
          </p>
          <div className="copilot-starters">
            {STARTER_QUESTIONS.map((question) => (
              <button
                key={question}
                type="button"
                className="button copilot-starters__item"
                disabled={busy}
                onClick={() => onAsk(question)}
              >
                {question}
              </button>
            ))}
          </div>
        </StateMessage>
      ) : (
        <ol className="copilot-messages">
          {messages.map((message) => (
            <li key={message.id} className="copilot-message">
              <p className="copilot-message__question">{message.question}</p>
              {message.status === 'loading' && (
                <AnalysisProgress startedAt={message.startedAt} onCancel={onCancel} />
              )}
              {message.status === 'failed' && message.failure && (
                <StateMessage tone="error" title={message.failure.title}>
                  <p>{message.failure.message}</p>
                  {message.failure.hint && <p>{message.failure.hint}</p>}
                </StateMessage>
              )}
              {message.status === 'answered' && (
                <Answer
                  message={message}
                  selected={message.id === selectedId}
                  onSelect={() => onSelect(message.id)}
                  onCitation={(evidenceId) => onCitation(message.id, evidenceId)}
                />
              )}
            </li>
          ))}
        </ol>
      )}

      <form className="copilot-input" onSubmit={submit}>
        <label className="query__label" htmlFor={inputId}>
          Your question
        </label>
        <textarea
          id={inputId}
          className="input copilot-input__box"
          rows={3}
          maxLength={COPILOT_LIMITS.questionChars}
          value={draft}
          placeholder="e.g. What should I investigate first?"
          onChange={(event) => setDraft(event.target.value)}
        />
        <div className="copilot-input__row">
          <span className="copilot-input__count">
            {draft.length}/{COPILOT_LIMITS.questionChars}
          </span>
          <button type="button" className="button" onClick={onReset} disabled={messages.length === 0}>
            New conversation
          </button>
          <button type="submit" className="button button--primary" disabled={busy || draft.trim() === ''}>
            Ask
          </button>
        </div>
      </form>
    </section>
  )
}
