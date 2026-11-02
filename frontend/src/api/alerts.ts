/**
 * Alert endpoints (Phase 6.5).
 *
 * The backend opens and auto-resolves alerts from its stored predictions;
 * the browser only lists them and requests the two manual transitions.
 */

import { apiClient } from './client'
import { endpoints } from './endpoints'
import type { AlertListParams, AlertResponse } from './types'

/** Mirrors the backend's validation of `limit` on GET /api/v1/alerts. */
export const ALERT_LIMITS = { min: 1, max: 200, default: 50 } as const

/** GET /api/v1/alerts — newest first; an empty list when none match. */
export function listAlerts(
  params: AlertListParams = {},
  signal?: AbortSignal,
): Promise<AlertResponse[]> {
  return apiClient.get<AlertResponse[]>(endpoints.alerts.list, {
    query: { status: params.status, pipeline_id: params.pipeline_id, limit: params.limit },
    signal,
  })
}

/**
 * POST /api/v1/alerts/{id}/acknowledge — no body. Repeating it is harmless;
 * a resolved alert is rejected with HTTP 409.
 */
export function acknowledgeAlert(alertId: number, signal?: AbortSignal): Promise<AlertResponse> {
  return apiClient.post<AlertResponse>(endpoints.alerts.acknowledge(alertId), undefined, { signal })
}

/** POST /api/v1/alerts/{id}/resolve — no body. Repeating it is harmless. */
export function resolveAlert(alertId: number, signal?: AbortSignal): Promise<AlertResponse> {
  return apiClient.post<AlertResponse>(endpoints.alerts.resolve(alertId), undefined, { signal })
}
