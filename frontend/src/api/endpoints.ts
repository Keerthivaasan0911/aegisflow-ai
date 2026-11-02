/**
 * Every backend route the dashboard talks to, in one place.
 *
 * These mirror the FastAPI routers exactly. The backend contract is
 * authoritative; nothing here renames or merges it.
 */

import { API_V1_PREFIX } from './config'

export const endpoints = {
  /** Unversioned by design — not under /api/v1. */
  health: '/health',

  telemetry: {
    ingest: `${API_V1_PREFIX}/telemetry`,
    listForPipeline: (pipelineId: string) =>
      `${API_V1_PREFIX}/telemetry/${encodeURIComponent(pipelineId)}`,
    recentForPipeline: (pipelineId: string) =>
      `${API_V1_PREFIX}/telemetry/${encodeURIComponent(pipelineId)}/recent`,
    latestRootCauseAnalysis: (pipelineId: string) =>
      `${API_V1_PREFIX}/telemetry/${encodeURIComponent(pipelineId)}/root-cause-analysis/latest`,
  },

  predictions: `${API_V1_PREFIX}/predictions`,
  rootCauseAnalysis: `${API_V1_PREFIX}/root-cause-analysis`,

  alerts: {
    list: `${API_V1_PREFIX}/alerts`,
    acknowledge: (alertId: number) => `${API_V1_PREFIX}/alerts/${alertId}/acknowledge`,
    resolve: (alertId: number) => `${API_V1_PREFIX}/alerts/${alertId}/resolve`,
  },

  copilotAsk: `${API_V1_PREFIX}/copilot/ask`,
} as const
