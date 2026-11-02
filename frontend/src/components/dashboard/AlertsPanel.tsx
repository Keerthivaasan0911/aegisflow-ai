/**
 * Active alerts across all pipelines, and the most recently resolved ones.
 *
 * Alerts come from the backend: each is opened by a stored HIGH prediction
 * and resolved automatically after sustained non-HIGH predictions, or by
 * hand here. Clicking a pipeline switches the dashboard to it.
 */

import { useId } from 'react'
import { Link } from 'react-router-dom'

import { StateMessage } from '@/components/common/StateMessage'
import type { ActiveAlerts } from '@/hooks/useActiveAlerts'
import type { AlertResponse } from '@/api'
import { copilotLink } from '@/utils/copilot'
import { formatClockTime, formatCount, formatPercent, formatTimestamp } from '@/utils/format'

interface AlertsPanelProps {
  alerts: ActiveAlerts
  watchedPipelineId: string
  onWatch: (pipelineId: string) => void
}

function percent(probability: number): string {
  return formatPercent(probability * 100)
}

function statusLine(alerts: ActiveAlerts): string {
  const updated = alerts.lastUpdated === null ? null : formatClockTime(alerts.lastUpdated.toISOString())
  const retry = `retrying in ${Math.round(alerts.nextRefreshMs / 1000)} s`
  if (alerts.stale) return `Update failed — showing alerts from ${updated}; ${retry}.`
  if (updated === null) return alerts.error === null ? 'Loading…' : `Not loaded; ${retry}.`
  return `Updated ${updated}`
}

interface ActiveAlertItemProps {
  alert: AlertResponse
  watched: boolean
  busy: boolean
  onWatch: (pipelineId: string) => void
  onAcknowledge: (alertId: number) => void
  onResolve: (alertId: number) => void
}

function ActiveAlertItem({
  alert,
  watched,
  busy,
  onWatch,
  onAcknowledge,
  onResolve,
}: ActiveAlertItemProps) {
  const acknowledged = alert.status === 'acknowledged'
  return (
    <li className={watched ? 'alert-item alert-item--watched' : 'alert-item'}>
      <div className="alert-item__head">
        <button
          type="button"
          className="alert-item__pipeline"
          onClick={() => onWatch(alert.pipeline_id)}
          aria-label={`Watch ${alert.pipeline_id} on the dashboard`}
          aria-current={watched ? 'true' : undefined}
        >
          {alert.pipeline_id}
        </button>
        <span className={`alert-status alert-status--${alert.status}`}>
          {acknowledged ? 'Acknowledged' : 'Open'}
        </span>
      </div>

      <dl className="alert-item__facts">
        <div>
          <dt>Opened</dt>
          <dd>{formatTimestamp(alert.opened_at)}</dd>
        </div>
        <div>
          <dt>Last HIGH</dt>
          <dd>{formatTimestamp(alert.last_seen_at)}</dd>
        </div>
        <div>
          <dt>HIGH observations</dt>
          <dd>{formatCount(alert.high_observation_count)}</dd>
        </div>
        <div>
          <dt>Peak</dt>
          <dd>{percent(alert.peak_failure_probability)}</dd>
        </div>
        <div>
          <dt>Latest</dt>
          <dd>{percent(alert.latest_failure_probability)}</dd>
        </div>
      </dl>

      <div className="alert-item__actions">
        <button
          type="button"
          className="button"
          disabled={busy || acknowledged}
          onClick={() => onAcknowledge(alert.id)}
        >
          {acknowledged ? 'Acknowledged' : 'Acknowledge'}
        </button>
        <button type="button" className="button" disabled={busy} onClick={() => onResolve(alert.id)}>
          Resolve
        </button>
        <Link
          className="button"
          to={copilotLink(alert.pipeline_id, 'What is causing the current alert?')}
        >
          Ask Copilot
        </Link>
      </div>
    </li>
  )
}

export function AlertsPanel({ alerts, watchedPipelineId, onWatch }: AlertsPanelProps) {
  const titleId = useId()
  const hasData = alerts.lastUpdated !== null

  return (
    <section className="page__section alerts" aria-labelledby={titleId}>
      <div className="alerts__head">
        <h2 id={titleId} className="page__section-title alerts__title">
          Active alerts ({alerts.active.length})
        </h2>
        <p className={alerts.error === null ? 'alerts__status' : 'alerts__status alerts__status--stale'}>
          {statusLine(alerts)}
        </p>
      </div>

      {alerts.actionError !== null && (
        <p className="alerts__action-error" role="alert">
          {alerts.actionError}
        </p>
      )}

      {alerts.loading && <StateMessage title="Loading alerts" />}

      {!hasData && alerts.error !== null && (
        <StateMessage tone="error" title="Could not load alerts">
          <p>{alerts.error}</p>
          <p>The dashboard keeps retrying on its own.</p>
        </StateMessage>
      )}

      {hasData && alerts.active.length === 0 && <p className="alerts__empty">No active alerts.</p>}

      {alerts.active.length > 0 && (
        <ul className="alert-list">
          {alerts.active.map((alert) => (
            <ActiveAlertItem
              key={alert.id}
              alert={alert}
              watched={alert.pipeline_id === watchedPipelineId}
              busy={alerts.busyAlertId === alert.id}
              onWatch={onWatch}
              onAcknowledge={(alertId) => void alerts.acknowledge(alertId)}
              onResolve={(alertId) => void alerts.resolve(alertId)}
            />
          ))}
        </ul>
      )}

      {hasData && (
        <div className="alerts__resolved">
          <h3 className="alerts__subtitle">Recently resolved</h3>
          {alerts.resolved.length === 0 ? (
            <p className="alerts__empty">None yet.</p>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <caption className="visually-hidden">Recently resolved alerts, newest first</caption>
                <thead>
                  <tr>
                    <th scope="col">Pipeline</th>
                    <th scope="col">Opened</th>
                    <th scope="col">Resolved</th>
                    <th scope="col">Resolution</th>
                    <th scope="col" className="data-table__num">
                      Peak
                    </th>
                    <th scope="col" className="data-table__num">
                      HIGH obs.
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {alerts.resolved.map((alert) => (
                    <tr key={alert.id}>
                      <td className="alerts__pipeline-cell">{alert.pipeline_id}</td>
                      <td>{formatTimestamp(alert.opened_at)}</td>
                      <td>{alert.resolved_at === null ? '—' : formatTimestamp(alert.resolved_at)}</td>
                      <td>{alert.resolution === 'manual' ? 'Manual' : 'Automatic'}</td>
                      <td className="data-table__num">{percent(alert.peak_failure_probability)}</td>
                      <td className="data-table__num">{formatCount(alert.high_observation_count)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  )
}
