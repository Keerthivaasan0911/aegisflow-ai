/**
 * Health endpoint.
 *
 * This is the only backend call wired up in Phase 5 Step 1 — it is what
 * proves the frontend, the dev server port, CORS, and the backend all line
 * up. Telemetry, prediction, and root-cause services are added in later
 * Phase 5 steps alongside their UI.
 */

import { apiClient } from './client'
import { endpoints } from './endpoints'
import type { HealthResponse } from './types'

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiClient.get<HealthResponse>(endpoints.health, { signal })
}
