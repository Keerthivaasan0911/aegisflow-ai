/**
 * Telemetry endpoints.
 *
 * Both reads return records newest first, and both return HTTP 200 with an
 * empty array when a pipeline has no telemetry. The backend has no pipeline
 * registry in this phase, so "unknown pipeline" and "no data yet" are
 * indistinguishable — callers must not treat an empty array as an error.
 */

import { apiClient } from './client'
import { endpoints } from './endpoints'
import type {
  AutomaticRootCauseAnalysisResponse,
  RecentTelemetryParams,
  TelemetryListParams,
  TelemetryResponse,
} from './types'

/** Backend validation bounds, mirrored from app/api/telemetry.py. */
export const TELEMETRY_LIMITS = {
  history: { default: 50, min: 1, max: 500 },
  recent: { default: 10, min: 1, max: 100 },
} as const

/**
 * GET /api/v1/telemetry/{pipeline_id}
 *
 * Paged history. `limit` must be 1–500 and `offset` >= 0, or the backend
 * answers 422.
 */
export function getTelemetryHistory(
  pipelineId: string,
  params: TelemetryListParams = {},
  signal?: AbortSignal,
): Promise<TelemetryResponse[]> {
  return apiClient.get<TelemetryResponse[]>(
    endpoints.telemetry.listForPipeline(pipelineId),
    { query: { limit: params.limit, offset: params.offset }, signal },
  )
}

/**
 * GET /api/v1/telemetry/{pipeline_id}/recent
 *
 * The latest observations only. `limit` must be 1–100; this endpoint takes
 * no offset.
 */
export function getRecentTelemetry(
  pipelineId: string,
  params: RecentTelemetryParams = {},
  signal?: AbortSignal,
): Promise<TelemetryResponse[]> {
  return apiClient.get<TelemetryResponse[]>(
    endpoints.telemetry.recentForPipeline(pipelineId),
    { query: { limit: params.limit }, signal },
  )
}

/**
 * GET /api/v1/telemetry/{pipeline_id}/root-cause-analysis/latest
 *
 * The newest automatic root-cause analysis stored for a pipeline, by
 * observation time. Resolves to null — the backend answers HTTP 200 with a
 * null body — when the pipeline has no analysis yet or is unknown.
 */
export function getLatestRootCauseAnalysis(
  pipelineId: string,
  signal?: AbortSignal,
): Promise<AutomaticRootCauseAnalysisResponse | null> {
  return apiClient.get<AutomaticRootCauseAnalysisResponse | null>(
    endpoints.telemetry.latestRootCauseAnalysis(pipelineId),
    { signal },
  )
}
