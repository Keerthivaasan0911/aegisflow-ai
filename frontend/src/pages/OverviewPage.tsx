/**
 * Overview — the unified live dashboard (Phase 6.4).
 *
 * Active alerts across all pipelines head the page (Phase 6.5). Below, it
 * watches one pipeline and shows what the backend has stored for it: the
 * latest telemetry, the model's stored prediction, the latest automatic
 * root-cause analysis, and the recent observations. Everything is read from
 * existing endpoints on a 5-second refresh; nothing is predicted, scored, or
 * analysed in the browser.
 *
 * The watched pipeline lives in the URL (?pipeline=…), so a view survives a
 * reload and can be shared. With no pipeline in the URL, the default is used.
 */

import { useSearchParams } from 'react-router-dom'

import { StateMessage } from '@/components/common/StateMessage'
import { AlertsPanel } from '@/components/dashboard/AlertsPanel'
import { LatestAnalysisPanel } from '@/components/dashboard/LatestAnalysisPanel'
import { PipelineSelector } from '@/components/dashboard/PipelineSelector'
import { StoredPredictionPanel } from '@/components/dashboard/StoredPredictionPanel'
import { TelemetrySummary } from '@/components/telemetry/TelemetrySummary'
import { TelemetryTable } from '@/components/telemetry/TelemetryTable'
import { useActiveAlerts } from '@/hooks/useActiveAlerts'
import { RECENT_LIMIT, usePipelineMonitor } from '@/hooks/usePipelineMonitor'
import { resolvePipelineId } from '@/utils/monitor'

export function OverviewPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const pipelineId = resolvePipelineId(searchParams.get('pipeline'))
  const monitor = usePipelineMonitor(pipelineId)
  const alerts = useActiveAlerts()
  const { latest, recent } = monitor
  const watch = (next: string) => setSearchParams({ pipeline: next })

  return (
    <div className="page page--wide">
      <h1 className="page__title">Overview</h1>
      <p className="page__lede">
        A live view of one pipeline: its latest telemetry, the failure prediction the backend stored
        for it, and the latest automatic root-cause analysis. The backend produces all of these;
        this page reads and displays them.
      </p>

      <AlertsPanel alerts={alerts} watchedPipelineId={pipelineId} onWatch={watch} />

      <section className="page__section">
        <PipelineSelector
          key={pipelineId}
          pipelineId={pipelineId}
          onSelect={watch}
          paused={monitor.paused}
          refreshing={monitor.refreshing}
          lastUpdated={monitor.lastUpdated}
          stale={monitor.stale}
          error={monitor.error}
          nextRefreshMs={monitor.nextRefreshMs}
          onTogglePause={() => monitor.setPaused(!monitor.paused)}
          onRefresh={monitor.refresh}
        />
      </section>

      {monitor.loading && (
        <section className="page__section">
          <StateMessage title={`Loading ${pipelineId}`}>
            <p>Fetching the latest telemetry and analysis from the backend.</p>
          </StateMessage>
        </section>
      )}

      {monitor.lastUpdated === null && monitor.error !== null && (
        <section className="page__section">
          <StateMessage tone="error" title={`Could not load ${pipelineId}`}>
            <p>{monitor.error}</p>
            <p>The dashboard keeps retrying on its own.</p>
          </StateMessage>
        </section>
      )}

      {monitor.lastUpdated !== null && latest === null && (
        <section className="page__section">
          <StateMessage title={`No telemetry for ${pipelineId} yet`}>
            <p>
              Observations appear here as the backend ingests them — for example from the
              telemetry simulator (<code>poetry run python -m app.simulation</code>). The backend
              reports an unknown pipeline the same way, as no telemetry.
            </p>
          </StateMessage>
        </section>
      )}

      {latest !== null && (
        <>
          <div className="page__section dashboard-grid">
            <TelemetrySummary latest={latest} recordCount={recent.length} />
            <StoredPredictionPanel observation={latest} />
          </div>

          <LatestAnalysisPanel latest={latest} analysis={monitor.analysis} />

          <section className="page__section" aria-label="Recent observations">
            <h2 className="page__section-title">Recent observations</h2>
            <TelemetryTable records={recent} />
          </section>
        </>
      )}

      <p className="monitor-note">
        Reads <code>GET /api/v1/telemetry/{'{pipeline_id}'}/recent?limit={RECENT_LIMIT}</code> and{' '}
        <code>GET /api/v1/telemetry/{'{pipeline_id}'}/root-cause-analysis/latest</code>, and alerts
        from <code>GET /api/v1/alerts</code>. Refreshing pauses while this tab is hidden.
      </p>
    </div>
  )
}
