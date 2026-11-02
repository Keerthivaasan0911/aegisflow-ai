/**
 * The prediction the backend stored for the latest observation.
 *
 * Stored ML output, shown exactly as returned: the probability is
 * multiplied by 100 only to display it as a percentage. Nothing is
 * recomputed. Styled like the Failure risk page's result, but built from
 * the stored prediction alone — it needs no readings, so no telemetry has
 * to be re-mapped onto model features in the browser.
 */

import { RiskBadge } from '@/components/common/RiskBadge'
import type { TelemetryResponse } from '@/api'
import { formatPercent, formatTimestamp } from '@/utils/format'
import { riskTone } from '@/utils/risk'

interface StoredPredictionPanelProps {
  /** The latest observation; its `prediction` is what is shown. */
  observation: TelemetryResponse
}

export function StoredPredictionPanel({ observation }: StoredPredictionPanelProps) {
  const prediction = observation.prediction ?? null
  const observed = formatTimestamp(observation.timestamp)

  if (prediction === null) {
    return (
      <article className="risk-result stored-prediction" aria-label="Stored failure prediction">
        <h2 className="stored-prediction__title">Failure risk</h2>
        <p className="stored-prediction__sub">Latest observation · {observed}</p>
        <p className="stored-prediction__empty">
          No prediction is stored for this observation. The backend stores the observation without
          one when the model is unavailable, and observations from before automatic prediction have
          none.
        </p>
      </article>
    )
  }

  const tone = riskTone(prediction.risk_level)
  const percent = prediction.failure_probability * 100
  // Bounds the bar to its track; the figure shown is the model's own.
  const barWidth = Math.min(100, Math.max(0, percent))
  const failure = prediction.failure_prediction

  return (
    <article
      className={`risk-result risk-result--${tone} stored-prediction`}
      aria-label="Stored failure prediction"
    >
      <h2 className="stored-prediction__title">Failure risk</h2>
      <p className="stored-prediction__sub">Latest stored prediction · {observed}</p>

      <div className="risk-result__head">
        <div>
          <p className="risk-result__label">Failure probability</p>
          <p className="risk-result__probability">{formatPercent(percent)}</p>
        </div>
        <div className="risk-result__level">
          <p className="risk-result__label">Risk level</p>
          <RiskBadge level={prediction.risk_level} />
        </div>
      </div>

      <div className="meter" aria-hidden="true">
        <div className="meter__fill" style={{ width: `${barWidth}%` }} />
      </div>

      <dl className="risk-result__facts">
        <div className="risk-result__fact">
          <dt>Predicted outcome</dt>
          <dd>
            <span className={failure ? 'verdict verdict--failure' : 'verdict verdict--normal'}>
              <span className="verdict__dot" aria-hidden="true" />
              {failure ? 'Predicted failure' : 'Normal'}
            </span>
          </dd>
        </div>
      </dl>

      <p className="risk-result__provenance">
        Stored by the backend's Random Forest model when this observation was ingested, and shown
        unchanged. This is the authoritative risk indicator.
      </p>
    </article>
  )
}
