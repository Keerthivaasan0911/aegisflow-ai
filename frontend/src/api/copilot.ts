/**
 * Operations Copilot (Phase 7).
 *
 * The backend answers from stored evidence; if the language model is
 * unavailable it still answers (`answer_source: "evidence_only"`), so a
 * failure here means the request itself could not be served.
 */

import { apiClient } from './client'
import { LLM_TIMEOUT_MS } from './config'
import { endpoints } from './endpoints'
import type { CopilotRequest, CopilotResponse } from './types'

/** POST /api/v1/copilot/ask. Allowed as long as an analysis, since it may wait on Phi-4. */
export function askCopilot(request: CopilotRequest, signal?: AbortSignal): Promise<CopilotResponse> {
  return apiClient.post<CopilotResponse>(endpoints.copilotAsk, request, {
    signal,
    timeoutMs: LLM_TIMEOUT_MS,
  })
}
