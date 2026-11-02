/**
 * The newest stored automatic root-cause analysis for the pipeline, with
 * which observation it explains.
 *
 * The analysis itself is rendered by the existing RootCauseAnalysisPanel
 * (root cause, explanation, evidence, actions, sources, provenance); this
 * panel only adds context. The latest analysis is not necessarily about
 * the latest observation, so that is always stated.
 *
 * The backend reports no in-progress or failed state for an analysis, so
 * when the latest observation is HIGH risk but has no analysis, nothing is
 * claimed beyond that fact.
 */

import { Link } from 'react-router-dom'

import { StateMessage } from '@/components/common/StateMessage'
import { RootCauseAnalysisPanel } from '@/components/rootCause/RootCauseAnalysisPanel'
import type { AutomaticRootCauseAnalysisResponse, TelemetryResponse } from '@/api'
import { formatClockTime, formatTimestamp } from '@/utils/format'
import { copilotLink } from '@/utils/copilot'
import { classifyLatestAnalysis } from '@/utils/monitor'

interface LatestAnalysisPanelProps {
  latest: TelemetryResponse | null
  analysis: AutomaticRootCauseAnalysisResponse | null
}

export function LatestAnalysisPanel({ latest, analysis }: LatestAnalysisPanelProps) {
  const relation = classifyLatestAnalysis(latest, analysis)

  return (
    <section className="page__section" aria-label="Latest automatic root-cause analysis">
      <h2 className="page__section-title">Latest automatic root-cause analysis</h2>

      {relation === 'none' && (
        <StateMessage title="No automatic analysis stored for this pipeline">
          <p>
            The backend analyses an observation automatically when its stored prediction is HIGH
            risk. None is stored for this pipeline.
          </p>
        </StateMessage>
      )}

      {relation === 'latest-high-without-analysis' && latest !== null && (
        <StateMessage title="No analysis stored for this observation yet">
          <p>
            The latest observation, recorded {formatTimestamp(latest.timestamp)}, has a stored HIGH
            risk prediction, and no automatic analysis is stored for it.
          </p>
        </StateMessage>
      )}

      {analysis !== null && (
        <div className="latest-analysis">
          <p
            className={
              relation === 'explains-latest'
                ? 'analysis-context analysis-context--latest'
                : 'analysis-context analysis-context--earlier'
            }
          >
            {relation === 'explains-latest'
              ? 'Explains the latest observation, recorded '
              : 'Explains an earlier observation, recorded '}
            <time dateTime={analysis.observed_at}>{formatTimestamp(analysis.observed_at)}</time>
            {relation === 'explains-latest' ? '. ' : ' — not the latest observation. '}
            Stored at {formatClockTime(analysis.created_at)}.
          </p>
          <RootCauseAnalysisPanel analysis={analysis} />
          <p className="latest-analysis__copilot">
            <Link to={copilotLink(analysis.pipeline_id, 'Why is my pipeline showing HIGH risk?')}>
              Ask the Copilot about this pipeline
            </Link>
          </p>
        </div>
      )}
    </section>
  )
}
