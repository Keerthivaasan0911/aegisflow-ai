/**
 * Pure logic for the live pipeline dashboard (Phase 6.4).
 *
 * Nothing here predicts, scores, or analyses. Risk comes only from the
 * backend's stored prediction (`risk_level`); this module just reads it to
 * decide what to say about the latest stored analysis.
 */

import type { AutomaticRootCauseAnalysisResponse, TelemetryResponse } from '@/api'

/** Normal refresh interval. */
export const POLL_INTERVAL_MS = 5_000

/**
 * Delay before the next refresh, indexed by consecutive failures:
 * none → 5 s, one → 10 s, two → 20 s, three or more → 30 s. A success
 * resets the count, and so the delay, to 5 s.
 */
export const BACKOFF_SCHEDULE_MS = [POLL_INTERVAL_MS, 10_000, 20_000, 30_000] as const

export function pollDelayMs(consecutiveFailures: number): number {
  const failures = Number.isFinite(consecutiveFailures) ? Math.floor(consecutiveFailures) : 0
  const index = Math.min(Math.max(0, failures), BACKOFF_SCHEDULE_MS.length - 1)
  return BACKOFF_SCHEDULE_MS[index]
}

/**
 * Pipeline shown when the URL names none. The same ID the Telemetry page
 * uses as its example, and the first of the simulator's default pipelines.
 */
export const DEFAULT_PIPELINE_ID = 'orders_pipeline'

/**
 * Offered as input suggestions only: the Phase 6.1 simulator's default
 * pipelines. Any pipeline ID can be entered; the backend has no registry.
 */
export const SUGGESTED_PIPELINE_IDS = [
  'orders_pipeline',
  'payments_pipeline',
  'clickstream_pipeline',
] as const

/** The pipeline named in the URL, or the default when it is missing or blank. */
export function resolvePipelineId(raw: string | null | undefined): string {
  const trimmed = raw?.trim() ?? ''
  return trimmed === '' ? DEFAULT_PIPELINE_ID : trimmed
}

/**
 * How the newest stored analysis relates to the newest observation.
 *
 * - `explains-latest`: the analysis is of the latest observation.
 * - `latest-high-without-analysis`: the latest observation's stored
 *   prediction is HIGH but no analysis of it is stored. The backend has no
 *   in-progress status, so this says nothing about whether one is running
 *   or failed. An analysis of an earlier observation may still exist.
 * - `explains-earlier`: the analysis is of an earlier observation, and the
 *   latest one is not HIGH (or has no stored prediction).
 * - `none`: no analysis is stored for the pipeline.
 *
 * Observations are matched by record ID, never by timestamp.
 */
export type AnalysisRelation =
  | 'explains-latest'
  | 'latest-high-without-analysis'
  | 'explains-earlier'
  | 'none'

export function classifyLatestAnalysis(
  latest: TelemetryResponse | null,
  analysis: AutomaticRootCauseAnalysisResponse | null,
): AnalysisRelation {
  if (analysis !== null && latest !== null && analysis.telemetry_id === latest.id) {
    return 'explains-latest'
  }
  if (latest?.prediction?.risk_level === 'HIGH') {
    return 'latest-high-without-analysis'
  }
  return analysis !== null ? 'explains-earlier' : 'none'
}
