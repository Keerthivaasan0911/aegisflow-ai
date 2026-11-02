/**
 * Telemetry — Phase 5 Step 2.
 *
 * Reads the two existing telemetry endpoints for one pipeline at a time.
 * Nothing is computed or stored here beyond display formatting; the backend
 * remains the only source of truth.
 */

import { StateMessage } from '@/components/common/StateMessage'
import { PipelineQueryForm } from '@/components/telemetry/PipelineQueryForm'
import type { PipelineQuerySubmission } from '@/components/telemetry/PipelineQueryForm'
import { TelemetrySummary } from '@/components/telemetry/TelemetrySummary'
import { TelemetryTable } from '@/components/telemetry/TelemetryTable'
import { useTelemetryQuery } from '@/hooks/useTelemetryQuery'
import { formatClockTime } from '@/utils/format'

export function TelemetryPage() {
  const { status, records, error, activeRequest, fetchedAt, run, refresh } = useTelemetryQuery()

  const busy = status === 'loading'
  const isHistory = activeRequest?.mode === 'history'
  const offset = activeRequest?.offset ?? 0
  const limit = activeRequest?.limit ?? 0

  function handleSubmit(submission: PipelineQuerySubmission) {
    run({ ...submission, offset: 0 })
  }

  function goToPage(nextOffset: number) {
    if (activeRequest === null) return
    run({ ...activeRequest, offset: Math.max(0, nextOffset) })
  }

  // The API returns no total count, so a full page implies there may be
  // another one. This is the honest limit of what the backend reports.
  const mayHaveMore = isHistory && records.length === limit && records.length > 0

  return (
    <div className="page">
      <h1 className="page__title">Telemetry</h1>
      <p className="page__lede">
        Observations recorded for a pipeline, newest first. Enter a pipeline ID to load its
        telemetry from the backend.
      </p>

      <section className="page__section">
        <PipelineQueryForm
          onSubmit={handleSubmit}
          onRefresh={refresh}
          busy={busy}
          canRefresh={activeRequest !== null}
        />
      </section>

      {status === 'idle' && (
        <section className="page__section">
          <StateMessage title="No pipeline selected">
            <p>
              Enter a pipeline ID above to load its telemetry. Pipeline IDs are the values sent
              when the observation was recorded, such as <code>orders_pipeline</code>.
            </p>
          </StateMessage>
        </section>
      )}

      {busy && (
        <section className="page__section">
          <StateMessage title="Loading telemetry">
            <p>
              Requesting {activeRequest?.mode === 'recent' ? 'recent observations' : 'history'} for{' '}
              <code>{activeRequest?.pipelineId}</code>.
            </p>
          </StateMessage>
        </section>
      )}

      {status === 'error' && (
        <section className="page__section">
          <StateMessage
            tone="error"
            title="Could not load telemetry"
            action={
              <button type="button" className="button" onClick={refresh}>
                Try again
              </button>
            }
          >
            <p>{error}</p>
          </StateMessage>
        </section>
      )}

      {status === 'success' && records.length === 0 && (
        <section className="page__section">
          <StateMessage title="No telemetry for this pipeline">
            <p>
              The backend returned no observations for <code>{activeRequest?.pipelineId}</code>.
              That means either the pipeline has not recorded telemetry yet or no pipeline with
              that ID exists — the API reports both the same way.
            </p>
            {isHistory && offset > 0 && (
              <p>You are past the end of the history. Go back a page to see earlier records.</p>
            )}
          </StateMessage>
          {isHistory && offset > 0 && (
            <div className="pager">
              <button type="button" className="button" onClick={() => goToPage(offset - limit)}>
                Previous page
              </button>
            </div>
          )}
        </section>
      )}

      {status === 'success' && records.length > 0 && (
        <>
          <section className="page__section">
            <TelemetrySummary latest={records[0]} recordCount={records.length} />
          </section>

          <section className="page__section">
            <div className="section-head">
              <h2 className="page__section-title">
                {isHistory ? 'History' : 'Recent observations'}
              </h2>
              {fetchedAt !== null && (
                <span className="section-head__meta">
                  Updated {formatClockTime(fetchedAt.toISOString())}
                </span>
              )}
            </div>

            <TelemetryTable records={records} />

            {isHistory && (
              <div className="pager">
                <button
                  type="button"
                  className="button"
                  onClick={() => goToPage(offset - limit)}
                  disabled={offset === 0 || busy}
                >
                  Previous page
                </button>
                <span className="pager__position">
                  Records {offset + 1}–{offset + records.length}
                </span>
                <button
                  type="button"
                  className="button"
                  onClick={() => goToPage(offset + limit)}
                  disabled={!mayHaveMore || busy}
                >
                  Next page
                </button>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  )
}
