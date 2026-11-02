/**
 * The model's answer for one set of readings.
 *
 * Every value here is the backend's. The probability is multiplied by 100
 * only to express it as a percentage; the risk level and outcome are shown
 * exactly as returned, even where they look like they disagree (a MEDIUM
 * risk can come back as either outcome). Reconciling them would mean second-
 * guessing the model, which this dashboard does not do.
 */

import { MetricCard } from '@/components/common/MetricCard'
import { RiskBadge } from '@/components/common/RiskBadge'
import type { PredictionRequest, PredictionResponse } from '@/api'
import { formatClockTime, formatCount, formatPercent, formatSeconds } from '@/utils/format'
import { riskTone } from '@/utils/risk'

interface PredictionResultProps {
  result: PredictionResponse
  /** The readings this result was produced from. */
  request: PredictionRequest
  completedAt: Date | null
  /** True when the form no longer matches the readings evaluated. */
  stale: boolean
}

export function PredictionResult({ result, request, completedAt, stale }: PredictionResultProps) {
  const tone = riskTone(result.risk_level)
  const percent = result.failure_probability * 100
  // Bounds the bar to its track. The figure displayed is the model's own.
  const barWidth = Math.min(100, Math.max(0, percent))
  const outcome = result.failure_prediction ? 'failure' : 'normal'

  return (
    <article className={`risk-result risk-result--${tone}`} aria-label="Prediction result">
      <div className="risk-result__head">
        <div>
          <p className="risk-result__label">Failure probability</p>
          <p className="risk-result__probability">{formatPercent(percent)}</p>
        </div>
        <div className="risk-result__level">
          <p className="risk-result__label">Risk level</p>
          <RiskBadge level={result.risk_level} />
        </div>
      </div>

      <div className="meter" aria-hidden="true">
        <div className="meter__fill" style={{ width: `${barWidth}%` }} />
      </div>

      <dl className="risk-result__facts">
        <div className="risk-result__fact">
          <dt>Predicted outcome</dt>
          <dd>
            <span className={`verdict verdict--${outcome}`}>
              <span className="verdict__dot" aria-hidden="true" />
              {result.failure_prediction ? 'Failure' : 'Normal'}
            </span>
          </dd>
        </div>
        {completedAt !== null && (
          <div className="risk-result__fact">
            <dt>Evaluated</dt>
            <dd className="risk-result__time">{formatClockTime(completedAt.toISOString())}</dd>
          </div>
        )}
      </dl>

      {stale && (
        <p className="risk-result__stale">
          The readings have changed since this prediction. Run it again to evaluate the new
          values.
        </p>
      )}

      <section className="risk-result__section" aria-label="Readings evaluated">
        <h3 className="risk-result__subhead">Readings evaluated</h3>
        <div className="reading-grid">
          <MetricCard label="CPU usage" value={formatPercent(request.cpu_usage)} />
          <MetricCard label="Memory usage" value={formatPercent(request.memory_usage)} />
          <MetricCard
            label="Kafka lag"
            value={formatCount(request.kafka_lag)}
            caption="messages behind"
          />
          <MetricCard label="Retry count" value={formatCount(request.retry_count)} />
          <MetricCard label="Processing time" value={formatSeconds(request.processing_time)} />
        </div>
      </section>

      <p className="risk-result__provenance">
        Probability, risk level, and outcome are returned by the trained model on the backend and
        shown unchanged.
      </p>
    </article>
  )
}
