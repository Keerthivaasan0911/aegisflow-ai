/**
 * Headline readings from the newest observation in the current result set.
 *
 * The thresholds below are the backend's own, copied from
 * backend/app/llm/mock_provider.py so the dashboard flags the same values
 * the analysis layer treats as elevated. They are a display aid only — no
 * risk scoring happens in the frontend.
 */

import { MetricCard } from '@/components/common/MetricCard'
import type { MetricEmphasis } from '@/components/common/MetricCard'
import { StatusPill } from '@/components/common/StatusPill'
import type { TelemetryResponse } from '@/api'
import { formatAge, formatCount, formatPercent, formatSeconds, formatTimestamp } from '@/utils/format'

const THRESHOLDS = {
  cpu: 80,
  memory: 80,
  kafkaLag: 1000,
  retryCount: 3,
  processingTimeSeconds: 300,
} as const

function emphasise(value: number, threshold: number): MetricEmphasis {
  if (value >= threshold) return 'critical'
  if (value >= threshold * 0.8) return 'elevated'
  return 'normal'
}

interface TelemetrySummaryProps {
  latest: TelemetryResponse
  /** Number of records in the current result set. */
  recordCount: number
}

export function TelemetrySummary({ latest, recordCount }: TelemetrySummaryProps) {
  return (
    <section className="summary" aria-label="Latest observation">
      <div className="summary__head">
        <div>
          <h2 className="summary__title">Latest observation</h2>
          <p className="summary__sub">
            {formatTimestamp(latest.timestamp)} · {formatAge(latest.timestamp)} · showing{' '}
            {formatCount(recordCount)} record{recordCount === 1 ? '' : 's'}
          </p>
        </div>
        <StatusPill status={latest.pipeline_status} />
      </div>

      <div className="summary__grid">
        <MetricCard
          label="CPU utilization"
          value={formatPercent(latest.cpu_utilization)}
          emphasis={emphasise(latest.cpu_utilization, THRESHOLDS.cpu)}
        />
        <MetricCard
          label="Memory utilization"
          value={formatPercent(latest.memory_utilization)}
          emphasis={emphasise(latest.memory_utilization, THRESHOLDS.memory)}
        />
        <MetricCard
          label="Kafka lag"
          value={formatCount(latest.kafka_lag)}
          caption="messages behind"
          emphasis={emphasise(latest.kafka_lag, THRESHOLDS.kafkaLag)}
        />
        <MetricCard
          label="Processing time"
          value={formatSeconds(latest.processing_time_seconds)}
          emphasis={emphasise(latest.processing_time_seconds, THRESHOLDS.processingTimeSeconds)}
        />
        <MetricCard
          label="Retries"
          value={formatCount(latest.retry_count)}
          emphasis={emphasise(latest.retry_count, THRESHOLDS.retryCount)}
        />
        <MetricCard
          label="Task failures"
          value={formatCount(latest.task_failures)}
          emphasis={latest.task_failures > 0 ? 'critical' : 'normal'}
        />
      </div>

      <p className="summary__guide">
        Reading guide — metric emphasis only. Colours mark readings above fixed per-metric
        thresholds; they are not the model's prediction. The ML risk level is authoritative.
      </p>
    </section>
  )
}
