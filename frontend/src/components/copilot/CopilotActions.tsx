/**
 * Suggested troubleshooting actions: advice for a human, never executed.
 *
 * Each action can be copied. There is deliberately no control that runs,
 * applies or schedules anything.
 */

import { useState } from 'react'

import type { CopilotSuggestedAction } from '@/api'

interface CopilotActionsProps {
  actions: CopilotSuggestedAction[]
  onCitation: (evidenceId: string) => void
}

export function CopilotActions({ actions, onCitation }: CopilotActionsProps) {
  const [copied, setCopied] = useState<number | null>(null)

  if (actions.length === 0) return null

  function copy(index: number, text: string) {
    void navigator.clipboard?.writeText(text).then(
      () => setCopied(index),
      () => setCopied(null),
    )
  }

  return (
    <section className="copilot-actions" aria-label="Suggested actions">
      <h3 className="copilot-actions__title">Suggested actions</h3>
      <p className="copilot-actions__note">
        Advice for you to review. AegisFlow has not carried out any of these and cannot.
      </p>
      <ol className="copilot-actions__list">
        {actions.map((action, index) => (
          <li key={index} className="copilot-action">
            <div className="copilot-action__head">
              <span className="copilot-action__text">{action.action}</span>
              <span
                className={
                  action.impact === 'high_impact'
                    ? 'impact-badge impact-badge--high'
                    : 'impact-badge'
                }
              >
                {action.impact === 'high_impact' ? 'High impact — needs approval' : 'Routine'}
              </span>
            </div>
            {action.rationale && <p className="copilot-action__why">{action.rationale}</p>}
            <div className="copilot-action__foot">
              {action.evidence_ids.map((id) => (
                <button key={id} type="button" className="citation" onClick={() => onCitation(id)}>
                  {id}
                </button>
              ))}
              <button
                type="button"
                className="button copilot-action__copy"
                onClick={() => copy(index, action.action)}
              >
                {copied === index ? 'Copied' : 'Copy'}
              </button>
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}
