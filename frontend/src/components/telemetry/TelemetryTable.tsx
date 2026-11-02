/**
 * Telemetry records, newest first — the order the backend returns them in.
 *
 * Numeric columns are right-aligned and set in the mono face so figures
 * line up down the column and can be compared at a glance.
 *
 * The Risk column shows the risk level of the prediction the backend
 * stored for each record (Phase 6.2), exactly as returned — nothing is
 * computed here. Records without a stored prediction show a dash.
 */

import { RiskBadge } from '@/components/common/RiskBadge'
import { StatusPill } from '@/components/common/StatusPill'
import type { TelemetryResponse } from '@/api'
import { formatCount, formatPercent, formatSeconds, formatTimestamp } from '@/utils/format'

interface TelemetryTableProps {
  records: TelemetryResponse[]
}

export function TelemetryTable({ records }: TelemetryTableProps) {
  return (
    <div className="table-wrap">
      <table className="data-table">
        <caption className="data-table__caption">
          Telemetry observations, newest first
        </caption>
        <thead>
          <tr>
            <th scope="col">Timestamp</th>
            <th scope="col">Status</th>
            <th scope="col">Risk</th>
            <th scope="col" className="data-table__num">CPU</th>
            <th scope="col" className="data-table__num">Memory</th>
            <th scope="col" className="data-table__num">Kafka lag</th>
            <th scope="col" className="data-table__num">Processing</th>
            <th scope="col" className="data-table__num">Retries</th>
            <th scope="col" className="data-table__num">Failures</th>
          </tr>
        </thead>
        <tbody>
          {records.map((record) => (
            <tr key={record.id}>
              <td className="data-table__time">{formatTimestamp(record.timestamp)}</td>
              <td>
                <StatusPill status={record.pipeline_status} />
              </td>
              <td>
                {record.prediction ? (
                  <RiskBadge level={record.prediction.risk_level} />
                ) : (
                  <>
                    <span aria-hidden="true">—</span>
                    <span className="visually-hidden">No stored prediction</span>
                  </>
                )}
              </td>
              <td className="data-table__num">{formatPercent(record.cpu_utilization)}</td>
              <td className="data-table__num">{formatPercent(record.memory_utilization)}</td>
              <td className="data-table__num">{formatCount(record.kafka_lag)}</td>
              <td className="data-table__num">
                {formatSeconds(record.processing_time_seconds)}
              </td>
              <td className="data-table__num">{formatCount(record.retry_count)}</td>
              <td className="data-table__num">{formatCount(record.task_failures)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
