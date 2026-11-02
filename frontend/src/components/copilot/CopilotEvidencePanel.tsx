/**
 * The evidence behind one answer: the stored risk, the trend, and every
 * record the answer may cite, each labelled by what kind of evidence it is.
 */

import { useEffect, useState } from 'react'

import { RiskBadge } from '@/components/common/RiskBadge'
import { StateMessage } from '@/components/common/StateMessage'
import type { CopilotEvidenceCategory, CopilotEvidenceItem, CopilotResponse } from '@/api'
import { CATEGORY_LABELS, evidenceElementId } from '@/utils/copilot'
import { formatPercent, formatTimestamp } from '@/utils/format'

interface CopilotEvidencePanelProps {
  response: CopilotResponse | null
  highlightedId: string | null
}

const CATEGORY_ORDER: CopilotEvidenceCategory[] = [
  'ml_prediction',
  'observed',
  'rca_conclusion',
  'retrieved_knowledge',
]
const UNCITED_SHOWN = 4

function EvidenceCard({ item, cited, highlighted }: {
  item: CopilotEvidenceItem
  cited: boolean
  highlighted: boolean
}) {
  return (
    <li
      id={evidenceElementId(item.id)}
      className={highlighted ? 'evidence-card evidence-card--highlighted' : 'evidence-card'}
    >
      <div className="evidence-card__head">
        <code className="evidence-card__id">{item.id}</code>
        {cited && <span className="evidence-card__cited">Cited</span>}
      </div>
      <p className="evidence-card__title">{item.title}</p>
      <p className="evidence-card__summary">{item.summary}</p>
      {item.observed_at && (
        <p className="evidence-card__time">{formatTimestamp(item.observed_at)}</p>
      )}
      {item.facts.length > 0 && (
        <dl className="evidence-card__facts">
          {item.facts.map((fact, index) => (
            <div key={index}>
              <dt>{fact.label}</dt>
              <dd>{fact.value}</dd>
            </div>
          ))}
        </dl>
      )}
    </li>
  )
}

export function CopilotEvidencePanel({ response, highlightedId }: CopilotEvidencePanelProps) {
  const [showAll, setShowAll] = useState(false)

  useEffect(() => {
    if (highlightedId === null) return
    document.getElementById(evidenceElementId(highlightedId))?.scrollIntoView({
      behavior: 'smooth',
      block: 'nearest',
    })
  }, [highlightedId])

  if (response === null) {
    return (
      <aside className="copilot-evidence" aria-label="Evidence">
        <StateMessage title="Evidence appears here">
          <p>Each answer shows the stored records it was built from.</p>
        </StateMessage>
      </aside>
    )
  }

  const cited = new Set(response.cited_evidence_ids)
  const risk = response.risk_snapshot
  const trend = response.trend

  return (
    <aside className="copilot-evidence" aria-label="Evidence">
      <section className="copilot-risk">
        <h2 className="copilot-evidence__title">Current risk</h2>
        {risk ? (
          <>
            <div className="copilot-risk__row">
              <RiskBadge level={risk.risk_level} />
              <span className="copilot-risk__probability">
                {formatPercent(risk.failure_probability * 100)}
              </span>
            </div>
            <p className="copilot-risk__source">
              Stored ML prediction <code>{risk.prediction_id}</code> for{' '}
              <code>{risk.telemetry_id}</code>, {formatTimestamp(risk.observed_at)}. Set by the
              model at ingestion; the Copilot cannot change it.
            </p>
          </>
        ) : (
          <p className="copilot-risk__source">
            No stored ML prediction for the latest observation, so no current risk is shown.
          </p>
        )}
        <p className="copilot-risk__trend">
          <strong>Trend: {trend.direction.replace('_', ' ')}.</strong> {trend.basis}
        </p>
      </section>

      {CATEGORY_ORDER.map((category) => {
        const items = response.evidence.filter((item) => item.category === category)
        if (items.length === 0) return null
        const ordered = [
          ...items.filter((item) => cited.has(item.id)),
          ...items.filter((item) => !cited.has(item.id)),
        ]
        const visible = showAll
          ? ordered
          : ordered.filter(
              (item, index) =>
                cited.has(item.id) || item.id === highlightedId || index < UNCITED_SHOWN,
            )
        return (
          <section key={category} className="copilot-evidence__group">
            <h3 className="copilot-evidence__subtitle">
              {CATEGORY_LABELS[category]} <span>({items.length})</span>
            </h3>
            <ul className="copilot-evidence__list">
              {visible.map((item) => (
                <EvidenceCard
                  key={item.id}
                  item={item}
                  cited={cited.has(item.id)}
                  highlighted={item.id === highlightedId}
                />
              ))}
            </ul>
          </section>
        )
      })}

      {response.evidence.length > 0 && (
        <button type="button" className="button" onClick={() => setShowAll((value) => !value)}>
          {showAll ? 'Show cited and recent evidence only' : 'Show all evidence'}
        </button>
      )}
    </aside>
  )
}
