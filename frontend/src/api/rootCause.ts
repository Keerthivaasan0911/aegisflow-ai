/**
 * Root-cause analysis endpoint.
 *
 * The backend does all of the work in one request: it scores the readings
 * with the trained ML model, retrieves related knowledge-base passages, and
 * asks the configured language model to reason over both. This module sends
 * the readings and returns the backend's answer unchanged.
 */

import { apiClient } from './client'
import { LLM_TIMEOUT_MS } from './config'
import { endpoints } from './endpoints'
import type { RootCauseAnalysisRequest, RootCauseAnalysisResponse } from './types'

/**
 * POST /api/v1/root-cause-analysis
 *
 * Uses the longer LLM timeout: the backend's own call to the language model
 * is allowed 30 seconds by default (`llm_timeout` in app/core/config.py), so
 * waiting longer here means a slow model produces the backend's 503 rather
 * than a client-side timeout that hides it.
 *
 * Answers 503 when the ML model artifact is missing or the language model
 * server is unreachable or returns an unusable answer. A missing knowledge
 * base is not an error: the response arrives with `retrieved_sources` empty.
 */
export function createRootCauseAnalysis(
  request: RootCauseAnalysisRequest,
  signal?: AbortSignal,
): Promise<RootCauseAnalysisResponse> {
  return apiClient.post<RootCauseAnalysisResponse>(endpoints.rootCauseAnalysis, request, {
    signal,
    timeoutMs: LLM_TIMEOUT_MS,
  })
}
